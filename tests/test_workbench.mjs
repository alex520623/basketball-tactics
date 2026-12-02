import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {resolve} from 'node:path';
import {catalogEntries,gameKey,analysisIntervals,speedSegments} from '../frontend/workbench.mjs';

const root=resolve(process.env.SPORTVU_EXPORT ?? 'outputs/named-plays-20261129-v2');
const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
const available=existsSync(resolve(root,'manifest.json'));
const manifest=available?read('manifest.json'):null;

test('catalog uses actual result references and retains unknown games',()=>{
  const entries=[{clip_id:'0021500476-e2-s001',named_play_path:'unknown.json',named_play_names:[]},
    {clip_id:'0021500552-e7-s001',named_play_names:['Horns'],tactics_path:'screen.json'},
    {clip_id:'custom-clip',analysis_path:'action.json',review_path:'report.json'}];
  assert.equal(gameKey(entries[2]),'other');
  assert.deepEqual(catalogEntries(entries,'all','named'),[entries[1]]);
  assert.deepEqual(catalogEntries(entries,'0021500476','named'),[]);
  assert.deepEqual(catalogEntries(entries,'other','evidence'),[entries[2]]);
  assert.deepEqual(catalogEntries(entries,'all','review'),[entries[2]]);
  assert.equal(catalogEntries(entries).length,3);
  assert.deepEqual(catalogEntries(entries,'all','named','Horns'),[entries[1]]);
  assert.deepEqual(catalogEntries(entries,'all','named','Chicago'),[]);
});

test('invalid source intervals are not drawn or clamped to other frames',()=>{
  const clip={frames:[{t_ms:0},{t_ms:41},{t_ms:80}]};
  const result={phases:[{label:'preparation',start_frame_index:-1,end_frame_index:1},{label:'interaction',start_frame_index:1,end_frame_index:3},{label:'aftermath',start_frame_index:2,end_frame_index:1}]};
  assert.deepEqual(analysisIntervals(clip,'tactics',result),[]);
  assert.deepEqual(analysisIntervals(clip,'named',null),[]);
});

test('speed plot preserves source values, irregular times and missing intervals',()=>{
  const clip={frames:[{t_ms:0},{t_ms:39},{t_ms:80},{t_ms:120},{t_ms:200}]};
  const action={motion_intervals:[{start_frame_index:0,end_frame_index:1,speed_ft_s:4},
    {start_frame_index:1,end_frame_index:2,speed_ft_s:8},
    {start_frame_index:3,end_frame_index:4,speed_ft_s:2}]};
  const paths=speedSegments(clip,action);
  assert.equal(paths.length,2);
  assert.deepEqual(paths[0].map(p=>p.speed),[4,8]);
  assert.equal(paths[0][0].endMs,39);
  assert.equal(paths[1][0].startMs,120);
});

test('real named-play and screen stages map exactly to source frames',{skip:!available},()=>{
  const entry=manifest.clips.find(e=>e.named_play_names?.length && e.tactics_path);
  const clip=read(entry.path),named=read(entry.named_play_path).candidates[0],screen=read(entry.tactics_path).candidates[0];
  assert.equal(clip.provenance.is_synthetic,false);
  for(const [kind,result] of [['named',named],['tactics',screen]]){
    const spans=analysisIntervals(clip,kind,result);
    assert.equal(spans.length,kind==='named'?named.stages.length:screen.phases.length);
    for(const span of spans){assert.equal(span.startMs,clip.frames[span.start].t_ms);assert.equal(span.endMs,clip.frames[span.end].t_ms);}
    if(kind==='named') for(let i=0;i<spans.length-1;i++) assert.ok(spans[i].end<spans[i+1].start,'one named stage is active at each transition');
  }
});

test('real S2 motion plot uses exported intervals without smoothing',{skip:!available},()=>{
  const entry=manifest.clips.find(e=>e.analysis_path);
  const clip=read(entry.path),actions=read(entry.analysis_path).actions;
  for(const action of actions){
    const points=speedSegments(clip,action).flat();
    assert.equal(points.length,action.motion_intervals.length);
    assert.deepEqual(points.map(p=>p.speed),action.motion_intervals.map(i=>i.speed_ft_s));
    const [span]=analysisIntervals(clip,'evidence',action);
    assert.equal(span.playerId,action.player_id);
    assert.equal(span.startMs,action.range.start_t_ms);
  }
});
