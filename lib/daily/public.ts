import type { DailyIssue } from "./store";

// 読者向けの API・画面に出さないキー（費用などの運用データ）。
const PRIVATE_KEYS = ["cost"] as const;

export function toPublicIssue(issue: DailyIssue): DailyIssue {
  const copy: Record<string, unknown> = { ...issue };
  for (const key of PRIVATE_KEYS) delete copy[key];
  return copy as DailyIssue;
}
