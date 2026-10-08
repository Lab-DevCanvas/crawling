"""
canonical Opportunity 타입 — 데이터 스키마 개편이 도입하는 새 구조의 단일 출처.

역할/범위: 이 패키지는 **개편 후의** Opportunity를 정의한다. 개편 전 구조인
`src/core/types/persistence/common_activity.py`의 `CommonActivity`와 한동안 공존하며, 개편이
끝나면 그쪽이 사라진다 — 두 구조 중 무엇이 현재 쓰이는지와 이관 순서는
`docs/schema-redesign-plan.md`가 소유한다.

구성: `enums.py`가 **어휘**(정해진 값 중 하나인 축의 허용 목록)를, `models.py`가 **필드 구조**를
소유한다. 어휘를 먼저 확정한 뒤 구조를 얹었다 — 값 목록이 흔들리는 동안 구조를 짜면 양쪽을
동시에 고치게 되기 때문이다.

이 패키지는 저장 기술을 모른다. 관계형 저장소에 어떻게 앉히는지는 `src/infra/postgres/`가 갖고,
그쪽이 이 구조를 참조한다(반대 방향은 레이어 규칙이 막는다).
"""
