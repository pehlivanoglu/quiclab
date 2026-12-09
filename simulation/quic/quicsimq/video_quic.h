// Video publisher and clients over real QUIC (picoquic through picoquic-ns3): the same qvideo models as video.h
// (frame sizes, live schedule, GOP-aware send queue, playback; qvideo/src unchanged), one QUIC connection per client
// to one server (port 4433, as the testbed's qvideo-server), one unidirectional stream per GOP, and the same
// per-client record files as video.h / the testbed, so the frozen detector, truths and scoring read them unchanged.
//
// FLAG (every report): picoquic's BBR ("bbr", its BBRv3-like code) is not mvfst's BBR (the testbed's sender).
//
// Observation (README.md "Logging"): direct, no qlog. Three read-only seams, none of which changes picoquic's
// behaviour or a byte on the wire:
//   - picoquic's unified-log interface (log_outgoing_packet: packet number of each 1-RTT packet; log_packet:
//     decrypted ACK frames received; log_packet_lost: losses), registered on the server context only;
//   - a congestion-control wrapper that forwards every call to picoquic's own algorithm and keeps the per-ACK
//     app-limited flag (as TcpBbrObs in flow.h);
//   - the picoquic-ns3 transport hooks (patches/picoquic-ns3-port-and-hooks.patch): an ns-3 FlowTag on every
//     datagram (packet metadata, not bytes) for the router trace, GT-Q and the receiver's exact one-way delay.
#pragma once

#include "flow.h"
#include "video.h"   // VideoConfig (its TCP classes are not used)
#include "qvideo/Common.h"
#include "qvideo/Playback.h"
#include "qvideo/SendQueue.h"

#include "ns3/internet-module.h"
#include "ns3/picoquic-context.h"
#include "ns3/picoquic-sim-time.h"
#include "ns3/picoquic-transport.h"

#include <picoquic.h>
#include <picoquic_internal.h>
#include <picoquic_unified_log.h>
#include <tls_api.h>
#include <picotls.h>   // before picoquic_crypto_provider_api.h (uses its types)
#include <picoquic_crypto_provider_api.h>

#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <memory>
#include <sstream>
#include <unordered_map>


namespace quicsim {

constexpr uint16_t kQuicPort = 4433;          // router.h writes video flows as 4433 <-> client port
constexpr uint32_t kQuicMaxUdpPayload = 1232; // (M) the testbed's QUIC packet size: 1260 B of IP, as the TCP stand-in
// picoquic_set_mtu_max takes the IP packet size (it subtracts IPv4 + UDP, 28 B, for max_udp_payload_size and caps
// path-MTU probes there); the start size is patches/picoquic-initial-mtu.patch.
constexpr uint32_t kQuicMtuMaxIp = kQuicMaxUdpPayload + 28;
constexpr const char* kAlpn = "qvideo";

struct QuicConfig {
  std::string cc{"bbr"};          // picoquic congestion controller (user 2026-11-19: "bbr", picoquic's BBRv3-like)
  std::string ack{"picoquic"};    // receiver ACK policy: "picoquic" (unmodified) or "plan" (fixed gap / delay, patch)
};

struct QTx {                // one 1-RTT packet of the server (the -pkts.csv row)
  int64_t sendNs;
  uint32_t size;            // UDP payload (QUIC datagram) bytes
  uint64_t sentTotal;       // bytes sent by the flow up to and including this one
  int64_t arriveNs{-1};     // arrival at the client, -1 if not (yet)
  uint64_t deliveredAtSend; // rate sample state at send (RFC delivery-rate estimation, as TcpRateLinux / picoquic)
  int64_t deliveredTimeNs;
  int64_t firstSentNs;
};

struct QFlow {
  uint32_t index{0};
  std::string sid;
  uint32_t rateKbps{0}, phaseMs{0};
  ns3::Ipv4Address subIp;
  uint16_t subPort{0};
  // server side
  std::map<uint64_t, QTx> unacked;   // by packet number
  uint64_t sentTotal{0}, delivered{0}, lostPackets{0}, lostSinceRow{0};
  int64_t deliveredTimeNs{0}, firstSentNs{0};
  // receiver: frames written per stream (end = stream offset one past the frame), bytes received per stream
  std::map<uint64_t, std::deque<FrameRec>> frames;
  std::map<uint64_t, uint64_t> recvOff;
  // sender-side OWD log (-owd.csv), 5 ms bins of send time (video.h)
  std::map<int64_t, OwdBin> owdBins;
  int64_t owdWritten{std::numeric_limits<int64_t>::min()};
  bool owdClosed{false};

  void releaseOld(int64_t nowNs) {   // packets never acknowledged, older than the record horizon (flow.h)
    while (!unacked.empty() && unacked.begin()->second.sendNs < nowNs - kRecordHorizonNs) unacked.erase(unacked.begin());
  }
};

class QuicFlowSender;

// QUICSIMQ_NO_TAG=1 (test only): datagrams carry no FlowTag. Shows that the tag changes nothing on the wire: the
// senders' -pkts / -sent (times, sizes) must equal those of the tagged run (the router trace and the receiver's OWD
// then have no flow identity).
inline bool noTag() {
  static const bool v = std::getenv("QUICSIMQ_NO_TAG") != nullptr;
  return v;
}

// ── picoquic observation seams (server context) ─────────────────────────────
struct QuicObs {
  std::unordered_map<picoquic_cnx_t*, QuicFlowSender*> byCnx;
  picoquic_congestion_algorithm_t alg{};      // the wrapper
  picoquic_congestion_algorithm_t const* inner{nullptr};
  std::string ccOption;                        // picoquic option string ("bbr:H" -> "H"); must outlive the context
  bool bbr1{false};                            // picoquic "bbr1" (BBRv1): its own state numbers (bbrPhase)
  picoquic_unified_logging_t log{};
  static QuicObs& get() {
    static QuicObs o;
    return o;
  }
};

// Phase names of the testbed's acks.csv (mvfst BBR). picoquic BBR states map onto them (FLAG): startup / startup
// long RTT / startup resume -> startup, drain, the four probe_bw sub-states -> probe_bw, probe_rtt.
// "bbr1" (picoquic_bbr1_alg_state_t, bbr1.c:211-217; user 2026-11-21 BBR comparison): 0 startup, 1 drain, 2 probe_bw,
// 3 probe_rtt, 4 startup_long_rtt -> startup.
inline const char* bbrPhase(uint64_t state, bool bbr1 = false) {
  if (bbr1) {
    switch (state & 0xff) {
      case 1: return "drain";
      case 2: return "probe_bw";
      case 3: return "probe_rtt";
      default: return "startup";
    }
  }
  switch (state & 0xff) {
    case 1: return "drain";
    case 2: case 3: case 4: case 5: return "probe_bw";
    case 6: return "probe_rtt";
    default: return "startup";
  }
}

// ACK frames (0x02 / 0x03) of one decrypted 1-RTT packet -> acknowledged packet-number ranges [lo, hi].
inline std::vector<std::pair<uint64_t, uint64_t>> ackRanges(const uint8_t* p, size_t n) {
  std::vector<std::pair<uint64_t, uint64_t>> out;
  size_t i = 0;
  while (i < n) {
    const uint8_t type = p[i];
    if (type == 0x02 || type == 0x03) {
      uint64_t blocks = 0, largest = 0, delay = 0, v = 0;
      size_t used = 0;
      if (picoquic_parse_ack_header(p + i, n - i, &blocks, nullptr, &largest, &delay, &used, 0) != 0) break;
      size_t j = i + used, l = picoquic_varint_decode(p + j, n - j, &v);
      if (!l || v > largest) break;
      j += l;
      uint64_t hi = largest, lo = largest - v;
      out.push_back({lo, hi});
      for (uint64_t b = 0; b < blocks; ++b) {
        uint64_t gap = 0, len = 0;
        size_t a = picoquic_varint_decode(p + j, n - j, &gap);
        if (!a) return out;
        j += a;
        a = picoquic_varint_decode(p + j, n - j, &len);
        if (!a || lo < gap + 2) return out;
        j += a;
        hi = lo - gap - 2;
        if (len > hi) return out;
        lo = hi - len;
        out.push_back({lo, hi});
      }
    }
    size_t used = 0;
    int pureAck = 0;
    if (picoquic_skip_frame(p + i, n - i, &used, &pureAck) != 0 || used == 0) break;
    i += used;
  }
  return out;
}

// Connection close record (user 2026-11-20, client-disconnect report; simlab/disconnects.py reads it): one line per
// close event on either side, in logs/quicsim.log. local / remote: picoquic's error codes (picoquic.h PICOQUIC_ERROR_*,
// class 0x400: idle timeout 0x433, stateless reset 0x41e, disconnected 0x414; below 0x400 a QUIC transport error);
// app: the application error; ready 0: closed before the handshake completed (handshake failure).
inline void logClose(picoquic_cnx_t* cnx, const std::string& sid, const char* side, picoquic_call_back_event_t ev) {
  const char* what = ev == picoquic_callback_stateless_reset ? "stateless_reset"
                     : ev == picoquic_callback_application_close ? "application_close" : "close";
  std::fprintf(stderr, "quicsim close: unix_us=%lld sid=%s side=%s event=%s local_error=0x%llx remote_error=0x%llx "
               "app_error=0x%llx ready=%d\n", (long long)simClock().unixUsNow(), sid.c_str(), side, what,
               (unsigned long long)picoquic_get_local_error(cnx), (unsigned long long)picoquic_get_remote_error(cnx),
               (unsigned long long)picoquic_get_application_error(cnx),
               int(picoquic_get_cnx_state(cnx) >= picoquic_state_ready));
}

class QuicFlowSender {
 public:
  QuicFlowSender(QFlow* f, const VideoConfig& c, ns3::Time leaveAt, ns3::picoquic_ns3::QuicTransport* tr)
      : f_(f), cfg_(c), leaveAt_(leaveAt), tr_(tr) {
    params_ = c.video;
    params_.rateKbps = f->rateKbps;
  }

  picoquic_cnx_t* cnx() const { return cnx_; }
  QFlow* flow() const { return f_; }
  bool done() const { return done_; }

  void attach(picoquic_cnx_t* c) { cnx_ = c; }

  // The connection is established (server: handshake confirmed): the TCP stand-in's OnConnected.
  void onReady() {
    using namespace ns3;
    if (started_ || done_) return;
    started_ = true;
    const std::string base = cfg_.pubDir + "/" + f_->sid;
    acks_.open(base + "-acks.csv",
               "mono_us,sent_mono_us,rtt_us,min_rtt_us,srtt_us,rate_valid,app_limited,send_bps,ack_bps,"
               "bbr_bw_bps,cwnd_bytes,inflight_bytes,stream_buffer_bytes,bytes_acked_total,"
               "bytes_sent_at_send,phase,newly_lost,relay_saturated,seq,owd_us");
    sent_.open(base + "-sent.csv", "send_mono_us,bytes,seq");
    frames_.open(base + "-frames.csv", "index,keyframe,size,send_us,write_us,stream");
    drops_.open(base + "-drops.csv", "t_us,index,gop,keyframe,size,age_us");
    cc_.open(base + "-cc.csv",
             "t_us,cc,srtt_us,min_rtt_us,latest_rtt_us,cwnd_bytes,inflight_bytes,pacing_bps,bw_est_bps,"
             "bytes_sent,bytes_acked,retx_bytes,lost_packets,app_bytes,queue_bytes,queue_age_us,"
             "quic_unsent_bytes,backlog_bytes,dropped_frames");
    if (cfg_.pktLog) {
      pkts_.open(base + "-pkts.csv", "send_mono_us,pn,size");
      pktacks_.open(base + "-pktacks.csv", "ack_mono_us,ranges");
    }
    schedule_.startUs = uint64_t(simClock().unixUs(simClock().epoch));
    schedule_.phaseUs = uint64_t(f_->phaseMs) * 1000;
    schedule_.fps = params_.fps;
    schedule_.gopFrames = params_.gopFrames;
    queue_.emplace(cfg_.sendBufferMs * 1000);
    nextIndex_ = schedule_.firstFrame(uint64_t(simClock().unixUsNow()));
    scheduleFrame();
    statsEv_ = Simulator::Schedule(MilliSeconds(cfg_.statsMs), &QuicFlowSender::OnStats, this);
    if (cfg_.sendBufferMs > 0) pumpEv_ = Simulator::Schedule(MicroSeconds(5000), &QuicFlowSender::OnPump, this);
    if (!leaveAt_.IsZero()) Simulator::Schedule(leaveAt_ - Simulator::Now(), &QuicFlowSender::finish, this);
  }

  void finish() {
    if (done_) return;
    done_ = true;
    frameEv_.Cancel();
    pumpEv_.Cancel();
    statsEv_.Cancel();
    writeOwd(true);
    for (Csv* c : {&acks_, &sent_, &frames_, &drops_, &cc_, &pkts_, &pktacks_}) c->close();
    if (cnx_ && cnx_->cnx_state < picoquic_state_disconnecting) {
      picoquic_close(cnx_, 0);
      tr_->SchedulePumpNow();
    }
  }

  // ── observation (QuicObs callbacks) ───────────────────────────────────────
  void onOutgoing(uint64_t pn) { pendingPn_ = pn; havePending_ = true; }
  // Retransmission-timeout chains (user 2026-11-20, near misses in the disconnect report): picoquic's count of timeouts
  // in a row without an ACK on the path (path->nb_retransmit, reset by an ACK); it disconnects at the 10th
  // (loss_recovery.c:491). One "quicsim rto_chain:" line in logs/quicsim.log each time a chain reaches a new level >= 5.
  void onTimeoutChain(uint64_t n) {
    if (n == 0) { chainLogged_ = 0; return; }
    if (n >= 5 && n > chainLogged_) {
      chainLogged_ = n;
      std::fprintf(stderr, "quicsim rto_chain: unix_us=%lld sid=%s side=server timeouts=%llu\n",
                   (long long)simClock().unixUsNow(), f_->sid.c_str(), (unsigned long long)n);
    }
  }

  // Stream bytes [off, off + len) sent on stream sid: the part below the highest offset sent so far is retransmitted
  // (mvfst's totalBytesRetransmitted, the testbed's -cc.csv retx_bytes).
  uint64_t streamSent(uint64_t sid, uint64_t off, uint64_t len) {
    uint64_t& hi = sentHi_[sid];
    const uint64_t end = off + len;
    const uint64_t again = off < hi ? std::min(end, hi) - off : 0;
    hi = std::max(hi, end);
    return again;
  }
  void addRetx(uint64_t b) { retxBytes_ += b; }

  // The datagram leaves the transport: tag it (router, GT-Q, receiver) and record a 1-RTT packet.
  void onSend(ns3::Ptr<ns3::Packet> p) {
    using namespace ns3;
    FlowTag tag;
    tag.kind = Kind::Video;
    tag.flow = f_->index;
    tag.sendNs = Simulator::Now().GetNanoSeconds();
    tag.tx = std::numeric_limits<uint64_t>::max();   // handshake / control
    if (havePending_ && !done_ && started_) {
      havePending_ = false;
      const uint64_t pn = pendingPn_;
      const uint32_t len = p->GetSize();
      if (f_->unacked.empty()) f_->deliveredTimeNs = f_->firstSentNs = tag.sendNs;   // nothing in flight (RFC)
      f_->sentTotal += len;
      f_->unacked[pn] = {tag.sendNs, len, f_->sentTotal, -1, f_->delivered,
                         f_->deliveredTimeNs ? f_->deliveredTimeNs : tag.sendNs,
                         f_->firstSentNs ? f_->firstSentNs : tag.sendNs};
      tag.tx = pn;
      const int64_t mono = simClock().monoUsNow();
      sent_ << mono << ',' << len << ',' << nextSeq() << '\n';
      if (pkts_.isOpen()) pkts_ << mono << ',' << pn << ',' << len << '\n';
      ++f_->owdBins[mono / 5000].sent;
      f_->releaseOld(tag.sendNs);
    }
    havePending_ = false;
    if (!noTag()) p->AddPacketTag(tag);
  }

  void onLost() {
    if (done_ || !started_) return;
    ++f_->lostPackets;
    ++f_->lostSinceRow;
  }

  void onAppLimited(bool limited) { appLimited_ = limited; }

  // One decrypted 1-RTT packet from the client: the packets its ACK frames newly acknowledge.
  void onAckFrames(const uint8_t* payload, size_t n) {
    using namespace ns3;
    if (done_ || !started_) return;
    std::vector<uint64_t> acked;
    for (auto [lo, hi] : ackRanges(payload, n)) {
      for (auto it = f_->unacked.lower_bound(lo); it != f_->unacked.end() && it->first <= hi;) {
        acked.push_back(it->first);
        if (acked.size() == 1 || it->first > largest_.first) largest_ = {it->first, it->second};
        f_->delivered += it->second.size;
        it = f_->unacked.erase(it);
      }
    }
    if (acked.empty()) return;  // no newly acknowledged packet: no row (video.h RecordAck)
    const int64_t nowNs = Simulator::Now().GetNanoSeconds();
    const QTx t = largest_.second;
    f_->deliveredTimeNs = nowNs;
    f_->firstSentNs = t.sendNs;
    // picoquic processes the frames after this call: the row reads its state once the packet is processed.
    Simulator::ScheduleNow(&QuicFlowSender::RecordAck, this, t, std::move(acked));
  }

  void RecordAck(QTx t, std::vector<uint64_t> acked) {
    using namespace ns3;
    if (done_ || !cnx_) return;
    picoquic_path_t* path = cnx_->path[0];
    const int64_t nowNs = Simulator::Now().GetNanoSeconds();
    const double sendUs = double(t.sendNs - t.firstSentNs) / 1e3;
    const double ackUs = double(nowNs - t.deliveredTimeNs) / 1e3;
    const uint64_t delivered = f_->delivered - t.deliveredAtSend;
    const bool rateValid = sendUs > 0 && ackUs > 0 && delivered > 0;
    uint64_t state = 0, bw = 0;
    if (path->congestion_alg_state && QuicObs::get().inner && QuicObs::get().inner->alg_observe) {
      QuicObs::get().inner->alg_observe(path, &state, &bw);
    }
    const uint32_t lost = uint32_t(f_->lostSinceRow);
    f_->lostSinceRow = 0;
    acks_ << simClock().monoUsNow() << ',' << simClock().monoUs(NanoSeconds(t.sendNs)) << ','
          << (nowNs - t.sendNs) / 1000 << ',' << path->rtt_min << ',' << path->smoothed_rtt << ',' << int(rateValid)
          << ',' << int(appLimited_) << ',' << uint64_t(rateValid ? delivered * 8e6 / sendUs : 0) << ','
          << uint64_t(rateValid ? delivered * 8e6 / ackUs : 0) << ',' << bw * 8 << ',' << path->cwin << ','
          << path->bytes_in_transit << ',' << queue_->bytes() + unsent() << ',' << f_->delivered << ','
          << t.sentTotal << ',' << bbrPhase(state, QuicObs::get().bbr1) << ',' << lost << ",0," << nextSeq() << ',';
    if (t.arriveNs >= 0) acks_ << (t.arriveNs - t.sendNs) / 1000;
    acks_ << '\n';
    if (pktacks_.isOpen()) {
      std::sort(acked.begin(), acked.end());
      std::ostringstream r;
      for (size_t i = 0; i < acked.size();) {
        size_t j = i;
        while (j + 1 < acked.size() && acked[j + 1] == acked[j] + 1) ++j;
        r << (i ? ";" : "") << acked[i] << '-' << acked[j];
        i = j + 1;
      }
      pktacks_ << simClock().monoUsNow() << ',' << r.str() << '\n';
    }
  }

  void onClosed() {
    cnx_ = nullptr;
    finish();
  }
  const std::string& sid() const { return f_->sid; }

 private:
  void scheduleFrame() {
    const int64_t now = simClock().unixUsNow();
    const int64_t due = int64_t(schedule_.timeUs(nextIndex_));
    frameEv_ = ns3::Simulator::Schedule(ns3::MicroSeconds(due > now ? due - now : 0), &QuicFlowSender::OnFrame, this);
  }

  void OnFrame() {
    if (done_) return;
    std::vector<qvideo::QueuedFrame> dropped;
    const uint64_t now = uint64_t(simClock().unixUsNow());
    for (; schedule_.timeUs(nextIndex_) <= now; ++nextIndex_) {
      const uint64_t k = nextIndex_;
      queue_->push({k, k / params_.gopFrames, k % params_.gopFrames == 0, qvideo::frameSize(params_, k), now},
                   dropped);
    }
    logDrops(dropped);
    pump();
    scheduleFrame();
  }

  void OnPump() {
    if (done_) return;
    pump();
    pumpEv_ = ns3::Simulator::Schedule(ns3::MicroSeconds(5000), &QuicFlowSender::OnPump, this);
  }

  // Stream bytes written but not yet sent once (Server.cpp: QUIC unsent), over the streams not yet fully sent.
  uint64_t unsent() {
    uint64_t u = 0;
    for (auto it = open_.begin(); it != open_.end();) {
      picoquic_stream_head_t* s = cnx_ ? picoquic_find_stream(cnx_, it->first) : nullptr;
      const uint64_t sent = s ? s->sent_offset : it->second;
      if (sent >= it->second && it->first != stream_) {
        it = open_.erase(it);
        continue;
      }
      u += it->second > sent ? it->second - sent : 0;
      ++it;
    }
    return u;
  }

  // Hand queued frames to QUIC while its unsent data is below one cwnd (Server.cpp pump(), video.h).
  void pump() {
    std::vector<qvideo::QueuedFrame> dropped;
    queue_->dropStale(uint64_t(simClock().unixUsNow()), dropped);
    logDrops(dropped);
    if (!cnx_) return;
    uint64_t pending = unsent();
    const uint64_t cwnd = cnx_->path[0]->cwin;
    const uint64_t cap = cfg_.sendBufferMs > 0 ? std::max<uint64_t>(cwnd, 1) : std::numeric_limits<uint64_t>::max();
    bool wrote = false;
    while (!queue_->empty() && pending < cap) {
      const qvideo::QueuedFrame fr = queue_->front();
      queue_->pop();
      writeFrame(fr);
      pending += fr.size;
      wrote = true;
    }
    if (wrote) tr_->SchedulePumpNow();
  }

  void logDrops(const std::vector<qvideo::QueuedFrame>& dropped) {
    const int64_t now = simClock().unixUsNow();
    for (const auto& fr : dropped) {
      drops_ << now << ',' << fr.index << ',' << fr.gop << ',' << int(fr.keyframe) << ',' << fr.size << ','
             << now - int64_t(fr.producedUs) << '\n';
    }
    droppedFrames_ += dropped.size();
    droppedSinceWrite_ += dropped.size();
  }

  void writeFrame(const qvideo::QueuedFrame& fr) {
    if (fr.keyframe || !haveStream_) {   // one unidirectional stream per GOP (server ids 3, 7, 11, ...)
      if (haveStream_) picoquic_add_to_stream(cnx_, stream_, nullptr, 0, 1);
      stream_ = picoquic_get_next_local_stream_id(cnx_, 1);
      haveStream_ = true;
    }
    if (zeros_.size() < fr.size) zeros_.resize(fr.size);
    if (picoquic_add_to_stream(cnx_, stream_, zeros_.data(), fr.size, 0) != 0) {
      throw std::runtime_error("picoquic_add_to_stream failed: " + f_->sid);
    }
    appBytes_ += fr.size;
    uint64_t& w = open_[stream_];
    w += fr.size;
    f_->frames[stream_].push_back({w, fr.index, fr.keyframe, fr.size, fr.producedUs, uint32_t(droppedSinceWrite_)});
    droppedSinceWrite_ = 0;
    frames_ << fr.index << ',' << int(fr.keyframe) << ',' << fr.size << ',' << fr.producedUs << ','
            << simClock().unixUsNow() << ',' << stream_ << '\n';
  }

  void OnStats() {
    if (done_) return;
    using namespace ns3;
    const int64_t t = simClock().unixUsNow();
    const uint64_t u = unsent();
    picoquic_path_t* path = cnx_ ? cnx_->path[0] : nullptr;
    uint64_t state = 0, bw = 0;
    if (path && path->congestion_alg_state && QuicObs::get().inner && QuicObs::get().inner->alg_observe) {
      QuicObs::get().inner->alg_observe(path, &state, &bw);
    }
    cc_ << t << ',' << QuicObs::get().alg.congestion_algorithm_id << ',' << (path ? path->smoothed_rtt : 0) << ','
        << (path ? path->rtt_min : 0) << ',' << (path ? path->rtt_sample : 0) << ',' << (path ? path->cwin : 0) << ','
        << (path ? path->bytes_in_transit : 0) << ',' << (cnx_ ? picoquic_get_pacing_rate(cnx_) * 8 : 0) << ','
        << bw * 8 << ',' << f_->sentTotal << ',' << f_->delivered << ',' << retxBytes_ << ','
        << f_->lostPackets << ',' << appBytes_ << ',' << queue_->bytes() << ',' << queue_->oldestAgeUs(uint64_t(t))
        << ',' << u << ',' << queue_->bytes() + u << ',' << droppedFrames_ << '\n';
    writeOwd(false);
    statsEv_ = Simulator::Schedule(MilliSeconds(cfg_.statsMs), &QuicFlowSender::OnStats, this);
  }

  // -owd.csv: as video.h VideoSender::writeOwd (5 ms send-time bins, streamed behind the record horizon).
  void writeOwd(bool final) {
    auto& bins = f_->owdBins;
    if (f_->owdClosed) return;
    if (final) f_->owdClosed = true;
    if (bins.empty()) {
      if (final) owd_.close();
      return;
    }
    int64_t limit = bins.rbegin()->first;
    if (!final) {
      const int64_t safeUs = simClock().monoUsNow() - kRecordHorizonNs / 1000;
      limit = std::min(limit, safeUs / 5000 - 1);
      auto it = bins.upper_bound(limit);
      if (it == bins.begin()) return;
      limit = std::prev(it)->first;
    }
    if (!owd_.isOpen()) {
      owd_.open(cfg_.pubDir + "/" + f_->sid + "-owd.csv",
                "t_us,bin_mono_us,packets_sent,packets_timed,owd_min_us,owd_mean_us,owd_max_us");
      nextOwdBin_ = bins.begin()->first;
    }
    const int64_t unixMinusMonoUs = simClock().unix0Ns / 1000 - simClock().mono0Ns / 1000;
    for (int64_t bin = nextOwdBin_; bin <= limit; ++bin) {
      auto it = bins.find(bin);
      owd_ << bin * 5000 + unixMinusMonoUs << ',' << bin * 5000 << ',';
      if (it == bins.end()) {
        owd_ << "0,0,,,\n";
        continue;
      }
      const OwdBin& b = it->second;
      owd_ << b.sent << ',' << b.timed << ',';
      if (b.timed) owd_ << b.minUs << ',' << b.sumUs / b.timed << ',' << b.maxUs;
      else owd_ << ",,";
      owd_ << '\n';
      bins.erase(it);
    }
    nextOwdBin_ = limit + 1;
    f_->owdWritten = nextOwdBin_;
    if (final) owd_.close();
  }

  QFlow* f_;
  VideoConfig cfg_;
  qvideo::VideoParams params_;
  ns3::Time leaveAt_;
  ns3::picoquic_ns3::QuicTransport* tr_;
  picoquic_cnx_t* cnx_{nullptr};
  qvideo::Schedule schedule_;
  std::optional<qvideo::SendQueue> queue_;
  uint64_t nextIndex_{0}, appBytes_{0}, droppedFrames_{0}, droppedSinceWrite_{0}, stream_{0};
  bool haveStream_{false}, started_{false}, done_{false}, havePending_{false}, appLimited_{false};
  uint64_t pendingPn_{0};
  uint64_t chainLogged_{0};
  std::pair<uint64_t, QTx> largest_{};
  std::map<uint64_t, uint64_t> open_;   // stream -> bytes written, for streams not yet fully sent
  std::map<uint64_t, uint64_t> sentHi_; // stream -> highest offset sent (retransmission count)
  uint64_t retxBytes_{0};
  std::vector<uint8_t> zeros_;
  ns3::EventId frameEv_, pumpEv_, statsEv_;
  Csv acks_, sent_, frames_, drops_, cc_, pkts_, pktacks_, owd_;
  int64_t nextOwdBin_{0};
};

// ── unified-log and congestion-control callbacks ────────────────────────────
namespace qobs {
inline QuicFlowSender* of(picoquic_cnx_t* c) {
  auto& m = QuicObs::get().byCnx;
  auto it = m.find(c);
  return it == m.end() ? nullptr : it->second;
}
inline void quicAppMessage(picoquic_quic_t*, void*, const picoquic_connection_id_t*, const char*, va_list) {}
inline void quicClose(picoquic_quic_t*, void*) {}
inline void appMessage(picoquic_cnx_t*, void*, const char*, va_list) {}
inline void pdu(picoquic_cnx_t*, void*, int, uint64_t, const struct sockaddr*, const struct sockaddr*, size_t, uint64_t,
                unsigned char) {}
inline void packet(picoquic_cnx_t* cnx, void*, picoquic_path_t*, int receiving, uint64_t,
                   struct st_picoquic_packet_header_t* ph, const uint8_t* bytes, size_t bytesMax) {
  if (!receiving || ph->ptype != picoquic_packet_1rtt_protected) return;
  if (QuicFlowSender* s = of(cnx)) {
    if (ph->offset < bytesMax) s->onAckFrames(bytes + ph->offset, std::min<size_t>(ph->payload_length, bytesMax - ph->offset));
  }
}
inline void dropped(picoquic_cnx_t*, void*, picoquic_path_t*, struct st_picoquic_packet_header_t*, size_t, int, uint64_t) {}
inline void buffered(picoquic_cnx_t*, void*, picoquic_path_t*, picoquic_packet_type_enum, uint64_t) {}
// Only ack-eliciting 1-RTT packets are packets in the records, as on the testbed (mvfst's packetsWritten "new
// outstanding packets": ACK-only packets are not outstanding) and in the TCP stand-in (data segments only). The
// plaintext frames are found as picoquic's binlog finds them (logwriter.c binlog_outgoing_packet).
inline void outgoing(picoquic_cnx_t* cnx, void*, picoquic_path_t* path, uint8_t* bytes, uint64_t pn, size_t pnLength,
                     size_t length, uint8_t* sendBuffer, size_t sendLength, uint64_t) {
  // Long header (Initial / Handshake / 0-RTT): from send_buffer, whose header is written and not yet protected when
  // this callback runs (sender.c picoquic_protect_packet). Not bytes[0]: the plaintext buffer's header part is never
  // written (stale bytes, which made repeats differ in the 2026-11-20 smoke).
  if ((sendBuffer[0] & 0x80) != 0) return;
  QuicFlowSender* s = of(cnx);
  if (!s) return;
  picoquic_packet_header ph;
  picoquic_cnx_t* pc = cnx;
  struct sockaddr_in a {};
  a.sin_family = AF_INET;
  picoquic_parse_packet_header(cnx->quic, sendBuffer, sendLength, reinterpret_cast<struct sockaddr*>(&a), &ph, &pc, 0);
  bool eliciting = false;
  uint64_t retx = 0;
  for (size_t i = ph.pn_offset + pnLength; i < length;) {
    const uint8_t type = bytes[i];
    if (type >= picoquic_frame_type_stream_range_min && type <= picoquic_frame_type_stream_range_max) {
      uint64_t sid = 0, off = 0;
      size_t len = 0, hdr = 0;
      int fin = 0;
      if (picoquic_parse_stream_header(bytes + i, length - i, &sid, &off, &len, &fin, &hdr) == 0) {
        retx += s->streamSent(sid, off, len);   // bytes below the stream's highest offset sent: a retransmission
      }
    }
    size_t used = 0;
    int pureAck = 1;
    if (picoquic_skip_frame(bytes + i, length - i, &used, &pureAck) != 0 || used == 0) break;
    eliciting = eliciting || !pureAck;
    i += used;
  }
  s->addRetx(retx);
  if (path) s->onTimeoutChain(path->nb_retransmit);
  if (eliciting) s->onOutgoing(pn);
}
inline void lost(picoquic_cnx_t* cnx, void*, picoquic_path_t*, picoquic_packet_type_enum ptype, uint64_t, char const*,
                 picoquic_connection_id_t*, size_t, uint64_t) {
  if (ptype != picoquic_packet_1rtt_protected) return;
  if (QuicFlowSender* s = of(cnx)) s->onLost();
}
inline void alpn(picoquic_cnx_t*, void*, int, uint8_t const*, size_t, uint8_t const*, size_t, const ptls_iovec_t*, size_t) {}
inline void tpExt(picoquic_cnx_t*, void*, int, size_t, uint8_t*) {}
inline void ticket(picoquic_cnx_t*, void*, uint8_t*, uint16_t) {}
inline void newCnx(picoquic_cnx_t*, void*, void** ctx) { *ctx = &QuicObs::get(); }
inline void closeCnx(picoquic_cnx_t*, void*) {}
inline void ccDump(picoquic_cnx_t*, void*, picoquic_path_t*, uint64_t) {}
inline void flush(picoquic_cnx_t*, void*) {}

inline void ccNotify(picoquic_cnx_t* cnx, picoquic_path_t* path, picoquic_congestion_notification_t n,
                     picoquic_per_ack_state_t* ack, uint64_t now) {
  if (n == picoquic_congestion_notification_acknowledgement && ack) {
    if (QuicFlowSender* s = of(cnx)) s->onAppLimited(ack->is_app_limited);
  }
  QuicObs::get().inner->alg_notify(cnx, path, n, ack, now);
}

// cc = "<picoquic algorithm>[:<option string>]" (user 2026-11-21: "bbr1", "bbr:H"); without ':' exactly as before
// (picoquic_set_default_congestion_algorithm = the _ex call with a NULL option string, quicctx.c:5207-5210).
inline void install(picoquic_quic_t* quic, const std::string& cc) {
  QuicObs& o = QuicObs::get();
  const auto colon = cc.find(':');
  const std::string name = cc.substr(0, colon);
  if (!o.inner) {
    o.ccOption = colon == std::string::npos ? "" : cc.substr(colon + 1);
    o.bbr1 = name == "bbr1";
    o.inner = picoquic_get_congestion_algorithm(name.c_str());
    if (!o.inner) throw std::runtime_error("unknown picoquic congestion controller: " + cc);
    o.alg = *o.inner;          // same id, number, ECN mark, init / delete / observe
    o.alg.alg_notify = ccNotify;
    picoquic_unified_logging_t& l = o.log;
    l.log_quic_app_message = quicAppMessage;
    l.log_quic_pdu = nullptr;   // optional in picoquic (checked)
    l.log_quic_close = quicClose;
    l.log_app_message = appMessage;
    l.log_pdu = pdu;
    l.log_packet = packet;
    l.log_dropped_packet = dropped;
    l.log_buffered_packet = buffered;
    l.log_outgoing_packet = outgoing;
    l.log_packet_lost = lost;
    l.log_negotiated_alpn = alpn;
    l.log_transport_extension = tpExt;
    l.log_picotls_ticket = ticket;
    l.log_new_connection = newCnx;
    l.log_close_connection = closeCnx;
    l.log_cc_dump = ccDump;
    l.log_flush = flush;
  }
  if (o.ccOption.empty()) {
    picoquic_set_default_congestion_algorithm(quic, &o.alg);
  } else {
    picoquic_set_default_congestion_algorithm_ex(quic, &o.alg, o.ccOption.c_str());
  }
  if (picoquic_register_log_functions(quic, &o.log, nullptr) != 0) throw std::runtime_error("log registration failed");
  picoquic_set_log_level(quic, 1);   // keep logging past PICOQUIC_LOG_PACKET_MAX_SEQUENCE (the whole run)
}
}  // namespace qobs

// Deterministic randomness (smoke Q1a 2026-11-20: repeats differed). picoquic draws connection IDs, the reseeds of its
// public random generator (at context creation and at every handshake completion, tls_api.c picoquic_public_random_seed,
// sender.c) and picotls's client random / nonces from tls_master_ctx->random_bytes, by default the OS generator. It is
// replaced, for every context, by one splitmix64 sequence seeded from the run seed; the simulation is single-threaded
// and its event order is deterministic, so the draw order is too. Not replaced: OpenSSL's own generator inside the key
// exchange and RSA-PSS signing, which changes key / signature values only (fixed sizes: X25519 / P-256 shares, RSA-2048
// test certificate), never packet sizes or timing. FLAG: not secure, simulation only.
namespace qrand {
inline uint64_t& state() { static uint64_t s = 0; return s; }
inline void bytes(void* buf, size_t len) {
  auto* b = static_cast<uint8_t*>(buf);
  for (size_t i = 0; i < len; i += 8) {
    uint64_t z = (state() += 0x9e3779b97f4a7c15ull);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    z ^= z >> 31;
    std::memcpy(b + i, &z, std::min<size_t>(8, len - i));
  }
  static const bool trace = std::getenv("QUICSIMQ_RAND_TRACE") != nullptr;   // test only: one line per draw
  if (trace) std::fprintf(stderr, "qrand %.0f %zu %016llx\n", ns3::Simulator::Now().GetMicroSeconds() * 1.0, len,
                          (unsigned long long)state());
}
// Once in main, before any QuicContext: load picoquic's crypto providers (idempotent; they register the OS generator)
// and then register this one, which every later picoquic_create copies into its tls_master_ctx.
inline void seed(uint64_t s) {
  state() = s ^ 0x5eed5eed5eed5eedull;
  picoquic_tls_api_init();
  picoquic_register_crypto_random_provider_fn(bytes);
}
}  // namespace qrand

// Transport parameters of both ends: generous flow control (the receiver never limits; FLAG: mvfst defaults are not
// copied), one unidirectional stream per GOP for the whole run. Idle timeout 30 s: the testbed's value on both ends
// (qvideo Client.cpp / Server.cpp) and picoquic's own default (user 2026-11-20; it was 3600 s before).
inline void setTransportParams(picoquic_quic_t* q) {
  picoquic_set_default_tp_value(q, picoquic_tp_initial_max_data, uint64_t(1) << 32);
  picoquic_set_default_tp_value(q, picoquic_tp_initial_max_stream_data_uni, uint64_t(1) << 30);
  picoquic_set_default_tp_value(q, picoquic_tp_initial_max_streams_uni, 1u << 20);
  picoquic_set_default_tp_value(q, picoquic_tp_idle_timeout, 30000);
}

// picoquic's test certificates: <ns-3 copy>/contrib/picoquic/picoquic (the pinned tree) /certs, found from this
// file's path in the ns-3 copy (<copy>/scratch/quicsimq/video_quic.h). Cut lexically at "/scratch/": scratch/quicsimq
// is a symlink, so a ".." after it would resolve from the real quicsimq/ folder instead.
inline std::string certPath(const char* f) {
  const std::string here = __FILE__;
  return here.substr(0, here.rfind("/scratch/")) + "/contrib/picoquic/picoquic/certs/" + f;
}

// The publisher: one QUIC server for all clients (the testbed's qvideo-server), one QuicFlowSender per client.
class QuicVideoServer : public ns3::Application {
 public:
  QuicVideoServer(const QuicConfig& q, uint32_t maxConnections) : q_(q), maxConnections_(maxConnections) {}

  void add(std::unique_ptr<QuicFlowSender> s) { senders_[s->flow()->subIp.Get()] = std::move(s); }
  ns3::picoquic_ns3::QuicTransport* transport() { return tr_.get(); }

  // Created (on its node) before the senders, which keep the transport's pointer; started with the application.
  void create(ns3::Ptr<ns3::Node> node) {
    using namespace ns3::picoquic_ns3;
    certFile_ = certPath("cert.pem");
    keyFile_ = certPath("key.pem");
    QuicContextConfig c;
    c.maxConnections = maxConnections_;
    c.certFile = certFile_.c_str();
    c.keyFile = keyFile_.c_str();
    c.defaultAlpn = kAlpn;
    QuicContext ctx(c);
    ctx.SetMtuMax(kQuicMtuMaxIp);
    setTransportParams(ctx.GetNative());
    // No Retry (an extra round trip) for any client: picoquic forces one when more than 128 connections are
    // half-open at once (DDoS defence), and all initial clients connect at the same instant (connect_lead_s);
    // no source-port blocking either (picoquic's list of reflection ports).
    picoquic_set_max_half_open_retry_threshold(ctx.GetNative(), maxConnections_ + 1);
    picoquic_set_cookie_mode(ctx.GetNative(), 0);
    picoquic_disable_port_blocking(ctx.GetNative(), 1);
    qobs::install(ctx.GetNative(), q_.cc);
    tr_ = std::make_unique<QuicTransport>(std::move(ctx), node, ns3::InetSocketAddress(ns3::Ipv4Address::GetAny(), kQuicPort));
  }

  void StartApplication() override {
    tr_->SetNewConnectionCallback([this](picoquic_cnx_t* cnx) { onNew(cnx); });
    tr_->SetSendHook([](ns3::Ptr<ns3::Packet> p, picoquic_cnx_t* cnx) {
      if (QuicFlowSender* s = qobs::of(cnx)) s->onSend(p);
    });
    tr_->Start();
  }

  void StopApplication() override {
    for (auto& [ip, s] : senders_) s->finish();
  }

 private:
  static int callback(picoquic_cnx_t* cnx, uint64_t, uint8_t*, size_t, picoquic_call_back_event_t ev, void* ctx, void*) {
    auto* s = static_cast<QuicFlowSender*>(ctx);
    if (!s) return 0;
    if (ev == picoquic_callback_ready) s->onReady();
    else if (ev == picoquic_callback_close || ev == picoquic_callback_application_close ||
             ev == picoquic_callback_stateless_reset) {
      logClose(cnx, s->sid(), "server", ev);
      QuicObs::get().byCnx.erase(cnx);
      s->onClosed();
    }
    return 0;
  }

  void onNew(picoquic_cnx_t* cnx) {
    struct sockaddr* a = nullptr;
    picoquic_get_peer_addr(cnx, &a);
    if (!a || a->sa_family != AF_INET) throw std::runtime_error("QUIC peer is not IPv4");
    const uint32_t ip = ntohl(reinterpret_cast<struct sockaddr_in*>(a)->sin_addr.s_addr);
    auto it = senders_.find(ip);
    if (it == senders_.end()) throw std::runtime_error("QUIC connection from an unknown address");
    it->second->attach(cnx);
    QuicObs::get().byCnx[cnx] = it->second.get();
    picoquic_set_callback(cnx, &QuicVideoServer::callback, it->second.get());
  }

  QuicConfig q_;
  uint32_t maxConnections_;
  std::string certFile_, keyFile_;
  std::unique_ptr<ns3::picoquic_ns3::QuicTransport> tr_;
  std::map<uint32_t, std::unique_ptr<QuicFlowSender>> senders_;
};

// One client: connects at its join time, receives the GOP streams, writes the client frame / playback records
// (video.h VideoSink) and tags its datagrams (ACKs) for the router trace.
class QuicVideoClient : public ns3::Application {
 public:
  QuicVideoClient(QFlow* f, const VideoConfig& c, const QuicConfig& q, ns3::Ipv4Address pub, uint32_t fps,
                  ns3::Time connectAt, uint32_t ackGap, ns3::Time ackDelay)
      : f_(f), cfg_(c), q_(q), pub_(pub), playback_(uint64_t(1e6 / fps), uint64_t(c.bufferMs) * 1000),
        connectAt_(connectAt), ackGap_(ackGap), ackDelay_(ackDelay) {}

  void StartApplication() override {
    using namespace ns3;
    frames_.open(cfg_.clientDir + "/" + f_->sid + "-frames.csv", "index,keyframe,size,send_us,recv_us,owd_us,late_us");
    play_.open(cfg_.clientDir + "/" + f_->sid + "-playback.csv",
               "t_us,frames,bytes,goodput_bps,buffer_ms,stalls,stall_ms,owd_ms,skipped_frames");
    statsEv_ = Simulator::Schedule(MilliSeconds(cfg_.clientStatsMs), &QuicVideoClient::OnStats, this);
    connectEv_ = Simulator::Schedule(connectAt_ - Simulator::Now(), &QuicVideoClient::connect, this);
  }

  void StopApplication() override {
    stopped_ = true;  // data still in flight after the run's end is not recorded (files are closed)
    statsEv_.Cancel();
    connectEv_.Cancel();
    frames_.close();
    play_.close();
    if (tr_) tr_->Stop();
  }

 private:
  void connect() {
    using namespace ns3::picoquic_ns3;
    QuicContextConfig c;
    c.maxConnections = 1;
    c.defaultAlpn = kAlpn;
    c.disableCertVerification = true;
    c.ccAlgorithm = q_.cc;   // the client sends ACKs only
    QuicContext ctx(c);
    ctx.SetMtuMax(kQuicMtuMaxIp);
    setTransportParams(ctx.GetNative());
    if (q_.ack == "plan") {   // fixed policy (patch): no ack-frequency negotiation, so the sender cannot change it
      picoquic_set_default_tp_value(ctx.GetNative(), picoquic_tp_min_ack_delay, 0);
      picoquic_set_default_tp_value(ctx.GetNative(), picoquic_tp_max_ack_delay, 25000);
    }
    tr_ = std::make_unique<QuicTransport>(std::move(ctx), GetNode(), ns3::InetSocketAddress(ns3::Ipv4Address::GetAny(), f_->subPort));
    tr_->SetSendHook([this](ns3::Ptr<ns3::Packet> p, picoquic_cnx_t*) { onSend(p); });
    tr_->SetRecvHook([this](ns3::Ptr<const ns3::Packet> p) { onRecvPacket(p); });
    tr_->Start();
    QuicConnection* conn = tr_->CreateClientConnection(ns3::InetSocketAddress(pub_, kQuicPort), "test.example.com",
                                                       kAlpn, [this](picoquic_cnx_t* cnx, uint64_t sid, uint8_t*, size_t len,
                                                                     picoquic_call_back_event_t ev, void*) {
                                                         if (ev == picoquic_callback_stream_data ||
                                                             ev == picoquic_callback_stream_fin) {
                                                           onData(sid, len);
                                                         } else if (ev == picoquic_callback_close ||
                                                                    ev == picoquic_callback_application_close ||
                                                                    ev == picoquic_callback_stateless_reset) {
                                                           logClose(cnx, f_->sid, "client", ev);   // no reconnect
                                                         }
                                                         return 0;
                                                       });
    if (q_.ack == "plan") picoquic_set_fixed_ack_policy(conn->GetNative(), ackGap_, uint64_t(ackDelay_.GetMicroSeconds()));
  }

  void onSend(ns3::Ptr<ns3::Packet> p) {
    FlowTag tag;
    tag.kind = Kind::VideoAck;
    tag.flow = f_->index;
    tag.tx = std::numeric_limits<uint64_t>::max();
    tag.sendNs = ns3::Simulator::Now().GetNanoSeconds();
    if (!noTag()) p->AddPacketTag(tag);
  }

  // Every datagram as it arrives, before picoquic parses it: the packet's exact OWD (video.h VideoSink::OnRx).
  void onRecvPacket(ns3::Ptr<const ns3::Packet> p) {
    if (stopped_) return;
    FlowTag tag;
    if (!p->PeekPacketTag(tag) || tag.kind != Kind::Video || tag.tx == std::numeric_limits<uint64_t>::max()) return;
    const int64_t nowNs = ns3::Simulator::Now().GetNanoSeconds();
    auto it = f_->unacked.find(tag.tx);
    if (it == f_->unacked.end()) {   // released past the record horizon (finding, counted)
      if (!f_->owdClosed) ++lateArrivals();
      return;
    }
    if (it->second.arriveNs >= 0) return;
    it->second.arriveNs = nowNs;
    const int64_t owd = (nowNs - tag.sendNs) / 1000;
    const int64_t bin = simClock().monoUs(ns3::NanoSeconds(tag.sendNs)) / 5000;
    if (f_->owdClosed) return;
    if (bin < f_->owdWritten) {
      ++lateArrivals();
      return;
    }
    OwdBin& b = f_->owdBins[bin];
    b.minUs = b.timed ? std::min(b.minUs, owd) : owd;
    b.maxUs = b.timed ? std::max(b.maxUs, owd) : owd;
    b.sumUs += owd;
    ++b.timed;
  }

  void onData(uint64_t sid, size_t len) {
    if (stopped_) return;
    const uint64_t off = (f_->recvOff[sid] += len);
    const uint64_t now = uint64_t(simClock().unixUsNow());
    auto& q = f_->frames[sid];
    while (!q.empty() && q.front().end <= off) {
      const FrameRec fr = q.front();
      q.pop_front();
      const int64_t late = playback_.onFrame(fr.index, now, fr.skippedBefore);
      const uint64_t owd = now > fr.sendUs ? now - fr.sendUs : 0;
      ++nFrames_;
      bytes_ += fr.size;
      owdSumUs_ += owd;
      ++owdCount_;
      frames_ << fr.index << ',' << int(fr.keyframe) << ',' << fr.size << ',' << fr.sendUs << ',' << now << ','
              << owd << ',' << late << '\n';
    }
  }

  void OnStats() {
    const uint64_t now = uint64_t(simClock().unixUsNow());
    const double dt = lastStatsUs_ ? double(now - lastStatsUs_) / 1e6 : 0;
    const double goodput = dt > 0 ? double(bytes_ - lastBytes_) * 8 / dt : 0;
    const double owdMs = owdCount_ ? double(owdSumUs_) / double(owdCount_) / 1000 : 0;
    play_ << now << ',' << nFrames_ << ',' << bytes_ << ',' << uint64_t(goodput) << ','
          << playback_.bufferUs(now) / 1000 << ',' << playback_.stalls() << ',' << playback_.stallUs() / 1000 << ','
          << owdMs << ',' << playback_.skipped() << '\n';
    lastStatsUs_ = now;
    lastBytes_ = bytes_;
    owdSumUs_ = 0;
    owdCount_ = 0;
    statsEv_ = ns3::Simulator::Schedule(ns3::MilliSeconds(cfg_.clientStatsMs), &QuicVideoClient::OnStats, this);
  }

  QFlow* f_;
  VideoConfig cfg_;
  QuicConfig q_;
  ns3::Ipv4Address pub_;
  qvideo::Playback playback_;
  ns3::Time connectAt_;
  uint32_t ackGap_;
  ns3::Time ackDelay_;
  std::unique_ptr<ns3::picoquic_ns3::QuicTransport> tr_;
  uint64_t nFrames_{0}, bytes_{0}, lastBytes_{0}, lastStatsUs_{0}, owdSumUs_{0}, owdCount_{0};
  ns3::EventId statsEv_, connectEv_;
  bool stopped_{false};
  Csv frames_, play_;
};

}  // namespace quicsim
