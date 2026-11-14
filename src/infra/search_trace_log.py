"""검색 기록을 로그로 내보내는 구현. 저장소가 생기기 전까지 쓰는 가장 싼 자리다.

## 왜 먼저 로그인가

기록을 **쓰는 쪽**(검색 경로)과 **담는 쪽**(저장소)을 한 번에 지으면, 저장소가 흔들릴 때
검색 경로까지 의심해야 한다. Port가 있으므로 담는 자리는 나중에 바꿔 끼울 수 있다 — 먼저
로그로 내보내 "무엇이 남는가"를 눈으로 확인하고, 그다음 저장소를 붙인다.

## 무엇을 남기지 않는가

**질문 본문과 공고 원문은 남기지 않는다.** 여기서 남기는 것은 단계 이름과 공고 식별자와 시간뿐
이고, 공고 식별자는 공개 API가 이미 내보내는 값이다. 사용자가 쓴 글과 공급자에게 보낸 글은
보존 기간·접근 통제가 필요한 자료라, 그것은 저장소가 생길 때 **별도 자리**로 간다.
"""

import json
import logging

from src.core.types.search_trace import SearchTrace

logger = logging.getLogger("taco_infocroll.api")


class LoggingSearchTrace:
    """기록을 한 줄의 JSON으로 남긴다.

    한 줄로 모으는 이유: 단계가 여러 줄로 흩어지면 요청 하나를 되짚을 때 줄을 모아야 하고,
    로그가 섞이는 환경에서 그 모으기가 틀릴 수 있다.
    """

    def record(self, trace: SearchTrace) -> None:
        logger.info(
            "ai_search_trace %s",
            json.dumps(
                {
                    "request_id": trace.request_id,
                    "correlation_id": trace.correlation_id,
                    "variant": trace.variant,
                    "source": trace.source,
                    "status": trace.status,
                    "retrieval_mode": trace.retrieval_mode,
                    "total_ms": round(trace.total_ms),
                    "stages": [
                        {
                            "name": stage.name,
                            "entered": list(stage.entered),
                            "left": list(stage.left),
                            "elapsed_ms": None
                            if stage.elapsed_ms is None
                            else round(stage.elapsed_ms),
                        }
                        for stage in trace.stages
                    ],
                },
                ensure_ascii=False,
            ),
        )
