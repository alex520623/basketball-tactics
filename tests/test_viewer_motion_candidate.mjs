import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime} from '../frontend/model.mjs';

test('I4B3 either creates a quarantined sparse replay or withholds it',
  {skip:!process.env.VIDEO_I4B3_RUN},()=>{
    const root=resolve(process.env.VIDEO_I4B3_RUN);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const rec=read('run_manifest.json');
    if(rec.status==='completed_no_eligible_observations'){
      assert.equal(rec.clip_path,null);
      assert.equal(existsSync(resolve(root,'export')),false);
      return;
    }
    const manifest=validateManifest(read('export/manifest.json'));
    const entry=manifest.clips[0];
    const clip=validateClip(read(rec.clip_path),entry);
    assert.equal(clip.frames.length,384);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),383);
    assert.equal(clip.quality.motion_experiment.production_adopted,false);
    const allowed=new Set(rec.eligible_frames);
    assert.ok(clip.frames.every((f,i)=>f.ball===null&&(allowed.has(i)||f.players.length===0)));
    assert.equal(clip.quality.summary.player_observations,rec.summary.player_observations);
});
