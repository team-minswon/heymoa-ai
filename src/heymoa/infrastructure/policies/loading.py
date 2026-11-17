"""정책 파일을 읽어 한 덩어리로 합성합니다.

**manifest 하나가 정본이고 나머지는 그것이 가리킵니다.** 자리별 파일을 합치지 않는
이유는, 합치면 자리 정의와 그 자리의 설정이 갈라져서 하나를 지웠을 때 다른 쪽이
고아가 되기 때문입니다.

환경변수는 여기서 안 읽습니다. 접속 정보와 시크릿은 `config/settings.py`가 읽고
조립이 둘을 합칩니다 — 그래야 yml 에 자격 증명이 들어갈 자리가 안 생깁니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.policies.chat import ChatPolicy, ProgressLines
from heymoa.application.policies.classification import LiveContextPolicy
from heymoa.application.policies.gateway import GatewayPolicy
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy
from heymoa.application.policies.nodes import ModelSpec, NodeSpec
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.policies.retrieval import InternalSearchPolicy
from heymoa.application.policies.runtime import (
    AnalysisQueuePolicy,
    ChatAdmissionPolicy,
    ChatDrainPolicy,
    IndexingPolicy,
    LiveLanePolicy,
    ServerReadRetryPolicy,
    ToolsPolicy,
    TurnLockPolicy,
)
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.code_texts import code_texts
from heymoa.infrastructure.policies.translations import translated

__all__ = ["MANIFEST_FILE", "Manifest", "Policies", "load_languages", "load_policies"]

MANIFEST_FILE = "heymoa.yml"


class PolicyFiles(BaseModel):
    """자리별 정책 파일의 이름입니다. manifest 옆에서 찾습니다."""

    model_config = ConfigDict(frozen=True)

    chat: str
    live: str
    meeting_analysis: str
    knowledge_graph: str
    relations: str
    agendas: str
    prompts: str
    phrases: str


class Manifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    gateway: GatewayPolicy
    turn_lock: TurnLockPolicy
    live: LiveLanePolicy
    indexing: IndexingPolicy
    tools: ToolsPolicy
    server_reads: ServerReadRetryPolicy
    chat_admission: ChatAdmissionPolicy = ChatAdmissionPolicy()
    chat_drain: ChatDrainPolicy
    analysis_queue: AnalysisQueuePolicy
    internal_search: InternalSearchPolicy
    policies: PolicyFiles


@dataclass(frozen=True, slots=True)
class Policies:
    """부르는 자리가 주입받는 것입니다. 어느 파일에서 왔는지는 여기서 사라집니다."""

    gateway: GatewayPolicy
    turn_lock: TurnLockPolicy
    lane: LiveLanePolicy
    indexing: IndexingPolicy
    tools: ToolsPolicy
    server_reads: ServerReadRetryPolicy
    chat_admission: ChatAdmissionPolicy
    chat_drain: ChatDrainPolicy
    analysis_queue: AnalysisQueuePolicy
    internal_search: InternalSearchPolicy
    chat: ChatPolicy
    live: LiveContextPolicy
    meeting_analysis: MeetingAnalysisPolicy
    knowledge_graph: KnowledgeGraphPolicy
    relations: RelationPolicy
    agendas: AgendaSettlePolicy
    language: Language
    """`prompt_fallbacks`·`phrases` 의 언어입니다."""

    prompt_fallbacks: Mapping[str, str]
    phrases: Mapping[str, str]
    """모델 입력에 코드가 끼우는 고정 문구입니다. `prompt_fallbacks` 와 같은 언어입니다."""

    def __post_init__(self) -> None:
        """호출 대기가 없는 한 번의 확정·해석·정리 예산을 전체 실행 기한과 대조합니다."""
        meeting = self.meeting_analysis
        summary = meeting.agenda_summary
        agendas = self.agendas
        stages = (
            agendas.handoff_wait_seconds
            + agendas.final_budget_seconds
            + 2 * summary.unit_timeout_seconds
        )
        if stages >= meeting.run_timeout_seconds:
            raise ValueError(
                "회의 뒤 안건 확정 예산과 그 뒤 단계 시간의 합이 실행 기한보다 짧아야 합니다"
            )

    def call_sites(self) -> tuple[ModelSpec, ...]:
        """모델을 부르는 채팅 자리 전부입니다. 기동 검증이 이것을 게이트웨이와 대조합니다.

        지식 그래프 예산은 모델을 부르지 않아 여기 없습니다. 임베딩은 빠집니다 — 게이트웨이 모델 목록에 임베딩이 하나도 없어서 대조할
        대상이 없습니다. 그쪽은 기동에서 한 번 불러 살아있음만 봅니다.
        """
        return (
            *self.chat.call_specs(),
            self.live.context,
            self.live.precision_judge,
            self.meeting_analysis.assignments,
            self.meeting_analysis.deletion_reconnection,
            self.agendas.live,
            self.agendas.relation,
            self.agendas.closing,
            self.agendas.final,
            self.meeting_analysis.agenda_prose,
            self.meeting_analysis.meeting_overview,
            self.meeting_analysis.meeting_links.candidate,
            self.meeting_analysis.meeting_links.verify,
            self.meeting_analysis.meeting_links.agenda,
            self.meeting_analysis.meeting_links.pairs,
        )


def load_policies(path: Path | None = None, language: Language = Language.KO) -> Policies:
    """`path`를 주면 그 manifest 를, 안 주면 패키지에 담긴 것을 읽습니다.

    Args:
        language: `prompt_fallbacks`·`phrases` 에 채울 언어입니다.
    """
    beside = path.parent if path else None
    manifest = _parse(Manifest, _read(MANIFEST_FILE, beside) if path is None else _text(path))
    files = manifest.policies
    phrases = _load_phrases(files.phrases, language, beside)
    chat = _load(ChatPolicy, files.chat, beside)
    relations = _load(RelationPolicy, files.relations, beside)
    if translated(phrases, "code/chat/progress/") is not None:
        progress = ProgressLines.model_validate(
            {name: phrases[f"code/chat/progress/{name}"] for name in ProgressLines.model_fields}
        )
        chat = chat.model_copy(update={"progress": progress})
    if translated(phrases, "code/live/relation_label/") is not None:
        relations = _with_labels(relations, phrases)
    return Policies(
        gateway=manifest.gateway,
        turn_lock=manifest.turn_lock,
        lane=manifest.live,
        indexing=manifest.indexing,
        tools=manifest.tools,
        server_reads=manifest.server_reads,
        chat_admission=manifest.chat_admission,
        chat_drain=manifest.chat_drain,
        analysis_queue=manifest.analysis_queue,
        internal_search=manifest.internal_search,
        chat=chat,
        live=_load(LiveContextPolicy, files.live, beside),
        meeting_analysis=_load(MeetingAnalysisPolicy, files.meeting_analysis, beside),
        knowledge_graph=_load(KnowledgeGraphPolicy, files.knowledge_graph, beside),
        relations=relations,
        agendas=_load(AgendaSettlePolicy, files.agendas, beside),
        language=language,
        prompt_fallbacks=_load_prompts(files.prompts, language, beside),
        phrases=phrases,
    )


def load_languages(path: Path | None = None) -> dict[Language, Policies]:
    """두 언어의 필수 자원을 검사하고 기동에 쓸 묶음을 돌려줍니다."""
    bundles = {language: load_policies(path, language) for language in Language}
    ko, en = bundles[Language.KO], bundles[Language.EN]
    if ko.prompt_fallbacks.keys() != en.prompt_fallbacks.keys():
        raise ValueError("한국어와 영어 지시문 키가 다릅니다")
    if _shared_phrases(ko) != _shared_phrases(en):
        raise ValueError("한국어와 영어 공통 문구 키가 다릅니다")
    if {key for key in en.phrases if key.startswith("code/")} != code_texts():
        raise ValueError("영어 코드 문구 키가 요구 목록과 다릅니다")
    for policies in bundles.values():
        required = {spec.prompt for spec in policies.call_sites() if isinstance(spec, NodeSpec)}
        if required - policies.prompt_fallbacks.keys():
            raise ValueError(f"{policies.language} 필수 지시문이 빠졌습니다")
        if any(
            not isinstance(text, str) or not text.strip()
            for text in (*policies.prompt_fallbacks.values(), *policies.phrases.values())
        ):
            raise ValueError(f"{policies.language} 지시문이나 문구가 비었습니다")
    return bundles


def _with_labels(relations: RelationPolicy, phrases: dict[str, str]) -> RelationPolicy:
    """관계 종류마다 그 언어의 라벨로 바꿉니다. 판정·반응 규칙은 언어와 무관해 그대로 둡니다."""
    rules = {
        kind: rule.model_copy(
            update={
                "label": phrases[f"code/live/relation_label/{rule.field}"],
                "evidence": rule.evidence and phrases[f"code/live/relation_evidence/{rule.field}"],
            }
        )
        for kind, rule in relations.relations.items()
    }
    return relations.model_copy(update={"relations": rules})


def _shared_phrases(policies: Policies) -> set[str]:
    return {key for key in policies.phrases if not key.startswith(("chat/tool/", "code/"))}


def _load_prompts(folder: str, language: Language, beside: Path | None) -> dict[str, str]:
    """언어 폴더의 축 파일을 모두 합칩니다.

    Raises:
        ValueError: 한 언어 안에서 같은 이름이 두 파일에 있습니다.
    """
    root = resources.files(__package__) if beside is None else beside
    lang = root.joinpath(folder).joinpath(language.value)
    if not lang.is_dir():
        raise FileNotFoundError(f"{language} 지시문 폴더가 없습니다: {lang}")
    prompts: dict[str, str] = {}
    for file in sorted(
        (f for f in lang.iterdir() if f.name.endswith(".yml")), key=lambda f: f.name
    ):
        loaded = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        if duplicated := prompts.keys() & loaded.keys():
            raise ValueError(
                f"{language.value} 지시문 이름이 두 파일에 있습니다: {sorted(duplicated)}"
            )
        prompts.update(loaded)
    return prompts


def _load_phrases(folder: str, language: Language, beside: Path | None) -> dict[str, str]:
    """그 언어의 문구 파일입니다. 파일이 없으면 기동을 막습니다."""
    root = resources.files(__package__) if beside is None else beside
    file = root.joinpath(folder).joinpath(f"{language.value}.yml")
    if not file.is_file():
        raise FileNotFoundError(f"{language} 문구 파일이 없습니다: {file}")
    loaded: dict[str, str] = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    return loaded


def _load[P: BaseModel](policy: type[P], name: str, beside: Path | None) -> P:
    return _parse(policy, _read(name, beside))


def _parse[P: BaseModel](policy: type[P], raw: str) -> P:
    return policy.model_validate(yaml.safe_load(raw))


def _read(name: str, beside: Path | None) -> str:
    if beside is None:
        return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")
    return _text(beside / name)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")
