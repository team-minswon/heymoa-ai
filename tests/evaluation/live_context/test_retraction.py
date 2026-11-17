"""취소 발화가 철회로 닫히는가 — 실제 모델로 N회 돌려 다수결로 잽니다 (APP-539).

숫자만 냅니다. 게이트(음성 남발 0, 미발생률이 기준선보다 작다)는 회차 표를 보는 사람이
판정합니다 — `docs/llmops/eval.md` "게이트와 숫자를 갈라 놓는다".
"""

import asyncio
import hashlib
import itertools
import json
import os
import subprocess
from pathlib import Path

import pytest

from heymoa.application.dto.live import ClassificationResultDto, LiveSnapshotDto
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex
from tests.evaluation.execution import require_api_key
from tests.evaluation.live_context.retraction.dataset import Session, load_retraction_dataset
from tests.evaluation.live_context.retraction.judge import summarize
from tests.replay.session import ReplayReport, replay_session

pytestmark = [pytest.mark.asyncio]

ROUNDS_ENV = "APP539_RETRACTION_ROUNDS"
DEFAULT_ROUNDS = 5
"""회차 편차가 케이스 단위로 커서(20건 중 10건이 회차마다 뒤집힘) 한 회차로는 못 가릅니다."""
CONCURRENCY_ENV = "APP539_RETRACTION_CONCURRENCY"
DEFAULT_CONCURRENCY = 8
"""세션 8 × 회차 5 × 발화 30 이면 호출 1,200회라 순차로는 판 하나에 50분입니다."""


async def test_취소_발화의_철회를_N회_다수결로_잰다() -> None:
    dataset = load_retraction_dataset()
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    policies = load_policies()
    prompts = policies.prompt_fallbacks
    # 피드가 없는 자리라 색인을 snapshot 이 대신합니다 (public smoke 와 같은 이유).
    index = SnapshotShortlistIndex()
    classifier = build_live_context_classifier(
        ModelRegistry(
            api_key,
            settings.base_url,
            timeout_seconds=policies.gateway.request_timeout_seconds,
            providers=policies.gateway.allowed_providers,
        ),
        StaticPrompts(prompts),
        policies.live.context,
        index,
        window_lines=policies.live.max_context_segments,
        phrases=LivePhrases.from_phrases(policies.phrases),
    )
    tokenizer = TiktokenCodec()
    rounds = int(os.environ.get(ROUNDS_ENV, DEFAULT_ROUNDS))
    gate = asyncio.Semaphore(int(os.environ.get(CONCURRENCY_ENV, DEFAULT_CONCURRENCY)))

    async def replay(session: Session, round_index: int) -> tuple[str, ReplayReport]:
        counter = itertools.count()

        async def classify(snapshot: LiveSnapshotDto) -> ClassificationResultDto:
            result = await classifier.classify(
                index.mirror(snapshot),
                run_key=f"{session.session}_{round_index}_{next(counter)}",
            )
            assert isinstance(result, ClassificationResultDto)
            return result

        async with gate:
            report = await replay_session(session.utterances, classify, tokenizer=tokenizer)
        return session.session, report

    # 회차마다 note id 가 새로 발급되어 같은 세션의 회차끼리도 후보가 안 섞입니다.
    finished = await asyncio.gather(
        *(
            replay(session, round_index)
            for round_index in range(rounds)
            for session in dataset.sessions
        )
    )
    reports: dict[str, list[ReplayReport]] = {item.session: [] for item in dataset.sessions}
    for name, report in finished:
        reports[name].append(report)

    summary = summarize(dataset.cases, reports)
    print(
        "APP539_RETRACTION_EVAL="
        + json.dumps(
            summary.to_json(
                dataset=dataset.root.name,
                model=policies.live.context.model,
                prompt_hash=hashlib.sha256(
                    prompts[ClassificationPolicy().prompt].encode()
                ).hexdigest()[:12],
                code_rev=_head(),
            ),
            ensure_ascii=False,
        )
    )
    # 회차가 0 이거나, 호출이 하나라도 실패했거나, 표가 빠진 케이스가 있으면 판정이 아닙니다.
    assert summary.complete, (
        f"회차 {summary.rounds}, 실패한 주기 {summary.failed_cycles}, 결과 없는 표 {summary.no_votes}, "
        f"표가 빠진 케이스 {[f'{c.case.session}#{c.case.sequence}' for c in summary.short_cases]}"
    )


def _head() -> str:
    root = Path(__file__).resolve().parents[3]
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
