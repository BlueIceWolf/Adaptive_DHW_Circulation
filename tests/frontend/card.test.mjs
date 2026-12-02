import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
const registry=new Map();
class Element {
  attachShadow(){this.shadowRoot={innerHTML:"",addEventListener(){}}}
}
const context={HTMLElement:Element,window:{},document:{createElement:k=>new (registry.get(k))()},
  customElements:{get:k=>registry.get(k),define:(k,v)=>registry.set(k,v)}};
const bundle=readFileSync(new URL("../../custom_components/adaptive_dhw_circulation/www/adaptive-dhw-circulation-card.js",import.meta.url),"utf8");
vm.runInNewContext(bundle,context);
const Card=registry.get("adaptive-dhw-circulation-card");
const systems=["a","b"].map(id=>({id,name:id,profile:"individual",entities:{mode:"select."+id,pump:"binary_sensor."+id,request_now:"button.run_"+id,release_now:"button.stop_"+id,calibrate:"button.cal_"+id}}));
function setup(){
 const calls=[], states={};
 for(const [key,id] of Object.entries(systems[1].entities))states[id]={state:key==="mode"?"manual":"off",attributes:{options:["manual","off","automatic","observe"]}};
 const h={connection:{},entities:{},devices:{},states,language:"de",config:{},callWS:async msg=>{calls.push(msg);return msg.type.endsWith("installations")?systems:{}},callService:async(...args)=>calls.push(args)};
 const c=new Card();c.setConfig({device:"b"});c.hass=h;return {c,h,calls};
}
test("editor and sections",()=>{assert.ok(Card.getConfigElement());assert.equal(Card.getStubConfig().type,"custom:adaptive-dhw-circulation-card");assert.equal(new Card().getGridOptions().columns,12)});
test("isolates installations, handles absent sensors and ignores unrelated states",async()=>{
 const {c,h,calls}=setup();await new Promise(setImmediate);assert.equal(c.system.id,"b");assert.match(c.shadowRoot.innerHTML,/—/);assert.equal(calls.length,1);
 let paints=0;c.render=()=>paints++;c.hass={...h,states:{...h.states,other:{state:"on"}}};assert.equal(paints,0);
 for(const key of ["manual","automatic","observe","off","request_now","release_now","calibrate"])await c.action(key);
 assert.deepEqual(calls.slice(1).map(x=>[x[0],x[1],x[2].entity_id]),[
 ...Array(4).fill(["select","select_option","select.b"]),["button","press","button.run_b"],["button","press","button.stop_b"],["button","press","button.cal_b"]]);
});
test("no implicit selection with two systems, statistics load on demand",async()=>{
 const {c,calls}=setup();await new Promise(setImmediate);await c.details("learning");assert.equal(calls.length,2);
 await c.details("statistics");assert.equal(calls.length,3);assert.equal(calls[2].entity_ids[0],"binary_sensor.b");c.setConfig({});await new Promise(setImmediate);assert.equal(c.system,null);
});
test("schedule editor loads windows and persists changes through the integration",async()=>{
 const {c,h,calls}=setup(),schedule={version:1,days:[[{start:"05:30",end:"07:00",enabled:true}],[],[],[],[],[],[]]};
 const base=h.callWS;h.callWS=async msg=>{calls.push(msg);if(msg.type.endsWith("/schedule"))return schedule;if(msg.type.endsWith("/schedule/save"))return msg.schedule;return base(msg)};
 await new Promise(setImmediate);await c.details("schedule");assert.match(c.shadowRoot.innerHTML,/05:30/);
 await c.editSchedule("window-add-0");assert.equal(c.schedule.days[0].length,2);assert.ok(calls.some(x=>x.type.endsWith("/schedule/save")));
});
test("14 day recorder scan uses configured source sensors and compares pump, tank and charge state",async()=>{
 const {c,h,calls}=setup(),entities={tank:"sensor.tank",outlet:"sensor.outlet",return:"sensor.return",pump:"binary_sensor.pump"};
 c.system={id:"b",entities,inputs:{tank:"sensor.real_tank",outlet:"sensor.real_outlet",return:"sensor.real_return",pump:"switch.real_pump",heating:"binary_sensor.heating"},flow_threshold:.4};
 const end=Date.now()/1000,previous=end-61;
 const series={
  "sensor.real_outlet":[{s:"40",lu:previous},{s:"42",lu:end}],
  "sensor.real_tank":[{s:"60",lu:previous},{s:"58",lu:end}],
  "sensor.real_return":[{s:"30",lu:previous},{s:"29",lu:end}],
  "switch.real_pump":[{s:"off",lu:previous},{s:"off",lu:end}],
  "binary_sensor.heating":[{s:"off",lu:previous},{s:"off",lu:end}],
 };
 h.callWS=async msg=>{calls.push(msg);if(msg.type.endsWith("/statistics"))return {runs:[],draws:[],profile:[],cooling:{points:{}}};if(msg.type==="history/history_during_period")return series;if(msg.type.endsWith("/history/import"))return {imported:1};return {}};
 await c.details("statistics");assert.equal(c.history.candidates.length,1);assert.equal(c.history.imported.imported,1);
 const request=calls.find(x=>x.type==="history/history_during_period");assert.ok(Date.parse(request.end_time)-Date.parse(request.start_time)>=13*86400000);assert.ok(request.entity_ids.includes("sensor.real_outlet"));
});
