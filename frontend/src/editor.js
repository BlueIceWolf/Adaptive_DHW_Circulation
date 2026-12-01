
class AdaptiveEditor extends HTMLElement {
  constructor(){
    super();this.attachShadow({mode:"open"});
    this.shadowRoot.addEventListener("change",ev=>{
      const input=ev.target,key=input.name;
      if(!key)return;
      const c={...this.c,[key]:input.type==="checkbox"?input.checked:input.value};
      if(!c[key]&&(key==="title"||key==="device"))delete c[key];
      this.c=c;this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:c},bubbles:true,composed:true}));
    });
  }
  setConfig(c){this.c={...c};this.render()}
  set hass(h){
    const old=this.h;this.h=h;
    if(old&&old.entities===h.entities&&old.devices===h.devices&&old.connection===h.connection&&language(h)===language(old))return;
    const request=this.request=systemsFor(h);
    request.then(list=>{if(this.request===request){this.list=list;this.error=null;this.render()}}).catch(e=>{if(this.request===request){this.error=e.message||String(e);this.render()}});
    this.render();
  }
  render(){
    if(!this.h||!this.c)return;
    const t=k=>label(this.h,k),c=this.c,e=escapeHtml,list=this.list||[];
    this.shadowRoot.innerHTML=`<style>:host{display:grid;gap:12px;padding:8px}label{display:flex;gap:8px;align-items:center}input,select{font:inherit;color:inherit;background:var(--card-background-color);padding:7px;max-width:100%;border:1px solid var(--divider-color);border-radius:8px}label.field{align-items:stretch;flex-direction:column}</style>
      <label class="field">${t("system")}<select name="device"><option value="">${list.length===1?e(list[0].name):"—"}</option>${list.map(d=>'<option value="'+e(d.id)+'" '+(c.device===d.id?"selected":"")+'>'+e(d.name)+'</option>').join("")}</select></label>
      <label class="field">${t("title")}<input name="title" value="${e(c.title)}"></label>
      ${["compact","schema","statistics","learning","schedule","animation","controls"].map(k=>'<label><input type="checkbox" name="'+k+'" '+(c[k]!==false?"checked":"")+'>'+t(k)+'</label>').join("")}${this.error?e(this.error):""}`;
  }
}
if(!customElements.get(TAG))customElements.define(TAG,AdaptiveCard);
if(!customElements.get(TAG+"-editor"))customElements.define(TAG+"-editor",AdaptiveEditor);
window.customCards??=[];
if(!window.customCards.some(c=>c.type===TAG))window.customCards.push({type:TAG,name:"Adaptive DHW Circulation Card",description:"Warmwasserzirkulation · DHW circulation",preview:true});
