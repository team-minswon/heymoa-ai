"""챗봇 골든셋을 Langfuse 데이터셋 실행으로 돌려 판정을 스코어로 남깁니다.

pytest 게이트와 **같은 하네스**로 답을 만들고 **같은 규칙**으로 판정합니다
(`tests/evaluation/chatbot/`). 여기서 나오는 것은 통과·실패가 아니라 회차끼리
비교하는 숫자입니다. 커버리지가 떨어졌는지는 두 회차를 나란히 놓아야 보입니다.

키가 없으면 아무것도 안 합니다. 수동 실행 전용입니다 (LLM 호출이라 과금됩니다).
CI에 넣지 않습니다 (`docs/llmops/eval.md`).

돌리기 전에 골든셋이 Langfuse와 갈렸는지 봅니다. 갈렸으면 무엇을 올려야 하는지만 찍고
실험을 안 돌리고 종료 코드 `1`로 끝냅니다 — 옛 케이스로 돌면 과금만 하고 점수는 못
믿습니다.

실행:
  LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_chatbot_eval
"""

from dataclasses import asdict
from typing import Any

from heymoa.infrastructure.container import Settings
from scripts.register_datasets import require_synced

DATASET_NAME = "chatbot-golden"


def case_score(values: list[float]) -> float | None:
    """케이스 대표값은 턴 **최솟값**입니다.

    게이트가 보려는 것이 "한 턴이라도 어겼나"라서 평균을 쓰면 한 턴의 0.0이 가려집니다.
    잰 턴이 하나도 없으면 남길 스코어가 없습니다.
    """
    return min(values) if values else None


def _turn_scores(output: list[dict[str, Any]], raw: dict[str, Any]) -> dict[str, list[float]]:
    """턴마다 규칙을 돌려 스코어 이름별 값 목록을 냅니다. 0/1 규칙도 float로 통일합니다.

    **턴 수가 케이스와 다르면 아무것도 안 남깁니다.** 덜 채점하면 대표값이 최솟값이라
    어긴 턴이 빠진 채 만점으로 보고됩니다. 실패가 성공으로 보이는 쪽이라 침묵을 고릅니다.
    """
    from tests.evaluation.chatbot.harness import TurnRun
    from tests.evaluation.chatbot.loading import build_case
    from tests.evaluation.chatbot.rules import RULES, mention_coverage

    case = build_case(raw)
    if len(output) != len(case.turns):
        return {}
    scores: dict[str, list[float]] = {}
    for turn, payload in zip(case.turns, output, strict=True):
        run = TurnRun(**payload)
        coverage = mention_coverage(run, turn)
        if coverage is not None:
            scores.setdefault("mention_coverage", []).append(coverage)
        for name, rule in RULES:
            verdict = rule(run, turn, case)
            if verdict is not None:
                scores.setdefault(name, []).append(1.0 if verdict else 0.0)
    return scores


def _evaluator() -> Any:
    """규칙 전체를 평가자 하나로 감쌉니다. 아이템 하나가 케이스 하나이고 턴이 여럿입니다."""
    from langfuse import Evaluation

    def evaluate(*, output: Any, **kwargs: Any) -> Any:
        raw = kwargs.get("input") or {}
        if not output or not raw:
            return []
        # 아이템 하나가 터져도 회차는 계속 돕니다.
        try:
            scored = _turn_scores(output, raw)
        except Exception as error:  # noqa: BLE001
            print(f"채점 실패  {raw.get('name', '?')}  {error}")
            return []
        found = []
        for name, values in scored.items():
            value = case_score(values)
            if value is not None:
                found.append(Evaluation(name=name, value=value, comment=f"턴별 {values}"))
        return found

    return evaluate


def main() -> None:
    settings = Settings.from_env()
    if not settings.observability.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return
    if not settings.llm.api_key.get_secret_value():
        print("LLM_API_KEY가 없습니다. 챗봇을 못 돌립니다.")
        return

    from langfuse import get_client
    from tests.evaluation.chatbot.harness import run_case
    from tests.evaluation.chatbot.loading import build_case

    from heymoa.infrastructure import observability

    async def task(*, item: Any, **_: Any) -> list[dict[str, Any]]:
        # 케이스 하나가 실패해도 회차는 계속 돕니다. 실패한 아이템만 빈 결과로 남습니다.
        try:
            runs = await run_case(build_case(item.input), settings)
        except Exception as error:  # noqa: BLE001
            print(f"실패  {item.id}  {error}")
            return []
        return [asdict(run) for run in runs]

    client = get_client()
    if not require_synced(client, DATASET_NAME):
        raise SystemExit(1)

    dataset = client.get_dataset(DATASET_NAME)
    result = dataset.run_experiment(
        name="chatbot",
        description="챗봇 판정 규칙 스코어",
        task=task,
        evaluators=[_evaluator()],
        max_concurrency=2,  # LLM 호출 폭주를 막습니다.
    )
    print(result.format())
    observability.flush()


if __name__ == "__main__":
    main()
