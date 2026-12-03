// 建築 法律しらべ — Cloudflare Worker
// 静的アセット（public/）を配信し、POST /api/ask だけを処理する。
import { pickCandidates, buildPrompt } from "./ask-core.js";

const GEMINI_MODEL = "gemini-3.5-flash-lite";
let searchCache = null;

function jsonResponse(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

async function loadSearchData(env, url) {
  if (searchCache) return searchCache;
  const res = await env.ASSETS.fetch(new URL("/data/search.json", url));
  if (!res.ok) throw new Error("search data not available");
  searchCache = await res.json();
  return searchCache;
}

async function handleAsk(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResponse({ error: "リクエストの形式が正しくありません。" }, 400);
  }
  const question = (body.question || "").trim();
  if (!question) return jsonResponse({ error: "質問を入力してください。" }, 400);
  if (question.length > 500) return jsonResponse({ error: "質問が長すぎます。500文字以内にしてください。" }, 400);

  if (!env.GEMINI_API_KEY) {
    return jsonResponse(
      { error: "「質問で探す」は現在準備中です。キーワード検索とテーマからの閲覧をご利用ください。" },
      503
    );
  }

  let candidates;
  try {
    const data = await loadSearchData(env, request.url);
    candidates = pickCandidates(question, data, 6);
  } catch {
    return jsonResponse({ error: "検索データの読み込みに失敗しました。時間をおいて再度お試しください。" }, 500);
  }
  if (candidates.length === 0) {
    return jsonResponse({
      answer: "関連する条文が見つかりませんでした。言葉を変えて、キーワード検索も試してみてください。",
      references: [],
    });
  }

  const prompt = buildPrompt(question, candidates);
  let geminiRes;
  try {
    geminiRes = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${GEMINI_MODEL}:generateContent`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-goog-api-key": env.GEMINI_API_KEY,
        },
        body: JSON.stringify({
          contents: [{ parts: [{ text: prompt }] }],
          generationConfig: { temperature: 0.2, maxOutputTokens: 1200 },
        }),
      }
    );
  } catch {
    return jsonResponse({ error: "回答の生成に失敗しました。時間をおいて再度お試しください。" }, 502);
  }

  if (geminiRes.status === 429) {
    return jsonResponse(
      { error: "本日の利用上限に達しました。明日以降に再度お試しください。キーワード検索は引き続き使えます。" },
      429
    );
  }
  if (!geminiRes.ok) {
    return jsonResponse({ error: "回答の生成に失敗しました。時間をおいて再度お試しください。" }, 502);
  }

  const data = await geminiRes.json();
  const parts = data?.candidates?.[0]?.content?.parts || [];
  const answer = parts.map((p) => p.text || "").join("").trim();
  if (!answer) {
    return jsonResponse({ error: "回答を生成できませんでした。質問を変えて再度お試しください。" }, 502);
  }
  return jsonResponse({
    answer,
    references: candidates.map((a) => ({
      lawId: a.lawId,
      lawTitle: a.lawTitle,
      numDisp: a.numDisp,
      caption: a.caption,
    })),
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/api/ask") {
      if (request.method !== "POST") return jsonResponse({ error: "POST only" }, 405);
      return handleAsk(request, env);
    }
    return env.ASSETS.fetch(request);
  },
};
