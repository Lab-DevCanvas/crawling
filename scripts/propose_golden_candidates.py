"""RAG 정답집 후보를 원본 원장에서 훑어 제안한다 — 사람은 O/X만 표시하면 되게 한다.

역할/범위: `pipelines/evaluation_questions.toml`의 질문마다 `raw_<source>` 컬렉션을 어휘로 훑어
후보 항목을 `pipelines/golden/_candidates/` 아래 `rag.toml` 한 파일에 쓴다. 판정은 하지 않는다 — 모든
행이 `label = "unjudged"`이고, 사람이 행을 골라 `pipelines/golden/rag.toml`로 옮겨 표시한다.
설계는 `docs/evaluation-design.md` 3절이 소유한다.

## 이 스크립트에서 가장 중요한 규칙: 후보를 현재 검색 색인에서 뽑지 않는다

색인이 돌려주는 것에서 후보를 뽑으면 풀에는 **시스템이 이미 찾아내는 것만** 들어간다. 그러면
재현율이 1 근처에서 시작해 올라갈 수 없고, 시스템이 못 찾는 항목은 후보가 된 적이 없으니
**구조적으로 보이지 않는다.** 이 저장소의 진단 기록에 같은 누락이 세 번 적히고도 어떤 숫자도
그것을 잡지 못한 것이 그 사례다. 그래서 색인을 거치지 않는 원본 원장을 어휘로 훑는다 — 색인
단계에서 생긴 손실도 같은 자리에서 드러난다. 검색 서비스·임베딩·색인 컬렉션을 이 파일에서
불러오지 않는 것도 같은 이유다.

## 용어 추출은 일부러 단순하다

공백으로 나누고, 끝의 조사를 떼고, 불용어를 버리고, 2자 이상만 남긴다. AI도 형태소 분석기도
쓰지 않는다 — 런타임 이미지는 `requirements.txt`만 설치하므로 새 의존성은 "로컬에선 되는데
운영에서 import가 깨지는" 상태가 된다. 그리고 결정적이어야 사람이 결과를 예측하고 검토할 수
있다. 이 단계가 사람이 가장 먼저 눈으로 확인할 부분이라 `--dry-run`은 DB 없이 용어만 출력한다.

## 읽기 전용

Mongo에는 어느 컬렉션에도 쓰지 않는다. 출력은 파일 하나다.

실행법:
    python scripts/propose_golden_candidates.py --dry-run       # 용어만 확인(DB 불필요)
    python scripts/propose_golden_candidates.py --limit 50      # 후보 파일 생성

필요 환경변수: `MONGODB_URI`, `MONGODB_DB_NAME`(Settings 경유, `--dry-run`에서는 불필요).
출력: 후보 폴더 아래 `rag.toml` 하나(`--output`으로 바꿀 수 있다). 질문마다 하나가 아니라
한 파일에 모은 이유: 사람이 한 파일을 열어 질문별로 훑으며 `rag.toml`과 같은 모양의 블록을 그대로
옮기면 되고, 폴더에 파일이 질문 수만큼 쌓여 어느 것이 최신인지 흐려지는 일이 없다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.collectors.registry import SOURCE_REGISTRY  # noqa: E402
from src.shared.config import get_settings  # noqa: E402

DEFAULT_QUESTIONS: Final = CRAWLING_ROOT / "pipelines" / "evaluation_questions.toml"
DEFAULT_OUTPUT: Final = CRAWLING_ROOT / "pipelines" / "golden" / "_candidates" / "rag.toml"

#: 후보 수 상한의 기본값. 상한이 있는 이유: 후보는 사람이 **전부** 봐야 하는데, 상한 없는 훑기는
#: 흔한 낱말 하나로 수천 건을 내놓고 아무도 표시하지 않는 더미가 된다. 표시되지 않은 후보는
#: 미판정으로 남아 덮개만 깎는다.
DEFAULT_LIMIT: Final = 50

#: 훑을 텍스트 필드. 소스마다 필드 이름이 달라 합집합을 쓴다 — 없는 필드는 그냥 맞지 않는다.
#: 본문이 긴 필드까지 넣는 이유: 제목에 없고 본문에만 있는 항목이 색인 단계에서 가장 쉽게
#: 사라지는 부류라, 제목만 훑으면 바로 그 손실이 가려진다.
TEXT_FIELDS: Final = (
    "title",
    "summary",
    "organization",
    "department",
    "host",
    "company",
    "keyword",
    "description",
    "detail_text",
    "service_content",
    "support_content",
    "target_detail",
    "selection_criteria",
)

#: 끝에서 떼는 조사. 긴 것부터 시도한다("이나"가 "나"보다 먼저). 조사를 떼는 이유:
#: 원문에는 "청약"으로 적혀 있는데 질문의 "청약이나"를 그대로 찾으면 맞는 항목이 훑기에서
#: 빠진다. 떼고 남은 말이 2자 미만이면 떼지 않는다 — 짧은 낱말의 뿌리를 지우지 않으려는 것.
PARTICLES: Final = (
    "에서",
    "에게",
    "으로",
    "부터",
    "까지",
    "이나",
    "이랑",
    "에",
    "의",
    "로",
    "도",
    "만",
    "과",
    "와",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "나",
)

#: 버리는 낱말. 부류별로 이유가 다르다.
STOPWORDS: Final = frozenset(
    {
        # 요청 동사·어미: 질문의 말투이지 찾는 대상이 아니다. 거의 모든 질문에 있어 항목을 가르지 못한다.
        "알려줘",
        "찾아줘",
        "보여줘",
        "있어",
        "있는",
        "있는데",
        "싶은데",
        "있나",
        "지원할",
        "참가할",
        # 의존 명사: 내용이 없다.
        "수",
        "것",
        "거",
        # 범용 명사: 이 서비스의 항목은 전부 공고라 모든 항목에 맞는다 — 후보를 좁히지 못하고 상한만 채운다.
        "공고",
        "모집",
        "관련",
        "정책",
    }
)

_TRAILING_PUNCT: Final = re.compile(r"[?!.,;:\"'()\[\]]+$")
_LEADING_PUNCT: Final = re.compile(r"^[\"'(\[]+")
_ASCII_WORD: Final = re.compile(r"^[A-Za-z0-9]+$")
_MIN_TERM_LENGTH: Final = 2


def extract_terms(text: str) -> list[str]:
    """질문에서 훑을 용어를 뽑는다. 순서를 지키고 중복은 첫 번째만 남긴다."""
    terms: list[str] = []
    for raw in text.split():
        token = _LEADING_PUNCT.sub("", _TRAILING_PUNCT.sub("", raw))
        token = _strip_particle(token)
        if len(token) < _MIN_TERM_LENGTH or token in STOPWORDS or token in terms:
            continue
        terms.append(token)
    return terms


def _strip_particle(token: str) -> str:
    for particle in PARTICLES:
        if token.endswith(particle) and len(token) - len(particle) >= _MIN_TERM_LENGTH:
            return token[: -len(particle)]
    return token


def _pattern(term: str) -> str:
    # 영문 약어("IT")는 다른 낱말 안에서도 맞아 후보를 쓰레기로 채운다 — 영숫자 경계를 둔다.
    # 한글은 조사가 붙은 형태로 원문에 있으므로 경계를 두지 않는다.
    escaped = re.escape(term)
    if _ASCII_WORD.match(term):
        return rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    return escaped


@dataclass(frozen=True)
class Candidate:
    id: str
    source: str
    title: str
    matched: int


@dataclass
class QuestionCandidates:
    id: str
    text: str
    expects_empty: bool
    terms: list[str]
    candidates: list[Candidate] = field(default_factory=list)


def sweep(db: Any, terms: Sequence[str], limit: int) -> list[Candidate]:
    """모든 `raw_<source>`를 어휘로 훑는다. 조회는 읽기뿐이고 필요한 필드만 가져온다."""
    if not terms:
        return []
    regexes = [re.compile(_pattern(term), re.IGNORECASE) for term in terms]
    query = {
        "$or": [
            {field_name: {"$regex": _pattern(term), "$options": "i"}}
            for field_name in TEXT_FIELDS
            for term in terms
        ]
    }
    projection = {"_id": 0, "source_native_id": 1, **dict.fromkeys(TEXT_FIELDS, 1)}
    found: list[Candidate] = []
    for source in sorted(SOURCE_REGISTRY):
        # 소스마다 상한까지만 가져온다 — 한 소스가 전부 가져가도 메모리가 상한으로 묶인다.
        for doc in db[f"raw_{source}"].find(query, projection).limit(limit):
            native_id = doc.get("source_native_id")
            if native_id is None:
                continue
            haystack = " ".join(str(doc.get(name) or "") for name in TEXT_FIELDS)
            matched = sum(1 for regex in regexes if regex.search(haystack))
            found.append(
                Candidate(
                    # 소스를 접두해 소스 사이의 id 충돌을 막는다 — 정답집 로더는 한 질문 안의
                    # 중복 id를 거절한다. 버전 꼬리표는 붙이지 않는다: 원본이 갱신되어도
                    # 정답이 같은 항목에 붙어 있어야 한다.
                    id=f"{source}:{native_id}",
                    source=source,
                    title=str(doc.get("title") or ""),
                    matched=matched,
                )
            )
    # 더 많은 용어에 맞는 후보를 앞에 둔다. 상한에서 잘릴 때 잘리는 쪽이 약한 후보여야 한다.
    found.sort(key=lambda c: (-c.matched, c.source, c.id))
    return found[:limit]


def load_questions(path: Path) -> list[dict[str, Any]]:
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("questions", [])
    return [e for e in entries if e.get("id") and e.get("text")]


def _quote(value: str) -> str:
    # JSON 문자열은 TOML 기본 문자열의 부분집합이다 — 이스케이프를 직접 짜지 않는다.
    return json.dumps(value, ensure_ascii=False)


def render(results: Sequence[QuestionCandidates]) -> str:
    lines = [
        "# 기계가 낸 정답집 후보다. **정답집이 아니다.**",
        "#",
        "# 사람이 행을 골라 `pipelines/golden/rag.toml`의 해당 질문 아래로 옮기고 label을",
        '# "O" 또는 "X"로 표시하기 전까지는 어떤 지표도 이것을 근거로 삼을 수 없다.',
        '# 모든 행이 label = "unjudged"인 이유: 이 파일이 실수로 지표 선언에 연결되어도 가짜',
        "# 정답이 되지 않고 미판정으로 세어지게 하려는 것이다.",
        "#",
        "# 후보는 현재 검색 색인이 아니라 원본 원장(raw_<source>)을 어휘로 훑어 얻었다.",
        "# 근거는 `docs/evaluation-design.md` 3절. 다시 만들면 이 파일은 덮어써진다.",
    ]
    for result in results:
        lines += [
            "",
            f"# 훑은 용어: {', '.join(result.terms) if result.terms else '(없음)'}",
            "[[questions]]",
            f"id = {_quote(result.id)}",
            f"text = {_quote(result.text)}",
        ]
        if result.expects_empty:
            lines.append("expects_empty = true")
        for candidate in result.candidates:
            lines += [
                "[[questions.items]]",
                f"id = {_quote(candidate.id)}",
                f"source = {_quote(candidate.source)}",
                f"title = {_quote(candidate.title)}",
                'label = "unjudged"',
            ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, *, db: Any = None) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description="RAG 정답집 후보를 원본 원장에서 제안한다.")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="용어만 출력하고 아무것도 쓰지 않는다. DB에 연결하지 않는다.",
    )
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit은 1 이상이어야 한다")

    results = [
        QuestionCandidates(
            id=str(q["id"]),
            text=str(q["text"]),
            expects_empty=bool(q.get("expects_empty", False)),
            terms=extract_terms(str(q["text"])),
        )
        for q in load_questions(args.questions)
    ]

    if args.dry_run:
        # 용어 추출이 사람이 먼저 검토할 부분이라 DB 없이 볼 수 있어야 한다.
        for result in results:
            print(f"{result.id}: {', '.join(result.terms) if result.terms else '(no terms)'}")
        print(f"dry-run: would write {len(results)} questions to {args.output}")
        return 0

    if db is None:
        from pymongo import MongoClient

        settings = get_settings()
        client: MongoClient = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=8000)
        db = client[settings.mongodb_db_name]
    for result in results:
        result.candidates = sweep(db, result.terms, args.limit)
        print(f"{result.id}: {len(result.candidates)} candidates")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(results), encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
