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
    "FLOW_ISSUE",
    "FLOW_BASE",
    "FLOW_WORK",
    "FLOW_LIB",
    "FLOW_AGENTS",
    "FLOW_BIN",
    "FLOW_STAGE",
    "FLOW_RUN",
    "FLOW_DIR",
    "FLOW_MODE",
    "FLOW_ANSWER",
    "FLOW_STAGES",
    "FLOW_PARENT",
    "FLOW_LABEL",
    "FLOW_TYPE",
    "FLOW_SLUG",
    "FLOW_GATE_OPTIONS",
    "FLOW_GATE_QUESTION",
    "FLOW_SCREEN_OWNER",
    "FLOW_BASE_PIPE",
    "FLOW_REVIEW_TIMEOUT",
    "FLOW_REVIEW_ROUNDS",
    "FLOW_DESIGN_TIMEOUT",
    "FLOW_ASK_TIMEOUT",
}
"""러너나 사람이 줄 수 있는 것입니다.

새 `FLOW_*` 를 필수로 만들면 문서에 적힌 `flow work-an-issue APP-N` 이 그냥 안 돕니다.
실제로 `FLOW_SLUG` 를 필수로 요구했다가 표준 진입점이 막혔습니다.
"""

RESERVED = {"end"}
"""파이프라인을 끝내는 예약어입니다. 단계 파일이 없어도 됩니다."""

TARGET = re.compile(r"(?:flow_goto|flow:on_ok|flow:on_fail)\s+([0-9A-Za-z][\w-]*)")
"""`flow_goto 30-design` 과 `# flow:on_ok end` 를 둘 다 잡습니다."""


def _base_of(pipe: Path) -> Path:
    """단계와 게이트가 사는 곳입니다.

    `extends` 한 줄로 다른 워크플로 것을 빌려 쓰는 워크플로가 있습니다. 두 벌을
    두면 한쪽만 고쳐지고, 갈라진 것은 돌려봐야만 보입니다.
    """
    ext = pipe / "extends"
    if ext.is_file():
        return (pipe / ".." / ext.read_text(encoding="utf-8").strip()).resolve()
    return pipe


def _pipelines() -> list[Path]:
    if not WORKFLOWS.exists():
        return []
    return sorted(
        p for p in WORKFLOWS.iterdir() if p.is_dir() and (_base_of(p) / "stages").is_dir()
    )


def _stage_names(pipe: Path) -> set[str]:
    return {
        p.name.removesuffix(".sh") for p in (_base_of(pipe) / "stages").iterdir() if p.is_file()
    }


PIPES = _pipelines()


def _dangling_targets(pipes: list[Path]) -> list[str]:
    """없는 단계로 분기하는 자리를 모읍니다."""
    missing: list[str] = []
    for pipe in pipes:
        stages = _stage_names(pipe)
        for f in sorted(pipe.rglob("*")):
            if not f.is_file() or f.suffix not in {".sh", ""}:
                continue
            for target in TARGET.findall(f.read_text(encoding="utf-8")):
                if target not in stages and target not in RESERVED:
                    missing.append(f"{pipe.name}/{f.relative_to(pipe)} → {target}")
    return missing


def _missing_gates(pipes: list[Path]) -> list[str]:
    """`# flow:gate` 가 가리키는데 없거나 실행 불가인 판정자를 모읍니다."""
    missing: list[str] = []
    for pipe in pipes:
        base = _base_of(pipe)
        for f in sorted((base / "stages").iterdir()):
            if not f.is_file():
                continue
            for gate in re.findall(r"#\s*flow:gate\s+(\S+)", f.read_text(encoding="utf-8")):
                if gate == "human":
                    continue
                judge = base / gate
                if not judge.is_file() or not judge.stat().st_mode & 0o100:
                    missing.append(f"{pipe.name}/{f.name} → {gate}")
    return missing


def _unknown_vars(pipes: list[Path]) -> list[str]:
    """러너도 사람도 안 주는 `FLOW_*` 를 모읍니다."""
    unknown: set[str] = set()
    for pipe in pipes:
        for f in sorted((_base_of(pipe) / "stages").iterdir()):
            if not f.is_file():
                continue
            for name in re.findall(r"\$\{?(FLOW_[A-Z_]+)", f.read_text(encoding="utf-8")):
                if name not in PROVIDED:
                    unknown.add(f"{pipe.name}/{f.name}:{name}")
    return sorted(unknown)


@pytest.mark.unit
def test_분기가_있는_단계를_가리킨다() -> None:
    missing = _dangling_targets(PIPES)

    assert not missing, f"{len(missing)}개 분기가 없는 단계를 가리킵니다: {', '.join(missing)}"


@pytest.mark.unit
def test_extends_가_실재하는_워크플로를_가리킨다() -> None:
    """빈 곳을 가리키면 그 워크플로는 돌자마자 죽고, 목록에서도 조용히 사라집니다."""
    dangling = [
        f"{p.name} → {(p / 'extends').read_text(encoding='utf-8').strip()}"
        for p in sorted(WORKFLOWS.iterdir())
        if p.is_dir() and (p / "extends").is_file() and not (_base_of(p) / "stages").is_dir()
    ]

    assert not dangling, f"extends 가 없는 워크플로를 가리킵니다: {', '.join(dangling)}"


@pytest.mark.unit
def test_게이트가_실재한다() -> None:
    """`# flow:gate gates/x.sh` 가 가리키는 판정자가 있고 실행 가능한가."""
    missing = _missing_gates(PIPES)

    assert not missing, f"{len(missing)}개 판정자가 없거나 실행 불가입니다: {', '.join(missing)}"


@pytest.mark.unit
def test_모르는_환경변수를_요구하지_않는다() -> None:
    """단계가 러너도 사람도 안 주는 값을 필수로 요구하면 표준 명령이 막힙니다."""
    unknown = _unknown_vars(PIPES)

    assert not unknown, (
        f"{len(unknown)}개 자리가 모르는 값을 씁니다: {', '.join(unknown)}. "
        "러너가 주거나 PROVIDED에 근거와 함께 더해 주세요."
    )


def _pipe(root: Path, name: str, stage: str) -> Path:
    """단계 하나짜리 가짜 파이프라인을 만듭니다."""
    pipe = root / name
    (pipe / "stages").mkdir(parents=True)
    (pipe / "stages" / "10-first.sh").write_text(stage, encoding="utf-8")
    return pipe


@pytest.mark.unit
def test_파이프라인_하나에서_안_멈춘다(tmp_path: Path) -> None:
    """앞 파이프라인의 위반에서 끝나면 뒤쪽 파이프라인이 한 번도 안 보입니다."""
    pipes = [_pipe(tmp_path, name, "flow_goto 99-없음\n") for name in ("가", "나")]

    assert len(_dangling_targets(pipes)) == 2


@pytest.mark.unit
def test_없는_판정자를_찾아낸다(tmp_path: Path) -> None:
    """앞 파이프라인에서 끝나면 뒤쪽 판정자가 한 번도 안 보입니다."""
    pipes = [_pipe(tmp_path, n, "# flow:gate gates/없음.sh\nflow_goto end\n") for n in ("가", "나")]

    assert _missing_gates(pipes) == [
        "가/10-first.sh → gates/없음.sh",
        "나/10-first.sh → gates/없음.sh",
    ]


@pytest.mark.unit
def test_모르는_환경변수를_찾아낸다(tmp_path: Path) -> None:
    """여기도 앞 파이프라인에서 끝나면 뒤쪽 자리가 안 보입니다."""
    pipes = [
        _pipe(tmp_path, n, 'echo "${FLOW_NOBODY_GIVES}"\nflow_goto end\n') for n in ("가", "나")
    ]

    assert _unknown_vars(pipes) == [
        "가/10-first.sh:FLOW_NOBODY_GIVES",
        "나/10-first.sh:FLOW_NOBODY_GIVES",
    ]
