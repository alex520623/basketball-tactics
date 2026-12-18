import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {stepScene, playVariant, pendingNote, courtAriaLabel} from '../frontend/workstation.mjs';
import {analysisIntervals, stepPlainText} from '../frontend/workbench.mjs';
import {bindLocalQuestionControls, pickHighlights, statedValues, verdictPresentation} from '../frontend/named-llm.mjs';

const base = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
const load = id => [JSON.parse(readFileSync(new URL('clips/' + id + '.json', base))),
  JSON.parse(readFileSync(new URL('named-plays/' + id + '.json', base))).candidates];
const [clip, [chicago]] = load('0021500035-e89-s001');
const at = (frame, id) => { const p = clip.frames[frame].players.find(v => v.player_id === id); return {x: p.x, y: p.y}; };

test('each Chicago step shows only its own source-bound annotations', () => {
  const [setup, screen, handoff] = analysisIntervals(clip, 'named', chicago);
  const {receiver, screener, initiator} = chicago.roles;
  const before = JSON.stringify(clip);

  const one = stepScene(clip, chicago, setup.start);
  assert.deepEqual(one.actors, [receiver.player_id, screener.player_id]);
  assert.deepEqual(one.trails, []);
  assert.deepEqual(one.marks.map(m => [m.kind, m.tone ?? '']), [['route', 'accent'], ['route', 'light'], ['spot', '']]);
  assert.deepEqual(one.marks[0].to, at(screen.start, receiver.player_id));
  assert.deepEqual(one.marks[1].to, at(screen.start, screener.player_id));
  assert.deepEqual(one.marks[2].at, at(screen.start, screener.player_id));

  const two = stepScene(clip, chicago, screen.start);
  assert.deepEqual(two.actors, [receiver.player_id, screener.player_id]);
  assert.deepEqual(two.trails, [receiver.player_id]);
  assert.deepEqual(two.marks.map(m => m.kind), ['screen', 'link', 'route']);
  const meet = two.marks[2].to, a = at(handoff.start, initiator.player_id), b = at(handoff.start, receiver.player_id);
  assert.deepEqual(meet, {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2});
  assert.equal(two.marks[2].end, 'diamond');

  const three = stepScene(clip, chicago, handoff.start);
  assert.deepEqual(new Set(three.actors), new Set([initiator.player_id, receiver.player_id]));
  assert.deepEqual(new Set(three.trails), new Set(three.actors));
  assert.deepEqual(three.marks.map(m => m.kind), ['link', 'handoff']);
  assert.deepEqual(stepScene(clip, chicago, handoff.end + 1).marks, []);
  assert.equal(JSON.stringify(clip), before);
});

test('step cards use one key-frame time and plain surname sentences without repeated values', () => {
  const spans = analysisIntervals(clip, 'named', chicago);
  assert.deepEqual(spans.map(s => (s.startMs / 1000).toFixed(2)), ['13.32', '16.80', '19.60']);
  assert.deepEqual(spans.map(s => stepPlainText(clip, chicago, s)), ['Douglas 在低位站位', 'Douglas 從 Asik 身旁繞出', 'Cunningham 與 Douglas 靠近']);
  assert.equal(playVariant(chicago), '下掩護 → 手遞手');
  assert.match(pendingNote(chicago), /掩護接觸仍需人工核對/);
  assert.equal(courtAriaLabel(clip, chicago, spans[2].start), 'Chicago，步驟 3／3 手遞手：Cunningham 與 Douglas 靠近');
  const manifest = JSON.parse(readFileSync(new URL('manifest.json', base)));
  for (const entry of manifest.clips.filter(row => row.named_play_names?.length)) {
    const [source, candidates] = load(entry.clip_id);
    for (const candidate of candidates) for (const span of analysisIntervals(source, 'named', candidate)) {
      const text = stepPlainText(source, candidate, span);
      assert.doesNotMatch(text, /\d/, `${candidate.pattern} ${span.label}`);
      const scene = stepScene(source, candidate, span.start);
      assert.ok(scene.actors.length <= 2);
      assert.ok(scene.marks.every(m => ['route', 'spot', 'screen', 'link', 'handoff'].includes(m.kind)));
    }
  }
});

test('highlights keep two to four rows and never repeat a measured value', () => {
  const ref = frame => ({frame});
  const model = [
    {prose: 'Douglas 從 Asik 身旁繞出，相距 3.03 ft。', ref: ref(420)},
    {prose: '兩人間距 3.03 英尺，接近掩護。', ref: ref(421)},
    {prose: '接著靠近交接。', ref: ref(490)},
  ];
  const fallback = [
    {prose: 'Douglas 與 Asik 相距 3.03 ft。', ref: ref(420)},
    {prose: 'Cunningham 與 Douglas 相距 2.43 ft。', ref: ref(491)},
    {prose: '持球：Cunningham', ref: ref(333)},
  ];
  assert.deepEqual(statedValues('相距 3.03 ft，另 2.4英尺'), ['3.03 ft', '2.40 ft']);
  const rows = pickHighlights(model, fallback, {min: 3});
  assert.deepEqual(rows.map(r => r.prose), [model[0].prose, model[2].prose, fallback[1].prose]);
  const seen = pickHighlights([], fallback, {seen: statedValues('結論提到 2.43 ft')});
  assert.deepEqual(seen.map(r => r.prose), [fallback[0].prose, fallback[2].prose]);
  const many = pickHighlights(Array.from({length: 6}, (_, i) => ({prose: '句子 ' + i, ref: ref(i)})), fallback);
  assert.equal(many.length, 4);
});

test('defence answers are labelled as suggestions; explanations keep the model verdict', () => {
  assert.deepEqual(verdictPresentation('防守可以怎麼應對', 'supports'), {text: '建議 · 推測', kind: 'suggestion'});
  assert.deepEqual(verdictPresentation('解釋這段戰術', 'partially_supports'), {text: '部分支持', kind: 'partially_supports'});
  assert.deepEqual(verdictPresentation('自訂問題', 'does_not_support'), {text: '不支持', kind: 'does_not_support'});
});

test('the icon-only send button keeps its icon while busy', async () => {
  class Button extends EventTarget {
    constructor(label, data = {}) { super(); this.textContent = label; this.dataset = data; this.attributes = new Map(); }
    setAttribute(k, v) { this.attributes.set(k, v); } removeAttribute(k) { this.attributes.delete(k); }
  }
  const input = new EventTarget(); input.value = '弱側提早接應？';
  const send = new Button('', {iconOnly: 'true'}), shortcut = new Button('解釋這段戰術', {question: '解釋這段戰術'});
  let finish;
  bindLocalQuestionControls({input, shortcuts: [shortcut], send, ready: () => true, analyze: () => new Promise(r => { finish = r; })});
  send.dispatchEvent(new Event('click'));
  assert.equal(send.textContent, '');
  assert.equal(send.attributes.get('aria-busy'), 'true');
  assert.equal(shortcut.disabled, true);
  finish(); await Promise.resolve(); await Promise.resolve();
  assert.equal(send.attributes.has('aria-busy'), false);
});
