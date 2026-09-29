"""
canonical Opportunity 타입 — 데이터 스키마 개편이 도입하는 새 구조의 단일 출처.

역할/범위: 이 패키지는 **개편 후의** Opportunity를 정의한다. 개편 전 구조인
`src/core/types/persistence/common_activity.py`의 `CommonActivity`와 한동안 공존하며, 개편이
끝나면 그쪽이 사라진다 — 두 구조 중 무엇이 현재 쓰이는지와 이관 순서는
`docs/schema-redesign-plan.md`가 소유한다.

지금 여기 있는 것은 **어휘(ENUM)**뿐이다. 필드 구조와 저장 모델은 어휘가 확정된 뒤에 그 위에
얹는다 — 값 목록이 흔들리는 동안 구조를 먼저 짜면 양쪽을 동시에 고치게 된다.
"""
