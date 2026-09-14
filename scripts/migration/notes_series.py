"""공개 회의록 아홉 시리즈를 표준 카드·색인·store 로 옮깁니다.

**어느 md 가 회의 한 건인지가 시리즈마다 다릅니다.** 저장소에 안건·운영 문서·제안서 첨부가
섞여 있어서 폴더와 이름 규칙으로 고릅니다. 규칙은 시리즈마다 파일 이름을 열어 보고 정했습니다.

본문은 커밋하지 않습니다. 상류가 공개 git 이라 카드의 `fetch` 가 받는 명령과 고정 커밋을 적고,
이 변환을 다시 돌리면 `store/` 가 섭니다. 발화가 없는 회의록은 색인에만 있고 store 세션에는
없습니다 — 세션은 발화가 하나 이상이어야 해서 카드의 크기와 store 세션 수가 다를 수 있습니다.
"""

import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.card import Access, DatasetCard, Format, Visibility, load_card
from benchmarks.datasets.fingerprint import content_sha_of
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.validate import require_matches
from scripts.migration.catalog import with_body_shas, write_card, write_index
from scripts.migration.notes import NoteDocument, read_note
from scripts.migration.store import write_sessions

__all__ = ["SERIES", "NoteSeries", "migrate_notes"]


@dataclass(frozen=True, slots=True)
class NoteSeries:
    """회의록 시리즈 하나와 그 안에서 회의를 고르는 규칙입니다."""

    folder: str
    name: str
    """데이터셋 이름의 앞부분입니다. 뒤에 단위와 크기가 붙습니다."""

    upstream: str
    globs: tuple[str, ...]
    pattern: str = r".+\.md"
    """파일 이름이 이것에 통째로 맞아야 회의로 셉니다."""

    excluded: frozenset[str] = frozenset({"README.md"})
    unit: str = "meeting"
    license: str = "미확인. 저장소에 라이선스 파일이 없습니다"
    redistributable: bool = False

    def select(self, root: Path) -> tuple[Path, ...]:
        """이 시리즈에서 회의로 세는 파일입니다. 여러 규칙에 걸려도 한 번만 셉니다."""
        folder = root / self.folder
        found = {path for glob in self.globs for path in folder.glob(glob)}
        return tuple(
            sorted(
                path
                for path in found
                if path.name not in self.excluded and re.fullmatch(self.pattern, path.name)
            )
        )


_MONTH_DAY = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*-\d{1,2}(-[\w=-]+)?\.md"
"""tc39 본회의 노트는 `mar-21.md` 처럼 월-일입니다. 목차 `toc.md` 가 같은 폴더에 있습니다."""

_W3CTAG_RAW_DUPLICATES = frozenset(
    {
        "README.md",
        "2015-05-20-minutes.md",
        "2015-05-27-minutes.md",
        "2016-01-13-minutes.md",
        "2016-01-14-minutes.md",
        "2016-01-15-minutes.md",
        "2016-03-29-minutes.md",
        "2016-03-30-minutes.md",
        "2016-03-31-minutes.md",
    }
)
"""w3ctag `raw-minutes/` 중 연도 폴더에 정리본이 있는 회의입니다. 정리본을 남기고 이것을 뺍니다.

같은 회의가 두 번 들어가면 회의 간 연결이 틀리게 잡힙니다. 날짜가 같은 것을 파일 이름 네 형식으로
맞췄고, 이름에 날짜가 없는 멜버른 대면 회의(`2016/01-mel/minutes-day1~3.md`)는 머리의 참석자 줄로
같은 회의임을 확인했습니다.
"""

SERIES = (
    NoteSeries(
        "tc39-notes",
        "tc39-plenary",
        "https://github.com/tc39/notes.git",
        ("meetings/*/*.md",),
        pattern=_MONTH_DAY,
    ),
    NoteSeries(
        "tc39-ecma402",
        "tc39-ecma402",
        "https://github.com/tc39/ecma402.git",
        ("meetings/notes-*.md", "meetings/*/notes-*.md"),
        license="Ecma TC39 IPR 정책(자연어는 Ecma 대체 저작권 고지). 재배포 조건 미확인",
    ),
    NoteSeries(
        "tc39-incubator-agendas",
        "tc39-incubator",
        "https://github.com/tc39/incubator-agendas.git",
        ("notes/*/*.md", "module-harmony-notes/*.md"),
    ),
    NoteSeries(
        "tc39-proposals",
        "tc39-proposals",
        "https://github.com/tc39/proposals.git",
        ("*.md", "*/*.md"),
        excluded=frozenset({"CODE_OF_CONDUCT.md", "CONTRIBUTING.md"}),
        unit="document",
    ),
    NoteSeries(
        "w3ctag-meetings",
        "w3ctag",
        "https://github.com/w3ctag/meetings.git",
        ("raw-minutes/*.md", "[0-9][0-9][0-9][0-9]/*/*.md"),
        pattern=r".*minutes.*\.md",
        excluded=_W3CTAG_RAW_DUPLICATES,
    ),
    NoteSeries(
        "WebAssembly-meetings",
        "wasm-cg",
        "https://github.com/WebAssembly/meetings.git",
        ("*/[0-9][0-9][0-9][0-9]/*.md",),
    ),
    NoteSeries(
        "ethereum-pm",
        "ethereum-acd",
        "https://github.com/ethereum/pm.git",
        ("AllCoreDevs-EL-Meetings/*.md", "AllCoreDevs-CL-Meetings/*.md"),
        excluded=frozenset({"README.md", "Meeting Template.md", "perma-archive.md"}),
    ),
    NoteSeries(
        "nodejs-TSC",
        "nodejs-tsc",
        "https://github.com/nodejs/TSC.git",
        ("meetings/*.md", "meetings/*/*.md"),
    ),
    NoteSeries(
        "openjs-foundation-cross-project-council",
        "openjs-cpc",
        "https://github.com/openjs-foundation/cross-project-council.git",
        ("meetings/*.md", "meetings/*/*.md"),
        license="MIT",
        redistributable=True,
    ),
)


def migrate_notes(source: Path, *, out: Path) -> tuple[str, ...]:
    """`source` 에 받아 둔 시리즈를 옮기고 카드마다 검증기로 확인합니다.

    다시 돌리면 그 시리즈의 store 를 지우고 새로 씁니다. 발화가 없어진 회의록의 옛 세션이
    남으면 색인은 0 인데 로더가 옛 발화를 읽습니다.

    아홉을 다 요구하지 않습니다. 카드의 `fetch` 가 저장소 하나만 받으라고 안내하므로, 없는
    시리즈는 건너뛰고 그 카드와 색인은 건드리지 않습니다.

    Raises:
        ValueError: 시리즈 폴더가 하나도 없거나, 있는 폴더에 회의로 셀 파일이 없습니다. 원본
            위치가 틀렸을 때입니다.
        MismatchError: 옮긴 카드가 실물과 다릅니다.
    """
    present = [series for series in SERIES if (source / series.folder).is_dir()]
    if not present:
        raise ValueError(f"{source}: 회의록 시리즈 폴더가 하나도 없습니다. 원본 위치를 확인합니다")
    names = []
    for series in present:
        files = series.select(source)
        if not files:
            raise ValueError(f"{series.folder}: 회의로 셀 파일이 없습니다. 원본 위치를 확인합니다")
        folder = source / series.folder
        docs = {
            path.relative_to(folder).as_posix(): (path, read_note(path.read_text(encoding="utf-8")))
            for path in files
        }
        card = _card(series, docs, _commit(folder))
        write_card(card, out)
        sessions = [
            _session(key, doc, card, series) for key, (_, doc) in docs.items() if doc.utterances
        ]
        rows = [_index_row(key, path, doc) for key, (path, doc) in docs.items()]
        write_index(card, with_body_shas(rows, sessions), out)
        store = out / "store" / card.name
        shutil.rmtree(store, ignore_errors=True)
        if sessions:
            write_sessions(sessions, store)
        require_matches(load_card(card.name, root=out), root=out)
        names.append(card.name)
    return tuple(names)


def _commit(folder: Path) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(folder), "rev-parse", "--short=12", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _card(
    series: NoteSeries, docs: Mapping[str, tuple[Path, NoteDocument]], commit: str
) -> DatasetCard:
    name = f"{series.name}-{series.unit}s-{len(docs)}"
    return DatasetCard(
        name=name,
        unit=series.unit,
        size=len(docs),
        visibility=Visibility.FULL if series.redistributable else Visibility.STRUCTURE_ONLY,
        access=Access.PUBLIC,
        redistributable=series.redistributable,
        fetch=(
            f"`git clone {series.upstream} {series.folder}` 뒤 `git -C {series.folder} checkout "
            f"{commit}` 하고 `uv run python -m scripts.migrate_datasets notes --source <그 폴더의 "
            f"부모>` 로 `datasets/store/{name}/` 를 만듭니다."
        ),
        format=Format.PARQUET,
        tier="bronze",
        license=series.license,
        source=f"외부 공개 회의록입니다. 원천: {series.upstream}",
        collected_by="회의 참석자가 쓴 회의록",
        description=_description(series, docs),
    )


def _description(series: NoteSeries, docs: Mapping[str, tuple[Path, NoteDocument]]) -> str:
    states = Counter(doc.speaker_state for _, doc in docs.values())
    return (
        "\n".join(
            (
                f"회의로 세는 파일: {', '.join(series.globs)} 중 이름이 `{series.pattern}` 에 맞는 것. "
                f"뺀 이름: {', '.join(sorted(series.excluded))}",
                "화자 상태: "
                + " · ".join(f"{state} {states[state]}" for state in ("NAMED", "LABELED", "NONE")),
                "사람이 쓴 회의록이라 시각이 없어 `finalized_after_ms` 는 0 입니다.",
                "발화가 없는 회의록은 색인에만 있고 store 세션에는 없습니다.",
            )
        )
        + "\n"
    )


def _index_row(key: str, path: Path, doc: NoteDocument) -> dict[str, object]:
    """회의 한 건의 식별자와 화자 건수, 파일의 지문입니다. 본문을 싣지 않습니다.

    발화 수를 `utterances` 로 부르지 않습니다 — 검증기가 그 이름을 본문으로 봅니다.
    """
    return {
        "unit_id": key,
        "content_sha": content_sha_of(path),
        "utterance_count": len(doc.utterances),
        "named": doc.named,
        "labeled": doc.labeled,
        "speaker_state": doc.speaker_state,
        "roster_size": doc.roster_size,
    }


def _session(
    key: str, doc: NoteDocument, card: DatasetCard, series: NoteSeries
) -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": key,
            "dataset": card.name,
            "meeting_type": series.name,
            "speaker_state": doc.speaker_state,
            "participants": [],
            "utterances": [line.model_dump(mode="json") for line in doc.utterances],
        }
    )
