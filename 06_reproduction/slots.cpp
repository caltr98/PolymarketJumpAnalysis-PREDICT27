// Read arrays sorted by market and time. Emit one record per occupied slot.
// Python reads the temporary records on the same machine and writes Parquet.
#include <cstdint>
#include <cstdio>
#include <limits>
#include <tuple>
#include <unordered_set>

using I = int64_t;
struct Record {
    I market, duration, outcome, width, close, trades, wallets;
    double price, buy1, buy2;
};
static_assert(sizeof(Record) == 80, "Check the temporary record format");
struct Entry {
    I ts = INT64_MAX, block = 0, log = 0, row = 0;
    double price = std::numeric_limits<double>::quiet_NaN();

    void update(I t, I b, I l, I r, double p) {
        if (std::tie(t,b,l,r) < std::tie(ts,block,log,row)) {
            ts=t; block=b; log=l; row=r; price=p;
        }
    }
};
struct Slot {
    Record data{};
    Entry buys[2];
    double dollars=0, weighted=0;
    std::unordered_set<uint64_t> wallets;

    bool flush(FILE *file) {
        if (data.trades==0) return true;
        if (dollars>0) data.price=weighted/dollars;
        data.buy1=buys[0].price; data.buy2=buys[1].price;
        data.wallets=wallets.size();
        bool ok = std::fwrite(&data,sizeof(data),1,file)==1;
        dollars=weighted=0; wallets.clear(); buys[0]=Entry{}; buys[1]=Entry{};
        data=Record{};
        return ok;
    }
};
static Slot slots[3];
static FILE *output;
extern "C" bool begin_file(const char *path) {
    output=std::fopen(path,"wb");
    return output!=nullptr;
}
extern "C" bool add_batch(I n, const I* m, const I* d, const I* y, const I* t,
    const I* block, const I* log, const I* row, const uint64_t* wallet,
    const I* side, const I* eligible, const double* p, const double* usd) {
    constexpr I general[]={900,1800,3600}, five[]={1,5,15}, fifteen[]={30,60,120};
    for (I i=0;i<n;++i) {
        const I* widths=d[i]==5 ? five : (d[i]==15 ? fifteen : general);
        double value=side[i] ? p[i] : 1-p[i];
        for (int j=0;j<3;++j) {
            I w=widths[j], close=(t[i]/w+1)*w;
            auto& slot=slots[j];
            auto& r=slot.data;
            if (r.market!=m[i] || r.close!=close) {
                if (!slot.flush(output)) return false;
                r.market=m[i]; r.duration=d[i]; r.outcome=y[i]; r.width=w; r.close=close;
            }
            ++r.trades; slot.wallets.insert(wallet[i]);
            slot.dollars+=usd[i]; slot.weighted+=value*usd[i];
            r.price=value; // Last trade supplies the fallback for zero-dollar slots.
            if (eligible[i]) slot.buys[1-side[i]].update(t[i],block[i],log[i],row[i],p[i]);
        }
    }
    return true;
}
extern "C" bool end_file() {
    for (auto& slot : slots) if (!slot.flush(output)) return false;
    return std::fclose(output)==0;
}
