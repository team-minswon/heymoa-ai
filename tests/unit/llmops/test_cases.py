"""build_transcript는 raw dict를 Transcript로 복원한다."""

from tests.evaluation.analysis.loading import build_transcript


def test_세그먼트와_화자를_복원한다() -> None:
    raw = {
        "segments": [["민수", "안녕하세요"], ["지연", "네 시작합시다"]],
        "language": "ko",
        "participants": ["민수", "지연"],
    }

    transcript = build_transcript(raw)

    assert len(transcript.segments) == 2
    assert transcript.segments[0].speaker == "민수"
    assert transcript.segments[0].text == "안녕하세요"
    assert transcript.segments[1].start_ms == 3000
    assert transcript.language == "ko"
    assert transcript.participants == ("민수", "지연")
