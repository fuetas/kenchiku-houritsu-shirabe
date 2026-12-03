// 「質問で探す」の候補条文えらび（Worker とテストで共用する純粋ロジック）

const STOP_CHARS = new Set(
"はがをにのへとでやもへからまでよりについてにはでは、。・？?！!「」（）() 　\t\n"
);
const STOP_WORDS = new Set([
"こと", "もの", "ため", "よう", "場合", "とき", "について", "教えて", "ください",
"ありますか", "ですか", "ますか", "したい", "知りたい", "必要", "条件", "規定",
"法律", "条文", "何", "どう", "どんな", "いくら", "いつ", "どこ", "だれ", "誰",
]);

/** 質問文から検索キーワード（単語＋二文字グラム）を抽出する */
export function extractKeywords(question) {
const cleaned = [...question].filter((c) =>!STOP_CHARS.has(c)).join("");
const words = new Set();
// スペース・読点で区切られた元の語も使う
for (const w of question.split(/[\s、。・「」()（）？?！!]+/)) {
const t = w.replace(/[はがをにのへとでやも]$/u, "").trim();
if (t.length >= 2 &&!STOP_WORDS.has(t)) words.add(t);
}
// 二文字グラム（日本語の分かち書きなし文向け）
for (let i = 0; i + 1 < cleaned.length; i++) {
const g = cleaned.slice(i, i + 2);
if (!STOP_WORDS.has(g)) words.add(g);
}
return [...words];
}

function countOccurrences(haystack, needle) {
let count = 0;
let idx = 0;
while (true) {
idx = haystack.indexOf(needle, idx);
if (idx === -1) return count;
count++;
idx += needle.length;
if (count >= 20) return count;
}
}

/** 検索データ（全条文）から質問に関連する候補条文をスコア順に返す */
export function pickCandidates(question, searchData, limit = 6) {
const keywords = extractKeywords(question);
const scored = [];
for (const art of searchData) {
const hay = art.lawTitle + art.caption + art.text;
let score = 0;
for (const kw of keywords) {
const n = countOccurrences(hay, kw);
if (n > 0) score += kw.length >= 3? n * 3: n;
}
// 法令名や見出し（caption）に当たったものを優遇（当たったキーワードごとに加点）
if (art.caption) {
  for (const kw of keywords) {
    if (kw.length >= 2 && art.caption.includes(kw)) score += 5;
  }
}
if (score > 0) scored.push({ art, score});
}
scored.sort((a, b) => b.score - a.score);
return scored.slice(0, limit).map((s) => s.art);
}

/** Gemini へ渡すプロンプトを組み立てる */
export function buildPrompt(question, candidates) {
const refs = candidates
.map((a) => `【${a.lawTitle} ${a.numDisp}（${a.caption}）】\n${a.text.slice(0, 1200)}`)
.join("\n\n");
return [
"あなたは日本の建築関係の法律を案内するアシスタントです。",
"下記の条文だけを根拠に、質問へ平易な日本語で答えてください。",
"まず、候補の条文の中から質問の事項を直接定めている条文を探し、それを主な根拠にして結論を述べてください。",
"根拠にした条文は「（建築基準法 第六条）」のように法令名と条番号を明記してください。",
"候補のどの条文も質問の事項を定めていない場合に限って、「この条文からは分かりません」と伝えてください。直接の根拠があるのに「分かりません」で済ませないでください。",
"条文に書かれていない細部は推測で補わないでください。",
"最後に、詳しくは条文そのものを確認するよう一言添えてください。",
"",
`質問: ${question}`,
"",
"条文:",
refs,
].join("\n");
}
