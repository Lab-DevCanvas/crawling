"""수집 컨테이너에서 한국어·영어 포스터를 읽는다. 파일과 외부 API를 쓰지 않는다."""

import re
import subprocess
from io import BytesIO
from time import monotonic

from PIL import Image


class TesseractOCR:
    """긴 포스터는 분할해 인식하고 CPU와 처리 시간을 제한한다."""

    def recognize(self, image: bytes) -> str:
        pages = []
        with Image.open(BytesIO(image), formats=("JPEG", "PNG")) as source:
            # 대형 JPEG는 픽셀을 펼치기 전에 디코더에서 축소해 메모리 상한을 지킨다.
            if source.format == "JPEG" and source.width > 2400:
                source.draft("L", (1100, 1))
            width, height = source.size
            if width * height > 16_000_000 or width > 5000 or height > 24000:
                raise ValueError("로컬 인식 이미지 크기 초과")
            deadline = monotonic() + (150 if height > 4000 else 60)
            for top in range(0, height, 2000):
                tile = source.crop((0, top, width, min(height, top + 2000)))
                if tile.has_transparency_data:
                    tile = tile.convert("RGBA")
                    white = Image.new("RGB", tile.size, "white")
                    white.paste(tile, mask=tile.getchannel("A"))
                    tile = white
                gray = tile.convert("L")
                scale = min(2.0, (1100 if height > 4000 else 1500) / width)
                page = gray.resize((int(width * scale), max(1, int(gray.height * scale))))
                data = BytesIO()
                page.save(data, format="PPM")
                result = subprocess.run(
                    ["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "6"],
                    input=data.getvalue(),
                    capture_output=True,
                    check=True,
                    timeout=max(0.01, deadline - monotonic()),
                    env={"OMP_THREAD_LIMIT": "1"},
                )
                pages.append(result.stdout.decode("utf-8").strip())
        # 장식 무늬에서 나온 기호 행과 표의 긴 공백을 제거한다.
        lines = (" ".join(line.split()) for page_text in pages for line in page_text.splitlines())
        text = "\n".join(line for line in lines if re.search(r"[가-힣]{2}|[a-zA-Z0-9]{3}", line))
        if not text or len(text) >= 60000:
            raise ValueError("로컬 인식 결과 없음 또는 길이 초과")
        return text
