// Import only with an explicit write mode; otherwise preview.
function isCalendarDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000-")) return false;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) && date.toISOString().slice(0, 10) === value;
}

function parseHistoryScope(args) {
  const flags = args.filter(arg => arg.startsWith("--history="));
  if (!flags.length) return { args, scope: null };
  const dates = flags[0].slice("--history=".length).split("..");
  const [from, through] = dates;
  if (flags.length !== 1 || dates.length !== 2 || !dates.every(isCalendarDate) || from > through) {
    throw new Error("Use one --history=YYYY-MM-DD..YYYY-MM-DD with a valid, inclusive date range.");
  }

  const remaining = args.filter(arg => arg !== flags[0]);
  const householdFlags = remaining.filter(arg => arg.startsWith("--single-household="));
  if (householdFlags.length) {
    const household = householdFlags[0].slice("--single-household=".length);
    if (householdFlags.length === 1 && remaining.length === 2 && remaining.includes("--changed")
        && ["tulsa", "rexburg"].includes(household)) {
      return { args: ["--changed"], scope: { from, through, household } };
    }
    throw new Error("Use --changed and one --single-household=tulsa or --single-household=rexburg.");
  }
  if (remaining.length === 1 && remaining[0] === "--changed") {
    throw new Error("Historical writes require a reviewed single-household export and --single-household.");
  }
  if (remaining.length) {
    throw new Error("Historical scope supports preview or --changed; it cannot start collection.");
  }
  return { args: remaining, scope: { from, through } };
}

function withinHistoryScope(purchased, scope) {
  return !scope || (isCalendarDate(purchased) && purchased >= scope.from && purchased <= scope.through);
}

const { args, scope: historyScope } = parseHistoryScope(process.argv.slice(2));
const readiness = args.includes("--check-receipt-access");
if (readiness && (args.length !== 1 || historyScope)) {
  throw new Error("--check-receipt-access must be used alone.");
}
const collect=args.includes("--collect");
const auditHouseholds=args.includes("--audit-households");
const mode=args.filter(x=>x!=="--collect"&&x!=="--audit-households"&&x!=="--check-receipt-access");
if(auditHouseholds&&(collect||mode.length))throw new Error("Household audit must run read-only.");
if(collect && (mode.length!==1||mode[0]!=="--changed"))throw new Error("Collection requires --changed");
if(mode.some(x=>!["--one","--all","--changed"].includes(x))||mode.length>1)throw new Error("Use no flag, --one, --all, or --changed");
const write=mode.length===1;
const haToken=process.env.SHOPPING_HA_TOKEN;
let endpoint;
if(write){
 if(!haToken)throw new Error("Set SHOPPING_HA_TOKEN");
 const u=new URL(process.env.SHOPPING_HA_URL||"");
 if(u.protocol!=="https:"||u.username||u.password||u.search||u.hash)throw new Error("Use your trusted HTTPS Home Assistant base URL");
 endpoint=new URL("/api/services/shopping_intelligence/import_receipt",u);
}
async function send(receipt){
 const res=await fetch(endpoint,{method:"POST",redirect:"error",headers:{Authorization:"Bearer "+haToken,"Content-Type":"application/json"},body:JSON.stringify({receipt}),signal:AbortSignal.timeout(30000)});
 if(!res.ok)throw new Error("Home Assistant HTTP "+res.status+"; stopped without retrying");
 await res.arrayBuffer();
}
import { spawn } from "node:child_process";
import readline from "node:readline";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, renameSync, mkdirSync } from "node:fs";
import { join } from "node:path";
const digest=x=>createHash("sha256").update(JSON.stringify(x)).digest("hex");
function cache(){
 const dir=join(process.env.LOCALAPPDATA,"ShoppingIntelligence");
 mkdirSync(dir,{recursive:true});
 const file=join(dir,"receipt-checkpoints.json");
 let entries={};
 try{const obj=JSON.parse(readFileSync(file,"utf8"));if(obj.version===1&&obj.endpoint===digest(endpoint.href)&&obj.entries&&typeof obj.entries==="object")entries=obj.entries;}catch(e){if(e.code!=="ENOENT")console.log("Checkpoint unreadable; full resync required.");}
 return {entries,save(){writeFileSync(file+".tmp",JSON.stringify({version:1,endpoint:digest(endpoint.href),entries}));renameSync(file+".tmp",file);}};
}
const token=process.env.WALMART_INVOICE_MCP_TOKEN;
if(!token) throw new Error("Set WALMART_INVOICE_MCP_TOKEN first.");
const child=spawn("cmd.exe",["/d","/c","walmart-invoice-mcp.cmd --port 8924"],{env:Object.fromEntries(Object.entries(process.env).filter(([k])=>!/^SHOPPING_HA_/i.test(k))),stdio:["pipe","pipe","inherit"],windowsHide:true});
const pending=new Map();let seq=0;
const rl=readline.createInterface({input:child.stdout});
rl.on("line",line=>{try{const m=JSON.parse(line);const p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(exporterError(m.error.message, m.error.code)):p.resolve(m.result);}}catch{}});
child.on("error",()=>{for(const p of pending.values()){clearTimeout(p.timer);p.reject(new Error("Helper startup failed"));}pending.clear();});
function request(method,params){
 const label=method==="tools/call"?params.name:method;
 const id=++seq;
 const timeout=label==="get_status"?5000:60000;
 console.log(new Date().toISOString(),"MCP start:",label,"request",id);
 return new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>{pending.delete(id);reject(new Error("MCP timeout: "+label+" request "+id));},timeout);
   pending.set(id,{resolve:r=>{console.log(new Date().toISOString(),"MCP complete:",label,"request",id);resolve(r);},reject,timer});
   child.stdin.write(JSON.stringify({jsonrpc:"2.0",id,method,params})+"\n");
 });
}
function exporterError(message, code) {
  const error = new Error("Exporter request failed.");
  if (code === -32601) {
    error.outcome = "unsupported";
  } else if (typeof message === "string" && /\b(?:not (?:signed|logged) in|(?:sign|log)[ -]?in required|authentication required|authorization (?:required|expired|missing)|session expired|consent required|captcha|mfa required)\b/i.test(message)) {
    error.outcome = "reconnect_required";
  }
  return error;
}

function decode(r){if(r.isError)throw exporterError((r.content??[]).find(item=>item.type==="text")?.text);if(r.structuredContent)return r.structuredContent;for(const x of r.content??[]){if(x.type==="text"){try{return JSON.parse(x.text);}catch{}}}throw new Error("No structured JSON result.");}

// Audit only: no receipt values printed, no writes.
function records(x){if(Array.isArray(x))return x.filter(v=>v&&typeof v==="object"&&("invoice" in v||"summary" in v));if(x&&typeof x==="object"){for(const v of Object.values(x)){const a=records(v);if(a.length)return a;}}return [];}
function cents(s){const t=String(s??"").trim().replace(/[$,]/g,"");if(!/^\d+(\.\d{1,2})?$/.test(t))return null;return Math.round(Number(t)*100);}
// Classify only explicit city/state/ZIP evidence; never transmit address.
function household(i){
 const a=String(i.addressLine||i.address||"");
 const t=/\bTulsa\s*,?\s*(?:OK|Oklahoma)\s+741\d{2}\b/i.test(a);
 const r=/\bRexburg\s*,?\s*(?:ID|Idaho)\s+83440\b/i.test(a);
 return t===r?"unknown":t?"tulsa":"rexburg";
}
// Read-only, aggregate diagnostics. Never print addresses, names, receipt IDs or products.
const householdAudit={known:0,unknown:0,in_store:0,not_in_store_or_unspecified:0,by_evidence:{},by_field_presence:{},location_field_names:{}};
function countAudit(o,receipt){
 if(receipt.household!=="unknown"){householdAudit.known++;return;}
 householdAudit.unknown++;
 const i=o.invoice||{};
 const s=o.summary||{};
 const store=i.isInStore===true;
 householdAudit[store?"in_store":"not_in_store_or_unspecified"]++;
 const inc=(obj,k)=>{obj[k]=(obj[k]||0)+1;};
 const fields=[["invoice.addressLine",i.addressLine],["invoice.address",i.address],["summary.addressLine",s.addressLine],["summary.address",s.address]];
 for(const [k,v] of fields)if(v!=null&&String(v).trim())inc(householdAudit.by_field_presence,k+":"+typeof v);
 for(const [prefix,obj] of [["invoice",i],["summary",s]])for(const k of Object.keys(obj))if(/^[a-zA-Z_][a-zA-Z0-9_]{0,63}$/.test(k)&&/address|city|state|postal|zip|store|location|fulfillment|delivery|pickup|shipping/i.test(k))inc(householdAudit.location_field_names,prefix+"."+k+":"+typeof obj[k]);
 const strings=fields.filter(([,v])=>typeof v==="string").map(([,v])=>v);
 const t=strings.some(v=>/\bTulsa\s*,?\s*(?:OK|Oklahoma)\b/i.test(v));
 const r=strings.some(v=>/\bRexburg\s*,?\s*(?:ID|Idaho)\b/i.test(v));
 const evidence=t&&r?"conflicting_city_state":t?"tulsa_city_state":r?"rexburg_city_state":strings.some(v=>/\b(?:Tulsa|Rexburg)\b/i.test(v))?"city_without_confirmed_state":strings.length?"other_address_text":"no_string_address";
 inc(householdAudit.by_evidence,(store?"in_store/":"other/")+evidence);
}
function normalize(o){
 const i=o.invoice;if(!i||!Array.isArray(i.items))return {skip:"missing_invoice"};
 const status=String(i.orderStatus||o.summary?.status||"");
 if(!/delivered|picked up|in.store|partially cancel/i.test(status)&&i.isInStore!==true)return {skip:"order_status"};
 if(/refund|return/i.test(status)||String(i.refund??"").trim()&&!/^\$?0(?:\.00)?$/.test(String(i.refund).trim())||(Array.isArray(i.financialAdjustments)&&i.financialAdjustments.length))return {skip:"financial_adjustment"};
 const date=String(o.orderDate??o.summary?.orderDate??"").slice(0,10);
 const total=cents(i.orderTotal);const id=String(i.orderNumber??o.orderNumber??"");
 if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||!id||total===null)return {skip:"invalid_header"};
 const items=[];let excluded=0;
 for(const [index,p] of i.items.entries()){
 const s=String(p.deliveryStatus??"");
 if(/cancel|refund|return|not fulfilled|unavailable/i.test(s)){excluded++;continue;}
 if(!/delivered|picked up|in.store/i.test(s)&&i.isInStore!==true)return {skip:"unknown_line_status"};
 const qty=Number(p.quantity),amount=cents(p.price);
 if(!p.productName||!Number.isFinite(qty)||qty<=0||amount===null)return {skip:"invalid_line"};
 items.push({line_id:String(index+1),product:p.productName,quantity:String(qty),amount:(amount/100).toFixed(2),product_id:String(p.usItemId??""),unit_price:cents(p.unitPrice)===null?null:(cents(p.unitPrice)/100).toFixed(2)});
 }
 if(!items.length)return {skip:"empty_invoice"};
 return {receipt:{retailer:"walmart",receipt_id:id,purchased:date,total:(total/100).toFixed(2),household:household(i),items},excluded};
}
const telemetry={outcome:"transient_error",discovered:0,accepted:0,unchanged:0,failed:0};
function signalReconnect() {
  return "Open Walmart directly in Chrome, complete any retailer sign-in or consent yourself, then retry explicitly.";
}

async function checkReceiptAccess() {
  const status = decode(await request("tools/call", { name: "get_status", arguments: {} }));
  if (status.connected !== true) {
    console.log("Exporter connection requires attention. Check the local helper and Chrome extension.");
    return { retailer_authorization: "unknown", receipt_access: "reconnect_required" };
  }
  const result = decode(await request("tools/call", {
    name: "export_orders",
    arguments: { provider: "WALMART_US", includeInvoices: true, limit: 1, offset: 0 },
  }));
  const hasInvoice = records(result).some(row => Array.isArray(row.invoice?.items) && row.invoice.items.length);
  return { retailer_authorization: "unknown", receipt_access: hasInvoice ? "verified_local_export" : "unknown" };
}

async function run() {

try{
 await request("initialize",{protocolVersion:"2024-11-05",capabilities:{},clientInfo:{name:"shopping-intelligence-preview",version:"0.1.0"}});
 child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
 if (readiness) {
   const result = await checkReceiptAccess();
   console.log("SI_RECEIPT_ACCESS " + JSON.stringify(result));
   if (result.receipt_access !== "verified_local_export") process.exitCode = 1;
   return;
 }
 console.log("Waiting for Chrome extension (up to 90 seconds). Keep Chrome open.");
 let connected=false;
 const connectDeadline=Date.now()+90000;
 for(;Date.now()<connectDeadline;){
   try{
     const status=decode(await request("tools/call",{name:"get_status",arguments:{}}));
     if(status.connected===true){connected=true;break;}
   }catch(error){if(error.outcome)throw error;}
   await new Promise(resolve=>setTimeout(resolve,2000));
 }
 if(!connected){telemetry.outcome="reconnect_required";throw new Error("Extension did not connect. Open its settings and verify AI access, port 8924 and pairing token.");}
 console.log(new Date().toISOString(),"Extension connected.");
 if(collect){
   const call=async(name,args={})=>decode(await request("tools/call",{name,arguments:args}));
   const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
   const before=await call("get_collection_progress");
   const previousJob=await call("get_invoice_job");
   if(before.isCollecting!==false||previousJob.running!==false)throw new Error("Existing collection job or unknown state; refusing overlap.");
   const now=new Date();const from=new Date(now);from.setDate(from.getDate()-30);
   const localDate=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-");
   console.log("Starting Walmart order discovery:",localDate(from),"through",localDate(now));
   const started=await call("start_collection",{provider:"WALMART_US",incremental:true,fastFetch:false,fromDate:localDate(from),toDate:localDate(now)});
   if(started?.success===false||started?.ok===false||started?.error)throw new Error("Order discovery rejected.");
   let observed=false,completed=false;
   const discoveryDeadline=Date.now()+8*60000;
   while(Date.now()<discoveryDeadline){
     const p=await call("get_collection_progress");
     if(typeof p.isCollecting!=="boolean")throw new Error("Unknown order collection state.");
     if(p.error||p.failed===true||p.cancelled===true)throw new Error("Order discovery reported failure.");
     if(p.isCollecting){observed=true;console.log("Discovery progress: page",p.currentPage,"orders",p.ordersFound);}
     else if(observed){completed=true;console.log("Order discovery stopped; orders reported:",p.ordersFound);break;}
     await pause(1000);
   }
   if(!completed)throw new Error("Could not confirm order discovery completion; inspect extension before retrying.");
   // Inspect the same export format used by the verified importer before launching a job.
   let missing=0, checked=0, end=false;
   for(let offset=0;offset<10000;offset+=50){
     const rows=records(await call("export_orders",{provider:"WALMART_US",includeInvoices:true,limit:50,offset}));
     checked+=rows.length;
     missing+=rows.filter(o=>!o.invoice||!Array.isArray(o.invoice.items)).length;
     if(rows.length<50){end=true;break;}
   }
   if(!end||!checked)throw new Error("Could not verify complete invoice inventory.");
   console.log("Invoice precheck:",checked,"orders;",missing,"missing invoices.");
   if(missing===0){
     console.log("No missing invoices; skipping invoice collection.");
   }else{
   console.log("Starting missing invoice collection.");
   const launched=await call("collect_invoices",{provider:"WALMART_US"});
   if(launched?.success===false||launched?.ok===false||launched?.error)throw new Error("Invoice job rejected.");
   const invoiceDeadline=Date.now()+12*60000;
   let invoiceDone=false,invoiceObserved=false;
   while(Date.now()<invoiceDeadline){
     const p=await call("get_invoice_job");
     if(typeof p.running!=="boolean")throw new Error("Unknown invoice job state.");
     if(p.running)invoiceObserved=true;
     const fresh=invoiceObserved||(p.startedAt!=null&&p.startedAt!==previousJob.startedAt);
     if(!p.running&&fresh){
       if(!Number.isFinite(p.total)||!Number.isFinite(p.done)||p.done<p.total||!Array.isArray(p.failed)||p.failed.length||p.error||p.cancelled===true)throw new Error("Invoice collection incomplete or failed.");
       console.log("Invoice collection finished:",p.done,"processed;",p.saved,"saved.");invoiceDone=true;break;
     }
     await pause(1000);
   }
   if(!invoiceDone)throw new Error("Could not confirm invoice job completion; inspect extension before retrying.");
   }

 }


 if(historyScope)console.log("Historical receipt scope:",historyScope.from,"through",historyScope.through);
 const stats={records:0,eligible:0,lines:0,linesWithProductId:0,excludedLines:0,skipped:{},duplicateIds:0};
 const seen=new Set(); const receipts=[];
 let inventoryComplete=false;
 for(let offset=0;offset<10000;offset+=50){
 const r=decode(await request("tools/call",{name:"export_orders",arguments:{provider:"WALMART_US",includeInvoices:true,limit:50,offset}}));
 const rows=records(r);
 if(!rows.length){if(offset===0)throw new Error("No recognized invoice records in export.");inventoryComplete=true;break;}
 for(const order of rows){
   stats.records++;
   const result=normalize(order);
   if(result.skip){
     stats.skipped[result.skip]=(stats.skipped[result.skip]??0)+1;
     continue;
   }
   const {receipt,excluded}=result;
   if(!withinHistoryScope(receipt.purchased,historyScope)){
     stats.skipped.outside_history_scope=(stats.skipped.outside_history_scope??0)+1;
     continue;
   }
   if(seen.has(receipt.receipt_id)){
     stats.duplicateIds++;
     continue;
   }
   seen.add(receipt.receipt_id);
   if(auditHouseholds)countAudit(order,receipt);
   receipts.push(receipt);
   stats.eligible++;
   stats.lines+=receipt.items.length;
   stats.linesWithProductId+=receipt.items.filter(item=>item.product_id).length;
   stats.excludedLines+=excluded;
 }
 console.log("Audited records:",stats.records);
 if(rows.length<50){inventoryComplete=true;break;}
 }
 if(!inventoryComplete)throw new Error("Export inventory exceeded scan limit; refusing partial inventory import.");
 const households={tulsa:0,rexburg:0,unknown:0};
 for(const receipt of receipts)households[receipt.household]++;
 console.log("Household counts:",JSON.stringify(households));
 if(auditHouseholds)console.log("Household audit:",JSON.stringify(householdAudit,null,2));
 console.log("Import readiness:",JSON.stringify(stats,null,2));
 if(!write){console.log("Preview complete. Nothing imported or saved.");}
 else {
 if(!receipts.length)throw new Error("No eligible receipts");
 if(stats.duplicateIds)throw new Error("Unexpected duplicate IDs; refusing import");
 if(historyScope && receipts.some(receipt => receipt.household !== historyScope.household)){
   throw new Error("Historical transfer refused: receipts in the selected window do not all match the declared household.");
 }
 const checkpoint=cache();
 const selected=mode[0]==="--one"?receipts.slice(0,1):mode[0]==="--changed"?receipts.filter(r=>checkpoint.entries[digest(r.receipt_id)]!==digest(r)):receipts;
 console.log("Receipts requiring transfer:",selected.length,"of",receipts.length);
 let count=0;
 // Report only eligible distinct receipts; excluded and unsupported records are not claimed as imports.
 telemetry.discovered=mode[0]==="--changed"?receipts.length:selected.length;
 telemetry.unchanged=mode[0]==="--changed"?receipts.length-selected.length:0;
 for(const receipt of selected){try{await send(receipt);}catch(e){telemetry.failed++;throw e;}telemetry.accepted++;checkpoint.entries[digest(receipt.receipt_id)]=digest(receipt);checkpoint.save();count++;console.log("Accepted by Home Assistant:",count,"/",selected.length);}
 telemetry.outcome="complete";
 console.log("Import complete:",count,"receipts. Household labels applied from explicit address evidence.");
 console.log(new Date().toISOString(),"Workflow completed successfully.");
 }
}catch(e){
  if (e.outcome) telemetry.outcome = e.outcome;
  if (telemetry.discovered > 0) telemetry.outcome = "partial";
  if (e.outcome === "reconnect_required") console.error(signalReconnect());
  if (readiness) {
    const outcome = e.outcome ?? "transient_error";
    const authorization = outcome === "reconnect_required" ? outcome : "unknown";
    console.log("SI_RECEIPT_ACCESS " + JSON.stringify({ retailer_authorization: authorization, receipt_access: outcome }));
  } else {
    console.error("Import stopped:", e.message);
  }
  process.exitCode = 1;
}
finally{if(write)console.log("SI_SYNC_REPORT "+JSON.stringify(telemetry));for(const p of pending.values())clearTimeout(p.timer);pending.clear();rl.close();child.stdin.end();child.kill();}
}

await run();
