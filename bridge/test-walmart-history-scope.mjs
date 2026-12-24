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

const readiness = ["--check-receipt-access"];
const scheduled = ["--collect", "--changed"];
const textBlock = text => ({ type: "text", text });
const reply = (tool, result, occurrence = 1) => ({
  SI_TOOL: tool, SI_RESULT: JSON.stringify(result), SI_OCCURRENCE: String(occurrence),
});

function stopped(collector, args, env, expected, authorization = "unknown") {
  const result = collector.run(args, env);
  assert.equal(result.status, 1, result.stdout);
  const prefix = args === readiness ? "SI_RECEIPT_ACCESS " : "SI_SYNC_REPORT ";
  const reports = result.stdout.split(/\r?\n/).filter(line => line.startsWith(prefix));
  assert.equal(reports.length, 1, result.stdout);
  const report = JSON.parse(reports[0].slice(prefix.length));
  assert.deepEqual(report, args === readiness
    ? { retailer_authorization: authorization, receipt_access: expected }
    : { outcome: expected, discovered: 0, accepted: 0, unchanged: 0, failed: 0 });
  assert.doesNotMatch(result.stdout + result.stderr, /synthetic private detail|verified_local_export|Import complete/);
  assert.equal(existsSync(collector.transfers), false);
  assert.equal(existsSync(collector.checkpoint), false);
  return result;
}

test("local configuration and helper startup failures emit one safe readiness result", t => {
  const collector = installedCollector(t);
  for (const env of [{ WALMART_INVOICE_MCP_TOKEN: "" }, { WALMART_INVOICE_MCP_TOKEN: "  " }]) {
    const result = stopped(collector, readiness, env, "reconnect_required");
    assert.doesNotMatch(result.stdout, /MCP start/);
    assert.match(result.stderr, /local exporter/);
  }
  for (const startup of ["throw", "exit", "error"]) {
    const result = stopped(collector, readiness, { SI_STARTUP: startup }, "transient_error");
    assert.doesNotMatch(result.stdout, /get_status|export_orders/);
  }
  const disconnected = { isError: true, content: [textBlock("Browser extension is not connected")] };
  const result = stopped(collector, readiness, reply("get_status", disconnected), "reconnect_required");
  assert.doesNotMatch(result.stderr, /Open Walmart/);
});

test("refusals override connected and idle flags at every pre-discovery boundary", t => {
  const collector = installedCollector(t);
  for (const [tool, flags] of [
    ["get_status", { connected: true }],
    ["get_collection_progress", { isCollecting: false }],
    ["get_invoice_job", { running: false, failed: [] }],
  ]) {
    for (const refusal of [
      { structuredContent: { ...flags, error: { code: "AUTH_REQUIRED", message: "synthetic private detail" } } },
      { content: [textBlock(JSON.stringify({ ...flags, success: false, message: "Consent required" }))] },
      { isError: true, structuredContent: flags, content: [textBlock("Failed"), textBlock("Session expired")] },
      { structuredContent: flags, content: [textBlock(JSON.stringify({ ...flags, outcome: "reconnect_required" }))] },
    ]) {
      const result = stopped(collector, scheduled, reply(tool, refusal), "reconnect_required");
      assert.equal(result.stdout.match(/MCP start: get_status/g)?.length, 1);
      assert.equal(result.stdout.split("MCP start: ").at(-1).split(" ")[0], tool);
      assert.doesNotMatch(result.stdout, /start_collection|collect_invoices|export_orders/);
      assert.match(result.stderr, /retry explicitly/);
    }
  }
});

test("imperative prompts stop once even without an error or failure flag", t => {
  const collector = installedCollector(t);
  for (const [tool, flags, message] of [
    ["get_status", { connected: true }, "Sign in to continue"],
    ["get_status", { connected: true }, "Please reauthenticate to continue"],
    ["get_status", { connected: true }, "You need to sign in"],
    ["get_collection_progress", { isCollecting: false }, "Log in again"],
    ["get_invoice_job", { running: false }, "Please grant consent to proceed"],
  ]) {
    const data = { ...flags, message };
    for (const envelope of [
      { structuredContent: data },
      { content: [textBlock(JSON.stringify(data))] },
    ]) {
      const env = reply(tool, envelope);
      const result = stopped(collector, scheduled, env, "reconnect_required");
      assert.equal(result.stdout.match(/MCP start: get_status/g)?.length, 1);
      assert.equal(result.stdout.split("MCP start: ").at(-1).split(" ")[0], tool);
      assert.doesNotMatch(result.stdout, /start_collection|collect_invoices|export_orders/);
      if (tool === "get_status") {
        const check = stopped(collector, readiness, env, "reconnect_required", "reconnect_required");
        assert.doesNotMatch(check.stdout, /export_orders/);
      }
    }
  }
});

test("status and export refusals cannot produce a successful receipt check", t => {
  const collector = installedCollector(t);
  const invoice = { invoice: { items: [{ productName: "Synthetic" }] } };
  for (const [tool, result] of [
    ["get_status", { structuredContent: { connected: true, providers: { WALMART_US: { error: "Sign-in required" } } } }],
    ["get_status", { structuredContent: { connected: true, consentRequired: true } }],
    ["get_status", { structuredContent: { connected: true, authorization: "expired" } }],
    ["get_status", { structuredContent: { connected: true, error: "Authentication required" } }],
    ["get_status", { content: [textBlock('{"connected":true,"error":"AUTHORIZATION_EXPIRED"}')] }],
    ["export_orders", { structuredContent: { orders: [invoice], ok: false, reason: "MFA required" } }],
    ["export_orders", { isError: true, structuredContent: { error: "Session expired" } }],
  ]) {
    const check = stopped(collector, readiness, reply(tool, result), "reconnect_required", "reconnect_required");
    assert.doesNotMatch(check.stdout, /start_collection|collect_invoices/);
    if (tool === "get_status") assert.doesNotMatch(check.stdout, /export_orders/);
  }
});

test("malformed, unsupported and transient results stop without a prompt retry or partial export", t => {
  const collector = installedCollector(t);
  for (const result of [
    null, {}, { content: [textBlock("{")] }, { content: [{}] },
    { structuredContent: { connected: "true" } },
    { structuredContent: { connected: true, ok: false, error: "synthetic private detail" } },
    { structuredContent: { connected: true, outcome: "transient_error" } },
    { isError: true, content: [textBlock("Temporary failure: synthetic private detail")] },
    { isError: "false", structuredContent: { connected: true } },
    { structuredContent: { connected: true }, content: [textBlock('{"connected":false}')] },
  ]) {
    for (const args of [readiness, scheduled]) {
      const check = stopped(collector, args, reply("get_status", result), "transient_error");
      assert.equal(check.stdout.match(/MCP start: get_status/g)?.length, 1);
      assert.doesNotMatch(check.stdout, /get_collection_progress|start_collection|export_orders/);
    }
  }
  for (const [tool, data] of [
    ["get_collection_progress", { isCollecting: "false" }],
    ["get_collection_progress", { isCollecting: false, failed: true }],
    ["get_invoice_job", { running: null }],
    ["get_invoice_job", { running: false, success: false }],
  ]) {
    const result = stopped(collector, scheduled, reply(tool, { structuredContent: data }), "transient_error");
    assert.doesNotMatch(result.stdout, /start_collection|collect_invoices|export_orders/);
  }
  stopped(collector, readiness, { SI_TOOL: "get_status", SI_BAD_JSON: "1" }, "transient_error");
  stopped(collector, readiness, reply("get_status", { isError: true, content: [textBlock("Unknown tool")] }), "unsupported");
  for (const data of [{}, { orders: "bad" }, [{ invoice: { items: [null] } }], [{ summary: {} }, null]]) {
    stopped(collector, readiness, reply("export_orders", { structuredContent: data }), "transient_error");
  }
  const empty = { structuredContent: { orders: [] } };
  stopped(collector, readiness, reply("export_orders", empty), "unknown");
});

test("consistent MCP representations and a named line are required for verified export access", t => {
  const collector = installedCollector(t);
  const data = { connected: true, message: "Sign-in successful", providers: { WALMART_US: { orders: 4 } } };
  const status = { structuredContent: data, content: [textBlock(JSON.stringify(data))], isError: false };
  const result = collector.run(readiness, reply("get_status", status));
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /"retailer_authorization":"unknown","receipt_access":"verified_local_export"/);
  const unusable = { orders: [{ invoice: { items: [{}] } }] };
  stopped(collector, readiness, reply("export_orders", { structuredContent: unusable }), "unknown");
});

test("later refusal stops the next action and prevents any transfer", t => {
  const collector = installedCollector(t);
  for (const [tool, occurrence, data] of [
    ["start_collection", 1, { started: true, error: "Not signed in" }],
    ["get_collection_progress", 2, { isCollecting: false, stoppedEarly: "captcha" }],
    ["export_orders", 1, { orders: [], message: "Login required" }],
    ["collect_invoices", 1, { started: true, reason: "Consent denied" }],
    ["get_invoice_job", 2, { running: true, error: "session expired" }],
  ]) {
    const env = { ...reply(tool, { structuredContent: data }, occurrence), SI_MISSING_INVOICE: "1" };
    const result = stopped(collector, scheduled, env, "reconnect_required");
    assert.equal(result.stdout.split("MCP start: ").at(-1).split(" ")[0], tool);
    if (tool === "export_orders") assert.doesNotMatch(result.stdout, /collect_invoices/);
  }
});

test("retained interruptions require a clean manual exporter result across collector launches", t => {
  for (const [tool, occurrence, previous, clean, outcome, guidance] of [
    ["get_collection_progress", 3, { isCollecting: false, stoppedEarly: "challenge", stoppedAtPage: 2 },
      { isCollecting: false, ordersFound: 4 }, "reconnect_required", /manual collection/],
    ["get_collection_progress", 3, { isCollecting: false, stoppedEarly: "incomplete", stoppedAtPage: 2 },
      { isCollecting: false, ordersFound: 4 }, "transient_error", /manual collection/],
    ["get_invoice_job", 2, {
      running: false, total: 1, done: 1, saved: 0, startedAt: 10, finishedAt: 11,
      failed: [{ orderNumber: "synthetic private detail", reason: "Session expired" }],
    }, { running: false, total: 1, done: 1, saved: 1, failed: [], startedAt: 20, finishedAt: 21 },
    "reconnect_required", /manual invoice job/],
  ]) {
    const collector = installedCollector(t);
    // Model a single extension snapshot surviving separate installed-script processes.
    let snapshot = { structuredContent: previous };
    const current = stopped(collector, scheduled, {
      ...reply(tool, snapshot, occurrence), SI_MISSING_INVOICE: "1",
    }, outcome);
    assert.match(current.stdout, /start_collection/);
    assert.doesNotMatch(current.stderr, /previous exporter/);
    assert.equal(current.stderr.includes("Open Walmart"), outcome === "reconnect_required");

    // Local access can succeed without clearing an old failure or verifying sign-in.
    const cached = collector.run(readiness, reply(tool, snapshot));
    assert.equal(cached.status, 0);
    assert.match(cached.stdout, /"retailer_authorization":"unknown"/);
    for (let retry = 0; retry < 2; retry++) {
      const blocked = stopped(collector, scheduled, reply(tool, snapshot), outcome);
      assert.match(blocked.stderr, guidance);
      assert.equal(blocked.stderr.includes("Open Walmart"), outcome === "reconnect_required");
      assert.doesNotMatch(blocked.stdout, /start_collection|collect_invoices|export_orders/);
    }
    // Only the simulated manual exporter operation replaces the retained result.
    snapshot = { structuredContent: clean };
    const resolved = collector.run(scheduled, reply(tool, snapshot));
    assert.equal(resolved.status, 0, resolved.stderr);
    assert.match(resolved.stdout, /"outcome":"complete","discovered":4,"accepted":4/);
    assert.equal(readFileSync(collector.transfers, "utf8").trim().split("\n").length, 4);
  }
});

test("idle history cannot mask a current refusal, running job or unfinished recovery", t => {
  const collector = installedCollector(t);
  for (const [tool, state, outcome] of [
    ["get_collection_progress", { isCollecting: false, stoppedEarly: "incomplete", error: "Consent required" }, "reconnect_required"],
    ["get_invoice_job", { running: false, failed: [{ reason: "fetch unavailable" }] }, "transient_error"],
    ["get_invoice_job", { running: true, failed: [] }, "transient_error"],
    ["get_invoice_job", { running: false, total: 2, done: 1, saved: 1, failed: [] }, "transient_error"],
  ]) {
    const result = stopped(collector, scheduled, reply(tool, { structuredContent: state }), outcome);
    assert.doesNotMatch(result.stdout, /start_collection|collect_invoices|export_orders/);
    if (state.error || state.running) assert.doesNotMatch(result.stderr, /previous exporter/);
  }
});

test("only a separate run after user resolution can resume the scheduled invocation", t => {
  const collector = installedCollector(t);
  const refused = reply("get_invoice_job", { structuredContent: { running: false, error: "Consent required" } });
  const first = stopped(collector, scheduled, refused, "reconnect_required");
  assert.doesNotMatch(first.stdout, /start_collection|collect_invoices/);
  const check = collector.run(readiness, { SI_TEXT: "1" });
  assert.equal(check.status, 0, check.stderr);
  assert.match(check.stdout, /"retailer_authorization":"unknown","receipt_access":"verified_local_export"/);
  assert.equal(existsSync(collector.transfers), false);
  const resolved = collector.run(scheduled, { SI_TEXT: "1" });
  assert.equal(resolved.status, 0, resolved.stderr);
  assert.match(resolved.stdout, /"outcome":"complete","discovered":4,"accepted":4/);
  assert.equal(readFileSync(collector.transfers, "utf8").trim().split("\n").length, 4);
});

test("scheduled restart replays the acknowledged receipt without duplicate receiver storage", t => {
  const collector = installedCollector(t);
  const receiver = collector.transfers + ".receiver";
  const account = { SHOPPING_SYNC_ACCOUNT: "a".repeat(32), SI_TEST_RECEIVER: receiver };
  const stored = () => Object.keys(JSON.parse(readFileSync(receiver, "utf8"))).length;
  const interrupted = collector.run(scheduled, { ...account, SI_FAIL_CHECKPOINT: "1" });
  assert.equal(interrupted.status, 1, interrupted.stdout);
  assert.match(interrupted.stdout, /"outcome":"partial","discovered":4,"accepted":2/);
  assert.equal(stored(), 2);

  const retry = collector.run(scheduled, account);
  assert.equal(retry.status, 0, retry.stderr);
  assert.match(retry.stdout, /Receipts requiring transfer: 3 of 4/);
  assert.equal(stored(), 4);
  assert.equal(readFileSync(collector.transfers, "utf8").split("\n").filter(Boolean).length, 5);

  const repeat = collector.run(scheduled, account);
  assert.equal(repeat.status, 0, repeat.stderr);
  assert.match(repeat.stdout, /"outcome":"complete","discovered":4,"accepted":0,"unchanged":4/);

  const other = collector.run(scheduled, { ...account, SHOPPING_SYNC_ACCOUNT: "b".repeat(32) });
  assert.equal(other.status, 0, other.stderr);
  assert.match(other.stdout, /Receipts requiring transfer: 4 of 4/);
  assert.equal(stored(), 4);
});

test("a transient helper failure stops the run and a later invocation can recover", t => {
  const collector = installedCollector(t);
  stopped(collector, scheduled, { SI_STARTUP: "throw" }, "transient_error");
  const later = collector.run(scheduled);
  assert.equal(later.status, 0, later.stderr);
  assert.match(later.stdout, /"outcome":"complete","discovered":4,"accepted":4/);
});
