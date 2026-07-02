#!/usr/bin/env python3
"""Merge k6 time-series CSV + summary JSON + docker-stats CSV into a Markdown
report. Pure stdlib (csv, json). See docs/decisions/0006 and 0007."""
import csv
import datetime as dt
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


def _fmt_pct(rate):
    return "-" if rate is None else f"{rate * 100:.2f}%"


def _fmt_time(epoch):
    return dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


def _threshold_status(ok):
    return "OK" if ok else "BREACHED"


def _metric_label(metric):
    labels = {
        "http_req_duration": "HTTP request duration",
        "http_req_failed": "HTTP request failure rate",
    }
    return labels.get(metric, metric)


def summarize(summary, buckets, breakpoint):
    last = buckets[-1] if buckets else None
    peak = max((b["vus"] for b in buckets), default=0)
    max_p95 = max((b["p95"] for b in buckets if b["p95"] is not None), default=None)
    max_err = max((b["err_rate"] for b in buckets if b["err_rate"] is not None), default=None)
    max_cpu = max((b["cpu"] for b in buckets if b["cpu"] is not None), default=None)
    max_mem = max((b["mem"] for b in buckets if b["mem"] is not None), default=None)
    return {
        "testid": summary.get("testid", "?"),
        "verdict": summary.get("verdict", "?"),
        "peak_vus": peak,
        "last_vus": last["vus"] if last else 0,
        "max_p95": max_p95,
        "max_err": max_err,
        "max_cpu": max_cpu,
        "max_mem": max_mem,
        "breakpoint": breakpoint,
    }


def render_console_kpis(summary, buckets, breakpoint):
    s = summarize(summary, buckets, breakpoint)
    lines = ["KPI summary:"]
    lines.append(f"- test id: {s['testid']}")
    lines.append(f"- verdict: {s['verdict']}")
    lines.append(f"- peak load: {s['peak_vus']} virtual users")
    if breakpoint:
        lines.append(
            f"- breakpoint: {breakpoint['vus']} virtual users at {_fmt_time(breakpoint['t'])} "
            f"(p95 {_fmt(breakpoint['p95'], ' ms')}, errors {_fmt_pct(breakpoint['err_rate'])})"
        )
    else:
        lines.append(f"- breakpoint: none observed up to {s['peak_vus']} virtual users")
    lines.append(f"- worst p95 latency: {_fmt(s['max_p95'], ' ms')}")
    lines.append(f"- worst error rate: {_fmt_pct(s['max_err'])}")
    lines.append(f"- peak CPU: {_fmt(s['max_cpu'], '%')}")
    lines.append(f"- peak memory: {_fmt(s['max_mem'], '%')}")
    return "\n".join(lines)


def render(summary, buckets, breakpoint):
    s = summarize(summary, buckets, breakpoint)
    lines = []
    lines.append(f"# loadscope report — {summary.get('testid', '?')}")
    lines.append("")
    lines.append("## Executive Summary")
    lines.append("")
    lines.append(f"- **Verdict:** {summary.get('verdict', '?')}")
    lines.append(f"- **Peak load tested:** {s['peak_vus']} virtual users")
    if breakpoint:
        lines.append(
            f"- **Breakpoint:** first quality threshold breach at **{breakpoint['vus']} virtual users** "
            f"around **{_fmt_time(breakpoint['t'])}**."
        )
        lines.append(
            f"- **At breakpoint:** p95 latency {_fmt(breakpoint['p95'], ' ms')}, "
            f"error rate {_fmt_pct(breakpoint['err_rate'])}, CPU {_fmt(breakpoint['cpu'], '%')}, "
            f"memory {_fmt(breakpoint['mem'], '%')}."
        )
    else:
        lines.append(f"- **Breakpoint:** none observed up to {s['peak_vus']} virtual users.")
    lines.append(f"- **Worst p95 latency observed:** {_fmt(s['max_p95'], ' ms')}")
    lines.append(f"- **Worst error rate observed:** {_fmt_pct(s['max_err'])}")
    lines.append(f"- **Peak CPU observed:** {_fmt(s['max_cpu'], '%')}")
    lines.append(f"- **Peak memory observed:** {_fmt(s['max_mem'], '%')}")
    lines.append("")
    lines.append("## Thresholds")
    lines.append("")
    lines.append("These are the quality limits used to decide whether the service still behaves acceptably.")
    for metric, sources in summary.get("thresholds", {}).items():
        for src, res in sources.items():
            lines.append(f"- **{_metric_label(metric)}** (`{metric}`): `{src}` — {_threshold_status(res.get('ok'))}")
    lines.append("")
    lines.append("Reading the threshold notation:")
    lines.append("- `p(95)<500` means the p95 latency must stay below 500 milliseconds.")
    lines.append("- `rate<0.01` means fewer than 1% of requests may fail.")
    lines.append("- `BREACHED` means the limit was crossed at least once during the run.")
    lines.append("")
    lines.append("## Timeline")
    lines.append("")
    lines.append("Each row is one time window from the load test, matched with the nearest Docker stats sample.")
    lines.append("")
    lines.append("| Time | Virtual users | p95 latency | Error rate | CPU | Memory | Memory used |")
    lines.append("| ---- | ------------- | ----------- | ---------- | --- | ------ | ----------- |")
    for b in buckets:
        lines.append(
            f"| {_fmt_time(b['t'])} | {b['vus']} | {_fmt(b['p95'], ' ms')} | "
            f"{_fmt_pct(b['err_rate'])} | {_fmt(b['cpu'], '%')} | {_fmt(b['mem'], '%')} | {b['mem_usage']} |"
        )
    lines.append("")
    if breakpoint:
        cpu = breakpoint["cpu"]
        mem = breakpoint["mem"]
        if cpu is None and mem is None:
            bound = "resource state unknown (no stats sample in this window)"
        else:
            bound = "CPU pressure higher than memory pressure" if (cpu or 0) >= (mem or 0) else "memory pressure higher than CPU pressure"
        lines.append(f"## Breakpoint")
        lines.append("")
        lines.append(
            f"The first threshold breach happened at **{breakpoint['vus']} virtual users** "
            f"around **{_fmt_time(breakpoint['t'])}**. At that point, the p95 latency was "
            f"**{_fmt(breakpoint['p95'], ' ms')}**, the request error rate was "
            f"**{_fmt_pct(breakpoint['err_rate'])}**, CPU usage was **{_fmt(cpu, '%')}**, "
            f"and memory usage was **{_fmt(mem, '%')}**. Resource signal: **{bound}**."
        )
    else:
        last = buckets[-1]["vus"] if buckets else 0
        lines.append(f"## No Breakpoint")
        lines.append("")
        lines.append(f"No quality threshold was breached. The service held up to **{last} virtual users**.")
    lines.append("")
    lines.append("## Glossary")
    lines.append("")
    lines.append("- **Virtual users:** simulated concurrent users generated by k6.")
    lines.append("- **k6:** load-generation tool used by loadscope to simulate traffic.")
    lines.append("- **HTTP:** protocol used by web requests; the report measures HTTP request latency and failures.")
    lines.append("- **p95 latency:** 95th percentile request duration. 95% of requests were faster than this value; lower is better.")
    lines.append("- **Error rate:** percentage of HTTP requests that failed; lower is better.")
    lines.append("- **CPU:** container CPU usage reported by Docker. It can exceed 100% on multi-core hosts.")
    lines.append("- **Memory:** percentage of the container memory limit currently used.")
    lines.append("- **Memory used:** raw Docker memory usage and limit.")
    lines.append("- **Breakpoint:** first time window where latency or error rate crossed a configured quality threshold.")
    lines.append("")
    return "\n".join(lines)


def load_inputs(k6csv, summary_path, statscsv, bucket_s):
    with open(summary_path) as f:
        summary = json.load(f)
    thresholds = parse_thresholds(summary)
    buckets = bucketize(read_k6(k6csv), read_stats(statscsv), bucket_s)
    bp = find_breakpoint(buckets, thresholds)
    return summary, buckets, bp


def build_report(k6csv, summary_path, statscsv, bucket_s):
    summary, buckets, bp = load_inputs(k6csv, summary_path, statscsv, bucket_s)
    return render(summary, buckets, bp)


def main(argv):
    if len(argv) >= 2 and argv[1] == "--kpis":
      if len(argv) < 5:
          print("usage: merge.py --kpis <k6.csv> <summary.json> <stats.csv> [bucket_s]", file=sys.stderr)
          return 2
      bucket_s = int(argv[5]) if len(argv) > 5 else 5
      summary, buckets, bp = load_inputs(argv[2], argv[3], argv[4], bucket_s)
      print(render_console_kpis(summary, buckets, bp))
      return 0

    if len(argv) < 4:
        print("usage: merge.py <k6.csv> <summary.json> <stats.csv> [bucket_s]", file=sys.stderr)
        return 2
    bucket_s = int(argv[4]) if len(argv) > 4 else 5
    print(build_report(argv[1], argv[2], argv[3], bucket_s))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
