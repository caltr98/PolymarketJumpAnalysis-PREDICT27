// Exact search of 1-3 execution wash cycles per jump group (jump_wash_lifetime/SPEC.md), HIP.
//
// Input:  <in>/cands.bin, jump_ids.txt, fill_ids.txt, wallets.txt written by convert_legs.py.
// Output: <out>/cycles.csv (SPEC `cycles` schema + wallet_residuals, chain_ordered and token
//         metadata, see "token metadata" below), blowups.csv, blowup_evidence.csv,
//         benchmark.csv (one row per batch, or per group with --bench), run_summary.txt.
//
// Search space. A non-self leg moves each of its two wallets by exactly +-shares, so a wallet
// that only one leg of a set touches keeps that leg's shares as residual. FINDINGS.md proves
// from this that a minimal 2- or 3-leg cycle (either rule) has all legs on one wallet pair, or
// one leg on each side of a wallet triangle. Legs that close alone (self fills, zero shares)
// cannot sit in a minimal multi-leg cycle. The default mode enumerates singles, pair blocks
// and triangles only; --brute enumerates every 1-3 subset of each group and must agree.

#include <hip/hip_runtime.h>

#include <algorithm>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

#define HD __host__ __device__

static void check_hip(hipError_t err, const char* what) {
  if (err == hipSuccess) return;
  fprintf(stderr, "HIP error in %s: %s\n", what, hipGetErrorString(err));
  exit(2);
}

static void fail(const std::string& why) {
  fprintf(stderr, "error: %s\n", why.c_str());
  exit(1);
}

// ---------------------------------------------------------------- shared device/host rules

// TOKEN2 / MAKER_BUY give the maker's outcome token and side; KIND_UNKNOWN: token, side or
// complement flag missing. Only IN_SLOT enters the search; the rest is output metadata.
enum LegFlag : uint8_t { IN_SLOT = 1, COMPLEMENT = 2, TOKEN2 = 4, MAKER_BUY = 8, KIND_UNKNOWN = 16 };
enum Family : uint8_t { SELF = 0, ABA = 1, SPLIT3 = 2, TRIANGLE = 3, OTHER = 4 };
enum Counter { N_FAMILIES = 5, C_EXACT = 5, C_TOL = 6, N_COUNTERS = 7 };
static const char* FAMILY_NAME[N_FAMILIES] = {"self", "ABA", "split3", "triangle", "other"};

struct DevLegs {
  const int32_t* maker;
  const int32_t* taker;
  const int64_t* shares;
  const int64_t* d_maker;
  const int64_t* d_taker;
  const uint8_t* flags;
};

// Per-wallet YES-scale sums of a leg subset; 3 legs touch at most 6 wallets.
struct Residuals {
  int32_t wallet[6];
  int64_t sum[6];
  int n;
};

struct Verdict {
  uint8_t flags;  // bit 0: exact cycle, bit 1: tol1pct cycle
  uint8_t family;
  int64_t residual;
};

HD void add_party(Residuals& r, int32_t wallet, int64_t d) {
  int k = 0;
  while (k < r.n && r.wallet[k] != wallet) k++;
  if (k == r.n) { r.wallet[k] = wallet; r.sum[k] = 0; r.n++; }
  r.sum[k] += d;
}

HD Residuals residuals_of(const DevLegs& L, const int32_t* legs, int mask) {
  Residuals r;
  r.n = 0;
  for (int i = 0; i < 3; i++)
    if (mask >> i & 1) { add_party(r, L.maker[legs[i]], L.d_maker[legs[i]]); add_party(r, L.taker[legs[i]], L.d_taker[legs[i]]); }
  return r;
}

HD int64_t max_abs(const Residuals& r) {
  int64_t m = 0;
  for (int k = 0; k < r.n; k++) m = r.sum[k] < 0 ? (-r.sum[k] > m ? -r.sum[k] : m) : (r.sum[k] > m ? r.sum[k] : m);
  return m;
}

HD int64_t shares_of(const DevLegs& L, const int32_t* legs, int mask) {
  int64_t s = 0;
  for (int i = 0; i < 3; i++) if (mask >> i & 1) s += L.shares[legs[i]];
  return s;
}

HD int legs_in(int mask) { return (mask & 1) + (mask >> 1 & 1) + (mask >> 2 & 1); }

// Tolerant rule |res| <= 0.01 * S / n (inclusive) is 100 * n * |res| <= S in exact integers.
HD bool closes(int64_t residual, int64_t shares, int n, bool tolerant) {
  return tolerant ? 100 * (int64_t)n * residual <= shares : residual == 0;
}

HD bool subset_closes(const DevLegs& L, const int32_t* legs, int mask, bool tolerant) {
  int64_t residual = max_abs(residuals_of(L, legs, mask));
  return closes(residual, shares_of(L, legs, mask), legs_in(mask), tolerant);
}

// Minimal under a rule: no nonempty proper subset closes under the same rule.
HD bool minimal(const DevLegs& L, const int32_t* legs, int n, bool tolerant) {
  for (int mask = 1; mask < (1 << n) - 1; mask++)
    if (subset_closes(L, legs, mask, tolerant)) return false;
  return true;
}

HD bool touches_slot(const DevLegs& L, const int32_t* legs, int n) {
  for (int i = 0; i < n; i++) if (L.flags[legs[i]] & IN_SLOT) return true;
  return false;
}

HD uint8_t family_of(const DevLegs& L, const int32_t* legs, int n, int n_wallets) {
  if (n == 1) return L.maker[legs[0]] == L.taker[legs[0]] ? SELF : OTHER;
  if (n_wallets == 2) return n == 2 ? ABA : SPLIT3;
  return (n == 3 && n_wallets == 3) ? TRIANGLE : OTHER;
}

// SPEC conditions 1, 3, 4 for one leg set (condition 2 holds by construction of candidates).
// Exact closure implies tolerant closure, so a set failing the tolerant test is not a cycle.
HD Verdict judge(const DevLegs& L, const int32_t* legs, int n) {
  Verdict v = {0, OTHER, 0};
  if (!touches_slot(L, legs, n)) return v;
  Residuals r = residuals_of(L, legs, (1 << n) - 1);
  v.residual = max_abs(r);
  int64_t shares = shares_of(L, legs, (1 << n) - 1);
  if (!closes(v.residual, shares, n, true)) return v;
  bool exact = closes(v.residual, shares, n, false) && minimal(L, legs, n, false);
  bool tol = minimal(L, legs, n, true);
  v.flags = (uint8_t)(exact | (tol << 1));
  v.family = family_of(L, legs, n, r.n);
  return v;
}

// ---------------------------------------------------------------- tasks and kernel

enum TaskType : int32_t { SINGLES = 0, PAIR_BLOCK = 1, WALLET_TRIANGLE = 2 };

// One enumeration block. SINGLES: each leg of list a. PAIR_BLOCK: every 2- and 3-subset of a.
// WALLET_TRIANGLE: a x b x c (legs on wallet pairs ab, ac, bc). Anchors parallelise the block.
struct Task {
  int64_t anchor0;
  int64_t a_off, b_off, c_off;
  int32_t a_len, b_len, c_len;
  int32_t type;
  int32_t group;  // batch-local group index
};

struct Hit {
  int32_t leg[3];
  int32_t n;
  int32_t group;
  uint8_t flags;
  uint8_t family;
  int64_t residual;
};

struct Batch {
  const Task* tasks;
  int n_tasks;
  const int32_t* idx;
  DevLegs legs;
  const uint8_t* enabled;
  unsigned long long* counts;  // N_COUNTERS per batch group
  Hit* hits;
  unsigned long long* cursor;
  unsigned long long capacity;
  int write;
};

HD int64_t pairs_of(int64_t m) { return m * (m - 1) / 2; }

// Anchor q of a pair block -> (i, j), i < j, with q = j * (j - 1) / 2 + i.
HD void decode_pair(int64_t q, int64_t& i, int64_t& j) {
  j = (int64_t)((1.0 + sqrt(1.0 + 8.0 * (double)q)) / 2.0);
  while (pairs_of(j) > q) j--;
  while (pairs_of(j + 1) <= q) j++;
  i = q - pairs_of(j);
}

__device__ void sort3(int32_t* legs, int n) {
  for (int a = 1; a < n; a++)
    for (int b = a; b > 0 && legs[b - 1] > legs[b]; b--) { int32_t t = legs[b]; legs[b] = legs[b - 1]; legs[b - 1] = t; }
}

__device__ void store(const Batch& b, int group, const int32_t* legs, int n, const Verdict& v) {
  unsigned long long pos = atomicAdd(b.cursor, 1ULL);
  if (pos >= b.capacity) return;
  Hit h = {{legs[0], n > 1 ? legs[1] : -1, n > 2 ? legs[2] : -1}, n, group, v.flags, v.family, v.residual};
  b.hits[pos] = h;
}

__device__ void record(const Batch& b, int group, int32_t* legs, int n) {
  Verdict v = judge(b.legs, legs, n);
  if (!v.flags) return;
  unsigned long long* c = b.counts + (int64_t)group * N_COUNTERS;
  atomicAdd(c + v.family, 1ULL);
  if (v.flags & 1) atomicAdd(c + C_EXACT, 1ULL);
  if (v.flags & 2) atomicAdd(c + C_TOL, 1ULL);
  sort3(legs, n);
  if (b.write) store(b, group, legs, n, v);
}

__device__ void run_pair_anchor(const Batch& b, const Task& t, int64_t q) {
  int64_t i, j;
  decode_pair(q, i, j);
  const int32_t* a = b.idx + t.a_off;
  int32_t legs[3] = {a[i], a[j], -1};
  record(b, t.group, legs, 2);
  for (int64_t k = j + 1; k < t.a_len; k++) { int32_t tri[3] = {a[i], a[j], a[k]}; record(b, t.group, tri, 3); }
}

__device__ void run_triangle_anchor(const Batch& b, const Task& t, int64_t q) {
  int32_t x = b.idx[t.a_off + q / t.b_len];
  int32_t y = b.idx[t.b_off + q % t.b_len];
  for (int32_t k = 0; k < t.c_len; k++) { int32_t legs[3] = {x, y, b.idx[t.c_off + k]}; record(b, t.group, legs, 3); }
}

__device__ void run_anchor(const Batch& b, const Task& t, int64_t q) {
  if (t.type == PAIR_BLOCK) run_pair_anchor(b, t, q);
  else if (t.type == WALLET_TRIANGLE) run_triangle_anchor(b, t, q);
  else { int32_t legs[3] = {b.idx[t.a_off + q], -1, -1}; record(b, t.group, legs, 1); }
}

// Last task whose first anchor is <= q (tasks sorted by anchor0).
__device__ int find_task(const Task* tasks, int n, int64_t q) {
  int lo = 0, hi = n - 1;
  while (lo < hi) { int mid = (lo + hi + 1) / 2; if (tasks[mid].anchor0 <= q) lo = mid; else hi = mid - 1; }
  return lo;
}

__global__ void search_kernel(Batch b, int64_t n_anchors) {
  int64_t stride = (int64_t)gridDim.x * blockDim.x;
  for (int64_t q = (int64_t)blockIdx.x * blockDim.x + threadIdx.x; q < n_anchors; q += stride) {
    const Task& t = b.tasks[find_task(b.tasks, b.n_tasks, q)];
    if (b.enabled[t.group]) run_anchor(b, t, q - t.anchor0);
  }
}

// ---------------------------------------------------------------- host: input

struct Group {
  int64_t leg_start, leg_count, slot_start, slot_end;
};

struct Candidates {
  std::vector<Group> groups;
  std::vector<int32_t> maker, taker;
  std::vector<int64_t> shares, d_maker, d_taker, ts, block, log;
  std::vector<uint8_t> flags;
  std::vector<std::string> jump_ids, fill_ids, wallets;
};

template <typename T>
static void read_column(FILE* f, std::vector<T>& v, int64_t n) {
  v.resize(n);
  if (n && fread(v.data(), sizeof(T), n, f) != (size_t)n) fail("truncated cands.bin");
}

static std::vector<std::string> read_lines(const std::string& path) {
  std::ifstream in(path);
  if (!in) fail("cannot open " + path);
  std::vector<std::string> lines;
  for (std::string line; std::getline(in, line);) lines.push_back(line);
  return lines;
}

static void read_header(FILE* f, int64_t& n_groups, int64_t& n_legs, int64_t& n_wallets) {
  char magic[4];
  int32_t version;
  bool ok = fread(magic, 1, 4, f) == 4 && fread(&version, 4, 1, f) == 1 && fread(&n_groups, 8, 1, f) == 1;
  ok = ok && fread(&n_legs, 8, 1, f) == 1 && fread(&n_wallets, 8, 1, f) == 1;
  if (!ok || memcmp(magic, "JWC1", 4) != 0 || version != 1) fail("bad cands.bin header");
}

static Candidates load_candidates(const std::string& dir) {
  Candidates c;
  FILE* f = fopen((dir + "/cands.bin").c_str(), "rb");
  if (!f) fail("cannot open " + dir + "/cands.bin");
  int64_t n_groups, n_legs, n_wallets;
  read_header(f, n_groups, n_legs, n_wallets);
  if (n_legs >= INT32_MAX) fail("more than 2^31 legs; split the input");
  read_column(f, c.groups, n_groups);
  read_column(f, c.maker, n_legs); read_column(f, c.taker, n_legs);
  read_column(f, c.shares, n_legs); read_column(f, c.d_maker, n_legs); read_column(f, c.d_taker, n_legs);
  read_column(f, c.ts, n_legs); read_column(f, c.block, n_legs); read_column(f, c.log, n_legs);
  read_column(f, c.flags, n_legs);
  fclose(f);
  c.jump_ids = read_lines(dir + "/jump_ids.txt");
  c.fill_ids = read_lines(dir + "/fill_ids.txt");
  c.wallets = read_lines(dir + "/wallets.txt");
  if ((int64_t)c.jump_ids.size() != n_groups || (int64_t)c.fill_ids.size() != n_legs || (int64_t)c.wallets.size() != n_wallets)
    fail("text sidecars do not match cands.bin counts");
  return c;
}

// Preconditions of the pruning proof and of int64 safety: a non-self leg moves each party by
// exactly +-shares; a self leg nets to zero; shares < 2^50 so 100 * 3 * residual cannot overflow.
static bool leg_is_valid(const Candidates& c, int64_t e) {
  int64_t s = c.shares[e];
  if (s < 0 || s >= (int64_t(1) << 50)) return false;
  if (c.maker[e] == c.taker[e]) return c.d_maker[e] + c.d_taker[e] == 0;
  return llabs(c.d_maker[e]) == s && llabs(c.d_taker[e]) == s;
}

static void validate_legs(const Candidates& c, bool brute) {
  int64_t bad = 0;
  for (int64_t e = 0; e < (int64_t)c.shares.size(); e++)
    if (!leg_is_valid(c, e) && bad++ < 10) fprintf(stderr, "invalid leg %s\n", c.fill_ids[e].c_str());
  if (bad && !brute) fail(std::to_string(bad) + " legs break the |d| = shares precondition; use --brute or fix input");
  if (bad) fprintf(stderr, "warning: %" PRId64 " invalid legs, --brute keeps full enumeration\n", bad);
}

// ---------------------------------------------------------------- host: per-group plan

struct LegList {
  std::string kind;  // singles, pair, triangle
  std::vector<std::vector<int32_t>> lists;
};

struct GroupPlan {
  std::vector<LegList> blocks;
  int64_t n_pair_lists = 0, n_triangles = 0;
  double work = 0;  // judged leg sets
  int64_t anchors = 0;
};

static int64_t block_anchors(const LegList& b) {
  if (b.kind == "singles") return (int64_t)b.lists[0].size();
  if (b.kind == "pair") return pairs_of((int64_t)b.lists[0].size());
  return (int64_t)b.lists[0].size() * (int64_t)b.lists[1].size();
}

static double block_work(const LegList& b) {
  double m = (double)b.lists[0].size();
  if (b.kind == "singles") return m;
  if (b.kind == "pair") return m * (m - 1) / 2 + m * (m - 1) * (m - 2) / 6;
  return m * (double)b.lists[1].size() * (double)b.lists[2].size();
}

static void add_block(GroupPlan& plan, const std::string& kind, std::vector<std::vector<int32_t>> lists) {
  plan.blocks.push_back(LegList{kind, std::move(lists)});
  plan.anchors += block_anchors(plan.blocks.back());
  plan.work += block_work(plan.blocks.back());
}

typedef std::pair<int32_t, int32_t> WalletPair;

// Legs that can sit in a multi-leg minimal cycle: not self and positive shares (others close alone).
static std::map<WalletPair, std::vector<int32_t>> pair_lists(const Candidates& c, const Group& g) {
  std::map<WalletPair, std::vector<int32_t>> lists;
  for (int64_t e = g.leg_start; e < g.leg_start + g.leg_count; e++)
    if (c.maker[e] != c.taker[e] && c.shares[e] > 0)
      lists[WalletPair(std::min(c.maker[e], c.taker[e]), std::max(c.maker[e], c.taker[e]))].push_back((int32_t)e);
  return lists;
}

static std::map<int32_t, std::vector<int32_t>> neighbours(const std::map<WalletPair, std::vector<int32_t>>& lists) {
  std::map<int32_t, std::vector<int32_t>> adj;
  for (const auto& kv : lists) adj[kv.first.first].push_back(kv.first.second);  // sorted, higher neighbours only
  return adj;
}

// Wallet triangles a < b < c with legs on all three pairs, each listed once.
static void add_triangles(GroupPlan& plan, const std::map<WalletPair, std::vector<int32_t>>& lists) {
  auto adj = neighbours(lists);
  for (const auto& kv : lists)
    for (int32_t c : adj[kv.first.first])
      if (c > kv.first.second && lists.count(WalletPair(kv.first.second, c)))
        add_block(plan, "triangle", {kv.second, lists.at(WalletPair(kv.first.first, c)), lists.at(WalletPair(kv.first.second, c))}), plan.n_triangles++;
}

static std::vector<int32_t> group_legs(const Group& g) {
  std::vector<int32_t> legs(g.leg_count);
  for (int64_t k = 0; k < g.leg_count; k++) legs[k] = (int32_t)(g.leg_start + k);
  return legs;
}

static GroupPlan plan_group(const Candidates& c, const Group& g, bool brute) {
  GroupPlan plan;
  add_block(plan, "singles", {group_legs(g)});
  if (brute) { if (g.leg_count > 1) add_block(plan, "pair", {group_legs(g)}); return plan; }
  auto lists = pair_lists(c, g);
  for (const auto& kv : lists) if (kv.second.size() > 1) add_block(plan, "pair", {kv.second}), plan.n_pair_lists++;
  add_triangles(plan, lists);
  return plan;
}

// ---------------------------------------------------------------- host: device buffers

struct Device {
  DevLegs legs;
  size_t bytes = 0;
  std::vector<void*> owned;
};

template <typename T>
static T* upload(Device& dev, const std::vector<T>& v) {
  void* p = nullptr;
  size_t n = std::max<size_t>(v.size(), 1) * sizeof(T);
  check_hip(hipMalloc(&p, n), "hipMalloc");
  if (!v.empty()) check_hip(hipMemcpy(p, v.data(), v.size() * sizeof(T), hipMemcpyHostToDevice), "upload");
  dev.bytes += n;
  dev.owned.push_back(p);
  return (T*)p;
}

static void release(Device& dev, size_t keep) {
  while (dev.owned.size() > keep) { check_hip(hipFree(dev.owned.back()), "hipFree"); dev.owned.pop_back(); }
}

static Device upload_legs(const Candidates& c) {
  Device dev;
  dev.legs = DevLegs{upload(dev, c.maker), upload(dev, c.taker), upload(dev, c.shares),
                     upload(dev, c.d_maker), upload(dev, c.d_taker), upload(dev, c.flags)};
  return dev;
}

// ---------------------------------------------------------------- host: batches

struct Options {
  std::string in, out, only_jump;
  bool brute = false, bench = false;
  double work_budget = 1e13;       // judged leg sets per group before we refuse to enumerate
  double out_budget = 5e7;         // cycles per group before we write compact evidence instead
  double batch_work = 2e11;        // judged leg sets per kernel launch
  int64_t batch_groups = 1 << 18;  // groups per kernel launch
};

struct BatchGroup {
  int64_t gid;
  GroupPlan plan;
};

struct Outputs {
  FILE* cycles;
  FILE* blowups;
  FILE* evidence;
  FILE* bench;
  int64_t n_cycles = 0, n_blowups = 0, n_groups = 0;
  double gpu_ms = 0;
};

struct HostBatch {
  std::vector<Task> tasks;
  std::vector<int32_t> idx;
  int64_t anchors = 0;
};

static int32_t append_list(HostBatch& hb, const std::vector<int32_t>& list) {
  hb.idx.insert(hb.idx.end(), list.begin(), list.end());
  return (int32_t)list.size();
}

static void append_block(HostBatch& hb, const LegList& block, int32_t group) {
  Task t = {hb.anchors, (int64_t)hb.idx.size(), 0, 0, append_list(hb, block.lists[0]), 0, 0, PAIR_BLOCK, group};
  t.type = block.kind == "singles" ? SINGLES : block.kind == "pair" ? PAIR_BLOCK : WALLET_TRIANGLE;
  if (t.type == WALLET_TRIANGLE) { t.b_off = (int64_t)hb.idx.size(); t.b_len = append_list(hb, block.lists[1]); }
  if (t.type == WALLET_TRIANGLE) { t.c_off = (int64_t)hb.idx.size(); t.c_len = append_list(hb, block.lists[2]); }
  hb.tasks.push_back(t);
  hb.anchors += block_anchors(block);
}

static HostBatch build_host_batch(const std::vector<BatchGroup>& groups) {
  HostBatch hb;
  for (size_t g = 0; g < groups.size(); g++)
    for (const LegList& block : groups[g].plan.blocks) if (block_anchors(block) > 0) append_block(hb, block, (int32_t)g);
  return hb;
}

static float launch(const Batch& b, int64_t anchors) {
  hipEvent_t start, stop;
  check_hip(hipEventCreate(&start), "event"); check_hip(hipEventCreate(&stop), "event");
  int64_t blocks = std::min<int64_t>((anchors + 255) / 256, 1 << 20);
  check_hip(hipEventRecord(start), "record");
  if (anchors > 0) hipLaunchKernelGGL(search_kernel, dim3((unsigned)blocks), dim3(256), 0, 0, b, anchors);
  check_hip(hipGetLastError(), "launch");
  check_hip(hipEventRecord(stop), "record"); check_hip(hipEventSynchronize(stop), "sync");
  float ms = 0;
  check_hip(hipEventElapsedTime(&ms, start, stop), "elapsed");
  return ms;
}

template <typename T>
static std::vector<T> download(const T* p, size_t n) {
  std::vector<T> v(n);
  if (n) check_hip(hipMemcpy(v.data(), p, n * sizeof(T), hipMemcpyDeviceToHost), "download");
  return v;
}

// ---------------------------------------------------------------- host: output rows

static std::string csv_field(const std::string& s) {
  if (s.find_first_of(",\"\n") == std::string::npos) return s;
  std::string q = "\"";
  for (char ch : s) { if (ch == '"') q += '"'; q += ch; }
  return q + "\"";
}

static std::string join(const std::vector<std::string>& items) {
  std::string out;
  for (size_t k = 0; k < items.size(); k++) out += (k ? "," : "") + items[k];
  return out;
}

static std::vector<std::string> sorted_wallets(const Candidates& c, const Hit& h) {
  std::vector<std::string> w;
  for (int k = 0; k < h.n; k++) { w.push_back(c.wallets[c.maker[h.leg[k]]]); w.push_back(c.wallets[c.taker[h.leg[k]]]); }
  std::sort(w.begin(), w.end());
  w.erase(std::unique(w.begin(), w.end()), w.end());
  return w;
}

// cycle_id orders fill ids by (block_number, log_index), so it does not depend on leg order.
static std::string cycle_id(const Candidates& c, const Hit& h) {
  std::vector<int32_t> legs(h.leg, h.leg + h.n);
  std::sort(legs.begin(), legs.end(), [&](int32_t a, int32_t b) { return std::make_pair(c.block[a], c.log[a]) < std::make_pair(c.block[b], c.log[b]); });
  std::vector<std::string> ids;
  for (int32_t e : legs) ids.push_back(c.fill_ids[e]);
  return std::string(FAMILY_NAME[h.family]) + "|" + join(ids);
}

struct LegSummary {
  bool complement = false, post_jump = false;
  int64_t shares = 0, first_ts = INT64_MAX, last_ts = INT64_MIN;
  std::vector<std::string> fill_ids;  // chronological: legs are stored in chronological order
};

static LegSummary summarise(const Candidates& c, const Group& g, const Hit& h) {
  LegSummary s;
  for (int k = 0; k < h.n; k++) {
    int32_t e = h.leg[k];
    s.complement |= (c.flags[e] & COMPLEMENT) != 0;
    s.post_jump |= c.ts[e] >= g.slot_end;
    s.shares += c.shares[e];
    s.first_ts = std::min(s.first_ts, c.ts[e]); s.last_ts = std::max(s.last_ts, c.ts[e]);
    s.fill_ids.push_back(c.fill_ids[e]);
  }
  return s;
}

static const char* yes(bool b) { return b ? "true" : "false"; }

// ---------------------------------------------------------------- host: token metadata of a cycle
//
// Output-only classification (bulk/INTERFACE.md "Ordered cycles"); the search never uses it.
// A leg's YES-scale flow goes from src (d < 0) to dst (d > 0). Its token moves by kind:
//   T1 (same-token YES): src YES -a, dst YES +a     T2 (same-token NO): src NO +a, dst NO -a
//   M  (mint):           src NO  +a, dst YES +a     G  (merge):         src YES -a, dst NO -a
// Walking the legs chronologically, a cycle is token_flat when every wallet ends flat in each token,
// and ordered when it is token_flat, has no U leg, and at most one (wallet, token) position ever
// goes below zero (one external inventory draw, any starting wallet).

enum Kind { K_T1 = 0, K_T2 = 1, K_M = 2, K_G = 3, K_U = 4 };
static const char* KIND_NAME[5] = {"T1", "T2", "M", "G", "U"};
enum Token { YES = 0, NO = 1 };
// {src token, src sign, dst token, dst sign} per kind.
static const int MOVES[4][4] = {{YES, -1, YES, 1}, {NO, 1, NO, -1}, {NO, 1, YES, 1}, {YES, -1, NO, -1}};

static int leg_kind(const Candidates& c, int32_t e) {
  uint8_t f = c.flags[e];
  if (f & KIND_UNKNOWN) return K_U;
  if (f & COMPLEMENT) return (f & MAKER_BUY) ? K_M : K_G;
  return (f & TOKEN2) ? K_T2 : K_T1;
}

static int32_t src_of(const Candidates& c, int32_t e) { return c.d_maker[e] < 0 ? c.maker[e] : c.taker[e]; }
static int32_t dst_of(const Candidates& c, int32_t e) { return c.d_maker[e] < 0 ? c.taker[e] : c.maker[e]; }

// Walk amounts: actual shares when the set closes exactly on the YES scale; otherwise the idealised
// closing amounts (ABA, triangle: equal; split3: the leg against the other two carries their sum).
static std::vector<int64_t> walk_amounts(const Candidates& c, const Hit& h) {
  std::vector<int64_t> a(h.n, 1);
  if (h.residual == 0 || h.family == OTHER) for (int k = 0; k < h.n; k++) a[k] = c.shares[h.leg[k]];
  if (h.residual == 0 || h.family != SPLIT3) return a;
  int odd = src_of(c, h.leg[0]) == src_of(c, h.leg[1]) ? 2 : src_of(c, h.leg[0]) == src_of(c, h.leg[2]) ? 1 : 0;
  for (int k = 0; k < 3; k++) a[k] = k == odd ? c.shares[h.leg[(k + 1) % 3]] + c.shares[h.leg[(k + 2) % 3]] : c.shares[h.leg[k]];
  return a;
}

struct TokenWalk {
  bool unknown = false, complement = false, flat = true;
  int draws = 0;
};

typedef std::pair<int32_t, int> Position;  // (wallet, token)

static void move(std::map<Position, int64_t>& pos, std::set<Position>& drawn, Position p, int64_t delta) {
  pos[p] += delta;
  if (pos[p] < 0) drawn.insert(p);
}

static TokenWalk token_walk(const Candidates& c, const Hit& h) {
  TokenWalk w;
  std::map<Position, int64_t> pos;
  std::set<Position> drawn;
  std::vector<int64_t> a = walk_amounts(c, h);
  for (int k = 0; k < h.n; k++) {
    int32_t e = h.leg[k];
    int kind = leg_kind(c, e);
    w.unknown |= kind == K_U; w.complement |= kind == K_M || kind == K_G;
    if (kind == K_U) continue;
    // A self leg nets inside one fill: apply both sides before checking for a draw.
    std::map<Position, int64_t> net;
    net[Position(src_of(c, e), MOVES[kind][0])] += MOVES[kind][1] * a[k];
    net[Position(dst_of(c, e), MOVES[kind][2])] += MOVES[kind][3] * a[k];
    for (const auto& kv : net) move(pos, drawn, kv.first, kv.second);
  }
  for (const auto& kv : pos) w.flat &= kv.second == 0;
  w.draws = (int)drawn.size();
  return w;
}

static const char* source_of(const TokenWalk& w) {
  if (w.unknown) return "unknown";
  if (!w.flat) return "mixed_token";
  return w.complement ? "complement" : "same_token";
}

// reference/cycle_rules.py chain_ordered: each chronological leg starts at the YES-scale dst of the
// previous one. Kept for CPU comparison; for T2 legs the real token edge is reversed, see `ordered`.
static bool chain_ordered(const Candidates& c, const Hit& h) {
  for (int k = 1; k < h.n; k++) if (dst_of(c, h.leg[k - 1]) != src_of(c, h.leg[k])) return false;
  return true;
}

// Per-wallet YES-scale residuals aligned with sorted_wallets().
static std::string wallet_residuals(const Candidates& c, const Hit& h) {
  std::map<std::string, int64_t> sum;
  for (int k = 0; k < h.n; k++) sum[c.wallets[c.maker[h.leg[k]]]] += c.d_maker[h.leg[k]], sum[c.wallets[c.taker[h.leg[k]]]] += c.d_taker[h.leg[k]];
  std::vector<std::string> items;
  for (const auto& kv : sum) items.push_back(std::to_string(kv.second));
  return join(items);
}

static std::string leg_kinds(const Candidates& c, const Hit& h, bool tokens) {
  std::vector<std::string> items;
  for (int k = 0; k < h.n; k++) items.push_back(tokens ? ((c.flags[h.leg[k]] & KIND_UNKNOWN) ? "" : (c.flags[h.leg[k]] & TOKEN2) ? "2" : "1") : KIND_NAME[leg_kind(c, h.leg[k])]);
  return join(items);
}

static void write_metadata(FILE* f, const Candidates& c, const Hit& h) {
  TokenWalk w = token_walk(c, h);
  bool ordered = !w.unknown && w.flat && w.draws <= 1;
  fprintf(f, ",%s,%s,%s,%s,%s,%s,%s\n", csv_field(wallet_residuals(c, h)).c_str(), yes(chain_ordered(c, h)),
          csv_field(leg_kinds(c, h, false)).c_str(), csv_field(leg_kinds(c, h, true)).c_str(), source_of(w), yes(w.flat), yes(ordered));
}

static void write_cycle(FILE* f, const Candidates& c, int64_t gid, const Hit& h) {
  LegSummary s = summarise(c, c.groups[gid], h);
  fprintf(f, "%s,%s,%s,%s,%d,%s,%s,%" PRId64 ",%.6f,%s,%s,%" PRId64 ",%s",
          csv_field(c.jump_ids[gid]).c_str(), csv_field(cycle_id(c, h)).c_str(), FAMILY_NAME[h.family],
          yes(s.complement), h.n, csv_field(join(sorted_wallets(c, h))).c_str(), csv_field(join(s.fill_ids)).c_str(),
          h.residual, (double)s.shares / (100.0 * h.n), yes(h.flags & 1), yes(h.flags & 2),
          s.last_ts - s.first_ts, yes(s.post_jump));
  write_metadata(f, c, h);
}

static bool hit_before(const Hit& a, const Hit& b) {
  if (a.group != b.group) return a.group < b.group;
  if (a.n != b.n) return a.n < b.n;
  return std::lexicographical_compare(a.leg, a.leg + 3, b.leg, b.leg + 3);
}

// ---------------------------------------------------------------- host: blowups

static std::string list_fill_ids(const Candidates& c, const std::vector<int32_t>& list) {
  std::vector<std::string> ids;
  for (int32_t e : list) ids.push_back(c.fill_ids[e]);
  return join(ids);
}

static std::string list_wallets(const Candidates& c, const LegList& b) {
  if (b.kind == "singles") return "";
  int32_t e = b.lists[0][0];
  std::vector<std::string> w = {c.wallets[c.maker[e]], c.wallets[c.taker[e]]};
  if (b.kind == "triangle") { int32_t f = b.lists[2][0]; w.push_back(c.wallets[c.maker[f]]); w.push_back(c.wallets[c.taker[f]]); }
  std::sort(w.begin(), w.end());
  w.erase(std::unique(w.begin(), w.end()), w.end());
  return join(w);
}

// Lossless evidence: every block's leg lists; re-expanding all subsets of each block gives every tuple.
static void write_evidence(Outputs& o, const Candidates& c, int64_t gid, const GroupPlan& plan) {
  for (size_t k = 0; k < plan.blocks.size(); k++)
    for (size_t l = 0; l < plan.blocks[k].lists.size(); l++)
      fprintf(o.evidence, "%s,%zu,%s,%zu,%s,%s\n", csv_field(c.jump_ids[gid]).c_str(), k, plan.blocks[k].kind.c_str(), l,
              csv_field(list_wallets(c, plan.blocks[k])).c_str(), csv_field(list_fill_ids(c, plan.blocks[k].lists[l])).c_str());
}

static void write_blowup(Outputs& o, const Candidates& c, int64_t gid, const GroupPlan& plan, const char* status,
                         const unsigned long long* counts) {
  fprintf(o.blowups, "%s,%" PRId64 ",%" PRId64 ",%" PRId64 ",%.0f,%s,%s", csv_field(c.jump_ids[gid]).c_str(),
          c.groups[gid].leg_count, plan.n_pair_lists, plan.n_triangles, plan.work, status, yes(counts != nullptr));
  for (int k = 0; k < N_COUNTERS; k++) counts ? fprintf(o.blowups, ",%llu", counts[k]) : fprintf(o.blowups, ",");
  fprintf(o.blowups, ",jw_search --in IN --out OUT --only-jump %s --work-budget 0 --out-budget 0\n", csv_field(c.jump_ids[gid]).c_str());
  write_evidence(o, c, gid, plan);
  o.n_blowups++;
}

// ---------------------------------------------------------------- host: run one batch

static unsigned long long total_cycles(const unsigned long long* counts) {
  unsigned long long n = 0;
  for (int k = 0; k < N_FAMILIES; k++) n += counts[k];
  return n;
}

struct BatchRun {
  Device dev;
  HostBatch hb;
  Batch b;
  std::vector<uint8_t> enabled;
  float count_ms = 0, write_ms = 0;
};

static void start_batch(BatchRun& r, const Device& legs_dev, const std::vector<BatchGroup>& groups) {
  r.dev.legs = legs_dev.legs;
  r.hb = build_host_batch(groups);
  r.enabled.assign(groups.size(), 1);
  std::vector<unsigned long long> zeros(groups.size() * N_COUNTERS, 0), cursor(1, 0);
  r.b = Batch{upload(r.dev, r.hb.tasks), (int)r.hb.tasks.size(), upload(r.dev, r.hb.idx), legs_dev.legs,
              upload(r.dev, r.enabled), upload(r.dev, zeros), nullptr, upload(r.dev, cursor), 0, 0};
}

// Groups whose cycle count exceeds the output budget go to evidence and are masked in the write pass.
static unsigned long long mask_large_groups(BatchRun& r, Outputs& o, const Candidates& c, const std::vector<BatchGroup>& groups,
                                            const std::vector<unsigned long long>& counts, const Options& opt) {
  unsigned long long capacity = 0;
  for (size_t g = 0; g < groups.size(); g++) {
    unsigned long long n = total_cycles(&counts[g * N_COUNTERS]);
    bool large = opt.out_budget > 0 && (double)n > opt.out_budget;
    if (large) { r.enabled[g] = 0; write_blowup(o, c, groups[g].gid, groups[g].plan, "output_over_budget", &counts[g * N_COUNTERS]); }
    else capacity += n;
  }
  return capacity;
}

static void reset_counters(BatchRun& r, size_t n_groups) {
  check_hip(hipMemset(r.b.counts, 0, n_groups * N_COUNTERS * sizeof(unsigned long long)), "memset");
  check_hip(hipMemset(r.b.cursor, 0, sizeof(unsigned long long)), "memset");
  check_hip(hipMemcpy((void*)r.b.enabled, r.enabled.data(), r.enabled.size(), hipMemcpyHostToDevice), "enabled");
}

static std::vector<Hit> write_pass(BatchRun& r, size_t n_groups, unsigned long long capacity) {
  if (capacity == 0) return {};
  reset_counters(r, n_groups);
  r.b.hits = upload(r.dev, std::vector<Hit>(capacity));
  r.b.capacity = capacity;
  r.b.write = 1;
  r.write_ms = launch(r.b, r.hb.anchors);
  if (download(r.b.cursor, 1)[0] != capacity) fail("write pass found a different number of cycles than the count pass");
  return download(r.b.hits, capacity);
}

static void write_bench(Outputs& o, const Candidates& c, const std::vector<BatchGroup>& groups, const BatchRun& r,
                        unsigned long long n_cycles, size_t legs_bytes) {
  double work = 0;
  for (const auto& g : groups) work += g.plan.work;
  std::string label = groups.size() == 1 ? c.jump_ids[groups[0].gid] : "batch:" + std::to_string(groups.size());
  int64_t legs = 0, pairs = 0, tris = 0;
  for (const auto& g : groups) legs += c.groups[g.gid].leg_count, pairs += g.plan.n_pair_lists, tris += g.plan.n_triangles;
  fprintf(o.bench, "%s,%zu,%" PRId64 ",%" PRId64 ",%" PRId64 ",%.0f,%" PRId64 ",%llu,%.3f,%.3f,%zu\n", csv_field(label).c_str(),
          groups.size(), legs, pairs, tris, work, r.hb.anchors, n_cycles, r.count_ms, r.write_ms, r.dev.bytes + legs_bytes);
}

static void run_batch(Outputs& o, const Candidates& c, const Device& legs_dev, std::vector<BatchGroup>& groups, const Options& opt) {
  if (groups.empty()) return;
  BatchRun r;
  start_batch(r, legs_dev, groups);
  r.count_ms = launch(r.b, r.hb.anchors);
  auto counts = download(r.b.counts, groups.size() * N_COUNTERS);
  unsigned long long capacity = mask_large_groups(r, o, c, groups, counts, opt);
  std::vector<Hit> hits = write_pass(r, groups.size(), capacity);
  std::sort(hits.begin(), hits.end(), hit_before);
  for (const Hit& h : hits) write_cycle(o.cycles, c, groups[h.group].gid, h);
  write_bench(o, c, groups, r, capacity, legs_dev.bytes);
  o.n_cycles += (int64_t)capacity; o.n_groups += (int64_t)groups.size(); o.gpu_ms += r.count_ms + r.write_ms;
  release(r.dev, 0);
  groups.clear();
}

// ---------------------------------------------------------------- host: driver

static Outputs open_outputs(const std::string& dir) {
  Outputs o;
  o.cycles = fopen((dir + "/cycles.csv").c_str(), "w");
  o.blowups = fopen((dir + "/blowups.csv").c_str(), "w");
  o.evidence = fopen((dir + "/blowup_evidence.csv").c_str(), "w");
  o.bench = fopen((dir + "/benchmark.csv").c_str(), "w");
  if (!o.cycles || !o.blowups || !o.evidence || !o.bench) fail("cannot write outputs in " + dir);
  fprintf(o.cycles, "jump_id,cycle_id,family,complement,n_legs,wallets,leg_fill_ids,residual_max_abs,tol_native,exact,tol1pct,elapsed_s,post_jump,"
          "wallet_residuals,chain_ordered,leg_kinds,leg_maker_tokens,source,token_flat,ordered\n");
  fprintf(o.blowups, "jump_id,n_candidates,n_pair_lists,n_triangles,work_sets,status,counted,n_self,n_ABA,n_split3,n_triangle,n_other,n_exact,n_tol1pct,re_expand\n");
  fprintf(o.evidence, "jump_id,block,kind,list,wallets,fill_ids\n");
  fprintf(o.bench, "label,n_groups,n_candidates,n_pair_lists,n_triangles,work_sets,anchors,cycles,count_ms,write_ms,device_bytes\n");
  return o;
}

static bool batch_full(const std::vector<BatchGroup>& batch, double work, const GroupPlan& next, const Options& opt) {
  if (batch.empty()) return false;
  return opt.bench || (int64_t)batch.size() >= opt.batch_groups || work + next.work > opt.batch_work;
}

static void search_all(Outputs& o, const Candidates& c, const Device& legs_dev, const Options& opt) {
  std::vector<BatchGroup> batch;
  double work = 0;
  for (int64_t gid = 0; gid < (int64_t)c.groups.size(); gid++) {
    if (!opt.only_jump.empty() && c.jump_ids[gid] != opt.only_jump) continue;
    GroupPlan plan = plan_group(c, c.groups[gid], opt.brute);
    if (opt.work_budget > 0 && plan.work > opt.work_budget) { write_blowup(o, c, gid, plan, "work_over_budget", nullptr); continue; }
    if (batch_full(batch, work, plan, opt)) run_batch(o, c, legs_dev, batch, opt), work = 0;
    work += plan.work;
    batch.push_back(BatchGroup{gid, std::move(plan)});
  }
  run_batch(o, c, legs_dev, batch, opt);
}

static Options parse_options(int argc, char** argv) {
  Options opt;
  for (int k = 1; k < argc; k++) {
    std::string a = argv[k];
    auto next = [&]() { if (k + 1 >= argc) fail("missing value for " + a); return std::string(argv[++k]); };
    if (a == "--in") opt.in = next();
    else if (a == "--out") opt.out = next();
    else if (a == "--only-jump") opt.only_jump = next();
    else if (a == "--brute") opt.brute = true;
    else if (a == "--bench") opt.bench = true;
    else if (a == "--work-budget") opt.work_budget = atof(next().c_str());
    else if (a == "--out-budget") opt.out_budget = atof(next().c_str());
    else if (a == "--batch-work") opt.batch_work = atof(next().c_str());
    else fail("unknown option " + a);
  }
  if (opt.in.empty() || opt.out.empty()) fail("usage: jw_search --in DIR --out DIR [--brute] [--bench] [--only-jump ID] [--work-budget N] [--out-budget N]");
  return opt;
}

static void write_summary(const Outputs& o, const Options& opt, double wall_s) {
  FILE* f = fopen((opt.out + "/run_summary.txt").c_str(), "w");
  hipDeviceProp_t p;
  check_hip(hipGetDeviceProperties(&p, 0), "props");
  for (FILE* g : {f, stdout})
    fprintf(g, "device=%s arch=%s mode=%s groups=%" PRId64 " cycles=%" PRId64 " blowups=%" PRId64 " gpu_ms=%.3f wall_s=%.3f work_budget=%.0f out_budget=%.0f\n",
            p.name, p.gcnArchName, opt.brute ? "brute" : "structured", o.n_groups, o.n_cycles, o.n_blowups, o.gpu_ms, wall_s,
            opt.work_budget, opt.out_budget);
  fclose(f);
}

int main(int argc, char** argv) {
  auto t0 = std::chrono::steady_clock::now();
  Options opt = parse_options(argc, argv);
  Candidates c = load_candidates(opt.in);
  validate_legs(c, opt.brute);
  Device legs_dev = upload_legs(c);
  Outputs o = open_outputs(opt.out);
  search_all(o, c, legs_dev, opt);
  for (FILE* f : {o.cycles, o.blowups, o.evidence, o.bench}) fclose(f);
  write_summary(o, opt, std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count());
  release(legs_dev, 0);
  return 0;
}
