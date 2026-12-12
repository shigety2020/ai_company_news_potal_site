import raw from "../config/manga-feature.json";

/** #17 があとで articleUrl / title / summary / image / imageAlt / past[] を足せるよう、既知の項目だけを見る。 */
export type MangaFeatureCurrent = {
  episode: number;
  workUrl: string;
};

export type MangaFeatureConfig = {
  current: MangaFeatureCurrent;
};

function isPositiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}

/** マンガの公開先。第5話から ai-studio.chapro.jp に移った。これ以外のホストは通さない。 */
const ALLOWED_HOSTS = new Set(["chapro.jp", "ai-studio.chapro.jp"]);

function isChaproHttpsUrl(value: unknown): value is string {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && ALLOWED_HOSTS.has(url.hostname);
  } catch {
    return false;
  }
}

function loadMangaFeature(data: unknown): MangaFeatureConfig {
  if (!data || typeof data !== "object" || !("current" in data)) {
    throw new Error("config/manga-feature.json: current がありません");
  }

  const current = (data as { current: unknown }).current;
  if (!current || typeof current !== "object") {
    throw new Error("config/manga-feature.json: current がありません");
  }

  const episode = (current as { episode?: unknown }).episode;
  const workUrl = (current as { workUrl?: unknown }).workUrl;

  if (!isPositiveInteger(episode)) {
    throw new Error(
      "config/manga-feature.json: current.episode は 1 以上の整数である必要があります",
    );
  }
  if (!isChaproHttpsUrl(workUrl)) {
    throw new Error(
      "config/manga-feature.json: current.workUrl は chapro.jp か ai-studio.chapro.jp の https URL である必要があります",
    );
  }

  return { current: { episode, workUrl } };
}

export const mangaFeature = loadMangaFeature(raw);
