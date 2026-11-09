"""장소의 역할과 참가 단계가 다른 문구를 섞지 않는지 검증한다."""

from scripts.preview_contest_participation import evidence


def test_keep_stage_and_original_evidence():
    text = "예선은 온라인으로 진행합니다.\n■ 본선\n- 일시: 11월 3일\n- 장소: 서울 중구 대회장"
    facts = evidence(text)
    assert [(x["stage"], x["value"]) for x in facts] == [
        ("예선", "온라인"),
        ("본선", "서울 중구 대회장"),
    ]
    assert all(x["quote"] in text for x in facts)


def test_never_use_application_address_or_unknown():
    assert (
        evidence(
            "접수 장소: 서울 본사\n온라인 접수\n주최: 서울시\n장소: 서울 본사\n"
            "본선 장소: 추후 안내\n본선은 온라인으로 진행하지 않습니다."
        )
        == []
    )


def test_mixed_schedule_does_not_become_wholly_online():
    facts = evidence("행사장소: 본선은 서울 대회장, 그 외 일정은 모두 온라인")
    assert [(f["stage"], f["value"]) for f in facts] == [
        ("행사", "본선은 서울 대회장"),
        ("그 외 일정", "온라인"),
    ]


def test_mixed_training_and_hackathon_remain_separate():
    facts = evidence(
        "온라인 교육: 3회\n오프라인 해커톤: 팀별 프로젝트\n온라인 접수\n수상작은 온·오프라인 홍보자료로 활용"
    )
    assert [(fact["stage"], fact["value"]) for fact in facts] == [
        ("교육", "온라인"),
        ("해커톤", "오프라인"),
    ]


def test_judging_and_delivery_are_not_participation():
    assert not evidence(
        "온라인 연주영상 심사\n경품은 온라인으로 발송\n비대면 시상(온라인 발표 및 시상품 우편발송)"
    )
    assert not evidence("온라인 스트리밍 또는 오프라인 현장 참가자 모두 참여 가능")


def test_finals_date_does_not_determine_entire_contest():
    facts = evidence("■ 결선 및 시상\n- 일시 : 12월 19일, 오프라인")
    assert [(fact["stage"], fact["value"]) for fact in facts] == [("결선", "오프라인")]


def test_participant_actions_and_nonparticipant_events():
    for text, mode in [
        ("본선 -현장 발표", "오프라인"),
        ("경연 현장에서 조리", "오프라인"),
        ("2차 현장 예선", "오프라인"),
        ("본선 OT (오프라인)", "오프라인"),
        ("온라인 발표 평가(상위 7개팀)", "온라인"),
    ]:
        assert {f["value"] for f in evidence(text)} == {mode}
    for text in [
        "현장 결선 관람",
        "수상작 현장 상영",
        "온라인 발표: 결과 공지",
        "본선 온라인 진행하지 않습니다",
    ]:
        assert not evidence(text)


def test_delivery_line_belongs_to_current_participant_action():
    text = "■ 본선\n진출팀 프로젝트 발표\n진행 방식: 온라인\n\n■ 심사위원 회의\n진행 방식: 오프라인"
    facts = evidence(text)
    assert [(x["stage"], x["action"], x["value"]) for x in facts] == [("본선", "발표", "온라인")]
    assert facts[0]["quote"] in text


def test_course_completion_is_distinct_from_application_and_optional_viewing():
    assert evidence("온라인 강의 필수 수료")[0]["value"] == "온라인"
    for text in ["온라인 강의 신청 권장", "심사위원 온라인 회의실", "온라인 강의 수강 예시"]:
        assert not evidence(text)


def test_matching_stage_links_nonadjacent_source_passages():
    body = "본선 장소: 제주도 내 호텔\n\n신청 방법: 온라인\n\n본선 참가팀 왕복 항공료 지원"
    fact = next(x for x in evidence(body) if x.get("venue_quote"))
    assert (fact["stage"], fact["value"]) == ("본선", "오프라인")
    assert fact["venue_quote"] in body and fact["action_quote"] in body


def test_award_or_exhibition_venue_is_not_finals_attendance():
    for venue in [
        "시상식 장소: 시청",
        "전시 장소: 시청",
        "본선 장소: 온라인 회의실",
        "본선 장소: 추후 공지",
    ]:
        assert not any(x["kind"] == "방식" for x in evidence(venue + "\n본선 참가자 필수 참석"))
