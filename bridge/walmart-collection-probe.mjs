// Import only with explicit --one or --all; otherwise preview.
const mode=process.argv.slice(2);
const inspect=mode.length===1&&mode[0]==="--inspect-collection";
if(!inspect&&(mode.some(x=>!["--one","--all","--changed"].includes(x))||mode.length>1))throw new Error("Use no flag, --one, --all, or --changed");
const write=mode.length===1&&!inspect;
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
rl.on("line",line=>{try{const m=JSON.parse(line);const p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(new Error("MCP request rejected")):p.resolve(m.result);}}catch{}});
child.on("error",()=>{for(const p of pending.values()){clearTimeout(p.timer);p.reject(new Error("Helper startup failed"));}pending.clear();});
function request(method,params){return new Promise((resolve,reject)=>{const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(new Error("MCP timeout: "+method));},60000);pending.set(id,{resolve,reject,timer});child.stdin.write(JSON.stringify({jsonrpc:"2.0",id,method,params})+"\n");});}
function shape(v){if(Array.isArray(v))return v.length?[shape(v[0])]:[];if(v&&typeof v==="object")return Object.fromEntries(Object.entries(v).map(([k,x])=>[k,shape(x)]));return typeof v;}
function decode(r){if(r.isError)throw new Error("Tool reported error; check extension connection.");if(r.structuredContent)return r.structuredContent;for(const x of r.content??[]){if(x.type==="text"){try{return JSON.parse(x.text);}catch{}}}throw new Error("No structured JSON result.");}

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
try{
 await request("initialize",{protocolVersion:"2024-11-05",capabilities:{},clientInfo:{name:"shopping-intelligence-preview",version:"0.1.0"}});
 child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
 console.log("Waiting for Chrome extension (up to 90 seconds). Keep Chrome open.");
 let connected=false;
 for(let i=0;i<45;i++){
   try{
     const status=decode(await request("tools/call",{name:"get_status",arguments:{}}));
     if(status.connected===true){connected=true;break;}
   }catch{}
   await new Promise(resolve=>setTimeout(resolve,2000));
 }
 if(!connected)throw new Error("Extension did not connect. Open its settings and verify AI access, port 8924 and pairing token.");
 console.log("Extension connected.");

 if(inspect){
 const wanted=new Set(["start_collection","get_collection_progress","collect_invoices","get_invoice_job","stop_collection","cancel_invoice_job"]);
 const result=await request("tools/list",{});
 console.log("Collection tool schemas:",JSON.stringify((result.tools||[]).filter(t=>wanted.has(t.name)),null,2));
 for(const name of ["get_collection_progress","get_invoice_job"]){try{const v=decode(await request("tools/call",{name,arguments:{}})); console.log(name+" response shape:",JSON.stringify(shape(v)));}catch{console.log(name+": unavailable without arguments or an active job");}}
 }else{
 const stats={records:0,eligible:0,lines:0,linesWithProductId:0,excludedLines:0,skipped:{},duplicateIds:0};
 const seen=new Set(); const receipts=[];
 for(let offset=0;offset<10000;offset+=50){
 const r=decode(await request("tools/call",{name:"export_orders",arguments:{provider:"WALMART_US",includeInvoices:true,limit:50,offset}}));
 const rows=records(r);
 if(!rows.length){if(offset===0)throw new Error("No recognized invoice records in export.");break;}
 for(const o of rows){stats.records++;const n=normalize(o);if(n.skip){stats.skipped[n.skip]=(stats.skipped[n.skip]??0)+1;continue;}if(seen.has(n.receipt.receipt_id)){stats.duplicateIds++;continue;}seen.add(n.receipt.receipt_id);receipts.push(n.receipt);stats.eligible++;stats.lines+=n.receipt.items.length;stats.linesWithProductId+=n.receipt.items.filter(p=>p.product_id).length;stats.excludedLines+=n.excluded;}
 console.log("Audited records:",stats.records);
 if(rows.length<50)break;
 }
 const households={tulsa:0,rexburg:0,unknown:0};
 for(const receipt of receipts)households[receipt.household]++;
 console.log("Household counts:",JSON.stringify(households));
 console.log("Import readiness:",JSON.stringify(stats,null,2));
 if(!write){console.log("Preview complete. Nothing imported or saved.");}
 else {
 if(!receipts.length)throw new Error("No eligible receipts");
 if(stats.duplicateIds)throw new Error("Unexpected duplicate IDs; refusing import");
 const checkpoint=cache();
 const selected=mode[0]==="--one"?receipts.slice(0,1):mode[0]==="--changed"?receipts.filter(r=>checkpoint.entries[digest(r.receipt_id)]!==digest(r)):receipts;
 console.log("Receipts requiring transfer:",selected.length,"of",receipts.length);
 let count=0;
 for(const receipt of selected){await send(receipt);checkpoint.entries[digest(receipt.receipt_id)]=digest(receipt);checkpoint.save();count++;console.log("Accepted by Home Assistant:",count,"/",selected.length);}
 console.log("Import complete:",count,"receipts. Household labels applied from explicit address evidence.");
 }
 }
}catch(e){console.error("Import stopped:",e.message);process.exitCode=1;}
finally{rl.close();child.stdin.end();child.kill();}
