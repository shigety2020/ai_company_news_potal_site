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
            " | OpenAI gpt-6-luna prompt 100000/completion 20000 推定 $0.0200 OpenAI合計 $0.0200"
            " | 総合計推定 $1.0700"
            " | X 今月 30,840 / 投稿上限 1,000,000（3.1%） | 投稿上限到達予測 2027-03-01"
            " | X 残りクレジット 不明 | X 金額上限 不明 | クレジット切れ予測 不明",
        )

    def test_missing_usage_and_cap_are_unknown(self):
        c = counters()
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("X 今月 不明 / 投稿上限 不明", line)
        self.assertIn("上限到達予測 不明", line)
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, 100, None, None)
        self.assertIn("X 今月 100 / 投稿上限 不明", line)
        self.assertEqual(R.parse_usage({}), (None, None, None))
        self.assertEqual(R.parse_usage({"data": {"project_usage": "x"}}), (None, None, None))
        self.assertEqual(R.parse_usage({"data": {"project_usage": "10", "project_cap": "100", "cap_reset_day": 5}}), (10, 100, 5))

    def test_unknown_model_price_is_unknown(self):
        c = counters(openai={"some-new-model": (1000, 100)})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("some-new-model prompt 1000/completion 100 推定 不明 OpenAI合計 不明", line)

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
        self.assertIn("OpenAI合計 $0.0165", line)

    def test_dated_response_model_uses_requested_model_price(self):
        for requested, dated, expected in [
            ("gpt-6-luna", "gpt-6-luna-2024-07-18", "$0.0015"),
            ("gpt-6.1-terra", "gpt-6.1-terra-2026-12-01", "$0.0150"),
        ]:
            with self.subTest(requested=requested):
                c = R.Counters()
                c.note_openai(requested, {"model": dated, "usage": {"prompt_tokens": 10000, "completion_tokens": 1000}})
                line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
                self.assertIn(f"{dated} prompt 10000/completion 1000 推定 {expected} OpenAI合計 {expected}", line)

    def test_unknown_requested_model_stays_unknown(self):
        c = R.Counters()
        c.note_openai("some-new-model", {"model": "gpt-6-luna", "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("推定 不明 OpenAI合計 不明", line)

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
    def run_report(self, fetch, env=None, token="tok", fetch_credits=None):
        err, out = io.StringIO(), io.StringIO()
        # 既定：残り $100（今日の X 推定 $1.05 で約 96 日分）。金額上限は X が返さないので None
        fc = fetch_credits or (lambda t: (100.0, None, None))
        with redirect_stderr(err), redirect_stdout(out):
            line = R.report("2026-12-30", token, today=D(2026, 12, 30), counters=counters(), env=env or {},
                            fetch=fetch, fetch_credits=fc)
        return line, err.getvalue(), out.getvalue()

    def test_warning_does_not_stop(self):
        line, err, out = self.run_report(lambda t: (9000, 10000, 10))
        self.assertIn("::warning", err)
        self.assertIn(line, err)
        self.assertEqual(out, "")

    def test_no_warning_when_fine(self):
        _, err, _ = self.run_report(lambda t: (1000, 100000, 10))
        # 金額上限は X が返さないので、お金の警告（金額上限を読めなかった）は毎回出る
        self.assertNotIn("::warning title=X の投稿上限", err)
        self.assertIn("金額上限（spend cap）を読めませんでした", err)

    def test_fetch_failure_is_unknown(self):
        def boom(t):
            raise RuntimeError("x")
        line, err, _ = self.run_report(boom)
        self.assertIn("X 今月 不明 / 投稿上限 不明", line)
        self.assertNotIn("::warning title=X の投稿上限", err)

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


class Credits(unittest.TestCase):
    TODAY = D(2026, 12, 30)
    BURN = 1.05  # counters() の X 推定：80*0.005 + 60*0.010 + 10*0.005

    def run_report(self, credits, env=None, token="tok", usage=(1000, 100000, 10)):
        err, out = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            line = R.report("2026-12-30", token, today=self.TODAY, counters=counters(), env=env or {},
                            fetch=lambda t: usage, fetch_credits=credits)
        return line, err.getvalue(), out.getvalue()

    def test_parse_credits(self):
        self.assertEqual(R.parse_credits({"data": {"total_balance": 7.05, "prepaid_balance": 7.05,
                                                   "free_balance": 0, "free_grants": []}}), (7.05, None, None))
        self.assertEqual(R.parse_credits({"data": {"total_balance": "12.5"}}), (12.5, None, None))
        self.assertEqual(R.parse_credits({}), (None, None, None))
        self.assertEqual(R.parse_credits({"data": {}}), (None, None, None))
        self.assertEqual(R.parse_credits({"data": {"total_balance": "x"}}), (None, None, None))
        self.assertEqual(R.parse_credits({"data": {"total_balance": True}}), (None, None, None))
        self.assertEqual(R.parse_credits([]), (None, None, None))
        self.assertEqual(R.parse_credits({"data": {"total_balance": -1}}), (0.0, None, None))

    def test_days_boundary_8_vs_7(self):
        # 残り = 1 日の減り × 日数
        end8 = R.predict_credit_end(self.TODAY, self.BURN * 8, self.BURN)
        end7 = R.predict_credit_end(self.TODAY, self.BURN * 7, self.BURN)
        self.assertEqual((end8 - self.TODAY).days, 8)
        self.assertEqual((end7 - self.TODAY).days, 7)
        self.assertEqual(R.credit_warning_reasons(self.TODAY, self.BURN * 8, end8), [])
        self.assertTrue(R.credit_warning_reasons(self.TODAY, self.BURN * 7, end7))
        _, err8, _ = self.run_report(lambda t: (self.BURN * 8, None, None))
        _, err7, _ = self.run_report(lambda t: (self.BURN * 7, None, None))
        self.assertNotIn("クレジットが尽きるまで", err8)
        self.assertIn("クレジットが尽きるまで残り 7 日", err7)
        self.assertIn("::warning title=X のお金::", err7)

    def test_ratio_boundary_79_vs_80_when_limit_returned(self):
        # 金額上限は今の X の応答には無い。将来返った場合の境目
        today = D(2026, 12, 20)
        self.assertEqual(R.money_warning_reasons(today, 100.0, 79.0, None), [])  # リセット日なし -> 予測なし、割合だけ見る
        self.assertEqual(R.money_warning_reasons(today, 100.0, 80.0, None), ["X の金額上限の 80% を使用"])
        line, err, _ = self.run_report(lambda t: (100.0, 100.0, 80.0))
        self.assertIn("X 今月の支出 $80.0000 / 金額上限 $100.0000（80.0%）", line)
        self.assertIn("金額上限の 80% を使用", err)
        line, err, _ = self.run_report(lambda t: (100.0, 100.0, 79.0))
        self.assertNotIn("金額上限の", err)

    def test_limit_not_returned_is_unknown_and_warns(self):
        line, err, _ = self.run_report(lambda t: (50.0, None, None))
        self.assertIn("X 残りクレジット $50.0000", line)
        self.assertIn("X 金額上限 不明", line)
        self.assertIn("金額上限（spend cap）を読めませんでした", err)
        self.assertNotIn("$40", line + err)  # 推測の上限は出さない

    def test_missing_balance_is_unknown_and_warns(self):
        line, err, _ = self.run_report(lambda t: R.parse_credits({"data": {"prepaid_balance": 3}}))
        self.assertIn("X 残りクレジット 不明", line)
        self.assertIn("クレジット切れ予測 不明", line)
        self.assertIn("残りクレジットを読めませんでした", err)

    def test_credit_fetch_exception_is_unknown(self):
        def boom(t):
            raise TimeoutError("t")
        line, err, out = self.run_report(boom)
        self.assertIn("X 残りクレジット 不明", line)
        self.assertIn("::warning title=X のお金::", err)
        self.assertEqual(out, "")

    def fake_urlopen(self, outcome, calls):
        import urllib.error
        class Resp:
            def __init__(self, body):
                self.body = body
            def read(self):
                return self.body
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        def opener(req, timeout=None):
            calls.append((req.full_url, timeout, req.get_header("Authorization")))
            if req.full_url == R.X_USAGE_URL:
                return Resp(b'{"data": {"project_usage": "1000", "project_cap": "100000", "cap_reset_day": 10}}')
            if isinstance(outcome, Exception):
                raise outcome
            return Resp(outcome)
        return opener

    def real_fetch_case(self, outcome):
        import urllib.request
        calls = []
        orig = urllib.request.urlopen
        urllib.request.urlopen = self.fake_urlopen(outcome, calls)
        try:
            line, err, _ = self.run_report(None, token="tok-abc")
            # run_report は fetch_credits=None を渡すので本物の fetch_x_credits が使われる
        finally:
            urllib.request.urlopen = orig
        return line, err, calls

    def test_http_errors_timeout_non_json_are_unknown(self):
        import urllib.error
        cases = {
            "403": urllib.error.HTTPError(R.X_CREDITS_URL, 403, "Forbidden", {}, None),
            "timeout": TimeoutError("timed out"),
            "non-json": b"<html>not json</html>",
        }
        for name, outcome in cases.items():
            with self.subTest(name=name):
                line, err, calls = self.real_fetch_case(outcome)
                self.assertIn("X 残りクレジット 不明", line)
                self.assertIn("X 金額上限 不明", line)
                self.assertIn("::warning title=X のお金::", err)
                self.assertEqual(sum(1 for c in calls if c[0] == R.X_CREDITS_URL), 1)  # 再試行しない

    def test_credits_called_exactly_once_with_same_bearer_and_timeout(self):
        body = b'{"data": {"total_balance": 30.0, "prepaid_balance": 30.0, "free_balance": 0, "free_grants": []}}'
        line, err, calls = self.real_fetch_case(body)
        credit_calls = [c for c in calls if c[0] == "https://api.x.com/2/usage/credits"]
        self.assertEqual(len(credit_calls), 1)
        self.assertEqual(credit_calls[0][1], 15)
        self.assertEqual(credit_calls[0][2], "Bearer tok-abc")
        self.assertIn("X 残りクレジット $30.0000", line)
        self.assertIn("クレジット切れ予測 2027-01-28", line)  # 30 / 1.05 = 28.6 -> 29 日後

    def test_no_token_does_not_call_credits(self):
        calls = []
        line, err, _ = self.run_report(lambda t: calls.append(t) or (1.0, None, None), token=None)
        self.assertEqual(calls, [])
        self.assertNotIn("残りクレジット", line)
        self.assertNotIn("::warning", err)

    def test_warning_written_to_summary_and_no_secrets(self):
        secrets = {"X_BEARER_TOKEN": "AAAA-fake-bearer-SECRET-123", "OPENAI_API_KEY": "sk-fakeSECRET456"}
        old = {k: os.environ.get(k) for k in secrets}
        os.environ.update(secrets)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "s.md")
                seen = []
                def credits(t):
                    seen.append(t)
                    return (2.0, None, None)
                line, err, out = self.run_report(credits, env={"GITHUB_STEP_SUMMARY": p},
                                                token=secrets["X_BEARER_TOKEN"])
                with open(p, encoding="utf8") as f:
                    summary = f.read()
                text = err + out + summary
                self.assertIn(line, summary)
                self.assertIn("X のお金：", summary)
                self.assertIn("残り 2 日", err)  # 2.0 / 1.05 = 1.9 -> 2 日
                for v in secrets.values():
                    self.assertNotIn(v, text)
                self.assertNotIn("SECRET", text)
                self.assertEqual(seen, [secrets["X_BEARER_TOKEN"]])
        finally:
            for k, v in old.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v

    def test_overall_total_label(self):
        c = counters()
        line = R.format_line("2026-12-30", c.x_counts(), c.openai, None, None, None)
        self.assertIn("OpenAI合計 $0.0200 | 総合計推定 $1.0700", line)
        self.assertNotIn(" 合計推定", line)


if __name__ == "__main__":
    unittest.main()
