"""실험이 남기는 자리입니다.

**실패한 케이스도 한 줄을 남깁니다.** 성공만 적으면 분모가 사라져서, 열 건 중 셋이 터진
실험과 세 건만 돌린 실험이 파일에서 똑같아 보입니다.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from benchmarks.experiment.definition import Experiment

__all__ = ["ExperimentFolder", "Row", "folder_name", "next_sequence"]

Row = dict[str, Any]
"""`records.jsonl` 의 한 줄, 케이스 하나의 산출입니다."""

_PREFIX = "e"
"""우리 실험의 접두사입니다. ontology 의 `v` 번호를 잇지 않습니다 — 그쪽은 다른 코드로
다른 것을 쟀고, 번호를 이어 붙이면 두 기록이 한 줄에 선 것처럼 보입니다."""

_NUMBERED = re.compile(rf"^{_PREFIX}(\d+)-")


def next_sequence(results: Path) -> int:
    """다음 실험 번호입니다. 1 부터 셉니다.

    **한 번에 하나씩 돈다고 봅니다.** 둘을 동시에 띄우면 같은 번호를 받을 수 있습니다.
    실험은 사람이 결과를 보며 하나씩 돌리는 일이라 잠금을 두지 않았습니다.
    """
    if not results.is_dir():
        return 1
    used = [int(found[1]) for path in results.iterdir() if (found := _NUMBERED.match(path.name))]
    return max(used, default=0) + 1


def folder_name(experiment: Experiment, sequence: int, on: date) -> str:
    """실험 디렉터리 이름입니다.

    번호가 순서를, 날짜가 언제 돌았는지를, 이름과 자리가 무엇을 쟀는지를 알려줍니다.
    """
    return f"{_PREFIX}{sequence:03d}-{experiment.name}-{on.isoformat()}-{experiment.workflow.value}"


@dataclass(frozen=True, slots=True)
class ExperimentFolder:
    """실험 하나의 산출이 쌓이는 자리입니다. 폴더 안 파일 이름은 여기서만 정합니다."""

    folder: Path

    @property
    def definition(self) -> Path:
        return self.folder / "definition.yaml"

    @property
    def records(self) -> Path:
        return self.folder / "records.jsonl"

    @property
    def manifest(self) -> Path:
        return self.folder / "manifest.json"

    @property
    def grades(self) -> Path:
        return self.folder / "grades.jsonl"

    @property
    def rule_checks(self) -> Path:
        """채점이 모델 없이 남기는 규칙 층 판정입니다. 재생 채점에서도 다시 씁니다."""
        return self.folder / "rule-checks.jsonl"

    @property
    def claims(self) -> Path:
        """채점이 남기는 주장 단위 판정입니다. 판정자를 못 부른 단위와 실패의 원문도 한 줄입니다."""
        return self.folder / "claims.jsonl"

    @property
    def units(self) -> Path:
        """정답 대조(내용 단위) 결과입니다. 회의 하나가 한 줄입니다."""
        return self.folder / "units.jsonl"

    @property
    def understanding(self) -> Path:
        """회의 요약의 핵심 이해 판정입니다. 회의 하나가 한 줄이고 두 계열의 답이 함께 있습니다."""
        return self.folder / "understanding.jsonl"

    @property
    def grading(self) -> Path:
        """채점의 판정자·사용량 요약입니다."""
        return self.folder / "grading.json"

    @property
    def candidate_grading(self) -> Path:
        """Candidate 채점이 소비한 승인값과 결과 bytes의 영수증입니다."""
        return self.folder / "candidate-grading.json"

    @property
    def verification(self) -> Path:
        return self.folder / "verification.json"

    @property
    def anchors(self) -> Path:
        """두 계열 주석이 확정한 앵커입니다. `verify-judge --anchors` 가 읽는 jsonl 모양입니다."""
        return self.folder / "anchors.jsonl"

    @property
    def review_queue(self) -> Path:
        """사람이 볼 앵커·주입 단위입니다."""
        return self.folder / "review-queue.jsonl"

    @property
    def judge_cassettes(self) -> Path:
        """채점의 판정자 응답 녹음입니다. 제품 카세트와 달리 이 폴더의 등급을 다시 내려고 폴더 안에 둡니다."""
        return self.folder / "judge-cassettes"

    @property
    def storage(self) -> Path:
        """결과 보관 영수증입니다. 올린 키와 객체 버전, 실패한 키, 원격 보관을 안 했으면 그 사실을 적습니다."""
        return self.folder / "storage.json"

    def report(self, baseline: str) -> Path:
        """기준선 폴더 이름마다 하나인 비교 보고서입니다."""
        return self.folder / f"report-{baseline}.md"

    def open(self, experiment: Experiment) -> None:
        """정의를 스냅숏으로 남기고 자리를 엽니다.

        정의 파일이 나중에 바뀌어도 이 실험이 무엇을 물었는지는 여기 남습니다.
        """
        self.folder.mkdir(parents=True, exist_ok=True)
        self.definition.write_text(
            yaml.safe_dump(experiment.model_dump(mode="json"), allow_unicode=True, sort_keys=True),
            encoding="utf-8",
        )
        self.records.write_text("", encoding="utf-8")

    def append(self, row: Row) -> None:
        """케이스 하나의 산출을 한 줄 더합니다. 실패도 여기 옵니다."""
        with self.records.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def rows(self) -> tuple[Row, ...]:
        text = self.records.read_text(encoding="utf-8")
        return tuple(json.loads(line) for line in text.splitlines() if line.strip())

    def read_grading(self) -> dict[str, Any] | None:
        """채점 요약입니다. 채점하지 않았으면 해당 없음입니다."""
        return _read_json(self.grading)

    def read_verification(self) -> dict[str, Any] | None:
        """판정자 검증 결과입니다. 검증하지 않았으면 해당 없음입니다."""
        return _read_json(self.verification)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    body: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return body
