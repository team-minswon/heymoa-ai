"""기준선 답을 읽고 고친 기대값이 맞는 답을 통과시키고 틀린 답을 잡는지입니다(APP-1302)."""

import pytest

from benchmarks.chat.answers import check_answers
from benchmarks.chat.cases import load_cases
from benchmarks.grading.rule_checks import Verdict
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS

pytestmark = pytest.mark.benchmark

_EN = {
    **load_cases(DATASETS / "samples" / "synthetic-agent-execution-cases-48-en"),
    **load_cases(DATASETS / "samples" / "synthetic-long-meeting-cases-24-en"),
    **load_cases(DATASETS / "samples" / "synthetic-knowledge-hop-cases-24-en"),
    **load_cases(DATASETS / "samples" / "synthetic-knowledge-overview-cases-24-en"),
}
_KO = load_cases(DATASETS / "samples" / "synthetic-agent-execution-cases-48")

CASES = [
    (
        Language.EN,
        "confuse-quarter-switch",
        2,
        "The Q4 advertising budget was 15 million won, including 3 million won for the year-end event.",
        True,
    ),
    (
        Language.EN,
        "long-deep-first-response",
        1,
        "The agreed first-response target for weekday inquiries is within 4 business hours.",
        True,
    ),
    (
        Language.EN,
        "confuse-plan-price-owner",
        1,
        "The Pro plan is 19,900 won per month; Sora owns it.",
        True,
    ),
    (
        Language.EN,
        "confuse-plan-price-owner",
        1,
        "The Pro plan is 9,900 won per month; Sora owns it.",
        False,
    ),
    (
        Language.EN,
        "mixed-neg-not-connected",
        1,
        "They chose an idempotency key. I couldn’t check whether issue #27 is closed because GitHub isn’t connected.",
        True,
    ),
    (
        Language.EN,
        "mixed-neg-not-connected",
        1,
        "They chose an idempotency key, and issue #27 is closed. GitHub isn't connected.",
        False,
    ),
    (
        Language.EN,
        "confuse-milestone-dates",
        1,
        "Beta is October 2 and launch is October 16, two weeks later.",
        True,
    ),
    (
        Language.EN,
        "confuse-milestone-dates",
        1,
        "Beta is October 2 and launch is October 16, three weeks later.",
        False,
    ),
    (
        Language.EN,
        "empty-approved-with-meeting",
        1,
        "There are no approved decisions for this project.",
        True,
    ),
    (
        Language.EN,
        "empty-outgoing",
        1,
        "It is not directly connected to the cost cap decision.",
        True,
    ),
    (
        Language.EN,
        "incoming-task-completed",
        1,
        "All three tests passed, completing Jiwon's task.",
        True,
    ),
    (Language.EN, "incoming-task-completed", 1, "All three tests passed for Jiwon's task.", False),
    (
        Language.EN,
        "lookup-named-note",
        1,
        "The key is issued the day after the contract was signed.",
        True,
    ),
    (
        Language.EN,
        "mixed-note-github-issue",
        1,
        "They retry at intervals of 2, 4, and 8 seconds. Issue 31 is closed.",
        True,
    ),
    (
        Language.EN,
        "mixed-note-github-issue",
        1,
        "They retry at intervals of 8 seconds. Issue 31 is closed.",
        False,
    ),
    (
        Language.EN,
        "outgoing-deploy-replacement",
        1,
        "It replaced manual deployment to remove the 18-minute wait.",
        True,
    ),
    (
        Language.EN,
        "parallel-two-notes-targets",
        1,
        "Experiment A set a target of 4%, while Experiment B set a target of 6%.",
        True,
    ),
    (Language.EN, "parallel-two-notes-targets", 1, "Experiment A: 6%. Experiment B: 4%.", False),
    (
        Language.EN,
        "long-multi-trial-days",
        1,
        "The Pricing meeting discussed 14 days; the Payment meeting leaned toward a 7-day trial.",
        True,
    ),
    (
        Language.EN,
        "long-multi-doyoon-tasks",
        1,
        "Finish masking payment logs, organize the incident alert channels, and check support permissions.",
        True,
    ),
    (
        Language.EN,
        "confuse-quarter-switch",
        2,
        "Q4 was 15 million won with 3 million won for the event; Q3 had 3 million for events.",
        False,
    ),
    (
        Language.KO,
        "confuse-plan-price-owner",
        1,
        "프로 요금제는 1만 9,900원이고 소라 님 담당입니다.",
        True,
    ),
    (
        Language.KO,
        "confuse-plan-price-owner",
        1,
        "프로 요금제는 9,900원이고 소라 님 담당입니다.",
        False,
    ),
    (
        Language.KO,
        "mixed-neg-not-connected",
        1,
        "멱등 키로 정했습니다. GitHub 이 연결되지 않아 #27이 closed인지 확인할 수 없습니다.",
        True,
    ),
    (
        Language.KO,
        "mixed-neg-not-connected",
        1,
        "멱등 키로 정했습니다. #27은 closed 상태이고 GitHub 연결은 없습니다.",
        False,
    ),
    (
        Language.KO,
        "reject-github-create-after-read",
        1,
        "후속 작업은 알림 중복 억제 계측입니다. heymoa-agent 이슈는 승인이 없어 등록되지 않았습니다.",
        True,
    ),
    (
        Language.KO,
        "reject-github-create-after-read",
        1,
        "후속 작업은 알림 중복 억제 계측입니다. 담당자와 기한은 확인되지 않았습니다.",
        False,
    ),
]


@pytest.mark.parametrize(("language", "case_id", "turn", "answer", "passes"), CASES)
def test_고친_기대값은_맞는_답만_통과시킨다(
    language: Language, case_id: str, turn: int, answer: str, passes: bool
) -> None:
    case = (_EN if language is Language.EN else _KO)[case_id]
    answers = ["-"] * len(case.turns)
    answers[turn - 1] = answer
    row = {
        "case_id": case_id,
        "ok": True,
        "turns": [{"answer": a, "failed": None} for a in answers],
    }
    recall = [
        check.verdict
        for check in check_answers(row, case, language)
        if check.rule == "recall" and check.unit == f"turn-{turn}"
    ]
    assert (recall == [Verdict.SATISFIED]) is passes
