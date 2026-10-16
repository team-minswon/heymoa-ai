"""배포 스크립트가 원본 태스크 정의 하나에서 두 서비스의 정의를 만드는지 봅니다(APP-855).

실제 `deploy/ecs/task-definition.json` 으로 돌립니다. 운영 인프라는 건드리지 않습니다.
"""

import json
import os
import shlex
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
    assert live["ANALYSIS_CONSUMER_ENABLED"] == "false"


def test_나누면_분석_서비스는_분석_큐만_켭니다(tmp_path: Path) -> None:
    analysis = _derive("split", tmp_path)["heymoa-ai-analysis"]
    switches = {
        name: analysis[name]
        for name in (
            "ANALYSIS_CONSUMER_ENABLED",
            "LIVE_CONTEXT_ENABLED",
            "SQS_CONSUMER_ENABLED",
        )
    }
    assert switches == {
        "ANALYSIS_CONSUMER_ENABLED": "true",
        "LIVE_CONTEXT_ENABLED": "false",
        "SQS_CONSUMER_ENABLED": "false",
    }


def test_나누면_분석_서비스의_family_가_따로입니다(tmp_path: Path) -> None:
    assert _derive("split", tmp_path)["heymoa-ai-analysis"]["family"] == "heymoa-ai-analysis"


def _environment(path: Path) -> list[dict[str, str]]:
    environment: list[dict[str, str]] = json.loads(path.read_text())["containerDefinitions"][0][
        "environment"
    ]
    return environment


OVERRIDDEN = {
    "ANALYSIS_CONSUMER_ENABLED",
    "LIVE_CONTEXT_ENABLED",
    "SQS_CONSUMER_ENABLED",
    "OTEL_RESOURCE_ATTRIBUTES",
}
"""두 서비스 중 하나라도 일부러 바꾸는 이름입니다. 나머지는 원본과 같아야 합니다."""


@pytest.mark.parametrize("service", ["heymoa-ai", "heymoa-ai-analysis"])
def test_나누어도_스위치_말고는_원본_환경_변수가_그대로입니다(tmp_path: Path, service: str) -> None:
    _derive("split", tmp_path)
    kept = [
        env for env in _environment(tmp_path / f"{service}.json") if env["name"] not in OVERRIDDEN
    ]
    original = [env for env in _environment(SOURCE) if env["name"] not in OVERRIDDEN]
    assert sorted(kept, key=lambda env: env["name"]) == sorted(
        original, key=lambda env: env["name"]
    )


@pytest.mark.parametrize("service", ["heymoa-ai", "heymoa-ai-analysis"])
def test_나누어도_환경_변수_이름이_겹치지_않습니다(tmp_path: Path, service: str) -> None:
    _derive("split", tmp_path)
    names = [env["name"] for env in _environment(tmp_path / f"{service}.json")]
    assert len(names) == len(set(names))


def test_나누면_분석_서비스에만_역할_자원_속성이_붙습니다(tmp_path: Path) -> None:
    derived = _derive("split", tmp_path)
    original = next(
        env["value"] for env in _environment(SOURCE) if env["name"] == "OTEL_RESOURCE_ATTRIBUTES"
    )
    attributes = (
        derived["heymoa-ai"]["OTEL_RESOURCE_ATTRIBUTES"],
        derived["heymoa-ai-analysis"]["OTEL_RESOURCE_ATTRIBUTES"],
    )
    analysis = original.replace(
        "service.instance.id=heymoa-ai", "service.instance.id=heymoa-ai-analysis"
    )
    assert attributes == (original, f"{analysis},heymoa.role=analysis")


@pytest.mark.parametrize("mode", ["single", "split"])
def test_인스턴스_id_는_역할마다_하나로_고정됩니다(tmp_path: Path, mode: str) -> None:
    derived = _derive(mode, tmp_path)
    instances = {
        service: dict(pair.split("=", 1) for pair in env["OTEL_RESOURCE_ATTRIBUTES"].split(","))[
            "service.instance.id"
        ]
        for service, env in derived.items()
    }
    assert (
        instances
        == {
            "single": {"heymoa-ai": "heymoa-ai"},
            "split": {"heymoa-ai": "heymoa-ai", "heymoa-ai-analysis": "heymoa-ai-analysis"},
        }[mode]
    )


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


def test_인프라_출력의_분석_태스크는_요청_SHA_이미지를_가집니다(fake_aws: Path) -> None:
    register = next(
        line for line in _infra(fake_aws).stdout.splitlines() if "register-task-definition" in line
    )
    args = shlex.split(register)
    source = Path(args[args.index("--cli-input-json") + 1].removeprefix("file://"))
    task = json.loads(source.read_text())
    assert task["containerDefinitions"][0]["image"] == (
        f"110080810555.dkr.ecr.ap-northeast-2.amazonaws.com/heymoa-ai:{SHA}"
    )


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


def test_인프라_스크립트는_분석_태스크가_뜰_때까지_기다립니다(fake_aws: Path) -> None:
    lines = _infra(fake_aws).stdout.splitlines()
    created = next(i for i, line in enumerate(lines) if "create-service" in line)
    assert "services-stable" in lines[created + 1]


def test_인프라_스크립트는_분석_서비스에_배포_서킷_브레이커를_켭니다(fake_aws: Path) -> None:
    create = next(line for line in _infra(fake_aws).stdout.splitlines() if "create-service" in line)
    # 출력은 그대로 붙여 넣을 수 있게 셸 인용(`\{`·`\,`)이 붙어 있습니다.
    assert "deploymentCircuitBreaker={enable=true,rollback=true}" in create.replace("\\", "")
