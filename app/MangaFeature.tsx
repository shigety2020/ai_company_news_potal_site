import { preload } from "react-dom";
import type { MangaEpisode } from "../lib/mangaEpisodes";

const SERIES_TITLE = "ビジネスマンガ『AI社員、入社しました』";

/**
 * 「今日の特集」／「この日の特集」。その日の週（日曜〜土曜）のマンガ紹介記事のカードと、ほかの話の小さな一覧。
 * 設定は config/manga-episodes.json。外部リンクはすべて別タブ（noopener noreferrer）。
 */
export default function MangaFeature({
  current,
  others,
  isLatestEpisode,
  isLatestIssue,
}: {
  current: MangaEpisode;
  others: MangaEpisode[];
  isLatestEpisode: boolean;
  isLatestIssue: boolean;
}) {
  if (current.image) preload(current.image, { as: "image", fetchPriority: "high" });
  const summary = current.summary?.trim();
  return (
    <section className="manga-feature" aria-labelledby="manga-feature-heading">
      <h2 className="manga-feature-heading" id="manga-feature-heading">
        {isLatestIssue ? "今日の特集" : "この日の特集"}
        <span className="sub">{SERIES_TITLE}</span>
      </h2>
      <a
        className={current.image ? "manga-card" : "manga-card manga-card-no-thumb"}
        href={current.articleUrl}
        target="_blank"
        rel="noopener noreferrer"
      >
        {current.image && (
          <div className="manga-thumb">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={current.image}
              alt={current.imageAlt ?? ""}
              width={1280}
              height={670}
              fetchPriority="high"
            />
          </div>
        )}
        <div className="manga-body">
          <p className="manga-kicker">
            {isLatestEpisode ? "最新話 " : ""}第{current.episode}話の紹介記事
          </p>
          <h3 className="manga-title">
            第{current.episode}話「{current.title}」
          </h3>
          {summary && <p className="manga-summary">{summary}</p>}
          <p className="manga-more">
            紹介記事を読む<span aria-hidden="true"> →</span>
            <span className="sr-only">（新しいタブで開きます）</span>
          </p>
        </div>
      </a>
      {others.length > 0 && (
        <nav className="manga-past" aria-label={isLatestEpisode ? "マンガの過去の話" : "マンガのほかの話"}>
          <span className="manga-past-label">{isLatestEpisode ? "過去の話" : "ほかの話"}</span>
          <ul className="manga-past-list">
            {others.map((ep) => (
              <li key={ep.episode}>
                <a
                  className="manga-past-link"
                  href={ep.articleUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span className="ep">第{ep.episode}話</span>
                  <span aria-hidden="true" className="ext">↗</span>
                  <span className="sr-only">：{ep.title}（紹介記事・新しいタブで開きます）</span>
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </section>
  );
}
