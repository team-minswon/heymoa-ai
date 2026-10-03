"""배포 스크립트가 원본 태스크 정의 하나에서 두 서비스의 정의를 만드는지 봅니다(APP-855).

실제 `deploy/ecs/task-definition.json` 으로 돌립니다. 운영 인프라는 건드리지 않습니다.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
ECS = ROOT / "deploy" / "ecs"
SOURCE = ECS / "task-definition.json"
SHA = "a" * 40


def _derive(mode: str, out: Path) -> dict[str, dict[str, str]]:
    subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        [str(ECS / "derive-task-definitions.sh"), str(SOURCE), mode, str(out)], check=True
    )
    return {
        path.stem: {
            "family": json.loads(path.read_text())["family"],
            **{
                env["name"]: env["value"]
                for env in json.loads(path.read_text())["containerDefinitions"][0]["environment"]
            },
        }
        for path in out.glob("*.json")
    }


def test_분석_서비스가_없으면_원본_정의_하나만_그대로_씁니다(tmp_path: Path) -> None:
    _derive("single", tmp_path / "x")
    assert (tmp_path / "x" / "heymoa-ai.json").read_text() == SOURCE.read_text()


def test_나누면_기존_서비스는_분석_큐를_끕니다(tmp_path: Path) -> None:
    live = _derive("split", tmp_path)["heymoa-ai"]
    assert (live["ANALYSIS_CONSUMER_ENABLED"], live["PROJECT_CONSUMER_ENABLED"]) == (
        "false",
        "false",
    )


def test_나누면_분석_서비스는_분석_큐_둘만_켭니다(tmp_path: Path) -> None:
    analysis = _derive("split", tmp_path)["heymoa-ai-analysis"]
    switches = {
        name: analysis[name]
        for name in (
            "ANALYSIS_CONSUMER_ENABLED",
            "PROJECT_CONSUMER_ENABLED",
            "LIVE_CONTEXT_ENABLED",
            "SQS_CONSUMER_ENABLED",
        )
    }
    assert switches == {
        "ANALYSIS_CONSUMER_ENABLED": "true",
        "PROJECT_CONSUMER_ENABLED": "true",
        "LIVE_CONTEXT_ENABLED": "false",
        "SQS_CONSUMER_ENABLED": "false",
    }


def test_나누면_분석_서비스의_family_가_따로입니다(tmp_path: Path) -> None:
    assert _derive("split", tmp_path)["heymoa-ai-analysis"]["family"] == "heymoa-ai-analysis"


def test_나누면_채팅_서비스만_Langfuse_를_일부만_보냅니다(tmp_path: Path) -> None:
    derived = _derive("split", tmp_path)
    rates = (
        derived["heymoa-ai"]["LANGFUSE_SAMPLE_RATE"],
        derived["heymoa-ai-analysis"]["LANGFUSE_SAMPLE_RATE"],
    )
    assert rates == ("0.25", "1.0")


def test_모르는_모드는_실패합니다(tmp_path: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        _derive("both", tmp_path)


@pytest.fixture
def fake_aws(tmp_path: Path) -> Path:
    """불리면 흔적을 남기는 가짜 `aws` 입니다. 기본 실행이 AWS 를 바꾸지 않는지 봅니다."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "called"
    script = bin_dir / "aws"
    script.write_text(f'#!/usr/bin/env bash\necho "$@" >> {marker}\n')
    script.chmod(0o755)
    return tmp_path


def _infra(fake: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{fake / 'bin'}:{os.environ['PATH']}"}
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        [str(ECS / "analysis-service.sh"), SHA, *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def test_인프라_스크립트는_기본으로_AWS_를_부르지_않습니다(fake_aws: Path) -> None:
    _infra(fake_aws)
    assert not (fake_aws / "called").exists()


def test_인프라_스크립트는_분석_서비스에_채팅_이름을_게시하지_않습니다(fake_aws: Path) -> None:
    create = next(line for line in _infra(fake_aws).stdout.splitlines() if "create-service" in line)
    assert "services=" not in create


def test_인프라_스크립트는_두_서비스에_오토스케일링을_겁니다(fake_aws: Path) -> None:
    targets = [
        line.split("--resource-id ")[1].split()[0]
        for line in _infra(fake_aws).stdout.splitlines()
        if "register-scalable-target" in line
    ]
    assert targets == ["service/heymoa/heymoa-ai", "service/heymoa/heymoa-ai-analysis"]


def test_인프라_스크립트는_SHA_가_아니면_실패합니다(fake_aws: Path) -> None:
    env = {**os.environ, "PATH": f"{fake_aws / 'bin'}:{os.environ['PATH']}"}
    result = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        [str(ECS / "analysis-service.sh"), "main"], capture_output=True, text=True, env=env
    )
    assert result.returncode == 2
