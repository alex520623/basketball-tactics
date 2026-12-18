// Rank the ball holder's passing options in one frame from source positions only.
// score = lane × (0.6·open + 0.4·threat). A lane with a defender in it gates the
// option; open space and basket distance rank the reachable ones. The score describes
// geometry only. It is not an expected-value model and does not know shooting ability,
// timing or defensive intent.

export const HOLDER_FT = 3;          // same rule as S3: nearest player within 3 ft of the ball
export const OPEN_CAP_FT = 12;       // openness saturates here
export const LANE_BLOCK_FT = 1;      // a defender this close to the lane blocks it (factor 0)
export const LANE_SAFE_FT = 5;       // lane factor reaches 1 here
export const LANE_SKIP_FT = 3;       // defenders within this distance along the lane from the passer are the passer's own marker
export const BASKET_NEAR_FT = 4;     // threat is full inside this distance
export const BASKET_FAR_FT = 30;     // threat is zero beyond this distance
export const WEIGHTS = {open: .6, threat: .4};
export const BASKETS = {left: {x: 5.25, y: 25}, right: {x: 88.75, y: 25}};

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const clamp01 = v => Math.max(0, Math.min(1, v));

export function ballHolder(frame) {
  const ball = frame?.ball;
  if (!ball || !frame.players?.length) return null;
  const ranked = frame.players.map(p => ({p, d: dist(p, ball)})).sort((a, b) => a.d - b.d);
  if (ranked[0].d >= HOLDER_FT) return null;
  if (ranked.length > 1 && Math.abs(ranked[0].d - ranked[1].d) < 1e-9) return null;
  return ranked[0].p;
}

// The basket the offence attacks: the candidate's hypothesis when given, else the side holding most players.
export function attackedBasket(frame, side) {
  if (side === "left" || side === "right") return {side, basket: BASKETS[side], inferred: true};
  const meanX = frame.players.reduce((sum, p) => sum + p.x, 0) / frame.players.length;
  const guess = meanX < 47 ? "left" : "right";
  return {side: guess, basket: BASKETS[guess], inferred: true};
}

// Smallest perpendicular distance from a defender to the pass segment, ignoring the passer's own marker.
export function laneClearance(from, to, defenders) {
  const length = dist(from, to);
  if (!length) return Infinity;
  const ux = (to.x - from.x) / length, uy = (to.y - from.y) / length;
  let best = Infinity;
  for (const d of defenders) {
    const along = (d.x - from.x) * ux + (d.y - from.y) * uy;
    if (along <= LANE_SKIP_FT || along > length) continue;
    best = Math.min(best, Math.abs((d.x - from.x) * uy - (d.y - from.y) * ux));
  }
  return best;
}

// side is the basket attacked by sideTeam (a candidate's offence). The other team attacks the opposite basket.
export function passOptions(frame, {side, sideTeam} = {}) {
  const holder = ballHolder(frame);
  if (!holder) return {holder: null, options: [], reason: "no_holder"};
  const flip = side && sideTeam && holder.team_id !== sideTeam;
  const {basket, side: basketSide} = attackedBasket(frame, flip ? (side === "left" ? "right" : "left") : side);
  const teammates = frame.players.filter(p => p.team_id === holder.team_id && p.player_id !== holder.player_id);
  const defenders = frame.players.filter(p => p.team_id !== holder.team_id);
  const options = teammates.map(p => {
    const open = defenders.length ? Math.min(...defenders.map(d => dist(p, d))) : Infinity;
    const lane = laneClearance(holder, p, defenders);
    const basketFt = dist(p, basket);
    const parts = {
      open: clamp01(open / OPEN_CAP_FT),
      lane: clamp01((lane - LANE_BLOCK_FT) / (LANE_SAFE_FT - LANE_BLOCK_FT)),
      threat: clamp01(1 - (basketFt - BASKET_NEAR_FT) / (BASKET_FAR_FT - BASKET_NEAR_FT)),
    };
    const value = WEIGHTS.open * parts.open + WEIGHTS.threat * parts.threat;
    return {player_id: p.player_id, x: p.x, y: p.y, open_ft: open, lane_ft: lane, pass_ft: dist(holder, p),
      basket_ft: basketFt, parts, value: Math.round(value * 100) / 100, score: Math.round(parts.lane * value * 100) / 100,
      blocked: parts.lane === 0};
  }).sort((a, b) => b.score - a.score || b.value - a.value || a.player_id.localeCompare(b.player_id));
  options.forEach((o, i) => { o.rank = i + 1; });
  return {holder, options, basket_side: basketSide, reason: options.length ? "" : "no_teammates"};
}

// Nearest frame (forward first, then backward) whose holder can be inferred.
export function nearestHolderFrame(frames, index, limit = 125) {
  for (let step = 1; step <= limit; step++) {
    for (const i of [index + step, index - step]) if (frames[i] && ballHolder(frames[i])) return i;
  }
  return null;
}

const feet = v => Number.isFinite(v) ? v.toFixed(1) + " ft" : "無人";

export function optionFacts(o) {
  return [`最近防守者 ${feet(o.open_ft)}`, `傳球線旁防守者 ${feet(o.lane_ft)}`, `離籃框 ${feet(o.basket_ft)}`];
}
