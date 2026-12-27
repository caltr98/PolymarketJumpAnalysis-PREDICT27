// What we count in the observed data and in every shuffled copy. One cell = category x slot type x timing x size x dominant wallet.
#pragma once
#include "market.h"

enum { nCat = 5, nJump = 3, nPhase = 4, nSize = 4, nDust = 2, nCells = nCat * nJump * nPhase * nSize * nDust, nSlotCells = nCat * nJump * nPhase };
enum Metric { All, Near, Exact, NearPair, ExactPair, NearSplit, ExactSplit, NearTri, ExactTri, Back, Moved, nMetrics };
enum Subset { Every, NoSmall, NoDust, Five, Ten, nSubsets };

struct Counts {
    I cell[nCells][nMetrics];
    I slot[nSlotCells][nSubsets][3];                 // slots, slots with a 1% return, slots with an exact return
    I markets[nCat];
    double marketShare[nCat][2];                     // sum over markets of the share of trades in returns
    void add(const Counts& o) {
        for (int i = 0; i < nCells * nMetrics; i++) cell[0][i] += o.cell[0][i];
        for (int i = 0; i < nSlotCells * nSubsets * 3; i++) slot[0][0][i] += o.slot[0][0][i];
        for (int c = 0; c < nCat; c++) markets[c] += o.markets[c], marketShare[c][0] += o.marketShare[c][0], marketShare[c][1] += o.marketShare[c][1];
    }
};
inline int slotCell(const Fill& f) { return ((f.cat - 1) * nJump + f.jump) * nPhase + phase(f); }
inline int sizeClass(I q) { return q == 20000 ? 0 : q == 5000000 ? 1 : q == 10000000 ? 2 : 3; }

struct Tally {
    const Market& m;
    Counts& c;
    int dustWallet;
    I members[2] = {};
    unsigned seen = 0, near = 0, exact = 0;          // one bit per subset, for the slot being read
    Tally(const Market& market, Counts& counts) : m(market), c(counts) {
        dustWallet = m.number(dust);
        if (dustWallet == int(m.wallet.size()) || m.wallet[dustWallet] != dust) dustWallet = -1;
    }
    void read(const vector<B>& marks, const vector<int>& makers) {
        for (int i = 0; i < m.n; i++) {
            trade(i, marks[i], makers[i]);
            if (i + 1 == m.n || m.f[i + 1].end != m.f[i].end) endSlot(m.f[i]);
        }
        endMarket();
    }
    void trade(int i, B mark, int maker) {
        int size = sizeClass(m.f[i].q);
        bool dusty = maker == dustWallet || m.taker[i] == dustWallet;
        count(c.cell[(slotCell(m.f[i]) * nSize + size) * nDust + dusty], mark, maker != m.maker[i]);
        remember(1u << Every | (size != 0) << NoSmall | !dusty << NoDust | (size == 1) << Five | (size == 2) << Ten, mark);
    }
    void count(I* v, B k, bool moved) {
        const B parts[] = {127, AnyExact, PairNear | PairExact, PairExact, SplitNear | SplitExact, SplitExact, TriNear | TriExact, TriExact, Reversal};
        v[All]++;
        for (int p = 0; p < 9; p++) v[Near + p] += (k & parts[p]) != 0;
        v[Moved] += moved;
    }
    void remember(unsigned subsets, B mark) {
        seen |= subsets;
        if (mark & 127) near |= subsets, members[0]++;
        if (mark & AnyExact) exact |= subsets, members[1]++;
    }
    void endSlot(const Fill& f) {
        auto& s = c.slot[slotCell(f)];
        for (int k = 0; k < nSubsets; k++) s[k][0] += seen >> k & 1, s[k][1] += near >> k & 1, s[k][2] += exact >> k & 1;
        seen = near = exact = 0;
    }
    void endMarket() {
        int cat = m.f->cat - 1;
        c.markets[cat]++;
        for (int r = 0; r < 2; r++) c.marketShare[cat][r] += double(members[r]) / m.n;
    }
};
