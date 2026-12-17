import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime,trailSegments,clockText} from '../frontend/model.mjs';
import {catalogEntries,gameKey} from '../frontend/workbench.mjs';

test('video entries are distinct from SportVU and cannot enter result-only filters',()=>{
  const video={clip_id:'video-fixture',source_kind:'video_tracking'};
  const sportvu={clip_id:'0021500476-e2-s001'};
  assert.equal(gameKey(video),'video');
  assert.equal(gameKey(sportvu),'0021500476');
  assert.deepEqual(catalogEntries([video,sportvu],'video'),[video]);
  for(const type of ['named','tactics','evidence','review'])
    assert.deepEqual(catalogEntries([video],'video',type),[]);
  assert.equal(clockText(null),'—');
});

test('actual video export passes the existing viewer validator and playback functions',
  {skip:!process.env.VIDEO_EXPORT},()=>{
    const root=resolve(process.env.VIDEO_EXPORT);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const manifest=validateManifest(read('manifest.json'));
    assert.equal(manifest.dataset.source_kind,'video_tracking');
    const entry=manifest.clips[0];
    const clip=validateClip(read(entry.path),entry);
    assert.equal(clip.provenance.source_kind,'video_tracking');
    assert.equal(clip.frames.length,199);
    assert.equal(clip.timeline.duration_ms,7920);
    assert.equal(frameAtTime(clip.frames,0),0);
    assert.equal(frameAtTime(clip.frames,7920),198);
    assert.equal(frameAtTime(clip.frames,40),1);
    assert.ok(clip.frames.every(f=>f.ball===null && f.period===null));
    assert.ok(clip.teams.every(t=>t.side===null));
    for(const track of clip.trajectories){
      for(const path of trailSegments(clip,track,198,Infinity)){
        assert.ok(path.length);
        for(let j=1;j<path.length;j++)assert.equal(path[j].frame_index,path[j-1].frame_index+1);
      }
    }
  });
