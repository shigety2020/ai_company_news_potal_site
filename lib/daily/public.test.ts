import { test } from "node:test";
import assert from "node:assert/strict";
import { toPublicIssue } from "./public.ts";

test("cost は外し、ほかのキーはそのまま残す", () => {
  const issue = {
    date: "2027-01-02",
    featured: { title: "t" },
    items: [{ id: 1 }],
    cost: { x_usd: 1.4 },
  } as never;
  const out = toPublicIssue(issue) as Record<string, unknown>;
  assert.equal("cost" in out, false);
  assert.deepEqual(out, { date: "2027-01-02", featured: { title: "t" }, items: [{ id: 1 }] });
});

test("cost が無いときはそのまま", () => {
  const issue = { date: "2027-01-01", featured: null, items: [] } as never;
  assert.deepEqual(toPublicIssue(issue), { date: "2027-01-01", featured: null, items: [] });
});

test("元のオブジェクトは変えない", () => {
  const issue = { date: "2027-01-02", featured: null, items: [], cost: { x_usd: 1 } } as never;
  toPublicIssue(issue);
  assert.equal("cost" in (issue as Record<string, unknown>), true);
});
