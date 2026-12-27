// Test A: when a taker reverses, is the maker the same? Test B: how often would that maker appear anyway, given its share of nearby trades?
// Usage: reappearance BUCKET... Writes ab/BUCKET.a.bin and ab/BUCKET.b.bin, plus ab/sample_BUCKET.csv for the 300 check markets.
#include "grid.h"

enum SpecA { Same, NextTradeSame, IsReversal, OrderSame, OrderDifferent, OrderMultiple, OrderShared, FifoVolume, FifoEvents = FifoVolume + 4, nA = FifoEvents + 4 };
const int windows[] = {5, 10, 25, 50}, tolerance[] = {0, 10000, 20000, 50000, 100000, 200000, 1 << 30};
enum { nWin = 4, nTol = 7, nPred = (nWin + 1) * nTol, nB = 2 * nPred + nWin * nTol };  // shares by count, by volume, then by count with a full window

struct Pair { int i, j; };                           // two trades of the same taker, i first
struct Share { double n = 0, own = 0, vol = 0, ownVol = 0; };

struct Analysis {
    const Market& m;
    Grid &a, &b;
    ofstream* log;
    vector<Pair> reversals;
    U dustId;
    Analysis(const Market& market, Grid& ga, Grid& gb, ofstream* out) : m(market), a(ga), b(gb), log(out) {}
    const Fill& f(int i) const { return m.f[i]; }

    void run() {
        equalSizes();
        nextTrades();
        orders();
        fifo();
        expected();
        a.endMarket(m.f->cat);
        b.endMarket(m.f->cat);
    }
    void put(const Place& p, int spec, double x, double o) {
        for (int pop : p.pops) for (int view : p.views) a.add(pop, view, spec, x, o);
    }
    Place place(Pair p) const {
        return Place(f(p.j), f(p.j).q, !nodust(f(p.i)) || !nodust(f(p.j)), timing(f(p.i), f(p.j)));
    }

    // ---------------------------------------------------------------- test A, single trades
    void equalSizes() {
        vector<int> v(m.n);
        iota(v.begin(), v.end(), 0);
        sort(v.begin(), v.end(), [&](int x, int y) { return make_tuple(m.taker[x], f(x).q, x) < make_tuple(m.taker[y], f(y).q, y); });
        for (int k = 1; k < m.n; k++) if (m.taker[v[k - 1]] == m.taker[v[k]] && f(v[k - 1]).q == f(v[k]).q) equalSize({v[k - 1], v[k]});
    }
    void equalSize(Pair p) {
        bool back = f(p.i).up != f(p.j).up;
        put(place(p), IsReversal, 1, back);
        if (!back) return;
        put(place(p), Same, 1, m.maker[p.i] == m.maker[p.j]);
        reversals.push_back(p);
    }
    void nextTrades() {
        vector<int> last(m.wallet.size(), -1);
        for (int j = 0; j < m.n; j++) {
            int i = last[m.taker[j]];
            if (i >= 0 && f(i).up != f(j).up && f(i).q == f(j).q) put(place({i, j}), NextTradeSame, 1, m.maker[i] == m.maker[j]);
            last[m.taker[j]] = j;
        }
    }

    // ---------------------------------------------------------------- test A, whole taker orders (order hashes, from 5 October)
    struct Order { int taker; I q; int first, last; B up; set<int> makers; };
    void orders() {
        map<pair<int, U>, Order> found;
        for (int i = 0; i < m.n; i++) if (f(i).bl >= unsigned(hashblock) && f(i).th) fill(found, i);
        vector<Order*> v;
        for (auto& o : found) v.push_back(&o.second);
        sort(v.begin(), v.end(), [](Order* x, Order* y) { return tie(x->taker, x->q, x->first) < tie(y->taker, y->q, y->first); });
        for (size_t k = 1; k < v.size(); k++) if (v[k - 1]->taker == v[k]->taker && v[k - 1]->q == v[k]->q && v[k - 1]->up != v[k]->up) orderPair(*v[k - 1], *v[k]);
    }
    void fill(map<pair<int, U>, Order>& found, int i) {
        auto& o = found.emplace(make_pair(m.taker[i], f(i).th), Order{m.taker[i], 0, i, i, f(i).up, {}}).first->second;
        o.q += f(i).q, o.last = i;
        o.makers.insert(m.maker[i]);
    }
    void orderPair(const Order& x, const Order& y) {
        bool dusty = m.wallet[x.taker] == dust, shared = false;
        for (int w : x.makers) dusty |= m.wallet[w] == dust, shared |= y.makers.count(w) > 0;
        for (int w : y.makers) dusty |= m.wallet[w] == dust;
        Place p(f(y.first), y.q, dusty, timing(f(x.last), f(y.first)));
        bool one = x.makers.size() == 1 && y.makers.size() == 1;
        put(p, OrderSame, 1, one && shared), put(p, OrderDifferent, 1, one && !shared), put(p, OrderMultiple, 1, !one), put(p, OrderShared, 1, shared);
    }

    // ---------------------------------------------------------------- test A, first in first out
    struct Lot { I q; int other; bool asTaker; };
    struct Book { vector<Lot> lots; size_t head = 0; bool up = false; };
    void fifo() {
        vector<Book> books(m.wallet.size());
        for (int i = 0; i < m.n; i++) if (m.maker[i] != m.taker[i]) {
            trade(books[m.maker[i]], i, m.maker[i], m.taker[i], false, f(i).up);
            trade(books[m.taker[i]], i, m.taker[i], m.maker[i], true, !f(i).up);
        }
    }
    void trade(Book& b, int i, int owner, int other, bool asTaker, bool up) {
        I left = f(i).q;
        if (b.up != up && b.head < b.lots.size()) left = closeLots(b, i, owner, other, asTaker);
        if (!left) return;
        if (b.head == b.lots.size()) b.lots.clear(), b.head = 0;
        b.up = up;
        b.lots.push_back({left, other, asTaker});
    }
    I closeLots(Book& b, int i, int owner, int other, bool asTaker) {
        I left = f(i).q, closed[2] = {}, same[2] = {};
        bool dusty = m.wallet[owner] == dust || m.wallet[other] == dust;
        for (; left && b.head < b.lots.size(); b.head += !b.lots[b.head].q) {
            Lot& l = b.lots[b.head];
            I part = min(left, l.q);
            left -= part, l.q -= part, closed[l.asTaker] += part, same[l.asTaker] += l.other == other ? part : 0;
            dusty |= m.wallet[l.other] == dust;
        }
        Place p(f(i), f(i).q, dusty, -1);
        for (int r = 0; r < 2; r++) if (closed[r]) fifoResult(p, 2 * asTaker + r, closed[r], same[r]);
        return left;
    }
    void fifoResult(const Place& p, int roles, I closed, I same) {
        put(p, FifoVolume + roles, closed / 1e6, same / 1e6);
        put(p, FifoEvents + roles, 1, double(same) / closed);
    }

    // ---------------------------------------------------------------- test B
    vector<int> side[2], rank;
    vector<pair<int, int>> range[2];                 // lowest and highest price in each run of 64 trades
    void expected() {
        if (reversals.empty()) return;
        index();
        sort(reversals.begin(), reversals.end(), [&](Pair x, Pair y) { return make_tuple(m.taker[x.i], m.maker[x.i], x.j) < make_tuple(m.taker[y.i], m.maker[y.i], y.j); });
        for (size_t k = 0, e; k < reversals.size(); k = e) {
            for (e = k; e < reversals.size() && m.taker[reversals[e].i] == m.taker[reversals[k].i] && m.maker[reversals[e].i] == m.maker[reversals[k].i];) e++;
            walletPair(k, e);
        }
    }
    void index() {
        rank.resize(m.n);
        for (int i = 0; i < m.n; i++) {
            auto& s = side[f(i).up]; auto& r = range[f(i).up];
            if (s.size() % 64 == 0) r.push_back({1 << 30, -1});
            rank[i] = s.size(), s.push_back(i);
            r.back() = {min(r.back().first, px(f(i))), max(r.back().second, px(f(i)))};
        }
    }
    // Every reversal counts once. In the last view, every pair of wallets counts once instead.
    void walletPair(size_t from, size_t to) {
        vector<double> v(nB * 3), sums[nPops];
        double same[nPops][2] = {};
        for (auto& s : sums) s.assign(nB * 3, 0);
        for (size_t k = from; k < to; k++) {
            Pair r = reversals[k];
            Place p = place(r);
            predict(r, v);
            bool again = m.maker[r.i] == m.maker[r.j];
            for (int pop : p.pops) {
                for (int view : p.views) b.add(pop, view, v);
                for (int s = 0; s < nB * 3; s++) sums[pop][s] += v[s];
                same[pop][0]++, same[pop][1] += again;
            }
            if (log) write(r, again, v);
        }
        for (int pop = 0; pop < nPops; pop++) if (same[pop][0]) perPair(pop, sums[pop], same[pop]);
    }
    void perPair(int pop, vector<double>& s, double* same) {
        a.add(pop, vPair, Same, 1, same[1] / same[0]);
        for (int k = 0; k < nB; k++) if (s[3 * k]) s[3 * k + 1] /= s[3 * k], s[3 * k + 2] /= s[3 * k], s[3 * k] = 1;
        b.add(pop, vPair, s);
    }
    void predict(Pair r, vector<double>& v) {
        fill_n(v.begin(), v.size(), 0.);
        bool again = m.maker[r.i] == m.maker[r.j];
        before(r, again, v);
        sameSlot(r, again, v);
    }
    void put(vector<double>& v, int spec, bool again, double own, double all) {
        v[3 * spec] = 1, v[3 * spec + 1] = again, v[3 * spec + 2] = own / all;
    }
    void store(vector<double>& v, int window, int tol, bool again, const Share& s) {
        int k = window * nTol + tol;
        if (!s.n) return;
        put(v, k, again, s.own, s.n);
        put(v, nPred + k, again, s.ownVol, s.vol);
        if (window < nWin && s.n == windows[window]) put(v, 2 * nPred + k, again, s.own, s.n);
    }
    void count(Share& s, int i, int maker) const {
        bool own = m.maker[i] == maker;
        s.n++, s.own += own, s.vol += f(i).q, s.ownVol += own ? f(i).q : 0;
    }
    // Go back from the closing trade, over trades on the same side by other takers, until each price range has 50 of them.
    void before(Pair r, bool again, vector<double>& v) {
        auto& s = side[f(r.j).up]; auto& blocks = range[f(r.j).up];
        Share share[nTol];
        int price = px(f(r.j)), open = nTol, w[nTol] = {};
        for (int k = rank[r.j] - 1; k >= 0 && open; k--) {
            if (k % 64 == 63 && (blocks[k / 64].first > price + tolerance[open - 1] || blocks[k / 64].second < price - tolerance[open - 1])) { k -= 63; continue; }
            if (m.taker[s[k]] == m.taker[r.j]) continue;
            int gap = abs(px(f(s[k])) - price);
            for (int t = open - 1; t >= 0 && gap <= tolerance[t]; t--) {
                count(share[t], s[k], m.maker[r.i]);
                if (share[t].n == windows[w[t]]) store(v, w[t]++, t, again, share[t]);
            }
            while (open && w[open - 1] == nWin) open--;
        }
        for (int t = 0; t < nTol; t++) for (; w[t] < nWin; w[t]++) store(v, w[t], t, again, share[t]);
    }
    void sameSlot(Pair r, bool again, vector<double>& v) {
        auto& s = side[f(r.j).up];
        Share share[nTol];
        int from = rank[r.j], to = from;
        while (from > 0 && f(s[from - 1]).end == f(r.j).end) from--;
        while (to < int(s.size()) && f(s[to]).end == f(r.j).end) to++;
        for (int k = from; k < to; k++) if (m.taker[s[k]] != m.taker[r.j])
            for (int t = nTol - 1; t >= 0 && abs(px(f(s[k])) - px(f(r.j))) <= tolerance[t]; t--) count(share[t], s[k], m.maker[r.i]);
        for (int t = 0; t < nTol; t++) store(v, nWin, t, again, share[t]);
    }
    void write(Pair r, bool again, const vector<double>& v) {
        *log << m.f->market << ',' << r.i << ',' << r.j << ',' << again;
        for (int k = 0; k < nB; k++) *log << ',' << (v[3 * k] ? v[3 * k + 2] : -1);
        *log << '\n';
    }
};

void bucket(const string& name, const set<int>& sample) {
    double start = omp_get_wtime();
    auto f = readbin<Fill>((name == "sample" ? "" : "../clean/") + name + ".bin");
    auto list = markets(f);
    sort(list.begin(), list.end(), [](pair<int, int> x, pair<int, int> y) { return x.second - x.first > y.second - y.first; });
    ofstream log("ab/sample_" + name + ".csv");
    vector<Grid> a(7, Grid(nA)), b(7, Grid(nB));
    #pragma omp parallel for schedule(dynamic, 1) num_threads(7)
    for (int i = 0; i < int(list.size()); i++) {
        Market m(&f[list[i].first], list[i].second - list[i].first);
        int t = omp_get_thread_num();
        if (!sample.count(m.f->market)) Analysis(m, a[t], b[t], nullptr).run();
        else {
            #pragma omp critical
            Analysis(m, a[t], b[t], &log).run();
        }
    }
    for (int t = 1; t < 7; t++) {
        for (size_t k = 0; k < a[0].total.size(); k++) a[0].total[k].add(a[t].total[k]);
        for (size_t k = 0; k < b[0].total.size(); k++) b[0].total[k].add(b[t].total[k]);
    }
    savebin(a[0].total, "ab/" + name + ".a.bin");
    savebin(b[0].total, "ab/" + name + ".b.bin");
    printf("%s %zu markets %zu trades %.0f s\n", name.c_str(), list.size(), f.size(), omp_get_wtime() - start);
    fflush(stdout);
}
int main(int argc, char** argv) {
    fs::create_directories("ab");
    auto sample = samplemarkets();
    for (int k = 1; k < argc; k++) if (!fs::exists("ab/" + string(argv[k]) + ".b.bin")) bucket(argv[k], sample);
}
