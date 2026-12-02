
const systemsCache=new WeakMap();
function systemsFor(h) {
  const key=h.connection || h;
  let cached=systemsCache.get(key);
  if(!cached || cached.entities!==h.entities || cached.devices!==h.devices){
    const promise=h.callWS({type:DOMAIN+"/installations"});
    cached={entities:h.entities,devices:h.devices,promise};
    systemsCache.set(key,cached);
    promise.catch(()=>{if(systemsCache.get(key)===cached)systemsCache.delete(key)});
  }
  return cached.promise;
}
const backendEnglish=Object.fromEntries(`Bereit|Ready
Bereitschaft|Ready
Automatik|Automatic
Manuell|Manual
Beobachtung|Observing
Aus|Off
Beobachtung pausiert|Observation paused
Pumpenlauf aktiv|Pump running
Rücklauf bereits warm|Return already warm
Kalibrierung läuft|Calibration running
Pumpenlauf angefordert|Pump run requested
Rücklauf wird erwärmt|Warming the return
Erwartete Entnahme|Expected draw
Entnahme erkannt|Draw detected
Pumpenlauf beobachten|Observing a pump run
Ansteuerung aus|Control disabled
Messwert oder Pumpenstatus fehlt|Missing reading or pump state
Mindestpause läuft|Minimum pause in progress
Mindestpause wird geprüft|Checking minimum pause
Pumpenansteuerung unter Konfigurieren einrichten|Enable pump control in settings
Warmwasser unter Rücklaufziel|Hot water below return target
Start bei erkannter Entnahme|Start on detected draw
Start vor erwartetem Bedarf|Start before expected demand
Anlauf vom warmen Speicher möglich|Can start from the warm tank
Rücklaufziel erreicht|Return target reached
Bereit für Pumpenlauf|Ready for a pump run
Hygienischer Dauerbetrieb|Continuous hygiene operation
Maximale Pause erreicht|Maximum pause reached
Maximale Laufzeit erreicht|Maximum runtime reached
Maximale Pumpenlaufzeit erreicht|Maximum pump runtime reached
Pumpenstatus fehlt|Pump state missing
Rücklauftemperatur fehlt|Return temperature missing
Austrittstemperatur fehlt|Outlet temperature missing
Austritt unter Prüfgrenze|Outlet below monitoring limit
Rücklauf unter Prüfgrenze|Return below monitoring limit
Pumpenpause über Prüfgrenze|Pump pause above limit
Pflichtmesswert fehlt oder ist veraltet|Required reading missing or stale
Pumpenanforderung und Rückmeldung weichen ab|Pump command and feedback disagree
Kein deutlicher Anstieg am Rücklauf|No clear temperature rise at return
Pumpenlauf über Prüfgrenze|Pump runtime above limit
Anlauf · Austritt wird warm|Starting · outlet warming
Dauerbetrieb angefordert|Continuous operation requested
Pumpenschalter nicht erreichbar|Pump switch unavailable
Pumpenrückmeldung fehlt|Missing pump feedback
Einschaltung noch nicht bestätigt|Waiting for switch confirmation
Dauerbetrieb konnte nicht starten|Continuous operation failed to start
Einschaltung nicht bestätigt|Switch-on unconfirmed
Pumpe läuft trotz ausgeschaltetem Schalter|Pump running with switch off
laufende Pumpe konnte nicht gestoppt werden|Running pump could not be stopped
Warmwasserspeicher unter Startgrenze|Tank below start threshold
Warmwasseraustritt unter Startgrenze|Outlet below start threshold
Warmwasserspeicher zu kühl|Tank too cool
Warmwasseraustritt zu kühl|Outlet too cool
Temperaturmesswert fehlt oder ist ungültig|Temperature missing or invalid
Warmwasserbereitung aktiv oder Status fehlt|Water heating active or state unknown
Warmwasser-Sollwert fehlt|Hot water setpoint missing
Warmwasser-Sollwert unter der Austrittsgrenze|Hot water setpoint below outlet threshold
Pumpe läuft bereits|Pump already running
Pumpenlauf manuell beendet|Pump run stopped manually
Pumpenschalter ist bereits eingeschaltet|Pump switch already on
Austritt blieb beim Anlauf zu kühl|Outlet stayed too cool during startup
Keine Pumpenrückmeldung|No pump feedback
Pumpenlauf konnte nicht beendet werden|Pump could not be stopped
Ansteuerung gesperrt|Control locked
Startanforderung fehlgeschlagen|Start request failed
Speicherfehler: Betriebsmodus prüfen|Storage failure: check operating mode
Lernwerte neu aufgebaut|Learning data rebuilt
Speicherfehler: Änderungen noch nicht gesichert|Storage failure: changes not saved
Ansteuerung gesperrt oder Pumpenlauf bereits angefordert|Control locked or run already requested`.split("\n").map(l=>l.split("|")));
function translated(h,v){
  if(language(h).startsWith("de"))return v;
  if(backendEnglish[v])return backendEnglish[v];
  return String(v).split(" · ").map(p=>p.startsWith("Störung: ")?"Fault: "+(backendEnglish[p.slice(9)]||p.slice(9)):backendEnglish[p]||p).join(" · ");
}
class AdaptiveCard extends HTMLElement {
  constructor(){
    super();this.attachShadow({mode:"open"});this.s={};this.generation=0;
    this.shadowRoot.addEventListener("click",ev=>{
      const b=ev.target.closest("button[data-action]");if(b&&!b.disabled)this.action(b.dataset.action);
    });
    this.shadowRoot.addEventListener("change",ev=>{
      const input=ev.target;
      if(input.dataset.day){
        const next=JSON.parse(JSON.stringify(this.schedule)),day=Number(input.dataset.day),index=Number(input.dataset.index);
        next.days[day][index][input.dataset.field]=input.value;this.saveSchedule(next);
      }else if(input.dataset.action?.startsWith("window-toggle-"))this.action(input.dataset.action);
    });
  }
  static getConfigElement(){return document.createElement(TAG+"-editor")}
  static getStubConfig(){return {type:"custom:"+TAG}}
  getCardSize(){return this.c?.compact===false?8:6}
  getGridOptions(){return {columns:12,min_columns:6,rows:"auto"}}
  setConfig(c){
    if(!c || (c.device!=null && typeof c.device!=="string"))throw Error("Invalid circulation device");
    this.c={compact:true,...c};this.reset();if(this.h)this.resolve();this.render();
  }
  reset(){this.generation++;this.system=null;this.s={};this.detail=null;this.data=null;this.schedule=null;this.history=null;this.error=null;this.modelRequest=null;this.historyRequest=null;this.busy=false}
  set hass(h){
    const prev=this.h;this.h=h;if(!this.c)return;
    if(!prev||prev.entities!==h.entities||prev.devices!==h.devices||prev.connection!==h.connection){this.resolve();return}
    if(this.system && (this.syncStates()||language(prev)!==language(h)))this.render();
  }
  async resolve(){
    const token=++this.generation;
    try{
      const list=await systemsFor(this.h);if(token!==this.generation)return;
      const system=this.c.device?list.find(s=>s.id===this.c.device):list.length===1?list[0]:null;
      if(this.system?.id!==system?.id)this.reset();
      this.system=system;this.ready=true;this.syncStates();this.render();
    }catch(e){if(token===this.generation){this.error=e.message||String(e);this.ready=true;this.render()}}
  }
  syncStates(){
    const next={};let changed=false;
    for(const [k,id] of Object.entries(this.system?.entities||{})){
      next[k]=this.h.states[id];if(this.s[k]!==next[k])changed=true;
    }
    this.s=next;return changed;
  }
  async details(name){
    this.detail=this.detail===name?null:name;
    if(!this.detail){this.data=null;this.history=null;this.render();return}
    const key=this.system.id,h=this.h,system=this.system;
    this.error=null;this.render();
    const requests=[];
    if(!this.data&&!this.modelRequest){
      this.modelRequest=h.callWS({type:DOMAIN+"/statistics",device:key});
      const req=this.modelRequest;
      requests.push(req.then(d=>{if(this.system?.id===key)this.data=d}).finally(()=>{if(this.modelRequest===req)this.modelRequest=null}));
    }
    if(name==="statistics"&&!this.history&&!this.historyRequest){
      const end=Date.now()/1000,start=end-14*86400;
      const historyEntities={...system.entities,...(system.inputs||{})};
      const ids=["tank","outlet","return","pump","heating","flow"].map(k=>historyEntities[k]).filter(Boolean);
      const req=this.historyRequest=ids.length?h.callWS({type:"history/history_during_period",start_time:new Date(start*1000).toISOString(),end_time:new Date(end*1000).toISOString(),entity_ids:ids,minimal_response:true,no_attributes:true}):Promise.resolve({});
      requests.push(req.then(async series=>{
        if(this.system?.id!==key)return;
        const candidates=historicalDraws(series,historyEntities,start,end,system,h);
        this.history={series,start,end,candidates,entities:historyEntities};
        if(candidates.length){
          try{this.history.imported=await h.callWS({type:DOMAIN+"/history/import",device:key,draws:candidates})}
          catch(err){this.error=err.message||String(err)}
        }
      }).finally(()=>{if(this.historyRequest===req)this.historyRequest=null}));
    }
    if(name==="schedule"&&!this.schedule){
      const req=h.callWS({type:DOMAIN+"/schedule",device:key});
      requests.push(req.then(data=>{if(this.system?.id===key)this.schedule=data}));
    }
    const results=await Promise.allSettled(requests);
    if(this.system?.id===key){const bad=results.find(r=>r.status==="rejected");if(bad)this.error=bad.reason?.message||String(bad.reason);this.render()}
  }
  async action(k){
    if(k==="retry"){this.error=null;if(this.detail){const d=this.detail;this.detail=null;await this.details(d)}else await this.resolve();return}
    if(["statistics","learning","schedule"].includes(k)){await this.details(k);return}
    if(k.startsWith("window-")){await this.editSchedule(k);return}
    if(this.busy||!this.system)return;
    const mode=["automatic","manual","observe","off"].includes(k);
    const id=this.system.entities[mode?"mode":k];
    if(!id || !id.startsWith(mode?"select.":"button.") || (!mode&&!["calibrate","release_now","request_now"].includes(k)))return;
    const key=this.system.id;this.busy=true;this.error=null;this.render();
    try{await this.h.callService(mode?"select":"button",mode?"select_option":"press",mode?{entity_id:id,option:k}:{entity_id:id})}
    catch(e){if(this.system?.id===key)this.error=e.message||String(e)}
    finally{if(this.system?.id===key){this.busy=false;this.render()}}
  }
  async editSchedule(action){
    if(!this.schedule||this.busy)return;
    const parts=action.split("-");const op=parts[1],day=Number(parts[2]),index=Number(parts[3]);
    if(!Number.isInteger(day)||day<0||day>6)return;
    const next=JSON.parse(JSON.stringify(this.schedule));next.days[day]??=[];
    if(op==="add")next.days[day].push({start:"07:00",end:"08:00",enabled:true});
    else if(op==="remove")next.days[day].splice(index,1);
    else if(op==="toggle")next.days[day][index].enabled=!next.days[day][index].enabled;
    else if(op==="copyworkdays"){for(const d of [0,1,2,3,4])if(d!==day)next.days[d]=JSON.parse(JSON.stringify(next.days[day]));}
    else if(op==="copyweekend"){for(const d of [5,6])if(d!==day)next.days[d]=JSON.parse(JSON.stringify(next.days[day]));}
    else return;
    await this.saveSchedule(next);
  }
  async saveSchedule(next){
    this.busy=true;this.error=null;this.render();
    try{
      this.schedule=await this.h.callWS({type:DOMAIN+"/schedule/save",device:this.system.id,schedule:next});
    }catch(err){this.error=err.message||String(err)}
    finally{this.busy=false;this.render()}
  }
  render(){
    if(!this.c||!this.h)return;
    const h=this.h,c=this.c,s=this.s,t=k=>label(h,k),e=escapeHtml;
    const format=k=>{const v=s[k];if(!known(v?.state))return "—";
      if(k==="next_demand")return dateLabel(h,v.state);
      if(k==="mode")return t(v.state);
      return v.attributes.unit_of_measurement ? (h.formatEntityState?.(v)??v.state+" "+v.attributes.unit_of_measurement):translated(h,v.state)};
    const b=(k,disabled=false,selected=false)=>`<button data-action="${k}" ${disabled?"disabled":""} class="${selected?"selected":""}" ${selected?'aria-pressed="true"':""}>${t(k)}</button>`;
    let html="<header><h2>"+e(c.title||this.system?.name||t("system"))+"</h2>";
    if(this.system)html+='<span class="badge '+(s.pump?.state==="on"?"on":"")+'">'+t("pump")+" · "+t(s.pump?.state==="on"?"active":s.pump?.state==="off"?"idle":"unknown")+"</span>";
    html+="</header>";
    if(!this.system)html+="<p>"+t(!this.ready?"loading":c.device?"unavailable":"noSystem")+"</p>";
    else {
      const mode=s.mode?.state,status=format("control_status"),reason=format("reason");
      html+='<p class="status">'+e(t(mode||"unknown"))+" · "+e(status==="—"?format("status"):status)+'</p><small>'+e(reason)+"</small>";
      const warnings=new Set();
      if(s.fault?.state==="on")warnings.add(s.fault.attributes.grund||t("failure"));
      if(this.system.profile==="dvgw"&&known(s.hygiene?.state)&&s.hygiene.state!=="Messwerte im eingestellten Bereich")warnings.add(s.hygiene.state);
      for(const issue of s.hygiene?.attributes.issues||[])warnings.add(issue);
      if(/Warmwasserspeicher unter Startgrenze|Warmwasser unter Rücklaufziel/.test([s.reason?.state,s.control_status?.state].join(" ")))warnings.add(t("noHot"));
      for(const w of warnings)html+='<div class="warn" role="alert">'+e(translated(h,w))+"</div>";
      if(this.system.standalone&&s.outage?.state?.includes("HA-Ausfall"))html+='<div class="notice">'+t("outage")+"</div>";
      if(c.schema!==false)html+=hydraulic(h,s,c.animation!==false,format);
      const keys=["runtime","supplementary_return_target","learned_runtime","today_runtime","today_draws","next_demand"];
      if(c.schema===false)keys.unshift("tank","outlet","return");
      html+='<div class="grid">'+keys.map(k=>'<div class="tile"><small>'+t(k)+'</small><b>'+e(format(k))+"</b></div>").join("")+"</div>";
      html+='<small>'+t("qualityRuns")+" · "+e(format("learned_runs"))+" · "+t(known(s.learned_runtime?.state)?"learned":"gathering")+"</small>";
      if(c.compact===false)html+='<p>'+t("learning_samples")+" · "+e(format("learning_samples"))+"</p>";
      if(c.controls!==false){
        const options=s.mode?.attributes.options||[],active=["automatic","manual"].includes(mode);
        html+='<div class="actions">'+["automatic","manual","observe","off"].map(k=>b(k,this.busy||!options.includes(k),mode===k)).join("")+
          ["request_now","release_now","calibrate"].map(k=>b(k,this.busy||!active||!s[k]||s[k].state==="unavailable"||(k==="calibrate"&&this.system.profile==="dvgw"))).join("")+"</div>";
      }
      html+='<div class="links">'+["statistics","learning","schedule"].filter(k=>c[k]!==false).map(k=>b(k,false,this.detail===k)).join("")+
        (c.controls!==false?'<a href="/config/devices/device/'+encodeURIComponent(this.system.id)+'">'+t("settings")+"</a>":"")+"</div>";
      if(this.detail && c[this.detail]!==false)html+=this.detail==="schedule"?(this.schedule?schedulePanel(h,this.schedule,this.busy):t(this.error?"unavailable":"loading")):this.data?(this.detail==="statistics"?statsPanel(h,this.data,this.history,this.system,s,this.error):modelPanels(h,this.data,format)):t(this.error?"unavailable":"loading");
    }
    if(this.error)html+='<p class="notice" role="alert">'+e(this.error)+" "+b("retry")+"</p>";
    this.shadowRoot.innerHTML='<style>'+cardCSS+'</style><ha-card class="'+(c.compact?"compact":"")+'">'+html+"</ha-card>";
  }
}
