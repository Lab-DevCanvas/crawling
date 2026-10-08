"""
관계형 저장소(PostgreSQL) 어댑터 — 구조화된 Opportunity를 담는다.

역할/범위: 이 패키지만 관계형 드라이버를 안다. 도메인 계층은 포트를 통해서만 이쪽을 부르고,
드라이버 이름을 import하지 못한다(`scripts/checks/layer_imports.py`의 `STORAGE_DRIVERS`가
강제한다). 원본 데이터는 여기 오지 않는다 — 문서 저장소에 그대로 남고 출처 레코드가 가리킨다.
"""
