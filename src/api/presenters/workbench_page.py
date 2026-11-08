"""
작업대 화면의 HTML — 빌드 단계도 외부 CDN도 없는 한 장짜리 페이지.

역할/범위: 데이터 보기 네 종(항목 목록 · 상세와 원본 · 버전 이력 · 수집 현황)을 한 화면에서
훑게 만드는 문자열을 만든다. 데이터는 **브라우저가 공개 경로에서 직접** 가져온다 — 이유는
`src/api/routers/workbench.py` 머리말에 있다.

## 찾기 수단에 운영 검색(RAG)을 쓰지 않는다

필터·정렬·제목 낱말 일치만 둔다. 운영 검색으로 찾게 하면 **기계가 못 찾는 것은 사람도 보지
못해** 정답집이 기계의 한계를 그대로 복사한다(docs/evaluation-workbench-plan.md 4.3절).

## 들어온 글은 전부 textContent로 넣는다

공고의 제목·요약은 외부 사이트에서 온 값이다. 그것을 HTML로 끼우면 수집한 문서가 곧 공격
통로가 되고, 이 화면은 인증 없이 열려 있다.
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
  :root { --bg:#fafafa; --fg:#1a1a1a; --mut:#666; --line:#d8d8d8; --acc:#1d4ed8; --warn:#b45309; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#161616; --fg:#eee; --mut:#9a9a9a; --line:#333; --acc:#6ea0ff; --warn:#f0a040; }
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }
  main { max-width:1100px; margin:0 auto; padding:16px; }
  h1 { font-size:18px; margin:0 0 4px; }
  .mut { color:var(--mut); font-size:13px; }
  .warn { color:var(--warn); font-size:13px; }
  input, select, button { font:inherit; color:inherit; background:transparent;
    border:1px solid var(--line); border-radius:6px; padding:6px 10px; }
  button { cursor:pointer; }
  button.on { border-color:var(--acc); outline:2px solid var(--acc); }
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
</style>
</head>
<body>
<main>
  <h1>평가 작업대</h1>
  <p class="mut">쌓인 데이터를 보고 질문을 쓰고 정답을 매기는 자리.
    <span class="warn">인증이 없다 — 주소를 아는 누구나 쓸 수 있다.</span></p>

  <div class="tabs">
    <button data-tab="list" class="on">항목 목록</button>
    <button data-tab="item">상세와 원본</button>
    <button data-tab="versions">버전 이력</button>
    <button data-tab="sources">수집 현황</button>
  </div>

  <section id="list" class="panel on">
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
      <h2 id="item-title" style="font-size:16px;margin:0 0 8px"></h2>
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
const get = async (path) => {
  const r = await fetch(path, { headers: { accept: "application/json" } });
  if (!r.ok) throw new Error(path + " -> " + r.status);
  return r.json();
};

let page = 1, picked = null;

function tab(name) {
  document.querySelectorAll(".tabs button").forEach(
    (b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(
    (p) => p.classList.toggle("on", p.id === name));
}
document.querySelectorAll(".tabs button").forEach(
  (b) => b.addEventListener("click", () => tab(b.dataset.tab)));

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

function pick(item) {
  picked = item;
  $("item-none").hidden = true; $("item-body").hidden = false;
  $("ver-none").hidden = true; $("ver-body").hidden = false;
  $("item-title").textContent = item.title || "(제목 없음)";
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

(async () => {
  await sources();
  await load();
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
