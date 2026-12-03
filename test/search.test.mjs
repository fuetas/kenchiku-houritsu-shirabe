// 検索ロジックと「質問で探す」候補えらびの簡易テスト
// 実行: npm test
import { readFile } from "node:fs/promises";
import assert from "node:assert";
import { extractKeywords, pickCandidates, buildPrompt } from "../src/ask-core.js";

const search = JSON.parse(await readFile(new URL("../public/data/search.json", import.meta.url)));
const index = JSON.parse(await readFile(new URL("../public/data/index.json", import.meta.url)));

// 1. 収録法令が27件・5テーマであること
const laws = index.themes.flatMap((t) => t.laws);
assert.equal(index.themes.length, 5, "themes must be 5");
assert.equal(laws.length, 27, "laws must be 27");
assert.equal(search.length, 3273, "search entries");

// 2. クライアント側キーワード検索（app.js と同じ AND 条件）を再現
function clientSearch(q) {
  const terms = q.trim().split(/[\s　]+/).filter(Boolean);
  return search.filter((a) => terms.every((t) => (a.lawTitle + a.caption + a.text).includes(t)));
}
const hits1 = clientSearch("確認申請");
assert.ok(hits1.length > 0, "確認申請 should hit");
assert.ok(hits1.some((a) => a.lawTitle === "建築基準法"), "確認申請 should include 建築基準法");
const hits2 = clientSearch("耐震診断");
assert.ok(hits2.some((a) => a.lawTitle.includes("耐震改修")), "耐震診断 should include 耐震改修促進法");
const hits3 = clientSearch("埋蔵文化財");
assert.ok(hits3.some((a) => a.lawTitle === "文化財保護法"), "埋蔵文化財 should include 文化財保護法");
const hitsAnd = clientSearch("建築基準法 道路");
assert.ok(hitsAnd.length > 0, "AND search hits");
assert.ok(hitsAnd.every((a) => (a.lawTitle + a.caption + a.text).includes("道路")), "AND: every hit contains both terms");
assert.ok(hitsAnd.some((a) => a.lawTitle === "建築基準法"), "AND search includes 建築基準法");

// 3. 質問で探す: キーワード抽出と候補えらび
const kw = extractKeywords("木造住宅を建てるとき確認申請は必要ですか");
assert.ok(kw.length >= 3, "keywords extracted");
const cand = pickCandidates("木造2階建ての住宅を建てるとき、確認申請は必要ですか？", search, 6);
assert.ok(cand.length > 0 && cand.length <= 6, "candidates picked");
assert.ok(cand.some((a) => a.lawTitle === "建築基準法"), "candidates should include 建築基準法");
const prompt = buildPrompt("テスト質問", cand);
assert.ok(prompt.includes("建築基準法"), "prompt includes law title");
assert.ok(prompt.includes("テスト質問"), "prompt includes question");

console.log("all tests passed:", {
  laws: laws.length,
  articles: search.length,
  hits: { 確認申請: hits1.length, 耐震診断: hits2.length, 埋蔵文化財: hits3.length },
  candidateTop: cand[0].lawTitle + " " + cand[0].numDisp,
});
