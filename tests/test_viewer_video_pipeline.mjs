import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime,trailSegments} from '../frontend/model.mjs';

test('actual I2 MP4 output loads through the existing viewer model',
  {skip:!process.env.VIDEO_I2_RUN},()=>{
    const root=resolve(process.env.VIDEO_I2_RUN);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const receipt=read('run_manifest.json');
    assert.equal(receipt.status,'passed');
    const manifest=validateManifest(read('export/manifest.json'));
    const entry=manifest.clips[0];
    const clip=validateClip(read('export/'+entry.path),entry);
    assert.equal(clip.provenance.video_sha256,receipt.video_sha256);
    assert.equal(clip.provenance.source_file_sha256,receipt.tracking_sha256);
    assert.equal(clip.frames.length,receipt.timing.decoded_frames);
    assert.equal(frameAtTime(clip.frames,0),0);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),clip.frames.length-1);
    assert.ok(clip.frames.every(f=>f.ball===null && f.period===null));
    for (const track of clip.trajectories){
      for (const path of trailSegments(clip,track,clip.frames.length-1,Infinity)){
        assert.ok(path.length>0);
        for(let j=1;j<path.length;j++)assert.equal(path[j].frame_index,path[j-1].frame_index+1);
      }
    }
  });
