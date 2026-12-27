// Host side of jw_bulk (included at the end of jw_bulk.hip): bucket input, per-batch market graph and
// merge-sort tree, per-jump plans (anchors, self members, work items) and the GPU / CPU executors.

// ------------------------------------------------------------------ bucket input (adapter.py write_bucket)

struct Bucket {
  std::string dir;
  int64_t n_wallets = 0;
  std::vector<int64_t> mk;  // markets x 5: market, leg_off, leg_cnt, jump_off, jump_cnt
  std::vector<int32_t> src, dst;
  std::vector<int64_t> amt, ts, block, log;
  std::vector<uint8_t> kind;
  std::vector<int64_t> j_id, j_tclose, j_width, j_sw_off, j_sw_cnt;
  std::vector<int32_t> slotw;
  int64_t n_markets() const { return (int64_t)mk.size() / 5; }
  int64_t m(int64_t i, int f) const { return mk[5 * i + f]; }
};

template <typename T>
static void read_vec(FILE* f, std::vector<T>& v, int64_t n) {
  v.resize(n);
  if (n && fread(v.data(), sizeof(T), n, f) != (size_t)n) fail("truncated bucket.jwb");
}

static Bucket load_bucket(const std::string& dir) {
  Bucket b;
  b.dir = dir;
  FILE* f = fopen((dir + "/bucket.jwb").c_str(), "rb");
  if (!f) fail("cannot open " + dir + "/bucket.jwb");
  char magic[4]; int32_t version; int64_t h[5];
  if (fread(magic, 1, 4, f) != 4 || fread(&version, 4, 1, f) != 1 || fread(h, 8, 5, f) != 5) fail("bad header");
  if (memcmp(magic, "JWB2", 4) != 0 || version != 2) fail("bad magic/version");
  b.n_wallets = h[3];
  read_vec(f, b.mk, 5 * h[0]);
  read_vec(f, b.src, h[1]); read_vec(f, b.dst, h[1]); read_vec(f, b.amt, h[1]); read_vec(f, b.ts, h[1]);
  read_vec(f, b.block, h[1]); read_vec(f, b.log, h[1]); read_vec(f, b.kind, h[1]);
  read_vec(f, b.j_id, h[2]); read_vec(f, b.j_tclose, h[2]); read_vec(f, b.j_width, h[2]);
  read_vec(f, b.j_sw_off, h[2]); read_vec(f, b.j_sw_cnt, h[2]);
  read_vec(f, b.slotw, h[4]);
  fclose(f);
  for (int64_t e = 0; e < h[1]; e++)  // amounts < 2^50 keep 301 * (a + b) inside int64
    if (b.amt[e] <= 0 || b.amt[e] >= ((int64_t)1 << 50)) fail("leg amount outside (0, 2^50)");
  return b;
}

// ------------------------------------------------------------------ batch of whole markets: graph + tree

struct MarketGraph {
  int64_t mi;            // bucket market index
  int64_t leg0, n_legs;  // bucket legs [leg0, leg0 + n_legs), chronological; rank = leg - leg0
  int64_t st0, n_st;     // storage positions of its non-self legs
  int64_t l0, n_l;       // its lists, sorted by (src, dst)
};

struct Graph {
  int64_t leg_base = 0, n_legs = 0;  // batch leg x = bucket leg leg_base + x
  std::vector<int32_t> rank, pos;    // per batch leg; pos relative to the market's st0, -1 for self legs
  std::vector<int32_t> st_leg;       // storage -> batch leg
  std::vector<int64_t> st_amt;
  std::vector<int32_t> tree;         // levels x N
  int levels = 0;
  std::vector<int64_t> l_off;
  std::vector<int32_t> l_len, l_src, l_dst;
  std::vector<MarketGraph> markets;
};

static void build_tree(Graph& g, const std::vector<int32_t>& keys) {
  int64_t N = (int64_t)keys.size();
  g.levels = 1;
  while (((int64_t)1 << (g.levels - 1)) < N) g.levels++;
  g.tree.assign((size_t)g.levels * std::max<int64_t>(N, 1), 0);
  std::copy(keys.begin(), keys.end(), g.tree.begin());
  for (int k = 1; k < g.levels; k++) {
    const int32_t* prev = g.tree.data() + (int64_t)(k - 1) * N;
    int32_t* cur = g.tree.data() + (int64_t)k * N;
    int64_t half = (int64_t)1 << (k - 1);
    for (int64_t s = 0; s < N; s += 2 * half) {
      int64_t mid = std::min(s + half, N), end = std::min(s + 2 * half, N);
      std::merge(prev + s, prev + mid, prev + mid, prev + end, cur + s);
    }
  }
}

// Lists of one market: its non-self legs sorted by (src, dst, amount, rank); key = kind << 28 | rank.
static void add_market(Graph& g, const Bucket& b, int64_t mi, std::vector<int32_t>& keys) {
  MarketGraph mg{mi, b.m(mi, 1), b.m(mi, 2), (int64_t)g.st_leg.size(), 0, (int64_t)g.l_off.size(), 0};
  if (mg.n_legs >= RMAX) fail("market with 2^28 or more legs");
  std::vector<int32_t> ids;
  for (int64_t r = 0; r < mg.n_legs; r++) {
    int64_t e = mg.leg0 + r;
    g.rank.push_back((int32_t)r);
    g.pos.push_back(-1);
    if (b.src[e] != b.dst[e]) ids.push_back((int32_t)(e - g.leg_base));
  }
  auto key = [&](int32_t x) { int64_t e = x + g.leg_base; return std::make_tuple(b.src[e], b.dst[e], b.amt[e], g.rank[x]); };
  std::sort(ids.begin(), ids.end(), [&](int32_t x, int32_t y) { return key(x) < key(y); });
  for (size_t k = 0; k < ids.size(); k++) {
    int64_t e = ids[k] + g.leg_base, prev = k ? ids[k - 1] + g.leg_base : -1;
    if (k == 0 || b.src[e] != b.src[prev] || b.dst[e] != b.dst[prev]) {
      g.l_off.push_back((int64_t)g.st_leg.size()); g.l_len.push_back(0); g.l_src.push_back(b.src[e]); g.l_dst.push_back(b.dst[e]);
    }
    g.l_len.back()++;
    g.pos[ids[k]] = (int32_t)((int64_t)g.st_leg.size() - mg.st0);
    g.st_leg.push_back(ids[k]);
    g.st_amt.push_back(b.amt[e]);
    keys.push_back((int32_t)(b.kind[e] * (int64_t)RMAX + g.rank[ids[k]]));
  }
  mg.n_st = (int64_t)g.st_leg.size() - mg.st0;
  mg.n_l = (int64_t)g.l_off.size() - mg.l0;
  g.markets.push_back(mg);
}

// Whole markets [m_lo, m_hi) of the bucket; their legs are contiguous (adapter orders legs by market).
static Graph build_graph(const Bucket& b, int64_t m_lo, int64_t m_hi) {
  Graph g;
  g.leg_base = -1;
  for (int64_t mi = m_lo; mi < m_hi && g.leg_base < 0; mi++) if (b.m(mi, 2) > 0) g.leg_base = b.m(mi, 1);
  if (g.leg_base < 0) g.leg_base = 0;
  std::vector<int32_t> keys;
  for (int64_t mi = m_lo; mi < m_hi; mi++) {
    if (b.m(mi, 2) > 0 && b.m(mi, 1) != g.leg_base + (int64_t)g.rank.size()) fail("legs of a batch are not contiguous");
    add_market(g, b, mi, keys);
  }
  g.n_legs = (int64_t)g.rank.size();
  build_tree(g, keys);
  return g;
}

// List id of s -> d in market mg, or -1.
static int32_t find_list(const Graph& g, const MarketGraph& mg, int32_t s, int32_t d) {
  int64_t lo = mg.l0, hi = mg.l0 + mg.n_l;
  while (lo < hi) {
    int64_t mid = (lo + hi) / 2;
    if (std::make_pair(g.l_src[mid], g.l_dst[mid]) < std::make_pair(s, d)) lo = mid + 1; else hi = mid;
  }
  return (lo < mg.l0 + mg.n_l && g.l_src[lo] == s && g.l_dst[lo] == d) ? (int32_t)lo : -1;
}

// Storage positions of list l with amount in [lo, hi].
static std::pair<int64_t, int64_t> amount_range(const Graph& g, int32_t l, int64_t lo, int64_t hi) {
  int64_t off = g.l_off[l], end = off + g.l_len[l];
  int64_t p = lower_bound64(g.st_amt.data(), off, end, lo);
  return {p, hi < lo ? p : lower_bound64(g.st_amt.data(), p, end, hi + 1)};
}

// ------------------------------------------------------------------ per-jump plan: anchors, self members, items

struct JumpPlan {
  int64_t jb = -1;     // bucket jump index
  int64_t mg = -1;     // index into Graph::markets
  int32_t slot_lo = 0, rc = 0;
  int64_t n_slot_wallets = 0;
  std::vector<int32_t> anchors, self_members;  // batch legs
  std::vector<Item> items;
  int64_t work = 0;    // iterated positions over all items
  const char* status = "ok";
};

static bool in_sorted(const int32_t* a, int64_t n, int32_t x) { return std::binary_search(a, a + n, x); }

static const int64_t CHUNK = 64;  // iterated positions per GPU work item

static void push_items(JumpPlan& p, int32_t type, int32_t anchor, int32_t it_list, int32_t q_list, std::pair<int64_t, int64_t> r, int32_t anchor_rel) {
  for (int64_t lo = r.first; lo < r.second; lo += CHUNK) {
    int64_t hi = std::min(lo + CHUNK, r.second);
    p.items.push_back(Item{0, type, anchor, it_list, q_list, anchor_rel, lo, hi});
    p.work += hi - lo;
  }
}

// Third wallets Z of anchor X -> Y: lists Y -> Z and Z -> X exist and Z is a slot participant.
// Scans the shorter of Y's out-lists and the slot wallet set.
static void triangle_items(JumpPlan& p, const Graph& g, const MarketGraph& mg, const int32_t* W, int64_t nW,
                           int32_t e, int32_t X, int32_t Y, int64_t a, int32_t rel) {
  Iv win = tri_window(a);
  auto try_z = [&](int32_t Z, int32_t F) {
    if (Z == X || Z == Y || F < 0 || !in_sorted(W, nW, Z)) return;
    int32_t G = find_list(g, mg, Z, X);
    if (G < 0) return;
    auto rf = amount_range(g, F, win.lo, win.hi), rg = amount_range(g, G, win.lo, win.hi);
    if (rf.first == rf.second || rg.first == rg.second) return;
    push_items(p, I_TRI_F, e, F, G, rf, rel);
    push_items(p, I_TRI_G, e, G, F, rg, rel);
  };
  auto lo = g.l_src.begin() + mg.l0, hi = lo + mg.n_l;
  int64_t first = std::lower_bound(lo, hi, Y) - g.l_src.begin(), last = std::upper_bound(lo, hi, Y) - g.l_src.begin();
  if (last - first <= nW) { for (int64_t l = first; l < last; l++) try_z(g.l_dst[l], (int32_t)l); }
  else { for (int64_t k = 0; k < nW; k++) try_z(W[k], find_list(g, mg, Y, W[k])); }
}

// Items of one anchor e: X -> Y, list L = X -> Y holds e, R = Y -> X.
static void anchor_items(JumpPlan& p, const Bucket& b, const Graph& g, const MarketGraph& mg, const int32_t* W, int64_t nW, int32_t e) {
  int64_t be = e + g.leg_base, a = b.amt[be];
  int32_t X = b.src[be], Y = b.dst[be];
  int32_t L = find_list(g, mg, X, Y), R = find_list(g, mg, Y, X), rel = g.pos[e];
  if (R >= 0) {
    Iv tp = tol_pair(a);
    int64_t max_r = g.st_amt[g.l_off[R] + g.l_len[R] - 1];
    push_items(p, I_ABA, e, R, -1, amount_range(g, R, tp.lo, tp.hi), rel);
    push_items(p, I_S3_SINGLE, e, R, R, amount_range(g, R, 1, floor_div(301 * a, 299) - 1), rel);
    push_items(p, I_S3_DOUBLE_F, e, L, R, amount_range(g, L, 1, floor_div(301 * max_r, 299) - a), rel);
    push_items(p, I_S3_DOUBLE_G, e, R, L, amount_range(g, R, ceil_div(299 * (a + 1), 301), max_r), rel);
  }
  triangle_items(p, g, mg, W, nW, e, X, Y, a, rel);
}

static int32_t first_rank_at(const Bucket& b, const MarketGraph& mg, int64_t t) {
  auto lo = b.ts.begin() + mg.leg0;
  return (int32_t)(std::lower_bound(lo, lo + mg.n_legs, t) - lo);
}

static JumpPlan plan_jump(const Bucket& b, const Graph& g, int64_t mg_idx, int64_t jb) {
  JumpPlan p;
  p.jb = jb;
  p.mg = mg_idx;
  const MarketGraph& mg = g.markets[mg_idx];
  const int32_t* W = b.slotw.data() + b.j_sw_off[jb];
  int64_t nW = b.j_sw_cnt[jb];
  p.n_slot_wallets = nW;
  if (mg.n_legs == 0) { p.status = "no_legs"; return p; }
  p.slot_lo = first_rank_at(b, mg, b.j_tclose[jb] - b.j_width[jb]);
  p.rc = first_rank_at(b, mg, b.j_tclose[jb]);
  for (int32_t r = p.slot_lo; r < p.rc; r++) {
    int64_t be = mg.leg0 + r;
    if (b.kind[be] >= N_KINDS || !in_sorted(W, nW, b.src[be]) || !in_sorted(W, nW, b.dst[be])) continue;
    (b.src[be] == b.dst[be] ? p.self_members : p.anchors).push_back((int32_t)(be - g.leg_base));
  }
  for (int32_t e : p.anchors) anchor_items(p, b, g, mg, W, nW, e);
  if (p.anchors.empty() && p.self_members.empty()) p.status = "no_anchor";
  return p;
}

// ------------------------------------------------------------------ results per jump

struct JumpResult {
  std::vector<std::pair<int32_t, std::pair<uint32_t, uint32_t>>> members;  // batch leg -> (exact, tol)
  unsigned long long counts[N_COUNTS] = {0};
};

// Self fills in the slot: 1-leg cycles under both rules, closed by t_close.
static void add_self(JumpResult& res, const Bucket& b, const Graph& g, const JumpPlan& p) {
  for (int32_t e : p.self_members) {
    int64_t be = e + g.leg_base;
    int32_t s = b.src[be], d = b.dst[be], r = 0;
    uint8_t k = b.kind[be];
    uint32_t bits = cycle_bits(F_SELF, 1, &s, &d, &k, &r, true);
    res.members.push_back({e, {bits, bits}});
    for (int rule = 0; rule < 2; rule++) {
      for (int slot = C_ALL; slot <= C_ORDPRE; slot++) res.counts[count_index(rule, F_SELF, slot)]++;
      res.counts[count_index(rule, F_SELF, source_count(bits))]++;
    }
  }
}

// ------------------------------------------------------------------ executors (GPU and CPU)

struct Chunk {
  std::vector<JumpPlan*> plans;
  std::vector<JumpDev> jd;
  std::vector<Item> items;
  std::vector<int64_t> entry_start;
  int64_t n_entries = 0;
};

static Chunk make_chunk(const Graph& g, const std::vector<JumpPlan*>& plans) {
  Chunk c;
  c.plans = plans;
  for (size_t k = 0; k < plans.size(); k++) {
    const JumpPlan& p = *plans[k];
    const MarketGraph& mg = g.markets[p.mg];
    c.jd.push_back(JumpDev{p.slot_lo, p.rc, c.n_entries, mg.st0});
    c.entry_start.push_back(c.n_entries);
    c.n_entries += mg.n_st;
    for (Item it : p.items) { it.jump = (int32_t)k; c.items.push_back(it); }
  }
  return c;
}

struct HostLegs { std::vector<int32_t> src, dst; std::vector<int64_t> amt; std::vector<uint8_t> kind; };

static Ctx host_ctx(const Bucket& b, const Graph& g, HostLegs& h) {
  auto lo = g.leg_base, hi = g.leg_base + g.n_legs;
  h.src.assign(b.src.begin() + lo, b.src.begin() + hi); h.dst.assign(b.dst.begin() + lo, b.dst.begin() + hi);
  h.amt.assign(b.amt.begin() + lo, b.amt.begin() + hi); h.kind.assign(b.kind.begin() + lo, b.kind.begin() + hi);
  Ctx c;
  c.src = h.src.data(); c.dst = h.dst.data(); c.rank = g.rank.data(); c.amt = h.amt.data(); c.kind = h.kind.data();
  c.st_leg = g.st_leg.data(); c.st_amt = g.st_amt.data(); c.tree = g.tree.data(); c.N = (int64_t)g.st_leg.size();
  c.l_off = g.l_off.data(); c.l_len = g.l_len.data(); c.l_src = g.l_src.data(); c.l_dst = g.l_dst.data();
  c.jumps = nullptr; c.masks = nullptr; c.counts = nullptr;
  return c;
}

// Member records -> per-jump results; storage position -> batch leg.
static void collect(const Graph& g, const Chunk& ch, const std::vector<MemberRec>& recs,
                    const std::vector<unsigned long long>& counts, std::vector<JumpResult>& out) {
  for (const MemberRec& r : recs) {
    const JumpPlan& p = *ch.plans[r.jump];
    out[r.jump].members.push_back({g.st_leg[g.markets[p.mg].st0 + r.pos_local], {r.ex, r.tol}});
  }
  for (size_t k = 0; k < ch.plans.size(); k++)
    for (int i = 0; i < N_COUNTS; i++) out[k].counts[i] += counts[k * N_COUNTS + i];
}

static std::vector<JumpResult> run_chunk_cpu(const Bucket& b, const Graph& g, const Chunk& ch) {
  HostLegs h;
  Ctx c = host_ctx(b, g, h);
  std::vector<uint32_t> masks(2 * ch.n_entries, 0);
  std::vector<unsigned long long> counts(ch.plans.size() * N_COUNTS, 0);
  c.jumps = ch.jd.data(); c.masks = masks.data(); c.counts = counts.data();
  for (const Item& it : ch.items) run_item(c, it);
  std::vector<MemberRec> recs;
  for (size_t j = 0; j < ch.plans.size(); j++)
    for (int64_t i = ch.entry_start[j]; i < ch.entry_start[j] + g.markets[ch.plans[j]->mg].n_st; i++)
      if (masks[2 * i] | masks[2 * i + 1]) recs.push_back(MemberRec{(int32_t)j, (int32_t)(i - ch.entry_start[j]), masks[2 * i], masks[2 * i + 1]});
  std::vector<JumpResult> out(ch.plans.size());
  collect(g, ch, recs, counts, out);
  return out;
}

#ifndef JW_CPU_ONLY
struct DevBuf {
  std::vector<void*> owned;
  size_t bytes = 0;
  template <typename T> T* put(const T* h, size_t n) {
    void* p = nullptr;
    size_t sz = std::max<size_t>(n, 1) * sizeof(T);
    check_hip(hipMalloc(&p, sz), "hipMalloc");
    if (h && n) check_hip(hipMemcpy(p, h, n * sizeof(T), hipMemcpyHostToDevice), "upload");
    else check_hip(hipMemset(p, 0, sz), "memset");
    owned.push_back(p); bytes += sz;
    return (T*)p;
  }
  template <typename T> T* put(const std::vector<T>& v) { return put(v.data(), v.size()); }
  void free_all() { for (void* p : owned) check_hip(hipFree(p), "hipFree"); owned.clear(); bytes = 0; }
};

template <typename T>
static std::vector<T> download(const T* p, size_t n) {
  std::vector<T> v(n);
  if (n) check_hip(hipMemcpy(v.data(), p, n * sizeof(T), hipMemcpyDeviceToHost), "download");
  return v;
}

struct GpuGraph { DevBuf buf; Ctx c; };

static void upload_graph(GpuGraph& gg, const Bucket& b, const Graph& g) {
  HostLegs h;
  Ctx c = host_ctx(b, g, h);
  c.src = gg.buf.put(h.src); c.dst = gg.buf.put(h.dst); c.rank = gg.buf.put(g.rank); c.amt = gg.buf.put(h.amt);
  c.kind = gg.buf.put(h.kind); c.st_leg = gg.buf.put(g.st_leg); c.st_amt = gg.buf.put(g.st_amt); c.tree = gg.buf.put(g.tree);
  c.l_off = gg.buf.put(g.l_off); c.l_len = gg.buf.put(g.l_len); c.l_src = gg.buf.put(g.l_src); c.l_dst = gg.buf.put(g.l_dst);
  gg.c = c;
}

static unsigned blocks_for(int64_t n) { return (unsigned)std::max<int64_t>(1, std::min<int64_t>((n + 255) / 256, 1 << 20)); }

static std::vector<JumpResult> run_chunk_gpu(const GpuGraph& gg, const Graph& g, const Chunk& ch, double& kernel_ms, size_t& peak_bytes) {
  DevBuf buf;
  Ctx c = gg.c;
  c.jumps = buf.put(ch.jd);
  c.masks = buf.put<uint32_t>(nullptr, 2 * ch.n_entries);
  c.counts = buf.put<unsigned long long>(nullptr, ch.plans.size() * N_COUNTS);
  Item* items = buf.put(ch.items);
  int64_t* starts = buf.put(ch.entry_start);
  unsigned long long* cursor = buf.put<unsigned long long>(nullptr, 1);
  int32_t nj = (int32_t)ch.plans.size();
  hipEvent_t t0, t1;
  check_hip(hipEventCreate(&t0), "event"); check_hip(hipEventCreate(&t1), "event");
  check_hip(hipEventRecord(t0), "record");
  if (!ch.items.empty()) hipLaunchKernelGGL(items_kernel, dim3(blocks_for((int64_t)ch.items.size())), dim3(256), 0, 0, c, (const Item*)items, (int64_t)ch.items.size());
  check_hip(hipGetLastError(), "items_kernel");
  hipLaunchKernelGGL(compact_kernel, dim3(blocks_for(ch.n_entries)), dim3(256), 0, 0, (const uint32_t*)c.masks, ch.n_entries, (MemberRec*)nullptr, cursor, (const int64_t*)starts, nj, 0);
  check_hip(hipGetLastError(), "compact count");
  unsigned long long n = download(cursor, 1)[0];
  MemberRec* recs = buf.put<MemberRec>(nullptr, n);
  check_hip(hipMemset(cursor, 0, sizeof(unsigned long long)), "memset");
  hipLaunchKernelGGL(compact_kernel, dim3(blocks_for(ch.n_entries)), dim3(256), 0, 0, (const uint32_t*)c.masks, ch.n_entries, recs, cursor, (const int64_t*)starts, nj, 1);
  check_hip(hipGetLastError(), "compact write");
  check_hip(hipEventRecord(t1), "record"); check_hip(hipEventSynchronize(t1), "sync");
  float ms = 0; check_hip(hipEventElapsedTime(&ms, t0, t1), "elapsed");
  kernel_ms += ms;
  check_hip(hipEventDestroy(t0), "event"); check_hip(hipEventDestroy(t1), "event");
  std::vector<JumpResult> out(ch.plans.size());
  collect(g, ch, download(recs, n), download(c.counts, ch.plans.size() * N_COUNTS), out);
  peak_bytes = std::max(peak_bytes, gg.buf.bytes + buf.bytes);
  buf.free_all();
  return out;
}
#endif
