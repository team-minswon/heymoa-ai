import hashlib
from dataclasses import dataclass
from unicodedata import normalize

from heymoa.application.dto.live_context import (
    ClassificationSnapshot,
    RenderedLine,
    TranscriptSegment,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.domain.value_objects.live_context import LineSource

__all__ = ["RenderedContext", "build_context"]


@dataclass(frozen=True, slots=True)
class RenderedContext:
    window_texts: tuple[str, ...]
    batch_texts: tuple[str, ...]
    line_map: tuple[RenderedLine, ...]


@dataclass(frozen=True, slots=True)
class _WindowLine:
    segment: TranscriptSegment
    text: str
    start_offset: int
    end_offset: int


def build_context(
    snapshot: ClassificationSnapshot,
    tokenizer: TokenCodec,
    max_window_tokens: int = 300,
) -> RenderedContext:
    if max_window_tokens < 0:
        raise ValueError("window token 예산은 음수일 수 없습니다")

    window_lines = _build_window_lines(
        snapshot.before_sequence,
        tokenizer,
        max_window_tokens,
    )
    batch_lines = tuple(
        _WindowLine(
            segment=segment,
            text=normalize("NFC", segment.text),
            start_offset=0,
            end_offset=len(normalize("NFC", segment.text)),
        )
        for segment in snapshot.batch
    )
    rendered_lines = _render_line_map(window_lines, batch_lines)
    return RenderedContext(
        window_texts=tuple(line.text for line in window_lines),
        batch_texts=tuple(line.text for line in batch_lines),
        line_map=rendered_lines,
    )


def _build_window_lines(
    before_sequence: tuple[TranscriptSegment, ...],
    tokenizer: TokenCodec,
    max_window_tokens: int,
) -> tuple[_WindowLine, ...]:
    remaining = max_window_tokens
    selected: list[_WindowLine] = []
    for segment in reversed(before_sequence):
        if remaining <= 0:
            break
        text = normalize("NFC", segment.text)
        token_count = tokenizer.size_of(text)
        if token_count <= remaining:
            selected.append(
                _WindowLine(segment=segment, text=text, start_offset=0, end_offset=len(text))
            )
            remaining -= token_count
            continue

        suffix, start_offset = tokenizer.longest_suffix(text, remaining)
        if not suffix:
            break
        selected.append(
            _WindowLine(
                segment=segment,
                text=suffix,
                start_offset=start_offset,
                end_offset=start_offset + len(suffix),
            )
        )
        break
    return tuple(reversed(selected))


def _render_line_map(
    window_lines: tuple[_WindowLine, ...],
    batch_lines: tuple[_WindowLine, ...],
) -> tuple[RenderedLine, ...]:
    lines: list[RenderedLine] = []
    for source, source_lines in (
        (LineSource.WINDOW, window_lines),
        (LineSource.BATCH, batch_lines),
    ):
        for rendered in source_lines:
            lines.append(
                RenderedLine(
                    line=len(lines) + 1,
                    source=source,
                    segment_id=rendered.segment.segment_id,
                    sequence=rendered.segment.sequence,
                    start_offset=rendered.start_offset,
                    end_offset=rendered.end_offset,
                    rendered_text_hash=hashlib.sha256(rendered.text.encode()).hexdigest(),
                )
            )
    return tuple(lines)
