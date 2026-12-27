// One market as the detector needs it: wallets numbered from 0, exposure flowing x -> y.
#pragma once
#include "detector.h"

struct Market {
    const Fill* f;
    int n;
    vector<U> wallet;
    vector<int> maker, taker;
    Market(const Fill* first, int count) : f(first), n(count) {
        for (int i = 0; i < n; i++) wallet.push_back(f[i].m), wallet.push_back(f[i].t);
        sort(wallet.begin(), wallet.end());
        wallet.erase(unique(wallet.begin(), wallet.end()), wallet.end());
        for (int i = 0; i < n; i++) maker.push_back(number(f[i].m)), taker.push_back(number(f[i].t));
    }
    int number(U w) const { return lower_bound(wallet.begin(), wallet.end(), w) - wallet.begin(); }
    // When the maker gains exposure to the first outcome, it flows from taker to maker.
    void legs(const vector<int>& makers, vector<Leg>& out) const {
        out.resize(n);
        for (int i = 0; i < n; i++) out[i] = f[i].up ? Leg{f[i].q, taker[i], makers[i], f[i].kind} : Leg{f[i].q, makers[i], taker[i], f[i].kind};
    }
};
