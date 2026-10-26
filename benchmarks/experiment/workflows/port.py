"""workflow 실행기가 구현하는 port와 실행 입력입니다."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Protocol

from benchmarks.experiment.recording import Row
from benchmarks.settings import BenchmarkSettings
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.persistence.search import Embeddings
from heymoa.infrastructure.policies.loading import Policies


@dataclass(frozen=True, slots=True)
class CaseSet[T]:
    """한 실험이 도는 케이스와 그것을 읽은 원천입니다."""

    origin: str
    cases: tuple[tuple[str, T], ...]


@dataclass(frozen=True, slots=True)
class SearchIndex:
    """검색이 판정 대상인 실험의 실물 색인 자리입니다. 임베딩은 조건의 카세트를 지납니다."""

    database_url: str
    embeddings: Embeddings


@dataclass(frozen=True, slots=True)
class RunContext:
    """조건 하나를 도는 동안 workflow 실행기가 쓰는 의존입니다."""

    experiment: str
    condition: str
    policies: Policies
    models: ModelRegistry
    settings: BenchmarkSettings
    index: SearchIndex | None = None
    """비면 검색은 대역입니다."""
    note_state: str | None = None
    """채팅 케이스의 범위 회의에 붙일 노트 상태입니다(`meeting`·`review`). 비면 상태 없이 돕니다."""
    language: Language = Language.KO
    """케이스 본문의 언어입니다. 검색 대역이 낱말을 대는 법을 고릅니다."""


class WorkflowAdapter[T](Protocol):
    """케이스마다 성공이나 실패를 기록 한 줄로 냅니다."""

    def rows(self, cases: CaseSet[T], run: RunContext) -> AsyncGenerator[Row]: ...
