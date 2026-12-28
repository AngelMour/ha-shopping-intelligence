import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough, Writable } from "node:stream";
import fs, { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
const rows = ["2024-02-28", "2024-02-29", "2024-03-02", "2024-03-03"].map((orderDate, index) => ({
  orderDate,
  invoice: {
    orderNumber: "synthetic-" + index,
    isInStore: true,
    addressLine: index === 2 && process.env.SI_MIXED_HOUSEHOLD
      ? "Rexburg ID 83440" : "Tulsa OK 74101",
    orderTotal: "2.00",
    items: [{ productName: "Synthetic item", quantity: 1, price: "2.00" }],
  },
}));
childProcess.spawn = () => {
  const startup = process.env.SI_STARTUP;
  if (startup === "throw") throw new Error("synthetic private detail");
  let progress = 0;
  const calls = new Map();
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.kill = () => child.stdout.end();
  child.stdin = new Writable({
    write(chunk, encoding, done) {
      const { id, method, params } = JSON.parse(chunk);
      if (!id) return done();
      if (startup === "exit") {
        child.emit("exit", 1);
        return done();
      }
      if (startup === "error") return done(new Error("synthetic private detail"));
      let result = { protocolVersion: "2024-11-05", capabilities: {} };
      if (method === "tools/call") {
        if (params.name === "get_status") {
          const failures = {
            expired: { code: -32000, message: "Session expired: synthetic private detail" },
            consent: { code: -32000, message: "Consent required: synthetic private detail" },
            unsupported: { code: -32601, message: "Method not found" },
            transient: { code: -32000, message: "Synthetic transport failure" },
          };
          const error = failures[process.env.SI_STATUS_FAILURE];
          if (error) {
            child.stdout.write(JSON.stringify({ id, error }) + "\n");
            return done();
          }
          result = { connected: !process.env.SI_DISCONNECTED };
        }
        else if (params.name === "export_orders") {
          result = process.env.SI_MISSING_INVOICE ? [{ summary: {}, invoice: null }] : rows;
          if (process.env.SI_TEXT) result = { provider: "WALMART_US", orders: result };
        }
        else if (params.name === "get_collection_progress") result = { isCollecting: ++progress === 2 };
        else if (params.name === "get_invoice_job") result = { running: false };
        else if (params.name === "start_collection") result = { started: true };
        else if (params.name === "collect_invoices") result = { started: true };
        else throw Error("Unexpected live operation " + params.name);
        const count = (calls.get(params.name) ?? 0) + 1;
        calls.set(params.name, count);
        result = process.env.SI_TEXT
          ? { content: [{ type: "text", text: JSON.stringify(result) }] }
          : { structuredContent: result };
        if (params.name === process.env.SI_TOOL && count === Number(process.env.SI_OCCURRENCE ?? 1)) {
          if (process.env.SI_BAD_JSON) {
            child.stdout.write("not-json synthetic private detail\n");
            return done();
          }
          result = JSON.parse(process.env.SI_RESULT);
        }
      }
      child.stdout.write(JSON.stringify({ id, result }) + "\n");
      done();
    },
  });
  return child;
};
if (process.env.SI_FAIL_CHECKPOINT) {
  const rename = fs.renameSync;
  let checkpoints = 0;
  fs.renameSync = (source, target) => {
    if (++checkpoints === 2) throw new Error("Synthetic interruption before checkpoint commit");
    return rename(source, target);
  };
}
syncBuiltinESMExports();
globalThis.fetch = async (url, options) => {
  const { receipt } = JSON.parse(options.body);
  appendFileSync(process.env.SI_TEST_TRANSFERS, receipt.purchased + "\n");
  if (process.env.SI_FAIL_TRANSFER && receipt.purchased === "2024-03-02") {
    return new Response("{}", { status: 503 });
  }
  const receiver = process.env.SI_TEST_RECEIVER;
  if (receiver) {
    const stored = existsSync(receiver) ? JSON.parse(readFileSync(receiver, "utf8")) : {};
    stored[JSON.stringify([receipt.retailer, receipt.receipt_id])] = receipt;
    writeFileSync(receiver, JSON.stringify(stored));
  }
  return new Response("{}");
};
