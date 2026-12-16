# `docs/collector-integration.md` 변경 이력

> 대응 문서: [`../docs/collector-integration.md`](../docs/collector-integration.md). 이 파일은
> 로그다 — 현재 규칙/구조는 대응 문서를 본다.

## 2026-12-17 — v2.25 구조화 공통 필드와 수집 품질 기준

전 소스에서 기관·지역·혜택·자격조건이 0건이었다. 원본에는 값이 있었지만 공통 문서로 옮기는 코드가
AI 정제 단계에만 있었다. 규칙으로 확정되는 값은 수집 시점에 채우도록 바꾸고, 소스별 최소 채움
비율에 미달하면 회차가 실패로 표시되게 했다. 온통청년은 최신 100건만 읽어 전체 4,000건 중
1,286건만 저장돼 있었고 신청 마감된 정책이 모집 중으로 남아 있었다. 전체를 조회하고 신청기간
구분을 우선해 판정한다. 청약홈 상세 주소는 공고번호로 만든다.

## 2026-12-16 — v2.24 채용과 공모전·대외활동 원문 점검 확대

잡코리아·사람인·캠퍼스픽·요즘것들의 원문 확인과 공고 ID 기반 복구 조건을 기록했다.

## 2026-12-15 — v2.23 상세 원문 접근 상태 재확인

- 반복 확인에 따른 노출 제외와 복구 조건을 기록했다.

## 2026-12-15 — v2.22 비채용 공고 본문 보충

- 대외활동·공모전 이미지와 LH 공고문 발췌 범위를 기록했다.

## 2026-12-15 — v2.21 Vision 전용 키 지원

- 운영 IP 제한과 전용 키 인증 방식을 반영했다.

## 2026-12-15 — v2.20 사람인 이미지 공고 검토 절차

- 단일 포스터 인식과 검토 후 본문 보충 절차를 추가했다.

## 2026-12-14 — v2.19 사람인 홈페이지 지원 주소 수집

- 공개 모바일 상세의 지원 목적지를 대표 홈페이지와 분리하고 기존 공고 보충 절차를 반영했다.

## 2026-12-14 — v2.18 잡코리아 경력 조건 우선순위

기존 HTML에서 추출한 구체적인 경력 연수를 보존한다.

## 2026-12-11 — v2.17 상세 본문·포지션 조건 누락 방지와 보충

상세 본문·포지션 조건 누락 방지와 보충을 반영했다.

2026-12-11 점검은 각 소스의 `last_seen_at` 내림차순 최신 50건씩, 데이터가 있는 12개 소스의
600건을 대상으로 했다. 전체 기간의 모든 공고를 원천과 대조한 검사는 아니다.

| 소스 | 표본 | 관찰 |
|---|---:|---|
| 잡코리아 | 50 | 37건의 마감일·지역·경력·고용형태가 함께 누락. 새 다중 포지션 레이아웃의 RSC 파싱 보완 |
| 링커리어 대외활동 | 50 | 50건에 본문 필드 없음. 실제 최신 2건에서 1,621자·1,709자 본문 확인 후 저장 연결 |
| 온통청년 | 50 | 기간 미상 11건 중 4건은 기타 사업기간에 날짜 범위 존재. 7건은 별도 공지·학기중 등 미확정 |
| 복지로 | 50 | 지원대상·선정기준·내용·신청방법 50건 모두 존재. 공통 표시 모델에 연결 |
| 링커리어 공모전·캠퍼스픽 공모전·캠퍼스픽 대외활동·올콘·올포영 | 각 50 | 본문 250건 모두 존재. 이미지 속 정보의 완전성은 미검증 |
| 사람인 | 50 | 날짜·지역·경력 모두 존재. 달력에 없는 고용형태·직무는 구조적 제한 |
| LH청약플러스 | 50 | 첨부파일 50건, 주택형 37건. 주택형 없는 13건의 첨부 본문은 별도 확인 필요 |
| 청약홈 | 50 | 기간 모두 존재. 직접 상세 URL은 기존 POST 이동 제한으로 없음 |
| 공공데이터포털 | 0 | 실제 원본 카드 134건이 모두 마감되어 정상 제외됨 |

TBWA 공고 50513204의 실제 응답으로 2026-12-10~2026-12-23, 서울 용산구, 신입·경력,
정규직, 포지션 9개를 복원했다. 본문은 이미지라 텍스트는 생성하지 않았다.

## 2026-12-09 — v2.16 잡코리아 홈페이지 지원 URL 수집과 보충 절차

잡코리아 홈페이지 지원 URL 수집과 보충 절차를 추가했다.

## 2026-12-08 — v2.15 사람인이 상세를 조회하는 소스가 됐다

사람인 행의 "상세 조회: 없음"이 "있음"으로 바뀌었다. 다만 다른 소스의 상세와 **계약이 다르다** —
못 받아도 공고를 버리지 않는다. 그 구별(`detail_completes_item`)을 실패 처리 표에 한 줄로 적었다.

얻는 것이 공고별 지원 링크가 아니라 기업 주소인 이유도 적었다. 공고별 링크는 사람인
`robots.txt`가 막은 경로를 거친다 — 그 확인이 설계를 바꿨고, 확인 기록의 자리는 새 문서
([소스별 수집 허용 범위](../docs/source-crawl-policy.md))가 소유한다.

## 2026-11-03 — v2.14 공모전 상세 본문 보존

올콘과 링커리어의 raw 본문 범위와 링커리어의 상세 객체 선택 기준을 명시했다.

## 2026-11-02 — v2.13 항목 원자 저장과 복지로 한도 순환

상세까지 받은 항목만 저장하도록 전 상세 소스를 옮기고, 실패 층 표에 항목·저장 층을 더했다. 복지로는 키당 하루 100건 한도 안에서 전체 461건을 받은 지 오래된 순으로 돈다. 신규 소스 절차에 `fetches_detail` 선언을 넣었다.

## 2026-10-07 — v2.12 원격 main과 RAG 문서 통합

신규 수집기·관계형 저장소·비밀값 중앙 관리와 RAG 구현 문서를 함께 보존했다.

## 2026-10-06 — v2.9 크롤링 연동 증분 색인

원장 트랜잭션 outbox와 읽기 전용 소비자, 공고별 색인 교체·삭제 및 재시도 정책을 반영했다.

## 2026-10-03 — v2.11 주택청약 두 소스를 구현해 §4에 올리고 §5-1을 "구현됨"으로 고쳤다

앞 항목에서 "지금 가능"으로 조사만 해 둔 두 곳(청약홈·LH 청약플러스)을 실제 수집기로 만들었다.
소스 표가 11종에서 13종이 됐고, §5-1의 "착수했으나 사람의 조치를 기다리는 소스"는 공식 API만
남은 상태를 가리키도록 제목과 판정 열을 고쳤다.

조사 단계의 기록 중 **두 가지를 고쳤다** — 실제로 받아 보니 달랐다.

- 청약홈에 "원본 고유 ID가 없다"고 적어 뒀던 것은 사실이 아니었다. 목록의 각 행이
  `data-pbno`(공고번호)를 들고 있다. 앞 조사가 본 것은 제목 셀의 마크업뿐이어서 행 속성을
  놓쳤다. 내용 해시 dedup 대상에 넣지 않고 `pblanc_no`를 dedup 키로 등록했다 — 청약홈은
  `detail_url`이 없어 해시가 사실상 제목만으로 계산되므로, 제목이 한 글자 바뀌면 같은 공고가
  새 문서가 되고 이름이 같은 다른 회차와는 충돌한다.
- LH 상세에 "주택형별 표가 서버 렌더링으로 들어 있다"는 서술은 유형에 따라 참·거짓이 갈린다.
  상세 페이지는 유형별 표 묶음을 한 번에 모두 렌더링하고 화면에서 하나만 보여 주는 구조라,
  매입임대·전세임대처럼 주택형별 표가 아예 없는 유형이 있다(실제 수집 67건 중 44건만 있었다).
  그래서 표를 순서로 집지 않고 헤더 이름으로 찾는다는 사실을 §5-1 표에 적었다.

유형 코드 → 이름 대응표는 코드에 넣지 않았다. 코드는 상세 URL을 조립할 때만 필요하고 이름은
목록 표에 원문으로 이미 있어서, 표를 두면 같은 사실이 두 벌이 되고 LH가 유형을 늘릴 때마다
어긋난다.

## 2026-10-02 — 주택청약을 인증키 없이 받을 수 있는지 조사했다(결론: 두 곳 가능, 한 곳 제외)

앞 항목에서 "공식 API를 기다린다"로 적었던 것을 **고친다.** 사이트 직접 수집의 허용 여부를
실제로 확인하지 않고 미확인으로 남겨 뒀는데, 확인해 보니 **사이트마다 답이 달랐다.**

- **LH 청약플러스**: robots.txt가 로그인·파일 경로만 막는다. 공고 목록·상세는 서버 렌더링이고
  GET으로 열린다. 쪽 넘김이 `currPage`로 동작하는 것까지 확인했다(두 쪽 겹침 0건).
- **청약홈**: robots.txt가 없고 금지 문구도 없다. 목록 표에 민영 분양까지 아홉 개 필드가 들어 있다.
- **SH**: robots.txt가 AI 크롤러 여러 종과 일반 HTTP 클라이언트 식별자까지 지목해 전체를 막는다.
  **수집 대상에서 뺀다** — 다른 식별자로 우회하면 금지를 기술적으로만 비켜가는 셈이다.

공식 API 쪽은 `401 등록되지 않은 인증키`의 원인을 가렸다 — 같은 키로 이미 쓰는 복지 API가 정상
응답하므로 키 문제가 아니라 그 API만 활용신청이 안 된 상태다. 이 구분이 없으면 키를 의심해 엉뚱한
곳을 고친다.

아직 코드는 쓰지 않았다. 다음 작업은 실제 응답을 픽스처로 저장하고 그 위에서 파서를 만드는 것이다.

## 2026-10-02 — 주택청약 소스는 활용신청을 기다린다(코드 미작성)

공식 공개 API로 가는 것이 맞다고 판단했다 — 사이트 직접 수집은 자동수집 허용 여부를 확인하지
못했고, 공식 경로가 있는데 그 위험을 질 이유가 없다.

호출해 보니 `401 등록되지 않은 인증키`였다. **키 문제가 아니다** — 같은 키로 이미 쓰는 복지 API는
정상 응답하므로, 이 API만 활용신청이 안 된 상태다. 두 호출을 대조해 가린 것이고, 이 구분이 없으면
"키가 잘못됐다"로 엉뚱한 곳을 고치게 된다.

**코드를 미리 쓰지 않았다.** 응답 필드명을 확인할 수 없고 공개 규격에서도 이 서비스의 오퍼레이션
목록이 일부만 나왔다. 짐작으로 변환을 짜면 통과하는 테스트와 함께 "완성"으로 보이지만 첫 실제
실행에서 깨진다 — 신청이 끝난 뒤 실제 응답을 픽스처로 받고 그 위에서 만든다.

## 2026-09-20 — v2.8 §3-1 cron 실행 순서를 소스별 컨테이너 방식으로 갱신

cron이 부르는 대상이 `docker exec ... run_collectors.py`에서 `cron/collect_all.sh`로 바뀌어
실행 순서 서술을 실제 동작에 맞췄다. 실패 층위 표에 "VM 전체 / 메모리 상한" 행을 더했고,
종료 코드 서술도 고쳤다 — 예전에는 실패가 있어도 0으로 끝났지만 이제 실패 시 1(등록되지 않은
소스 이름은 2)이다. cron 로그에서 성공 실행과 실패 실행이 구분돼야 하기 때문이다.

## 2026-09-20 — v2.7 코드젠 누락을 잡는 테스트 목록 보강

§5 8단계가 `docs/api-reference.md` 재생성을 빠뜨렸을 때 `tests/unit/test_openapi_spec.py`가
실패한다고 적었으나 그 테스트는 스펙 파일만 본다. 문서 쪽 드리프트를 새로 잡는
`tests/unit/test_api_reference_docs.py`를 함께 적었다.

## 2026-09-20 — v2.6 source·파일명 네이밍 일반화, §5 1단계 경로를 실제와 일치

§5의 1단계가 새 수집기 파일 경로를 `<category>/<site>/<site>.py`로 못박고 있었는데, 실제 파일명은
source명 기준이다(`activity/linkareer/linkareer_activity.py`). 1단계 경로를 `<source>.py`로 고치고
파일명 규칙의 단일 진실(`docs/directory-structure.md` 네이밍 규칙표)로 링크했다.

§4의 source 네이밍 규칙은 "대외활동이면 `<site>_activity`"라고 카테고리 하나에 고정돼 있어 다른
카테고리를 덧붙일 때 답을 주지 못했다 — "첫 수집기는 사이트명, 같은 사이트의 두 번째 이후는
`<site>_<category>`"로 일반화했다. 1단계에는 패키지로 쪼갤 때 6항목 docstring이 `__init__.py`로
옮겨간다는 사실도 덧붙였다(`docs/coding-standards.md` §6 개정 반영).

## 2026-09-20 — 수집기 모듈 docstring의 "출력" 서술 정정

수집기 9개의 모듈 docstring이 `res/results_YYYY-MM-DD.json`을 주 출력처럼 적고 있었다. 실제
주 출력은 MongoDB이고(적재는 호출자인 `src/core/services/collection/crawl_runner.py`가 한다),
`res/`는 `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 남는 디버그 산출물이라 커밋하지도 않는다. 단독
실행 진입점만 보고 "이 파일이 결과물"이라고 오해할 수 있어 둘의 관계를 명시했다.

## 2026-09-20 — v2.5 신규 collector 8단계를 코드젠 4종 전체로 확장

- 8단계가 `gen_source_enum.py` 하나만 시키고 있었다. 소스를 추가하면 `RawSource` Enum과 소스별
  `<Site>RawItem` 스키마가 함께 늘어 `openapi.json`·`docs/api-reference.md`까지 바뀌므로,
  네 생성물을 무엇을 왜 돌리는지와 함께 적고 각각을 빠뜨렸을 때 실패하는 테스트를 명시했다
  (`mongodb-schema.md`의 필드 추가 절차 8단계와 같은 형식).
- 가상의 소스를 하나 등록해 절차를 실제로 따라가 확인한 결과다 —
  `gen_source_enum.py`만 돌린 시점에 `tests/unit/test_generated_raw_item_schemas.py`(3건)와
  `tests/unit/test_openapi_spec.py`(1건)가 남아서 실패했고, 나머지 셋을 돌리자 전부 통과했다.
- `src/shared/config/settings.py`의 주석이 `build_collectors()`의 정의 위치를
  `src/core/services/collection/crawl_runner.py`로 지목하던 것을 실제 정의 위치인
  `src/collectors/factory.py`로 고쳤다(crawl_runner는 이 함수를 import해 쓰는 쪽이다).
- `src/collectors/contest/campuspick/campuspick.py`의 모듈 docstring에 있던 정정 경위를 코드에서
  뺐다(`coding-standards.md` §6-1 개정). 그 정정 사실은 이렇다 — 이 소스는 최초 조사 때
  "JS 렌더링 전용이라 정적 파싱 불가"로 판단했으나, 상세페이지의 `__INITIAL_STATE__` 스크립트
  태그에 초기 상태 데이터가 그대로 들어 있는 것이 확인돼 헤드리스 브라우저 없이 수집 가능한
  것으로 뒤집혔다. 현재 docstring에는 그 결과 구조만 남는다.

## 2026-09-19 — v2.4 변경 서사 제거 · 교차 인용 번호 정정

- §6의 "예전에 모듈 전역 딕셔너리에 캐시했는데"를 "왜 전역 캐시를 두지 않는가"라는 현재형 근거로
  바꿨다. §4의 "(실제 응답을 확인)"도 뺐다.
- §5 1단계가 fixture 회귀 테스트를 "(9단계)"로 가리키던 것을 실제 단계인 "(10단계)"로 고쳤다.
- §5 9단계의 "§2-1 표"가 바로 앞 `secrets-and-config.md`를 가리키는 것처럼 읽혀 "이 문서 §2-1"로
  명시했다.

## 2026-09-19 — v2.3 dedup 키 규칙 서술 정정, 레거시 진입점 문단 삭제

`NATIVE_ID_FALLBACK_ALLOWLIST`가 "규칙을 피해 가는 허용목록"으로 읽힌다는 지적이 있었다. 실제로는
dedup 키를 정하는 규칙의 일부라서 이름을 `CONTENT_HASH_DEDUP_SOURCES`로 바꾸고, §5-6의 서술도
"원본에 안정적인 고유 ID가 있으면 그 필드를, 없으면 내용 해시를 쓰고 후자인 소스는 이름을 적는
것까지가 규칙"으로 다시 썼다. 루트 `main.py`가 삭제되면서 §6의 "레거시 진입점" 문단도 지웠다.

## 2026-09-19 — v2.2 잘못된 카테고리 값 정정, raw DTO 열 추가, cron 실행 로직 수록

- §4 표의 `bokjiro`/`youthcenter` "정규화 category"가 `government_policy`로 적혀 있었다. 실제
  `src/core/services/normalize.py`가 넣는 값은 `youth-policy`다 — `government_policy`는
  `CATEGORY_CHOICES` 8종에 없는 값이라 어느 문서에도 저장되지 않는다. 값을 고치고, 열 이름을
  "수집 시점 category"로 바꾼 뒤 이 값이 AI 분류로 다시 정해지는 잠정값이라는 설명을 붙였다.
- §4 표에 "raw DTO" 열을 추가했다. 소스별 raw dataclass 이름이 표 어디에도 없어서, §5 체크리스트가
  요구하는 `RAW_DTO_MAP` 등록 대상을 표만 보고는 알 수 없었다.
- §3-1 "cron 정기 수집이 실제로 도는 순서"를 신설했다 — 무엇이 어떤 순서로 돌고, 실패가 요청 1건 /
  수집 1회 / 소스 하나 세 층에서 각각 어떻게 처리되며, 실패해도 종료 코드가 0이라는 사실까지.
  기존에는 이 내용이 어느 문서에도 없었다.
- §3에 `is_source_enabled()` 확인 동작(`run_all()`의 `skipped`, `run_source()`의
  `SourceDisabledError`)을 추가했다 — 실제 코드에 있으나 문서화되지 않았던 분기다.
- §3의 저장 흐름 설명에 `RawRepository`의 `content_hash` 기반 버전 보존이 `ActivityRepository`의
  단순 upsert와 다르다는 점과 그 소유 문서를 명시했다.
- §7에 `CrawlJobAlreadyRunningError`(409)를 추가하고, 백그라운드 실패 처리를 "원칙의 의도적 예외"가
  아니라 전달 경로 차이로 다시 썼다.
- §3에서 "예전에는 조립 코드가 crawl_runner.py 안에 있었다"는 변경 서사를 삭제했다.
- 무인증 서술을 `docs/limitations.md` 링크로 바꿨다.
## 2026-09-18 — v2.1 수집 적재 흐름을 Port 경유 서술로 갱신

§3 적재 흐름도에서 `store_collector_result(db, ...)`를 `store_collector_result(storage, ...)`로
바꾸고, 소스별 `RawRepository` 생성이 `src/infra/crawl_storage.py`에서 일어남을 명시했다. cron과
`/crawl-jobs` 두 진입점 모두 `MongoCrawlStorage`를 거친다. §7의 "`CrawlJobService`가 `Database`를
직접 들고 있다"는 서술도 `CrawlRunnerPort` 주입으로 교체했다(테스트 monkeypatch 대상 모듈 경로도
`src.infra.crawl_runner`로 정정).

## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 팀 공통 레이어
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.

## 2026-09-18 — collector 단독 실행 예시에서 `load_dotenv()` 제거

`Settings`가 `.env`를 직접 읽게 되면서 collector의 `__main__` 블록에서 `load_dotenv()` 호출이
없어졌다. §1 예시 코드와 §3 체크리스트 8번(환경변수 추가 절차)을 실제 코드에 맞게 고쳤다.
배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — v2.0 collector 공통 인프라·패키지 분해·소스별 수집 흐름 반영

collector 계층의 중복 상수를 통합하고 대형 collector를 분해한 작업에 맞춰 문서를 재편했다(버전
1.x → 2.0 — 절 구성과 목적이 바뀌었다).

**무엇이 바뀌었나(코드)**
- `src/collectors/http.py`(브라우저 헤더 + 요청 정책)와 `src/collectors/constants.py`(KST, OpenAPI
  페이지 크기·상한)를 신설했다. 9개 파일에 복사돼 있던 `HEADERS`, 각 `httpx` 호출에 박혀 있던
  타임아웃 리터럴(15/20/30), 세 곳에 흩어져 있던 재시도 상수, 소스별 요청 간격(0.2/0.5),
  `base.py`와 `period.py` 양쪽에 있던 `KST` 정의가 모두 한 곳으로 모였다.
- 운영 중 조정할 값(재시도·타임아웃·간격)은 `Settings` 필드 7종으로 옮겼고, 소스마다 값이 다른
  부분은 `collector_source_overrides`에 그대로 보존했다(동작 변경 없음).
- `src/collectors/job/{jobkorea,saramin}.py`를 각각 패키지로 나눴다(client/parser/classification/
  collector). 잡코리아 직무 코드 테이블 캐시는 모듈 전역 변수에서 `ClassificationTable` 인스턴스로
  옮겼다.
- `build_collectors()`를 `src/core/services/crawl_runner.py`에서 `src/collectors/factory.py`로 옮기고,
  호출 시마다 `SOURCE_REGISTRY`와 키 집합이 일치하는지 검사하게 했다 — 소스 목록이 두 벌로
  갈라지던 문제를 구조적으로 막는다.
- 단독 실행 진입점을 `python -m src.collectors.<category>.<site>`로 통일했다(패키지마다 `__main__.py`,
  실행 본문은 `src/collectors/cli.py` 공통). 모듈 상단의 `sys.path` 조작은 전부 제거했다.

**무엇이 바뀌었나(문서)**
- §2 "collector 계층 공통 인프라"를 신설했다 — 어떤 값이 어디에 사는지(고정값 vs 조정값), 실행 정책
  설정값 표, 수집기가 지켜야 할 규칙.
- §4 "소스별 수집 흐름"을 신설했다 — 소스 11종의 수집 방식(HTML 크롤/OpenAPI/공개 JSON API),
  페이징 여부, 상세 조회 여부, 고유 ID 필드, 정규화 category를 한 표로 모으고, 기간 판정 시점이
  소스마다 다른 이유(복지로·채용 2종)를 함께 적었다. 이전에는 각 collector 파일 docstring에만 있어
  문서만으로는 파악할 수 없던 내용이다.
- §5 체크리스트에 `__main__.py` 추가와 `factory.py` 등록 단계를 넣고, 등록을 빠뜨렸을 때 무엇이
  실패로 알려주는지 명시했다.
- §6 "큰 collector를 패키지로 나누는 기준"을 신설했다(분해 기준, 전역 캐시 금지, 순수 파싱 모듈이
  네트워크 상수를 복사하지 않는 이유).

## 2026-09-04 — "이중 서버 저장" 점검 후 로컬 JSON 저장을 옵트인으로 변경

`BaseCollector.run()`이 fetch한 결과를 로컬 `res/results_YYYY-MM-DD.json`(디버깅용, MongoDB
연동 이전부터 있던 관례)에 무조건 저장한 뒤, `src/common/crawl_runner.py`의
`store_collector_result()`가 같은 items를 MongoDB(`raw_<source>` + `common_activities`)에도
저장하고 있어 같은 데이터가 (a) 배포 서버(GCP e2-micro VM) 컨테이너의 쓰기 가능 레이어와
(b) MongoDB Atlas 두 곳에 매일 2회(11개 소스 × 2회) 중복 적재되는 구조였다는 것을 사용자 요청으로
점검해 확인했다. 로컬 JSON은 어디서도 다시 읽지 않는(write-only) 순수 디버깅 산출물이었고,
e2-micro는 디스크 여유가 크지 않은 무료 티어라 무기한 누적은 실제 위험이었다.

**수정**: `run()`의 로컬 JSON 저장을 환경변수 `COLLECTOR_SAVE_LOCAL_JSON`(기본 꺼짐)으로 감쌌다
(현재 동작은 대응 문서 참고). `.env.example`/`docs/coding-standards.md`도 함께 갱신했고, 이 동작에
의존하던 테스트 3개(`test_base_collector.py`, `test_activity_collectors.py`,
`test_job_collectors.py`)를 새 기본값에 맞게 수정했다(저장 안 됨을 검증하는 케이스 +
`COLLECTOR_SAVE_LOCAL_JSON=1` 옵트인 케이스로 분리). `pytest -q` 129개 전부 통과, `mypy src/`
클린으로 재검증 완료.


## 2026-08-24 — flat 구조에서 `src/` 구조로 이동

`BaseCollector(ABC)`가 `common/base_collector.py` → `src/collectors/base.py`로 이름만 옮겨졌다
(동작 변경 없음). 기존 6개 collector(`bokjiro`, `youthcenter`, `linkareer`, `allcon`,
`campuspick`, `data_go_kr`)는 `import` 경로만 `from src.collectors.base import BaseCollector`로
바뀌었다. 상세 마이그레이션 전체 이력은 [`migration.md`](./migration.md) 참고.

같은 날, 공모전 제외 대외활동 수집 모듈 3종(`linkareer_activity`, `campuspick_activity`,
`allforyoung`)을 신규 추가하면서, 사전 조사에 있었던 씽유(공모전 사이트라 "공모전 제외" 원칙과
충돌해 제외)와 드림스폰·더드림(장학금 — 별도 도메인이라 이번 범위에서 제외)을 사용자가 명시적으로
범위에서 뺐다 — 필요해지면 별도 작업으로 착수하기로 함(대응 문서 "확장 후보" 절 참고).

