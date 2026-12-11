import assert from "node:assert/strict";
import test from "node:test";
import { parseHistoryScope, withinHistoryScope } from "./walmart-history-scope.mjs";

const history = "--history=2024-02-29..2024-03-02";

test("includes both calendar boundaries and excludes out-of-scope dates", () => {
  const { args, scope } = parseHistoryScope([history]);
  assert.deepEqual(args, []);
  for (const date of ["2024-02-29", "2024-03-01", "2024-03-02"]) {
    assert.equal(withinHistoryScope(date, scope), true);
  }
  for (const date of ["2024-02-28", "2024-03-03", "2024-02-30", "0000-01-01"]) {
    assert.equal(withinHistoryScope(date, scope), false);
  }
  assert.deepEqual(parseHistoryScope(["--changed", history]), { args: ["--changed"], scope });
});

test("rejects invalid or reversed windows and alternate modes", () => {
  for (const args of [
    ["--history=2023-02-29..2024-03-02"],
    ["--history=2024-03-02..2024-03-01"],
    ["--history=..2024-03-02"],
    ["--history=2024-02-29..2024-03-02..2024-03-03"],
    [history, history],
    [history, "--all"],
    [history, "--one"],
    [history, "--collect", "--changed"],
    [history, "--audit-households"],
  ]) {
    assert.throws(() => parseHistoryScope(args), /history|historical/i);
  }
});

test("preserves the scheduled Windows invocation and unscoped selection", () => {
  const args = ["--collect", "--changed"];
  assert.deepEqual(parseHistoryScope(args), { args, scope: null });
  assert.equal(withinHistoryScope("2024-01-01", null), true);
});
