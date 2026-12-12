import test from 'node:test';
import assert from 'node:assert/strict';
import {ballHolder, attackedBasket, laneClearance, passOptions, nearestHolderFrame, optionFacts, WEIGHTS} from '../frontend/pass-options.mjs';

const player = (player_id, team_id, x, y) => ({player_id, team_id, x, y});
// Offence O attacks the left basket. O1 holds the ball at the top.
const frame = (extra = {}) => ({
  ball: {x: 30, y: 25, z: 4},
  players: [
    player('O1', 'O', 30, 25), player('O2', 'O', 10, 5), player('O3', 'O', 10, 45), player('O4', 'O', 8, 25),
    player('D1', 'D', 27, 25), player('D2', 'D', 11, 6), player('D3', 'D', 14, 38), player('D4', 'D', 20, 25),
  ],
  ...extra,
});

test('holder is the unique nearest player within 3 ft of the ball', () => {
  assert.equal(ballHolder(frame()).player_id, 'O1');
  assert.equal(ballHolder(frame({ball: {x: 40, y: 25, z: 4}})), null);
  assert.equal(ballHolder(frame({ball: null})), null);
});

test('attacked basket follows the given hypothesis, else the side holding the players', () => {
  assert.equal(attackedBasket(frame(), 'right').side, 'right');
  assert.equal(attackedBasket(frame()).side, 'left');
});

test('lane clearance ignores the passer\'s own marker and defenders beyond the receiver', () => {
  const from = {x: 30, y: 25}, to = {x: 8, y: 25};
  assert.equal(laneClearance(from, to, [{x: 28, y: 25}]), Infinity);
  assert.equal(laneClearance(from, to, [{x: 20, y: 27}]), 2);
  assert.equal(laneClearance(from, to, [{x: 2, y: 25}]), Infinity);
});

test('a reachable teammate ranks above open but blocked ones, and the score is lane × value', () => {
  const result = passOptions(frame());
  assert.equal(result.holder.player_id, 'O1');
  assert.deepEqual(result.options.map(o => o.player_id), ['O3', 'O4', 'O2']);
  const top = result.options[0];
  assert.equal(top.rank, 1);
  const value = WEIGHTS.open * top.parts.open + WEIGHTS.threat * top.parts.threat;
  assert.equal(top.score, Math.round(top.parts.lane * value * 100) / 100);
  assert.ok(top.parts.lane > 0 && top.parts.lane < 1);
  assert.deepEqual(optionFacts({open_ft: 8.06, lane_ft: Infinity, basket_ft: 20.3}), ['空檔 8.1 ft', '路線 無人', '離籃 20.3 ft']);
});

test('a defender in the lane gates the option to zero but keeps its value for ordering', () => {
  const o4 = passOptions(frame()).options.find(o => o.player_id === 'O4');
  assert.equal(o4.lane_ft, 0);
  assert.equal(o4.score, 0);
  assert.equal(o4.blocked, true);
  assert.equal(o4.value, 1);
});

test('no holder returns no options and the nearest holder frame is found', () => {
  const loose = frame({ball: {x: 40, y: 10, z: 12}});
  assert.deepEqual(passOptions(loose), {holder: null, options: [], reason: 'no_holder'});
  assert.equal(nearestHolderFrame([loose, loose, frame()], 0), 2);
  assert.equal(nearestHolderFrame([loose, loose], 0), null);
});

test('the candidate side applies to its offence; the other team attacks the opposite basket', () => {
  assert.equal(passOptions(frame(), {side: 'left', sideTeam: 'O'}).basket_side, 'left');
  assert.equal(passOptions(frame(), {side: 'left', sideTeam: 'D'}).basket_side, 'right');
});

test('board model on the real Chicago clip: Cunningham holds at 16.80 s and the opposite team uses the other basket', async () => {
  const {readFileSync} = await import('node:fs');
  const {passBoardModel} = await import('../frontend/workstation.mjs');
  const base = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
  const clip = JSON.parse(readFileSync(new URL('clips/0021500035-e89-s001.json', base)));
  const [c] = JSON.parse(readFileSync(new URL('named-plays/0021500035-e89-s001.json', base))).candidates;
  const model = passBoardModel(clip, clip.frames[420], 420, c.direction.basket_side, c.offense_team_id);
  assert.equal(model.holder.name, 'Cunningham');
  assert.equal(model.options[0].name, 'Douglas');
  assert.equal(model.options.length, 4);
  const early = passBoardModel(clip, clip.frames[50], 50, c.direction.basket_side, c.offense_team_id);
  assert.equal(early.holder.name, 'Green');
  assert.ok(early.options.every(o => o.basket_ft < 60));
});

test('pass events need stable holders on the same team and a short loose-ball gap', async () => {
  const {passEvents} = await import('../tools/eval/pass_agreement.mjs');
  const held = (x, y) => frame({ball: {x, y, z: 4}});
  const loose = frame({ball: {x: 20, y: 15, z: 9}});
  const seq = [...Array(6).fill(held(30, 25)), loose, loose, loose, ...Array(6).fill(held(10, 45))];
  assert.deepEqual(passEvents(seq), [{release: 5, passer: 'O1', receiver: 'O3', flight: 3}]);
  const flicker = [...Array(2).fill(held(30, 25)), loose, ...Array(6).fill(held(10, 45))];
  assert.deepEqual(passEvents(flicker), []);
  const turnover = [...Array(6).fill(held(30, 25)), loose, ...Array(6).fill(held(27, 25.5))];
  assert.deepEqual(passEvents(turnover), []);
});
