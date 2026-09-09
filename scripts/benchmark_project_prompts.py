"""모델 호출 없이 고정 입력의 프롬프트 크기와 렌더링 시간을 비교합니다."""

import argparse
import hashlib
import json
import platform
import shutil
import statistics
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import tiktoken
import yaml

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingUtterance,
    SourceRead,
)
from heymoa.application.dto.meeting_analysis.review import ReviewSnapshot
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.meeting_output import EvaluationOutput, RelationOutput
from heymoa.infrastructure.agent.analysis.project_output import ComparisonOutput
from heymoa.infrastructure.agent.analysis.project_summary_output import SummaryOutput
from heymoa.infrastructure.rendering.project import render_project

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = "src/heymoa/infrastructure/policies/prompts.yml"
RENDERERS = "src/heymoa/infrastructure/rendering"


def _source(ref: str, path: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("비교할 저장소를 읽는 git이 없습니다")
    return subprocess.check_output([git, "show", f"{ref}:{path}"], cwd=ROOT, text=True)  # noqa: S603


def _baseline(ref: str) -> Callable[[ProjectInput], str]:
    # 같은 프로세스에서 로컬 기준 커밋의 렌더러를 실행해 기동 비용을 제외합니다.
    meeting: dict[str, Any] = {}
    exec(compile(_source(ref, f"{RENDERERS}/meeting.py"), "baseline-meeting", "exec"), meeting)  # noqa: S102
    project = _source(ref, f"{RENDERERS}/project.py").replace(
        "from heymoa.infrastructure.rendering.meeting import render_meeting", ""
    )
    namespace: dict[str, Any] = {"render_meeting": meeting["render_meeting"]}
    exec(compile(project, "baseline-project", "exec"), namespace)  # noqa: S102
    return cast(Callable[[ProjectInput], str], namespace["render_project"])


def _input(size: int) -> ProjectInput:
    utterances = tuple(
        MeetingUtterance(
            Tsid(100 + index),
            index + 1,
            '담당은 다음 주에 결과를 확인합니다. 적용 사실과 효과 확인은 별개입니다. {"자료":"원문"}',
            None,
        )
        for index in range(size)
    )
    meeting = MeetingInput(
        Tsid(1),
        Tsid(2),
        SourceRead(None, None, size, True, True, True, True, ()),
        (),
        utterances,
        (),
        ReviewSnapshot(Tsid(3), 1, ()),
    )
    return ProjectInput(
        ProjectSnapshot(Tsid(2), "회의 결과 추적", 1, 0, True, True, (), (), ()), meeting
    )


def _duration(render: Callable[[ProjectInput], str], inputs: ProjectInput, calls: int) -> float:
    started = time.perf_counter_ns()
    for _ in range(calls):
        render(inputs)
    return (time.perf_counter_ns() - started) / calls / 1_000_000


def _timings(
    before: Callable[[ProjectInput], str], inputs: ProjectInput, rounds: int, calls: int
) -> dict[str, Any]:
    expected = before(inputs)
    if render_project(inputs) != expected:
        raise ValueError("수정 전후 모델 입력의 바이트가 다릅니다")
    for _ in range(20):
        before(inputs)
        render_project(inputs)
    samples: dict[str, list[float]] = {"before": [], "after": []}
    variants = (("before", before), ("after", render_project))
    for index in range(rounds):
        for name, render in variants if index % 2 == 0 else variants[::-1]:
            samples[name].append(_duration(render, inputs, calls))
    return {
        "input_sha256": hashlib.sha256(expected.encode()).hexdigest(),
        "input_bytes": len(expected.encode()),
        "byte_identical": True,
        "milliseconds_per_render": {
            name: {"median": statistics.median(values), "samples": values}
            for name, values in samples.items()
        },
    }


def _prompt_sizes(ref: str) -> list[dict[str, Any]]:
    before = yaml.safe_load(_source(ref, PROMPTS))
    after = yaml.safe_load((ROOT / PROMPTS).read_text())
    encoding = tiktoken.get_encoding("o200k_base")
    rows = []
    for name, text in after.items():
        previous = before[name]
        rows.append(
            {
                "name": name,
                "changed": text != previous,
                "before_characters": len(previous),
                "after_characters": len(text),
                "before_estimated_tokens": len(encoding.encode(previous, disallowed_special=())),
                "after_estimated_tokens": len(encoding.encode(text, disallowed_special=())),
                "before_sha256": hashlib.sha256(previous.encode()).hexdigest(),
                "after_sha256": hashlib.sha256(text.encode()).hexdigest(),
            }
        )
    return rows


def _schema_sizes(ref: str) -> list[dict[str, Any]]:
    encoding = tiktoken.get_encoding("o200k_base")
    values = (
        ("meeting/relations", "meeting_output.py", RelationOutput),
        ("meeting/evaluation", "meeting_output.py", EvaluationOutput),
        ("project/comparison", "project_output.py", ComparisonOutput),
        ("project/concept-summary", "project_summary_output.py", SummaryOutput),
    )
    rows = []
    for name, filename, model in values:
        path = f"src/heymoa/infrastructure/agent/analysis/{filename}"
        namespace: dict[str, Any] = {"__name__": "baseline_schema"}
        exec(compile(_source(ref, path), path, "exec"), namespace)  # noqa: S102
        before = namespace[model.__name__].model_json_schema()
        after = model.model_json_schema()
        if _without_descriptions(before) != _without_descriptions(after):
            raise ValueError(f"설명 외 출력 계약이 달라졌습니다: {name}")
        texts = {
            key: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            for key, value in (("before", before), ("after", after))
        }
        rows.append(
            {
                "name": name,
                "contract_unchanged": True,
                **{
                    key: {
                        "estimated_tokens": len(encoding.encode(text, disallowed_special=())),
                        "sha256": hashlib.sha256(text.encode()).hexdigest(),
                    }
                    for key, text in texts.items()
                },
            }
        )
    return rows


def _without_descriptions(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_descriptions(item) for key, item in value.items() if key != "description"
        }
    if isinstance(value, list):
        return [_without_descriptions(item) for item in value]
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="5ef01fa14f7f43a7dfc5b5847ff4a62121bbc532")
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--calls", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds < 1 or args.calls < 1:
        parser.error("rounds와 calls는 양수여야 합니다")
    before = _baseline(args.baseline)
    report = {
        "baseline": args.baseline,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "timer": "perf_counter_ns",
        "rounds": args.rounds,
        "calls_per_round": args.calls,
        "token_estimator": f"tiktoken/{tiktoken.__version__}/o200k_base",
        "candidate_sources": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((ROOT / "src/heymoa").rglob("*.py"))
            if path.name
            in (
                "meeting.py",
                "project.py",
                "relations.py",
                "project_output.py",
                "meeting_output.py",
                "project_summary_output.py",
                "project_references.py",
            )
        },
        "model_calls": 0,
        "quality_measured": False,
        "prompts": _prompt_sizes(args.baseline),
        "schemas": _schema_sizes(args.baseline),
        "rendering": {
            str(size): _timings(before, _input(size), args.rounds, args.calls)
            for size in (0, 10, 100, 1000)
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(args.output)


if __name__ == "__main__":
    main()
