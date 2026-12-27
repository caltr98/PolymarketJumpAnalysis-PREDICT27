// Test C. Usage: counterfactual DRAWS BUCKET... Writes c/BUCKET.bin: observed Counts, then DRAWS Counts for each of the three rules.
#include "counts.h"
#include "shuffle.h"
const U seed = 20261225;
int draws;
struct Task { pair<int, int> market; int from, to; };  // copies from..to-1, where copy 0 is the observed data
struct Coverage { I trades = 0, movable[nRules] = {}, kept[nRules] = {}, offTick = 0, artificial = 0; };

struct Worker {
    vector<Counts> sum;
    Coverage cover;
    Detector detector;
    vector<Leg> legs;
    vector<int> makers;
    vector<B> observed;
    Worker() : sum(1 + nRules * draws) {}
    void run(const vector<Fill>& f, const Task& t) {
        Market m(&f[t.market.first], t.market.second - t.market.first);
        observed = detect(m, m.maker);
        if (t.from == 0) original(m);
        for (int rule = 0; rule < nRules; rule++) shuffled(m, Rule(rule), t);
    }
    const vector<B>& detect(const Market& m, const vector<int>& who) {
        m.legs(who, legs);
        return detector.run(legs, m.wallet.size());
    }
    void original(const Market& m) {
        Tally(m, sum[0]).read(observed, m.maker);
        cover.trades += m.n;
        for (int i = 0; i < m.n; i++) cover.offTick += px(m.f[i]) % 1000 != 0;
    }
    void shuffled(const Market& m, Rule rule, const Task& t) {
        int first = 1 + rule * draws, from = max(t.from, first), to = min(t.to, first + draws);
        if (from >= to) return;
        Shuffler s(m, rule);
        if (from == first) cover.movable[rule] += s.movable();
        for (int copy = from; copy < to; copy++) one(m, s, copy, copy - first, rule);
        cover.kept[rule] += s.kept;
    }
    void one(const Market& m, Shuffler& s, int copy, int draw, Rule rule) {
        Random r{seed + draw + (U(rule + 1) << 40) + U(m.f->market) * 0xd6e8feb86659fd93ULL};
        s.draw(makers, r);
        for (int i = 0; i < m.n; i++) cover.artificial += makers[i] == m.taker[i] && m.maker[i] != m.taker[i];
        Tally(m, sum[copy]).read(s.sets.empty() ? observed : detect(m, makers), makers);
    }
};
// Large markets are split by copy so that no thread waits for one of them.
vector<Task> plan(const vector<Fill>& f) {
    vector<Task> v;
    int copies = 1 + nRules * draws;
    for (auto& m : markets(f)) {
        int step = max<I>(1, min<I>(copies, 3000000 / (m.second - m.first) + 1));
        for (int from = 0; from < copies; from += step) v.push_back({m, from, min(copies, from + step)});
    }
    sort(v.begin(), v.end(), [](const Task& a, const Task& b) { return I(a.market.second - a.market.first) * (a.to - a.from) > I(b.market.second - b.market.first) * (b.to - b.from); });
    return v;
}
void bucket(const string& name) {
    double start = omp_get_wtime();
    auto f = readbin<Fill>("../clean/" + name + ".bin");
    auto tasks = plan(f);
    vector<Worker> workers(7);
    #pragma omp parallel for schedule(dynamic, 1) num_threads(7)
    for (int i = 0; i < int(tasks.size()); i++) workers[omp_get_thread_num()].run(f, tasks[i]);
    for (int w = 1; w < 7; w++) for (size_t k = 0; k < workers[0].sum.size(); k++) workers[0].sum[k].add(workers[w].sum[k]);
    savebin(workers[0].sum, "c/" + name + ".bin");
    Coverage c;
    for (auto& w : workers) for (size_t k = 0; k < sizeof(c) / sizeof(I); k++) ((I*)&c)[k] += ((I*)&w.cover)[k];
    printf("%s,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%.0f\n", name.c_str(), c.trades, c.movable[0], c.movable[1], c.movable[2], c.kept[0], c.kept[1], c.kept[2], c.offTick, c.artificial, omp_get_wtime() - start);
    fflush(stdout);
}
int main(int argc, char** argv) {
    draws = atoi(argv[1]);
    fs::create_directories("c");
    puts("bucket,trades,movable_same_price,movable_same_size,movable_same_side,sets_kept_1,sets_kept_2,sets_kept_3,price_off_tenth_cent,new_self_trades,seconds");
    for (int k = 2; k < argc; k++) if (!fs::exists("c/" + string(argv[k]) + ".bin")) bucket(argv[k]);
}
