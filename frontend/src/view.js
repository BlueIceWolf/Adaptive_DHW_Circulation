
const DOMAIN = "adaptive_dhw_circulation";
const TAG = "adaptive-dhw-circulation-card";
const textPairs = {
  system:["Zirkulationsanlage","Circulation system"], title:["Kartentitel","Card title"], compact:["Kompakt","Compact"],
  schema:["Hydraulikschema","Hydraulic diagram"], statistics:["Statistik","Statistics"], learning:["Lernübersicht","Learning models"], schedule:["Zeitplanung","Schedule"],
  enabled:["Aktiv","Enabled"], addWindow:["Zeitfenster hinzufügen","Add time window"],
  scheduleHelp:["Vorgegebene Komfortzeiten je Wochentag. Über Mitternacht laufende Zeiten sind möglich.","Set comfort windows for each weekday. Windows can cross midnight."],
  historyScan:["Recorder-Rückblick · mögliche Entnahmen erkannt","Recorder lookback · possible draws found"],historyAdded:["neu ins Lernprofil übernommen","newly added to the learning profile"],historyAlready:["bereits bekannt","already present"],
  animation:["Fließanimation","Flow animation"], controls:["Bedienelemente","Controls"], automatic:["Automatik","Automatic"],
  manual:["Manuell","Manual"], observe:["Beobachten","Observe"], off:["Aus","Off"], request_now:["Jetzt zirkulieren","Circulate now"],
  release_now:["Pumpenlauf beenden","End pump run"], calibrate:["Kalibrierung starten","Start calibration"],
  settings:["Einstellungen","Settings"], pump:["Pumpe","Pump"], active:["Läuft","Running"], idle:["Steht","Stopped"],
  tank:["Speicher","Tank"],outlet:["Austritt","Outlet"],return:["Rücklauf","Return"],runtime:["Laufzeit","Current run"],
  supplementary_return_target:["Rücklaufziel","Return target"],learned_runtime:["Gelernte Laufzeit","Learned runtime"],
  today_runtime:["Laufzeit heute","Runtime today"],today_draws:["Entnahmen heute","Draws today"],next_demand:["Erwarteter Bedarf","Expected demand"],
  noSystem:["Anlage im Karteneditor auswählen","Select a system in the card editor"], unavailable:["Anlage nicht verfügbar","System unavailable"],
  loading:["Wird geladen …","Loading …"], retry:["Erneut laden","Retry"], unknown:["Unbekannt","Unknown"], empty:["Keine verwertbaren Daten","No usable data"],
  thermal:["Thermisch abgeleitet","Thermally inferred"], measured:["Gemessen","Measured"], unusable:["Nicht verwertbar","Unusable"],
  runModel:["Pumpenlaufzeit","Pump runtime"], coolModel:["Auskühlverhalten","Cooling"], useModel:["Nutzungszeiten","Usage times"],
  samples:["Verwertbare Messungen","Usable samples"],updated:["Zuletzt aktualisiert","Last update"],hours:["Temperaturverlauf · 14 Tage","Temperature history · 14 days"],
  runs:["Letzte Pumpenläufe","Recent pump runs"],draws:["Letzte Entnahmen","Recent draws"],heat:["Wochenprofil · Entnahmen je Viertelstunde","Weekly profile · draws per quarter hour"],
  cool:["Auskühlkurve · mittlerer Temperaturverlust (Median)","Cooling curve · median temperature loss"], start:["Beginn","Start"],
  predicted:["Prognose bis Ziel","Predicted to target"],actual:["Gemessen bis Ziel","Measured to target"],total:["Gesamtlauf","Total run"],
  quality:["Datenqualität","Data quality"], duration:["Dauer","Duration"], learning_samples:["Beobachtete Zeitfenster","Observed intervals"],
  qualityRuns:["Lernläufe","Learning runs"], learned:["Ergebnis vorhanden","Result available"], gathering:["Sammelt Messungen","Collecting samples"],
  failure:["Aktion fehlgeschlagen","Action failed"], outage:["Bei HA-Ausfall fehlt eine unabhängige Absicherung.","Independent backup is missing if HA fails."],
  gap:["Grau schraffiert = unbekannt","Grey hatching = unknown"],close:["Schließen","Close"], state:["Betriebszustand","Operating state"],
  more:["Ausführlich","Detailed"], mode:["Betriebsmodus","Operating mode"],reason:["Entscheidungsgrund","Decision"],balance:["Anzahl je Nachweisart","Counts by evidence type"],
  cooldownQuality:["Rücklauftemperatur in Ruhephasen","Return temperature during quiet periods"],useQuality:["Beobachtete Viertelstunden","Observed quarter hours"],
  noHot:["Warmwasser unter Starttemperatur","Hot water below start temperature"],dayNames:["Mo Di Mi Do Fr Sa So","Mon Tue Wed Thu Fri Sat Sun"]
};
const language = h => (h?.locale?.language || h?.language || "de");
const label = (h,k) => textPairs[k]?.[language(h).startsWith("de") ? 0 : 1] ?? k;
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const known = state => state != null && !["unknown","unavailable",""].includes(state);
function dateLabel(h,time) {
  if (!time) return "—";
  const date = new Date(typeof time === "number" ? time * 1000 : time);
  return Number.isFinite(+date) ? date.toLocaleString(language(h),{timeZone:h.config?.time_zone,month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "—";
}
function temperatureColor(state,unit) {
  if (!known(state) || !Number.isFinite(Number(state))) return "var(--disabled-text-color,#999)";
  const c = unit === "°F" ? (Number(state)-32)*5/9 : unit === "K" ? Number(state)-273.15 : Number(state);
  const t = Math.max(0,Math.min(1,(c-20)/35));
  return "rgb("+[55+187*t,147-12*t,222-182*t].map(Math.round).join(",")+")";
}
function hydraulic(h,states,animate,format) {
  const color = k => temperatureColor(states[k]?.state, states[k]?.attributes.unit_of_measurement);
  const running = states.pump?.state === "on";
  return `<svg class="hydro" viewBox="0 0 350 136" role="img" aria-label="${label(h,"schema")}">
  <rect x="9" y="15" width="84" height="108" rx="22" fill="${color("tank")}" fill-opacity=".13" stroke="${color("tank")}" stroke-width="3"/>
  <text x="51" y="62">${label(h,"tank")}</text><text class="reading" x="51" y="85">${escapeHtml(format("tank"))}</text>
  <path d="M94 37 H304 Q322 37 322 55 V68" stroke="${color("outlet")}"/><path d="M322 68 V84 Q322 101 304 101 H94" stroke="${color("return")}"/>
  ${running && animate ? '<path class="flow" d="M94 37 H304 Q322 37 322 55 V84 Q322 101 304 101 H94"/>' : ""}
  <text x="204" y="23">${label(h,"outlet")} · ${escapeHtml(format("outlet"))}</text>
  <text x="205" y="126">${label(h,"return")} · ${escapeHtml(format("return"))}</text>
  <text x="164" y="42">▸</text><text x="164" y="106">◂</text>
  <circle cx="247" cy="101" r="13" fill="var(--card-background-color,#fff)" stroke="${running?"#35a875":color("return")}" stroke-width="3"/>
  <text x="247" y="106">◀</text></svg>`;
}
const cardCSS = `
:host{display:block;color:var(--primary-text-color);container-type:inline-size;font-family:var(--paper-font-body1_-_font-family,inherit)}
ha-card{display:block;padding:16px;background:var(--ha-card-background,var(--card-background-color));border-radius:var(--ha-card-border-radius,18px)}
header,.bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
h2,h3,h4,p{margin:0}h2{font-size:1.15rem}h3{font-size:1rem;margin:12px 0 6px}h4{font-size:.9rem}
small,.muted{color:var(--secondary-text-color)}.status{font-weight:600;margin:8px 0 2px}
.badge,button,.tile,.model,.notice,.chart{border-radius:12px}.badge{background:var(--secondary-background-color);padding:5px 9px;font-size:.8rem}
.on,.selected{background:color-mix(in srgb,#35a875 20%,var(--card-background-color))!important}
.grid,.actions{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:10px 0}
.tile,.model,.chart{background:var(--secondary-background-color);padding:10px;overflow-wrap:anywhere}.tile b,.model small{display:block}.tile b{margin-top:4px}
.compact .tile{padding:7px}.compact .hydro{max-height:124px}
button, a{font:inherit;color:inherit}button{padding:8px;border:1px solid var(--divider-color);background:var(--card-background-color);cursor:pointer}button:disabled{opacity:.48;cursor:default}
button:focus-visible,a:focus-visible{outline:2px solid var(--primary-color)}.warn,.notice{padding:8px;margin-top:6px;border-inline-start:3px solid #d08730}.warn{border-color:var(--error-color,#c94145)}
.hydro{width:100%;height:auto;max-height:164px;margin-top:7px}.hydro path{stroke-width:6;fill:none}.hydro text{font:12px sans-serif;text-anchor:middle;fill:currentColor}.hydro .reading{font-weight:bold;font-size:17px}
.hydro .flow{stroke:var(--card-background-color);stroke-width:2;stroke-dasharray:3 12;animation:flow 1.4s linear infinite}@keyframes flow{to{stroke-dashoffset:-30}}@media(prefers-reduced-motion:reduce){.flow{animation:none!important}}
.model{border-inline-start:3px solid #9471c3;margin:6px 0}.model small{margin-top:4px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.82rem}th,td{text-align:start;padding:4px;border-bottom:1px solid var(--divider-color)}
.week{display:grid;grid-template-columns:2.4em repeat(96,minmax(1px,1fr));gap:0;align-items:stretch;margin:5px 0}.week i{margin:1px 0;min-height:12px}.gap{background:repeating-linear-gradient(135deg,#8885 0 2px,transparent 2px 4px)}
.schedule{display:grid;gap:8px}.schedule-day{padding:9px;border-radius:12px;background:var(--secondary-background-color)}.schedule-day>b{display:block;margin-bottom:6px}.schedule-window{display:grid;grid-template-columns:1fr minmax(75px,1fr) auto minmax(75px,1fr) 36px;gap:6px;align-items:center;margin:5px 0}.schedule-window label{display:flex;align-items:center;gap:4px;font-size:.8rem}.schedule-window input[type=time]{width:100%;min-width:0;padding:6px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:inherit;font:inherit}.schedule-day>button{margin-top:5px}
.chart svg{width:100%;height:56px}.chart{margin:4px 0}.links{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.links button,.links a{font-size:.86rem}.links a{margin-inline-start:auto}
@container(max-width:400px){.grid,.actions{grid-template-columns:repeat(2,minmax(0,1fr))}ha-card{padding:12px}}@container(max-width:240px){.grid,.actions{grid-template-columns:1fr}}
`;
