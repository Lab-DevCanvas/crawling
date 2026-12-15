"""공개 채용 포스터 한 장의 텍스트를 인식하는 계약."""

from typing import Protocol


class PosterOCR(Protocol):
    def recognize(self, image: bytes) -> str: ...
