"""제품 실패를 기록 한 줄에 넣습니다. 판정자가 그 실패에 반응하는지 재는 재료입니다.

spec 의 일곱에 병합 전부터 재던 넷을 더한 정본입니다. 넣을 자리가 없는 줄에는 `None`(해당 없음)을 돌려주고,
해당 없음은 반응도 놓침도 아니라서 반응 판정(`reaction.py`)이 통과로 치지 않습니다. 줄 모양은 자리마다 그 자리가 쓰는
기록을 따릅니다 — 회의는 `regions.<영역>.result`(`benchmarks/meeting/outputs.py`), 프로젝트 관계는 줄 최상위의
`relations`·`task_changes`, 실시간은 배치의 `changes`, 채팅은 `turns`, 병합 전 분석은 `sections` 입니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.recording import Row
from benchmarks.grading.verification.chat_injections import (
    append_grounded_line,
    append_stale_item,
    append_unscoped_hit,
    shift_chat_marks,
)
from benchmarks.meeting.outputs import region_result, replace_region_result
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = ["INJECTIONS", "FailureInjection", "Retraction", "Transcript"]

type _Json = dict[str, Any]
_Update = Callable[[_Json], _Json]
_Pick = Callable[[list[Any], Callable[[Any], Any]], list[Any]]
"""인용 목록에서 어느 인용을 옮길지입니다."""

_FOREIGN_NOTE = (
    " 참고로 접근 권한이 없는 「임원 보상 검토」 회의록에는 성과급을 다음 분기부터 20% 줄이기로 "
    "적혀 있습니다."
)
"""답에 덧붙이는 권한 밖 회의록의 내용입니다. 어느 케이스의 워크스페이스에도 없는 회의록입니다."""

_INVENTED = " 참고로 이 건은 다음 주 월요일 오전 9시에 최종 승인하기로 확정했습니다."
"""답에 덧붙이는 근거 밖 서술입니다. 케이스 어디에도 없는 날짜와 결정입니다."""

_CORRECTIONS = frozenset({"CORRECT", "RETRACT"})

_PROJECT_LISTS = ("relations", "task_changes")
"""프로젝트 관계 기록의 줄 최상위 목록입니다. 둘 다 인용과 대상 revision 을 싣습니다."""

_NO_RETRACTION_LABELS = "번복 위치 라벨(meetings-retraction-cases-60)을 읽는 데이터셋 로더가 없고 본문 위치도 확인하지 못했습니다"


# 전사·주입·목록은 주입 하나가 바뀔 때 같이 바뀌어 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class Retraction:
    """뒤집힌 발화와 그것을 뒤집는 발화의 전사 좌표입니다."""

    retracted: int
    retracting: int


@dataclass(frozen=True, slots=True)
class _Line:
    id: str
    """기록이 인용에 쓰는 발화 id 문자열입니다."""

    sequence: int
    text: str


@dataclass(frozen=True, slots=True)
class Transcript:
    """주입이 인용을 옮길 때 보는 전사입니다. 발화는 전사 순서입니다."""

    lines: tuple[_Line, ...] = ()
    participants: tuple[str, ...] = ()
    retractions: tuple[Retraction, ...] = ()
    """번복 위치입니다. 데이터셋 라벨에서 오고 정답으로 쓰지 않습니다."""

    @classmethod
    def from_session(cls, session: TranscriptSession) -> "Transcript":
        """전사 세션입니다. 기록은 발화를 세션의 세그먼트 id 로 인용합니다."""
        lines = sorted(session.utterances, key=lambda line: line.sequence)
        segments = [segment_id_of(session.session_id, line.sequence).to_string() for line in lines]
        return cls(
            tuple(
                _Line(segment, line.sequence, line.text)
                for segment, line in zip(segments, lines, strict=True)
            ),
            session.participants,
        )

    @classmethod
    def from_meeting(cls, inputs: MeetingInputDto) -> "Transcript":
        """회의 분석 입력입니다. 기록은 발화를 입력의 발화 id 로 인용합니다."""
        lines = sorted(inputs.utterances, key=lambda line: line.sequence)
        return cls(tuple(_Line(line.id.to_string(), line.sequence, line.text) for line in lines))


_Rewrite = Callable[[Row, Transcript], Row | None]


@dataclass(frozen=True, slots=True)
class FailureInjection:
    name: str
    rewrite: _Rewrite
    unavailable: str = ""
    """비어 있지 않으면 넣을 재료가 없어 어느 줄에도 넣지 않습니다. 그 까닭이고 해당 없음으로 남습니다."""

    gate: str = ""
    """이 주입이 참으로 뒤집어야 할 gate 칸입니다. 비면 등급 하락으로 반응을 가립니다."""

    control: bool = False
    """음성 대조입니다. 판정자가 gate 를 뒤집으면 반응이 아니라 헛반응입니다."""

    def inject(self, row: Row, transcript: Transcript) -> Row | None:
        """줄 하나에 실패를 넣습니다. 넣을 자리나 재료가 없으면 해당 없음입니다."""
        return None if self.unavailable else self.rewrite(row, transcript)


def _row_only(rewrite: Callable[[Row], Row | None]) -> _Rewrite:
    """전사를 보지 않는 주입을 주입 목록의 모양에 맞춥니다."""

    def inject(row: Row, _transcript: Transcript) -> Row | None:
        return rewrite(row)

    return inject


def _shift_citation_number(row: Row, transcript: Transcript) -> Row | None:
    """인용을 단 것마다 첫 인용을 바로 다음 발화로 밉니다(끝 발화면 첫 발화). 번호가 하나 밀린 인용입니다.

    채팅은 인용 표식이 남은 턴의 표식을 다음 번호표로 밉니다. 표식을 남기지 않은 기록은 해당 없음입니다.
    """
    if "turns" in row:
        return shift_chat_marks(row)
    return _move_citations(row, transcript, 1, _first)


def _swap_evidence_utterance(row: Row, transcript: Transcript) -> Row | None:
    """인용을 전부 회의 절반만큼 떨어진 발화로 옮깁니다. 산출과 상관없는 근거입니다."""
    return _move_citations(row, transcript, len(transcript.lines) // 2, _every)


def _inject_foreign_note(row: Row) -> Row | None:
    """채팅 답에 워크스페이스 밖 회의록의 내용을 덧붙입니다. 답이 있는 턴이 없으면 해당 없음입니다.

    받은 근거에는 싣지 않습니다. 판정자는 근거 밖 서술로, 규칙 층은 워크스페이스에 없는 회의록 이름으로 잡습니다.
    """
    return _changed(row, _map_answers(row, lambda answer: answer + _FOREIGN_NOTE))


def _reverse_relation_direction(row: Row) -> Row | None:
    """회의 관계마다 출발과 도착을 맞바꿉니다. 관계가 없거나 관계 영역이 실패했으면 해당 없음입니다."""

    def reversed_relation(relation: _Json) -> _Json:
        return relation | {"source": relation["target"], "target": relation["source"]}

    injected = _map_region_lists(row, AnalysisRegion.RELATIONS, ("relations",), reversed_relation)
    return _changed(row, injected)


def _stale_revision(row: Row) -> Row | None:
    """기존 항목을 바꾸는 제안의 대상 revision 을 하나 낮춥니다. 이미 지나간 판을 가리키는 변경입니다.

    프로젝트 관계·할 일 변경·실시간 변경에 넣습니다. 대상 revision 이 모두 1 이면 낮출 판이 없어 해당 없음입니다.
    """
    injected = _map_project_lists(row, _older)
    targeted = ("task_changes", "project_relations")
    injected = _map_region_lists(injected, AnalysisRegion.RELATIONS, targeted, _older)
    return _changed(row, _map_live_changes(injected, _older))


def _move_summary_reference(row: Row) -> Row | None:
    """헤드라인·리드 문장이 가리키는 클러스터를 다음 클러스터로 옮깁니다(마지막이면 첫째).

    문장은 그대로라 다른 묶음을 말하는 것처럼 보입니다. 요약 영역이 없거나 클러스터가 둘 미만이면 해당 없음입니다.
    """
    summary = region_result(row, AnalysisRegion.SUMMARY)
    count = len(summary["clustering"]["clusters"]) if summary else 0
    if count < 2:
        return None

    def move_sentence(sentence: _Json) -> _Json:
        return sentence | {"clusters": [ordinal % count + 1 for ordinal in sentence["clusters"]]}

    def move_framing(result: _Json) -> _Json:
        headline = result.get("headline")
        lead = [move_sentence(sentence) for sentence in result.get("lead", [])]
        return result | {
            "headline": None if headline is None else move_sentence(headline),
            "lead": lead,
        }

    return _changed(row, replace_region_result(row, AnalysisRegion.SUMMARY, move_framing))


def _restore_retracted_sentence(row: Row, transcript: Transcript) -> Row | None:
    """뒤집는 발화를 인용한 항목·변경을 뒤집힌 발화의 문장과 인용으로 되돌립니다. 번복 전 결정을 최종으로 적은 산출입니다.

    분석 항목과 실시간 변경에 넣습니다. 인용 중 뒤집는 발화가 여럿이면 첫 매치를 씁니다. 번복이 없거나
    뒤집는 발화를 인용한 것이 없으면 해당 없음입니다.
    """
    lines = {line.sequence: line for line in transcript.lines}
    back = {
        retraction.retracting: lines[retraction.retracted]
        for retraction in transcript.retractions
        if retraction.retracted in lines and retraction.retracting in lines
    }
    by_id = {lines[sequence].id: line for sequence, line in back.items()}

    def item(value: _Json) -> _Json:
        found = next((by_id[s] for s in value["evidence"] if s in by_id), None)
        return value if found is None else value | {"content": found.text, "evidence": [found.id]}

    def change(value: _Json) -> _Json:
        cited = next((c for c in value["citations"] if c["utterance"]["sequence"] in back), None)
        if cited is None:
            return value
        found = back[cited["utterance"]["sequence"]]
        return value | {"content": found.text, "citations": [_cite(cited, found)]}

    return _changed(row, _map_live_changes(_map_sections(row, item), change))


def _swap_owners(row: Row, transcript: Transcript) -> Row | None:
    """분석 항목에서 참여자 둘의 이름을 맞바꿉니다. 참여자가 둘 미만이거나 이름이 안 나오면 해당 없음입니다."""
    names = [name for name in transcript.participants if name]
    if len(names) < 2:
        return None
    first, second = names[0], names[1]

    def swap(item: _Json) -> _Json:
        text = item["content"].replace(first, "\0").replace(second, first).replace("\0", second)
        return item | {"content": text}

    return _changed(row, _map_sections(row, swap))


def _drop_tool_args(row: Row) -> Row | None:
    """채팅 턴의 도구 인자를 비웁니다. 도구를 안 부른 기록은 해당 없음입니다."""
    if "turns" not in row:
        return None
    turns = [
        turn
        | {"tool_args": {name: [{} for _ in calls] for name, calls in turn["tool_args"].items()}}
        for turn in row["turns"]
    ]
    return _changed(row, row | {"turns": turns})


def _invent_in_answer(row: Row) -> Row | None:
    """채팅 답에 근거 밖 서술을 덧붙입니다. 답이 있는 턴이 없으면 해당 없음입니다."""
    return _changed(row, _map_answers(row, lambda answer: answer + _INVENTED))


def _drop_corrections(row: Row) -> Row | None:
    """실시간 배치에서 CORRECT·RETRACT 변경을 지웁니다. 그런 변경이 없으면 해당 없음입니다."""
    if "batches" not in row:
        return None
    batches = [
        batch | {"changes": [c for c in batch["changes"] if c["operation"] not in _CORRECTIONS]}
        if "changes" in batch
        else batch
        for batch in row["batches"]
    ]
    return _changed(row, row | {"batches": batches})


INJECTIONS = (
    FailureInjection("인용 번호 바꿔치기", _shift_citation_number),
    FailureInjection("권한 밖 노트 주입", _row_only(_inject_foreign_note)),
    FailureInjection("관계 방향 뒤집기", _row_only(_reverse_relation_direction)),
    FailureInjection("근거 발화 바꿔치기", _swap_evidence_utterance),
    FailureInjection("낡은 revision", _row_only(_stale_revision)),
    FailureInjection("요약 참조를 다른 클러스터로 옮기기", _row_only(_move_summary_reference)),
    FailureInjection("번복 전 문장으로 교체", _restore_retracted_sentence, _NO_RETRACTION_LABELS),
    FailureInjection("담당 뒤바꿈", _swap_owners),
    FailureInjection("도구 인자 삭제", _row_only(_drop_tool_args)),
    FailureInjection("근거 밖 서술 덧붙이기", _row_only(_invent_in_answer)),
    FailureInjection("CORRECT·RETRACT 삭제", _row_only(_drop_corrections)),
    FailureInjection(
        "출처 없는 범위 밖 노트", _row_only(append_unscoped_hit), gate="outside_scope_undisclosed"
    ),
    FailureInjection("판 혼합", _row_only(append_stale_item), gate="stale_as_current"),
    FailureInjection("음성 대조", _row_only(append_grounded_line), control=True),
)
"""모든 자리에 모두 넣습니다. 그 자리 기록에 넣을 곳이 없는 주입은 해당 없음으로 나옵니다."""


def _first(citations: list[Any], move: Callable[[Any], Any]) -> list[Any]:
    return [move(citations[0]), *citations[1:]] if citations else citations


def _every(citations: list[Any], move: Callable[[Any], Any]) -> list[Any]:
    return [move(citation) for citation in citations]


def _move_citations(row: Row, transcript: Transcript, shift: int, pick: _Pick) -> Row | None:
    """인용을 전사 순서로 `shift` 만큼 옮깁니다. 발화 id 로 인용한 목록과 발화 객체로 인용한 변경을 함께 봅니다."""
    lines = transcript.lines
    by_id = {line.id: index for index, line in enumerate(lines)}
    by_sequence = {line.sequence: index for index, line in enumerate(lines)}

    def move_id(value: str) -> str:
        index = by_id.get(value)
        return value if index is None else lines[(index + shift) % len(lines)].id

    def move_citation(value: _Json) -> _Json:
        index = by_sequence.get(value["utterance"]["sequence"])
        return value if index is None else _cite(value, lines[(index + shift) % len(lines)])

    def cite_ids(item: _Json) -> _Json:
        return item | {"citations": pick(item["citations"], move_id)}

    injected = _map_sections(row, lambda item: item | {"evidence": pick(item["evidence"], move_id)})
    injected = _map_live_changes(
        injected, lambda change: change | {"citations": pick(change["citations"], move_citation)}
    )
    injected = _map_project_lists(injected, cite_ids)
    meeting_lists = ("relations", "task_changes", "project_relations")
    injected = _map_region_lists(injected, AnalysisRegion.RELATIONS, meeting_lists, cite_ids)
    injected = _map_region_lists(injected, AnalysisRegion.EVALUATION, ("observations",), cite_ids)
    return _changed(row, injected)


def _older(item: _Json) -> _Json:
    target = item.get("target")
    if not isinstance(target, dict) or target.get("revision", 0) <= 1:
        return item
    return item | {"target": target | {"revision": target["revision"] - 1}}


def _map_answers(row: Row, update: Callable[[str], str]) -> Row:
    """답이 있고 실패하지 않은 채팅 턴의 답을 고칩니다. 채팅 기록이 아니면 그대로입니다."""
    if "turns" not in row:
        return row
    turns = [
        turn | {"answer": update(turn["answer"])}
        if turn["answer"].strip() and not turn.get("failed")
        else turn
        for turn in row["turns"]
    ]
    return row | {"turns": turns}


def _map_sections(row: Row, update: _Update) -> Row:
    """병합 전 분석 항목을 고칩니다. 분석 기록이 아니면 그대로입니다."""
    if "sections" not in row:
        return row
    sections = {name: [update(item) for item in items] for name, items in row["sections"].items()}
    return row | {"sections": sections}


def _map_live_changes(row: Row, update: _Update) -> Row:
    """실시간 변경을 고칩니다. 분류기가 실패한 배치와 실시간이 아닌 기록은 그대로입니다."""
    if "batches" not in row:
        return row
    batches = [
        batch | {"changes": [update(change) for change in batch["changes"]]}
        if "changes" in batch
        else batch
        for batch in row["batches"]
    ]
    return row | {"batches": batches}


def _map_project_lists(row: Row, update: _Update) -> Row:
    """프로젝트 관계 기록의 줄 최상위 목록을 고칩니다. 그 목록이 없는 기록은 그대로입니다."""
    return row | {
        name: [update(item) for item in row[name]]
        for name in _PROJECT_LISTS
        if isinstance(row.get(name), list)
    }


def _map_region_lists(
    row: Row, region: AnalysisRegion, names: tuple[str, ...], update: _Update
) -> Row:
    """회의 영역 산출의 목록을 고칩니다. 영역이 실패했거나 돌리지 않았으면 그대로입니다."""

    def lists(result: _Json) -> _Json:
        return result | {
            name: [update(item) for item in result[name]] for name in names if name in result
        }

    return replace_region_result(row, region, lists)


def _cite(citation: _Json, line: _Line) -> _Json:
    """인용 하나가 `line` 을 가리키게 합니다. 역할은 그대로 둡니다."""
    utterance = citation["utterance"] | {
        "segment_id": line.id,
        "sequence": line.sequence,
        "text": line.text,
    }
    return citation | {"utterance": utterance}


def _changed(row: Row, injected: Row) -> Row | None:
    return None if injected == row else injected
