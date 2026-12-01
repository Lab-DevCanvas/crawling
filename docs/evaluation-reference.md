# 평가 지표 레퍼런스

> **이 문서는 자동 생성됩니다.** `pipelines/evaluation_metrics.toml`로부터 `scripts/gen_evaluation_report.py`가 만든 파일이다 — 손으로 고치지 않는다. 선언이 바뀌면 `python scripts/gen_evaluation_report.py`로 재생성한다(`tests/unit/test_evaluation_reference_docs.py`가 어긋남을 감지한다).

## collection

| 지표 | 좋은 방향 | 최소 표본 | 잡음 바닥 | 차단 경계(비율) | 차단 경계(절대) | 정답집 필요 | 예산 필요 | 사람 확인 전까지 지표판 |
|---|---|---|---|---|---|---|---|---|
| `collection.source_success_rate` | higher_is_better | 13 | 0 | 0.05 | 0.07 | 아니오 | 아니오 | 아니오 |
| `collection.zero_item_sources` | lower_is_better | 13 | 0 | 0 | 0.5 | 아니오 | 아니오 | 아니오 |
| `collection.required_field_fill` | higher_is_better | 5 | 0.02 | 0.1 | 0.1 | 아니오 | 아니오 | 아니오 |
| `collection.detail_loss_rate` | lower_is_better | 50 | 0.02 | 0.5 | 0.1 | 아니오 | 아니오 | 아니오 |
| `collection.duplicate_rate` | lower_is_better | 50 | 0 | 0 | 0.001 | 아니오 | 아니오 | 아니오 |
| `collection.freshness_lag_p90` | lower_is_better | 20 | 24 | 1 | 48 | 아니오 | 아니오 | 아니오 |

선언된 지표: 6개

## indexing

| 지표 | 좋은 방향 | 최소 표본 | 잡음 바닥 | 차단 경계(비율) | 차단 경계(절대) | 정답집 필요 | 예산 필요 | 사람 확인 전까지 지표판 |
|---|---|---|---|---|---|---|---|---|
| `indexing.index_loss_rate` | lower_is_better | 100 | 0 | 0 | 0.01 | 아니오 | 아니오 | 아니오 |

선언된 지표: 1개

## refinement

| 지표 | 좋은 방향 | 최소 표본 | 잡음 바닥 | 차단 경계(비율) | 차단 경계(절대) | 정답집 필요 | 예산 필요 | 사람 확인 전까지 지표판 |
|---|---|---|---|---|---|---|---|---|
| `refinement.field_f1_strict` | higher_is_better | 100 | 0.02 | 0.1 | 0.05 | 예 | 아니오 | 아니오 |
| `refinement.field_f1_lenient` | higher_is_better | 100 | 0.02 | 0.1 | 0.05 | 예 | 아니오 | 아니오 |
| `refinement.correct_abstention_rate` | higher_is_better | 30 | 0.05 | 0.2 | 0.1 | 예 | 아니오 | 아니오 |
| `refinement.record_exact_match` | higher_is_better | 20 | 0.05 | 0.3 | 0.15 | 예 | 아니오 | 아니오 |

선언된 지표: 4개

## rag

| 지표 | 좋은 방향 | 최소 표본 | 잡음 바닥 | 차단 경계(비율) | 차단 경계(절대) | 정답집 필요 | 예산 필요 | 사람 확인 전까지 지표판 |
|---|---|---|---|---|---|---|---|---|
| `rag.recall_at_k` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 아니오 |
| `rag.precision_at_k` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 아니오 |
| `rag.unjudged_at_k` | lower_is_better | 30 | 0.05 | 0.5 | 0.3 | 예 | 아니오 | 아니오 |
| `rag.empty_result_correctness` | higher_is_better | 3 | 0 | 0 | 0.3 | 예 | 아니오 | 아니오 |
| `rag.citation_integrity` | higher_is_better | 20 | 0 | 0 | 0.01 | 아니오 | 아니오 | 아니오 |
| `rag.correct_answer_loss` | lower_is_better | 30 | 0.05 | 0.3 | 0.1 | 예 | 아니오 | 아니오 |
| `rag.candidate_attrition` | higher_is_better | 30 | 0.05 | 0.3 | 0.2 | 아니오 | 아니오 | 아니오 |
| `rag.stage_llm_latency_p95` | lower_is_better | 30 | 300 | 0.3 | 800 | 아니오 | 아니오 | 아니오 |
| `rag.first_answer_latency_p95` | lower_is_better | 20 | 300 | 0.3 | 1000 | 아니오 | 아니오 | 아니오 |
| `rag.complete_latency_p95` | lower_is_better | 20 | 500 | 0.3 | 2000 | 아니오 | 아니오 | 아니오 |
| `rag.retrieved_evidence_coverage` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 예 |
| `rag.context_evidence_coverage` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 예 |
| `rag.required_fact_accuracy` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 예 |
| `rag.unverifiable_claim_rate` | lower_is_better | 30 | 0.03 | 0.5 | 0.05 | 아니오 | 아니오 | 예 |
| `rag.unfounded_assertion_rate` | lower_is_better | 10 | 0.05 | 0.3 | 0.1 | 예 | 아니오 | 예 |
| `rag.unnecessary_withholding_rate` | lower_is_better | 20 | 0.05 | 0.3 | 0.1 | 예 | 아니오 | 예 |
| `rag.top_fit_hit_rate` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 예 |
| `rag.top_fit_ratio` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 예 | 아니오 | 예 |
| `rag.unavailable_exposure_rate` | lower_is_better | 30 | 0.02 | 0.3 | 0.05 | 예 | 아니오 | 예 |
| `rag.unverified_shown_as_applicable` | lower_is_better | 20 | 0 | 0 | 0.02 | 아니오 | 아니오 | 예 |
| `rag.card_field_error_rate` | lower_is_better | 40 | 0.02 | 0.3 | 0.05 | 아니오 | 아니오 | 예 |
| `rag.answer_faithfulness` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 아니오 | 예 | 아니오 |
| `rag.answer_relevancy` | higher_is_better | 30 | 0.05 | 0.1 | 0.07 | 아니오 | 예 | 아니오 |

선언된 지표: 23개

