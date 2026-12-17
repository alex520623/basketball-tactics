import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createVideoAnalysis} from '../frontend/video-analysis.mjs';

test('LLM inputs and submit live inside visible Tactical Review panel',()=>{
  const html=fs.readFileSync(new URL('../frontend/index.html',import.meta.url),'utf8');
  const panel=html.slice(html.indexOf('id="video-tactical-panel"'),html.indexOf('id="named-input-view"'));
  for(const id of ['video-llm-consent','video-llm-submit','video-llm-status','video-llm-config','video-llm-settings','video-llm-source']){
    assert.equal((html.match(new RegExp('id="'+id+'"','g'))??[]).length,1);
    assert.ok(panel.includes('id="'+id+'"'),id);
  }
});

class Element {
  constructor(){this.children=[];this.events={};this.checked=false;this.hidden=false;this.disabled=false;this.textContent='';}
  addEventListener(t,f){this.events[t]=f;}
  removeAttribute(){}
  replaceChildren(...children){this.children=children;}
  append(...children){this.children.push(...children);}
  closest(){return this;}
  async click(){if(!this.disabled)await this.events.click?.();}
}
test('configuration during evidence loading, consent, POST, success and provider failure',async()=>{
  const nodes=new Map(),events={};
  const get=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
  const oldDoc=globalThis.document,oldFetch=globalThis.fetch;
  globalThis.document={getElementById:get,createElement:()=>new Element(),addEventListener:(name,f)=>events[name]=f,body:{classList:{contains:()=>false}}};
  const cid='video-segment-y-rbAhT_o--jQ-8000-14000',sha='a'.repeat(64),digest='b'.repeat(64);
  const range={start_t_ms:0,end_t_ms:0,start_frame_index:0,end_frame_index:0};
  const p={kind:'video-observation-evidence-1.0.0',clip_id:cid,source:{viewer_clip_sha256:sha},scope:'screened_video_observations_only',tactical_gate:{status:'blocked'},limitations:[],actions:[
    {evidence_id:'E-COVERAGE',kind:'coverage',label:'coverage',range,metrics:{frame_count:1,frames_with_players:1,player_observations:2,court_ball_observed_frames:0,max_players_observed:2,frames_with_exactly_five_per_group:0}},
    {evidence_id:'E-A',kind:'team_observations',label:'team',range,metrics:{team_id:'A',mean_observed_y_span_ft:10}}]};
  const config={provider:'openai',model:'test-model',label:'OpenAI',configured:true,revision:1};
  const review={clip_id:cid,summary:'攻方弧頂持球，弱側拉開。',observations:[{text:'側翼接應。',evidence_ids:['E-A']}],interpretations:[],conditional_suggestions:[],limitations:['推演資料']};
  let release,posts=0,fail=false;
  globalThis.fetch=async(url,opts)=>{
    if(url.includes('/evidence/'))return new Promise(resolve=>release=()=>resolve({ok:true,json:async()=>({packet:p,input_evidence_sha256:digest,llm:{configured:false,revision:0}})}));
    assert.equal(url,'/api/video-analysis/review');posts++;
    assert.deepEqual(JSON.parse(opts.body),{clip_id:cid,input_evidence_sha256:digest,consent:true,revision:fail?2:1});
    return fail?{ok:false,status:429,json:async()=>({error:{message:'額度受限'}})}:{ok:true,json:async()=>({clip_id:cid,input_evidence_sha256:digest,kind:'llm_video_observation_review',provider:'openai',model:'test-model',validation:{semantic_accuracy_verified:false,schema_and_references:'passed'},review})};
  };
  try{
    const ui=createVideoAnalysis({seek(){}});
    const loading=ui.load({clip_id:cid},sha);
    events['courtside-llm-settings']({detail:config});release();await loading;
    const submit=get('video-llm-submit'),consent=get('video-llm-consent');
    assert.equal(submit.disabled,true);assert.equal(consent.disabled,false);
    await submit.click();assert.equal(posts,0);
    consent.checked=true;consent.events.change();assert.equal(submit.disabled,false);
    await submit.click();assert.equal(posts,1);assert.match(get('video-llm-source').textContent,/LLM · openai/);assert.match(get('video-llm-status').textContent,/已完成/);
    fail=true;events['courtside-llm-settings']({detail:{...config,revision:2}});
    consent.checked=true;consent.events.change();await submit.click();
    assert.equal(posts,2);assert.match(get('video-llm-status').textContent,/429.*額度受限/);assert.match(get('video-llm-source').textContent,/本機/);
  }finally{globalThis.document=oldDoc;globalThis.fetch=oldFetch;}
});
