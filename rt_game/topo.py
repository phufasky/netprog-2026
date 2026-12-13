"""
topo.py - Mininet topology for the real-time game experiments.

    p1 ─┐
    p2 ─┼── s1 ════ bottleneck link ════ s2 ── server (10.0.0.100)
    p3 ─┘      (bw, delay, loss, jitter,
                max_queue_size set per run)

* Access links (players -> s1, server -> s2): 100 Mbit/s, 1 ms, no loss.
* Bottleneck link s1 <-> s2: configured from the command line / bench.py.
  Every game packet crosses it twice (player -> server -> other player).

Interactive use (opens the Mininet CLI):
    sudo python3 topo.py --loss 5 --delay 10ms --jitter 5ms
    mininet> server python3 server.py &
    mininet> p1 python3 client.py --server 10.0.0.100 --mode udp --duration 15
"""

import argparse

from mininet.cli import CLI
from mininet.link import TCLink
from mininet.log import setLogLevel
from mininet.net import Mininet
from mininet.node import OVSSwitch

SERVER_IP = "10.0.0.100"


def build_net(loss=0.0, delay="10ms", jitter=None, bw=10, queue=100, players=3):
    net = Mininet(controller=None, switch=OVSSwitch, link=TCLink, autoSetMacs=True)

    s1 = net.addSwitch("s1", failMode="standalone")
    s2 = net.addSwitch("s2", failMode="standalone")
    server = net.addHost("server", ip=SERVER_IP + "/24")
    net.addLink(server, s2, bw=100, delay="1ms")

    for i in range(1, players + 1):
        p = net.addHost(f"p{i}", ip=f"10.0.0.{i}/24")
        net.addLink(p, s1, bw=100, delay="1ms")

    # The bottleneck link where network conditions are degraded
    link_opts = dict(bw=bw, delay=delay, max_queue_size=queue)
    if loss > 0:
        link_opts["loss"] = loss
    if jitter:
        link_opts["jitter"] = jitter
    net.addLink(s1, s2, **link_opts)
    return net


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loss", type=float, default=0, help="packet loss %% on the bottleneck")
    ap.add_argument("--delay", default="10ms")
    ap.add_argument("--jitter", default=None, help="e.g. 5ms")
    ap.add_argument("--bw", type=float, default=10, help="Mbit/s")
    ap.add_argument("--queue", type=int, default=100, help="max_queue_size (packets)")
    ap.add_argument("--players", type=int, default=3)
    a = ap.parse_args()

    setLogLevel("info")
    net = build_net(a.loss, a.delay, a.jitter, a.bw, a.queue, a.players)
    net.start()
    net.pingAll()
    CLI(net)
    net.stop()


if __name__ == "__main__":
    main()
