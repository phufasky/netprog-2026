"""
bench.py - Runs every experiment automatically inside Mininet.

For each network scenario it builds the topology from topo.py, starts the game
server and 3 bot players, lets them play, then saves the players' packet logs to
    results/<scenario>_<mode>/p<i>.csv

Scenarios (bottleneck link, 10 Mbit/s, 10 ms delay, queue 100):
    loss0     : 0 % loss            (baseline)
    loss1     : 1 % loss
    loss5     : 5 % loss
    loss10    : 10 % loss
    jitter10  : 0 % loss, 10 ms delay +- 10 ms jitter
    jitter40  : 0 % loss, 50 ms delay +- 40 ms jitter (heavy, causes reordering)
Each scenario runs twice: --mode tcp (TCP only) and --mode udp (hybrid TCP+UDP).

Usage:  sudo python3 bench.py [--duration 20] [--only loss5]
Then:   python3 analyze.py
"""

import argparse
import os
import shutil
import subprocess
import time

from mininet.log import setLogLevel

from topo import SERVER_IP, build_net

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")

SCENARIOS = [
    # name,      loss %, delay,  jitter
    ("loss0",    0,      "10ms", None),
    ("loss1",    1,      "10ms", None),
    ("loss5",    5,      "10ms", None),
    ("loss10",   10,     "10ms", None),
    ("jitter10", 0,      "10ms", "10ms"),
    # heavy jitter: +-40 ms per crossing is larger than the 50 ms gap between one
    # player's updates, so packets from the same player can overtake each other
    ("jitter40", 0,      "50ms", "40ms"),
]
MODES = ["tcp", "udp"]
PLAYERS = 3


def run_one(name, loss, delay, jitter, mode, duration):
    out_dir = os.path.join(RESULTS, f"{name}_{mode}")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    print(f"\n=== {name} | mode={mode} | loss={loss}% delay={delay} jitter={jitter} ===",
          flush=True)

    net = build_net(loss=loss, delay=delay, jitter=jitter, bw=10, queue=100, players=PLAYERS)
    net.start()
    try:
        server = net["server"]
        srv_log = open(os.path.join(out_dir, "server.log"), "w")
        srv = server.popen(["python3", "-u", "server.py"], cwd=HERE,
                           stdout=srv_log, stderr=subprocess.STDOUT)
        time.sleep(1.5)

        procs = []
        for i in range(1, PLAYERS + 1):
            p = net[f"p{i}"]
            log = open(os.path.join(out_dir, f"p{i}.out"), "w")
            procs.append(p.popen(["python3", "-u", "client.py", "--server", SERVER_IP,
                                  "--name", f"p{i}", "--mode", mode,
                                  "--duration", str(duration),
                                  "--log", os.path.join(out_dir, f"p{i}.csv")],
                                 cwd=HERE, stdout=log, stderr=subprocess.STDOUT))
        for pr in procs:
            try:
                pr.wait(timeout=duration + 60)
            except subprocess.TimeoutExpired:
                pr.kill()
        srv.terminate()
        srv.wait(timeout=5)
        srv_log.close()
    finally:
        net.stop()

    # print one player's final status line as a quick check
    with open(os.path.join(out_dir, "p1.out")) as f:
        lines = [l for l in f if l.startswith("[P")]
    print(lines[-1].strip() if lines else "p1 produced no status lines - check p1.out")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=20, help="seconds per run")
    ap.add_argument("--only", default=None, help="run a single scenario, e.g. loss5")
    a = ap.parse_args()

    setLogLevel("warning")
    subprocess.run(["mn", "-c"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.makedirs(RESULTS, exist_ok=True)

    for name, loss, delay, jitter in SCENARIOS:
        if a.only and name != a.only:
            continue
        for mode in MODES:
            run_one(name, loss, delay, jitter, mode, a.duration)

    # results were written as root; hand them back to the normal user
    user = os.environ.get("SUDO_USER")
    if user:
        subprocess.run(["chown", "-R", f"{user}:{user}", RESULTS])
    print(f"\nDone. Results in {RESULTS}. Now run:  python3 analyze.py")


if __name__ == "__main__":
    main()
