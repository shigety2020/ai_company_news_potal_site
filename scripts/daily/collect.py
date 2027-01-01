#!/usr/bin/env python3
"""PB1: 毎朝の号を自動で作る（依存なし・Python 3.10+ 標準ライブラリだけ）。

使い方:
  python3 scripts/daily/collect.py               # 今日(JST)の data/YYYY-MM-DD.json を作る
  python3 scripts/daily/collect.py --date 2026-10-22 --dry-run   # 書き込まない
  python3 scripts/daily/collect.py --validate data/2026-10-20.json  # 既存ファイルを検証だけ

環境変数:
  X_BEARER_TOKEN   X API v2 の Bearer Token（無ければ X なしで 20 件・"collection":"no-x"）
  OPENAI_API_KEY   OpenAI API キー（判定・見出し・要約に使う。必須）
  OPENAI_MODEL     既定 gpt-6-luna（推論モデル gpt-5/6・o 系は temperature なし・reasoning_effort=none で送る）
  OPENAI_FALLBACK_MODEL  4xx のときの予備モデル。既定 gpt-6.1-terra
  YOUTUBE_API_KEY  不要（2026-12-15 から YouTube は一切取得しない。YOUTUBE_ENABLED = False。キーがあっても使わない）
"""
import argparse, datetime as dt, glob, html, json, math, os, re, sys, unicodedata, urllib.error, urllib.parse, urllib.request
import cost_report  # 費用レポート（scripts/daily/cost_report.py）
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA = os.path.join(ROOT, "data")
JST = dt.timezone(dt.timedelta(hours=9))
DEFAULT_MODEL = "gpt-6-luna"
FALLBACK_MODEL = "gpt-6.1-terra"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124 Safari/537.36"
CATS = ["事例", "ツール", "作り方"]
SRCS = ["x", "youtube", "web"]
# 2026-12-15 シゲッティの指示（Google から外部アクセス規約違反の警告）: YouTube への通信を一切やめる。
# False の間は、YouTube の API・検索ページ・youtubei・watch ページ・フィード・公開日の取り直し・サムネ取得をどれも呼ばない。
# 再開するときは True に戻すだけ（コードは残してある）。ただし再開は API のキーを作り直し、規約を確かめてから。
YOUTUBE_ENABLED = False
YOUTUBE_STOPPED_LOG = "YouTube: 停止中（取得しない）"
YOUTUBE_HOST_SUFFIXES = ("youtube.com", "youtu.be", "ytimg.com", "googlevideo.com", "googleapis.com")
TARGET_WITH_YOUTUBE = {"x": 9, "youtube": 6, "web": 5}
TARGET_WITHOUT_YOUTUBE = {"x": 13, "youtube": 0, "web": 7}  # YouTube の6件ぶんを X と Web に振り直す（足りない出どころは select が残りで埋める）
TARGET = TARGET_WITH_YOUTUBE if YOUTUBE_ENABLED else TARGET_WITHOUT_YOUTUBE
TOTAL = 20
WINDOW_DAYS = 90  # 公開3か月以内
X_QUERIES = [  # 1回の収集で X_QUERY_LIMIT 回まで・max_results<=20・次ページなし
    '"AI社員" -is:retweet lang:ja',
    '("AIエージェント" OR "デジタル社員") 業務 -is:retweet lang:ja',
    '"AI秘書" -is:retweet lang:ja',
    # 2026-12-15 追加: YouTube を止めて X だけが頼りになったので、検索の幅を 3 -> 5 に広げる（1回あたりの読み取りは最大 60 -> 100 件）
    '"AIエージェント" (導入 OR 活用 OR 事例) -is:retweet lang:ja',
    '("AI従業員" OR "AIスタッフ" OR "AI部下") -is:retweet lang:ja',
]
X_QUERY_LIMIT = 5
# YouTube 検索語: 基本語は毎回使う。日替わり語は号の日付（JST）から決め、同じ日付なら同じ結果。
# 検索回数はこれまで 3。上限は +1 の 4。
YT_BASE_QUERIES = ["AI社員", "AIエージェント 業務"]
YT_ROTATION_QUERIES = [
    "AI秘書 作り方",
    "デジタル社員",
    "業務自動化 AI",
    "AI社員 導入",
    "AIエージェント 事例",
    "AI employee",
    "AI agent 業務",
    "AI秘書 業務",
]
YT_ROTATION_COUNT = 2
YT_QUERY_LIMIT = 4  # 現行 3 + 1


def yt_queries_for_date(date):
    """号の日付（JST の date）から検索語を返す。同じ日付なら同じ結果。再実行しても変わらない。"""
    start = date.toordinal() % len(YT_ROTATION_QUERIES)
    rotating = []
    for i in range(len(YT_ROTATION_QUERIES)):
        q = YT_ROTATION_QUERIES[(start + i) % len(YT_ROTATION_QUERIES)]
        if q in YT_BASE_QUERIES or q in rotating:
            continue
        rotating.append(q)
        if len(rotating) >= YT_ROTATION_COUNT:
            break
    return (list(YT_BASE_QUERIES) + rotating)[:YT_QUERY_LIMIT]

WEB_QUERIES = ["AI社員 導入", "AIエージェント 導入 事例", "AIエージェント 業務効率化", "デジタル社員 導入"]
WEB_STATS = {"fetched": 0}  # 段ごとの件数ログ用


def is_prtimes_url(url):
    """URL のホストが prtimes.jp（サブドメインも含む）なら True。"""
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == "prtimes.jp" or host.endswith(".prtimes.jp")


def drop_prtimes(raw):
    """どの出どころでも、候補自身の url が prtimes.jp なら外す（シゲッティの指示: PR TIMES からの記事取得をやめる）。
    X の投稿や YouTube の動画の本文が PR TIMES に触れていても、url が x.com / youtube.com なら残す。"""
    keep = [c for c in raw if not is_prtimes_url(c.get("url"))]
    log("Excluded PR TIMES:", len(raw) - len(keep))
    return keep


ITEM_KEYS = ["time", "headline", "summary", "handle", "category", "url", "source", "thumbnail"]
LEGACY_FEATURED_KEYS = ["time", "headline", "summary", "handle", "category", "url", "source"]
FEATURED_KEYS = LEGACY_FEATURED_KEYS + ["thumbnail"]


def log(*a, sep=" "):
    print(*a, sep=sep, file=sys.stderr, flush=True)


def fallback_thumb(url):
    return f"/thumb-fallback/{sum(ord(c) for c in url) % 6}.jpg"


def is_youtube_host(url):
    """URL のホストが YouTube / Google の API・画像などなら True（サブドメインも含む）。"""
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(host == s or host.endswith("." + s) for s in YOUTUBE_HOST_SUFFIXES)


def http(url, headers=None, data=None, timeout=30):
    if not YOUTUBE_ENABLED and is_youtube_host(url):  # 最後の砦: どこから呼ばれても YouTube / googleapis には出ていかない
        raise RuntimeError("YouTube への通信は停止中です: " + url)
    h = {"User-Agent": UA, "Accept-Language": "ja-JP,ja;q=0.9"}
    if "youtube.com" in url:
        h["Cookie"] = "SOCS=CAI; CONSENT=YES+cb"  # 同意画面（EU/データセンター向け）を飛ばす
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf8", "ignore")


def hhmm(t):
    """datetime -> JST の HH:MM。取れないときは今は既存どおり 00:00。"""
    return t.astimezone(JST).strftime("%H:%M") if t else "00:00"


# ---------------- 既存の号（だぶり確認用） ----------------
def seen_urls(exclude_date=None):
    s = set()
    for f in glob.glob(os.path.join(DATA, "2*.json")):
        if exclude_date and os.path.basename(f) == f"{exclude_date}.json":
            continue
        d = json.load(open(f, encoding="utf8"))
        s |= {i["url"] for i in d.get("items", [])}
        if d.get("featured"):
            s.add(d["featured"]["url"])
    return s


# ---------------- X ----------------
def x_error_reason(e):
    """X API のエラー本文から理由（title / type / detail / reason）だけを短く返す。トークンや本文全体は出さない。"""
    try:
        body = e.read().decode("utf8", "replace")
    except Exception:
        return ""
    try:
        d = json.loads(body)
    except Exception:
        return "reason=(本文がJSONでない)"
    if not isinstance(d, dict):  # 配列・文字列・数値・null でも落とさない（落ちると X の収集が止まる）
        return "reason=(本文がJSONでない)"
    try:
        if isinstance(d.get("errors"), list) and d["errors"] and isinstance(d["errors"][0], dict):
            d = {**d["errors"][0], **{k: v for k, v in d.items() if k != "errors"}}
        parts = [f"{k}={str(d[k])[:150]}" for k in ("title", "type", "reason", "detail", "required_enrollment") if d.get(k)]
        return " ".join(parts)[:400]
    except Exception:
        return ""


def collect_x(token, since):
    out = []
    seen_ids = set()
    for q in X_QUERIES[:X_QUERY_LIMIT]:
        p = {"query": q, "max_results": "20", "start_time": since.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "tweet.fields": "created_at,author_id,attachments,public_metrics", "expansions": "author_id,attachments.media_keys",
             "user.fields": "username,name", "media.fields": "url,preview_image_url,type"}
        url = "https://api.twitter.com/2/tweets/search/recent?" + urllib.parse.urlencode(p)
        try:
            d = json.loads(http(url, {"Authorization": f"Bearer {token}"}))
            cost_report.note_x(d)
        except Exception as e:
            log("X search failed:", q, e, x_error_reason(e))
            if getattr(e, "code", None) in (401, 402, 403, 429):
                raise
            continue
        users = {u["id"]: u for u in d.get("includes", {}).get("users", [])}
        media = {m["media_key"]: m for m in d.get("includes", {}).get("media", [])}
        for t in d.get("data", []):  # next_token は使わない
            if t["id"] in seen_ids:  # 検索語が増えたので、別の検索で同じ投稿が出たら1件にする
                continue
            seen_ids.add(t["id"])
            u = users.get(t["author_id"], {})
            name = u.get("username", "")
            thumb = None
            for k in t.get("attachments", {}).get("media_keys", []):
                m = media.get(k, {})
                thumb = m.get("url") or m.get("preview_image_url")
                if thumb:
                    break
            out.append({"source": "x", "url": f"https://x.com/{name}/status/{t['id']}", "handle": name,
                        "published": dt.datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")),
                        "title": "", "text": t.get("text", ""), "thumbnail": thumb})
    return out


# ---------------- YouTube（検索ページを読む：yts.py 相当） ----------------
def _walk(o, key):
    if isinstance(o, dict):
        if key in o:
            yield o[key]
        for v in o.values():
            yield from _walk(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)


def yt_parse_published(s):
    """ISO の公開日時文字列を datetime にする。日付だけなら 00:00 JST（既存どおり）。"""
    if not s:
        return None
    try:
        if "T" in s:
            return dt.datetime.fromisoformat(s)
        t = dt.datetime.fromisoformat(s[:10]).replace(tzinfo=JST)
        return t.replace(hour=0, minute=0)
    except ValueError:
        return None


def yt_has_clock(t):
    """日付だけでなく時刻が付いているか（00:00 JST は時刻なしとみなす）。"""
    return t is not None and not (t.tzinfo is JST and (t.hour, t.minute) == (0, 0))


YT_PLAYER_TIMEOUT = 8  # player は1件8秒まで
YT_PLAYER_MAX_CALLS = 30  # 1回の収集で player を呼ぶ上限（全部タイムアウトでも約4分）
_PLAYER_CALLS = [0]


def yt_player_published(vid, timeout=YT_PLAYER_TIMEOUT):
    """watch ページから取れないとき、player API の microformat から公開日時を取る。
    上限を超えたら呼ばない。想定外の応答は (None, "") を返し、例外を外に出さない。"""
    if not vid or _PLAYER_CALLS[0] >= YT_PLAYER_MAX_CALLS:
        return None, ""
    _PLAYER_CALLS[0] += 1
    timeout = min(timeout, YT_PLAYER_TIMEOUT)
    payload = json.dumps({
        "context": {"client": {"clientName": "WEB", "clientVersion": "2.20241115.01.00", "hl": "ja", "gl": "JP"}},
        "videoId": vid,
    }).encode()
    try:
        h = http(
            "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
            headers={"Content-Type": "application/json"},
            data=payload,
            timeout=timeout,
        )
    except Exception as e:
        log("YouTube player failed:", vid, e)
        return None, ""
    try:
        d = json.loads(h)
        mf = (d.get("microformat") or {}).get("playerMicroformatRenderer") or {}
        s = mf.get("publishDate") or mf.get("uploadDate") or ""
        desc = (d.get("videoDetails") or {}).get("shortDescription") or ""
        if not desc:
            desc = ((mf.get("description") or {}).get("simpleText") or "")
        return yt_parse_published(s), str(desc)
    except Exception as e:
        log("YouTube player parse failed:", vid, type(e).__name__, e)
        return None, ""


def yt_published(vid, timeout=30):
    t, desc = None, ""
    try:
        h = http(f"https://www.youtube.com/watch?v={vid}&hl=ja&gl=JP", timeout=timeout)
    except Exception as e:
        log("YouTube watch failed:", vid, e)
        h = ""
    if h:
        m = re.search(r'"(?:publishDate|uploadDate)":"([^"]+)"', h)
        dm = re.search(r'<meta name="description" content="([^"]*)"', h)
        desc = html.unescape(dm.group(1)) if dm else ""
        if m:
            t = yt_parse_published(m.group(1))
    if not yt_has_clock(t):
        pt, pdesc = yt_player_published(vid, timeout=timeout)
        if pt is not None:
            return pt, desc or pdesc
    return t, desc


_FEEDS = {}


def yt_feed_published(channel_id, vid, timeout=30, refresh=False):
    """チャンネルの RSS から公開日時を取る（watch ページが読めないときの代わり）。"""
    if not channel_id:
        return None
    if refresh or channel_id not in _FEEDS:
        try:
            _FEEDS[channel_id] = http(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}", timeout=timeout)
        except Exception as e:
            log("YouTube feed failed:", channel_id, e)
            _FEEDS[channel_id] = ""
    m = re.search(r"<yt:videoId>" + re.escape(vid) + r"</yt:videoId>.*?<published>([^<]+)</published>", _FEEDS[channel_id], re.S)
    if not m:
        return None
    try:
        return dt.datetime.fromisoformat(m.group(1))
    except ValueError:
        return None


def yt_relative(text, now=None):
    """検索結果の「3日前」「2 weeks ago」などから公開日時のめやすを出す（ほかで取れないときだけ）。"""
    now = now or dt.datetime.now(JST)
    m = re.search(r"(\d+)\s*(分|時間|日|週間|か月|ヶ月|年|minute|hour|day|week|month|year)", text or "")
    if not m:
        return None
    n, u = int(m.group(1)), m.group(2)
    if u in ("分", "minute"):
        return now - dt.timedelta(minutes=n)
    if u in ("時間", "hour"):
        return now - dt.timedelta(hours=n)
    days = {"日": 1, "day": 1, "週間": 7, "week": 7, "か月": 30, "ヶ月": 30, "month": 30, "年": 365, "year": 365}[u] * n
    d = (now - dt.timedelta(days=days)).date()
    return dt.datetime(d.year, d.month, d.day, tzinfo=JST)  # 時刻なし -> 00:00（既存どおり）


YT_REFETCH_TIMEOUT = 8  # 公開日の取り直しは1回だけ。日次の延長を抑える


def yt_video_id(url):
    m = re.search(r"[?&]v=([^&]+)", url or "")
    return m.group(1) if m else None


def yt_refetch_published(vid, channel_id=None, timeout=YT_REFETCH_TIMEOUT, refresh_feed=True):
    """公開日が空のとき、watch / player API / チャンネル RSS をもう一度だけ取り直す。"""
    if not vid:
        return None
    pub, _desc = yt_published(vid, timeout=timeout)
    if pub is not None and pub.tzinfo is JST and (pub.hour, pub.minute) == (0, 0):
        pub = None  # 日付だけで時刻が無い -> RSS で本当の時刻を探す（初回と同じ）
    if pub is None:
        pub = yt_feed_published(channel_id, vid, timeout=timeout, refresh=refresh_feed)
    return pub


def refill_youtube_dates(cands, timeout=YT_REFETCH_TIMEOUT, seen=None):
    """published が空の YouTube 候補だけ、公開日を1回取り直す。seen の URL は対象外。新しさの絞り込みは変えない。
    YOUTUBE_ENABLED が False の間は何もしない（通信しない）。"""
    if not YOUTUBE_ENABLED:
        return 0
    recovered = 0
    still_missing = 0
    refreshed_feeds = set()
    seen = seen or set()
    for c in cands:
        if c.get("source") != "youtube" or c.get("published"):
            continue
        if c.get("url") in seen:
            continue
        vid = yt_video_id(c.get("url", ""))
        cid = c.get("channel_id") or ""
        refresh = bool(cid) and cid not in refreshed_feeds
        try:
            pub = yt_refetch_published(vid, cid, timeout=timeout, refresh_feed=refresh)
        except Exception as e:
            log("YouTube date refetch failed:", c.get("url"), type(e).__name__, e)
            pub = None
        if cid:
            refreshed_feeds.add(cid)
        if pub is not None:
            c["published"] = pub
            recovered += 1
        else:
            still_missing += 1
    log("YouTube date refetch: recovered", recovered, "still missing", still_missing)
    return recovered


# ---------------- YouTube Data API v3（キーがあればこちら。検索 search.list + 日付 videos.list） ----------------
YT_API = "https://www.googleapis.com/youtube/v3/"
YT_API_SEARCH_UNITS = 100  # search.list 1回
YT_API_VIDEOS_UNITS = 1  # videos.list 1回（id は50件まで）
YT_API_DAILY_BUDGET = 5000  # 無料枠 10,000/日の半分
YT_API_RUN_LIMIT = 500  # 1回の収集で使ってよい上限。定時2回＋手動の dry_run 8回でも 5,000 に収まる
YT_API_MAX_RESULTS = 15  # 1検索あたり（旧経路の vr[:15] と同じ）
YT_API_TIMEOUT = 20
YT_STATS = {}  # ログ・Zero source の理由用


class YtApiError(Exception):
    def __init__(self, method, status, reason):
        super().__init__(f"{method} HTTP {status} reason={reason}")
        self.method, self.status, self.reason = method, status, reason


def yt_api_cost(n_queries, n_ids):
    """検索語の数×100 + videos.list の回数（50件ごとに1回）。"""
    return n_queries * YT_API_SEARCH_UNITS + math.ceil(n_ids / 50) * YT_API_VIDEOS_UNITS


def yt_api_get(method, params, key):
    """API を1回呼ぶ。失敗は YtApiError（HTTP ステータスと API のエラー理由）にする。キーはログに出さない。"""
    url = YT_API + method + "?" + urllib.parse.urlencode(dict(params, key=key))
    try:
        return json.loads(http(url, headers={"Accept": "application/json"}, timeout=YT_API_TIMEOUT))
    except urllib.error.HTTPError as e:
        reason = ""
        try:
            err = json.loads(e.read().decode("utf8", "ignore")).get("error", {})
            reason = ((err.get("errors") or [{}])[0].get("reason")) or err.get("status") or ""
        except Exception:
            pass
        raise YtApiError(method, e.code, reason or "unknown") from None
    except urllib.error.URLError as e:
        raise YtApiError(method, "-", f"URLError {e.reason}") from None
    except (ValueError, TimeoutError, OSError) as e:
        raise YtApiError(method, "-", f"{type(e).__name__} {e}") from None


def yt_api_thumb(sn, vid):
    th = sn.get("thumbnails") or {}
    for k in ("high", "medium", "standard", "default"):
        u = (th.get(k) or {}).get("url")
        if u:
            return u
    return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"


def collect_youtube_api(queries, key, today, limit=YT_API_RUN_LIMIT):
    """search.list で動画 id を集め、videos.list で公開日時（publishedAt）・説明・サムネを付ける。
    使う units は limit を超えない（超えそうなら呼ぶ前に止める）。失敗は YtApiError を投げる。"""
    st = YT_STATS
    st.update(mode="api", searches=0, items=0, with_date=0, units=0, error="")
    after = dt.datetime.combine(today - dt.timedelta(days=WINDOW_DAYS), dt.time(), JST).astimezone(dt.timezone.utc)
    ids, chan = [], {}
    for q in queries:
        if st["units"] + YT_API_SEARCH_UNITS + YT_API_VIDEOS_UNITS > limit:  # 日付を取る1回分は残す
            log("YouTube API: units の上限で検索を止めます", q, "used", st["units"], "limit", limit)
            st["error"] = st["error"] or "unit_limit"
            break
        st["units"] += YT_API_SEARCH_UNITS
        st["searches"] += 1
        d = yt_api_get("search", {"part": "snippet", "type": "video", "q": q, "regionCode": "JP", "relevanceLanguage": "ja",
                                  "order": "date", "publishedAfter": after.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                  "maxResults": YT_API_MAX_RESULTS}, key)
        got = [((i.get("id") or {}).get("videoId"), i.get("snippet") or {}) for i in d.get("items", [])]
        log("YT search(api)", q, "results", len(got))
        for vid, sn in got:
            if vid and vid not in chan:
                ids.append(vid); chan[vid] = sn
    out = []
    for k in range(0, len(ids), 50):
        if st["units"] + YT_API_VIDEOS_UNITS > limit:
            log("YouTube API: units の上限で日付取得を止めます", "used", st["units"], "limit", limit)
            st["error"] = st["error"] or "unit_limit"
            break
        st["units"] += YT_API_VIDEOS_UNITS
        chunk = ids[k:k + 50]
        d = yt_api_get("videos", {"part": "snippet", "id": ",".join(chunk)}, key)
        by_id = {v.get("id"): v.get("snippet") or {} for v in d.get("items", [])}
        for vid in chunk:
            sn = by_id.get(vid) or chan[vid]  # 消えた動画は search の snippet で（日付は search の publishedAt）
            pub = None
            s = sn.get("publishedAt") or ""
            if s:
                try:
                    pub = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
                except ValueError:
                    pub = None
            out.append({"source": "youtube", "url": f"https://www.youtube.com/watch?v={vid}",
                        "handle": html.unescape(sn.get("channelTitle", "")), "published": pub,
                        "title": html.unescape(sn.get("title", "")), "text": html.unescape(sn.get("description", ""))[:800],
                        "thumbnail": yt_api_thumb(sn, vid), "channel_id": sn.get("channelId", "")})
    st["items"] = len(out)
    st["with_date"] = sum(1 for c in out if c["published"])
    return out


def collect_youtube(date=None, key=None):
    """キーがあれば API、無いか API が失敗したら今までの検索ページ読み（理由をログに出す）。
    YOUTUBE_ENABLED が False の間は、キーの有無にかかわらず何もせず空を返す（通信しない・エラーも警告も出さない）。"""
    if not YOUTUBE_ENABLED:
        YT_STATS.clear()
        YT_STATS.update(mode="stopped", reason="YOUTUBE_ENABLED=False")
        log(YOUTUBE_STOPPED_LOG)
        return []
    today = date if date is not None else dt.datetime.now(JST).date()
    queries = yt_queries_for_date(today)
    log("YT queries:", *queries)
    key = os.environ.get("YOUTUBE_API_KEY") if key is None else key
    YT_STATS.clear()
    if not key:
        log("YouTube: YOUTUBE_API_KEY なし -> 旧経路（検索ページ）")
        out = collect_youtube_scrape(queries)
        YT_STATS.update(mode="scrape", reason="YOUTUBE_API_KEY なし")
        return out
    try:
        out = collect_youtube_api(queries, key, today)
    except Exception as e:  # IncompleteRead など想定外の失敗でも、その日の収集を落とさず旧経路に戻す
        msg = str(e) if isinstance(e, YtApiError) else f"{type(e).__name__} {e}"
        msg = msg.replace(key, "***")  # 念のためキーはログに出さない
        YT_STATS.update(error=msg)
        log("YouTube API failed:", msg, "| searches", YT_STATS.get("searches", 0), "units", YT_STATS.get("units", 0),
            "-> 旧経路（検索ページ）")
        out = collect_youtube_scrape(queries)
        YT_STATS.update(mode="scrape", reason=f"API 失敗 {msg}")
        return out
    log("YouTube API: searches", YT_STATS["searches"], "items", YT_STATS["items"], "with date", YT_STATS["with_date"],
        "units", YT_STATS["units"], f"(1回の上限 {YT_API_RUN_LIMIT} / 1日の目安 {YT_API_DAILY_BUDGET})",
        *(["stopped", YT_STATS["error"]] if YT_STATS["error"] else []))
    return out


def collect_youtube_scrape(queries):
    """旧経路: 検索ページを読み、watch / player / RSS / 相対表示で日付を取る。"""
    out, seen = [], set()
    for q in queries:
        h = ""
        for _ in range(2):  # ytInitialData が無い応答（ボット確認など）はもう1回だけ
            try:
                h = http("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q) + "&sp=CAI%3D&hl=ja&gl=JP")
            except Exception as e:
                log("YouTube search failed:", q, e)
            if "ytInitialData" in h:
                break
        try:
            log("YT search", q, "bytes", len(h), "consent" if "consent." in h[:5000] else "", "has_data", "ytInitialData" in h)
            d = json.loads(re.search(r"var ytInitialData = (\{.*?\});</script>", h).group(1))
        except Exception as e:
            log("YouTube search failed:", q, e)
            continue
        vr = list(_walk(d, "videoRenderer"))
        log("YT renderers", q, len(vr), "lockups", len(list(_walk(d, "lockupViewModel"))))
        for v in vr[:15]:
            vid = v.get("videoId")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            owner = (v.get("ownerText", {}).get("runs") or [{}])[0]
            ch = owner.get("text", "")
            cid = owner.get("navigationEndpoint", {}).get("browseEndpoint", {}).get("browseId", "")
            title = "".join(r.get("text", "") for r in v.get("title", {}).get("runs", []))
            try:
                pub, desc = yt_published(vid)
            except Exception as e:
                log("YouTube date failed:", vid, type(e).__name__, e)
                pub, desc = None, ""
            if not desc:
                desc = "".join(r.get("text", "") for r in (v.get("detailedMetadataSnippets") or [{}])[0].get("snippetText", {}).get("runs", []))
            if pub is not None and pub.tzinfo is JST and (pub.hour, pub.minute) == (0, 0):
                pub = None  # 日付だけで時刻が無い -> RSS で本当の時刻を探す
            if pub is None:
                pub = yt_feed_published(cid, vid)
            if pub is None:
                pub = yt_relative(v.get("publishedTimeText", {}).get("simpleText", ""))
                if pub is not None and (pub.hour, pub.minute) == (0, 0):
                    pub = None  # 時刻が分からない動画は載せない（00:00 を出さない）
            out.append({"source": "youtube", "url": f"https://www.youtube.com/watch?v={vid}", "handle": ch, "published": pub,
                        "title": title, "text": desc[:800], "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        "channel_id": cid})
    log("YouTube candidates:", len(out), "with date:", sum(1 for c in out if c["published"]))
    YT_STATS.update(searches=len(queries), items=len(out), with_date=sum(1 for c in out if c["published"]), units=0)
    return out


# ---------------- Web（note の検索だけ。PR TIMES の検索ページは 2026-12-14 シゲッティの指示でやめた） ----------------
def collect_web():
    out, seen = [], set()
    for q in WEB_QUERIES:
        try:
            d = json.loads(http("https://note.com/api/v3/searches?" + urllib.parse.urlencode({"context": "note", "q": q, "size": 10, "sort": "new"})))
            notes = d["data"]["notes"]["contents"]
        except Exception as e:
            log("note search failed:", q, e)
            notes = []
        for n in notes:
            u = n.get("user", {})
            url = f"https://note.com/{u.get('urlname')}/n/{n.get('key')}"
            if url in seen or not n.get("publish_at"):
                continue
            seen.add(url)
            out.append({"source": "web", "url": url, "handle": u.get("nickname") or u.get("urlname"),
                        "published": dt.datetime.fromisoformat(n["publish_at"]), "title": n.get("name", ""),
                        "text": (n.get("description") or n.get("body") or "")[:800], "thumbnail": n.get("eyecatch")})
    WEB_STATS["fetched"] = len(out)
    log("Web fetched:", len(out))
    return out


# ---------------- OpenAI 判定 ----------------
PROMPT = """あなたは「AI社員」ニュースまとめサイトの編集者です。次の投稿・動画・記事について JSON で答えてください。
- is_ai_employee: 会社の仕事をAIに任せる「AI社員・AIエージェントを業務で働かせる」話なら true（一般的なAIニュースや宣伝だけは false）
- category: "事例"（導入・運用の実例や調査）/"ツール"（製品・サービス・発表）/"作り方"（作り方・手順・使い方）のどれか
- 製品や機能の紹介ではなく、実際に使った結果（何がどう変わったか）が書かれている投稿は、ツールではなく事例にする。
- headline: 日本語の見出し 60字以内。何が起きたかを具体的に、煽らない
- summary: 日本語の要約 1〜2文・120字以内。本文に無いことは書かない
- 「〜が紹介されています」「〜が期待されます」「詳細は記載されていません」「〜と述べられています／語られています／示されています」のような言い回しは使わず、何が起きたか、何が公開・変更されたか、何ができるかを具体的に書く
- topic_key: 何の話題かを表す短いキー。英小文字・数字・ハイフンだけで、会社名か製品名＋出来事を2〜4語にする（例 "openai-dots"、"layerx-shaping-agent"）。同じ製品・発表・出来事の話は、別の人の投稿でも同じキーにする。決められなければ空文字
返す形: {"is_ai_employee": bool, "category": str, "headline": str, "summary": str, "topic_key": str}"""


OPENAI = {"use": None}  # 4xx で予備モデルに切り替えたら、その実行の残りは予備モデルで呼ぶ


def openai_fallback_model():
    return os.environ.get("OPENAI_FALLBACK_MODEL") or FALLBACK_MODEL


def openai_body(model, messages):
    """推論モデル（gpt-5/6, o1/o3/o4 など）は temperature を受け付けないので送らず、reasoning_effort=none にする。"""
    b = {"model": model, "response_format": {"type": "json_object"}}
    if re.match(r"(gpt-[5-9]|o\d)", model):
        b["reasoning_effort"] = "none"
    else:
        b["temperature"] = 0.2
    b["messages"] = messages
    return json.dumps(b).encode()


def mask_secret(t, key):
    t = t.replace(key, "***") if key else t
    return re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "sk-***", t)


# ---------------- 話題キー（#19 号の中の同じ話題を1件にする） ----------------
TOPIC_ALIASES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topic_aliases.json")
TOPIC_KEY_MAX = 60
TOPIC_KEY_EMPTY = {"", "none", "null", "n-a", "na", "unknown", "other", "misc", "general", "ai", "なし", "不明", "その他"}  # 決められなかった印。重複扱いにしない
SOURCE_RANK = {"web": 2, "youtube": 1, "x": 0}  # 具体さが同じなら、発表元に近い順


def normalize_topic_key(raw):
    """NFKC・小文字・記号をハイフンに・前後のハイフンを除く。空・汎用語は None（=重複扱いにしない）。"""
    if not isinstance(raw, str):
        return None
    k = re.sub(r"[\W_]+", "-", unicodedata.normalize("NFKC", raw).lower().strip()).strip("-ー")[:TOPIC_KEY_MAX].strip("-ー")
    return None if k in TOPIC_KEY_EMPTY else k


def load_topic_aliases(path=None):
    """{別名: 正式キー}。ファイルが無い・壊れていても収集は止めない（別名なしで動く）。"""
    try:
        with open(path or TOPIC_ALIASES_PATH, encoding="utf8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):  # 一番上が配列などでも止めない
        return {}
    out = {}
    for canon, names in raw.items():
        c = normalize_topic_key(canon)
        if c and isinstance(names, list):
            out.update({a: c for a in (normalize_topic_key(n) for n in names) if a})
    return out


def canonical_topic_key(raw, aliases=None):
    k = normalize_topic_key(raw)
    return (aliases if aliases is not None else load_topic_aliases()).get(k, k) if k else None


def specificity_key(c):
    """同じ話題の中で「最も具体的な1件」を選ぶ並べ替えキー（大きいほど具体的）。モデルの点数は使わない（決まった入力なら同じ結果）。
    ① 見出し・要約に出てくる数字の数（件数・金額・日付など、確かめられる事実が多い）
    ② 発表元に近い出どころ（web > youtube > x）
    ③ 要約の長さ
    ④ 公開が新しい
    ⑤ URL（同点でも毎回同じ結果にするため）"""
    text = unicodedata.normalize("NFKC", f"{c.get('headline', '')} {c.get('summary', '')}")
    return (len(re.findall(r"\d+(?:\.\d+)?", text)), SOURCE_RANK.get(c.get("source"), 0), len(c.get("summary", "")),
            c["published"], c["url"])


# 話題キーの「近いキー」をそろえる（#19 追加）。モデルは候補を1件ずつ見るので、同じ製品でも出来事の語がずれる（claude-duet-ga / anthropic-claude-duet-email）。
KEY_STOP_TOKENS = {"anthropic", "openai", "google", "microsoft", "meta", "amazon", "apple", "ai", "agent", "agents", "launch", "release", "released",
                   "update", "ga", "general", "availability", "new", "feature", "features", "announcement", "global", "expansion", "rollout",
                   "news", "the", "of", "for", "and", "to", "in", "on", "with"}  # どこにでも出る語。ここは慎重に最小限（製品名・新しい会社名は足さない）
# 言い換えを1語にそろえる（#19 追加2：nec-ai-employees / nec-ai-employee-center / nec-ai-workforce が別の話になっていた）。
# 「AI社員」の言い換えだけ。製品名や出来事の語は足さない（足すと別の話までまとまる）。
KEY_SYNONYMS = {"employee": "employee", "employees": "employee", "workforce": "employee", "staff": "employee", "worker": "employee", "workers": "employee",
                "colleague": "employee", "colleagues": "employee"}
KEY_BROAD_PRODUCTS = {frozenset({"claude", "code"}), frozenset({"chatgpt"}), frozenset({"gemini"}), frozenset({"claude"}), frozenset({"gpt"})}  # 毎日別の話が出る大きな製品は、近いキーでまとめない


# キー無しの仮のキーから外す「大きな製品名」の語（#121 ナオのレビュー NG）。KEY_BROAD_PRODUCTS の語に、毎日別の話が出る製品名を足す。
# 製品名だけ・製品名＋汎用語だけの仮のキーは、その話だけの語が無いので付けない（同じ製品の別の話を消さないため）。
BROAD_PRODUCT_TOKENS = frozenset().union(*KEY_BROAD_PRODUCTS) | {"grok", "bot", "grokbot", "duet", "muse", "copilot", "codex", "dots", "dot", "assistants", "llama"}


def normalize_key_token(t):
    """言い換えは1語に、複数形は単数に（ss・us・is・as・os で終わる語と、短い語は触らない）。"""
    if t in KEY_SYNONYMS:
        return KEY_SYNONYMS[t]
    if len(t) >= 5 and t.endswith("s") and not t.endswith(("ss", "us", "is", "as", "os")):
        return t[:-1]
    return t


def key_product_tokens(k):
    toks = (normalize_key_token(t) for t in (k or "").split("-") if t)
    return frozenset(t for t in toks if t and t not in KEY_STOP_TOKENS)


def unify_similar_keys(cands):
    """会社名・汎用語を除き、言い換え・複数形をそろえた「中心の語」で近いキーをそろえる（#19 追加の直し、ナオのレビュー反映）。
    同じ話題とみなすのは、片方の中心の語がもう片方に全部含まれ（部分集合）、小さい方が2語以上のときだけ。
    両側に違う語があるとき（grok-bot-canva と grok-bot-voice、gemini-3-pro と gemini-3-flash）はそろえない。
    つなぎ合わせはしない：各キーは、まとまりの代表（いちばん短いキー）とだけ比べる。
    小さい方が大きな製品（KEY_BROAD_PRODUCTS）だけのときは、そろえない。キー無しは、ここでは触らない（attach_keyless で扱う）。
    キーは中心の語の少ない順・同じなら短い順・辞書順に処理するので、候補の並びが変わっても結果は同じ。
    戻り値: {代表キー: そのまとまりの全キー}（キー無しの項目を付けるときに使う）。"""
    keys = sorted({c["topic_key"] for c in cands if c.get("topic_key")}, key=lambda k: (len(key_product_tokens(k)), len(k), k))
    reps = []  # まとまりの代表（少ない順に増える）
    canon = {}
    for k in keys:
        tk = key_product_tokens(k)
        canon[k] = k
        for rep in reps:
            rt = key_product_tokens(rep)
            small = tk if len(tk) <= len(rt) else rt
            if len(small) >= 2 and (tk <= rt or rt <= tk) and small not in KEY_BROAD_PRODUCTS:
                canon[k] = rep
                break
        if canon[k] == k:
            reps.append(k)
    for c in cands:
        if c.get("topic_key"):
            c["topic_key"] = canon[c["topic_key"]]
    return reps


# キー無しの項目（モデルが topic_key を返さなかった）は、見出しから仮のキー（語の集合）を作って、同じルールで比べる。公開データには出さない。
EMPLOYEE_WORD_RE = re.compile(r"(?:ai|デジタル)\s*(?:社員|従業員|職員|スタッフ|人材)")
COUNT_RE = re.compile(r"(\d[\d,]*)\s*(?:体|人|社|件|台|%)")


def text_tokens(text):
    """文章から仮のキーの語を取る：英字の語（会社名・製品名。汎用語と2文字以下は除く）、「AI社員」の言い換え、数字+単位（2桁以上）。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    toks = {"employee"} if EMPLOYEE_WORD_RE.search(t) else set()
    toks |= {normalize_key_token(w) for w in re.findall(r"[a-z][a-z0-9]+", t) if len(w) > 2}
    toks |= {"n" + n.replace(",", "") for n in COUNT_RE.findall(t) if len(n.replace(",", "")) >= 2}
    return frozenset(x for x in toks if x not in KEY_STOP_TOKENS)


def provisional_ok(toks):
    """仮のキーを比べてよいか：2語以上、かつ会社名・製品名の英字の語が1つ以上（または数字が2つ以上）。「AI社員」だけ・数字1つだけでは比べない。"""
    nums = sum(1 for x in toks if re.fullmatch(r"n\d+", x))
    entities = [x for x in toks if x != "employee" and not re.fullmatch(r"n\d+", x)]
    if not (len(toks) >= 2 and (bool(entities) or nums >= 2) and toks not in KEY_BROAD_PRODUCTS):
        return False
    # 大きな製品名の語を外した残りでも同じ条件を満たすこと（例 {grok, bot} は残りが無く、付けない）
    rest = toks - BROAD_PRODUCT_TOKENS
    if rest == toks:
        return True
    rnums = sum(1 for x in rest if re.fullmatch(r"n\d+", x))
    rentities = [x for x in rest if x != "employee" and not re.fullmatch(r"n\d+", x)]
    return len(rest) >= 2 and (bool(rentities) or rnums >= 2)


def attach_keyless(cands, reps):
    """キー無し・空の候補を、同じ話題のまとまりに付ける（キーが付くので、あとは同じ「1話題1件」になる）。
    仮のキーの語が、まとまりの語（代表のキーと、まとまりの各項目の見出し・要約の語）に全部含まれるときだけ付ける。
    どのまとまりにも付かない・2つ以上に当てはまる（どちらか決められない）ときは、そのまま残す。キー有りの項目の語は増やさない（つなぎ合わせない）。"""
    vocab = {}
    for c in cands:
        k = c.get("topic_key")
        if k:
            vocab.setdefault(k, set(key_product_tokens(k))).update(text_tokens(f"{c.get('headline', '')} {c.get('summary', '')}"))
    for c in sorted((c for c in cands if not c.get("topic_key")), key=lambda c: c["url"]):
        toks = text_tokens(c.get("headline", ""))
        if not provisional_ok(toks):
            continue
        hits = [k for k in sorted(vocab) if toks <= vocab[k]]
        if len(hits) == 1:
            c["topic_key"] = hits[0]
    return cands


def dedup_topics(cands):
    """話題キーごとに最も具体的な1件だけ残す（並びは元のまま）。topic_key が無い・空の候補は、必ず残す。
    戻り値: (残した候補, 除いた候補)"""
    attach_keyless(cands, unify_similar_keys(cands))
    best = {}
    for c in cands:
        k = c.get("topic_key")
        if k and (k not in best or specificity_key(c) > specificity_key(best[k])):
            best[k] = c
    keep = [not c.get("topic_key") or best[c["topic_key"]] is c for c in cands]
    return [c for c, k in zip(cands, keep) if k], [c for c, k in zip(cands, keep) if not k]


def apply_judgement(c, j, aliases=None):
    """判定結果を候補に載せる。topic_key が無くても候補は落とさない。"""
    c.update(category=j["category"], headline=j["headline"].strip(), summary=j["summary"].strip(),
             topic_key=canonical_topic_key(j.get("topic_key"), aliases))


def classify(c, key, model):
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": json.dumps({"source": c["source"], "author": c["handle"], "title": c["title"],
                                                        "text": c["text"][:1500], "url": c["url"]}, ensure_ascii=False)}]
    def call(m):
        r = json.loads(http("https://api.openai.com/v1/chat/completions",
                            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, data=openai_body(m, messages), timeout=60))
        cost_report.note_openai(m, r)
        return r
    use, fb = OPENAI["use"] or model, openai_fallback_model()
    try:
        r = call(use)
    except urllib.error.HTTPError as e:
        if not (400 <= e.code < 500) or use == fb:
            raise
        try:
            body = e.read().decode("utf8", "ignore")
        except Exception:
            body = ""
        log(f"OpenAI error model={use} status={e.code} body={mask_secret(body, key)[:300]!r}")
        log(f"OpenAI model fallback: {use} -> {fb}")
        OPENAI["use"] = fb
        r = call(fb)
    j = json.loads(r["choices"][0]["message"]["content"])
    if j.get("category") not in CATS or not j.get("headline") or not j.get("summary"):
        return None
    return j


# 要約の決まり文句（PBI 2）。号の JSON を数えるときと同じ 4 種。
BOILERPLATE_PATTERNS = [
    r"紹介(され|し)て(い|お)",
    r"期待され",
    r"記載(されていない|されていません|はない|はありません|がない)|詳細(は|が)[^。]{0,12}(ない|ません)",
    r"(述べら|語ら|言及さ|指摘さ|説明さ|解説さ|示さ)れて(い|お)",
]
REWRITE_PROMPT = """次の要約だけを書き直して JSON で返してください。
- 「〜が紹介されています」「〜が期待されます」「詳細は記載されていません」「〜と述べられています／語られています／示されています」のような言い回しは使わない
- 何が起きたか、何が公開・変更されたか、何ができるかを具体的に書く
- 日本語の要約 1〜2文・120字以内。本文に無いことは書かない
返す形: {"summary": str}"""


def count_boilerplate(text):
    """要約に当たった決まり文句の種類数（0〜4）を返す。"""
    return sum(1 for p in BOILERPLATE_PATTERNS if re.search(p, text or ""))


def rewrite_summary(c, summary, key, model):
    """決まり文句のある要約を、同じモデルでもう1回だけ書き直す。失敗時は例外をそのまま出す。
    本文は classify と同じ openai_body で作る。OPENAI["use"] があればそれを使う（書き直し側で予備モデルへは切り替えない）。"""
    messages = [{"role": "system", "content": REWRITE_PROMPT},
                {"role": "user", "content": json.dumps({
                    "source": c.get("source"), "author": c.get("handle"),
                    "title": c.get("title") or c.get("headline") or "",
                    "text": (c.get("text") or "")[:1500], "url": c.get("url"),
                    "headline": c.get("headline") or "", "summary": summary,
                }, ensure_ascii=False)}]
    r = json.loads(http("https://api.openai.com/v1/chat/completions",
                        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                        data=openai_body(OPENAI["use"] or model, messages), timeout=60))
    cost_report.note_openai(OPENAI["use"] or model, r)
    j = json.loads(r["choices"][0]["message"]["content"])
    return (j.get("summary") or "").strip()


def polish_summary(c, summary, key, model):
    """当たっていたら1回だけ書き直す。条件を満たさなければ元の要約のまま。例外でも収集は止めない。"""
    summary = (summary or "").strip()
    n = count_boilerplate(summary)
    if n == 0:
        return summary
    try:
        new = rewrite_summary(c, summary, key, model)
        if new and len(new) <= 120 and count_boilerplate(new) < n:
            return new
    except Exception as e:
        log("summary rewrite failed:", c.get("url"), type(e).__name__, e)
    return summary


def polish_issue_summaries(featured, items, by_url, key, model):
    """特集と目次の要約だけを書き直す（1号あたり最大で約21回）。残った件数をログに出す。"""
    remaining = 0

    def one(item):
        nonlocal remaining
        if not item:
            return
        src = by_url.get(item.get("url"), item)
        item["summary"] = polish_summary(src, item.get("summary", ""), key, model)
        n = count_boilerplate(item.get("summary", ""))
        if n:
            log(f"[summary-boilerplate] remaining={n}")
            remaining += 1

    one(featured)
    for it in items or []:
        one(it)
    log(f"[summary-boilerplate] issue total={remaining}")
    return remaining


# ---------------- 選ぶ・組み立てる ----------------
def thumb_ok(t):
    return bool(t) and "pbs.twimg.com/card_img" not in t


def to_item(c):
    return {"time": hhmm(c["published"]), "headline": c["headline"], "summary": c["summary"], "handle": c["handle"],
            "category": c["category"], "url": c["url"], "source": c["source"],
            "thumbnail": c["thumbnail"] if thumb_ok(c.get("thumbnail")) else fallback_thumb(c["url"])}


def select(cands, no_x):
    """cands は判定済み（is_ai_employee=True）・新しい順。featured 1件 + items 20件を選ぶ。
    同じ話題（topic_key）は先に1件にそろえる。除いた分は、残りの候補から埋まる。それでも足りない日だけ、除いた候補を具体的な順に戻す（号は止めない）。"""
    log("Topic keys:", [(c["source"], c["url"].rsplit("/", 1)[-1][:24], c.get("topic_key")) for c in cands])  # 調べやすいよう、判定を通った全候補のキーを出す
    cands, dropped = dedup_topics(cands)
    if dropped:
        log("Topic dedup: dropped", len(dropped), "keys", sorted({c["topic_key"] for c in dropped}))
    used_handles, used_urls = set(), set()
    pick = {s: [] for s in SRCS}
    target = dict(TARGET)
    if no_x:
        target = {"x": 0, "youtube": 0, "web": 0}
    def ok(c):
        if c["url"] in used_urls:
            return False
        if c["source"] in ("x", "youtube") and (c["source"], c["handle"]) in used_handles:
            return False
        return True
    def take(c):
        used_urls.add(c["url"]); used_handles.add((c["source"], c["handle"])); pick[c["source"]].append(c)
    # 特集は Web を優先。ただし判定を通った Web が1件だけで、ほかの出どころがある日は、
    # 目次に Web を残すため特集には Web 以外（いちばん新しいもの）を使う。
    webs = [c for c in cands if c["source"] == "web"]
    others = [c for c in cands if c["source"] != "web" and not (no_x and c["source"] == "x")]
    if len(webs) >= 2 or (webs and not others):
        featured = webs[0]
    else:
        featured = others[0] if others else (cands[0] if cands else None)
    if featured:
        used_urls.add(featured["url"])
    for s in SRCS:  # まず目安どおり
        for c in cands:
            if len(pick[s]) >= target[s]:
                break
            if c["source"] == s and ok(c):
                take(c)
    for c in cands:  # 足りない分はほかの出どころで埋める
        if sum(map(len, pick.values())) >= TOTAL:
            break
        if (no_x and c["source"] == "x") or not ok(c):
            continue
        take(c)
    restored = 0
    for c in sorted(dropped, key=specificity_key, reverse=True):  # それでも20件に足りない日だけ、除いた同じ話題を戻す（号を止めない）
        if sum(map(len, pick.values())) >= TOTAL:
            break
        if (no_x and c["source"] == "x") or not ok(c):
            continue
        take(c); restored += 1
    if restored:
        log("Topic dedup: restored", restored, "to keep", TOTAL, "items")
    chosen = [c for s in SRCS for c in pick[s]]
    by_cat = {k: [c for c in chosen if c["category"] == k] for k in CATS}
    items = []
    for k in CATS:  # build.py と同じ並べ方：列の中で x→youtube→web を順に
        q = {s: [to_item(c) for c in by_cat[k] if c["source"] == s] for s in SRCS}
        while any(q.values()):
            for s in SRCS:
                if q[s]:
                    items.append(q[s].pop(0))
    f = None
    if featured:
        f = {k: v for k, v in to_item(featured).items() if k in FEATURED_KEYS}
    return f, items


def build_issue(date, featured, items, no_x):
    d = {"date": date.isoformat(), "featured": featured, "items": items}
    if no_x:
        d["collection"] = "no-x"
    return d


# ---------------- 検証（既存の決まり） ----------------
def validate(d, seen, pub=None, today=None, allow_legacy_featured=False):
    """問題の一覧を返す（空なら OK）。pub は url->公開日(date) の辞書（あれば3か月を確かめる）。
    allow_legacy_featured は保存済みの号だけに使う。新しい号の featured には thumbnail が必須。"""
    errs = []
    keys = list(d)
    if keys[:3] != ["date", "featured", "items"] or any(k not in ("date", "featured", "items", "collection", "cost") for k in keys):
        errs.append(f"top keys {keys}")
    if d.get("collection") not in (None, "no-x"):
        errs.append("collection must be no-x")
    if "cost" in d:  # 任意。その日の X 推定費用（費用レポートが過去の日の分を足すために使う）
        c = d["cost"]
        v = c.get("x_usd") if isinstance(c, dict) else None
        if (not isinstance(c, dict) or list(c) != ["x_usd"] or isinstance(v, bool)
                or not isinstance(v, (int, float)) or v != v or v < 0 or v == float("inf")):
            errs.append(f"bad cost {c}")
    items = d.get("items", [])
    if len(items) != TOTAL:
        errs.append(f"items {len(items)} != {TOTAL}")
    f = d.get("featured")
    if f is not None:
        legacy = allow_legacy_featured and list(f) == LEGACY_FEATURED_KEYS
        if not legacy:
            if list(f) != FEATURED_KEYS:
                errs.append(f"featured keys {list(f)}")
            t = f.get("thumbnail", "")
            if not isinstance(t, str) or not t:
                errs.append(f"bad thumbnail {f.get('url')}")
            else:
                if "card_img" in t:
                    errs.append(f"bad thumbnail {f.get('url')}")
                if t.startswith("/thumb-fallback/") and t != fallback_thumb(f["url"]):
                    errs.append(f"fallback formula {f['url']}")
    for i in items:
        if list(i) != ITEM_KEYS:
            errs.append(f"item keys {list(i)} {i.get('url')}")
        if i.get("category") not in CATS or i.get("source") not in SRCS:
            errs.append(f"bad category/source {i.get('url')}")
        if not re.fullmatch(r"\d\d:\d\d", i.get("time", "")):
            errs.append(f"bad time {i.get('url')}")
        t = i.get("thumbnail", "")
        if not t or "card_img" in t:
            errs.append(f"bad thumbnail {i.get('url')}")
        if t.startswith("/thumb-fallback/") and t != fallback_thumb(i["url"]):
            errs.append(f"fallback formula {i['url']}")
    urls = [i.get("url") for i in items] + ([d["featured"]["url"]] if d.get("featured") else [])
    if len(set(urls)) != len(urls):
        errs.append("duplicate url in issue")
    if set(urls) & seen:
        errs.append(f"overlap with previous issues {sorted(set(urls) & seen)}")
    hc = Counter((i.get("source"), i.get("handle")) for i in items if i.get("source") in ("x", "youtube"))
    errs += [f"same account twice {k}" for k, n in hc.items() if n > 1]
    if d.get("collection") == "no-x" and any(i["source"] == "x" for i in items):
        errs.append("no-x issue has x items")
    if pub and today:
        cut = today - dt.timedelta(days=WINDOW_DAYS)
        errs += [f"out of 3 months {u} {p}" for u, p in pub.items() if u in urls and not (cut <= p <= today)]
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", nargs="+")
    a = ap.parse_args()
    if a.validate:
        bad = 0
        for f in a.validate:
            d = json.load(open(f, encoding="utf8"))
            e = validate(d, seen_urls(exclude_date=d["date"]), allow_legacy_featured=True)
            print(("OK  " if not e else "NG  ") + f, *e[:5], sep="\n    " if e else "")
            bad += bool(e)
        sys.exit(1 if bad else 0)

    today = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(JST).date()
    if YOUTUBE_ENABLED:
        log("YouTube mode:", "api (YOUTUBE_API_KEY あり)" if os.environ.get("YOUTUBE_API_KEY") else "YOUTUBE_API_KEY なし -> 旧経路")
    out = os.path.join(DATA, f"{today}.json")
    if os.path.exists(out):
        log("already exists:", out); return
    key, model = os.environ.get("OPENAI_API_KEY"), os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL
    if not key:
        sys.exit("OPENAI_API_KEY がありません")
    now = dt.datetime.now(JST)
    since = now - dt.timedelta(days=3)
    seen = seen_urls()
    no_x = False
    raw = []
    token = os.environ.get("X_BEARER_TOKEN")
    if token:
        try:
            raw += collect_x(token, since)
        except Exception as e:
            log("X unavailable -> no-x:", e); no_x = True
        if not any(c["source"] == "x" for c in raw):
            no_x = True
    else:
        no_x = True
    raw += collect_youtube(today) + collect_web()
    raw = drop_prtimes(raw)  # url が prtimes.jp の候補は、判定の前に外す
    refill_youtube_dates(raw, seen=seen)  # 公開日の取り直しは seen を外したあとに1回。絞り込みの順は変えない
    cut = today - dt.timedelta(days=WINDOW_DAYS)
    cands, pub = [], {}
    stage_keys = ("fetched", "seen", "no_date", "00:00", "window", "classify_err", "judged_false", "ok")
    stages = {s: dict.fromkeys(stage_keys, 0) for s in ("x", "youtube", "web")}
    drop = stages["web"]
    aliases = load_topic_aliases()
    for c in raw:
        w = True
        drop = stages.setdefault(c["source"], dict.fromkeys(stage_keys, 0))
        drop["fetched"] += 1
        if c["url"] in seen or not c["published"]:
            if w: drop["seen" if c["url"] in seen else "no_date"] += 1
            continue
        if hhmm(c["published"]) == "00:00":
            if w: drop["00:00"] += 1
            continue  # 時刻が分からないものは載せない（PB1 QA「00:00 が無い」）
        p = c["published"].astimezone(JST).date()
        if not (cut <= p <= today):
            if w: drop["window"] += 1
            continue
        try:
            j = classify(c, key, model)
        except Exception as e:
            if w: drop["classify_err"] += 1
            log("classify failed:", c["url"], e); continue
        if not j or not j.get("is_ai_employee"):
            if w: drop["judged_false"] += 1
            continue
        if w: drop["ok"] += 1
        apply_judgement(c, j, aliases)
        cands.append(c); pub[c["url"]] = p
    log(f"OpenAI model used: {OPENAI['use'] or model} (fallback: {'yes' if OPENAI['use'] and OPENAI['use'] != model else 'no'})")
    web_drop = {k: v for k, v in stages["web"].items() if k != "fetched"}
    log("Web stages:", "fetched", WEB_STATS["fetched"], *[f"{k} {v}" for k, v in web_drop.items()])
    for src, st in stages.items():
        if src == "youtube" and not YOUTUBE_ENABLED:
            continue
        log(f"Stages {src}:", st)
    cands.sort(key=lambda c: c["published"], reverse=True)
    featured, items = select(cands, no_x)
    polish_issue_summaries(featured, items, {c["url"]: c for c in cands}, key, model)
    picked_urls = {i["url"] for i in items} | {f["url"] for f in (featured if isinstance(featured, list) else [featured]) if isinstance(f, dict) and f.get("url")}
    log("Picked by source:", dict(Counter(i["source"] for i in items)), "by category:", dict(Counter(i["category"] for i in items)))
    picked_n = Counter(i["source"] for i in items)
    for src in ("x", "youtube", "web"):
        if src == "youtube" and not YOUTUBE_ENABLED:
            continue  # 止めている出どころは「0件」の警告にしない
        if picked_n[src] == 0:
            st = stages.get(src, {})
            yt = f" youtube={YT_STATS}" if src == "youtube" else ""
            log(f"Zero source: {src} reason=" + ("fetch_empty" if not st.get("fetched") else str({k: v for k, v in st.items() if v})) + yt)
    log("Passed but not picked by source:", dict(Counter(c["source"] for c in cands if c["url"] not in picked_urls)))
    d = build_issue(today, featured, items, no_x)
    try:
        d["cost"] = cost_report.cost_record(cost_report.COUNTERS, token)  # 翌日以降の「今月の支出」に使う
    except Exception as e:
        log("[費用] 今日の X 推定費用を号に書けませんでした:", type(e).__name__)
    errs = validate(d, seen, pub, today)
    log("sources", Counter(i["source"] for i in items), "categories", Counter(i["category"] for i in items), "no_x", no_x)
    try:
        cost_report.report(today.isoformat(), token)  # 費用の 1 行。失敗しても収集は止めない
    except Exception as e:
        log("[費用] レポートを出せませんでした:", type(e).__name__)
    if errs:
        log("validation failed:", *errs, sep="\n  "); sys.exit(1)
    if a.dry_run:
        print(json.dumps(d, ensure_ascii=False, indent=2)); return
    with open(out, "w", encoding="utf8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2); f.write("\n")
    print(out)


if __name__ == "__main__":
    main()
