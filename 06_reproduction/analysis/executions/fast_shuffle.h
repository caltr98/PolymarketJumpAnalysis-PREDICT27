// Test C: exchange makers among comparable trades and leave everything else in place.
#pragma once
#include "tests/market.h"

struct Random {                                      // splitmix64
    U s;
    U next() { U z = (s += 0x9e3779b97f4a7c15ULL); z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL; z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL; return z ^ (z >> 31); }
    int below(int n) { return int((__uint128_t(next()) * n) >> 64); }
};
enum Rule { SamePrice, SameSize, SameSide, nRules };  // size and price fixed, size fixed, neither fixed

struct Shuffler {
    const Market& m;
    vector<int> order;                               // trades, grouped into sets of comparable trades
    vector<pair<int, int>> sets;                     // only sets with at least two different makers
    I kept = 0;                                      // sets left as observed because no valid exchange was found
    Shuffler(const Market& market, Rule rule) : m(market) {
        vector<array<I, 4>> key(m.n);
        for (int i = 0; i < m.n; i++) key[i] = {m.f[i].end, m.f[i].up, rule < SameSide ? m.f[i].q : 0, rule < SameSize ? px(m.f[i]) : 0};
        for (int i = 0; i < m.n; i++) if (m.maker[i] != m.taker[i]) order.push_back(i);
        sort(order.begin(), order.end(), [&](int a, int b) { return tie(key[a], a) < tie(key[b], b); });
        for (int a = 0, b; a < int(order.size()); a = b) {
            for (b = a; b < int(order.size()) && key[order[a]] == key[order[b]];) b++;
            addSet(a, b);
        }
    }
    void addSet(int a, int b) {
        for (int k = a + 1; k < b; k++) if (m.maker[order[k]] != m.maker[order[a]]) return sets.push_back({a, b});
    }
    int movable() const {
        int n = 0;
        for (auto& s : sets) n += s.second - s.first;
        return n;
    }
    void draw(vector<int>& makers, Random& r) {
        makers = m.maker;
        for (auto& s : sets) one(makers, s.first, s.second, r);
    }
    bool selfTrade(const vector<int>& makers, int k) const { return makers[order[k]] == m.taker[order[k]]; }
    int conflicts(const vector<int>& makers, int a, int b) const {
        int n = 0;
        for (int k = a; k < b; k++) n += selfTrade(makers, k);
        return n;
    }
    // Shuffle again until nobody trades with themselves. After 20 attempts, repair the last shuffle by swapping.
    void one(vector<int>& makers, int a, int b, Random& r) {
        for (int attempt = 0; attempt < 20; attempt++) {
            for (int k = b - 1; k > a; k--) swap(makers[order[k]], makers[order[a + r.below(k - a + 1)]]);
            if (!conflicts(makers, a, b)) return;
        }
        allowed.clear();
        for (int k = a; k < b; k++) if (selfTrade(makers, k) && !repair(makers, a, b, k, r)) return restore(makers, a, b);
    }
    // Same first valid swap as shuffle.h, using a circular successor lookup.
    map<int,set<int>> allowed;
    bool ok(const vector<int>& makers,int w,int j){
        return makers[order[j]]!=w && m.taker[order[j]]!=w;
    }
    void update(const vector<int>& makers,int j){
        for(auto& [label,indices]:allowed) {
            if(ok(makers,label,j))indices.insert(j);else indices.erase(j);}
    }
    int partner(const vector<int>& makers,int a,int b,int w,int start){
        auto [it,created]=allowed.try_emplace(w);auto& good=it->second;
        if(created)for(int j=a;j<b;j++)if(ok(makers,w,j))good.insert(j);
        if(good.empty())return -1;
        auto at=good.lower_bound(start);
        return at==good.end()?*good.begin():*at;
    }
    bool repair(vector<int>& makers, int a, int b, int k, Random& r) {
        int j=partner(makers,a,b,makers[order[k]],a+r.below(b-a));
        if(j<0)return false;
        swap(makers[order[k]],makers[order[j]]);
        update(makers,k);update(makers,j);
        return true;
    }
    void restore(vector<int>& makers, int a, int b) {
        for (int k = a; k < b; k++) makers[order[k]] = m.maker[order[k]];
        kept++;
    }
};

