from abc import ABC, abstractmethod

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.ledger import CandidateLedger
from heymoa.domain.entities.transcript import Transcript

__all__ = ["TranscriptAnalyzer"]


class TranscriptAnalyzer(ABC):
    @abstractmethod
    async def analyze(
        self, transcript: Transcript, *, ledger: CandidateLedger | None = None, run_key: str
    ) -> AnalysisResult:
        """끝내지 못하면 `AnalysisFailedError` 계열을 던집니다.

        원장은 검토 대상일 뿐이라 없어도 됩니다. **원장 때문에 실패하지 않습니다.**
        """
