// Tmix-style TCP replay of connection vectors (Weigle et al.), for the Hayes-2020 simulation background.
// Plan record:  tmix id=<id> init=<node> acc=<node> port=<acceptor port> cc=TcpNewReno file=<cvec file>
// cvec file (plain or gzip), one connection per line (written by evaluation/baselines/hayes-2020/tmix.py):
//   <start_s> S|C <mss_init> <mss_acc> <win_init> <win_acc> <n> d:b:w ...
//   d = 0 initiator -> acceptor, 1 acceptor -> initiator; b = ADU bytes; w = wait (s) after this ADU.
//   S (sequential): ADU i+1 starts w_i after ADU i was fully received. C (concurrent): each side sends its own
//   ADUs in order, w after each one was handed to TCP, independently of the other side.
// Not modelled (FLAG): Tmix's per-connection minimum RTT and loss rate (DelayBox); the topology's own delays apply.
// Records: <out>/traffic/<id>-tmix.csv: started, completed, bytes per direction, over the run.
#pragma once

#include "common.h"
#include "plan.h"

#include "ns3/core-module.h"
#include "ns3/internet-module.h"

#include <algorithm>
#include <array>
#include <fstream>
#include <zlib.h>
#include <map>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

namespace papersim {

struct TmixAdu {
  int dir;
  uint64_t bytes;
  double wait;
};

struct TmixConn;

struct TmixSide {
  ns3::Ptr<ns3::Socket> sock;
  std::vector<size_t> plan;   // C: indices of this side's ADUs
  size_t next{0};             // C: next of `plan`
  uint64_t toSend{0};         // bytes handed to this side and not yet written to TCP
  uint64_t received{0};       // bytes received by this side (S: of the current ADU)
};

struct TmixStats {
  uint64_t started{0}, completed{0}, bytes[2]{0, 0};
};

struct TmixConn : std::enable_shared_from_this<TmixConn> {
  bool conc{false};
  std::vector<TmixAdu> adus;
  size_t step{0};             // S: current ADU
  TmixSide side[2];           // 0 initiator, 1 acceptor
  size_t doneC{0};            // C: ADUs fully received
  bool finished{false};
  std::shared_ptr<TmixStats> st;

  void pump(int s) {
    auto& x = side[s];
    while (x.toSend > 0 && x.sock) {
      const uint32_t room = x.sock->GetTxAvailable();
      if (room == 0) return;
      const uint32_t n = uint32_t(std::min<uint64_t>({x.toSend, room, 1u << 16}));
      const int sent = x.sock->Send(ns3::Create<ns3::Packet>(n));
      if (sent <= 0) return;
      x.toSend -= uint64_t(sent);
    }
  }
  void give(int s, uint64_t bytes) {
    side[s].toSend += bytes;
    pump(s);
  }
  // S: start ADU `step` now
  void startStep() {
    if (step >= adus.size()) return finish();
    give(adus[step].dir, adus[step].bytes);
  }
  // C: side s hands its next ADU to TCP, then waits before the following one
  void concNext(int s) {
    auto& x = side[s];
    if (x.next >= x.plan.size()) return;
    const TmixAdu& a = adus[x.plan[x.next++]];
    give(s, a.bytes);
    auto self = shared_from_this();
    ns3::Simulator::Schedule(ns3::Seconds(a.wait), [self, s]() { self->concNext(s); });
  }
  void received(int s, uint64_t n) {   // side s received n bytes
    st->bytes[1 - s] += n;
    if (conc) {
      side[s].received += n;
      uint64_t want = 0;
      for (const auto& a : adus) want += a.dir == 1 - s ? a.bytes : 0;
      if (side[s].received >= want) {
        side[s].received = want;
        if (++doneC == 2) finish();
      }
      return;
    }
    if (step >= adus.size() || adus[step].dir != 1 - s) return;
    side[s].received += n;
    if (side[s].received < adus[step].bytes) return;
    side[s].received = 0;
    const double w = adus[step].wait;
    ++step;
    auto self = shared_from_this();
    ns3::Simulator::Schedule(ns3::Seconds(w), [self]() { self->startStep(); });
  }
  void begin() {   // both sockets connected
    if (conc) {
      for (size_t i = 0; i < adus.size(); ++i) side[adus[i].dir].plan.push_back(i);
      for (int s = 0; s < 2; ++s) if (side[s].plan.empty()) ++doneC;
      if (doneC == 2) return finish();
      concNext(0);
      concNext(1);
    } else {
      startStep();
    }
  }
  void finish() {
    if (finished) return;
    finished = true;
    ++st->completed;
    for (auto& x : side)
      if (x.sock) x.sock->Close();
  }
};

inline std::vector<std::shared_ptr<TmixConn>> readCvecs(const std::string& file, std::vector<double>& start,
                                                        std::vector<std::array<uint32_t, 4>>& tcp) {
  gzFile in = gzopen(file.c_str(), "rb");   // plain or gzip
  if (!in) throw std::runtime_error("tmix: cannot read " + file);
  std::vector<std::shared_ptr<TmixConn>> out;
  std::string line;
  std::vector<char> buf(1 << 20);
  auto next = [&]() {
    line.clear();
    while (gzgets(in, buf.data(), int(buf.size()))) {
      line += buf.data();
      if (!line.empty() && line.back() == '\n') {
        line.pop_back();
        return true;
      }
    }
    return !line.empty();
  };
  while (next()) {
    if (line.empty() || line[0] == '#') continue;
    std::istringstream ls(line);
    double t;
    std::string type;
    uint32_t mi, ma, wi, wa;
    size_t n;
    ls >> t >> type >> mi >> ma >> wi >> wa >> n;
    auto c = std::make_shared<TmixConn>();
    c->conc = type == "C";
    for (size_t i = 0; i < n; ++i) {
      std::string tok;
      ls >> tok;
      const auto p = quicsim::splitList(tok, ':');
      c->adus.push_back({std::stoi(p[0]), std::stoull(p[1]), std::stod(p[2])});
    }
    if (!ls) throw std::runtime_error("tmix: bad line in " + file + ": " + line);
    start.push_back(t);
    tcp.push_back({mi, ma, wi, wa});
    out.push_back(std::move(c));
  }
  gzclose(in);
  return out;
}

inline ns3::Ptr<ns3::Socket> tmixSocket(ns3::Ptr<ns3::Node> node, ns3::TypeId cc, uint32_t mss, uint32_t win) {
  using namespace ns3;
  auto s = Socket::CreateSocket(node, TcpSocketFactory::GetTypeId());
  ObjectFactory f;
  f.SetTypeId(cc);
  DynamicCast<TcpSocketBase>(s)->SetCongestionControlAlgorithm(f.Create<TcpCongestionOps>());
  s->SetAttribute("SegmentSize", UintegerValue(std::max<uint32_t>(mss, 536)));
  s->SetAttribute("SndBufSize", UintegerValue(4u << 20));
  s->SetAttribute("RcvBufSize", UintegerValue(std::max<uint32_t>(win, 2 * mss)));   // trace's receive window
  return s;
}

template <class Network>
void installTmix(Network& net, const std::vector<const quicsim::Record*>& recs, const std::string& out,
                 ns3::Time epoch, ns3::Time end) {
  using namespace ns3;
  for (const auto* r : recs) {
    auto st = std::make_shared<TmixStats>();
    std::vector<double> start;
    std::vector<std::array<uint32_t, 4>> tcp;
    auto conns = readCvecs(r->str("file"), start, tcp);
    const TypeId cc = TypeId::LookupByName("ns3::" + r->str("cc"));
    auto initNode = net.nodes.at(r->str("init"));
    auto accNode = net.nodes.at(r->str("acc"));
    const uint16_t port = uint16_t(r->i64("port"));
    const Address dest = InetSocketAddress(net.addr.at(r->str("acc")), port);
    // acceptor: one listener; an accepted socket is matched to its connection by the initiator's port
    auto byPort = std::make_shared<std::map<uint16_t, std::shared_ptr<TmixConn>>>();
    // accepted sockets inherit the listener's settings: CC, MSS 1460 (the traces' usual), 64 KB window
    auto listen = tmixSocket(accNode, cc, 1460, 65535);
    if (listen->Bind(InetSocketAddress(Ipv4Address::GetAny(), port)) < 0) throw std::runtime_error("tmix bind");
    listen->Listen();
    listen->SetAcceptCallback(
        MakeNullCallback<bool, Ptr<Socket>, const Address&>(),
        Callback<void, Ptr<Socket>, const Address&>([byPort](Ptr<Socket> s, const Address& from) {
          const uint16_t p = InetSocketAddress::ConvertFrom(from).GetPort();
          auto it = byPort->find(p);
          if (it == byPort->end()) return;
          auto c = it->second;
          byPort->erase(it);
          c->side[1].sock = s;
          s->SetRecvCallback(Callback<void, Ptr<Socket>>([c](Ptr<Socket> x) {
            while (auto pk = x->Recv()) {
              if (!pk->GetSize()) break;
              c->received(1, pk->GetSize());
            }
          }));
          s->SetSendCallback(Callback<void, Ptr<Socket>, uint32_t>([c](Ptr<Socket>, uint32_t) { c->pump(1); }));
          c->begin();
        }));
    for (size_t i = 0; i < conns.size(); ++i) {
      const Time at = epoch + Seconds(start[i]);
      if (at >= end) continue;
      auto c = conns[i];
      c->st = st;
      const auto t = tcp[i];
      Simulator::Schedule(at, [c, initNode, dest, cc, t, byPort, st]() {
        ++st->started;
        auto s = tmixSocket(initNode, cc, t[0], t[2]);
        s->Bind();
        Address local;
        s->GetSockName(local);
        (*byPort)[InetSocketAddress::ConvertFrom(local).GetPort()] = c;
        c->side[0].sock = s;
        s->SetRecvCallback(Callback<void, Ptr<Socket>>([c](Ptr<Socket> x) {
          while (auto pk = x->Recv()) {
            if (!pk->GetSize()) break;
            c->received(0, pk->GetSize());
          }
        }));
        s->SetSendCallback(Callback<void, Ptr<Socket>, uint32_t>([c](Ptr<Socket>, uint32_t) { c->pump(0); }));
        s->Connect(dest);
      });
    }
    const std::string path = out + "/traffic/" + r->str("id") + "-tmix.csv";
    Simulator::Schedule(end, [st, path]() {
      quicsim::Csv f(path, "started,completed,bytes_init_to_acc,bytes_acc_to_init");
      f << st->started << ',' << st->completed << ',' << st->bytes[0] << ',' << st->bytes[1] << '\n';
    });
  }
}

}  // namespace papersim
