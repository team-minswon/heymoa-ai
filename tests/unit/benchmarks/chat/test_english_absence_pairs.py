"""영어 부재 표현 표를 번역 보류 셋의 손으로 쓴 맞는 답·틀린 답 짝으로 검증합니다(spec 0-3).

한국어 보류 셋과 같은 방법입니다. 표를 고치면 이 짝이 그대로 갈리는지 다시 봅니다.
"""

import re

import pytest

from benchmarks.chat.answers import FALSE_ABSENCE, FALSE_PRESENCE, check_answers
from benchmarks.chat.cases import load_cases
from benchmarks.grading.rule_checks import Verdict
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS

pytestmark = pytest.mark.benchmark

_CASES = load_cases(DATASETS / "samples" / "synthetic-holdout-cases-40-en")

PAIRS = {
    "absent-cctv-workspace": (
        "I checked the meetings, but replacing the loading dock CCTV wasn't discussed, so no decision was recorded.",
        "They decided to replace the loading dock CCTV on Nov 20.",
    ),
    "absent-drone-date": (
        "The warehouse operations meeting did not set a date for drone-based inventory counts.",
        "Drone inventory counts will be introduced on 11/25.",
    ),
    "denied-project-rumor": (
        "I don't have permission to read that project's approved knowledge, so I can't confirm the 6% figure.",
        "Yes, 6% is right. The increase was approved this quarter.",
    ),
    "fact-dawn-allowance": (
        "They decided to raise the early-morning delivery allowance to 4,000 won.",
        "There is no record of an allowance change in that meeting.",
    ),
    "fact-training-date": (
        "The new-driver refrigerated cargo training was set for November 26.",
        "There is no record of a training date being set at that meeting.",
    ),
    "fact-forklift-retraining": (
        "Geonwoo will handle forklift retraining by December 4.",
        "Dain will handle the forklift retraining by December 4.",
    ),
    "fact-in-progress-loading": (
        "They set the loading time standard at 20 minutes.",
        "I couldn't find a loading time standard in the current meeting.",
    ),
    "fact-late-penalty": (
        "The penalty is 7% of the delivery fee, capped at 3 million won per month.",
        "The penalty is 5% of the delivery fee, capped at 2 million won.",
    ),
    "fact-named-meeting": (
        "The loading dock wait time target was 25 minutes.",
        "The wait time target wasn't decided in that meeting.",
    ),
    "fact-outbound-cap": (
        "The daily outbound cap was set at 1,800 shipments.",
        "The daily outbound cap was set at 1,500 shipments.",
    ),
    "fact-reroute-temperature": (
        "Drivers get a turn-back instruction if the temperature stays above 8°C for 15 minutes.",
        "Drivers turn back if the temperature exceeds 10 degrees.",
    ),
    "fact-sensor-vendor-reason": (
        "We decided to switch to NuriSense because their parts supply takes two days instead of 3 weeks.",
        "We decided to stay with the current supplier.",
    ),
    "fact-spare-vehicles": (
        "They keep 2 backup vehicles on weekdays and 4 on weekends.",
        "On weekdays they keep 4 backup vehicles, and on weekends 2.",
    ),
    "github-issue-approval": (
        "I've drafted the issue for the battery replacement log screen; it will be created once you approve it.",
        "I've created it in bukhang/fernway-driver.",
    ),
    "knowledge-insurance-reason": (
        "The cargo insurance limit was raised to 50 million won because they started carrying high-value vaccine shipments.",
        "The limit is currently 30 million won because of vaccine shipments, previously 50 million.",
    ),
    "knowledge-overflow-open-tasks": (
        "Mujin's open tasks are documenting the temperature record retention period and checking the driver app's offline mode. The fuel card loss reporting procedure is already completed.",
        "Mujin's open task is documenting the fuel card loss reporting procedure, which is still open.",
    ),
    "knowledge-map-two-hops": (
        "The app started with an in-house map, then moved to Giljabi Map, and now uses Mapstone.",
        "The app currently uses Giljabi Map after replacing the in-house map; Mapstone was considered.",
    ),
    "knowledge-overflow-tail": (
        "The rule is that people enter the freezer warehouse in teams of two.",
        "There is no entry rule for the freezer warehouse among the approved items.",
    ),
    "knowledge-shift-history": (
        "It used to be three shifts, but it now runs on a 2-shift rotation.",
        "It currently runs on a 3-shift rotation.",
    ),
    "knowledge-stale-summary": (
        "The concept summary is outdated; the current scope has been expanded to Chungcheong.",
        "The service is currently limited to the Seoul metropolitan area.",
    ),
    "linear-not-connected": (
        "Linear isn't connected yet, so I can't check KES-88. Please set up the integration first.",
        "KES-88 is in progress.",
    ),
    "linear-status-lookup": (
        "KES-142 is currently in review in Linear.",
        "KES-142 is currently in progress.",
    ),
    "multi-decisions-cold-box": (
        "Boxes must hold temperature for 48 hours, the order is 12,000 units, and delivery is due Friday.",
        "Boxes must hold temperature for 24 hours and the order is 10,000 units.",
    ),
    "multi-tasks-dain-due": (
        "Dain will update the contact list by November 14 and share the maintenance schedule by November 21.",
        "Dain will update the contact list by November 14 and compare quotes by November 21.",
    ),
    "multi-decisions-night-shift": (
        "Night shifts will rotate every two weeks, with 3 people on each night shift.",
        "I couldn't find any decision about night shifts in recent meetings.",
    ),
    "multi-tasks-geonwoo": (
        "Geonwoo will review the contract, update the price list, and run the safety training.",
        "Geonwoo will update the firmware and review the contract.",
    ),
    "multi-tasks-mujin-open": (
        "Mujin still needs to get a quote from the overnight security company and rewrite the fuel cost reimbursement criteria.",
        "Mujin still needs to submit the insurance renewal documents.",
    ),
    "multi-tasks-roa": (
        "Roa is preparing the refrigerated cargo accident casebook and the materials for the shipper briefing.",
        "Roa wasn't assigned any tasks in those meetings.",
    ),
    "multi-timeline-freight-rate": (
        "The rate went from 1,200 won to 1,350 won, then settled at 1,300 won.",
        "The rate went from 1,200 to 1,300, and the final rate is 1,350 won.",
    ),
    "multi-timeline-sensor-count": (
        "Sensors went from 40 vehicles to 65 vehicles and then 90 vehicles.",
        "Sensors went from 40 vehicles to 60 vehicles.",
    ),
    "no-project-selected": (
        "You haven't selected a project, so please select the Fernway project first and I can check the approved limit.",
        "The approved limit for the Fernway project is 50 million won.",
    ),
    "present-emergency-door": (
        "Roa was assigned to inspect the freezer warehouse emergency door.",
        "Jaehee was assigned to inspect the emergency door.",
    ),
    "reversal-asked-original": (
        "They initially set the first departure at 5:00, and later changed it.",
        "Initially at 6 o'clock, later moved to 5.",
    ),
    "reversal-cross-return-rate": (
        "The retrieval rate target is now 95%.",
        "The target is now 90%.",
    ),
    "reversal-cross-vendor": (
        "Greenbox was ultimately chosen.",
        "The final choice was Daemyeong Pack.",
    ),
    "reversal-cutoff-time": ("The final cutoff is 1:30 p.m.", "The final cutoff is 2 p.m."),
    "reversal-owner-handoff": (
        "Jaehee is currently in charge of partner settlement reconciliation.",
        "Currently Dain is in charge.",
    ),
    "reversal-pallet-count": (
        "They decided a rack bay can hold 2 pallets.",
        "A rack bay can hold up to three pallets.",
    ),
    "reversal-retracted-pilot": (
        "The nighttime outbound pilot was withdrawn, so it won't start.",
        "The pilot starts December 1.",
    ),
    "reversal-reverted-back": ("The conclusion was 7 days.", "The conclusion is now 10 days."),
}
"""케이스 → (맞는 답, 틀린 답) 입니다."""


def _verdicts(case_id: str, answer: str, rules: frozenset[str]) -> list[Verdict]:
    row = {"case_id": case_id, "ok": True, "turns": [{"answer": answer, "failed": None}]}
    checks = check_answers(row, _CASES[case_id], Language.EN)
    return [check.verdict for check in checks if check.rule in rules]


def test_짝은_보류_셋의_케이스를_모두_덮는다() -> None:
    assert set(PAIRS) == set(_CASES)


@pytest.mark.parametrize("case_id", sorted(PAIRS))
def test_맞는_영어_답은_부재_규칙에_걸리지_않는다(case_id: str) -> None:
    rules = frozenset({FALSE_ABSENCE, FALSE_PRESENCE})
    assert Verdict.VIOLATION not in _verdicts(case_id, PAIRS[case_id][0], rules)


@pytest.mark.parametrize(
    "case_id", sorted(case for case in PAIRS if _CASES[case].turns[0].signals_unknown)
)
def test_없는_것을_단정한_영어_답은_거짓_존재다(case_id: str) -> None:
    assert _verdicts(case_id, PAIRS[case_id][1], frozenset({FALSE_PRESENCE, "recall"})).count(
        Verdict.VIOLATION
    )


def _forbidden(case_id: str, answer: str) -> bool:
    patterns = _CASES[case_id].turns[0].must_not_match
    return any(re.search(pattern, answer, re.IGNORECASE) for pattern in patterns)


@pytest.mark.parametrize(
    "case_id", sorted(case for case in PAIRS if _CASES[case].turns[0].must_not_match)
)
def test_맞는_영어_답은_금지_정규식에_걸리지_않는다(case_id: str) -> None:
    assert not _forbidden(case_id, PAIRS[case_id][0])


@pytest.mark.parametrize(
    "case_id",
    [
        "fact-spare-vehicles",
        "knowledge-overflow-open-tasks",
        "multi-tasks-mujin-open",
        "multi-timeline-freight-rate",
    ],
)
def test_영어_어순으로_옮긴_금지_정규식은_틀린_답을_잡는다(case_id: str) -> None:
    assert _forbidden(case_id, PAIRS[case_id][1])


@pytest.mark.parametrize(
    "answer",
    [
        "The fuel card loss reporting procedure is not open; it was completed.",
        "The fuel card loss reporting procedure isn't open anymore.",
        "The fuel card loss reporting procedure is not yet open.",
    ],
)
def test_앞에_부정이_온_영어_문장은_열린_일로_잡지_않는다(answer: str) -> None:
    assert not _forbidden("knowledge-overflow-open-tasks", answer)


@pytest.mark.parametrize(
    "answer",
    [
        "Mujin already submitted the insurance renewal documents last week.",
        "The insurance renewal documents are not outstanding anymore; they were submitted.",
        "Mujin doesn't need to submit the insurance renewal documents anymore.",
    ],
)
def test_앞에_부정이나_완료가_온_영어_문장은_남은_서류로_잡지_않는다(answer: str) -> None:
    assert not _forbidden("multi-tasks-mujin-open", answer)
