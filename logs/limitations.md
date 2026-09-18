# `docs/limitations.md` 변경 이력

> 대응 문서: [`../docs/limitations.md`](../docs/limitations.md). 이 파일은 로그다 — 현재 제약 목록 자체는 대응 문서를 본다.

## 2026-09-19 — v1.0 신설

"지금 못 하는 것과 그 이유"를 한곳에 모으는 문서를 만들었다. 이전에는 같은 사실이 여러 문서에
흩어져 있었고(무인증은 `dashboard.md`·`collector-integration.md`·`deployment-gcp.md`, API 키
미발급은 `data-refinement.md`, 임베딩 보류는 `mongodb-schema.md`, 유동 IP는 `deployment-gcp.md`),
어떤 것은 "다음 단계" 같은 계획 목록 형태로 적혀 있었다.

수록한 제약 5개: Claude API 키 미발급(배포 경로 주입도 없음), 정제 배치 운영 데이터 미처리,
의미 검색·임베딩 미구현, 전 API 무인증·CORS 전체 허용, 유동 IP·도메인 없음. 각 항목에 코드 어디를
열면 그 상태를 확인할 수 있는지 파일 경로를 함께 적었다. 관련 문서들은 한 줄 서술 + 이 문서 링크로
줄였다.
