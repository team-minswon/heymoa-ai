"""분석이 바깥에 요구하는 것. 구현은 infrastructure에 있다."""

from typing import Protocol

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

__all__ = ["AnalysisNotifier", "AnalysisResultStore", "TranscriptAnalyzer"]


class TranscriptAnalyzer(Protocol):
    """전사 하나를 분석 결과 하나로 바꾼다.

    어떻게 나눠서 호출하고 몇 번 다시 시도하는지는 구현이 정한다.
    """

    async def analyze(self, transcript: Transcript) -> AnalysisResult: ...


class AnalysisResultStore(Protocol):
    """이미 끝낸 분석의 결과를 보관한다.

    요청이 지금 어느 단계인지를 관리하는 곳이 아니다. 그건 heymoa-server가 한다.
    여기 있는 건 "이 analysis_id는 전에 끝냈다"는 사실뿐이다.
    """

    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...


class AnalysisNotifier(Protocol):
    """결과를 heymoa-server로 돌려보낸다."""

    async def succeeded(
        self, callback_url: str, analysis_id: str, result: AnalysisResult
    ) -> None: ...

    async def failed(
        self, callback_url: str, analysis_id: str, code: str, message: str
    ) -> None: ...
