"""로컬 합성 데이터의 AI 추천→비교→계획을 실제 HTTP로 검증한다.

실행: python scripts/verify_ai_local.py --url http://127.0.0.1:8000
주의: Gemini를 최대 3턴 호출한다. 모델 API 비용/한도가 사용된다. 요청 처리 로직은 API에 있다.
"""

import argparse
from urllib.parse import urlparse

import httpx


def main(url: str) -> None:
    if urlparse(url).hostname not in ("127.0.0.1", "localhost"):
        raise SystemExit("이 검증은 로컬 서버에서만 실행합니다.")
    messages = [
        ("데이터 분석 공모전을 추천해줘", "recommend"),
        ("방금 추천한 공고들을 비교해줘", "compare"),
        ("그 공고들의 지원 계획을 만들어줘", "plan"),
    ]
    history: list[dict] = []
    ids: list[str] = []
    with httpx.Client(timeout=40) as client:
        for message, mode in messages:
            response = client.post(
                url.rstrip("/") + "/ai/search",
                json={
                    "message": message,
                    "history": history[-6:],
                    "previous_result_ids": ids,
                },
            )
            if response.status_code != 200:
                body = response.json()
                raise SystemExit(f"검증 중단: HTTP {response.status_code}, {body.get('code')}")
            result = response.json()
            print(
                f"mode={result['mode']} status={result['status']} retrieval={result['retrieval_mode']} "
                f"cards={len(result['results'])} comparisons={len(result['comparisons'])} plan={len(result['plan'])}"
            )
            if result["mode"] != mode or result["status"] != "ok" or not result["results"]:
                raise SystemExit("검증 미완료: 기대 모드/성공 상태/카드를 확인하세요.")
            if mode == "compare" and len(result["comparisons"]) < 2:
                raise SystemExit("비교 결과가 부족합니다.")
            if mode == "plan" and not result["plan"]:
                raise SystemExit("지원 계획이 없습니다.")
            history.extend(
                [
                    {"role": "user", "text": message},
                    {"role": "assistant", "text": result["answer"][:2000]},
                ]
            )
            ids = [card["detail_id"] for card in result["results"]]
    print("로컬 3턴 검증 통과. 실제 공고 검색 품질 평가는 별도입니다.")


from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    main(parser.parse_args().url)
