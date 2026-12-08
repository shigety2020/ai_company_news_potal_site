"use client";

import { useEffect, useState } from "react";

function jstYear(date = new Date()) {
  return new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
  }).format(date);
}

/** Japan-time calendar year at page-open, so it is not frozen at build. */
export default function CopyrightYear() {
  const [year, setYear] = useState(() => jstYear());

  useEffect(() => {
    setYear(jstYear());
  }, []);

  return <span>{year}</span>;
}
