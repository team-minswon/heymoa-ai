from pathlib import Path

from benchmarks.grading.edges.edges import read_candidates
from benchmarks.grading.edges.grading import GradeStore, grade_all, render_edge_system, to_subject
from benchmarks.grading.models.judge import JudgeError, Subject
from benchmarks.grading.models.rubric import FixTag, Judgment, load_rubric, load_scale
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.grading.edges.trace import trace_row

RULES = load_policies().relations.relations
EDGE = read_candidates(trace_row())[0]


class _Grader:
    def __init__(self, failing: frozenset[str] = frozenset()) -> None:
        self.failing = failing
        self.seen: list[str] = []

    async def grade(self, subject: Subject) -> Judgment:
        self.seen.append(subject.unit_id)
        if subject.unit_id in self.failing:
            raise JudgeError("형식 아님")
        return Judgment(grade=4, fix_tag=FixTag.NONE, reason="맞습니다.")


def _subjects(*ids: str) -> dict[str, Subject]:
    return {key: Subject(key, "맥락", "간선") for key in ids}


def test_지시에_간선_자리의_기준선을_싣는다() -> None:
    rubric = load_rubric("live-relation")
    assert rubric.grades[3] in render_edge_system(rubric, load_scale())


def test_지시는_후보_판정용_칸을_묻지_않는다() -> None:
    assert "humanize" not in render_edge_system(load_rubric("live-relation"), load_scale())


def test_판정_맥락에_관계의_성립_문장을_싣는다() -> None:
    assert RULES["ADDRESSES"].holds in to_subject("k", EDGE, RULES).context


def test_판정_맥락에_관계가_받는_출발_종류를_싣는다() -> None:
    assert "출발 명제 종류: 결정" in to_subject("k", EDGE, RULES).context


def test_판정_맥락에_관계가_받는_도착_종류를_싣는다() -> None:
    assert "도착 명제 종류: 이슈·질문" in to_subject("k", EDGE, RULES).context


def test_판정_맥락에_출발_명제의_근거_발화를_싣는다() -> None:
    assert EDGE.utterance in to_subject("k", EDGE, RULES).context


def test_판정할_산출에_두_명제_본문과_관계를_싣는다() -> None:
    output = to_subject("k", EDGE, RULES).output
    assert all(part in output for part in (EDGE.source.content, EDGE.target.content, "ADDRESSES"))


async def test_한_간선의_판정_실패가_다른_간선을_막지_않는다(tmp_path: Path) -> None:
    store = GradeStore(tmp_path / "grades.jsonl")
    await grade_all(_Grader(frozenset({"a"})), _subjects("a", "b"), store, concurrency=2)
    assert store.grades() == {"b": 4}


async def test_판정_실패는_실패로_남긴다(tmp_path: Path) -> None:
    store = GradeStore(tmp_path / "grades.jsonl")
    failed = await grade_all(_Grader(frozenset({"a"})), _subjects("a", "b"), store, concurrency=2)
    assert set(failed) == {"a"}


async def test_이미_판정한_간선은_다시_부르지_않는다(tmp_path: Path) -> None:
    path = tmp_path / "grades.jsonl"
    await grade_all(_Grader(), _subjects("a"), GradeStore(path), concurrency=1)
    grader = _Grader()
    await grade_all(grader, _subjects("a", "b"), GradeStore(path), concurrency=1)
    assert grader.seen == ["b"]


async def test_실패한_간선은_다음_실행에서_다시_부른다(tmp_path: Path) -> None:
    path = tmp_path / "grades.jsonl"
    await grade_all(_Grader(frozenset({"a"})), _subjects("a"), GradeStore(path), concurrency=1)
    grader = _Grader()
    await grade_all(grader, _subjects("a"), GradeStore(path), concurrency=1)
    assert grader.seen == ["a"]
