from collections.abc import Mapping
from dataclasses import dataclass

__all__ = ["LivePhrases"]


@dataclass(frozen=True, slots=True)
class LivePhrases:
    """실시간 추출·정밀 판정 입력과 출력 스키마에 코드가 끼우는 문구입니다.

    언어마다 `policies/phrases/<언어>.yml` 에서 읽습니다. 스키마 문구는 cycle 마다 같아야 캐시가 서므로
    조립할 때 한 번 정하고 바꾸지 않습니다.
    """

    precision_window: str
    precision_batch: str
    precision_items: str
    precision_evidence: str
    schema_batch_line: str
    schema_window_line: str
    schema_replace_content: str
    schema_analysis: str

    @staticmethod
    def names() -> tuple[str, ...]:
        """문구 파일에서 읽는 이름입니다. 필드 순서와 같습니다."""
        return tuple(f"live/{field}" for field in LivePhrases.__dataclass_fields__)

    @classmethod
    def from_phrases(cls, phrases: Mapping[str, str]) -> "LivePhrases":
        """Raises:
        KeyError: 그 언어의 문구 파일에 실시간 문구가 빠졌습니다. 조립할 때 멈춥니다.
        """
        return cls(*(phrases[name] for name in cls.names()))
