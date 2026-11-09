"""서로 다른 단계의 근거는 합치지 않고, 확인한 원문 두 조각을 보존한다."""

from scripts.preview_contest_frames import frames


def test_schedule_without_place_label_is_linked_to_action():
    body = "본선 진출 시 자유곡 연주 필수\n본선 대회: 11월 14일(토) 경주 엑스포 대공원"
    (frame,) = frames(body)
    assert (frame["stage"], frame["mode"]) == ("본선", "오프라인")
    assert frame["venues"][0]["value"] == "경주 엑스포 대공원"
    assert all(x["quote"] in body for x in frame["venues"] + frame["actions"])


def test_uncertain_location_or_different_stage_is_not_attendance():
    for venue in ["시상식 장소: 시청", "본선 장소: 추후 공지", "본선 장소: 온라인 회의실"]:
        assert not any(f["mode"] for f in frames(venue + "\n본선 경연 필수 참여"))


def test_cli_keeps_ids_and_handles_missing_summaries(tmp_path, monkeypatch, capsys):
    import json

    from scripts.preview_contest_frames import main

    source = tmp_path / "input.json"
    source.write_text(
        json.dumps(
            {
                "items": [
                    {"id": "missing", "summary": None},
                    {"id": "onsite", "summary": "본선 장소: 서울 강당\n본선 참석해야"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("sys.argv", ["preview_contest_frames", str(source)])
    main()
    result = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert result[0] == {"id": "missing", "frames": []}
    assert result[1]["id"] == "onsite"
    assert result[1]["frames"][0]["mode"] == "오프라인"
    assert result[1]["frames"][0]["venues"][0]["value"] == "서울 강당"
