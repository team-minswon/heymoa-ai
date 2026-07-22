"""전사를 검색 단위로 묶습니다.

**세그먼트 하나는 한 문장입니다.** 그대로 임베딩하면 벡터가 문장 단위가 되어
"결제 모듈 리팩터링 얘기 언제 나왔어?" 같은 질문에 조각난 근거만 나옵니다.

500토큰은 모델 한계(`text-embedding-3-small`은 8191)가 아니라 **검색 단위**로 고른 값입니다 —
한 청크가 한 화제쯤 되게. 겹침(overlap)은 두지 않습니다. 화제 경계를 모르는 상태에서
겹치면 같은 문장이 여러 청크에 들어가 상위 검색 결과가 서로 중복됩니다.
"""

from dataclasses import dataclass
from functools import lru_cache

import tiktoken

from heymoa_ai.domain.entities.analysis import TranscriptSegment

__all__ = ["MAX_TOKENS", "TranscriptChunk", "chunk_segments", "count_tokens"]

MAX_TOKENS = 500
EMBEDDING_ENCODING = "text-embedding-3-small"


@dataclass(frozen=True, slots=True)
class TranscriptChunk:
    index: int
    text: str
    start_ms: int
    """청크 첫 세그먼트의 시각입니다. 검색 결과가 "언제 나온 얘기인가"를 답하는 값입니다."""


@lru_cache(maxsize=1)
def _encoder() -> tiktoken.Encoding:
    """인코더 생성이 비싸서 한 번만 만듭니다. 프로세스 안에서 모델이 안 바뀝니다."""
    return tiktoken.encoding_for_model(EMBEDDING_ENCODING)


def count_tokens(text: str) -> int:
    """**근사치가 아니라 실제 인코더입니다.** 글자 수로 세면 한글에서 20%쯤 어긋납니다."""
    return len(_encoder().encode(text))


def chunk_segments(segments: tuple[TranscriptSegment, ...]) -> tuple[TranscriptChunk, ...]:
    """시간순 그리디로 묶습니다. 어떤 발화도 버리지 않습니다."""
    chunks: list[TranscriptChunk] = []
    buffer: list[str] = []
    buffered = 0
    start_ms = 0

    def flush() -> None:
        nonlocal buffer, buffered
        if buffer:
            chunks.append(
                TranscriptChunk(index=len(chunks), text=" ".join(buffer), start_ms=start_ms)
            )
            buffer, buffered = [], 0

    for segment in segments:
        tokens = count_tokens(segment.text)
        # 혼자 한도를 넘는 세그먼트는 자르지 않습니다 — 자르면 문장이 반토막 납니다.
        # 임베딩 한계(8191)에는 한참 못 미쳐서 그대로 넣어도 안전합니다.
        if buffered and buffered + tokens > MAX_TOKENS:
            flush()
        if not buffer:
            start_ms = segment.start_ms
        buffer.append(segment.text)
        buffered += tokens

    flush()
    return tuple(chunks)
