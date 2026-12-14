/**
 * #17-1: TOP の「今日の特集」（マンガ最新話の紹介記事）と「過去の話」の設定を読み込んで確かめる。
 * 設定は config/manga-episodes.json。話ごとに 1 件を足すだけで、最新話は話数がいちばん大きいもの、
 * それより前の話はすべて「過去の話」として新しい順に並ぶ（第6話を足すときは 1 件足すだけ）。
 * フッターの「マンガ」リンク（config/manga-feature.json）とは別のファイル。
 */
export type MangaEpisode = {
  episode: number;
  title: string;
  /** 紹介記事（公開ページ）の URL。作品ページの workUrl とは別。 */
  articleUrl: string;
};

export type MangaLatestEpisode = MangaEpisode & {
  summary: string;
  /**
   * public 配下の手元配置の画像（例 /manga/ep05.webp）。外部 URL は使わない。
   * 画像がまだ届いていない週は書かない（サムネなしのカードで出る）。書いたら imageAlt も必須で、ファイルが public に無いと build が止まる。
   */
  image?: string;
  imageAlt?: string;
};

export type MangaEpisodes = {
  latest: MangaLatestEpisode;
  /** 最新話より前の話すべて。新しい順。 */
  past: MangaEpisode[];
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
    return raw;
  });

  episodes.sort((a, b) => (b.episode as number) - (a.episode as number));
  const [latestRaw, ...pastRaw] = episodes;

  if (!isNonEmptyString(latestRaw.summary)) fail("最新話の summary が空です");
  let image: string | undefined;
  let imageAlt: string | undefined;
  if (latestRaw.image !== undefined) {
    if (!isLocalMangaImagePath(latestRaw.image)) {
      fail("最新話の image は /manga/ 配下の手元配置の画像パス（例 /manga/ep05.webp）である必要があります");
    }
    if (!isNonEmptyString(latestRaw.imageAlt)) fail("最新話に image があるときは imageAlt が必要です");
    if (!imageExists(latestRaw.image)) {
      fail(`最新話の image（${latestRaw.image}）が public にありません`);
    }
    image = latestRaw.image;
    imageAlt = latestRaw.imageAlt;
  } else if (latestRaw.imageAlt !== undefined) {
    fail("最新話に imageAlt があるのに image がありません");
  }

  return {
    latest: {
      episode: latestRaw.episode as number,
      title: latestRaw.title as string,
      articleUrl: latestRaw.articleUrl as string,
      summary: latestRaw.summary,
      ...(image ? { image, imageAlt } : {}),
    },
    past: pastRaw.map((p) => ({
      episode: p.episode as number,
      title: p.title as string,
      articleUrl: p.articleUrl as string,
    })),
  };
}
