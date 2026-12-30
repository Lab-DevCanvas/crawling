"""같은 포스터의 두 재판독과 제목·표준 용어가 뒷받침하는 편집만 허용한다."""

import re

_SENSITIVE = re.compile(
    r"\d|@|https?://|만원|금액|마감|기간|제외|이상|이하|미만|초과|필수|불가|가능|금지|우대|자격|유료|무료|지원금|제한|경력|학력|제출|무관|합격"
)
_HANGUL = re.compile("[가-힣]+")
_GAPS = re.compile(r"(?<!\S)[가-힣](?: [가-힣]){2,}(?!\S)")
# 동음이의어나 실재 단어 간 교체를 피하기 위해 혼동하기 쉬운 글자는 구 단위로 확인한다.
_PHRASES = {
    "시차줄퇴근제": "시차출퇴근제",
    "이슈 대웅": "이슈 대응",
    "긍정적 피급력": "긍정적 파급력",
    "소동 방식": "소통 방식",
    "방식에 다한": "방식에 대한",
    "결격사모": "결격사유",
    "불편을 최소회": "불편을 최소화",
    "절차가 주가": "절차가 추가",
    "제줄한": "제출한",
    "맞춤헝": "맞춤형",
    "채용공교": "채용공고",
    "박무 캠페인": "방문 캠페인",
    "모집분아": "모집분야",
    "담당업부": "담당업무",
    "연락저": "연락처",
    "채용절자": "채용절차",
}
_NOISE = re.compile(r"(?:[가-힣] ){4}|[|~^]{3}|(?:[a-zA-Z]{1,2} ){4}|[가-힣][0-9][가-힣]|�")


def suspicious(body: str) -> bool:
    return bool(_NOISE.search(body) or any(old in body for old in _PHRASES))


def correct_poster(body: str, first: str, second: str, title: str) -> str:
    """양쪽 결과에 동일한 근거가 있고 반례가 없는 수정만 적용한다."""
    if not first.strip() or not second.strip():
        return body
    words = set(_HANGUL.findall(first)) & set(_HANGUL.findall(second))
    title_words = set(_HANGUL.findall(title))
    targets = {
        w for w in words if len(w) >= 4 and (w in title_words or (len(w) >= 5 and w in body))
    }
    evidence = [v.replace(" ", "") for v in (first, second)]

    def repair(line: str) -> str:
        if len(line) > 500 or _SENSITIVE.search(line.replace(" ", "")):
            return line
        value = line
        for old, new in _PHRASES.items():
            if old in value and all(
                new.replace(" ", "") in v and old.replace(" ", "") not in v for v in evidence
            ):
                value = value.replace(old, new)
        if re.search(r"\bAl\b", value) and all(
            re.search(r"\bAI\b", v) for v in (first, second, title)
        ):
            value = re.sub(r"\bAl\b", "AI", value)

        def close_gap(match: re.Match[str]) -> str:
            compact = match[0].replace(" ", "")
            return compact if compact in targets else match[0]

        value = _GAPS.sub(close_gap, value)

        def replace(match: re.Match[str]) -> str:
            word = match[0]
            if (
                len(word) < 4
                or word.endswith(("다", "요", "는", "을", "를", "과", "와", "에", "로"))
                or word in title_words
                or word in first
                or word in second
            ):
                return word
            candidates = [
                w
                for w in targets
                if len(w) == len(word) and sum(x != y for x, y in zip(w, word, strict=True)) == 1
            ]
            return candidates[0] if len(candidates) == 1 else word

        value = _HANGUL.sub(replace, value)
        return line if _SENSITIVE.search(value.replace(" ", "")) else value

    return "\n".join(repair(line) for line in body.split("\n"))
