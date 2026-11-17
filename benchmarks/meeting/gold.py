"""실시간 정답 카드 하나를 회의 뒤 요약의 정답 카드로 옮겨 씁니다. 회의 하나가 smoke 모양 샘플 하나입니다.

발화는 원천 store 의 AMI 발화이고, 명제는 sol 계열이 뽑아 Sonnet 이 담았다고 본 단위입니다. 한 계열만 써서
같은 내용이 두 번 들지 않습니다. 참조는 원천 색인에 붙은 AMI 사람 요약이라, 요약이 없는 회의가 섞이면
케이스와 참조의 id 가 갈라지므로 쓰지 않고 멈춥니다. 색인에 사람 요약 칸 자체가 없는 원천(운영 회의)은 참조
없이 쓰고, 정보 손실률은 재지 않습니다.
"""

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as parquet
import yaml

from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import content_sha_of, dataset_fingerprint, load_index_rows
from benchmarks.datasets.loading import TranscriptSession, load_sessions, sample_file_name
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.models.families import Family
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = ["write_meeting_gold"]

_PROPOSAL_SEQUENCE = 0
"""명제 id 를 단위 id 에서 결정적으로 뽑을 때 쓰는 자리입니다. 발화 번호는 1부터라 발화 id 와 겹치지 않습니다."""


def write_meeting_gold(root: Path, source: str, target: str, version: str) -> dict[str, int]:
    """원천 카드의 회의마다 샘플을 쓰고 색인·카드를 씁니다. 회의 id → 명제 수를 돌려줍니다.

    Raises:
        CardNotFoundError, FileNotFoundError: 원천 카드·store·정답 단위가 없습니다.
        ValueError: 사람 요약이 없는 회의가 있습니다.
        FileExistsError: 같은 이름의 카드나 샘플이 이미 있습니다. 올린 셋과 다른 본문이 같은 이름을 갖지 않게 합니다.
    """
    card = load_card(source, root=root)
    rows = load_index_rows(card, root=root)
    if unsummarized := sorted(sid for sid, row in rows.items() if row.get("has_summary") is False):
        raise ValueError(f"사람 요약이 없는 회의입니다: {', '.join(unsummarized)}")
    if (root / "samples" / target).exists() or (root / "cards" / f"{target}.yaml").exists():
        raise FileExistsError(f"요약 정답 카드가 이미 있습니다: {target}")
    units = _agreed_units(root / "store" / source / "gold" / version / "units.parquet")
    sessions = load_sessions(card, root=root).sessions
    folder = root / "samples" / target
    folder.mkdir(parents=True)
    counts = {}
    for session in sessions:
        proposals = [_proposal(row) for row in units.get(session.session_id, [])]
        (folder / sample_file_name(session.session_id)).write_text(
            _dump(_sample(session, source, proposals)), encoding="utf-8"
        )
        counts[session.session_id] = len(proposals)
    _write_index(root, source, target, rows, sorted(counts))
    _write_card(root, source, target, len(counts), version)
    return counts


def _agreed_units(path: Path) -> dict[str, list[dict[str, Any]]]:
    if not path.is_file():
        raise FileNotFoundError(f"정답 단위가 없습니다: {path}")
    found: dict[str, list[dict[str, Any]]] = {}
    for row in parquet.read_table(path).to_pylist():
        if row["source"] == Family.SOL.value and row["agreed"] is True:
            found.setdefault(row["session_id"], []).append(row)
    return found


def _sample(
    session: TranscriptSession, source: str, proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "name": session.session_id,
        "why": f"`{source}` 의 sol 일치 단위를 명제로 둔 AMI 회의입니다",
        "utterances": [
            {
                "id": str(segment_id_of(session.session_id, line.sequence)),
                "sequence": line.sequence,
                "speaker": line.speaker,
                "text": line.text,
            }
            for line in sorted(session.utterances, key=lambda line: line.sequence)
        ],
        "proposals": proposals,
    }


def _proposal(unit: Mapping[str, Any]) -> dict[str, Any]:
    withdrawn = unit["final_state"] == "withdrawn"
    return {
        "id": str(segment_id_of(unit["unit_id"], _PROPOSAL_SEQUENCE)),
        "revision": 1,
        "kind": ProposalKind(unit["kind"]).value,
        "content": unit["content"],
        "status": (ProposalStatus.CLOSED if withdrawn else ProposalStatus.OPEN).value,
        "closeReason": CloseReason.RETRACTED.value if withdrawn else None,
        "citations": [
            {
                "segmentId": str(segment_id_of(unit["session_id"], sequence)),
                "role": CitationRole.SUPPORTS.value,
            }
            for sequence in _cited(unit["sequences"])
        ],
        "resolves": None,
    }


def _cited(sequences: Sequence[int]) -> list[int]:
    """첫·가운데·마지막 발화입니다. 운영 명제의 인용이 셋까지(`MAX_CITATIONS`)라 그 모양에 맞춥니다."""
    ordered = sorted(set(sequences))
    return list(dict.fromkeys((ordered[0], ordered[len(ordered) // 2], ordered[-1])))


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _write_index(
    root: Path, source: str, target: str, rows: Mapping[str, Mapping[str, Any]], names: list[str]
) -> None:
    """원천 행에서 store 본문 지문을 떼고 샘플 지문을 붙입니다. 사람 요약 절은 그대로 둡니다."""
    samples = root / "samples" / target
    written = [
        {k: v for k, v in rows[name].items() if k != "body_sha"}
        | {"content_sha": content_sha_of(samples / sample_file_name(name))}
        for name in names
    ]
    unit = next((root / "index" / source).glob("*.jsonl")).name
    folder = root / "index" / target
    folder.mkdir(parents=True, exist_ok=True)
    (folder / unit).write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in written),
        encoding="utf-8",
    )


def _language(card: Mapping[str, Any]) -> str:
    """원천 카드 설명의 `- language:` 줄입니다. 없으면 이 셋을 처음 만든 AMI 의 영어입니다."""
    found = re.search(r"^- language: (\w+)$", str(card.get("description", "")), re.MULTILINE)
    return found.group(1) if found else "en"


def _write_card(root: Path, source: str, target: str, size: int, version: str) -> None:
    card = load_card(source, root=root)
    fingerprint = dataset_fingerprint(card, load_index_rows(card, root=root))
    raw = yaml.safe_load((root / "cards" / f"{source}.yaml").read_text(encoding="utf-8"))
    raw |= {
        "name": target,
        "size": size,
        "format": "json",
        "fetch": f"본문은 datasets/samples/{target} 에 커밋돼 있습니다. "
        f"`python -m benchmarks gold meeting {source} {target} --version {version}` 로 다시 만듭니다",
        "description": (
            f"`{source}` 의 회의 {size}개를 회의 뒤 요약의 입력으로 옮긴 정답 카드입니다(APP-1301).\n"
            "명제는 sol 계열의 일치 단위이고, 인용은 첫·가운데·마지막 발화(SUPPORTS), 철회 단위는 철회로 닫힌\n"
            "명제입니다. 참조는 색인의 사람 요약이 있으면 그것입니다.\n"
            f"- language: {_language(raw)}\n"
            f"- derived_from: {source} ({fingerprint[:12]})\n"
            f"- gold: {version}\n"
        ),
    }
    (root / "cards" / f"{target}.yaml").write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=True), encoding="utf-8"
    )
