// Write the 300 check markets, observed and after one shuffle per rule, for the separate Python recount. Same seeds as copy 0 of test C.
#include "shuffle.h"
int main() {
    auto wanted = samplemarkets();
    ofstream out("dump.csv");
    out << "rule,market,i,bl,li,end,up,kind,q,price,maker,taker,original,mark,circ,exact\n";
    for (int b = 0; b < 32; b++) {
        auto f = readbin<Fill>("../clean/" + to_string(b) + ".bin");
        for (auto& r : markets(f)) if (wanted.count(f[r.first].market)) {
            Market m(&f[r.first], r.second - r.first);
            for (int rule = -1; rule < nRules; rule++) {
                vector<int> makers = m.maker;
                Random random{20261225 + (U(rule + 1) << 40) + U(m.f->market) * 0xd6e8feb86659fd93ULL};
                if (rule >= 0) Shuffler(m, Rule(rule)).draw(makers, random);
                vector<Leg> legs; m.legs(makers, legs);
                Detector d; auto marks = d.run(legs, m.wallet.size());
                for (int i = 0; i < m.n; i++) {
                    auto& x = m.f[i];
                    out << rule << ',' << x.market << ',' << i << ',' << x.bl << ',' << x.li << ',' << x.end << ',' << int(x.up) << ',' << int(x.kind) << ',' << x.q << ',' << px(x) << ',' << makers[i] << ',' << m.taker[i] << ',' << m.maker[i] << ',' << int(marks[i]) << ',' << int(x.circ) << ',' << int(x.exact) << '\n';
                }
            }
        }
    }
}
