// Paper-baseline additions to the QUIC simulator (quicsimq), included by the program build.py generates from
// simulation/quic/quicsimq/quicsimq.cc. Nothing here changes a plan that does not use these records:
//   path nodes=a,b,...,z            forced route a -> ... -> z and its reverse (static host routes, ahead of nix-vector)
//   bg ... process=tcp-ppbp tcp_cc=TcpNewReno [tcp_mss=1448]
//                                   PPBP bursts as one TCP connection each, application-paced at the burst rate
#pragma once

#include "common.h"
#include "plan.h"
#include "traffic.h"

#include "ns3/core-module.h"
#include "ns3/internet-module.h"

#include <algorithm>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace papersim {

template <class Network>
void installPaths(Network& net, const std::vector<const quicsim::Record*>& paths) {
  using namespace ns3;
  Ipv4StaticRoutingHelper helper;
  std::map<std::pair<std::string, std::string>, std::string> hop;   // (node, destination) -> next node
  for (const auto* path : paths) {
    auto nodes = quicsim::splitList(path->str("nodes"));
    for (int direction = 0; direction < 2; ++direction) {
      for (size_t i = 1; i < nodes.size(); ++i) {
        const std::string& from = nodes[i - 1];
        const std::string& next = nodes[i];
        auto [it, fresh] = hop.emplace(std::make_pair(from, nodes.back()), next);
        if (!fresh) {
          if (it->second != next) throw std::runtime_error("conflicting forced routes at " + from + " to " + nodes.back());
          continue;
        }
        auto local = net.nodes.at(from)->template GetObject<Ipv4>();
        auto remote = net.nodes.at(next)->template GetObject<Ipv4>();
        const Ipv4Address gateway =
            remote->GetAddress(remote->GetInterfaceForDevice(net.dev.at({next, from})), 0).GetLocal();
        helper.GetStaticRouting(local)->AddHostRouteTo(net.addr.at(nodes.back()), gateway,
                                                       local->GetInterfaceForDevice(net.dev.at({from, next})));
      }
      std::reverse(nodes.begin(), nodes.end());
    }
  }
}

struct TcpBurstStats {
  uint64_t received{0};
};

inline void drain(std::shared_ptr<TcpBurstStats> st, ns3::Ptr<ns3::Socket> s) {
  while (auto p = s->Recv()) {
    if (!p->GetSize()) break;
    st->received += p->GetSize();
  }
}

inline void sendPaced(ns3::Ptr<ns3::Socket> s, ns3::Time end, double mbps) {
  using namespace ns3;
  const Time left = end - Simulator::Now();
  if (left <= Seconds(0)) {
    s->Close();
    return;
  }
  const Time tick = std::min(left, MilliSeconds(1));
  const uint32_t want = uint32_t(tick.GetSeconds() * mbps * 125000);
  const uint32_t bytes = std::min(s->GetTxAvailable(), want);
  if (bytes) s->Send(Create<Packet>(bytes));
  Simulator::Schedule(tick, &sendPaced, s, end, mbps);
}

// One TCP connection per burst from src to dst:port; sink accepts all of them. Records:
// <outPrefix>-bursts.csv (as the UDP sources) and <outPrefix>-tcp.csv (bytes received over the run).
inline void installTcpBursts(ns3::Ptr<ns3::Node> src, ns3::Ptr<ns3::Node> dst, const quicsim::BgConfig& c,
                             uint16_t port, const std::string& cc, uint32_t mss, ns3::Time end) {
  using namespace ns3;
  {
    quicsim::Csv b(c.outPrefix + "-bursts.csv", "burst,start_s,duration_s,rate_mbps");
    for (size_t i = 0; i < c.bursts.size(); ++i)
      b << i << ',' << c.bursts[i].startS << ',' << c.bursts[i].durationS << ',' << c.bursts[i].rateMbps << '\n';
  }
  auto st = std::make_shared<TcpBurstStats>();
  auto sink = Socket::CreateSocket(dst, TcpSocketFactory::GetTypeId());
  if (sink->Bind(InetSocketAddress(Ipv4Address::GetAny(), port)) < 0) throw std::runtime_error("tcp sink bind " + c.id);
  sink->Listen();
  sink->SetAttribute("RcvBufSize", UintegerValue(16u << 20));
  sink->SetAcceptCallback(MakeNullCallback<bool, Ptr<Socket>, const Address&>(),
                          Callback<void, Ptr<Socket>, const Address&>(
                              [st](Ptr<Socket> s, const Address&) { s->SetRecvCallback(Callback<void, Ptr<Socket>>(
                                  [st](Ptr<Socket> x) { drain(st, x); })); }));
  const std::string out = c.outPrefix + "-tcp.csv";
  Simulator::Schedule(end, [st, out]() {
    quicsim::Csv t(out, "received_bytes");
    t << st->received << '\n';
  });
  const TypeId ccType = TypeId::LookupByName("ns3::" + cc);
  for (const auto& burst : c.bursts) {
    const Time at = c.start + Seconds(burst.startS);
    if (at >= end) continue;
    Simulator::Schedule(at, [src, burst, dest = c.dest, ccType, mss]() {
      auto s = Socket::CreateSocket(src, TcpSocketFactory::GetTypeId());
      auto tcp = DynamicCast<TcpSocketBase>(s);
      ObjectFactory f;
      f.SetTypeId(ccType);
      tcp->SetCongestionControlAlgorithm(f.Create<TcpCongestionOps>());
      s->SetAttribute("SndBufSize", UintegerValue(16u << 20));
      s->SetAttribute("RcvBufSize", UintegerValue(16u << 20));
      s->SetAttribute("SegmentSize", UintegerValue(mss));
      s->Bind();
      s->Connect(dest);
      sendPaced(s, Simulator::Now() + Seconds(burst.durationS), burst.rateMbps);
    });
  }
}

}  // namespace papersim
