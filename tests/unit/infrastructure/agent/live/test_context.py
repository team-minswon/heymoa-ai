from heymoa.application.dto.live_context import ClassificationSnapshot, SnapshotSegment
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.infrastructure.agent.live.inputs.context import build_model_input


class WordCodec(TokenCodec):
    @property
    def version(self) -> str:
        return "test:word"

    def size_of(self, text: str) -> int:
        return len(text.split())

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        if limit <= 0:
            return "", len(text)
        words = text.split()
        suffix = " ".join(words[-limit:])
        return suffix, text.rfind(suffix)


class CodePointCodec(TokenCodec):
    @property
    def version(self) -> str:
        return "test:codepoint"

    def size_of(self, text: str) -> int:
        return len(text)

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        if limit <= 0:
            return "", len(text)
        suffix = text[-limit:]
        return suffix, len(text) - len(suffix)


def _segment(sequence: int, text: str) -> SnapshotSegment:
    ids = ("0HZX2K7M9Q4AH", "0K9GVJT2C4Q1Z", "0K9GVJT2C4Q2C", "0K9GVJT2C4Q2D")
    return SnapshotSegment(parse_tsid(ids[sequence - 1]), sequence, text)


def _snapshot(
    before: tuple[str, ...] = (), batch: tuple[str, ...] = ("현재 batch",)
) -> ClassificationSnapshot:
    before_segments = tuple(_segment(index + 1, text) for index, text in enumerate(before))
    batch_segments = tuple(
        _segment(len(before_segments) + index + 1, text) for index, text in enumerate(batch)
    )
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=parse_tsid("0K9GVJT2C4Q2A"),
        meeting_ended=False,
        max_sequence=len(before_segments) + len(batch_segments),
        boundary_sequence=None,
        from_sequence=before_segments[-1].sequence + 1 if before_segments else 1,
        to_sequence=before_segments[-1].sequence + len(batch_segments)
        if before_segments
        else len(batch_segments),
        batch=batch_segments,
        context_from_sequence=(before_segments[0].sequence if before_segments else None),
        before_sequence=before_segments,
        candidates=(),
    )


def test_앞_맥락은_경계_발화의_가장_긴_꼬리만_쓴다() -> None:
    built = build_model_input(_snapshot(before=("하나 둘", "셋 넷 다섯"), batch=()), WordCodec(), 4)

    assert [u.text for u in built.window] == ["둘", "셋 넷 다섯"]


def test_꼬리를_잘라도_발화_식별자는_그대로다() -> None:
    built = build_model_input(_snapshot(before=("하나 둘", "셋 넷 다섯"), batch=()), WordCodec(), 4)

    assert built.window[0].segment_id == parse_tsid("0HZX2K7M9Q4AH")


def test_본문은_NFC로_정규화한다() -> None:
    built = build_model_input(_snapshot(before=("é",), batch=()), WordCodec(), 3)

    assert built.window[0].text == "é"


def test_앞_맥락은_300_token_예산에서_299_300_301_경계를_구분한다() -> None:
    built = build_model_input(
        _snapshot(before=("a" * 299, "b", "c" * 301), batch=("batch",)), CodePointCodec(), 300
    )

    assert ([u.text for u in built.window], [u.text for u in built.batch]) == (
        ["c" * 300],
        ["batch"],
    )


def test_이번_발화는_예산과_무관하게_통째로_간다() -> None:
    built = build_model_input(_snapshot(before=(), batch=("x" * 500,)), CodePointCodec(), 0)

    assert built.batch[0].text == "x" * 500


def test_명제는_비어_있다() -> None:
    built = build_model_input(_snapshot(), WordCodec())

    assert built.proposals == ()
