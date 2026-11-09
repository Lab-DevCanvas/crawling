"""
배포 스크립트의 **글자 모양**을 본다 — 돌려 보지 않고도 잡히는 종류의 고장.

원격 명령은 따옴표 안의 한 덩어리 문자열로 전달되므로, 셸이 문법 오류로 잡아 주지 않는 실수가
배포 **중간에** 터진다(컨테이너를 이미 교체한 뒤에). 그런 실수를 여기서 막는다.
"""

from __future__ import annotations

from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def test_no_remote_command_uses_a_literal_backslash_n_as_a_line_break():
    r"""배포 스크립트의 원격 명령에 리터럴 `\n`이 섞이면 **인자가 뭉친다.**

    실제로 그렇게 깨졌다: 작업대 컨테이너의 `docker run`에 줄 이음이 `\n`으로 들어가 이미지
    이름이 `n:la…`로 해석됐고, 배포가 컨테이너 교체 **뒤에** 죽었다. 셸은 이것을 문법 오류로
    보지 않으므로(그냥 또 하나의 인자다) 사람이 로그를 읽을 때까지 드러나지 않는다.

    `printf`는 예외다 — 거기서는 `\n`이 **의도된 출력**이다.
    """
    script = (CRAWLING_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")

    offenders = [
        line.strip() for line in script.splitlines() if "\n" in line and "printf" not in line
    ]

    assert not offenders, f"리터럴 \n이 명령에 섞였다: {offenders}"


def test_no_remote_command_contains_a_double_quote():
    r"""원격 명령은 **큰따옴표 한 덩어리**다 — 그 안에 큰따옴표를 넣으면 문자열이 끊긴다.

    셸은 그것을 오류로 보지 않는다. 따옴표 수가 짝수면 끊긴 조각들이 다시 이어 붙고, 조각 사이에
    공백이 있으면 **뒤의 줄들이 명령에서 통째로 사라진 채로** 성공한 것처럼 끝난다. 실제로 그렇게
    깨졌다: 주석 한 줄에 쓴 따옴표 때문에 컨테이너 정리와 리비전 기록이 서버에 도달하지 않았다.

    같은 파일의 `\n` 검사와 짝이다 — 둘 다 "셸이 잡아 주지 않는 글자 모양"을 막는다.
    """
    script = (CRAWLING_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")

    offenders = []
    inside = False
    for line in script.splitlines():
        if not inside and '--command="' in line:
            inside = line.count('"') % 2 == 1
            continue
        if inside:
            # 명령을 닫는 줄은 큰따옴표로 시작한다(` " ` 또는 ` " || true`).
            if line.strip().startswith('"'):
                inside = False
                continue
            if '"' in line:
                offenders.append(line.strip())

    assert not offenders, f"원격 명령 안에 큰따옴표가 있다: {offenders}"
