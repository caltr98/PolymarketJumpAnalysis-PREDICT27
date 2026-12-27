// First three purchases at or after each start time. Extends followup/entry.rs, which kept the first one.
// usage: matcher STARTS.csv OUT.csv < purchases.csv
//   STARTS.csv  key,eligible                       key = 2*market + token side
//   stdin       key,ts,block,log,row,order,price   order = one taker in one block
//   OUT.csv     key,eligible,rank,ts,block,log,row,price
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <map>
#include <string>
#include <tuple>
#include <unordered_map>

typedef unsigned long long u64;
const u64 NONE = ~0ULL;

struct Buy { u64 ts = NONE, block = NONE, log = NONE, row = NONE, order = NONE; double price = 0; };
typedef std::array<Buy, 3> First;        // three earliest orders, sorted; empty places have ts = NONE
typedef std::map<u64, First> Starts;     // start time -> purchases in [start, next start)
typedef std::unordered_map<u64, Starts> Keys;

bool operator<(const Buy& a, const Buy& b) {
    return std::tie(a.ts, a.block, a.log, a.row) < std::tie(b.ts, b.block, b.log, b.row);
}

// Several fills of one order count once, at the order's first fill.
void keep(First& first, const Buy& buy) {
    auto same = std::find_if(first.begin(), first.end(), [&](const Buy& b) { return b.order == buy.order; });
    Buy& place = same != first.end() ? *same : first.back();
    if (buy < place) place = buy;
    std::sort(first.begin(), first.end());
}

u64 number(char*& p) {
    u64 value = strtoull(p, &p, 10);
    p++;  // skip the comma
    return value;
}

Keys load(const char* path) {
    Keys keys;
    std::ifstream file(path);
    u64 key, start;
    for (char comma; file >> key >> comma >> start;) keys[key][start];
    return keys;
}

void add(Starts& starts, const Buy& buy) {
    auto after = starts.upper_bound(buy.ts);  // a purchase exactly at the start qualifies
    if (after != starts.begin()) keep(std::prev(after)->second, buy);
}

void read_purchase(Keys& keys, char* p) {
    auto found = keys.find(number(p));
    if (found == keys.end()) return;
    Buy buy{number(p), number(p), number(p), number(p), number(p), 0};
    buy.price = strtod(p, nullptr);
    add(found->second, buy);
}

void write(FILE* out, u64 key, u64 start, const First& first) {
    for (int rank = 0; rank < 3 && first[rank].ts != NONE; rank++) {
        const Buy& b = first[rank];
        fprintf(out, "%llu,%llu,%d,%llu,%llu,%llu,%llu,%.17g\n", key, start, rank + 1, b.ts, b.block, b.log, b.row, b.price);
    }
}

// A later purchase also serves every earlier start, so go backwards and carry it along.
void write_key(FILE* out, u64 key, Starts& starts) {
    First later;
    for (auto it = starts.rbegin(); it != starts.rend(); ++it) {
        for (const Buy& buy : it->second) keep(later, buy);
        write(out, key, it->first, later);
    }
}

int main(int, char** argv) {
    Keys keys = load(argv[1]);
    for (char line[256]; fgets(line, sizeof line, stdin);) read_purchase(keys, line);
    FILE* out = fopen(argv[2], "w");
    for (auto& item : keys) write_key(out, item.first, item.second);
    return fclose(out);
}
