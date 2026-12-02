import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {validateManifest,validateClip,validateNamedPlays} from '../frontend/model.mjs';
import {catalogEntries,analysisIntervals} from '../frontend/workbench.mjs';

const root=new URL('../outputs/named-plays-expanded-20261129-v2/',import.meta.url);
let manifest, cases=[];
try {
  manifest=validateManifest(JSON.parse(await readFile(new URL('manifest.json',root),'utf8')));
  for(const entry of manifest.clips){
    const bytes=await readFile(new URL(entry.path,root));
    cases.push({entry,clip:validateClip(JSON.parse(bytes),entry),digest:createHash('sha256').update(bytes).digest('hex'),data:JSON.parse(await readFile(new URL(entry.named_play_path,root),'utf8'))});
  }
}catch(e){if(e.code!=='ENOENT')throw e;}

test('v2 real candidates retain verified S1 roles, coordinates, measurements and exact stage navigation',{skip:!cases.length},()=>{
  const counts={};
  for(const c of cases){
    assert.equal(validateNamedPlays(c.data,c.clip,c.digest,c.entry),c.data);
    assert.equal(c.data.schema_version,'2.0.0');assert.equal(c.data.definitions.elevator,undefined);
    for(const candidate of c.data.candidates){
      counts[candidate.pattern]=(counts[candidate.pattern]??0)+1;
      assert.equal(analysisIntervals(c.clip,'named',candidate).length,candidate.stages.length);
      assert.notEqual(candidate.pattern,'elevator');
    }
  }
  assert.ok(counts.chicago>0);assert.ok(counts.horns>0);
  const chicago=catalogEntries(manifest.clips,'all','named','Chicago');
  assert.ok(chicago.length>0);assert.ok(chicago.every(e=>e.named_play_names.includes('Chicago')));
  assert.equal(catalogEntries(manifest.clips,'all','named','Elevator').length,0);
});

test('v2 rejects disabled classes, mismatched versions, invented roles and source alterations',{skip:!cases.length},()=>{
  const c=cases.find(c=>c.data.candidates.some(r=>r.pattern==='chicago'));
  for(const mutate of [
    d=>d.method.config.enabled_patterns.push('elevator'),
    d=>d.definitions.elevator={definition:'invented'},
    d=>d.method.version='1.0.1',
    d=>d.candidates[0].roles.invented={...Object.values(d.candidates[0].roles)[0]},
    d=>d.candidates[0].stages.reverse(),
    d=>d.candidates[0].evidence_frames[0].ball.x++,
    d=>d.candidates[0].measurements[0].value++,
    d=>d.validation.independent_accuracy_verified=true,
  ]){
    const data=structuredClone(c.data);mutate(data);
    assert.throws(()=>validateNamedPlays(data,c.clip,c.digest,c.entry));
  }
});
