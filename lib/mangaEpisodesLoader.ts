/**
 * マンガ特集枠（マンガ紹介記事）と「過去の話」／「ほかの話」の設定を読み込んで確かめる。
 * 設定は config/manga-episodes.json。話ごとに 1 件を足すだけで、最新話は話数がいちばん大きいもの。
 * 各話の startDate（その週の日曜）で、日付ページ（?date=）に出す話を決める（getMangaForDate）。
 * フッターの「マンガ」リンク（config/manga-feature.json）とは別のファイル。
 */
export type MangaEpisode = {
  episode: number;
  /** この話を出す週の始まり（日曜、YYYY-MM-DD）。 */
  startDate: string;
  title: string;
  /** 紹介記事（公開ページ）の URL。作品ページの workUrl とは別。 */
  articleUrl: string;
  /** 紹介文。なければカードに出さない。 */
  summary?: string;
  /**
   * public 配下の手元配置の画像（例 /manga/ep05.webp）。外部 URL は使わない。
   * 画像がまだ届いていない週は書かない（サムネなしのカードで出る）。書いたら imageAlt も必須で、ファイルが public に無いと build が止まる。
   */
  image?: string;
  imageAlt?: string;
};

/** 最新話。これまでどおり summary は必須。 */
export type MangaLatestEpisode = MangaEpisode & {
  summary: string;
};

export type MangaEpisodes = {
  latest: MangaLatestEpisode;
  /** 最新話より前の話すべて。新しい順。 */
  past: MangaEpisode[];
  /** すべての話。新しい順。 */
  all: MangaEpisode[];
};

/** 日付ページに出すマンガ。 */
export type MangaForDate = {
  current: MangaEpisode;
  /** current 以外のすべての話。新しい順。 */
  others: MangaEpisode[];
  isLatestEpisode: boolean;
};
const FILE = "config/manga-episodes.json";

function fail(message: string): never {
  throw new Error(`${FILE}: ${message}`);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPositiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

/** https で、ホスト名が chapro.jp と完全に同じ URL だけを通す（サブドメインや似たホスト名は通さない）。 */
export function isChaproHttpsUrl(value: unknown): value is string {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "chapro.jp";
  } catch {
    return false;
  }
}

/** /manga/ep05.webp のような、public 配下の手元配置パスだけを通す（外部 URL や .. は通さない）。 */
function isLocalMangaImagePath(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^\/manga\/[A-Za-z0-9_-]+\.(webp|png|jpg|jpeg)$/.test(value)
  );
}


const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** YYYY-MM-DD で、実在する日付か。 */
export function isCalendarDate(value: unknown): value is string {
  if (typeof value !== "string" || !DATE_RE.test(value)) return false;
  const [y, m, d] = value.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

function isSunday(value: string): boolean {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).getUTCDay() === 0;
}

export function loadMangaEpisodes(
  data: unknown,
  imageExists: (publicPath: string) => boolean,
): MangaEpisodes {
  if (!isRecord(data) || !Array.isArray(data.episodes) || data.episodes.length === 0) {
    fail("episodes（1 件以上の配列）がありません");
  }

  const seen = new Set<number>();
  const episodes = data.episodes.map((raw: unknown, index: number) => {
    const where = `episodes[${index}]`;
    if (!isRecord(raw)) fail(`${where} がオブジェクトではありません`);
    if (!isPositiveInteger(raw.episode)) fail(`${where}.episode は 1 以上の整数である必要があります`);
    if (seen.has(raw.episode)) fail(`${where}.episode（${raw.episode}）が重複しています`);
    seen.add(raw.episode);
    if (!isNonEmptyString(raw.title)) fail(`${where}.title が空です`);
    if (!isChaproHttpsUrl(raw.articleUrl)) {
      fail(`${where}.articleUrl は chapro.jp の https URL である必要があります`);
    }
    if (!isCalendarDate(raw.startDate)) {
      fail(`${where}.startDate は実在する日付（YYYY-MM-DD）である必要があります`);
    }
    if (!isSunday(raw.startDate)) {
      fail(`${where}.startDate（${raw.startDate}）は週の始まりの日曜日である必要があります`);
    }
    if (index > 0) {
      const prev = (data.episodes as unknown[])[index - 1] as Record<string, unknown>;
      if (typeof prev.startDate === "string" && !(prev.startDate > raw.startDate)) {
        fail(`${where}.startDate（${raw.startDate}）は前の話より古い日付にして、新しい順に並べる必要があります`);
      }
    }
    return raw;
  });

  episodes.sort((a, b) => (b.episode as number) - (a.episode as number));
  const all = episodes.map((e, index) => normalizeEpisode(e, `第${e.episode}話`, imageExists));
  const [latest, ...past] = all;
  if (!isNonEmptyString(latest.summary)) fail("最新話の summary が空です");

  return {
    latest: { ...latest, summary: latest.summary },
    past,
    all,
  };
}

function normalizeEpisode(
  raw: Record<string, unknown>,
  label: string,
  imageExists: (publicPath: string) => boolean,
): MangaEpisode {
  let summary: string | undefined;
  if (raw.summary !== undefined) {
    if (!isNonEmptyString(raw.summary)) fail(`${label}の summary は空でない文字列である必要があります`);
    summary = raw.summary;
  }
  let image: string | undefined;
  let imageAlt: string | undefined;
  if (raw.image !== undefined) {
    if (!isLocalMangaImagePath(raw.image)) {
      fail(`${label}の image は /manga/ 配下の手元配置の画像パス（例 /manga/ep05.webp）である必要があります`);
    }
    if (!isNonEmptyString(raw.imageAlt)) fail(`${label}に image があるときは imageAlt が必要です`);
    if (!imageExists(raw.image)) fail(`${label}の image（${raw.image}）が public にありません`);
    image = raw.image;
    imageAlt = raw.imageAlt;
  } else if (raw.imageAlt !== undefined) {
    fail(`${label}に imageAlt があるのに image がありません`);
  }

  return {
    episode: raw.episode as number,
    startDate: raw.startDate as string,
    title: raw.title as string,
    articleUrl: raw.articleUrl as string,
    ...(summary ? { summary } : {}),
    ...(image ? { image, imageAlt } : {}),
  };
}

/**
 * 日付 date（YYYY-MM-DD）の週のマンガ。startDate <= date のうち、いちばん新しい話。
 * どの話よりも前（いちばん古い startDate より前）なら null。
 */
export function getMangaForDate(episodes: MangaEpisodes, date: string): MangaForDate | null {
  const index = episodes.all.findIndex((ep) => ep.startDate <= date);
  if (index < 0) return null;
  const current = episodes.all[index];
  return {
    current,
    others: episodes.all.filter((ep) => ep.episode !== current.episode),
    isLatestEpisode: current.episode === episodes.latest.episode,
  };
}
