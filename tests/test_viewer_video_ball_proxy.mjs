import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {validateBallProxy,validateFullRoster,ballSourceLabel,ballTrailEdges,createFullRoster} from "../frontend/video-full-roster.mjs";

const root=process.env.VIDEO_I10R6_ARTIFACT_DIR;
assert.ok(root,"Run Python route QA first and set VIDEO_I10R6_ARTIFACT_DIR");
const raw=readFileSync(join(root,"segment_raw_viewer.json"));
const clip=JSON.parse(raw);
const digest=createHash("sha256").update(raw).digest("hex");
const expected=JSON.parse(readFileSync(join(root,"segment_proxy_api.json")));
const baseline=JSON.parse(readFileSync(join(root,"segment_baseline_api.json")));
test("actual accepted API response, unchanged player layer and input",()=>{
  const before=JSON.stringify(clip);
  assert.equal(validateBallProxy(expected,clip,digest),expected);
  assert.equal(validateFullRoster(baseline,clip,digest),baseline);
  assert.deepEqual(expected.frames.map(f=>f.players),baseline.frames.map(f=>f.players));
  assert.equal(JSON.stringify(clip),before);
  assert.equal(expected.summary.ball_observed_frames,0);
  assert.ok(expected.frames.every(f=>f.players.length===10&&f.ball.z===null));
});
for(const [name,mutate] of [
  ["wrong source digest",d=>d.source_hashes.viewer_clip_sha256="0".repeat(64)],
  ["invented true ball observation",d=>d.summary.ball_observed_frames=1],
  ["tactical evidence",d=>d.policy.use_for_tactical_evidence=true],
  ["missing player",d=>d.frames[0].players.pop()],
  ["wrong ball coordinate",d=>d.frames[0].ball.x=d.frames[0].ball.x===1?2:1],
  ["wrong ball anchor",d=>d.frames.find(f=>f.ball.anchor_refs.length).ball.anchor_refs[0].frame_index=999999],
  ["unmarked ball break",d=>d.frames[0].ball.break_before=false],
  ["wrong count",d=>d.summary.ball_position_source_counts.ball_plane_projection++],
  ["wrong audit projection",d=>d.ball_image_audit.find(a=>a.status==="selected_proxy_anchor").projected_xy_ft=[1,1]],
  ["wrong audit shot",d=>d.ball_diagnostics.by_shot[0].selected_proxy_anchors++],
])test("reject "+name,()=>{
  const doc=structuredClone(expected);mutate(doc);assert.throws(()=>validateBallProxy(doc,clip,digest));
});
test("only supported within-shot trail edges, including dashed interpolation",()=>{
  const p=(x,position_source,chain_id,break_before=false)=>({x,y:20,position_source,chain_id,break_before});
  const points=[p(10,"ball_plane_projection",1,true),p(12,"ball_linear_interpolation",1),
    p(14,"ball_plane_projection",1),p(14,"ball_blocked_gap_hold",null,true),
    p(60,"ball_plane_projection",2,true),p(62,"ball_plane_projection",2),
    p(80,"ball_plane_projection",3,true)];
  const doc={frames:points.map((ball,i)=>({t_ms:i*100,shot_id:i===6?2:1,ball}))};
  const edges=ballTrailEdges(doc,5,1000);
  assert.deepEqual(edges.map(e=>[e.a.x,e.b.x,e.interpolated]),[[10,12,true],[12,14,true],[60,62,false]]);
  assert.deepEqual(ballTrailEdges(doc,6,1000),[]);
  assert.deepEqual(ballTrailEdges(doc,5,50),[]);
  assert.equal(ballSourceLabel(points[0]),"球平面投影");
  assert.equal(ballSourceLabel(points[3]),"球缺口保留");
});
function uiMock(){
  const oldDocument=globalThis.document,oldFetch=globalThis.fetch;
  const nodes=new Map();
  const get=id=>{
    if(!nodes.has(id))nodes.set(id,{hidden:false,disabled:false,textContent:"",
      setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];},
      addEventListener(k,f){this[k]=f;}});
    return nodes.get(id);
  };
  globalThis.document={getElementById:get};
  return {get,restore(){globalThis.document=oldDocument;globalThis.fetch=oldFetch;}};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test("full-video load automatically reconstructs, downloads, toggles raw without refetch",async()=>{
  const ui=uiMock(),calls=[];
  let controller;
  try{
    globalThis.fetch=async(url,opts)=>{
      calls.push(url);assert.equal(opts.headers["X-Requested-With"],"basketball-tactics");
      return {ok:true,json:async()=>expected};
    };
    controller=createFullRoster({redraw:()=>{controller?.frame(0);}});
    controller.bind(clip,digest);await tick();
    assert.equal(controller.active(),true);
    assert.equal(controller.document(),expected);
    assert.equal(calls.length,1);assert.ok(calls[0].startsWith("/api/video-ball-proxy/"));
    const dl=ui.get("full-roster-download");
    assert.ok(dl.download.endsWith("-ball-plane-proxy.json"));assert.equal(dl.hidden,false);
    await ui.get("full-roster-toggle").click();assert.equal(controller.active(),false);
    await ui.get("full-roster-toggle").click();assert.equal(controller.active(),true);
    assert.equal(calls.length,1);
  }finally{controller?.clear();ui.restore();}
});
test("failed projection falls back to verified old display and explicitly labels the ball",async()=>{
  const ui=uiMock(),calls=[];
  let controller;
  try{
    globalThis.fetch=async url=>{
      calls.push(url);
      return url.includes("video-ball-proxy")?{ok:false,json:async()=>({error:{message:"missing calibration"}})}:
        {ok:true,json:async()=>baseline};
    };
    controller=createFullRoster({redraw:()=>{controller?.frame(0);}});
    controller.bind(clip,digest);await tick();
    assert.equal(calls.length,2);assert.equal(controller.document(),baseline);
    assert.match(ui.get("full-roster-status").textContent,/中央示意/);
    assert.ok(ui.get("full-roster-download").download.endsWith("-full-roster-display.json"));
  }finally{controller?.clear();ui.restore();}
});
test("both API failures leave original clip and actionable retry button",async()=>{
  const ui=uiMock();
  let controller;
  try{
    globalThis.fetch=async()=>({ok:false,json:async()=>({error:{message:"unavailable"}})});
    controller=createFullRoster({redraw:()=>{}});
    controller.bind(clip,digest);await tick();
    assert.equal(controller.active(),false);assert.equal(controller.document(),null);
    assert.equal(ui.get("full-roster-toggle").disabled,false);
    assert.equal(ui.get("full-roster-download").hidden,true);
    assert.match(ui.get("full-roster-status").textContent,/重建失敗/);
  }finally{controller?.clear();ui.restore();}
});
test("leaving clip cancels background request and discards stale result",async()=>{
  const ui=uiMock();
  let controller,resolveFetch,signal;
  try{
    globalThis.fetch=(url,opts)=>{signal=opts.signal;return new Promise(r=>{resolveFetch=r;});};
    controller=createFullRoster({redraw:()=>{}});
    controller.bind(clip,digest);controller.clear();
    assert.equal(signal.aborted,true);
    resolveFetch({ok:true,json:async()=>expected});await tick();
    assert.equal(controller.active(),false);assert.equal(ui.get("full-roster-controls").hidden,true);
  }finally{controller?.clear();ui.restore();}
});
