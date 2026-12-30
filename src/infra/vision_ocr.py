"""공개 공고 이미지 다운로드와 Google Vision 문서 인식. 재시도로 중복 청구하지 않는다."""

import base64
import logging
import re
import ssl
from io import BytesIO
from urllib.parse import unquote, urlsplit

import google.auth
import httpx
from google.auth.transport.requests import Request
from PIL import Image

from src.infra.repositories.poster_repository import VerifiedPosters
from src.shared.config import get_settings

_PARTNER = re.compile(
    r"https://(?:www\.peoplenjob\.com/attachments/App-Models-Job/thumbnail/[\w-]+/full\.png(?:\?from=upload)?"
    r"|[ig]\.ifh\.cc/[a-zA-Z0-9]+\.jpg"
    r"|sgimage\.netmarble\.com/images/netmarble/recruitManage/\d{8}/[\w-]+\.jpg"
    r"|jinair\.recruiter\.co\.kr/upload/\d+/image/\d{6}/[\w-]+\.png"
    r"|campus\.domeggook\.com/data/editor/\d{4}/[\w-]+\.(?:png|jpg|gif))",
    re.ASCII,
)


def download_poster(url: str) -> bytes:
    partner = _PARTNER.fullmatch(url)
    if not partner and not url.startswith(
        (
            "https://media-cdn.linkareer.com/",
            "https://cdn.allforyoung.com/media/editor/",
            "https://pds.saramin.co.kr/recruit/",
            "https://www.saraminimage.co.kr/recruit/",
            "https://www.lsmecapion.com/data/editor/",
            "https://imgraph.jobkorea.co.kr/images/",
            "https://file1.jobkorea.co.kr/",
            "https://file2.jobkorea.co.kr/",
        )
    ):
        raise ValueError("허용되지 않은 이미지 주소")
    referer = "https://www.jobkorea.co.kr/"
    if partner:
        referer = f"https://{urlsplit(url).hostname}/"
    elif url.startswith("https://www.lsmecapion.com/data/editor/"):
        if not re.fullmatch(
            r"/data/editor/[0-9]{4}/[a-zA-Z0-9_-]+\.(?:png|jpe?g)", urlsplit(url).path, re.I
        ):
            raise ValueError("허용되지 않은 포스터 경로")
        referer = "https://www.lsmecapion.com/"
    elif url.startswith("https://media-cdn.linkareer.com/"):
        referer = "https://linkareer.com/"
    elif url.startswith("https://cdn.allforyoung.com/"):
        referer = "https://www.allforyoung.com/"
    elif url.startswith(("https://pds.saramin.co.kr/", "https://www.saraminimage.co.kr/")):
        referer = "https://www.saramin.co.kr/"
    data = bytearray()
    with httpx.stream(
        "GET",
        url,
        headers={
            "Referer": referer,
            "User-Agent": "Mozilla/5.0",
        },
        timeout=25,
        follow_redirects=False,
    ) as response:
        if url.startswith("https://i.ifh.cc/") and response.status_code in (301, 302, 307, 308):
            target = url.replace("https://i.ifh.cc/", "https://g.ifh.cc/", 1)
            if response.headers.get("location") == target:
                return download_poster(target)
        response.raise_for_status()
        for chunk in response.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > (
                12_000_000 if url.startswith("https://media-cdn.linkareer.com/") else 7_000_000
            ):
                raise ValueError("이미지 크기 초과")
    if url.endswith(".gif") and partner:
        with Image.open(BytesIO(data), formats=("GIF",)) as frame:
            if frame.width * frame.height > 4_000_000:
                raise ValueError("GIF 크기 초과")
            png = BytesIO()
            frame.convert("RGBA").save(png, format="PNG")
            return png.getvalue()
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise ValueError("PNG 또는 JPEG가 아님")
    return bytes(data)


def poster_candidate(url: str, *, verified: VerifiedPosters | None = None) -> bytes | None:
    """정기 수집에서만 장식 이미지와 가로 배너를 인식 요청 전에 제외한다."""
    name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    if re.search(
        r"(?:^|[._ -])(?:logo|icon|banner|divider|spacer|button|로고|배너|아이콘)\d*(?:[._ -]|$)",
        name,
        re.I,
    ):
        return None
    corporate = url.startswith("https://www.lsmecapion.com/data/editor/")
    try:
        data = download_poster(url)
    except httpx.ConnectError as error:
        cause: BaseException | None = error
        while cause and not isinstance(cause, ssl.SSLCertVerificationError):
            cause = cause.__cause__ or cause.__context__
        if not cause:
            raise
        cached = verified.get(url) if corporate and verified else None
        logging.getLogger(__name__).warning(
            "poster_tls host=%s cached=%s", urlsplit(url).hostname, bool(cached)
        )
        if not cached:
            raise
        data = cached
    else:
        if corporate and verified:
            verified.save(url, data)
    with Image.open(BytesIO(data), formats=("JPEG", "PNG")) as image:
        width, height = image.size
    if min(width, height) < 180 or width >= height * 4:
        return None
    return data


class VisionOCR:
    def recognize(self, image: bytes) -> str:
        settings = get_settings()
        base = settings.google_vision_base_url.rstrip("/")
        if settings.google_vision_api_key:
            if base != "https://vision.googleapis.com/v1":
                raise ValueError("Vision 키는 공식 API에서만 사용 가능")
            headers = {"X-Goog-Api-Key": settings.google_vision_api_key}
        else:
            if not settings.google_cloud_project:
                raise ValueError("GOOGLE_CLOUD_PROJECT 필요")
            creds, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            creds.refresh(Request())
            headers = {
                "Authorization": f"Bearer {creds.token}",
                "x-goog-user-project": settings.google_cloud_project,
            }
        response = httpx.post(
            base + "/images:annotate",
            headers=headers,
            json={
                "requests": [
                    {
                        "image": {"content": base64.b64encode(image).decode()},
                        "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
                        "imageContext": {"languageHints": ["ko", "en"]},
                    }
                ]
            },
            timeout=60,
        )
        response.raise_for_status()
        result = response.json()["responses"][0]
        if "error" in result:
            raise ValueError("이미지 인식 실패")
        return str(result.get("fullTextAnnotation", {}).get("text", "")).strip()
