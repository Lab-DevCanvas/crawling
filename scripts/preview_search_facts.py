"""공개 원문 표본의 검색 정제 제안을 검증하여 파일로 저장한다. DB에는 쓰지 않는다.

실행: python scripts/preview_search_facts.py --input /tmp/samples.json --output /tmp/facts.json
입력은 detail_id/source_version/text 항목의 배열이다. 검증 로직은 search_fact_validation에 있다.
"""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.variant_cli import index_settings_or_exit  # noqa: E402
from src.core.services.search_fact_validation import validate_search_facts  # noqa: E402
from src.infra.ai_google import GoogleAI  # noqa: E402
from src.shared.config import get_settings  # noqa: E402


async def main(input_path: Path, output_path: Path, limit: int) -> None:
    settings = get_settings()
    index = index_settings_or_exit(settings.search_variant)
    google = GoogleAI(
        settings.google_ai_studio_api_key,
        settings.ai_query_model,
        settings.ai_generation_model,
        index.model,
        index.dimension,
        settings.ai_provider_timeout_seconds,
        base_url=settings.google_generative_base_url,
    )
    samples = json.loads(input_path.read_text(encoding="utf-8"))[:limit]
    rows = []
    for sample in samples:
        facts = await google.extract_search_facts(sample["text"])
        rows.append(
            {
                "detail_id": sample["detail_id"],
                "source_version": sample["source_version"],
                "proposal": asdict(facts),
                "validated": validate_search_facts(facts, sample["text"]),
                "status": "preview_only",
            }
        )
        output_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        print(f"validated {len(rows)}/{len(samples)}", flush=True)
        await asyncio.sleep(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=10)
    args = parser.parse_args()
    asyncio.run(main(args.input, args.output, args.limit))
