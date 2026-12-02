import test from 'node:test';
import assert from 'node:assert/strict';
import {panelBounds} from '../frontend/workstation.mjs';
import {catalogEntries} from '../frontend/workbench.mjs';
import {courtTransform} from '../frontend/model.mjs';

test('desktop panel resizing leaves usable court space with library open and closed',()=>{
  for(const width of [1280,1440,1920])for(const open of [false,true]){
    const bounds=panelBounds(width,open);
    assert.ok(bounds.min>=320,'reading panel retains its minimum width');
    assert.ok(bounds.max<=620,'a wide panel does not dominate the workstation');
    assert.ok(bounds.max>=bounds.min);
    assert.ok(width-(open?264:0)-6-bounds.max>=520,'court workspace keeps usable width');
  }
});

test('saved-review filtering includes genuine named reviews and does not invent unsaved ones',()=>{
  const named={clip_id:'real-named',named_review_path:'named-reviews/real-named.json'},
    screen={clip_id:'real-screen',tactical_review_path:'tactical-reviews/real-screen.json'},
    pending={clip_id:'real-pending',named_packet_path:'named-packets/real-pending.json'};
  assert.deepEqual(catalogEntries([named,screen,pending],'all','review'),[named,screen]);
});

test('compact court framing preserves source coordinates and exact hit-test mapping at all desktop sizes',()=>{
  const court={court_length:94,court_width:50};
  for(const [width,height] of [[854,351],[1014,531],[1234,689]]){
    const t=courtTransform(width,height,court,false,3),flipped=courtTransform(width,height,court,true,3);
    const a=t.map(0,0),b=t.map(94,50);
    assert.ok(a.x>=0&&a.y>=0&&b.x<=width&&b.y<=height);
    assert.ok(Math.abs((b.x-a.x)/(b.y-a.y)-94/50)<1e-10);
    assert.ok(t.map(-2,25).x>=0,'retain the local source sample outside the sideline');
    assert.equal(t.map(23.4,17.8).x,flipped.map(23.4,17.8).x);
    assert.ok(Math.abs(t.map(23.4,17.8).y+flipped.map(23.4,17.8).y-height)<1e-9);
  }
});
