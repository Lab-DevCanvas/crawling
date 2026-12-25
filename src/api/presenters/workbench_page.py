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
from html import escape
from typing import Final

from src.core.types.opportunity.enums import LEGACY_CATEGORY_TO_TYPE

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
    <button data-tab="rounds">조합 시험</button>
    <button data-tab="metrics">지표</button>
    <button data-tab="grid">골든셋 표</button>
    <button data-tab="runs">실험 돌리기</button>
  </div>

  <section id="home" class="panel on">
    <div class="score" id="score"></div>
    <h2>내가 올려 줄 차례</h2>
    <div class="cards" id="queue"></div>
  </section>

  <section id="questions" class="panel">
    <h2>질문 쓰기</h2>
    <p class="mut">질문은 사람이 쓴다. 기계가 만들면 우리가 수집하지 않는 영역이 질문이 되지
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
    <p class="mut">값을 고르고 <b>사유</b>를 적어 저장한다. 다른 사람이 다르게 매기면 덮어쓰지 않고
      충돌로 남는다 — 갈리는 항목은 질문이 모호하다는 신호다.</p>
    <div class="cards" id="j-cards"></div>
  </section>

  <section id="list" class="panel">
    <div class="bar">
      <select id="source"><option value="">소스 전체</option></select>
      <select id="category">__CATEGORIES__</select>
      <select id="period"><option value="">기간 전체</option>
        <option value="ongoing">진행중</option><option value="upcoming">예정</option>
        <option value="unknown">미상</option><option value="always_open">상시</option></select>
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

  <section id="runs" class="panel">
    <p class="mut">여기서 평가 회차를 <b>돌린다</b>. 돌릴 수 있는 것은 <b>평가 회차뿐</b>이다 —
      이 화면에는 인증이 없어서 어느 회차든 깨울 수 있게 두면 주소를 아는 누구나 전수 재색인과
      수집을 돌릴 수 있고, 그것은 이 화면이 하기로 한 일이 아니다.</p>
    <p class="mut"><b>질문마다 공급자 호출이 비용이다.</b> 한도를 적어 줄여 보는 길을 먼저 쓴다.
      돌린 결과는 <b>지표</b> 탭에서 본다.</p>
    <div id="run-state" class="warn"></div>
    <div class="cards" id="run-cards"></div>
  </section>

  <section id="grid" class="panel">
    <p class="mut">골든셋을 <b>표로 보고 고치는</b> 자리. 생성 파이프라인이 만든 행이라 틀린 것이
      섞여 있고, 사람이 할 일은 적합 여부를 처음부터 매기는 것이 아니라 <b>틀린 행을 고치는
      것</b>이다. 고치면 그 행은 <b>확인한 것으로</b> 센다 — 따로 누를 필요가 없다.</p>
    <p class="mut">고칠 것이 없으면 <b>확인</b>만 누른다. 문구를 고치면 그 질문에 매긴 판정의
      뜻이 함께 바뀌므로, 막지는 않지만 그 사실을 알고 고친다.</p>
    <div class="bar">
      <button id="g-export">엑셀로 내려받기</button>
      <label>고친 엑셀 올리기 <input id="g-file" type="file" accept=".xlsx"></label>
      <label>어느 장
        <select id="g-scope">
          <option value="questions">질문</option>
          <option value="labels">라벨</option>
        </select>
      </label>
      <label>올린 뒤 이어서
        <select id="g-then">
          <option value="">돌리지 않는다</option>
          <option value="evaluate_rag_suite">세 단계 이어서</option>
          <option value="gather_rag_evidence">RAG 검색 테스트</option>
          <option value="evaluate_pipelines">지표 측정·판정</option>
        </select>
      </label>
      <button id="g-upload">올린다</button>
      <span id="g-msg" class="mut"></span>
    </div>
    <table><thead><tr>
      <th>질문</th><th>의도</th><th>프로필</th><th>답변 가능성</th>
      <th>관문용</th><th>빈 결과</th><th class="num">근거</th><th class="num">사실</th>
      <th class="num">라벨</th><th>사람 확인</th><th></th>
    </tr></thead><tbody id="g-rows"></tbody></table>
    <h2>라벨</h2>
    <p class="mut">위 표에서 질문을 누르면 그 질문의 공고 라벨이 여기 보인다. 판정과 사유를
      고칠 수 있고, 고치면 출처가 <b>사람</b>이 되어 다음 생성 회차가 덮지 않는다.</p>
    <table><thead><tr>
      <th>공고</th><th>목적 적합성</th><th>자격 판정</th><th>사유</th>
      <th>원문 인용</th><th>부족한 것</th><th>사람 확인</th>
    </tr></thead><tbody id="g-label-rows"></tbody></table>
  </section>

  <section id="metrics" class="panel">
    <p class="mut">판정 회차에서 나온 지표. <b>여기서 돌리지는 않는다</b> — 질문마다 공급자
      호출이 비용이라 오케스트레이터에서 사람이 누르고, 이 화면은 쌓인 것을 견준다.</p>
    <p class="mut"><b>지표판</b>이라고 표시된 줄은 이 회차의 합격·불합격 판정에 쓰이지 않았다.
      기계가 만든 라벨에서 나온 숫자이고, 라벨을 만든 쪽이 채점의 기준이 되면 평가가 자기를
      채점한다 — 그래서 보이되 막지 않는다.</p>
    <div class="bar">
      <label>파이프라인
        <select id="m-pipeline">
          <option value="">전부</option>
          <option value="rag">rag</option>
          <option value="collection">collection</option>
          <option value="indexing">indexing</option>
          <option value="refinement">refinement</option>
        </select>
      </label>
    </div>
    <div id="metric-rounds"></div>
  </section>

  <section id="rounds" class="panel">
    <p class="mut">조합을 갈아끼워 돌린 회차. <b>여기서 돌리지는 않는다</b> — 질문마다 공급자
      호출이 비용이라 오케스트레이터에서 사람이 누르고, 이 화면은 쌓인 것을 견준다.</p>
    <p class="mut">지표 칸이 비어 있는 회차는 <b>기대 답이 붙은 질문이 없었다는 뜻</b>이고 0점이
      아니다. 라벨을 붙이는 동안 모든 조합이 나빠 보이지 않게 그 둘을 가른다.</p>
    <table><thead><tr>
      <th>돌린 시각</th><th>조합</th><th>묶음</th><th class="num">질문</th>
      <th>지표</th><th>주의</th>
    </tr></thead><tbody id="round-rows"></tbody></table>
  </section>
</main>
<script>
const PREFIX = __PREFIX__;
const $ = (id) => document.getElementById(id);
const el = (tag, text) => { const n = document.createElement(tag);
  if (text !== undefined && text !== null) n.textContent = String(text); return n; };
// 표 안의 안내는 **셀**이어야 한다. `<tr>`에 직접 글을 넣으면 첫 칸에 끼어 열 정렬 밖으로
// 나가고, 특히 실패 메시지가 눈에 띄지 않는다.
function row(text, span = 9) {
  const tr = document.createElement("tr");
  const cell = el("td", text);
  cell.colSpan = span;
  tr.appendChild(cell);
  return tr;
}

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
// PATCH를 따로 두는 이유: 표의 수정은 **셀 하나**를 보내는 일이라 POST로 보내면 "만든다"와
// "고친다"가 같은 모양이 된다 — 서버의 규칙이 다른 두 일을 한 동작으로 적으면, 나중에 한쪽만
// 막으려 할 때 둘 다 막힌다.
const patch = (path, payload) =>
  call(path, { method: "PATCH", body: JSON.stringify(payload || {}) });

// 상태의 영문 값은 저장소의 것이다. 화면에는 사람이 읽는 말로 적는다.
const STATUS = { draft: "초안", approved: "품질", retired: "폐기" };
const STATE = { settled: "확정", conflicted: "충돌", unmarked: "미표시" };

const who = () => $("who").value.trim();
function remember() {
  try { localStorage.setItem("workbench-who", who()); } catch (e) { /* 기억 못 해도 돈다 */ }
}

let page = 1, picked = null, questions = [], cursor = '', nextCursor = '';

function tab(name) {
  document.querySelectorAll(".tabs button").forEach(
    (b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(
    (p) => p.classList.toggle("on", p.id === name));
  if (name === "home") home();
  if (name === "questions") loadQuestions();
  if (name === "sources") sources();
  if (name === "rounds") loadRounds();
  if (name === "metrics") loadMetrics();
  if (name === "grid") loadGrid();
  if (name === "runs") loadRuns();
  // 판정 탭에서도 다시 읽는다. 그러지 않으면 상세 화면에서 담은 후보도, 팀원이 방금 올린
  // 질문도 이 화면에 영원히 나타나지 않는다 — "판정 탭에서 매긴다"는 안내가 거짓이 된다.
  if (name === "judge") loadQuestions().then(judgeView);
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
  let failure = "";
  try {
    const data = await get(PREFIX + "/api/questions?viewer=" + encodeURIComponent(who()));
    questions = data.questions;
  } catch (e) {
    // 실패를 "아직 질문이 없다"로 바꿔 말하면, 서버가 죽은 화면이 **할 일이 없는 화면**처럼
    // 보인다. 사람은 그 차이를 눈으로 구별할 수 없다.
    questions = [];
    failure = "질문 목록을 읽지 못했다: " + e.message;
  }
  const body = document.createDocumentFragment();
  for (const row of questions) {
    const tr = document.createElement("tr");
    for (const v of [row.text, STATUS[row.status] || row.status, row.author,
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
    if (row.status !== "retired") {
      // 의도는 **올라간 뒤에도** 고칠 수 있다(문구는 못 고친다). 고칠 길이 없으면 자리표시자를
      // 단 채 올라간 질문이 영영 모호한 채로 남는다.
      const intent = el("button", "의도");
      intent.title = "이 질문으로 무엇을 드러내려 하는가";
      intent.addEventListener("click", async () => {
        const next = prompt("의도를 적는다", row.intent || "");
        if (next === null) return;
        try {
          await post(PREFIX + "/api/questions/" + row.question_id + "/intent",
            { by: who(), intent: next });
          await loadQuestions();
        } catch (e) { alert(e.message); }
      });
      cell.appendChild(intent);
      const drop = el("button", "폐기");
      drop.title = "지표에서 뺀다 — 매긴 판정은 지우지 않는다";
      drop.addEventListener("click", async () => {
        const reason = prompt("왜 버리는가 (필수)", "");
        if (reason === null) return;
        try {
          await post(PREFIX + "/api/questions/" + row.question_id + "/retire",
            { by: who(), reason: reason });
          await loadQuestions();
        } catch (e) { alert(e.message); }
      });
      cell.appendChild(drop);
    }
    tr.appendChild(cell);
    body.appendChild(tr);
  }
  if (!questions.length) body.appendChild(row(failure || "아직 질문이 없다"));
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
$("m-pipeline").addEventListener("change", loadMetrics);
$("j-propose").addEventListener("click", async () => {
  const id = $("j-question").value;
  if (!id) { $("j-msg").textContent = "먼저 질문을 고른다."; return; }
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
    (STATE[candidate.state] || candidate.state))).className = "mut";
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
      // **이 카드만** 바꾼다. 전부 다시 그리면 다른 카드에 미리 적어 둔 사유가 날아간다 —
      // 서른 장을 훑으며 적는 일이 이 화면의 보통 쓰임이다.
      const fresh = await get(PREFIX + "/api/questions/" + questionId);
      const updated = fresh.candidates.find((c) => c.item_id === candidate.item_id);
      if (updated) card.replaceWith(judgeCard(questionId, updated, fresh));
    } catch (e) { msg.textContent = e.message; }
  });
  bar.appendChild(save);
  bar.appendChild(msg);
  card.appendChild(bar);
  return card;
}

// --- 데이터 보기 ---

// 낱말이 있으면 **다른 경로**를 쓴다. 목록 경로(`/activities`)는 낱말을 받지 않고 조용히
// 버려서, 치고 눌러도 거르지 않은 목록이 그대로 돌아온다 — 화면이 거짓말을 하는 자리였다.
// 찾기 경로(`/activities/search`)는 낱말과 유형은 받지만 소스·기간은 받지 않으므로, 낱말을
// 치는 동안에는 그 둘을 끈다(끄는 사실을 화면에도 적는다).
function searching() {
  return $("keyword").value.trim() !== "";
}

function query() {
  const size = $("size").value;
  if (searching()) {
    const p = new URLSearchParams({ query: $("keyword").value.trim(), limit: size });
    const category = $("category").value.trim();
    if (category) p.set("category", category);
    // 품질이 낮아 내려간 공고도 본다 — 정제가 무엇을 놓쳤는지 보는 것이 이 화면의 목적이다.
    p.set("include_unpublished", "true");
    if (cursor) p.set("cursor", cursor);
    return p;
  }
  const p = new URLSearchParams({ page: String(page), page_size: size });
  p.set("include_unpublished", "true");
  for (const [id, key] of [["source", "source"], ["category", "category"],
                           ["period", "period_status"]]) {
    const v = $(id).value.trim();
    if (v) p.set(key, v);
  }
  return p;
}

async function load() {
  $("rows").replaceChildren(row("불러오는 중..."));
  const byWord = searching();
  let data;
  try { data = await get((byWord ? "/activities/search?" : "/activities?") + query()); }
  catch (e) { $("rows").replaceChildren(row("실패: " + e.message)); return; }
  // 찾기 경로는 전체 건수를 세지 않는다(커서 방식) — 없는 수를 지어내지 않고 그 사실을 적는다.
  $("count").textContent = byWord
    ? "낱말로 찾는 중 — 소스·기간 필터는 적용되지 않는다"
    : "전체 " + data.total + "건";
  $("page").textContent = byWord ? "" : page + "쪽";
  nextCursor = byWord ? (data.next_cursor || "") : "";
  for (const id of ["source", "period"]) $(id).disabled = byWord;
  $("prev").disabled = byWord ? !cursor : page <= 1;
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
  if (!data.items.length) body.appendChild(row("없다"));
  $("rows").replaceChildren(body);
  $("next").disabled = byWord ? !nextCursor : data.items.length === 0;
  fillCategories(data.items);
}

// 유형 선택지는 **서버가 선언에서 박아 넣는다**(위 `<select id="category">`).
//
// 전에는 지금 쪽에 나온 값으로 채웠는데, 목록이 최근 수집순이라 **그날 들어온 유형만** 선택지가
// 됐다 — 원장에 1,800건 넘게 있는 공모전을 고를 수 없는 날이 생긴다. 쌓인 데이터를 보는 것이
// 이 화면의 목적이므로, 그것은 목적을 거스르는 동작이었다.
//
// 그래도 **처음 보는 값은 덧붙인다.** 선언에 없는 유형이 데이터에 생기면 그 사실이 보여야 한다.
function fillCategories(items) {
  const pick = $("category");
  const seen = new Set([...pick.options].map((o) => o.value));
  for (const name of [...new Set(items.map((i) => i.category).filter(Boolean))].sort()) {
    if (seen.has(name)) continue;
    const option = el("option", name + " (선언에 없는 값)");
    option.value = name;
    pick.appendChild(option);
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
  if (!picked) { $("add-msg").textContent = "먼저 목록에서 항목을 고른다."; return; }
  if (!questionId) { $("add-msg").textContent = "담을 질문을 고른다."; return; }
  try {
    await post(PREFIX + "/api/questions/" + questionId + "/candidates", {
      item_id: picked.source + ":" + picked.source_native_id,
      // 수집된 제목은 외부 사이트에서 온 값이라 서버의 상한을 넘을 수 있다. 넘으면 그
      // 항목은 영원히 담기지 못하므로 여기서 줄인다 — 후보의 제목은 **보이기 위한 것**이다.
      title: (picked.title || "").slice(0, 500),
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
  $("ver-rows").replaceChildren(row("불러오는 중...", 3));
  let data;
  try {
    data = await get("/raw/" + item.source + "/" +
      encodeURIComponent(item.source_native_id) + "/versions");
  } catch (e) { $("ver-rows").replaceChildren(row("실패: " + e.message, 3)); return; }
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
  if (!list.length) body.appendChild(row("바뀐 적이 없다(판 하나)", 3));
  $("ver-rows").replaceChildren(body);
}

async function loadRounds() {
  $("round-rows").replaceChildren(row("불러오는 중...", 6));
  let data;
  // 작업대 자신의 경로다 — 운영 API가 아니라 이 앱이 답한다(이 기록은 공개 스펙에 없다).
  try { data = await get(PREFIX + "/api/variant-rounds?limit=20"); }
  catch (e) { $("round-rows").replaceChildren(row("실패: " + e.message, 6)); return; }
  const list = data.rounds || [];
  if (!list.length) {
    $("round-rows").replaceChildren(
      row("아직 회차가 없다 — 오케스트레이터의 조합 시험 DAG를 눌러 돌린다.", 6));
    return;
  }
  const body = document.createDocumentFragment();
  for (const r of list) {
    const tr = document.createElement("tr");
    tr.appendChild(el("td", (r.created_at || "").replace("T", " ").slice(0, 16)));
    tr.appendChild(el("td", (r.variants || []).join(", ")));
    tr.appendChild(el("td", r.dataset || ""));
    const n = el("td", r.questions); n.className = "num"; tr.appendChild(n);
    // 지표가 없는 회차를 **0으로 보여 주지 않는다.** 0은 "쟀는데 못 맞혔다"이고, 빈 것은
    // "잴 기준이 없었다"다 — 그 둘을 섞으면 라벨 없는 묶음으로 돌린 회차가 최악으로 보인다.
    tr.appendChild(el("td", r.scored ? summarizeScores(r.scores) : "지표 없음(라벨 없는 묶음)"));
    tr.appendChild(el("td", r.problem || ""));
    body.appendChild(tr);
  }
  $("round-rows").replaceChildren(body);
}

function summarizeScores(scores) {
  // 조합마다 한 줄로 줄인다. 표 안에서 여러 줄을 그리면 열 정렬이 깨진다.
  return Object.entries(scores || {}).map(
    ([name, v]) => name + " " + v.found + "/" + v.expected_total
      + (v.empty_expected ? " (빈 답 " + v.correctly_empty + "/" + v.empty_expected + ")" : "")
      + (v.ndcg != null ? " 순위 " + v.ndcg.toFixed(2) : "")
  ).join(" · ");
}

// --- 골든셋 표 ---
//
// 그리드 라이브러리를 동봉하지 않고 직접 그린다. 이 화면에는 **인증이 없고** 그 프로세스가
// 운영 비밀값 전체를 들고 돈다 — 읽지 않은 서드파티 코드를 그 자리에서 내려주지 않는다.
// 나중에 라이브러리로 갈아끼울 수 있게, 그리는 일을 아래 네 함수 안에만 둔다.

let gridRows = [];
let gridPicked = "";

function editableCell(value, onCommit) {
  // 입력칸(`<input>`)이 아니라 `contenteditable`을 쓰는 이유: 입력칸은 글자 수에 따라 열 너비를
  // 흔들고, 행이 수백 개일 때 그 흔들림이 비교를 어렵게 한다.
  const cell = document.createElement("td");
  cell.contentEditable = "true";
  cell.textContent = value || "";
  const before = value || "";
  cell.addEventListener("keydown", (e) => {
    // Enter는 줄바꿈이 아니라 확정이다 — 표 안에서 줄바꿈을 허용하면 행 높이가 뛴다.
    if (e.key === "Enter") { e.preventDefault(); cell.blur(); }
    // Escape는 되돌린다. 잘못 누른 글자가 저장되는 것을 막는 유일한 길이다.
    if (e.key === "Escape") { cell.textContent = before; cell.blur(); }
  });
  cell.addEventListener("blur", () => {
    const now = cell.textContent.trim();
    if (now === before.trim()) return;
    onCommit(now, cell);
  });
  return cell;
}

function choiceCell(value, options, onCommit) {
  const cell = document.createElement("td");
  const select = document.createElement("select");
  for (const option of options) {
    const node = el("option", option);
    node.value = option;
    select.appendChild(node);
  }
  select.value = value;
  select.addEventListener("change", () => onCommit(select.value, cell));
  cell.appendChild(select);
  return cell;
}

function flagCell(value, onCommit) {
  const cell = document.createElement("td");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = !!value;
  box.addEventListener("change", () => onCommit(box.checked, cell));
  cell.appendChild(box);
  return cell;
}

async function saveQuestion(questionId, changes, cell) {
  if (!who()) {
    $("g-msg").textContent = "이름을 먼저 적는다 — 누가 보았는지가 진도의 분자다.";
    return;
  }
  try {
    const saved = await patch(
      PREFIX + "/api/grid/questions/" + encodeURIComponent(questionId),
      { by: who(), changes });
    // 저장된 값으로 행을 갈아 끼운다. 화면의 값을 그대로 두면 서버가 다듬은 값(공백 정리 등)과
    // 어긋나고, 다음 수정이 그 어긋난 값을 바탕으로 간다.
    gridRows = gridRows.map((one) => (one.question_id === questionId ? saved : one));
    drawGrid();
    $("g-msg").textContent = "저장했다 — " + saved.verified_by + " 확인";
  } catch (e) {
    $("g-msg").textContent = "거절: " + e.message;
    if (cell) cell.style.outline = "2px solid #c00";
  }
}

async function saveLabel(questionId, itemId, changes) {
  if (!who()) { $("g-msg").textContent = "이름을 먼저 적는다."; return; }
  try {
    await patch(PREFIX + "/api/grid/labels",
      { by: who(), question_id: questionId, item_id: itemId, changes });
    $("g-msg").textContent = "라벨을 저장했다 — 출처가 사람이 되어 다음 회차가 덮지 않는다.";
    await loadLabels(questionId);
  } catch (e) {
    $("g-msg").textContent = "거절: " + e.message;
  }
}

async function confirmQuestion(questionId) {
  if (!who()) { $("g-msg").textContent = "이름을 먼저 적는다."; return; }
  try {
    const saved = await post(
      PREFIX + "/api/grid/questions/" + encodeURIComponent(questionId) + "/confirm",
      { by: who() });
    gridRows = gridRows.map((one) => (one.question_id === questionId ? saved : one));
    drawGrid();
    $("g-msg").textContent = "확인했다 — 고칠 것이 없다는 뜻으로 적었다.";
  } catch (e) {
    $("g-msg").textContent = "거절: " + e.message;
  }
}

function drawGrid() {
  const body = document.createDocumentFragment();
  for (const one of gridRows) {
    const tr = document.createElement("tr");
    const id = one.question_id;
    tr.appendChild(editableCell(one.text, (v, c) => saveQuestion(id, { text: v }, c)));
    tr.appendChild(editableCell(one.intent, (v, c) => saveQuestion(id, { intent: v }, c)));
    tr.appendChild(el("td", one.profile_id));
    tr.appendChild(choiceCell(one.answerability,
      ["answerable", "partial", "unanswerable"],
      (v, c) => saveQuestion(id, { answerability: v }, c)));
    tr.appendChild(flagCell(one.gating, (v, c) => saveQuestion(id, { gating: v }, c)));
    tr.appendChild(flagCell(one.expects_empty,
      (v, c) => saveQuestion(id, { expects_empty: v }, c)));
    // 분모 수를 보인다. 0이면 그 질문은 포함률·정답률 지표의 표본에서 빠지고, 그 사실이
    // 보이지 않으면 사람이 표본 수를 품질로 읽는다.
    for (const count of [one.required_evidence, one.required_facts]) {
      const cell = el("td", count);
      cell.className = count ? "num" : "num warn";
      tr.appendChild(cell);
    }
    const labels = el("td", one.labels_verified + "/" + one.labels);
    labels.className = "num";
    tr.appendChild(labels);
    tr.appendChild(el("td", one.verified_by || "—"));
    const action = document.createElement("td");
    const button = el("button", "확인");
    button.addEventListener("click", (e) => { e.stopPropagation(); confirmQuestion(id); });
    action.appendChild(button);
    tr.appendChild(action);
    tr.addEventListener("click", () => loadLabels(id));
    if (id === gridPicked) tr.className = "on";
    body.appendChild(tr);
  }
  if (!gridRows.length) {
    body.appendChild(row("아직 골든셋이 없다 — build_golden_set DAG를 눌러 만든다.", 11));
  }
  $("g-rows").replaceChildren(body);
}

async function loadGrid() {
  $("g-rows").replaceChildren(row("불러오는 중...", 11));
  try {
    gridRows = (await get(PREFIX + "/api/grid/questions")).rows || [];
  } catch (e) {
    $("g-rows").replaceChildren(row("실패: " + e.message, 11));
    return;
  }
  drawGrid();
}

async function loadLabels(questionId) {
  gridPicked = questionId;
  drawGrid();
  $("g-label-rows").replaceChildren(row("불러오는 중...", 7));
  let data;
  try {
    data = await get(PREFIX + "/api/grid/labels?question_id=" + encodeURIComponent(questionId));
  } catch (e) {
    $("g-label-rows").replaceChildren(row("실패: " + e.message, 7));
    return;
  }
  const list = data.rows || [];
  if (!list.length) {
    $("g-label-rows").replaceChildren(row(
      "이 질문에는 라벨이 없다 — 그러면 서비스 품질 지표의 카드가 전부 확인 필요로 남는다.", 7));
    return;
  }
  const body = document.createDocumentFragment();
  for (const label of list) {
    const tr = document.createElement("tr");
    tr.appendChild(el("td", label.item_id));
    tr.appendChild(choiceCell(label.purpose_match, ["match", "mismatch", "unknown"],
      (v) => saveLabel(questionId, label.item_id, { purpose_match: v })));
    tr.appendChild(choiceCell(label.eligibility, ["met", "unmet", "unknown"],
      (v) => saveLabel(questionId, label.item_id, { eligibility: v })));
    tr.appendChild(editableCell(label.reason,
      (v) => saveLabel(questionId, label.item_id, { reason: v })));
    tr.appendChild(el("td", (label.quotes || []).join(" / ")));
    // 원문 탓과 프로필 탓을 가려 보인다 — 섞으면 무엇을 더 수집하고 무엇을 사용자에게 물어야
    // 하는지 알 수 없다(티켓이 요구한 구별이다).
    const missing = [];
    if ((label.missing_in_source || []).length) {
      missing.push("원문: " + label.missing_in_source.join(", "));
    }
    if ((label.missing_in_profile || []).length) {
      missing.push("프로필: " + label.missing_in_profile.join(", "));
    }
    tr.appendChild(el("td", missing.join(" · ")));
    tr.appendChild(el("td", label.verified_by || "—"));
    body.appendChild(tr);
  }
  $("g-label-rows").replaceChildren(body);
}

$("g-export").addEventListener("click", () => {
  // 내려받기는 `fetch`로 하지 않는다 — 바이트를 자바스크립트로 받아 다시 저장하게 하면 파일
  // 이름과 유형을 화면이 다시 정해야 하고, 그 값이 서버의 머리글과 갈린다.
  window.location = PREFIX + "/api/grid/export.xlsx";
});

$("g-upload").addEventListener("click", async () => {
  const file = $("g-file").files[0];
  if (!who()) { $("g-msg").textContent = "이름을 먼저 적는다."; return; }
  if (!file) { $("g-msg").textContent = "올릴 파일을 고른다."; return; }
  const form = new FormData();
  form.append("by", who());
  form.append("scope", $("g-scope").value);
  form.append("then_run", $("g-then").value);
  form.append("upload", file);
  $("g-msg").textContent = "올리는 중...";
  try {
    // 여기만 `call()`을 쓰지 않는다 — 그 함수는 JSON 머리글을 붙이고, 그러면 폼 전송의 경계
    // 문자열이 붙지 않아 서버가 파일을 찾지 못한다.
    const response = await fetch(PREFIX + "/api/grid/import", { method: "POST", body: form });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error((data && (data.detail || data.title)) || response.status);
    }
    // 바뀌지 않은 행도 확인으로 세어진다 — 그 행을 내보내고 다시 올린 사람은 본 사람이고,
    // 그 사실이 진도의 분자다.
    let said = data.applied + "행을 반영했다(바뀌지 않은 행도 확인으로 센다).";
    // 깨우지 못한 것을 **되읽기 실패로 보이지 않는다** — 그렇게 보이면 사람이 같은 파일을
    // 다시 올리고, 그 되읽기가 행마다 저장소에 다시 쓴다.
    if (data.triggered_run) said += " 이어서 " + data.triggered_dag + " 회차를 돌렸다: " + data.triggered_run;
    if (data.trigger_problem) said += " (반영은 끝났고 회차만 못 깨웠다: " + data.trigger_problem + ")";
    $("g-msg").textContent = said;
    await loadGrid();
  } catch (e) {
    $("g-msg").textContent = "거절: " + e.message;
  }
});

// --- 실험 돌리기 ---
//
// 값의 뜻은 각 DAG의 머리말이 소유한다. 여기서는 **선언이 말한 열만** 그려서, 회차를 하나 더할
// 때 화면을 고치지 않아도 되게 한다 — 선언에 열을 더하면 칸이 저절로 생긴다.

//: 열 이름 → 화면이 그릴 입력의 모양. 모르는 열은 글자 칸으로 그린다(선언이 먼저 늘어나도
//: 화면이 막히지 않게).
const RUN_FIELDS = {
  limit: { kind: "number", label: "앞에서 몇 개만 (0이면 전부)" },
  candidates: { kind: "number", label: "질문당 후보 상한" },
  questions_only: { kind: "flag", label: "질문만 담는다 (공급자 호출 0)" },
  dry_run: { kind: "flag", label: "담지 않고 무엇을 할지만 본다" },
  gating_only: { kind: "flag", label: "관문용 질문만" },
  budget: { kind: "flag", label: "예산 경로 (비용이 든다)" },
  variant: { kind: "text", label: "조합 이름 (비우면 그 기계의 기본값)" },
  variants: { kind: "list", label: "조합 이름들 (쉼표로)" },
  stages: { kind: "list", label: "단계 (golden, evidence, judge)" },
  pipelines: { kind: "list", label: "파이프라인 (비우면 전부)" },
  dataset: { kind: "text", label: "질문 묶음 이름" },
};

function runField(name) {
  const spec = RUN_FIELDS[name] || { kind: "text", label: name };
  const wrap = document.createElement("label");
  wrap.appendChild(el("span", spec.label + " "));
  const input = document.createElement("input");
  if (spec.kind === "flag") {
    input.type = "checkbox";
  } else if (spec.kind === "number") {
    input.type = "number";
    input.min = "0";
    input.value = "0";
  } else {
    input.type = "text";
  }
  input.dataset.field = name;
  input.dataset.kind = spec.kind;
  wrap.appendChild(input);
  return wrap;
}

function runConf(card) {
  const conf = {};
  for (const input of card.querySelectorAll("input[data-field]")) {
    const name = input.dataset.field;
    const kind = input.dataset.kind;
    if (kind === "flag") {
      conf[name] = input.checked;
    } else if (kind === "number") {
      conf[name] = Number(input.value || 0);
    } else if (kind === "list") {
      // 빈 칸을 **빈 목록으로** 보낸다. 빈 글자 하나가 담긴 목록을 보내면 그 회차가 "이름 없는
      // 조합"을 돌리려 하고, 배선이 그것을 거절한다.
      const parts = (input.value || "").split(",").map((s) => s.trim()).filter(Boolean);
      conf[name] = parts;
    } else if ((input.value || "").trim()) {
      conf[name] = input.value.trim();
    }
  }
  return conf;
}

async function loadRuns() {
  const host = $("run-cards");
  host.replaceChildren(el("p", "불러오는 중..."));
  let data;
  try {
    data = await get(PREFIX + "/api/runs");
  } catch (e) {
    host.replaceChildren(el("p", "실패: " + e.message));
    return;
  }
  // 끼우지 못했어도 목록은 그린다 — 무엇을 돌릴 수 있는지는 설정과 무관한 사실이고, 감추면
  // 사람이 오케스트레이터 화면에서 무엇을 찾아야 하는지 모른다.
  $("run-state").textContent = data.available ? "" : "지금은 여기서 돌릴 수 없다: " + data.reason;
  const frag = document.createDocumentFragment();
  for (const dag of data.dags || []) {
    const card = document.createElement("div");
    card.className = "card";
    card.appendChild(el("h3", dag.label + " (" + dag.dag_id + ")"));
    card.appendChild(el("p", dag.why));
    const form = document.createElement("div");
    form.className = "bar";
    for (const name of dag.params || []) form.appendChild(runField(name));
    card.appendChild(form);
    const button = el("button", "돌린다");
    button.disabled = !data.available;
    const said = el("span", "");
    said.className = "mut";
    button.addEventListener("click", async () => {
      button.disabled = true;
      said.textContent = "깨우는 중...";
      try {
        const run = await post(PREFIX + "/api/runs", { dag_id: dag.dag_id, conf: runConf(card) });
        // 실제로 넘긴 값을 그대로 보인다. 보이지 않으면 사람이 한도를 줄여 돌렸다고 믿는데
        // 그 열이 버려진 상태를 알 수 없고, 호출이 비용인 회차에서 그 오해는 바로 돈이다.
        said.textContent = "돌렸다: " + run.run_id + " / 넘긴 값 " + JSON.stringify(run.conf);
      } catch (e) {
        said.textContent = "거절: " + e.message;
      } finally {
        button.disabled = !data.available;
      }
    });
    card.appendChild(button);
    card.appendChild(said);
    frag.appendChild(card);
  }
  host.replaceChildren(frag);
}

// --- 지표 ---
//
// 회차 하나를 카드로 그린다. 표 하나에 전부 넣지 않는 이유: 지표가 스물셋이고 회차마다
// 판정·사유·정답집 상태가 붙어, 한 표로 만들면 열이 서른 개가 되어 아무도 읽지 않는다.

const AXES = [
  ["근거·사실·주장", /evidence_coverage|required_fact|unverifiable_claim/],
  ["근거·사실·주장", /unfounded_assertion|unnecessary_withholding/],
  ["시간", /latency/],
  ["서비스 품질", /top_fit|unavailable_exposure|unverified_shown|card_field_error/],
  ["식별자·인용", /recall_at_k|precision_at_k|unjudged_at_k|empty_result/],
  ["식별자·인용", /citation_integrity|correct_answer_loss|candidate_attrition/],
];

function axisOf(name) {
  for (const [label, matches] of AXES) if (matches.test(name)) return label;
  return "그 밖";
}

function metricTable(readings) {
  const table = document.createElement("table");
  const head = document.createElement("thead");
  const hr = document.createElement("tr");
  for (const label of ["지표", "값", "표본", "판정에 쓰임", "설명"]) hr.appendChild(el("th", label));
  head.appendChild(hr); table.appendChild(head);
  const body = document.createElement("tbody");
  // 축으로 묶어 그린다 — 티켓이 요구한 세 축이 한눈에 갈려야 한다.
  const grouped = {};
  for (const r of readings) (grouped[axisOf(r.name)] ||= []).push(r);
  for (const axis of Object.keys(grouped)) {
    const header = document.createElement("tr");
    const cell = el("td", axis); cell.colSpan = 5; cell.className = "mut";
    header.appendChild(cell); body.appendChild(header);
    for (const r of grouped[axis]) {
      const tr = document.createElement("tr");
      tr.appendChild(el("td", r.name));
      // 표본이 0이면 **값을 보여 주지 않는다.** 0은 "쟀는데 0이었다"로 읽히지만 표본 0은
      // "재지 못했다"다 — 그 둘을 섞으면 계측이 빠진 회차가 가장 나쁜 회차로 보인다.
      const value = el("td", r.sample_size ? String(Number(r.value.toFixed(4))) : "재지 못했다");
      value.className = "num"; tr.appendChild(value);
      const size = el("td", r.sample_size); size.className = "num"; tr.appendChild(size);
      tr.appendChild(el("td", r.gating ? "예" : "지표판"));
      tr.appendChild(el("td", summarizeDetail(r.detail)));
      body.appendChild(tr);
    }
  }
  table.appendChild(body);
  return table;
}

function summarizeDetail(detail) {
  // 설명은 중첩된 표라 그대로 찍으면 한 칸이 화면을 넘긴다. 깊이 하나만 펼친다.
  return Object.entries(detail || {})
    .filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => k + "=" + (typeof v === "object" ? JSON.stringify(v).slice(0, 120) : v))
    .join(" · ");
}

async function loadMetrics() {
  const host = $("metric-rounds");
  host.replaceChildren(el("p", "불러오는 중..."));
  const pipeline = $("m-pipeline").value;
  let data;
  try { data = await get(PREFIX + "/api/metric-rounds?limit=10&pipeline=" + encodeURIComponent(pipeline)); }
  catch (e) { host.replaceChildren(el("p", "실패: " + e.message)); return; }
  const list = data.rounds || [];
  if (!list.length) {
    host.replaceChildren(el("p",
      "아직 판정 회차가 없다 — 오케스트레이터에서 evaluate_rag_suite 또는 evaluate_pipelines를 눌러 돌린다."));
    return;
  }
  const frag = document.createDocumentFragment();
  for (const r of list) {
    const card = document.createElement("div");
    card.className = "card";
    const title = el("h3", (r.created_at || "").replace("T", " ").slice(0, 16)
      + " · " + r.pipeline + (r.variant ? " · " + r.variant : "")
      + " · " + r.status + (r.budget_enabled ? " · 예산 경로" : ""));
    card.appendChild(title);
    const stamp = r.golden_set || {};
    if (stamp.questions !== undefined) {
      // 어느 정답집으로 쟀는지를 함께 보인다 — 적지 않으면 월요일의 정답집으로 만든 기준선과
      // 금요일의 회차가 비교되고, 그 차이가 코드 탓으로 읽힌다.
      card.appendChild(el("p", "정답집: 질문 " + stamp.questions + "건 (관문용 "
        + (stamp.gating_questions ?? "?") + ", 판정된 항목 " + (stamp.judged_items ?? "?") + ")"));
    }
    card.appendChild(el("p", "커밋 " + (r.commit || "unknown")));
    for (const line of r.failures || []) {
      const p = el("p", "실패: " + line); p.className = "warn"; card.appendChild(p);
    }
    for (const line of (r.warnings || []).slice(0, 8)) {
      const p = el("p", "경고: " + line); p.className = "mut"; card.appendChild(p);
    }
    card.appendChild(metricTable(r.readings || []));
    frag.appendChild(card);
  }
  host.replaceChildren(frag);
}

async function sources() {
  $("src-rows").replaceChildren(row("불러오는 중...", 6));
  let data;
  try { data = await get(PREFIX + "/dashboard/sources"); }
  catch (e) { $("src-rows").replaceChildren(row("실패: " + e.message, 6)); return; }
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

$("go").addEventListener("click", () => { page = 1; cursor = ""; load(); });
$("keyword").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { page = 1; cursor = ""; load(); } });
$("prev").addEventListener("click", () => {
  // 커서 방식에는 뒤로 가는 수단이 없다. 낱말을 찾는 동안에는 처음으로 돌아간다 — 있지도 않은
  // 이전 쪽을 보여 주는 척하지 않는다.
  if (searching()) { cursor = ""; load(); return; }
  if (page > 1) { page -= 1; load(); }
});
$("next").addEventListener("click", () => {
  if (searching()) { if (nextCursor) { cursor = nextCursor; load(); } return; }
  page += 1; load();
});
for (const id of ["source", "category", "period", "size"]) {
  $(id).addEventListener("change", () => { page = 1; cursor = ""; load(); });
}
$("who").addEventListener("change", () => { remember(); home(); });

(async () => {
  try { $("who").value = localStorage.getItem("workbench-who") || ""; } catch (e) { /* 없어도 돈다 */ }
  // 진행도를 **먼저** 그린다. 목록은 만 건이 넘어 몇 초가 걸리고, 그 사이 첫 화면이 비어
  // 있으면 처음 들어온 사람은 고장으로 읽는다.
  await home();
  await sources();
  await load();
})();
</script>
</body>
</html>
"""


#: 유형 값의 한국어 이름. **보여 주기 위한 것**이고, 값 자체의 단일 출처는 도메인 선언이다
#: (`LEGACY_CATEGORY_TO_TYPE`). 여기에 없는 값은 값 그대로 보인다 — 선언에 유형이 더해졌는데
#: 이름을 빠뜨린 상태는 `tests/unit/test_workbench.py`가 막는다.
CATEGORY_LABELS: Final[dict[str, str]] = {
    "contest": "공모전",
    "activity": "대외활동",
    "job": "채용",
    "internship": "인턴",
    "scholarship": "장학금",
    "youth-policy": "청년정책",
    "housing": "주택·주거",
    "startup-support": "창업지원",
}


def _category_options() -> str:
    """유형 선택지. **선언에서** 만든다.

    목록에 나온 값으로 채우면 그날 수집된 유형만 고를 수 있다 — 쌓인 데이터를 보는 것이 이
    화면의 목적인데 그 목적을 거스른다.
    """
    options = ['<option value="">유형 전체</option>']
    for value in sorted(LEGACY_CATEGORY_TO_TYPE):
        label = CATEGORY_LABELS.get(value, value)
        options.append(f'<option value="{escape(value, quote=True)}">{escape(label)}</option>')
    return "".join(options)


def render_page(*, prefix: str) -> str:
    """작업대 화면 한 장.

    접두사를 **서버가 박아 넣는다** — 화면이 자기 경로를 추측하면 nginx 설정이 바뀔 때 조용히
    깨진다. 접두사의 단일 출처는 컨테이너 목록이다. 유형 선택지도 같은 이유로 서버가 넣는다.
    """
    return _TEMPLATE.replace("__PREFIX__", json.dumps(prefix)).replace(
        "__CATEGORIES__", _category_options()
    )
