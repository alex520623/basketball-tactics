import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,access} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {buildManualRequest} from '../frontend/manual-review.mjs';
import {answerIntent,bindLocalQuestionControls,createLocalModelConnection,evaluationMatchesReview,postLocal,reviewPresentation} from '../frontend/named-llm.mjs';

test('model checks share an in-flight request and recover from offline without reloading',async()=>{
  let ready=false,calls=0;
  const connection=createLocalModelConnection(async()=>{
    calls++;
    if(calls===1)throw new Error('offline');
    return {ok:true,json:async()=>({provider:'ollama',model:'qwen3:8b',ready,available_clip_ids:['sample']})};
  });
  const states=[];
  connection.subscribe(state=>states.push(state.ready));
  const first=connection.check();
  assert.equal(connection.check(),first);
  await first;
  assert.equal(connection.status.ready,false);
  assert.equal(connection.status.reason,'offline');
  ready=true;
  await connection.check();
  assert.equal(connection.status.ready,true);
  assert.deepEqual(connection.status.clipIds,['sample']);
  ready=false;
  await connection.check();
  assert.equal(states.at(-1),false);
});

class QuestionButton extends EventTarget{
  constructor(label,question){
    super();this.textContent=label;this.dataset={question};this.attributes=new Map();
  }
  click(){if(!this.disabled)this.dispatchEvent(new Event('click'));}
  setAttribute(name,value){this.attributes.set(name,value);}
  removeAttribute(name){this.attributes.delete(name);}
}

function questionControls(){
  const input=new EventTarget(),send=new QuestionButton('送出問題');
  const shortcuts=['解釋這段戰術','防守可以怎麼應對','新增的快捷問題'].map(question=>new QuestionButton(question,question));
  const calls=[];
  let online=true,complete;
  input.value='我的自訂草稿';
  const controls=bindLocalQuestionControls({input,shortcuts,send,ready:()=>online,
    analyze:question=>postLocal('analyze',{binding:{clip_id:'clip',candidate_id:'candidate'},user_question:question,request_id:'request'},
      (path,options)=>{calls.push({path,...options,body:JSON.parse(options.body)});return new Promise(resolve=>{complete=resolve;});}),
  });
  return {input,send,shortcuts,calls,controls,
    setOnline(value){online=value;controls.refresh();},
    async finish(){complete();await Promise.resolve();},
  };
}

test('a shortcut posts once, locks all send buttons immediately and leaves the custom draft intact',async()=>{
  const {input,send,shortcuts,calls,controls,setOnline,finish}=questionControls();
  const [explain,defend,future]=shortcuts;
  explain.click();
  assert.equal(calls.length,1);
  assert.equal(calls[0].path,'/api/local-llm/analyze');
  assert.equal(calls[0].method,'POST');
  assert.deepEqual(calls[0].body,{clip_id:'clip',candidate_id:'candidate',question:'解釋這段戰術',request_id:'request'});
  assert.equal(input.value,'我的自訂草稿');
  assert.equal(controls.busy,true);
  assert.equal(explain.textContent,'分析中…');
  assert.equal(explain.attributes.get('aria-busy'),'true');
  assert.equal(defend.textContent,'防守可以怎麼應對');
  assert.ok([...shortcuts,send].every(button=>button.disabled));
  for(const button of [...shortcuts,send])button.dispatchEvent(new Event('click'));
  assert.equal(calls.length,1);
  await finish();
  assert.equal(controls.busy,false);
  assert.equal(explain.textContent,'解釋這段戰術');
  assert.equal(explain.attributes.has('aria-busy'),false);
  assert.equal(input.value,'我的自訂草稿');

  setOnline(false);
  assert.ok([...shortcuts,send].every(button=>button.disabled));
  future.dispatchEvent(new Event('click'));
  assert.equal(calls.length,1);
  setOnline(true);
  future.click();
  assert.equal(calls[1].body.question,'新增的快捷問題');
  await finish();
  assert.equal(input.value,'我的自訂草稿');
});

test('plain Enter submits the custom question while Shift+Enter and IME confirmation remain available',async()=>{
  const {input,send,shortcuts,calls,finish}=questionControls();
  function enter(detail={}){
    const event=Object.assign(new Event('keydown',{cancelable:true}),{key:'Enter',...detail});
    input.dispatchEvent(event);
    return event.defaultPrevented;
  }
  input.value='第一行\n第二行';
  assert.equal(enter({shiftKey:true}),false);
  assert.equal(enter({isComposing:true}),false);
  assert.equal(enter({keyCode:229}),false);
  assert.equal(calls.length,0);
  assert.equal(enter(),true);
  assert.equal(calls[0].body.question,'第一行\n第二行');
  assert.equal(send.textContent,'分析中…');
  assert.equal(enter(),true);
  assert.equal(calls.length,1);
  await finish();
  input.value=' ';
  input.dispatchEvent(new Event('input'));
  assert.equal(send.disabled,true);
  assert.equal(shortcuts[0].disabled,false);
  assert.equal(enter(),true);
  assert.equal(calls.length,1);
});

test('display only applies mismatch highlights to the matching sentence and bound field',()=>{
  const correct={text:'測試正確句。',mismatch:false},wrong={text:'測試錯誤句。',mismatch:true};
  const steps=[{step:1,label:'測試步驟',clip_s:1,evidence_id:'f00025',inferred_ball_handler:null,measurements:[]}];
  const review={summary:correct.text+wrong.text};
  const evaluation={assessment:'partially_supports',mismatches:{summary:[correct,wrong]},steps};
  assert.equal(evaluationMatchesReview(evaluation,review),true);
  assert.equal(evaluationMatchesReview(evaluation,{summary:correct.text}),false);
  assert.equal(evaluationMatchesReview({...evaluation,mismatches:{'observations.0.text':[wrong]}},review),false);
});

test('the normal answer excludes mismatches and preserves distances as prose; debug preserves marked sentences',()=>{
  const verified={text:'Cunningham 與 Douglas 相距 2.43 ft。',mismatch:false},wrong={text:'距離是模型猜測。',mismatch:true};
  const review={summary:'兩名球員靠近。',observations:[{text:verified.text+wrong.text,evidence_ids:['m02']}],
    interpretations:[],defensive_response:[],conditional_suggestions:[],limitations:[]};
  const evaluation={mismatches:{'observations.0.text':[verified,wrong]}};
  const normal=reviewPresentation(review,evaluation);
  assert.equal(normal.omitted,1);
  assert.deepEqual(normal.sections.observations[0].text,[verified]);
  assert.deepEqual(normal.sections.observations[0].evidence_ids,['m02']);
  assert.deepEqual(reviewPresentation(review,evaluation,true).sections.observations[0].text,[verified,wrong]);
  assert.equal(answerIntent(''), '解釋這段戰術');
  assert.equal(answerIntent('防守可以怎麼應對'), '防守可以怎麼應對');
});

const base=new URL('../outputs/named-llm-reviews-20261130/',import.meta.url);
const python=new URL(process.platform==='win32'?'../.venv/Scripts/python.exe':'../.venv/bin/python',import.meta.url);
let available=true;try{await access(python);await access(new URL('manifest.json',base));}catch{available=false;}
test('all forty real local inference requests match the Python source adapter and browser fingerprint',{skip:!available},async()=>{
  const manifest=JSON.parse(await readFile(new URL('manifest.json',base),'utf8')),pairs=[];
  for(const entry of manifest.clips.filter(e=>e.named_packet_path)){
    const {packets}=JSON.parse(await readFile(new URL(entry.named_packet_path,base),'utf8'));
    for(const packet of packets)for(const question of ['', '如果弱側提早接應，這段配合有哪些取捨？'])pairs.push({packet,question,expected:await buildManualRequest(packet,question)});
  }
  assert.equal(pairs.length,40);
  const code=`import sys,json\nfrom basketball_tactics.local_llm import build_request\nfor row in json.load(sys.stdin):\n assert build_request(row['packet'],row['question'])==row['expected'],row['packet']['candidate_id']\nprint('matched')`;
  assert.equal(execFileSync(fileURLToPath(python),['-X','utf8','-c',code],{input:JSON.stringify(pairs),encoding:'utf8',maxBuffer:1024*1024,cwd:fileURLToPath(new URL('../',import.meta.url))}).trim(),'matched');
});
