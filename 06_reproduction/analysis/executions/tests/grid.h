// Sums for tests A and B, kept per market first so that confidence intervals can treat each market as one cluster.
#pragma once
#include "market.h"

enum { nPops = 5, nBins = 12, vTotal = 0, vNoJump, vAdjacent, vGap, vJump, vBefore, vAt, vAfter, vHash, vBin, vPair = vBin + nBins, nViews };
const int binEdge[] = {1, 2, 5, 10, 30, 60, 300, 3600, 86400};

// x: weight of the comparisons, o: observed same maker, e: expected same maker
struct Acc {
    double markets, x, o, e, xx, xo, xe, oo, oe, ee, ro, re, roo, roe, ree;
    void add(const double* v) {
        double x1 = v[0], o1 = v[1], e1 = v[2], a = o1 / x1, b = e1 / x1;
        const double w[] = {1, x1, o1, e1, x1 * x1, x1 * o1, x1 * e1, o1 * o1, o1 * e1, e1 * e1, a, b, a * a, a * b, b * b};
        for (int k = 0; k < 15; k++) (&markets)[k] += w[k];
    }
    void add(const Acc& a) { for (int k = 0; k < 15; k++) (&markets)[k] += (&a.markets)[k]; }
};

struct Grid {
    int specs;
    vector<double> now;                              // current market: population, view, spec, (x, o, e)
    vector<char> used;
    vector<Acc> total;                               // category, population, view, spec
    Grid(int s) : specs(s), now(nPops * nViews * s * 3), used(nPops * nViews), total(5 * nPops * nViews * s) {}
    double* block(int pop, int view) { used[pop * nViews + view] = 1; return &now[(pop * nViews + view) * specs * 3]; }
    void add(int pop, int view, const vector<double>& v) {
        double* b = block(pop, view);
        for (size_t k = 0; k < v.size(); k++) b[k] += v[k];
    }
    void add(int pop, int view, int spec, double x, double o) {
        double* b = block(pop, view) + spec * 3;
        b[0] += x, b[1] += o;
    }
    void endMarket(int cat) {
        for (int c = 0; c < nPops * nViews; c++) if (used[c]) flush(cat, c);
    }
    void flush(int cat, int c) {
        double* b = &now[c * specs * 3];
        for (int s = 0; s < specs; s++) if (b[3 * s] > 0) total[((cat - 1) * nPops * nViews + c) * specs + s].add(b + 3 * s);
        fill(b, b + specs * 3, 0.);
        used[c] = 0;
    }
};

// Which populations and views one comparison belongs to. The closing trade sets the slot, jump type and timing.
struct Place {
    vector<int> pops, views;
    Place(const Fill& closing, I q, bool dusty, int bin) : pops{0}, views{vTotal, vNoJump + closing.jump} {
        if (q != 20000) pops.push_back(1);
        if (!dusty) pops.push_back(2);
        if (q == 5000000) pops.push_back(3);
        if (q == 10000000) pops.push_back(4);
        if (closing.jump) views.push_back(vJump);
        if (phase(closing) < 3) views.push_back(vBefore + phase(closing));
        if (closing.bl >= unsigned(hashblock)) views.push_back(vHash);
        if (bin >= 0) views.push_back(vBin + bin);
    }
};
// 0 same transaction, 1 same block, 2..10 up to 1 s ... 1 day, 11 longer
inline int timing(const Fill& a, const Fill& b) {
    if (a.tx && a.tx == b.tx) return 0;
    if (a.bl == b.bl) return 1;
    return 2 + (lower_bound(binEdge, binEdge + 9, max(0, b.ts - a.ts)) - binEdge);
}
