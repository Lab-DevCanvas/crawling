> 버전: 1.0 · 최종 갱신: 2026-10-03
> 역할/범위: 실제 공고 90건의 키워드·벡터·혼합 검색 비교 실험과 결과를 기록한다. 운영 전체 데이터의 품질 평가나 생성 답변 평가는 포함하지 않는다.

# 실제 공고 90건 검색 비교 보고서

## 결론

**현재 90건·14개 진단 질문에서는 벡터 검색이 목표 공고를 더 앞에 배치했고, 혼합 검색은 그다음이었다. 다만 목표 공고를 찾은 질문 수는 세 방식이 같았다.** 검색까지 실행된 양성 질문 9개 중 6개에서 목표를 찾았으며, MRR@5는 키워드 0.537, 벡터 0.667, 혼합 0.611이다.

혼합 검색이 항상 우세하지는 않다. ‘실제 서비스 앱 구현·배포’에서는 벡터의 1위 목표가 혼합에서는 2위가 됐다. 반면 별도 진단의 ‘농촌 일손+여행’에서는 키워드가 놓친 목표를 벡터와 혼합이 1위로 찾았다.

**우선 개선할 부분은 검색 가중치보다 질문 해석·데이터 분류·필터다.** 3개 질문은 불필요해 보이는 확인 요청으로 검색 전 중단됐고, 3개는 잘못된 분류 또는 비어 있는 지역 필드 때문에 목표 공고를 놓쳤다. 정답이 없는 2개 질문에도 세 방식 모두 5개씩 결과를 반환했다. 혼합 검색만 켜서는 이 문제들이 해결되지 않는다.

## 데이터와 평가 방식

- 측정 시각: 2026-10-03T20:17:34.898504+09:00. 10월 1일 공개 API에서 복사한 공모전·대외활동·채용 각 30건의 고정 표본이다. 최신 전체 공고를 재수집하지 않았다.
- 벡터: `gemini-embedding-001`, 768차원, 104개 청크, `real-local-v1`. 문서 단위로 중복 제거한다.
- 90건 모두 summary가 있으나 길이 차이가 크다. 32건은 500자 이상, 58건은 500자 미만이다. 별도 원문 수집 컬렉션은 포함되지 않는다. regions·eligibility_rule·benefits·organization 구조화 값은 90건 모두 비어 있다. summary 안에 해당 내용이 있을 수 있다는 점과 구분한다.
- 각 질문의 성공한 Gemini 해석을 한 번 고정하고, 동일한 semantic_query·keywords·필터를 세 방식에 공유한다. 본 실험에서는 검색 결과를 보고 키워드나 조건을 유리하게 수정하지 않았다. Q08은 최초 429 이후 한 번 재시도했고 성공 응답을 사용했다. 별도 진단은 아래에 분리했다.
- 반환 상위 5건을 비교한다. 검색 이후 최신 문서 버전·공개 상태·마감·필터·명시적 자격 판정을 동일하게 적용했다. 후보 수집은 각 40건, RRF 단계 상위 30건이다.
- 공식 검색은 현재 코드의 키워드+벡터 RRF 결합을 뜻한다. Google Ranking 재정렬 및 LLM 추천 설명·비교·지원 계획 생성은 실행하지 않았다.
- 14개 질문은 표본에서 만든 진단용 질문이다. 그중 12개는 사전에 목표 공고를 지정했고 2개는 90건에 직접 대응하는 공고가 없는 질문이다. 독립적인 사용자 평가셋이 아니므로 모델 우열을 일반화할 수 없다.

| 방식 | 실행 내용 |
|---|---|
| 키워드 | MongoDB `$text` 검색. title 10, organization.name 5, summary 1 가중치. 추출 키워드별 결과를 RRF로 결합 |
| 벡터 | 같은 의도의 semantic_query를 RETRIEVAL_QUERY로 임베딩하고 pgvector exact cosine 검색. 청크 검색 후 공고 ID 중복 제거 |
| 공식 혼합 | 키워드·벡터 후보를 병렬 조회하고 `Σ 1/(60+순위)`로 합산. 한 경로에만 나온 후보도 포함 |

구현 근거: [검색 조정](../src/api/services/ai_search_service.py), [RRF·필터 정책](../src/core/services/search_policy.py), [키워드 어댑터](../src/infra/ai_retrieval.py), [벡터 저장소](../src/infra/repositories/search_index_repository.py).

## 수치 비교

Hit@5는 사전에 지정한 목표 공고가 상위 5개 중 하나라도 나오는 비율이다. MRR@5는 첫 목표 공고 순위의 역수 평균이며 5위 내에 없으면 0이다. 다른 공고가 모두 부적절하다는 뜻이 아니므로 Precision·Recall·nDCG로 해석하면 안 된다. 두 출처에 중복 등록된 물환경 공모전은 어느 ID든 목표 적중으로 인정했다.

질문 14개 중 검색 실행 11개, 양성 검색 평가 9개, 정답 없음 평가 2개. 확인 질문·API 실패는 아래에 별도 표시하며 검색 품질 분모에서 제외했다.

| 방식 | 목표 Hit@5 | 목표 MRR@5 | 목표 1위 | 전체 양성 질문 기준 Hit@5¹ |
|---|---:|---:|---:|---:|
| 키워드 | 6/9 (66.7%) | 0.537 | 4/9 | 6/12 (50.0%) |
| 벡터 | 6/9 (66.7%) | 0.667 | 6/9 | 6/12 (50.0%) |
| 공식 혼합(RRF) | 6/9 (66.7%) | 0.611 | 5/9 | 6/12 (50.0%) |

¹ 확인 질문·API 실패도 목표 미노출로 계산한 전체 흐름 지표다. 데이터 필터에 의한 빈 결과는 검색 지표에서도 제외하지 않았다.

### 질문별 목표 순위

—는 상위 5개에 목표 공고가 없음을 뜻한다. 목표 공고 자체가 없는 음성 질문은 별도 표시한다.

| 질문 | 유형 | 키워드 | 벡터 | 혼합 |
|---|---|---:|---:|---:|
| Q01 K-아이웨어 숏폼 영상 공모전을 찾아줘 | 정확명 | 1 | 1 | 1 |
| Q02 현대오토에버 신입 채용을 찾아줘 | 정확명 | 3 | 1 | 1 |
| Q03 태양광 발전량을 데이터로 예측하는 경진대회에 나가고 싶어 | 상황 | 1 | 1 | 1 |
| Q04 실제로 운영되는 서비스의 앱을 직접 구현하고 배포해보는 해커톤을 찾고 있어 | 상황 | 2 | 1 | 2 |
| Q05 농촌에서 일손을 돕고 여행도 할 수 있는 청년 활동을 찾고 있어 | 상황 | needs_clarification | needs_clarification | needs_clarification |
| Q06 주식이나 금융상품을 잘 몰라서 기초 금융 지식을 배울 수 있는 교육을 찾고 있어 | 상황 | 1 | 1 | 1 |
| Q07 배움이 필요한 성인을 가르치는 자원교사 활동을 하고 싶어 | 상황 | 1 | 1 | 1 |
| Q08 자기소개서와 면접 준비에 도움받을 수 있는 취업 컨설팅을 찾고 있어 | 상황 | — | — | — |
| Q09 제주 호텔에서 조리 업무로 일할 수 있는 채용을 찾고 있어 | 직무 | — | — | — |
| Q10 대학생이 물환경 문제를 정책이나 기술로 해결하는 공모전을 찾고 있어 | 주제 | needs_clarification | needs_clarification | needs_clarification |
| Q11 해외 어학연수를 하면서 유튜브 영상을 만드는 대학생 활동을 찾고 있어 | 상황 | needs_clarification | needs_clarification | needs_clarification |
| Q12 UX/UI 실무를 경험할 수 있는 인턴 프로그램을 찾고 있어 | 상황 | — | — | — |
| Q13 양자컴퓨터 오류 정정을 연구하는 공모전을 찾고 있어 | 정답없음 | 대상 없음 | 대상 없음 | 대상 없음 |
| Q14 심해 잠수 자격증을 취득할 수 있는 교육 활동을 찾고 있어 | 정답없음 | 대상 없음 | 대상 없음 | 대상 없음 |

### 검색 처리 시간

각 질문에서 같은 임베딩을 재사용해 방식별 3회 측정하고 실행 순서를 회전했다. 아래 값은 질문별 3회 중앙값을 다시 질문 간 중앙값으로 요약한 값이다. DB 조회·문서 재조회·필터·순위 결합이 포함되고, 질문 해석·외부 임베딩·생성·HTTP 프록시는 제외된다. 단일 로컬 환경의 소표본이며 부하 테스트가 아니다.

| 방식 | 로컬 검색 중앙값(ms) | 질문별 중앙값 최솟값–최댓값(ms) |
|---|---:|---:|
| 키워드 | 19.4 | 2.4–49.9 |
| 벡터 | 95.1 | 88.0–100.7 |
| 공식 혼합(RRF) | 98.2 | 91.9–107.8 |

성공한 호출 기준으로 질문 해석의 외부 호출 중앙값은 1532ms, 질문 임베딩의 외부 호출 중앙값은 504ms였다. 키워드 검색에도 현재 제품 구조상 질문 해석은 필요하다. 벡터·혼합 검색은 추가 임베딩 호출이 필요하며, 위 로컬 시간만으로 사용자 체감 속도를 비교하면 안 된다.
동일 해석·임베딩으로 3회 실행한 순위는 10/11개 질문에서 세 방식 모두 동일했다. 모델 재호출의 순위 안정성을 검증한 것은 아니다.

## 결과 해석과 개선 우선순위

1. **질문 해석의 과도한 중단을 줄여야 한다.** Q05·Q10·Q11은 각각 ‘청년’, ‘물환경 문제 해결’, ‘해외 어학연수 병행/유튜브 영상 제작’을 미해결 조건으로 반환해 검색 자체를 막았다. 관심 주제 검색과 지원 자격 확정이 필요한 질문을 구분할 필요가 있다.
2. **카테고리 정합성이 우선이다.** Q08의 취업 컨설팅은 `job`으로 해석됐지만 목표 공고는 `activity`다. Q12의 UX/UI 인턴은 `internship`으로 해석됐지만 저장 분류는 `activity`다. 벡터 검색도 잘못된 필터를 통과할 수 없다. 저장 분류와 질의 분류를 함께 정비해야 한다.
3. **지역 데이터가 없으면 의미적으로 맞아도 제외된다.** Q09의 목표 제목에는 제주가 있지만 `regions=[]`여서 `JEJU` 필터가 세 방식 모두 제거한다. 지역 정보를 검증·구조화하는 작업이 필요하다. 단순히 모든 지역 필터를 해제하는 것은 해결책이 아니다.
4. **핵심 고유명·조건을 일반 단어와 구분해야 한다.** Q02는 현대오토에버를 명시했는데 키워드는 3위, 벡터와 혼합은 1위였다. 실제 해석에는 ‘신입’, ‘채용’, ‘공모전’, ‘활동’ 같은 일반 단어도 들어간다. 이들이 무관한 후보를 넓히는지 점검하고 고유명 검색을 강화할 필요가 있다.
5. **현재 동일 가중 RRF는 약한 키워드 결과도 끌어올린다.** Q04의 목표 해커톤은 키워드 2위·벡터 1위·혼합 2위다. 고유명·주제·상황 질의를 나눈 더 큰 별도 평가셋에서 가중 RRF와 재정렬을 비교해야 한다. 이번 결과만으로 벡터 단독 전환을 결정하지 않는다.
6. **무관한 결과를 반환하지 않는 판정이 필요하다.** Q13·Q14에서 세 방식 모두 무관한 결과 5개를 반환했다. 벡터에는 최소 관련성 판정이 없고, 키워드에도 일반어가 포함돼 빈 결과를 보장하지 않는다. ‘검색 결과 있음’과 ‘질문에 부합함’을 구분하는 근거 기반 판정을 별도로 평가해야 한다.
7. **동점 순위의 재현성을 보완해야 한다.** Q02의 키워드·혼합 결과는 동일 입력 3회에서 일부 순위가 달랐다. 벡터 결과는 동일했다. 동점 정렬 기준을 확인하고 고정할 필요가 있다. 이 보고서의 대표 결과와 목표 순위 지표는 각 방식의 마지막 실행을 사용한다.

## 별도 진단: 검색을 막은 조건을 조정했을 때

아래는 위의 공식 동작 측정과 **별개의 원인 확인 실험**이다. 검색 후 목표를 알고 수행한 교정이므로 본 지표에 합산하지 않는다. 앱이나 운영 코드는 바꾸지 않았다. 질의 텍스트·키워드·모델은 유지하고 표에 적힌 조건만 조정했다. 지역 필터를 해제한 결과는 지원 가능 지역의 검증을 의미하지 않는다.

| 질문 | 진단 조정 | 키워드 목표 순위 | 벡터 목표 순위 | 혼합 목표 순위 |
|---|---|---:|---:|---:|
| Q05 | 확인 질문만 무시하고 오프라인 검색 강제 실행 | — | 1 | 1 |
| Q08 | category를 activity로 교정 | 1 | 1 | 1 |
| Q09 | region 필터만 해제(지역 자격 검증 아님) | 2 | 1 | 2 |
| Q10 | 확인 질문만 무시하고 오프라인 검색 강제 실행 | 1 | 1 | 1 |
| Q11 | 확인 질문만 무시하고 오프라인 검색 강제 실행 | 1 | 1 | 1 |
| Q12 | category를 activity로 교정 | 1 | 1 | 1 |

Q05의 목표는 ‘곡성 2박3일 농촌일손여행’이다. 확인 질문만 우회했을 때 키워드 상위 5개에는 없지만 벡터·혼합은 1위였다. Q08·Q12의 분류 교정, Q09의 지역 필터 해제 이후에도 목표가 돌아오므로, 이 사례들의 원인은 단순한 임베딩 실패가 아니라 질문·데이터·필터 연결에 있다.

## 질문별 실제 상위 5개

★는 사전에 지정한 목표 공고다. 제목 링크는 복사본의 출처 URL이며 이 실험에서 원문 웹페이지를 다시 검증하지 않았다.

### Q01. K-아이웨어 숏폼 영상 공모전을 찾아줘

공유 키워드: `K-아이웨어, 숏폼, 영상, 공모전`. 의미 질의: K-아이웨어 숏폼 영상 공모전.
공유 필터: `{"category": "contest", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | ★ [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) | ★ [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) | ★ [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) |
| 2 | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) |
| 3 | [\[BytePlus x AI-Kive\] Seedance2.5 AI 시리즈](https://www.campuspick.com/contest/view?id=36312) | [\[BytePlus x AI-Kive\] Seedance2.5 AI 시리즈](https://www.campuspick.com/contest/view?id=36312) | [\[BytePlus x AI-Kive\] Seedance2.5 AI 시리즈](https://www.campuspick.com/contest/view?id=36312) |
| 4 | [양식 수산물 요리대회](https://www.campuspick.com/contest/view?id=36302) | [블로그페이로 팔아볼래?👀 재미있게 쇼츠·릴스 만들고, 리워드 받자!](https://www.campuspick.com/contest/view?id=36280) | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) |
| 5 | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) | [블로그페이로 팔아볼래?👀 재미있게 쇼츠·릴스 만들고, 리워드 받자!](https://www.campuspick.com/contest/view?id=36280) |

### Q02. 현대오토에버 신입 채용을 찾아줘

공유 키워드: `현대오토에버, 신입, 채용`. 의미 질의: 현대오토에버 신입 채용.
공유 필터: `{"category": "job", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | [\[신입\] 인사팀 (인사지원) 정규직 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55164878&t_category=public_calendar) | ★ [2026년 4분기 현대오토에버 신입사원 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50079305?Oem_Code=C1&PageGbn=ST&sc=419) | ★ [2026년 4분기 현대오토에버 신입사원 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50079305?Oem_Code=C1&PageGbn=ST&sc=419) |
| 2 | [메타넷사스 2025 신입 인턴 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50085935?Oem_Code=C1&PageGbn=ST&sc=419) | [2026 대보그룹 신입사원 공개채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50011817?Oem_Code=C1&PageGbn=ST&sc=419) | [㈜한진 2027 신입사원 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55104316&t_category=public_calendar) |
| 3 | ★ [2026년 4분기 현대오토에버 신입사원 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50079305?Oem_Code=C1&PageGbn=ST&sc=419) | [㈜한진 2027 신입사원 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55104316&t_category=public_calendar) | [\[신입\] 인사팀 (인사지원) 정규직 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55164878&t_category=public_calendar) |
| 4 | [\[태극제약\] 세종 물류팀 채용(신입/경력)](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55170907&t_category=public_calendar) | [자동화 설비 유지보수 엔지니어 신입·경력 채용 (전국)](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55163973&t_category=public_calendar) | [각 부문 신입/경력 정규직 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55171082&t_category=public_calendar) |
| 5 | [\[해비치호텔앤드리조트 제주\] 조리팀 신입/경력 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55158810&t_category=public_calendar) | [2026년 하반기 대졸 신입사원 모집 공고](https://www.jobkorea.co.kr/Recruit/GI_Read/50071653?Oem_Code=C1&PageGbn=ST&sc=419) | [㈜솔탑 2026년도 위성/항공/경영 분야 신입/경력 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50073512?Oem_Code=C1&PageGbn=ST&sc=419) |

### Q03. 태양광 발전량을 데이터로 예측하는 경진대회에 나가고 싶어

공유 키워드: `태양광, 발전량, 예측, 경진대회`. 의미 질의: 태양광 발전량 예측 경진대회.
공유 필터: `{"category": "contest", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | ★ [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) | ★ [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) | ★ [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) |
| 2 | [2027 전국 대학생 자작 미래자동차 경진대회](https://www.campuspick.com/contest/view?id=36279) | [제1회 AMT AI 작곡대회 챌린지N새글](https://www.all-con.co.kr/view/contest/543119?page=1&sortname=cl_order&sortorder=asc&t=1&ct=&sc=&tg=) | [2027 전국 대학생 자작 미래자동차 경진대회](https://www.campuspick.com/contest/view?id=36279) |
| 3 | [무안군 굿즈 디자인 경진대회(연장)](https://www.campuspick.com/contest/view?id=36277) | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) | [\[방송미디어통신위원회\] 생성형 AI 위험성 찾기 이벤트 시즌3](https://www.campuspick.com/contest/view?id=36243) |
| 4 | [\[방송미디어통신위원회\] 생성형 AI 위험성 찾기 이벤트 시즌3](https://www.campuspick.com/contest/view?id=36243) | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) | [무안군 굿즈 디자인 경진대회(연장)](https://www.campuspick.com/contest/view?id=36277) |
| 5 | 결과 없음 | [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) | [제1회 AMT AI 작곡대회 챌린지N새글](https://www.all-con.co.kr/view/contest/543119?page=1&sortname=cl_order&sortorder=asc&t=1&ct=&sc=&tg=) |

### Q04. 실제로 운영되는 서비스의 앱을 직접 구현하고 배포해보는 해커톤을 찾고 있어

공유 키워드: `앱, 구현, 배포, 해커톤`. 의미 질의: 실제로 운영되는 서비스의 앱을 직접 구현하고 배포해보는 해커톤.
공유 필터: `{"category": "contest", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | [2026 SNU X Croche AI 앱 해커톤](https://www.campuspick.com/contest/view?id=36319) | ★ [2026 우연한식탁 MVP 개발 해커톤](https://www.campuspick.com/contest/view?id=36341) | [2026 SNU X Croche AI 앱 해커톤](https://www.campuspick.com/contest/view?id=36319) |
| 2 | ★ [2026 우연한식탁 MVP 개발 해커톤](https://www.campuspick.com/contest/view?id=36341) | [2026 SNU X Croche AI 앱 해커톤](https://www.campuspick.com/contest/view?id=36319) | ★ [2026 우연한식탁 MVP 개발 해커톤](https://www.campuspick.com/contest/view?id=36341) |
| 3 | [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) | [AI-EDU Next Class  전국예비교원 AI 융합 수업설계 해커톤](https://www.campuspick.com/contest/view?id=36285) | [AI-EDU Next Class  전국예비교원 AI 융합 수업설계 해커톤](https://www.campuspick.com/contest/view?id=36285) |
| 4 | [AI-EDU Next Class  전국예비교원 AI 융합 수업설계 해커톤](https://www.campuspick.com/contest/view?id=36285) | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) | [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) |
| 5 | 결과 없음 | [2026 전국 대학생 SW 창업아이디어톤N새글](https://www.all-con.co.kr/view/contest/543112?page=1&sortname=cl_order&sortorder=asc&t=1&ct=&sc=&tg=) | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) |

### Q05. 농촌에서 일손을 돕고 여행도 할 수 있는 청년 활동을 찾고 있어

공유 키워드: `농촌, 일손, 여행, 청년, 활동`. 의미 질의: 농촌 일손 돕기 및 여행 청년 활동.
공유 필터: `{"category": "activity", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

실행 상태: needs_clarification. 확인 요청: 청년.

### Q06. 주식이나 금융상품을 잘 몰라서 기초 금융 지식을 배울 수 있는 교육을 찾고 있어

공유 키워드: `기초 금융 지식, 교육, 주식, 금융상품`. 의미 질의: 주식이나 금융상품을 잘 몰라서 기초 금융 지식을 배울 수 있는 교육을 찾고 있어.
공유 필터: `{"category": "activity", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | ★ [성동청소년문화의집 <MZ마음상담소> 금융경제교육 '금융 지식 빌드업 클래스' 참가자 모집](https://www.allforyoung.com/posts/88262) | ★ [성동청소년문화의집 <MZ마음상담소> 금융경제교육 '금융 지식 빌드업 클래스' 참가자 모집](https://www.allforyoung.com/posts/88262) | ★ [성동청소년문화의집 <MZ마음상담소> 금융경제교육 '금융 지식 빌드업 클래스' 참가자 모집](https://www.allforyoung.com/posts/88262) |
| 2 | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) |
| 3 | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) | [한국보건복지인재원 국제협력세미나(아카데미)](https://www.allforyoung.com/posts/88248) | [\[EF Korea\] 2026 EF 어학연수 대학생 유튜브 크리에이터 모집](https://www.campuspick.com/activity/view?id=36299) |
| 4 | [<부산대 자율상권 청년 상권 소통 LAB> 청년연구팀 모집](https://www.campuspick.com/activity/view?id=36313) | [\[EF Korea\] 2026 EF 어학연수 대학생 유튜브 크리에이터 모집](https://www.campuspick.com/activity/view?id=36299) | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) |
| 5 | [\[EF Korea\] 2026 EF 어학연수 대학생 유튜브 크리에이터 모집](https://www.campuspick.com/activity/view?id=36299) | [「2026 블록체인 진흥주간」 취업 컨설팅 참가자 모집 (~10.30)](https://www.allforyoung.com/posts/88237) | [<부산대 자율상권 청년 상권 소통 LAB> 청년연구팀 모집](https://www.campuspick.com/activity/view?id=36313) |

### Q07. 배움이 필요한 성인을 가르치는 자원교사 활동을 하고 싶어

공유 키워드: `성인, 자원교사, 활동`. 의미 질의: 배움이 필요한 성인을 가르치는 자원교사 활동.
공유 필터: `{"category": "activity", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | ★ [✨푸른어머니학교 자원교사 모집✨](https://www.campuspick.com/activity/view?id=36322) | ★ [✨푸른어머니학교 자원교사 모집✨](https://www.campuspick.com/activity/view?id=36322) | ★ [✨푸른어머니학교 자원교사 모집✨](https://www.campuspick.com/activity/view?id=36322) |
| 2 | [2026년 용산특강 제39강 일일 서포터즈 모집](https://www.campuspick.com/activity/view?id=36330) | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) | [2026년 용산특강 제39강 일일 서포터즈 모집](https://www.campuspick.com/activity/view?id=36330) |
| 3 | [아트부산 DEFINE SEOUL 글로벌 SNS 운영 서포터즈 모집](https://www.campuspick.com/activity/view?id=36324) | [품앗이공연예술축제 자원활동가](https://www.campuspick.com/activity/view?id=36300) | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) |
| 4 | [\[타라티피에스\] 툴디 서포터즈 14기 모집(~26/10/11)](https://www.campuspick.com/activity/view?id=36309) | [2026년 용산특강 제39강 일일 서포터즈 모집](https://www.campuspick.com/activity/view?id=36330) | [아트부산 DEFINE SEOUL 글로벌 SNS 운영 서포터즈 모집](https://www.campuspick.com/activity/view?id=36324) |
| 5 | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) | [아트부산 DEFINE SEOUL 글로벌 SNS 운영 서포터즈 모집](https://www.campuspick.com/activity/view?id=36324) | [품앗이공연예술축제 자원활동가](https://www.campuspick.com/activity/view?id=36300) |

### Q08. 자기소개서와 면접 준비에 도움받을 수 있는 취업 컨설팅을 찾고 있어

공유 키워드: `자기소개서, 면접, 취업 컨설팅`. 의미 질의: 자기소개서와 면접 준비에 도움받을 수 있는 취업 컨설팅을 찾고 있어.
공유 필터: `{"category": "job", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | 결과 없음 | [㈜솔탑 2026년도 위성/항공/경영 분야 신입/경력 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50073512?Oem_Code=C1&PageGbn=ST&sc=419) | [㈜솔탑 2026년도 위성/항공/경영 분야 신입/경력 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50073512?Oem_Code=C1&PageGbn=ST&sc=419) |
| 2 | 결과 없음 | [비상교육 인재 상시 영입](https://www.jobkorea.co.kr/Recruit/GI_Read/50077035?Oem_Code=C1&PageGbn=ST&sc=419) | [비상교육 인재 상시 영입](https://www.jobkorea.co.kr/Recruit/GI_Read/50077035?Oem_Code=C1&PageGbn=ST&sc=419) |
| 3 | 결과 없음 | [메타넷사스 2025 신입 인턴 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50085935?Oem_Code=C1&PageGbn=ST&sc=419) | [메타넷사스 2025 신입 인턴 채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50085935?Oem_Code=C1&PageGbn=ST&sc=419) |
| 4 | 결과 없음 | [2026 대보그룹 신입사원 공개채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50011817?Oem_Code=C1&PageGbn=ST&sc=419) | [2026 대보그룹 신입사원 공개채용](https://www.jobkorea.co.kr/Recruit/GI_Read/50011817?Oem_Code=C1&PageGbn=ST&sc=419) |
| 5 | 결과 없음 | [\[본사\] 안전유리 수주/판촉 직무 신입 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=54970885&t_category=public_calendar) | [\[본사\] 안전유리 수주/판촉 직무 신입 채용](https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=54970885&t_category=public_calendar) |

### Q09. 제주 호텔에서 조리 업무로 일할 수 있는 채용을 찾고 있어

공유 키워드: `제주, 호텔, 조리, 채용`. 의미 질의: 제주 호텔 조리 채용.
공유 필터: `{"category": "job", "region": "JEJU", "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | 결과 없음 | 결과 없음 | 결과 없음 |
| 2 | 결과 없음 | 결과 없음 | 결과 없음 |
| 3 | 결과 없음 | 결과 없음 | 결과 없음 |
| 4 | 결과 없음 | 결과 없음 | 결과 없음 |
| 5 | 결과 없음 | 결과 없음 | 결과 없음 |

### Q10. 대학생이 물환경 문제를 정책이나 기술로 해결하는 공모전을 찾고 있어

공유 키워드: `물환경, 정책, 기술, 해결, 공모전`. 의미 질의: 대학생이 물환경 문제를 정책이나 기술로 해결하는 공모전을 찾고 있어.
공유 필터: `{"category": "contest", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

실행 상태: needs_clarification. 확인 요청: 물환경 문제 해결.

### Q11. 해외 어학연수를 하면서 유튜브 영상을 만드는 대학생 활동을 찾고 있어

공유 키워드: `해외 어학연수, 유튜브 영상, 대학생 활동`. 의미 질의: 해외 어학연수를 하면서 유튜브 영상을 만드는 대학생 활동.
공유 필터: `{"category": "activity", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

실행 상태: needs_clarification. 확인 요청: 해외 어학연수 병행, 유튜브 영상 제작.

### Q12. UX/UI 실무를 경험할 수 있는 인턴 프로그램을 찾고 있어

공유 키워드: `UX/UI, 실무, 인턴, 프로그램`. 의미 질의: UX/UI 실무 경험 인턴 프로그램.
공유 필터: `{"category": "internship", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | 결과 없음 | 결과 없음 | 결과 없음 |
| 2 | 결과 없음 | 결과 없음 | 결과 없음 |
| 3 | 결과 없음 | 결과 없음 | 결과 없음 |
| 4 | 결과 없음 | 결과 없음 | 결과 없음 |
| 5 | 결과 없음 | 결과 없음 | 결과 없음 |

### Q13. 양자컴퓨터 오류 정정을 연구하는 공모전을 찾고 있어

공유 키워드: `양자컴퓨터, 오류 정정, 연구, 공모전`. 의미 질의: 양자컴퓨터 오류 정정 연구 공모전.
공유 필터: `{"category": "contest", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) |
| 2 | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) | [\[방송미디어통신위원회\] 생성형 AI 위험성 찾기 이벤트 시즌3](https://www.campuspick.com/contest/view?id=36243) | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) |
| 3 | [5극3특 AI 미래영상 공모전](https://www.campuspick.com/contest/view?id=36354) | [그림심어, 굿즈난다 굿즈 공모전](https://www.campuspick.com/contest/view?id=36317) | [K-아이웨어 숏폼 영상 공모전](https://www.campuspick.com/contest/view?id=36235) |
| 4 | [제28회 말 사진·AI 이미지 공모전 「찰나의 말, 영원한 이야기」](https://www.campuspick.com/contest/view?id=36345) | [2026 POSTECH OIBC 빅데이터 경진대회](https://www.campuspick.com/contest/view?id=36306) | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) |
| 5 | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) | [🌊 \[기후에너지환경부\] 제13회 대학생 물환경 정책·기술 공모전 참가자](https://www.campuspick.com/contest/view?id=36327) | [\[방송미디어통신위원회\] 생성형 AI 위험성 찾기 이벤트 시즌3](https://www.campuspick.com/contest/view?id=36243) |

### Q14. 심해 잠수 자격증을 취득할 수 있는 교육 활동을 찾고 있어

공유 키워드: `심해, 잠수, 자격증, 교육, 활동`. 의미 질의: 심해 잠수 자격증 취득 교육 활동.
공유 필터: `{"category": "activity", "region": null, "deadline_after": null, "deadline_before": null, "include_expired": false, "min_benefit": null, "max_benefit": null}`.

| 순위 | 키워드 | 벡터 | 공식 혼합 |
|---:|---|---|---|
| 1 | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) |
| 2 | [2026년 용산특강 제39강 일일 서포터즈 모집](https://www.campuspick.com/activity/view?id=36330) | [한국보건복지인재원 국제협력세미나(아카데미)](https://www.allforyoung.com/posts/88248) | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) |
| 3 | [부트캠프 지원해서 지원금 받고 심리 회복도 할 사람 여기 모여라~!](https://www.campuspick.com/activity/view?id=36318) | [\[대한민국청소년의회\] 교육운영국 청소년 심리학자 멘토 (자원봉사형 인턴)](https://www.campuspick.com/activity/view?id=36321) | [2026년 용산특강 제39강 일일 서포터즈 모집](https://www.campuspick.com/activity/view?id=36330) |
| 4 | [아트부산 DEFINE SEOUL 글로벌 SNS 운영 서포터즈 모집](https://www.campuspick.com/activity/view?id=36324) | [\[EF Korea\] 2026 EF 어학연수 대학생 유튜브 크리에이터 모집](https://www.campuspick.com/activity/view?id=36299) | [\[EF Korea\] 2026 EF 어학연수 대학생 유튜브 크리에이터 모집](https://www.campuspick.com/activity/view?id=36299) |
| 5 | [\[타라티피에스\] 툴디 서포터즈 14기 모집(~26/10/11)](https://www.campuspick.com/activity/view?id=36309) | [\[문체부X아르떼\] 청년예술인문캠프 참여자 모집](https://www.campuspick.com/activity/view?id=36310) | [✨푸른어머니학교 자원교사 모집✨](https://www.campuspick.com/activity/view?id=36322) |

## 원시 결과와 한계

[기계 판독용 결과 JSON](../logs/rag-search-comparison-results.json)에 질문·사전 목표 ID·실제 모델 해석·상위 결과 ID/URL·반복별 시간·데이터 해시·MongoDB 인덱스 구성·별도 진단 결과·최초 실패 이력을 저장했다. 벡터 DB의 접속 생성 비용도 로컬 시간에 포함된다.

이 실험은 검색 후보의 순위를 비교한다. 자격 판정의 정확성, 모든 관련 공고의 회수율, 생성 설명의 사실성, 인용 검증, 실제 지원 가능 여부는 입증하지 않는다. 최신 원문에 대한 확인과 별도 정답셋 평가는 여전히 필요하다.
