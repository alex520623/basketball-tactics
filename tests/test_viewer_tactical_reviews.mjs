import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { validateManifest, validateClip, validateTactics, validateTacticalPackets, validateTacticalReviews, filterClipEntries } from '../frontend/model.mjs';

const hash = raw => createHash('sha256').update(raw).digest('hex');
let cases = [], manifest;
try {
  const root = new URL('../outputs/tactical-reviews-20261129/', import.meta.url);
  manifest = validateManifest(JSON.parse(await readFile(new URL('manifest.json', root), 'utf8')));
  for (const entry of manifest.clips.filter(e => e.tactical_review_path)) {
    const clipRaw = await readFile(new URL(entry.path, root)), tacticsRaw = await readFile(new URL(entry.tactics_path, root));
    const clip = validateClip(JSON.parse(clipRaw), entry), tactics = validateTactics(JSON.parse(tacticsRaw), clip, hash(clipRaw));
    const packetRaw = await readFile(new URL(entry.tactical_packet_path, root));
    cases.push({ clip, tactics, clipHash: hash(clipRaw), tacticsHash: hash(tacticsRaw), packetHash: hash(packetRaw),
      packets: JSON.parse(packetRaw), reviews: JSON.parse(await readFile(new URL(entry.tactical_review_path, root), 'utf8')) });
  }
} catch (e) { if (e.code !== 'ENOENT') throw e; }
const real = (name, fn) => test(name, { skip: !cases.length && 'Real saved tactical collection missing' }, fn);
real('all nine conversation reviews have verified real coordinates, metrics, sources and citations', () => {
  assert.equal(cases.length, 6);
  let count = 0;
  for (const c of cases) {
    assert.equal(validateTacticalPackets(c.packets, c.clip, c.tactics, c.clipHash, c.tacticsHash), c.packets);
    assert.equal(validateTacticalReviews(c.reviews, c.packets, c.packetHash), c.reviews);
    count += c.reviews.reviews.length;
  }
  assert.equal(count, 9);
  assert.equal(filterClipEntries(manifest.clips, 'LLM').length, 6);
});
real('altered roles, all-player keyframes, trajectories and numerical evidence are rejected', () => {
  const c = cases[0];
  for (const mutate of [
    p => { p.source.input_tactics_sha256 = '0'.repeat(64); },
    p => { p.packets[0].roles.handler.player_id = 'invented'; },
    p => { p.packets[0].snapshots[0].players[0].x++; },
    p => { p.packets[0].four_role_trajectory[0].role_xy.handler[0]++; },
    p => { p.packets[0].measurements.handler_displacement_ft.value++; },
    p => { p.packets[0].measurements.other_201588_nearest_opponent_end_ft.value++; },
    p => { p.packets[0].other_players[0].end_xy[0]++; },
  ]) {
    const bad = structuredClone(c.packets); mutate(bad);
    assert.throws(() => validateTacticalPackets(bad, c.clip, c.tactics, c.clipHash, c.tacticsHash));
  }
});
real('stale sources, fabricated references, unbound numbers and missing conditions are rejected', () => {
  const c = cases[0];
  for (const mutate of [
    r => { r.source.input_packets_sha256 = '0'.repeat(64); },
    r => { r.reviews[0].packet_fingerprint = '0'.repeat(64); },
    r => { r.provenance.semantic_accuracy_verified = true; },
    r => { r.reviews[0].review.observations[0].evidence_ids = ['invented']; },
    r => { r.reviews[0].review.observations[0].measurement_keys = ['invented']; },
    r => { r.reviews[0].review.summary = 'Accuracy 99%'; },
    r => { delete r.reviews[0].review.conditional_suggestions[0].condition; },
    r => { r.reviews[0].review.defensive_response = []; },
  ]) {
    const bad = structuredClone(c.reviews); mutate(bad);
    assert.throws(() => validateTacticalReviews(bad, c.packets, c.packetHash));
  }
});
test('saved tactical review paths require exact IDs and their prerequisites', () => {
  for (const extra of [
    { tactical_packet_path: 'tactical-packets/clip.json' },
    { tactics_path: 'tactics/clip.json', tactical_packet_path: '../secret.json' },
    { tactical_review_path: 'tactical-reviews/clip.json' },
    { tactics_path: 'tactics/clip.json', tactical_packet_path: 'tactical-packets/clip.json', tactical_review_path: 'tactical-reviews/other.json' },
  ]) assert.throws(() => validateManifest({ schema_version: '0.2.0', clips: [{ clip_id: 'clip', path: 'clips/clip.json', ...extra }] }));
});
