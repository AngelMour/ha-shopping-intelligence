// Only the worker-designated tab may initiate a download. Never read authentication data.
(async()=>{
  for(let i=0;i<90;i++){
    const panel=document.querySelector("#crd");
    const button=panel?.querySelector("#crd-btn");
    if(button && !button.disabled && button.textContent.includes("Download as JSON")){
      const claim=await chrome.runtime.sendMessage({type:"claim"});
      if(!claim?.allowed)return;
      const status=panel.querySelector("#crd-stat");
      if(!status)return;
      const observer=new MutationObserver(()=>{
        const match=status.textContent.match(/(\d+)\s+receipts?\s+saved/i);
        if(match){observer.disconnect();chrome.runtime.sendMessage({type:"result",count:Number(match[1])});}
      });
      observer.observe(status,{childList:true,subtree:true,characterData:true});
      button.click();
      return;
    }
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
})();
