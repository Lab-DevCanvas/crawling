"""수집 컨테이너에서 한국어·영어 포스터를 읽는다. 파일과 외부 API를 쓰지 않는다."""

import re
import subprocess
from io import BytesIO
from time import monotonic

from PIL import Image


class TesseractOCR:
    """긴 포스터는 분할해 인식하고 CPU와 처리 시간을 제한한다."""

    def recognize(self, image: bytes) -> str:
        return self._read(image, ("3", "6"), "kor+eng")

    def cross_read(self, image: bytes) -> tuple[str, str]:
        """표와 단일 문단, 흩어진 문구를 각각 별도 설정으로 다시 읽는다."""
        return self._read(image, ("6",), "kor+eng"), self._read(image, ("11",), "kor")

    def _read(self, image: bytes, modes: tuple[str, ...], language: str) -> str:
        pages = []
        with Image.open(BytesIO(image), formats=("JPEG", "PNG")) as source:
            # 대형 JPEG는 픽셀을 펼치기 전에 디코더에서 축소해 메모리 상한을 지킨다.
            if source.format == "JPEG" and source.width > 2400:
                source.draft("L", (1100, 1))
            width, height = source.size
            if width * height > 34_000_000 or width > 5000 or height > 24000:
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
                scale = min(2.0, (1450 if height > 4000 else 1500) / width)
                page = gray.resize((int(width * scale), max(1, int(gray.height * scale))))
                data = BytesIO()
                page.save(data, format="PPM")
                # 자동 레이아웃이 짧은 문구를 빈 페이지로 오인하면 단일 블록으로 다시 읽는다.
                for mode in modes:
                    result = subprocess.run(
                        [
                            "tesseract",
                            "stdin",
                            "stdout",
                            "-l",
                            language,
                            "--psm",
                            mode,
                            "-c",
                            "tessedit_create_tsv=1",
                        ],
                        input=data.getvalue(),
                        capture_output=True,
                        check=True,
                        timeout=max(0.01, deadline - monotonic()),
                        env={"OMP_THREAD_LIMIT": "1"},
                    )
                    text = _read_lines(result.stdout.decode("utf-8"))
                    if text:
                        pages.append(text)
                        break
        # 장식 무늬에서 나온 기호 행과 표의 긴 공백을 제거한다.
        lines = (" ".join(line.split()) for page_text in pages for line in page_text.splitlines())
        text = "\n".join(
            line for line in lines if re.search(r"[가-힣] ?[가-힣]|[a-zA-Z0-9]{3}", line)
        )
        if not text or len(text) >= 60000:
            raise ValueError("로컬 인식 결과 없음 또는 길이 초과")
        return text


def _read_lines(output: str) -> str:
    """표와 배경 장식에서 생성된 낮은 신뢰도의 행을 제외하고 한 행 안의 숫자는 보존한다."""
    if not output.startswith("level\t"):
        return output.strip()
    rows: dict[tuple[str, ...], list[tuple[float, str, int, int, int]]] = {}
    for line in output.splitlines()[1:]:
        cells = line.split("\t", 11)
        if len(cells) == 12 and cells[0] == "5" and cells[-1].strip():
            rows.setdefault(tuple(cells[1:5]), []).append(
                (float(cells[10]), cells[11], int(cells[6]), int(cells[8]), int(cells[9]))
            )
    lines = []
    for words in rows.values():
        # 한글은 낱글자도 별개 단어로 반환된다. 실제 글자 상자 사이의 여백으로 띄어쓴다.
        value = ""
        right = 0
        previous_height = 0
        for _, word, x, width, height in words:
            gap = x - right
            scale = min(previous_height, height)
            join = (
                scale > 0
                and gap < 0.25 * scale
                and re.search(r"[가-힣0-9]$", value)
                and re.match(r"[가-힣]", word)
            )
            value += ("" if not value or join else " ") + word
            right = x + width
            previous_height = height
        confidence = sum(row[0] for row in words) / len(words)
        if confidence >= (45 if re.search("[가-힣]", value) else 75):
            lines.append(value)
    return "\n".join(lines)
