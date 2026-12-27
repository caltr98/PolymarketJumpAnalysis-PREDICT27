// Compare our detector with the marks already stored in the trade files, bucket by bucket, and time it.
// A return can have a leg before 28 April that these files do not hold, so markets that started later are counted apart.
#include "market.h"
#include <chrono>
struct Tally { I n = 0, both = 0, ours = 0, stored = 0, bothExact = 0, oursExact = 0, storedExact = 0, families[8] = {}; };
int started(const vector<Fill>& f, pair<int, int> m) { return f[m.first].ts > 1777374000 + 3 * 86400; }
void compare(Tally& t, const Fill& f, B m) {
    bool near = m & 127, exact = m & AnyExact;
    t.n++, t.both += near && f.circ, t.ours += near && !f.circ, t.stored += !near && f.circ;
    t.bothExact += exact && f.exact, t.oursExact += exact && !f.exact, t.storedExact += !exact && f.exact;
    for (int k = 0; k < 8; k++) t.families[k] += m >> k & 1;
}
void merge(Tally& a, const Tally& b) { for (size_t k = 0; k < sizeof(Tally) / sizeof(I); k++) ((I*)&a)[k] += ((const I*)&b)[k]; }
void show(const char* name, const Tally& t) {
    printf("%s n %ld | 1%%: both %ld only ours %ld only stored %ld | exact: both %ld only ours %ld only stored %ld | families", name, t.n, t.both, t.ours, t.stored, t.bothExact, t.oursExact, t.storedExact);
    for (I x : t.families) printf(" %ld", x);
    puts("");
}
int main(int argc, char** argv) {
    for (int k = 1; k < argc; k++) {
        auto f = readbin<Fill>("../clean/" + string(argv[k]) + ".bin");
        auto list = markets(f);
        sort(list.begin(), list.end(), [](pair<int, int> a, pair<int, int> b) { return a.second - a.first > b.second - b.first; });
        Tally total[2];
        double slowest = 0;
        auto t0 = omp_get_wtime();
        #pragma omp parallel num_threads(7)
        {
            Detector d; vector<Leg> legs; Tally mine[2];
            #pragma omp for schedule(dynamic, 1)
            for (int i = 0; i < int(list.size()); i++) {
                double s = omp_get_wtime();
                Market m(&f[list[i].first], list[i].second - list[i].first);
                m.legs(m.maker, legs);
                auto& marks = d.run(legs, m.wallet.size());
                for (int j = 0; j < m.n; j++) compare(mine[started(f, list[i])], m.f[j], marks[j]);
                s = omp_get_wtime() - s;
                #pragma omp critical
                if (s > slowest) slowest = s, printf("  market %d with %d trades, %zu wallets: %.2f s\n", m.f->market, m.n, m.wallet.size(), s);
            }
            #pragma omp critical
            merge(total[0], mine[0]), merge(total[1], mine[1]);
        }
        printf("bucket %s: %.1f s\n", argv[k], omp_get_wtime() - t0);
        show("open before 1 May ", total[0]);
        show("started later     ", total[1]);
    }
}
