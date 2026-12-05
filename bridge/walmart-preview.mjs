// Read-only Walmart MCP preview, no data uploads or files.
import { spawn } from "node:child_process";
import readline from "node:readline";
const token=process.env.WALMART_INVOICE_MCP_TOKEN;
if(!token) throw new Error("Set WALMART_INVOICE_MCP_TOKEN first.");
const child=spawn("cmd.exe",["/d","/c","walmart-invoice-mcp.cmd --port 8924"],{env:process.env,stdio:["pipe","pipe","inherit"],windowsHide:true});
const pending=new Map();let seq=0;
const rl=readline.createInterface({input:child.stdout});
rl.on("line",line=>{try{const m=JSON.parse(line);const p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(new Error("MCP request rejected")):p.resolve(m.result);}}catch{}});
child.on("error",()=>{for(const p of pending.values()){clearTimeout(p.timer);p.reject(new Error("Helper startup failed"));}pending.clear();});
function request(method,params){return new Promise((resolve,reject)=>{const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(new Error("MCP timeout: "+method));},60000);pending.set(id,{resolve,reject,timer});child.stdin.write(JSON.stringify({jsonrpc:"2.0",id,method,params})+"\n");});}
function decode(r){if(r.isError)throw new Error("Tool reported error; check extension connection.");if(r.structuredContent)return r.structuredContent;for(const x of r.content??[]){if(x.type==="text"){try{return JSON.parse(x.text);}catch{}}}throw new Error("No structured JSON result.");}
function shape(x,depth=0){if(depth>=6)return typeof x;if(Array.isArray(x))return {type:"array",length:x.length,first:x.length?shape(x[0],depth+1):null};if(x&&typeof x==="object")return Object.fromEntries(Object.entries(x).filter(([k])=>/^[a-zA-Z_][a-zA-Z0-9_]{0,60}$/.test(k)&&!/token|password|address|payment|card|email|phone|customer|name|account/i.test(k)).map(([k,v])=>[k,shape(v,depth+1)]));return x===null?"null":typeof x;}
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
 const listed=await request("tools/list",{});
 const tool=listed.tools.find(t=>t.name==="export_orders");
 if(!tool)throw new Error("export_orders unavailable");
 const props=tool.inputSchema?.properties??{};
 console.log("Export argument schema:",JSON.stringify(tool.inputSchema,null,2));
 const args={};
 if(props.provider)args.provider="WALMART_US";
 if(props.limit)args.limit=1;else if(props.pageSize)args.pageSize=1;else throw new Error("No verified page-size argument; stopping.");
 if(props.offset)args.offset=0;
 if(props.includeInvoices)args.includeInvoices=true;
 if(props.page&&tool.inputSchema.required?.includes("page"))args.page=1;
 const result=decode(await request("tools/call",{name:"export_orders",arguments:args}));
 console.log("Redacted response structure:",JSON.stringify(shape(result),null,2));
 console.log("Preview complete. Nothing imported or saved.");
}catch(e){console.error("Preview failed:",e.message);process.exitCode=1;}
finally{rl.close();child.stdin.end();child.kill();}
