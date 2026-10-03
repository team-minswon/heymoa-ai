"""전사를 모델에게 보이는 모양. **줄 번호가 근거의 전부입니다.**

모델은 이 번호로만 근거를 답하고, 우리는 함께 나온 표로 그것을 세그먼트 id로 되돌립니다.
번호와 표가 갈리면 항목이 엉뚱한 발화를 가리키고, 그 오류는 조용합니다 — 존재하는
번호이므로 드롭도 안 되고 로그도 안 남습니다.
"""

from tsidpy import TSID

from heymoa.application.dto.notes import SpokenLineDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.transcript import Transcript, TranscriptSegmentVo
from heymoa.domain.value_objects.search import SearchHitVo
from heymoa.infrastructure.rendering import transcripts
from tests.factories.notes import brief


def _segment(seed: int, text: str, start_ms: int, end_ms: int | None = None) -> TranscriptSegmentVo:
    return TranscriptSegmentVo(
        segment_id=parse_tsid(f"01JSEG{seed:07d}"),
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + 1000 if end_ms is None else end_ms,
    )


def test_줄마다_1부터의_번호가_붙는다() -> None:
    rendered = transcripts.markdown(
        Transcript(segments=(_segment(1, "첫 줄", 0), _segment(2, "둘째 줄", 1000)))
    )

    assert rendered.text == "[1] 첫 줄\n[2] 둘째 줄"


def test_화자가_있으면_번호_뒤에_붙는다() -> None:
    segment = TranscriptSegmentVo(
        segment_id=parse_tsid("01JSEG0000001"), text="고치자", start_ms=0, end_ms=1, speaker="민수"
    )

    assert transcripts.markdown(Transcript(segments=(segment,))).text == "[1] 민수: 고치자"


def test_번호가_세그먼트_id를_가리킨다() -> None:
    rendered = transcripts.markdown(
        Transcript(segments=(_segment(1, "첫 줄", 0), _segment(2, "둘째 줄", 1000)))
    )

    assert dict(rendered.segments.numbered_items()) == {1: f"01JSEG{1:07d}", 2: f"01JSEG{2:07d}"}


def test_번호는_정렬이_끝난_뒤의_순서다() -> None:
    """`Transcript`가 `(start_ms, end_ms)`로 다시 세웁니다. 입력 순서로 번호를 매기면
    모델이 본 `[1]`과 표의 `1`이 다른 발화가 됩니다."""
    rendered = transcripts.markdown(
        Transcript(segments=(_segment(3, "나중", 5000), _segment(4, "먼저", 0)))
    )

    assert (rendered.text, dict(rendered.segments.numbered_items())) == (
        "[1] 먼저\n[2] 나중",
        {1: f"01JSEG{4:07d}", 2: f"01JSEG{3:07d}"},
    )


def test_못_쓰는_행은_번호를_차지하지_않는다() -> None:
    """폐기가 번호를 비워 두면 그 뒤의 모든 번호가 한 칸씩 밀립니다."""
    rendered = transcripts.markdown(
        Transcript(
            segments=(
                _segment(1, "첫 줄", 0),
                _segment(5, "   ", 1000),
                _segment(6, "셋째 줄", 2000),
            )
        )
    )

    assert (rendered.text, dict(rendered.segments.numbered_items())) == (
        "[1] 첫 줄\n[2] 셋째 줄",
        {1: f"01JSEG{1:07d}", 2: f"01JSEG{6:07d}"},
    )


def test_표에_없는_번호는_그_자체로_범위_밖이다() -> None:
    """되돌리는 쪽이 드롭 판정에 쓰는 것이 이 표뿐입니다. 줄 수보다 큰 번호가 표에 없어야
    모델이 지어낸 근거가 걸러집니다."""
    rendered = transcripts.markdown(Transcript(segments=(_segment(1, "한 줄", 0),)))

    assert rendered.segments.item_at(2) is None


def test_쓸_수_있는_행이_없으면_비어_있다() -> None:
    rendered = transcripts.markdown(Transcript(segments=(_segment(5, "  ", 0),)))

    assert (rendered.text, dict(rendered.segments.numbered_items())) == ("", {})


def test_화자가_null이면_이름_없이_본문만_싣는다() -> None:
    """**heymoa-server가 `"speaker": null`을 보낼 수 있습니다.**

    그쪽 DTO에 `@JsonInclude(NON_NULL)`이 없어서 화자 분리 전에도 키가 나갑니다.
    포맷을 무조건 끼우면 `None: 목요일에 배포하자`가 프롬프트에 박힙니다.
    """
    segment = TranscriptSegmentVo(
        segment_id=TSID(1), text="목요일에 배포하자", start_ms=0, end_ms=1000, speaker=None
    )

    rendered, _ = transcripts.markdown(Transcript(segments=(segment,)))

    assert rendered == "[1] 목요일에 배포하자"


def test_화자가_빈_문자열이어도_이름_없이_싣는다() -> None:
    segment = TranscriptSegmentVo(
        segment_id=TSID(1), text="목요일에 배포하자", start_ms=0, end_ms=1000, speaker=""
    )

    rendered, _ = transcripts.markdown(Transcript(segments=(segment,)))

    assert rendered == "[1] 목요일에 배포하자"


def _retrieved(note_id: str, text: str) -> RetrievedHitDto:
    return RetrievedHitDto(
        hit=SearchHitVo(note_id=note_id, text=text, start_ms=61_000),
        channels=frozenset({RetrievalChannel.VECTOR}),
    )


def test_여러_발화_히트도_한_줄이라_다음_히트와_붙지_않는다() -> None:
    rendered = transcripts.hits(
        [
            _retrieved("NOTE_A", "민수: 결제 롤백 기준 정합시다\n영희: 4% 넘으면 되돌립니다"),
            _retrieved("NOTE_B", "철수: 결제 모듈은 다음 스프린트"),
        ],
        ChatReferences(),
    )

    assert rendered == (
        "- [N1] [01:01] 민수: 결제 롤백 기준 정합시다 영희: 4% 넘으면 되돌립니다\n"
        "- [N2] [01:01] 철수: 결제 모듈은 다음 스프린트"
    )


def test_히트_본문의_CR_도_빈칸으로_접힌다() -> None:
    rendered = transcripts.hits(
        [_retrieved("NOTE_A", "민수: 롤백 기준\r\n영희: 4%")], ChatReferences()
    )

    assert rendered == "- [N1] [01:01] 민수: 롤백 기준 영희: 4%"


def test_히트_본문의_앞뒤_공백은_남지_않는다() -> None:
    rendered = transcripts.hits([_retrieved("NOTE_A", "  민수: 롤백 기준\n")], ChatReferences())

    assert rendered == "- [N1] [01:01] 민수: 롤백 기준"


def test_검색_0건_안내는_회의_분석을_읽으라고_한다() -> None:
    """0건을 「없다」로 읽고 목록에 있는 회의록을 안 연 턴이 있었습니다(compare-*-approval)."""
    assert "meeting_summary" in transcripts.NOTHING_FOUND


def test_후보_줄에_회의_번호와_시각과_화자를_붙인다() -> None:
    """그 회의 번호와 시각이 그 줄을 열어 읽는 인자입니다. 화자가 없는 줄은 본문만 싣습니다."""
    lines = [
        SpokenLineDto("배포는 목요일에 합시다", 4_980_000, "김민수"),
        SpokenLineDto("네", 5_000),
    ]
    rendered = transcripts.found_lines([(brief(), lines)], ChatReferences())

    assert rendered.splitlines()[1:] == [
        "[N1 83:00] 김민수: 배포는 목요일에 합시다",
        "[N1 00:05] 네",
    ]
