"""費用レポートのテスト（通信なし）: python3 -m unittest scripts/daily/test_cost_report.py"""
import datetime as dt, io, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
sys.path.insert(0, os.path.dirname(__file__))
import cost_report as R

D = dt.date
REAL_BUDGET_CONFIG = R.BUDGET_CONFIG
_isolation = None


def setUpModule():
    """テストがリポジトリの設定と号に依存しないよう、既定を一時フォルダの空の設定にする。"""
    global _isolation
    tmp = tempfile.TemporaryDirectory()
    cfg = os.path.join(tmp.name, "x-budget.json")
    with open(cfg, "w", encoding="utf8") as f:
        json.dump({"monthly_limit_usd": None, "reset_day": None, "spent_usd_as_of": None}, f)
    data = os.path.join(tmp.name, "data")
    os.mkdir(data)
    _isolation = (tmp, R.BUDGET_CONFIG, R.DATA_DIR)
    R.BUDGET_CONFIG, R.DATA_DIR = cfg, data


def tearDownModule():
    global _isolation
    if _isolation:
        tmp, R.BUDGET_CONFIG, R.DATA_DIR = _isolation
        tmp.cleanup()
        _isolation = None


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
            " | X 残りクレジット 不明 | X 今月の支出 不明 / 金額上限 不明 | クレジット切れ予測 不明",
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
        fc = fetch_credits or (lambda t: 100.0)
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
        self.assertNotIn("::warning", err)  # 設定が空なら警告しない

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
                                                   "free_balance": 0, "free_grants": []}}), 7.05)
        self.assertEqual(R.parse_credits({"data": {"total_balance": "12.5"}}), 12.5)
        self.assertIsNone(R.parse_credits({}))
        self.assertIsNone(R.parse_credits({"data": {}}))
        self.assertIsNone(R.parse_credits({"data": {"total_balance": "x"}}))
        self.assertIsNone(R.parse_credits({"data": {"total_balance": True}}))
        self.assertIsNone(R.parse_credits([]))
        self.assertEqual(R.parse_credits({"data": {"total_balance": -1}}), 0.0)

    def test_days_boundary_8_vs_7(self):
        # 残り = 1 日の減り × 日数
        end8 = R.predict_credit_end(self.TODAY, self.BURN * 8, self.BURN)
        end7 = R.predict_credit_end(self.TODAY, self.BURN * 7, self.BURN)
        self.assertEqual((end8 - self.TODAY).days, 8)
        self.assertEqual((end7 - self.TODAY).days, 7)
        self.assertEqual(R.credit_warning_reasons(self.TODAY, self.BURN * 8, end8), [])
        self.assertTrue(R.credit_warning_reasons(self.TODAY, self.BURN * 7, end7))
        _, err8, _ = self.run_report(lambda t: self.BURN * 8)
        _, err7, _ = self.run_report(lambda t: self.BURN * 7)
        self.assertNotIn("クレジットが尽きるまで", err8)
        self.assertIn("クレジットが尽きるまで残り 7 日", err7)
        self.assertIn("::warning title=X のお金::", err7)

    def test_empty_config_is_unknown_without_warning(self):
        line, err, _ = self.run_report(lambda t: 50.0)
        self.assertIn("X 残りクレジット $50.0000", line)
        self.assertIn("X 今月の支出 不明 / 金額上限 不明", line)
        self.assertNotIn("::warning", err)  # 設定が空なら警告しない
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
                self.assertIn("X 今月の支出 不明 / 金額上限 不明", line)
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
        line, err, _ = self.run_report(lambda t: calls.append(t) or 1.0, token=None)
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
                    return 2.0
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


class Budget(unittest.TestCase):
    """金額上限（config/x-budget.json）と、号のファイルに残した日ごとの X 推定費用。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.data = os.path.join(self.dir, "data")
        os.mkdir(self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, text):
        p = os.path.join(self.dir, "x-budget.json")
        with open(p, "w", encoding="utf8") as f:
            f.write(text)
        return p

    def day(self, date, x_usd=None, raw=None):
        d = {"date": date, "featured": None, "items": []}
        if x_usd is not None:
            d["cost"] = {"x_usd": x_usd}
        with open(os.path.join(self.data, f"{date}.json"), "w", encoding="utf8") as f:
            f.write(raw if raw is not None else json.dumps(d))

    def run_report(self, cfg, today, credits=100.0, token="tok", env=None):
        err, out = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            line = R.report(today.isoformat(), token, today=today, counters=counters(), env=env or {},
                            fetch=lambda t: (1000, 100000, 10), fetch_credits=lambda t: credits,
                            budget_path=cfg, data_dir=self.data)
        return line, err.getvalue(), out.getvalue()

    def fill(self, start, end_exclusive, x_usd):
        d = start
        while d < end_exclusive:
            self.day(d.isoformat(), x_usd)
            d += dt.timedelta(days=1)

    def test_committed_config_has_expected_keys_and_valid_values(self):
        # あとから値を入れる PR でも朝の収集のテストが落ちないよう、空でも入力済みでも正しい形なら通す
        p = os.path.join(os.path.dirname(__file__), "..", "..", "config", "x-budget.json")
        self.assertEqual(os.path.abspath(p), os.path.abspath(REAL_BUDGET_CONFIG))
        with open(p, encoding="utf8") as f:
            d = json.load(f)
        self.assertIsInstance(d, dict)
        self.assertTrue({"monthly_limit_usd", "reset_day"} <= set(d))
        self.assertTrue(set(d) <= {"monthly_limit_usd", "reset_day", "spent_usd_as_of"})
        if d["monthly_limit_usd"] is not None or d["reset_day"] is not None:
            self.assertNotEqual(R.load_budget(p), (None, None))
        b = d.get("spent_usd_as_of")
        if b is not None:
            self.assertIsInstance(b, dict)
            self.assertEqual(set(b), {"date", "usd"})
            day = dt.date.fromisoformat(b["date"])
            self.assertEqual(R.load_baseline(day, day.day, p), (day, float(b["usd"])))

    def test_load_budget_valid_and_invalid(self):
        self.assertEqual(R.load_budget(self.config('{"monthly_limit_usd": 40, "reset_day": 3}')), (40.0, 3))
        self.assertEqual(R.load_budget(self.config('{"monthly_limit_usd": 12.5, "reset_day": 31}')), (12.5, 31))
        bad = [
            '{"monthly_limit_usd": null, "reset_day": null}',
            '{"monthly_limit_usd": 40}',
            '{"reset_day": 3}',
            '{"monthly_limit_usd": 40, "reset_day": null}',
            '{"monthly_limit_usd": "40", "reset_day": 3}',
            '{"monthly_limit_usd": 0, "reset_day": 3}',
            '{"monthly_limit_usd": -5, "reset_day": 3}',
            '{"monthly_limit_usd": true, "reset_day": 3}',
            '{"monthly_limit_usd": 40, "reset_day": 0}',
            '{"monthly_limit_usd": 40, "reset_day": 32}',
            '{"monthly_limit_usd": 40, "reset_day": 3.5}',
            '{"monthly_limit_usd": 40, "reset_day": "3"}',
            '[40, 3]',
            'not json',
        ]
        for text in bad:
            with self.subTest(text=text):
                self.assertEqual(R.load_budget(self.config(text)), (None, None))
        self.assertEqual(R.load_budget(os.path.join(self.dir, "missing.json")), (None, None))

    def test_empty_or_invalid_config_unknown_no_warning(self):
        for text in ('{"monthly_limit_usd": null, "reset_day": null}', '{"monthly_limit_usd": "x", "reset_day": 3}', 'broken'):
            with self.subTest(text=text):
                line, err, out = self.run_report(self.config(text), D(2027, 1, 10))
                self.assertIn("X 今月の支出 不明 / 金額上限 不明", line)
                self.assertNotIn("::warning", err)
                self.assertEqual(out, "")
        line, err, _ = self.run_report(os.path.join(self.dir, "missing.json"), D(2027, 1, 10))
        self.assertIn("金額上限 不明", line)
        self.assertNotIn("::warning", err)

    def test_cycle_sum_from_issue_files(self):
        # リセット日 3。1/3〜1/9 の 7 日分を号のファイルから読み、今日 1/10 の分（$1.05）を足す
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 1.0)
        self.day("2027-01-02", 99.0)  # 前の期間は入れない
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 3}')
        line, err, _ = self.run_report(cfg, D(2027, 1, 10))
        self.assertIn("X 今月の支出 $8.0500 / 金額上限 $40.0000（20.1%）", line)
        self.assertNotIn("::warning", err)

    def test_first_day_of_cycle_uses_today_only(self):
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 3}')
        line, _, _ = self.run_report(cfg, D(2027, 1, 3))
        self.assertIn("X 今月の支出 $1.0500 / 金額上限 $40.0000", line)

    def test_missing_past_day_is_unknown_no_warning(self):
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 5.0)
        os.remove(os.path.join(self.data, "2027-01-06.json"))
        cfg = self.config('{"monthly_limit_usd": 10, "reset_day": 3}')
        line, err, _ = self.run_report(cfg, D(2027, 1, 10))
        self.assertIn("X 今月の支出 不明 / 金額上限 $10.0000 | 金額上限到達予測 不明", line)
        self.assertNotIn("::warning", err)

    def test_past_day_without_cost_is_unknown(self):
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 1.0)
        self.day("2027-01-05")  # この機能より前の号（cost なし）
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 3}')
        line, err, _ = self.run_report(cfg, D(2027, 1, 10))
        self.assertIn("X 今月の支出 不明", line)
        self.assertNotIn("::warning", err)
        self.day("2027-01-05", raw="not json")
        line, _, _ = self.run_report(cfg, D(2027, 1, 10))
        self.assertIn("X 今月の支出 不明", line)

    def test_ratio_boundary_79_vs_80(self):
        # リセット日 1、今日 1/20。予測が 7 日以内にならないよう、上限を大きくして割合だけ見る
        cfg = self.config('{"monthly_limit_usd": 100, "reset_day": 1}')
        self.fill(D(2027, 1, 1), D(2027, 1, 20), 1.0)  # 19 日 × 1.0
        # 79%: 今日を含めて 79.0 になるよう 1/19 を調整
        self.day("2027-01-19", 79.0 - 18.0 - 1.05)
        line, err, _ = self.run_report(cfg, D(2027, 1, 20))
        self.assertIn("（79.0%）", line)
        self.assertNotIn("金額上限の", err)
        self.day("2027-01-19", 80.0 - 18.0 - 1.05)
        line, err, _ = self.run_report(cfg, D(2027, 1, 20))
        self.assertIn("（80.0%）", line)
        self.assertIn("X の金額上限の 80% を使用", err)
        self.assertIn("::warning title=X のお金::", err)

    def test_days_boundary_8_vs_7(self):
        # リセット日 1、今日 1/10（経過 10 日）。1 日あたり 1.0 なら、残り 8 日は上限 = 支出 + 8
        cfg_dir = self.data
        self.fill(D(2027, 1, 1), D(2027, 1, 10), 1.0)  # 9 日 × 1.0、今日 1.05 → 10.05
        for left, expect in ((8, False), (7, True)):
            with self.subTest(left=left):
                cfg = self.config(json.dumps({"monthly_limit_usd": 10.05 + left, "reset_day": 1}))
                line, err, _ = self.run_report(cfg, D(2027, 1, 10))
                predicted = D(2027, 1, 10) + dt.timedelta(days=left)
                self.assertIn(f"金額上限到達予測 {predicted.isoformat()}", line)
                if expect:
                    self.assertIn(f"金額上限到達まで残り {left} 日", err)
                else:
                    self.assertNotIn("金額上限到達まで", err)
                    self.assertNotIn("::warning", err)

    def test_reset_day_clamped_to_month_end(self):
        # リセット日 31。2027-02 は 28 日まで。2/28 は期間の初日なので過去の日は要らない
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 31}')
        line, _, _ = self.run_report(cfg, D(2027, 2, 28))
        self.assertIn("X 今月の支出 $1.0500 / 金額上限 $40.0000", line)
        # 2/27 は前の期間（1/31 から）。1/31〜2/26 が必要
        line, _, _ = self.run_report(cfg, D(2027, 2, 27))
        self.assertIn("X 今月の支出 不明", line)
        self.fill(D(2027, 1, 31), D(2027, 2, 27), 1.0)
        line, _, _ = self.run_report(cfg, D(2027, 2, 27))
        self.assertIn(f"X 今月の支出 ${27 * 1.0 + 1.05:.4f}", line)
        self.assertEqual(R.cycle_start(D(2027, 3, 1), 31), D(2027, 2, 28))

    def test_no_token_counts_today_as_zero(self):
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 1.0)
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 3}')
        line, _, _ = self.run_report(cfg, D(2027, 1, 10), token=None)
        self.assertNotIn("金額上限", line)  # X を使わない収集では、お金の欄は出さない（今までどおり）

    def test_cost_record(self):
        self.assertEqual(R.cost_record(counters(), "tok"), {"x_usd": 1.05})
        self.assertEqual(R.cost_record(counters(), None), {"x_usd": 0.0})

    def test_warning_does_not_stop_and_no_secrets(self):
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 10.0)
        cfg = self.config('{"monthly_limit_usd": 40, "reset_day": 3}')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.md")
            line, err, out = self.run_report(cfg, D(2027, 1, 10), token="AAAA-fake-SECRET", env={"GITHUB_STEP_SUMMARY": p})
            with open(p, encoding="utf8") as f:
                summary = f.read()
        self.assertIn("::warning title=X のお金::", err)
        self.assertIn(line, summary)
        self.assertEqual(out, "")
        self.assertNotIn("SECRET", err + summary)


class Baseline(unittest.TestCase):
    """任意の spent_usd_as_of（X Developer Console で見た、その日までの支出）。"""
    setUp = Budget.setUp
    tearDown = Budget.tearDown
    config = Budget.config
    day = Budget.day
    run_report = Budget.run_report
    fill = Budget.fill

    TODAY = D(2027, 1, 10)  # 今日の X 推定は $1.05

    def cfg(self, baseline, limit=40, reset=3):
        return self.config(json.dumps({"monthly_limit_usd": limit, "reset_day": reset,
                                      "spent_usd_as_of": baseline}))

    def test_baseline_in_cycle_adds_following_days_and_today(self):
        # 1/3〜1/7 の号は無いが、基準日 1/7 の額にその日までの分が含まれるので要らない
        self.day("2027-01-07", 99.0)   # 基準日当日は二重に足さない
        self.day("2027-01-08", 1.0)
        self.day("2027-01-09", 2.0)
        cfg = self.cfg({"date": "2027-01-07", "usd": 10})
        line, err, out = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $14.0500 / 金額上限 $40.0000", line)  # 10 + 1 + 2 + 1.05
        self.assertNotIn("::warning", err)
        self.assertEqual(out, "")

    def test_baseline_on_cycle_start_and_zero(self):
        cfg = self.cfg({"date": "2027-01-03", "usd": 0})
        self.fill(D(2027, 1, 4), D(2027, 1, 10), 1.0)
        line, _, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $7.0500 / 金額上限 $40.0000", line)
        cfg = self.cfg({"date": "2027-01-31", "usd": 2.5}, reset=31)
        line, _, _ = self.run_report(cfg, D(2027, 1, 31))
        self.assertIn("X 今月の支出 $2.5000 / 金額上限 $40.0000", line)

    def test_baseline_yesterday_adds_today_only(self):
        cfg = self.cfg({"date": "2027-01-09", "usd": 10})
        line, _, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $11.0500 / 金額上限 $40.0000", line)

    def test_baseline_today_uses_baseline_only(self):
        # 基準の額は基準日当日の分を含むので、今日の分をもう一度足さない
        cfg = self.cfg({"date": "2027-01-10", "usd": 10})
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $10.0000 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)

    def test_baseline_with_missing_day_is_unknown_no_warning(self):
        cfg = self.cfg({"date": "2027-01-07", "usd": 39})
        self.day("2027-01-09", 2.0)  # 1/8 が無い
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 不明 / 金額上限 $40.0000 | 金額上限到達予測 不明", line)
        self.assertNotIn("::warning", err)
        self.day("2027-01-08")  # cost が無い
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 不明 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)
        self.day("2027-01-08", raw="broken")
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 不明 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)

    def fill_cycle(self):
        self.fill(D(2027, 1, 3), D(2027, 1, 10), 1.0)  # 7 日 + 今日 $1.05 = $8.05

    def assert_ignored(self, baseline):
        cfg = self.cfg(baseline)
        self.assertIsNone(R.load_baseline(self.TODAY, 3, cfg))
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $8.0500 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)

    def test_baseline_from_previous_cycle_is_ignored(self):
        # 期間の始まり（1/3）の 2 日以上前は無視する
        cfg = self.cfg({"date": "2027-01-01", "usd": 30})
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 不明 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)
        self.fill_cycle()
        self.assert_ignored({"date": "2027-01-01", "usd": 30})
        # 月末に丸めたリセット日でも同じ（2027-03-01 の期間は 2/28 から）
        cfg = self.cfg({"date": "2027-02-26", "usd": 30}, reset=31)
        self.assertIsNone(R.load_baseline(D(2027, 3, 1), 31, cfg))
        cfg = self.cfg({"date": "2027-02-28", "usd": 30}, reset=31)
        self.assertEqual(R.load_baseline(D(2027, 3, 1), 31, cfg), (D(2027, 2, 28), 30.0))

    def test_baseline_day_before_cycle_start_sums_from_cycle_start(self):
        cfg = self.cfg({"date": "2027-01-02", "usd": 0}, reset=3)
        self.assertEqual(R.load_baseline(D(2027, 1, 3), 3, cfg), (D(2027, 1, 2), 0.0))
        # 期間の初日は今日の分だけ
        line, err, _ = self.run_report(cfg, D(2027, 1, 3))
        self.assertIn("X 今月の支出 $1.0500 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)
        self.day("2027-01-02", 99.0)  # 前の日の号は足さない
        self.fill_cycle()
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $8.0500 / 金額上限 $40.0000", line)
        # 0 以外の額も、そのまま期間の始まりの額として足す
        line, _, _ = self.run_report(self.cfg({"date": "2027-01-02", "usd": 2}, reset=3), self.TODAY)
        self.assertIn("X 今月の支出 $10.0500 / 金額上限 $40.0000", line)
        # 期間の初日の号が欠けていれば不明
        os.remove(os.path.join(self.data, "2027-01-03.json"))
        line, err, _ = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 不明 / 金額上限 $40.0000", line)
        self.assertNotIn("::warning", err)
        # 次の期間になれば無視する
        self.assertIsNone(R.load_baseline(D(2027, 2, 3), 3, cfg))
        # 月をまたぐ前日、丸めた末日も同じ
        cfg = self.cfg({"date": "2027-02-27", "usd": 0}, reset=31)
        self.assertEqual(R.load_baseline(D(2027, 2, 28), 31, cfg), (D(2027, 2, 27), 0.0))
        cfg = self.cfg({"date": "2026-12-31", "usd": 0}, reset=1)
        self.assertEqual(R.load_baseline(D(2027, 1, 2), 1, cfg), (D(2026, 12, 31), 0.0))

    def test_future_or_invalid_baseline_is_ignored(self):
        self.fill_cycle()
        bad = [
            {"date": "2027-01-11", "usd": 30},
            None, [], "2027-01-07", 10, {},
            {"date": "2027-01-07"},
            {"usd": 10},
            {"date": "2027-01-07", "usd": None},
            {"date": "2027-01-07", "usd": -1},
            {"date": "2027-01-07", "usd": "10"},
            {"date": "2027-01-07", "usd": True},
            {"date": "2027-01-07", "usd": float("nan")},
            {"date": "2027-01-07", "usd": float("inf")},
            {"date": "2027-01-07", "usd": 10 ** 400},
            {"date": "2027-1-7", "usd": 10},
            {"date": "20270107", "usd": 10},
            {"date": "2027-01-07T00:00:00", "usd": 10},
            {"date": "2027-02-30", "usd": 10},
            {"date": 20270107, "usd": 10},
        ]
        for b in bad:
            with self.subTest(b=str(b)[:80]):
                self.assert_ignored(b)

    def test_baseline_warns_without_stopping(self):
        cfg = self.cfg({"date": "2027-01-09", "usd": 32})
        line, err, out = self.run_report(cfg, self.TODAY)
        self.assertIn("X 今月の支出 $33.0500", line)
        self.assertIn("::warning title=X のお金::", err)
        self.assertEqual(out, "")

    def test_baseline_does_not_enable_empty_budget(self):
        for text in (
            '{"monthly_limit_usd": null, "reset_day": null, "spent_usd_as_of": null}',
            '{"monthly_limit_usd": null, "reset_day": null, "spent_usd_as_of": {"date": "2027-01-09", "usd": 39}}',
        ):
            with self.subTest(text=text):
                line, err, _ = self.run_report(self.config(text), self.TODAY)
                self.assertIn("X 今月の支出 不明 / 金額上限 不明", line)
                self.assertNotIn("::warning", err)


class IssueCost(unittest.TestCase):
    def base(self):
        return {"date": "2027-01-02", "featured": None, "items": []}

    def test_validate_accepts_optional_cost(self):
        import collect as C
        d = self.base()
        self.assertFalse([e for e in C.validate(d, set()) if "cost" in e or "top keys" in e])
        d["cost"] = {"x_usd": 1.435}
        self.assertFalse([e for e in C.validate(d, set()) if "cost" in e or "top keys" in e])
        for bad in ({"x_usd": -1}, {"x_usd": "1"}, {"x_usd": True}, {"x_usd": 1, "y": 2}, 1.0, None, {}):
            with self.subTest(bad=bad):
                d["cost"] = bad
                self.assertTrue([e for e in C.validate(d, set()) if e.startswith("bad cost")])
        d = self.base()
        d["other"] = 1
        self.assertTrue([e for e in C.validate(d, set()) if e.startswith("top keys")])


class Backfill(unittest.TestCase):
    LOG = ("collect\tUNKNOWN STEP\t2027-01-02T21:31:09.2620471Z [費用] 2027-01-03: "
           "X 読み取り 92件（ユーザー 78・メディア 39） 推定 $1.4350 | "
           "OpenAI gpt-6-luna prompt 53918/completion 8478 推定 $0.0096 OpenAI合計 $0.0096 | "
           "総合計推定 $1.4446 | X 今月 2,280 / 投稿上限 3,000,000（0.1%） | 投稿上限到達予測 2134-12-30")

    def setUp(self):
        import collect as C
        import backfill_cost as B
        self.C, self.B = C, B
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name
        self.path = os.path.join(self.data, "2027-01-03.json")
        with open(os.path.join(C.ROOT, "data", "2026-12-29.json"), encoding="utf8") as f:
            d = json.load(f)
        d["date"] = "2027-01-03"
        d.pop("cost", None)
        self.issue = d
        self.write(d)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, d):
        with open(self.path, "w", encoding="utf8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
            f.write(chr(10))

    def raw(self):
        with open(self.path, encoding="utf8") as f:
            return f.read()

    def cli(self, *args, stdin=""):
        from unittest import mock
        err, out = io.StringIO(), io.StringIO()
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("通信した")), \
                mock.patch("socket.socket", side_effect=AssertionError("通信した")), \
                redirect_stderr(err), redirect_stdout(out):
            code = self.B.main(list(args) + ["--data-dir", self.data], stdin=io.StringIO(stdin))
        return code, out.getvalue(), err.getvalue()

    def test_parser(self):
        B = self.B
        self.assertEqual(B.parse_log(self.LOG), ("2027-01-03", 1.435))
        self.assertEqual(B.parse_log(self.LOG + chr(10) + self.LOG), ("2027-01-03", 1.435))
        none = "[費用] 2027-01-03: X 読み取り なし（X を使わない収集） | OpenAI 呼び出しなし | 総合計推定 $0.0000"
        self.assertEqual(B.parse_log(none), ("2027-01-03", 0.0))
        old = "[費用] 2027-01-03: X 読み取り 92件（ユーザー 78・メディア 39） 推定 $1.4350 | OpenAI gpt-6-luna prompt 1/completion 1 推定 $0.0096 合計推定 $0.0096"
        self.assertEqual(B.parse_log(old), ("2027-01-03", 1.435))
        other = self.LOG.replace("2027-01-03:", "2027-01-04:").replace("$1.4350", "$2.0000")
        self.assertEqual(B.parse_log(other + chr(10) + self.LOG, "2027-01-03"), ("2027-01-03", 1.435))

    def test_parser_rejects_missing_or_conflicting_lines(self):
        B = self.B
        bad = [
            "",
            "[費用] X の使用量を取れませんでした: HTTPError",
            "OpenAI gpt-6-luna prompt 1/completion 1 推定 $0.0096",
            "[費用] 2027-01-03: X 読み取り 92件（ユーザー 78・メディア 39） 推定 不明 | 総合計推定 $1.4446",
            self.LOG.replace("$1.4350", "$-1.0000"),
            self.LOG.replace("[費用] 2027-01-03", "[費用] 2027-02-30"),
            self.LOG + chr(10) + self.LOG.replace("$1.4350", "$2.0000"),
        ]
        for text in bad:
            with self.subTest(text=text[:100]):
                with self.assertRaises(ValueError):
                    B.parse_log(text)
        with self.assertRaises(ValueError):
            B.parse_log(self.LOG, "2027-01-04")

    def test_preview_then_write_only_cost(self):
        before = self.raw()
        code, out, err = self.cli("2027-01-03", "1.4350")
        self.assertEqual(code, 0, err)
        expected = dict(self.issue)
        expected["cost"] = {"x_usd": 1.435}
        self.assertEqual(json.loads(out), expected)
        self.assertEqual(self.C.validate(json.loads(out), set(), allow_legacy_featured=True), [])
        self.assertEqual(self.raw(), before)  # 既定は書かない
        code, out, err = self.cli("2027-01-03", "--stdin", "--write", stdin=self.LOG)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.raw()), expected)
        code, out, err = self.cli("--log-line", self.LOG)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), expected)

    def test_rejects_bad_input_and_overwriting(self):
        before = self.raw()
        for args in (
            ("2027-01-03", "-1"), ("2027-01-03", "nan"), ("2027-01-03", "inf"),
            ("../2027-01-03", "1"), ("2027-02-30", "1"), ("2027-01-04", "1"),
            ("2027-01-03",), ("2027-01-04", "--log-line", self.LOG),
            ("2027-01-03", "1", "--log-line", self.LOG),
        ):
            with self.subTest(args=args[:2]):
                code, out, err = self.cli(*args, "--write")
                self.assertEqual(code, 1)
                self.assertEqual(self.raw(), before)
        self.assertEqual(self.cli("2027-01-03", "1", "--write")[0], 0)
        saved = self.raw()
        self.assertEqual(self.cli("2027-01-03", "2", "--write")[0], 1)
        self.assertEqual(self.raw(), saved)
        self.assertEqual(self.cli("2027-01-03", "2", "--write", "--overwrite")[0], 0)
        self.assertEqual(json.loads(self.raw())["cost"], {"x_usd": 2.0})


if __name__ == "__main__":
    unittest.main()
