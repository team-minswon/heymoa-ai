"""데이터셋의 연속 회의 묶음을 날짜순으로 냅니다. 색인만 읽어 본문이 없는 기계에서도 됩니다.

ParlaMint(원문·번역본)는 색인의 `series_id`·`date` 가 묶음과 날짜입니다. 영어 정기 회의록은 회의
id(파일 경로)에서 날짜를 읽고, 데이터셋 하나가 한 흐름입니다 — wasm-cg 만 하위 그룹(첫 폴더)마다
흐름이 따로입니다. `window` 를 주면 흐름을 날짜순 연속 `window` 회의씩 잘라 묶음을 여럿 만듭니다.

ethereum-acd 는 id 가 `call_000.md`·`meeting 94.md` 처럼 번호뿐이라 날짜를 못 얻어 지원하지 않습니다.
발화가 없는 회의(색인 `utterance_count` 0)와 날짜를 못 읽은 회의는 뺍니다.
"""

import datetime
import re
from collections import defaultdict
from pathlib import Path

from benchmarks.datasets.card import load_card
from benchmarks.datasets.validate import load_index

__all__ = ["SUPPORTED", "series_of"]

Series = tuple[str, tuple[tuple[str, str], ...]]

SUPPORTED = (
    "parlamint-es-",
    "w3ctag-",
    "tc39-plenary-",
    "nodejs-tsc-",
    "wasm-cg-",
    "openjs-cpc-",
)
_BY_FIRST_FOLDER = ("wasm-cg-",)
_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_DMY = re.compile(r"(\d{1,2})-(\d{1,2})-(\d{4})")
_YEAR = re.compile(r"^(19|20)\d{2}")
_NUMBER = re.compile(r"\d+")


def series_of(
    dataset: str, *, root: Path = Path("datasets"), window: int | None = None
) -> list[Series]:
    """`[(묶음 id, [(세션 id, 날짜), ...]), ...]` 입니다. 묶음 안은 날짜순입니다.

    Args:
        window: 흐름을 연속 몇 회의씩 자를지입니다. 모자라는 꼬리는 버립니다. 비우면 자르지 않습니다.

    Raises:
        ValueError: 지원하지 않는 데이터셋입니다.
    """
    if not dataset.startswith(SUPPORTED):
        raise ValueError(f"연속 회의 묶음을 모르는 데이터셋입니다: {dataset}")
    rows = load_index(load_card(dataset, root=root), root=root)
    streams: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for row in rows:
        if not row.get("utterance_count"):
            continue
        unit = str(row["unit_id"])
        date = row.get("date") or _date_of(unit)
        if date:
            streams[_stream_of(dataset, row)].append((unit, date))
    series: list[Series] = []
    for stream, members in sorted(streams.items()):
        ordered = sorted(members, key=lambda member: (member[1], member[0]))
        if window is None:
            series.append((stream, tuple(ordered)))
            continue
        for start in range(0, len(ordered) - window + 1, window):
            series.append(
                (f"{stream}#{start // window:03d}", tuple(ordered[start : start + window]))
            )
    return series


def _stream_of(dataset: str, row: dict[str, object]) -> str:
    if "series_id" in row:
        return str(row["series_id"])
    if dataset.startswith(_BY_FIRST_FOLDER):
        return f"{dataset}/{str(row['unit_id']).split('/')[0]}"
    return dataset


def _date_of(unit: str) -> str | None:
    """회의록 경로에서 날짜를 읽습니다. 못 읽으면 `None` 입니다.

    경로 어딘가의 `YYYY-MM-DD`·`DD-MM-YYYY` 가 먼저이고, 없으면 경로의 연도 폴더와 파일 이름의 `월-일`
    (`09-29-minutes.md`·`GC-09-20.md`·`7-18-22.md`), 파일 이름에 수가 하나뿐이면 그것이 일이고
    월은 부모 폴더(`2016-01/jan-27.md`·`01-nyc/06-minutes.md`)에서 읽습니다.
    """
    if match := _ISO.search(unit):
        return _valid(*match.groups())
    if match := _DMY.search(unit):
        return _valid(match[3], match[2], match[1])
    *folders, name = unit.split("/")
    year = next((m.group(0) for f in folders if (m := _YEAR.match(f))), None)
    numbers = _NUMBER.findall(name)
    if year is None or not numbers:
        return None
    if len(numbers) >= 2:
        return _valid(year, numbers[0], numbers[1])
    parent = folders[-1] if folders else ""
    month = parent[5:7] if re.match(r"\d{4}-\d{2}", parent) else parent[:2]
    return _valid(year, month, numbers[0]) if month.isdigit() else None


def _valid(year: str, month: str, day: str) -> str | None:
    try:
        return datetime.date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None
