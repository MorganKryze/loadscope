#!/usr/bin/env python3
"""Merge k6 time-series CSV + summary JSON + docker-stats CSV into a Markdown
report. Pure stdlib (csv, json). See docs/decisions/0006 and 0007."""
import csv
import json
import re
import sys

K6_METRICS = ("http_req_duration", "http_req_failed", "vus")


def percentile(values, p):
    """Index-based percentile: s[floor(p/100 * n)], clamped. Returns None for
    empty input. percentile([10,20,30,40], 50) == 30; percentile([100], 95) == 100."""
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, int((p / 100.0) * len(s)))
    return s[k]


def parse_thresholds(summary):
    """Map metric -> numeric bound extracted from its threshold source string.
    Assumes '<' thresholds (higher = worse), the norm for latency/errors."""
    out = {}
    for metric, sources in summary.get("thresholds", {}).items():
        for src in sources:
            m = re.search(r"[<>]=?\s*([0-9.]+)", src)
            if m:
                out[metric] = float(m.group(1))
                break
    return out


def read_k6(path):
    """Yield (metric_name, int(timestamp), float(value)) for the metrics we use."""
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            name = r.get("metric_name")
            if name in K6_METRICS:
                try:
                    rows.append((name, int(float(r["timestamp"])), float(r["metric_value"])))
                except (KeyError, ValueError):
                    continue
    return rows


def _num(s):
    return float(str(s).strip().rstrip("%"))


def read_stats(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                rows.append({
                    "epoch": int(r["epoch"]),
                    "cpu_perc": _num(r["cpu_perc"]),
                    "mem_perc": _num(r["mem_perc"]),
                    "mem_usage": r.get("mem_usage", "-"),
                })
            except (KeyError, ValueError):
                continue
    return rows


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def bucketize(k6_rows, stats_rows, bucket_s):
    """Group both streams into fixed time windows aligned to bucket_s.
    k6_rows: iterable of (metric, ts, value). stats_rows: list of dicts."""
    def key(ts):
        return (ts // bucket_s) * bucket_s

    windows = {}
    for metric, ts, val in k6_rows:
        w = windows.setdefault(key(ts), {"dur": [], "fail": [], "vus": []})
        if metric == "http_req_duration":
            w["dur"].append(val)
        elif metric == "http_req_failed":
            w["fail"].append(val)
        elif metric == "vus":
            w["vus"].append(val)

    stats_by = {}
    for s in stats_rows:
        stats_by.setdefault(key(s["epoch"]), {"cpu": [], "mem": [], "usage": []})
        stats_by[key(s["epoch"])]["cpu"].append(s["cpu_perc"])
        stats_by[key(s["epoch"])]["mem"].append(s["mem_perc"])
        stats_by[key(s["epoch"])]["usage"].append(s["mem_usage"])

    buckets = []
    for t in sorted(windows):
        w = windows[t]
        st = stats_by.get(t, {"cpu": [], "mem": [], "usage": []})
        vus = w["vus"]
        buckets.append({
            "t": t,
            "vus": int(round(_mean(vus))) if vus else 0,
            "p95": percentile(w["dur"], 95),
            "err_rate": _mean(w["fail"]) if w["fail"] else 0.0,
            "cpu": _mean(st["cpu"]),
            "mem": _mean(st["mem"]),
            "mem_usage": st["usage"][-1] if st["usage"] else "-",
        })
    return buckets


def find_breakpoint(buckets, thresholds):
    """First bucket that crosses a threshold (higher = worse)."""
    lat = thresholds.get("http_req_duration")
    err = thresholds.get("http_req_failed")
    for b in buckets:
        if lat is not None and b["p95"] is not None and b["p95"] > lat:
            return b
        if err is not None and b["err_rate"] is not None and b["err_rate"] > err:
            return b
    return None


def _fmt(x, suffix=""):
    return "-" if x is None else f"{x:.2f}{suffix}"


def render(summary, buckets, breakpoint):
    lines = []
    lines.append(f"# loadscope report — {summary.get('testid', '?')}")
    lines.append("")
    lines.append(f"**Verdict:** {summary.get('verdict', '?')}")
    lines.append("")
    lines.append("**Thresholds judged against:**")
    for metric, sources in summary.get("thresholds", {}).items():
        for src, res in sources.items():
            mark = "ok" if res.get("ok") else "FAIL"
            lines.append(f"- `{metric}` {src} — {mark}")
    lines.append("")
    lines.append("| time | VUs | p95 (ms) | err rate | CPU % | MEM % | MEM used |")
    lines.append("|------|-----|----------|----------|-------|-------|----------|")
    for b in buckets:
        lines.append(
            f"| {b['t']} | {b['vus']} | {_fmt(b['p95'])} | "
            f"{_fmt(b['err_rate'])} | {_fmt(b['cpu'])} | {_fmt(b['mem'])} | {b['mem_usage']} |"
        )
    lines.append("")
    if breakpoint:
        cpu = breakpoint["cpu"]
        mem = breakpoint["mem"]
        if cpu is None and mem is None:
            bound = "resource state unknown (no stats sample in this window)"
        else:
            bound = "CPU-bound" if (cpu or 0) >= (mem or 0) else "RAM-bound"
        lines.append(f"## Breakpoint: VUs={breakpoint['vus']} (t={breakpoint['t']})")
        lines.append("")
        lines.append(
            f"First threshold breach at **{breakpoint['vus']} VUs**: "
            f"p95={_fmt(breakpoint['p95'])}ms, err={_fmt(breakpoint['err_rate'])} — "
            f"CPU {_fmt(cpu, '%')}, MEM {_fmt(mem, '%')} → **{bound}**."
        )
    else:
        last = buckets[-1]["vus"] if buckets else 0
        lines.append(f"## No breakpoint — thresholds held up to {last} VUs.")
    lines.append("")
    return "\n".join(lines)


def build_report(k6csv, summary_path, statscsv, bucket_s):
    with open(summary_path) as f:
        summary = json.load(f)
    thresholds = parse_thresholds(summary)
    buckets = bucketize(read_k6(k6csv), read_stats(statscsv), bucket_s)
    bp = find_breakpoint(buckets, thresholds)
    return render(summary, buckets, bp)


def main(argv):
    if len(argv) < 4:
        print("usage: merge.py <k6.csv> <summary.json> <stats.csv> [bucket_s]", file=sys.stderr)
        return 2
    bucket_s = int(argv[4]) if len(argv) > 4 else 5
    print(build_report(argv[1], argv[2], argv[3], bucket_s))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
