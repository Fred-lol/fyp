(() => {
  if(!component.data.authenticated && window.__aqDrafts) {
    window.__aqDrafts.dispose?.(); delete window.__aqDrafts;
  }
  if(window.__aqLoading) return;
  window.__aqLoading = true;
  const style=document.createElement('style');
  style.textContent=`
  #aq-loading{position:fixed;inset:0;z-index:999990;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;background:color-mix(in srgb,var(--aq-bg,#fff) 82%,transparent);color:var(--aq-text,#082e4b);opacity:0;visibility:hidden;pointer-events:none;transition:opacity .16s ease,visibility .16s ease;font:500 15px/1.5 sans-serif}
  #aq-loading[data-active="true"]{opacity:1;visibility:visible}
  .aq-loading-ring{width:30px;height:30px;border:3px solid #008c9533;border-top-color:#008c95;border-radius:50%;animation:aq-loading-spin .8s linear infinite}
  button[data-aq-working="true"]{position:relative}
  button[data-aq-working="true"]:after{content:'';position:absolute;right:10px;width:12px;height:12px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:aq-loading-spin .8s linear infinite}
  [data-testid="stMain"][data-aq-ready="true"]{animation:aq-page-ready .16s ease-out}
  @keyframes aq-loading-spin{to{transform:rotate(360deg)}}
  @keyframes aq-page-ready{from{opacity:.94}to{opacity:1}}
  @media(prefers-reduced-motion:reduce){#aq-loading{transition:none}.aq-loading-ring,button[data-aq-working="true"]:after,[data-testid="stMain"][data-aq-ready="true"]{animation:none}}
  [class*="st-key-aq_draft_bridge_"],.st-key-aq_loading_controller{display:none!important}
  `;
  document.head.appendChild(style);
  const overlay=document.createElement('div');
  overlay.id='aq-loading';overlay.setAttribute('role','status');overlay.setAttribute('aria-live','polite');
  overlay.innerHTML='<span class="aq-loading-ring" aria-hidden="true"></span><span>Loading AquaLoad</span>';
  document.body.appendChild(overlay);
  let button=null, navigation=true, previous=false;
  const update=()=>{
    const app=document.querySelector('[data-testid="stApp"]');
    const running=app?.getAttribute('data-test-script-state')==='running';
    const disconnected=app?.getAttribute('data-test-connection-state')==='DISCONNECTED';
    const busy=running&&!disconnected;
    overlay.dataset.active=String(busy&&(navigation||!button));
    overlay.setAttribute('aria-hidden',String(!(busy&&(navigation||!button))));
    if(button) button.dataset.aqWorking=String(busy);
    if(!busy&&previous){
      if(button){delete button.dataset.aqWorking;button=null;}
      navigation=false;
      const main=document.querySelector('[data-testid="stMain"]');
      if(main) main.dataset.aqReady='true';
    }
    if(busy&&!previous){const main=document.querySelector('[data-testid="stMain"]');if(main)delete main.dataset.aqReady;}
    previous=busy;
  };
  document.addEventListener('click',event=>{
    const link=event.target.closest('a[href]');
    if(link && link.origin===location.origin) {navigation=true;button=null;}
    else {const target=event.target.closest('button');if(target){button=target;navigation=false;}}
  },true);
  const observer=new MutationObserver(update);
  // Streamlit commits a text input on Enter even outside st.form. Submission
  // is reserved for the visible action button; keep native editing and Tab.
  window.addEventListener('keydown',event=>{
    if(event.key==='Enter' && !event.isComposing && event.target instanceof HTMLInputElement){
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  },true);
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['data-test-script-state','data-test-connection-state']});
  update();
})();
