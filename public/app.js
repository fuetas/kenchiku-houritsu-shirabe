// 建築 法律しらべ フロントエンド
"use strict";

const $ = (sel) => document.querySelector(sel);
const state = {
  index: null,
  searchData: null,
  lawCache: new Map(),
  lastView: "home",
  lastQuery: "",
};

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function show(view) {
  for (const v of ["home", "reader", "ask", "feedback"]) {
    $("#view-" + v).hidden = v !== view;
  }
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.nav === view || (view === "reader" && b.dataset.nav === "home"));
  });
  state.lastView = view;
  window.scrollTo(0, 0);
}

/* ---------- 初期化 ---------- */
async function init() {
  try {
    const res = await fetch("/data/index.json");
    state.index = await res.json();
  } catch {
    $("#theme-list").innerHTML = '<p class="ask-error">法令データの読み込みに失敗しました。再読み込みしてください。</p>';
    return;
  }
  renderThemes();
  const total = state.index.themes.reduce((n, t) => n + t.laws.length, 0);
  $("#data-info").textContent = `収録 ${total} 法令 ／ 条文データ最終更新：${state.index.generatedAt}（法律が改正されたら自動で最新版に更新されます）`;
}

function renderThemes() {
  const html = state.index.themes.map((t) => `
    <h3 class="theme-name">${esc(t.name)}</h3>
    <ul class="law-list">
      ${t.laws.map((l) => `
        <li><button type="button" class="law-link" data-law="${esc(l.lawId)}">
          <span class="law-title">${esc(l.title)}</span>
          <span class="law-note">${esc(l.note)}</span>
          <span class="law-meta">${esc(l.lawNum)} ／ 全${l.articleCount}条</span>
        </button></li>`).join("")}
    </ul>`).join("");
  $("#theme-list").innerHTML = html;
  bindLawLinks($("#theme-list"));
}

function bindLawLinks(root) {
  root.querySelectorAll("[data-law]").forEach((el) => {
    el.addEventListener("click", () => openLaw(el.dataset.law, {}));
  });
}

/* ---------- 検索 ---------- */
function termsOf(q) {
  return q.trim().split(/[\s　]+/).filter(Boolean);
}

async function ensureSearchData() {
  if (!state.searchData) {
    const res = await fetch("/data/search.json");
    state.searchData = await res.json();
  }
  return state.searchData;
}

function highlight(text, terms) {
  let out = esc(text);
  for (const t of terms) {
    if (!t) continue;
    out = out.split(esc(t)).join(`<mark>${esc(t)}</mark>`);
  }
  return out;
}

function snippet(text, terms) {
  let pos = -1;
  for (const t of terms) {
    const i = text.indexOf(t);
    if (i !== -1 && (pos === -1 || i < pos)) pos = i;
  }
  if (pos === -1) pos = 0;
  const start = Math.max(0, pos - 45);
  const end = Math.min(text.length, pos + 90);
  return (start > 0 ? "…" : "") + highlight(text.slice(start, end), terms) + (end < text.length ? "…" : "");
}

async function runSearch() {
  const q = $("#q").value.trim();
  state.lastQuery = q;
  const box = $("#search-results");
  if (!q) { box.hidden = true; box.innerHTML = ""; return; }
  const terms = termsOf(q);

  // 法令名の一致
  const titleHits = [];
  for (const t of state.index.themes) {
    for (const l of t.laws) {
      if (terms.every((term) => l.title.includes(term) || (l.titleKana || "").includes(term))) {
        titleHits.push(l);
      }
    }
  }

  box.hidden = false;
  box.innerHTML = '<p class="loading">条文を検索中…</p>';
  const data = await ensureSearchData();
  const artHits = data.filter((a) =>
    terms.every((term) => (a.lawTitle + a.caption + a.text).includes(term))
  ).slice(0, 80);

  let html = "";
  if (titleHits.length) {
    html += `<p class="result-count">法令名 ${titleHits.length} 件</p><ul class="law-list">` +
      titleHits.map((l) => `
        <li><button type="button" class="law-link" data-law="${esc(l.lawId)}">
          <span class="law-title">${esc(l.title)}</span>
          <span class="law-note">${esc(l.note)}</span>
        </button></li>`).join("") + "</ul>";
  }
  html += `<p class="result-count">条文 ${artHits.length} 件${artHits.length >= 80 ? "（上位80件まで表示）" : ""}</p>`;
  if (!artHits.length && !titleHits.length) {
    html += '<p>見つかりませんでした。言葉を変えるか、テーマから探してみてください。</p>';
  }
  html += artHits.map((a) => `
    <button type="button" class="result-item" data-law="${esc(a.lawId)}" data-num="${esc(a.num)}">
      <span class="result-head">${esc(a.lawTitle)} ${esc(a.numDisp)}${a.caption ? `<span class="cap">${esc(a.caption)}</span>` : ""}</span>
      <span class="snippet">${snippet(a.text, terms)}</span>
    </button>`).join("");
  box.innerHTML = html;
  bindLawLinks(box);
  box.querySelectorAll(".result-item").forEach((el) => {
    el.addEventListener("click", () => openLaw(el.dataset.law, { num: el.dataset.num, keyword: q }));
  });
}

/* ---------- 条文リーダー ---------- */
async function openLaw(lawId, opts) {
  let law = state.lawCache.get(lawId);
  if (!law) {
    const res = await fetch(`/data/laws/${encodeURIComponent(lawId)}.json`);
    if (!res.ok) return;
    law = await res.json();
    state.lawCache.set(lawId, law);
  }
  const amend = law.amendmentEnforcementDate
    ? `最終改正の施行日：${law.amendmentEnforcementDate}${law.amendmentLawTitle ? `（${law.amendmentLawTitle}）` : ""}`
    : "";
  $("#reader-head").innerHTML = `
    <h2>${esc(law.title)}</h2>
    <p class="law-meta">${esc(law.lawNum)} ／ 公布日：${esc(law.promulgationDate)}${amend ? " ／ " + esc(amend) : ""}</p>`;
  const terms = opts.keyword ? termsOf(opts.keyword) : [];
  $("#reader-body").innerHTML = law.articles.map((a) => `
    <article class="article" id="art-${esc(a.num)}" data-num="${esc(a.num)}">
      <h3>${esc(a.numDisp)}${a.caption ? `<span class="cap">${esc(a.caption)}</span>` : ""}</h3>
      <div class="article-text">${terms.length ? highlight(a.text, terms) : esc(a.text)}</div>
    </article>`).join("");
  const jump = $("#art-jump");
  jump.innerHTML = '<option value="">条文を選ぶ</option>' + law.articles.map((a) =>
    `<option value="${esc(a.num)}">${esc(a.numDisp)}${a.caption ? " " + esc(a.caption) : ""}</option>`).join("");
  show("reader");
  if (opts.num) jumpToArticle(opts.num);
}

function jumpToArticle(num) {
  const target = document.querySelector(`#art-${CSS.escape(num)}`);
  if (!target) return;
  document.querySelectorAll(".article.is-target").forEach((el) => el.classList.remove("is-target"));
  target.classList.add("is-target");
  target.scrollIntoView({ block: "start" });
  const jump = $("#art-jump");
  if (jump.value !== num) jump.value = num;
}

/* ---------- 質問で探す ---------- */
async function runAsk() {
  const q = $("#ask-q").value.trim();
  const out = $("#ask-result");
  if (!q) { out.innerHTML = '<p class="ask-error">質問を入力してください。</p>'; return; }
  const btn = $("#btn-ask");
  btn.disabled = true;
  out.innerHTML = '<p class="loading">条文を探して考え中…（少し時間がかかります）</p>';
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      out.innerHTML = `<p class="ask-error">${esc(data.error || "回答の生成に失敗しました。")}</p>`;
      return;
    }
    let html = `<div class="ask-answer">${esc(data.answer)}</div>`;
    if (data.references && data.references.length) {
      html += '<div class="ref-chips">' + data.references.map((r) =>
        `<button type="button" class="ref-chip" data-law="${esc(r.lawId)}" data-numdisp="${esc(r.numDisp)}">${esc(r.lawTitle)} ${esc(r.numDisp)}</button>`
      ).join("") + "</div>";
    }
    out.innerHTML = html;
    out.querySelectorAll(".ref-chip").forEach((chip) => {
      chip.addEventListener("click", async () => {
        // numDisp から条番号キーを引くため法令データを開く
        const lawId = chip.dataset.law;
        let law = state.lawCache.get(lawId);
        if (!law) {
          const res2 = await fetch(`/data/laws/${encodeURIComponent(lawId)}.json`);
          law = await res2.json();
          state.lawCache.set(lawId, law);
        }
        const art = law.articles.find((a) => a.numDisp === chip.dataset.numdisp);
        openLaw(lawId, { num: art ? art.num : undefined });
      });
    });
  } catch {
    out.innerHTML = '<p class="ask-error">通信に失敗しました。時間をおいて再度お試しください。</p>';
  } finally {
    btn.disabled = false;
  }
}

/* ---------- 要望フォーム ---------- */
function submitFeedback(ev) {
  ev.preventDefault();
  const name = $("#fb-name").value.trim();
  const message = $("#fb-message").value.trim();
  if (!message) return;
  const subject = encodeURIComponent("建築 法律しらべへの要望");
  const body = encodeURIComponent(
    (name ? `お名前：${name}\n\n` : "") + message + "\n\n— 建築 法律しらべ 要望フォームより"
  );
  window.location.href = `mailto:fueta@muse.ai?subject=${subject}&body=${body}`;
}

/* ---------- イベント ---------- */
document.querySelectorAll(".nav-btn").forEach((b) => {
  b.addEventListener("click", () => show(b.dataset.nav));
});
$("#btn-search").addEventListener("click", runSearch);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
let debounce = null;
$("#q").addEventListener("input", () => {
  clearTimeout(debounce);
  debounce = setTimeout(runSearch, 350);
});
$("#btn-back").addEventListener("click", () => show("home"));
$("#art-jump").addEventListener("change", (e) => { if (e.target.value) jumpToArticle(e.target.value); });
$("#btn-top").addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
$("#btn-ask").addEventListener("click", runAsk);
$("#feedback-form").addEventListener("submit", submitFeedback);

init();
