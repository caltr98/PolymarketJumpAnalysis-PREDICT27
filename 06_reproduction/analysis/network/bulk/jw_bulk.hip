// Production exact membership search of 1-3 execution wash cycles per baseline jump (bulk/INTERFACE.md).
//
// Every leg is a YES-scale transfer src -> dst of a = |d_maker| = shares native units (adapter checks it).
// Then (FINDINGS.md section 1) a minimal multi-leg cycle under either rule is one of
//   ABA      e: X->Y, f: Y->X              exact a_f = a_e;           tol 200|a_e - a_f| <= a_e + a_f
//   split3   d1, d2: X->Y, s: Y->X         exact a_s = a_1 + a_2;     tol 300|a_1 + a_2 - a_s| <= sum, and
//                                          neither (d_i, s) closes under tol (rule-specific minimality)
//   triangle X->Y, Y->Z, Z->X              exact all equal;           tol 300 * max pairwise diff <= sum
// and self fills (maker = taker) are 1-leg cycles. Each cycle has an anchor (a leg in the jump slot whose
// two wallets are slot participants). For an anchor e and one iterated partner, the admissible amounts of
// the remaining leg form at most three intervals, found by binary search in that directed pair's list
// sorted by amount. A merge-sort tree over (kind << 28 | chronological rank) counts the legs of each
// interval per kind and time window, which fixes family, rule, closed-by-t_close, ordered class and
// source of every tuple without listing tuples. Members are marked per (jump, leg); counts are exact
// tuple counts, each tuple counted once from its earliest in-slot leg.
//
// Modes: run (GPU, default) | run --cpu | check (GPU vs explicit tuples vs brute force) | trace (tuples).

#ifdef JW_CPU_ONLY  // host-only build (g++/clang) for the CPU path, check and trace; no kernels
#define HD
#else
#include <hip/hip_runtime.h>
#define HD __host__ __device__
#endif

#include <algorithm>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <numeric>
#include <string>
#include <unordered_map>
#include <vector>

#ifndef JW_CPU_ONLY
static void check_hip(hipError_t err, const char* what) {
  if (err == hipSuccess) return;
  fprintf(stderr, "HIP error in %s: %s\n", what, hipGetErrorString(err));
  exit(2);
}
#endif

static void fail(const std::string& why) {
  fprintf(stderr, "error: %s\n", why.c_str());
  exit(1);
}

// ------------------------------------------------------------------ constants shared with INTERFACE.md

enum Kind : uint8_t { T1 = 0, T2 = 1, MINT = 2, MERGE = 3, UNK = 4, N_KINDS = 5 };
enum Fam { F_SELF = 0, F_ABA = 1, F_SPLIT3 = 2, F_TRI = 3, N_FAM = 4 };
enum Bits : uint32_t { B_PRE = 4, B_ORD = 8, B_ORDPRE = 12, B_SAME = 1u << 16, B_MIXED = 1u << 17, B_COMP = 1u << 18, B_UNK = 1u << 19 };
enum CountSlot { C_ALL = 0, C_ORD, C_PRE, C_ORDPRE, C_PRIMARY_SAME, C_PRIMARY_MIXED, C_PRIMARY_COMP, C_PRIMARY_UNKNOWN,
                 C_EX_ONLY, C_EX_ONLY_PRE, C_EX_ONLY_ORD, C_EX_ONLY_ORDPRE, C_EX_ONLY_SAME, C_EX_ONLY_MIXED, C_EX_ONLY_COMP, C_EX_ONLY_UNKNOWN, N_CSLOT };
static const int N_COUNTS = 2 * N_FAM * N_CSLOT;  // per jump: rule x family x slot
static const int32_t RMAX = 1 << 27;              // ranks per market must stay below this
static const char* FAM_NAME[N_FAM] = {"self", "ABA", "split3", "triangle"};

HD inline int count_index(int rule, int fam, int slot) { return (rule * N_FAM + fam) * N_CSLOT + slot; }
HD inline int source_count(uint32_t bits) {
  if (bits & B_SAME) return C_PRIMARY_SAME;
  if (bits & B_COMP) return C_PRIMARY_COMP;
  return bits & B_MIXED ? C_PRIMARY_MIXED : C_PRIMARY_UNKNOWN;
}

// ------------------------------------------------------------------ integer interval algebra

HD inline int64_t floor_div(int64_t p, int64_t q) { int64_t d = p / q; return (p % q != 0 && ((p < 0) != (q < 0))) ? d - 1 : d; }
HD inline int64_t ceil_div(int64_t p, int64_t q) { return -floor_div(-p, q); }
HD inline int64_t max64(int64_t a, int64_t b) { return a > b ? a : b; }
HD inline int64_t min64(int64_t a, int64_t b) { return a < b ? a : b; }
HD inline int64_t abs64(int64_t a) { return a < 0 ? -a : a; }

struct Iv { int64_t lo, hi; };  // closed amount interval, empty when lo > hi

// Amounts y with 200|x - y| <= x + y, i.e. a 2-leg opposite pair of x and y closes under tol.
HD inline Iv tol_pair(int64_t x) { return Iv{ceil_div(199 * x, 201), floor_div(201 * x, 199)}; }
HD inline bool closes_pair(int64_t x, int64_t y) { Iv w = tol_pair(x); return y >= w.lo && y <= w.hi; }
// Amounts s with 300|t - s| <= t + s: a split3 single leg s closes the doubled total t under tol.
HD inline Iv tol_split(int64_t t) { return Iv{ceil_div(299 * t, 301), floor_div(301 * t, 299)}; }
// Third triangle leg c given a, b: 300 * max(|a-b|, |b-c|, |c-a|) <= a + b + c.
HD inline Iv tol_triangle(int64_t a, int64_t b) {
  int64_t lo = max64(max64(ceil_div(299 * a - b, 301), ceil_div(299 * b - a, 301)), 300 * abs64(a - b) - a - b);
  return Iv{max64(lo, 1), min64(floor_div(301 * a + b, 299), floor_div(301 * b + a, 299))};
}
// Loose triangle window: every leg of a tolerant triangle is within [0.99 m, m] of the largest m.
HD inline Iv tri_window(int64_t a) { return Iv{ceil_div(99 * a, 100), floor_div(100 * a, 99)}; }

// base minus the union of cut[0..n_cut): at most n_cut + 1 pieces, written to out; returns count.
HD inline int subtract(Iv base, const Iv* cut, int n_cut, Iv* out) {
  int n = 0;
  if (base.lo > base.hi) return 0;
  Iv c[2];
  for (int k = 0; k < n_cut; k++) c[k] = cut[k];
  if (n_cut == 2 && c[1].lo < c[0].lo) { Iv t = c[0]; c[0] = c[1]; c[1] = t; }
  int64_t at = base.lo;
  for (int k = 0; k < n_cut; k++) {
    if (c[k].lo > c[k].hi) continue;
    if (c[k].lo > at) out[n++] = Iv{at, min64(c[k].lo - 1, base.hi)};
    at = max64(at, c[k].hi + 1);
    if (at > base.hi) return n;
  }
  out[n++] = Iv{at, base.hi};
  return n;
}

// ------------------------------------------------------------------ cycle classification (INTERFACE.md)

// Source bits from leg kinds.
HD inline uint32_t source_bits(int n, const uint8_t* kind) {
  bool unk = false, comp = false, t1 = false, t2 = false;
  for (int i = 0; i < n; i++) { unk |= kind[i] == UNK; comp |= kind[i] == MINT || kind[i] == MERGE; t1 |= kind[i] == T1; t2 |= kind[i] == T2; }
  if (unk) return B_UNK;
  if (comp) return B_COMP;
  return (t1 && t2) ? B_MIXED : B_SAME;
}

// Token positions moved by one leg of weight w: (src YES, src NO, dst YES, dst NO).
HD inline void token_moves(uint8_t kind, int64_t w, int64_t* m) {
  m[0] = m[1] = m[2] = m[3] = 0;
  if (kind == T1) { m[0] = -w; m[2] = w; }
  else if (kind == T2) { m[1] = w; m[3] = -w; }
  else if (kind == MINT) { m[1] = w; m[2] = w; }
  else if (kind == MERGE) { m[0] = -w; m[3] = -w; }
}

// Ordered: token-flat for every wallet and at most one (wallet, token) position ever below zero, walking
// the legs chronologically with idealised amounts (split3 single leg weight 2, others 1).
HD inline bool is_ordered(int fam, int n, const int32_t* src, const int32_t* dst, const uint8_t* kind, const int32_t* rank) {
  int32_t wallet[6]; int64_t pos[6][2], low[6][2]; int nw = 0;
  int64_t w[3] = {1, 1, 1};
  if (n == 3)
    for (int i = 0; i < 3; i++) {
      int same = 0;
      for (int j = 0; j < 3; j++) same += (src[j] == src[i] && dst[j] == dst[i]);
      if (same == 1 && ((src[(i + 1) % 3] == dst[i] && dst[(i + 1) % 3] == src[i]))) w[i] = 2;
    }
  int order[3] = {0, 1, 2};
  for (int a = 1; a < n; a++) for (int b = a; b > 0 && rank[order[b - 1]] > rank[order[b]]; b--) { int t = order[b]; order[b] = order[b - 1]; order[b - 1] = t; }
  if (fam == F_TRI && source_bits(n, kind) == B_COMP &&
      !(kind[order[0]] == MINT && kind[order[1]] <= T2 && kind[order[2]] == MERGE)) return false;
  for (int s = 0; s < n; s++) {
    int i = order[s];
    if (kind[i] == UNK) return false;
    int64_t m[4]; token_moves(kind[i], w[i], m);
    int32_t party[2] = {src[i], dst[i]};
    int idx[2];
    for (int p = 0; p < 2; p++) {
      int k = 0; while (k < nw && wallet[k] != party[p]) k++;
      if (k == nw) { wallet[k] = party[p]; pos[k][0] = pos[k][1] = low[k][0] = low[k][1] = 0; nw++; }
      idx[p] = k;
    }
    for (int p = 0; p < 2; p++) for (int t = 0; t < 2; t++) pos[idx[p]][t] += m[2 * p + t];
    for (int p = 0; p < 2; p++) for (int t = 0; t < 2; t++) low[idx[p]][t] = min64(low[idx[p]][t], pos[idx[p]][t]);
  }
  int draws = 0;
  for (int k = 0; k < nw; k++) for (int t = 0; t < 2; t++) { if (pos[k][t] != 0) return false; draws += low[k][t] < 0; }
  return draws <= 1;
}

// Membership bits of one cycle of family fam: family, closed by t_close, ordered, source.
HD inline uint32_t cycle_bits(int fam, int n, const int32_t* src, const int32_t* dst, const uint8_t* kind, const int32_t* rank, bool pre) {
  bool ord = fam == F_SELF || is_ordered(fam, n, src, dst, kind, rank);
  uint32_t b = (1u << fam) | source_bits(n, kind);
  if (pre) b |= 1u << (B_PRE + fam);
  if (ord) b |= 1u << (B_ORD + fam);
  if (ord && pre) b |= 1u << (B_ORDPRE + fam);
  return b;
}

// ------------------------------------------------------------------ merge-sort tree over list storage

// Level k holds the storage keys sorted inside aligned blocks of 2^k positions.
HD inline int64_t lower_bound32(const int32_t* a, int64_t lo, int64_t hi, int64_t key) {
  while (lo < hi) { int64_t mid = (lo + hi) >> 1; if (a[mid] < key) lo = mid + 1; else hi = mid; }
  return lo;
}

HD inline int64_t block_count(const int32_t* tree, int64_t N, int k, int64_t node, int64_t klo, int64_t khi) {
  int64_t start = node << k, end = min64(start + ((int64_t)1 << k), N);
  const int32_t* lev = tree + (int64_t)k * N;
  return lower_bound32(lev, start, end, khi) - lower_bound32(lev, start, end, klo);
}

// Number of storage positions in [l, r) whose key lies in [klo, khi).
HD inline int64_t mst_count(const int32_t* tree, int64_t N, int64_t l, int64_t r, int64_t klo, int64_t khi) {
  int64_t c = 0;
  for (int k = 0; l < r; k++, l >>= 1, r >>= 1) {
    if (l & 1) c += block_count(tree, N, k, l++, klo, khi);
    if (r & 1) c += block_count(tree, N, k, --r, klo, khi);
  }
  return c;
}

HD inline int64_t lower_bound64(const int64_t* a, int64_t lo, int64_t hi, int64_t key) {
  while (lo < hi) { int64_t mid = (lo + hi) >> 1; if (a[mid] < key) lo = mid + 1; else hi = mid; }
  return lo;
}

// ------------------------------------------------------------------ device context and work items

enum ItemType : int32_t { I_ABA = 0, I_S3_SINGLE = 1, I_S3_DOUBLE_F = 2, I_S3_DOUBLE_G = 3, I_TRI_F = 4, I_TRI_G = 5 };

struct Item {
  int32_t jump;     // chunk-local jump
  int32_t type;
  int32_t anchor;   // batch leg index
  int32_t it_list;  // list iterated over [lo, hi)
  int32_t q_list;   // list queried by intervals (-1 for ABA)
  int32_t pad;
  int64_t lo, hi;   // storage positions iterated
};

struct JumpDev {
  int32_t slot_lo, rc;  // chronological ranks: slot = [slot_lo, rc), rc = first leg with ts >= t_close
  int64_t mask_off;     // first mask entry of this jump (one entry per storage position of its market)
  int64_t st_base;      // first storage position of its market
};

struct Ctx {
  const int32_t *src, *dst, *rank;
  const int64_t* amt;
  const uint8_t* kind;
  const int32_t* st_leg;
  const int64_t* st_amt;
  const int32_t* tree;
  int64_t N;
  const int64_t* l_off;
  const int32_t *l_len, *l_src, *l_dst;
  const JumpDev* jumps;
  uint32_t* masks;
  unsigned long long* counts;
};

HD inline void atomic_or(uint32_t* p, uint32_t v) {
#ifdef __HIP_DEVICE_COMPILE__
  atomicOr(p, v);
#else
  *p |= v;
#endif
}

HD inline void atomic_add(unsigned long long* p, unsigned long long v) {
#ifdef __HIP_DEVICE_COMPILE__
  atomicAdd(p, v);
#else
  *p += v;
#endif
}

// A leg of a tuple as the classifier sees it.
struct LegView { int32_t src, dst, rank; uint8_t kind; bool eligible; };

HD inline LegView leg_view(const Ctx& c, int32_t leg) { return LegView{c.src[leg], c.dst[leg], c.rank[leg], (uint8_t)(c.kind[leg] % N_KINDS), c.kind[leg] < N_KINDS}; }

// One (kind, time window) block of the queried leg with a nonzero count.
struct Hit { uint8_t kind; int32_t wlo, whi; int64_t n; };
static const int MAX_HITS = N_KINDS * 20;

// Counts of the queried list q, amount pieces iv[0..niv), split by kind and by the time windows cut at
// the given ranks; windows that are exactly one known leg (excl ranks) are skipped.
HD inline int query(const Ctx& c, int32_t q, const Iv* iv, int niv, const int32_t* cuts_in, int n_cuts,
                    const int32_t* excl, int n_excl, Hit* out) {
  int64_t plo[3], phi[3];
  int64_t off = c.l_off[q], end = off + c.l_len[q], total = 0;
  for (int k = 0; k < niv; k++) {
    plo[k] = lower_bound64(c.st_amt, off, end, iv[k].lo);
    phi[k] = lower_bound64(c.st_amt, plo[k], end, iv[k].hi + 1);
    if (phi[k] > plo[k]) total += phi[k] - plo[k];
  }
  if (total == 0) return 0;
  int32_t cuts[12]; int nc = 0;
  cuts[nc++] = 0; cuts[nc++] = RMAX;
  for (int k = 0; k < n_cuts; k++) cuts[nc++] = cuts_in[k];
  for (int a = 1; a < nc; a++) for (int b = a; b > 0 && cuts[b - 1] > cuts[b]; b--) { int32_t t = cuts[b]; cuts[b] = cuts[b - 1]; cuts[b - 1] = t; }
  int n = 0;
  for (int kind = 0; kind < 2 * N_KINDS; kind++) {
    int64_t base = (int64_t)kind * RMAX, kt = 0;
    for (int k = 0; k < niv; k++) if (phi[k] > plo[k]) kt += mst_count(c.tree, c.N, plo[k], phi[k], base, base + RMAX);
    if (kt == 0) continue;
    for (int w = 0; w + 1 < nc; w++) {
      int32_t wlo = cuts[w], whi = cuts[w + 1];
      if (wlo >= whi) continue;
      bool known = false;
      for (int e = 0; e < n_excl; e++) known |= (wlo == excl[e] && whi == excl[e] + 1);
      if (known) continue;
      int64_t cnt = 0;
      for (int k = 0; k < niv; k++) if (phi[k] > plo[k]) cnt += mst_count(c.tree, c.N, plo[k], phi[k], base + wlo, base + whi);
      if (cnt > 0) out[n++] = Hit{(uint8_t)kind, wlo, whi, cnt};
    }
  }
  return n;
}

// ------------------------------------------------------------------ per-item evaluation

struct ItemState {
  const Ctx* c;
  const Item* it;
  const JumpDev* j;
  LegView e;
  int64_t a;
  uint32_t e_bits[2];
};

HD inline bool in_excluded_slot(const ItemState& s, const LegView& v) { return v.eligible && v.rank >= s.j->slot_lo && v.rank < s.e.rank; }

HD inline void mark(const ItemState& s, int64_t pos, int rule, uint32_t bits) {
  if (bits) atomic_or(&s.c->masks[2 * (s.j->mask_off + pos - s.j->st_base) + rule], bits);
}

HD inline void add_counts(const ItemState& s, int rule, int fam, uint32_t bits, int64_t n) {
  unsigned long long* base = s.c->counts + (int64_t)s.it->jump * N_COUNTS;
  atomic_add(base + count_index(rule, fam, C_ALL), (unsigned long long)n);
  if (bits & (1u << (B_ORD + fam))) atomic_add(base + count_index(rule, fam, C_ORD), (unsigned long long)n);
  if (bits & (1u << (B_PRE + fam))) atomic_add(base + count_index(rule, fam, C_PRE), (unsigned long long)n);
  if (bits & (1u << (B_ORDPRE + fam))) atomic_add(base + count_index(rule, fam, C_ORDPRE), (unsigned long long)n);
  if (fam != F_TRI || (bits & (1u << (B_ORD + F_TRI))))
    atomic_add(base + count_index(rule, fam, source_count(bits)), (unsigned long long)n);
}

// An exact three-leg split is nonminimal at 1% if either component paired with the total closes alone.
HD inline void count_exact_only(const ItemState& s, uint32_t bits, int64_t n) {
  unsigned long long* counts = s.c->counts + (int64_t)s.it->jump * N_COUNTS + count_index(0, F_SPLIT3, 0);
  atomic_add(counts + C_EX_ONLY, n);
  if (bits & (1u << (B_PRE + F_SPLIT3))) atomic_add(counts + C_EX_ONLY_PRE, n);
  if (bits & (1u << (B_ORD + F_SPLIT3))) atomic_add(counts + C_EX_ONLY_ORD, n);
  if (bits & (1u << (B_ORDPRE + F_SPLIT3))) atomic_add(counts + C_EX_ONLY_ORDPRE, n);
  atomic_add(counts + C_EX_ONLY_SAME + source_count(bits) - C_PRIMARY_SAME, n);
}

// ABA: the iterated leg f (Y->X) is the whole partner set.
HD inline void eval_aba(ItemState& s, int64_t p) {
  const Ctx& c = *s.c;
  int32_t f = c.st_leg[p];
  LegView v = leg_view(c, f);
  int64_t b = c.st_amt[p];
  Iv tp = tol_pair(s.a);
  bool ok[2] = {b == s.a, b >= tp.lo && b <= tp.hi};
  int32_t src[2] = {s.e.src, v.src}, dst[2] = {s.e.dst, v.dst}, rk[2] = {s.e.rank, v.rank};
  uint8_t kd[2] = {s.e.kind, v.kind};
  bool pre = s.e.rank < s.j->rc && v.rank < s.j->rc;
  for (int rule = 0; rule < 2; rule++) {
    if (!ok[rule]) continue;
    uint32_t bits = cycle_bits(F_ABA, 2, src, dst, kd, rk, pre);
    mark(s, p, rule, bits);
    s.e_bits[rule] |= bits;
    if (!in_excluded_slot(s, v)) add_counts(s, rule, F_ABA, bits, 1);
  }
}

// Shared tail of the 3-leg evaluations: known legs k0 (anchor) and k1 (iterated, storage p), queried list q.
struct Triple {
  int fam;
  LegView k1;
  int64_t p;
  int32_t q;
  bool count_iter;      // iterated leg may be counted (not an earlier anchor, not a marking-only item)
  bool after_k1_only;   // count only queried legs later than k1 (unordered pair from the same list)
};

HD inline void eval_triple(ItemState& s, const Triple& t, int rule, const Iv* iv, int niv, bool exact_only=false) {
  const Ctx& c = *s.c;
  int32_t cuts[6] = {s.j->slot_lo, s.j->rc, s.e.rank, s.e.rank + 1, t.k1.rank, t.k1.rank + 1};
  int32_t excl[2] = {s.e.rank, t.k1.rank};
  Hit hits[MAX_HITS];
  int nh = query(c, t.q, iv, niv, cuts, 6, excl, 2, hits);
  uint32_t acc = 0;
  for (int h = 0; h < nh; h++) {
    int32_t src[3] = {s.e.src, t.k1.src, c.l_src[t.q]}, dst[3] = {s.e.dst, t.k1.dst, c.l_dst[t.q]};
    int32_t rk[3] = {s.e.rank, t.k1.rank, hits[h].wlo};
    uint8_t kd[3] = {s.e.kind, t.k1.kind, (uint8_t)(hits[h].kind % N_KINDS)};
    bool pre = s.e.rank < s.j->rc && t.k1.rank < s.j->rc && hits[h].whi <= s.j->rc;
    uint32_t bits = cycle_bits(t.fam, 3, src, dst, kd, rk, pre);
    acc |= bits;
    bool countable = t.count_iter && !(hits[h].kind < N_KINDS && hits[h].wlo >= s.j->slot_lo && hits[h].wlo < s.e.rank) && (!t.after_k1_only || hits[h].wlo > t.k1.rank);
    if (countable) add_counts(s, rule, t.fam, bits, hits[h].n);
    if (countable && exact_only) count_exact_only(s, bits, hits[h].n);
  }
  mark(s, t.p, rule, acc);
  s.e_bits[rule] |= acc;
}

// split3, anchor is the single leg (a); iterated x and queried y are the doubled legs (list R).
HD inline void eval_s3_single(ItemState& s, int64_t p) {
  const Ctx& c = *s.c;
  Triple t{F_SPLIT3, leg_view(c, c.st_leg[p]), p, s.it->it_list, false, true};
  t.count_iter = !in_excluded_slot(s, t.k1);
  int64_t ax = c.st_amt[p];
  Iv ex{s.a - ax, s.a - ax};
  if (ex.lo >= 1) eval_triple(s, t, 0, &ex, 1, closes_pair(s.a, ax) || closes_pair(s.a, ex.lo));
  Iv pair = tol_pair(s.a);
  if (ax >= pair.lo && ax <= pair.hi) return;  // (x, anchor) closes alone: not tol-minimal
  Iv ts = tol_split(s.a), pieces[3];
  int n = subtract(Iv{max64(1, ts.lo - ax), ts.hi - ax}, &pair, 1, pieces);
  if (n) eval_triple(s, t, 1, pieces, n);
}

// split3, anchor doubled (a, list L); iterated f doubled (L, f != anchor); queried single g (list R).
HD inline void eval_s3_double_f(ItemState& s, int64_t p) {
  const Ctx& c = *s.c;
  Triple t{F_SPLIT3, leg_view(c, c.st_leg[p]), p, s.it->q_list, false, false};
  if (t.k1.rank == s.e.rank) return;
  t.count_iter = !in_excluded_slot(s, t.k1);
  int64_t tot = s.a + c.st_amt[p];
  Iv ex{tot, tot};
  eval_triple(s, t, 0, &ex, 1, closes_pair(tot, s.a) || closes_pair(tot, c.st_amt[p]));
  Iv cut[2] = {tol_pair(s.a), tol_pair(c.st_amt[p])}, pieces[3];
  int n = subtract(tol_split(tot), cut, 2, pieces);
  if (n) eval_triple(s, t, 1, pieces, n);
}

// split3, anchor doubled (a, list L); iterated single g (list R); queried f doubled (L, f != anchor).
HD inline void eval_s3_double_g(ItemState& s, int64_t p) {
  const Ctx& c = *s.c;
  Triple t{F_SPLIT3, leg_view(c, c.st_leg[p]), p, s.it->q_list, false, false};
  int64_t cg = c.st_amt[p];
  Iv ex{cg - s.a, cg - s.a};
  if (ex.lo >= 1) eval_triple(s, t, 0, &ex, 1);
  Iv pair = tol_pair(cg);
  if (s.a >= pair.lo && s.a <= pair.hi) return;  // (anchor, g) closes alone under tol
  Iv ts = tol_split(cg), pieces[3];
  int n = subtract(Iv{max64(1, ts.lo - s.a), ts.hi - s.a}, &pair, 1, pieces);
  if (n) eval_triple(s, t, 1, pieces, n);
}

// triangle X->Y (anchor), Y->Z, Z->X: iterated leg from one list, queried third leg from the other.
HD inline void eval_tri(ItemState& s, int64_t p, bool count) {
  const Ctx& c = *s.c;
  Triple t{F_TRI, leg_view(c, c.st_leg[p]), p, s.it->q_list, false, false};
  t.count_iter = count && !in_excluded_slot(s, t.k1);
  int64_t b = c.st_amt[p];
  if (b == s.a) { Iv ex{s.a, s.a}; eval_triple(s, t, 0, &ex, 1); }
  Iv tol = tol_triangle(s.a, b);
  if (tol.lo <= tol.hi) eval_triple(s, t, 1, &tol, 1);
}

HD inline void run_item(const Ctx& c, const Item& it) {
  ItemState s;
  s.c = &c; s.it = &it; s.j = &c.jumps[it.jump];
  s.e = leg_view(c, it.anchor);
  s.a = c.amt[it.anchor];
  s.e_bits[0] = s.e_bits[1] = 0;
  for (int64_t p = it.lo; p < it.hi; p++) {
    if (it.type == I_ABA) eval_aba(s, p);
    else if (it.type == I_S3_SINGLE) eval_s3_single(s, p);
    else if (it.type == I_S3_DOUBLE_F) eval_s3_double_f(s, p);
    else if (it.type == I_S3_DOUBLE_G) eval_s3_double_g(s, p);
    else eval_tri(s, p, it.type == I_TRI_F);
  }
  int64_t pe = s.j->st_base + it.pad;  // anchor storage position (host stores it relative to st_base)
  for (int rule = 0; rule < 2; rule++) mark(s, pe, rule, s.e_bits[rule]);
}

#ifndef JW_CPU_ONLY
__global__ void items_kernel(Ctx c, const Item* items, int64_t n) {
  int64_t stride = (int64_t)gridDim.x * blockDim.x;
  for (int64_t i = (int64_t)blockIdx.x * blockDim.x + threadIdx.x; i < n; i += stride) run_item(c, items[i]);
}

#endif
struct MemberRec { int32_t jump; int32_t pos_local; uint32_t ex, tol; };
#ifndef JW_CPU_ONLY

__global__ void compact_kernel(const uint32_t* masks, int64_t n_entries, MemberRec* out, unsigned long long* cursor,
                               const int64_t* entry_jump_start, int32_t n_jumps, int write) {
  int64_t stride = (int64_t)gridDim.x * blockDim.x;
  for (int64_t i = (int64_t)blockIdx.x * blockDim.x + threadIdx.x; i < n_entries; i += stride) {
    uint32_t ex = masks[2 * i], tol = masks[2 * i + 1];
    if (!(ex | tol)) continue;
    unsigned long long at = atomicAdd(cursor, 1ULL);
    if (!write) continue;
    int32_t lo = 0, hi = n_jumps - 1;  // last jump whose first entry <= i
    while (lo < hi) { int32_t mid = (lo + hi + 1) / 2; if (entry_jump_start[mid] <= i) lo = mid; else hi = mid - 1; }
    out[at] = MemberRec{lo, (int32_t)(i - entry_jump_start[lo]), ex, tol};
  }
}
#endif
#include "host_graph.h"
#include "run_driver.h"
