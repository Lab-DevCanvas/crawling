"""잡코리아 상세의 분할 RSC 쿼리를 복원한다. 대상 공고만 읽으며 네트워크 호출은 없다."""

import json
import re

_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', re.DOTALL)


def job_queries(html: str, job_id: str | None = None) -> dict:
    """JOBS와 POSITION_JOB 계열만 대상 ID로 묶는다. 다른 공고를 섞지 않는다."""
    stream = "".join(json.loads('"' + m.group(1) + '"') for m in _CHUNK.finditer(html))
    rows = []
    for match in re.finditer(r'"queries":\s*\[', stream):
        values, _ = json.JSONDecoder().raw_decode(stream, match.end() - 1)
        rows.extend(values)
    names = {"JOBS", "POSITION_JOB", "POSITION_JOB_POSITIONS"}
    ids = {
        str(q["queryKey"][1])
        for q in rows
        if len(q.get("queryKey", [])) >= 2 and q["queryKey"][0] in names
    }
    if job_id is None:
        if len(ids) > 1:
            raise ValueError("대상 공고 ID가 모호하다")
        job_id = next(iter(ids), None)
    return {
        q["queryKey"][0]: q["state"]["data"]
        for q in rows
        if len(q.get("queryKey", [])) >= 2
        and q["queryKey"][0] in names
        and str(q["queryKey"][1]) == job_id
    }
