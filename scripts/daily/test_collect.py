"""キー無しのテスト: python3 -m unittest scripts/daily/test_collect.py"""
import datetime as dt, glob, io, json, os, sys, unittest, urllib.error, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
import collect as C
from collections import Counter


def cand(src, n, handle=None, cat="事例", thumb=None):
    u = {"x": f"https://x.com/h{n}/status/{n}", "youtube": f"https://www.youtube.com/watch?v=v{n}", "web": f"https://example.com/{n}"}[src]
    return {"source": src, "url": u, "handle": handle or f"{src}{n}", "category": cat, "headline": f"h{n}", "summary": "s",
            "published": dt.datetime(2026, 10, 20, 8, n % 60, tzinfo=C.JST), "thumbnail": thumb}


class LegacyYoutube:
    """YouTube の中身（API・検索ページ・公開日の取り直し）を確かめる従来のテスト用。スイッチを一時的に True にする（通信はモック）。
    本番は YOUTUBE_ENABLED = False。止まっていることは StopYoutube で確かめる。"""

    def enable_legacy_youtube(self):
        self._legacy = (C.YOUTUBE_ENABLED, C.TARGET)
        C.YOUTUBE_ENABLED, C.TARGET = True, C.TARGET_WITH_YOUTUBE

    def restore_legacy_youtube(self):
        C.YOUTUBE_ENABLED, C.TARGET = self._legacy


class T(LegacyYoutube, unittest.TestCase):
    def setUp(self):
        self.enable_legacy_youtube()  # 過去の号に YouTube が入っていても validate が通ること、YouTube ありの選び方が変わっていないことの確認用
        self.addCleanup(self.restore_legacy_youtube)

    def test_existing_data_valid(self):
        files = sorted(glob.glob(os.path.join(C.DATA, "2*.json")))
        for f in files:
            d = json.load(open(f, encoding="utf8"))
            if not d.get("items") or d["date"] < "2026-10-05":
                continue  # 空の号と、今の決まり（だぶりなし・1アカウント1件・サムネ式）より前の号は対象外
            e = [x for x in C.validate(d, C.seen_urls(exclude_date=d["date"]), allow_legacy_featured=True) if not x.startswith("items ")]
            self.assertEqual(e, [], f)

    def test_yt_relative(self):
        now = dt.datetime(2026, 10, 23, 7, 0, tzinfo=C.JST)
        self.assertEqual(C.yt_relative("3日前", now), dt.datetime(2026, 10, 20, tzinfo=C.JST))
        self.assertEqual(C.yt_relative("2 時間前", now), dt.datetime(2026, 10, 23, 5, 0, tzinfo=C.JST))
        self.assertEqual(C.yt_relative("ストリーム配信: 1 週間前", now).date(), dt.date(2026, 10, 16))
        self.assertIsNone(C.yt_relative("", now))

    def test_yt_feed(self):
        C._FEEDS["UCx"] = "<entry><yt:videoId>abc</yt:videoId><published>2026-10-20T09:00:00+00:00</published></entry>"
        self.assertEqual(C.yt_feed_published("UCx", "abc").astimezone(C.JST).hour, 18)
        self.assertIsNone(C.yt_feed_published("UCx", "zzz"))

    def test_fallback(self):
        u = "https://x.com/DeNAAIshain/status/2112409727141634365"
        self.assertEqual(C.fallback_thumb(u), "/thumb-fallback/0.jpg")

    def test_select_normal(self):
        cs = [cand("web", 0)] + [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 30)] + [cand("web", i) for i in range(30, 40)]
        cs.append(cand("x", 99, handle="x1"))  # 同じアカウント
        cs.append(cand("x", 98, thumb="https://pbs.twimg.com/card_img/1/a.jpg"))
        f, items = C.select(cs, no_x=False)
        d = C.build_issue(dt.date(2026, 10, 22), f, items, False)
        self.assertEqual(C.validate(d, set()), [])
        from collections import Counter
        self.assertEqual(Counter(i["source"] for i in items), {"x": 9, "youtube": 6, "web": 5})
        self.assertNotIn("collection", d)

    def test_select_no_x(self):
        cs = [cand("youtube", i) for i in range(20, 32)] + [cand("web", i) for i in range(30, 45)] + [cand("x", 1)]
        f, items = C.select(cs, no_x=True)
        d = C.build_issue(dt.date(2026, 10, 22), f, items, True)
        self.assertEqual(C.validate(d, set()), [])
        self.assertEqual(d["collection"], "no-x")
        self.assertFalse(any(i["source"] == "x" for i in items))

    def test_overlap_and_window(self):
        cs = [cand("web", 0)] + [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 30)] + [cand("web", i) for i in range(30, 40)]
        f, items = C.select(cs, no_x=False)
        d = C.build_issue(dt.date(2026, 10, 22), f, items, False)
        self.assertTrue(C.validate(d, {items[0]["url"]}))
        self.assertTrue(C.validate(d, set(), {items[0]["url"]: dt.date(2026, 6, 1)}, dt.date(2026, 10, 22)))

    def test_single_web_stays_in_items(self):
        cs = [cand("web", 0)] + [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 30)]
        f, items = C.select(cs, no_x=False)
        d = C.build_issue(dt.date(2026, 10, 22), f, items, False)
        self.assertEqual(C.validate(d, set()), [])
        self.assertNotEqual(f["source"], "web")
        self.assertEqual(sum(1 for i in items if i["source"] == "web"), 1)

    def test_two_webs_featured_web_and_one_in_items(self):
        cs = [cand("web", 0), cand("web", 30)] + [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 30)]
        f, items = C.select(cs, no_x=False)
        self.assertEqual(f["source"], "web")
        self.assertEqual(sum(1 for i in items if i["source"] == "web"), 1)

    def test_only_web_featured_web(self):
        f, items = C.select([cand("web", 0)], no_x=True)
        self.assertEqual(f["source"], "web")

    def test_web_queries_and_no_prtimes_search(self):
        src = open(C.__file__, encoding="utf8").read()
        self.assertNotIn("prtimes.jp/main/action.php", src)  # PR TIMES の検索ページは読まない
        self.assertIn("note.com/api/v3/searches", src)  # note の検索は残す
        self.assertTrue(all("導入" in q or "業務" in q for q in C.WEB_QUERIES))


class StopPrtimes(unittest.TestCase):
    """シゲッティの指示（2026-12-14）: PR TIMES からの記事取得をやめる（通信なし）。"""

    def note_json(self, key):
        return json.dumps({"data": {"notes": {"contents": [
            {"key": key, "name": "note の記事", "publish_at": "2026-12-13T10:00:00+09:00",
             "user": {"urlname": "writer", "nickname": "書き手"}}]}}})

    def test_collect_web_reads_note_only(self):
        urls = []
        orig = C.http

        def fake_http(url, headers=None, data=None, timeout=30):
            urls.append(url)
            if "note.com" in url:
                return self.note_json("n" + str(len(urls)))
            raise AssertionError("note 以外を読みに行った: " + url)
        C.http = fake_http
        try:
            out = C.collect_web()
        finally:
            C.http = orig
        self.assertTrue(urls)
        self.assertTrue(all("note.com/api/v3/searches" in u for u in urls))
        self.assertEqual(len(out), len(C.WEB_QUERIES))
        self.assertTrue(all(c["url"].startswith("https://note.com/") for c in out))

    def test_is_prtimes_url(self):
        for u in ("https://prtimes.jp/main/html/rd/p/000000001.000000001.html", "http://www.prtimes.jp/x",
                  "https://PRTIMES.JP/x", "https://prtimes.jp./x"):
            self.assertTrue(C.is_prtimes_url(u), u)
        for u in ("https://x.com/a/status/1", "https://note.com/a/n/1", "https://example.com/?u=https://prtimes.jp/x",
                  "https://notprtimes.jp/x", "https://prtimes.jp.example.com/x", "", None):
            self.assertFalse(C.is_prtimes_url(u), u)

    def test_drop_prtimes_excludes_by_own_url_and_logs(self):
        pr = {"source": "web", "url": "https://prtimes.jp/main/html/rd/p/000000001.000000001.html", "handle": "PR TIMES"}
        sub = {"source": "web", "url": "https://www.prtimes.jp/main/html/rd/p/2.2.html", "handle": "PR TIMES"}
        x = {"source": "x", "url": "https://x.com/a/status/1", "handle": "a", "text": "https://prtimes.jp/main/html/rd/p/3.3.html"}
        note = {"source": "web", "url": "https://note.com/a/n/1", "handle": "a"}
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            keep = C.drop_prtimes([pr, x, sub, note])
        finally:
            sys.stderr = old
        self.assertEqual(keep, [x, note])  # 本文が PR TIMES に触れている X の投稿は残す
        self.assertIn("Excluded PR TIMES: 2", err.getvalue())

    def test_main_does_not_classify_prtimes_items(self):
        """main の流れで、url が prtimes.jp の候補は判定（classify）に渡らない。"""
        pub = dt.datetime(2098, 12, 31, 10, 0, tzinfo=C.JST)
        pr = {"source": "web", "url": "https://prtimes.jp/main/html/rd/p/000000009.000000009.html", "handle": "PR TIMES",
              "published": pub, "title": "t", "text": "x", "thumbnail": None}
        note = {"source": "web", "url": "https://note.com/a/n/keep", "handle": "a",
                "published": pub, "title": "t", "text": "x", "thumbnail": None}
        saved = {n: getattr(C, n) for n in ("collect_x", "collect_youtube", "collect_web", "refill_youtube_dates", "classify")}
        seen_urls_in_classify = []

        def fake_classify(c, key, model):
            seen_urls_in_classify.append(c["url"])
            return {"is_ai_employee": False}
        C.collect_x = lambda *a, **k: []
        C.collect_youtube = lambda *a, **k: []
        C.collect_web = lambda *a, **k: [pr, note]
        C.refill_youtube_dates = lambda *a, **k: None
        C.classify = fake_classify
        env = {k: os.environ.get(k) for k in ("OPENAI_API_KEY", "X_BEARER_TOKEN", "YOUTUBE_API_KEY")}
        os.environ["OPENAI_API_KEY"] = "k"; os.environ.pop("X_BEARER_TOKEN", None); os.environ.pop("YOUTUBE_API_KEY", None)
        argv, sys.argv = sys.argv, ["collect.py", "--date", "2099-01-02", "--dry-run"]
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        code = None
        try:
            try:
                C.main()
            except SystemExit as e:
                code = e.code
        finally:
            sys.stderr, sys.argv = old, argv
            for n, f in saved.items(): setattr(C, n, f)
            for k, v in env.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
        self.assertEqual(seen_urls_in_classify, [note["url"]])
        self.assertIn("Excluded PR TIMES: 1", err.getvalue())

    def test_select_fills_20_without_web(self):
        """Web が0件でも、X と YouTube で 20 件を埋める（Web の最低件数は前提にしていない）。"""
        cs = [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 32)]
        f, items = C.select(cs, no_x=False)
        d = C.build_issue(dt.date(2026, 12, 15), f, items, False)
        self.assertEqual(C.validate(d, set()), [])
        self.assertEqual(len(items), 20)
        self.assertEqual(sum(1 for i in items if i["source"] == "web"), 0)


class RefetchPublishDate(LegacyYoutube, unittest.TestCase):
    """公開日なしの YouTube を、絞り込む前にもう一度取り直す（通信なし）。"""

    def setUp(self):
        self.enable_legacy_youtube()
        self.addCleanup(self.restore_legacy_youtube)
        C._FEEDS.clear()
        C._PLAYER_CALLS[0] = 0

    def test_yt_video_id(self):
        self.assertEqual(C.yt_video_id("https://www.youtube.com/watch?v=IMolcog2r68"), "IMolcog2r68")
        self.assertIsNone(C.yt_video_id("https://example.com/x"))

    def test_refetch_uses_watch_when_time_present(self):
        pub = dt.datetime(2026, 11, 10, 9, 15, tzinfo=C.JST)
        def fake_published(vid, timeout=30):
            self.assertEqual(vid, "abc123")
            self.assertEqual(timeout, C.YT_REFETCH_TIMEOUT)
            return pub, "desc"
        def fail_feed(*_a, **_k):
            self.fail("watch で時刻が取れたときは feed を呼ばない")
        orig_p, orig_f = C.yt_published, C.yt_feed_published
        C.yt_published, C.yt_feed_published = fake_published, fail_feed
        try:
            self.assertEqual(C.yt_refetch_published("abc123", "UCx"), pub)
        finally:
            C.yt_published, C.yt_feed_published = orig_p, orig_f

    def test_refetch_falls_back_to_feed_when_watch_is_date_only(self):
        date_only = dt.datetime(2026, 11, 10, 0, 0, tzinfo=C.JST)
        feed_pub = dt.datetime(2026, 11, 10, 9, 0, tzinfo=dt.timezone.utc)
        def fake_published(vid, timeout=30):
            return date_only, ""
        def fake_feed(channel_id, vid, timeout=30, refresh=False):
            self.assertTrue(refresh)
            self.assertEqual(timeout, C.YT_REFETCH_TIMEOUT)
            self.assertEqual((channel_id, vid), ("UCx", "abc123"))
            return feed_pub
        orig_p, orig_f = C.yt_published, C.yt_feed_published
        C.yt_published, C.yt_feed_published = fake_published, fake_feed
        try:
            self.assertEqual(C.yt_refetch_published("abc123", "UCx"), feed_pub)
        finally:
            C.yt_published, C.yt_feed_published = orig_p, orig_f

    def test_refetch_returns_none_when_both_fail(self):
        def fake_published(vid, timeout=30):
            return None, ""
        def fake_feed(channel_id, vid, timeout=30, refresh=False):
            return None
        orig_p, orig_f = C.yt_published, C.yt_feed_published
        C.yt_published, C.yt_feed_published = fake_published, fake_feed
        try:
            self.assertIsNone(C.yt_refetch_published("abc123", "UCx"))
        finally:
            C.yt_published, C.yt_feed_published = orig_p, orig_f

    def test_refetch_discards_date_only_without_feed(self):
        date_only = dt.datetime(2026, 11, 10, 0, 0, tzinfo=C.JST)
        def fake_published(vid, timeout=30):
            return date_only, ""
        def fake_feed(channel_id, vid, timeout=30, refresh=False):
            return None
        orig_p, orig_f = C.yt_published, C.yt_feed_published
        C.yt_published, C.yt_feed_published = fake_published, fake_feed
        try:
            self.assertIsNone(C.yt_refetch_published("abc123", "UCx"))
        finally:
            C.yt_published, C.yt_feed_published = orig_p, orig_f

    def test_refill_fills_missing_only_and_skips_existing(self):
        recovered_pub = dt.datetime(2026, 11, 10, 8, 30, tzinfo=C.JST)
        already = dt.datetime(2026, 11, 9, 12, 0, tzinfo=C.JST)
        cands = [
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=miss1", "published": None, "channel_id": "UCa"},
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=has1", "published": already, "channel_id": "UCb"},
            {"source": "web", "url": "https://example.com/1", "published": None},
        ]
        called = []
        def fake_refetch(vid, channel_id=None, timeout=8, refresh_feed=True):
            called.append((vid, channel_id, timeout, refresh_feed))
            return recovered_pub
        orig = C.yt_refetch_published
        C.yt_refetch_published = fake_refetch
        try:
            n = C.refill_youtube_dates(cands)
        finally:
            C.yt_refetch_published = orig
        self.assertEqual(n, 1)
        self.assertEqual(cands[0]["published"], recovered_pub)
        self.assertEqual(cands[1]["published"], already)
        self.assertIsNone(cands[2]["published"])
        self.assertEqual(called, [("miss1", "UCa", C.YT_REFETCH_TIMEOUT, True)])

    def test_refill_still_none_when_retry_fails(self):
        cands = [{"source": "youtube", "url": "https://www.youtube.com/watch?v=miss1", "published": None, "channel_id": "UCa"}]
        orig = C.yt_refetch_published
        C.yt_refetch_published = lambda *a, **k: None
        try:
            self.assertEqual(C.refill_youtube_dates(cands), 0)
        finally:
            C.yt_refetch_published = orig
        self.assertIsNone(cands[0]["published"])

    def test_refill_refreshes_feed_once_per_channel(self):
        called = []
        def fake_refetch(vid, channel_id=None, timeout=8, refresh_feed=True):
            called.append((vid, channel_id, refresh_feed))
            return None
        cands = [
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=a1", "published": None, "channel_id": "UCz"},
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=a2", "published": None, "channel_id": "UCz"},
        ]
        orig = C.yt_refetch_published
        C.yt_refetch_published = fake_refetch
        try:
            C.refill_youtube_dates(cands)
        finally:
            C.yt_refetch_published = orig
        self.assertEqual(called, [("a1", "UCz", True), ("a2", "UCz", False)])

    def test_refetch_passes_short_timeout_to_http(self):
        seen = []
        def fake_http(url, headers=None, data=None, timeout=30):
            seen.append((url, timeout))
            raise TimeoutError("no network in tests")
        orig = C.http
        C.http = fake_http
        try:
            self.assertIsNone(C.yt_refetch_published("abc123", "UCx", timeout=8))
        finally:
            C.http = orig
        self.assertEqual(len(seen), 3)
        self.assertIn("watch?v=abc123", seen[0][0])
        self.assertEqual(seen[0][1], 8)
        self.assertIn("youtubei/v1/player", seen[1][0])
        self.assertEqual(seen[1][1], 8)
        self.assertIn("channel_id=UCx", seen[2][0])
        self.assertEqual(seen[2][1], 8)

    def test_yt_published_uses_player_when_watch_has_no_date(self):
        pub = "2026-11-10T09:15:00+09:00"
        def fake_http(url, headers=None, data=None, timeout=30):
            if "watch?v=" in url:
                return "<html><title>no dates</title></html>"
            if "youtubei/v1/player" in url:
                self.assertEqual(timeout, 8)
                self.assertEqual((headers or {}).get("Content-Type"), "application/json")
                body = json.loads(data.decode())
                self.assertEqual(body["videoId"], "abc123")
                return json.dumps({
                    "microformat": {"playerMicroformatRenderer": {"publishDate": pub}},
                    "videoDetails": {"shortDescription": "hello"},
                })
            self.fail(url)
        orig = C.http
        C.http = fake_http
        try:
            t, desc = C.yt_published("abc123", timeout=8)
        finally:
            C.http = orig
        self.assertEqual(t, dt.datetime.fromisoformat(pub))
        self.assertEqual(desc, "hello")

    def test_yt_published_skips_player_when_watch_has_time(self):
        def fake_http(url, headers=None, data=None, timeout=30):
            if "watch?v=" in url:
                return '"publishDate":"2026-11-10T09:15:00+09:00"<meta name="description" content="d">'
            self.fail("watch で時刻が取れたときは player を呼ばない")
        orig = C.http
        C.http = fake_http
        try:
            t, desc = C.yt_published("abc123")
        finally:
            C.http = orig
        self.assertEqual(t, dt.datetime.fromisoformat("2026-11-10T09:15:00+09:00"))
        self.assertEqual(desc, "d")

    def test_yt_published_uses_player_when_watch_is_date_only(self):
        def fake_http(url, headers=None, data=None, timeout=30):
            if "watch?v=" in url:
                return '"publishDate":"2026-11-10"'
            if "youtubei/v1/player" in url:
                return json.dumps({"microformat": {"playerMicroformatRenderer": {"publishDate": "2026-11-10T09:15:00+09:00"}}})
            self.fail(url)
        orig = C.http
        C.http = fake_http
        try:
            t, _desc = C.yt_published("abc123")
        finally:
            C.http = orig
        self.assertEqual(t, dt.datetime.fromisoformat("2026-11-10T09:15:00+09:00"))

    def test_refetch_uses_player_before_feed_when_watch_fails(self):
        pub = dt.datetime(2026, 11, 10, 9, 15, tzinfo=C.JST)
        def fake_http(url, headers=None, data=None, timeout=30):
            if "watch?v=" in url:
                return "<html></html>"
            if "youtubei/v1/player" in url:
                return json.dumps({"microformat": {"playerMicroformatRenderer": {"publishDate": pub.isoformat()}}})
            self.fail("player で時刻が取れたときは feed を呼ばない")
        orig = C.http
        C.http = fake_http
        try:
            self.assertEqual(C.yt_refetch_published("abc123", "UCx"), pub)
        finally:
            C.http = orig

    def test_player_timeout_is_capped_at_8(self):
        seen = []
        def fake_http(url, headers=None, data=None, timeout=30):
            seen.append(timeout)
            return "{}"
        orig = C.http
        C.http = fake_http
        try:
            C.yt_player_published("abc", timeout=30)
        finally:
            C.http = orig
        self.assertEqual(seen, [8])

    def test_player_stops_after_max_calls(self):
        calls = []
        def fake_http(url, headers=None, data=None, timeout=30):
            calls.append(url)
            raise TimeoutError("slow")
        orig = C.http
        C.http = fake_http
        try:
            for i in range(C.YT_PLAYER_MAX_CALLS + 10):
                self.assertEqual(C.yt_player_published(f"v{i}"), (None, ""))
        finally:
            C.http = orig
        self.assertEqual(len(calls), C.YT_PLAYER_MAX_CALLS)

    def test_player_unexpected_json_shape_does_not_raise(self):
        bodies = ["[]", '"x"', '{"microformat": []}', '{"microformat": {"playerMicroformatRenderer": {"publishDate": 5}}}', "not json"]
        orig = C.http
        try:
            for b in bodies:
                C.http = lambda url, headers=None, data=None, timeout=30, b=b: b
                self.assertEqual(C.yt_player_published("abc"), (None, ""))
        finally:
            C.http = orig

    def test_window_filter_untouched(self):

        src = open(C.__file__, encoding="utf8").read()
        self.assertIn("refill_youtube_dates(raw, seen=seen)", src)
        self.assertNotIn("refill_youtube_dates(out)", src)
        self.assertIn("cut = today - dt.timedelta(days=WINDOW_DAYS)", src)
        self.assertIn("if not (cut <= p <= today):", src)
        # 絞り込みは seen → no_date → 00:00 → 窓 → 判定のまま
        i_seen = src.index('if c["url"] in seen or not c["published"]:')
        i_midnight = src.index('if hhmm(c["published"]) == "00:00":')
        i_window = src.index("if not (cut <= p <= today):")
        i_classify = src.index("j = classify(c, key, model)")
        self.assertLess(i_seen, i_midnight)
        self.assertLess(i_midnight, i_window)
        self.assertLess(i_window, i_classify)

    def test_refill_skips_seen_url(self):
        recovered_pub = dt.datetime(2026, 11, 10, 8, 30, tzinfo=C.JST)
        cands = [
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=seen1", "published": None, "channel_id": "UCa"},
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=miss1", "published": None, "channel_id": "UCb"},
        ]
        called = []
        def fake_refetch(vid, channel_id=None, timeout=8, refresh_feed=True):
            called.append(vid)
            return recovered_pub
        orig = C.yt_refetch_published
        C.yt_refetch_published = fake_refetch
        try:
            n = C.refill_youtube_dates(cands, seen={"https://www.youtube.com/watch?v=seen1"})
        finally:
            C.yt_refetch_published = orig
        self.assertEqual(n, 1)
        self.assertIsNone(cands[0]["published"])
        self.assertEqual(cands[1]["published"], recovered_pub)
        self.assertEqual(called, ["miss1"])

    def test_refill_continues_after_one_raises(self):
        recovered_pub = dt.datetime(2026, 11, 10, 8, 30, tzinfo=C.JST)
        cands = [
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=boom", "published": None, "channel_id": "UCa"},
            {"source": "youtube", "url": "https://www.youtube.com/watch?v=ok1", "published": None, "channel_id": "UCb"},
        ]
        def fake_refetch(vid, channel_id=None, timeout=8, refresh_feed=True):
            if vid == "boom":
                raise RuntimeError("boom")
            return recovered_pub
        orig = C.yt_refetch_published
        C.yt_refetch_published = fake_refetch
        try:
            n = C.refill_youtube_dates(cands)
        finally:
            C.yt_refetch_published = orig
        self.assertEqual(n, 1)
        self.assertIsNone(cands[0]["published"])
        self.assertEqual(cands[1]["published"], recovered_pub)

    def test_refill_failure_log_includes_exception_type(self):
        cands = [{"source": "youtube", "url": "https://www.youtube.com/watch?v=boom", "published": None, "channel_id": "UCa"}]
        def fake_refetch(*_a, **_k):
            raise TimeoutError("boom")
        orig = C.yt_refetch_published
        buf = io.StringIO()
        C.yt_refetch_published = fake_refetch
        orig_err = sys.stderr
        try:
            sys.stderr = buf
            C.refill_youtube_dates(cands)
        finally:
            sys.stderr = orig_err
            C.yt_refetch_published = orig
        logged = buf.getvalue()
        self.assertIn("YouTube date refetch failed:", logged)
        self.assertIn("TimeoutError", logged)
        self.assertIn("boom", logged)


class YtQueryRotation(unittest.TestCase):
    """号の日付から YouTube 検索語を決める（通信なし）。"""

    def test_same_date_same_queries(self):
        d = dt.date(2026, 11, 11)
        self.assertEqual(C.yt_queries_for_date(d), C.yt_queries_for_date(d))
        self.assertEqual(C.yt_queries_for_date(d), C.yt_queries_for_date(dt.date(2026, 11, 11)))

    def test_different_dates_change_queries(self):
        a = C.yt_queries_for_date(dt.date(2026, 11, 11))
        b = C.yt_queries_for_date(dt.date(2026, 11, 12))
        self.assertNotEqual(a, b)

    def test_base_queries_always_included(self):
        for d in (dt.date(2026, 11, 11), dt.date(2026, 11, 12), dt.date(2026, 12, 1), dt.date(2027, 1, 1)):
            q = C.yt_queries_for_date(d)
            for base in C.YT_BASE_QUERIES:
                self.assertIn(base, q, d)

    def test_query_count_within_limit(self):
        self.assertLessEqual(C.YT_QUERY_LIMIT, 3 + 1)  # 現行3に対し +1 まで
        self.assertEqual(C.YT_QUERY_LIMIT, 4)
        for i in range(40):
            d = dt.date(2026, 11, 11) + dt.timedelta(days=i)
            q = C.yt_queries_for_date(d)
            self.assertLessEqual(len(q), C.YT_QUERY_LIMIT, d)
            self.assertEqual(len(q), len(set(q)), d)
            self.assertGreaterEqual(len(q), len(C.YT_BASE_QUERIES), d)

    def test_collect_uses_date_queries(self):
        src = open(C.__file__, encoding="utf8").read()
        self.assertIn("collect_youtube(today)", src)
        self.assertIn("yt_queries_for_date(", src)
        self.assertNotIn("YT_QUERIES =", src)
        self.assertNotIn("for q in YT_QUERIES", src)


class YtDataApi(LegacyYoutube, unittest.TestCase):
    """YouTube Data API v3（search.list -> videos.list）。通信はモック。"""

    def setUp(self):
        self.enable_legacy_youtube()
        self.addCleanup(self.restore_legacy_youtube)
        self.orig_http, self.orig_scrape = C.http, C.collect_youtube_scrape
        self.calls, self.scraped = [], []
        self.err = io.StringIO()
        self.orig_stderr = sys.stderr
        sys.stderr = self.err

        def scrape(queries):
            self.scraped.append(list(queries))
            return []
        C.collect_youtube_scrape = scrape

    def tearDown(self):
        C.http, C.collect_youtube_scrape = self.orig_http, self.orig_scrape
        sys.stderr = self.orig_stderr

    def fake_ok(self, url, headers=None, data=None, timeout=30):
        self.calls.append(url)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "/youtube/v3/search?" in url:
            n = len([c for c in self.calls if "/search?" in c])
            items = [{"id": {"kind": "youtube#video", "videoId": f"v{n}{i}"},
                      "snippet": {"title": "t &amp; x", "channelTitle": f"ch{n}{i}", "channelId": f"UC{n}{i}"}} for i in range(3)]
            return json.dumps({"items": items})
        if "/youtube/v3/videos?" in url:
            ids = q["id"][0].split(",")
            return json.dumps({"items": [{"id": v, "snippet": {
                "publishedAt": "2026-11-20T03:04:05Z", "title": "T & x", "description": "desc " + v,
                "channelTitle": "ch " + v, "channelId": "UC" + v,
                "thumbnails": {"default": {"url": "d.jpg"}, "high": {"url": f"https://i.ytimg.com/vi/{v}/hqdefault.jpg"}}}} for v in ids]})
        raise AssertionError(url)

    def test_search_then_videos_gives_dates(self):
        C.http = self.fake_ok
        out = C.collect_youtube(dt.date(2026, 11, 24), key="K")
        qs = C.yt_queries_for_date(dt.date(2026, 11, 24))
        searches = [c for c in self.calls if "/search?" in c]
        videos = [c for c in self.calls if "/videos?" in c]
        self.assertEqual(len(searches), len(qs))
        self.assertEqual(len(videos), 1)
        p = urllib.parse.parse_qs(urllib.parse.urlparse(searches[0]).query)
        self.assertEqual(p["part"], ["snippet"]); self.assertEqual(p["type"], ["video"])
        self.assertEqual(p["regionCode"], ["JP"]); self.assertEqual(p["relevanceLanguage"], ["ja"])
        self.assertEqual(p["q"], [qs[0]])
        self.assertEqual(p["publishedAfter"], ["2026-08-25T15:00:00Z"])  # 90日前の 0:00 JST
        self.assertEqual(len(out), 3 * len(qs))
        self.assertTrue(all(c["published"] for c in out))
        c = out[0]
        self.assertEqual(set(c), {"source", "url", "handle", "published", "title", "text", "thumbnail", "channel_id"})
        self.assertEqual(c["source"], "youtube")
        self.assertEqual(C.hhmm(c["published"]), "12:04")
        self.assertEqual(c["url"], "https://www.youtube.com/watch?v=v10")
        self.assertEqual(c["thumbnail"], "https://i.ytimg.com/vi/v10/hqdefault.jpg")
        self.assertEqual(c["title"], "T & x")
        self.assertEqual(self.scraped, [])
        self.assertEqual(C.YT_STATS["units"], len(qs) * 100 + 1)
        log = self.err.getvalue()
        self.assertIn(f"YouTube API: searches {len(qs)} items {len(out)} with date {len(out)} units {len(qs) * 100 + 1}", log)
        self.assertNotIn("K", [w for w in log.split()])  # キーはログに出ない
        self.assertNotIn("key=K", log)

    def _http_error(self, code, reason):
        body = json.dumps({"error": {"code": code, "errors": [{"reason": reason}]}}).encode()
        def f(url, headers=None, data=None, timeout=30):
            self.calls.append(url)
            raise urllib.error.HTTPError("https://www.googleapis.com/youtube/v3/x", code, "err", {}, io.BytesIO(body))
        return f

    def test_quota_exceeded_logs_reason_and_falls_back(self):
        C.http = self._http_error(403, "quotaExceeded")
        out = C.collect_youtube(dt.date(2026, 11, 24), key="K")
        self.assertEqual(out, [])
        self.assertEqual(len(self.scraped), 1)
        log = self.err.getvalue()
        self.assertIn("HTTP 403 reason=quotaExceeded", log)
        self.assertIn("旧経路", log)
        self.assertEqual(C.YT_STATS["mode"], "scrape")
        self.assertIn("quotaExceeded", C.YT_STATS["reason"])
        self.assertEqual(len(self.calls), 1)  # 失敗したら API はそれ以上呼ばない

    def test_key_invalid_400(self):
        C.http = self._http_error(400, "keyInvalid")
        C.collect_youtube(dt.date(2026, 11, 24), key="K")
        self.assertIn("HTTP 400 reason=keyInvalid", self.err.getvalue())
        self.assertEqual(len(self.scraped), 1)

    def test_unexpected_error_falls_back(self):
        import http.client
        def f(url, headers=None, data=None, timeout=30):
            self.calls.append(url)
            raise http.client.IncompleteRead(b"abc", 10)
        C.http = f
        out = C.collect_youtube(dt.date(2026, 11, 24), key="SECRETKEY")
        self.assertEqual(out, [])
        self.assertEqual(len(self.scraped), 1)
        log = self.err.getvalue()
        self.assertIn("IncompleteRead", log)
        self.assertIn("旧経路", log)
        self.assertNotIn("SECRETKEY", log)
        self.assertEqual(C.YT_STATS["mode"], "scrape")
        self.assertIn("IncompleteRead", C.YT_STATS["reason"])

    def test_no_key_uses_old_path(self):
        C.http = lambda *a, **k: self.fail("API を呼ばない")
        old = os.environ.pop("YOUTUBE_API_KEY", None)
        try:
            C.collect_youtube(dt.date(2026, 11, 24))
        finally:
            if old is not None:
                os.environ["YOUTUBE_API_KEY"] = old
        self.assertEqual(len(self.scraped), 1)
        self.assertIn("YOUTUBE_API_KEY なし", self.err.getvalue())
        self.assertEqual(C.YT_STATS["reason"], "YOUTUBE_API_KEY なし")

    def test_unit_limit_guard(self):
        C.http = self.fake_ok
        qs = ["a", "b", "c", "d"]
        out = C.collect_youtube_api(qs, "K", dt.date(2026, 11, 24), limit=250)
        self.assertEqual(len([c for c in self.calls if "/search?" in c]), 2)  # 2*100 + videos 1 <= 250、3回目は止める
        self.assertEqual(len([c for c in self.calls if "/videos?" in c]), 1)
        self.assertLessEqual(C.YT_STATS["units"], 250)
        self.assertEqual(C.YT_STATS["error"], "unit_limit")
        self.assertEqual(len(out), 6)

    def test_unit_budget_numbers(self):
        n = C.YT_QUERY_LIMIT
        per_run = C.yt_api_cost(n, n * C.YT_API_MAX_RESULTS)
        self.assertEqual(per_run, n * 100 + 2)  # 4語なら 402
        self.assertLessEqual(per_run, C.YT_API_RUN_LIMIT)
        self.assertLessEqual(C.YT_API_RUN_LIMIT * 10, C.YT_API_DAILY_BUDGET)  # 1日10回動いても 5,000 以下
        self.assertLessEqual(C.YT_API_DAILY_BUDGET, 10000 // 2)


class OpenAiModel(unittest.TestCase):
    C1 = {"source": "web", "handle": "h", "title": "t", "text": "x", "url": "https://example.com/1"}
    OK = json.dumps({"choices": [{"message": {"content": json.dumps({"is_ai_employee": True, "category": "事例", "headline": "h", "summary": "s"})}}]})

    def setUp(self):
        self.orig_http, self.calls = C.http, []
        C.OPENAI["use"] = None
        os.environ.pop("OPENAI_FALLBACK_MODEL", None)

    def tearDown(self):
        C.http = self.orig_http
        C.OPENAI["use"] = None

    def fake(self, bad=()):
        def f(url, headers=None, data=None, timeout=30):
            b = json.loads(data)
            self.calls.append(b)
            if b["model"] in bad:
                raise urllib.error.HTTPError(url, 400, "Bad Request", {}, io.BytesIO(b'{"error":{"message":"Unsupported parameter: temperature sk-abcdefghijklmnop"}}'))
            return self.OK
        return f

    def test_luna_body_has_no_temperature(self):
        b = json.loads(C.openai_body("gpt-6-luna", []))
        self.assertNotIn("temperature", b)
        self.assertEqual(b["reasoning_effort"], "none")
        self.assertEqual(b["response_format"], {"type": "json_object"})

    def test_non_reasoning_body_unchanged(self):
        b = json.loads(C.openai_body("custom-non-reasoning-model", [{"role": "user", "content": "x"}]))
        self.assertEqual(b, {"model": "custom-non-reasoning-model", "response_format": {"type": "json_object"}, "temperature": 0.2,
                             "messages": [{"role": "user", "content": "x"}]})

    def test_400_falls_back_once_then_stays(self):
        C.http = self.fake(bad=("gpt-6-luna",))
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            self.assertEqual(C.classify(self.C1, "sk-SECRETKEY123456", "gpt-6-luna")["category"], "事例")
            C.classify(self.C1, "sk-SECRETKEY123456", "gpt-6-luna")
        finally:
            sys.stderr = old
        self.assertEqual(C.FALLBACK_MODEL, "gpt-6.1-terra")
        self.assertEqual([b["model"] for b in self.calls], ["gpt-6-luna", C.FALLBACK_MODEL, C.FALLBACK_MODEL])
        self.assertEqual(C.OPENAI["use"], C.FALLBACK_MODEL)
        for b in self.calls[1:]:
            self.assertEqual(b["reasoning_effort"], "none")
            self.assertNotIn("temperature", b)
            self.assertEqual(b["response_format"], {"type": "json_object"})
        out = err.getvalue()
        self.assertIn("OpenAI error model=gpt-6-luna status=400", out)
        self.assertIn(f"OpenAI model fallback: gpt-6-luna -> {C.FALLBACK_MODEL}", out)
        self.assertNotIn("abcdefghijklmnop", out)

    def test_no_retry_when_model_is_fallback(self):
        C.http = self.fake(bad=(C.FALLBACK_MODEL,))
        with self.assertRaises(urllib.error.HTTPError):
            C.classify(self.C1, "k", C.FALLBACK_MODEL)
        self.assertEqual(len(self.calls), 1)

    def test_model_defaults_and_environment_overrides(self):
        from unittest import mock

        class Stop(BaseException):
            pass

        self.assertEqual(C.DEFAULT_MODEL, "gpt-6-luna")
        cases = [(None, C.DEFAULT_MODEL), ("", C.DEFAULT_MODEL), ("custom-primary", "custom-primary")]
        for value, expected in cases:
            with self.subTest(OPENAI_MODEL=value), mock.patch.dict(os.environ, {}, clear=True):
                os.environ["OPENAI_API_KEY"] = "k"
                if value is not None:
                    os.environ["OPENAI_MODEL"] = value
                c = cand("web", 1)
                c["published"] = dt.datetime(2098, 12, 31, 12, 0, tzinfo=C.JST)
                with mock.patch.object(sys, "argv", ["collect.py", "--date", "2099-01-01", "--dry-run"]), \
                     mock.patch.object(C, "DATA", os.path.join(C.DATA, "nonexistent-test-dir")), \
                     mock.patch.object(C, "seen_urls", return_value=set()), \
                     mock.patch.object(C, "collect_x", return_value=[]), \
                     mock.patch.object(C, "collect_youtube", return_value=[]), \
                     mock.patch.object(C, "collect_web", return_value=[c]), \
                     mock.patch.object(C, "drop_prtimes", side_effect=lambda x: x), \
                     mock.patch.object(C, "refill_youtube_dates", side_effect=lambda x, **k: x), \
                     mock.patch.object(C, "classify", side_effect=Stop) as classify:
                    with self.assertRaises(Stop):
                        C.main()
                    classify.assert_called_once_with(c, "k", expected)

        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(C.openai_fallback_model(), C.FALLBACK_MODEL)
            os.environ["OPENAI_FALLBACK_MODEL"] = "custom-fallback"
            self.assertEqual(C.openai_fallback_model(), "custom-fallback")
            C.http = self.fake(bad=(C.DEFAULT_MODEL,))
            with mock.patch.object(sys, "stderr", io.StringIO()):
                C.classify(self.C1, "k", C.DEFAULT_MODEL)
            self.assertEqual([b["model"] for b in self.calls], [C.DEFAULT_MODEL, "custom-fallback"])

    def test_retired_model_not_referenced(self):
        import subprocess
        retired = "gpt-4o-" + "mini"
        listed = subprocess.run(["git", "-C", C.ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                capture_output=True)
        if listed.returncode == 0:
            names = [n for n in listed.stdout.decode("utf8").split("\0") if n]
        else:
            names = []
            for base, dirs, files in os.walk(os.path.dirname(os.path.abspath(__file__))):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                names += [os.path.relpath(os.path.join(base, f), C.ROOT) for f in files]
        self.assertTrue(names)
        hits = []
        for name in names:
            if name.startswith("data/") or "__pycache__" in name.split("/"):
                continue
            path = os.path.join(C.ROOT, name)
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    if retired.encode() in f.read().lower():
                        hits.append(name)
        self.assertEqual(hits, [])

    def test_validation_failed_exits_1_without_typeerror(self):
        saved = {n: getattr(C, n) for n in ("collect_x", "collect_youtube", "collect_web", "refill_youtube_dates")}
        C.collect_x = lambda *a, **k: []
        C.collect_youtube = lambda *a, **k: []
        C.collect_web = lambda *a, **k: []
        C.refill_youtube_dates = lambda *a, **k: None
        env = {k: os.environ.get(k) for k in ("OPENAI_API_KEY", "X_BEARER_TOKEN", "YOUTUBE_API_KEY")}
        os.environ["OPENAI_API_KEY"] = "k"; os.environ.pop("X_BEARER_TOKEN", None); os.environ.pop("YOUTUBE_API_KEY", None)
        argv, sys.argv = sys.argv, ["collect.py", "--date", "2099-01-01", "--dry-run"]
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            with self.assertRaises(SystemExit) as cm:
                C.main()
        finally:
            sys.stderr, sys.argv = old, argv
            for n, f in saved.items(): setattr(C, n, f)
            for k, v in env.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("validation failed:", err.getvalue())

class SummaryBoilerplate(unittest.TestCase):
    """PBI 2: 要約の決まり文句の判定と、1回だけの書き直し（OpenAI はモック）。"""

    def setUp(self):
        self.orig_http = C.http
        self.calls = []
        self.err = io.StringIO()
        self.orig_stderr = sys.stderr
        sys.stderr = self.err
        C.OPENAI["use"] = None

    def tearDown(self):
        C.http = self.orig_http
        sys.stderr = self.orig_stderr
        C.OPENAI["use"] = None

    def cand(self, summary, url="https://example.com/1", title="t", text="本文"):
        return {"source": "web", "handle": "h", "title": title, "text": text,
                "url": url, "headline": "見出し", "summary": summary}

    def fake_openai(self, summary):
        def http(url, headers=None, data=None, timeout=30):
            self.calls.append({"url": url, "data": json.loads(data.decode()) if data else None, "timeout": timeout})
            return json.dumps({"choices": [{"message": {"content": json.dumps({"summary": summary}, ensure_ascii=False)}}]})
        return http

    def test_patterns_positive(self):
        samples = [
            ("この動画ではAI社員の活用事例が紹介されています。", 1),
            ("導入事例を紹介しています。", 1),
            ("業務の効率化が期待されます。", 1),
            ("詳細は記載されていません。", 1),
            ("詳細が書かれていない。", 1),
            ("任せ方が重要であると指摘されている。", 1),
            ("手順書の活用について具体的に説明されている。", 1),
            ("少しずつ任せることが効果的であることが示されています。", 1),
            ("新機能が紹介されており、効果も期待されます。", 2),
            ("動画では任せ方のコツが述べられています。", 1),
            ("導入の苦労が語られている。", 1),
        ]
        for text, n in samples:
            self.assertEqual(C.count_boilerplate(text), n, text)

    def test_patterns_negative(self):
        samples = [
            "A社は営業支援のAI社員を導入し、返信時間を半分にした。",
            "紹介資料を社内に配布した。",
            "期待は高いが、まだ導入していない。",
            "述べ方を変えて、具体的な手順を書いた。",
            "記載内容を公開した。",
            "",
            None,
        ]
        for text in samples:
            self.assertEqual(C.count_boilerplate(text), 0, text)

    def test_rewrite_called_once_when_hit(self):
        orig = "この事例が紹介されています。"
        new = "A社はAI社員を導入し、返信時間を半分にした。"
        cases = [
            ("gpt-6-luna", None, "gpt-6-luna"),
            (C.FALLBACK_MODEL, None, C.FALLBACK_MODEL),
            (C.DEFAULT_MODEL, C.FALLBACK_MODEL, C.FALLBACK_MODEL),  # OPENAI["use"] の予備モデル
        ]
        for model, use, expect_model in cases:
            with self.subTest(model=model, use=use):
                self.calls.clear()
                C.OPENAI["use"] = use
                C.http = self.fake_openai(new)
                c = self.cand(orig)
                self.assertEqual(C.polish_summary(c, orig, "k", model), new)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.calls[0]["timeout"], 60)
                body = self.calls[0]["data"]
                expected = json.loads(C.openai_body(expect_model, body["messages"]))
                self.assertEqual(body, expected)
                self.assertEqual(body["model"], expect_model)

    def test_rewrite_not_called_when_clean(self):
        C.http = lambda *a, **k: self.fail("きれいな要約では書き直しを呼ばない")
        text = "A社は営業支援のAI社員を導入し、返信時間を半分にした。"
        self.assertEqual(C.polish_summary(self.cand(text), text, "k", "test-model"), text)
        self.assertEqual(self.calls, [])

    def test_rewrite_exception_keeps_original(self):
        orig = "この事例が紹介されています。"

        def boom(url, headers=None, data=None, timeout=30):
            self.calls.append(url)
            raise RuntimeError("network")

        C.http = boom
        self.assertEqual(C.polish_summary(self.cand(orig), orig, "k", "test-model"), orig)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("summary rewrite failed", self.err.getvalue())

    def test_rewrite_http_400_keeps_original(self):
        orig = "この事例が紹介されています。"

        def bad(url, headers=None, data=None, timeout=30):
            self.calls.append(url)
            raise urllib.error.HTTPError(url, 400, "Bad Request", None, io.BytesIO(b'{"error":"invalid_model"}'))

        C.http = bad
        C.OPENAI["use"] = None
        out = C.polish_summary(self.cand(orig), orig, "k", "gpt-6-luna")
        self.assertEqual(out, orig)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(C.OPENAI["use"])  # 書き直しの失敗では予備モデルに切り替えない
        self.assertIn("summary rewrite failed", self.err.getvalue())

    def test_still_hit_logs_remaining(self):
        orig = "事例が紹介されています。効果も期待されます。"
        still = "導入効果が期待されます。"  # 1種残る。元より少ないので採用
        C.http = self.fake_openai(still)
        featured = {"url": "https://example.com/1", "summary": orig}
        items = [{"url": "https://example.com/2", "summary": "A社は返信時間を半分にした。"}]
        n = C.polish_issue_summaries(featured, items, {featured["url"]: self.cand(orig)}, "k", "m")
        self.assertEqual(featured["summary"], still)
        self.assertEqual(items[0]["summary"], "A社は返信時間を半分にした。")
        self.assertEqual(n, 1)
        log = self.err.getvalue()
        self.assertIn("[summary-boilerplate] remaining=1", log)
        self.assertIn("[summary-boilerplate] issue total=1", log)
        self.assertEqual(len(self.calls), 1)

    def test_over_120_char_rewrite_rejected(self):
        orig = "この事例が紹介されています。"
        too_long = "あ" * 121
        C.http = self.fake_openai(too_long)
        self.assertEqual(C.polish_summary(self.cand(orig), orig, "k", "test-model"), orig)
        self.assertEqual(len(self.calls), 1)

    def test_same_hits_rewrite_rejected(self):
        orig = "この事例が紹介されています。"
        C.http = self.fake_openai("別の事例が紹介されています。")
        self.assertEqual(C.polish_summary(self.cand(orig), orig, "k", "test-model"), orig)



FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "topic_dedup_issues.json")


def load_fixture(date=None):
    with open(FIXTURE, encoding="utf8") as f:
        fx = json.load(f)
    return fx[date] if date else fx


def fixture_cands(date, n_filler=8):
    """実際の号（featured 1 + items 20）を候補に戻し、topic_key は固定の分類結果を正規化して載せる。
    除いた分を埋める「残りの候補」として、話題が別の候補を足す。通信なし。"""
    fx = load_fixture(date)
    d = dt.date.fromisoformat(date)
    out = []
    for e in fx:
        h, m = map(int, e["time"].split(":"))
        c = {k: e[k] for k in ("source", "handle", "category", "headline", "summary", "url")}
        c.update(published=dt.datetime(d.year, d.month, d.day, h, m, tzinfo=C.JST), thumbnail=None,
                 topic_key=C.canonical_topic_key(e.get("topic_key")))
        out.append(c)
    # select を直接呼ぶので、PR TIMES を外す処理（main の drop_prtimes）は通らない。
    # 固定データは過去の号のまま残し、重複除去の確かめは今までどおりにする（PR TIMES を外すことは StopPrtimes で確かめる）。
    for n in range(n_filler):
        out.append({**cand(["x", "youtube", "web"][n % 3], 900 + n), "published": dt.datetime(d.year, d.month, d.day, 0, 1 + n, tzinfo=C.JST),
                    "topic_key": f"filler-{n}"})
    return sorted(out, key=lambda c: c["published"], reverse=True), fx


class TopicKey(unittest.TestCase):
    def test_long_vowel_only_key_is_empty(self):
        self.assertIsNone(C.normalize_topic_key("ー"))
        self.assertIsNone(C.normalize_topic_key("ーー-"))
        self.assertEqual(C.normalize_topic_key("ーOpenAI Dotsー"), "openai-dots")

    def test_aliases_top_level_list_does_not_crash(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf8") as f:
            json.dump(["openai-dots"], f)
        try:
            self.assertEqual(C.load_topic_aliases(f.name), {})
        finally:
            os.unlink(f.name)

    """#19: 話題キーの正規化・別名・「最も具体的な1件」（通信なし）。"""

    def test_normalize(self):
        n = C.normalize_topic_key
        self.assertEqual(n("  ＯｐｅｎＡＩ　Ｄｏｔｓ "), "openai-dots")
        self.assertEqual(n("OpenAI_dots!!"), "openai-dots")
        self.assertEqual(n("オープンAI ドッツ"), "オープンai-ドッツ")
        self.assertEqual(len(n("a" * 200)), C.TOPIC_KEY_MAX)

    def test_empty_and_generic_keys_are_none(self):
        for raw in (None, "", "   ", "---", "None", "unknown", "AI", "その他", 123, ["x"]):
            self.assertIsNone(C.normalize_topic_key(raw), raw)

    def test_alias_map(self):
        a = C.load_topic_aliases()
        self.assertEqual(C.canonical_topic_key("Dots", a), "openai-dots")
        self.assertEqual(C.canonical_topic_key("ChatGPT_Dots", a), "openai-dots")
        self.assertEqual(C.canonical_topic_key("openai-dots", a), "openai-dots")
        self.assertEqual(C.canonical_topic_key("something-new", a), "something-new")

    def test_alias_file_missing_or_broken_is_empty(self):
        self.assertEqual(C.load_topic_aliases("/nonexistent/topic_aliases.json"), {})
        self.assertEqual(C.canonical_topic_key("dots", {}), "dots")

    def test_specificity_rule(self):
        base = {**cand("x", 1), "headline": "見出し", "summary": "要約"}
        with_num = {**cand("x", 2), "headline": "3.2万件に応答", "summary": "要約"}
        self.assertGreater(C.specificity_key(with_num), C.specificity_key(base))  # 数字が多い方
        web, yt, x = ({**cand(s, i), "headline": "見出し", "summary": "要約"} for i, s in ((3, "web"), (4, "youtube"), (5, "x")))
        for a in (web, yt, x):
            a["published"] = base["published"]
        self.assertGreater(C.specificity_key(web), C.specificity_key(yt))  # 同点なら web > youtube > x
        self.assertGreater(C.specificity_key(yt), C.specificity_key(x))
        longer = {**x, "url": "https://x.com/z/status/9", "summary": "要約が長い"}
        self.assertGreater(C.specificity_key(longer), C.specificity_key(x))  # さらに同点なら要約が長い方

    def test_dedup_keeps_most_specific_and_order(self):
        a = {**cand("x", 1), "topic_key": "t", "headline": "発表"}
        b = {**cand("x", 2), "topic_key": "t", "headline": "100社が導入、3月に提供開始"}
        c = {**cand("web", 3), "topic_key": "other"}
        kept, dropped = C.dedup_topics([a, b, c])
        self.assertEqual(kept, [b, c])
        self.assertEqual(dropped, [a])

    def test_missing_or_empty_key_is_never_dropped(self):
        cs = [{**cand("x", i), "topic_key": None} for i in range(3)] + [cand("youtube", 5), {**cand("web", 6), "topic_key": ""}]
        kept, dropped = C.dedup_topics(cs)
        self.assertEqual((len(kept), dropped), (5, []))

    def test_similar_keys_merge_claude_duet_case(self):
        x = {**cand("x", 1), "topic_key": "claude-duet-general-availability", "headline": "正式版に、153か国とTeamプランに対応"}
        y = {**cand("youtube", 2), "topic_key": "anthropic-claude-duet-email-agent", "headline": "メール確認"}
        kept, dropped = C.dedup_topics([x, y])
        self.assertEqual((len(kept), len(dropped)), (1, 1))
        self.assertIs(kept[0], x)  # 数字が多い方

    def test_same_publisher_different_story_is_not_merged(self):
        # PO の追加 AC：同じ発表元でも別の話は、そろえない
        for a, b in (("anthropic-claude-duet-ga", "anthropic-claude-code-pricing"), ("openai-dots", "openai-codex")):
            cs = [{**cand("x", 1), "topic_key": a}, {**cand("youtube", 2), "topic_key": b}]
            kept, dropped = C.dedup_topics(cs)
            self.assertEqual((len(kept), dropped), (2, []), (a, b))
            self.assertEqual([c["topic_key"] for c in cs], [a, b])

    def test_duet_pairs_from_qa_merge(self):
        # カナの追加：claude は製品名の一部として残す（会社名の anthropic だけ除く）
        for a, b in (("anthropic-claude-duet", "claude-duet-general-availability"), ("anthropic-claude-duet-email-agent", "claude-duet")):
            cs = [{**cand("x", 1), "topic_key": a}, {**cand("youtube", 2), "topic_key": b}]
            kept, dropped = C.dedup_topics(cs)
            self.assertEqual((len(kept), len(dropped)), (1, 1), (a, b))
        self.assertNotIn("claude", C.KEY_STOP_TOKENS)

    def test_no_transitive_chaining_muse_keys(self):
        # ナオのレビュー①：途中のキーを通じて、1語しか共有しないキーまでつながない
        keys = ["muse-email", "muse-email-draft", "email-draft-calendar"]
        for order in (keys, list(reversed(keys))):
            cs = [{**cand("x", i), "topic_key": k} for i, k in enumerate(order)]
            C.dedup_topics(cs)
            got = {c["topic_key"] for c in cs}
            m = dict(zip(order, [c["topic_key"] for c in cs]))
            self.assertNotEqual(m["muse-email-draft"] == m["email-draft-calendar"], True, order)
            self.assertEqual(m["email-draft-calendar"], "email-draft-calendar", order)
            self.assertEqual(len(got), 2, order)

    def test_two_sided_extra_words_are_not_merged(self):
        # ナオのレビュー②：両側に違う語がある別の話は、製品名が一覧に無くてもそろえない
        for a, b in (("grok-bot-canva", "grok-bot-voice"), ("gemini-3-pro", "gemini-3-flash"), ("claude-sonnet-4-5", "claude-sonnet-pricing")):
            cs = [{**cand("x", 1), "topic_key": a}, {**cand("youtube", 2), "topic_key": b}]
            kept, dropped = C.dedup_topics(cs)
            self.assertEqual((len(kept), dropped), (2, []), (a, b))

    def test_similar_keys_do_not_overmerge(self):
        keys = ["claude-code-security", "claude-code-pricing", "openai-dots", "openai-codex", "google-gemini-agent", "google-gemini-search", "muse"]
        cs = [{**cand("x", i), "topic_key": k} for i, k in enumerate(keys)]
        kept, dropped = C.dedup_topics(cs)
        self.assertEqual(dropped, [])

    def test_same_input_same_result(self):
        cs = [{**cand("x", i), "topic_key": "same"} for i in range(5)]
        self.assertEqual(C.dedup_topics(cs)[0], C.dedup_topics(list(reversed(cs)))[0])

    def test_classify_returns_topic_key_and_apply_judgement_normalizes(self):
        orig, C.OPENAI["use"] = C.http, None
        def fake(j):
            body = {"is_ai_employee": True, "category": "ツール", "headline": "h", "summary": "s", **j}
            return lambda url, headers=None, data=None, timeout=30: json.dumps({"choices": [{"message": {"content": json.dumps(body)}}]})
        c = {"source": "x", "handle": "h", "title": "t", "text": "x", "url": "https://x.com/h/status/1"}
        try:
            C.http = fake({"topic_key": "ChatGPT Dots"})
            self.assertIn("topic_key", C.PROMPT)
            c1 = dict(c); C.apply_judgement(c1, C.classify(c, "k", C.FALLBACK_MODEL))
            self.assertEqual(c1["topic_key"], "openai-dots")
            C.http = fake({})  # モデルが topic_key を返さなかった
            c2 = dict(c); C.apply_judgement(c2, C.classify(c, "k", C.FALLBACK_MODEL))
            self.assertIsNone(c2["topic_key"])
            self.assertEqual(c2["category"], "ツール")  # 候補としては残る
        finally:
            C.http = orig

    def test_short_day_restores_dropped_to_keep_20(self):
        # 候補ちょうど21件（特集1+目次20）のうち2件が同じ話題。除くと20件に足りないので、除いた1件を戻して号を止めない
        cs = [cand("web", 0), cand("web", 1)] + [cand("x", i) for i in range(2, 11)] + [cand("youtube", i) for i in range(20, 30)]
        for c in cs:
            c["topic_key"] = None
        cs[3]["topic_key"] = cs[4]["topic_key"] = "same-topic"
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        self.assertEqual(len(items), 20)
        self.assertIn("Topic dedup: restored 1", err.getvalue())
        d = C.build_issue(dt.date(2026, 10, 20), f, items, False)
        self.assertEqual(C.validate(d, set()), [])

    def test_short_day_with_similar_keys_restores_to_keep_20(self):
        # PO の追加 AC（a）：近いキーをそろえて除いても、20件に足りない日は戻して号を止めない
        cs = [cand("web", 0), cand("web", 1)] + [cand("x", i) for i in range(2, 11)] + [cand("youtube", i) for i in range(20, 30)]
        for c in cs:
            c["topic_key"] = None
        cs[3]["topic_key"] = "claude-duet-general-availability"
        cs[4]["topic_key"] = "anthropic-claude-duet-email-agent"
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        self.assertEqual(len(items), 20)
        self.assertIn("Topic dedup: dropped 1", err.getvalue())
        self.assertIn("Topic dedup: restored 1", err.getvalue())
        self.assertIn("Topic keys:", err.getvalue())

    def test_select_without_topic_key_unchanged(self):
        cs = [cand("web", 0)] + [cand("x", i) for i in range(1, 15)] + [cand("youtube", i) for i in range(20, 30)]
        f, items = C.select(cs, no_x=False)
        self.assertEqual(len(items), 20)


class TopicDedupFixtures(LegacyYoutube, unittest.TestCase):
    """#19 AC: 11/29・12/3・12/5 の実際の号で、同じ話題が0件・件数は 特集1+20 のまま。
    固定データは YouTube を含む過去の号なので、YouTube ありの目安（TARGET_WITH_YOUTUBE）で確かめる。"""

    def setUp(self):
        self.enable_legacy_youtube()
        self.addCleanup(self.restore_legacy_youtube)

    def check(self, date, dup_urls_groups):
        cs, fx = fixture_cands(date)
        keys = Counter(c["topic_key"] for c in cs if c["topic_key"])
        self.assertTrue(any(n > 1 for n in keys.values()), "固定データに同じ話題の組が無い")
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        d = C.build_issue(dt.date.fromisoformat(date), f, items, False)
        self.assertEqual(C.validate(d, set()), [])  # 件数 20・形・重複URLなし
        self.assertEqual(len(d["items"]), 20)
        self.assertEqual(list(d["featured"]), C.FEATURED_KEYS)
        by_url = {c["url"]: c for c in cs}
        used = [by_url[u]["topic_key"] for u in [d["featured"]["url"]] + [i["url"] for i in d["items"]] if by_url[u]["topic_key"]]
        self.assertEqual([k for k, n in Counter(used).items() if n > 1], [], "同じ話題が号に残っている")
        self.assertIn("Topic dedup: dropped", err.getvalue())
        shown = {d["featured"]["url"]} | {i["url"] for i in d["items"]}
        for group in dup_urls_groups:  # 組の中で、号に載るのは最も具体的な1件だけ
            self.assertEqual(len(shown & set(group)), 1, group)
            self.assertIn(max((by_url[u] for u in group), key=C.specificity_key)["url"], shown)
        return d, shown

    def urls(self, date, *handles):
        fx = load_fixture(date)
        return [e["url"] for e in fx if e["handle"] in handles]

    def test_2026_11_29_patricia(self):
        self.check("2026-11-29", [self.urls("2026-11-29", "Robthebank Shorts_h", "saadsarimshazil_g")])

    def test_2026_12_03_dots(self):
        self.check("2026-12-03", [self.urls("2026-12-03", "superdoccimo", "renkon40")])

    def test_2026_12_05_dots(self):
        self.check("2026-12-05", [self.urls("2026-12-05", "mirupon_ai", "CraftAuto_Lab")])

    def test_dropped_slot_is_backfilled_from_remaining_candidates(self):
        d, shown = self.check("2026-12-03", [self.urls("2026-12-03", "superdoccimo", "renkon40")])
        filler = {c["url"] for c in fixture_cands("2026-12-03")[0] if str(c["topic_key"]).startswith("filler-")}
        self.assertEqual(len(shown & filler), 1)  # 除いた1件ぶんだけ、残りの候補から補った

    def test_without_dedup_the_fixture_would_have_duplicates(self):
        cs, _ = fixture_cands("2026-12-05")
        cs = [{**c, "topic_key": None} for c in cs]
        f, items = C.select(cs, no_x=False)
        urls = [i["url"] for i in items] + [f["url"]]
        fx = load_fixture("2026-12-05")
        pair = {e["url"] for e in fx if e["handle"] in ("mirupon_ai", "CraftAuto_Lab")}
        self.assertEqual(len(pair & set(urls)), 2)


class FakeResp:
    def __init__(self, body):
        self.body = body.encode("utf8") if isinstance(body, str) else body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class StopYoutube(unittest.TestCase):
    """シゲッティの指示（2026-12-15）: YouTube への通信を一切やめる。urllib の一番下（urlopen）をモックして、
    youtube / youtu.be / ytimg / googleapis に1回でも出たら失敗にする。実際の通信はしない。"""

    ALLOWED_HOSTS = {"api.twitter.com", "note.com", "api.openai.com", "api.x.com"}  # api.x.com は費用レポートの GET /2/usage/tweets（1 回）

    def setUp(self):
        self.hosts = []
        self.usage_calls = []
        self.credit_calls = []
        self.orig_urlopen = C.urllib.request.urlopen
        C.urllib.request.urlopen = self.fake_urlopen
        self.x_rounds = []
        # リポジトリの金額設定に依存しない
        import tempfile
        self.budget_tmp = tempfile.TemporaryDirectory()
        self.orig_budget = C.cost_report.BUDGET_CONFIG
        self.budget_path = os.path.join(self.budget_tmp.name, "x-budget.json")
        self.set_budget({"monthly_limit_usd": 40, "reset_day": 3,
                         "spent_usd_as_of": {"date": "2027-01-02", "usd": 0}})
        C.cost_report.BUDGET_CONFIG = self.budget_path

    def set_budget(self, value):
        with open(self.budget_path, "w", encoding="utf8") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))

    def tearDown(self):
        C.urllib.request.urlopen = self.orig_urlopen
        C.cost_report.BUDGET_CONFIG = self.orig_budget
        self.budget_tmp.cleanup()

    def test_collection_never_stops_with_any_budget_config(self):
        for value in (
            {"monthly_limit_usd": None, "reset_day": None, "spent_usd_as_of": None},
            {"monthly_limit_usd": 40, "reset_day": 3, "spent_usd_as_of": None},
            {"monthly_limit_usd": 0.01, "reset_day": 3, "spent_usd_as_of": None},
            "broken json",
        ):
            with self.subTest(value=value):
                self.set_budget(value)
                code, out, err = self.run_main(None)
                self.assertIsNone(code, err)
                d = json.loads(out)
                self.assertEqual(len(d["items"]), 20)
                self.assertIn("cost", d)
                self.assertIn("[費用]", err)

    # --- 偽の外部サービス ---
    def fake_urlopen(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        host = urllib.parse.urlsplit(url).hostname
        self.hosts.append(host)
        if C.is_youtube_host(url):
            self.fail("YouTube / Google に出ていった: " + url)
        if host == "api.x.com":
            if url == "https://api.x.com/2/usage/credits":  # 費用レポートの残りクレジット（1 回）
                self.credit_calls.append((url, timeout))
                return FakeResp(json.dumps({"data": {"total_balance": 50.0, "prepaid_balance": 50.0,
                                                   "free_balance": 0, "free_grants": []}}))
            if url != "https://api.x.com/2/usage/tweets":
                self.fail("想定外の X API: " + url)
            self.usage_calls.append((url, timeout))
            return FakeResp(json.dumps({"data": {"project_usage": "1234", "project_cap": "1000000", "cap_reset_day": 1}}))
        if host == "api.twitter.com":
            return FakeResp(self.x_response(url))
        if host == "note.com":  # GitHub Actions では note は 403（2026-12-11〜14 の実ログ）
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
        if host == "api.openai.com":
            body = json.loads(req.data.decode("utf8"))
            user = json.loads(body["messages"][1]["content"])
            n = int(user["url"].rsplit("/", 1)[-1])
            key = "same-topic-dots" if n in (33, 32) else f"topic-{n}"  # 33 と 32（いちばん新しい2件）は同じ話題
            j = {"is_ai_employee": True, "category": ["事例", "ツール", "作り方"][n % 3], "headline": f"見出し{n}",
                 "summary": f"要約{n}です。", "topic_key": key}
            return FakeResp(json.dumps({"choices": [{"message": {"content": json.dumps(j, ensure_ascii=False)}}]}))
        self.fail("想定外のホスト: " + url)

    def x_response(self, url):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["query"][0]
        i = C.X_QUERIES.index(q)
        self.x_rounds.append(i)
        ids = range(i * 6, i * 6 + 10)  # 検索ごとに10件。隣の検索と4件ずつ重なる -> 重複を除くと 5*6+4 = 34 件
        return json.dumps({"data": [{"id": str(n), "author_id": f"u{n}", "text": f"AI社員の話 {n}",
                                     "created_at": f"2098-12-31T01:{10 + n:02d}:00.000Z"} for n in ids],
                           "includes": {"users": [{"id": f"u{n}", "username": f"user{n}"} for n in ids]}})

    # --- main を最後まで流す ---
    def run_main(self, youtube_key):
        env = {k: os.environ.get(k) for k in ("OPENAI_API_KEY", "X_BEARER_TOKEN", "YOUTUBE_API_KEY")}
        os.environ["OPENAI_API_KEY"] = "k"; os.environ["X_BEARER_TOKEN"] = "t"
        if youtube_key is None:
            os.environ.pop("YOUTUBE_API_KEY", None)
        else:
            os.environ["YOUTUBE_API_KEY"] = youtube_key
        argv, sys.argv = sys.argv, ["collect.py", "--date", "2099-01-03", "--dry-run"]
        err, out = io.StringIO(), io.StringIO()
        old_err, old_out = sys.stderr, sys.stdout
        sys.stderr, sys.stdout = err, out
        code = None
        try:
            try:
                C.main()
            except SystemExit as e:
                code = e.code
        finally:
            sys.stderr, sys.stdout, sys.argv = old_err, old_out, argv
            for k, v in env.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
        return code, out.getvalue(), err.getvalue()

    def test_switch_is_off_and_target_has_no_youtube(self):
        self.assertFalse(C.YOUTUBE_ENABLED)
        self.assertEqual(C.TARGET["youtube"], 0)
        self.assertEqual(sum(C.TARGET.values()), C.TOTAL)

    def test_main_flow_never_touches_youtube_and_gives_20_from_x_only(self):
        for key in (None, "SECRETKEY"):  # キーが無くても、あっても（消し忘れても）同じ
            with self.subTest(youtube_key=key):
                self.hosts.clear()
                self.usage_calls.clear()
                self.credit_calls.clear()
                code, out, err = self.run_main(key)
                self.assertIsNone(code, err)  # エラー終了しない
                self.assertEqual(self.usage_calls, [("https://api.x.com/2/usage/tweets", 15)])
                self.assertEqual(self.credit_calls, [("https://api.x.com/2/usage/credits", 15)])
                self.assertIn("X 今月 1,234 / 投稿上限 1,000,000", err)
                self.assertIn("X 残りクレジット $50.0000", err)
                self.assertTrue(set(self.hosts) <= self.ALLOWED_HOSTS, set(self.hosts))
                self.assertIn(C.YOUTUBE_STOPPED_LOG, err)
                for bad in ("YouTube API", "旧経路", "YouTube search", "YouTube player", "YouTube watch", "YouTube feed",
                            "YouTube date refetch", "YouTube mode", "Zero source: youtube", "SECRETKEY"):
                    self.assertNotIn(bad, err)
                d = json.loads(out)
                self.assertEqual(len(d["items"]), 20)
                self.assertEqual({i["source"] for i in d["items"]}, {"x"})  # note は 403 でも X だけで 20 件
                self.assertEqual(C.validate(d, set()), [])
                self.assertNotIn("youtube.com", out)

    def test_topic_dedup_still_runs_without_youtube(self):
        code, out, err = self.run_main(None)
        self.assertIsNone(code, err)
        self.assertIn("Topic keys:", err)
        self.assertIn("Topic dedup: dropped 1 keys ['same-topic-dots']", err)
        d = json.loads(out)
        urls = [d["featured"]["url"]] + [i["url"] for i in d["items"]]
        # 同じ話題の 33 と 32 は、号に載るのは1件だけ
        self.assertEqual(sum(1 for u in urls if u.rsplit("/", 1)[-1] in ("33", "32")), 1)

    def test_x_queries_widened_and_deduped(self):
        self.assertEqual(C.X_QUERY_LIMIT, 5)
        self.assertGreaterEqual(len(C.X_QUERIES), C.X_QUERY_LIMIT)
        self.assertEqual(len(set(C.X_QUERIES[:C.X_QUERY_LIMIT])), C.X_QUERY_LIMIT)
        out = C.collect_x("t", dt.datetime(2098, 12, 28, tzinfo=C.JST))
        self.assertEqual(sorted(set(self.x_rounds)), [0, 1, 2, 3, 4])
        self.assertEqual(len(out), 34)
        self.assertEqual(len({c["url"] for c in out}), 34)

    def test_collect_youtube_returns_empty_without_any_call(self):
        orig = C.http
        C.http = lambda *a, **k: self.fail("http を呼ばない")
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            for key in (None, "K"):
                self.assertEqual(C.collect_youtube(dt.date(2026, 12, 15), key=key), [])
        finally:
            C.http = orig
            sys.stderr = old
        self.assertIn(C.YOUTUBE_STOPPED_LOG, err.getvalue())
        self.assertEqual(self.hosts, [])

    def test_refill_youtube_dates_does_nothing(self):
        orig = C.http
        C.http = lambda *a, **k: self.fail("http を呼ばない")
        try:
            c = {"source": "youtube", "url": "https://www.youtube.com/watch?v=abcdefghijk", "published": None, "channel_id": "UC1"}
            self.assertEqual(C.refill_youtube_dates([c]), 0)
        finally:
            C.http = orig
        self.assertIsNone(c["published"])
        self.assertEqual(self.hosts, [])

    def test_http_blocks_youtube_hosts_before_any_network(self):
        for u in ("https://www.youtube.com/results?search_query=a", "https://m.youtube.com/watch?v=a", "https://youtu.be/a",
                  "https://i.ytimg.com/vi/a/hqdefault.jpg", "https://www.googleapis.com/youtube/v3/search?q=a",
                  "https://www.youtube.com/youtubei/v1/player", "https://www.youtube.com/feeds/videos.xml?channel_id=UC1",
                  "https://YOUTUBE.COM./x"):
            with self.assertRaises(RuntimeError, msg=u):
                C.http(u)
        self.assertEqual(self.hosts, [])  # urlopen まで行っていない
        for u in ("https://note.com/a", "https://api.twitter.com/2/x", "https://notyoutube.com/", "https://example.com/?u=https://youtube.com/"):
            self.assertFalse(C.is_youtube_host(u), u)

    def test_select_fills_20_from_x_and_note_only_and_validate_does_not_need_youtube(self):
        for n_web in (0, 3, 12):
            cs = [cand("x", i) for i in range(1, 22)] + [cand("web", i) for i in range(40, 40 + n_web)]
            f, items = C.select(cs, no_x=False)
            d = C.build_issue(dt.date(2026, 12, 15), f, items, False)
            self.assertEqual(C.validate(d, set()), [], n_web)
            self.assertEqual(len(items), 20)
            self.assertEqual(sum(1 for i in items if i["source"] == "youtube"), 0)
        cs = [cand("x", i) for i in range(1, 16)] + [cand("web", i) for i in range(40, 52)]  # X 15 + note 12 -> X 13 + note 7
        f, items = C.select(cs, no_x=False)
        self.assertEqual(Counter(i["source"] for i in items), {"x": 13, "web": 7})

    def test_import_has_no_network(self):
        import subprocess
        code = ("import sys, urllib.request, socket\n"
                "def boom(*a, **k): raise SystemExit('network at import')\n"
                "urllib.request.urlopen = boom; socket.socket = boom; socket.create_connection = boom\n"
                "sys.path.insert(0, %r)\n"
                "import collect\n" % os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)



class XErrorReason(unittest.TestCase):
    """2026-12-15 朝、X API が 403 を返したが理由がログに出なかった。理由だけを短く出す。"""

    def _err(self, code, body):
        return urllib.error.HTTPError("https://api.twitter.com/2/tweets/search/recent", code, "Forbidden", {}, io.BytesIO(body.encode("utf8")))

    def test_problem_json(self):
        e = self._err(403, json.dumps({"title": "Client Forbidden", "type": "https://api.twitter.com/2/problems/client-forbidden",
                                       "reason": "client-not-enrolled", "detail": "This request must be made using an approved developer account.",
                                       "client_id": "12345", "required_enrollment": "Appropriate Level of API Access"}))
        r = C.x_error_reason(e)
        self.assertIn("title=Client Forbidden", r)
        self.assertIn("reason=client-not-enrolled", r)
        self.assertIn("required_enrollment=", r)
        self.assertNotIn("12345", r)  # client_id は公開ログに出さない

    def test_errors_list(self):
        e = self._err(403, json.dumps({"errors": [{"message": "x", "title": "Forbidden", "detail": "Suspended"}]}))
        r = C.x_error_reason(e)
        self.assertIn("title=Forbidden", r)
        self.assertIn("detail=Suspended", r)

    def test_not_json_and_no_body(self):
        self.assertEqual(C.x_error_reason(self._err(403, "<html>")), "reason=(本文がJSONでない)")
        self.assertEqual(C.x_error_reason(Exception("boom")), "")

    def test_json_but_not_object(self):
        for body in ("[1, 2]", '"text"', "42", "null"):
            self.assertEqual(C.x_error_reason(self._err(500, body)), "reason=(本文がJSONでない)", body)

    def test_logged_and_still_raises(self):
        buf = io.StringIO(); old_http, old_out = C.http, sys.stderr
        def boom(url, headers=None, **k):
            raise self._err(403, json.dumps({"title": "Forbidden", "detail": "app suspended"}))
        C.http = boom; sys.stderr = buf
        try:
            with self.assertRaises(urllib.error.HTTPError):
                C.collect_x("t", dt.datetime.now(dt.timezone.utc))
        finally:
            C.http, sys.stderr = old_http, old_out
        self.assertIn("detail=app suspended", buf.getvalue())
        self.assertNotIn("Bearer", buf.getvalue())


NEC_FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "nec_1215.json")


def nec_cands():
    """12月15日のまとめ（main 75e737b）の21件を候補に戻す。番号は並びの順（0=特集）。"""
    with open(NEC_FIXTURE, encoding="utf8") as f:
        fx = json.load(f)["items"]
    out = []
    for e in fx:
        h, m = map(int, e["time"].split(":"))
        c = {k: e[k] for k in ("source", "handle", "category", "headline", "summary", "url")}
        c.update(published=dt.datetime(2026, 12, 15, h, m, tzinfo=C.JST), thumbnail=None, topic_key=C.canonical_topic_key(e.get("topic_key")))
        out.append(c)
    return out


class TopicKeyNormalize(unittest.TestCase):
    """#19 追加2：キーの言い換え・複数形をそろえる／キー無しの項目を同じ話題に付ける。12月15日の NEC 5件を1件にする。"""
    NEC = [3, 6, 7, 8, 10]

    def test_tokens_normalized(self):
        t = C.key_product_tokens
        self.assertEqual(t("nec-ai-employees"), frozenset({"nec", "employee"}))
        self.assertEqual(t("nec-ai-employee-center"), frozenset({"nec", "employee", "center"}))
        self.assertEqual(t("nec-ai-workforce"), frozenset({"nec", "employee"}))
        self.assertEqual(t("the-news-of-nec-staff"), frozenset({"nec", "employee"}))
        self.assertEqual(t("openai-dashboards"), frozenset({"dashboard"}))
        self.assertEqual(t("grok-bot-canvas"), frozenset({"grok", "bot", "canvas"}))  # as で終わる語は触らない

    def test_nec_keys_merge_openai_keys_do_not(self):
        cs = [{**cand("x", i), "topic_key": k} for i, k in enumerate(["nec-ai-employees", "nec-ai-employee-center", "nec-ai-workforce"])]
        kept, dropped = C.dedup_topics(cs)
        self.assertEqual((len(kept), len(dropped)), (1, 2))
        self.assertEqual(len({c["topic_key"] for c in cs}), 1)
        cs = [{**cand("x", i), "topic_key": k} for i, k in enumerate(["openai-chatgpt-computer-use", "openai-skydive"])]
        kept, dropped = C.dedup_topics(cs)
        self.assertEqual((len(kept), dropped), (2, []))

    def test_same_company_only_is_not_merged(self):
        # 会社名が同じなだけ・言い換えの語が1つだけでは、まとめない
        for a, b in (("nec-ai-employees", "nec-quantum"), ("nec-ai-workforce", "nec-ai-security"), ("nec-employees", "ntt-employees")):
            cs = [{**cand("x", 1), "topic_key": a}, {**cand("x", 2), "topic_key": b}]
            kept, dropped = C.dedup_topics(cs)
            self.assertEqual((len(kept), dropped), (2, []), (a, b))

    def test_same_result_in_any_order(self):
        keys = ["nec-ai-employees", "nec-ai-employee-center", "nec-ai-workforce", "openai-skydive"]
        for order in (keys, list(reversed(keys)), [keys[2], keys[0], keys[3], keys[1]]):
            cs = [{**cand("x", i), "topic_key": k} for i, k in enumerate(order)]
            C.dedup_topics(cs)
            self.assertEqual(len({c["topic_key"] for c in cs}), 2, order)

    def test_text_tokens(self):
        t = C.text_tokens
        self.assertEqual(t("NECでAI社員が急増、人数を「体」と表現"), frozenset({"nec", "employee"}))
        self.assertEqual(t("AI社員が17体から約200体に増加、IDと権限管理が課題に"), frozenset({"employee", "n17", "n200"}))
        self.assertEqual(t("AI社員の拡大で、人間の役割は委任の設計へ"), frozenset({"employee"}))
        self.assertEqual(t("売上が1,000社を超えた、3件の事例"), frozenset({"n1000"}))  # 1桁は数えない

    def test_keyless_attach_rules(self):
        base = {**cand("x", 1), "topic_key": "nec-ai-employees", "headline": "NECのAI社員だけの部署、約200体に拡大", "summary": "17体から約200体に増えた。"}
        def run(headline):
            k = {**cand("x", 2), "topic_key": None, "headline": headline}
            C.dedup_topics([base, k])
            return k["topic_key"]
        self.assertEqual(run("NECでAI社員が急増"), "nec-ai-employees")
        self.assertEqual(run("AI社員が17体から約200体に増加"), "nec-ai-employees")
        self.assertIsNone(run("AI社員の拡大で、人間の役割が変わる"))  # 「AI社員」だけでは付けない
        self.assertIsNone(run("NECが量子コンピューターを発表"))  # 会社名だけでは、まとまりの語に全部は含まれない
        self.assertIsNone(run("AI社員が200体に"))  # 数字1つでは付けない
        self.assertIsNone(run("AIだけの部署が17体から1000体規模へ"))  # 別の数字は付けない
        self.assertIsNone(run("h2"))

    def test_keyless_ambiguous_is_left_alone(self):
        a = {**cand("x", 1), "topic_key": "nec-ai-employees", "headline": "NECのAI社員"}
        b = {**cand("x", 2), "topic_key": "nec-ai-center", "headline": "NECのセンター", "summary": "AI社員 NEC"}
        b["topic_key"] = "nec-center-dept"
        k = {**cand("x", 3), "topic_key": None, "headline": "NEC AI社員のセンター"}
        C.dedup_topics([a, b, k])
        self.assertEqual(len({a["topic_key"], b["topic_key"]}), 2)
        self.assertIsNone(k["topic_key"])  # 2つのまとまりに当てはまるときは決めない

    def test_dec15_real_issue(self):
        cs = nec_cands()
        by_idx = dict(enumerate(cs))
        self.assertEqual([i for i in self.NEC if cs[i]["topic_key"]], [7, 8, 10])  # 3 と 6 はキー無し
        kept, dropped = C.dedup_topics(cs)
        left = [i for i in self.NEC if by_idx[i] in kept]
        self.assertEqual(len(left), 1, left)
        self.assertEqual(sorted(i for i in self.NEC if by_idx[i] in dropped), sorted(set(self.NEC) - set(left)))
        self.assertEqual(C.specificity_key(by_idx[left[0]]), max(C.specificity_key(by_idx[i]) for i in self.NEC))  # 最も具体的な1件が残る
        self.assertEqual([i for i, c in enumerate(cs) if c in dropped and i not in self.NEC], [])  # 巻き込まれた項目はない
        self.assertIn(by_idx[14], kept)  # OpenAI の2件は残る
        self.assertIn(by_idx[15], kept)
        self.assertIn(by_idx[1], kept)  # 17体から1000体の話は別の話
        self.assertNotEqual(by_idx[14]["topic_key"], by_idx[15]["topic_key"])

    def test_dec15_select_keeps_20_and_one_nec(self):
        cs = nec_cands()
        urls = {i: cs[i]["url"] for i in self.NEC}
        n = len(cs)
        for k in range(8):  # 除いた分を埋める、話題が別の候補
            cs.append({**cand(["x", "web"][k % 2], 900 + k), "published": dt.datetime(2026, 12, 15, 0, 1 + k, tzinfo=C.JST), "topic_key": f"filler-{k}"})
        cs.sort(key=lambda c: c["published"], reverse=True)
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        d = C.build_issue(dt.date(2026, 12, 15), f, items, False)
        self.assertEqual(C.validate(d, set()), [])
        self.assertEqual(len(d["items"]), 20)
        shown = {d["featured"]["url"]} | {i["url"] for i in d["items"]}
        self.assertEqual(len(shown & set(urls.values())), 1)
        self.assertIn("Topic dedup: dropped 4", err.getvalue())
        self.assertNotIn("topic_key", json.dumps(d, ensure_ascii=False))  # 公開データにキーは出さない


GROK_FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "grok_1214.json")


def grok_cands():
    """12月14日のまとめの21件を候補に戻す。番号は並びの順（0=特集）。"""
    with open(GROK_FIXTURE, encoding="utf8") as f:
        fx = json.load(f)["items"]
    out = []
    for e in fx:
        h, m = map(int, e["time"].split(":"))
        c = {k: e[k] for k in ("source", "handle", "category", "headline", "summary", "url")}
        c.update(published=dt.datetime(2026, 12, 14, h, m, tzinfo=C.JST), thumbnail=None, topic_key=C.canonical_topic_key(e.get("topic_key")))
        out.append(c)
    return out


class KeylessBroadProduct(unittest.TestCase):
    """#121 ナオのレビュー NG：キー無しの仮のキーが製品名だけだと、同じ製品の別の話に付いて消える。"""

    def test_review_reproduction(self):
        a = {**cand("x", 1), "topic_key": "grok-bot-canva", "headline": "GrokBotがCanva資料の内容を理解し、要望に応じてページを追記"}
        b = {**cand("x", 2), "topic_key": None, "headline": "Grok Botのボイスチャットを作戦会議や通訳に使う方法"}
        kept, dropped = C.dedup_topics([a, b])
        self.assertEqual((len(kept), dropped), (2, []))
        self.assertIsNone(b["topic_key"])

    def test_product_only_provisional_keys_are_not_attached(self):
        for toks in ({"grok", "bot"}, {"chatgpt", "claude"}, {"grokbot", "claude"}, {"claude", "code", "duet"}, {"grok", "bot", "employee"}, {"grok", "bot", "n200"}):
            self.assertFalse(C.provisional_ok(frozenset(toks)), toks)
        for toks in ({"nec", "employee"}, {"employee", "n17", "n200"}, {"grok", "bot", "canva", "page"}):
            self.assertEqual(C.provisional_ok(frozenset(toks)), True, toks)

    def test_dec14_real_issue_grok_two_items_stay(self):
        cs = grok_cands()
        self.assertIn("Canva", cs[7]["headline"])
        self.assertIn("ボイスチャット", cs[18]["headline"])
        self.assertIsNone(cs[18]["topic_key"])
        kept, dropped = C.dedup_topics(cs)
        self.assertIn(cs[7], kept)
        self.assertIn(cs[18], kept)
        self.assertIsNone(cs[18]["topic_key"])
        self.assertEqual([i for i, c in enumerate(cs) if c in dropped and not (i == 13)], [])  # 除かれるのは、キー有りどうしの Claude Duet（13）だけ

    def test_dec14_select_keeps_20(self):
        cs = grok_cands()
        f, items = C.select(cs, no_x=False)
        self.assertEqual(len(items), 20)


class FeaturedThumbnail(unittest.TestCase):
    def make(self, thumb):
        cs = [cand("web", 0, thumb=thumb), cand("web", 30, thumb=thumb)] + [cand("x", i, thumb=thumb) for i in range(1, 22)]
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        d = C.build_issue(dt.date(2026, 12, 31), f, items, False)
        return d, {c["url"]: c for c in cs}

    def assert_same_as_items(self, d, by_url, expected=None):
        f = d["featured"]
        self.assertEqual(list(f), C.ITEM_KEYS)
        self.assertEqual(f, C.to_item(by_url[f["url"]]))
        if expected is None:
            self.assertEqual(f["thumbnail"], C.fallback_thumb(f["url"]))
        else:
            self.assertEqual(f["thumbnail"], expected)
        for i in d["items"]:
            self.assertEqual(i["thumbnail"], expected if expected is not None else C.fallback_thumb(i["url"]))
        self.assertEqual(C.validate(d, set()), [])

    def test_featured_real_image(self):
        for thumb in ("https://pbs.twimg.com/media/abc.jpg", "https://example.com/image.jpg"):
            with self.subTest(thumb=thumb):
                d, by_url = self.make(thumb)
                self.assert_same_as_items(d, by_url, thumb)

    def test_featured_x_media(self):
        thumb = "https://pbs.twimg.com/media/abc.jpg"
        cs = [cand("x", i, thumb=thumb) for i in range(1, 23)]
        err = io.StringIO(); old, sys.stderr = sys.stderr, err
        try:
            f, items = C.select(cs, no_x=False)
        finally:
            sys.stderr = old
        self.assertEqual(f["source"], "x")
        self.assertEqual(f["thumbnail"], thumb)
        self.assertEqual(C.validate(C.build_issue(dt.date(2026, 12, 31), f, items, False), set()), [])

    def test_featured_fallback(self):
        for thumb in (None, "", "https://pbs.twimg.com/card_img/1/a.jpg"):
            with self.subTest(thumb=thumb):
                d, by_url = self.make(thumb)
                self.assert_same_as_items(d, by_url)

    def test_validate_rejects_new_featured_without_thumbnail(self):
        d, _ = self.make("https://example.com/image.jpg")
        del d["featured"]["thumbnail"]
        self.assertTrue(C.validate(d, set()))
        for thumb in (None, "", 123, "https://pbs.twimg.com/card_img/1/a.jpg"):
            with self.subTest(thumb=thumb):
                d["featured"]["thumbnail"] = thumb
                self.assertTrue(C.validate(d, set()))
        d["featured"]["thumbnail"] = next(f"/thumb-fallback/{n}.jpg" for n in range(6)
                                           if f"/thumb-fallback/{n}.jpg" != C.fallback_thumb(d["featured"]["url"]))
        self.assertTrue(C.validate(d, set()))
        d["featured"]["thumbnail"] = "https://example.com/image.jpg"
        d["featured"]["unknown"] = "x"
        self.assertTrue(C.validate(d, set()))

    def test_legacy_featured_only_allowed_for_saved_issues(self):
        d, _ = self.make(None)
        del d["featured"]["thumbnail"]
        self.assertTrue(C.validate(d, set()))
        self.assertEqual(C.validate(d, set(), allow_legacy_featured=True), [])
        import tempfile, subprocess
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "issue.json")
            d["date"] = "2099-12-31"
            with open(p, "w", encoding="utf8") as fh:
                json.dump(d, fh, ensure_ascii=False)
            r = subprocess.run([sys.executable, "-B", C.__file__, "--validate", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            d["featured"]["thumbnail"] = ""
            with open(p, "w", encoding="utf8") as fh:
                json.dump(d, fh, ensure_ascii=False)
            r = subprocess.run([sys.executable, "-B", C.__file__, "--validate", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


# 朝の workflow は test_collect.py だけを実行するので、費用レポートのテストもここで読み込む。
def load_tests(loader, tests, pattern):
    # discover（pattern あり）は test_cost_report.py を別に読み込むので、重複させない。
    if pattern is None:
        import test_cost_report
        tests.addTests(loader.loadTestsFromModule(test_cost_report))
    return tests


if __name__ == "__main__":
    unittest.main()
