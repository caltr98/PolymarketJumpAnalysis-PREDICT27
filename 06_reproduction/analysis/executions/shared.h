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

