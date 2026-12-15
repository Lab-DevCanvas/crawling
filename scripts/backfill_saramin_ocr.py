"""사람인 단일 포스터 검토와 승인한 결과 보충.

실행법: python -m scripts.backfill_saramin_ocr ID --preview 또는 --apply SHA256
인식은 src.infra.vision_ocr, 공통 변환은 src.core.services.collection.collected_content가 맡는다.
"""

import argparse
import hashlib
from pathlib import Path

from scripts.console import force_utf8_output
from scripts.env_file import load_env_file
from src.core.ports.poster_ocr import PosterOCR
from src.core.services.collection.collected_content import collected_content
from src.infra.db import get_batch_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.poster_repository import BudgetedOCR
from src.infra.repositories.raw_repository import RawRepository
from src.infra.vision_ocr import VisionOCR, download_poster
from src.shared.config import get_settings


def review(image: bytes, engine: PosterOCR, folder: Path, approved: str | None) -> str:
    key = hashlib.sha256(image).hexdigest()
    path = folder / (key + ".txt")
    if not path.exists():
        if approved:
            raise ValueError("미리보기 필요")
        text = engine.recognize(image)
        if not text.strip():
            raise ValueError("빈 본문")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open("x", encoding="utf8") as out:
            out.write(text)
    data = path.read_bytes()
    text = data.decode().strip()
    digest = hashlib.sha256(image + b"\0" + data).hexdigest()
    if approved is not None and (approved != digest or not text):
        raise ValueError("검토 결과 불일치")
    print(path, digest, len(text))
    return text


def main() -> None:
    force_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("native_id")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--apply", metavar="SHA256")
    args = parser.parse_args()
    load_env_file()
    db = get_batch_db()
    raw = RawRepository(db, "saramin", ensure_indexes=False)
    item = raw.find_by_native_id(args.native_id)
    if not item:
        parser.error("공고 없음")
    if not item.get("detail_text"):
        urls = item.get("body_image_urls") or []
        if len(urls) != 1:
            parser.error("단일 이미지 공고만 지원")
        limit = get_settings().poster_ocr_monthly_limit
        engine: PosterOCR = VisionOCR()
        if limit > 0:
            engine = BudgetedOCR(db, engine, limit)
        text = review(
            download_poster(urls[0]),
            engine,
            Path.home() / ".cache" / "saramin-ocr",
            args.apply,
        )
        if args.preview:
            return
        item = raw.fill_missing_details(args.native_id, {"detail_text": text}, expected_images=urls)
    elif args.preview:
        print("기존 본문 유지")
        return
    print(
        ActivityRepository(db).fill_collected_content(
            "saramin", args.native_id, collected_content("saramin", item), {}, dry_run=False
        )
    )


if __name__ == "__main__":
    main()
