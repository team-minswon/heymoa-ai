"""배포 워크플로의 분석 서비스 판정과 갱신 셸을 가짜 `aws` 로 돌려 봅니다(APP-855).

GitHub Actions 의 기본 셸(`bash -e`)과 같게 돌립니다. 운영 AWS 는 부르지 않습니다.
"""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"


def _step(name: str) -> str:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["deploy"]["steps"]
    return str(next(step["run"] for step in steps if step.get("name") == name))


def _fake_aws(tmp_path: Path, body: str) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "aws"
    script.write_text(f"#!/usr/bin/env bash\n{body}\n")
    script.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "CLUSTER": "heymoa",
        "SERVICE": "heymoa-ai",
        "ANALYSIS_SERVICE": "heymoa-ai-analysis",
        "TASK_FAMILY": "heymoa-ai",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }


def _run(script: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["bash", "-e", "-c", script], env=env, cwd=cwd, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    ("answer", "mode"),
    [
        ('printf "ACTIVE\\t1\\n"', "split"),
        ('printf "ACTIVE\\t0\\n"', "single"),
        ('printf "None\\tNone\\n"', "single"),
    ],
)
def test_분석_태스크가_하나라도_돌_때만_나눕니다(tmp_path: Path, answer: str, mode: str) -> None:
    env = _fake_aws(tmp_path, answer)
    _run(_step("Detect the analysis service"), env, tmp_path)
    assert (tmp_path / "output").read_text().strip() == f"mode={mode}"


def test_권한_거부면_한_서비스로_배포합니다(tmp_path: Path) -> None:
    env = _fake_aws(tmp_path, 'echo "An error occurred (AccessDeniedException)" >&2; exit 254')
    _run(_step("Detect the analysis service"), env, tmp_path)
    assert (tmp_path / "output").read_text().strip() == "mode=single"


def test_권한_거부가_아닌_조회_실패는_배포를_멈춥니다(tmp_path: Path) -> None:
    env = _fake_aws(tmp_path, 'echo "An error occurred (ThrottlingException)" >&2; exit 254')
    assert _run(_step("Detect the analysis service"), env, tmp_path).returncode != 0


def _update_step(analysis_revision: str) -> str:
    return (
        _step("Update the services")
        .replace("${{ steps.register.outputs.analysis_revision }}", analysis_revision)
        .replace("${{ steps.register.outputs.revision }}", "7")
    )


def test_기존_서비스_갱신이_실패하면_이전_배포가_완료여도_실패합니다(tmp_path: Path) -> None:
    env = _fake_aws(
        tmp_path,
        'case "$2" in update-service) exit 254 ;; *) printf "COMPLETED\\tok\\n" ;; esac',
    )
    assert _run(_update_step(""), env, tmp_path).returncode != 0


def test_분석_서비스_갱신이_실패하면_기존_서비스를_건드리지_않습니다(tmp_path: Path) -> None:
    calls = tmp_path / "calls"
    env = _fake_aws(
        tmp_path,
        f'echo "$@" >> {calls}\n'
        'case "$*" in *update-service*heymoa-ai-analysis*) exit 254 ;; esac\n'
        'printf "COMPLETED\\tok\\n"',
    )
    _run(_update_step("3"), env, tmp_path)
    updated = [line for line in calls.read_text().splitlines() if "update-service" in line]
    assert updated == [line for line in updated if "heymoa-ai-analysis" in line]


def test_프롬프트_활성화는_마이그레이션_뒤_서비스_갱신_앞입니다() -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["deploy"]["steps"]
    names = [step.get("name") for step in steps]
    order = [names.index(n) for n in ("Run migrations", "Activate prompts", "Update the services")]
    assert order == sorted(order)
