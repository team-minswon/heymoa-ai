"""회의 간 연결 실험의 데이터셋·입력·결과를 비공개 결과 버킷에 올리고 받습니다(내부 실험용).

    uv run python -m benchmarks.meeting_links.archive push-datasets   # store 전부 + 실험 입력 + README
    uv run python -m benchmarks.meeting_links.archive push-run <결과 폴더>
    uv run python -m benchmarks.meeting_links.archive pull            # 버킷만으로 실험을 재현할 자리로 받기

버킷 자리:
    datasets/<데이터셋>/<지문>/{meta.json, card.yaml, index/…, store 파일}
    experiments/cross-meeting-links/{README.md, datasets.json, inputs/<종류>/…, runs/<회차>/…, summary-runs/<회차>/…}

버킷은 지울 수 없으니(영구 보존) 같은 키가 있으면 다시 올리지 않습니다. 운영 DB 덤프 원본은 올리지 않습니다.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from benchmarks.meeting_links.data import EXPERIMENT_HOME, load_all
from benchmarks.settings import BenchmarkEnv
from benchmarks.storage.session import open_clients

__all__ = ["push_run_quietly"]

_REPO = Path("/home/min/Projects/HeyMoa/heymoa-ai")
_STORE = _REPO / "datasets" / "store"
_DATASETS = Path(__file__).resolve().parents[2] / "datasets"
_EXPERIMENT = "cross-meeting-links"
_PREFIX = f"experiments/{_EXPERIMENT}"
_INPUTS = {
    "translated": "영어 원문 연속 회의를 Codex gpt-6-luna(low)로 한국어 번역한 캐시. 세션마다 발화 sequence·화자 보존",
    "translated-ko": "ParlaMint-ES 스페인어 본회의를 Codex gpt-6-luna(low)로 한국어 직역한 캐시",
    "classified": "번역 회의를 제품 실시간 분류기(Codex 대역, 배치 24줄, effort low)로 돌린 명제와 제품 요약 섹션",
    "series": "실험이 바로 읽는 연속 회의 묶음 JSON(번역 표본). 회의마다 발화·명제·안건 섹션",
    "series-ops": "운영 복원 DB 의 우리 팀 실제 회의 묶음을 같은 JSON 으로 내보낸 것(내부, 실제 STT 말투)",
    "sections": "운영 회의에 제품 요약(Codex 대역 student)을 돌려 얻은 안건 섹션",
    "injections": "묶음마다 teacher(gpt-6-sol)가 지은 주입 사례. 관계(대체·취소·완료·해결·승계·무관)와 대상 명제가 정답",
}
_README = """# 회의 간 연결 실험 (PRO-36, APP-827)

같은 프로젝트의 지난 회의 명제와 이번 회의 명제를 잇는 판정을 구독 모델로 반복 실험한 자료입니다. 내부 실험용입니다.

## 핵심 셋
- 회의 간 연결: 해결·승계·대체·취소·의존·보강·재언급
- 할 일·결정 충돌: 결정 충돌(대체·취소), 할 일 운명(완료·취소)
- 요약(안건) 간 연결: 명제 연결을 요약 섹션으로 묶은 안건 흐름 / 회의 초록

## 방법
- student gpt-6-luna(운영 모델) · teacher gpt-6-sol — Codex 구독, judge Claude Sonnet — Claude 구독. 비용 0
- 후보 단계 → 검증 단계(조건 질문, 코드가 거름). 스위치: b1 충돌 전용 검사 · b2 열린 할 일 대조 · a2 같은 사건 맥락 · v1 관계를 조건 답으로 · v2 대상 명사구 임베딩 대조
- 주입 사례로 재현율, 판정자 등급으로 오류율·잡음
- 프롬프트를 데이터셋 표적으로 고치지 않습니다

## 목표 (10-06 사용자)
강한 관계 오류율 < 5%(분모 250 이상에서만 판정) · 잡음 ≤ 20% · 주입 재현율 ≥ 90% · 회의당 호출 ≤ 15

## 자리
- `datasets.json`: 이 실험이 쓰는 공유 데이터셋 → `datasets/<이름>/<지문>/`
- `inputs/<종류>/meta.json`: 실험 파생 입력의 설명
- `runs/<회차>/`, `summary-runs/<회차>/`: 회차 결과(manifest·links·summary·report)
- 받기: `uv run python -m benchmarks.meeting_links.archive pull`
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("push-datasets")
    push = sub.add_parser("push-run")
    push.add_argument("folder")
    pull = sub.add_parser("pull")
    pull.add_argument("--run", default="", help="그 회차가 쓴 데이터 스냅숏. 비우면 최신")
    pull.add_argument(
        "--to", default="", help="받을 실험 폴더. MEETING_LINKS_HOME 으로 그 폴더를 가리켜 돌립니다"
    )
    args = parser.parse_args()
    s3, bucket = _client()
    if args.command == "push-datasets":
        return _push_datasets(s3, bucket)
    if args.command == "push-run":
        return _push_run(s3, bucket, Path(args.folder))
    return _pull(s3, bucket, args.run, Path(args.to) if args.to else None)


def push_run_quietly(folder: Path) -> None:
    """회차가 끝나면 부릅니다. 올리기 실패는 회차를 실패로 만들지 않고 다시 올리는 명령만 알립니다."""
    try:
        s3, bucket = _client()
        _push_run(s3, bucket, folder)
    except Exception as error:  # noqa: BLE001 - 결과는 로컬에 남고 나중에 다시 올립니다
        print(
            f"결과 버킷에 못 올렸습니다({error!r}). 다시: uv run python -m benchmarks.meeting_links.archive push-run {folder}"
        )


def _client() -> tuple[Any, str]:
    env = BenchmarkEnv(_env_file=str(_REPO / ".env"))
    if not env.results_bucket:
        raise RuntimeError("BENCHMARK_RESULTS_BUCKET 이 없습니다")
    return open_clients(env).s3, env.results_bucket


def _push_datasets(s3: Any, bucket: str) -> int:
    translated = _build_translated_datasets()
    used: dict[str, str] = {}
    for folder in sorted(p for p in _STORE.iterdir() if p.is_dir()):
        used[folder.name] = _push_store_dataset(s3, bucket, folder, translated.get(folder.name))
    inputs = _push_inputs(s3, bucket)
    _put(s3, bucket, f"{_PREFIX}/README.md", _README.encode())
    body = {"datasets": used, "inputs": inputs, "updated_at": _now()}
    _put(s3, bucket, f"{_PREFIX}/datasets.json", _json(body), overwrite=True)
    print(f"데이터셋 {len(used)}개와 실험 입력을 올렸습니다 → s3://{bucket}/{_PREFIX}/")
    return 0


def _push_store_dataset(
    s3: Any, bucket: str, folder: Path, extra: dict[str, Any] | None = None
) -> str:
    """store 폴더 하나를 지문 자리에 올리고 `datasets/<이름>/<지문>/` 을 돌려줍니다."""
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    fingerprint = _folder_fingerprint(folder)
    prefix = f"datasets/{folder.name}/{fingerprint}/"
    card_path = _DATASETS / "cards" / f"{folder.name}.yaml"
    card = yaml.safe_load(card_path.read_text("utf-8")) if card_path.exists() else {}
    card = {**card, **(extra or {})}
    meta = {
        "name": folder.name,
        "fingerprint": fingerprint,
        "purpose": "내부 실험용(회의 간 연결 등)",
        "source": card.get("source"),
        "license": card.get("license"),
        "access": card.get("access"),
        "redistributable": card.get("redistributable"),
        "visibility": card.get("visibility"),
        "unit": card.get("unit"),
        "size": card.get("size"),
        "description": card.get("description"),
        "fetch": card.get("fetch"),
        "files": [
            {"path": str(p.relative_to(folder)), "sha256": _sha(p), "bytes": p.stat().st_size}
            for p in files
        ],
        "uploaded_at": _now(),
        "commit": _commit(),
    }
    _push_folder(s3, bucket, folder, prefix + "store/", meta=None)
    if card_path.exists():
        _put(s3, bucket, prefix + "card.yaml", card_path.read_bytes())
    index = _DATASETS / "index" / folder.name
    if index.exists():
        _push_folder(s3, bucket, index, prefix + "index/", meta=None)
    _put(s3, bucket, prefix + "meta.json", _json(meta))
    return prefix


def _push_run(s3: Any, bucket: str, folder: Path) -> int:
    kind = "summary-runs" if folder.parent.name == "summary-runs" else "runs"
    # 그 회차가 쓴 데이터 그대로를 다시 꺼낼 수 있게 스냅숏을 결과 폴더에 남깁니다
    snapshot = {
        "datasets": {d.name: _store_prefix(d) for d in sorted(_STORE.iterdir()) if d.is_dir()},
        "inputs": _push_inputs(s3, bucket),
        "recorded_at": _now(),
    }
    (folder / "datasets.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=1), "utf-8"
    )
    _push_folder(s3, bucket, folder, f"{_PREFIX}/{kind}/{folder.name}/", meta=None, overwrite=True)
    print(f"결과를 올렸습니다 → s3://{bucket}/{_PREFIX}/{kind}/{folder.name}/")
    return 0


def _pull(s3: Any, bucket: str, run: str = "", home: Path | None = None) -> int:
    """실험 입력을 `home`(기본 EXPERIMENT_HOME)로, 공유 데이터셋 store 를 레포 store 로 받습니다. 있는 파일은 건너뜁니다.

    `run` 을 주면 그 회차가 쓴 스냅숏(`runs/<회차>/datasets.json`)을, 비우면 최신을 받습니다.
    """
    home = home or EXPERIMENT_HOME
    key = f"{_PREFIX}/runs/{run}/datasets.json" if run else f"{_PREFIX}/datasets.json"
    snapshot = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    pulled = 0
    for kind, prefix in snapshot.get("inputs", {}).items():
        for item in _keys(s3, bucket, prefix):
            rest = item.removeprefix(prefix)
            if rest != "meta.json":
                pulled += _get(s3, bucket, item, home / kind / rest)
    for name, prefix in snapshot["datasets"].items():
        for item in _keys(s3, bucket, prefix + "store/"):
            pulled += _get(s3, bucket, item, _STORE / name / item.removeprefix(prefix + "store/"))
    print(f"{pulled}개 파일을 받았습니다 → {home}")
    return 0


def _export_ops_series() -> None:
    """운영 묶음을 DB 없이 읽히는 JSON 으로 내보냅니다(series-ops/). 섹션은 sections/ 에 따로 있습니다."""
    target = EXPERIMENT_HOME / "series-ops"
    target.mkdir(parents=True, exist_ok=True)
    for series in (s for s in load_all() if s.source == "ops"):
        body = {
            "id": series.id,
            "source": "ops",
            "meetings": [
                {
                    "id": m.inputs.meeting_id,
                    "date": m.date,
                    "title": m.title,
                    "utterances": [[u.sequence, u.speaker, u.text] for u in m.inputs.utterances],
                    "proposals": [
                        [p.id, p.kind, p.content, list(p.sequences)] for p in m.inputs.proposals
                    ],
                    "sections": [
                        {"title": s.title, "members": list(s.members)} for s in m.sections
                    ],
                }
                for m in series.meetings
            ],
        }
        (target / f"{series.id.replace(':', '_')}.json").write_text(
            json.dumps(body, ensure_ascii=False), "utf-8"
        )


def _meta(folder: Path, kind: str, description: str, *, internal: bool) -> dict[str, Any]:
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    return {
        "experiment": _EXPERIMENT,
        "kind": kind,
        "description": description,
        "visibility": "internal" if internal else "derived-from-public",
        "purpose": "내부 실험용",
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "uploaded_at": _now(),
        "commit": _commit(),
    }


def _push_folder(
    s3: Any,
    bucket: str,
    folder: Path,
    prefix: str,
    meta: dict[str, Any] | None,
    *,
    overwrite: bool = False,
) -> None:
    # 회차 결과는 다시 채점하면 바뀌므로 덮어씁니다(버킷 버전 관리가 옛 판을 남김)
    existing = set() if overwrite else set(_keys(s3, bucket, prefix))
    for path in sorted(
        p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts
    ):
        key = prefix + str(path.relative_to(folder))
        if key not in existing:
            s3.upload_file(str(path), bucket, key)
    if meta is not None:
        _put(s3, bucket, prefix + "meta.json", _json(meta), overwrite=True)


def _put(s3: Any, bucket: str, key: str, body: bytes, *, overwrite: bool = False) -> None:
    if not overwrite and any(True for _ in _keys(s3, bucket, key)):
        return
    s3.put_object(Bucket=bucket, Key=key, Body=body)


def _keys(s3: Any, bucket: str, prefix: str) -> Iterable[str]:
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            yield item["Key"]


def _get(s3: Any, bucket: str, key: str, target: Path) -> int:
    if target.exists():
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    s3.download_file(bucket, key, str(target))
    return 1


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=1).encode()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _commit() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()


def _build_translated_datasets() -> dict[str, dict[str, Any]]:
    """번역 캐시를 원천 데이터셋마다 store 형식의 한국어 데이터셋으로 만듭니다(원문은 고치지 않음).

    `<출처>-ko-meetings-<회의 수>/` 에 sessions·utterances parquet(원문과 같은 열)과, 분류가 끝난 회의의
    명제(`proposals.parquet`: session_id·id·kind·content·sequences)를 둡니다.
    """
    import pandas as pd  # type: ignore[import-untyped]

    groups: dict[str, list[dict[str, Any]]] = {}
    for path in sorted((EXPERIMENT_HOME / "translated").glob("*.json")):
        body = json.loads(path.read_text("utf-8"))
        groups.setdefault(body["dataset"], []).append(body)
    made: dict[str, dict[str, Any]] = {}
    for source, sessions in groups.items():
        base = source.split("-meetings")[0].split("-sessions")[0]
        name = f"{base}-ko-meetings-{len(sessions)}"
        folder = _STORE / name
        folder.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            [
                {k: v for k, v in s.items() if k != "utterances"} | {"dataset": name}
                for s in sessions
            ]
        ).to_parquet(folder / "sessions.parquet")
        pd.DataFrame(
            [{**u, "session_id": s["session_id"]} for s in sessions for u in s["utterances"]]
        ).to_parquet(folder / "utterances.parquet")
        proposals = []
        for s in sessions:
            classified = (
                EXPERIMENT_HOME / "classified" / f"{s['session_id'].replace('/', '__')}.json"
            )
            if classified.exists():
                for pid, kind, content, seqs in json.loads(classified.read_text("utf-8")).get(
                    "proposals", []
                ):
                    proposals.append(
                        {
                            "session_id": s["session_id"],
                            "id": pid,
                            "kind": kind,
                            "content": content,
                            "sequences": seqs,
                        }
                    )
        if proposals:
            pd.DataFrame(proposals).to_parquet(folder / "proposals.parquet")
        made[name] = {
            "source": f"{source} 를 한국어로 번역(원문 데이터셋은 그대로)",
            "language": "ko",
            "description": f"{source} 의 회의 {len(sessions)}개를 Codex gpt-6-luna(low)로 한국어 번역. 발화 sequence·화자 보존. "
            f"분류된 회의는 제품 실시간 분류기(Codex 대역, 배치 24줄) 명제 {len(proposals)}개를 proposals.parquet 로 함께 둠",
            "derived_from": source,
            "translation_model": "gpt-6-luna (Codex 구독, effort low)",
            "visibility": "internal",
        }
    return made


def _push_inputs(s3: Any, bucket: str) -> dict[str, str]:
    """실험 입력 폴더를 내용 지문별로 올리고 종류 → 자리를 돌려줍니다. 같은 내용은 한 번만 올라갑니다."""
    _export_ops_series()
    placed: dict[str, str] = {}
    for kind, description in _INPUTS.items():
        source = EXPERIMENT_HOME / kind
        if not source.exists():
            continue
        prefix = f"{_PREFIX}/inputs/{kind}/{_folder_fingerprint(source)}/"
        internal = kind in {"series-ops", "sections"}
        _push_folder(
            s3, bucket, source, prefix, _meta(source, kind, description, internal=internal)
        )
        placed[kind] = prefix
    return placed


def _store_prefix(folder: Path) -> str:
    return f"datasets/{folder.name}/{_folder_fingerprint(folder)}/"


def _folder_fingerprint(folder: Path) -> str:
    files = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    joined = "".join(f"{p.relative_to(folder)}:{_sha(p)}" for p in files)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


if __name__ == "__main__":
    sys.exit(main())
