import { preload } from "react-dom";
import { mangaEpisodes } from "../lib/mangaEpisodes";

const SERIES_TITLE = "ビジネスマンガ『AI社員、入社しました』";

/**
 * #17-1: TOP（?date= なし）の「今日の特集」。マンガ最新話の紹介記事のカードと、過去の話の小さな一覧。
 * 設定は config/manga-episodes.json。外部リンクはすべて別タブ（noopener noreferrer）。
 */
export default function MangaFeature() {
  const { latest, past } = mangaEpisodes;
  if (latest.image) preload(latest.image, { as: "image", fetchPriority: "high" });
  return (
    <section className="manga-feature" aria-labelledby="manga-feature-heading">
      <h2 className="manga-feature-heading" id="manga-feature-heading">
        今日の特集<span className="sub">{SERIES_TITLE}</span>
      </h2>
      <a
        className={latest.image ? "manga-card" : "manga-card manga-card-no-thumb"}
        href={latest.articleUrl}
        target="_blank"
        rel="noopener noreferrer"
      >
        {latest.image && (
          <div className="manga-thumb">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={latest.image}
              alt={latest.imageAlt ?? ""}
              width={1280}
              height={670}
              fetchPriority="high"
            />
          </div>
        )}
        <div className="manga-body">
          <p className="manga-kicker">最新話 第{latest.episode}話の紹介記事</p>
          <h3 className="manga-title">
            第{latest.episode}話「{latest.title}」
          </h3>
          <p className="manga-summary">{latest.summary}</p>
          <p className="manga-more">
            紹介記事を読む<span aria-hidden="true"> →</span>
            <span className="sr-only">（新しいタブで開きます）</span>
          </p>
        </div>
      </a>
      {past.length > 0 && (
        <nav className="manga-past" aria-label="マンガの過去の話">
          <span className="manga-past-label">過去の話</span>
          <ul className="manga-past-list">
            {past.map((ep) => (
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
