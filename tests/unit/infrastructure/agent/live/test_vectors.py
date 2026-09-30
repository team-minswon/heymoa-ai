"""질의 임베딩 — cycle 이 기다리는 유일한 임베딩.

**실패가 조용히 새면 안 됩니다.** 임베딩이 죽으면 의미 축만 빠지고 cycle 은 계속 돌아야
하는데, 그 상태가 지표에 안 남으면 두 축으로 도는 회의를 세 축으로 착각합니다.
"""

from heymoa.infrastructure.agent.live.inputs.vectors import QUERY_SAMPLES, QueryVectors


class _Source:
    def __init__(self, error: BaseException | None = None) -> None:
        self.asked: list[str] = []
        self._error = error

    async def aembed_query(self, text: str) -> list[float]:
        self.asked.append(text)
        if self._error is not None:
            raise self._error
        return [0.5, 0.25]


def _vectors(source: _Source) -> QueryVectors:
    return QueryVectors(source, monotonic=iter((0.0, 0.012)).__next__)


async def test_질의_하나를_임베딩합니다() -> None:
    assert await _vectors(_Source()).embed_query("배포 일정") == (0.5, 0.25)


async def test_임베딩이_실패하면_의미_축_없이_돕니다() -> None:
    """검색 한 축이 빠지는 것이 cycle 전체가 죽는 것보다 낫습니다."""
    assert await _vectors(_Source(RuntimeError("provider 5xx"))).embed_query("배포 일정") is None


async def test_실패한_호출도_소요를_표본에_남깁니다() -> None:
    """느려서 실패한 것과 바로 실패한 것을 로그로 갈라야 합니다."""
    vectors = _vectors(_Source(RuntimeError("provider 5xx")))

    await vectors.embed_query("배포 일정")

    assert list(vectors.query_ms) == [12]


async def test_소요_표본은_상한까지만_남깁니다() -> None:
    """운영 프로세스는 오래 살아 cycle 마다 쌓으면 메모리가 끝없이 늘어납니다."""
    vectors = QueryVectors(_Source(), monotonic=lambda: 0.0)

    for _ in range(QUERY_SAMPLES + 1):
        await vectors.embed_query("배포 일정")

    assert len(vectors.query_ms) == QUERY_SAMPLES
