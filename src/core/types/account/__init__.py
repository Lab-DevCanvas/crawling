"""
계정 계층의 도메인 타입.

- `enums.py`: 역할·제공자·프로필 구간의 **허용 값 단일 출처**. 값을 더하려면 여기만 고친다.
- `models.py`: 계정·세션·프로필·스냅샷의 **필드 구조 단일 출처**.

이 폴더는 저장 기술도 HTTP도 제공자도 모른다 — 순수 dataclass이고 `pydantic`도 ORM도 import하지
않는다. 계정과 프로필을 나눈 이유, 자격 사실과 선호를 또 나눈 이유는 `models.py`가 갖는다.

설계 전체(토큰 흐름·인가·범위 밖)는 [`docs/accounts-and-auth.md`](../../../../docs/accounts-and-auth.md)가 갖는다.
"""
