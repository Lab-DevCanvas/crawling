"""
SOURCE_REGISTRY — 소스 하나를 등록하는 유일한 지점.

역할/범위: 신규 collector를 추가할 때 예전에는 `RAW_ID_FIELDS`(raw_repository.py),
`SOURCE_NORMALIZERS`(`src/core/services/collection/schema_mapping.py`), `RAW_DTO_MAP`
(`src/core/types/persistence/raw/__init__.py`) 세 곳에 각각 등록해야 한다
— 한 곳을 빠뜨려도 예외 없이 조용히 기능이 누락되는 문제가 있었다(`logs/migration.md` 아키텍처
감사 이력 참고). 이 파일이 그 세 가지(원본 고유 ID 필드, 정규화 함수, raw dataclass)를
`SourceSpec` 하나로 묶어 `SOURCE_REGISTRY`에 등록하는 단일 지점이다.

기존 이름(`RAW_ID_FIELDS`, `RAW_DTO_MAP`)은 이 레지스트리에서 파생된 하위호환 별칭으로 계속
제공한다 — 기존 코드/문서가 그 이름을 참조해도 깨지지 않는다.

`RawSource`(FastAPI 경로 파라미터 Enum)는 이 레지스트리 키에서 코드젠으로 생성한다
(`scripts/gen_source_enum.py` → `src/shared/generated/raw_source_enum.py`) — 동적으로
파생하면서도 IDE/타입체커가 읽을 수 있게 실제 파일로 명시한다. 레지스트리를 고치면
`python scripts/gen_source_enum.py`로 다시 생성해야 하며, 재생성을 깜빡하면
`tests/unit/test_generated_source_enum.py`가 실패한다.
"""

from collections.abc import Callable
from dataclasses import dataclass

from src.core.services.collection.schema_mapping import SOURCE_NORMALIZERS
from src.core.types.persistence.raw import RAW_DTO_MAP

# 각 collector 원본 아이템에서 "이 사이트 안에서의 고유 ID"를 뽑아내는 필드명.
# 필드가 없거나(None) 그 필드에 값이 없는 소스는 title+detail_url 해시로 폴백한다
# (RawRepository._native_id() 참고).
_NATIVE_ID_FIELDS: dict[str, str | None] = {
    "bokjiro": "service_id",
    "youthcenter": "policy_id",
    "linkareer": "activity_id",
    "allcon": "contest_id",
    "campuspick": "contest_id",
    "data_go_kr": None,
    "saramin": "source_job_id",
    "jobkorea": "source_job_id",
    "linkareer_activity": "activity_id",
    "campuspick_activity": "activity_id",
    "allforyoung": "post_id",
}

# dedup 키 규칙: 원본에 안정적인 고유 ID가 있으면 그 필드를 쓰고(`_NATIVE_ID_FIELDS`), 없는
# 소스는 title+detail_url 내용 해시를 쓴다(RawRepository._native_id()). 내용 해시를 쓰는 소스는
# 여기에 이름을 적는 것까지가 그 규칙의 일부다 — `native_id_field`가 비어 있다는 사실만으로는
# "원본에 ID가 없다"와 "신규 collector를 추가하며 필드 등록을 빠뜨렸다"를 구분할 수 없기 때문이다.
# tests/unit/test_raw_dto_registry.py가 여기 없는데 native_id_field가 비어 있는 소스를 발견하면
# 실패해, 등록 누락이 조용히 해시 dedup으로 넘어가지 않게 한다.
CONTENT_HASH_DEDUP_SOURCES: frozenset[str] = frozenset(
    {
        "data_go_kr",  # 주최기관마다 상세 페이지가 달라 원본에 공통 ID 필드가 없다
    }
)


@dataclass(frozen=True)
class SourceSpec:
    name: str
    native_id_field: str | None  # RawRepository dedup 키(없으면 해시 폴백)
    dto: type  # src/core/types/persistence/raw/<source>.py의 dataclass
    normalizer: Callable[[dict], dict] | None  # common_activities 매핑 함수(없으면 raw에만 적재)


def _build_registry() -> dict[str, SourceSpec]:
    sources = set(_NATIVE_ID_FIELDS) | set(RAW_DTO_MAP) | set(SOURCE_NORMALIZERS)
    registry = {}
    for name in sources:
        if name not in RAW_DTO_MAP:
            # 어느 한 축(원본 ID 필드 또는 normalizer)에만 등록하고 DTO 작성을 빠뜨린 경우 —
            # import 시점에 바로 여기서 에러를 내서, 이 파일을 import하는 아무 코드에서나
            # 설명 없는 KeyError로 터지는 대신 "무엇이 빠졌는지"를 바로 알 수 있게 한다.
            raise ValueError(
                f"'{name}'이(가) _NATIVE_ID_FIELDS 또는 SOURCE_NORMALIZERS에는 등록됐지만 "
                f"RAW_DTO_MAP(src/core/types/persistence/raw/__init__.py)에는 없다 — "
                f"src/core/types/persistence/raw/{name}.py의 DTO를 RAW_DTO_MAP에 등록했는지 확인하라."
            )
        registry[name] = SourceSpec(
            name=name,
            native_id_field=_NATIVE_ID_FIELDS.get(name),
            dto=RAW_DTO_MAP[name],
            normalizer=SOURCE_NORMALIZERS.get(name),
        )
    return registry


SOURCE_REGISTRY: dict[str, SourceSpec] = _build_registry()

# 하위호환 별칭 — 기존에 이 이름을 직접 import하던 코드가 계속 동작하도록 SOURCE_REGISTRY에서 파생한다.
RAW_ID_FIELDS: dict[str, str | None] = {
    name: spec.native_id_field for name, spec in SOURCE_REGISTRY.items()
}
