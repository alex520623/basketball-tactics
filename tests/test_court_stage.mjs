import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {courtStep, playRoles} from '../frontend/workbench.mjs';

const exported = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
const event = type => JSON.parse(readFileSync(new URL(type+'/0021500035-e89-s001.json',exported)));
const clip = event('clips'), [candidate] = event('named-plays').candidates;
test('Chicago overlays follow the same inclusive spans as the timeline and retain the source measurement', () => {
  const at = index => courtStep(clip,candidate,index);
  assert.equal(at(332),null);
  assert.equal(at(419).metrics.length,0);
  for(const i of [420,489]){
    const [entry] = at(i).metrics;
    assert.equal(entry.action,'screen');
    assert.equal(entry.metric,candidate.measurements[0]);
    assert.equal(entry.screener,candidate.roles.screener.player_id);
    assert.equal(entry.runner,candidate.roles.receiver.player_id);
  }
  const [handoff] = at(490).metrics;
  assert.equal(handoff.action,'handoff');
  assert.equal(handoff.metric,candidate.measurements[1]);
  assert.equal(handoff.metric.end_frame_index,490);
  assert.equal(at(490).startMs,clip.frames[490].t_ms);
  assert.equal(at(494).metrics[0].action,'handoff');
  assert.equal(at(495),null);
});

test('role palette for rows, markers and trails stays keyed to the five source player IDs', () => {
  const roles = playRoles(candidate), colors = new Set();
  Object.values(candidate.roles).forEach((r,i) => {
    const player = roles.get(r.player_id);
    assert.equal(player.tag,'P'+(i+1));
    assert.match(player.color,/^#[0-9a-f]{6}$/);
    colors.add(player.color);
    assert.equal(playRoles(candidate).get(r.player_id).color,player.color);
  });
  assert.equal(colors.size,5);
  assert.equal(playRoles(null).size,0);
});
