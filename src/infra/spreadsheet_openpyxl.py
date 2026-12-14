"""
`SpreadsheetPort`의 openpyxl 구현 — 엑셀 파일을 읽고 쓰는 **유일한** 지점.

이 파일만 `openpyxl`을 import한다(도메인은 금지 목록이 막는다 —
`scripts/checks/layer_imports.py`).

## 왜 값만 읽는가

수식·서식·병합은 읽지 않는다. 사람이 엑셀에서 수식을 쓰면 그 결과값이 필요하고, 저장된
파일에는 마지막 계산값이 함께 있다 — `data_only=True`가 그 값을 준다. 수식 자체를 읽으면
`=A1&B1` 같은 글이 질문 문구로 들어온다.

## 왜 모든 값을 글자로 돌려주는가

엑셀은 `TRUE`를 불로, `0.6`을 수로, 날짜를 날짜로 돌려준다. 그 종류를 그대로 위로 올리면
받는 쪽이 세 가지를 모두 다뤄야 하고, 한 종류를 빠뜨리면 그 열만 조용히 무시된다. 그래서 여기서
**글자로 모으고**, 뜻을 붙이는 일은 편집 규칙이 한다(`golden_grid._flag` 등 — 그쪽이 흔한 꼴을
받아들이는 이유가 이것이다).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from io import BytesIO

from openpyxl import Workbook, load_workbook

from src.shared.errors.base import NotFoundError


class SheetMissing(NotFoundError):
    """찾는 장이 그 파일에 없다."""

    code = "SPREADSHEET_SHEET_MISSING"


class OpenpyxlSpreadsheet:
    def write(self, sheets: Mapping[str, Sequence[Mapping[str, object]]]) -> bytes:
        workbook = Workbook()
        # 새 통합문서에는 기본 장이 하나 있다. 그것을 첫 장으로 **재사용**한다 — 지우고 새로
        # 만들면 장 순서가 뒤집히고, 사람이 처음 여는 장이 달라진다.
        default = workbook.active
        first = True
        for name, rows in sheets.items():
            sheet = default if first else workbook.create_sheet()
            first = False
            if sheet is None:  # pragma: no cover - openpyxl은 항상 활성 장을 준다
                sheet = workbook.create_sheet()
            sheet.title = name[:31]
            columns = list(rows[0]) if rows else []
            sheet.append(columns)
            for row in rows:
                sheet.append([_cell(row.get(column)) for column in columns])
            # 첫 행을 고정한다. 행이 수백 개일 때 열 이름이 사라지면 사람이 어느 칸을 고치는지
            # 알 수 없고, 그 상태에서 고친 값이 틀린 열에 들어간다.
            sheet.freeze_panes = "A2"
        buffer = BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()

    def read(self, data: bytes, *, sheet: str) -> list[dict[str, str]]:
        workbook = load_workbook(BytesIO(data), data_only=True, read_only=True)
        if sheet not in workbook.sheetnames:
            raise SheetMissing(
                f"'{sheet}' 장이 그 파일에 없다 — 있는 장: {', '.join(workbook.sheetnames)}"
            )
        worksheet = workbook[sheet]
        rows = worksheet.iter_rows(values_only=True)
        try:
            header = [str(cell).strip() if cell is not None else "" for cell in next(rows)]
        except StopIteration:
            return []
        found: list[dict[str, str]] = []
        for raw in rows:
            values = {name: _text(value) for name, value in zip(header, raw, strict=False) if name}
            # 모든 칸이 빈 행은 건너뛴다(Port의 계약 참고).
            if any(value for value in values.values()):
                found.append(values)
        workbook.close()
        return found


def _cell(value: object) -> object:
    """엑셀 칸에 넣을 값. 목록은 줄바꿈으로 이어 붙인다.

    쉼표로 잇지 않는 이유: 인용 구절에 쉼표가 들어 있고, 그러면 되읽을 때 한 구절이 둘로
    갈린다. 줄바꿈은 구절 안에 거의 없고, 엑셀에서도 한 칸 안에서 보인다.
    """
    if isinstance(value, (list, tuple)):
        return "\n".join(str(item) for item in value)
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return value


def _text(value: object) -> str:
    """칸의 값을 글자로 모은다(머리말)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value).strip()
