"""분석 골든셋을 Langfuse 데이터셋 실행으로 돌려 규칙을 스코어로 남깁니다.

키가 없으면 아무것도 안 합니다. 수동 실행 전용입니다 (LLM 호출이라 과금됩니다).
CI에 넣지 않습니다 (`docs/llmops/eval.md`).

run 이름에 세 섹션 프롬프트의 production 버전을 담습니다. 프롬프트를 UI에서 고쳐
버전을 올린 뒤 다시 돌리면, Langfuse UI에서 두 실행의 규칙별 점수 델타가 보입니다.

돌리기 전에 골든셋이 Langfuse와 갈렸는지 봅니다. 갈렸으면 무엇을 올려야 하는지만 찍고
실험을 안 돌리고 종료 코드 `1`로 끝냅니다 — 옛 케이스로 돌면 과금만 하고 점수는 못
믿습니다.

실행:
  LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_analysis_eval
"""

import json
from collections.abc import Callable
from typing import Any

from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.policies.loading import load_policies
from scripts.register_datasets import require_synced

DATASET_NAME = "analysis-golden"

SECTIONS = load_policies().analysis.sections
"""분석 항목입니다. 원본은 `sections.yml`이고 순서가 run 이름을 정합니다."""


def _run_name(versions: dict[str, int]) -> str:
    """섹션 버전을 `SECTIONS` 순서로 이어 붙입니다. 예: analysis-v2.1.3"""
    return "analysis-v" + ".".join(str(versions[s.key]) for s in SECTIONS)


def _evaluators() -> list[Callable[..., Any]]:
    """`RULES`를 Langfuse 평가자로 감쌉니다. 규칙이 `None`이면 스코어를 안 남깁니다.

    평가자는 `output`(분석 필드 dict)과 `expected_output`(케이스 expect dict)을 받습니다.
    """
    from langfuse import Evaluation
    from tests.evaluation.analysis.rules import RULES, Fields

    def make(name: str, rule: Callable[..., bool | None]) -> Callable[..., Any]:
        def evaluator(
            *,
            output: Fields,
            expected_output: dict[str, Any],
            **_: Any,
        ) -> Any:
            verdict = rule(output, expected_output)
            if verdict is None:
                return []  # 해당 없음 — 스코어를 안 남깁니다.
            return Evaluation(
                name=name,
                value=1.0 if verdict else 0.0,
                comment=None if verdict else "규칙 위반",
            )

        return evaluator

    return [make(name, rule) for name, rule in RULES]


def _fetch_versions(client: Any) -> dict[str, int]:
    """세 섹션의 production 프롬프트 버전을 조회합니다. 캐시를 건너뜁니다."""
    versions: dict[str, int] = {}
    for section in SECTIONS:
        prompt = client.get_prompt(
            section.prompt, label="production", type="text", cache_ttl_seconds=0
        )
        versions[section.key] = prompt.version
    return versions


def main() -> None:
    settings = Settings.from_env()
    if not settings.observability.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return
    if not settings.llm.api_key.get_secret_value():
        print("OPENAI_API_KEY가 없습니다. 분석을 못 돌립니다.")
        return

    from langfuse import get_client
    from tests.evaluation.analysis.loading import build_transcript
    from tests.evaluation.analysis.rules import Fields, fields_of

    from heymoa.infrastructure import observability
    from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
    from heymoa.infrastructure.llm.prompts import LangfusePrompts, StaticPrompts
    from heymoa.infrastructure.llm.registry import ModelRegistry
    from heymoa.infrastructure.policies.loading import load_policies

    # 콜백 팩토리가 전역 Langfuse 클라이언트를 초기화합니다.
    fallbacks = load_policies().prompt_fallbacks
    analyzer = LangGraphAnalyzer(
        load_policies().analysis,
        ModelRegistry(
            settings.llm.api_key.get_secret_value(),
            settings.llm.base_url,
            timeout_seconds=load_policies().gateway.request_timeout_seconds,
            providers=load_policies().gateway.allowed_providers,
        ),
        LangfusePrompts(fallbacks, load_policies().prompt_fetch)
        if settings.observability.tracing_enabled
        else StaticPrompts(fallbacks),
        observability.build_callback_factory(settings.observability),
    )
    client = get_client()

    async def task(*, item: Any, **_: Any) -> Fields:
        transcript = build_transcript(item.input)
        result = await analyzer.analyze(transcript, run_key=f"eval-{item.id}")
        return fields_of(result, transcript)

    if not require_synced(client, DATASET_NAME):
        raise SystemExit(1)

    versions = _fetch_versions(client)
    dataset = client.get_dataset(DATASET_NAME)
    result = dataset.run_experiment(
        name=_run_name(versions),
        description="분석 규칙 스코어",
        task=task,
        evaluators=_evaluators(),
        max_concurrency=2,  # LLM 호출 폭주를 막습니다.
        metadata={"prompt_versions": json.dumps(versions)},
    )
    print(result.format())
    observability.flush()


if __name__ == "__main__":
    main()
