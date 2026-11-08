"""
판정 화면의 HTML — 빌드 단계도 외부 CDN도 없는 한 장짜리 페이지.

역할/범위: 키보드로 척도의 값(지금은 O/X)을 매기고 사유를 적는 화면 하나를 문자열로 만든다. 값
버튼은 **하드코딩하지 않고** 활성 척도 선언(`active_scale().values`)에서 그린다 — 선언을 두는
이유가 척도를 바꿀 때 화면과 코드를 고치지 않게 하려는 것이기 때문이다. 서버가 그 값을 페이지
안 `SCALE` 상수로 한 번 박아 넣고, 스크립트는 그것만 읽는다.

지표를 이 화면에서 계산하지 않는다: 지표가 화면과 회차 두 곳에서 계산되면 숫자가 어긋나기
시작한다. 지표는 사람이 누르는 회차가 계산한다.

사용자가 쓴 글(제목·사유·이름)은 전부 `textContent`로만 넣는다 — 판정자가 쓴 사유가 다른 사람의
브라우저에서 스크립트로 실행되면, 인증 없이 열린 화면이 곧 공격 통로가 된다.
"""

from __future__ import annotations

import json

from src.shared.config.judgement_scales import Scale

_TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>정답집 판정</title>
<style>
  :root { --bg:#fafafa; --fg:#1a1a1a; --mut:#666; --line:#d8d8d8; --acc:#1d4ed8; --warn:#b45309; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#161616; --fg:#eee; --mut:#9a9a9a; --line:#333; --acc:#6ea0ff; --warn:#f0a040; }
  }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }
  main { max-width:860px; margin:0 auto; padding:16px; }
  h1 { font-size:18px; margin:0 0 8px; }
  .bar { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:12px; }
  .warn { color:var(--warn); font-size:13px; }
  .mut { color:var(--mut); font-size:13px; }
  input, textarea, select, button { font:inherit; color:inherit; background:transparent;
    border:1px solid var(--line); border-radius:6px; padding:6px 10px; }
  textarea { width:100%; box-sizing:border-box; min-height:84px; }
  button { cursor:pointer; }
  button.on { border-color:var(--acc); outline:2px solid var(--acc); }
  .card { border:1px solid var(--line); border-radius:8px; padding:12px; margin:12px 0; }
  .card.conflicted { border-color:var(--warn); }
  .hist { margin:8px 0 0; padding-left:18px; font-size:13px; }
  .vals { display:flex; gap:8px; margin:10px 0; }
  .vals button { min-width:64px; font-weight:600; }
  #msg { min-height:1.4em; }
</style>
</head>
<body>
<main>
  <h1>정답집 판정</h1>
  <p class="warn">이 화면은 인증이 없다. 주소를 아는 사람은 누구나 정답집에 쓸 수 있다.
  이름은 적는 대로 기록되며 검증되지 않는다.</p>
  <div class="bar">
    <label>이름 <input id="who" maxlength="100"></label>
    <label>질문 <select id="question"></select></label>
    <span class="mut" id="progress"></span>
  </div>
  <div id="qtext"></div>
  <div class="card" id="card">
    <div id="title"></div>
    <div class="mut" id="meta"></div>
    <ul class="hist" id="hist"></ul>
    <div class="vals" id="vals"></div>
    <textarea id="why" placeholder="왜 그렇게 판정했는가 (필수)"></textarea>
    <div class="bar">
      <button id="prev">이전</button><button id="next">다음</button>
      <button id="save">저장 (Ctrl+Enter)</button>
    </div>
    <div id="msg" class="mut"></div>
  </div>
  <p class="mut" id="help"></p>
</main>
<script>
const SCALE = __SCALE__;
const BASE = location.pathname.replace(/\\/$/, "") + "/api";
const $ = (id) => document.getElementById(id);
let detail = null, index = 0, picked = null;

function el(tag, text) { const e = document.createElement(tag); e.textContent = text; return e; }
function api(path, opts) {
  return fetch(BASE + path, opts).then(async (r) => {
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || ("HTTP " + r.status));
    return body;
  });
}
function remember(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
function recall(k) { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } }

function buildButtons() {
  SCALE.values.forEach((v) => {
    const b = el("button", v + (SCALE.positive.includes(v) ? " (적합)" : ""));
    b.dataset.value = v;
    b.addEventListener("click", () => pick(v));
    $("vals").appendChild(b);
  });
  $("help").textContent = "키: " + SCALE.values.join(" / ") + " = 값 선택, Ctrl+Enter = 저장, "
    + "← → = 이동(입력 칸에서는 Alt+← →). " + SCALE.description;
}
function pick(v) {
  picked = v;
  document.querySelectorAll("#vals button").forEach((b) => b.classList.toggle("on", b.dataset.value === v));
  $("why").focus();
}
async function loadQuestions() {
  const data = await api("/questions");
  const sel = $("question");
  sel.textContent = "";
  data.questions.forEach((q) => {
    const o = el("option", q.id + "  (확정 " + q.settled + " / 충돌 " + q.conflicted
      + " / 미표시 " + q.unmarked + ")");
    o.value = q.id;
    sel.appendChild(o);
  });
  const last = recall("judge.question");
  if (last && [...sel.options].some((o) => o.value === last)) sel.value = last;
  if (sel.value) await loadQuestion(sel.value);
  else $("card").hidden = true;
}
async function loadQuestion(id) {
  remember("judge.question", id);
  detail = await api("/questions/" + encodeURIComponent(id));
  index = Math.max(0, detail.candidates.findIndex((c) => c.state === "unmarked"));
  $("qtext").textContent = detail.text;
  render();
}
function render() {
  const c = detail && detail.candidates[index];
  $("card").hidden = !c;
  if (!c) { $("qtext").textContent = (detail ? detail.text + " — " : "") + "후보가 없다."; return; }
  $("progress").textContent = (index + 1) + " / " + detail.candidates.length;
  $("title").textContent = c.title || c.item_id;
  $("meta").textContent = c.source + " · " + c.item_id + " · " + c.state
    + (c.golden_label ? " · 정답집 표시 " + c.golden_label : "");
  $("card").classList.toggle("conflicted", c.state === "conflicted");
  const h = $("hist");
  h.textContent = "";
  c.judgements.forEach((j) => {
    h.appendChild(el("li", j.judged_by + " → " + j.value + " : " + j.rationale));
  });
  picked = null; $("why").value = ""; $("msg").textContent = "";
  document.querySelectorAll("#vals button").forEach((b) => b.classList.remove("on"));
}
function go(d) {
  if (!detail) return;
  index = Math.min(detail.candidates.length - 1, Math.max(0, index + d));
  render();
}
async function save() {
  const c = detail && detail.candidates[index];
  if (!c) return;
  const who = $("who").value.trim(), why = $("why").value.trim();
  if (!picked) { $("msg").textContent = "값을 먼저 고른다."; return; }
  if (!who) { $("msg").textContent = "이름을 적는다."; $("who").focus(); return; }
  if (!why) { $("msg").textContent = "사유를 적는다."; $("why").focus(); return; }
  remember("judge.who", who);
  try {
    await api("/judgements", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question_id: detail.id, item_id: c.item_id,
        value: picked, rationale: why, judged_by: who }),
    });
    const keep = index;
    await loadQuestion(detail.id);
    index = Math.min(detail.candidates.length - 1, keep + 1);
    render();
  } catch (e) { $("msg").textContent = "저장 실패: " + e.message; }
}
document.addEventListener("keydown", (e) => {
  const typing = ["TEXTAREA", "INPUT", "SELECT"].includes(document.activeElement.tagName);
  if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); save(); return; }
  if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); go(-1); return; }
  if (e.altKey && e.key === "ArrowRight") { e.preventDefault(); go(1); return; }
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "ArrowLeft") { go(-1); return; }
  if (e.key === "ArrowRight") { go(1); return; }
  const v = SCALE.values.find((x) => x.toLowerCase() === e.key.toLowerCase());
  if (v) { e.preventDefault(); pick(v); }
});
$("prev").addEventListener("click", () => go(-1));
$("next").addEventListener("click", () => go(1));
$("save").addEventListener("click", save);
$("question").addEventListener("change", (e) => loadQuestion(e.target.value));
$("who").value = recall("judge.who");
buildButtons();
loadQuestions().catch((e) => { $("msg").textContent = "불러오기 실패: " + e.message; });
</script>
</body>
</html>
"""


def render_page(scale: Scale) -> str:
    """척도 선언을 박아 넣은 페이지.

    `</`를 이스케이프하는 이유: 선언의 값이 `</script>`를 담으면 스크립트 블록이 거기서 끝난다.
    """
    declared = {
        "values": list(scale.values),
        "positive": [value for value in scale.values if value in scale.positive],
        "description": scale.description,
    }
    payload = json.dumps(declared, ensure_ascii=False).replace("</", "<\\/")
    return _TEMPLATE.replace("__SCALE__", payload)
