"""포스터 캐시와 본문을 대조하고 새 판독만 교차 검증한다.

실행법: python -m scripts.audit_posters
교정 기준은 poster_review, 원문 보존과 색인 이벤트는 ActivityRepository가 담당한다.
"""

import logging
from collections import Counter, defaultdict
from hashlib import sha256
from time import monotonic

from scripts.console import force_utf8_output
from scripts.env_file import load_env_file
from scripts.retry_posters import SOURCES
from src.core.services.collection.poster_review import correct_poster, suspicious
from src.infra.db import get_batch_db
from src.infra.local_ocr import TesseractOCR
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.poster_repository import PosterAudits, VerifiedPosters
from src.infra.repositories.raw_repository import RawRepository
from src.infra.vision_ocr import poster_candidate
from src.shared.config import get_settings


def match_images(body: str, index: dict[str, list[tuple[str, str]]]) -> list[str]:
    """전체 본문을 순서대로 설명할 수 있는 캐시 조합만 사용한다."""
    ids: list[str] = []
    while body and len(ids) < 8:
        matches = [
            (len(text), key)
            for text, key in index.get(body[:32], []) + index.get("", [])
            if body == text or body.startswith(text + "\n")
        ]
        if not matches:
            return []
        size, key = max(matches)
        ids.append(key)
        body = body[size:].strip()
    return [] if body else ids


def candidates(db, texts: dict[str, str]):
    repo = ActivityRepository(db)
    index: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key, text in texts.items():
        index[text[:32] if len(text) >= 32 else ""].append((text, key))
    found = []
    for doc in repo.poster_candidates(SOURCES):
        body = doc["collected_content"]["description"]
        prior = doc.get("_poster_review") or {}
        if (
            len(body) < 80
            or body == prior.get("description")
            or (prior and prior.get("signature") == repo.poster_signature(doc))
        ):
            continue
        keys = match_images(body, index)
        if keys and body == "\n".join(texts[k] for k in keys) and repo.poster_signature(doc):
            found.append((doc, keys))
    return sorted(found, key=lambda x: not suspicious(x[0]["collected_content"]["description"]))


def audit_key(doc: dict, keys: list[str]) -> str:
    return (
        str(doc["_id"])
        + ":"
        + str(ActivityRepository.poster_signature(doc))
        + ":"
        + sha256("".join(keys).encode()).hexdigest()
    )


def audit(db, read, download, *, seconds: int = 600) -> Counter:
    deadline = monotonic() + seconds
    stats: Counter[str] = Counter()
    jobs = PosterAudits(db)
    repo = ActivityRepository(db)
    texts = jobs.texts()
    for doc, keys in candidates(db, texts):
        if monotonic() >= deadline:
            break
        key = audit_key(doc, keys)
        if not jobs.claim(key):
            continue
        raw = (
            RawRepository(db, doc["source"], ensure_indexes=False).find_by_native_id(
                doc["source_native_id"]
            )
            or {}
        )
        urls = raw.get("body_image_urls") or []
        body = doc["collected_content"]["description"]
        status = "unavailable"
        results: dict[str, tuple[str, str]] = {}
        for url in dict.fromkeys(urls[:8]):
            if monotonic() >= deadline:
                break
            try:
                image = download(url)
                if not image:
                    continue
                digest = sha256(image).hexdigest()
                if digest in keys and digest not in results:
                    results[digest] = read(image)
                if all(k in results for k in keys):
                    break
            except Exception as exc:
                logging.warning("poster_audit id=%s error=%s", doc["_id"], type(exc).__name__)
        if all(k in results for k in keys):
            original = body
            body = "\n".join(correct_poster(texts[k], *results[k], doc["title"]) for k in keys)
            if body != original:
                status = "corrected" if repo.apply_poster_review(doc, body) else "conflict"
            else:
                status = "uncertain" if suspicious(body) else "checked"
        jobs.finish(key, status)
        stats[status] += 1
    return stats


def main() -> None:
    force_utf8_output()
    load_env_file()
    if get_settings().poster_ocr_monthly_limit <= 0:
        print("poster_audit disabled")
        return
    db = get_batch_db()
    verified = VerifiedPosters(db)
    print(
        "poster_audit",
        dict(
            audit(
                db, TesseractOCR().cross_read, lambda url: poster_candidate(url, verified=verified)
            )
        ),
    )


if __name__ == "__main__":
    main()
