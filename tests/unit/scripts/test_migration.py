import subprocess
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as parquet
import pytest
from scripts.migration.ami import migrate_ami, read_meeting, read_summary
from scripts.migration.catalog import backfill_body_shas, write_card, write_index
from scripts.migration.notes import read_note
from scripts.migration.notes_series import migrate_notes
from scripts.migration.ontology import migrate as migrate_ontology
from scripts.migration.store import write_qrels, write_rows, write_sessions

from benchmarks.datasets.card import DatasetCard, load_card
from benchmarks.datasets.fingerprint import body_sha_of
from benchmarks.datasets.loading import Origin, TranscriptSession, load_sessions
from benchmarks.datasets.validate import load_index


def _card(name: str) -> DatasetCard:
    return DatasetCard.model_validate(
        {
            "name": name,
            "unit": "session",
            "size": 1,
            "visibility": "structure_only",
            "access": "internal",
            "redistributable": False,
            "fetch": "검사에 쓰려고 만든 것입니다",
            "format": "parquet",
            "tier": "bronze",
            "license": "내부",
            "source": "검사",
            "collected_by": "손으로",
        }
    )


def _session() -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": "s-1",
            "dataset": "쓴-것-1",
            "meeting_type": "team_meeting",
            "speaker_state": "LABELED",
            "participants": ["A"],
            "utterances": [
                {
                    "sequence": 1,
                    "speaker": "A",
                    "text": "배포를 미룹시다.",
                    "finalized_after_ms": 0,
                },
                {"sequence": 2, "speaker": None, "text": "좋습니다.", "finalized_after_ms": 0},
            ],
        }
    )


def test_쓴_세션을_로더가_그대로_읽는다(tmp_path: Path) -> None:
    session = _session()
    write_sessions((session,), tmp_path / "store" / "쓴-것-1")
    assert load_sessions(_card("쓴-것-1"), root=tmp_path).sessions == (session,)


def test_쓴_세션은_본문에서_읽었다고_남는다(tmp_path: Path) -> None:
    write_sessions((_session(),), tmp_path / "store" / "쓴-것-1")
    assert load_sessions(_card("쓴-것-1"), root=tmp_path).origin is Origin.STORE


def test_jsonl_을_모양_그대로_parquet_으로_옮긴다(tmp_path: Path) -> None:
    source = tmp_path / "queries.jsonl"
    source.write_text('{"a": 1, "b": "x"}\n{"a": 2, "b": "y"}\n', encoding="utf-8")
    target = write_rows(source, tmp_path / "store")
    assert parquet.read_table(target).to_pylist() == [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]


def test_뒤_줄에만_있는_jsonl_필드도_열로_남긴다(tmp_path: Path) -> None:
    source = tmp_path / "rows.jsonl"
    source.write_text('{"a": 1}\n{"a": 2, "b": "x"}\n', encoding="utf-8")
    target = write_rows(source, tmp_path / "store")
    assert parquet.read_table(target).to_pylist() == [{"a": 1, "b": None}, {"a": 2, "b": "x"}]


_TABLE_NOTE = """# 112th Meeting

**Attendees:**

| Name              | Abbreviation | Organization |
|-------------------|--------------|--------------|
| Chris de Almeida  | CDA          | IBM          |

CDA: 안건을 시작합니다.
"""


def test_표_명단의_약칭_화자를_이름으로_맺는다() -> None:
    assert read_note(_TABLE_NOTE).utterances[0].speaker == "Chris de Almeida"


def test_전부_맺히면_NAMED_다() -> None:
    assert read_note(_TABLE_NOTE).speaker_state == "NAMED"


def test_목록_명단의_괄호_약칭을_맺는다() -> None:
    note = "### Attendees\n- Shu-yu Guo (SYG)\n\nSYG: 좋습니다.\n"
    assert read_note(note).utterances[0].speaker == "Shu-yu Guo"


def test_한_줄_명단의_첫_이름을_맺는다() -> None:
    note = "Present: Dan Appelquist, Yves\n\ndan: 시작하죠.\n"
    assert read_note(note).utterances[0].speaker == "Dan Appelquist"


def test_명단에_없는_화자는_적힌_그대로_남는다() -> None:
    note = "Present: Dan\n\nWH: 반대합니다.\n"
    assert read_note(note).utterances[0].speaker == "WH"


def test_하나라도_못_맺으면_LABELED_다() -> None:
    note = "Present: Dan\n\ndan: 네.\nWH: 반대합니다.\n"
    assert read_note(note).speaker_state == "LABELED"


def test_사람이_아닌_접두는_발화가_아니다() -> None:
    note = "Presenter: Dan\nNote: 녹화합니다\nFrom Micah to Everyone: 링크\nDan: 시작하죠.\n"
    assert len(read_note(note).utterances) == 1


def test_비ASCII_이름의_화자를_읽는다() -> None:
    note = "Dan: 제안합니다.\nJosé: 반대합니다.\n"
    assert read_note(note).utterances[1].speaker == "José"


def test_이름_뒤_괄호는_화자에_넣지_않는다() -> None:
    note = "Dan: 제안합니다.\nZak (Whiteblock): 반대합니다.\n"
    assert read_note(note).utterances[1].speaker == "Zak"


def test_값이_링크뿐인_줄은_발화가_아니다() -> None:
    note = "GitHub Issue: https://github.com/nodejs/TSC/issues/1\nDan: 시작하죠.\n"
    assert len(read_note(note).utterances) == 1


def test_화자가_아닌_접두는_앞_발화에_붙지_않는다() -> None:
    note = "Dan: 시작하죠.\nNote: 녹화합니다\n"
    assert read_note(note).utterances[0].text == "시작하죠."


def test_명단_접두는_발화가_아니다() -> None:
    note = "Participants: Dan, Yves\n\nDan: 시작하죠.\n"
    assert read_note(note).speaker_state == "NAMED"


def test_이어진_줄은_같은_발화다() -> None:
    note = "Dan: 첫 줄입니다.\n둘째 줄입니다.\n"
    assert read_note(note).utterances[0].text == "첫 줄입니다. 둘째 줄입니다."


def test_빈_줄_뒤의_문단은_앞_화자에게_붙지_않는다() -> None:
    note = "Dan: 제안합니다.\n\n회의가 끝났다.\n"
    assert read_note(note).utterances[0].text == "제안합니다."


def test_대화가_없으면_NONE_이다() -> None:
    assert read_note("# 안건\n\n- 예산\n- 일정\n").speaker_state == "NONE"


def test_첫_이름이_겹치면_맺지_않는다() -> None:
    note = "## Present\n* Michael Dawson\n* Michael Ficarra\n\nMichael: 반대합니다.\n"
    assert read_note(note).utterances[0].speaker == "Michael"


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


def _openjs_note(tmp_path: Path, text: str) -> Path:
    """openjs-cpc 시리즈 저장소 하나에 회의록 한 장을 커밋하고 원본 폴더를 돌려줍니다."""
    series = tmp_path / "source" / "openjs-foundation-cross-project-council"
    (series / "meetings").mkdir(parents=True, exist_ok=True)
    (series / "meetings" / "2020-01-01.md").write_text(text, encoding="utf-8")
    if not (series / ".git").exists():
        _git("init", "-q", str(series))
    _git("add", ".", cwd=series)
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=series)
    return tmp_path / "source"


def test_받아_둔_시리즈만_옮긴다(tmp_path: Path) -> None:
    source = _openjs_note(tmp_path, "Dan: 시작하죠.\n")
    assert migrate_notes(source, out=tmp_path / "datasets") == ("openjs-cpc-meetings-1",)


def test_다시_옮길_때_발화가_없어지면_옛_세션을_지운다(tmp_path: Path) -> None:
    out = tmp_path / "datasets"
    migrate_notes(_openjs_note(tmp_path, "Dan: 시작하죠.\n"), out=out)
    migrate_notes(_openjs_note(tmp_path, "# 안건\n\n- 예산\n"), out=out)
    assert not (out / "store" / "openjs-cpc-meetings-1" / "sessions.parquet").exists()


_NITE = 'xmlns:nite="http://nite.sourceforge.net/"'


def _ami(tmp_path: Path, channels: dict[str, tuple[str, list[tuple[float, float, str]]]]) -> Path:
    """채널마다 (단어 XML 본문, [(시작, 끝, href)]) 로 작은 코퍼스를 씁니다."""
    (tmp_path / "words").mkdir()
    (tmp_path / "segments").mkdir()
    for channel, (words, segments) in channels.items():
        (tmp_path / "words" / f"M1.{channel}.words.xml").write_text(
            f"<nite:root {_NITE}>{words}</nite:root>", encoding="utf-8"
        )
        body = "".join(
            f'<segment nite:id="s{index}" transcriber_start="{start}" transcriber_end="{end}">'
            f'<nite:child href="{href}"/></segment>'
            for index, (start, end, href) in enumerate(segments)
        )
        (tmp_path / "segments" / f"M1.{channel}.segments.xml").write_text(
            f"<nite:root {_NITE}>{body}</nite:root>", encoding="utf-8"
        )
    return tmp_path


_WORDS_A = (
    '<w nite:id="a0" starttime="1.0" endtime="1.2">Okay</w>'
    '<w nite:id="a1" starttime="1.2" endtime="1.2" punc="true">.</w>'
    '<vocalsound nite:id="a2" type="laugh"/>'
    '<w nite:id="a3" starttime="2.0" endtime="2.3">Next</w>'
)


def test_범위_참조가_가리키는_단어를_읽는다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(1.0, 2.3, "M1.A.words.xml#id(a0)..id(a3)")])})
    assert read_meeting(corpus, "M1").utterances[0].text == "Okay. Next"


def test_단일_참조도_읽는다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(2.0, 2.3, "M1.A.words.xml#id(a3)")])})
    assert read_meeting(corpus, "M1").utterances[0].text == "Next"


def test_소리만_있는_세그먼트는_발화가_아니다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(1.5, 1.6, "M1.A.words.xml#id(a2)")])})
    assert read_meeting(corpus, "M1").utterances == ()


def test_발화_시각은_세그먼트의_끝_시각이다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(1.0, 2.345, "M1.A.words.xml#id(a0)..id(a3)")])})
    assert read_meeting(corpus, "M1").utterances[0].finalized_after_ms == 2345


def test_채널을_가로질러_시작_시각순으로_번호를_붙인다(tmp_path: Path) -> None:
    words_b = '<w nite:id="b0" starttime="0.5" endtime="0.9">Hello</w>'
    corpus = _ami(
        tmp_path,
        {
            "A": (_WORDS_A, [(1.0, 1.2, "M1.A.words.xml#id(a0)..id(a1)")]),
            "B": (words_b, [(0.5, 0.9, "M1.B.words.xml#id(b0)")]),
        },
    )
    assert [line.speaker for line in read_meeting(corpus, "M1").utterances] == ["B", "A"]


def test_없는_id_를_가리키면_풀지_못한_참조로_센다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(1.0, 2.0, "M1.A.words.xml#id(a0)..id(zz)")])})
    assert read_meeting(corpus, "M1").unresolved == 1


def test_없는_파일을_가리키면_풀지_못한_참조로_센다(tmp_path: Path) -> None:
    corpus = _ami(tmp_path, {"A": (_WORDS_A, [(1.0, 2.0, "M1.Z.words.xml#id(a0)")])})
    assert read_meeting(corpus, "M1").unresolved == 1


def test_요약의_절마다_문장을_읽는다(tmp_path: Path) -> None:
    (tmp_path / "abstractive").mkdir()
    (tmp_path / "abstractive" / "M1.abssumm.xml").write_text(
        f"<nite:root {_NITE}>"
        '<abstract nite:id="a"><sentence nite:id="s1">The team met.</sentence></abstract>'
        '<actions nite:id="b"/>'
        '<decisions nite:id="c"><sentence nite:id="s2">Use rubber.</sentence></decisions>'
        '<problems nite:id="d"/>'
        "</nite:root>",
        encoding="utf-8",
    )
    assert read_summary(tmp_path, "M1") == {
        "abstract": ("The team met.",),
        "actions": (),
        "decisions": ("Use rubber.",),
        "problems": (),
    }


def _ontology_source(tmp_path: Path, lines: list[dict[str, object]]) -> Path:
    """세션 하나짜리 ontology 데이터셋을 씁니다. 원본 발화는 `raw/utterances.parquet` 입니다."""
    folder = tmp_path / "ontology" / "datasets" / "toy-sessions-1"
    (folder / "curated").mkdir(parents=True)
    (folder / "raw").mkdir()
    (folder / "README.md").write_text(
        "---\nname: toy-sessions-1\nunit: session\nn: 1\ntier: bronze\nlicense: internal\n"
        "redistributable: false\nbuilt_from: external.toy\nregister: team_meeting\n---\n",
        encoding="utf-8",
    )
    (folder / "curated" / "sessions.jsonl").write_text('{"unit_id": "S1"}\n', encoding="utf-8")
    parquet.write_table(pa.Table.from_pylist(lines), folder / "raw" / "utterances.parquet")
    return tmp_path / "ontology"


def test_ontology_세션은_원본_발화_번호를_따로_남긴다(tmp_path: Path) -> None:
    """원본 세션이 발췌라 68 에서 시작하고, 빈 발화를 뺀 69 는 비어 있습니다."""
    lines: list[dict[str, object]] = [
        {"session_id": "S1", "line_no": 68, "text": "시작하죠."},
        {"session_id": "S1", "line_no": 69, "text": ""},
        {"session_id": "S1", "line_no": 70, "text": "네."},
    ]
    out = tmp_path / "out"
    migrate_ontology(_ontology_source(tmp_path, lines), out=out)
    session = load_sessions(load_card("toy-sessions-1", root=out), root=out).sessions[0]
    assert [line.source_sequence for line in session.utterances] == [68, 70]


def test_ontology_색인에_읽을_세션의_body_sha_를_남긴다(tmp_path: Path) -> None:
    lines: list[dict[str, object]] = [{"session_id": "S1", "line_no": 1, "text": "시작하죠."}]
    out = tmp_path / "out"
    migrate_ontology(_ontology_source(tmp_path, lines), out=out)
    card = load_card("toy-sessions-1", root=out)
    session = load_sessions(card, root=out).sessions[0]
    assert load_index(card, root=out)[0]["body_sha"] == body_sha_of(session)


def test_body_sha_채우기는_세션이_있는_행에_body_sha_만_더한다(tmp_path: Path) -> None:
    card = _card("쓴-것-1").model_copy(update={"size": 2})
    datasets, store = tmp_path / "datasets", tmp_path / "elsewhere" / "store"
    write_card(card, datasets)
    rows: list[dict[str, object]] = [
        {"unit_id": "s-1", "content_sha": "원천", "utterance_count": 2},
        {"unit_id": "s-empty", "content_sha": "원천", "utterance_count": 0},
    ]
    write_index(card, rows, datasets)
    write_sessions((_session(),), store / card.name)
    backfill_body_shas(store, out=datasets)
    assert load_index(card, root=datasets) == (
        rows[0] | {"body_sha": body_sha_of(_session())},
        rows[1],
    )


def test_데이터셋이_없는_ontology_원본은_옮기지_않는다(tmp_path: Path) -> None:
    (tmp_path / "datasets").mkdir()
    with pytest.raises(ValueError, match="데이터셋이 없습니다"):
        migrate_ontology(tmp_path, out=tmp_path / "out")


def test_회의가_없는_원본은_옮기지_않는다(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="회의가 없습니다"):
        migrate_ami(tmp_path / "없음", out=tmp_path / "datasets")


def test_요약이_없는_회의는_None_이다(tmp_path: Path) -> None:
    (tmp_path / "abstractive").mkdir()
    assert read_summary(tmp_path, "M1") is None


def test_qrels_를_네_칸_그대로_parquet_으로_옮긴다(tmp_path: Path) -> None:
    source = tmp_path / "x.qrels"
    source.write_text("q1 0 d1 1\nq1 0 d2 0\n", encoding="utf-8")
    target = write_qrels(source, tmp_path / "store")
    assert parquet.read_table(target).to_pylist() == [
        {"query_id": "q1", "iteration": "0", "doc_id": "d1", "relevance": 1},
        {"query_id": "q1", "iteration": "0", "doc_id": "d2", "relevance": 0},
    ]


def test_네_칸이_아닌_qrels_줄은_거부한다(tmp_path: Path) -> None:
    source = tmp_path / "x.qrels"
    source.write_text("q1 d1 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="네 칸"):
        write_qrels(source, tmp_path / "store")
