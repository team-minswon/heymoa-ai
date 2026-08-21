import io
from typing import Any, cast

from heymoa.application.identifiers.tsid import Tsid
from tests.evaluation.live_context._case_contract.agreement import Agreement, load_agreement
from tests.evaluation.live_context._case_contract.expected import parse_case
from tests.evaluation.live_context._case_contract.models import (
    ANNOTATED_CASES_FILE,
    ANNOTATED_MANIFEST_FILE,
    ANNOTATED_SCHEMA_VERSION,
    KINDS,
    PHENOMENA,
    AnnotatedCase,
    AnnotatedCaseSet,
    AnnotationProtocol,
    EvaluationPins,
)
from tests.evaluation.live_context._case_contract.snapshot import eval_tsid
from tests.evaluation.live_context.loading import validate_meeting_disjoint
from tests.evaluation.live_context.private_contract import (
    PrivateEvalDataset,
    PrivateEvalError,
    decode_json_object,
    sha256_bytes,
)
from tests.evaluation.live_context.private_records import require_direct_file


def load_annotated_cases(dataset: PrivateEvalDataset) -> AnnotatedCaseSet:
    manifest_path = dataset.root / ANNOTATED_MANIFEST_FILE
    cases_path = dataset.root / ANNOTATED_CASES_FILE
    for path in (manifest_path, cases_path):
        require_direct_file(dataset.root, path)
    manifest_raw = manifest_path.read_bytes()
    _expect(
        sha256_bytes(manifest_raw) == dataset.approval.annotation_manifest_sha,
        "annotationManifestSha mismatch",
    )
    manifest = decode_json_object(manifest_raw, ANNOTATED_MANIFEST_FILE)
    raw = cases_path.read_bytes()
    pins, reported, minimums, raw_labels = _manifest(manifest, raw, dataset)
    agreement = load_agreement(dataset.root, raw_labels)
    cases = _cases(raw, dataset, pins, agreement)
    validate_meeting_disjoint(case.identity for case in cases)
    protocol = _protocol(reported, minimums, agreement, dataset, cases)
    return AnnotatedCaseSet(pins, protocol, cases)


def eval_run_key(case_id: str) -> Tsid:
    return eval_tsid("run", case_id)


def _manifest(
    value: dict[str, Any], raw: bytes, dataset: PrivateEvalDataset
) -> tuple[EvaluationPins, dict[str, Any], dict[str, Any], dict[str, Any]]:
    _keys(
        value,
        {
            "schemaVersion",
            "casesFile",
            "casesSha256",
            "sourceExportSha256",
            "rawLabels",
            "pins",
            "annotation",
            "minimumSliceSamples",
        },
        "annotation manifest",
    )
    _expect(_string(value, "schemaVersion") == ANNOTATED_SCHEMA_VERSION, "schemaVersion mismatch")
    _expect(_string(value, "casesFile") == ANNOTATED_CASES_FILE, "casesFile mismatch")
    _expect(_sha(value, "casesSha256") == sha256_bytes(raw), "casesSha256 mismatch")
    _expect(
        _sha(value, "sourceExportSha256") == dataset.manifest.export_sha,
        "sourceExportSha256 mismatch",
    )
    pins = _pins(_object(value, "pins"))
    annotation = _object(value, "annotation")
    _keys(
        annotation,
        {
            "codexModel",
            "codexEffort",
            "durabilityAlpha",
            "phenomenonAlpha",
            "targetRelationAlpha",
            "outcomeAlpha",
        },
        "annotation",
    )
    _expect(_string(annotation, "codexModel") == "gpt-5.6-sol", "Codex model mismatch")
    _expect(_string(annotation, "codexEffort") == "high", "Codex effort mismatch")
    minimums = _object(value, "minimumSliceSamples")
    _keys(minimums, {"kind", "meetingType"}, "minimumSliceSamples")
    return pins, annotation, minimums, _object(value, "rawLabels")


def _pins(value: dict[str, Any]) -> EvaluationPins:
    _keys(
        value,
        {"modelVersion", "promptVersion", "tokenizerVersion", "shortlistVersion"},
        "pins",
    )
    prompt = _string(value, "promptVersion")
    _expect(prompt.startswith("sha256:") and _is_sha(prompt[7:]), "promptVersion mismatch")
    return EvaluationPins(
        _string(value, "modelVersion"),
        prompt,
        _string(value, "tokenizerVersion"),
        _string(value, "shortlistVersion"),
    )


def _protocol(
    reported: dict[str, Any],
    minimums: dict[str, Any],
    agreement: Agreement,
    dataset: PrivateEvalDataset,
    cases: tuple[AnnotatedCase, ...],
) -> AnnotationProtocol:
    durability = _alpha(reported, "durabilityAlpha")
    phenomena = _float_map(_object(reported, "phenomenonAlpha"), PHENOMENA)
    target = _alpha(reported, "targetRelationAlpha")
    outcome = _alpha(reported, "outcomeAlpha")
    _same_alpha("durabilityAlpha", durability, agreement.durability)
    _same_alpha("targetRelationAlpha", target, agreement.target_relation)
    _same_alpha("outcomeAlpha", outcome, agreement.outcome)
    for phenomenon in PHENOMENA:
        _same_alpha(
            f"phenomenonAlpha.{phenomenon}",
            phenomena[phenomenon],
            agreement.phenomenon[phenomenon],
        )
    meeting_sessions, phenomenon_positives, phenomenon_types = _coverage(cases, dataset)
    return AnnotationProtocol(
        agreement.durability,
        agreement.phenomenon,
        agreement.target_relation,
        agreement.outcome,
        _positive_map(_object(minimums, "kind"), KINDS),
        _positive_map(_object(minimums, "meetingType"), dataset.manifest.meeting_types),
        meeting_sessions,
        phenomenon_positives,
        phenomenon_types,
    )


def _coverage(
    cases: tuple[AnnotatedCase, ...], dataset: PrivateEvalDataset
) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    meeting_keys: dict[str, set[str]] = {
        meeting_type: set() for meeting_type in dataset.manifest.meeting_types
    }
    positives = dict.fromkeys(PHENOMENA, 0)
    meeting_types: dict[str, set[str]] = {phenomenon: set() for phenomenon in PHENOMENA}
    for case in cases:
        meeting_keys[case.meeting_type].add(case.identity.corpus_meeting_key)
        for unit in case.expected_units:
            if unit.phenomenon is None:
                continue
            positives[unit.phenomenon] += 1
            meeting_types[unit.phenomenon].add(case.meeting_type)
    return (
        {key: len(value) for key, value in meeting_keys.items()},
        positives,
        {key: len(value) for key, value in meeting_types.items()},
    )


def _cases(
    raw: bytes,
    dataset: PrivateEvalDataset,
    pins: EvaluationPins,
    agreement: Agreement,
) -> tuple[AnnotatedCase, ...]:
    records = {record.segment_key: record for record in dataset.records}
    cases = tuple(
        parse_case(
            decode_json_object(line, f"annotation line {number}"),
            records,
            pins,
            agreement.human_case_hashes,
            agreement.codex_case_hashes,
            agreement.item_ids_by_case,
        )
        for number, line in enumerate(io.BytesIO(raw), start=1)
        if line.strip()
    )
    _expect(bool(cases), "annotated case artifact must not be empty")
    _expect(len({case.case_id for case in cases}) == len(cases), "duplicate caseId")
    _expect(
        set(agreement.human_case_hashes) == {case.case_id for case in cases},
        "raw label case coverage mismatch",
    )
    return cases


def _same_alpha(name: str, reported: float, computed: float) -> None:
    _expect(abs(reported - computed) <= 1e-12, f"{name} mismatch")


def _keys(value: dict[str, Any], expected: set[str], name: str) -> None:
    _expect(value.keys() == expected, f"{name} schema mismatch")


def _object(value: dict[str, Any], key: str) -> dict[str, Any]:
    item = value.get(key)
    if not isinstance(item, dict):
        raise PrivateEvalError(f"{key} must be an object")
    return item


def _string(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise PrivateEvalError(f"{key} must be a non-empty string")
    return item


def _sha(value: dict[str, Any], key: str) -> str:
    item = _string(value, key)
    _expect(_is_sha(item), f"{key} must be lowercase SHA-256")
    return item


def _is_sha(value: str) -> bool:
    return len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _alpha(value: dict[str, Any], key: str) -> float:
    item = value.get(key)
    _expect(isinstance(item, (int, float)) and not isinstance(item, bool), f"{key} mismatch")
    result = float(item)  # type: ignore[arg-type]
    _expect(0 <= result <= 1, f"{key} mismatch")
    return result


def _float_map(value: dict[str, Any], keys: tuple[str, ...]) -> dict[str, float]:
    _keys(value, set(keys), "phenomenonAlpha")
    return {key: _alpha(value, key) for key in keys}


def _positive_map(value: dict[str, Any], keys: tuple[str, ...]) -> dict[str, int]:
    _keys(value, set(keys), "minimum sample map")
    result: dict[str, int] = {}
    for key in keys:
        item = value.get(key)
        _expect(
            isinstance(item, int) and not isinstance(item, bool) and item > 0,
            "minimum sample must be positive",
        )
        result[key] = cast(int, item)
    return result


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateEvalError(message)
