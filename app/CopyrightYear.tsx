"use client";

/** Japan-time calendar year at page-open, so it is not frozen at build. */
export default function CopyrightYear() {
  const year = new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
  }).format(new Date());
  return <span suppressHydrationWarning>{year}</span>;
}
