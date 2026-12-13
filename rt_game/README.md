# Real-Time Game Networking: TCP-only vs Hybrid TCP + UDP

Term project for 977-337 Network Programming and Simulation (Domain 3: Real-Time Gaming & Media).

A small multiplayer game server where 3 bot players send their positions 20 times per second.
The same game runs in two architectures, which are then benchmarked in Mininet with 0–10 %
packet loss and jitter:

| Mode | Control (join/leave) | Game state (positions) |
|---|---|---|
| `tcp` – TCP only | TCP | TCP (reliable, ordered, retransmits) |
| `udp` – Hybrid | TCP | UDP (sequence numbers, stale packets discarded, no retransmission) |

## Files

| File | Purpose |
|---|---|
| `protocol.py` | Binary packet format (`struct`), JSON control messages, TCP length-prefix framing |
| `server.py` | Game server: TCP control on port 7000, relays state over TCP or UDP (port 7001) to all other players |
| `client.py` | Bot player: joins, sends position updates, logs every received update (latency, seq, out-of-order) |
| `topo.py` | Mininet topology: 3 players – s1 – bottleneck link – s2 – server, with bw / delay / loss / jitter / max_queue_size |
| `bench.py` | Runs all scenarios automatically (5 network scenarios × 2 modes) |
| `analyze.py` | Builds `results/summary.csv` and graphs in `results/plots/` |

## Requirements

* Ubuntu with Mininet installed (`sudo mn --test pingall` works)
* Python 3.8+, `matplotlib` (in `netprog-env`) for `analyze.py` only

## How to run

```bash
# 1. run every experiment (about 5 minutes, needs sudo for Mininet)
sudo python3 bench.py

# 2. make the summary table and graphs
source ~/netprog-env/bin/activate
python3 analyze.py
```

Options: `sudo python3 bench.py --duration 30` (longer runs), `--only loss5` (one scenario).

### Interactive demo

```bash
sudo python3 topo.py --loss 5 --jitter 5ms
mininet> server python3 server.py &
mininet> p1 python3 client.py --server 10.0.0.100 --mode udp --duration 15 &
mininet> p2 python3 client.py --server 10.0.0.100 --mode udp --duration 15 &
mininet> p3 python3 client.py --server 10.0.0.100 --mode udp --duration 15
```
Each client prints a status line every second (packets received, stale packets, average latency).
Repeat with `--mode tcp` to compare.

### Without Mininet (quick local test)

```bash
python3 server.py &
python3 client.py --mode udp --duration 5 &
python3 client.py --mode udp --duration 5
```

## Network scenarios

Bottleneck link s1 ↔ s2: 10 Mbit/s, 10 ms delay, `max_queue_size` 100. Access links: 100 Mbit/s, 1 ms.

| Scenario | Loss | Jitter |
|---|---|---|
| loss0 (baseline) | 0 % | – |
| loss1 | 1 % | – |
| loss5 | 5 % | – |
| loss10 | 10 % | – |
| jitter10 | 0 % | 10 ms delay ± 10 ms |
| jitter40 | 0 % | 50 ms delay ± 40 ms (heavy, reorders packets) |

## Metrics

* **One-way latency** (mean, p95): sender timestamp → receiving player. All Mininet hosts share the
  same kernel clock, so the timestamps are directly comparable.
* **Jitter**: mean change in latency between consecutive updates from the same player.
* **Late updates**: % of updates arriving more than 100 ms after they were sent.
* **Delivery ratio**: updates received / updates sent.
* **Out-of-order rate**: % of updates older than one already received (UDP discards these).
