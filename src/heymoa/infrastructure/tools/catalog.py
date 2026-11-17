"""provider 모듈이 내놓는 도구를 모아 묶음으로 폅니다."""

import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from langchain_core.tools import BaseTool

from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.knowledge.graph import GraphTraverser
from heymoa.application.interfaces.knowledge.project_knowledge import ProjectKnowledge
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    ProjectKnowledgeRepository,
)
from heymoa.application.interfaces.search.proposal_search import ProposalReader
from heymoa.application.interfaces.search.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.interfaces.write_intents import WriteIntents
from heymoa.application.policies.chat import WebSearchSpec
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.card_texts import card_language
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["ToolCatalog", "ToolDeps"]

logger = logging.getLogger(__name__)

TRUNCATED = "\n\n(결과가 길어 앞부분만 실었습니다)"


@dataclass(frozen=True, slots=True)
class ToolDeps:
    """도구가 쓰는 의존 중 앱 수명 동안 사는 것입니다."""

    search: TranscriptReader
    external: Transport
    """외부 provider 호출을 보내는 transport 입니다."""

    knowledge: ProjectKnowledge

    graph: GraphTraverser
    """승인 지식의 관계를 읽는 서비스입니다."""

    external_writes: bool
    """쓰기 도구가 바깥 서비스에 실제로 써도 되는지입니다."""

    proposals: ProposalReader | None
    """회의 중에 정리된 명제를 뜻으로 찾습니다. 비어 있으면 `proposals_search` 가 쓸 수 없다고 답합니다."""

    agendas: AgendaReader | None = None
    """회의 안건 제목 색인입니다. 비어 있으면 `agendas_search` 가 쓸 수 없다고 답합니다."""

    knowledge_index: ProjectKnowledgeRepository | None = None
    """승인 항목 색인입니다. 비어 있으면 이웃을 관계 순서로 싣습니다."""

    heymoa: AgentApi | None = None
    """heymoa 안의 읽기·쓰기(에이전트 내부 경로)입니다. 비어 있으면 heymoa 도구가 쓸 수 없다고 답합니다."""
    web: WebSearch | None = None
    """웹 검색입니다. 비어 있으면 `web_search` 가 쓸 수 없다고 답합니다."""

    web_policy: WebSearchSpec | None = None
    """웹 검색의 문이 읽는 정책(턴당 검색 수·검색어 길이)입니다. `web` 과 같이 채웁니다."""

    phrases: Mapping[str, str] = field(default_factory=dict)
    """모델 입력에 코드가 끼우는 언어별 문구입니다. 비어 있으면 한국어 문구를 씁니다."""

    intents: WriteIntents | None = None
    """바깥 쓰기를 승인 하나에 한 번만 보내도록 표시합니다. 비어 있으면 표시하지 않습니다."""


class ToolCatalog:
    def __init__(
        self, specs: Iterable[ToolSpec], *, phrases: Mapping[str, str] | None = None
    ) -> None:
        self._phrases = phrases or {}
        self._specs = tuple(specs)
        self._by_model_name = {spec.model_name: spec for spec in self._specs}

    @property
    def phrases(self) -> Mapping[str, str]:
        return self._phrases

    @property
    def bundle_names(self) -> frozenset[str]:
        return frozenset(spec.bundle for spec in self._specs)

    def write_model_names(self) -> frozenset[str]:
        """승인 게이트가 실행 직전에 대조하는 쓰기 도구 이름입니다."""
        return frozenset(spec.model_name for spec in self._specs if spec.kind == "write")

    def prepare_of(self, model_name: str) -> Any:
        """카드를 내기 전에 바뀌기 전 값을 읽는 함수를 돌려줍니다. 없으면 `None` 입니다."""
        spec = self._by_model_name.get(model_name)
        return spec.prepare if spec is not None else None

    def names_of(self, model_name: str) -> Any:
        """카드를 내기 전에 대상 이름을 읽는 함수를 돌려줍니다. 없으면 `None` 입니다."""
        spec = self._by_model_name.get(model_name)
        return spec.names if spec is not None else None

    def shows_step(self, model_name: str) -> bool:
        """호출이 단계 줄로 서는지 판정합니다. 모르는 이름은 섭니다."""
        spec = self._by_model_name.get(model_name)
        return spec is None or spec.step_line

    def is_write(self, model_name: str) -> bool:
        spec = self._by_model_name.get(model_name)
        return spec is not None and spec.kind == "write"

    def contract_name(self, model_name: str) -> str:
        """모델 이름을 계약 이름으로 바꿉니다. 모르는 이름은 그대로 돌려줍니다."""
        spec = self._by_model_name.get(model_name)
        return spec.name if spec else model_name

    def summarize_call(
        self, model_name: str, args: Any, references: ChatReferences | None = None
    ) -> str | None:
        """승인 카드 한 줄을 만듭니다.

        Returns:
            모르는 도구, 잘못된 인자, 카드 생성 중 예외면 `None` 입니다.
        """
        spec = self._by_model_name.get(model_name)
        if spec is None or not isinstance(args, dict):
            return None
        try:
            with card_language(self._phrases):
                if spec.describe is not None and references is not None:
                    return spec.describe(args, references)
                return spec.summarize(args) if spec.summarize is not None else None
        except Exception as error:
            logger.debug(
                "도구 카드 요약을 못 만들었습니다: tool=%s code=%s %s",
                model_name,
                type(error).__name__,
                failure_where(error),
            )
            return None

    def card_call(self, model_name: str, args: Any) -> dict[str, Any] | None:
        """승인 카드 구조를 만듭니다.

        Returns:
            카드가 없거나 만들다 예외가 나면 `None` 입니다.
        """
        spec = self._by_model_name.get(model_name)
        if spec is None or spec.card is None or not isinstance(args, dict):
            return None
        try:
            with card_language(self._phrases):
                card = spec.card(args)
        except Exception as error:
            logger.debug(
                "승인 카드를 못 만들었습니다: tool=%s code=%s %s",
                model_name,
                type(error).__name__,
                failure_where(error),
            )
            return None
        return dict(card) if card is not None else None

    def target(self, model_name: str, args: Any, references: ChatReferences) -> ToolTarget | None:
        """카드가 가리키는 대상을 찾습니다.

        Returns:
            못 찾거나 예외가 나면 `None` 입니다.
        """
        spec = self._by_model_name.get(model_name)
        if spec is None or not isinstance(args, dict):
            return None
        try:
            return spec.target(args, references)
        except Exception as error:
            logger.debug(
                "도구 카드 대상을 못 찾았습니다: tool=%s code=%s %s",
                model_name,
                type(error).__name__,
                failure_where(error),
            )
            return None

    def has_write(self, bundles: Collection[str]) -> bool:
        """묶음에 쓰기 도구가 있는지 판정합니다."""
        return any(spec.kind == "write" for spec in self._for_bundles(bundles))

    def needs_credentials(self, bundles: Collection[str]) -> frozenset[str]:
        """묶음들이 요구하는 연동을 돌려줍니다."""
        return frozenset(
            spec.credential for spec in self._for_bundles(bundles) if spec.credential is not None
        )

    def unknown_bundles(self, bundles: Collection[str]) -> frozenset[str]:
        return frozenset(bundles) - self.bundle_names

    def build_tools(
        self,
        bundles: Collection[str],
        deps: ToolDeps,
        *,
        integrations: Collection[str] = (),
    ) -> list[BaseTool]:
        """묶음을 도구로 폅니다. 연동이 안 된 도구는 뺍니다."""
        return [
            spec.build(deps)
            for spec in self._for_bundles(bundles)
            if spec.credential is None or spec.credential in integrations
        ]

    def build_all_tools(self, bundles: Collection[str], deps: ToolDeps) -> list[BaseTool]:
        """연동과 상관없이 묶음의 도구를 전부 폅니다. 실행 노드가 씁니다."""
        return [spec.build(deps) for spec in self._for_bundles(bundles)]

    def model_names(
        self, bundles: Collection[str], integrations: Collection[str]
    ) -> frozenset[str]:
        return frozenset(
            spec.model_name
            for spec in self._for_bundles(bundles)
            if spec.credential is None or spec.credential in integrations
        )

    def clamp_result(self, model_name: str, text: str) -> str:
        """결과를 그 도구의 상한까지 행 단위로 줄입니다. 모르는 이름은 줄이지 않습니다."""
        spec = self._by_model_name.get(model_name)
        if spec is None or len(text) <= spec.max_chars:
            return text
        kept: list[str] = []
        used = 0
        for line in text.splitlines():
            if used + len(line) + 1 <= spec.max_chars:
                kept.append(line)
                used += len(line) + 1
                continue
            if not kept:
                kept.append(line[: spec.max_chars])
            break
        return "\n".join(kept) + self._phrases.get("code/chat/card/truncated", TRUNCATED)

    def _for_bundles(self, bundles: Collection[str]) -> Iterable[ToolSpec]:
        wanted = frozenset(bundles)
        return (spec for spec in self._specs if spec.bundle in wanted)
