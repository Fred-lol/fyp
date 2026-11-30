export default function(component) {
  const {data, setStateValue} = component;
  const storageKey = `aquaload:drafts:v1:${data.owner}`;
  const allowed = key => data.rules.some(([pattern]) => new RegExp(`^(?:${pattern})`).test(key));
  const hex = value => Uint8Array.from(value.match(/.{2}/g), x => parseInt(x,16));
  const b64 = value => btoa(String.fromCharCode(...value));
  const bytes = value => Uint8Array.from(atob(value), x => x.charCodeAt(0));
  let alive = true, activeSelect = null;
  const global = window.__aqDrafts;
  if (global && global.owner !== data.owner) { global.dispose?.(); delete window.__aqDrafts; }
  const state = window.__aqDrafts ||= {owner:data.owner, values:{}, cleared:new Set(), mounts:new Set(), queue:Promise.resolve()};
  const persist = () => {
    const copy = JSON.stringify(state.values);
    state.queue = state.queue.then(async () => {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const cipher = await crypto.subtle.encrypt({name:'AES-GCM',iv}, state.key, new TextEncoder().encode(copy));
      localStorage.setItem(storageKey, JSON.stringify({iv:b64(iv),cipher:b64(new Uint8Array(cipher))}));
    }).catch(() => { /* Storage disabled/quota: retain the in-memory draft. */ });
  };
  function widget(element) {
    for (let node=element; node && node !== document.body; node=node.parentElement) {
      const cls = [...node.classList].find(x => x.startsWith('st-key-') && allowed(x.slice(7)));
      if (cls) return {node,key:cls.slice(7)};
    }
    return null;
  }
  function capture(event) {
    if (!state.key) return;
    const field = widget(event.target);
    if (!field || event.target.disabled || event.target.type === 'password' || event.target.type === 'file') return;
    if (event.target.matches('input:not([role="combobox"]),textarea')) {
      state.values[field.key] = event.target.value;
      persist();
    }
  }
  function select(event) {
    const field = widget(event.target);
    if (field?.node.querySelector('[data-baseweb="select"]')) activeSelect = field;
    const option = event.target.closest('[role="option"]');
    if (option && activeSelect) {
      state.values[activeSelect.key] = option.textContent.trim();
      persist(); activeSelect = null;
    }
  }
  async function init() {
    try {
      if (!state.key) {
        state.key = await crypto.subtle.importKey('raw', hex(data.secret), 'AES-GCM', false, ['encrypt','decrypt']);
        const saved = JSON.parse(localStorage.getItem(storageKey) || 'null');
        if (saved) {
          const plain = await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(saved.iv)},state.key,bytes(saved.cipher));
          const values = JSON.parse(new TextDecoder().decode(plain));
          for(const [k,v] of Object.entries(values)) if(allowed(k)) state.values[k]=v;
        }
      }
    } catch { /* Corrupt or unavailable storage must never block the page. */ }
    if (!alive) return;
    for(const [id,patterns] of Object.entries(data.clears)) {
      if(state.cleared.has(id)) continue;
      for(const key of Object.keys(state.values)) if(patterns.some(p=>new RegExp(`^(?:${p})$`).test(key))) delete state.values[key];
      state.cleared.add(id);
    }
    for(const [k,v] of Object.entries(data.changes)) if(allowed(k) && !Object.values(data.clears).some(patterns=>patterns.some(p=>new RegExp(`^(?:${p})$`).test(k)))) state.values[k]=v;
    if (!state.mounts.has(data.mount)) {
      state.mounts.add(data.mount);
      setStateValue('restored', {mount:data.mount,values:state.values});
    }
    if(state.key) persist();
    document.addEventListener('input',capture,true);
    document.addEventListener('change',capture,true);
    document.addEventListener('click',select,true);
  }
  const dispose = () => {alive=false;document.removeEventListener('input',capture,true);document.removeEventListener('change',capture,true);document.removeEventListener('click',select,true);};
  state.dispose = dispose;
  init();
  return dispose;
}
