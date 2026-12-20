import { existsSync } from "node:fs";
import path from "node:path";
import raw from "../config/manga-episodes.json";
import { getMangaForDate as findMangaForDate, loadMangaEpisodes } from "./mangaEpisodesLoader";

export type {
  MangaEpisode,
  MangaEpisodes,
  MangaForDate,
  MangaLatestEpisode,
} from "./mangaEpisodesLoader";

/** 読み込み時に確かめる（形が違う・https の chapro.jp でない・画像が無いと、ここで例外になって build が止まる）。 */
export const mangaEpisodes = loadMangaEpisodes(raw, (publicPath) =>
  existsSync(path.join(process.cwd(), "public", publicPath)),
);

/** 日付 date（YYYY-MM-DD）の週のマンガ。どの話よりも前なら null。 */
export function getMangaForDate(date: string) {
  return findMangaForDate(mangaEpisodes, date);
}
