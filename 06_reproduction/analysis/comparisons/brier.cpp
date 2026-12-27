// Compare Brier-score changes of jumps with those of price moves below the jump threshold.
#include "duck.hpp"
#include <array>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>

constexpr double Z95 = 1.959963984540054, TOLERANCE = 1e-6;
const std::array<std::string, 5> CATEGORY = {"Non-sports, non-crypto", "Sports & esports", "Crypto (excl. 5/15 min)", "5/15-min crypto", "All"};
const std::array<std::string, 3> STAGE = {"before", "at", "after"};

enum { WIN, BEFORE, AFTER, OLD, NEW, VALUES };
using Values = std::array<double, VALUES>;
struct Metric { std::string name; Values weight; };
const std::vector<Metric> METRICS = {
    {"improved_share", {1, 0, 0, 0, 0}}, {"brier_before", {0, 1, 0, 0, 0}}, {"brier_after", {0, 0, 1, 0, 0}},
    {"brier_change", {0, -1, 1, 0, 0}}, {"old_price", {0, 0, 0, 1, 0}}, {"new_price", {0, 0, 0, 0, 1}},
    {"win_share_minus_new_price", {1, 0, 0, 0, -1}}};

struct Total {
    int64_t n = 0;
    Values sum{};
    void add(const Values& v) { ++n; for (int i = 0; i < VALUES; ++i) sum[i] += v[i]; }
    void add(const Total& t) { n += t.n; for (int i = 0; i < VALUES; ++i) sum[i] += t.sum[i]; }
    double of(const Metric& m) const { double s = 0; for (int i = 0; i < VALUES; ++i) s += m.weight[i] * sum[i]; return s; }
    double mean(const Metric& m) const { return of(m) / n; }
};

// One stratum joins category, slot width, stage and starting-price bin. Bin 10 holds starts where no jump can begin.
struct Stratum {
    int category, width, stage, bin;
    int id() const { return ((category * 3 + (width == 5 ? 0 : width == 60 ? 1 : 2)) * 3 + stage) * 11 + bin; }
};
constexpr int STRATA = 4 * 3 * 3 * 11, NO_JUMP_BIN = 10;
int category_of(int stratum) { return stratum / 99; }
int bin_of(int stratum) { return stratum % 11; }

struct Move { int64_t market; Stratum stratum; bool jump; Values values; };
struct MarketPart { int64_t market; int stratum; bool jump; Total total; };
struct Census { int64_t slots = 0, first = 0, unchanged = 0, jumps = 0, non_jumps = 0, in_range = 0, disagree = 0, wrong_jump = 0; };

double threshold(int width) { return width == 5 ? 0.16 : width == 60 ? 0.19 : 0.17; }

int price_bin(double old_price, int width) {
    if (old_price > 1 - threshold(width) + TOLERANCE) return NO_JUMP_BIN;
    return static_cast<int>(std::floor(10 * (old_price + TOLERANCE)));
}

// Follow the token whose price rose: for a fall in token 1, that is token 2.
Values score(double earlier, double later, int outcome) {
    const bool rose = later > earlier;
    const double old_price = rose ? earlier : 1 - earlier, new_price = rose ? later : 1 - later;
    const double win = rose == (outcome == 1);
    return {win, std::pow(earlier - outcome, 2), std::pow(later - outcome, 2), old_price, new_price};
}

std::string slots_query(int first, int count) {
    return "SELECT f.market, (CASE f.category WHEN 'Non-sports, non-crypto' THEN 0 WHEN 'Sports & esports' THEN 1 "
           "WHEN 'Crypto (excl. 5/15 min)' THEN 2 WHEN '5/15-min crypto' THEN 3 ELSE error('category') END)::INTEGER, "
           "f.width::INTEGER, (CASE WHEN f.t_close < epoch(e.end_date) THEN 0 WHEN f.t_close = epoch(e.end_date) THEN 1 "
           "WHEN f.t_close > epoch(e.end_date) THEN 2 ELSE error('Missing scheduled date') END)::INTEGER, f.is_jump, "
           "f.previous IS NULL, coalesce(f.previous, -1)::DOUBLE, f.price::DOUBLE, "
           "coalesce(a.outcome, error('Missing outcome'))::INTEGER FROM (SELECT *, " + PREVIOUS + " AS previous FROM " +
           files("in/slots/part_", first, count) + ") f LEFT JOIN 'in/activity.parquet' a USING (market) LEFT JOIN ends e USING (market)";
}

void count_slot(Census& c, bool first, bool jump, double change) {
    ++c.slots;
    c.first += first;
    c.jumps += jump;
    c.unchanged += !first && !jump && change <= TOLERANCE;
    c.non_jumps += !first && !jump && change > TOLERANCE;
}

struct Study {
    std::vector<MarketPart> parts;
    std::array<Census, 5> census;
    std::map<std::pair<int64_t, int>, Total> batch;

    void read(Duck& db) {
        for (int first = 0; first < 512; first += 16) {
            db.each(slots_query(first, 16), [&](const Rows& r, idx_t i) { read_slot(r, i); });
            keep_batch();
        }
    }

    void read_slot(const Rows& r, idx_t i) {
        const bool jump = r.at<bool>(4, i), first = r.at<bool>(5, i);
        const double change = std::abs(r.at<double>(7, i) - r.at<double>(6, i));
        for (int c : {r.at<int32_t>(1, i), 4}) count_slot(census[c], first, jump, change);
        census[4].wrong_jump += jump != (!first && change >= threshold(r.at<int32_t>(2, i)) - TOLERANCE);
        if (!first && change > TOLERANCE) add_move(make_move(r, i));
    }

    static Move make_move(const Rows& r, idx_t i) {
        const Values v = score(r.at<double>(6, i), r.at<double>(7, i), r.at<int32_t>(8, i));
        const int width = r.at<int32_t>(2, i);
        return {r.at<int64_t>(0, i), {r.at<int32_t>(1, i), width, r.at<int32_t>(3, i), price_bin(v[OLD], width)}, r.at<bool>(4, i), v};
    }

    void add_move(const Move& m) {
        const bool improved = m.values[AFTER] < m.values[BEFORE];
        for (int c : {m.stratum.category, 4}) census[c].disagree += improved != (m.values[WIN] == 1);
        for (int c : {m.stratum.category, 4}) census[c].in_range += !m.jump && m.stratum.bin != NO_JUMP_BIN;
        batch[{m.market, 2 * m.stratum.id() + m.jump}].add(m.values);
    }

    void keep_batch() {
        for (const auto& [key, total] : batch) parts.push_back({key.first, key.second / 2, key.second % 2 == 1, total});
        batch.clear();
    }
};

struct Interval { double value, se; };
struct Comparison { Interval jump, other, difference; int64_t jumps, others, markets, unmatched; };

// Raw means put all moves in one group. Matched means keep the strata and drop those without both kinds.
class Comparer {
    const std::vector<MarketPart>& parts;
    const Metric& metric;
    int category;
    bool matched;
    std::vector<Total> jump = std::vector<Total>(STRATA), other = std::vector<Total>(STRATA);
    int64_t jumps = 0, others = 0, markets = 0, unmatched = 0;
    double jump_mean = 0, other_mean = 0;
    std::array<double, 3> squares{};

    bool selected(const MarketPart& p) const { return category == 4 || category_of(p.stratum) == category; }
    int group(const MarketPart& p) const { return matched ? p.stratum : 0; }
    bool supported(int g) const { return jump[g].n > 0 && other[g].n > 0; }

    void total_groups() {
        for (const auto& p : parts)
            if (selected(p)) (p.jump ? jump : other)[group(p)].add(p.total);
        for (int g = 0; g < STRATA; ++g) count_group(g);
    }

    void count_group(int g) {
        if (!supported(g)) { unmatched += jump[g].n; return; }
        jumps += jump[g].n;
        others += other[g].n;
        jump_mean += jump[g].of(metric);
        other_mean += jump[g].n * other[g].mean(metric);
    }

    // Each market's effect on the two means. Jump counts also set the weights of the other moves.
    std::array<double, 2> influence(const MarketPart& p) const {
        const int g = group(p);
        const double centre = other[g].mean(metric), share = double(jump[g].n) / jumps;
        if (!p.jump) return {0, share * (p.total.of(metric) - p.total.n * centre) / other[g].n};
        return {(p.total.of(metric) - p.total.n * jump_mean) / jumps, p.total.n * (centre - other_mean) / jumps};
    }

    void close_market(std::array<double, 2>& u) {
        const std::array<double, 3> effect = {u[0], u[1], u[0] - u[1]};
        for (int k = 0; k < 3; ++k) squares[k] += effect[k] * effect[k];
        ++markets;
        u = {0, 0};
    }

    // Parts of one market are next to each other, because every batch was written in market order.
    void sum_influences() {
        std::array<double, 2> u{};
        int64_t current = -1;
        for (const auto& p : parts)
            if (selected(p) && supported(group(p))) add_influence(p, u, current);
        close_market(u);
    }

    void add_influence(const MarketPart& p, std::array<double, 2>& u, int64_t& current) {
        if (current >= 0 && current != p.market) close_market(u);
        current = p.market;
        const auto effect = influence(p);
        u[0] += effect[0];
        u[1] += effect[1];
    }

    double error(int k) const { return std::sqrt(squares[k] * markets / (markets - 1)); }

public:
    Comparer(const std::vector<MarketPart>& p, const Metric& m, int c, bool match) : parts(p), metric(m), category(c), matched(match) {}

    Comparison run() {
        total_groups();
        jump_mean /= jumps;
        other_mean /= jumps;
        sum_influences();
        return {{jump_mean, error(0)}, {other_mean, error(1)}, {jump_mean - other_mean, error(2)}, jumps, others, markets, unmatched};
    }
};

std::ostream& operator<<(std::ostream& out, const Interval& i) {
    return out << i.value << ',' << i.value - Z95 * i.se << ',' << i.value + Z95 * i.se;
}

void write_comparison(std::ostream& out, const Study& study, int category, bool matched) {
    for (const Metric& m : METRICS) {
        const Comparison c = Comparer(study.parts, m, category, matched).run();
        out << '"' << CATEGORY[category] << "\"," << (matched ? "matched" : "raw") << ',' << m.name << ',' << c.jump << ','
            << c.other << ',' << c.difference << ',' << c.jumps << ',' << c.others << ',' << c.markets << ',' << c.unmatched << '\n';
    }
}

void write_comparisons(const Study& study) {
    std::ofstream out("results/brier_comparison.csv");
    out << std::setprecision(12) << "category,comparison,metric,jump,jump_low95,jump_high95,non_jump,non_jump_low95,non_jump_high95,"
        << "difference,difference_low95,difference_high95,jumps,non_jumps,markets,jumps_without_match\n";
    for (int category : {4, 0, 1, 2, 3})
        for (bool matched : {false, true}) write_comparison(out, study, category, matched);
}

void write_census(const Study& study) {
    std::ofstream out("results/brier_census.csv");
    out << "category,slots,first_slots,unchanged,jumps,non_jumps,non_jumps_in_jump_price_range,improved_and_win_disagree\n";
    for (int c = 0; c < 5; ++c) {
        const Census& s = study.census[c];
        out << '"' << CATEGORY[c] << "\"," << s.slots << ',' << s.first << ',' << s.unchanged << ',' << s.jumps << ',' << s.non_jumps << ',' << s.in_range << ',' << s.disagree << '\n';
    }
}

void write_stratum(std::ostream& out, int s, const char* kind, const Total& t) {
    const std::array<const char*, 3> width = {"5", "60", "1800"};
    out << '"' << CATEGORY[category_of(s)] << "\"," << width[s / 33 % 3] << ',' << STAGE[s / 11 % 3] << ',' << bin_of(s) * 10 << ',' << kind << ',' << t.n;
    for (double v : t.sum) out << ',' << v;
    out << '\n';
}

void write_strata(const Study& study) {
    std::map<std::pair<int, bool>, Total> totals;
    for (const auto& p : study.parts) totals[{p.stratum, p.jump}].add(p.total);
    std::ofstream out("results/brier_strata.csv");
    out << std::setprecision(15) << "category,slot_seconds,stage,old_price_from_cents,kind,moves,wins,brier_before_sum,brier_after_sum,old_price_sum,new_price_sum\n";
    for (const auto& [key, total] : totals) write_stratum(out, key.first, key.second ? "jump" : "non_jump", total);
}

int main() {
    Duck db;
    db.run("CREATE TABLE ends AS SELECT market, end_date FROM 'in/ends_final.parquet'");
    Study study;
    study.read(db);
    write_census(study);
    write_strata(study);
    write_comparisons(study);
    std::cout << "stored and recomputed jumps differ " << study.census[4].wrong_jump << '\n';
    std::cout << "market parts " << study.parts.size() << '\n';
}
