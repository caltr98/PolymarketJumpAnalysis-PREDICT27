// Compare circular-return rates of jump and non-jump slots with similar numbers of trades.
#include "duck.hpp"
#include <array>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>

constexpr double Z95 = 1.959963984540054;
const std::array<std::string, 5> CATEGORY = {"Non-sports, non-crypto", "Sports & esports", "Crypto (excl. 5/15 min)", "5/15-min crypto", "All"};
const std::array<std::string, 5> TRADES = {"1", "2-4", "5-12", "13-49", "50+"};
constexpr int ALL_CATEGORIES = 4, ALL_TRADES = 5;

const std::string CATEGORY_SQL = "(CASE category WHEN 'Non-sports, non-crypto' THEN 0 WHEN 'Sports & esports' THEN 1 "
    "WHEN 'Crypto (excl. 5/15 min)' THEN 2 WHEN '5/15-min crypto' THEN 3 ELSE error('category') END)::INTEGER";

int trade_group(int64_t trades) { return trades == 1 ? 0 : trades < 5 ? 1 : trades < 13 ? 2 : trades < 50 ? 3 : 4; }

struct Slots {
    int64_t n = 0, flagged = 0, trades = 0;
    void add(bool flag, int64_t rows) { ++n; flagged += flag; trades += rows; }
    void add(const Slots& s) { n += s.n; flagged += s.flagged; trades += s.trades; }
};
struct Market { int64_t id; int category; std::array<Slots, 5> jump, other; };
struct Pair { int64_t market; int category; bool jump, control, shared; int64_t jump_trades, control_trades; };

std::string slots_query(int first, int count) {
    return "SELECT market, " + CATEGORY_SQL + ", is_jump, pricing_rows::BIGINT, circular_return FROM (SELECT *, " + PREVIOUS +
           " AS previous FROM " + files("in/slots/part_", first, count) + ") WHERE previous IS NOT NULL AND circular_return IS NOT NULL ORDER BY market";
}

// A pair shares a return when a trade in one of the jump's returns falls inside the control slot.
std::string pairs_query(int first, int count) {
    return "WITH flags AS (SELECT market, width, t_close, circular_return AS flag FROM " + files("in/slots/part_", first, count) +
           " WHERE circular_return IS NOT NULL), returns AS (SELECT DISTINCT p.jump_id FROM " + files("in/pairs/part_", first, count) + " p JOIN " +
           files("in/members/part_", first, count) + " m USING (jump_id) WHERE m.t_close = p.t_control) "
           "SELECT p.market, " + CATEGORY_SQL + ", j.flag, c.flag, r.jump_id IS NOT NULL, p.jump_trades::BIGINT, p.control_trades::BIGINT FROM " + files("in/pairs/part_", first, count) +
           " p JOIN flags j ON (j.market, j.width, j.t_close) = (p.market, p.width, p.t_close) "
           "JOIN flags c ON (c.market, c.width, c.t_close) = (p.market, p.width, p.t_control) "
           "LEFT JOIN returns r USING (jump_id) ORDER BY p.market";
}

struct Study {
    std::vector<Market> markets;
    std::vector<Pair> pairs;

    void read(Duck& db) {
        for (int first = 0; first < 512; first += 16) {
            db.each(slots_query(first, 16), [&](const Rows& r, idx_t i) { read_slot(r, i); });
            db.each(pairs_query(first, 16), [&](const Rows& r, idx_t i) { read_pair(r, i); });
        }
    }

    void read_slot(const Rows& r, idx_t i) {
        const int64_t id = r.at<int64_t>(0, i), trades = r.at<int64_t>(3, i);
        if (markets.empty() || markets.back().id != id) markets.push_back({id, r.at<int32_t>(1, i), {}, {}});
        auto& kind = r.at<bool>(2, i) ? markets.back().jump : markets.back().other;
        kind[trade_group(trades)].add(r.at<bool>(4, i), trades);
    }

    void read_pair(const Rows& r, idx_t i) {
        pairs.push_back({r.at<int64_t>(0, i), r.at<int32_t>(1, i), r.at<bool>(2, i), r.at<bool>(3, i), r.at<bool>(4, i),
                         r.at<int64_t>(5, i), r.at<int64_t>(6, i)});
    }
};

// One market's sums over its jumps: each jump carries the mean of the non-jump slots it is compared with.
struct Sums { double jumps = 0, flagged = 0, control = 0, jump_trades = 0, control_trades = 0, any_control = 0; };
struct Interval { double value, se; };

template <class Difference> Interval clustered_mean(const std::vector<Sums>& markets, Difference numerator) {
    double total = 0, jumps = 0, squares = 0;
    for (const Sums& m : markets) { total += numerator(m); jumps += m.jumps; }
    for (const Sums& m : markets) squares += std::pow(numerator(m) - m.jumps * total / jumps, 2);
    const double size = markets.size();
    return {total / jumps, std::sqrt(squares * size / (size - 1)) / jumps};
}

Slots together(const std::array<Slots, 5>& groups) {
    Slots all;
    for (const Slots& s : groups) all.add(s);
    return all;
}

void add_control(Sums& s, const Slots& jump, const Slots& other, const Slots& any) {
    if (jump.n == 0 || other.n == 0) return;
    const double weight = double(jump.n) / other.n;
    s.jumps += jump.n; s.flagged += jump.flagged; s.jump_trades += jump.trades;
    s.control += weight * other.flagged; s.control_trades += weight * other.trades;
    s.any_control += double(jump.n) * any.flagged / any.n;
}

Sums same_activity(const Market& m, int group) {
    Sums s;
    for (int g = 0; g < 5; ++g)
        if (group == ALL_TRADES || group == g) add_control(s, m.jump[g], m.other[g], together(m.other));
    return s;
}

Sums published(const Market& m) {
    Sums s;
    add_control(s, together(m.jump), together(m.other), together(m.other));
    return s;
}

Sums nearest(const Pair& p) {
    return {1, double(p.jump), double(p.control), double(p.jump_trades), double(p.control_trades), double(p.control)};
}

std::ostream& operator<<(std::ostream& out, const Interval& i) {
    return out << ',' << 100 * i.value << ',' << 100 * (i.value - Z95 * i.se) << ',' << 100 * (i.value + Z95 * i.se);
}

void write_row(std::ostream& out, const std::string& label, const std::vector<Sums>& markets, int64_t eligible) {
    Sums t;
    for (const Sums& m : markets) { t.jumps += m.jumps; t.jump_trades += m.jump_trades; t.control_trades += m.control_trades; }
    out << label << ',' << int64_t(t.jumps) << ',' << eligible - int64_t(t.jumps) << ',' << markets.size()
        << clustered_mean(markets, [](const Sums& m) { return m.flagged; }) << clustered_mean(markets, [](const Sums& m) { return m.control; })
        << clustered_mean(markets, [](const Sums& m) { return m.flagged - m.control; }) << ',' << t.jump_trades / t.jumps << ',' << t.control_trades / t.jumps
        << clustered_mean(markets, [](const Sums& m) { return m.flagged - m.any_control; }) << '\n';
}

template <class Choose> void write_market_rows(std::ostream& out, const Study& study, int category, const std::string& label, int group, Choose choose) {
    std::vector<Sums> chosen;
    int64_t eligible = 0;
    for (const Market& m : study.markets)
        if (category == ALL_CATEGORIES || m.category == category) {
            eligible += group == ALL_TRADES ? together(m.jump).n : m.jump[group].n;
            const Sums s = choose(m);
            if (s.jumps > 0) chosen.push_back(s);
        }
    write_row(out, '"' + CATEGORY[category] + "\"," + label, chosen, eligible);
}

void add_sums(Sums& to, const Sums& s) {
    to.jumps += s.jumps; to.flagged += s.flagged; to.control += s.control;
    to.jump_trades += s.jump_trades; to.control_trades += s.control_trades; to.any_control += s.any_control;
}

void add_pair(std::vector<Sums>& markets, int64_t& current, const Pair& p) {
    if (current != p.market) markets.emplace_back();
    current = p.market;
    add_sums(markets.back(), nearest(p));
}

void write_nearest(std::ostream& out, const Study& study, int category, bool drop_shared) {
    std::vector<Sums> markets;
    int64_t current = -1, eligible = 0;
    for (const Pair& p : study.pairs)
        if (category == ALL_CATEGORIES || p.category == category) { ++eligible; if (!(drop_shared && p.shared)) add_pair(markets, current, p); }
    write_row(out, '"' + CATEGORY[category] + "\"," + (drop_shared ? "nearest_without_shared_returns,all" : "nearest_published,all"), markets, eligible);
}

void write_category(std::ostream& out, const Study& study, int c) {
    write_market_rows(out, study, c, "same_market_published,all", ALL_TRADES, published);
    for (int g = 0; g < 5; ++g) write_market_rows(out, study, c, "same_market_same_trades," + TRADES[g], g, [g](const Market& m) { return same_activity(m, g); });
    write_market_rows(out, study, c, "same_market_same_trades,all", ALL_TRADES, [](const Market& m) { return same_activity(m, ALL_TRADES); });
    write_nearest(out, study, c, false);
    write_nearest(out, study, c, true);
}

void write_pair_counts(const Study& study) {
    std::map<std::array<bool, 3>, int64_t> counts;
    for (const Pair& p : study.pairs) ++counts[{p.shared, p.jump, p.control}];
    std::ofstream out("results/circular_pair_counts.csv");
    out << "shared_return,jump_flagged,control_flagged,pairs\n";
    for (const auto& [key, n] : counts) out << key[0] << ',' << key[1] << ',' << key[2] << ',' << n << '\n';
}

int main() {
    Duck db;
    Study study;
    study.read(db);
    std::ofstream out("results/circular_by_trades.csv");
    out << std::setprecision(10) << "category,comparison,trades_in_slot,jumps,jumps_without_match,markets,jump_pct,jump_low95,jump_high95,non_jump_pct,non_jump_low95,"
        << "non_jump_high95,gap_points,gap_low95,gap_high95,mean_trades_jump,mean_trades_non_jump,gap_same_jumps_any_trades,any_low95,any_high95\n";
    for (int c : {4, 0, 1, 2, 3}) write_category(out, study, c);
    write_pair_counts(study);
    std::cout << "markets " << study.markets.size() << " pairs " << study.pairs.size() << '\n';
}
