"""
client.py - Bot game player used for the live demo and the benchmarks.

1. Connects to the server over TCP and sends JOIN (retries if the server is not up yet).
2. Every 1/rate seconds it moves (random walk) and sends a STATE packet:
       --mode udp : over UDP   (hybrid design: TCP control + UDP state)
       --mode tcp : over TCP   (everything on one reliable stream)
3. A listener thread receives the other players' STATE packets and logs, per packet:
       receive time, source player, seq, one-way latency, out-of-order flag
4. Loss compensation (UDP mode): a packet whose seq is older than the newest one
   already seen from that player is stale -> it is counted but NOT applied, so the
   game state never jumps backwards. Lost packets are simply skipped: the next
   update (50 ms later at 20 Hz) replaces them, so nothing is retransmitted.

Usage:  python3 client.py --server 10.0.0.100 --mode udp --duration 20 --log out/p1.csv
"""

import argparse
import csv
import json
import os
import random
import socket
import threading
import time

from protocol import (MSG_JOIN, MSG_LEAVE, MSG_WELCOME, TCP_PORT, pack_control,
                      pack_state, recv_frame, send_frame, unpack_control,
                      unpack_state)


class Player:
    def __init__(self, args):
        self.args = args
        self.running = True
        self.player_id = None
        self.sent = 0
        self.received = 0
        self.stale = 0
        self.last_seq = {}      # src player -> newest seq applied
        self.world = {}         # src player -> (x, y)  latest known positions
        self.rows = []          # log rows
        self.lat_window = []    # latencies for the 1-second status line
        self.lock = threading.Lock()

    # ---------- connect / join ----------
    def join(self):
        for attempt in range(1, 11):
            try:
                tcp = socket.create_connection((self.args.server, TCP_PORT), timeout=3)
                tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                send_frame(tcp, pack_control(MSG_JOIN, {"name": self.args.name,
                                                        "mode": self.args.mode}))
                msg_type, body = unpack_control(recv_frame(tcp))
                if msg_type != MSG_WELCOME:
                    raise ConnectionError("unexpected reply to JOIN")
                tcp.settimeout(None)
                self.tcp = tcp
                self.player_id = body["player_id"]
                self.udp_addr = (self.args.server, body["udp_port"])
                print(f"Joined as player {self.player_id} (state over {self.args.mode.upper()})",
                      flush=True)
                return
            except (ConnectionRefusedError, socket.timeout, OSError) as e:
                print(f"Join attempt {attempt} failed ({e.__class__.__name__}), retrying...",
                      flush=True)
                time.sleep(0.5)
        raise SystemExit("Could not reach server - is it running?")

    # ---------- receiving ----------
    def on_state(self, data):
        now = time.time()
        st = unpack_state(data)
        if st is None:
            return
        src, seq, sent_at, x, y = st
        latency_ms = (now - sent_at) * 1000.0
        with self.lock:
            last = self.last_seq.get(src, -1)
            out_of_order = seq <= last
            if out_of_order:
                self.stale += 1            # stale update: discard, keep newer state
            else:
                self.last_seq[src] = seq
                self.world[src] = (x, y)
            self.received += 1
            self.rows.append((f"{now:.6f}", src, seq, f"{latency_ms:.3f}", int(out_of_order)))
            self.lat_window.append(latency_ms)

    def listen_udp(self):
        self.udp.settimeout(0.5)
        while self.running:
            try:
                data, _ = self.udp.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            self.on_state(data)

    def listen_tcp(self):
        while self.running:
            try:
                self.on_state(recv_frame(self.tcp))
            except (ConnectionError, OSError):
                break

    # ---------- main loop ----------
    def run(self):
        self.join()
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("0.0.0.0", 0))
        target = self.listen_udp if self.args.mode == "udp" else self.listen_tcp
        threading.Thread(target=target, daemon=True).start()

        x, y = random.uniform(0, 100), random.uniform(0, 100)
        period = 1.0 / self.args.rate
        start = time.time()
        next_send = start
        next_status = start + 1
        seq = 0
        try:
            while time.time() - start < self.args.duration:
                x = min(100, max(0, x + random.uniform(-1, 1)))
                y = min(100, max(0, y + random.uniform(-1, 1)))
                pkt = pack_state(self.player_id, seq, time.time(), x, y)
                if self.args.mode == "udp":
                    self.udp.sendto(pkt, self.udp_addr)
                else:
                    send_frame(self.tcp, pkt)
                seq += 1
                self.sent += 1

                if time.time() >= next_status:
                    self.status()
                    next_status += 1
                next_send += period
                time.sleep(max(0, next_send - time.time()))
        except (BrokenPipeError, ConnectionResetError):
            print("Lost connection to server", flush=True)
        except KeyboardInterrupt:
            pass
        finally:
            time.sleep(1.0)   # let in-flight packets arrive before stopping
            self.running = False
            try:
                send_frame(self.tcp, bytes([MSG_LEAVE]))
            except OSError:
                pass
            self.tcp.close()
            self.udp.close()
            self.save()

    def status(self):
        with self.lock:
            w, self.lat_window = self.lat_window, []
            players = len(self.world)
        avg = sum(w) / len(w) if w else 0
        print(f"[P{self.player_id}] sent={self.sent} recv={self.received} stale={self.stale} "
              f"see {players} players | last 1s: {len(w)} pkts, avg latency {avg:.1f} ms",
              flush=True)

    def save(self):
        if not self.args.log:
            return
        os.makedirs(os.path.dirname(self.args.log) or ".", exist_ok=True)
        with open(self.args.log, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["recv_time", "src", "seq", "latency_ms", "out_of_order"])
            w.writerows(self.rows)
        with open(self.args.log.replace(".csv", "_summary.json"), "w") as f:
            json.dump({"player_id": self.player_id, "mode": self.args.mode,
                       "sent": self.sent, "received": self.received,
                       "stale": self.stale}, f)
        print(f"Saved {len(self.rows)} rows to {self.args.log}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--name", default="bot")
    ap.add_argument("--mode", choices=["udp", "tcp"], default="udp")
    ap.add_argument("--rate", type=float, default=20, help="updates per second")
    ap.add_argument("--duration", type=float, default=20, help="seconds to play")
    ap.add_argument("--log", default="", help="CSV file for received packets")
    Player(ap.parse_args()).run()


if __name__ == "__main__":
    main()
