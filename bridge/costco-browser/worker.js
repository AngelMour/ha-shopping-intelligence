const ALARM = "costco-daily";
const DEADLINE = "costco-deadline";
const URL = "https://www.costco.com/OrderStatusCmd";
const FILE = /^costco-receipts-\d{4}-\d{2}-\d{2}_to_\d{2}_\d{2}_\d{4}(?: \(\d+\))?\.json$/;
async function status(message) {
  await chrome.storage.local.set({lastStatus:message,lastStatusAt:new Date().toISOString()});
}
async function finish(message) {
  await chrome.storage.local.remove("active");
  await chrome.alarms.clear(DEADLINE);
  await status(message);
}
async function start() {
  const {active}=await chrome.storage.local.get("active");
  if(active && Date.now()-active.started<300000) return;
  const tab=await chrome.tabs.create({url:"about:blank",active:false});
  await chrome.storage.local.set({active:{tabId:tab.id,started:Date.now(),clicked:false}});
  await chrome.alarms.create(DEADLINE,{delayInMinutes:5});
  await status("Waiting for receipt downloader");
  await chrome.tabs.update(tab.id,{url:URL});
}
let queue=Promise.resolve();
function serial(fn){const next=queue.then(fn);queue=next.catch(()=>{});return next;}
chrome.runtime.onMessage.addListener((m,s,reply)=>{
  serial(async()=>{
    if(m.type==="configure" && !s.tab){
      await chrome.storage.local.set({enabled:m.enabled===true});
      await chrome.alarms.clear(ALARM);
      if(m.enabled===true) await chrome.alarms.create(ALARM,{delayInMinutes:1440,periodInMinutes:1440});
      reply({ok:true}); return;
    }
    if(m.type==="run" && !s.tab){await start();reply({ok:true});return;}
    const {active}=await chrome.storage.local.get("active");
    if(!active || s.tab?.id!==active.tabId || !s.url?.startsWith("https://www.costco.com/") || Date.now()-active.started>=300000){reply({allowed:false});return;}
    if(m.type==="claim" && !active.clicked){
      active.clicked=true; await chrome.storage.local.set({active});
      await status("Download requested; awaiting positive receipt count and completed file");
      reply({allowed:true});return;
    }
    if(m.type==="result" && active.clicked){
      if(!Number.isSafeInteger(m.count)||m.count<=0){await finish("No verified receipts; manual review required");reply({ok:true});return;}
      active.count=m.count; await chrome.storage.local.set({active});await verify();reply({ok:true});return;
    }
    reply({allowed:false});
  }).catch(()=>reply({ok:false}));return true;
});
async function verify(){
  const {active}=await chrome.storage.local.get("active");
  if(!active?.count || !active.downloadId)return;
  const [item]=await chrome.downloads.search({id:active.downloadId});
  if(item?.state==="complete" && item.fileSize>0) await finish("Browser download completed: "+active.count+" receipts; import not yet verified");
  else if(item?.state==="interrupted") await finish("Download interrupted; manual review required");
}
chrome.downloads.onCreated.addListener(item=>serial(async()=>{
  const {active}=await chrome.storage.local.get("active");
  if(!active?.clicked || active.downloadId || Date.now()-active.started>=300000)return;
  // The user-installed downloader generates a blob URL from the Costco origin.
  if(!item.url?.startsWith("blob:https://www.costco.com/") || !FILE.test(item.filename.split(/[\\/]/).pop()))return;
  active.downloadId=item.id;await chrome.storage.local.set({active});await verify();
}));
chrome.downloads.onChanged.addListener(delta=>serial(async()=>{
  const {active}=await chrome.storage.local.get("active");
  if(active?.downloadId===delta.id)await verify();
}));
chrome.alarms.onAlarm.addListener(alarm=>serial(async()=>{
  if(alarm.name===DEADLINE)await finish("Collection unverified: sign-in, Warehouse tab, downloader or download may need attention");
  if(alarm.name===ALARM && (await chrome.storage.local.get("enabled")).enabled)await start();
}));
chrome.runtime.onStartup.addListener(async()=>{
  if((await chrome.storage.local.get("enabled")).enabled && !(await chrome.alarms.get(ALARM)))await chrome.alarms.create(ALARM,{delayInMinutes:1440,periodInMinutes:1440});
});
