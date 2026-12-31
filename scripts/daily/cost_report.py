#!/usr/bin/env python3
"""毎朝の収集の費用と X の今月の使用量を 1 行で出す（標準ライブラリだけ）。

- collect.py が数えた X の読み取り数と OpenAI のトークン数から、推定費用を計算して 1 行にする。
- X の GET /2/usage/tweets を 1 回だけ呼び、今月の使用量（project_usage）と上限（project_cap）を取る。
  取れなければ「不明」。推測の数字は入れない。
- 今のペースで上限に届く日を予測し、残り 7 日以内、または上限の 80% 以上を使っていれば警告を出す。
  収集は止めない（この処理の失敗で収集が止まらないよう、呼び出し側でも例外を握りつぶす）。
- 出力は標準エラー（Actions のログ）。GITHUB_STEP_SUMMARY があれば、そこにも追記する。
  標準出力は dry-run の JSON に使うので書かない。
- API キーやトークンは出力しない。
"""
import datetime as dt
import json
import math
import os
import sys
import urllib.request

UNKNOWN = "不明"

# ---- 単価（ここだけ直せばよい） ----
# X: https://docs.x.com/x-api/getting-started/pricing （2026-12-30 確認）
#   Posts: Read $0.005 / resource、User: Read $0.010 / resource、Media: Read $0.005 / resource。
#   同じリソースは UTC の 1 日の中で重複して課金されない（soft guarantee）。
X_PRICE_USD = {"posts": 0.005, "users": 0.010, "media": 0.005}

# OpenAI: USD / 100 万トークン（Standard、短いコンテキスト）。
#   https://developers.openai.com/api/docs/pricing （2026-12-30 確認）
#   gpt-6-luna: 入力 $0.10 / 出力 $0.50。gpt-6.1-terra: 入力 $1.00 / 出力 $5.00
#   （gpt-6.1-terra も上記の https://developers.openai.com/api/docs/pricing で 2026-12-30 に確認）。
#   キャッシュ入力の割引は考えない（推定は多めに出る）。
OPENAI_PRICE_USD_PER_MTOK = {
    "gpt-6-luna": {"input": 0.10, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "output": 5.00},
}

WARN_DAYS = 7      # 上限到達まで残り 7 日以内なら警告（8 日なら出さない）
WARN_RATIO = 0.80  # 上限の 80% 以上を使っていたら警告（79% なら出さない）

X_USAGE_URL = "https://api.x.com/2/usage/tweets"


# ---------------- 数える（collect.py から呼ぶ） ----------------
class Counters:
    def __init__(self):
        self.reset()

    def reset(self):
        self.x = {"posts": set(), "users": set(), "media": set()}
        self.openai = {}  # model -> {"calls", "prompt", "completion", "missing"}

    def note_x(self, d):
        """X の検索結果 1 回分。返ってきた投稿・ユーザー・メディアを重複なしで数える。"""
        if not isinstance(d, dict):
            return
        for t in d.get("data") or []:
            if isinstance(t, dict) and t.get("id"):
                self.x["posts"].add(t["id"])
        inc = d.get("includes") or {}
        for u in inc.get("users") or []:
            if isinstance(u, dict) and u.get("id"):
                self.x["users"].add(u["id"])
        for m in inc.get("media") or []:
            if isinstance(m, dict) and m.get("media_key"):
                self.x["media"].add(m["media_key"])

    def note_openai(self, model, resp):
        """OpenAI の応答 1 回分。response.usage の prompt_tokens / completion_tokens を足す。"""
        # 表示は応答の model（日付付きのこともある）、単価はリクエストで渡したモデル名で引く。
        requested = model or UNKNOWN
        shown = (resp.get("model") if isinstance(resp, dict) else None) or requested
        m = shown
        existing = self.openai.get(m)
        if existing is not None and existing.get("price_model", m) != requested:
            m = f"{shown} ({requested})"
        s = self.openai.setdefault(m, {"calls": 0, "prompt": 0, "completion": 0, "missing": 0, "price_model": requested})
        s["calls"] += 1
        u = resp.get("usage") if isinstance(resp, dict) else None
        if isinstance(u, dict) and isinstance(u.get("prompt_tokens"), int) and isinstance(u.get("completion_tokens"), int):
            s["prompt"] += u["prompt_tokens"]
            s["completion"] += u["completion_tokens"]
        else:
            s["missing"] += 1

    def x_counts(self):
        return {k: len(v) for k, v in self.x.items()}


COUNTERS = Counters()


def note_x(d):
    try:
        COUNTERS.note_x(d)
    except Exception:
        pass


def note_openai(model, resp):
    try:
        COUNTERS.note_openai(model, resp)
    except Exception:
        pass


# ---------------- 計算（純粋関数） ----------------
def x_cost(counts):
    return sum(counts.get(k, 0) * p for k, p in X_PRICE_USD.items())


def openai_cost(model, prompt, completion):
    """単価表にないモデルは None（不明）。"""
    p = OPENAI_PRICE_USD_PER_MTOK.get(model)
    if not p:
        return None
    return (prompt * p["input"] + completion * p["output"]) / 1_000_000


def _int(v):
    try:
        if isinstance(v, bool):
            return None
        return int(str(v).strip())
    except Exception:
        return None


def parse_usage(d):
    """GET /2/usage/tweets の応答から (使用量, 上限, リセット日)。取れないものは None。"""
    data = d.get("data") if isinstance(d, dict) else None
    if not isinstance(data, dict):
        return None, None, None
    usage, cap, reset = _int(data.get("project_usage")), _int(data.get("project_cap")), _int(data.get("cap_reset_day"))
    if cap is not None and cap <= 0:
        cap = None
    if reset is not None and not (1 <= reset <= 31):
        reset = None
    return usage, cap, reset


def cycle_start(today, reset_day):
    """今月の課金期間の始まり（リセット日）。リセット日が分からなければ None。"""
    if not reset_day:
        return None

    def clamp(y, m):
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
        last = (nxt - dt.timedelta(days=1)).day
        return dt.date(y, m, min(reset_day, last))

    start = clamp(today.year, today.month)  # 29〜31 日は、その月に無い日なら末日にする
    if today >= start:
        return start
    y, m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return clamp(y, m)


def predict_cap_date(today, usage, cap, reset_day):
    """今のペースで上限に届く予測日。出せなければ None。
    ペース = 今月の使用量 / 期間の始まりから今日までの日数（今日を含む）。"""
    if usage is None or cap is None:
        return None
    if usage >= cap:
        return today
    start = cycle_start(today, reset_day)
    if start is None:
        return None
    elapsed = (today - start).days + 1
    if usage <= 0 or elapsed <= 0:
        return None
    pace = usage / elapsed
    days = math.ceil((cap - usage) / pace)
    return today + dt.timedelta(days=days)


def warning_reasons(today, usage, cap, predicted):
    """警告の理由。残り 7 日以内、または上限の 80% 以上。"""
    reasons = []
    if usage is None or cap is None:
        return reasons
    if usage / cap >= WARN_RATIO - 1e-9:
        reasons.append(f"上限の {usage / cap * 100:.0f}% を使用")
    if predicted is not None:
        left = (predicted - today).days
        if left <= WARN_DAYS:
            reasons.append(f"上限到達まで残り {left} 日（予測 {predicted.isoformat()}）")
    return reasons


def _usd(v):
    return f"${v:.4f}"


def format_line(date, x_counts, openai, usage, cap, predicted, x_used=True):
    """1 行の費用レポート。"""
    if x_used:
        x = (f"X 読み取り {x_counts.get('posts', 0)}件"
             f"（ユーザー {x_counts.get('users', 0)}・メディア {x_counts.get('media', 0)}）"
             f" 推定 {_usd(x_cost(x_counts))}")
    else:
        x = "X 読み取り なし（X を使わない収集）"
    parts = []
    total, known = 0.0, True
    for model in sorted(openai):
        s = openai[model]
        c = None if s.get("missing") else openai_cost(s.get("price_model", model), s["prompt"], s["completion"])
        if c is None:
            known = False
        else:
            total += c
        parts.append(f"{model} prompt {s['prompt']}/completion {s['completion']}"
                     f" 推定 {_usd(c) if c is not None else UNKNOWN}")
    if not parts:
        o = "OpenAI 呼び出しなし"
    else:
        o = "OpenAI " + "、".join(parts) + f" 合計推定 {_usd(total) if known else UNKNOWN}"
    u = f"{usage:,}" if usage is not None else UNKNOWN
    c = f"{cap:,}" if cap is not None else UNKNOWN
    pct = f"（{usage / cap * 100:.1f}%）" if usage is not None and cap else ""
    m = f"X 今月 {u} / 上限 {c}{pct}"
    p = f"上限到達予測 {predicted.isoformat() if predicted else UNKNOWN}"
    return f"[費用] {date}: " + " | ".join([x, o, m, p])


# ---------------- 実行 ----------------
def fetch_x_usage(token, timeout=15):
    """GET /2/usage/tweets を 1 回だけ呼ぶ。失敗したら (None, None, None)。"""
    if not token:
        return None, None, None
    try:
        req = urllib.request.Request(X_USAGE_URL, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return parse_usage(json.loads(r.read().decode("utf8", "ignore")))
    except Exception as e:
        print(f"[費用] X の使用量を取れませんでした: {type(e).__name__}", file=sys.stderr)
        return None, None, None


def report(date, token=None, today=None, counters=None, env=None, fetch=None):
    """1 行を出して、必要なら警告を出す。戻り値は出した行。例外は呼び出し側で握りつぶす。"""
    env = os.environ if env is None else env
    c = COUNTERS if counters is None else counters
    today = today or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    usage, cap, reset = None, None, None
    if token:
        try:
            usage, cap, reset = (fetch or fetch_x_usage)(token)
        except Exception:
            usage, cap, reset = None, None, None
    predicted = predict_cap_date(today, usage, cap, reset)
    line = format_line(date, c.x_counts(), c.openai, usage, cap, predicted, x_used=bool(token))
    reasons = warning_reasons(today, usage, cap, predicted)
    warn = ("::warning title=X の上限::" + "、".join(reasons) + "。収集は続けます") if reasons else None
    print(line, file=sys.stderr, flush=True)
    if warn:
        print(warn, file=sys.stderr, flush=True)
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf8") as f:
                f.write(line + "\n")
                if warn:
                    f.write("\n> ⚠️ " + "、".join(reasons) + "。収集は続けます\n")
        except Exception:
            pass
    return line
