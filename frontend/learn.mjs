// Teaching content: what each named tactic is for and what basketball terms mean.
// General coaching knowledge, written for players and students. It describes how a
// tactic is usually run, not what happened in a clip; candidates stay "待確認".

import {analysisIntervals} from "./workbench.mjs";

export const GUIDE_SOURCES = {
  coachesClipboard: {title: "Coach's Clipboard — Horns 戰術", url: "https://www.coachesclipboard.net/BasketballHornsPlays.html"},
  fibaTerms: {title: "FIBA Europe 籃球術語（Floppy、Elevator、Spain）", url: "https://assets.fiba.basketball/image/upload/v1727441380/documents-corporate-regional-offices-europe-programs-fiba-europe-coaching-certificate-fiba-europe-basketball-terminology.pdf"},
  wabc3: {title: "FIBA WABC 教練手冊 Level 3（進攻戰術與移動）", url: "https://assets.fiba.basketball/image/upload/documents-corporate-wabc-coaching-manual-level-3-eng.pdf"},
  fibaFlex: {title: "FIBA 戰術板 — Flex 橫向掩護接續下掩護", url: "https://www.fiba.basketball/en/news/bcl-22-23-news-tactics-board-aek-s-royal-execution"},
  nuggets: {title: "Denver Nuggets — Chicago 下掩護接手遞手", url: "https://www.nba.com/nuggets/news/julian-strawther-is-a-name-to-watch-there-are-a-lot-more-layers-to-my-game-2"},
};

export const TACTIC_GUIDES = {
  horns: {
    name: "Horns",
    summary: "兩名長人站在罰球線兩端的肘區，兩名射手站兩個底角，控球後衛在弧頂發動。站位像一對牛角，因此得名。",
    goal: "把禁區和兩側底線都拉開。控球後衛可以往左或往右使用掩護，長人在高位接球也能傳、能投，防守很難預先封住一側。",
    steps: ["控球後衛在弧頂持球，兩名長人站兩側肘區，兩名射手站兩個底角。",
      "控球後衛把球傳給一側肘區的長人；另一種起手是直接使用長人的持球掩護。",
      "高位長人接球後可以投籃、找底角射手，或傳給切向籃下的隊友。"],
    watch: ["起手時是否同時佔住兩個肘區和兩個底角。", "球先往哪一側的肘區走，那一側通常就是攻擊點。", "球到高位後，弧頂和底角的球員怎麼移動。"],
    defense: ["持球掩護時用換防或擠過掩護應對，不讓控球後衛直接切入。", "阻絕高位長人接球，逼進攻改走外圍。", "底角的防守者盡量不離開射手去協防。"],
    variations: ["高位接球後接手遞手：長人把球交給繞過來的隊友。", "背切：外圍球員趁防守者阻絕時，從他身後切向籃下。"],
    sources: ["coachesClipboard", "wabc3"],
  },
  floppy: {
    name: "Floppy",
    summary: "射手從籃下出發，左右兩側各有掩護，通常一邊是單掩護、另一邊是雙掩護，射手看防守選一邊繞出接球。",
    goal: "射手可以臨場選邊，防守者無法事先搶好位置；繞出後通常就有外線接球投籃的空間。",
    steps: ["持球者在弧頂，射手站在籃下附近，兩側各安排掩護者。",
      "射手觀察防守者的位置，選一側繞過單掩護或雙掩護。",
      "射手到側翼或底角外側接球，投籃或接續下一個配合。"],
    watch: ["射手出發前，防守者站在哪一側。", "射手繞出時離掩護者多近，貼得越近越難追。", "持球者什麼時候傳球，太早或太晚都會讓防守追上。"],
    defense: ["防守射手的人緊跟在後，追著繞出，不讓他輕鬆接球。", "掩護者的防守者短暫站出來，擋住射手接球的路線。", "提前搶到射手要去的那一側，逼他改走另一邊。"],
    variations: ["射手接球後和掩護者再打一次持球掩護。", "射手假裝繞出，改切回籃下。"],
    sources: ["fibaTerms", "wabc3"],
  },
  elevator: {
    name: "Elevator",
    summary: "兩名隊友並排站成一道「電梯門」，接應者從籃下往外穿過兩人中間，穿過後兩人立刻靠攏關門，把追來的防守者擋在門外。",
    goal: "替射手在三分線外製造一次乾淨的接球投籃。",
    steps: ["兩名隊友在罰球線上方並排站開，中間留一個人寬的縫；接應者在門的籃框側。",
      "接應者從籃下往外跑，穿過兩人中間。",
      "接應者一通過，兩人立刻靠攏關門，把追來的防守者擋在門外。",
      "接應者在三分線外接球出手。"],
    watch: ["關門的時機：太早接應者過不去，太晚防守者會跟著穿過。", "接應者穿過後，球是否已經準備好傳出。"],
    defense: ["防守者不跟著穿門，改從門的外側繞過去。", "門邊的防守者換防，直接出來防接應者。", "接應者出發前就阻絕他往外跑的路線。"],
    variations: ["Horns 起手接 Elevator：兩名站在肘區的長人就是電梯門。"],
    sources: ["coachesClipboard", "fibaTerms"],
  },
  flex: {
    name: "Flex",
    summary: "底線球員先使用低位的橫向掩護切到另一側籃下，接著剛做完掩護的人，再使用高位隊友的下掩護往外接球。",
    goal: "用「掩護者接著被掩護」的連續動作，讓防守者一直要處理掩護，任何位置都可能出現切入或接球機會；整套可以重複循環。",
    steps: ["底角球員準備沿底線橫切，低位隊友準備替他掩護。",
      "低位隊友做橫向掩護，底角球員沿底線切到另一側籃下。",
      "剛做完橫向掩護的人，接著使用高位隊友的下掩護。",
      "他往外線繞出接球，全隊回到相似站位，可以再跑一輪。"],
    watch: ["橫向掩護後，掩護者是否立刻去接受下一個掩護。", "切到籃下的人有沒有在第一時間接到球。"],
    defense: ["所有掩護都換防，打斷連續性。", "橫向掩護時，防守者擠在切入者上方，逼他走底線外側。", "下掩護時，防守者搶先站到外側阻絕接球。"],
    variations: ["整套 Flex 連續進攻：五個人輪流擔任切入者和掩護者。"],
    sources: ["fibaFlex", "wabc3"],
  },
  chicago: {
    name: "Chicago",
    summary: "接應者先繞出隊友的下掩護，緊接著和持球者做手遞手，帶著速度拿球往中路攻擊。",
    goal: "接應者在移動中接球。他的防守者剛被下掩護拖慢，又要馬上處理手遞手，很容易落後一步。",
    steps: ["接應者在低位附近，隊友準備替他做下掩護。",
      "接應者繞過下掩護往外跑。",
      "持球者迎上去，用手遞手把球交給他並順勢擋住防守者，接應者持球攻擊。"],
    watch: ["下掩護和手遞手之間是否連續，中間一停頓就失去效果。", "手遞手之後，交球的人是順下還是外彈。"],
    defense: ["下掩護時緊跟接應者，或搶捷徑從掩護下方繞過去。", "手遞手時換防，或站到交球點上方，逼接球者往邊線走。"],
    variations: ["假手遞手：持球者假裝交球，自己轉身切入。", "接應者接球後，再接一次持球掩護。"],
    sources: ["nuggets", "wabc3"],
  },
  spain_pnr: {
    name: "Spain Pick-and-Roll",
    summary: "打持球掩護時，第三名進攻者站在後方，替順下的掩護者擋住他的防守者（背掩護），之後再往外線接球。",
    goal: "一般持球掩護只牽動兩名防守者。Spain 多加一道背掩護，讓協防的人同時要顧順下的長人和外彈的射手。",
    steps: ["持球者在弧頂，掩護者上前準備持球掩護，第三名隊友站在罰球線附近。",
      "掩護者替持球者擋住防守者，持球者運球繞過掩護。",
      "第三名隊友替順下的掩護者做背掩護，擋住他的防守者。",
      "掩護者往籃框順下接球，做完背掩護的人往三分線外彈。"],
    watch: ["背掩護的位置是否正好在順下的路線上。", "背掩護的人做完掩護後，有沒有立刻外彈。"],
    defense: ["背掩護時換防，兩名防守者交換對象。", "防守背掩護者的人協防完，立刻追出去防外線。"],
    variations: ["背掩護者假裝掩護，直接外彈接球。"],
    sources: ["fibaTerms"],
  },
  princeton: {
    name: "Princeton",
    summary: "長人在高位接球當策應，外圍球員趁防守者阻絕傳球路線時，從他身後背切籃下，策應者把球送給背切的人。",
    goal: "利用防守太積極的時候打他身後的空檔，靠傳切和閱讀防守得分，不靠個人單打。",
    steps: ["外圍球員持球，長人在罰球線附近；另一側的防守者站在傳球路線上阻絕。",
      "長人上到高位接球，當作策應。",
      "被阻絕的外圍球員從防守者身後背切籃下。",
      "高位長人把球送給背切的隊友上籃。"],
    watch: ["外圍防守者是否站在傳球路線上。", "背切的時機和高位傳球是否同步。"],
    defense: ["外圍不過度阻絕，退一步保護身後。", "弱側防守者提早站到籃下，協防背切。"],
    variations: ["高位手遞手：策應的長人把球交給繞過來的後衛。"],
    sources: ["wabc3"],
  },
  triangle: {
    name: "Triangle",
    summary: "強側由側翼、底角、低位三人站成三角形，另外兩人在弱側；球在三角內傳導，每次傳球後其他人依位置切入或補位。",
    goal: "固定的間距讓每一次傳球都有好幾個後續選擇，低位接球是主要攻擊點。",
    steps: ["側翼、底角、低位三人在同一側站成三角，另外兩人在弱側高位附近。",
      "球從側翼傳到底角。",
      "底角把球傳進低位，低位單打，或分球給切入的隊友。"],
    watch: ["三角的三個點之間距離是否拉開。", "球進低位後，傳球者和弱側球員怎麼切入。"],
    defense: ["阻絕低位接球，讓球進不了三角的核心。", "球進低位時包夾，逼他傳出來。", "用換防打亂固定的間距。"],
    variations: ["弱側背切：防守注意力集中在強側時，弱側球員從背後切入。"],
    sources: ["wabc3"],
  },
  motion: {
    name: "Motion",
    summary: "沒有固定跑法，靠傳球、切入、補位不斷循環：傳完球的人往籃下切，隊友補上他空出的位置接球，再傳、再切。",
    goal: "讓防守者必須一直轉頭看球和人，一旦有人看漏，就出現切入或外線空檔。",
    steps: ["外圍球員拉開站位，準備傳球。",
      "第一傳後，傳球者立刻往籃框切入。",
      "隊友補到他空出的位置，接第二傳。",
      "第二名傳球者再切入，循環繼續。"],
    watch: ["傳球後是否立刻移動，站著不動配合就斷了。", "有沒有人補位，讓場上保持拉開的間距。"],
    defense: ["傳球後，防守者往球的方向跳一步，擋住傳切路線。", "保持協防位置，不被切入的人帶走。"],
    variations: ["加入無球掩護：切入的人替隊友掩護後再補位。"],
    sources: ["wabc3"],
  },
};

// Diagram frames, aligned one-to-one with each guide's steps (and with the recognizer's
// stages). Feet on a half court: x 0–50 across, y = distance from the baseline; the basket
// is at (25, 5.25). Each frame lists who moves to where during that step, the ball holder,
// the players to highlight and the marks to draw. Defenders are placed between their
// player and the basket unless `def` pins them (for example, stuck on a screen).
const cut = (from, to, via) => ({t: "cut", from, to, via});
const pass = (from, to) => ({t: "pass", from, to});
const dribble = (from, to, via) => ({t: "dribble", from, to, via});
const screen = (at, toward) => ({t: "screen", at, toward});
const handoff = at => ({t: "handoff", at});

export const GUIDE_FRAMES = {
  horns: [
    {move: {1: [25, 30], 2: [3, 3], 3: [47, 3], 4: [17, 19], 5: [33, 19]}, ball: 1, key: [1, 4, 5]},
    {move: {5: [34, 21]}, ball: 5, key: [1, 5], marks: [pass([25, 30], [34, 21])]},
    {move: {1: [22, 8], 3: [45, 14]}, ball: 1, key: [5, 1], marks: [cut([25, 30], [22, 8], [20, 22]), cut([47, 3], [45, 14]), pass([34, 21], [22, 8])]},
  ],
  floppy: [
    {move: {1: [25, 30], 2: [25, 7], 3: [33, 9], 4: [17, 9], 5: [15, 12]}, ball: 1, key: [2, 3, 4, 5]},
    {move: {2: [42, 17]}, ball: 1, key: [2, 3], def: {2: [31, 7]}, marks: [cut([25, 7], [42, 17], [35, 5]), screen([33, 9], [29, 7])]},
    {move: {}, ball: 2, key: [1, 2], def: {2: [37, 13]}, marks: [pass([25, 30], [42, 17])]},
  ],
  elevator: [
    {move: {1: [8, 24], 2: [25, 12], 3: [47, 3], 4: [22, 22], 5: [28, 22]}, ball: 1, key: [2, 4, 5]},
    {move: {2: [25, 26]}, ball: 1, key: [2], def: {2: [25, 17]}, marks: [cut([25, 12], [25, 26])]},
    {move: {4: [23.5, 22], 5: [26.5, 22], 2: [25, 28]}, ball: 1, key: [4, 5], def: {2: [25, 17], 4: [21.5, 19.5], 5: [28.5, 19.5]}, marks: [screen([23.5, 22], [23.5, 18]), screen([26.5, 22], [26.5, 18])]},
    {move: {2: [25, 29]}, ball: 2, key: [2, 1], def: {2: [25, 17], 4: [21.5, 19.5], 5: [28.5, 19.5]}, marks: [pass([8, 24], [25, 29])]},
  ],
  flex: [
    {move: {1: [25, 30], 2: [44, 21], 3: [3, 4], 4: [18, 7], 5: [17, 19]}, ball: 2, key: [3, 4]},
    {move: {3: [31, 6]}, ball: 2, key: [3, 4], def: {3: [14, 5]}, marks: [cut([3, 4], [31, 6], [17, 2.5]), screen([18, 7], [13, 5])]},
    {move: {5: [17, 12], 4: [15, 9]}, ball: 1, key: [5, 4], marks: [pass([44, 21], [25, 30]), cut([17, 19], [17, 12]), screen([17, 12], [17, 9])]},
    {move: {4: [18, 26]}, ball: 4, key: [4], def: {4: [17, 13.5]}, marks: [cut([15, 9], [18, 26], [11, 17]), pass([25, 30], [18, 26])]},
  ],
  chicago: [
    {move: {1: [44, 21], 2: [18, 7], 3: [48, 3], 4: [13, 15], 5: [19, 27]}, ball: 5, key: [2, 4, 5]},
    {move: {4: [16, 11], 2: [10, 20]}, ball: 5, key: [2, 4], def: {2: [17.5, 8.5]}, marks: [cut([13, 15], [16, 11]), screen([16, 11], [17.5, 8.5]), cut([18, 7], [10, 20], [9.5, 8.5])]},
    {move: {2: [24, 19], 5: [21, 9]}, ball: 2, key: [2, 5], def: {2: [18, 25]}, marks: [cut([10, 20], [16, 25]), handoff([16, 25]), dribble([16, 25], [24, 19]), cut([19, 27], [21, 9], [15, 22])]},
  ],
  spain_pnr: [
    {move: {1: [25, 31], 2: [25, 16], 3: [2, 3], 4: [48, 3], 5: [30, 21]}, ball: 1, key: [1, 5, 2]},
    {move: {5: [27, 28], 1: [33, 26]}, ball: 1, key: [1, 5], def: {1: [26, 30]}, marks: [cut([30, 21], [27, 28]), screen([27, 28], [26, 30]), dribble([25, 31], [33, 26], [30, 32])]},
    {move: {5: [31, 19], 2: [26.5, 24]}, ball: 1, key: [2, 5], def: {5: [29.5, 24]}, marks: [cut([27, 28], [31, 19], [32, 25]), cut([25, 16], [26.5, 24]), screen([26.5, 24], [29.5, 24])]},
    {move: {5: [26, 8], 2: [19, 29]}, ball: 5, key: [5, 2], def: {5: [29.5, 23]}, marks: [cut([31, 19], [26, 8]), cut([26.5, 24], [19, 29]), pass([33, 26], [26, 8])]},
  ],
  princeton: [
    {move: {1: [19, 28], 2: [42, 21], 3: [6, 21], 4: [3, 3], 5: [30, 14]}, ball: 1, key: [1, 5], def: {2: [38, 23]}},
    {move: {5: [27, 21]}, ball: 5, key: [5], def: {2: [38, 23]}, marks: [cut([30, 14], [27, 21]), pass([19, 28], [27, 21])]},
    {move: {2: [30, 7]}, ball: 5, key: [2], def: {2: [38, 22]}, marks: [cut([42, 21], [30, 7], [40, 11])]},
    {move: {}, ball: 2, key: [2, 5], def: {2: [35, 16]}, marks: [pass([27, 21], [30, 7])]},
  ],
  triangle: [
    {move: {1: [18, 28], 2: [44, 21], 3: [48, 4], 4: [11, 20], 5: [32, 8]}, ball: 2, key: [2, 3, 5]},
    {move: {3: [46, 6]}, ball: 3, key: [2, 3], marks: [pass([44, 21], [46, 6])]},
    {move: {2: [36, 15]}, ball: 5, key: [3, 5], marks: [pass([46, 6], [32, 8]), cut([44, 21], [36, 15])]},
  ],
  motion: [
    {move: {1: [25, 30], 2: [44, 21], 3: [6, 21], 4: [3, 3], 5: [32, 7]}, ball: 1, key: [1, 2]},
    {move: {1: [23, 8]}, ball: 2, key: [1], marks: [pass([25, 30], [44, 21]), cut([25, 30], [23, 8], [30, 19])]},
    {move: {3: [24, 29], 1: [8, 18]}, ball: 3, key: [3], marks: [cut([6, 21], [24, 29]), cut([23, 8], [8, 18]), pass([44, 21], [24, 29])]},
    {move: {2: [24, 11]}, ball: 3, key: [2], marks: [cut([44, 21], [24, 11], [36, 15])]},
  ],
};

export const BASKET = [25, 5.25];

// Full positions of the five attackers and their defenders after each step.
export function diagramFrames(pattern) {
  const frames = GUIDE_FRAMES[pattern];
  if (!frames) return [];
  let positions = {};
  return frames.map(frame => {
    positions = {...positions, ...frame.move};
    const defenders = {};
    for (const [id, [x, y]] of Object.entries(positions)) {
      const dx = BASKET[0] - x, dy = BASKET[1] - y, d = Math.hypot(dx, dy) || 1, gap = Math.min(3, d / 2);
      defenders[id] = frame.def?.[id] ?? [x + dx / d * gap, y + dy / d * gap];
    }
    return {offense: {...positions}, defense: defenders, ball: frame.ball, key: frame.key ?? [], marks: frame.marks ?? []};
  });
}

// The clip step a guide step corresponds to; only when both follow the same stages.
export function clipStepFor(pattern, candidatePattern, spans, index) {
  const guide = TACTIC_GUIDES[pattern];
  if (!guide || pattern !== candidatePattern || spans.length !== guide.steps.length) return null;
  return spans[index] ?? null;
}

// Longer terms first where one contains another (下掩護 before 掩護).
export const GLOSSARY = [
  ["持球掩護", "替持球的隊友擋住他的防守者，也就是常說的擋拆（pick-and-roll）。"],
  ["擋拆", "持球掩護的俗稱：隊友替持球者擋人，擋完再順下或外彈。"],
  ["下掩護", "掩護者面向底線，替往外跑的隊友擋住防守者，讓隊友從籃下附近繞出到外線接球（down screen）。"],
  ["橫向掩護", "掩護者在禁區附近橫向站位，替另一側的隊友擋人，讓他橫切到籃下（cross screen）。"],
  ["背掩護", "掩護者站在防守者背後擋住他，讓隊友往籃框切（back screen）。"],
  ["單掩護", "只有一名隊友做的掩護。"],
  ["雙掩護", "兩名隊友並排做的掩護，擋住的範圍比單掩護大。"],
  ["掩護", "進攻球員用身體合法地擋住隊友的防守者，幫隊友甩開防守。"],
  ["手遞手", "持球者把球直接交到經過身旁的隊友手上，交球時身體順勢擋住對方的防守者（handoff）。"],
  ["繞出", "沒有球的球員繞過掩護者，往外線跑去接球。"],
  ["接應", "移動到隊友容易傳到球的位置，準備接球。"],
  ["肘區", "罰球線兩端和禁區邊線交會的角落，Horns 的兩名長人常站在這裡。"],
  ["高位", "罰球線附近、禁區上緣的區域。"],
  ["低位", "籃框兩側、禁區邊緣附近的位置，常背對籃框接球。"],
  ["底角", "底線和三分線交會的角落，是三分線距離最短的地方。"],
  ["底線", "球場兩端、籃框後方的邊界線。"],
  ["側翼", "三分線附近、球場左右兩側的位置。"],
  ["弧頂", "三分線正上方、正對籃框的位置，通常由控球後衛在這裡發動進攻。"],
  ["籃下", "籃框正下方附近的區域。"],
  ["外圍", "三分線附近、離籃框較遠的區域。"],
  ["強側", "球所在的那一側半場。"],
  ["弱側", "球不在的那一側半場，防守者常在這裡準備協防。"],
  ["橫切", "球員沿著底線或禁區，橫向移動到另一側。"],
  ["背切", "防守者站在傳球路線上阻絕時，進攻球員改從防守者身後切向籃框（backdoor cut）。"],
  ["空切", "沒有球的球員突然切向籃框或空檔要球。"],
  ["傳切", "傳球後立刻切向籃框的配合。"],
  ["切入", "球員往籃框方向移動，持球或不持球都算。"],
  ["補位", "隊友離開原本的位置後，其他人移過去填補，讓場上保持間距。"],
  ["順下", "持球掩護後，掩護者轉身往籃框跑，準備接球上籃（roll）。"],
  ["外彈", "持球掩護後，掩護者往三分線外移動，準備接球投籃（pop）。"],
  ["換防", "兩名防守者交換原本防守的對象，常用來應付掩護（switch）。"],
  ["包夾", "兩名防守者同時圍住持球者（double team）。"],
  ["協防", "防守者暫時離開自己的對象，幫忙防守突破或切入的進攻者。"],
  ["阻絕", "防守者站到傳球路線上，不讓對手輕鬆接球（deny）。"],
  ["策應", "在高位或低位接球後當作傳球中繼，觀察隊友的切入再分球。"],
  ["起手式", "一套戰術開始時的站位和第一個動作，後面可以接不同變化。"],
];
const DEFINITIONS = new Map(GLOSSARY);
const TERM_PATTERN = new RegExp([...DEFINITIONS.keys()].sort((a, b) => b.length - a.length).join("|"), "gu");

export function termDefinition(term) { return DEFINITIONS.get(term) ?? null; }
export function tacticGuide(pattern) { return TACTIC_GUIDES[pattern] ?? null; }

// Splits text into plain and term segments. Only the first occurrence of each term is
// marked; `seen` carries that across the text nodes of one container.
export function splitTerms(text, seen = new Set()) {
  const parts = [];
  let last = 0;
  for (const match of text.matchAll(TERM_PATTERN)) {
    if (seen.has(match[0])) continue;
    seen.add(match[0]);
    if (match.index > last) parts.push({text: text.slice(last, match.index)});
    parts.push({text: match[0], term: match[0]});
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push({text: text.slice(last)});
  return parts;
}

export const CLIP_NOTE = "上面是這個戰術的一般跑法。這段片段的跑法是依球員軌跡比對出來的，細節不一定和標準跑法相同。";

// Containers whose text gets term hints; each container marks a term once.
const TERM_CONTAINERS = ["#stage-subtitle", "#stage-sequence .sequence-step", "#named-review-content", "#tactic-guide"];
const SKIP = "kbd,input,textarea,select,.term,.term-tip";

const SVG_NS = "http://www.w3.org/2000/svg";
const toPx = ([x, y]) => [10 + x * 10, 10 + (34 - y) * 10];
const STEP_MS = 2400;
let diagramCount = 0;

// Half-court diagram that animates from one guide step to the next.
export function createGuideDiagram(pattern, onStep = () => {}) {
  const frames = diagramFrames(pattern);
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 520 360"); svg.setAttribute("role", "img"); svg.classList.add("guide-court", "no-motion");
  const el = (tag, attrs = {}, parent = svg, text) => {
    const e = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
    if (text !== undefined) e.textContent = text;
    parent.append(e); return e;
  };
  // Marker ids are per diagram: a duplicate id would resolve to another (maybe hidden) diagram.
  const uid = `guide-${++diagramCount}`;
  const defs = el("defs");
  for (const [id, cls] of [[`${uid}-run`, "run"], [`${uid}-pass`, "pass"]]) {
    const m = el("marker", {id, viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 5, markerHeight: 5, orient: "auto-start-reverse"}, defs);
    el("path", {d: "M1 1L9 5L1 9", class: `guide-arrow ${cls}`}, m);
  }
  const lines = el("g", {class: "guide-lines"});
  for (const d of ["M10 10V350H510V10", "M180 350V160H340V350", "M40 350V208A237.5 237.5 0 0 1 480 208V350", "M230 310H290"])
    el("path", {d}, lines);
  el("circle", {cx: 260, cy: 160, r: 60}, lines);
  el("circle", {cx: 260, cy: 297.5, r: 7.5}, lines);
  const marks = el("g"), defense = el("g"), offense = el("g");
  const players = {};
  for (const id of ["1", "2", "3", "4", "5"]) {
    const d = el("g", {class: "guide-defender"}, defense); el("circle", {r: 9}, d);
    const o = el("g", {class: "guide-attacker"}, offense); el("circle", {r: 13}, o); el("text", {"text-anchor": "middle", "dominant-baseline": "central"}, o, id);
    players[id] = {d, o};
  }
  const ball = el("circle", {r: 5, class: "guide-ball"});
  const place = (g, point) => { const [x, y] = toPx(point); g.style.transform = `translate(${x}px, ${y}px)`; };
  // Lines stop short of the player circles at their ends, so the arrowhead stays visible.
  const trim = (p, toward, by) => { const d = Math.hypot(toward[0] - p[0], toward[1] - p[1]) || 1; return [p[0] + (toward[0] - p[0]) / d * by, p[1] + (toward[1] - p[1]) / d * by]; };
  function curve(from, to, via, startGap = 0) {
    let [a, b] = [toPx(from), toPx(to)];
    const bend = via ? toPx(via) : null;
    b = trim(b, bend ?? a, 17);
    if (startGap) a = trim(a, bend ?? b, startGap);
    if (!via) return {d: `M${a} L${b}`, at: t => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]};
    const c = toPx(via);
    return {d: `M${a} Q${c} ${b}`, at: t => [0, 1].map(k => (1 - t) ** 2 * a[k] + 2 * (1 - t) * t * c[k] + t * t * b[k])};
  }
  function drawMark(mark) {
    if (mark.t === "screen") {
      const [ax, ay] = mark.at, [tx, ty] = mark.toward, d = Math.hypot(tx - ax, ty - ay) || 1, ux = (tx - ax) / d, uy = (ty - ay) / d;
      const c = [ax + ux * 1.7, ay + uy * 1.7], p = toPx([c[0] - uy * 1.3, c[1] + ux * 1.3]), q = toPx([c[0] + uy * 1.3, c[1] - ux * 1.3]);
      return el("path", {d: `M${p} L${q}`, class: "guide-mark screen"}, marks);
    }
    if (mark.t === "handoff") { const [x, y] = toPx(mark.at); return el("path", {d: `M${x} ${y - 7}L${x + 7} ${y}L${x} ${y + 7}L${x - 7} ${y}Z`, class: "guide-mark handoff"}, marks); }
    const path = curve(mark.from, mark.to, mark.via, mark.t === "pass" || mark.t === "dribble" ? 15 : 0);
    if (mark.t === "dribble") {
      const points = Array.from({length: 17}, (_, i) => path.at(i / 16));
      const zig = points.map((p, i) => {
        if (i === 0 || i >= points.length - 2) return p;
        const [nx, ny] = points[i + 1], [px, py] = points[i - 1], len = Math.hypot(nx - px, ny - py) || 1;
        const side = i % 2 ? 4 : -4;
        return [p[0] - (ny - py) / len * side, p[1] + (nx - px) / len * side];
      });
      return el("path", {d: "M" + zig.map(p => p.map(v => v.toFixed(1)).join(",")).join(" L"), class: "guide-mark run", "marker-end": `url(#${uid}-run)`}, marks);
    }
    const pass = mark.t === "pass";
    return el("path", {d: path.d, class: `guide-mark ${pass ? "pass" : "run"}`, "marker-end": `url(#${uid}-${pass ? "pass" : "run"})`}, marks);
  }
  let current = 0, timer = 0;
  function show(index, label) {
    current = index;
    const frame = frames[index];
    for (const [id, {d, o}] of Object.entries(players)) {
      place(o, frame.offense[id]); place(d, frame.defense[id]);
      o.classList.toggle("key", frame.key.includes(Number(id)));
    }
    const [hx, hy] = frame.offense[frame.ball];
    place(ball, [hx + 1, hy + 1]);
    marks.replaceChildren();
    for (const mark of frame.marks) drawMark(mark);
    svg.setAttribute("aria-label", label);
    onStep(index);
  }
  function stop() { clearTimeout(timer); timer = 0; }
  function play(labels) {
    stop(); show(0, labels[0]);
    const next = i => { timer = setTimeout(() => { show(i, labels[i]); if (i + 1 < frames.length) next(i + 1); else timer = 0; }, STEP_MS); };
    next(1);
  }
  return {svg, show, play, stop, get current() { return current; }, get playing() { return timer !== 0; },
    ready() { requestAnimationFrame(() => svg.classList.remove("no-motion")); }};
}

export function createLearnUI({state, seek}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };

  const open = node("button", "guide-open", "認識戰術"); open.type = "button"; open.id = "tactic-guide-open";
  open.setAttribute("aria-haspopup", "dialog"); open.hidden = true;
  document.querySelector(".s2-title").append(open);
  const dialog = node("dialog", "tactic-guide"); dialog.id = "tactic-guide"; dialog.setAttribute("aria-labelledby", "tactic-guide-title");
  document.body.append(dialog);
  const tip = node("div", "term-tip"); tip.id = "term-tip"; tip.setAttribute("role", "tooltip"); tip.hidden = true;
  document.body.append(tip);
  let pattern = null;

  function candidate() { return state.namedPlays?.candidates.find(v => v.candidate_id === state.namedPlayId) ?? null; }
  function sync() {
    const c = candidate(), guide = c ? tacticGuide(c.pattern) : null;
    pattern = guide ? c.pattern : null;
    open.hidden = !guide;
    if (guide) { open.textContent = `認識 ${guide.name}`; open.title = `${guide.name} 是什麼、怎麼跑、防守怎麼應對`; }
  }
  function list(tag, items) { const l = node(tag); for (const item of items) l.append(node("li", "", item)); return l; }
  function section(title, ...content) { const s = node("section"); s.append(node("h3", "", title), ...content); return s; }
  let diagram = null;
  // Standard sequence: animated diagram plus the step list that drives it.
  function playSection(c, guide) {
    const labels = guide.steps.map((text, i) => `${guide.name} 示意圖，步驟 ${i + 1}：${text}`);
    const spans = state.clip ? analysisIntervals(state.clip, "named", c) : [];
    const steps = node("ol", "guide-steps");
    const buttons = guide.steps.map((text, i) => {
      const li = node("li"), b = node("button", "guide-step"); b.type = "button";
      b.append(node("span", "guide-step-number", String(i + 1)), node("span", "guide-step-text", text));
      b.onclick = () => { diagram.stop(); syncPlay(); diagram.show(i, labels[i]); };
      li.append(b); steps.append(li); return b;
    });
    const playAll = node("button", "guide-play-all"); playAll.type = "button";
    const toClip = node("button", "guide-to-clip"); toClip.type = "button";
    function syncPlay() { playAll.textContent = diagram?.playing ? "❚❚ 暫停" : "▶ 連續播放"; }
    playAll.onclick = () => { if (diagram.playing) diagram.stop(); else diagram.play(labels); syncPlay(); };
    diagram = createGuideDiagram(pattern, index => {
      buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(i === index)));
      const span = clipStepFor(pattern, c.pattern, spans, index);
      toClip.hidden = !span;
      if (span) {
        toClip.textContent = `在片段裡看這一步（${(span.displayName ?? span.label).replace(/^[①②③④⑤]/u, "")}） ›`;
        toClip.onclick = () => { dialog.close(); state.selected = null; state.animateStep = true; seek(span.startMs); };
      }
      if (!diagram?.playing) syncPlay();
      else if (index === guide.steps.length - 1) setTimeout(syncPlay, 0);
    });
    const figure = node("figure", "guide-diagram");
    const legend = node("figcaption", "guide-legend");
    for (const [cls, text] of [["key", "這一步的主角"], ["attacker", "進攻"], ["defender", "防守"], ["run", "跑位"], ["pass", "傳球"], ["screen", "掩護"]])
      legend.append(node("span", `legend-${cls}`, text));
    figure.append(diagram.svg, legend);
    const controls = node("div", "guide-step-actions"); controls.append(playAll, toClip);
    const side = node("div", "guide-step-panel"); side.append(steps, controls);
    const grid = node("div", "guide-play-grid"); grid.append(figure, side);
    diagram.show(0, labels[0]); diagram.ready(); syncPlay();
    return section("標準跑法", grid);
  }
  function show() {
    const c = candidate(), guide = tacticGuide(pattern);
    if (!c || !guide) return;
    const heading = node("div", "dialog-heading"), titles = node("div");
    const title = node("h2", "", guide.name); title.id = "tactic-guide-title";
    titles.append(node("p", "eyebrow", "TACTIC GUIDE"), title);
    const close = node("button", "", "✕"); close.type = "button"; close.setAttribute("aria-label", "關閉戰術說明");
    close.onclick = () => dialog.close();
    heading.append(titles, close);
    const body = node("div", "guide-body");
    body.append(section("為什麼要跑", node("p", "", guide.goal)), playSection(c, guide),
      section("看片段時注意", list("ul", guide.watch)), section("防守常見應對", list("ul", guide.defense)),
      section("常見變化", list("ul", guide.variations)));
    const note = node("p", "guide-clip-note", CLIP_NOTE);
    const sources = node("p", "guide-sources", "參考資料：");
    guide.sources.forEach((key, i) => {
      const source = GUIDE_SOURCES[key], a = node("a", "", source.title + " ↗");
      a.href = source.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      sources.append(...(i ? [node("span", "", "、"), a] : [a]));
    });
    dialog.replaceChildren(heading, node("p", "guide-summary", guide.summary), body, note, sources);
    dialog.showModal();
    decorate();
    close.focus();
  }
  open.addEventListener("click", show);
  dialog.addEventListener("close", () => { diagram?.stop(); hideTip(); open.focus(); });

  function decorateContainer(container) {
    const seen = new Set([...container.querySelectorAll(".term")].map(t => t.dataset.term));
    const interactive = Boolean(container.closest("button,a"));
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, {
      acceptNode: text => text.parentElement.closest(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
    const texts = [];
    while (walker.nextNode()) texts.push(walker.currentNode);
    for (const text of texts) {
      const parts = splitTerms(text.data, seen);
      if (!parts.some(p => p.term)) continue;
      const inside = interactive || Boolean(text.parentElement.closest("button,a"));
      text.replaceWith(...parts.map(part => {
        if (!part.term) return document.createTextNode(part.text);
        const span = node("span", "term", part.text); span.dataset.term = part.term;
        if (!inside) span.tabIndex = 0;
        return span;
      }));
    }
  }
  function decorate() { for (const container of document.querySelectorAll(TERM_CONTAINERS.join(","))) decorateContainer(container); }
  let queued = false;
  const observer = new MutationObserver(() => { if (queued) return; queued = true; queueMicrotask(() => { queued = false; decorate(); }); });
  for (const id of ["stage-subtitle", "stage-sequence", "named-review-content"]) observer.observe($(id), {childList: true, subtree: true, characterData: true});

  let current = null;
  function showTip(term) {
    const definition = termDefinition(term.dataset.term);
    if (!definition) return;
    current?.removeAttribute("aria-describedby");
    current = term; term.setAttribute("aria-describedby", "term-tip");
    const host = term.closest("dialog[open]") ?? document.body;
    if (tip.parentNode !== host) host.append(tip);
    tip.replaceChildren(node("strong", "", term.dataset.term), node("span", "", definition));
    tip.hidden = false;
    const box = term.getBoundingClientRect(), size = tip.getBoundingClientRect();
    const left = Math.min(Math.max(8, box.left + box.width / 2 - size.width / 2), innerWidth - size.width - 8);
    const below = box.bottom + 8 + size.height <= innerHeight - 8;
    tip.style.left = `${left}px`;
    tip.style.top = `${below ? box.bottom + 8 : Math.max(8, box.top - 8 - size.height)}px`;
  }
  function hideTip() { tip.hidden = true; current?.removeAttribute("aria-describedby"); current = null; }
  document.addEventListener("pointerover", e => { const term = e.target.closest?.(".term"); if (term) showTip(term); else if (current && !tip.contains(e.target)) hideTip(); });
  document.addEventListener("focusin", e => { const term = e.target.closest?.(".term"); if (term) showTip(term); else hideTip(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && current) hideTip(); }, true);
  addEventListener("scroll", hideTip, true);

  return {frame() { sync(); }, decorate};
}
