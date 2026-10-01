"""스모크에서 정답인데 낱말 규칙에 진 답이 데이터셋 기대를 통과하는지입니다.

답은 2026-10-01 스모크(s1on) 기록에서 옮겼습니다. 기대를 고친 케이스마다 그때 진 답 하나입니다.
"""

import json

import pytest

from benchmarks.chat.answers import RECALL, check_answers
from benchmarks.chat.cases import build_case
from benchmarks.grading.rule_checks import Verdict
from tests.paths import DATASETS

SAMPLES = DATASETS / "samples"


@pytest.mark.parametrize(
    ("path", "answer"),
    [
        pytest.param(
            "synthetic-knowledge-hop-cases-24/chain2-search.json",
            "1단계: 소라가 검색 인덱스 재구축을 이어받아 재확인했습니다.\n"
            "2단계: 민형이 누락된 회의 17건을 발견해 검토를 실행 안건으로 올렸습니다.",
            id="chain2-search",
        ),
        pytest.param(
            "synthetic-knowledge-hop-cases-24/chain3-deploy.json",
            "운영 승인자가 없어서 우선순위를 바꿨습니다. 러너의 동시 실행 한도인 두 개에 "
            "맞췄습니다. 수동 배포 대기열이 11건 쌓여 계획을 바꿨습니다.",
            id="chain3-deploy",
        ),
        pytest.param(
            "synthetic-agent-execution-cases-48/confuse-plan-price-owner.json",
            "프로 요금제는 월 19,900원이며, 담당자는 소라 님입니다.",
            id="confuse-plan-price-owner",
        ),
        pytest.param(
            "synthetic-knowledge-isolation-cases-20/compare-task-status.json",
            "P1 배포 자동화 — 회귀 점검 완료\nP2 Checkout API — 회귀 점검 진행 중",
            id="compare-task-status",
        ),
        pytest.param(
            "synthetic-long-meeting-cases-24/long-reversal-annual-discount.json",
            "연간 요금제 할인율은 **마진 문제로 10%로 줄이기로 결론 났습니다**. "
            "15%로 정한 이전 결정은 변경되었습니다.",
            id="long-reversal-annual-discount",
        ),
    ],
)
def test_스모크에서_낱말_규칙에_진_정답이_회수로_셉니다(path: str, answer: str) -> None:
    case = build_case(json.loads((SAMPLES / path).read_text(encoding="utf-8")))
    row = {"case_id": path, "ok": True, "turns": [{"answer": answer, "failed": None}]}

    verdicts = [each.verdict for each in check_answers(row, case) if each.rule == RECALL]

    assert Verdict.VIOLATION not in verdicts
