"""결과 보관 명령(`storage check|upload|fetch`)과, 과금 명령 앞뒤에 붙는 보관 점검·자동 업로드입니다.

종료 코드는 `benchmarks.cli` 의 관례를 잇습니다. 2 는 안 떴음(설정·세션·인자)이고, 3 은 결과는 로컬에
났는데 원격 보관이 실패했음입니다. 3 은 실험이 0 으로 끝났을 때만 냅니다 — 실패한 실험의 1 을 3 으로
덮으면 실험 판정이 바뀝니다.
"""

import argparse
from pathlib import Path

from benchmarks.datasets.card import CardNotFoundError
from benchmarks.settings import BenchmarkSettings
from benchmarks.storage.archive import NO_BUCKET, Receipt, ResultArchive
from benchmarks.storage.errors import InvalidKeyError, NothingStoredError, StorageError

__all__ = ["add_storage", "confirm_remote_access", "exit_code_after", "upload_results"]

_NOT_STARTED = 2
_STORAGE_FAILED = 3
_VISIBLE_ACCOUNT_DIGITS = 4


def add_storage(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="storage_command", required=True)
    check = commands.add_parser(
        "check", help="SSO 세션과 버킷 접근을 확인합니다. 버킷에 쓰지 않습니다"
    )
    check.set_defaults(handler=_check)
    upload = commands.add_parser(
        "upload",
        help="결과 폴더와 그 실행이 쓴 카세트·데이터셋 스냅숏을 올립니다. 실패한 올리기를 다시 합니다",
    )
    upload.add_argument("folder", type=Path)
    upload.set_defaults(handler=_upload)
    dataset = commands.add_parser(
        "upload-dataset",
        help="실행 없이 데이터셋 하나(store·정답 버전·카드·색인 사본)를 지문 자리에 올립니다",
    )
    dataset.add_argument("name")
    dataset.set_defaults(handler=_upload_dataset)
    fetch = commands.add_parser(
        "fetch", help="보관한 실행·카세트·데이터셋 스냅숏을 설정의 로컬 자리로 받습니다"
    )
    fetch.add_argument("lane", nargs="?")
    fetch.add_argument("run", nargs="?", help="결과 폴더 이름입니다")
    fetch.add_argument(
        "--cassettes", action="store_true", help="그 실행이 쓴 카세트 중 로컬에 없는 것도 받습니다"
    )
    fetch.add_argument("--dataset", nargs=2, metavar=("NAME", "FINGERPRINT"), default=None)
    fetch.set_defaults(handler=_fetch)


def confirm_remote_access(archive: ResultArchive) -> bool:
    """과금 전에 결과를 보관할 수 있는지 봅니다. 버킷 설정이 없으면 막지 않습니다.

    돈을 쓴 뒤에 결과를 못 올리는 일을 막으려는 것입니다. 못 보관하면 안내를 찍고 거짓입니다.
    """
    if not archive.is_remote_enabled:
        return True
    try:
        archive.check_access()
    except StorageError as error:
        print(f"결과 버킷에 보관할 수 없어 띄우지 않습니다.\n{error}")
        return False
    return True


def upload_results(
    archive: ResultArchive, folder: Path, code: int, *, cassettes: Path, datasets: Path
) -> int:
    """끝난 실행·채점·검증의 결과 폴더를 보관하고, 실험의 종료 코드에 보관 결과를 얹어 돌려줍니다."""
    receipt = archive.upload(folder, cassettes=cassettes, datasets=datasets)
    _print_receipt(receipt, folder)
    return exit_code_after(code, receipt)


def exit_code_after(code: int, receipt: Receipt) -> int:
    """보관이 실패하면 3 입니다. 실험이 이미 0 이 아니거나 원격 보관을 안 했으면 실험의 코드 그대로입니다."""
    if code != 0 or not receipt.remote or receipt.is_stored:
        return code
    return _STORAGE_FAILED


def _print_receipt(receipt: Receipt, folder: Path) -> None:
    if not receipt.remote:
        print(f"원격 보관 안 함: {receipt.reason}")
        return
    if receipt.missing_cassettes:
        print(f"로컬에 없어 못 올린 카세트 {len(receipt.missing_cassettes)}개")
    if receipt.is_stored:
        print(f"보관함: s3://{receipt.bucket} lane {receipt.lane} · 객체 {len(receipt.objects)}개")
        return
    print("원격 보관이 실패했습니다. 결과는 로컬에 그대로 있습니다")
    if receipt.error:
        print(receipt.error)
    if receipt.failed:
        print(f"올리지 못한 키 {len(receipt.failed)}개:")
        for key in receipt.failed:
            print(f"  {key}")
    print(f"다시 올리기: uv run python -m benchmarks storage upload {folder}")


def _check(_args: argparse.Namespace, _settings: BenchmarkSettings, archive: ResultArchive) -> int:
    if not archive.is_remote_enabled:
        print(NO_BUCKET)
        return _NOT_STARTED
    try:
        access = archive.check_access()
    except StorageError as error:
        print(error)
        return _NOT_STARTED
    print(f"호출자 {_mask_account(_to_role_arn(access.caller_arn), access.account)}")
    print(f"계정 {_mask_account(access.account, access.account)}")
    print(f"버킷 {access.bucket} 접근 가능")
    return 0


def _to_role_arn(arn: str) -> str:
    """역할을 맡은 호출자 ARN 에서 세션 이름을 뗍니다.

    SSO 세션 이름은 사람의 이메일이라 터미널·로그에 남기지 않습니다. 역할이 아닌 ARN 은 그대로 둡니다.
    """
    if ":assumed-role/" not in arn:
        return arn
    return arn.rsplit("/", 1)[0]


def _mask_account(text: str, account: str) -> str:
    """계정 번호를 끝 네 자리만 남기고 가립니다."""
    if not account:
        return text
    hidden = "*" * max(len(account) - _VISIBLE_ACCOUNT_DIGITS, 0)
    return text.replace(account, hidden + account[-_VISIBLE_ACCOUNT_DIGITS:])


def _upload(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    if not archive.is_remote_enabled:
        print(NO_BUCKET)
        return _NOT_STARTED
    paths = settings.paths
    try:
        return upload_results(
            archive, args.folder, 0, cassettes=paths.cassettes, datasets=paths.datasets
        )
    except (OSError, ValueError, TypeError) as error:
        print(f"결과 폴더의 manifest 를 읽지 못했습니다: {args.folder}\n{error}")
        return _NOT_STARTED


def _upload_dataset(
    args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive
) -> int:
    if not archive.is_remote_enabled:
        print(NO_BUCKET)
        return _NOT_STARTED
    try:
        fingerprint, stored = archive.upload_dataset(args.name, settings.paths.datasets)
    except (CardNotFoundError, FileNotFoundError, InvalidKeyError) as error:
        print(error)
        return _NOT_STARTED
    except StorageError as error:
        print(error)
        return _STORAGE_FAILED
    print(f"보관함: {args.name} 지문 {fingerprint} · 객체 {len(stored)}개")
    print(f"받기: uv run python -m benchmarks storage fetch --dataset {args.name} {fingerprint}")
    return 0


def _fetch(args: argparse.Namespace, settings: BenchmarkSettings, archive: ResultArchive) -> int:
    if not archive.is_remote_enabled:
        print(NO_BUCKET)
        return _NOT_STARTED
    paths = settings.paths
    try:
        if args.dataset is not None and args.lane is None and not args.cassettes:
            name, fingerprint = args.dataset
            print(archive.fetch_dataset(name, fingerprint, paths.datasets))
        elif args.lane and args.run and args.dataset is None:
            folder = archive.fetch_run(args.lane, args.run, paths.results)
            print(folder)
            if args.cassettes:
                print(f"카세트 {len(archive.fetch_cassettes(folder, paths.cassettes))}개")
        else:
            print(
                "받을 것을 하나 고릅니다: `fetch <lane> <실행> [--cassettes]` 또는 `fetch --dataset <이름> <지문>`"
            )
            return _NOT_STARTED
    except (InvalidKeyError, NothingStoredError, OSError) as error:
        print(error)
        return _NOT_STARTED
    except StorageError as error:
        print(error)
        return _STORAGE_FAILED
    return 0
