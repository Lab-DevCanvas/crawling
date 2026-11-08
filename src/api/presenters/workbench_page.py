"""
작업대 화면의 HTML — 빌드 단계도 외부 CDN도 없는 한 장짜리 페이지.

역할/범위: 한 화면에서 **데이터를 보고, 질문을 쓰고, 정답을 매긴다.** 데이터 보기 네 종(항목
목록 · 상세와 원본 · 버전 이력 · 수집 현황)은 **브라우저가 공개 경로에서 직접** 가져오고
(이유는 `src/api/routers/workbench.py` 머리말), 질문·후보·판정은 작업대 경로를 쓴다.

## 찾기 수단에 운영 검색(RAG)을 쓰지 않는다

필터·정렬·제목 낱말 일치만 둔다. 운영 검색으로 찾게 하면 **기계가 못 찾는 것은 사람도 보지
못해** 정답집이 기계의 한계를 그대로 복사한다(docs/evaluation-workbench-plan.md 4.3절).

## 값 버튼을 하드코딩하지 않는다

척도의 값은 선언이 소유한다. 서버가 질문 상세와 함께 그 값을 넘기고 화면은 그것만 그린다 —
선언을 둔 이유가 척도를 바꿀 때 화면과 코드를 고치지 않게 하려는 것이기 때문이다.

## 들어온 글은 전부 textContent로 넣는다

공고의 제목·요약은 외부 사이트에서 온 값이고, 사유와 이름은 사람이 적은 값이다. 그것을 HTML로
끼우면 **인증 없이 열린 이 화면이 곧 공격 통로가 된다.**
"""

from __future__ import annotations

import json

_TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>평가 작업대</title>
<style>
  :root { --bg:#fafafa; --fg:#1a1a1a; --mut:#666; --line:#d8d8d8; --acc:#1d4ed8; --warn:#b45309;
          --ok:#15803d; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#161616; --fg:#eee; --mut:#9a9a9a; --line:#333; --acc:#6ea0ff; --warn:#f0a040;
            --ok:#4ade80; }
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }
  main { max-width:1100px; margin:0 auto; padding:16px; }
  h1 { font-size:18px; margin:0 0 4px; }
  h2 { font-size:15px; margin:18px 0 6px; }
  .mut { color:var(--mut); font-size:13px; }
  .warn { color:var(--warn); font-size:13px; }
  .ok { color:var(--ok); }
  input, select, button, textarea { font:inherit; color:inherit; background:transparent;
    border:1px solid var(--line); border-radius:6px; padding:6px 10px; }
  textarea { width:100%; min-height:60px; }
  button { cursor:pointer; }
  button.on { border-color:var(--acc); outline:2px solid var(--acc); }
  button:disabled { opacity:.45; cursor:default; }
  .tabs { display:flex; gap:6px; margin:12px 0; flex-wrap:wrap; }
  .bar { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-bottom:10px; }
  table { border-collapse:collapse; width:100%; font-size:14px; }
  th, td { border-bottom:1px solid var(--line); padding:6px 8px; text-align:left;
    vertical-align:top; }
  th { color:var(--mut); font-weight:600; white-space:nowrap; }
  tr.pick { cursor:pointer; }
  tr.pick:hover { background:rgba(125,125,125,.12); }
  .panel { display:none; }
  .panel.on { display:block; }
  pre { background:rgba(125,125,125,.1); padding:10px; border-radius:6px; overflow:auto;
    max-height:60vh; font-size:12px; white-space:pre-wrap; word-break:break-all; }
  .grid { display:grid; grid-template-columns:140px 1fr; gap:4px 12px; font-size:14px; }
  .grid dt { color:var(--mut); }
  .grid dd { margin:0; }
  .num { text-align:right; font-variant-numeric:tabular-nums; }
  .cards { display:grid; gap:10px; }
  .card { border:1px solid var(--line); border-radius:8px; padding:10px; }
  .score { display:flex; gap:14px; flex-wrap:wrap; font-size:14px; }
  .score b { font-size:18px; font-variant-numeric:tabular-nums; }
  .vals { display:flex; gap:6px; }
  .vals button { min-width:56px; font-weight:600; }
</style>
</head>
<body>
<main>
  <h1>평가 작업대</h1>
  <p class="mut">쌓인 데이터를 보고 질문을 쓰고 정답을 매기는 자리.
    <span class="warn">인증이 없다 — 주소를 아는 누구나 쓸 수 있다.</span></p>
  <div class="bar">
    <label>이름 <input id="who" maxlength="100" placeholder="자기 신고"></label>
    <span class="mut">이름은 질문·판정에 함께 남는다. 올리는 일은 작성자가 아닌 사람만 할 수 있다.</span>
  </div>

  <div class="tabs">
    <button data-tab="home" class="on">진행도</button>
    <button data-tab="questions">질문</button>
    <button data-tab="judge">판정</button>
    <button data-tab="list">항목 목록</button>
    <button data-tab="item">상세와 원본</button>
    <button data-tab="versions">버전 이력</button>
    <button data-tab="sources">수집 현황</button>
  </div>

  <section id="home" class="panel on">
    <div class="score" id="score"></div>
    <h2>내가 올려 줄 차례</h2>
    <div class="cards" id="queue"></div>
  </section>

  <section id="questions" class="panel">
    <h2>질문 쓰기</h2>
    <p class="mut">질문은 사람이 쓴다. 기계가 파생하면 우리가 수집하지 않는 영역이 질문이 되지
      못해, 그 결함이 평가에서 구조적으로 보이지 않는다.</p>
    <div class="card">
      <textarea id="q-text" maxlength="500" placeholder="질문 문구 (사용자가 검색창에 칠 말)"></textarea>
      <textarea id="q-intent" maxlength="500" placeholder="의도 — 이 질문으로 무엇을 드러내려 하는가 (필수)"></textarea>
      <div class="bar">
        <label><input type="checkbox" id="q-gating" checked> 관문용</label>
        <label><input type="checkbox" id="q-empty"> 빈 결과가 정답</label>
        <button id="q-save">초안으로 저장</button>
        <span class="mut" id="q-msg"></span>
      </div>
    </div>
    <h2>질문 목록</h2>
    <table><thead><tr>
      <th>문구</th><th>상태</th><th>쓴 사람</th><th>쓰임</th>
      <th class="num">후보</th><th class="num">확정</th><th class="num">충돌</th><th class="num">미표시</th><th></th>
    </tr></thead><tbody id="q-rows"></tbody></table>
  </section>

  <section id="judge" class="panel">
    <div class="bar">
      <select id="j-question"><option value="">질문을 고른다</option></select>
      <button id="j-propose">기계 후보 담기</button>
      <span class="mut" id="j-msg"></span>
    </div>
    <p class="mut">값을 고르고 **사유**를 적어 저장한다. 다른 사람이 다르게 매기면 덮어쓰지 않고
      충돌로 남는다 — 갈리는 항목은 질문이 모호하다는 신호다.</p>
    <div class="cards" id="j-cards"></div>
  </section>

  <section id="list" class="panel">
    <div class="bar">
      <select id="source"><option value="">소스 전체</option></select>
      <select id="category"><option value="">유형 전체</option></select>
      <select id="period"><option value="">기간 전체</option>
        <option value="ongoing">진행중</option><option value="upcoming">예정</option>
        <option value="unknown">미상</option><option value="always">상시</option></select>
      <input id="keyword" placeholder="제목·기관·요약 낱말" size="18">
      <select id="size"><option>50</option><option>100</option><option>20</option></select>
      <button id="go">찾기</button>
      <span class="mut" id="count"></span>
    </div>
    <div class="bar">
      <button id="prev">이전</button><button id="next">다음</button>
      <span class="mut" id="page"></span>
      <span class="mut">최근 수집순</span>
    </div>
    <table><thead><tr>
      <th>제목</th><th>소스</th><th>유형</th><th>기관</th><th>기간</th><th>수집</th>
    </tr></thead><tbody id="rows"></tbody></table>
  </section>

  <section id="item" class="panel">
    <p class="mut" id="item-none">목록에서 항목을 고른다.</p>
    <div id="item-body" hidden>
      <h2 id="item-title" style="margin-top:0"></h2>
      <div class="bar">
        <select id="add-question"><option value="">이 항목을 담을 질문</option></select>
        <button id="add-candidate">후보로 담기</button>
        <span class="mut" id="add-msg"></span>
      </div>
      <dl class="grid" id="item-grid"></dl>
      <p class="mut" style="margin-top:14px">원본 수집문서 — 정제가 무엇을 놓쳤는지 보는 자리</p>
      <pre id="item-raw">불러오는 중...</pre>
    </div>
  </section>

  <section id="versions" class="panel">
    <p class="mut" id="ver-none">목록에서 항목을 고른다.</p>
    <div id="ver-body" hidden>
      <p class="mut" id="ver-head"></p>
      <table><thead><tr><th>판</th><th>교체된 시각</th><th>내용</th></tr></thead>
        <tbody id="ver-rows"></tbody></table>
    </div>
  </section>

  <section id="sources" class="panel">
    <p class="mut">소스마다 얼마나 모였고 언제가 마지막인가. 허전한 영역이 질문을 쓸 자리다.</p>
    <table><thead><tr>
      <th>소스</th><th>켜짐</th><th class="num">원본</th><th class="num">정제</th>
      <th>마지막 수집</th><th>마지막 회차</th>
    </tr></thead><tbody id="src-rows"></tbody></table>
  </section>
</main>
<script>
const PREFIX = __PREFIX__;
const $ = (id) => document.getElementById(id);
const el = (tag, text) => { const n = document.createElement(tag);
  if (text !== undefined && text !== null) n.textContent = String(text); return n; };

async function call(path, options) {
  const response = await fetch(path, {
    headers: { accept: "application/json", "content-type": "application/json" },
    ...options,
  });
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    // 서버가 거절한 이유를 그대로 보인다 — 규칙이 왜 막았는지 사람이 알아야 고칠 수 있다.
    throw new Error((body && (body.detail || body.title)) || path + " -> " + response.status);
  }
  return body;
}
const get = (path) => call(path);
const post = (path, payload) =>
  call(path, { method: "POST", body: JSON.stringify(payload || {}) });

const who = () => $("who").value.trim();
function remember() {
  try { localStorage.setItem("workbench-who", who()); } catch (e) { /* 기억 못 해도 돈다 */ }
}

let page = 1, picked = null, questions = [];

function tab(name) {
  document.querySelectorAll(".tabs button").forEach(
    (b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(
    (p) => p.classList.toggle("on", p.id === name));
  if (name === "home") home();
  if (name === "questions") loadQuestions();
  if (name === "sources") sources();
}
document.querySelectorAll(".tabs button").forEach(
  (b) => b.addEventListener("click", () => tab(b.dataset.tab)));

// --- 진행도 ---

async function home() {
  let data;
  try { data = await get(PREFIX + "/api/overview?viewer=" + encodeURIComponent(who())); }
  catch (e) { $("score").replaceChildren(el("span", "진행도를 읽지 못했다: " + e.message)); return; }
  const cells = [
    ["관문용 질문", data.gating_approved + " / " + data.target],
    ["지표판 전용", data.panel_only_approved],
    ["초안", data.drafts],
    ["내가 올려 줄 차례", data.promotion_queue],
    ["충돌", data.conflicts],
  ];
  const score = document.createDocumentFragment();
  for (const [label, value] of cells) {
    const box = el("div");
    box.appendChild(el("div", label)).className = "mut";
    box.appendChild(el("b", value));
    score.appendChild(box);
  }
  $("score").replaceChildren(score);
  await loadQuestions();
  const queue = questions.filter((q) => q.promotable);
  const cards = document.createDocumentFragment();
  for (const row of queue) cards.appendChild(questionCard(row));
  if (!queue.length) {
    cards.appendChild(el("p", who() ? "지금 올려 줄 초안이 없다." : "이름을 적으면 보인다."))
      .className = "mut";
  }
  $("queue").replaceChildren(cards);
}

function questionCard(row) {
  const card = el("div");
  card.className = "card";
  card.appendChild(el("div", row.text));
  card.appendChild(el("div", "의도: " + row.intent)).className = "mut";
  card.appendChild(el("div", "쓴 사람: " + row.author)).className = "mut";
  const bar = el("div");
  bar.className = "bar";
  const promote = el("button", "품질로 올린다");
  promote.addEventListener("click", async () => {
    try {
      await post(PREFIX + "/api/questions/" + row.question_id + "/promote", { by: who() });
      await home();
    } catch (e) { alert(e.message); }
  });
  bar.appendChild(promote);
  card.appendChild(bar);
  return card;
}

// --- 질문 ---

async function loadQuestions() {
  try {
    const data = await get(PREFIX + "/api/questions?viewer=" + encodeURIComponent(who()));
    questions = data.questions;
  } catch (e) { questions = []; }
  const body = document.createDocumentFragment();
  for (const row of questions) {
    const tr = document.createElement("tr");
    for (const v of [row.text, row.status, row.author,
                     (row.gating ? "관문" : "지표판") + (row.expects_empty ? " · 빈 결과" : ""),
                     row.candidates, row.settled, row.conflicted, row.unmarked]) {
      tr.appendChild(el("td", v));
    }
    const cell = document.createElement("td");
    if (row.promotable) {
      const promote = el("button", "올린다");
      promote.addEventListener("click", async () => {
        try {
          await post(PREFIX + "/api/questions/" + row.question_id + "/promote", { by: who() });
          await loadQuestions();
        } catch (e) { alert(e.message); }
      });
      cell.appendChild(promote);
    }
    tr.appendChild(cell);
    body.appendChild(tr);
  }
  if (!questions.length) body.appendChild(el("tr", "아직 질문이 없다"));
  $("q-rows").replaceChildren(body);
  fillQuestionPickers();
}

function fillQuestionPickers() {
  for (const [id, keep] of [["j-question", "질문을 고른다"], ["add-question", "이 항목을 담을 질문"]]) {
    const pick = $(id);
    const chosen = pick.value;
    pick.replaceChildren(el("option", keep));
    pick.firstChild.value = "";
    for (const row of questions) {
      if (row.status === "retired") continue;
      const option = el("option", row.text.slice(0, 60));
      option.value = row.question_id;
      pick.appendChild(option);
    }
    pick.value = chosen;
  }
}

$("q-save").addEventListener("click", async () => {
  $("q-msg").textContent = "";
  try {
    await post(PREFIX + "/api/questions", {
      text: $("q-text").value,
      intent: $("q-intent").value,
      author: who(),
      gating: $("q-gating").checked,
      expects_empty: $("q-empty").checked,
    });
    $("q-text").value = ""; $("q-intent").value = "";
    $("q-msg").textContent = "초안으로 저장했다 — 다른 사람이 올려 준다.";
    $("q-msg").className = "ok";
    await loadQuestions();
  } catch (e) { $("q-msg").textContent = e.message; $("q-msg").className = "warn"; }
});

// --- 판정 ---

$("j-question").addEventListener("change", judgeView);
$("j-propose").addEventListener("click", async () => {
  const id = $("j-question").value;
  if (!id) return;
  $("j-msg").textContent = "원본 원장을 훑는 중...";
  try {
    const result = await post(PREFIX + "/api/questions/" + id + "/propose");
    $("j-msg").textContent = "후보 " + result.added + "건을 담았다.";
    await judgeView();
  } catch (e) { $("j-msg").textContent = e.message; }
});

async function judgeView() {
  const id = $("j-question").value;
  if (!id) { $("j-cards").replaceChildren(); return; }
  let data;
  try { data = await get(PREFIX + "/api/questions/" + id); }
  catch (e) { $("j-cards").replaceChildren(el("p", e.message)); return; }
  const cards = document.createDocumentFragment();
  for (const candidate of data.candidates) {
    cards.appendChild(judgeCard(id, candidate, data));
  }
  if (!data.candidates.length) {
    cards.appendChild(el("p", "후보가 없다 — 기계 후보를 담거나, 항목 목록에서 직접 담는다."))
      .className = "mut";
  }
  $("j-cards").replaceChildren(cards);
}

function judgeCard(questionId, candidate, data) {
  const card = el("div");
  card.className = "card";
  card.appendChild(el("div", candidate.title));
  card.appendChild(el("div", candidate.source + " · " + candidate.item_id + " · " +
    ({ settled: "확정", conflicted: "충돌", unmarked: "미표시" })[candidate.state])).className = "mut";
  for (const judgement of candidate.judgements) {
    card.appendChild(el("div", judgement.judged_by + " → " + judgement.value + " : " +
      judgement.rationale)).className = "mut";
  }
  const vals = el("div");
  vals.className = "vals";
  let chosen = null;
  for (const value of data.scale_values) {
    const button = el("button", value + (data.positive_values.includes(value) ? " (적합)" : ""));
    button.addEventListener("click", () => {
      chosen = value;
      vals.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === button));
    });
    vals.appendChild(button);
  }
  card.appendChild(vals);
  const why = el("textarea");
  why.placeholder = "왜 그렇게 판정했는가 (필수)";
  why.maxLength = 500;
  card.appendChild(why);
  const bar = el("div");
  bar.className = "bar";
  const save = el("button", "저장");
  const msg = el("span");
  msg.className = "mut";
  save.addEventListener("click", async () => {
    if (!chosen) { msg.textContent = "값을 고른다."; return; }
    try {
      await post(PREFIX + "/api/questions/" + questionId + "/judgements", {
        item_id: candidate.item_id, value: chosen, rationale: why.value, judged_by: who(),
      });
      await judgeView();
    } catch (e) { msg.textContent = e.message; }
  });
  bar.appendChild(save);
  bar.appendChild(msg);
  card.appendChild(bar);
  return card;
}

// --- 데이터 보기 ---

function query() {
  const p = new URLSearchParams({ page: String(page), page_size: $("size").value });
  for (const [id, key] of [["source","source"],["category","category"],
                           ["period","period_status"],["keyword","keyword"]]) {
    const v = $(id).value.trim();
    if (v) p.set(key, v);
  }
  return p;
}

async function load() {
  $("rows").replaceChildren(el("tr", "불러오는 중..."));
  let data;
  try { data = await get("/activities?" + query()); }
  catch (e) { $("rows").replaceChildren(el("tr", "실패: " + e.message)); return; }
  $("count").textContent = "전체 " + data.total + "건";
  $("page").textContent = page + "쪽";
  const body = document.createDocumentFragment();
  for (const item of data.items) {
    const tr = document.createElement("tr");
    tr.className = "pick";
    const org = (item.organization && item.organization.name) || "";
    const period = [item.period_start, item.period_end].filter(Boolean).join(" ~ ")
      || item.raw_period_text || item.period_status || "";
    for (const v of [item.title, item.source, item.category, org, period,
                     (item.last_seen_at || "").slice(0, 10)]) {
      tr.appendChild(el("td", v));
    }
    tr.addEventListener("click", () => pick(item));
    body.appendChild(tr);
  }
  if (!data.items.length) body.appendChild(el("tr", "없다"));
  $("rows").replaceChildren(body);
  fillCategories(data.items);
}

// 유형 목록을 내놓는 공개 경로가 없다. 목록에 **실제로 나온 값**으로 채운다 — 없는 유형을
// 고르게 하는 것보다 정직하고, 새 유형이 들어오면 저절로 보인다.
function fillCategories(items) {
  const pick = $("category");
  const seen = new Set([...pick.options].map((o) => o.value));
  for (const name of [...new Set(items.map((i) => i.category).filter(Boolean))].sort()) {
    if (seen.has(name)) continue;
    pick.appendChild(el("option", name));
    seen.add(name);
  }
}

function pick(item) {
  picked = item;
  $("item-none").hidden = true; $("item-body").hidden = false;
  $("ver-none").hidden = true; $("ver-body").hidden = false;
  $("item-title").textContent = item.title || "(제목 없음)";
  $("add-msg").textContent = "";
  const rows = [
    ["소스", item.source], ["소스 식별자", item.source_native_id], ["유형", item.category],
    ["기관", (item.organization && item.organization.name) || ""],
    ["기간", [item.period_start, item.period_end].filter(Boolean).join(" ~ ")],
    ["기간 원문", item.raw_period_text], ["상태", item.period_status],
    ["지역", (item.regions || []).join(", ")],
    ["혜택", (item.benefits || []).map((b) => b.amount || b.type || "").join(", ")],
    ["요약", item.summary], ["원문", item.detail_url],
    ["처음 수집", item.first_collected_at], ["마지막 확인", item.last_seen_at],
    ["정제 판", item.refinement_version], ["품질 지적", (item.quality_issues || []).join(", ")],
  ];
  const grid = document.createDocumentFragment();
  for (const [k, v] of rows) {
    if (v === undefined || v === null || v === "") continue;
    grid.appendChild(el("dt", k));
    grid.appendChild(el("dd", v));
  }
  $("item-grid").replaceChildren(grid);
  raw(item); versions(item);
  tab("item");
}

$("add-candidate").addEventListener("click", async () => {
  const questionId = $("add-question").value;
  if (!picked || !questionId) { $("add-msg").textContent = "질문을 고른다."; return; }
  try {
    await post(PREFIX + "/api/questions/" + questionId + "/candidates", {
      item_id: picked.source + ":" + picked.source_native_id,
      title: picked.title || "",
      source: picked.source || "",
      by: who(),
    });
    $("add-msg").textContent = "담았다 — 판정 탭에서 매긴다.";
    $("add-msg").className = "ok";
  } catch (e) { $("add-msg").textContent = e.message; $("add-msg").className = "warn"; }
});

async function raw(item) {
  $("item-raw").textContent = "불러오는 중...";
  try {
    const doc = await get("/raw/" + item.source + "/" +
      encodeURIComponent(item.source_native_id));
    $("item-raw").textContent = JSON.stringify(doc, null, 2);
  } catch (e) { $("item-raw").textContent = "원본을 읽지 못했다: " + e.message; }
}

async function versions(item) {
  $("ver-head").textContent = item.source + " / " + item.source_native_id;
  $("ver-rows").replaceChildren(el("tr", "불러오는 중..."));
  let data;
  try {
    data = await get("/raw/" + item.source + "/" +
      encodeURIComponent(item.source_native_id) + "/versions");
  } catch (e) { $("ver-rows").replaceChildren(el("tr", "실패: " + e.message)); return; }
  const list = data.versions || [];
  const body = document.createDocumentFragment();
  for (const v of list) {
    const tr = document.createElement("tr");
    tr.appendChild(el("td", v.version));
    tr.appendChild(el("td", v.superseded_at || ""));
    const cell = document.createElement("td");
    cell.appendChild(el("pre", JSON.stringify(v, null, 2)));
    tr.appendChild(cell);
    body.appendChild(tr);
  }
  if (!list.length) body.appendChild(el("tr", "바뀐 적이 없다(판 하나)"));
  $("ver-rows").replaceChildren(body);
}

async function sources() {
  $("src-rows").replaceChildren(el("tr", "불러오는 중..."));
  let data;
  try { data = await get(PREFIX + "/dashboard/sources"); }
  catch (e) { $("src-rows").replaceChildren(el("tr", "실패: " + e.message)); return; }
  const list = data.sources || [];
  const body = document.createDocumentFragment();
  const names = new Set();
  for (const s of list) {
    names.add(s.source);
    const tr = document.createElement("tr");
    tr.appendChild(el("td", s.source));
    tr.appendChild(el("td", s.enabled ? "예" : "아니오"));
    for (const v of [s.raw_count, s.common_count]) {
      const n = el("td", v); n.className = "num"; tr.appendChild(n);
    }
    tr.appendChild(el("td", (s.last_collected_at || "").slice(0, 16)));
    tr.appendChild(el("td", s.last_crawl_job_status || ""));
    body.appendChild(tr);
  }
  $("src-rows").replaceChildren(body);
  const pick = $("source");
  if (pick.options.length <= 1) {
    for (const name of [...names].sort()) pick.appendChild(el("option", name));
  }
}

$("go").addEventListener("click", () => { page = 1; load(); });
$("keyword").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { page = 1; load(); } });
$("prev").addEventListener("click", () => { if (page > 1) { page -= 1; load(); } });
$("next").addEventListener("click", () => { page += 1; load(); });
for (const id of ["source", "category", "period", "size"]) {
  $(id).addEventListener("change", () => { page = 1; load(); });
}
$("who").addEventListener("change", () => { remember(); home(); });

(async () => {
  try { $("who").value = localStorage.getItem("workbench-who") || ""; } catch (e) { /* 없어도 돈다 */ }
  await sources();
  await load();
  await home();
})();
</script>
</body>
</html>
"""


def render_page(*, prefix: str) -> str:
    """작업대 화면 한 장.

    접두사를 **서버가 박아 넣는다** — 화면이 자기 경로를 추측하면 nginx 설정이 바뀔 때 조용히
    깨진다. 접두사의 단일 출처는 컨테이너 목록이다.
    """
    return _TEMPLATE.replace("__PREFIX__", json.dumps(prefix))
