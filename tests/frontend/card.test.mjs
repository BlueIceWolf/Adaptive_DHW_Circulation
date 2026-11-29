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
 await c.details("statistics");assert.equal(calls.length,2);c.setConfig({});await new Promise(setImmediate);assert.equal(c.system,null);
});
