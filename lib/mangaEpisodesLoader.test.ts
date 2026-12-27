import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { getMangaForDate, loadMangaEpisodes } from "./mangaEpisodesLoader.ts";

const root = process.cwd();
const raw = JSON.parse(readFileSync(path.join(root, "config/manga-episodes.json"), "utf8"));
const hasFile = (p: string) => existsSync(path.join(root, "public", p));
const loaded = loadMangaEpisodes(raw, hasFile);

const clone = () => JSON.parse(JSON.stringify(raw));

test("設定ファイルが読めて、7話が新しい順に並ぶ", () => {
  assert.deepEqual(loaded.all.map((e) => e.episode), [7, 6, 5, 4, 3, 2, 1]);
  assert.equal(loaded.latest.episode, 7);
  assert.deepEqual(loaded.past.map((e) => e.episode), [6, 5, 4, 3, 2, 1]);
});

const cases: [string, number | null][] = [
  ["2026-12-27", 7],
  ["2026-12-26", 6],
  ["2026-12-20", 6],
  ["2026-12-19", 5],
  ["2026-12-13", 5],
  ["2026-12-12", 4],
  ["2026-12-06", 4],
  ["2026-12-05", 3],
  ["2026-11-29", 3],
  ["2026-11-28", 2],
  ["2026-11-22", 2],
  ["2026-11-21", 1],
  ["2026-11-15", 1],
  ["2026-11-14", null],
  ["2026-01-01", null],
  ["2027-01-01", 7],
];
for (const [date, ep] of cases) {
  test(`${date} はその週の話 ${ep ?? "なし"}`, () => {
    const r = getMangaForDate(loaded, date);
    if (ep === null) {
      assert.equal(r, null);
    } else {
      assert.ok(r);
      assert.equal(r.current.episode, ep);
      assert.equal(r.isLatestEpisode, ep === 7);
      assert.deepEqual(
        r.others.map((e) => e.episode),
        [7, 6, 5, 4, 3, 2, 1].filter((n) => n !== ep),
      );
    }
  });
}

test("第1〜7話すべてに summary・image・imageAlt がある", () => {
  for (const e of loaded.all) {
    assert.ok(e.summary && e.summary.length > 0, `第${e.episode}話 summary`);
    assert.equal(e.image, `/manga/ep0${e.episode}.webp`);
    assert.equal(e.imageAlt, `ビジネスマンガ『AI社員、入社しました』第${e.episode}話「${e.title}」の紹介画像`);
    assert.ok(hasFile(e.image!));
  }
});

test("過去の話の summary・image がなくても読める（fallback）", () => {
  const d = clone();
  const ep2 = d.episodes.find((e: { episode: number }) => e.episode === 2);
  delete ep2.summary;
  delete ep2.image;
  delete ep2.imageAlt;
  const l = loadMangaEpisodes(d, hasFile);
  const r = getMangaForDate(l, "2026-11-22");
  assert.ok(r);
  assert.equal(r.current.episode, 2);
  assert.equal(r.current.summary, undefined);
  assert.equal(r.current.image, undefined);
});

test("startDate が不正な日付なら止まる", () => {
  const d = clone();
  d.episodes[0].startDate = "2026-02-30";
  assert.throws(() => loadMangaEpisodes(d, hasFile), /startDate/);
  const d2 = clone();
  d2.episodes[1].startDate = "2026/12/13";
  assert.throws(() => loadMangaEpisodes(d2, hasFile), /startDate/);
});

test("startDate が日曜日でなければ止まる", () => {
  const d = clone();
  d.episodes[1].startDate = "2026-12-14";
  assert.throws(() => loadMangaEpisodes(d, hasFile), /日曜日/);
});

test("startDate が新しい順でなければ止まる", () => {
  const d = clone();
  [d.episodes[1], d.episodes[2]] = [d.episodes[2], d.episodes[1]];
  assert.throws(() => loadMangaEpisodes(d, hasFile), /startDate/);
  const d2 = clone();
  d2.episodes[1].startDate = d2.episodes[0].startDate;
  assert.throws(() => loadMangaEpisodes(d2, hasFile), /startDate/);
});

test("image があるのに imageAlt がない、または画像ファイルがないと止まる", () => {
  const d = clone();
  delete d.episodes[5].imageAlt;
  assert.throws(() => loadMangaEpisodes(d, hasFile), /imageAlt/);
  const d2 = clone();
  d2.episodes[5].image = "/manga/missing.webp";
  assert.throws(() => loadMangaEpisodes(d2, hasFile), /public/);
});
