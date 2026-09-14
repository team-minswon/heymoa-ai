"""지표의 해석 구간입니다. 정의가 사전등록한 구간 파일에서 읽습니다."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from benchmarks.experiment.definition import INITIAL_BANDS

__all__ = ["BANDS", "Band", "load_bands"]


BANDS = Path(__file__).parents[1] / INITIAL_BANDS
"""초기 구간 파일입니다. 정의가 고른 다른 구간 파일도 같은 폴더(`benchmarks/report/`)에 둡니다."""


class Band(BaseModel):
    """지표 하나의 해석 구간입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    good: float
    bad: float
    higher_is_better: bool
    relative: bool = False
    source: str

    def verdict(self, value: float) -> str:
        """양호·주의·불량 중 하나입니다."""
        if self.higher_is_better:
            return "양호" if value >= self.good else "불량" if value < self.bad else "주의"
        return "양호" if value <= self.good else "불량" if value > self.bad else "주의"


def load_bands(path: Path) -> dict[str, Band]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {name: Band.model_validate(band) for name, band in raw.items()}
