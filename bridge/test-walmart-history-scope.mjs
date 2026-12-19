import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const history = "--history=2024-02-29..2024-03-02";
const write = [history, "--changed", "--single-household=tulsa"];
const mock = new URL("./fixtures/walmart-history-mock.mjs", import.meta.url).href;

function installedCollector(t) {
  const dir = mkdtempSync(join(tmpdir(), "si-installed-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const installed = join(dir, "walmart-collect-sync.mjs");
  copyFileSync(new URL("./walmart-collect-sync.mjs", import.meta.url), installed);
  const transfers = join(dir, "transfers.txt");
  return {
    transfers,
    checkpoint: join(dir, "ShoppingIntelligence", "receipt-checkpoints.json"),
    run(args, env = {}) {
      const result = spawnSync(process.execPath, ["--import", mock, installed, ...args], {
        encoding: "utf8",
        timeout: 15000,
        env: {
          ...process.env,
          LOCALAPPDATA: dir,
          WALMART_INVOICE_MCP_TOKEN: "synthetic",
          SHOPPING_HA_TOKEN: "synthetic",
          SHOPPING_HA_URL: "https://example.invalid",
          SI_TEST_TRANSFERS: transfers,
          ...env,
        },
      });
      assert.ifError(result.error);
      return result;
    },
  };
}

test("the single installed script accepts the existing scheduled invocation", t => {
  const collector = installedCollector(t);
  const result = collector.run(["--collect", "--changed"]);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /Starting Walmart order discovery/);
  assert.match(result.stdout, /Receipts requiring transfer: 4 of 4/);
});

test("history preview includes both boundaries without writing", t => {
  const collector = installedCollector(t);
  const result = collector.run([history]);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /"outside_history_scope": 2/);
  assert.match(result.stdout, /"eligible": 2/);
  assert.equal(existsSync(collector.transfers), false);
  assert.equal(existsSync(collector.checkpoint), false);
});

test("history rejects invalid dates, incompatible flags and undeclared writes", t => {
  const collector = installedCollector(t);
  for (const args of [
    ["--history=2023-02-29..2024-03-02"],
    ["--history=2024-03-02..2024-03-01"],
    [history, history],
    [history, "--all"],
    [history, "--collect", "--changed"],
    [history, "--changed"],
    [history, "--changed", "--single-household=unknown"],
  ]) {
    const result = collector.run(args);
    assert.equal(result.status, 1, result.stdout);
    assert.match(result.stderr, /history|historical|single-household/i);
    assert.doesNotMatch(result.stdout, /MCP start/);
  }
});

test("a mixed household refuses the entire historical write", t => {
  const collector = installedCollector(t);
  const result = collector.run(write, { SI_MIXED_HOUSEHOLD: "1" });
  assert.equal(result.status, 1, result.stdout);
  assert.match(result.stderr, /do not all match the declared household/);
  assert.equal(existsSync(collector.transfers), false);
  assert.equal(existsSync(collector.checkpoint), false);
});

test("retry after partial failure sends only the unacknowledged boundary receipt", t => {
  const collector = installedCollector(t);
  const first = collector.run(write, { SI_FAIL_TRANSFER: "1" });
  assert.equal(first.status, 1, first.stdout);
  assert.match(first.stdout, /"outcome":"partial","discovered":2,"accepted":1,"unchanged":0,"failed":1/);

  const retry = collector.run(write);
  assert.equal(retry.status, 0, retry.stderr);
  assert.match(retry.stdout, /Receipts requiring transfer: 1 of 2/);

  const repeated = collector.run(write);
  assert.equal(repeated.status, 0, repeated.stderr);
  assert.match(repeated.stdout, /Receipts requiring transfer: 0 of 2/);
  assert.equal(readFileSync(collector.transfers, "utf8"), "2024-02-29\n2024-03-02\n2024-03-02\n");
});

test("readiness verifies only local export access and never writes", t => {
  const collector = installedCollector(t);
  const result = collector.run(["--check-receipt-access"]);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /"retailer_authorization":"unknown","receipt_access":"verified_local_export"/);
  assert.doesNotMatch(result.stdout, /start_collection|collect_invoices/);
  assert.equal(existsSync(collector.transfers), false);
  assert.equal(existsSync(collector.checkpoint), false);
});

test("missing connection and exporter errors stop readiness before receipt access", t => {
  const collector = installedCollector(t);
  for (const [env, authorization, access] of [
    [{ SI_DISCONNECTED: "1" }, "unknown", "reconnect_required"],
    [{ SI_STATUS_FAILURE: "expired" }, "reconnect_required", "reconnect_required"],
    [{ SI_STATUS_FAILURE: "consent" }, "reconnect_required", "reconnect_required"],
    [{ SI_STATUS_FAILURE: "unsupported" }, "unknown", "unsupported"],
    [{ SI_STATUS_FAILURE: "transient" }, "unknown", "transient_error"],
  ]) {
    const result = collector.run(["--check-receipt-access"], env);
    assert.equal(result.status, 1, result.stdout);
    assert.ok(result.stdout.includes(JSON.stringify({ retailer_authorization: authorization, receipt_access: access })));
    assert.doesNotMatch(result.stdout, /export_orders|start_collection/);
    assert.doesNotMatch(result.stderr, /synthetic private detail/);
  }
});

test("the existing scheduled invocation stops immediately on an explicit consent prompt", t => {
  const collector = installedCollector(t);
  const result = collector.run(["--collect", "--changed"], { SI_STATUS_FAILURE: "consent" });
  assert.equal(result.status, 1, result.stdout);
  assert.match(result.stdout, /"outcome":"reconnect_required"/);
  assert.equal(result.stdout.match(/MCP start: get_status/g)?.length, 1);
  assert.doesNotMatch(result.stdout, /start_collection/);
  assert.equal(existsSync(collector.transfers), false);
  assert.equal(existsSync(collector.checkpoint), false);
});
