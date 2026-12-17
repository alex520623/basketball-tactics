import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
test('Q&A controls are in the tactical panel and use text rendering',()=>{
 const html=fs.readFileSync('frontend/index.html','utf8');
 const panel=html.slice(html.indexOf('id="video-qa"'));
 for(const id of ['video-qa-question','video-qa-send','video-qa-history','video-qa-clear'])assert.ok(panel.includes('id="'+id+'"'));
 assert.ok(html.includes('id="open-video-qa"'));
 const js=fs.readFileSync('frontend/video-analysis.mjs','utf8');
 assert.ok(js.includes("fetch('/api/video-analysis/ask'"));assert.ok(js.includes('turns.slice(-5)'));assert.ok(js.includes("text('p',turn.answer)"));
});
