import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {validateManifest,validateClip,validateNamedPlays} from '../frontend/model.mjs';
import {catalogEntries} from '../frontend/workbench.mjs';

const run=new URL('../outputs/multi-game-patterns-20261129/',import.meta.url);
const root=new URL('collection/',run);
const base=new URL('../outputs/named-plays-expanded-20261129-v2/',import.meta.url);
const json=async url=>JSON.parse(await readFile(url,'utf8'));
const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
let manifest, summary;
try{manifest=validateManifest(await json(new URL('manifest.json',root)));summary=await json(new URL('summary.json',run));}
catch(e){if(e.code!=='ENOENT')throw e;}

test('new multi-game viewer binds every displayed candidate and filter to real S1 evidence',{skip:!manifest},async()=>{
  const games=new Set(),counts={};
  for(const entry of manifest.clips){
    const bytes=await readFile(new URL(entry.path,root));
    const clip=validateClip(JSON.parse(bytes),entry),data=await json(new URL(entry.named_play_path,root));
    validateNamedPlays(data,clip,sha(bytes),entry);
    assert.equal(clip.provenance.is_synthetic,false);games.add(clip.game.game_id);
    for(const candidate of data.candidates){counts[candidate.pattern]=(counts[candidate.pattern]??0)+1;assert.notEqual(candidate.pattern,'elevator');}
  }
  assert.equal(games.size,14);
  for(const [pattern,count] of Object.entries(manifest.named_play_summary.candidates_by_pattern))assert.equal(counts[pattern]??0,count);
  for(const name of ['Horns','Chicago','Floppy','Motion'])assert.ok(catalogEntries(manifest.clips,'all','named',name).length>0,`${name} filter has actual examples`);
});

test('ten-game scan reports complete source coverage without presenting counts as accuracy',{skip:!summary},async()=>{
  const config=await json(new URL('config.json',run));
  assert.equal(config.games.length,10);assert.equal(summary.protected_code_unchanged,true);
  assert.equal(summary.source_hashes_verified,true);assert.equal(summary.independent_accuracy_verified,false);
  let sourceEvents=0,clips=0;
  for(const game of config.games){
    const report=await json(new URL(`games/${game.game_id}/report.json`,run));
    assert.equal(report.status,'complete');assert.equal(report.source_hash_verified_after,true);
    assert.equal(report.source_events,report.converted_events+report.rejected_events.length);
    assert.equal(report.converted_clips,report.clips.length);assert.equal(report.api_called,false);
    for(const [pattern,count] of Object.entries(report.candidates_by_pattern))assert.equal(report.clips.flatMap(c=>c.patterns).filter(p=>p===pattern).length,count);
    sourceEvents+=report.source_events;clips+=report.converted_clips;
  }
  assert.equal(sourceEvents,manifest.multi_game_scan_summary.new_source_events);
  assert.equal(clips,manifest.multi_game_scan_summary.new_converted_clips);
});

test('batch publication preserves every existing S1/S2/report and previous named result byte',{skip:!summary},async()=>{
  const original=await json(new URL('manifest.json',base));
  const fields=['path','analysis_path','review_path','tactics_path','tactical_packet_path','tactical_review_path','named_play_path'];
  let checked=0;
  for(const entry of original.clips){
    assert.ok(manifest.clips.some(e=>e.clip_id===entry.clip_id));
    for(const field of fields)if(entry[field]){
      const before=await readFile(new URL(entry[field],base)),after=await readFile(new URL(entry[field],root));
      assert.equal(sha(before),sha(after));checked++;
    }
  }
  assert.equal(checked,summary.original_resources_preserved);
});
