"""Candidate 채점이 실제로 수행한 단위와 판정자 호출의 영수증입니다."""

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import Touched
from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.outputs import ClaimDecomposition
from benchmarks.grading.claims.tasks import claim_id
from benchmarks.grading.grades import (
    ClaimLog,
    ClaimRecord,
    GradeLog,
    RuleCheckLog,
    RuleCheckRecord,
)

if TYPE_CHECKING:
    from benchmarks.experiment.candidate_evidence import CandidateRunBinding
    from benchmarks.grading.claims.judging import ClaimSeat
    from benchmarks.grading.execution.context import Graded
    from benchmarks.grading.seats import RuleExecutionReceipt

_HEX = r"^[0-9a-f]{64}$"


class GradingProducerReceipt(BaseModel):
    """grade_folder가 실제 입력·단위·transport 계측에서 만든 영수증입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(ge=1)
    producer: Literal["benchmarks.grading.run.grade_folder"]
    grade_units: tuple[str, ...] = Field(min_length=1)
    rule_units: tuple[str, ...] = Field(min_length=1)
    claim_units: tuple[str, ...] = Field(min_length=1)
    judge_mode: Literal["record", "replay"]
    judge_invocations: int = Field(gt=0)
    judge_cassette_response_sha256: dict[str, str] = Field(min_length=1)
    consumed_input_sha256: dict[str, str] = Field(min_length=1)

    @model_validator(mode="after")
    def require_unique_units_and_hashes(self) -> "GradingProducerReceipt":
        for units in (self.grade_units, self.rule_units, self.claim_units):
            if len(units) != len(set(units)):
                raise ValueError("grading producer receipt의 작업 단위가 겹칩니다")
        hashes = (
            *self.judge_cassette_response_sha256.values(),
            *self.consumed_input_sha256.values(),
        )
        if any(len(value) != 64 or set(value) - set("0123456789abcdef") for value in hashes):
            raise ValueError("grading producer receipt의 SHA가 올바르지 않습니다")
        if len(self.judge_cassette_response_sha256) > self.judge_invocations:
            raise ValueError("grading producer receipt의 cassette 수가 호출 수보다 많습니다")
        return self


def build_grading_receipt(
    folder: Path,
    graded: "Graded",
    binding: "CandidateRunBinding",
    meter: Meter,
    touched: Touched,
    mode: Mode,
    seat: "ClaimSeat",
    rule_receipt: "RuleExecutionReceipt",
    consumed_input_sha256: dict[str, str],
) -> GradingProducerReceipt:
    """채점 루프가 소비한 단위와 transport 계측을 서로 대조해 영수증을 만듭니다."""
    expected_grades = tuple(
        _key(row["condition"], row["case_id"], subject.unit_id)
        for row, subject in graded.units(graded.ok_rows())
    )
    grades = GradeLog(folder).read()
    actual_grades = tuple(_key(item.condition, item.case_id, item.unit_id) for item in grades)
    if actual_grades != expected_grades:
        raise ValueError("grade unit이 live_subjects batch unit과 정확히 일치하지 않습니다")
    rules = RuleCheckLog(folder).read()
    if rules != rule_receipt.records:
        raise ValueError("rule-check log가 실제 rule layer 실행 결과와 정확히 일치하지 않습니다")
    if binding.workflow is Workflow.LIVE:
        _require_live_rule_units(binding.case_ids, rules)
    claims = ClaimLog(folder).read()
    rule_units = tuple(_key(item.condition, item.case_id, item.rule, item.unit) for item in rules)
    claim_units = tuple(
        _key(item.condition, item.case_id, item.unit_id, item.task, item.claim_id or "-")
        for item in claims
    )
    expected_claims = tuple(
        _key(row["condition"], row["case_id"], unit.unit_id)
        for row in graded.ok_rows()
        for unit in (seat.statements(row, graded.cases[row["case_id"]]) if seat.statements else ())
    )
    _require_claim_units(expected_claims, claims)
    calls = meter.tallies[Role.JUDGE].calls
    responses = {
        key: digest for key, digest in sorted(touched.seen.items()) if key not in touched.misses
    }
    if calls <= 0 or not responses or mode not in (Mode.RECORD, Mode.REPLAY):
        raise ValueError("candidate grading은 실제 cassette·meter 판정자 호출이 있어야 합니다")
    _require_cassette_bytes(folder, responses)
    expected_consumed = {
        "rubric": binding.rubric_sha256,
        "scale": binding.scale_sha256,
        **{f"prompt:{name}": digest for name, digest in binding.claim_prompt_hashes.items()},
        **{f"transcript:{name}": digest for name, digest in binding.case_content_shas.items()},
    }
    if consumed_input_sha256 != expected_consumed:
        raise ValueError("grader가 실제 소비한 입력 bytes가 candidate binding과 다릅니다")
    return GradingProducerReceipt(
        schema_version=1,
        producer="benchmarks.grading.run.grade_folder",
        grade_units=expected_grades,
        rule_units=rule_units,
        claim_units=claim_units,
        judge_mode=mode.value,
        judge_invocations=calls,
        judge_cassette_response_sha256=responses,
        consumed_input_sha256=consumed_input_sha256,
    )


def validate_cassette_receipt(folder: Path, receipt: GradingProducerReceipt) -> None:
    """판정 때 저장·재생한 response bytes가 영수증과 같은지 다시 봅니다."""
    _require_cassette_bytes(folder, receipt.judge_cassette_response_sha256)


def validate_grading_receipt(
    folder: Path,
    receipt: GradingProducerReceipt,
    binding: "CandidateRunBinding",
) -> None:
    """영수증을 현재 logs·manifest·cassette·동결 입력과 다시 대조합니다."""
    from benchmarks.experiment.manifest import ExperimentRecord

    validate_cassette_receipt(folder, receipt)
    record = ExperimentRecord.read(folder)
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    judge_usage = summary.get("usage", {}).get("judge", {})
    if (
        record.judge_mode != receipt.judge_mode
        or not record.judge_served
        or judge_usage.get("calls") != receipt.judge_invocations
    ):
        raise ValueError("grader invocation provenance가 manifest·meter와 다릅니다")
    expected_inputs = {
        "rubric": binding.rubric_sha256,
        "scale": binding.scale_sha256,
        **{f"prompt:{name}": digest for name, digest in binding.claim_prompt_hashes.items()},
        **{f"transcript:{name}": digest for name, digest in binding.case_content_shas.items()},
    }
    if receipt.consumed_input_sha256 != expected_inputs:
        raise ValueError("grader가 소비한 transcript·rubric·scale·prompt snapshot이 다릅니다")
    grades = GradeLog(folder).read()
    rules = RuleCheckLog(folder).read()
    claims = ClaimLog(folder).read()
    actual_grades = tuple(_key(item.condition, item.case_id, item.unit_id) for item in grades)
    actual_rules = tuple(_key(item.condition, item.case_id, item.rule, item.unit) for item in rules)
    actual_claims = tuple(
        _key(item.condition, item.case_id, item.unit_id, item.task, item.claim_id or "-")
        for item in claims
    )
    if (
        actual_grades != receipt.grade_units
        or actual_rules != receipt.rule_units
        or actual_claims != receipt.claim_units
    ):
        raise ValueError("grader receipt의 grade·rule·claim 작업 단위가 logs와 다릅니다")
    rows = [
        json.loads(line)
        for line in (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    expected_grades = tuple(
        _key(row["condition"], row["case_id"], f"batch-{batch['from']}-{batch['to']}")
        for row in rows
        if row.get("ok") is True
        for batch in row.get("batches", ())
        if "error" not in batch
    )
    if receipt.grade_units != expected_grades:
        raise ValueError("grade receipt가 실제 live_subjects batch cardinality와 다릅니다")
    if binding.workflow is Workflow.LIVE:
        _require_live_rule_units(binding.case_ids, rules)
    expected_claims = {
        _key(row["condition"], row["case_id"], f"batch-{batch['from']}-{batch['to']}")
        for row in rows
        if row.get("ok") is True
        for batch in row.get("batches", ())
        if "error" not in batch
        and any(_change_content(change) for change in batch.get("changes", ()))
    }
    decomposition_units = {
        _key(item.condition, item.case_id, item.unit_id)
        for item in claims
        if item.task == "decomposition"
    }
    if decomposition_units != expected_claims:
        raise ValueError("claim receipt가 실제 live_statements batch cardinality와 다릅니다")
    _require_claim_units(
        tuple(
            _key(item.condition, item.case_id, item.unit_id)
            for item in claims
            if item.task == "decomposition"
        ),
        claims,
    )


def _change_content(change: dict[str, object]) -> str:
    raw_target = change.get("target")
    target = cast(dict[str, object], raw_target) if isinstance(raw_target, dict) else {}
    return str(change.get("content") or target.get("content") or "")


def _require_cassette_bytes(folder: Path, expected: dict[str, str]) -> None:
    cassette = FileCassette(folder / "judge-cassettes")
    for key, digest in expected.items():
        path = cassette.path_of(key)
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            body = bytes.fromhex(saved["body"])
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError(f"judge cassette bytes를 읽지 못했습니다: {key}") from error
        if hashlib.sha256(body).hexdigest() != digest:
            raise ValueError(f"judge cassette response SHA가 다릅니다: {key}")


def _require_claim_units(expected: tuple[str, ...], claims: tuple[ClaimRecord, ...]) -> None:
    decompositions = [item for item in claims if item.task == "decomposition"]
    if (
        tuple(_key(item.condition, item.case_id, item.unit_id) for item in decompositions)
        != expected
    ):
        raise ValueError("claim decomposition unit이 live_statements batch unit과 다릅니다")
    if any(item.task not in {"decomposition", "label"} for item in claims):
        raise ValueError("live candidate claim task에 예상 밖 과제가 섞였습니다")
    expected_label_keys: list[str] = []
    actual_label_keys = [
        _key(item.condition, item.case_id, item.unit_id, item.claim_id)
        for item in claims
        if item.task == "label"
    ]
    for decomposition in decompositions:
        if decomposition.output is None or decomposition.raw != decomposition.output:
            raise ValueError("claim task의 검증 출력과 실제 tool-call raw가 다릅니다")
        parsed = ClaimDecomposition.model_validate(decomposition.output)
        expected_labels = tuple(
            claim_id((origin.source_id for origin in found.origins), found.text)
            for found in parsed.claims
        )
        labels = tuple(
            item
            for item in claims
            if item.task == "label"
            and item.condition == decomposition.condition
            and item.case_id == decomposition.case_id
            and item.unit_id == decomposition.unit_id
        )
        if tuple(item.claim_id for item in labels) != expected_labels:
            raise ValueError("claim label key·cardinality가 decomposition 출력과 다릅니다")
        expected_label_keys.extend(
            _key(decomposition.condition, decomposition.case_id, decomposition.unit_id, found)
            for found in expected_labels
        )
        if any(item.output is None or item.raw != item.output for item in labels):
            raise ValueError("claim task의 검증 출력과 실제 tool-call raw가 다릅니다")
    if actual_label_keys != expected_label_keys:
        raise ValueError("claim label에 decomposition과 결속되지 않은 작업 단위가 있습니다")


def _require_live_rule_units(case_ids: tuple[str, ...], rules: tuple[RuleCheckRecord, ...]) -> None:
    """모든 live case가 EVENT·FINAL·FORBID 전체 층을 실제로 거쳤는지 봅니다."""
    required = {"EVENT", "FINAL", "FORBID"}
    for case_id in case_ids:
        found = {str(item.rule) for item in rules if item.case_id == case_id}
        if not required.issubset(found):
            raise ValueError(f"rule receipt의 EVENT·FINAL·FORBID가 완전하지 않습니다: {case_id}")


def _key(*parts: object) -> str:
    return "|".join(str(part) for part in parts)
