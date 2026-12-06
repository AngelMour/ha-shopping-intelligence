const enabled=document.getElementById("enabled"),status=document.getElementById("status");
async function refresh(){const data=await chrome.storage.local.get(["enabled","lastStatus","lastStatusAt"]);enabled.checked=data.enabled===true;status.textContent=[data.lastStatus,data.lastStatusAt].filter(Boolean).join(" — ")||"No collection recorded.";}
enabled.addEventListener("change",async()=>{await chrome.runtime.sendMessage({type:"configure",enabled:enabled.checked});await refresh();});
document.getElementById("run").addEventListener("click",async()=>{await chrome.runtime.sendMessage({type:"run"});await refresh();});
chrome.storage.onChanged.addListener(refresh);refresh();
