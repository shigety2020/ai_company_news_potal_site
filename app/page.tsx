import { headers } from "next/headers";
import { preload } from "react-dom";
import { findAdjacentDates, issueOrdinal } from "../lib/daily";
import MangaFeature from "./MangaFeature";
import { getMangaForDate } from "../lib/mangaEpisodes";
import ThumbImg from "./thumb-img";
import { HeaderConsultButton } from "./ConsultCta";
import ConsultBox from "./ConsultBox";

export const dynamic = "force-dynamic";

type Category = "作り方" | "ツール" | "事例";

type Source = "x" | "youtube" | "web";

type DailyItem = {
  time: string;
  headline: string;
  summary: string;
  handle: string;
  category: Category;
  url: string;
  source?: Source;
  sourceLabel?: string;
  /** TOC thumbnail URL (develop). Empty/legacy single fallback → URL-hash /thumb-fallback/0..5.jpg. */
  thumbnail?: string | null;
  image?: string | null;
};

type DailyResponse = {
  date: string;
  featured: DailyItem | null;
  items: DailyItem[];
};

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const CATEGORIES: Category[] = ["作り方", "ツール", "事例"];
/** PB5 chips: fixed order (not sorted). */
const CHIP_ORDER: Category[] = ["事例", "ツール", "作り方"];
/** #17-1: TOP は「#01（その日の注目ニュース）1件 + 一覧19件」で、合わせて20件。 */
const TOP_LIST_MAX = 19;

function jstDate(d = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
}

const WEEKDAYS_JA = ["日", "月", "火", "水", "木", "金", "土"] as const;

/** 「2026年11月23日（月）号」。ゼロ埋めなし、曜日は号の日付（今日ではない）。 */
function formatIssueDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${y}年${m}月${d}日（${WEEKDAYS_JA[weekdaySun0(iso)]}）号`;
}

function formatVol(n: number): string {
  return `VOL.${String(n).padStart(3, "0")}`;
}

/** Shift YYYY-MM-DD by delta days in calendar (UTC noon to avoid TZ edge). */
function shiftDate(iso: string, delta: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + delta, 12, 0, 0));
  const yy = dt.getUTCFullYear();
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

/** Weekday index Sun=0 … Sat=6. */
function weekdaySun0(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d, 12, 0, 0)).getUTCDay();
}

/** Featured-issue masthead rotates by weekday. */
function featuredMastheadSrc(iso: string): string {
  return `/masthead/${weekdaySun0(iso)}.jpg`;
}

/** Alt text for /masthead/0..6.jpg, indexed by the issue date's weekday (Sun=0 … Sat=6). */
const MASTHEAD_ALTS = [
  "窓辺のデスクにノートとコーヒー",
  "白い壁の机にノートパソコンと黄色い付箋",
  "窓辺に並ぶ鉢植えの観葉植物",
  "窓辺の机にヘッドホンとノート",
  "白いカップ",
  "窓辺のキーボードとマグカップ",
  "観葉植物とコーヒーのある木の机に開いたノート",
] as const;

/** Featured-issue masthead alt; same weekday index as featuredMastheadSrc (issue date, not today). */
function featuredMastheadAlt(iso: string): string {
  return MASTHEAD_ALTS[weekdaySun0(iso)];
}

/** Empty-issue masthead is a single fixed photo. */
function emptyMastheadSrc(): string {
  return "/masthead-empty.jpg";
}

const EMPTY_MASTHEAD_ALT = "白い本の上に置いたべっ甲柄のメガネ";

function emptyDaily(date: string): DailyResponse {
  return { date, featured: null, items: [] };
}

function itemKey(item: DailyItem): string {
  return `${item.url}::${item.headline}`;
}

async function getBaseUrl(): Promise<string> {
  try {
    const h = await headers();
    const host = h.get("x-forwarded-host") ?? h.get("host");
    if (host) {
      const proto =
        h.get("x-forwarded-proto") ??
        (host.includes("localhost") || host.startsWith("127.") ? "http" : "https");
      return `${proto}://${host}`;
    }
  } catch {
    /* no request context (e.g. build) */
  }
  if (process.env.VERCEL_URL) return `https://${process.env.VERCEL_URL}`;
  return "http://localhost:3000";
}

async function getDaily(date: string, category?: Category): Promise<DailyResponse> {
  try {
    const base = await getBaseUrl();
    const q = category ? `&category=${encodeURIComponent(category)}` : "";
    const res = await fetch(`${base}/api/daily?date=${date}${q}`, { cache: "no-store" });
    if (!res.ok) return emptyDaily(date);
    const data = (await res.json()) as DailyResponse;
    return {
      date: data.date ?? date,
      featured: data.featured ?? null,
      items: Array.isArray(data.items) ? data.items : [],
    };
  } catch {
    return emptyDaily(date);
  }
}

/** How far `/` walks back looking for an issue with content. */
const LATEST_LOOKBACK_DAYS = 14;

/**
 * Latest issue with content, walking back one day at a time from `fromDate`.
 * Falls back to the (empty) issue of `fromDate` when nothing is found.
 * TODO(PB5): replace this walk with the API's `prevDate` once /api/daily returns it.
 */
async function findLatestIssue(fromDate: string): Promise<DailyResponse> {
  for (let i = 0; i <= LATEST_LOOKBACK_DAYS; i++) {
    const data = await getDaily(shiftDate(fromDate, -i));
    if (data.items.length > 0) return data;
  }
  return emptyDaily(fromDate);
}

function Photo({ src, alt }: { src: string; alt: string }) {
  preload(src, { as: "image", fetchPriority: "high" });
  return (
    <div className="photo">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={alt} fetchPriority="high" />
    </div>
  );
}

function Featured({
  item,
  date,
  isLatest,
  showLatestLink,
}: {
  item: DailyItem | null;
  date: string;
  isLatest: boolean;
  showLatestLink: boolean;
}) {
  const photoSrc = item ? featuredMastheadSrc(date) : emptyMastheadSrc();
  const photoAlt = item ? featuredMastheadAlt(date) : EMPTY_MASTHEAD_ALT;
  return (
    <section className="featured" aria-label="本日の特集">
      <Photo src={photoSrc} alt={photoAlt} />
      {item ? (
        <a className="featured-body story" href={item.url} target="_blank" rel="noreferrer">
          <p className="kicker">{isLatest ? "今日の特集" : "この号の特集"} 01</p>
          <h2 className="featured-headline">{item.headline}</h2>
          <p className="summary">{item.summary}</p>
          <p className="read-more">続きを読む →</p>
        </a>
      ) : (
        <EmptyIssueBody showLatestLink={showLatestLink} />
      )}
    </section>
  );
}

/**
 * Empty issue (items empty): one line + link to the latest issue with content.
 * The link is hidden when no issue with content was found (it would point to this same page).
 */
function EmptyIssueBody({ showLatestLink }: { showLatestLink: boolean }) {
  return (
    <div className="featured-body">
      <h2 className="featured-headline">この日は収集できませんでした</h2>
      {showLatestLink && (
        <a className="latest-link" href="/">
          最新の号へ →
        </a>
      )}
    </div>
  );
}


/** TOC source line. Missing source treated as x (main-compatible). */
function formatViaParts(item: DailyItem): { full: string; label: string; name: string | null } {
  const source: Source =
    item.source === "youtube" || item.source === "web" || item.source === "x"
      ? item.source
      : "x";
  const sourceLabel =
    item.sourceLabel?.trim() ||
    (source === "youtube" ? "YouTube" : source === "web" ? "Web" : "X");
  const raw = (item.handle ?? "").trim();
  if (!raw) {
    const full = `via ${sourceLabel}`;
    return { full, label: full, name: null };
  }
  const name = source === "x" ? (raw.startsWith("@") ? raw : `@${raw}`) : raw;
  const label = `via ${sourceLabel} · `;
  return { full: `${label}${name}`, label, name };
}

function ViaLine({ item }: { item: DailyItem }) {
  const { full, label, name } = formatViaParts(item);
  return (
    <p className="via" title={full}>
      <span className="via-label">{label}</span>{name ? <span className="via-name">{name}</span> : null}
    </p>
  );
}

const THUMB_FALLBACK_COUNT = 6;

/** Stable positive hash for URL → fixed fallback index. */
function stableHash(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) {
    h = (Math.imul(h, 31) + s.charCodeAt(i)) >>> 0;
  }
  return h;
}

function thumbFallbackForUrl(url: string): string {
  return `/thumb-fallback/${stableHash(url || "") % THUMB_FALLBACK_COUNT}.jpg`;
}

/** Prefer acquired thumbnail; empty or legacy `/thumb-fallback.jpg` → URL-hash 0..5. */
function resolveThumb(item: DailyItem): string {
  const t = (item.thumbnail ?? "").trim();
  if (t && t !== "/thumb-fallback.jpg") return t;
  return thumbFallbackForUrl(item.url);
}

function IndexStory({ item }: { item: DailyItem }) {
  const thumb = resolveThumb(item);
  return (
    <a className="story" href={item.url} target="_blank" rel="noreferrer">
      <div className="kicker-row">
        <time className="time" dateTime={item.time}>
          {item.time}
        </time>
        <span className="kicker">{item.category}</span>
      </div>
      <div className="item-row">
        <div className="item-thumb" aria-hidden="true">
          <ThumbImg src={thumb} fallback={thumbFallbackForUrl(item.url)} />
        </div>
        <div className="item-copy">
          <h2 className="item-headline">{item.headline}</h2>
          <p className="item-summary">{item.summary}</p>
          <ViaLine item={item} />
        </div>
      </div>
    </a>
  );
}

/** #17-1: TOP の #01。これまで「今日の特集」に入っていたその日の注目ニュースを、一覧の先頭に大きく置く。 */
function LeadStory({ item, isLatest = true }: { item: DailyItem; isLatest?: boolean }) {
  const label = isLatest ? "今日の注目ニュース" : "この日の注目ニュース";
  return (
    <section className="lead01" aria-label={label}>
      <a className="story" href={item.url} target="_blank" rel="noreferrer">
        <span className="lead01-num">01</span>
        <div className="lead01-copy">
          <p className="lead01-kicker">{label}</p>
          <div className="lead01-thumb" aria-hidden="true">
            <ThumbImg src={resolveThumb(item)} fallback={thumbFallbackForUrl(item.url)} />
          </div>
          <h2 className="lead01-headline">{item.headline}</h2>
          <p className="lead01-summary">{item.summary}</p>
        </div>
      </a>
    </section>
  );
}

/** PB5: category chips (single select). Real links so back/share keep the state. */
function CategoryChips({
  date,
  selected,
  counts,
  total,
  keepDate,
}: {
  date: string;
  selected: Category | null;
  counts: Record<Category, number>;
  total: number;
  /** ?date= なし（/）では日付をつけず、絞り込んでも / のまま。?date= ありなら、その日付のまま絞り込む。 */
  keepDate: boolean;
}) {
  const base = keepDate ? `/?date=${date}` : "/";
  const catHref = (c: Category) =>
    keepDate ? `${base}&category=${encodeURIComponent(c)}` : `/?category=${encodeURIComponent(c)}`;
  const chips: { label: string; href: string; on: boolean; count: number }[] = [
    { label: "すべて", href: base, on: selected === null, count: total },
    ...CHIP_ORDER.map((c) => ({
      label: c,
      href: catHref(c),
      on: selected === c,
      count: counts[c],
    })),
  ];
  return (
    <nav className="cat-chips" aria-label="カテゴリで絞る">
      {chips.map((c) => (
        <a
          key={c.label}
          className={c.on ? "cat-chip on" : "cat-chip"}
          href={c.href}
          aria-current={c.on ? "true" : undefined}
        >
          {c.on && <span aria-hidden="true">✓ </span>}
          {c.label}
          <span className="cat-chip-count">{c.count}</span>
        </a>
      ))}
    </nav>
  );
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ date?: string; category?: string }>;
}) {
  const { date: dateParam, category: categoryParam } = await searchParams;
  const selectedCategory: Category | null = CATEGORIES.includes(categoryParam as Category)
    ? (categoryParam as Category)
    : null;
  const today = jstDate();
  const hasDateParam = Boolean(dateParam && DATE_RE.test(dateParam));
  // `/` (no date) opens the latest issue with content, not today's possibly empty one.
  const latestPromise = findLatestIssue(today);
  const [data, latest] = await Promise.all([
    hasDateParam ? getDaily(dateParam as string) : latestPromise,
    latestPromise,
  ]);
  const isEmptyIssue = data.items.length === 0;
  const hasLatestIssue = latest.items.length > 0;
  const isLatestIssue = hasLatestIssue && data.date >= latest.date;
  const featured = data.featured;
  const featuredKey = featured ? itemKey(featured) : null;
  const allItems = data.items.filter((item) => itemKey(item) !== featuredKey);
  // #17-1: TOP は、マンガ枠と #01 の形にする。
  // 最新日の ?date=<最新日> も TOP と同じ扱いにする（前号の「次号」やバックナンバーの最新日から来たとき）。
  // それより前の ?date= のまとめ・空の日は今までどおり。
  // マンガの週（日曜〜土曜）がある日は、過去の日付ページでもマンガ特集枠・#01・相談の箱の形にする。
  const mangaForDate = !isEmptyIssue ? getMangaForDate(data.date) : null;
  const showMangaLayout = mangaForDate !== null;
  const lead = showMangaLayout ? featured : null;
  // TOP は #01 + 一覧19件 = 20件。一覧が19件を超える分は、表示順（カテゴリ順）の最後から外す。
  const keptKeys = lead
    ? new Set(
        CATEGORIES.flatMap((c) => allItems.filter((item) => item.category === c))
          .slice(0, TOP_LIST_MAX)
          .map(itemKey),
      )
    : null;
  const items = keptKeys ? allItems.filter((item) => keptKeys.has(itemKey(item))) : allItems;
  const leadCategory = lead && CATEGORIES.includes(lead.category) ? lead.category : null;
  // カテゴリの件数と「すべて」にも #01 を含める。
  const categoryCounts = Object.fromEntries(
    CATEGORIES.map((c) => [
      c,
      items.filter((item) => item.category === c).length + (leadCategory === c ? 1 : 0),
    ]),
  ) as Record<Category, number>;
  const totalCount = items.length + (lead ? 1 : 0);
  // PB5: when a category is selected, list every item of that category from /api/daily?category=.
  const filtered = selectedCategory
    ? (await getDaily(data.date, selectedCategory)).items.filter(
        (item) =>
          itemKey(item) !== featuredKey && (!keptKeys || keptKeys.has(itemKey(item))),
      )
    : [];
  // TOP で絞り込んだときも、#01 のカテゴリが合えば先頭に出す（件数に含めているため）。
  const filteredLead = lead && leadCategory === selectedCategory ? lead : null;
  const filteredCount = filtered.length + (filteredLead ? 1 : 0);
  // Show every item in the issue (count is not hardcoded; works for 20 or 10).
  const sections = CATEGORIES.map((cat) => ({
    cat,
    items: items.filter((item) => item.category === cat),
  })).filter((section) => section.items.length > 0);
  // PB5: jump only to the nearest issue with content; never past today. null → no link.
  const [{ prevDate, nextDate }, volNumber] = await Promise.all([
    findAdjacentDates(data.date, today),
    issueOrdinal(data.date, today),
  ]);
  const vol = formatVol(volNumber);
  const indexNumbers = new Map<string, number>();
  let indexSeq = lead ? 1 : 0; // TOP は #01 が 01 なので、一覧は 02 から
  for (const section of sections) {
    for (const item of section.items) {
      indexSeq += 1;
      indexNumbers.set(itemKey(item), indexSeq);
    }
  }

  return (
    <>
    <div className="page">
      <div className="page-inner">
        <header className="masthead">
          <div className="masthead-left">
          <div className="masthead-brand">
            <div className="masthead-title-row">
              <div className="logo-lockup">
                <span className="logo-mark" aria-hidden="true">み</span>
                <h1 className="logo">みんなのデジタル社員</h1>
              </div>
              <p className="vol">{vol}</p>
            </div>
            <p className="disclaimer">※実在の人間の求人情報ではありません</p>
          </div>
          <div className="tagline-row">
            <p className="tagline">AI社員の話題を、毎朝まとめて</p>
          </div>
          </div>
          <HeaderConsultButton />
        </header>
        <nav className="issue-bar" aria-label="号の日付とバックナンバー">
          <p className="issue-bar-date">
            <span className="issue-vol-sp">{vol}</span>
            {formatIssueDate(data.date)}
          </p>
          <div className="issue-bar-nav">
            {prevDate ? (
              <a className="issue-bar-btn issue-bar-btn-prev" href={`/?date=${prevDate}`}>
                <span className="label-pc" aria-hidden="true">← </span>前号
              </a>
            ) : (
              <span className="issue-bar-btn issue-bar-btn-prev is-disabled" aria-disabled="true">
                <span className="label-pc" aria-hidden="true">← </span>前号
              </span>
            )}
            {nextDate ? (
              <a className="issue-bar-btn issue-bar-btn-next" href={`/?date=${nextDate}`}>
                次号<span className="label-pc" aria-hidden="true"> →</span>
              </a>
            ) : (
              <span className="issue-bar-btn issue-bar-btn-next is-disabled" aria-disabled="true">
                次号<span className="label-pc" aria-hidden="true"> →</span>
              </span>
            )}
            <a className="issue-bar-btn issue-bar-btn-list" href="/backnumber" aria-label="バックナンバー一覧">
              <span className="label-sp">一覧</span>
              <span className="label-pc">バックナンバー一覧</span>
            </a>
          </div>
        </nav>
        <main>
          {mangaForDate ? (
            <MangaFeature
              current={mangaForDate.current}
              others={mangaForDate.others}
              isLatestEpisode={mangaForDate.isLatestEpisode}
              isLatestIssue={isLatestIssue}
            />
          ) : (
            <Featured
              item={isEmptyIssue ? null : featured}
              date={data.date}
              isLatest={isLatestIssue}
              showLatestLink={hasLatestIssue}
            />
          )}
          {!isEmptyIssue && (
            <CategoryChips
              date={data.date}
              selected={selectedCategory}
              counts={categoryCounts}
              total={totalCount}
              keepDate={hasDateParam}
            />
          )}
          {!isEmptyIssue && selectedCategory && (
            <section className="cat-result" aria-label={`${selectedCategory}の記事`}>
              <p className="cat-status" role="status">
                {filteredCount > 0
                  ? `「${selectedCategory}」${filteredCount}件を表示中`
                  : `この号の「${selectedCategory}」0件`}
                {filteredCount > 0 && (
                  <a className="cat-clear" href={hasDateParam ? `/?date=${data.date}` : "/"}>
                    絞り込みを解除
                  </a>
                )}
              </p>
              {filteredLead && <LeadStory item={filteredLead} isLatest={isLatestIssue} />}
              {filtered.length > 0 ? (
                <ul className="cat-list">
                  {filtered.map((item) => (
                    <li className="index-item" key={itemKey(item)}>
                      <IndexStory item={item} />
                    </li>
                  ))}
                </ul>
              ) : filteredLead ? null : (
                <div className="cat-empty">
                  <p className="cat-empty-title">この日は、このカテゴリの記事がありません</p>
                  <div className="cat-empty-actions">
                    <a className="btn btn-solid" href="/backnumber">
                      バックナンバー一覧へ
                    </a>
                  </div>
                </div>
              )}
            </section>
          )}
          {!isEmptyIssue && !selectedCategory && (
            <>
              {lead && <LeadStory item={lead} isLatest={isLatestIssue} />}
              <div className="index index-sp">
                <h2 className="index-heading">INDEX</h2>
                {sections.map(({ cat, items: catItems }) => (
                  <section className="index-sp-cat" key={cat} aria-label={cat}>
                    <h3 className="index-sp-cat-title">{cat}</h3>
                    <ol className="index-sp-list">
                      {catItems.map((item) => (
                        <li className="index-item" key={itemKey(item)}>
                          <span className="index-num">
                            {String(indexNumbers.get(itemKey(item)) ?? 0).padStart(2, "0")}
                          </span>
                          <IndexStory item={item} />
                        </li>
                      ))}
                    </ol>
                  </section>
                ))}
              </div>
              <div className="index index-pc">
                {sections.map(({ cat, items: catItems }) => (
                  <section className="index-col" key={cat} aria-label={cat}>
                    <h2 className="index-col-title">{cat}</h2>
                    <ul className="index-col-list">
                      {catItems.map((item) => (
                        <li className="index-item" key={itemKey(item)}>
                          <IndexStory item={item} />
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
            </>
          )}
        </main>
      </div>
    </div>
    {/* #18: 相談の箱は、マンガ特集枠を出す日（TOP と、マンガの週がある日付ページ）に出す。 */}
    {(!hasDateParam || showMangaLayout) && <ConsultBox />}
    </>
  );
}
