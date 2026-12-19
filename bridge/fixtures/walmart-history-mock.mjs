import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough, Writable } from "node:stream";
import { appendFileSync } from "node:fs";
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
  let progress = 0;
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.kill = () => child.stdout.end();
  child.stdin = new Writable({
    write(chunk, encoding, done) {
      const { id, method, params } = JSON.parse(chunk);
      if (!id) return done();
      let result = {};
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
        else if (params.name === "export_orders") result = rows;
        else if (params.name === "get_collection_progress") result = { isCollecting: ++progress === 2 };
        else if (params.name === "get_invoice_job") result = { running: false };
        else if (params.name === "start_collection") result = { success: true };
        else throw Error("Unexpected live operation " + params.name);
        result = { structuredContent: result };
      }
      child.stdout.write(JSON.stringify({ id, result }) + "\n");
      done();
    },
  });
  return child;
};
syncBuiltinESMExports();
globalThis.fetch = async (url, options) => {
  const { receipt } = JSON.parse(options.body);
  appendFileSync(process.env.SI_TEST_TRANSFERS, receipt.purchased + "\n");
  if (process.env.SI_FAIL_TRANSFER && receipt.purchased === "2024-03-02") {
    return new Response("{}", { status: 503 });
  }
  return new Response("{}");
};
