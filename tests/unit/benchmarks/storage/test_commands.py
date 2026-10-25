"""`storage` 명령과 실행·채점 앞뒤의 보관 연결을 봅니다. 모델도 실제 버킷도 부르지 않습니다."""

import json
import subprocess
from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
import yaml
from botocore.stub import Stubber

from benchmarks.cassette.store import FileCassette, Reply, key_of
from benchmarks.cli import main
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkEnv
from benchmarks.storage.archive import ClientFactory, Receipt
from benchmarks.storage.commands import exit_code_after
from benchmarks.storage.session import AwsClients
from tests.paths import DATASETS, ROOT
from tests.unit.benchmarks.storage.memory import (
    ACCOUNT,
    ARN,
    BUCKET,
    PROFILE,
    MemoryS3,
    MemorySts,
)

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"
RUN = "e001-probe-2026-09-14-live"
FAKE_KEY_ID = "AKIAFAKEDONOTLEAK000"
FAKE_SECRET = "fake-secret-do-not-leak"  # noqa: S105 — 출력에 나오면 안 되는 표식입니다
FAKE_TOKEN = "fake-session-token-do-not-leak"  # noqa: S105

ENV = BenchmarkEnv(_env_file=None, aws_profile=PROFILE, results_bucket=BUCKET)
NO_BUCKET = BenchmarkEnv(_env_file=None, aws_profile=PROFILE, results_bucket="")


def _connect(s3: MemoryS3, sts: MemorySts) -> ClientFactory:
    clients = AwsClients(profile=PROFILE, sts=sts, s3=s3)
    return lambda _: clients


def _settings(tmp_path: Path) -> Path:
    """결과·카세트·데이터셋 자리를 임시 폴더로 옮긴 설정입니다."""
    body = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    body["paths"] = {
        name: str(tmp_path / name) for name in ("results", "cassettes", "datasets", "reports")
    }
    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "settings.yml"
    target.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
    return target


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "results" / RUN
    ExperimentRecord(
        "probe", 1, "probe", "live", "prompt", "synthetic-meetings-2", "replay", 1,
        started_at="2026-09-14T01:02:03+00:00",
    ).write(folder)  # fmt: skip
    ExperimentFolder(folder).records.write_text("{}\n", encoding="utf-8")
    return folder


@pytest.fixture
def s3() -> MemoryS3:
    return MemoryS3()


@pytest.fixture
def sts() -> MemorySts:
    return MemorySts()


# storage check


def test_check_는_접근이_되면_성공한다(
    s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["storage", "check"], env=ENV, connect=_connect(s3, sts)) == 0


def test_check_는_호출자_역할을_출력한다(
    s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["storage", "check"], env=ENV, connect=_connect(s3, sts))

    assert "assumed-role/Benchmark" in capsys.readouterr().out


def test_check_는_SSO_세션_이름을_출력하지_않는다(
    s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["storage", "check"], env=ENV, connect=_connect(s3, sts))

    assert ARN.rsplit("/", 1)[1] not in capsys.readouterr().out.replace("assumed-role", "")


def test_check_는_계정을_가려_출력한다(
    s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["storage", "check"], env=ENV, connect=_connect(s3, sts))

    assert ACCOUNT not in capsys.readouterr().out


def test_check_는_세션이_만료되면_exit_2(s3: MemoryS3, sts: MemorySts) -> None:
    sts.expired = True

    assert main(["storage", "check"], env=ENV, connect=_connect(s3, sts)) == 2


def test_check_는_세션이_만료되면_로그인_명령을_안내한다(
    s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    sts.expired = True

    main(["storage", "check"], env=ENV, connect=_connect(s3, sts))

    assert f"aws sso login --profile {PROFILE}" in capsys.readouterr().out


def test_check_는_버킷_설정이_없으면_exit_2(s3: MemoryS3, sts: MemorySts) -> None:
    assert main(["storage", "check"], env=NO_BUCKET, connect=_connect(s3, sts)) == 2


@pytest.fixture
def stubbed_clients() -> Iterator[AwsClients]:
    session = boto3.Session(
        aws_access_key_id=FAKE_KEY_ID,
        aws_secret_access_key=FAKE_SECRET,
        aws_session_token=FAKE_TOKEN,
        region_name="ap-northeast-2",
    )
    clients = AwsClients(profile=PROFILE, sts=session.client("sts"), s3=session.client("s3"))
    with Stubber(clients.sts) as sts, Stubber(clients.s3) as s3:
        sts.add_response(
            "get_caller_identity", {"UserId": "AROAFAKE:min", "Account": ACCOUNT, "Arn": ARN}
        )
        s3.add_response("head_bucket", {}, {"Bucket": BUCKET})
        yield clients


def test_check_출력에_자격_증명이_없다(
    stubbed_clients: AwsClients, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["storage", "check"], env=ENV, connect=lambda _: stubbed_clients)

    out = capsys.readouterr().out
    assert not [w for w in (FAKE_KEY_ID, FAKE_SECRET, FAKE_TOKEN) if w in out]


# 띄우기 전 검사


def _paid_run(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> int:
    results = tmp_path / "results"
    argv = ["run", str(EXAMPLE), "--mode", "record", "--paid", "--results", str(results)]
    return main(argv, env=ENV, connect=_connect(s3, sts))


def test_세션이_만료되면_과금_실행은_exit_2(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> None:
    sts.expired = True

    assert _paid_run(tmp_path, s3, sts) == 2


def test_세션이_만료되면_과금_실행은_결과_폴더를_열기_전에_멈춘다(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts
) -> None:
    sts.expired = True

    _paid_run(tmp_path, s3, sts)

    assert not (tmp_path / "results").exists()


def test_세션이_만료되면_채점은_판정자를_부르기_전에_exit_2(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    sts.expired = True
    argv = ["grade", str(_folder(tmp_path)), "--paid", "--max-usd", "1"]
    argv += ["--ledger", str(tmp_path / "ledger.jsonl")]

    main(argv, env=ENV, connect=_connect(s3, sts))

    assert f"aws sso login --profile {PROFILE}" in capsys.readouterr().out


# 실행 끝 자동 업로드


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(  # noqa: S603, S607
        ["git", *args],
        check=True,
        cwd=cwd,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            "PATH": "/usr/bin:/bin",
        },
    )


def _replay_run(root: Path, env: BenchmarkEnv, connect: ClientFactory) -> Path:
    """재생 실행 하나를 끝까지 돌리고 결과 폴더를 돌려줍니다. 케이스는 녹음이 없어 실패로 끝납니다."""
    repo = root / "repo"
    _git("init", "-q", str(repo))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
    cassettes = root / "cassettes"
    FileCassette(cassettes).save(key_of("POST", "/v1/responses", b"x"), Reply(200, {}, b"{}"))
    results = root / "results"
    argv = ["run", str(EXAMPLE), "--repo", str(repo), "--datasets", str(DATASETS)]
    argv += ["--cassettes", str(cassettes), "--results", str(results)]
    main(argv, env=env, connect=connect)
    return next(results.iterdir())


@pytest.fixture(scope="module")
def uploaded(tmp_path_factory: pytest.TempPathFactory) -> MemoryS3:
    """재생 실행을 한 번 돌려 나눠 봅니다. 실행 하나에 그래프 조립이 붙어 느립니다."""
    s3 = MemoryS3()
    _replay_run(tmp_path_factory.mktemp("uploaded"), ENV, _connect(s3, MemorySts()))
    return s3


def test_실행이_끝나면_결과_폴더를_올린다(uploaded: MemoryS3) -> None:
    assert any(key.endswith("/manifest.json") for key in uploaded.objects)


def test_실행이_끝나면_lane_색인을_쓴다(uploaded: MemoryS3) -> None:
    assert any(key.startswith("lanes/live/index/") for key in uploaded.objects)


def test_버킷_설정이_없으면_실행_폴더에_원격_보관_안_함을_남긴다(tmp_path: Path) -> None:
    def refuse(_: BenchmarkEnv) -> AwsClients:
        raise AssertionError("버킷 설정이 없는데 AWS 에 붙었습니다")

    folder = _replay_run(tmp_path, NO_BUCKET, refuse)

    assert (
        json.loads(ExperimentFolder(folder).storage.read_text(encoding="utf-8"))["remote"] is False
    )


def test_실험이_성공했는데_보관이_실패하면_exit_3() -> None:
    assert exit_code_after(0, Receipt(remote=True, failed=("k",))) == 3


def test_로컬에_없는_카세트가_있으면_보관을_마친_것이_아니라_exit_3() -> None:
    """실행이 쓴 녹음이 버킷에 없으면 그 결과는 다른 기계에서 재생되지 않습니다."""
    assert exit_code_after(0, Receipt(remote=True, missing_cassettes=("k",))) == 3


def test_보관이_실패해도_실험의_실패_코드는_바꾸지_않는다() -> None:
    assert exit_code_after(1, Receipt(remote=True, failed=("k",))) == 1


def test_원격_보관을_안_하면_실험의_코드를_그대로_낸다() -> None:
    assert exit_code_after(0, Receipt(remote=False)) == 0


# storage upload


def _upload(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> int:
    argv = [
        "--settings",
        str(_settings(tmp_path)),
        "storage",
        "upload",
        str(tmp_path / "results" / RUN),
    ]
    return main(argv, env=ENV, connect=_connect(s3, sts))


def test_upload_가_일부_실패하면_exit_3(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> None:
    _folder(tmp_path)
    s3.failing.add(f"lanes/live/runs/{RUN}/records.jsonl")

    assert _upload(tmp_path, s3, sts) == 3


def test_upload_실패는_실패한_키를_출력한다(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts, capsys: pytest.CaptureFixture[str]
) -> None:
    _folder(tmp_path)
    s3.failing.add(f"lanes/live/runs/{RUN}/records.jsonl")

    _upload(tmp_path, s3, sts)

    assert f"lanes/live/runs/{RUN}/records.jsonl" in capsys.readouterr().out


def test_upload_를_다시_부르면_성공한다(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> None:
    _folder(tmp_path)
    s3.failing.add(f"lanes/live/runs/{RUN}/records.jsonl")
    _upload(tmp_path, s3, sts)
    s3.failing.clear()

    assert _upload(tmp_path, s3, sts) == 0


def test_upload_는_결과_폴더가_아니면_exit_2(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> None:
    assert _upload(tmp_path, s3, sts) == 2


# storage fetch


def test_fetch_는_설정의_결과_자리에_둔다(tmp_path: Path, s3: MemoryS3, sts: MemorySts) -> None:
    source = tmp_path / "source"
    _folder(source)
    main(
        ["--settings", str(_settings(source)), "storage", "upload", str(source / "results" / RUN)],
        env=ENV,
        connect=_connect(s3, sts),
    )
    target = tmp_path / "target"

    main(
        ["--settings", str(_settings(target)), "storage", "fetch", "live", RUN],
        env=ENV,
        connect=_connect(s3, sts),
    )

    assert (target / "results" / RUN / "manifest.json").is_file()


def test_fetch_는_경로를_벗어나는_이름을_exit_2(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts
) -> None:
    argv = ["--settings", str(_settings(tmp_path)), "storage", "fetch", "live", ".."]

    assert main(argv, env=ENV, connect=_connect(s3, sts)) == 2


def test_fetch_는_실행도_데이터셋도_안_주면_exit_2(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts
) -> None:
    argv = ["--settings", str(_settings(tmp_path)), "storage", "fetch"]

    assert main(argv, env=ENV, connect=_connect(s3, sts)) == 2


# storage upload-dataset


def test_upload_dataset_는_store_가_없으면_exit_2(
    tmp_path: Path, s3: MemoryS3, sts: MemorySts
) -> None:
    """카드·색인만 있고 store 가 없으면 사본만 올리고 성공으로 끝나면 안 됩니다."""
    settings = _settings(tmp_path)
    (tmp_path / "datasets" / "cards").mkdir(parents=True)
    card = DATASETS / "cards" / "ami-meetings-171.yaml"
    (tmp_path / "datasets" / "cards" / card.name).write_bytes(card.read_bytes())
    index = tmp_path / "datasets" / "index" / "ami-meetings-171"
    index.mkdir(parents=True)
    for path in (DATASETS / "index" / "ami-meetings-171").glob("*.jsonl"):
        (index / path.name).write_bytes(path.read_bytes())
    argv = ["--settings", str(settings), "storage", "upload-dataset", "ami-meetings-171"]

    assert main(argv, env=ENV, connect=_connect(s3, sts)) == 2
