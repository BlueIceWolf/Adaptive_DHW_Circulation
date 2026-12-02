
function modelPanels(h, data, format) {
  const t = k => label(h,k);
  const runs = data.runs?.filter(r => r.usable);
  const profile = data.profile?.filter(Boolean);
  const cooling = data.cooling;
  const model = (name,count,updated,quality,result,ready) => `<section class="model"><h4>${t(name)} · ${t(ready?"learned":"gathering")}</h4>
    <small>${t("samples")} · ${count ?? "—"}　 ${t("updated")} · ${dateLabel(h,updated)}</small>
    <small>${t("quality")} · ${escapeHtml(quality)}</small><b>${escapeHtml(result)}</b></section>`;
  const latest = (rows,key) => rows?.reduce((v,r)=>Math.max(v,r[key] || 0),0);
  return model("runModel",runs?.length,latest(runs,"ended"),runs ? t("measured")+" "+runs.filter(r=>r.inferred===false).length+" · "+t("thermal")+" "+runs.filter(r=>r.inferred===true).length : t("unknown"), format("learned_runtime"),format("learned_runtime")!=="—")
    + model("coolModel",cooling?.count,cooling?.updated,t("cooldownQuality"), Object.entries(cooling?.points||{}).map(([m,k])=>m+" min · "+k+" K").join(" / ")||"—",cooling?.count>0)
    + model("useModel",profile?.reduce((n,c)=>n+c[0],0),profile?.reduce((v,c)=>Math.max(v,c[2]),0),t("useQuality")+" · "+(profile?.length??"—")+" / 672",format("next_demand"),format("next_demand")!=="—");
}
function historyPlot(h,k,items,start,end,unit) {
  const state = r => r.s ?? r.state;
  const time = r => (r.lu ?? r.lc ?? Date.parse(r.last_updated ?? r.last_changed)/1000);
  const values = items.map(state).filter(known).map(Number).filter(Number.isFinite);
  if (!values.length) return '<p>'+label(h,k)+' · '+label(h,"unknown")+'</p>';
  const low = Math.min(...values), high = Math.max(...values);
  const x = ts => Math.max(0, Math.min(300,300*(ts-start)/(end-start)));
  const y = v => 49-42*(v-low)/(high-low || 1);
  const paths = [];
  for(let i=0;i<items.length;i++){
    const value = state(items[i]),a=x(time(items[i])),b=x(i+1<items.length?time(items[i+1]):end);
    if(!known(value)||!Number.isFinite(+value)||!Number.isFinite(a+b))continue;
    const next = i+1<items.length ? state(items[i+1]) : null;
    paths.push("M"+a.toFixed(2)+" "+y(+value).toFixed(2)+" H"+b.toFixed(2)+(known(next)&&Number.isFinite(+next)?" V"+y(+next).toFixed(2):""));
  }
  return `<div class="chart"><b>${label(h,k)}</b> · ${low}–${high} ${escapeHtml(unit)}<svg viewBox="0 0 300 54" preserveAspectRatio="none" role="img" aria-label="${label(h,k)}"><path stroke="${k==="return"?"#528dcb":"#df923b"}" stroke-width="2" fill="none" vector-effect="non-scaling-stroke" d="${paths.join(" ")}"/></svg><small>${dateLabel(h,start)} – ${dateLabel(h,end)}</small></div>`;
}
function historicalDraws(series,entities,start,end,system,h) {
  const rows=key=>series?.[entities[key]]||[];
  const value=r=>r?.s??r?.state;
  const stamp=r=>Number(r?.lu??r?.lc??Date.parse(r?.last_updated??r?.last_changed)/1000);
  const at=(items,ts)=>{let found=null;for(const row of items){const time=stamp(row);if(time>ts)break;found=row}return found};
  const numeric=(r,key)=>{
    if(!known(value(r)))return null;
    let n=Number(value(r));if(!Number.isFinite(n))return null;
    const unit=h.states?.[entities[key]]?.attributes?.unit_of_measurement;
    if(unit==="°F")n=(n-32)*5/9;else if(unit==="K")n-=273.15;
    if(key==="flow"){
      if(["L/h","l/h"].includes(unit))n/=60;
      else if(unit==="m³/h")n=n*1000/60;
    }
    return n;
  };
  const outlet=rows("outlet"),tank=rows("tank"),ret=rows("return"),pump=rows("pump"),heat=rows("heating"),flow=rows("flow");
  const found=[];
  const threshold=Number(system.flow_threshold)||.4;
  for(let i=1;i<flow.length;i++){
    const a=numeric(flow[i-1],"flow"),b=numeric(flow[i],"flow"),ts=stamp(flow[i]);
    if(a!==null&&b!==null&&a<threshold&&b>=threshold&&ts>=start&&ts<=end)
      found.push({start:ts,confidence:100,source:"flow"});
  }
  for(let i=1;i<outlet.length;i++){
    const prev=outlet[i-1],cur=outlet[i],a=stamp(prev),b=stamp(cur),dt=b-a;
    const before=numeric(prev,"outlet"),after=numeric(cur,"outlet");
    if(!Number.isFinite(a+b+before+after)||dt<10||dt>600||after-before<1||(after-before)/dt*60<.25)continue;
    if(b<start||b>end)continue;
    const p0=value(at(pump,a)),p1=value(at(pump,b));
    if(p0!=="off"||p1!=="off")continue;
    if(pump.some(row=>stamp(row)>a&&stamp(row)<=b&&value(row)!=="off"))continue;
    const t0=numeric(at(tank,a),"tank"),t1=numeric(at(tank,b),"tank");
    const r0=numeric(at(ret,a),"return"),r1=numeric(at(ret,b),"return");
    const heating=value(at(heat,b));
    const heatingOn=heating==="on"||heating==="true"||heat.some(row=>stamp(row)>a&&stamp(row)<=b&&(value(row)==="on"||value(row)==="true"));
    if(heatingOn)continue;
    if(t0!==null&&t1!==null&&t1-t0>.3)continue;
    if(heating!=="off"&&heating!=="false"&&(t0===null||t1===null||t1-t0>-.25))continue;
    if(r0!==null&&r1!==null&&r1-r0>=.7)continue;
    found.push({start:b,confidence:t0!==null&&t1!==null&&t1-t0<=-.25?85:70,source:"thermal"});
  }
  const unique=[];
  for(const draw of found.sort((a,b)=>a.start-b.start)){
    const prior=unique.at(-1);
    if(prior&&draw.start-prior.start<=300){if(draw.confidence>prior.confidence)unique[unique.length-1]=draw;continue;}
    unique.push(draw);
  }
  return unique;
}
function schedulePanel(h,schedule,busy) {
  const names=label(h,"dayNames").split(" ");
  const rows=schedule.days.map((windows,day)=>`<section class="schedule-day"><b>${names[day]}</b>${windows.map((w,index)=>`<div class="schedule-window"><label><input type="checkbox" data-action="window-toggle-${day}-${index}" ${w.enabled!==false?"checked":""}>${label(h,"enabled")}</label><input type="time" data-day="${day}" data-index="${index}" data-field="start" value="${escapeHtml(w.start)}"><span>–</span><input type="time" data-day="${day}" data-index="${index}" data-field="end" value="${escapeHtml(w.end)}"><button data-action="window-remove-${day}-${index}" ${busy?"disabled":""}>×</button></div>`).join("")}<button data-action="window-add-${day}" ${busy?"disabled":""}>+ ${label(h,"addWindow")}</button> <button data-action="window-copyworkdays-${day}" ${busy?"disabled":""}>${label(h,"copyWorkdays")}</button> <button data-action="window-copyweekend-${day}" ${busy?"disabled":""}>${label(h,"copyWeekend")}</button></section>`).join("");
  return `<section class="schedule"><h3>${label(h,"schedule")}</h3><p>${label(h,"scheduleHelp")}</p>${rows}</section>`;
}
function statsPanel(h,data,history,system,states,error) {
  const t=k=>label(h,k);
  const heading=k=>"<h3>"+t(k)+"</h3>";
  const table=(keys,rows)=>rows.length ? '<div class="scroll"><table><thead><tr>'+keys.map(k=>"<th>"+t(k)+"</th>").join("")+"</tr></thead><tbody>"+rows.map(row=>"<tr>"+row.map(v=>"<td>"+escapeHtml(v)+"</td>").join("")+"</tr>").join("")+"</tbody></table></div>" : t("empty");
  const sec=n=>Number.isFinite(n)?n+" s":"—";
  const quality=r=>t(!r.usable?"unusable":r.inferred===true?"thermal":r.inferred===false?"measured":"unknown");
  let out=heading("hours");
  if(history) for(const k of ["tank","outlet","return"])out+=historyPlot(h,k,history.series[history.entities?.[k]||system.entities[k]]||[],history.start,history.end,h.states?.[history.entities?.[k]]?.attributes?.unit_of_measurement||states[k]?.attributes.unit_of_measurement||"");
  else out+=escapeHtml(error||t("loading"));
  if(history)out+=`<p class="notice">${t("historyScan")} · ${history.candidates?.length||0} · ${history.imported?.imported??0} ${t("historyAdded")}${history.imported?.duplicate?` · ${history.imported.duplicate} ${t("historyAlready")}`:""}</p>`;
  out+=heading("runs")+table(["start","predicted","actual","total","quality"],(data.runs||[]).slice(-12).reverse().map(r=>[dateLabel(h,r.started),sec(r.estimate),sec(r.to_target),sec(r.seconds),quality(r)]));
  out+=heading("draws")+table(["start","duration","quality"],(data.draws||[]).slice(-12).reverse().map(d=>[dateLabel(h,d.start),sec(d.duration),t(d.direct===true?"measured":d.direct===false?"thermal":"unknown")]));
  out+=heading("heat")+'<small>00:00　·　06:00　·　12:00　·　18:00　·　24:00</small><div class="week">';
  for(let day=0;day<7;day++){
    const name=t("dayNames").split(" ")[day];
    out+="<small>"+name+"</small>";
    for(let i=0;i<96;i++){
      const c=data.profile?.[96*day+i];
      const tip=name+" "+String(Math.floor(i/4)).padStart(2,"0")+":"+String(i%4*15).padStart(2,"0")+" · "+(c?c[1]+" / "+c[0]:t("unknown"));
      out+=c?'<i title="'+tip+'" style="background:rgba(138,99,193,'+(0.12+0.88*Math.min(1,c[1]/Math.max(1,c[0])))+')"></i>':'<i class="gap" title="'+tip+'"></i>';
    }
  }
  return out+'</div><small>'+t("gap")+'</small>'+heading("cool")+table(["duration","coolModel"],Object.entries(data.cooling?.points||{}).map(([m,v])=>[m+" min",v+" K"]))+heading("qualityRuns")+modelPanels(h,data,k=> {
    const s=states[k];return !known(s?.state)?"—":k==="next_demand"?dateLabel(h,s.state):s.state+" "+(s.attributes.unit_of_measurement||"");
  });
}
