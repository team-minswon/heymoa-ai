"""벤치마크의 조정 값을 yml 에서 읽습니다.

값과 바꿀 이유는 `settings.yml` 이 갖습니다. 여기는 모양만 정하고 기본값을 두지 않습니다 — 기본값이
코드에도 있으면 두 벌 중 어느 쪽이 쓰였는지 결과에서 가릴 수 없습니다.
"""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = [
    "DEFAULT_SETTINGS",
    "AnnotationSettings",
    "BenchmarkEnv",
    "BenchmarkSettings",
    "CodexJudgeSettings",
    "GradingSettings",
    "JudgeSettings",
    "JudgeSource",
    "ReviewQueueSettings",
    "StorageSettings",
    "UnitJudgeSettings",
    "load_settings",
]

DEFAULT_SETTINGS = Path(__file__).with_name("settings.yml")

_STRICT = ConfigDict(frozen=True, extra="forbid")

_KEY_SEGMENT = r"^[A-Za-z0-9_][A-Za-z0-9._-]*$"
"""버킷 키 한 마디입니다. `/` 도 `.`·`..` 도 못 들어가 접두사가 다른 자리를 가리키지 못합니다."""


class PathSettings(BaseModel):
    model_config = _STRICT

    results: Path
    cassettes: Path
    datasets: Path
    reports: Path


class PricingSettings(BaseModel):
    model_config = _STRICT

    snapshot: Path


class ExperimentSettings(BaseModel):
    model_config = _STRICT

    minimum_samples: int = Field(gt=0)


class JudgeSettings(BaseModel):
    model_config = _STRICT

    model: str = Field(min_length=1)
    timeout_seconds: float = Field(gt=0)


class JudgeSource(StrEnum):
    """판정자가 나가는 길입니다. 게이트웨이는 과금되고, Codex 는 구독(`codex exec`)이라 과금되지 않습니다.

    결정(decisions)은 등급 판정자만 게이트웨이의 결정 모델(`judge.model`)로 부르고 과금됩니다. 주장 판정자는
    게이트웨이 그대로입니다.
    """

    GATEWAY = "gateway"
    CODEX = "codex"
    DECISIONS = "decisions"


class CodexStudentSettings(BaseModel):
    """구독 학생이 쓰는 Codex 모델입니다. 추론 강도는 자리마다 운영 정책의 값을 씁니다."""

    model_config = _STRICT

    model: str = Field(min_length=1)


class CodexJudgeSettings(BaseModel):
    """판정자 출처가 Codex 일 때 등급·주장 판정자 둘이 같이 쓰는 모델입니다."""

    model_config = _STRICT

    model: str = Field(min_length=1)
    effort: str = Field(min_length=1)
    timeout_seconds: float = Field(gt=0)


class UnitJudgeSettings(BaseModel):
    """내용 단위 정답을 뽑고 대조하는 두 계열입니다. 둘 다 구독 경로라 과금되지 않습니다."""

    model_config = _STRICT

    sol_model: str = Field(min_length=1)
    sol_effort: str = Field(min_length=1)
    sonnet_model: str = Field(min_length=1)
    concurrency: int = Field(gt=0)


class VerificationSettings(BaseModel):
    model_config = _STRICT

    anchor_tolerance: int = Field(ge=0)
    reaction_gap: float = Field(ge=0)
    gate_flip_share: float = Field(ge=0, le=1)
    gate_flip_lower: float = Field(ge=0, le=1)
    gate_false_alarm: float = Field(ge=0, le=1)
    noise_ceiling: float = Field(ge=0)


class LiveSettings(BaseModel):
    model_config = _STRICT

    batch_lines: int = Field(gt=0)
    feed_proposals: bool
    concurrent_sessions: int = Field(gt=0)


class GradingSettings(BaseModel):
    model_config = _STRICT

    live_context_lines: int = Field(ge=0)


class ChatSettings(BaseModel):
    model_config = _STRICT

    max_approvals: int = Field(ge=0)
    note_line_interval_ms: int = Field(gt=0)
    search_min_term_chars: int = Field(ge=1)


_CODEX_FAMILY = "openai"
"""Codex 구독은 OpenAI 모델로만 답합니다. 모델 이름에 계열 머리가 없어 따로 둡니다."""


def _family(model: str) -> str:
    """게이트웨이 모델 이름의 `/` 앞이 계열(provider)입니다."""
    return model.split("/", 1)[0]


class AnnotationSettings(BaseModel):
    """앵커 초안을 따로 매기는 두 계열입니다. 판정자는 여기 들어가지 않습니다."""

    model_config = _STRICT

    models: tuple[str, str]
    candidates: int = Field(gt=0)
    timeout_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def require_distinct_families(self) -> "AnnotationSettings":
        """두 주석 모델의 계열이 다른지 확인합니다. 같은 계열끼리의 일치는 계열 편향을 못 거릅니다.

        Raises:
            ValueError: 두 모델이 같은 계열입니다.
        """
        first, second = self.models
        if _family(first) == _family(second):
            raise ValueError(f"앵커 주석 모델 둘은 서로 다른 계열이어야 합니다: {first}, {second}")
        return self


class ReviewQueueSettings(BaseModel):
    model_config = _STRICT

    large_gap: int = Field(ge=1)
    boundary_grades: tuple[int, ...]
    uncertainty_markers: tuple[str, ...] = Field(min_length=1)
    injection_min_drop: int = Field(ge=1)
    max_items: int = Field(gt=0)


class ReportSettings(BaseModel):
    model_config = _STRICT

    example_grades: tuple[int, ...]


class StorageSettings(BaseModel):
    model_config = _STRICT

    lanes: str = Field(pattern=_KEY_SEGMENT)
    cassettes: str = Field(pattern=_KEY_SEGMENT)
    datasets: str = Field(pattern=_KEY_SEGMENT)


class BenchmarkSettings(BaseModel):
    """`main` 이 한 번 읽어 아래로 인자로 넘깁니다."""

    model_config = _STRICT

    paths: PathSettings
    pricing: PricingSettings
    experiment: ExperimentSettings
    judge: JudgeSettings
    claim_judge: JudgeSettings
    """주장 분해·라벨·포함·관계 판정자입니다. 등급 판정자와 따로 바꿔 잽니다."""

    judge_source: JudgeSource
    codex_judge: CodexJudgeSettings
    codex_student: CodexStudentSettings
    unit_judges: UnitJudgeSettings
    verification: VerificationSettings
    live: LiveSettings
    grading: GradingSettings
    chat: ChatSettings
    annotation: AnnotationSettings
    review_queue: ReviewQueueSettings
    report: ReportSettings
    storage: StorageSettings

    @property
    def judge_in_use(self) -> JudgeSettings:
        """등급 판정자입니다. 출처가 Codex 면 `codex_judge` 의 모델입니다."""
        return self._codex_or(self.judge)

    @property
    def claim_judge_in_use(self) -> JudgeSettings:
        """주장 판정자입니다. 출처가 Codex 면 등급 판정자와 같은 Codex 모델입니다."""
        return self._codex_or(self.claim_judge)

    def _codex_or(self, gateway: JudgeSettings) -> JudgeSettings:
        if self.judge_source is not JudgeSource.CODEX:
            return gateway
        codex = self.codex_judge
        return JudgeSettings(model=codex.model, timeout_seconds=codex.timeout_seconds)

    def require_annotators_apart_from_judge_in_use(self) -> None:
        """앵커 주석 모델이 실제로 쓰는 판정자와 다른 계열인지 확인합니다. Codex 판정자는 OpenAI 계열입니다.

        읽을 때의 검사(`require_annotators_apart_from_judge`)는 게이트웨이 판정자만 봅니다. 출처는 명령이
        덮을 수 있어 주석을 부르기 직전에 이것으로 다시 봅니다.

        Raises:
            ValueError: 주석 모델 하나가 쓰는 판정자와 같은 계열입니다.
        """
        if self.judge_source is JudgeSource.CODEX:
            judge, family = self.codex_judge.model, _CODEX_FAMILY
        else:
            judge, family = self.judge.model, _family(self.judge.model)
        if any(_family(model) == family for model in self.annotation.models):
            raise ValueError(f"앵커 주석 모델은 판정자({judge})와 다른 계열이어야 합니다")

    @model_validator(mode="after")
    def require_annotators_apart_from_judge(self) -> "BenchmarkSettings":
        """앵커 주석 모델이 판정자와 다른 계열인지 확인합니다. 같으면 판정자가 제 계열이 만든 앵커를 재현합니다.

        Raises:
            ValueError: 주석 모델 하나가 판정자와 같은 계열입니다.
        """
        judge = _family(self.judge.model)
        if any(_family(model) == judge for model in self.annotation.models):
            raise ValueError(
                f"앵커 주석 모델은 판정자({self.judge.model})와 다른 계열이어야 합니다"
            )
        return self


class BenchmarkEnv(BaseSettings):
    """기계마다 다른 결과 보관 값을 `BENCHMARK_*` 환경변수와 `.env` 에서 읽습니다.

    yml 이 아니라 여기인 것은 SSO 프로필 이름과 버킷이 사람과 계정마다 달라서입니다.
    빈 값은 "안 줌" 입니다. 프로필이 비면 boto3 기본 자격 증명 순서를 따릅니다.
    """

    model_config = SettingsConfigDict(
        env_prefix="BENCHMARK_", env_file=".env", extra="ignore", frozen=True
    )

    aws_profile: str = ""
    aws_region: str = ""
    results_bucket: str = ""
    index_database_url: str = ""
    """검색이 판정 대상인 실험이 실물 색인을 올릴 전용 Postgres(pgvector) 입니다. 개발 DB 를 주면 안 됩니다 —
    색인 행이 섞입니다."""

    @property
    def is_remote_enabled(self) -> bool:
        """버킷이 비면 원격 보관을 안 합니다. 실행을 막지 않고 결과를 로컬에만 둡니다."""
        return bool(self.results_bucket.strip())


def load_settings(path: Path) -> BenchmarkSettings:
    """설정 yml 을 읽습니다.

    Raises:
        pydantic.ValidationError: 모르는 키가 있거나 값이 범위를 벗어났습니다.
    """
    return BenchmarkSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
