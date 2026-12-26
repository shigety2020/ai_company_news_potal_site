"use client";

import { useEffect, useRef } from "react";
import { toLightweightThumbUrl } from "../lib/thumbUrl";

/**
 * TOC thumbnail. Vercel / Next image optimization (/_next/image) is not used,
 * so the site stays at 0 image transformations. X photos (pbs.twimg.com/media/)
 * are requested at name=small instead of the full original.
 * If loading fails, step down once each (no loop):
 * lightweight URL → original URL → local fallback.
 */
export default function ThumbImg({ src, fallback }: { src: string; fallback: string }) {
  const ref = useRef<HTMLImageElement>(null);
  const lightweightSrc = toLightweightThumbUrl(src);
  const swap = () => {
    const img = ref.current;
    if (!img) return;
    if (lightweightSrc !== src && !img.dataset.step) {
      img.dataset.step = "orig";
      img.src = src;
      return;
    }
    if (img.dataset.fallback === "1" || src === fallback) return;
    img.dataset.fallback = "1";
    img.src = fallback;
  };
  // Error may fire before hydration; check once on mount.
  useEffect(() => {
    const img = ref.current;
    if (img && img.complete && img.naturalWidth === 0) swap();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // eslint-disable-next-line @next/next/no-img-element
  return <img ref={ref} src={lightweightSrc} alt="" loading="lazy" decoding="async" onError={swap} />;
}
