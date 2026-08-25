import hashlib
from unicodedata import normalize

from heymoa.application.dto.live_context import ClassificationSnapshot, TranscriptSegment
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.domain.value_objects.live_context import LineSource
from heymoa.infrastructure.agent.live.inputs.context import build_context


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


def _segment(sequence: int, text: str) -> TranscriptSegment:
    ids = (
        "0HZX2K7M9Q4AH",
        "0K9GVJT2C4Q1Z",
        "0K9GVJT2C4Q2C",
        "0K9GVJT2C4Q2D",
    )
    return TranscriptSegment(parse_tsid(ids[sequence - 1]), sequence, text)


def _snapshot(
    before: tuple[str, ...] = (),
    batch: tuple[str, ...] = ("현재 batch",),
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


def test_window는_경계_segment의_가장_긴_suffix만_쓴다() -> None:
    built = build_context(
        _snapshot(before=("하나 둘", "셋 넷 다섯"), batch=()),
        WordCodec(),
        max_window_tokens=4,
    )

    assert built.window_texts == ("둘", "셋 넷 다섯")
    assert built.line_map[0].start_offset == 3
    assert built.line_map[0].end_offset == 4


def test_line_hash는_실제로_렌더링한_NFC_문자열의_sha256이다() -> None:
    built = build_context(
        _snapshot(before=("e\u0301",), batch=()),
        WordCodec(),
        max_window_tokens=3,
    )

    assert built.window_texts == ("é",)
    assert built.line_map[0].rendered_text_hash == hashlib.sha256("é".encode()).hexdigest()


def test_window는_300_token_예산에서_299_300_301_경계를_구분한다() -> None:
    built = build_context(
        _snapshot(before=("a" * 299, "b", "c" * 301), batch=("batch",)),
        CodePointCodec(),
        max_window_tokens=300,
    )

    assert built.window_texts == ("c" * 300,)
    assert built.batch_texts == ("batch",)
    assert built.line_map[0].start_offset == 1
    assert built.line_map[0].end_offset == 301


def test_line_map은_window와_batch를_하나의_line_namespace로_렌더링한다() -> None:
    built = build_context(
        _snapshot(before=("이전",), batch=("현재", "다음")),
        WordCodec(),
        max_window_tokens=1,
    )

    assert [(line.line, line.source) for line in built.line_map] == [
        (1, LineSource.WINDOW),
        (2, LineSource.BATCH),
        (3, LineSource.BATCH),
    ]
    assert (
        built.line_map[0].rendered_text_hash
        == hashlib.sha256(normalize("NFC", "이전").encode()).hexdigest()
    )
    assert built.line_map[1].start_offset == 0
    assert built.line_map[1].end_offset == 2
