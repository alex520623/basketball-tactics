import test from 'node:test';
import assert from 'node:assert/strict';
import {coverageText, crowdedFrames} from '../frontend/video.mjs';

const players = (team, count) => Array.from({length: count}, (_, i) => ({player_id: `${team}0${i + 1}`, team_id: team}));
const clip = {frames: [
  {players: [...players('A', 5), ...players('B', 5)]},
  {players: [...players('A', 6), ...players('B', 5)]},
  {players: [...players('A', 6), ...players('B', 6)]},
  {players: []},
]};

test('frames where one cluster has more than five tracks are counted from the replay', () => {
  assert.equal(crowdedFrames(clip), 2);
  assert.equal(crowdedFrames({frames: clip.frames.slice(0, 1)}), 0);
});

test('the video summary names crowded frames and restored positions only when present', () => {
  const job = {entry: {frame_count: 4}, positions: 33, recovered_positions: 2};
  assert.equal(coverageText(clip, job),
    '4 幀 · 33 筆球員定位。 其中 2 筆由原始偵測補回。 2 幀同一分群超過五人，可能混入裁判或分群錯誤，請對照原片。 沒有可靠觀測的影格保留缺值。');
  assert.equal(coverageText({frames: clip.frames.slice(0, 1)}, {entry: {frame_count: 1}, positions: 10}),
    '1 幀 · 10 筆球員定位。 沒有可靠觀測的影格保留缺值。');
});
