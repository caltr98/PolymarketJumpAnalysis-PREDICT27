// Stream whole-market results. Indices in members.bin refer to the adapter's immutable sidecars.
#include <filesystem>
#include <memory>

struct MemberOutput { int64_t jump_idx, leg_idx; uint32_t exact_mask, tol_mask; };
static_assert(sizeof(MemberOutput) == 24);
struct Outputs { std::ofstream members, counts; int64_t emitted = 0, jumps = 0; double kernel_ms = 0; size_t peak_bytes = 0; };

static void open_outputs(Outputs& o, const std::string& path) {
  std::filesystem::create_directories(path);
  o.members.open(path + "/members.bin", std::ios::binary);
  o.counts.open(path + "/jump_counts.csv");
  if (!o.members || !o.counts) fail("cannot create outputs");
}

static void count_header(std::ostream& f) {
  f << "jump_idx,status,n_wallets_slot,n_anchors,work_positions";
  for (auto rule : {"exact","tol"}) for (auto family : FAM_NAME)
    for (auto qualifier : {"","ordered_","pre_","ordered_pre_","primary_same_","primary_mixed_","primary_comp_","primary_unknown_",
                           "exact_only_","exact_only_pre_","exact_only_ordered_","exact_only_ordered_pre_","exact_only_primary_same_",
                           "exact_only_primary_mixed_","exact_only_primary_comp_","exact_only_primary_unknown_"})
      f << "," << rule << "_cycles_" << qualifier << family;
  f << "\n";
}

static void write_counts(Outputs& o, const JumpPlan& p, const JumpResult& r) {
  o.counts << p.jb << "," << p.status << "," << p.n_slot_wallets << "," << (p.self_members.size()+p.anchors.size()) << "," << p.work;
  for (auto v : r.counts) o.counts << "," << v;
  o.counts << "\n";
  ++o.jumps;
}

static void write_member(Outputs& out, MemberOutput member) {
  out.members.write(reinterpret_cast<const char*>(&member), sizeof member);
  ++out.emitted;
}

static void write_result(Outputs& o, const Bucket& b, const Graph& g, const JumpPlan& p, JumpResult& r) {
  add_self(r, b, g, p);
  for (const auto& member : r.members)
    write_member(o, {p.jb, g.leg_base + member.first, member.second.first, member.second.second});
  write_counts(o, p, r);
  if (!o.members || !o.counts) fail("output write failed");
}

static void flush(const Bucket& b, const Graph& g, const GpuGraph& gg, Outputs& out, std::vector<JumpPlan>& pending) {
  if (pending.empty()) return;
  std::vector<JumpPlan*> ptrs;
  for (auto& p : pending) ptrs.push_back(&p);
  auto results = run_chunk_gpu(gg, g, make_chunk(g, ptrs), out.kernel_ms, out.peak_bytes);
  for (size_t i = 0; i < pending.size(); ++i) write_result(out, b, g, pending[i], results[i]);
  pending.clear();
}

static void execute(const Bucket& b, const Graph& g, Outputs& out) {
  GpuGraph gg;
  upload_graph(gg, b, g);
  out.peak_bytes = std::max(out.peak_bytes, gg.buf.bytes);
  std::vector<JumpPlan> pending;
  int64_t entries = 0, items = 0;
  for (const auto& mg : g.markets) {
    for (int64_t j = b.m(mg.mi, 3); j < b.m(mg.mi, 3) + b.m(mg.mi, 4); ++j) {
      auto p = plan_jump(b, g, &mg - g.markets.data(), j);
      if (p.items.empty()) { JumpResult r; write_result(out, b, g, p, r); continue; }
      if (entries + mg.n_st > 8'000'000 || items + (int64_t)p.items.size() > 1'000'000) {
        flush(b, g, gg, out, pending); entries = 0; items = 0;
      }
      entries += mg.n_st; items += p.items.size(); pending.push_back(std::move(p));
    }
  }
  flush(b, g, gg, out, pending);
  gg.buf.free_all();
}

int main(int argc, char** argv) {
  if (argc != 6 || std::string(argv[1]) != "run" || std::string(argv[2]) != "--bucket" || std::string(argv[4]) != "--out")
    fail("usage: jw_bulk run --bucket WORK --out RESULT");
  const Bucket b = load_bucket(argv[3]);
  Outputs out; open_outputs(out, argv[5]); count_header(out.counts);
  execute(b, build_graph(b, 0, b.n_markets()), out);
  out.counts.close(); out.members.close();
  if (!out.counts || !out.members || out.jumps != (int64_t)b.j_id.size()) fail("incomplete search output");
  std::ofstream(std::string(argv[5]) + "/run.json") << "{\"jumps\":" << out.jumps << ",\"members\":" << out.emitted << ",\"kernel_ms\":" << out.kernel_ms << ",\"peak_explicit_hip_bytes\":" << out.peak_bytes << "}\n";
  return 0;
}
