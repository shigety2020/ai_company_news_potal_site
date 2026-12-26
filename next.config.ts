import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Vercel の画像最適化（/_next/image）は使わない（Hobby の無料枠で変換 0 のまま）。
  // 外部のサムネは元の配信元から直接読み込み、X の画像は name=small にする（lib/thumbUrl.ts）。
  // 読み込めないときは app/thumb-img.tsx で元の URL、次に /thumb-fallback に切り替える。
  images: {
    unoptimized: true,
  },
  async rewrites() {
    return [
      { source: "/masthead.jpg", destination: "/masthead" },
      { source: "/og.png", destination: "/api/og" },
    ];
  },
};

export default nextConfig;
