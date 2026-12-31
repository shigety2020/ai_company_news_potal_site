"""費用レポートのテスト（通信なし）: python3 -m unittest scripts/daily/test_cost_report.py"""
import datetime as dt, io, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
sys.path.insert(0, os.path.dirname(__file__))
import cost_report as R

D = dt.date


def counters(posts=80, users=60, media=10, openai=None):
    c = R.Counters()
    c.x["posts"] = {str(i) for i in range(posts)}
    c.x["users"] = {f"u{i}" for i in range(users)}
    c.x["media"] = {f"m{i}" for i in range(media)}
    for model, (p, k) in (openai or {"gpt-6-luna": (100000, 20000)}).items():
        c.note_openai(model, {"model": model, "usage": {"prompt_tokens": p, "completion_tokens": k}})
    return c


class Format(unittest.TestCase):
    def test_fixed_input_exact_line(self):
        c = counters()
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, 30840, 1000000, D(2027, 3, 1))
        self.assertEqual(
            line,
            "[費用] 2026-12-30: X 読み取り 80件（ユーザー 60・メディア 10） 推定 $1.0500"
            " | OpenAI gpt-6-luna prompt 100000/completion 20000 推定 $0.0200 合計推定 $0.0200"
            " | X 今月 30,840 / 上限 1,000,000（3.1%） | 上限到達予測 2027-03-01",
        )

    def test_missing_usage_and_cap_are_unknown(self):
        c = counters()
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("X 今月 不明 / 上限 不明", line)
        self.assertIn("上限到達予測 不明", line)
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, 100, None, None)
        self.assertIn("X 今月 100 / 上限 不明", line)
        self.assertEqual(R.parse_usage({}), (None, None, None))
        self.assertEqual(R.parse_usage({"data": {"project_usage": "x"}}), (None, None, None))
        self.assertEqual(R.parse_usage({"data": {"project_usage": "10", "project_cap": "100", "cap_reset_day": 5}}), (10, 100, 5))

    def test_unknown_model_price_is_unknown(self):
        c = counters(openai={"some-new-model": (1000, 100)})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("some-new-model prompt 1000/completion 100 推定 不明 合計推定 不明", line)

    def test_missing_openai_usage_is_unknown(self):
        c = counters(openai={})
        c.note_openai("gpt-6-luna", {"model": "gpt-6-luna"})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("推定 不明", line)

    def test_two_models_and_no_x(self):
        c = counters(openai={"gpt-6-luna": (10000, 1000), "gpt-6.1-terra": (10000, 1000)})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None, x_used=False)
        self.assertIn("X 読み取り なし", line)
        self.assertIn("gpt-6.1-terra prompt 10000/completion 1000 推定 $0.0150", line)
        self.assertIn("gpt-6-luna prompt 10000/completion 1000 推定 $0.0015", line)
        self.assertIn("合計推定 $0.0165", line)

    def test_dated_response_model_uses_requested_model_price(self):
        for requested, dated, expected in [
            ("gpt-6-luna", "gpt-6-luna-2024-07-18", "$0.0015"),
            ("gpt-6.1-terra", "gpt-6.1-terra-2026-12-01", "$0.0150"),
        ]:
            with self.subTest(requested=requested):
                c = R.Counters()
                c.note_openai(requested, {"model": dated, "usage": {"prompt_tokens": 10000, "completion_tokens": 1000}})
                line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
                self.assertIn(f"{dated} prompt 10000/completion 1000 推定 {expected} 合計推定 {expected}", line)

    def test_unknown_requested_model_stays_unknown(self):
        c = R.Counters()
        c.note_openai("some-new-model", {"model": "gpt-6-luna", "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("推定 不明 合計推定 不明", line)

    def test_counts_deduplicate(self):
        c = R.Counters()
        d = {"data": [{"id": "1"}, {"id": "2"}], "includes": {"users": [{"id": "a"}], "media": [{"media_key": "m"}]}}
        c.note_x(d); c.note_x(d)
        self.assertEqual(c.x_counts(), {"posts": 2, "users": 1, "media": 1})


class Predict(unittest.TestCase):
    def test_cycle_start(self):
        self.assertEqual(R.cycle_start(D(2026, 12, 30), 10), D(2026, 12, 10))
        self.assertEqual(R.cycle_start(D(2026, 12, 5), 10), D(2026, 11, 10))
        self.assertEqual(R.cycle_start(D(2027, 1, 5), 10), D(2026, 12, 10))
        self.assertIsNone(R.cycle_start(D(2026, 12, 30), None))

    def test_cycle_start_clamps_to_last_day_of_short_month(self):
        for reset in (29, 30, 31):
            with self.subTest(reset=reset):
                self.assertEqual(R.cycle_start(D(2027, 2, 27), reset), D(2027, 1, reset))
                self.assertEqual(R.cycle_start(D(2027, 2, 28), reset), D(2027, 2, 28))
                self.assertEqual(R.cycle_start(D(2027, 3, 1), reset), D(2027, 2, 28))
                self.assertEqual(R.cycle_start(D(2028, 2, 28), reset), D(2028, 1, reset))
                self.assertEqual(R.cycle_start(D(2028, 2, 29), reset), D(2028, 2, 29))
                self.assertEqual(R.cycle_start(D(2028, 3, 1), reset), D(2028, 2, 29))
        self.assertEqual(R.cycle_start(D(2027, 4, 29), 31), D(2027, 3, 31))
        self.assertEqual(R.cycle_start(D(2027, 4, 30), 31), D(2027, 4, 30))
        self.assertEqual(R.cycle_start(D(2027, 1, 1), 31), D(2026, 12, 31))
        self.assertEqual(R.predict_cap_date(D(2027, 2, 28), 100, 300, 31), D(2027, 3, 2))

    def test_prediction(self):
        # 12/10 から 12/19 までの 10 日で 1000 -> 1 日 100。残り 900 で 9 日後
        self.assertEqual(R.predict_cap_date(D(2026, 12, 19), 1000, 1900, 10), D(2026, 12, 28))
        self.assertIsNone(R.predict_cap_date(D(2026, 12, 19), 1000, 1900, None))
        self.assertIsNone(R.predict_cap_date(D(2026, 12, 19), None, 1900, 10))
        self.assertEqual(R.predict_cap_date(D(2026, 12, 19), 1900, 1900, 10), D(2026, 12, 19))

    def days_case(self, left):
        today = D(2026, 12, 10)  # 期間の初日、使用量 100
        cap = 100 * (left + 1)
        predicted = R.predict_cap_date(today, 100, cap, 10)
        self.assertEqual((predicted - today).days, left)
        return R.warning_reasons(today, 100, cap, predicted)

    def test_days_boundary(self):
        self.assertEqual(self.days_case(8), [])
        self.assertTrue(self.days_case(7))

    def test_ratio_boundary(self):
        today = D(2026, 12, 1)
        self.assertEqual(R.warning_reasons(today, 7900, 10000, None), [])
        self.assertTrue(R.warning_reasons(today, 8000, 10000, None))
        self.assertEqual(R.warning_reasons(today, None, 10000, None), [])


class Report(unittest.TestCase):
    def run_report(self, fetch, env=None, token="tok"):
        err, out = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            line = R.report("2026-12-30", token, today=D(2026, 12, 30), counters=counters(), env=env or {}, fetch=fetch)
        return line, err.getvalue(), out.getvalue()

    def test_warning_does_not_stop(self):
        line, err, out = self.run_report(lambda t: (9000, 10000, 10))
        self.assertIn("::warning", err)
        self.assertIn(line, err)
        self.assertEqual(out, "")

    def test_no_warning_when_fine(self):
        _, err, _ = self.run_report(lambda t: (1000, 100000, 10))
        self.assertNotIn("::warning", err)

    def test_fetch_failure_is_unknown(self):
        def boom(t):
            raise RuntimeError("x")
        line, err, _ = self.run_report(boom)
        self.assertIn("X 今月 不明 / 上限 不明", line)
        self.assertNotIn("::warning", err)

    def test_summary_append_when_set(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "summary.md")
            with open(p, "w") as f:
                f.write("before\n")
            line, _, _ = self.run_report(lambda t: (9000, 10000, 10), env={"GITHUB_STEP_SUMMARY": p})
            with open(p, encoding="utf8") as f:
                s = f.read()
            self.assertTrue(s.startswith("before\n"))
            self.assertIn(line, s)
            self.assertIn("⚠️", s)

    def test_summary_noop_when_not_set(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_report(lambda t: (1, 100, 10), env={})
            self.assertEqual(os.listdir(d), [])

    def test_no_secrets_in_output(self):
        secrets = {"X_BEARER_TOKEN": "AAAA-fake-bearer-SECRET-123", "OPENAI_API_KEY": "sk-fakeSECRET456"}
        old = {k: os.environ.get(k) for k in secrets}
        os.environ.update(secrets)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "s.md")
                seen = []
                def fetch(t):
                    seen.append(t)
                    return (9000, 10000, 10)
                line, err, out = self.run_report(fetch, env={"GITHUB_STEP_SUMMARY": p}, token=secrets["X_BEARER_TOKEN"])
                with open(p, encoding="utf8") as f:
                    text = err + out + f.read()
                for v in secrets.values():
                    self.assertNotIn(v, text)
                self.assertNotIn("SECRET", text)
                self.assertEqual(seen, [secrets["X_BEARER_TOKEN"]])
        finally:
            for k, v in old.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
