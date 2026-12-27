// Circular-return membership for one market, on the CPU. Same rules as the paper's detector (circular_trading/METHOD.md):
// two-wallet returns, split returns and time-ordered triangles, under exact closure and under the 1% rule.
#pragma once
#include "../records.h"

enum Mark : B { PairExact = 1, PairNear = 2, SplitExact = 4, SplitNear = 8, TriExact = 16, TriNear = 32, SelfTrade = 64, Reversal = 128 };
const B AnyExact = PairExact | SplitExact | TriExact | SelfTrade;

// Directional exposure moves from wallet x to wallet y. Legs are stored in blockchain order.
struct Leg { I q; int x, y; B kind; };
struct Span { int from, to; };                       // positions in `order`
struct Edge { int x, y; Span legs; };                // all legs x -> y, sorted by quantity, then by time

struct Detector {
    const vector<Leg>* legs;
    vector<B> mark;
    vector<int> order, outStart, inStart, inEdges;
    vector<Edge> edges;
    struct Key { U edge; I q; int i; };
    vector<Key> keys;
    int wallets;

    I q(int p) const { return (*legs)[order[p]].q; }
    B kind(int p) const { return (*legs)[order[p]].kind; }
    B& marked(int p) { return mark[order[p]]; }

    const vector<B>& run(const vector<Leg>& input, int walletCount) {
        legs = &input;
        wallets = walletCount;
        mark.assign(input.size(), 0);
        buildEdges();
        for (auto& e : edges) if (e.x < e.y) bothWays(e);
        triangles();
        return mark;
    }

    // ---------------------------------------------------------------- index
    void buildEdges() {
        sortLegs();
        edges.clear();
        for (int p = 0; p < int(order.size()); p++) addToEdge(p);
        indexEdges();
    }
    void sortLegs() {
        keys.clear();
        for (int i = 0; i < int(legs->size()); i++) addKey(i, (*legs)[i]);
        sort(keys.begin(), keys.end(), [](const Key& a, const Key& b) { return tie(a.edge, a.q, a.i) < tie(b.edge, b.q, b.i); });
        order.resize(keys.size());
        for (size_t p = 0; p < keys.size(); p++) order[p] = keys[p].i;
    }
    void addKey(int i, const Leg& l) {
        if (l.x == l.y) mark[i] = SelfTrade;
        else keys.push_back({U(l.x) << 32 | unsigned(l.y), l.q, i});
    }
    void addToEdge(int p) {
        const Leg& l = (*legs)[order[p]];
        if (edges.empty() || edges.back().x != l.x || edges.back().y != l.y) edges.push_back({l.x, l.y, {p, p}});
        edges.back().legs.to = p + 1;
    }
    void indexEdges() {
        outStart.assign(wallets + 1, 0);
        inStart.assign(wallets + 1, 0);
        for (auto& e : edges) outStart[e.x + 1]++, inStart[e.y + 1]++;
        partial_sum(outStart.begin(), outStart.end(), outStart.begin());
        partial_sum(inStart.begin(), inStart.end(), inStart.begin());
        fillIncoming();
    }
    void fillIncoming() {
        inEdges.resize(edges.size());
        vector<int> next(inStart.begin(), inStart.end() - 1);
        for (int e = 0; e < int(edges.size()); e++) inEdges[next[edges[e].y]++] = e;
    }
    const Edge* find(int x, int y) const {
        auto from = edges.begin() + outStart[x], to = edges.begin() + outStart[x + 1];
        auto e = lower_bound(from, to, y, [](const Edge& a, int b) { return a.y < b; });
        return e != to && e->y == y ? &*e : nullptr;
    }
    int firstAtLeast(Span s, I value) const {
        while (s.from < s.to) {
            int mid = (s.from + s.to) / 2;
            if (q(mid) < value) s.from = mid + 1; else s.to = mid;
        }
        return s.from;
    }

    // ---------------------------------------------------------------- two wallets
    void bothWays(const Edge& e) {
        auto back = find(e.y, e.x);
        if (!back) return;
        pairReturns(e.legs, back->legs);
        pairReturns(back->legs, e.legs);
        successive(e.legs, back->legs);
        splitReturns(e.legs, back->legs);
        splitReturns(back->legs, e.legs);
    }
    void pairReturns(Span own, Span other) {
        for (int p = own.from; p < own.to; p++) {
            Iv w = tol_pair(q(p));
            int near = firstAtLeast(other, w.lo), same = firstAtLeast(other, q(p));
            if (near < other.to && q(near) <= w.hi) marked(p) |= PairNear;
            if (same < other.to && q(same) == q(p)) marked(p) |= PairExact;
        }
    }
    // The next equal-size trade of the same two wallets goes the other way.
    void successive(Span a, Span b) {
        int last = -1;
        I size = -1;
        while (a.from < a.to || b.from < b.to) {
            bool first = b.from == b.to || (a.from < a.to && make_pair(q(a.from), order[a.from]) < make_pair(q(b.from), order[b.from]));
            int p = first ? a.from++ : b.from++;
            if (q(p) == size && last != first) marked(p) |= Reversal;
            size = q(p), last = first;
        }
    }

    // One trade of size s against two trades d1 + d2 the other way. Quantities repeat a lot, so we loop over distinct ones.
    struct Size { I q; int from, to; };
    vector<Size> single, half;
    void distinct(Span s, vector<Size>& v) {
        v.clear();
        for (int p = s.from; p < s.to; p++) {
            if (v.empty() || v.back().q != q(p)) v.push_back({q(p), p, p});
            v.back().to = p + 1;
        }
    }
    void splitReturns(Span ones, Span pairs) {
        if (pairs.to - pairs.from < 2) return;
        distinct(ones, single);
        distinct(pairs, half);
        for (B rule : {SplitExact, SplitNear}) splitRule(rule);
    }
    void splitRule(B rule) {
        for (auto& s : single) if (!has(s, rule)) for (auto& d : half) if (d.q < s.q + s.q / 100 + 1 && trySplit(s, d, rule)) break;
        for (auto& d : half) if (!has(d, rule)) for (auto s = single.rbegin(); s != single.rend() && s->q >= d.q; ++s) if (trySplit(*s, d, rule)) break;
    }
    bool has(const Size& s, B rule) { return marked(s.from) & rule; }
    void set(const Size& s, B rule) { for (int p = s.from; p < s.to; p++) marked(p) |= rule; }
    bool trySplit(const Size& s, const Size& d, B rule) {
        auto other = rule == SplitExact ? otherHalf(d, {s.q - d.q, s.q - d.q}, {1, 0}) : nearHalf(s, d);
        if (!other) return false;
        set(s, rule);
        set(d, rule);
        return true;
    }
    // Neither half may already return the single trade on its own: that would be a two-trade return.
    const Size* nearHalf(const Size& s, const Size& d) {
        if (closes_pair(d.q, s.q)) return nullptr;
        // 300 |d1 + d2 - s| <= d1 + d2 + s
        Iv sum{ceil_div(299 * s.q, 301), floor_div(301 * s.q, 299)};
        return otherHalf(d, {sum.lo - d.q, sum.hi - d.q}, tol_pair(s.q));
    }
    const Size* otherHalf(const Size& d, Iv want, Iv barred) {
        auto h = lower_bound(half.begin(), half.end(), max64(want.lo, 1), [](const Size& a, I b) { return a.q < b; });
        for (; h != half.end() && h->q <= want.hi; ++h)
            if ((h->q < barred.lo || h->q > barred.hi) && (h->q != d.q || d.to - d.from > 1)) return &*h;
        return nullptr;
    }

    // ---------------------------------------------------------------- three wallets
    // A valid triangle follows one token through three wallets in time order: transfer, transfer, transfer, or mint, transfer, merge.
    // For the second outcome token the exposure moves against the token, so the same search runs with x and y swapped.
    void triangles() {
        for (auto& e : edges) {
            if (hasKind(e.legs, T1)) middle(e.x, e.y, e.legs, T1);
            if (hasKind(e.legs, T2)) middle(e.y, e.x, e.legs, T2);
        }
    }
    bool hasKind(Span s, B k) const {
        for (int p = s.from; p < s.to; p++) if (kind(p) == k) return true;
        return false;
    }
    int before(int w, B token) const { return token == T1 ? inStart[w + 1] - inStart[w] : outStart[w + 1] - outStart[w]; }
    int after(int w, B token) const { return token == T1 ? outStart[w + 1] - outStart[w] : inStart[w + 1] - inStart[w]; }
    const Edge* flow(int a, int b, B token) const { return token == T1 ? find(a, b) : find(b, a); }
    // Token moves w1 -> w2 in the middle trade. The third wallet gave to w1 before and receives from w2 afterwards.
    void middle(int w1, int w2, Span mid, B token) {
        bool fromFirst = before(w1, token) <= after(w2, token);
        int hub = fromFirst ? w1 : w2;
        bool incoming = fromFirst == (token == T1);
        int from = incoming ? inStart[hub] : outStart[hub], to = incoming ? inStart[hub + 1] : outStart[hub + 1];
        for (int k = from; k < to; k++) third(incoming ? edges[inEdges[k]] : edges[k], hub, fromFirst, w1, w2, mid, token);
    }
    void third(const Edge& known, int hub, bool fromFirst, int w1, int w2, Span mid, B token) {
        int w3 = known.x == hub ? known.y : known.x;
        if (w3 == w1 || w3 == w2) return;
        auto missing = fromFirst ? flow(w2, w3, token) : flow(w3, w1, token);
        if (missing) chain(fromFirst ? known.legs : missing->legs, mid, fromFirst ? missing->legs : known.legs, token);
    }
    void chain(Span first, Span mid, Span last, B token) {
        for (int b = mid.from; b < mid.to; b++) if (kind(b) == token) {
            Iv w = tri_window(q(b));
            for (int a = firstAtLeast(first, w.lo); a < first.to && q(a) <= w.hi; a++)
                if (order[a] < order[b] && (kind(a) == token || kind(a) == MINT)) close(a, b, last, kind(a) == MINT ? B(MERGE) : token);
        }
    }
    void close(int a, int b, Span last, B wanted) {
        Iv w = tol_triangle(q(a), q(b));
        for (int c = firstAtLeast(last, w.lo); c < last.to && q(c) <= w.hi; c++)
            if (order[c] > order[b] && kind(c) == wanted) markThree(a, b, c);
    }
    void markThree(int a, int b, int c) {
        B m = TriNear | (q(a) == q(b) && q(b) == q(c) ? TriExact : 0);
        for (int p : {a, b, c}) marked(p) |= m;
    }
};
