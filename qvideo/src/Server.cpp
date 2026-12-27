// qvideo-server: live synthetic video over plain QUIC (mvfst).
//
// One connection = one client, whose bitrate moves on the ladder at keyframes (--abr;
// the rule is Abr.h). Frames are
// produced on a wall-clock-aligned live schedule (all clients of one rendition
// and phase see the same encoder output), one unidirectional stream per frame.
// The app never waits for the transport: frames go to QUIC as they are
// "encoded", so a congested path builds sender-side backlog like a live encoder.
// There is no queue in front of QUIC. A frame of which no byte has left
// within --send_buffer_ms is cancelled in QUIC (stream reset), and after that time a
// frame that has left once is not sent again. Every frame counts by itself; the dependency of P-frames on earlier frames is not modelled.

#include "Abr.h"
#include "Common.h"

#include <folly/Synchronized.h>
#include <folly/init/Init.h>
#include <folly/io/async/AsyncSignalHandler.h>
#include <folly/io/async/AsyncTimeout.h>
#include <folly/io/async/EventBase.h>
#include <gflags/gflags.h>
#include <glog/logging.h>
#include <proxygen/httpserver/samples/hq/FizzContext.h>
#include <quic/priority/HTTPPriorityQueue.h>
#include <quic/congestion_control/ServerCongestionControllerFactory.h>
#include <quic/observer/SocketObserverTypes.h>
#include <quic/server/QuicServer.h>
#include <quic/server/QuicServerTransport.h>
#include <quic/server/ThreadedQuicServer.h>
#include <quic/state/StateData.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <csignal>
#include <deque>
#include <filesystem>
#include <limits>
#include <map>

DEFINE_string(host, "0.0.0.0", "listen address");
DEFINE_int32(port, 4433, "listen UDP port");
DEFINE_bool(copa_rtt_standing, false, "copa: queue from the lowest RTT of the last half RTT (mvfst copaUseRttStanding)");
DEFINE_string(cc, "bbr", "mvfst congestion controller (bbr, bbr2, bbr3, copa, cubic, newreno, ...)");
DEFINE_string(ladder_kbps, "500,1000,2500,5000,8000,12000", "allowed renditions");
DEFINE_int32(fps, 30, "frames per second");
DEFINE_int32(gop_ms, 1000, "GOP duration (keyframe interval)");
DEFINE_double(ip_ratio, 4.0, "mean I-frame / mean P-frame size");
DEFINE_double(size_sigma, 0.2, "lognormal sigma of per-frame size noise");
DEFINE_uint64(seed, 1, "frame size seed");
DEFINE_int32(stats_ms, 50, "sender CC stats sampling interval");
DEFINE_int32(workers, 1, "QUIC worker threads (one EventBase each)");
DEFINE_int32(send_buffer_ms, 500, "after this time a frame is cancelled if no byte of it has left; one that has left is not sent again after 600 ms; 0 = never");
DEFINE_string(abr, "fixed", "bitrate adaptation: full, no_up (never goes up) or fixed (the rule only logs)");
DEFINE_string(abr_params, "100:50:6:4:0.8:3:30:3:3-6/6-12/12-24", "values of the adaptation rule, see abrParams in Abr.h");
DEFINE_uint64(start_unix_us, 0, "stream start (CLOCK_REALTIME us) shared by all clients; 0 = now");
DEFINE_string(out_dir, "/tmp/qvideo-server", "per-connection logs");
DEFINE_bool(record_acks, true, "write per-ACK detector inputs (<client>-acks.csv, -sent.csv)");
DEFINE_bool(owd, true, "write exact one-way delay per 5 ms (<client>-owd.csv) from ACK receive timestamps");
DEFINE_string(pause, "",
              "client@start_s+duration_s,...: no frame due in the window is produced for that client; "
              "production resumes at the first keyframe due at or after the end (suite v4 pause)");
DEFINE_bool(pkt_log, false,
            "GT-Q t_obs log: every sent packet (<client>-pkts.csv) and every ACK's newly acked "
            "packet numbers (<client>-pktacks.csv); recording only");

namespace {

using quic::QuicError;
using quic::StreamId;

struct Config {
  std::vector<uint32_t> ladder;
  uint64_t startUs{0};
  qvideo::AbrMode abrMode{qvideo::AbrMode::Fixed};
  qvideo::AbrParams abrParams;
  quic::samples::FizzServerContextPtr fizz;
  // --pause: client id -> [start_us, end_us) windows on the stream clock (since startUs).
  std::map<std::string, std::vector<std::pair<uint64_t, uint64_t>>> pauses;
};

// "client@start_s+duration_s,..." -> windows; false on any malformed entry.
bool parsePauses(const std::string& text, Config& cfg) {
  std::istringstream in(text);
  std::string item;
  while (std::getline(in, item, ',')) {
    const auto at = item.rfind('@');
    const auto plus = item.rfind('+');
    if (at == std::string::npos || plus == std::string::npos || plus < at || at == 0) {
      return false;
    }
    try {
      const double a = std::stod(item.substr(at + 1, plus - at - 1));
      const double d = std::stod(item.substr(plus + 1));
      if (a < 0 || d <= 0) {
        return false;
      }
      cfg.pauses[item.substr(0, at)].emplace_back(uint64_t(a * 1e6), uint64_t((a + d) * 1e6));
    } catch (const std::exception&) {
      return false;
    }
  }
  return true;
}

// TransportInfo has no pacing rate (its pacingInterval is the time until the
// next write); the pacer reports its rate through this observer event.
class PacingObserver : public quic::ManagedObserver {
 public:
  PacingObserver()
      : quic::ManagedObserver(EventSetBuilder().enable(Events::pacingRateUpdatedEvents).build()) {}

  void pacingRateUpdated(quic::QuicSocketLite*, const PacingRateUpdateEvent& e) noexcept override {
    packetsPerInterval = e.packetsPerInterval;
    interval = e.interval;
  }

  // 0 when the pacer is not limiting (zero interval) or has not reported yet.
  uint64_t rateBps(uint64_t mss) const {
    return interval.count() > 0 ? packetsPerInterval * mss * 8 * 1000000 / uint64_t(interval.count()) : 0;
  }

  uint64_t packetsPerInterval{0};
  std::chrono::microseconds interval{0};
};

constexpr std::chrono::microseconds kExpiryCheck{5000};

// Processing order across all connections, so an offline replay interleaves
// sends and ACKs of every flow exactly as they happened.
std::atomic<uint64_t> gSeq{0};

int64_t monoUs(quic::TimePoint time) {
  return std::chrono::duration_cast<std::chrono::microseconds>(time.time_since_epoch()).count();
}

const char* bbrPhase(const quic::QuicConnectionStateBase* conn) {
  if (!conn || !conn->congestionController) {
    return "unknown";
  }
  quic::CongestionControllerStats stats{};
  conn->congestionController->getStats(stats);
  switch (conn->congestionController->type()) {
    case quic::CongestionControlType::BBR2:
    // BBR3 reports the same state values through bbr2Stats.
    case quic::CongestionControlType::BBR3: {
      static const char* const kNames[] = {"startup", "drain", "probe_bw_down", "probe_bw_cruise",
                                           "probe_bw_refill", "probe_bw_up", "probe_rtt"};
      return stats.bbr2Stats.state < 7 ? kNames[stats.bbr2Stats.state] : "unknown";
    }
    case quic::CongestionControlType::BBR: {
      static const char* const kNames[] = {"startup", "drain", "probe_bw", "probe_rtt"};
      return stats.bbrStats.state < 4 ? kNames[stats.bbrStats.state] : "unknown";
    }
    default:
      return "unknown";
  }
}

// When the connection is app-limited: it has sent everything it was given and
// the congestion window has room. mvfst tracks this per connection, for every
// controller; the per-ACK app_limited column is the controller's own flag, which
// Copa never sets and CUBIC uses only for idle. One row per change. A connection
// starts app-limited. Writing one frame, or only an ACK, ends the state for the
// duration of that write.
class AppLimitedLog : public quic::ManagedObserver {
 public:
  explicit AppLimitedLog(const std::string& base)
      : quic::ManagedObserver(EventSetBuilder().enable(Events::appRateLimitedEvents).build()) {
    csv_.open(base + "-applimited.csv");
    csv_ << "mono_us,app_limited\n";
  }

  void appRateLimited(quic::QuicSocketLite*, const AppLimitedEvent&) noexcept override { set(true); }
  void startWritingFromAppLimited(quic::QuicSocketLite*, const AppLimitedEvent&) noexcept override { set(false); }
  void flush() { csv_.flush(); }
  bool now() const { return limited_; }

 private:
  void set(bool limited) {
    if (!known_ || limited != limited_) {
      csv_ << monoUs(quic::Clock::now()) << ',' << int(limited) << '\n';
    }
    known_ = true;
    limited_ = limited;
  }

  bool known_{false};
  bool limited_{false};
  std::ofstream csv_;
};

// Exact one-way delay of the video's own QUIC packets, in 5 ms bins of send
// time. The client reports each packet's receive time in its ACKs (relative
// to its connection start, which it sends in the request); sender and client
// share one CLOCK_MONOTONIC, so receive - send is the true OWD (propagation +
// transmission + queuing), not an estimate. Bins are written once 10 s old,
// so late ACKs still land; packets_sent - packets_timed = lost or untimed.
class OwdRecorder : public quic::ManagedObserver {
 public:
  static constexpr int64_t kBinUs = 5000;  // FlowBot's OWD sampling step
  static constexpr int64_t kHoldUs = 10000000;

  OwdRecorder(const std::string& base, int64_t basisUs)
      : quic::ManagedObserver(EventSetBuilder()
                                  .enable(Events::packetsWrittenEvents)
                                  .enable(Events::acksProcessedEvents)
                                  .build()),
        basisUs_(basisUs) {
    const int64_t mono = monoUs(quic::Clock::now());
    unixOffsetUs_ = int64_t(qvideo::nowUs()) - mono;
    csv_.open(base + "-owd.csv");
    csv_ << "t_us,bin_mono_us,packets_sent,packets_timed,owd_min_us,owd_mean_us,owd_max_us\n";
  }

  void packetsWritten(quic::QuicSocketLite*, const PacketsWrittenEvent& event) noexcept override {
    event.invokeForEachNewOutstandingPacketOrdered([&](const auto& packet) {
      if (packet.packet.header.getPacketNumberSpace() == quic::PacketNumberSpace::AppData) {
        ++bins_[monoUs(packet.metadata.time) / kBinUs].sent;
      }
    });
  }

  void acksProcessed(quic::QuicSocketLite*, const AcksProcessedEvent& event) noexcept override {
    for (const auto& ack : event.ackEvents) {
      if (ack.implicit || ack.packetNumberSpace != quic::PacketNumberSpace::AppData) {
        continue;
      }
      for (const auto& packet : ack.ackedPackets) {
        if (!packet.receiveRelativeTimeStampUsec) {
          continue;
        }
        const int64_t sentUs = monoUs(packet.outstandingPacketMetadata.time);
        const int64_t owd = basisUs_ + packet.receiveRelativeTimeStampUsec->count() - sentUs;
        auto& b = bins_[sentUs / kBinUs];
        b.minUs = b.timed ? std::min(b.minUs, owd) : owd;
        b.maxUs = b.timed ? std::max(b.maxUs, owd) : owd;
        b.sumUs += owd;
        ++b.timed;
      }
    }
  }

  // Writes every bin older than kHoldUs (all bins when final), as a gap-free
  // 5 ms grid: bins without packets have empty OWD fields.
  void flush(bool final) {
    const int64_t limit = final ? std::numeric_limits<int64_t>::max()
                                : (monoUs(quic::Clock::now()) - kHoldUs) / kBinUs;
    while (!bins_.empty() && bins_.begin()->first < limit) {
      const auto [bin, b] = *bins_.begin();
      for (int64_t gap = next_ ? next_ : bin; gap < bin; ++gap) {
        csv_ << gap * kBinUs + unixOffsetUs_ << ',' << gap * kBinUs << ",0,0,,,\n";
      }
      csv_ << bin * kBinUs + unixOffsetUs_ << ',' << bin * kBinUs << ',' << b.sent << ',' << b.timed << ',';
      if (b.timed) {
        csv_ << b.minUs << ',' << b.sumUs / b.timed << ',' << b.maxUs;
      } else {
        csv_ << ",,";
      }
      csv_ << '\n';
      next_ = bin + 1;
      bins_.erase(bins_.begin());
    }
    csv_.flush();
  }

 private:
  struct Bin {
    uint32_t sent{0};
    uint32_t timed{0};
    int64_t sumUs{0};
    int64_t minUs{0};
    int64_t maxUs{0};
  };
  int64_t basisUs_;
  int64_t unixOffsetUs_{0};
  int64_t next_{0};
  std::map<int64_t, Bin> bins_;
  std::ofstream csv_;
};

// Read-only per-ACK record of what the CC sees, in the raw sample format of
// the moq-testbed shadow detector replay (moqx_shadow_replay), so detectors
// run offline on the exact network history. Times are CLOCK_MONOTONIC us
// (the router metrics and events.csv share that clock).
class AckRecorder : public quic::ManagedObserver {
 public:
  // recvBasisUs: the client's receive clock basis (its request); 0 = no OWD column values.
  AckRecorder(const std::string& base, int64_t recvBasisUs, std::function<uint64_t()> backlogBytes)
      : quic::ManagedObserver(EventSetBuilder()
                                  .enable(Events::packetsWrittenEvents)
                                  .enable(Events::acksProcessedEvents)
                                  .enable(Events::lossEvents)
                                  .build()),
        recvBasisUs_(recvBasisUs),
        backlogBytes_(std::move(backlogBytes)) {
    acks_.open(base + "-acks.csv");
    // owd_us: one-way delay of the largest newly acked packet from its own ACK
    // receive timestamp (empty when the ACK carried none): what an OWD-based
    // detector knows at this ACK, nothing from later ACKs or send-time bins.
    acks_ << "mono_us,sent_mono_us,rtt_us,min_rtt_us,srtt_us,rate_valid,app_limited,send_bps,ack_bps,"
             "bbr_bw_bps,cwnd_bytes,inflight_bytes,stream_buffer_bytes,bytes_acked_total,"
             "bytes_sent_at_send,phase,newly_lost,relay_saturated,seq,owd_us\n";
    sent_.open(base + "-sent.csv");
    sent_ << "send_mono_us,bytes,seq\n";
  }

  void packetsWritten(quic::QuicSocketLite*, const PacketsWrittenEvent& event) noexcept override {
    uint64_t bytes = 0;
    int64_t sendUs = 0;
    event.invokeForEachNewOutstandingPacketOrdered([&](const auto& packet) {
      if (packet.packet.header.getPacketNumberSpace() != quic::PacketNumberSpace::AppData) {
        return;
      }
      bytes += packet.metadata.encodedSize;
      sendUs = monoUs(packet.metadata.time);
    });
    if (bytes) {
      sent_ << sendUs << ',' << bytes << ',' << ++gSeq << '\n';
    }
  }

  void packetLossDetected(quic::QuicSocketLite*, const LossEvent& event) noexcept override {
    for (const auto& packet : event.lostPackets) {
      lost_ += packet.pnSpace == quic::PacketNumberSpace::AppData;
    }
  }

  void acksProcessed(quic::QuicSocketLite* socket, const AcksProcessedEvent& event) noexcept override {
    const auto info = socket->getTransportInfo();
    const auto* conn = socket->getState();
    const char* phase = bbrPhase(conn);
    const uint64_t backlog = backlogBytes_();
    for (const auto& ack : event.ackEvents) {
      if (ack.implicit || ack.packetNumberSpace != quic::PacketNumberSpace::AppData) {
        continue;
      }
      const auto* largest = ack.getLargestNewlyAckedPacket();
      if (!largest) {
        continue;
      }
      const auto& sent = largest->outstandingPacketMetadata;
      std::optional<int64_t> rtt;
      if (ack.rttSampleNoAckDelay) {
        rtt = ack.rttSampleNoAckDelay->count();
      } else if (ack.rttSample) {
        rtt = ack.rttSample->count();
      }
      // BBR's delivery-rate sample: bytes delivered since the packet acked
      // last when this one was sent, send and ack intervals reported apart.
      bool rateValid = false;
      double sendBps = 0, ackBps = 0;
      if (largest->lastAckedPacketInfo) {
        const auto& last = *largest->lastAckedPacketInfo;
        const int64_t sendUs = monoUs(sent.time) - monoUs(last.sentTime);
        int64_t ackUs = monoUs(ack.adjustedAckTime) - monoUs(last.adjustedAckTime);
        if (ackUs <= 0) {
          ackUs = monoUs(ack.ackTime) - monoUs(last.ackTime);
        }
        const uint64_t sendBytes =
            sent.totalBytesSent >= last.totalBytesSent ? sent.totalBytesSent - last.totalBytesSent : 0;
        const uint64_t delivered =
            ack.totalBytesAcked >= last.totalBytesAcked ? ack.totalBytesAcked - last.totalBytesAcked : 0;
        if (sendUs > 0 && ackUs > 0 && delivered > 0) {
          rateValid = true;
          sendBps = sendBytes * 8e6 / double(sendUs);
          ackBps = delivered * 8e6 / double(ackUs);
        }
      }
      double bwBps = 0;
      uint64_t cwnd = info.congestionWindow;
      if (ack.ccState) {
        if (ack.ccState->maybeBandwidthBitsPerSec) {
          bwBps = double(*ack.ccState->maybeBandwidthBitsPerSec);
        }
        cwnd = ack.ccState->congestionWindowBytes;
      }
      std::string owd;
      if (recvBasisUs_ > 0 && largest->receiveRelativeTimeStampUsec) {
        owd = std::to_string(recvBasisUs_ + largest->receiveRelativeTimeStampUsec->count() - monoUs(sent.time));
      }
      acks_ << monoUs(ack.ackTime) << ',' << monoUs(sent.time) << ','
            << (rtt ? std::to_string(*rtt) : std::string()) << ','
            << (info.maybeMinRtt ? info.maybeMinRtt->count() : 0) << ',' << info.srtt.count() << ','
            << rateValid << ',' << ack.largestNewlyAckedPacketAppLimited << ',' << uint64_t(sendBps) << ','
            << uint64_t(ackBps) << ',' << uint64_t(bwBps) << ',' << cwnd << ',' << info.bytesInFlight << ','
            << backlog << ',' << ack.totalBytesAcked << ',' << sent.totalBytesSent << ',' << phase << ','
            << lost_ << ",0," << ++gSeq << ',' << owd << '\n';
      lost_ = 0;
    }
  }

  void flush() {
    acks_.flush();
    sent_.flush();
  }

 private:
  int64_t recvBasisUs_{0};
  std::function<uint64_t()> backlogBytes_;
  std::ofstream acks_;
  std::ofstream sent_;
  uint32_t lost_{0};
};

// GT-Q sender log (--pkt_log): which QUIC packet left when, and which ACK
// acknowledged it first, so offline analysis can map a router-traced packet to
// the first ACK that could tell the sender about its queueing (t_obs). Pure
// recording: rows go into large in-memory stream buffers, written out on the
// stats timer, never on the send or ACK path's critical section.
class PacketLog : public quic::ManagedObserver {
 public:
  // recvBasisUs: as in AckRecorder; 0 = no OWD values.
  PacketLog(const std::string& base, int64_t recvBasisUs)
      : quic::ManagedObserver(EventSetBuilder()
                                  .enable(Events::packetsWrittenEvents)
                                  .enable(Events::acksProcessedEvents)
                                  .build()),
        recvBasisUs_(recvBasisUs) {
    pkts_.rdbuf()->pubsetbuf(pktsBuf_.data(), pktsBuf_.size());
    acks_.rdbuf()->pubsetbuf(acksBuf_.data(), acksBuf_.size());
    pkts_.open(base + "-pkts.csv");
    acks_.open(base + "-pktacks.csv");
    // size: the QUIC packet's encoded bytes (UDP payload).
    // streams: the streams (one per frame, see <client>-frames.csv) whose bytes the
    // packet carries, first send or retransmission; ';'-joined, empty without video.
    pkts_ << "send_mono_us,pn,size,streams\n";
    // ranges: newly acked packet numbers "a-b;c-d" (inclusive), ascending.
    // owd_us: one-way delay of each of them in the same order, ';'-joined; empty where the ACK gave no receive time.
    acks_ << "ack_mono_us,ranges,owd_us\n";
  }

  void packetsWritten(quic::QuicSocketLite*, const PacketsWrittenEvent& event) noexcept override {
    event.invokeForEachNewOutstandingPacketOrdered([&](const auto& packet) {
      if (packet.packet.header.getPacketNumberSpace() != quic::PacketNumberSpace::AppData) {
        return;
      }
      pkts_ << monoUs(packet.metadata.time) << ',' << packet.packet.header.getPacketSequenceNum() << ','
            << packet.metadata.encodedSize << ',';
      bool first = true;
      for (const auto& frame : packet.packet.frames) {
        if (const auto* stream = frame.asWriteStreamFrame()) {
          pkts_ << (first ? "" : ";") << stream->streamId;
          first = false;
        }
      }
      pkts_ << '\n';
    });
  }

  void acksProcessed(quic::QuicSocketLite*, const AcksProcessedEvent& event) noexcept override {
    for (const auto& ack : event.ackEvents) {
      if (ack.implicit || ack.packetNumberSpace != quic::PacketNumberSpace::AppData || ack.ackedPackets.empty()) {
        continue;
      }
      pns_.clear();
      for (const auto& packet : ack.ackedPackets) {
        std::optional<int64_t> owd;
        if (recvBasisUs_ > 0 && packet.receiveRelativeTimeStampUsec) {
          owd = recvBasisUs_ + packet.receiveRelativeTimeStampUsec->count() - monoUs(packet.outstandingPacketMetadata.time);
        }
        pns_.emplace_back(packet.packetNum, owd);
      }
      std::sort(pns_.begin(), pns_.end());
      acks_ << monoUs(ack.ackTime) << ',';
      size_t i = 0;
      while (i < pns_.size()) {
        size_t j = i;
        while (j + 1 < pns_.size() && pns_[j + 1].first == pns_[j].first + 1) {
          ++j;
        }
        acks_ << (i ? ";" : "") << pns_[i].first << '-' << pns_[j].first;
        i = j + 1;
      }
      acks_ << ',';
      for (size_t k = 0; k < pns_.size(); ++k) {
        acks_ << (k ? ";" : "");
        if (pns_[k].second) {
          acks_ << *pns_[k].second;
        }
      }
      acks_ << '\n';
    }
  }

  void flush() {
    pkts_.flush();
    acks_.flush();
  }

 private:
  std::array<char, 1 << 20> pktsBuf_{};
  std::array<char, 1 << 18> acksBuf_{};
  std::ofstream pkts_;
  std::ofstream acks_;
  int64_t recvBasisUs_{0};
  std::vector<std::pair<quic::PacketNum, std::optional<int64_t>>> pns_;
};

// Which of the watched streams had a packet declared lost. mvfst closes a stream that is
// not resent as soon as its other bytes are acknowledged, so the stream itself cannot tell.
class LossWatch : public quic::ManagedObserver {
 public:
  LossWatch() : quic::ManagedObserver(EventSetBuilder().enable(Events::lossEvents).build()) {}

  void packetLossDetected(quic::QuicSocketLite*, const LossEvent& event) noexcept override {
    for (const auto& packet : event.lostPackets) {
      for (const auto& [id, _] : packet.packetMetadata.detailsPerStream) {
        if (auto it = lost_.find(id); it != lost_.end()) {
          it->second = true;
        }
      }
    }
  }
  void watch(StreamId id) { lost_.emplace(id, false); }
  // Ends the watch.
  bool lost(StreamId id) {
    auto it = lost_.find(id);
    const bool lost = it != lost_.end() && it->second;
    if (it != lost_.end()) {
      lost_.erase(it);
    }
    return lost;
  }

 private:
  std::map<StreamId, bool> lost_;
};

// Tells the adaptation when the first byte of a frame leaves and which of its bytes are acknowledged for the first time.
class AbrObserver : public quic::ManagedObserver {
 public:
  explicit AbrObserver(qvideo::Abr& abr)
      : quic::ManagedObserver(EventSetBuilder().enable(Events::packetsWrittenEvents).enable(Events::acksProcessedEvents).build()),
        abr_(abr) {}

  void packetsWritten(quic::QuicSocketLite*, const PacketsWrittenEvent& event) noexcept override {
    const uint64_t now = qvideo::nowUs();
    event.invokeForEachNewOutstandingPacketOrdered([&](const auto& packet) {
      for (const auto& frame : packet.packet.frames) {
        if (const auto* stream = frame.asWriteStreamFrame()) {
          abr_.sent(stream->streamId, now);
        }
      }
    });
  }

  void acksProcessed(quic::QuicSocketLite*, const AcksProcessedEvent& event) noexcept override {
    const uint64_t now = qvideo::nowUs();
    for (const auto& ack : event.ackEvents) {
      for (const auto& packet : ack.ackedPackets) {
        for (const auto& [stream, details] : packet.detailsPerStream) {
          if (details.streamBytesAcked > 0) {
            abr_.acked(stream, details.streamBytesAcked, now);
          }
        }
      }
    }
  }

 private:
  qvideo::Abr& abr_;
};

struct Frame {
  uint64_t index;
  bool keyframe;
  uint32_t size;
  uint64_t producedUs;
  StreamId stream{0};
  bool noResend{false};         // older than 600 ms with every byte sent: lost bytes are not sent again
  uint64_t lossesBefore{0};     // the stream's losses at that moment
};

class Session : public quic::QuicSocket::ConnectionSetupCallback,
                public quic::QuicSocket::ConnectionCallback,
                public quic::QuicSocket::ReadCallback {
 public:
  Session(folly::EventBase* evb, const Config& cfg) : evb_(evb), cfg_(cfg) {}

  void setSocket(std::shared_ptr<quic::QuicSocket> sock) { sock_ = std::move(sock); }

  void onConnectionSetupError(QuicError e) noexcept override { finish("setup error: " + e.message); }
  void onTransportReady() noexcept override {}

  void onNewBidirectionalStream(StreamId id) noexcept override {
    if (request_) {
      LOG(WARNING) << "ignoring extra bidi stream " << id;
      return;
    }
    (void)sock_->setReadCallback(id, this);
  }
  void onNewUnidirectionalStream(StreamId) noexcept override {}
  void onStopSending(StreamId, quic::ApplicationErrorCode) noexcept override {}
  void onConnectionEnd() noexcept override { finish("closed"); }
  void onConnectionError(QuicError e) noexcept override { finish("error: " + e.message); }

  void readAvailable(StreamId id) noexcept override {
    auto res = sock_->read(id, 0);
    if (res.hasError()) {
      return;
    }
    if (res->first) {
      auto range = res->first->coalesce();
      requestBuf_.append(reinterpret_cast<const char*>(range.data()), range.size());
    }
    if (requestBuf_.size() > 256) {
      reject("request too long");
      return;
    }
    auto nl = requestBuf_.find('\n');
    if (nl == std::string::npos || request_) {
      return;
    }
    auto req = qvideo::parseRequest(requestBuf_.substr(0, nl));
    if (!req) {
      reject("malformed request");
      return;
    }
    if (std::find(cfg_.ladder.begin(), cfg_.ladder.end(), req->rateKbps) == cfg_.ladder.end()) {
      reject("rate not in ladder");
      return;
    }
    if (req->startKbps && std::find(cfg_.ladder.begin(), cfg_.ladder.end(), req->startKbps) == cfg_.ladder.end()) {
      reject("start rate not in ladder");
      return;
    }
    request_ = *req;
    start();
  }
  void readError(StreamId, QuicError) noexcept override {}

 private:
  void reject(const std::string& why) {
    LOG(WARNING) << "rejecting client: " << why;
    sock_->close(QuicError(quic::ApplicationErrorCode(1), std::string(why)));
  }

  void start() {
    params_.fps = uint32_t(FLAGS_fps);
    params_.gopFrames = uint32_t(std::max(1, FLAGS_gop_ms * FLAGS_fps / 1000));
    params_.ipRatio = FLAGS_ip_ratio;
    params_.sizeSigma = FLAGS_size_sigma;
    params_.seed = FLAGS_seed;
    schedule_.startUs = cfg_.startUs;
    schedule_.phaseUs = uint64_t(request_->phaseMs) * 1000;
    schedule_.fps = params_.fps;
    schedule_.gopFrames = params_.gopFrames;

    const std::string base = FLAGS_out_dir + "/" + request_->clientId;
    pacing_ = std::make_shared<PacingObserver>();
    sock_->addObserver(pacing_);
    framesCsv_.open(base + "-frames.csv");
    // send_us: when the frame was produced and handed to QUIC (carried to the client for OWD).
    framesCsv_ << "index,keyframe,size,send_us,stream\n";
    dropsCsv_.open(base + "-drops.csv");
    // Frames cancelled after --send_buffer_ms. sent 0: no byte had left; 1: a packet of it was lost.
    dropsCsv_ << "t_us,index,keyframe,size,age_us,stream,sent\n";
    appLimited_ = std::make_shared<AppLimitedLog>(base);
    sock_->addObserver(appLimited_);
    lossWatch_ = std::make_shared<LossWatch>();
    sock_->addObserver(lossWatch_);
    if (FLAGS_record_acks) {
      // Sender-side backlog: bytes not yet on the wire.
      acks_ = std::make_shared<AckRecorder>(base, FLAGS_owd ? request_->recvBasisUs : 0, [this] {
        return unsentBytes();
      });
      sock_->addObserver(acks_);
    }
    if (FLAGS_owd && request_->recvBasisUs > 0) {
      owd_ = std::make_shared<OwdRecorder>(base, request_->recvBasisUs);
      sock_->addObserver(owd_);
    }
    if (FLAGS_pkt_log) {
      pktLog_ = std::make_shared<PacketLog>(base, FLAGS_owd ? request_->recvBasisUs : 0);
      sock_->addObserver(pktLog_);
    }
    const auto to = [](std::ofstream& out) { return [&out](const std::string& row) { out << row; }; };
    abrFramesCsv_.open(base + "-abrframes.csv");
    abrTicksCsv_.open(base + "-abrticks.csv");
    abrCsv_.open(base + "-abr.csv");
    abr_ = std::make_unique<qvideo::Abr>(
        cfg_.abrParams, cfg_.abrMode, cfg_.ladder, request_->rateKbps,
        request_->startKbps ? request_->startKbps : request_->rateKbps, qvideo::abrSeed(FLAGS_seed, request_->clientId),
        to(abrFramesCsv_), to(abrTicksCsv_), to(abrCsv_));
    params_.rateKbps = abr_->kbps();
    abrObserver_ = std::make_shared<AbrObserver>(*abr_);
    sock_->addObserver(abrObserver_);
    statsCsv_.open(base + "-cc.csv");
    // cc: the controller mvfst actually runs (TransportInfo), not the flag.
    statsCsv_ << "t_us,cc,srtt_us,min_rtt_us,latest_rtt_us,cwnd_bytes,inflight_bytes,"
                 "pacing_bps,bw_est_bps,bytes_sent,bytes_acked,retx_bytes,lost_packets,"
                 "app_bytes,oldest_frame_age_us,backlog_bytes,dropped_frames\n";

    nextIndex_ = schedule_.firstFrame(qvideo::nowUs());
    if (auto it = cfg_.pauses.find(request_->clientId); it != cfg_.pauses.end()) {
      pauses_ = &it->second;
    }
    LOG(INFO) << request_->clientId << " rate=" << params_.rateKbps << "kbps top=" << request_->rateKbps << "kbps phase="
              << request_->phaseMs << "ms first_frame=" << nextIndex_;

    frameTimer_ = folly::AsyncTimeout::make(*evb_, [this]() noexcept { onFrameTimer(); });
    statsTimer_ = folly::AsyncTimeout::make(*evb_, [this]() noexcept { onStatsTimer(); });
    scheduleFrame();
    statsTimer_->scheduleTimeout(FLAGS_stats_ms);
    if (FLAGS_send_buffer_ms > 0) {
      expiryTimer_ = folly::AsyncTimeout::make(*evb_, [this]() noexcept {
        if (!done_) {
          expireFrames();
          expiryTimer_->scheduleTimeoutHighRes(kExpiryCheck);
        }
      });
      expiryTimer_->scheduleTimeoutHighRes(kExpiryCheck);
    }
  }

  // Frame k is not produced: due inside a pause window of this client, or after one
  // until the next keyframe (the client resumes on a GOP boundary).
  bool paused(uint64_t k) {
    if (pauses_ == nullptr) {
      return false;
    }
    const uint64_t t = schedule_.timeUs(k) - cfg_.startUs;
    const bool key = k % params_.gopFrames == 0;
    for (const auto& [a, b] : *pauses_) {
      if (t >= a && t < b) {
        if (!inPause_) {
          LOG(INFO) << request_->clientId << " pause from frame " << k;
        }
        inPause_ = true;
        return true;
      }
    }
    if (inPause_ && !key) {
      return true;
    }
    if (inPause_) {
      LOG(INFO) << request_->clientId << " resume at keyframe " << k;
    }
    inPause_ = false;
    return false;
  }

  void scheduleFrame() {
    const uint64_t now = qvideo::nowUs();
    const uint64_t due = schedule_.timeUs(nextIndex_);
    frameTimer_->scheduleTimeoutHighRes(std::chrono::microseconds(due > now ? due - now : 0));
  }

  void onFrameTimer() {
    if (done_) {
      return;
    }
    // Produce every frame whose time has passed (a late timer must not lower
    // the encoded bitrate).
    for (uint64_t now = qvideo::nowUs(); schedule_.timeUs(nextIndex_) <= now; ++nextIndex_) {
      const uint64_t k = nextIndex_;
      if (paused(k)) {
        continue;
      }
      const bool key = k % params_.gopFrames == 0;
      if (FLAGS_send_buffer_ms > 0) {
        expireFrames();
      }
      const auto info = sock_->getTransportInfo();
      params_.rateKbps = abr_->next(qvideo::nowUs(), k, key,
                                    {uint64_t(info.srtt.count()), info.maybeMinRtt ? uint64_t(info.maybeMinRtt->count()) : 0,
                                     uint64_t(info.lrtt.count()), info.congestionWindow, info.bytesInFlight, appLimited_->now()});
      if (!writeFrame({k, key, qvideo::frameSize(params_, k), qvideo::nowUs()})) {
        return;
      }
    }
    scheduleFrame();
  }

  // Frames older than the limit:
  //  - no byte sent: cancelled;
  //  - partly sent: finished, because on a link that stays too slow every frame would
  //    otherwise be cut halfway and almost none would arrive (measured 2026-12-25: 26 of
  //    571 frames instead of 268, 2.5 Mb/s of video on 1.2 Mb/s);
  //  - every byte sent once: nothing is sent again. The bytes on the way may still
  //    complete it; the frame is cancelled only when one of them is lost. (Cancelling at
  //    once could throw away a frame that has arrived but was not read yet.)
  void expireFrames() {
    const uint64_t now = qvideo::nowUs();
    const uint64_t limit = uint64_t(FLAGS_send_buffer_ms) * 1000;
    std::deque<Frame> keep;
    while (!live_.empty() && now >= live_.front().producedUs + limit) {
      Frame f = live_.front();
      live_.pop_front();
      const auto* stream = sock_->getState()->streamManager->findStream(f.stream);
      if (!stream) {
        closed(f, now);
        continue;
      }
      const bool sent = stream->nextOffsetToWrite() > 0;
      if (!qvideo::waitedTooLong(sent, f.producedUs, now, limit) &&
          !(stream->hasSentFIN() && qvideo::tooOldToResend(f.producedUs, now, limit))) {
        keep.push_back(f);
        continue;
      }
      if (sent && !f.noResend && !stream->hasLoss()) {
        if (sock_->setStreamRetransmissionDisabled(f.stream, true).hasError()) {
          finish("cannot stop resending frame " + std::to_string(f.index));
          return;
        }
        f.noResend = true;
        f.lossesBefore = stream->streamLossCount;
        lossWatch_->watch(f.stream);
      }
      if (sent && !stream->hasLoss() && stream->streamLossCount == f.lossesBefore) {
        keep.push_back(f);
        continue;
      }
      // The code tells the client which frame it is: its header may not have arrived.
      if (sock_->resetStream(f.stream, quic::ApplicationErrorCode(f.index)).hasError()) {
        finish("cannot cancel frame " + std::to_string(f.index));
        return;
      }
      (void)lossWatch_->lost(f.stream);
      logDrop(f, now, sent);
    }
    live_.insert(live_.begin(), keep.begin(), keep.end());
  }

  // mvfst has closed the frame's stream: every byte is acknowledged, or lost and not resent.
  void closed(const Frame& f, uint64_t now) {
    if (lossWatch_->lost(f.stream)) {
      logDrop(f, now, true);
    }
  }

  void dropClosed() {
    while (!live_.empty() && !sock_->getState()->streamManager->findStream(live_.front().stream)) {
      closed(live_.front(), qvideo::nowUs());
      live_.pop_front();
    }
  }

  // Bytes given to QUIC that have never been sent (cancelled frames left out).
  uint64_t unsentBytes() const {
    return sock_->getState()->flowControlState.sumCurStreamBufferLen;
  }

  void logDrop(const Frame& f, uint64_t now, bool sent) {
    dropsCsv_ << now << ',' << f.index << ',' << int(f.keyframe) << ',' << f.size << ',' << now - f.producedUs << ','
              << f.stream << ',' << int(sent) << '\n';
    abr_->dropped(f.stream, !sent, now);
    ++droppedFrames_;
  }

  bool writeFrame(Frame f) {
    // One stream per frame: a loss holds back only its own frame. Streams are sent in
    // frame order (lower order first, not interleaved), retransmissions included.
    auto id = sock_->createUnidirectionalStream();
    if (id.hasError()) {
      finish("cannot open frame stream");
      return false;
    }
    if (sock_->setStreamPriority(*id, quic::HTTPPriorityQueue::Priority(3, false, uint32_t(f.index))).hasError()) {
      finish("cannot set stream priority");
      return false;
    }
    qvideo::FrameHeader h;
    h.keyframe = f.keyframe ? 1 : 0;
    h.index = f.index;
    h.size = f.size;
    h.rateKbps = params_.rateKbps;
    h.sendUs = f.producedUs;
    h.skippedBefore = 0;  // every frame is given to QUIC; a cancelled one is reported by its stream's reset
    auto buf = quic::Buf::create(h.size);
    std::memset(buf->writableData(), 0, h.size);
    std::memcpy(buf->writableData(), &h, sizeof(h));
    buf->append(h.size);
    abr_->ready(*id, f.index, f.index / params_.gopFrames, f.keyframe, h.size, f.producedUs);
    if (sock_->writeChain(*id, std::move(buf), true).hasError()) {
      finish("write failed");
      return false;
    }
    appBytes_ += h.size;
    f.stream = *id;
    live_.push_back(f);
    framesCsv_ << f.index << ',' << int(h.keyframe) << ',' << h.size << ',' << h.sendUs << ',' << *id << '\n';
    return true;
  }

  void onStatsTimer() {
    if (done_) {
      return;
    }
    const auto info = sock_->getTransportInfo();
    const uint64_t pacingBps = pacing_->rateBps(info.mss);
    const uint64_t bwBps = info.maybeCCState && info.maybeCCState->maybeBandwidthBitsPerSec
        ? *info.maybeCCState->maybeBandwidthBitsPerSec
        : 0;
    const uint64_t minRtt = info.maybeMinRtt ? info.maybeMinRtt->count() : 0;
    const uint64_t t = qvideo::nowUs();
    dropClosed();
    const uint64_t oldestAge = live_.empty() ? 0 : t - live_.front().producedUs;
    std::ostringstream row;
    row << t << ',' << quic::congestionControlTypeToString(info.congestionControlType) << ','
        << info.srtt.count() << ',' << minRtt << ','
        << info.lrtt.count() << ',' << info.congestionWindow << ',' << info.bytesInFlight << ','
        << pacingBps << ',' << bwBps << ',' << info.bytesSent << ',' << info.bytesAcked << ','
        << info.totalBytesRetransmitted << ',' << info.totalPacketsMarkedLost << ',' << appBytes_
        << ',' << oldestAge << ',' << unsentBytes() << ',' << droppedFrames_ << '\n';
    statsCsv_ << row.str();
    statsCsv_.flush();
    framesCsv_.flush();
    dropsCsv_.flush();
    flushAbr();
    appLimited_->flush();
    if (acks_) {
      acks_->flush();
    }
    if (owd_) {
      owd_->flush(false);
    }
    if (pktLog_) {
      pktLog_->flush();
    }
    statsTimer_->scheduleTimeout(FLAGS_stats_ms);
  }

  void flushAbr() {
    abrFramesCsv_.flush();
    abrTicksCsv_.flush();
    abrCsv_.flush();
  }

  void finish(const std::string& why) {
    if (done_) {
      return;
    }
    done_ = true;
    if (frameTimer_) {
      frameTimer_->cancelTimeout();
    }
    if (statsTimer_) {
      statsTimer_->cancelTimeout();
    }
    if (expiryTimer_) {
      expiryTimer_->cancelTimeout();
    }
    if (appLimited_) {
      appLimited_->flush();
    }
    if (abr_) {
      abr_->finish();
      flushAbr();
    }
    dropsCsv_.flush();
    framesCsv_.flush();
    statsCsv_.flush();
    if (acks_) {
      acks_->flush();
    }
    if (owd_) {
      owd_->flush(true);
    }
    if (pktLog_) {
      pktLog_->flush();
    }
    LOG(INFO) << (request_ ? request_->clientId : std::string("?")) << " session end: " << why;
  }

  folly::EventBase* evb_;
  const Config& cfg_;
  const std::vector<std::pair<uint64_t, uint64_t>>* pauses_{nullptr};
  bool inPause_{false};
  std::shared_ptr<quic::QuicSocket> sock_;
  std::shared_ptr<PacingObserver> pacing_;
  std::shared_ptr<AckRecorder> acks_;
  std::shared_ptr<OwdRecorder> owd_;
  std::shared_ptr<PacketLog> pktLog_;
  std::shared_ptr<AppLimitedLog> appLimited_;
  std::shared_ptr<LossWatch> lossWatch_;
  std::string requestBuf_;
  std::optional<qvideo::Request> request_;
  qvideo::VideoParams params_;
  qvideo::Schedule schedule_;
  uint64_t nextIndex_{0};
  uint64_t appBytes_{0};
  std::unique_ptr<folly::AsyncTimeout> frameTimer_;
  std::unique_ptr<folly::AsyncTimeout> statsTimer_;
  std::unique_ptr<folly::AsyncTimeout> expiryTimer_;
  std::deque<Frame> live_;                 // written, not known to be delivered, in frame order
  uint64_t droppedFrames_{0};
  std::ofstream dropsCsv_;
  std::ofstream abrFramesCsv_, abrTicksCsv_, abrCsv_;
  std::unique_ptr<qvideo::Abr> abr_;
  std::shared_ptr<AbrObserver> abrObserver_;
  std::ofstream framesCsv_;
  std::ofstream statsCsv_;
  bool done_{false};
};

class SessionFactory : public quic::QuicServerTransportFactory {
 public:
  SessionFactory(const Config& cfg, std::shared_ptr<const fizz::server::FizzServerContext> ctx)
      : cfg_(cfg), ctx_(std::move(ctx)) {}

  // Sessions live on their worker EventBase; destroy them there.
  ~SessionFactory() override {
    sessions_.withWLock([](auto& sessions) {
      for (auto& [evb, session] : sessions) {
        evb->runImmediatelyOrRunInEventBaseThreadAndWait([&] { session.reset(); });
      }
    });
  }

  quic::QuicServerTransport::Ptr make(
      folly::EventBase* evb,
      std::unique_ptr<quic::FollyAsyncUDPSocketAlias> sock,
      const quic::SocketAddress&,
      quic::QuicVersion) noexcept override {
    auto session = std::make_unique<Session>(evb, cfg_);
    auto transport =
        quic::QuicServerTransport::make(evb, std::move(sock), session.get(), session.get(), ctx_);
    transport->setCongestionControllerFactory(ccFactory_);
    session->setSocket(transport);
    sessions_.wlock()->emplace_back(evb, std::move(session));
    return transport;
  }

 private:
  const Config& cfg_;
  std::shared_ptr<const fizz::server::FizzServerContext> ctx_;
  std::shared_ptr<quic::CongestionControllerFactory> ccFactory_{
      std::make_shared<quic::ServerCongestionControllerFactory>()};
  folly::Synchronized<std::vector<std::pair<folly::EventBase*, std::unique_ptr<Session>>>>
      sessions_;
};

class StopOnSignal : public folly::AsyncSignalHandler {
 public:
  StopOnSignal(folly::EventBase* evb, std::function<void()> stop)
      : folly::AsyncSignalHandler(evb), stop_(std::move(stop)) {
    registerSignalHandler(SIGTERM);
    registerSignalHandler(SIGINT);
  }
  void signalReceived(int) noexcept override { stop_(); }

 private:
  std::function<void()> stop_;
};

} // namespace

int main(int argc, char** argv) {
  folly::Init init(&argc, &argv);
  auto cc = quic::congestionControlStrToType(FLAGS_cc);
  if (!cc) {
    LOG(ERROR) << "unknown --cc " << FLAGS_cc;
    return 2;
  }
  Config cfg;
  cfg.ladder = qvideo::parseList(FLAGS_ladder_kbps);
  cfg.startUs = FLAGS_start_unix_us ? FLAGS_start_unix_us : qvideo::nowUs();
  if (!parsePauses(FLAGS_pause, cfg)) {
    LOG(ERROR) << "invalid --pause " << FLAGS_pause;
    return 2;
  }
  const auto mode = qvideo::abrMode(FLAGS_abr);
  const auto params = qvideo::abrParams(FLAGS_abr_params);
  if (!mode || !params) {
    LOG(ERROR) << "invalid --abr " << FLAGS_abr << " or --abr_params " << FLAGS_abr_params;
    return 2;
  }
  cfg.abrMode = *mode;
  cfg.abrParams = *params;
  if (cfg.ladder.empty() || FLAGS_fps <= 0 || FLAGS_gop_ms <= 0 || FLAGS_workers <= 0) {
    LOG(ERROR) << "invalid ladder/fps/gop/workers";
    return 2;
  }
  std::filesystem::create_directories(FLAGS_out_dir);

  quic::ServerOptions options;
  auto& ts = options.transportSettings;
  ts.defaultCongestionController = *cc;
  ts.pacingEnabled = true;
  ts.idleTimeout = std::chrono::seconds(30);
  ts.copaUseRttStanding = FLAGS_copa_rtt_standing;
  if (FLAGS_owd) {
    // Ask clients for per-packet receive timestamps in their ACKs (OwdRecorder).
    ts.maybeAckReceiveTimestampsConfigSentToPeer =
        quic::AckReceiveTimestampsConfig{.maxReceiveTimestampsPerAck = 64, .receiveTimestampsExponent = 0};
    ts.maxReceiveTimestampsPerAckStored = 64;
    // IETF draft-02 format: the legacy mvfst format only reports a gap-free
    // suffix of packets and drops to ~0 % coverage once there is loss.
    ts.enableIetfAckReceiveTimestamps = true;
    ts.advertiseLegacyAckReceiveTimestamps = false;
    ts.sendDraft02AckReceiveTimestamps = true;
  }
  // No GSO: router queues must see wire-sized packets, not 64 KB super-packets.
  ts.batchingMode = quic::QuicBatchingMode::BATCHING_MODE_NONE;

  auto server = std::make_unique<quic::ThreadedQuicServer>(
      std::move(options),
      std::make_unique<SessionFactory>(
          cfg,
          quic::samples::createFizzServerContextWithInsecureDefault(
              {qvideo::kAlpn}, fizz::server::ClientAuthMode::None, "", "")));

  folly::EventBase evb;
  quic::SocketAddress addr(FLAGS_host, uint16_t(FLAGS_port));
  server->start(addr, size_t(FLAGS_workers));
  StopOnSignal stop(&evb, [&] {
    server->shutdown();
    evb.terminateLoopSoon();
  });
  LOG(INFO) << "qvideo-server listening on " << addr.describe() << " cc=" << FLAGS_cc
            << " workers=" << FLAGS_workers;
  evb.loopForever();
  return 0;
}
