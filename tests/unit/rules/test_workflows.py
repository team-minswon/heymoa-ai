"""워크플로가 없는 단계를 가리키지 않는지 봅니다.

`design` 을 다섯 단계에서 둘로 접으면서 게이트가 사라진 `30-design` 으로 분기하고
있었습니다. 그 답을 고르면 러너가 단계를 못 찾고 워크플로가 그냥 끝납니다.
codex 리뷰가 잡았고, 사람이 매번 보기에는 놓치기 쉬운 자리입니다.

`end` 는 예약어라 단계가 아닙니다.
"""

import re
from pathlib import Path

import pytest

from tests.paths import ROOT

WORKFLOWS = ROOT / "harness" / "current" / "workflows"

PROVIDED = {
    "WF_ISSUE",
    "WF_BASE",
    "WF_WORK",
    "WF_LIB",
    "WF_AGENTS",
    "WF_BIN",
    "WF_STAGE",
    "WF_RUN",
    "WF_DIR",
    "WF_MODE",
    "WF_ANSWER",
    "WF_STAGES",
    "WF_PARENT",
    "WF_LABEL",
    "WF_TYPE",
    "WF_SLUG",
    "WF_GATE_OPTIONS",
    "WF_GATE_QUESTION",
    "WF_SCREEN_OWNER",
}
"""러너나 사람이 줄 수 있는 것입니다.

새 `WF_*` 를 필수로 만들면 문서에 적힌 `wf work APP-N` 이 그냥 안 돕니다.
실제로 `WF_SLUG` 를 필수로 요구했다가 표준 진입점이 막혔습니다.
"""

RESERVED = {"end"}
"""파이프라인을 끝내는 예약어입니다. 단계 파일이 없어도 됩니다."""

TARGET = re.compile(r"(?:wf_goto|wf:on_ok|wf:on_fail)\s+([0-9A-Za-z][\w-]*)")
"""`wf_goto 30-design` 과 `# wf:on_ok end` 를 둘 다 잡습니다."""


def _pipelines() -> list[Path]:
    if not WORKFLOWS.exists():
        return []
    return sorted(p for p in WORKFLOWS.iterdir() if (p / "stages").is_dir())


def _stage_names(pipe: Path) -> set[str]:
    return {p.name.removesuffix(".sh") for p in (pipe / "stages").iterdir() if p.is_file()}


PIPES = _pipelines()
IDS = [p.name for p in PIPES]


@pytest.mark.unit
@pytest.mark.parametrize("pipe", PIPES, ids=IDS)
def test_분기가_있는_단계를_가리킨다(pipe: Path) -> None:
    stages = _stage_names(pipe)
    missing: list[str] = []
    for f in sorted(pipe.rglob("*")):
        if not f.is_file() or f.suffix not in {".sh", ""}:
            continue
        for target in TARGET.findall(f.read_text(encoding="utf-8")):
            if target not in stages and target not in RESERVED:
                missing.append(f"{f.relative_to(pipe)} → {target}")
    assert not missing, (
        f"{pipe.name}이 없는 단계로 분기합니다: {', '.join(missing)}. "
        f"있는 단계는 {', '.join(sorted(stages))}입니다."
    )


@pytest.mark.unit
@pytest.mark.parametrize("pipe", PIPES, ids=IDS)
def test_게이트가_실재한다(pipe: Path) -> None:
    """`# wf:gate gates/x.sh` 가 가리키는 판정자가 있고 실행 가능한가."""
    missing: list[str] = []
    for f in sorted((pipe / "stages").iterdir()):
        if not f.is_file():
            continue
        for gate in re.findall(r"#\s*wf:gate\s+(\S+)", f.read_text(encoding="utf-8")):
            if gate == "human":
                continue
            judge = pipe / gate
            if not judge.is_file() or not judge.stat().st_mode & 0o100:
                missing.append(f"{f.name} → {gate}")
    assert not missing, f"{pipe.name}의 판정자가 없거나 실행 불가입니다: {', '.join(missing)}"


@pytest.mark.unit
@pytest.mark.parametrize("pipe", PIPES, ids=IDS)
def test_모르는_환경변수를_요구하지_않는다(pipe: Path) -> None:
    """단계가 러너도 사람도 안 주는 값을 필수로 요구하면 표준 명령이 막힙니다."""
    unknown: set[str] = set()
    for f in sorted((pipe / "stages").iterdir()):
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8")
        for name in re.findall(r"\$\{?(WF_[A-Z_]+)", text):
            if name not in PROVIDED:
                unknown.add(f"{f.name}:{name}")
    assert not unknown, (
        f"{pipe.name}이 모르는 값을 씁니다: {', '.join(sorted(unknown))}. "
        "러너가 주거나 PROVIDED에 근거와 함께 더해 주세요."
    )
