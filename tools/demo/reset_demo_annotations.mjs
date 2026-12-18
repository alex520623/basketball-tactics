// Reset the demo annotations file before a demo or rehearsal.
//
// Copies outputs/annotations/demo-seed.json to outputs/annotations/demo.json, so every run
// starts from the same state: Chicago event 89 unconfirmed (confirmed live in step 5) and
// two candidates already confirmed, so prediction mode has questions on other clips. Seed
// records carry demo_seed: true, which keeps them out of the annotation stats.
// The real annotations file (annotations-v1.json) is never read or written.
//
// The seed is built from the candidates' own system predictions. It is rebuilt when missing,
// or on request:
//   node tools/demo/reset_demo_annotations.mjs [--rebuild-seed]
import {copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {dirname, join, resolve} from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {systemPrediction} from "../../frontend/annotations.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
export const DATA_DIR = join(ROOT, "outputs/named-llm-reviews-20261130");
export const SEED_PATH = join(ROOT, "outputs/annotations/demo-seed.json");
export const DEMO_PATH = join(ROOT, "outputs/annotations/demo.json");
export const SCHEMA_VERSION = "1.0.0";   // must match basketball_tactics.annotations.SCHEMA_VERSION
export const UNCONFIRMED_CANDIDATE = "0021500035-e89-s001-play-001";   // Chicago, GSW @ NOP event 89
export const CONFIRMED_CANDIDATES = [
  "0021500475-e289-s001-play-001",   // Triangle, demo step 8; its shortcut answers were read sentence by sentence
  "0021500035-e200-s001-play-001",   // Horns, same game as Chicago; not on the avoid list
];
const SEED_NOTE = "展示用預設資料：只為讓預測模式有題目，不是人工判斷。";
const SEED_TIME = "2026-12-12T00:00:00+00:00";

function readJson(path) { return JSON.parse(readFileSync(path, "utf-8")); }

// Build the seed records from the data folder's manifest and candidates.
export function buildDemoSeed(dataDir = DATA_DIR) {
  const manifest = readJson(join(dataDir, "manifest.json"));
  const annotations = CONFIRMED_CANDIDATES.map(candidateId => {
    const entry = manifest.clips.find(e => e.named_play_path && candidateId.startsWith(e.clip_id));
    if (!entry) throw new Error(`找不到候選所屬片段：${candidateId}`);
    const clip = readJson(join(dataDir, entry.path));
    const c = readJson(join(dataDir, entry.named_play_path)).candidates.find(v => v.candidate_id === candidateId);
    if (!c) throw new Error(`找不到候選：${candidateId}`);
    return {clip_id: entry.clip_id, candidate_id: candidateId, system: systemPrediction(clip, c), answer: "yes",
      corrected_pattern: null, note: SEED_NOTE, step_starts: null, roles: null, created_at: SEED_TIME, demo_seed: true};
  });
  return {schema_version: SCHEMA_VERSION, annotations, predictions: []};
}

export function writeDemoSeed(seedPath = SEED_PATH, dataDir = DATA_DIR) {
  mkdirSync(dirname(seedPath), {recursive: true});
  writeFileSync(seedPath, JSON.stringify(buildDemoSeed(dataDir), null, 1), "utf-8");
}

// Replace the demo file with the seed. Returns the path written.
export function resetDemoAnnotations({seedPath = SEED_PATH, demoPath = DEMO_PATH, dataDir = DATA_DIR, rebuildSeed = false} = {}) {
  if (rebuildSeed || !existsSync(seedPath)) writeDemoSeed(seedPath, dataDir);
  const seed = readJson(seedPath);
  if (seed.schema_version !== SCHEMA_VERSION || !Array.isArray(seed.annotations) || !Array.isArray(seed.predictions)) {
    throw new Error(`種子檔格式不符：${seedPath}`);
  }
  mkdirSync(dirname(demoPath), {recursive: true});
  copyFileSync(seedPath, demoPath);
  return demoPath;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const path = resetDemoAnnotations({rebuildSeed: process.argv.includes("--rebuild-seed")});
  console.log(`已重設展示標註檔：${path}（Chicago event 89 待確認；Triangle event 289、Horns event 200 已確認）`);
}
