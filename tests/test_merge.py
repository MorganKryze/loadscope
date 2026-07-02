# tests/test_merge.py — run: python3 -m unittest tests.test_merge  (from repo root)
import json, os, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import merge  # noqa: E402


def write_fixtures(d):
    k6csv = os.path.join(d, "k6.csv")
    with open(k6csv, "w") as f:
        f.write("metric_name,timestamp,metric_value,extra_tags\n")
        f.write("vus,100,10.0,testid=ls-x\n")
        f.write("http_req_duration,100,200.0,testid=ls-x\n")
        f.write("http_req_failed,100,0.0,testid=ls-x\n")
        f.write("vus,110,50.0,testid=ls-x\n")
        f.write("http_req_duration,110,900.0,testid=ls-x\n")
        f.write("http_req_failed,110,1.0,testid=ls-x\n")
    statscsv = os.path.join(d, "stats.csv")
    with open(statscsv, "w") as f:
        f.write("epoch,testid,cpu_perc,mem_usage,mem_perc\n")
        f.write("100,ls-x,20.00%,0.5GiB / 2GiB,30.00%\n")
        f.write("110,ls-x,95.00%,0.6GiB / 2GiB,35.00%\n")
    summ = os.path.join(d, "s.json")
    with open(summ, "w") as f:
        json.dump({"testid": "ls-x", "verdict": "fail",
                   "thresholds": {"http_req_duration": {"p(95)<500": {"ok": False}},
                                  "http_req_failed": {"rate<0.01": {"ok": False}}}}, f)
    return k6csv, summ, statscsv


class TestMerge(unittest.TestCase):
    def test_percentile(self):
        self.assertEqual(merge.percentile([10, 20, 30, 40], 50), 30)
        self.assertEqual(merge.percentile([100], 95), 100)
        self.assertEqual(merge.percentile([], 95), None)

    def test_parse_thresholds(self):
        summary = {
            "thresholds": {
                "http_req_duration": {"p(95)<500": {"ok": True}},
                "http_req_failed": {"rate<0.01": {"ok": False}},
            }
        }
        th = merge.parse_thresholds(summary)
        self.assertAlmostEqual(th["http_req_duration"], 500.0)
        self.assertAlmostEqual(th["http_req_failed"], 0.01)

    def test_bucketize_and_breakpoint(self):
        # k6 rows: (metric_name, timestamp, value)
        k6 = [
            ("vus", 100, 10), ("http_req_duration", 100, 200), ("http_req_failed", 100, 0),
            ("vus", 100, 10), ("http_req_duration", 100, 300), ("http_req_failed", 100, 0),
            ("vus", 110, 50), ("http_req_duration", 110, 700), ("http_req_failed", 110, 1),
            ("vus", 110, 50), ("http_req_duration", 110, 800), ("http_req_failed", 110, 1),
        ]
        # stats rows: dicts with epoch, cpu_perc, mem_perc, mem_usage
        stats = [
            {"epoch": 100, "cpu_perc": 20.0, "mem_perc": 30.0, "mem_usage": "0.5GiB / 2GiB"},
            {"epoch": 110, "cpu_perc": 95.0, "mem_perc": 35.0, "mem_usage": "0.6GiB / 2GiB"},
        ]
        buckets = merge.bucketize(k6, stats, bucket_s=10)
        self.assertEqual(len(buckets), 2)
        b0, b1 = buckets
        self.assertEqual(b0["vus"], 10)
        self.assertEqual(b0["p95"], merge.percentile([200, 300], 95))
        self.assertEqual(b1["vus"], 50)
        self.assertAlmostEqual(b1["err_rate"], 1.0)
        self.assertAlmostEqual(b1["cpu"], 95.0)

        th = {"http_req_duration": 500.0, "http_req_failed": 0.01}
        bp = merge.find_breakpoint(buckets, th)
        self.assertIsNotNone(bp)
        self.assertEqual(bp["vus"], 50)

    def test_no_breakpoint(self):
        buckets = [{"t": 100, "vus": 10, "p95": 100, "err_rate": 0.0, "cpu": 10, "mem": 10, "mem_usage": "-"}]
        th = {"http_req_duration": 500.0, "http_req_failed": 0.01}
        self.assertIsNone(merge.find_breakpoint(buckets, th))

    def test_breakpoint_without_stats(self):
        buckets = [{"t": 110, "vus": 50, "p95": 900, "err_rate": 1.0,
                    "cpu": None, "mem": None, "mem_usage": "-"}]
        th = {"http_req_duration": 500.0, "http_req_failed": 0.01}
        bp = merge.find_breakpoint(buckets, th)
        md = merge.render({"testid": "x", "verdict": "fail", "thresholds": {}}, buckets, bp)
        self.assertIn("unknown", md)
        self.assertNotIn("CPU-bound", md)
        self.assertNotIn("RAM-bound", md)

    def test_end_to_end_render(self):
        k6csv, summ, statscsv = write_fixtures(tempfile.mkdtemp())
        md = merge.build_report(k6csv, summ, statscsv, bucket_s=10)
        self.assertIn("ls-x", md)
        self.assertIn("Breakpoint", md)
        self.assertIn("50", md)  # breakpoint VU count appears

    def test_cli_out_and_kpis(self):
        d = tempfile.mkdtemp()
        k6csv, summ, statscsv = write_fixtures(d)
        out_md = os.path.join(d, "report.md")
        script = os.path.join(os.path.dirname(__file__), "..", "lib", "merge.py")
        proc = subprocess.run(
            [sys.executable, script, k6csv, summ, statscsv, "10", "--out", out_md, "--kpis"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("KPI summary:", proc.stdout)
        self.assertNotIn("# loadscope report", proc.stdout)
        with open(out_md) as f:
            self.assertIn("# loadscope report — ls-x", f.read())

    def test_summarize(self):
        buckets = [
            {"t": 100, "vus": 10, "p95": 200.0, "err_rate": 0.0, "cpu": 20.0, "mem": 30.0, "mem_usage": "-"},
            {"t": 110, "vus": 50, "p95": 900.0, "err_rate": 0.02, "cpu": 95.0, "mem": 35.0, "mem_usage": "-"},
        ]
        s = merge.summarize({"testid": "ls-x", "verdict": "fail"}, buckets)
        self.assertEqual(s["peak_vus"], 50)
        self.assertEqual(s["max_p95"], 900.0)
        self.assertAlmostEqual(s["max_err"], 0.02)
        self.assertEqual(s["max_cpu"], 95.0)
        self.assertEqual(s["max_mem"], 35.0)
        self.assertNotIn("last_vus", s)
        self.assertNotIn("breakpoint", s)

    def test_console_kpis(self):
        buckets = [
            {"t": 100, "vus": 10, "p95": 200.0, "err_rate": 0.0, "cpu": 20.0, "mem": 30.0, "mem_usage": "-"},
            {"t": 110, "vus": 50, "p95": 900.0, "err_rate": 0.02, "cpu": 95.0, "mem": 35.0, "mem_usage": "-"},
        ]
        out = merge.render_console_kpis({"testid": "ls-x", "verdict": "fail"}, buckets, buckets[1])
        self.assertIn("ls-x", out)
        self.assertIn("breakpoint: 50 virtual users", out)
        self.assertIn("2.00%", out)  # worst error rate

    def test_console_kpis_no_breakpoint(self):
        buckets = [{"t": 100, "vus": 10, "p95": 100.0, "err_rate": 0.0, "cpu": 5.0, "mem": 5.0, "mem_usage": "-"}]
        out = merge.render_console_kpis({"testid": "ls-y", "verdict": "pass"}, buckets, None)
        self.assertIn("none observed up to 10 virtual users", out)

    def test_render_content_rules(self):
        buckets = [{"t": 110, "vus": 50, "p95": 900.0, "err_rate": 1.0,
                    "cpu": 95.0, "mem": 35.0, "mem_usage": "-"}]
        summary = {"testid": "ls-x", "verdict": "fail",
                   "thresholds": {"http_req_duration": {"p(95)<300": {"ok": False}}}}
        md = merge.render(summary, buckets, buckets[0])
        # no hardcoded threshold examples that go stale when P95_MS/ERR_RATE change
        self.assertNotIn("Reading the threshold notation", md)
        self.assertNotIn("p(95)<500` means", md)
        # glossary doesn't explain HTTP or k6
        self.assertNotIn("- **HTTP:**", md)
        self.assertNotIn("- **k6:**", md)
        # multi-core CPU caveat sits on the resource-signal line
        self.assertIn("sums across cores", md)
        # actual threshold still listed with its label
        self.assertIn("**HTTP request duration** (`http_req_duration`): `p(95)<300`", md)

    def test_fmt_time_has_timezone(self):
        out = merge._fmt_time(1751382385)
        self.assertRegex(out, r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \S+")

    def test_cli_out_only_writes_report_silently(self):
        d = tempfile.mkdtemp()
        k6csv, summ, statscsv = write_fixtures(d)
        out_md = os.path.join(d, "report.md")
        script = os.path.join(os.path.dirname(__file__), "..", "lib", "merge.py")
        proc = subprocess.run(
            [sys.executable, script, k6csv, summ, statscsv, "10", "--out", out_md],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        with open(out_md) as f:
            self.assertIn("# loadscope report — ls-x", f.read())

    def test_cli_kpis_only_prints_no_report(self):
        d = tempfile.mkdtemp()
        k6csv, summ, statscsv = write_fixtures(d)
        script = os.path.join(os.path.dirname(__file__), "..", "lib", "merge.py")
        proc = subprocess.run(
            [sys.executable, script, k6csv, summ, statscsv, "10", "--kpis"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("KPI summary:", proc.stdout)
        self.assertNotIn("# loadscope report", proc.stdout)


if __name__ == "__main__":
    unittest.main()
