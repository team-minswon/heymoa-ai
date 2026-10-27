"""도구 카탈로그. provider 모듈이 무엇을 내놓는지 여기서 모아 묶음으로 폅니다.

바인딩과 실행이 같은 카탈로그를 봐야 합니다. 갈라지면 모델이 이름을 지어내
승인 게이트를 우회하는 길이 생깁니다.
"""

import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from langchain_core.tools import BaseTool

from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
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
    """도구가 물어야 하는 것 중 앱 수명 동안 사는 것입니다.

    턴마다 바뀌는 것(조회 창구·크리덴셜)은 runtime context로 갑니다.
    """

    search: TranscriptReader
    external: Transport
    """외부 provider 호출을 낼 자리입니다. 테스트가 transport를 갈아끼웁니다."""

    knowledge: ProjectKnowledge

    graph: GraphTraverser
    """승인 지식의 관계를 읽는 서비스입니다. `knowledge` 와 같은 서버를 봅니다."""

    external_writes: bool
    """쓰기 도구가 바깥 서비스에 실제로 써도 되는지입니다. 랩과 로컬은 막습니다."""

    proposals: ProposalReader | None
    """회의 중에 정리된 명제를 뜻으로 찾습니다. 비어 있으면 `proposals_search` 가 쓸 수 없다고 답합니다."""

    agendas: AgendaReader | None = None
    """회의 안건 제목 색인입니다. 비어 있으면 `agendas_search` 가 쓸 수 없다고 답합니다."""

    knowledge_index: ProjectKnowledgeRepository | None = None
    """승인 항목 색인입니다. 한 걸음 도구가 이웃을 찾는 것과 가까운 순서로 세울 때 씁니다.
    비어 있으면 관계 순서로 싣습니다."""

    heymoa: AgentApi | None = None
    """heymoa 안의 읽기·쓰기(에이전트 내부 경로)입니다. 비어 있으면 heymoa 도구가 쓸 수 없다고 답합니다."""
    web: WebSearch | None = None
    """웹 검색입니다. 비어 있으면 `web_search` 가 쓸 수 없다고 답합니다."""

    web_policy: WebSearchSpec | None = None
    """웹 검색의 문이 읽는 정책(턴당 검색 수·검색어 길이)입니다. `web` 과 같이 채웁니다."""

    phrases: Mapping[str, str] = field(default_factory=dict)
    """모델 입력에 코드가 끼우는 그 언어의 문구입니다(`Policies.phrases`). 비면 한국어 본문 그대로입니다."""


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
        """승인 게이트가 실행 직전에 대조하는 집합입니다."""
        return frozenset(spec.model_name for spec in self._specs if spec.kind == "write")

    def prepare_of(self, model_name: str) -> Any:
        """카드 전에 읽을 값이 있는 쓰기면 그 읽기입니다. 없으면 `None` 입니다."""
        spec = self._by_model_name.get(model_name)
        return spec.prepare if spec is not None else None

    def names_of(self, model_name: str) -> Any:
        """카드 전에 대상 이름을 읽는 쓰기면 그 읽기입니다. 없으면 `None` 입니다."""
        spec = self._by_model_name.get(model_name)
        return spec.names if spec is not None else None

    def shows_step(self, model_name: str) -> bool:
        """단계 줄로 서는 호출인가. 모르는 이름(모델이 지어낸 것)은 지금처럼 섭니다."""
        spec = self._by_model_name.get(model_name)
        return spec is None or spec.step_line

    def is_write(self, model_name: str) -> bool:
        spec = self._by_model_name.get(model_name)
        return spec is not None and spec.kind == "write"

    def contract_name(self, model_name: str) -> str:
        """모르는 이름(모델이 지어낸 것)은 그대로 돌려줍니다."""
        spec = self._by_model_name.get(model_name)
        return spec.name if spec else model_name

    def summarize_call(
        self, model_name: str, args: Any, references: ChatReferences | None = None
    ) -> str | None:
        """승인 카드 한 줄입니다. 모르는 도구나 잘못된 JSON도 실행을 막지 않습니다.

        번호표를 주면 번호로 무엇을 여는지 말하는 도구(`describe`)가 그것을 씁니다.

        `Exception`을 통째로 잡습니다. 카드를 못 만드는 것이 승인을 못 받는 것보다
        가벼운데, 좁게 잡으면 어느 provider가 새 예외를 내는 날 턴이 죽습니다.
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
        """승인 카드의 구조입니다. [summarize_call]과 같은 이유로 예외를 통째로 잡습니다 — 없으면 한 줄로 묻습니다."""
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
        """카드가 가리키는 곳입니다. [summarize]와 같은 이유로 예외를 통째로 잡습니다."""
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
        """직결 도구 검증용입니다. 승인 게이트 밖에 쓰기가 섞이면 기동을 막아야 합니다."""
        return any(spec.kind == "write" for spec in self._for_bundles(bundles))

    def needs_credentials(self, bundles: Collection[str]) -> frozenset[str]:
        """이 묶음들이 요구하는 연동입니다.

        직결 도구 검증이 씁니다. 직결은 연동 필터 없이 통째로 바인딩되므로, 연동이
        필요한 도구가 섞이면 안 연결한 사용자에게도 보이고 부르면 401로 끝납니다.
        """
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
        """묶음을 실제 도구로 폅니다. 연동 안 된 도구는 모델에게 아예 안 보입니다."""
        return [
            spec.build(deps)
            for spec in self._for_bundles(bundles)
            if spec.credential is None or spec.credential in integrations
        ]

    def build_all_tools(self, bundles: Collection[str], deps: ToolDeps) -> list[BaseTool]:
        """연동을 안 보고 전부 폅니다. 실행 노드가 씁니다.

        실행 쪽은 무엇이 올지 몰라서 다 들고 있어야 하고, 부를 수 있는지는
        `model_names`가 호출 직전에 다시 봅니다.
        """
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
        """결과를 그 도구의 상한까지 줄입니다. 행 단위로 자릅니다.

        글자 수로 자르면 id가 담긴 행이 반토막 나서 모델이 다음 호출에 쓸 값을
        잃습니다. 모르는 이름은 실행된 적이 없으니 안 자릅니다.
        """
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
            # 첫 행부터 상한을 넘으면 그 행만 글자로 자릅니다. 안 그러면 결과가
            # 통째로 사라져 도구를 부른 의미가 없어집니다.
            if not kept:
                kept.append(line[: spec.max_chars])
            break
        return "\n".join(kept) + self._phrases.get("code/chat/card/truncated", TRUNCATED)

    def _for_bundles(self, bundles: Collection[str]) -> Iterable[ToolSpec]:
        wanted = frozenset(bundles)
        return (spec for spec in self._specs if spec.bundle in wanted)
