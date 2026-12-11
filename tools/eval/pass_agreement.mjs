// Compare pass-option ranks with the receiver players actually chose.
// Agreement only shows whether the geometry resembles real choices; it does not
// show that the top option was better.
//
// Usage: node tools/eval/pass_agreement.mjs CLIPS_DIR OUT_DIR
import {readdirSync, readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {ballHolder, passOptions} from '../../frontend/pass-options.mjs';

export const MIN_HOLD = 5;        // frames a holder must keep the ball before release and after the catch
export const MAX_FLIGHT = 50;     // frames (2 s at 25 Hz) the ball may be loose between holders

// Release frames where the ball goes from one stable holder to a different teammate.
export function passEvents(frames) {
  const holders = frames.map(f => ballHolder(f));
  const runs = [];
  for (let i = 0; i < holders.length; i++) {
    const h = holders[i];
    const last = runs.at(-1);
    if (h && last && last.id === h.player_id && last.end === i - 1) last.end = i;
    else if (h) runs.push({id: h.player_id, team: h.team_id, start: i, end: i});
  }
  const events = [];
  for (let k = 0; k + 1 < runs.length; k++) {
    const a = runs[k], b = runs[k + 1];
    const flight = b.start - a.end - 1;
    if (a.id === b.id || a.team !== b.team || flight < 1 || flight > MAX_FLIGHT) continue;
    if (a.end - a.start + 1 < MIN_HOLD || b.end - b.start + 1 < MIN_HOLD) continue;
    events.push({release: a.end, passer: a.id, receiver: b.id, flight});
  }
  return events;
}

const rankBy = (options, key, descending) => {
  const sorted = [...options].sort((x, y) => descending ? y[key] - x[key] : x[key] - y[key]);
  return id => sorted.findIndex(o => o.player_id === id) + 1;
};

export function evaluate(clips) {
  const rows = [];
  for (const clip of clips) {
    for (const event of passEvents(clip.frames)) {
      const {options} = passOptions(clip.frames[event.release]);
      if (options.length !== 4 || !options.some(o => o.player_id === event.receiver)) continue;
      const finite = options.map(o => ({...o, lane: Number.isFinite(o.lane_ft) ? o.lane_ft : 99, open: Number.isFinite(o.open_ft) ? o.open_ft : 99}));
      rows.push({
        clip_id: clip.clip_id, game_id: clip.game.game_id, ...event,
        score_rank: options.find(o => o.player_id === event.receiver).rank,
        nearest_rank: rankBy(finite, 'pass_ft', false)(event.receiver),
        open_rank: rankBy(finite, 'open', true)(event.receiver),
        lane_rank: rankBy(finite, 'lane', true)(event.receiver),
        basket_rank: rankBy(finite, 'basket_ft', false)(event.receiver),
        value_rank: rankBy(finite, 'value', true)(event.receiver),
      });
    }
  }
  const methods = ['score', 'value', 'lane', 'open', 'basket', 'nearest'];
  const summary = {events: rows.length, clips: new Set(rows.map(r => r.clip_id)).size, games: new Set(rows.map(r => r.game_id)).size,
    random: {top1: .25, top2: .5, mean_rank: 2.5}};
  for (const m of methods) {
    const ranks = rows.map(r => r[m + '_rank']);
    summary[m] = {top1: +(ranks.filter(r => r === 1).length / ranks.length).toFixed(3),
      top2: +(ranks.filter(r => r <= 2).length / ranks.length).toFixed(3),
      mean_rank: +(ranks.reduce((a, b) => a + b, 0) / ranks.length).toFixed(2)};
  }
  return {rows, summary};
}

if (process.argv[1]?.endsWith('pass_agreement.mjs')) {
  const [dir, out] = process.argv.slice(2);
  const clips = readdirSync(dir).filter(f => f.endsWith('.json')).map(f => JSON.parse(readFileSync(join(dir, f), 'utf8')));
  const {rows, summary} = evaluate(clips);
  mkdirSync(out, {recursive: true});
  const fields = Object.keys(rows[0] ?? {});
  writeFileSync(join(out, 'pass-events.csv'), [fields.join(','), ...rows.map(r => fields.map(f => r[f]).join(','))].join('\n'));
  writeFileSync(join(out, 'summary.json'), JSON.stringify(summary, null, 1));
  console.log(JSON.stringify(summary, null, 1));
}
