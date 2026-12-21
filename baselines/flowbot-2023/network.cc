// Execute a generated point-to-point topology and its application schedule.
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"
#include "ns3/nix-vector-helper.h"
#include "ns3/point-to-point-module.h"
#include "ns3/traffic-control-module.h"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <set>
#include <vector>

using namespace ns3;
namespace fs = std::filesystem;
static std::map<int, uint64_t> received;
static std::map<std::string, Ptr<QueueDisc>> queues;
static std::ofstream samples, observations;
struct Measurement {
    int64_t rttUs = -1;
    double delayByteUs = 0;
    uint64_t bytes = 0;
};
static std::map<int, Measurement> measured;
static bool segmentedVideo = false;

static void Rtt(int port, Time, Time current) { measured[port].rttUs = current.GetMicroSeconds(); }

static void Read(Ptr<Socket> socket) {
    Address local;
    socket->GetSockName(local);
    int port = InetSocketAddress::ConvertFrom(local).GetPort();
    while (auto packet = socket->Recv()) {
        if (!packet->GetSize())
            break;
        received[port] += packet->GetSize();
        if (port != 9999) {
            auto tags = packet->GetByteTagIterator();
            while (tags.HasNext()) {
                auto item = tags.Next();
                if (item.GetTypeId() != TimestampTag::GetTypeId())
                    continue;
                TimestampTag stamp;
                item.GetTag(stamp);
                auto bytes = item.GetEnd() - item.GetStart();
                measured[port].bytes += bytes;
                measured[port].delayByteUs +=
                    bytes * static_cast<double>(
                                (Simulator::Now() - stamp.GetTimestamp()).GetMicroSeconds());
            }
        }
    }
}
static void Accept(Ptr<Socket> socket, const Address &) {
    socket->SetRecvCallback(MakeCallback(&Read));
}
struct Sender {
    Ptr<Socket> socket;
    double mbps;
    Time end;
    int port;
    bool segmented;
    Time nextSegment;
    uint32_t pending = 0;
};
static void Write(std::shared_ptr<Sender> sender) {
    Time now = Simulator::Now();
    Time left = sender->end - now;
    if (left <= Seconds(0)) {
        sender->socket->Close();
        return;
    }
    Time interval = std::min(MilliSeconds(2), left);
    uint32_t demand = interval.GetSeconds() * sender->mbps * 125000;
    if (sender->segmented) {
        if (sender->pending == 0 && now >= sender->nextSegment) {
            double segment = std::min(2.0, left.GetSeconds());
            sender->pending = segment * sender->mbps * 125000;
            sender->nextSegment = now + Seconds(segment);
        }
        demand = sender->pending;
    }
    uint32_t bytes = std::min(sender->socket->GetTxAvailable(), demand);
    if (bytes) {
        auto packet = Create<Packet>(bytes);
        if (sender->port != 9999) {
            TimestampTag stamp;
            stamp.SetTimestamp(now);
            packet->AddByteTag(stamp);
        }
        int sent = sender->socket->Send(packet);
        if (sent > 0 && sender->segmented)
            sender->pending -= sent;
    }
    Simulator::Schedule(interval, &Write, sender);
}
static void Start(Ptr<Node> node, Ipv4Address dest, int port, double mbps, double stop) {
    auto s = Socket::CreateSocket(node, TcpSocketFactory::GetTypeId());
    if (port != 9999)
        s->TraceConnectWithoutContext("RTT", MakeBoundCallback(&Rtt, port));
    s->Bind();
    s->Connect(InetSocketAddress(dest, port));
    Write(std::make_shared<Sender>(
        Sender{s, mbps, Seconds(stop), port, segmentedVideo && port != 9999, Simulator::Now()}));
}
static void Sample() {
    for (const auto &[label, queue] : queues)
        samples << Simulator::Now().GetMilliSeconds() << ',' << label << ',' << queue->GetNPackets()
                << '\n';
    for (auto &[port, m] : measured) {
        if (m.bytes || m.rttUs >= 0) {
            observations << Simulator::Now().GetMilliSeconds() << ',' << port << ',' << m.bytes
                         << ',' << m.rttUs << ',' << (m.bytes ? m.delayByteUs / m.bytes : -1)
                         << '\n';
            m.bytes = 0;
            m.delayByteUs = 0;
        }
    }
    Simulator::Schedule(MilliSeconds(5), &Sample);
}
int main(int argc, char **argv) {
    if (argc != 2)
        return 2;
    fs::path dir(argv[1]);
    std::ifstream plan(dir / "network.tsv");
    int count, seed;
    double duration;
    std::string cca;
    if (!(plan >> count >> duration >> seed >> cca >> segmentedVideo))
        return 2;
    RngSeedManager::SetSeed(1);
    RngSeedManager::SetRun(seed);
    Config::SetDefault("ns3::TcpL4Protocol::SocketType",
                       TypeIdValue(TypeId::LookupByName("ns3::" + cca)));
    // Large buffers (ns-3 default 128 KB window-limits long-RTT flows) and a 1448 B MSS (default 536 B).
    Config::SetDefault("ns3::TcpSocket::SndBufSize", UintegerValue(16u << 20));
    Config::SetDefault("ns3::TcpSocket::RcvBufSize", UintegerValue(16u << 20));
    Config::SetDefault("ns3::TcpSocket::SegmentSize", UintegerValue(1448));
    NodeContainer nodes;
    nodes.Create(count);
    InternetStackHelper stack;
    Ipv4NixVectorHelper nix;
    stack.SetRoutingHelper(nix);
    stack.Install(nodes);
    Ipv4AddressHelper ip;
    ip.SetBase("10.0.0.0", "255.255.255.252");
    std::vector<Ipv4Address> address(count);
    std::set<std::pair<int, int>> listeners;
    std::vector<Ptr<Socket>> sinks;
    std::string kind;
    while (plan >> kind) {
        if (kind == "link") {
            int a, b, limit;
            double cap, delay;
            std::string name, aqm;
            plan >> a >> b >> cap >> delay >> name >> aqm >> limit;
            PointToPointHelper p;
            p.SetDeviceAttribute("DataRate",
                                 DataRateValue(DataRate(static_cast<uint64_t>(cap * 1e6))));
            p.SetChannelAttribute("Delay", TimeValue(Seconds(delay / 1000)));
            p.SetQueue("ns3::DropTailQueue<Packet>", "MaxSize", QueueSizeValue(QueueSize("1p")));
            auto devices = p.Install(nodes.Get(a), nodes.Get(b));
            if (name != "-") {
                TrafficControlHelper tc;
                tc.SetRootQueueDisc("ns3::" + aqm + "QueueDisc", "MaxSize",
                                    QueueSizeValue(QueueSize(std::to_string(limit) + "p")));
                queues[name] = tc.Install(devices.Get(0)).Get(0);
            }
            auto interfaces = ip.Assign(devices);
            address[a] = interfaces.GetAddress(0);
            address[b] = interfaces.GetAddress(1);
            ip.NewNetwork();
        } else if (kind == "flow") {
            int a, b, port;
            double rate, start, stop;
            plan >> a >> b >> port >> rate >> start >> stop;
            if (listeners.emplace(b, port).second) {
                auto sink = Socket::CreateSocket(nodes.Get(b), TcpSocketFactory::GetTypeId());
                NS_ABORT_MSG_IF(sink->Bind(InetSocketAddress(Ipv4Address::GetAny(), port)),
                                "bind failed");
                sink->Listen();
                sink->SetAcceptCallback(MakeNullCallback<bool, Ptr<Socket>, const Address &>(),
                                        MakeCallback(&Accept));
                sinks.push_back(sink);
            }
            received[port] = 0;
            Simulator::Schedule(Seconds(start), &Start, nodes.Get(a), address[b], port, rate, stop);
        } else
            return 2;
        if (!plan)
            return 2;
    }
    observations.open(dir / "observations.csv");
    observations << "time_ms,port,delivered_tagged_bytes,smoothed_rtt_us,app_delivery_delay_us\n";
    samples.open(dir / "queues.csv");
    samples << "time_ms,link,packets\n";
    Simulator::ScheduleNow(&Sample);
    Simulator::Stop(Seconds(duration));
    Simulator::Run();
    std::ofstream stats(dir / "received.csv");
    stats << "port,bytes\n";
    for (auto [port, bytes] : received)
        stats << port << ',' << bytes << '\n';
    Simulator::Destroy();
}
