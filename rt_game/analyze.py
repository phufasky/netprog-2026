"""
analyze.py - Turns the packet logs in results/ into a summary table and graphs.

Metrics (per scenario and mode, over all receiver/sender pairs):
  * mean / p95 one-way latency (ms)       sender -> server -> other player
  * jitter (ms)                           mean |latency_i - latency_(i-1)| per stream
  * late updates (%)                      updates that arrived > 100 ms after sending
                                          (too old to be useful in a fast game)
  * delivery ratio (%)                    updates received / updates sent
  * out-of-order rate (%)                 updates older than one already received

Usage:  python3 analyze.py         (run in your netprog-env, needs matplotlib)
Output: results/summary.csv and results/plots/*.png
"""

import csv
import glob
import json
import os
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
PLOTS = os.path.join(RESULTS, "plots")
LATE_MS = 100
LOSS_SCENARIOS = [("loss0", 0), ("loss1", 1), ("loss5", 5), ("loss10", 10)]
COLORS = {"tcp": "#d1495b", "udp": "#2e86ab"}
LABELS = {"tcp": "TCP only", "udp": "Hybrid (UDP state)"}


def pct(values, p):
    if not values:
        return 0.0
    s = sorted(values)
    k = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return s[k]


def load_run(run_dir):
    """Return metrics dict for one results/<scenario>_<mode> folder, or None."""
    summaries = {}
    for path in glob.glob(os.path.join(run_dir, "p*_summary.json")):
        with open(path) as f:
            s = json.load(f)
        summaries[s["player_id"]] = s
    if not summaries:
        return None

    latencies, jitters = [], []
    received = expected = ooo = 0
    series = {}  # (receiver, src) -> [(recv_time, latency)]
    for path in glob.glob(os.path.join(run_dir, "p*.csv")):
        receiver = os.path.basename(path)
        streams = {}
        with open(path) as f:
            for row in csv.DictReader(f):
                src = int(row["src"])
                streams.setdefault(src, []).append(
                    (float(row["recv_time"]), int(row["seq"]),
                     float(row["latency_ms"]), int(row["out_of_order"])))
        for src, pkts in streams.items():
            lat = [p[2] for p in pkts]
            latencies += lat
            jitters += [abs(a - b) for a, b in zip(lat[1:], lat[:-1])]
            ooo += sum(p[3] for p in pkts)
            received += len({p[1] for p in pkts})          # unique seqs
            first_seq = min(p[1] for p in pkts)
            sent = summaries.get(src, {}).get("sent", max(p[1] for p in pkts) + 1)
            expected += max(1, sent - first_seq)
            series[(receiver, src)] = [(p[0], p[2]) for p in pkts]

    return {
        "packets": len(latencies),
        "lat_mean": statistics.mean(latencies) if latencies else 0,
        "lat_p95": pct(latencies, 95),
        "lat_max": max(latencies) if latencies else 0,
        "jitter": statistics.mean(jitters) if jitters else 0,
        "late_pct": 100 * sum(l > LATE_MS for l in latencies) / max(1, len(latencies)),
        "delivery_pct": 100 * min(1.0, received / max(1, expected)),
        "ooo_pct": 100 * ooo / max(1, len(latencies)),
        "latencies": latencies,
        "series": series,
    }


def main():
    os.makedirs(PLOTS, exist_ok=True)
    runs = {}
    for d in sorted(glob.glob(os.path.join(RESULTS, "*_*"))):
        if not os.path.isdir(d) or d.endswith("plots"):
            continue
        name, mode = os.path.basename(d).rsplit("_", 1)
        m = load_run(d)
        if m:
            runs[(name, mode)] = m
    if not runs:
        raise SystemExit("No results found - run  sudo python3 bench.py  first.")

    # ---------- summary table ----------
    cols = ["packets", "lat_mean", "lat_p95", "lat_max", "jitter",
            "late_pct", "delivery_pct", "ooo_pct"]
    with open(os.path.join(RESULTS, "summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "mode"] + cols)
        for (name, mode), m in sorted(runs.items()):
            w.writerow([name, mode] + [f"{m[c]:.2f}" if isinstance(m[c], float) else m[c]
                                       for c in cols])
    print(f"{'scenario':10} {'mode':4} {'mean':>7} {'p95':>7} {'max':>8} {'jitter':>7} "
          f"{'late%':>6} {'deliv%':>7} {'ooo%':>6}")
    for (name, mode), m in sorted(runs.items()):
        print(f"{name:10} {mode:4} {m['lat_mean']:7.1f} {m['lat_p95']:7.1f} {m['lat_max']:8.1f} "
              f"{m['jitter']:7.2f} {m['late_pct']:6.1f} {m['delivery_pct']:7.1f} {m['ooo_pct']:6.2f}")

    # ---------- graphs vs packet loss ----------
    def vs_loss(metric, ylabel, title, fname, extra=None):
        fig, ax = plt.subplots(figsize=(6, 4))
        for mode in ("tcp", "udp"):
            pts = [(loss, runs[(n, mode)][metric]) for n, loss in LOSS_SCENARIOS
                   if (n, mode) in runs]
            if pts:
                ax.plot(*zip(*pts), marker="o", color=COLORS[mode], label=LABELS[mode])
        if extra:
            extra(ax)
        ax.set_xlabel("Packet loss on bottleneck link (%)")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.set_xticks([l for _, l in LOSS_SCENARIOS])
        ax.grid(alpha=0.3)
        ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(PLOTS, fname), dpi=150)
        plt.close(fig)

    vs_loss("lat_mean", "Mean one-way latency (ms)", "Mean latency vs packet loss",
            "1_latency_mean_vs_loss.png")
    vs_loss("lat_p95", "95th percentile latency (ms)", "Tail (p95) latency vs packet loss",
            "2_latency_p95_vs_loss.png")
    vs_loss("late_pct", f"Updates later than {LATE_MS} ms (%)",
            "Late (useless) game updates vs packet loss", "3_late_updates_vs_loss.png")
    vs_loss("delivery_pct", "Updates delivered (%)", "Delivery ratio vs packet loss",
            "4_delivery_vs_loss.png")

    # ---------- latency CDF at 5 % loss ----------
    fig, ax = plt.subplots(figsize=(6, 4))
    for mode in ("tcp", "udp"):
        m = runs.get(("loss5", mode))
        if m and m["latencies"]:
            s = sorted(m["latencies"])
            ax.plot(s, [i / len(s) for i in range(1, len(s) + 1)],
                    color=COLORS[mode], label=LABELS[mode])
    ax.axvline(LATE_MS, ls="--", color="gray", lw=1)
    ax.set_xscale("log")
    ticks = [20, 30, 50, 100, 200, 500]
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(t) for t in ticks])
    ax.minorticks_off()
    ax.set_xlabel("One-way latency (ms, log scale)")
    ax.set_ylabel("Fraction of updates")
    ax.set_title("Latency distribution at 5% loss")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS, "5_latency_cdf_loss5.png"), dpi=150)
    plt.close(fig)

    # ---------- latency over time, one stream, 10 % loss ----------
    fig, ax = plt.subplots(figsize=(7, 3.5))
    for mode in ("tcp", "udp"):
        m = runs.get(("loss10", mode))
        if m and m["series"]:
            key = sorted(m["series"])[0]
            pts = m["series"][key]
            t0 = pts[0][0]
            ax.plot([t - t0 for t, _ in pts], [l for _, l in pts], lw=0.8,
                    color=COLORS[mode], label=LABELS[mode])
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Latency (ms)")
    ax.set_title("Latency of one player's updates over time (10% loss)")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS, "6_latency_timeline_loss10.png"), dpi=150)
    plt.close(fig)

    # ---------- jitter scenarios ----------
    jit = [(n, lbl) for n, lbl in [("jitter10", "10ms +-10ms"), ("jitter40", "50ms +-40ms")]
           if (n, "tcp") in runs or (n, "udp") in runs]
    if jit:
        fig, axes = plt.subplots(1, 3, figsize=(10, 3.8))
        width = 0.38
        for ax, (metric, label) in zip(axes, [("jitter", "Jitter (ms)"),
                                              ("lat_p95", "p95 latency (ms)"),
                                              ("ooo_pct", "Out-of-order (%)")]):
            for k, mode in enumerate(("tcp", "udp")):
                xs = [i + (k - 0.5) * width for i in range(len(jit))]
                vals = [runs[(n, mode)][metric] if (n, mode) in runs else 0 for n, _ in jit]
                bars = ax.bar(xs, vals, width, color=COLORS[mode], label=LABELS[mode])
                ax.bar_label(bars, fmt="%.1f", fontsize=7)
            ax.set_xticks(range(len(jit)))
            ax.set_xticklabels([lbl for _, lbl in jit], fontsize=8)
            ax.set_title(label)
        axes[0].legend(fontsize=7)
        fig.suptitle("Jitter scenarios (0% loss): link delay +- jitter")
        fig.tight_layout()
        fig.savefig(os.path.join(PLOTS, "7_jitter_scenarios.png"), dpi=150)
        plt.close(fig)

    print(f"\nSaved results/summary.csv and graphs in {PLOTS}")


if __name__ == "__main__":
    main()
