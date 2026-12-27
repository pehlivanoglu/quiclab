#pragma once

// Sender-side bitrate adaptation of one client (docs/design/abr.md). Pure: no sockets, no clocks and nothing of the
// congestion controller in it, so the testbed (Server.cpp) and the simulator (video_quic.h) use the same code and
// SelfTest.cpp tests it alone. All times are microseconds.
//
//   AbrMeasure   what a client's frames say at a tick: late, on time, D, Q, R
//   AbrRule      the decision at a GOP boundary
//   Abr          both, with the three logs

#include "Common.h"

#include <algorithm>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace qvideo {

struct AbrParams {
  uint64_t highUs{100'000};      // HIGH: a frame not acknowledged this long after minRTT is late
  uint64_t clearUs{50'000};      // CLEAR: a frame acknowledged this long after minRTT is on time
  uint32_t holdTicks{6};         // HOLD: so many late ticks in a row mean congestion
  uint32_t onTimeTicks{4};       // ON_TIME: so many of the last holdTicks must be on time for a clean GOP
  double safety{0.8};            // SAFETY: share of the measured rate that the video may use
  uint64_t trialGops{3};         // TRIAL: an UP that is followed by congestion so soon has failed
  uint64_t stableGops{30};       // STABLE: after so many calm GOPs the waiting time is short again
  uint64_t startGops{3};         // START: in a client's first GOPs, so many, the quality does not go down: the controller is still speeding up
  uint64_t rateWindowUs{500'000};
  std::vector<std::pair<uint32_t, uint32_t>> waitGops{{3, 6}, {6, 12}, {12, 24}};  // WAIT: at first, after one failed UP, after more
};

// "high_ms:clear_ms:hold_ticks:on_time_ticks:safety:trial_gops:stable_gops:start_gops:lo-hi/lo-hi/...", as AbrConfig.text() writes it
inline std::optional<AbrParams> abrParams(const std::string& text) {
  AbrParams p;
  std::istringstream in(text);
  char c = 0;
  double highMs = 0, clearMs = 0;
  if (!(in >> highMs >> c >> clearMs >> c >> p.holdTicks >> c >> p.onTimeTicks >> c >> p.safety >> c >> p.trialGops >> c >>
        p.stableGops >> c >> p.startGops >> c) ||
      highMs <= 0 || clearMs <= 0 || p.holdTicks == 0 || p.onTimeTicks == 0 || p.onTimeTicks > p.holdTicks || p.safety <= 0) {
    return std::nullopt;
  }
  p.highUs = uint64_t(highMs * 1000);
  p.clearUs = uint64_t(clearMs * 1000);
  p.waitGops.clear();
  do {
    uint32_t lo = 0, hi = 0;
    if (!(in >> lo >> c >> hi) || lo == 0 || hi < lo) {
      return std::nullopt;
    }
    p.waitGops.emplace_back(lo, hi);
  } while (in >> c);
  return p;
}

enum class AbrMode { Fixed, NoUp, Full };

inline std::optional<AbrMode> abrMode(const std::string& name) {
  if (name == "fixed") return AbrMode::Fixed;
  if (name == "no_up") return AbrMode::NoUp;
  if (name == "full") return AbrMode::Full;
  return std::nullopt;
}

// The same for one client on the testbed and in the simulator.
inline uint64_t abrSeed(uint64_t seed, const std::string& client) {
  uint64_t h = splitmix64(seed);
  for (unsigned char c : client) {
    h = splitmix64(h ^ c);
  }
  return h;
}

// SKIP: a frame of which no byte has left is dropped once it has waited this long. Each frame is judged alone: the ones after it
// are still sent, because the client does not decode video.
inline bool waitedTooLong(bool started, uint64_t readyUs, uint64_t now, uint64_t limitUs) {
  return !started && now >= readyUs + limitUs;
}

// Lost bytes of a frame that has left completely are sent again until the frame is this old, the delivery target. After that
// they come too late, and the frame is dropped if a packet of it is lost.
constexpr uint64_t kResendUs = 600'000;
inline bool tooOldToResend(uint64_t readyUs, uint64_t now, uint64_t limitUs) {
  return now >= readyUs + (limitUs > kResendUs ? limitUs : kResendUs);
}

struct AbrTick {
  bool late{false};
  bool onTime{true};
  uint64_t dUs{0};      // age of the oldest frame not fully acknowledged, less minRTT
  uint64_t qUs{0};      // age of the oldest frame of which no byte has left
  double rKbps{0};      // acknowledged video rate over the late ticks; 0 = not known
};

class AbrMeasure {
 public:
  struct Frame {
    uint64_t index{0};
    uint64_t gop{0};
    bool keyframe{false};
    uint32_t kbps{0};
    uint32_t size{0};
    uint64_t readyUs{0};
    uint64_t sentUs{0};     // first byte; 0 = none has left
    uint64_t ackedUs{0};    // last byte; 0 = not fully acknowledged
    uint64_t droppedUs{0};  // 0 = not dropped
    uint64_t ackedBytes{0};
    std::string reason{};
    bool settled() const { return ackedUs || droppedUs; }
  };

  explicit AbrMeasure(const AbrParams& p) : p_(p) {}

  // Frames are known by their stream; stream ids rise with the frame index.
  void ready(uint64_t stream, Frame f) { frames_.emplace(stream, std::move(f)); }

  void sent(uint64_t stream, uint64_t now) {
    if (auto it = frames_.find(stream); it != frames_.end() && !it->second.sentUs) {
      it->second.sentUs = now;
    }
  }

  // `bytes` of the frame are acknowledged for the first time. The frame, when it is complete now.
  const Frame* acked(uint64_t stream, uint64_t bytes, uint64_t now) {
    ackedBytes_ += bytes;
    auto it = frames_.find(stream);
    if (it == frames_.end() || it->second.settled()) {
      return nullptr;
    }
    Frame& f = it->second;
    f.ackedBytes += bytes;
    if (f.ackedBytes < f.size) {
      return nullptr;
    }
    f.ackedUs = now;
    return &f;
  }

  const Frame* dropped(uint64_t stream, const std::string& reason, uint64_t now) {
    auto it = frames_.find(stream);
    if (it == frames_.end() || it->second.settled()) {
      return nullptr;
    }
    it->second.droppedUs = now;
    it->second.reason = reason;
    return &it->second;
  }

  AbrTick tick(uint64_t now, uint64_t minRttUs) {
    AbrTick t;
    if (const Frame* f = newestBefore(now, minRttUs + p_.highUs)) {
      t.late = !f->ackedUs;
    }
    if (const Frame* f = newestBefore(now, minRttUs + p_.clearUs)) {
      t.onTime = f->ackedUs != 0;
    }
    for (const auto& [_, f] : frames_) {
      if (!f.settled()) {
        const uint64_t age = now - std::min(now, f.readyUs);
        t.dUs = age > minRttUs ? age - minRttUs : 0;
        break;
      }
    }
    for (const auto& [_, f] : frames_) {
      if (!f.settled() && !f.sentUs) {
        t.qUs = now - std::min(now, f.readyUs);
        break;
      }
    }
    rate(now, t.late);
    t.rKbps = rKbps_;
    forget(now, minRttUs);
    return t;
  }

  uint64_t ackedBytes() const { return ackedBytes_; }
  const std::map<uint64_t, Frame>& frames() const { return frames_; }

 private:
  const Frame* newestBefore(uint64_t now, uint64_t ageUs) const {
    for (auto it = frames_.rbegin(); it != frames_.rend(); ++it) {
      if (it->second.readyUs + ageUs <= now) {
        return &it->second;
      }
    }
    return nullptr;
  }

  // R: over the latest unbroken run of late ticks, from its 6th tick on, at most the last 500 ms of it.
  void rate(uint64_t now, bool late) {
    if (!late) {
      inRun_ = false;
      return;
    }
    if (!inRun_) {
      inRun_ = true;
      run_.clear();
      runTicks_ = 0;
      rKbps_ = 0;
    }
    run_.emplace_back(now, ackedBytes_);
    ++runTicks_;
    while (run_.size() > 2 && now - run_.front().first > p_.rateWindowUs) {
      run_.pop_front();
    }
    const uint64_t us = now - run_.front().first;
    if (runTicks_ >= p_.holdTicks && us > 0) {
      rKbps_ = double(ackedBytes_ - run_.front().second) * 8000.0 / double(us);
    }
  }

  // Settled frames are kept while a tick can still ask for them.
  void forget(uint64_t now, uint64_t minRttUs) {
    while (frames_.size() > 1 && frames_.begin()->second.settled() &&
           std::next(frames_.begin())->second.readyUs + minRttUs + p_.highUs <= now) {
      frames_.erase(frames_.begin());
    }
  }

  AbrParams p_;
  std::map<uint64_t, Frame> frames_;
  uint64_t ackedBytes_{0};
  bool inRun_{false};
  uint64_t runTicks_{0};
  std::deque<std::pair<uint64_t, uint64_t>> run_;  // late ticks: (time, bytes acknowledged so far)
  double rKbps_{0};
};

enum class AbrState { Congested, Clean, Unclear };

class AbrRule {
 public:
  struct Decision {
    uint64_t boundary{0};
    AbrState state{AbrState::Unclear};
    int row{0};                    // of the table in docs/design/abr.md; 0 = fixed quality, or START
    const char* action{"STAY"};    // STAY, UP, DOWN, HOLD, FAILED_UP, START
    uint32_t oldKbps{0};
    uint32_t newKbps{0};
    uint32_t cleanCount{0};        // before it is set to 0
    uint32_t wait{0};              // the wait that this count was compared with
    std::pair<uint32_t, uint32_t> range{};  // the range from which the next wait is drawn
  };

  // ladder: this client's renditions, rising; it starts at `start`.
  AbrRule(const AbrParams& p, AbrMode mode, std::vector<uint32_t> ladder, uint32_t start, uint64_t seed)
      : p_(p), mode_(mode), ladder_(std::move(ladder)), random_(seed) {
    at_ = size_t(std::find(ladder_.begin(), ladder_.end(), start) - ladder_.begin());
    at_ = std::min(at_, ladder_.size() - 1);
    restart();
  }

  uint32_t kbps() const { return ladder_[at_]; }

  static AbrState state(const AbrParams& p, const std::deque<AbrTick>& last, bool skip) {
    const auto n = uint32_t(last.size());
    const auto late = uint32_t(std::count_if(last.begin(), last.end(), [](const AbrTick& t) { return t.late; }));
    const auto onTime = uint32_t(std::count_if(last.begin(), last.end(), [](const AbrTick& t) { return t.onTime; }));
    if (skip || (n >= p.holdTicks && late == n)) {
      return AbrState::Congested;
    }
    return onTime >= p.onTimeTicks ? AbrState::Clean : AbrState::Unclear;
  }

  Decision decide(AbrState state, double rKbps, uint64_t dUs) {
    Decision d;
    d.boundary = ++boundary_;
    d.state = state;
    d.oldKbps = d.newKbps = kbps();
    if (mode_ == AbrMode::Fixed) {
      return d;
    }
    const Last before = last_;
    last_ = Last::Other;
    const bool congested = state == AbrState::Congested;
    if (congested) {
      calmFrom_.reset();
    } else if (calmFrom_ && boundary_ - *calmFrom_ >= p_.stableGops) {
      range_ = 0;
    }
    bool again = true;
    if (congested && boundary_ < p_.startGops) {
      d.action = "START";
    } else if (congested && upAt_ && boundary_ - *upAt_ <= p_.trialGops) {
      d.row = 1;
      d.action = "FAILED_UP";
      at_ = upFrom_;
      upAt_.reset();
      range_ = std::min(range_ + 1, p_.waitGops.size() - 1);
      last_ = Last::Down;
    } else if (congested && before != Last::Other) {
      d.row = 2;
      if (kbps() <= p_.safety * rKbps && (before != Last::Hold || dUs < holdDUs_)) {
        d.action = "HOLD";
        last_ = Last::Hold;
        holdDUs_ = dUs;
      } else {
        down(d, rKbps);
      }
    } else if (congested) {
      d.row = 3;
      down(d, rKbps);
    } else if (state == AbrState::Clean) {
      d.row = 4;
      d.cleanCount = ++clean_;
      d.wait = wait_;
      again = false;
      if (mode_ == AbrMode::Full && clean_ >= wait_ && at_ + 1 < ladder_.size()) {
        d.action = "UP";
        upFrom_ = at_++;
        upAt_ = calmFrom_ = boundary_;
        again = true;
      }
    } else {
      d.row = 5;
    }
    if (d.row != 4) {
      d.cleanCount = clean_;
      d.wait = wait_;
    }
    if (again) {
      restart();
    }
    d.newKbps = kbps();
    d.range = p_.waitGops[range_];
    return d;
  }

 private:
  enum class Last { Other, Down, Hold };  // what the previous boundary did; Down: DOWN or FAILED UP

  void restart() {
    const auto [lo, hi] = p_.waitGops[range_];
    random_ = splitmix64(random_);
    clean_ = 0;
    wait_ = lo + uint32_t(random_ % (hi - lo + 1));
  }

  // The highest rendition that fits the measured rate, at least one step below this one.
  void down(Decision& d, double rKbps) {
    last_ = Last::Down;
    if (at_ == 0) {
      return;
    }
    d.action = "DOWN";
    --at_;
    if (rKbps > 0) {
      while (at_ > 0 && ladder_[at_] > p_.safety * rKbps) {
        --at_;
      }
    }
  }

  AbrParams p_;
  AbrMode mode_;
  std::vector<uint32_t> ladder_;
  uint64_t random_;
  size_t at_{0};
  size_t range_{0};
  uint64_t boundary_{0};
  uint32_t clean_{0};
  uint32_t wait_{0};
  std::optional<uint64_t> upAt_;      // boundary of the last UP, until it has failed
  size_t upFrom_{0};
  std::optional<uint64_t> calmFrom_;  // boundary of the last UP, if there was no congestion since
  Last last_{Last::Other};
  uint64_t holdDUs_{0};
};

// For the log only: the rule never sees these.
struct AbrTransport {
  uint64_t srttUs{0}, minRttUs{0}, latestRttUs{0}, cwnd{0}, inflight{0};
  bool appLimited{false};
};

class Abr {
 public:
  static constexpr const char* kFrames = "index,gop,keyframe,rate_kbps,size,ready_us,first_sent_us,acked_us,dropped_us,reason\n";
  static constexpr const char* kTicks = "t_us,index,late,on_time,d_us,q_us,srtt_us,min_rtt_us,latest_rtt_us,acked_bytes,cwnd_bytes,inflight_bytes,app_limited\n";
  static constexpr const char* kBoundaries =
      "t_us,boundary,index,state,row,action,old_kbps,new_kbps,r_kbps,d_us,clean_count,wait_gops,range_min,range_max,skip,seed\n";
  using Write = std::function<void(const std::string&)>;

  // ladder: of the server; top: the client's highest rendition; start: where it begins.
  Abr(const AbrParams& p, AbrMode mode, std::vector<uint32_t> ladder, uint32_t top, uint32_t start, uint64_t seed,
      Write frames, Write ticks, Write boundaries)
      : p_(p), seed_(seed), measure_(p), rule_(p, mode, upTo(std::move(ladder), top), start, seed),
        frames_(std::move(frames)), ticks_(std::move(ticks)), boundaries_(std::move(boundaries)) {
    frames_(kFrames);
    ticks_(kTicks);
    boundaries_(kBoundaries);
  }

  // Frame `index` is ready and not yet given to QUIC. Returns the rendition it is encoded in.
  uint32_t next(uint64_t now, uint64_t index, bool keyframe, const AbrTransport& c) {
    const AbrTick t = measure_.tick(now, c.minRttUs);
    last_.push_back(t);
    if (last_.size() > p_.holdTicks) {
      last_.pop_front();
    }
    std::ostringstream row;
    row << now << ',' << index << ',' << int(t.late) << ',' << int(t.onTime) << ',' << t.dUs << ',' << t.qUs << ','
        << c.srttUs << ',' << c.minRttUs << ',' << c.latestRttUs << ',' << measure_.ackedBytes() << ',' << c.cwnd << ','
        << c.inflight << ',' << int(c.appLimited) << '\n';
    ticks_(row.str());
    if (!keyframe) {
      return rule_.kbps();
    }
    if (started_) {
      const auto d = rule_.decide(AbrRule::state(p_, last_, skip_), t.rKbps, t.dUs);
      static const char* const kState[] = {"congested", "clean", "unclear"};
      std::ostringstream b;
      b << now << ',' << d.boundary << ',' << index << ',' << kState[int(d.state)] << ',' << d.row << ',' << d.action << ','
        << d.oldKbps << ',' << d.newKbps << ',' << uint64_t(t.rKbps) << ',' << t.dUs << ',' << d.cleanCount << ',' << d.wait
        << ',' << d.range.first << ',' << d.range.second << ',' << int(skip_) << ',' << seed_ << '\n';
      boundaries_(b.str());
    }
    started_ = true;
    skip_ = false;
    return rule_.kbps();
  }

  void ready(uint64_t stream, uint64_t index, uint64_t gop, bool keyframe, uint32_t size, uint64_t now) {
    measure_.ready(stream, {index, gop, keyframe, rule_.kbps(), size, now});
  }
  void sent(uint64_t stream, uint64_t now) { measure_.sent(stream, now); }
  void acked(uint64_t stream, uint64_t bytes, uint64_t now) { log(measure_.acked(stream, bytes, now)); }

  // unsent: no byte of the frame had left, so it was dropped because it waited too long (a SKIP).
  void dropped(uint64_t stream, bool unsent, uint64_t now) {
    log(measure_.dropped(stream, unsent ? "expired" : "lost", now));
    if (unsent) {
      skip_ = true;
    }
  }

  // At the end: the frames that are still on their way.
  void finish() {
    for (const auto& [_, f] : measure_.frames()) {
      if (!f.settled()) {
        log(&f);
      }
    }
  }

  uint32_t kbps() const { return rule_.kbps(); }

 private:
  static std::vector<uint32_t> upTo(std::vector<uint32_t> ladder, uint32_t top) {
    std::sort(ladder.begin(), ladder.end());
    ladder.erase(std::upper_bound(ladder.begin(), ladder.end(), top), ladder.end());
    return ladder;
  }

  void log(const AbrMeasure::Frame* f) {
    if (!f) {
      return;
    }
    std::ostringstream row;
    const auto time = [&row](uint64_t t) {
      if (t) {
        row << t;
      }
      row << ',';
    };
    row << f->index << ',' << f->gop << ',' << int(f->keyframe) << ',' << f->kbps << ',' << f->size << ',' << f->readyUs << ',';
    time(f->sentUs);
    time(f->ackedUs);
    time(f->droppedUs);
    row << f->reason << '\n';
    frames_(row.str());
  }

  AbrParams p_;
  uint64_t seed_;
  AbrMeasure measure_;
  AbrRule rule_;
  Write frames_, ticks_, boundaries_;
  std::deque<AbrTick> last_;
  bool started_{false};
  bool skip_{false};
};

}  // namespace qvideo
