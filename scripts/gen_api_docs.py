"""
`openapi.json`(저장소 루트)으로부터 사람이 읽기 좋은 API 문서(`docs/api-reference.md`)를 생성한다.

역할/범위: 손으로 API 목록 문서를 유지보수하지 않기 위한 자동 생성 스크립트다. 이 스크립트는
`openapi.json` "파일"만 읽는다(app을 직접 import하지 않는다) — 실제 코드가 만드는 스펙과
`openapi.json`이 어긋나지 않는지는 `tests/unit/test_openapi_spec.py`가 별도로 검증하므로, 이
스크립트는 항상 "커밋된 스펙 파일 기준"으로 문서를 만드는 역할만 한다.

실행법:
    cd <저장소 루트>
    python scripts/gen_openapi_spec.py   # openapi.json을 먼저 최신화
    python scripts/gen_api_docs.py       # 그 파일로부터 docs/api-reference.md 재생성

출력: <repo root>/docs/api-reference.md — 생성 파일 상단에 "AUTO-GENERATED, 손으로 고치지 않음"
경고를 포함한다(src/shared/generated/raw_source_enum.py와 동일한 관례).
"""

import json
import sys
from pathlib import Path
from typing import Any

# Windows 기본 콘솔 코드페이지(cp949/gbk 등)에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

OPENAPI_SPEC_PATH = CRAWLING_ROOT / "openapi.json"
API_DOCS_PATH = CRAWLING_ROOT / "docs" / "api-reference.md"

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def _resolve_ref(spec: dict, ref: str) -> dict:
    # "#/components/schemas/ActivityRead" 형태만 지원(이 프로젝트 스펙 범위 안에서 충분)
    parts = ref.lstrip("#/").split("/")
    node: Any = spec
    for part in parts:
        node = node[part]
    return node


def _schema_summary(spec: dict, schema: dict | None) -> str:
    if not schema:
        return "-"
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return f"[`{name}`](#{name.lower()})"
    if schema.get("type") == "array":
        items = schema.get("items", {})
        return f"array of {_schema_summary(spec, items)}"
    if "anyOf" in schema:
        # 예: POST /crawl-jobs의 422처럼 한 상태코드가 서로 다른 바디 형태 중 하나일 수 있는 경우
        # (src/api/routers/crawl_jobs.py의 _TRIGGER_CRAWL_RESPONSES 참고). anyOf를 못 알아보면
        # 그냥 "any"로 뭉개져 어떤 스키마들인지 문서에서 사라진다.
        return " 또는 ".join(_schema_summary(spec, s) for s in schema["anyOf"])
    return f"`{schema.get('type', 'any')}`"


def _params_table(spec: dict, params: list[dict]) -> str:
    if not params:
        return ""
    lines = ["| 이름 | 위치 | 필수 | 타입 | 설명 |", "|---|---|---|---|---|"]
    for p in params:
        schema = p.get("schema", {})
        lines.append(
            f"| `{p['name']}` | {p['in']} | {'예' if p.get('required') else '아니오'} "
            f"| {_schema_summary(spec, schema)} | {p.get('description', '') or '-'} |"
        )
    return "\n".join(lines) + "\n"


def _request_body_summary(spec: dict, operation: dict) -> str:
    body = operation.get("requestBody")
    if not body:
        return ""
    content = body.get("content", {}).get("application/json", {})
    schema = content.get("schema")
    return f"**요청 바디**: {_schema_summary(spec, schema)}\n"


def _responses_table(spec: dict, operation: dict) -> str:
    responses = operation.get("responses", {})
    lines = ["| 상태 코드 | 응답 |", "|---|---|"]
    for status_code, resp in sorted(responses.items()):
        content = resp.get("content", {}).get("application/json", {})
        schema = content.get("schema")
        lines.append(f"| {status_code} | {_schema_summary(spec, schema)} |")
    return "\n".join(lines) + "\n"


def _schema_fields_table(spec: dict, schema: dict) -> str:
    props = schema.get("properties", {})
    if not props:
        return "_필드 없음_\n"
    required = set(schema.get("required", []))
    lines = ["| 필드 | 타입 | 필수 | 설명 |", "|---|---|---|---|"]
    for name, prop in props.items():
        lines.append(
            f"| `{name}` | {_schema_summary(spec, prop)} | {'예' if name in required else '아니오'} "
            f"| {prop.get('description', '') or '-'} |"
        )
    return "\n".join(lines) + "\n"


def render_markdown(spec: dict) -> str:
    info = spec.get("info", {})
    lines: list[str] = []
    lines.append(f"# {info.get('title', 'API')} — API 레퍼런스\n")
    lines.append(
        "> **이 문서는 자동 생성됩니다.** `openapi.json`(저장소 루트)으로부터 "
        "`scripts/gen_api_docs.py`가 만든 파일이다 — 손으로 고치지 않는다. 코드가 바뀌면 "
        "`python scripts/gen_openapi_spec.py && python scripts/gen_api_docs.py`로 재생성한다"
        "(`tests/unit/test_openapi_spec.py`가 `openapi.json`과 실제 코드의 드리프트를 감지한다).\n"
    )
    lines.append(f"버전: `{info.get('version', '-')}`\n")

    lines.append("## 엔드포인트\n")
    paths: dict = spec.get("paths", {})
    for path in sorted(paths):
        for method in HTTP_METHODS:
            operation = paths[path].get(method)
            if operation is None:
                continue
            tags = ", ".join(operation.get("tags", []))
            summary = operation.get("summary") or operation.get("operationId", "")
            lines.append(f"### `{method.upper()} {path}`\n")
            if tags:
                lines.append(f"태그: {tags}\n")
            if operation.get("description"):
                lines.append(f"{operation['description']}\n")
            elif summary:
                lines.append(f"{summary}\n")

            params_table = _params_table(spec, operation.get("parameters", []))
            if params_table:
                lines.append("**파라미터**\n")
                lines.append(params_table)

            body_summary = _request_body_summary(spec, operation)
            if body_summary:
                lines.append(body_summary)

            lines.append("**응답**\n")
            lines.append(_responses_table(spec, operation))

    lines.append("## 스키마\n")
    schemas: dict = spec.get("components", {}).get("schemas", {})
    for name in sorted(schemas):
        lines.append(f"### `{name}`\n")
        lines.append(_schema_fields_table(spec, schemas[name]))

    return "\n".join(lines) + "\n"


def main() -> None:
    if not OPENAPI_SPEC_PATH.exists():
        raise SystemExit(
            f"{OPENAPI_SPEC_PATH}가 없다 — 먼저 `python scripts/gen_openapi_spec.py`를 실행하라."
        )
    spec = json.loads(OPENAPI_SPEC_PATH.read_text(encoding="utf-8"))
    markdown = render_markdown(spec)
    API_DOCS_PATH.write_text(markdown, encoding="utf-8")
    print(f"[gen_api_docs] {API_DOCS_PATH} 재생성 완료")


if __name__ == "__main__":
    main()
