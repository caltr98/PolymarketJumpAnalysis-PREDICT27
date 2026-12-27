// Repeat the two reviewer checks for every combination of the approved settings.
// Usage: grid ENDS.parquet FILES [every] [all_jumps]   (ENDS holds market and end_date; FILES is 512, or fewer for a test)
// With "every", the markets without a verified settlement are added and only the circular-return grid runs: the Brier score needs a result.
// With "all_jumps", only the comparison that also covers jumps without a comparable slot in their own market runs.
#include "duck.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <thread>

constexpr double Z95 = 1.959963984540054, TOLERANCE = 1e-6;
constexpr int WORKERS = 4, SCOPES = 5, TYPES = 5, TIMES = 6, LEVELS = 3, BINS = 20, CELLS = TYPES * TIMES * LEVELS * BINS;
const std::array<int, 6> SHIFT = {-5, -3, 0, 3, 5, 10};               // points added to the 17/16/19 thresholds
const std::array<int, 5> SMALLEST = {0, 1, 2, 5, 10};                 // smallest non-jump, in points
const std::array<int, 3> BIN_CENTS = {5, 10, 20};
const std::array<std::string, 5> SCOPE = {"Non-sports, non-crypto", "Sports & esports", "Crypto (excl. 5/15 min)", "5/15-min crypto", "All"};
const std::array<std::string, 5> MATCH = {"price", "price+type", "price+type+date", "price+type+date+activity", "price+type+fine date"};
const std::array<std::string, 3> BUSY = {"trades, 5 groups", "trades, exact to 49", "wallets, 5 groups"};
const std::array<std::string, 3> PERIOD = {"any time", "same week", "same day"};
const std::array<std::string, 2> EMPTY = {"kept", "left out"}, WEIGHT = {"move", "market"}, CLOSURE = {"within 1%", "exact"}, CONTROL = {"all non-jump slots", "price changed"};
constexpr int BASE = 2;                                               // index of the published thresholds

int scope_of(int type) { return std::min(type, 3); }
// Whole points are added first: 0.17 - 0.05 is not exactly 0.12 in floating point.
double threshold(int width, int c) { return ((width == 5 ? 16 : width == 60 ? 19 : 17) + SHIFT[c]) / 100.0; }

struct Move { double change; int16_t cell; uint8_t jump_at, size_at, room_at; bool win, adjacent; };
struct Slot { int32_t day, trades; int16_t wallets; uint8_t jump_at; bool moved; std::array<int8_t, 2> flag; };
struct Market { int type; size_t move, slot; int64_t trades; int scope() const { return scope_of(type); } };

// ---------- Reading ----------
const std::string MARKETS = R"(CREATE TABLE markets AS
WITH m AS (SELECT a.market, a.outcome, a.trades, epoch(e.end_date) AS end_s,
    CASE WHEN a.duration=5 THEN 3 WHEN a.duration=15 THEN 4 WHEN a.cat IN ('sports','esports') THEN 1 WHEN a.cat='crypto' THEN 2 ELSE 0 END AS type
  FROM 'in/activity.parquet' a LEFT JOIN ends e USING (market) WHERE a.trades>0),
q AS (SELECT least(type,3) AS category, quantile_disc(trades,1/3) AS low, quantile_disc(trades,2/3) AS high FROM m GROUP BY 1)
SELECT m.*, CASE WHEN trades<=low THEN 0 WHEN trades<=high THEN 1 ELSE 2 END AS activity FROM m JOIN q ON category=least(type,3))";

// Markets without a verified settlement. Outcome -1 keeps their moves out of the Brier check.
const std::string ADD_MARKETS = R"(INSERT INTO markets SELECT market, -1, 1, 0,
  CASE WHEN duration=5 THEN 3 WHEN duration=15 THEN 4 WHEN category='Sports & esports' THEN 1 WHEN category='Crypto (excl. 5/15 min)' THEN 2 ELSE 0 END, 0
FROM 'in/added_markets.parquet')";

std::string slots_query(const std::string& slots, const std::string& marks) {
    return "SELECT s.market, m.type::INTEGER, s.width::INTEGER, ((s.t_close-s.width)//86400)::INTEGER, s.trades::INTEGER, s.wallets::INTEGER, s.is_jump, "
           "coalesce(s.previous,-1)::DOUBLE, s.price::DOUBLE, coalesce(m.outcome,error('outcome'))::INTEGER, coalesce(s.t_close-s.t_pre=s.width,FALSE), "
           "(CASE WHEN m.end_s IS NULL THEN error('date') WHEN s.t_close>m.end_s THEN 5 WHEN s.t_close=m.end_s THEN 4 WHEN m.end_s-s.t_close<=3600 THEN 3 "
           "WHEN m.end_s-s.t_close<=86400 THEN 2 WHEN m.end_s-s.t_close<=604800 THEN 1 ELSE 0 END)::INTEGER, m.activity::INTEGER, "
           "coalesce(s.circular_return::INTEGER,-1)::INTEGER, coalesce(s.exact_return::INTEGER,-1)::INTEGER "
           "FROM (SELECT *, " + PREVIOUS + " AS previous, lag(t_close) OVER (PARTITION BY market ORDER BY t_close) AS t_pre FROM ("
           "SELECT a.market, a.width, a.t_close, a.is_jump, a.price, a.pricing_rows AS trades, k.wallets, k.exact_return, k.circular_return, "
           "CASE WHEN a.market=k.market THEN 1 ELSE error('files not aligned') END AS aligned FROM " + slots +
           " a POSITIONAL JOIN " + marks + " k) WHERE aligned=1) s JOIN markets m USING (market) ORDER BY s.market, s.t_close";
}

struct Data {
    std::vector<Market> markets;
    std::vector<Move> moves;
    std::vector<Slot> slots;
    int64_t last = -1, rows = 0, wrong_jump = 0;

    void read(Duck& db, int count, bool every) {
        moves.reserve(size_t(61e6) * count / 512 + 1000000);
        slots.reserve(size_t(74e6) * count / 512 + 1000000);
        for (int first = 0; first < count; first += 16) read_files(db, files("in/slots/part_", first, 16), files("in/marks_parts/part_", first, 16));
        if (every) read_files(db, "'in/added_slots/part_000.parquet'", "'in/added_marks/part_000.parquet'");
        markets.push_back({0, moves.size(), slots.size(), 0});
    }

    void read_files(Duck& db, const std::string& slots, const std::string& marks) {
        db.each(slots_query(slots, marks), [&](const Rows& r, idx_t i) { read_slot(r, i); });
    }

    void read_slot(const Rows& r, idx_t i) {
        const int64_t id = r.at<int64_t>(0, i);
        if (id != last) markets.push_back({r.at<int32_t>(1, i), moves.size(), slots.size(), 0});
        markets.back().trades += r.at<int32_t>(4, i);
        last = id;
        ++rows;
        if (r.at<double>(7, i) >= 0) add(r, i);
    }

    void add(const Rows& r, idx_t i) {
        const double earlier = r.at<double>(7, i), later = r.at<double>(8, i), size = std::abs(later - earlier);
        const int width = r.at<int32_t>(2, i);
        uint8_t jump_at = 0;
        while (jump_at < SHIFT.size() && size >= threshold(width, jump_at) - TOLERANCE) ++jump_at;
        wrong_jump += r.at<bool>(6, i) != (jump_at > BASE);
        slots.push_back({r.at<int32_t>(3, i), r.at<int32_t>(4, i), int16_t(r.at<int32_t>(5, i)), jump_at, size > TOLERANCE,
                         {int8_t(r.at<int32_t>(13, i)), int8_t(r.at<int32_t>(14, i))}});
        if (size > TOLERANCE && r.at<int32_t>(9, i) >= 0) add_move(r, i, earlier, later, size, jump_at);
    }

    // Follow the token whose price rose. A move improves the Brier score exactly when that token wins.
    void add_move(const Rows& r, idx_t i, double earlier, double later, double size, uint8_t jump_at) {
        const bool rose = later > earlier;
        const int outcome = r.at<int32_t>(9, i), width = r.at<int32_t>(2, i);
        const double old_price = rose ? earlier : 1 - earlier;
        uint8_t size_at = 0, room_at = 0;
        while (size_at < SMALLEST.size() && size >= SMALLEST[size_at] / 100.0 - TOLERANCE) ++size_at;
        while (room_at < SHIFT.size() && old_price <= 1 - threshold(width, room_at) + TOLERANCE) ++room_at;
        const int bin = std::min(BINS - 1, int(std::floor(BINS * (old_price + TOLERANCE))));
        const int cell = ((r.at<int32_t>(1, i) * TIMES + r.at<int32_t>(11, i)) * LEVELS + r.at<int32_t>(12, i)) * BINS + bin;
        moves.push_back({std::pow(later - outcome, 2) - std::pow(earlier - outcome, 2), int16_t(cell), jump_at, size_at, room_at, rose == (outcome == 1), r.at<bool>(10, i)});
    }
};

void in_parallel(int tasks, const std::function<void(int)>& work) {
    std::vector<std::thread> crew;
    for (int k = 0; k < WORKERS; ++k) crew.emplace_back([=, &work] { for (int t = k; t < tasks; t += WORKERS) work(t); });
    for (auto& worker : crew) worker.join();
}

// ---------- Brier check ----------
struct Sum {
    double n = 0, win = 0, change = 0; int64_t moves = 0;
    void add(double w, const Move& m) { n += w; win += w * m.win; change += w * m.change; ++moves; }
    void add(const Sum& s) { n += s.n; win += s.win; change += s.change; moves += s.moves; }
};
struct Choice { int cut, smallest, empty; };
enum Kind { NONE, JUMP, OTHER };

Kind kind_of(const Move& m, const Choice& c) {
    if (c.empty == 1 && !m.adjacent) return NONE;
    if (m.jump_at > c.cut) return JUMP;
    return m.size_at > c.smallest && m.room_at > c.cut ? OTHER : NONE;
}

int stratum(int cell, int match, int bins) {
    const int bin = cell % BINS / (BIN_CENTS[bins] / 5), level = cell / BINS % LEVELS, time = cell / BINS / LEVELS % TIMES, type = cell / BINS / LEVELS / TIMES;
    const int date = time < 4 ? 0 : time - 3;
    const std::array<int, 5> group = {0, type, type * 3 + date, (type * 3 + date) * LEVELS + level, type * TIMES + time};
    return group[match] * BINS + bin;
}

// Cell totals for one choice, by weight (every move once, every market once) and kind.
struct Cells {
    std::array<std::array<std::vector<Sum>, 2>, 2> sums;
    Cells() { for (auto& by_kind : sums) for (auto& v : by_kind) v.resize(CELLS); }
};

std::array<double, 3> market_counts(const Data& d, size_t k, const Choice& c) {
    std::array<double, 3> n{};
    for (size_t i = d.markets[k].move; i < d.markets[k + 1].move; ++i) ++n[kind_of(d.moves[i], c)];
    return n;
}

void add_market(const Data& d, size_t k, const Choice& c, Cells& cells) {
    const auto n = market_counts(d, k, c);
    for (size_t i = d.markets[k].move; i < d.markets[k + 1].move; ++i)
        if (const Kind kind = kind_of(d.moves[i], c); kind != NONE)
            for (int w = 0; w < 2; ++w) cells.sums[w][kind - 1][d.moves[i].cell].add(w ? 1 / n[kind] : 1, d.moves[i]);
}

struct Matched {
    std::vector<Sum> jump = std::vector<Sum>(CELLS), other = std::vector<Sum>(CELLS);
    double weight = 0, jump_win = 0, jump_change = 0, other_win = 0, other_change = 0;
    int64_t jumps = 0, without = 0, others = 0;
    bool supported(int g) const { return jump[g].n > 0 && other[g].n > 0; }

    void close() {
        for (int g = 0; g < CELLS; ++g) add_group(g);
        for (double* v : {&jump_win, &jump_change, &other_win, &other_change}) *v /= weight;
    }

    void add_group(int g) {
        if (!supported(g)) { without += jump[g].moves; return; }
        weight += jump[g].n; jumps += jump[g].moves; others += other[g].moves;
        jump_win += jump[g].win; jump_change += jump[g].change;
        other_win += jump[g].n * other[g].win / other[g].n;
        other_change += jump[g].n * other[g].change / other[g].n;
    }
};

Matched match_cells(const Cells& cells, int w, int match, int bins, int scope) {
    Matched m;
    for (int cell = 0; cell < CELLS; ++cell)
        if (scope == 4 || scope_of(cell / BINS / LEVELS / TIMES) == scope) {
            m.jump[stratum(cell, match, bins)].add(cells.sums[w][0][cell]);
            m.other[stratum(cell, match, bins)].add(cells.sums[w][1][cell]);
        }
    m.close();
    return m;
}

// Standard errors of the two differences, clustered by market. The jumps also set the weights of the non-jumps.
std::array<double, 2> errors(const Data& d, const Choice& c, const Matched& t, int w, int match, int bins) {
    std::array<double, 2> squares{};
    double used = 0;
    for (size_t k = 0; k + 1 < d.markets.size(); ++k) {
        const auto n = market_counts(d, k, c);
        double win = 0, change = 0; bool any = false;
        for (size_t i = d.markets[k].move; i < d.markets[k + 1].move; ++i) {
            const Move& m = d.moves[i]; const Kind kind = kind_of(m, c);
            if (kind == NONE) continue;
            const int g = stratum(m.cell, match, bins);
            if (!t.supported(g)) continue;
            const Sum& o = t.other[g]; const double weight = w ? 1 / n[kind] : 1, mean_win = o.win / o.n, mean_change = o.change / o.n;
            any = true;
            if (kind == JUMP) { win += weight * (m.win - t.jump_win - mean_win + t.other_win); change += weight * (m.change - t.jump_change - mean_change + t.other_change); }
            else { win -= t.jump[g].n / o.n * weight * (m.win - mean_win); change -= t.jump[g].n / o.n * weight * (m.change - mean_change); }
        }
        used += any; squares[0] += win * win; squares[1] += change * change;
    }
    return {std::sqrt(squares[0] * used / (used - 1)) / t.weight, std::sqrt(squares[1] * used / (used - 1)) / t.weight};
}

int distance(const Choice& c, int bins, int match, int w) {
    return (c.cut != BASE) + (c.smallest != 0) + (c.empty != 0) + (bins != 1) + (match != 2) + (w != 0);
}

std::string brier_rows(const Data& d, const Choice& c) {
    Cells cells;
    for (size_t k = 0; k + 1 < d.markets.size(); ++k) add_market(d, k, c, cells);
    std::ostringstream out;
    out << std::setprecision(12);
    for (int bins = 0; bins < 3; ++bins) for (int match = 0; match < 5; ++match) for (int w = 0; w < 2; ++w) for (int scope = 0; scope < SCOPES; ++scope) {
        const Matched m = match_cells(cells, w, match, bins, scope);
        out << SHIFT[c.cut] << ',' << SMALLEST[c.smallest] << ',' << EMPTY[c.empty] << ',' << BIN_CENTS[bins] << ',' << MATCH[match] << ',' << WEIGHT[w] << ",\"" << SCOPE[scope] << "\","
            << m.jumps << ',' << m.without << ',' << m.others << ',' << 100 * m.jump_win << ',' << 100 * m.other_win << ',' << 100 * (m.jump_win - m.other_win) << ',';
        const bool interval = scope == 4 && distance(c, bins, match, w) <= 1;
        const auto se = interval ? errors(d, c, m, w, match, bins) : std::array<double, 2>{};
        if (interval) out << 100 * se[0];
        out << ',' << m.jump_change << ',' << m.other_change << ',' << m.jump_change - m.other_change << ',';
        if (interval) out << se[1];
        out << '\n';
    }
    return out.str();
}

void brier_grid(const Data& d) {
    std::vector<std::string> rows(SHIFT.size() * SMALLEST.size() * 2);
    in_parallel(rows.size(), [&](int t) { rows[t] = brier_rows(d, {t / 10, t / 2 % 5, t % 2}); });
    std::ofstream out("results/brier_grid.csv");
    out << "threshold_shift,smallest_non_jump,after_empty_slots,price_bin_cents,matched_on,weight,category,jumps,jumps_without_match,non_jumps,"
        << "jump_improved_pct,non_jump_improved_pct,gap_points,gap_se,jump_brier_change,non_jump_brier_change,change_difference,change_se\n";
    for (const auto& r : rows) out << r;
}

// ---------- Circular returns ----------
int busy_group(const Slot& s, int measure) {
    const int t = measure == 2 ? s.wallets : s.trades;
    if (measure == 1) return t < 50 ? t - 1 : t < 100 ? 49 : t < 200 ? 50 : t < 500 ? 51 : 52;
    if (measure == 2) return t <= 2 ? 0 : t < 5 ? 1 : t < 13 ? 2 : t < 50 ? 3 : 4;
    return t == 1 ? 0 : t < 5 ? 1 : t < 13 ? 2 : t < 50 ? 3 : 4;
}
int period_of(const Slot& s, int period) { return period == 0 ? 0 : period == 1 ? (s.day + 3) / 7 : s.day; }

struct Group { int jumps = 0, others = 0; std::array<int, 2> jump_hits{}, other_hits{}; };
struct MarketSums { double jumps = 0, eligible = 0; std::array<double, 2> jump_hits{}, control{}; };

// Sums over markets for one mean of market totals d with weights w: enough for the mean and its clustered error.
struct Moments {
    double w = 0, d = 0, ww = 0, dw = 0, dd = 0, n = 0;
    void add(double weight, double total) { w += weight; d += total; ww += weight * weight; dw += weight * total; dd += total * total; ++n; }
    double mean() const { return d / w; }
    double error() const { const double m = mean(); return std::sqrt((dd - 2 * m * dw + m * m * ww) * n / (n - 1)) / w; }
};
struct Result { double jumps = 0, eligible = 0; Moments jump, control, gap; };

struct Setting { int cut, measure, period, control; };

void close_group(Group& g, MarketSums& s) {
    if (g.jumps > 0 && g.others > 0) {
        s.jumps += g.jumps;
        for (int c = 0; c < 2; ++c) { s.jump_hits[c] += g.jump_hits[c]; s.control[c] += double(g.jumps) * g.other_hits[c] / g.others; }
    }
    s.eligible += g.jumps;
    g = {};
}

void close_period(std::array<Group, 53>& groups, std::vector<int>& used, MarketSums& s) {
    for (int g : used) close_group(groups[g], s);
    used.clear();
}

void add_slot(Group& g, const Slot& s, bool jump) {
    ++(jump ? g.jumps : g.others);
    for (int c = 0; c < 2; ++c) (jump ? g.jump_hits : g.other_hits)[c] += s.flag[c];
}

MarketSums market_sums(const Data& d, size_t k, const Setting& t, std::array<Group, 53>& groups, std::vector<int>& used) {
    MarketSums sums;
    int current = -1;
    for (size_t i = d.markets[k].slot; i < d.markets[k + 1].slot; ++i) {
        const Slot& s = d.slots[i]; const bool jump = s.jump_at > t.cut; const int period = period_of(s, t.period);
        if (s.flag[0] < 0 || (!jump && t.control == 1 && !s.moved)) continue;
        if (period != current) close_period(groups, used, sums);
        current = period;
        Group& g = groups[busy_group(s, t.measure)];
        if (g.jumps + g.others == 0) used.push_back(busy_group(s, t.measure));
        add_slot(g, s, jump);
    }
    close_period(groups, used, sums);
    return sums;
}

void add_result(Result& r, const MarketSums& s, int closure, int weight) {
    r.eligible += s.eligible;
    if (s.jumps == 0) return;
    const double scale = weight ? 1 / s.jumps : 1;
    r.jumps += s.jumps;
    r.jump.add(scale * s.jumps, scale * s.jump_hits[closure]);
    r.control.add(scale * s.jumps, scale * s.control[closure]);
    r.gap.add(scale * s.jumps, scale * (s.jump_hits[closure] - s.control[closure]));
}

std::string circular_rows(const Data& d, const Setting& t) {
    std::array<std::array<std::array<Result, SCOPES>, 2>, 2> results;
    std::array<Group, 53> groups;
    std::vector<int> used;
    for (size_t k = 0; k + 1 < d.markets.size(); ++k) {
        const MarketSums s = market_sums(d, k, t, groups, used);
        if (s.eligible > 0) for (int c = 0; c < 2; ++c) for (int w = 0; w < 2; ++w) for (int scope : {d.markets[k].scope(), 4}) add_result(results[c][w][scope], s, c, w);
    }
    std::ostringstream out;
    out << std::setprecision(12);
    for (int c = 0; c < 2; ++c) for (int w = 0; w < 2; ++w) for (int scope = 0; scope < SCOPES; ++scope) {
        const Result& r = results[c][w][scope];
        out << SHIFT[t.cut] << ",\"" << BUSY[t.measure] << "\"," << CLOSURE[c] << ',' << PERIOD[t.period] << ',' << CONTROL[t.control] << ',' << (w ? "market" : "jump") << ",\"" << SCOPE[scope] << "\","
            << int64_t(r.jumps) << ',' << int64_t(r.eligible - r.jumps) << ',' << int64_t(r.gap.n) << ',' << 100 * r.jump.mean() << ',' << 100 * r.control.mean() << ','
            << 100 * r.gap.mean() << ',' << 100 * r.gap.error() << '\n';
    }
    return out.str();
}

void circular_grid(const Data& d) {
    std::vector<std::string> rows(SHIFT.size() * 3 * 3 * 2);
    in_parallel(rows.size(), [&](int t) { rows[t] = circular_rows(d, {t / 18, t / 6 % 3, t / 2 % 3, t % 2}); });
    std::ofstream out("results/circular_grid.csv");
    out << "threshold_shift,slots_matched_on,closure,comparison_period,comparison_slots,weight,category,jumps,jumps_without_match,markets,jump_pct,non_jump_pct,gap_points,gap_se\n";
    for (const auto& r : rows) out << r;
}

// ---------- Every jump: own market where possible, otherwise other markets of the same type ----------
constexpr int GROUPS = 5, ROWS = 4, SIZES = 6;
const std::array<std::string, ROWS> ROW = {"own market", "other markets", "all jumps", "check: matched jumps, other markets"};
const std::array<bool, ROWS> OWN = {true, false, true, false}, UNMATCHED = {false, true, true, false}, MATCHED = {false, false, false, true};

struct Side { double n = 0, hits = 0, trades = 0; void add(const Slot& s) { ++n; hits += s.flag[0]; trades += s.trades; } void add(const Side& s) { n += s.n; hits += s.hits; trades += s.trades; } };
struct Cell { Side jump, other; bool matched() const { return other.n > 0; } };
using MarketCells = std::array<Cell, GROUPS>;
using Pool = std::array<std::array<Side, GROUPS>, TYPES * SIZES>;

int size_group(int64_t trades) { return trades < 10 ? 0 : trades < 30 ? 1 : trades < 100 ? 2 : trades < 300 ? 3 : trades < 1000 ? 4 : 5; }
int stratum_of(const Market& m, bool by_size) { return m.type * SIZES + (by_size ? size_group(m.trades) : 0); }
bool own(int row, const Cell& c) { return OWN[row] && c.matched(); }
bool pooled(int row, const Cell& c) { return c.matched() ? MATCHED[row] : UNMATCHED[row]; }

MarketCells market_cells(const Data& d, size_t k) {
    MarketCells cells;
    for (size_t i = d.markets[k].slot; i < d.markets[k + 1].slot; ++i)
        if (const Slot& s = d.slots[i]; s.flag[0] >= 0) (s.jump_at > BASE ? cells[busy_group(s, 0)].jump : cells[busy_group(s, 0)].other).add(s);
    return cells;
}

struct Total { double jumps = 0, hits = 0, control = 0, trades = 0, control_trades = 0, squares = 0, markets = 0, without = 0; double gap() const { return (hits - control) / jumps; } };
struct AllJumps { Pool other; std::array<Pool, ROWS> pooled_jumps; std::array<std::array<Total, SCOPES>, ROWS> totals; };

void add_pools(AllJumps& a, const MarketCells& cells, int type) {
    for (int g = 0; g < GROUPS; ++g) {
        a.other[type][g].add(cells[g].other);
        for (int row = 0; row < ROWS; ++row) if (pooled(row, cells[g])) a.pooled_jumps[row][type][g].add(cells[g].jump);
    }
}

// Adds one market to a total. Returns its share of the numerator, including its slots inside the pooled controls.
double add_market_total(const AllJumps& a, const MarketCells& cells, int type, int row, Total& t) {
    double share = 0;
    for (int g = 0; g < GROUPS; ++g) {
        const Cell& c = cells[g]; const Side &pool = a.other[type][g], &source = own(row, c) ? c.other : pool;
        if (pool.n > 0) share -= a.pooled_jumps[row][type][g].n / pool.n * (c.other.hits - c.other.n * pool.hits / pool.n);
        if (c.jump.n == 0 || !(own(row, c) || pooled(row, c))) continue;
        if (source.n == 0) { t.without += c.jump.n; continue; }
        const double control = c.jump.n * source.hits / source.n;
        t.jumps += c.jump.n; t.hits += c.jump.hits; t.control += control; t.trades += c.jump.trades; t.control_trades += c.jump.n * source.trades / source.n;
        share += c.jump.hits - control;
    }
    return share;
}

void all_jumps(const Data& d, bool by_size, const std::string& name) {
    AllJumps a;
    const size_t count = d.markets.size() - 1;
    for (size_t k = 0; k < count; ++k) add_pools(a, market_cells(d, k), stratum_of(d.markets[k], by_size));
    for (size_t k = 0; k < count; ++k) for (int row = 0; row < ROWS; ++row) for (int scope : {d.markets[k].scope(), 4}) add_market_total(a, market_cells(d, k), stratum_of(d.markets[k], by_size), row, a.totals[row][scope]);
    for (size_t k = 0; k < count; ++k) {
        const MarketCells cells = market_cells(d, k);
        for (int row = 0; row < ROWS; ++row) for (int scope : {d.markets[k].scope(), 4}) {
            Total unused, &t = a.totals[row][scope];
            double share = add_market_total(a, cells, stratum_of(d.markets[k], by_size), row, unused);
            share -= unused.jumps * t.gap();
            t.squares += share * share; t.markets += share != 0;
        }
    }
    std::ofstream out("results/" + name);
    out << std::setprecision(12) << "comparison,category,jumps,jump_pct,non_jump_pct,gap_points,gap_se,mean_trades_jump,mean_trades_non_jump,jumps_without_slot\n";
    for (int row = 0; row < ROWS; ++row) for (int scope = 0; scope < SCOPES; ++scope) {
        const Total& t = a.totals[row][scope];
        out << '"' << ROW[row] << "\",\"" << SCOPE[scope] << "\"," << int64_t(t.jumps) << ',' << 100 * t.hits / t.jumps << ',' << 100 * t.control / t.jumps << ',' << 100 * t.gap() << ','
            << 100 * std::sqrt(t.squares * t.markets / (t.markets - 1)) / t.jumps << ',' << t.trades / t.jumps << ',' << t.control_trades / t.jumps << ',' << int64_t(t.without) << '\n';
    }
}

int main(int argc, char** argv) {
    if (argc < 3) return 1;
    const std::vector<std::string> options(argv + 3, argv + argc);
    const auto chosen = [&](const char* name) { return std::count(options.begin(), options.end(), name) > 0; };
    const bool every = chosen("every");
    Duck db;
    db.run("SET preserve_insertion_order=true");
    db.run("CREATE TABLE ends AS SELECT market, end_date FROM '" + std::string(argv[1]) + "'");
    db.run(MARKETS);
    if (every) db.run(ADD_MARKETS);
    Data d;
    d.read(db, std::stoi(argv[2]), every);
    std::cout << "slots " << d.rows << " moves " << d.moves.size() << " markets " << d.markets.size() - 1 << " jumps that differ from the files " << d.wrong_jump << std::endl;
    if (chosen("all_jumps")) { all_jumps(d, false, "all_jumps.csv"); all_jumps(d, true, "all_jumps_by_size.csv"); return 0; }
    if (!every) brier_grid(d);
    circular_grid(d);
    std::cout << "circular grid written" << std::endl;
}
