// Assert-based checks of the frame model, request parsing, playback model and bitrate adaptation.
#undef NDEBUG
#include "Abr.h"
#include "Common.h"
#include "Playback.h"
#include "Ppbp.h"
#include "SendQueue.h"

#include <cassert>
#include <cstdio>

// ── bitrate adaptation: the rule tests of docs/design/abr.md, section 8.1 ──
namespace abr_test {
using namespace qvideo;
constexpr uint64_t kMs = 1000;
const AbrParams kParams = [] {
  AbrParams p;
  p.startGops = 0;               // the rule tests begin after the start; starts() tests the start
  return p;
}();
const std::vector<uint32_t> kLadder{800, 2000, 5000};
constexpr auto kCongested = AbrState::Congested;
constexpr auto kClean = AbrState::Clean;
constexpr auto kUnclear = AbrState::Unclear;

bool is(const AbrRule::Decision& d, int row, const char* action, uint32_t kbps) {
  const bool ok = d.row == row && std::string(d.action) == action && d.newKbps == kbps;
  if (!ok) {
    std::printf("boundary %d: row %d %s %u, expected row %d %s %u\n", int(d.boundary), d.row, d.action, d.newKbps, row, action, kbps);
  }
  return ok;
}

AbrRule rule(uint32_t start = 5000, std::vector<uint32_t> ladder = kLadder, uint64_t seed = 1) {
  return AbrRule(kParams, AbrMode::Full, std::move(ladder), start, seed);
}

// Clean GOPs until the rule goes up; the boundary of the UP.
uint64_t cleanUntilUp(AbrRule& r, uint32_t lo, uint32_t hi) {
  for (uint32_t n = 1;; ++n) {
    const auto d = r.decide(kClean, 0, 0);
    if (std::string(d.action) == "UP") {
      assert(n == d.wait && n >= lo && n <= hi && d.cleanCount == n);
      return d.boundary;
    }
    assert(n < hi);
  }
}

AbrState stateOf(const std::string& ticks, bool skip = false) {  // L late, T on time, - neither
  std::deque<AbrTick> last;
  for (char c : ticks) {
    AbrTick t;
    t.late = c == 'L';
    t.onTime = c == 'T';
    last.push_back(t);
    if (last.size() > kParams.holdTicks) {
      last.pop_front();
    }
  }
  return AbrRule::state(kParams, last, skip);
}

uint32_t downTo(uint32_t from, double rMbps) {
  auto r = AbrRule(kParams, AbrMode::Full, {800, 2000, 5000, 10000}, from, 1);
  const auto d = r.decide(kCongested, rMbps * 1000, 0);
  assert(d.row == 3 && d.oldKbps == from);
  return d.newKbps;
}

void measurements() {
  // A1: minRTT 100 ms, now 10.280 s, the oldest unacknowledged frame ready at 10.000 s
  AbrMeasure a(kParams);
  a.ready(4, {120, 4, true, 5000, 9000, 10'000 * kMs});
  a.sent(4, 10'001 * kMs);
  auto t = a.tick(10'280 * kMs, 100 * kMs);
  assert(t.late && !t.onTime && t.dUs == 180 * kMs && t.qUs == 0);
  // A2: everything acknowledged
  assert(!a.acked(4, 8999, 10'281 * kMs) && a.acked(4, 1, 10'282 * kMs));
  t = a.tick(10'500 * kMs, 100 * kMs);
  assert(!t.late && t.onTime && t.dUs == 0 && t.qUs == 0);
  // no frame old enough yet: on time and not late; Q counts from the first byte that really leaves
  AbrMeasure b(kParams);
  b.ready(0, {0, 0, true, 5000, 100, 0});
  t = b.tick(100 * kMs, 100 * kMs);
  assert(!t.late && t.onTime && t.qUs == 100 * kMs && t.dUs == 0);
  // a dropped frame makes the tick late, and does not count in D and Q
  b.dropped(0, "expired", 101 * kMs);
  t = b.tick(300 * kMs, 100 * kMs);
  assert(t.late && !t.onTime && t.dUs == 0 && t.qUs == 0);
  // A19: one frame waits for 300 ms, the others are on time: clean although D > 100 ms
  AbrMeasure c(kParams);
  std::deque<AbrTick> last;
  for (uint64_t k = 0; k < 30; ++k) {
    const uint64_t now = k * 33 * kMs;
    if (k >= 3) {
      c.acked(k - 3 == 20 ? 999 : k - 3, 100, now);  // about 100 ms after it was ready; frame 20 is not acknowledged
    }
    last.push_back(c.tick(now, 90 * kMs));
    if (last.size() > 6) {
      last.pop_front();
    }
    c.ready(k, {k, 0, k == 0, 5000, 100, now});
    c.sent(k, now);
  }
  assert(last.back().dUs > 100 * kMs && AbrRule::state(kParams, last, false) == kClean);

  // R: 12500 bytes per tick of 33 ms = 3030 kb/s, from the 6th late tick on; bytes before the run do not count
  AbrMeasure d(kParams);
  d.ready(1, {0, 0, true, 5000, 10'000'000, 0});
  d.acked(1, 700'000, 1);
  uint64_t now = 300 * kMs;
  for (int k = 0; k < 40; ++k, now += 33 * kMs) {
    d.acked(1, 12'500, now);
    t = d.tick(now, 100 * kMs);
    assert(t.late && (k < 5 ? t.rKbps == 0 : std::abs(t.rKbps - 3030) < 1));
  }
  // only the last 500 ms count
  for (int k = 0; k < 17; ++k, now += 33 * kMs) {
    d.acked(1, 6'250, now);
    t = d.tick(now, 100 * kMs);
  }
  assert(std::abs(t.rKbps - 1515) < 1);
  // it falls to 0 when nothing arrives for 500 ms
  for (int k = 0; k < 20; ++k, now += 33 * kMs) {
    t = d.tick(now, 100 * kMs);
  }
  assert(t.rKbps == 0);
}

// The frames of a sender that waitedTooLong drops at `now`. started: frames of which a byte has left
std::vector<uint64_t> skipped(AbrMeasure& m, uint64_t now) {
  std::vector<uint64_t> out;
  for (const auto& [stream, f] : m.frames()) {
    if (!f.settled() && waitedTooLong(f.sentUs != 0, f.readyUs, now, 500 * kMs)) {
      out.push_back(f.index);
    }
  }
  for (const uint64_t i : out) {
    m.dropped(i, "expired", now);
  }
  return out;
}

void starts() {
  // the boundaries 1 and 2 s after the start do not lower the quality, the one after 3 s does
  AbrRule r(AbrParams{}, AbrMode::Full, kLadder, 5000, 1);
  assert(is(r.decide(kCongested, 900, 500), 0, "START", 5000));
  assert(is(r.decide(kCongested, 900, 500), 0, "START", 5000));
  assert(is(r.decide(kCongested, 900, 500), 3, "DOWN", 800));
}

void skips() {
  using Frames = std::vector<uint64_t>;
  const auto queue = [](std::vector<std::pair<uint64_t, uint64_t>> frames) {  // (index, ready in ms)
    AbrMeasure m(kParams);
    for (const auto& [i, readyMs] : frames) {
      m.ready(i, {i, i / 30, i % 30 == 0, 5000, 1000, readyMs * kMs});
    }
    return m;
  };
  // A15: frame 13 has waited 467 ms and stays; it is the oldest one now
  auto a15 = queue({{12, 1000}, {13, 1033}});
  assert(skipped(a15, 1499 * kMs).empty() && skipped(a15, 1500 * kMs) == Frames{12});
  assert(a15.tick(1500 * kMs, 100 * kMs).qUs == 467 * kMs);
  // A16: the keyframe is partly sent, so it is finished; the ones behind it are checked one by one
  auto a16 = queue({{30, 1000}, {31, 1033}, {32, 1067}});
  a16.sent(30, 1100 * kMs);
  assert(skipped(a16, 1540 * kMs) == Frames{31} && !a16.frames().at(30).settled());
  assert(a16.acked(30, 1000, 1700 * kMs));
  // A17: an unsent keyframe goes like any other frame, frame 1 of its GOP stays
  auto a17 = queue({{30, 1000}, {31, 1033}});
  assert(skipped(a17, 1500 * kMs) == Frames{30} && !a17.frames().at(31).settled());
  // A18: 533, 500 and 467 ms
  auto a18 = queue({{4, 1000}, {5, 1033}, {6, 1066}});
  assert((skipped(a18, 1533 * kMs) == Frames{4, 5}) && !a18.frames().at(6).settled());
}

void decisions() {
  // A3
  assert(downTo(5000, 3.5) == 2000 && downTo(10000, 4) == 2000 && downTo(5000, 2.2) == 800);
  assert(downTo(5000, 7) == 2000 && downTo(2000, 0.9) == 800 && downTo(800, 0.5) == 800);
  assert(downTo(5000, 0) == 2000);  // R not known: one step
  // A4, A5, A6, and a SKIP
  assert(stateOf("LLLLLLLLLL--------------TTTTTT") == kClean);
  assert(stateOf("LL-LLL") == kUnclear);
  assert(stateOf("TLTTLT") == kClean);
  assert(stateOf("LLLLLL") == kCongested && stateOf("TTTTTT", true) == kCongested && stateOf("LLLLL") == kUnclear);
  // A7, A8
  auto r = rule();
  assert(is(r.decide(kCongested, 3500, 400), 3, "DOWN", 2000));
  assert(is(r.decide(kCongested, 3500, 300), 2, "HOLD", 2000));
  auto r8 = rule();
  r8.decide(kCongested, 3500, 400);
  assert(is(r8.decide(kCongested, 2200, 300), 2, "DOWN", 800));
  // A9: a second HOLD needs a smaller D
  assert(is(r.decide(kCongested, 3500, 320), 2, "DOWN", 800));
  auto r9 = rule();
  r9.decide(kCongested, 3500, 400);
  r9.decide(kCongested, 3500, 300);
  assert(is(r9.decide(kCongested, 3500, 280), 2, "HOLD", 2000));
  assert(is(r9.decide(kUnclear, 3500, 0), 5, "STAY", 2000));
  assert(is(r9.decide(kCongested, 3500, 900), 3, "DOWN", 800));  // the previous boundary was none of the three
  // A10: congestion 3 boundaries after the UP
  auto r10 = rule(800);
  uint64_t up = cleanUntilUp(r10, 3, 6);
  r10.decide(kUnclear, 0, 0);
  r10.decide(kUnclear, 0, 0);
  auto d = r10.decide(kCongested, 900, 200);
  assert(d.boundary == up + 3 && is(d, 1, "FAILED_UP", 800) && d.range.first == 6 && d.range.second == 12);
  // A11: 4 boundaries after it
  auto r11 = rule(800);
  up = cleanUntilUp(r11, 3, 6);
  for (int i = 0; i < 3; ++i) {
    r11.decide(kUnclear, 0, 0);
  }
  d = r11.decide(kCongested, 900, 200);
  assert(d.boundary == up + 4 && is(d, 3, "DOWN", 800) && d.range.first == 3 && d.range.second == 6);
  // A12: the failed UP is forgotten, so the next congested boundary counts as an ordinary one
  auto r12 = rule(2000);
  cleanUntilUp(r12, 3, 6);
  d = r12.decide(kCongested, 3500, 200);
  assert(is(d, 1, "FAILED_UP", 2000) && d.range.first == 6);
  d = r12.decide(kCongested, 3500, 300);
  assert(is(d, 2, "HOLD", 2000) && d.range.first == 6);
  // A13
  auto r13 = rule(800);
  const std::vector<std::pair<uint32_t, uint32_t>> before{{3, 6}, {6, 12}, {12, 24}}, after{{6, 12}, {12, 24}, {12, 24}};
  for (size_t i = 0; i < 3; ++i) {
    cleanUntilUp(r13, before[i].first, before[i].second);
    d = r13.decide(kCongested, 900, 200);
    assert(is(d, 1, "FAILED_UP", 800) && d.range == after[i]);
  }
  // A14: 30 boundaries after an UP without a congested one
  auto r14 = rule(2000);
  cleanUntilUp(r14, 3, 6);
  r14.decide(kCongested, 2200, 200);
  up = cleanUntilUp(r14, 6, 12);
  for (int i = 1; i < 30; ++i) {
    assert(r14.decide(i % 7 ? kClean : kUnclear, 0, 0).range.first == 6);
  }
  d = r14.decide(kClean, 0, 0);
  assert(d.boundary == up + 30 && d.range.first == 3 && d.range.second == 6);
  // the switches of the tests
  AbrRule noUp(kParams, AbrMode::NoUp, kLadder, 2000, 1), fixed(kParams, AbrMode::Fixed, kLadder, 2000, 1);
  for (int i = 0; i < 100; ++i) {
    assert(is(noUp.decide(kClean, 0, 0), 4, "STAY", 2000));
  }
  assert(is(noUp.decide(kCongested, 900, 200), 3, "DOWN", 800));
  assert(is(fixed.decide(kCongested, 900, 200), 0, "STAY", 2000));
}

// A20: the same acknowledgements and seed give the same decisions, whatever the controller reports; and the logs add up.
std::vector<std::string> session(uint64_t cwnd) {
  std::vector<std::string> out(3);
  const auto to = [&out](int i) { return [&out, i](const std::string& row) { out[size_t(i)] += row; }; };
  Abr abr(kParams, AbrMode::Full, {500, 5000, 800, 2000, 10000}, 5000, 5000, abrSeed(1, "a"), to(0), to(1), to(2));
  assert(abr.kbps() == 5000);
  uint64_t now = 0;
  for (uint64_t k = 0; k < 1800; ++k, now = k * 33'333) {
    const bool slow = k >= 300 && k < 600;
    for (const uint64_t wait : {4, 12}) {  // about 100 ms and 370 ms after a frame was ready
      if (k >= wait && (wait == 12) == (k - wait >= 300 && k - wait < 600)) {
        abr.acked(k - wait, 1000, now);
      }
    }
    abr.next(now, k, k % 30 == 0, {100'000, 90'000, 100'000, cwnd, cwnd / 2, cwnd > 5000});
    abr.ready(k, k, k / 30, k % 30 == 0, 1000, now);
    abr.sent(k, now + (slow ? 200'000 : 1000));
  }
  abr.finish();
  return out;
}

void sessions() {
  const auto p = abrParams("75:30:10:5:0.7:3:30:2:5-15/6-12/12-24");
  assert(p && p->highUs == 75'000 && p->clearUs == 30'000 && p->holdTicks == 10 && p->onTimeTicks == 5 && p->safety == 0.7);
  assert(p->trialGops == 3 && p->stableGops == 30 && p->waitGops.size() == 3 && p->waitGops[2] == std::make_pair(12u, 24u));
  assert(!abrParams("") && !abrParams("100:50:6:7:0.8:3:30:3:3-6") && !abrParams("100:50:6:4:0.8:3:30:3:6-3"));
  const auto a = session(1000), b = session(900'000);
  assert(a[0] == b[0] && a[2] == b[2] && a[1] != b[1]);
  assert(std::count(a[0].begin(), a[0].end(), '\n') == 1801 && std::count(a[1].begin(), a[1].end(), '\n') == 1801);
  assert(std::count(a[2].begin(), a[2].end(), '\n') == 60);
  assert(a[2].find(",DOWN,5000,") != std::string::npos && a[2].find(",UP,") != std::string::npos);
  assert(abrSeed(1, "a") != abrSeed(1, "b") && abrSeed(1, "a") != abrSeed(2, "a"));
}
}  // namespace abr_test

int main() {
  abr_test::measurements();
  abr_test::skips();
  abr_test::starts();
  abr_test::decisions();
  abr_test::sessions();
  qvideo::VideoParams p;
  p.rateKbps = 2500;
  double total = 0;
  double key = 0, other = 0;
  const uint64_t frames = 30 * 600; // 10 min
  for (uint64_t k = 0; k < frames; ++k) {
    const double s = qvideo::frameSize(p, k);
    total += s;
    (k % p.gopFrames == 0 ? key : other) += s;
  }
  const double rate = total * 8 / (frames / double(p.fps)) / 1000;
  assert(std::abs(rate - 2500) / 2500 < 0.02);
  const double ratio = (key / (frames / p.gopFrames)) / (other / (frames - frames / p.gopFrames));
  assert(ratio > 3.5 && ratio < 4.5);
  assert(qvideo::frameSize(p, 123) == qvideo::frameSize(p, 123));

  assert(qvideo::parseRequest("QV1 sub-1 2500 0"));
  assert(qvideo::parseRequest("QV1 sub-1 2500 0 123456")->recvBasisUs == 123456);
  assert(!qvideo::parseRequest("QV1 sub-1 2500 0 -5"));
  assert(!qvideo::parseRequest("QV1 ../x 2500 0"));
  assert(!qvideo::parseRequest("QV1 sub 0 0"));
  assert(!qvideo::parseRequest("XX1 sub 2500 0"));

  // 33 ms frames, 100 ms buffer: frames 0..9 on time, frame 10 arrives 50 ms late.
  qvideo::Playback pb(33000, 100000);
  for (uint64_t k = 0; k < 10; ++k) {
    assert(pb.onFrame(k, k * 33000) <= 0);
  }
  assert(pb.onFrame(10, 10 * 33000 + 100000 + 50000) == 50000);
  assert(pb.stalls() == 1 && pb.stallUs() == 50000);
  assert(pb.onFrame(11, 11 * 33000 + 100000 + 50000) <= 0);
  assert(pb.stalls() == 1);
  // Stream starts at 10 s, phase 0.5 s, 30 fps, keyframe every 60 frames.
  const qvideo::Schedule sched{10'000'000, 500'000, 30, 60};
  assert(sched.timeUs(0) == 10'500'000 && sched.timeUs(60) == 12'500'000);
  assert(sched.firstFrame(9'000'000) == 0);   // connected before the start
  assert(sched.firstFrame(10'500'000) == 0);  // exactly at frame 0
  assert(sched.firstFrame(11'000'000) == 60); // mid-GOP: next keyframe
  assert(sched.firstFrame(12'500'001) == 120);
  // PPBP: long-run offered load converges to the mean; a seed fixes the bursts.
  const qvideo::PpbpParams pp{20.0, 2.0, 0.5, 0.7, 5000.0, 7};
  const auto bursts = qvideo::ppbpBursts(pp);
  double busy = 0;
  for (const auto& b : bursts) {
    assert(b.startS >= 0 && b.durationS > 0 && b.startS + b.durationS <= pp.durationS + 1e-9);
    busy += b.durationS;
  }
  const double load = busy * pp.burstMbps / pp.durationS;
  assert(std::abs(load - pp.meanMbps) / pp.meanMbps < 0.1);
  const auto again = qvideo::ppbpBursts(pp);
  assert(again.size() == bursts.size() && again.back().startS == bursts.back().startS);
  // Send queue: 30 frames per GOP, 1 s limit. GOP 0 waits too long.
  {
    qvideo::SendQueue q(1'000'000);
    std::vector<qvideo::QueuedFrame> dropped;
    for (uint64_t k = 0; k < 40; ++k) {
      q.push({k, k / 30, k % 30 == 0, 1000, k * 33'333}, dropped);
    }
    assert(dropped.empty() && q.bytes() == 40'000);
    q.dropStale(1'100'000, dropped);  // frame 0 is 1.1 s old: all of GOP 0 goes
    assert(dropped.size() == 30 && q.front().index == 30 && q.front().keyframe);
    dropped.clear();
    q.dropStale(1'200'000, dropped);  // frame 30 is only 0.2 s old
    assert(dropped.empty() && q.bytes() == 10'000);
    // A drop in the middle of GOP 1 also drops its later frames as they are produced.
    q.dropStale(2'200'000, dropped);
    assert(dropped.size() == 10 && q.empty());
    dropped.clear();
    q.push({40, 1, false, 1000, 2'300'000}, dropped);
    assert(dropped.size() == 1 && q.empty());
    q.push({60, 2, true, 1000, 2'400'000}, dropped);
    assert(!q.empty() && q.front().index == 60);
    qvideo::SendQueue unlimited(0);
    unlimited.push({0, 0, true, 1000, 0}, dropped);
    unlimited.dropStale(100'000'000, dropped);
    assert(!unlimited.empty());
  }

  // Playback after a sender skip: frames 5..9 were dropped, keyframe 10 says so.
  {
    qvideo::Playback skip(33000, 100000);
    for (uint64_t k = 0; k < 5; ++k) {
      skip.onFrame(k, k * 33000);
    }
    skip.onFrame(10, 10 * 33000, 5);
    assert(skip.skipped() == 5 && skip.stalls() == 0);
    assert(skip.bufferUs(10 * 33000) > 0);  // contiguous through the skip
  }
  // Reordering across GOP streams is not a skip: keyframe 10 first, then 8, 9.
  {
    qvideo::Playback reorder(33000, 100000);
    for (uint64_t k = 0; k < 8; ++k) {
      reorder.onFrame(k, k * 33000);
    }
    reorder.onFrame(10, 8 * 33000);
    reorder.onFrame(8, 9 * 33000);
    reorder.onFrame(9, 9 * 33000);
    assert(reorder.skipped() == 0 && reorder.stalls() == 0);
  }
  std::puts("qvideo selftest ok");
  return 0;
}
