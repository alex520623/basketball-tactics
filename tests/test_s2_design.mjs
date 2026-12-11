import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {s2View,s2Focus} from "../frontend/workstation.mjs";
const base=new URL("../outputs/named-llm-reviews-20261130/",import.meta.url);
function sample(id){return [JSON.parse(readFileSync(new URL("clips/"+id+".json",base))),JSON.parse(readFileSync(new URL("named-plays/"+id+".json",base))).candidates.find(c=>c.pattern==="chicago")];}
test("basket-facing display rotates both basket hypotheses without changing source positions",()=>{
 const p={x:5.25,y:25},copy={...p};
 assert.deepEqual(s2View(p,"left"),{x:27,y:33.75});
 assert.deepEqual(s2View({x:88.75,y:25},"right"),s2View(p,"left"));
 assert.deepEqual(p,copy);
});
test("Chicago highlighted actors change at source step boundaries on two real clips",()=>{
 for(const id of ["0021500035-e89-s001","0021500476-e154-s002"]){
 const [clip,c]=sample(id),before=s2Focus(clip,c,c.stages[1].frame_index-1),screen=s2Focus(clip,c,c.stages[1].frame_index),handoff=s2Focus(clip,c,c.stages[2].frame_index);
 assert.equal(before.ids.size,0);
 assert.deepEqual(screen.ids,new Set([c.roles.receiver.player_id,c.roles.screener.player_id]));
 assert.deepEqual(handoff.ids,new Set([c.roles.initiator.player_id,c.roles.receiver.player_id]));
 assert.equal(s2Focus(clip,c,c.range.end_frame_index+1).ids.size,0);
 assert.equal(screen.step.metrics[0].metric,c.measurements.find(m=>m.key==="screen_gap"));
 assert.equal(handoff.step.metrics[0].metric,c.measurements.find(m=>m.key==="handoff_gap"));
 }
});
test("SVG renderer consumes real frames and emits labels and actors without source changes", async t=>{
 const {renderS2}=await import("../frontend/workstation.mjs");
 class Element {
  constructor(){this.textContent="";this.children=[];this.attributes={};this.dataset={};this.style={setProperty(){}};this.classList={add(){},remove(){},toggle(){}};this.checked=true;this.offsetWidth=280;this.offsetHeight=100;}
  setAttribute(k,v){this.attributes[k]=v;}
  toggleAttribute(k,on){if(on)this.attributes[k]="";else delete this.attributes[k];}
  append(e){this.children.push(e);}
  replaceChildren(){this.children=[];}
  getBoundingClientRect(){return {width:800,height:500,left:0,top:0};}
  get lastChild(){return this.children.at(-1);}
  get previousSibling(){return this.parent?.children[this.parent.children.indexOf(this)-1];}
  insertBefore(a,b){this.children=this.children.filter(e=>e!==a);this.children.splice(this.children.indexOf(b),0,a);}
  get offsetWidth(){return 280;} set offsetWidth(v){}
  get offsetHeight(){return 100;} set offsetHeight(v){}
  get offsetWidthValue(){return 280;}
 }
 const oldDocument=globalThis.document,nodes=new Map();
 const get=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
 globalThis.document={getElementById:get,createElementNS:()=>new Element(),createElement:()=>new Element(),querySelector:()=>new Element(),querySelectorAll:()=>[]};
 t.after(()=>{globalThis.document=oldDocument;});
 Element.prototype.append=function(e){if(e.parent)e.parent.children=e.parent.children.filter(child=>child!==e);e.parent=this;this.children.push(e);};
 for(const id of ["0021500035-e89-s001","0021500476-e154-s002"]){
 const [clip,c]=sample(id),before=JSON.stringify(clip);
 get("hide-defense").checked=false;get("show-names").checked=true;
 for(const stage of c.stages){
   const state={clip,namedPlays:{candidates:[c]},namedPlayId:c.candidate_id,selected:null};
   assert.equal(renderS2(state,stage.frame_index,()=>{}),true);
   const svg=get("s2-svg");
   assert.match(svg.attributes["aria-label"],new RegExp(c.name));
   assert.ok(svg.children.some(e=>e.attributes.class==="s2-annotations"));
   const flatten=e=>[e,...e.children.flatMap(flatten)];
   const features=flatten(svg).filter(e=>e.attributes["data-court-feature"]);
   assert.equal(features.filter(e=>e.attributes["data-court-feature"]==="three-point").length,2);
   assert.ok(features.every(e=>Number(e.attributes["stroke-opacity"])>0));
   assert.ok(features.every(e=>e.attributes.stroke!=="none"));
   const layers=flatten(svg).filter(e=>e.attributes["data-layer"]);
   assert.deepEqual(layers.map(e=>e.attributes["data-layer"]),S2_LAYER_ORDER);
   const players=flatten(svg).filter(e=>e.attributes.class==="player-marker");
   const offense=new Set(clip.frames[stage.frame_index].players.filter(p=>p.team_id===c.offense_team_id).map(p=>p.player_id));
   const ordered=flatten(svg);
   const active=s2Focus(clip,c,stage.frame_index);
   const names=ordered.filter(e=>e.attributes.class==="actor-label");
   assert.deepEqual(new Set(names.map(e=>e.attributes["data-player-id"])),active.ids);
   assert.ok(names.every(e=>e.textContent===clip.players.find(p=>p.player_id===e.attributes["data-player-id"]).last_name));
   assert.ok(!ordered.some(e=>["role-label","label-leader","label-capsule","next-label"].includes(e.attributes.class)));
   const trailOwners=new Set(ordered.map(e=>e.attributes["data-trail-player"]).filter(Boolean));
   assert.deepEqual(trailOwners,active.ids);
   const tooltip=get("court-distance-tooltip"),hits=ordered.filter(e=>e.attributes.class==="distance-hit");
   assert.equal(hits.length,active.step?.metrics.length??0);
   assert.equal(tooltip.hidden,true);
   hits.forEach((hit,i)=>{
     const {metric}=active.step.metrics[i];
     const time=(clip.frames[metric.end_frame_index].t_ms/1000).toFixed(2);
     const caption=`${metric.value.toFixed(2)} ${metric.unit} · ${time}s`;
     hit.onpointerenter();
     assert.equal(tooltip.hidden,false);
     assert.equal(tooltip.textContent,caption);
     hit.onpointerleave();
     assert.equal(tooltip.hidden,true);
   });
   for(const attack of players.filter(e=>offense.has(e.attributes["data-player-id"])))
     for(const defender of players.filter(e=>!offense.has(e.attributes["data-player-id"])))
       assert.ok(ordered.indexOf(attack)>ordered.indexOf(defender),"defenders cannot paint over any offensive marker (0% occlusion)");

   assert.equal(JSON.stringify(clip),before);
 }
 }
});
import {s2LabelLayout} from '../frontend/workstation.mjs';
import {boxesIntersect,boxCrossesLine} from '../frontend/workbench.mjs';

test("all labels at screen and handoff frames avoid halos, routes and each other",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 for(const index of [420,494])for(const size of [{width:750,height:510},{width:550,height:330}]){
  const layout=s2LabelLayout(clip,c,index,size);
  assert.equal(layout.labels.length,layout.requests.length,"every label has a valid location");
  layout.labels.forEach((a,i)=>{
   assert.ok(!layout.markers.some(b=>boxesIntersect(a,b)),a.text+" avoids every marker halo");
   assert.ok(!layout.routes.some(route=>!route.isTrail&&boxCrossesLine(a,route)),a.text+" avoids next-step route");
   assert.ok(!layout.labels.slice(i+1).some(b=>boxesIntersect(a,b)),a.text+" avoids every label");
  });
 }
});
import {timelineChip,stepDescription,analysisIntervals} from "../frontend/workbench.mjs";
test("step cards describe source surnames, including unmeasured setup steps",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 const spans=analysisIntervals(clip,"named",c);
 assert.equal(stepDescription(clip,c,spans[0]),"Douglas 在低位站位。");
 assert.equal(stepDescription(clip,c,spans[1]),"Douglas 從 Asik 身旁繞出（相距 3.03 ft）");
 assert.equal(stepDescription(clip,c,spans[2]),"Cunningham 與 Douglas 靠近（相距 2.43 ft）");
 assert.equal(spans[2].start,490);
 assert.equal((spans[2].startMs/1000).toFixed(2),"19.60");
 const manifest=JSON.parse(readFileSync(new URL("manifest.json",base)));
 for(const entry of manifest.clips.filter(row=>row.named_play_names?.length)){
   const source=JSON.parse(readFileSync(new URL(entry.path,base)));
   const {candidates}=JSON.parse(readFileSync(new URL(entry.named_play_path,base)));
   for(const candidate of candidates)for(const span of analysisIntervals(source,"named",candidate)){
     const text=stepDescription(source,candidate,span);
     assert.ok(source.players.some(player=>player.last_name&&text.includes(player.last_name)),`${candidate.pattern} ${span.label}`);
     assert.doesNotMatch(text,/接應者|原掩護者|發起者|隊友/);
   }
 }
});
test("step trails use the current step with a 1.5-second minimum and a continuous fade",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 const [,screen,handoff]=analysisIntervals(clip,"named",c);
 for(const [step,index] of [[screen,screen.start],[screen,screen.end],[handoff,handoff.start]]){
   const now=clip.frames[index].t_ms;
   const cutoff=Math.min(step.startMs,now-1500);
   const layout=s2LabelLayout(clip,c,index,{width:750,height:510});
   const lines=layout.trailLines;
   assert.ok(lines.length>0);
   assert.ok(lines.every(line=>clip.frames[line.startFrame].t_ms>=cutoff&&line.endFrame===line.startFrame+1&&line.endFrame<=index));
   assert.ok(Math.min(...lines.map(line=>clip.frames[line.startFrame].t_ms))<cutoff+45);
   assert.equal(Math.max(...lines.map(line=>line.opacity)),1);
   assert.equal(Math.min(...lines.map(line=>line.opacity)),.15);
   assert.ok(new Set(lines.map(line=>line.opacity)).size>10);
 }
});
test("last timeline band reaches clip end without extending the source action interval",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 const last=c.stages.at(-1),geometry=timelineChip(last.t_ms,undefined,clip.timeline.duration_ms);
 assert.equal(geometry.left+geometry.width,100);
 assert.equal(geometry.width,100*(clip.timeline.duration_ms-last.t_ms)/clip.timeline.duration_ms);
});
import {courtGeometry} from "../frontend/workstation.mjs";
test("full and half courts share symmetric NBA geometry in feet",()=>{
 const geometry=courtGeometry();
 const threes=geometry.filter(g=>g.kind==="three-point");
 assert.equal(threes.length,2);
 assert.equal(threes[0].attrs.d,threes[1].attrs.d);
 assert.equal(threes[0].mirror,false);
 assert.equal(threes[1].mirror,true);
 assert.ok(threes[0].attrs.d.includes("A 23.75 23.75"));
 const join=5.25+Math.sqrt(23.75**2-22**2);
 assert.ok(join>14&&join<14.5);
 for(const kind of ["three-point","paint","free-throw","restricted","backboard","rim"]){
   const [left,right]=geometry.filter(g=>g.kind===kind);
   assert.ok(left&&right);
   assert.equal(left.displayBounds.x+left.displayBounds.w,94-right.displayBounds.x);
   assert.equal(left.displayBounds.y,right.displayBounds.y);
   for(const item of [left,right]){
     const b=item.displayBounds;
     assert.ok(b.x>=0&&b.y>=0&&b.x+b.w<=94&&b.y+b.h<=50);
     for(const side of ["left","right"]){
       if(item.side!==side)continue;
       const corners=[s2View({x:b.x,y:b.y},side),s2View({x:b.x+b.w,y:b.y+b.h},side)];
       assert.ok(corners.every(p=>p.x>=0&&p.x<=54&&p.y>=0&&p.y<=41),kind+" remains in half court viewBox");
     }
   }
 }
 assert.deepEqual(geometry.find(g=>g.kind==="paint").attrs,{x:0,y:17,width:19,height:16,fill:"var(--paint)"});
});
import {S2_LAYER_ORDER,displayPlayerPoints,ballDisplayPoint,viewSelection} from "../frontend/workstation.mjs";
test("defender display offsets stay within 0.3 ft and ball stays outside the selected reference marker",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 for(const index of [420,494])for(const scale of [5,8,13]){
   const frame=clip.frames[index],before=JSON.stringify(frame),radius=14/scale;
   const points=displayPlayerPoints(frame,c.offense_team_id,radius);
   points.forEach(p=>{
     const source=frame.players.find(v=>v.player_id===p.player_id),distance=Math.hypot(p.x-source.x,p.y-source.y);
     assert.ok(distance<=.300001);
     if(source.team_id===c.offense_team_id)assert.equal(distance,0);
   });
   const ball=ballDisplayPoint(frame,points,radius,4/scale),owner=points.find(p=>p.player_id===ball.ownerId);
   assert.ok(Math.abs(Math.hypot(ball.x-owner.x,ball.y-owner.y)-radius-ball.r)<.000001);
   assert.equal(JSON.stringify(frame),before);
 }
});
test("view selection is exclusive and survives different time/step reads",()=>{
 for(const half of [true,false])for(const frame of [420,494,500]){
   const selection=viewSelection(half);
   assert.equal(selection.filter(s=>s.pressed).length,1);
   assert.equal(selection.find(s=>s.pressed).half,half);
 }
});
test("surnames stay close without leaders and never look closer to another player",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 for(const half of [true,false])for(const index of [420,494]){
   const width=800,height=400,scale=Math.min(width/(half?54:98),height/(half?41:54));
   const layout=s2LabelLayout(clip,c,index,{width,height,half});
   assert.equal(layout.labels.length,2);
   for(const label of layout.labels.filter(l=>l.isName)){
     const x=label.x+label.w/2,y=label.y+label.h/2,d=Math.hypot(x-label.anchor.x,y-label.anchor.y);
     assert.ok(d*scale<=49+.001);
     assert.equal(label.leader,undefined);
     assert.ok(label.otherPoints.every(p=>Math.hypot(x-p.x,y-p.y)+.01>=d));
   }
 }
});
test("compact full court keeps both handoff surnames with unambiguous owners",()=>{
 const [clip,c]=sample("0021500035-e89-s001");
 const layout=s2LabelLayout(clip,c,494,{width:842,height:296,half:false});
 assert.deepEqual(new Set(layout.labels.filter(l=>l.isName).map(l=>l.text)),new Set(["Douglas","Cunningham"]));
 for(const label of layout.labels.filter(l=>l.isName)){
   const x=label.x+label.w/2,y=label.y+label.h/2;
   assert.ok(label.otherPoints.every(p=>Math.hypot(x-p.x,y-p.y)+.01>=Math.hypot(x-label.anchor.x,y-label.anchor.y)));
 }
});
