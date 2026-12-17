import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validateManifest,validateClip} from '../frontend/model.mjs';
import {importStageRows,importSummary} from '../frontend/video-import.mjs';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';

test('empty catalog permitted only in enabled import mode',()=>{
  assert.throws(()=>validateManifest({schema_version:'0.2.0',clips:[]}));
  assert.equal(validateManifest({schema_version:'0.2.0',web_import_enabled:true,clips:[]}).clips.length,0);
});
test('progress reports actual stages, not inferred accuracy',()=>{
  assert.deepEqual(importStageRows({stages:{i3:'passed',scene_scan:'running'}}).map(r=>r.status),
    ['passed','running','pending','pending']);
  assert.match(importSummary({summary:{frames:724,frames_with_players:440,retained_observation_fraction:.772436,court_ball_observed_frames:0}}),/77\.2%/);
});
test('two real I5B exports combine without altering viewer clips',
 {skip:!process.env.VIDEO_I5C_SEED_1||!process.env.VIDEO_I5C_SEED_2},()=>{
  const roots=[process.env.VIDEO_I5C_SEED_1,process.env.VIDEO_I5C_SEED_2];
  const read=(root,path)=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
  const manifests=roots.map(root=>read(root,'screened/export/manifest.json'));
  const collection=validateManifest({...manifests[0],web_import_enabled:true,clips:manifests.flatMap(m=>m.clips)});
  assert.equal(collection.clips.length,2);
  for(let i=0;i<2;i++){
    const entry=collection.clips[i], clip=validateClip(read(roots[i],'screened/export/'+entry.path),entry);
    assert.ok(clip.frames.every(f=>f.ball===null));
  }
});

import {parseMediaTime,formatMediaTime} from '../frontend/video-import.mjs';
test('time selections parse MM:SS and HH:MM:SS with optional milliseconds',()=>{
  assert.equal(parseMediaTime('00:08'),8000);
  assert.equal(parseMediaTime('00:18'),18000);
  assert.equal(parseMediaTime('00:01:02.125'),62125);
  assert.equal(formatMediaTime(62125),'01:02.125');
  for(const x of ['8','00:60','-1:00','00:01:60','3:4','a:b','00:01.1234'])assert.throws(()=>parseMediaTime(x));
});
