/**
 * 目次のサムネを軽い URL にする（Vercel の画像最適化 /_next/image は使わない）。
 * X の画像（pbs.twimg.com/media/...）は、クエリ name=small（横 680px まで）にして、
 * スマホでも元の大きい画像（orig / large）を読み込まないようにする。
 * それ以外の URL と、壊れた URL はそのまま返す（例外は投げない）。
 */
export function toLightweightThumbUrl(src: string): string {
  if (typeof src !== "string" || !src.startsWith("https://pbs.twimg.com/media/")) return src;
  let url: URL;
  try {
    url = new URL(src);
  } catch {
    return src;
  }
  if (url.protocol !== "https:" || url.hostname !== "pbs.twimg.com" || !url.pathname.startsWith("/media/")) {
    return src;
  }
  const name = url.searchParams.get("name");
  // すでに小さいサイズなら変えない。
  if (name === "small" || name === "thumb") return src;
  url.searchParams.set("name", "small");
  return url.toString();
}
