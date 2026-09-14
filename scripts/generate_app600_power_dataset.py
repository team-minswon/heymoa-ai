"""APP-600의 동결 합성 표본·partition·power artifact를 재현합니다."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from benchmarks.experiment.candidate_binding import output_schema_of
from benchmarks.experiment.candidate_power import PowerPlan, power_at
from heymoa.infrastructure.policies.loading import load_policies

ROOT = Path(__file__).resolve().parents[1]
DATASET = "synthetic-live-power-226"
TOTAL = 226
SMOKE = 4
HOLDOUT = 111


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _case(number: int) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    case_id = f"syn-power-{number:03d}"
    project = f"합성프로젝트-{number:03d}"
    owner = f"담당자-{number:03d}"
    kind, statement, mentions = _proposition(number, project, owner)
    utterances = [
        _line(1, "진행자", f"{project}의 정기 점검을 시작하겠습니다."),
        _line(2, "검토자", f"{project}를 즉시 종료하자는 말은 아이디어일 뿐 확정이 아닙니다."),
        _line(3, "진행자", "제안과 확정된 내용을 구분해서 기록해 주세요."),
        _line(4, owner, statement),
        _line(5, "검토자", f"{number % 9 + 1}개라는 숫자는 다른 안건의 참고치입니다."),
        _line(6, "진행자", "방금 확정하거나 보고한 내용만 회의 결과에 남기겠습니다."),
    ]
    session = {
        "dataset": DATASET,
        "meeting_type": "synthetic_team_meeting",
        "participants": ["진행자", "검토자", owner],
        "session_id": case_id,
        "speaker_state": "NAMED",
        "utterances": utterances,
    }
    proposal_id = f"{number:013d}"
    expectation = {
        "coverage": ["power-paired-correctness", kind.lower()],
        "events": [
            {
                "at_sequence": 4,
                "citations": [{"role": "SUPPORTS", "sequence": 4}],
                "kind": kind,
                "must_mention": mentions,
                "must_not_mention": ["즉시 종료"],
                "operation": "CREATE",
                "proposal_id": proposal_id,
            }
        ],
        "final": [
            {
                "close_reason": None,
                "kind": kind,
                "must_mention": mentions,
                "must_not_mention": ["즉시 종료"],
                "proposal_id": proposal_id,
                "status": "OPEN",
            }
        ],
        "forbid": [
            {
                "from_sequence": 1,
                "rule": "확정되지 않은 즉시 종료 제안과 다른 안건의 참고 숫자를 명제로 만들지 않습니다.",
                "to_sequence": 6,
            }
        ],
        "session_id": case_id,
        "why": "서로 독립인 합성 원천 group에서 제안과 확정 명제를 구분하는 paired correctness를 잽니다.",
    }
    return session, expectation, [kind.lower(), "hard-negative"]


def _proposition(number: int, project: str, owner: str) -> tuple[str, str, list[str]]:
    variant = number % 5
    if variant == 0:
        date = f"10월 {number % 20 + 1}일"
        return (
            "DECISION",
            f"{project}의 점진 배포를 {date}부터 적용하기로 확정합니다.",
            [project, "점진 배포", date],
        )
    if variant == 1:
        date = f"9월 {number % 20 + 1}일 오후 3시"
        return (
            "ACTION_ITEM",
            f"{owner}가 {project}의 점검표를 {date}까지 작성하겠습니다.",
            [owner, project, "점검표", date],
        )
    if variant == 2:
        count = number % 7 + 2
        return (
            "ISSUE",
            f"{project}의 처리 대기 항목 {count}개가 아직 해결되지 않았습니다.",
            [project, f"{count}개", "해결되지 않음"],
        )
    if variant == 3:
        percent = number % 15 + 80
        return (
            "STATUS_REPORT",
            f"{project}의 합성 검증 진행률은 현재 {percent}%입니다.",
            [project, f"{percent}%", "진행률"],
        )
    return (
        "INSIGHT",
        f"{project}에서는 재시도 간격을 늘렸을 때 합성 오류가 반복되지 않았습니다.",
        [project, "재시도 간격", "합성 오류"],
    )


def _line(sequence: int, speaker: str, text: str) -> dict[str, Any]:
    return {
        "finalized_after_ms": sequence * 4_000,
        "sequence": sequence,
        "speaker": speaker,
        "text": text,
    }


def _group(number: int) -> str:
    if number <= SMOKE:
        return "smoke"
    if number <= SMOKE + HOLDOUT:
        return "holdout_a"
    return "holdout_b"


def _generate_dataset() -> dict[str, list[dict[str, str]]]:
    samples = ROOT / "datasets" / "samples" / DATASET
    index_path = ROOT / "datasets" / "index" / DATASET / "session.jsonl"
    partitions: dict[str, list[dict[str, str]]] = {
        "smoke": [],
        "holdout_a": [],
        "holdout_b": [],
    }
    rows = []
    for number in range(1, TOTAL + 1):
        session, expectation, coverage = _case(number)
        case_id = str(session["session_id"])
        sample_path = samples / f"{case_id}.json"
        _write_json(sample_path, session)
        _write_json(samples / "expect" / f"{case_id}.json", expectation)
        source_project_id = f"synthetic-project-{number:03d}"
        source_meeting_id = f"synthetic-meeting-{number:03d}"
        group = _group(number)
        partitions[group].append(
            {
                "case_id": case_id,
                "source_meeting_id": source_meeting_id,
                "source_project_id": source_project_id,
            }
        )
        rows.append(
            {
                "content_sha": hashlib.sha256(sample_path.read_bytes()).hexdigest(),
                "coverage": coverage,
                "meeting_type": "synthetic_team_meeting",
                "session_id": case_id,
                "source_meeting_id": source_meeting_id,
                "source_project_id": source_project_id,
                "speaker_count": 3,
                "speaker_state": "NAMED",
                "split": group,
                "unlabelled_utterances": 0,
                "utterance_count": 6,
            }
        )
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return partitions


def _write_card() -> None:
    card = {
        "access": "public",
        "collected_by": "codex deterministic generator",
        "data_class": "synthetic",
        "description": (
            "실제 회의·제품 로그를 쓰지 않고 작성한 독립 원천 group 226개의 한국어 합성 전사입니다. "
            "4건은 smoke, 111건씩은 holdout A/B이며 기대값은 생성 규칙에서 함께 고정합니다."
        ),
        "fetch": f"scripts/generate_app600_power_dataset.py로 {DATASET}을 재현합니다.",
        "format": "json",
        "group_keys": ["source_project_id", "source_meeting_id"],
        "license": "내부 합성. 재배포 제한 없음",
        "name": DATASET,
        "redistributable": True,
        "size": TOTAL,
        "source": (
            "APP-600용 결정론적 한국어 합성 template. 실제 회의 본문·외부 dataset·관측 결과를 "
            "입력으로 사용하지 않았습니다."
        ),
        "tier": "bronze",
        "unit": "session",
        "visibility": "full",
    }
    path = ROOT / "datasets" / "cards" / f"{DATASET}.yaml"
    path.write_text(yaml.safe_dump(card, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_preregistration(partitions: dict[str, list[dict[str, str]]]) -> None:
    target = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600"
    partition = {
        "schema_version": 1,
        "group_keys": ["source_project_id", "source_meeting_id"],
        "groups": partitions,
    }
    (target / "dataset-partition.yaml").write_text(
        yaml.safe_dump(partition, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    plan = PowerPlan(
        schema_version=1,
        method="exact_conditional_mcnemar",
        calculation=(
            "n_D~Binomial(N,p10+p01), candidate-only wins|n_D~Binomial(n_D,"
            "p10/(p10+p01))로 두고 H0=0.5 exact upper-tail의 unconditional power를 합산한 뒤 "
            "target power를 처음 넘는 N을 전수 탐색합니다."
        ),
        alternative="candidate_better_one_sided",
        alpha=0.05,
        target_power=0.8,
        candidate_only_correct=0.18,
        baseline_only_correct=0.06,
        effect_difference=0.12,
        disagreement_rate=0.24,
        assumptions_are_hypotheses=True,
        computed_minimum_cases=111,
        achieved_power=0.8004666739522722,
        holdout_a_cases=HOLDOUT,
        holdout_b_cases=HOLDOUT,
        holdout_a_role=(
            "사전 가설의 검정력과 품질 gate를 한 번 판정해 후보 재설계 여부를 결정합니다."
        ),
        holdout_b_role=(
            "A 뒤 bundle을 바꾸지 않은 최종 후보만 한 번 판정하며 그 전에는 본문을 노출하지 않습니다."
        ),
        sources=(
            "https://www.stata.com/manuals/pss-2powerpairedproportions.pdf",
            "https://support.sas.com/documentation/cdl/en/statug/66103/HTML/default/statug_power_details55.htm",
            "https://www.statsmodels.org/v0.14.4/generated/statsmodels.stats.contingency_tables.mcnemar.html",
        ),
        redesign_use=(
            "A/B 각각 동일 paired 검정을 독립 partition에서 판정합니다. B 결과는 현재 bundle을 "
            "재조정하지 않고, 기각 시 새 bundle·새 미노출 holdout을 설계하는 근거로만 씁니다."
        ),
    )
    if abs(power_at(plan, plan.computed_minimum_cases) - plan.achieved_power) >= 1e-12:
        raise ValueError("동결한 achieved power가 계산 결과와 다릅니다")
    (target / "power-analysis.yaml").write_text(
        yaml.safe_dump(plan.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    _write_json(target / "output-schema.json", output_schema_of(load_policies()))


def main() -> None:
    """모든 생성물을 같은 결정론적 입력으로 다시 씁니다."""
    partitions = _generate_dataset()
    _write_card()
    _write_preregistration(partitions)


if __name__ == "__main__":
    main()
