"""회의 요약(초록) 실험 레인입니다. 제품 요약을 student·teacher 로 돌리고 Claude Sonnet 이 초록을 채점합니다.

    uv run python -m benchmarks.meeting_links.summary_lane --tag base --meetings 0RN0G92Y51MY0
    uv run python -m benchmarks.meeting_links.summary_lane --tag v1 --prompt-dir <폴더>

요약 조립은 `classify._summarize` 와 같습니다(`analyze_meeting` 의 SUMMARY 영역, `StaticPrompts(정책 프롬프트)`).
다른 것은 입력입니다 — 실시간 분류를 다시 돌리지 않고 표본에 있는 명제(운영은 복원 DB, 번역 회의는 묶음 JSON)를
그대로 싣습니다. `--prompt-dir` 의 `<정책 이름에서 / 를 __ 로>.md` 파일이 그 이름의 정책 프롬프트를 덮어씁니다.

판정 대상은 회의 전체를 설명하는 자리, 곧 headline(초록)입니다. 결정·안건 칸은 채점하지 않고 안건 제목의
막연함만 따로 봅니다. 판정자는 회의 하나에 한 번, 명제로 흐름을 먼저 묶고 두 역할의 요약을 같은 흐름에 대어 봅니다.
결과는 `EXPERIMENT_HOME/summary-runs/<시각>-<tag>/` 에 남습니다.
"""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from benchmarks.experiment.workflows.meeting import agenda_value, region_row
from benchmarks.meeting.cases import _ANALYSIS_DATE, MeetingCase, _build_complete_read
from benchmarks.meeting.run import analyze_meeting
from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.classify import CountingRegistry
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Meeting, load_all
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies, load_policies

_ROLES = {"student": ("gpt-6-luna", "low"), "teacher": ("gpt-6-sol", "medium")}
"""student 는 운영 자리(`meeting-analysis.yml` 의 luna·low)와 같은 effort 입니다."""
_SUMMARY_PROMPTS = (
    "meeting/agenda-segmentation",
    "meeting/agenda-reading",
    "meeting/decision-synthesis",
    "meeting/agenda-reconciliation",
)
_JUDGE_PROMPT = (Path(__file__).parent / "prompts" / "summary-judge.md").read_text("utf-8")
_FLOW_PROMPT = (Path(__file__).parent / "prompts" / "summary-flows.md").read_text("utf-8")
_RUNS = EXPERIMENT_HOME / "summary-runs"
_UTTERANCE_BASE = 1_000_000
"""발화 id 는 판정·요약이 읽지 않아 순번으로 만듭니다. 명제 id 와 겹치지 않게 띄웁니다."""


async def main() -> None:
    args = _args()
    meetings = _select(args)
    overrides = _overrides(args.prompt_dir)
    policies = _with_concurrency(load_policies(), args.unit_concurrency)
    prompts = {**policies.prompt_fallbacks, **overrides}
    out = _RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.tag}"
    out.mkdir(parents=True)
    _write_manifest(out, args, meetings, prompts, overrides)
    started = time.monotonic()
    rows: list[dict[str, Any]] = []
    for role in ("student",) if args.sections_only else _ROLES:
        gate = asyncio.Semaphore(args.concurrency)
        rows += await asyncio.gather(
            *(_summary_row(role, m, source, policies, prompts, gate) for source, m in meetings)
        )
    if not overrides:
        _save_ops_sections(rows)
    if args.sections_only:
        print(out)
        return
    verdicts = await _judge_all(rows, meetings, asyncio.Semaphore(args.judge_concurrency))
    for row in rows:
        row["judge"] = verdicts.get(row["meeting"], {}).get(row["role"])
        row["flows"] = verdicts.get(row["meeting"], {}).get("flows")
    (out / "rows.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), "utf-8"
    )
    summary = _metrics(rows)
    summary["seconds"] = round(time.monotonic() - started, 1)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    report = _report(args.tag, summary, rows)
    (out / "report.md").write_text(report, "utf-8")
    print(out)
    from benchmarks.meeting_links.archive import push_run_quietly

    push_run_quietly(out)
    print(report[:4000])


def _select(args: argparse.Namespace) -> list[tuple[str, Meeting]]:
    wanted = set(filter(None, args.meetings.split(",")))
    sources = set(filter(None, args.sources.split(",")))
    picked = [
        (s.source, m)
        for s in load_all()
        if not sources or s.source in sources
        for m in s.meetings
        if not wanted or m.inputs.meeting_id in wanted
    ]
    return picked[: args.max_meetings] if args.max_meetings else picked


def _overrides(folder: str) -> dict[str, str]:
    if not folder:
        return {}
    found = {
        name: (Path(folder) / f"{name.replace('/', '__')}.md").read_text("utf-8")
        for name in _SUMMARY_PROMPTS
        if (Path(folder) / f"{name.replace('/', '__')}.md").exists()
    }
    if not found:
        raise SystemExit(f"{folder} 에 덮어쓸 프롬프트가 없습니다: {_SUMMARY_PROMPTS}")
    return found


def _with_concurrency(policies: Policies, limit: int) -> Policies:
    """안건 해석 동시 호출만 줄입니다. 같은 기계의 다른 Codex 실험과 앱 서버를 나눠 씁니다."""
    meeting = policies.meeting_analysis
    agenda = meeting.agenda_summary.model_copy(update={"max_concurrency": limit})
    return replace(policies, meeting_analysis=meeting.model_copy(update={"agenda_summary": agenda}))


async def _summary_row(
    role: str,
    meeting: Meeting,
    source: str,
    policies: Policies,
    prompts: dict[str, str],
    gate: asyncio.Semaphore,
) -> dict[str, Any]:
    """같은 모델·같은 요약 프롬프트·같은 명제면 캐시를 씁니다. teacher 는 그래서 프롬프트 판마다 한 번 돕니다."""
    cache = JsonCache("summary-runs")
    key = fingerprint(
        _ROLES[role],
        [prompts[n] for n in _SUMMARY_PROMPTS],
        _ABSTRACT_PROMPT if os.environ.get("SUMMARY_ABSTRACT") else "",
        [(p.id, p.kind, p.content, p.status, p.sequences) for p in meeting.inputs.proposals],
    )
    base = {"role": role, "meeting": meeting.inputs.meeting_id, "source": source}
    base |= {"title": meeting.title, "proposals": len(meeting.inputs.proposals)}
    if cached := cache.get(key):
        return base | cached | {"cached": True}
    async with gate:
        print(f"{time.strftime('%H:%M:%S')} {role} {meeting.inputs.meeting_id} 시작", flush=True)
        value = await _summarize(role, meeting, policies, prompts)
        print(f"{time.strftime('%H:%M:%S')} {role} 끝 {value['seconds']}s", flush=True)
    if value["summary"] and not value["error"]:
        cache.put(key, value)
    return base | value | {"cached": False}


async def _summarize(
    role: str, meeting: Meeting, policies: Policies, prompts: dict[str, str]
) -> dict[str, Any]:
    models = CountingRegistry(CodexRegistry(*_ROLES[role]))
    agendas: list[Any] = []
    started = time.monotonic()
    outcomes = await analyze_meeting(
        MeetingCase(_to_input(meeting), None),
        frozenset({AnalysisRegion.SUMMARY}),
        policies=policies,
        models=cast(ModelRegistry, models),
        prompts=StaticPrompts(prompts),
        report=lambda _run, summary: agendas.append(agenda_value(summary)),
    )
    row = region_row(outcomes)
    summary = row["regions"][AnalysisRegion.SUMMARY.value].get("result")
    if summary and os.environ.get("SUMMARY_ABSTRACT"):
        summary = {**summary, "headline": await _abstract(models, summary)}
    return {
        "summary": summary,
        "error": row.get("error"),
        "fallbacks": agendas[-1] if agendas else None,
        "calls": models.calls,
        "seconds": round(time.monotonic() - started, 1),
    }


_ABSTRACT_FILE = {"1": "meeting-abstract.md", "2": "meeting-abstract-2.md"}.get(
    os.environ.get("SUMMARY_ABSTRACT", ""), "meeting-abstract.md"
)
"""AB 는 초록 한 문장(150자), AB2 는 큰 줄기를 다 짚는 짧은 단락입니다."""
_ABSTRACT_PROMPT = (Path(__file__).parent / "prompts" / _ABSTRACT_FILE).read_text("utf-8")


async def _abstract(models: Any, summary: dict[str, Any]) -> str:
    """AB: 안건 해석 뒤 한 번 더 불러 안건들로 회의 초록 한 문장을 씁니다. 실패하면 원래 제목을 둡니다."""
    from langchain_core.messages import HumanMessage, SystemMessage

    lines = []
    for section in summary.get("sections") or ():
        first = next(iter(section.get("description") or ()), {}).get("text", "")
        lines.append(f"- {section.get('title')}: {first}")
    schema = {
        "type": "object",
        "properties": {"abstract": {"type": "string"}},
        "required": ["abstract"],
        "additionalProperties": False,
    }
    model = models.chat_model(None).with_structured_output(
        {"name": "Abstract", "schema": schema}, method="json_schema"
    )
    try:
        got = await model.ainvoke([SystemMessage(_ABSTRACT_PROMPT), HumanMessage("\n".join(lines))])
        return str(got["abstract"]).strip() or summary.get("headline", "")
    except Exception:  # noqa: BLE001 - 초록 하나만 잃고 원래 제목을 둡니다
        return summary.get("headline", "")


def _save_ops_sections(rows: list[dict[str, Any]]) -> None:
    """운영 회의의 student 안건을 `data._cached_sections` 가 읽는 자리에 남깁니다. 이미 있으면 두고, 정책 프롬프트 회차만 씁니다."""
    for row in rows:
        path = EXPERIMENT_HOME / "sections" / f"{row['meeting']}.json"
        if (
            row["role"] != "student"
            or row["source"] != "ops"
            or not row["summary"]
            or path.exists()
        ):
            continue
        sections = [
            {"title": s["title"], "members": [m["id"] for m in s["members"]]}
            for s in row["summary"]["sections"]
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"sections": sections}, ensure_ascii=False), "utf-8")


def _to_input(meeting: Meeting) -> MeetingInputDto:
    """표본의 명제와 발화를 회의 뒤 분석 입력으로 옮깁니다.

    운영 명제의 닫힘은 RESOLVED 질문뿐이라 닫힌 질문만 닫힌 채로 싣고, 인용 role 은 표본에 없어 SUPPORTS 로 둡니다.
    """
    lines = meeting.inputs.utterances
    utterances = tuple(
        MeetingUtteranceDto(
            Tsid(_UTTERANCE_BASE + u.sequence), u.sequence, u.text, u.speaker, u.sequence * 1000
        )
        for u in lines
        if u.text.strip()
    )
    present = {u.sequence for u in utterances}
    proposals = []
    for p in meeting.inputs.proposals:
        kind = ProposalKind(p.kind)
        closed = p.status == "CLOSED" and kind is ProposalKind.QUESTION
        proposals.append(
            MeetingProposalDto(
                ProposalReferenceDto(parse_tsid(p.id), 1),
                kind,
                p.content,
                ProposalStatus.CLOSED if closed else ProposalStatus.OPEN,
                CloseReason.RESOLVED if closed else None,
                tuple(
                    OriginalCitationDto(Tsid(_UTTERANCE_BASE + s), CitationRole.SUPPORTS)
                    for s in p.sequences
                    if s in present
                ),
            )
        )
    return MeetingInputDto(
        note_id=Tsid(1),
        project_id=Tsid(2),
        read=_build_complete_read(utterances[-1].sequence),
        proposals=tuple(proposals),
        utterances=utterances,
        speakers=tuple(
            MeetingSpeakerDto(s, s) for s in dict.fromkeys(u.speaker for u in lines) if s
        ),
        analysis_date=_ANALYSIS_DATE,
        approval_version=0,
        participants=(),
        agendas=(),
    )


async def _judge_all(
    rows: list[dict[str, Any]], meetings: list[tuple[str, Meeting]], gate: asyncio.Semaphore
) -> dict[str, dict[str, Any]]:
    """회의마다 한 호출입니다. 같은 판정 프롬프트·명제·요약이면 캐시를 씁니다."""
    cache = JsonCache("summary-judge")
    by_meeting = {m.inputs.meeting_id: m for _, m in meetings}
    jobs = []
    for meeting_id, meeting in by_meeting.items():
        summaries = {
            r["role"]: r["summary"] for r in rows if r["meeting"] == meeting_id and r["summary"]
        }
        if summaries:
            key = fingerprint(
                "sonnet", _JUDGE_PROMPT, _FLOW_PROMPT, _proposal_lines(meeting), summaries
            )
            jobs.append((meeting_id, key, meeting, summaries))
    out = {mid: cache.get(key) for mid, key, _, _ in jobs if cache.get(key)}
    todo = [j for j in jobs if j[0] not in out]
    flows = await asyncio.gather(*(_flows(m, gate) for _, _, m, _ in todo))
    results = await asyncio.gather(
        *(_judge(m, s, gate, f) for (_, _, m, s), f in zip(todo, flows, strict=True))
    )
    for (meeting_id, key, _, _), got in zip(todo, results, strict=True):
        if got:
            out[meeting_id] = got
            cache.put(key, got)
    return out


def _proposal_lines(meeting: Meeting) -> list[str]:
    ordered = sorted(meeting.inputs.proposals, key=lambda p: p.first_sequence)
    return [f"P{n} ({p.kind}) {p.content}" for n, p in enumerate(ordered, start=1)]


async def _flows(meeting: Meeting, gate: asyncio.Semaphore) -> list[dict[str, Any]] | None:
    """회의의 흐름을 명제만 보고 한 번 묶어 고정합니다. 요약마다 다시 묶으면 후보마다 분모가 달라집니다."""
    from benchmarks.meeting_links.judge import ask_sonnet

    cache = JsonCache("summary-flows")
    key = fingerprint("sonnet", _FLOW_PROMPT, _proposal_lines(meeting))
    if got := cache.get(key):
        return got
    schema = _judge_schema(["S1"])["properties"]["flows"]
    wrapped = {
        "type": "object",
        "properties": {"flows": schema},
        "required": ["flows"],
        "additionalProperties": False,
    }
    async with gate:
        got = await ask_sonnet(_FLOW_PROMPT, "\n".join(["[명제]", *_proposal_lines(meeting)]), wrapped)
    if got and got.get("flows"):
        cache.put(key, got["flows"])
        return got["flows"]
    return None


async def _judge(
    meeting: Meeting,
    summaries: dict[str, dict[str, Any]],
    gate: asyncio.Semaphore,
    flows: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    # 역할 이름을 숨겨 판정자가 어느 쪽이 큰 모델인지 모르게 합니다
    labels = {f"S{i}": role for i, role in enumerate(sorted(summaries), start=1)}
    if not flows:
        return None
    lines = ["[명제]", *_proposal_lines(meeting), "\n[흐름]"]
    lines += [
        f"F{f['f']}{' (잡담)' if f['chatter'] else ''} {f['title']} · 명제 {f['members']}"
        for f in flows
    ]
    for label, role in labels.items():
        s = summaries[role]
        lines += [f"\n[요약 {label}]", f"초록: {s.get('headline') or ''}", "안건 제목:"]
        lines += [
            f"  T{i} {sec['title']}" for i, sec in enumerate(s.get("sections") or (), start=1)
        ]
    options = ClaudeAgentOptions(
        model="sonnet",
        system_prompt=_JUDGE_PROMPT,
        tools=[],
        allowed_tools=[],
        max_turns=4,
        setting_sources=[],
        cwd=tempfile.gettempdir(),
        output_format={"type": "json_schema", "schema": _judge_schema(list(labels))},
    )
    async with gate:
        for attempt in range(3):
            try:
                async for message in query(prompt="\n".join(lines), options=options):
                    if isinstance(message, ResultMessage) and message.structured_output:
                        got = message.structured_output
                        verdicts = {labels[v["s"]]: v for v in got["summaries"] if v["s"] in labels}
                        return {"flows": flows, **verdicts}
            except Exception:  # noqa: BLE001, S110 - 회의 하나만 잃습니다
                pass
            await asyncio.sleep(15 * (attempt + 1))
    return None


def _judge_schema(labels: list[str]) -> dict[str, Any]:
    flow = {
        "type": "object",
        "properties": {
            "f": {"type": "integer"},
            "title": {"type": "string"},
            "members": {"type": "array", "items": {"type": "integer"}},
            "chatter": {"type": "boolean"},
        },
        "required": ["f", "title", "members", "chatter"],
        "additionalProperties": False,
    }
    verdict = {
        "type": "object",
        "properties": {
            "s": {"type": "string", "enum": labels},
            "what": {"type": "boolean"},
            "covered": {"type": "array", "items": {"type": "integer"}},
            "covered_with_titles": {"type": "array", "items": {"type": "integer"}},
            "restating": {"type": "boolean"},
            "verbose_listing": {"type": "boolean"},
            "vague_titles": {"type": "array", "items": {"type": "integer"}},
            "reason": {"type": "string"},
        },
        "required": [
            "s",
            "what",
            "covered",
            "covered_with_titles",
            "restating",
            "verbose_listing",
            "vague_titles",
            "reason",
        ],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "flows": {"type": "array", "items": flow},
            "summaries": {"type": "array", "items": verdict},
        },
        "required": ["flows", "summaries"],
        "additionalProperties": False,
    }


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """역할별·원천별 지표입니다. 판정이 없는 회의는 분모에서 빠지고 `unjudged` 로 셉니다."""
    out: dict[str, Any] = {}
    for role in _ROLES:
        mine = [r for r in rows if r["role"] == role]
        groups = {"전체": mine} | {
            s: [r for r in mine if r["source"] == s] for s in sorted({r["source"] for r in mine})
        }
        out[role] = {"by_source": {name: _group_metrics(group) for name, group in groups.items()}}
    return out


def _group_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    judged = [r for r in rows if r.get("judge") and r.get("flows")]
    flows = missed = missed_all = titles = vague = 0
    for r in judged:
        main = {f["f"] for f in r["flows"] if not f["chatter"]}
        flows += len(main)
        missed += len(main - set(r["judge"]["covered"]))
        missed_all += len(main - set(r["judge"].get("covered_with_titles", r["judge"]["covered"])))
        titles += len(r["summary"].get("sections") or ())
        vague += len(set(r["judge"]["vague_titles"]))
    n = len(judged)
    return {
        "meetings": len(rows),
        "unjudged": len(rows) - n,
        "errors": sum(1 for r in rows if r.get("error") or not r.get("summary")),
        "flow_miss_rate": _rate(missed, flows),
        "flow_miss_with_titles_rate": _rate(missed_all, flows),
        "what_rate": _rate(sum(r["judge"]["what"] for r in judged), n),
        "restating_rate": _rate(sum(r["judge"]["restating"] for r in judged), n),
        "verbose_listing_rate": _rate(sum(r["judge"]["verbose_listing"] for r in judged), n),
        "vague_title_rate": _rate(vague, titles),
        "flows": flows,
        "calls": sum(r.get("calls", 0) for r in rows if not r.get("cached")),
    }


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _report(tag: str, summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# 요약 초록 회차 {tag}",
        "",
        "목표: 흐름 누락률 < 5% · what ≥ 95% · 재진술 < 5% · 장황한 나열 < 5%. 안건 제목 막연함은 관찰값입니다.",
        "",
        "| 역할 | 원천 | 회의 | 흐름 누락률 | what | 재진술 | 장황한 나열 | 막연한 제목 | 호출 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for role, value in summary.items():
        if role not in _ROLES:
            continue
        for source, m in value["by_source"].items():
            lines.append(
                f"| {role} | {source} | {m['meetings']} | {m['flow_miss_rate']} | {m['what_rate']} | "
                f"{m['restating_rate']} | {m['verbose_listing_rate']} | {m['vague_title_rate']} | {m['calls']} |"
            )
    lines += ["", "## 회의별 (teacher·student 가 갈린 회의를 앞에)", ""]
    pairs = {}
    for r in rows:
        pairs.setdefault(r["meeting"], {})[r["role"]] = r
    for meeting_id, pair in sorted(pairs.items(), key=lambda kv: not _diverged(kv[1])):
        lines += _meeting_block(meeting_id, pair)
    return "\n".join(lines)


def _diverged(pair: dict[str, dict[str, Any]]) -> bool:
    verdicts = [r.get("judge") for r in pair.values()]
    if len(verdicts) < 2 or not all(verdicts):
        return False
    a, b = verdicts
    keys = ("what", "restating", "verbose_listing")
    return any(a[k] != b[k] for k in keys) or set(a["covered"]) != set(b["covered"])


def _meeting_block(meeting_id: str, pair: dict[str, dict[str, Any]]) -> list[str]:
    any_row = next(iter(pair.values()))
    lines = [f"### {meeting_id} {any_row['title']} (명제 {any_row['proposals']})", ""]
    flows = any_row.get("flows") or []
    lines += [
        f"- 흐름 F{f['f']}{' (잡담)' if f['chatter'] else ''}: {f['title']} · 명제 {len(f['members'])}"
        for f in flows
    ]
    for role in _ROLES:
        r = pair.get(role)
        if not r:
            continue
        s, j = r.get("summary") or {}, r.get("judge") or {}
        lines += [
            "",
            f"#### {role} ({r.get('seconds')}s, 호출 {r.get('calls')}{', 캐시' if r.get('cached') else ''})",
        ]
        if r.get("error"):
            lines.append(f"- 오류: {r['error']}")
        lines.append(f"- 초록(headline): {s.get('headline')}")
        lines += ["- 결정 칸:"] + [f"  - {d['text']}" for d in s.get("decisions") or ()]
        lines += ["- 안건:"]
        for sec in s.get("sections") or ():
            lines.append(
                f"  - **{sec['title']}** — "
                + " ".join(d["text"] for d in sec.get("description") or ())
            )
        if j:
            lines.append(
                f"- 판정: what={j['what']} · 짚은 흐름 {sorted(j['covered'])} · 재진술={j['restating']} · "
                f"장황한 나열={j['verbose_listing']} · 막연한 제목 {sorted(j['vague_titles'])}"
            )
            lines.append(f"- 이유: {j['reason']}")
    lines.append("")
    return lines


def _write_manifest(
    out: Path,
    args: argparse.Namespace,
    meetings: list[tuple[str, Meeting]],
    prompts: dict[str, str],
    overrides: dict[str, str],
) -> None:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607 - 실험 기록용 커밋 확인
        capture_output=True,
        text=True,
    ).stdout.strip()
    manifest = {
        "commit": commit,
        "tag": args.tag,
        "roles": _ROLES,
        "judge": "claude sonnet (subscription)",
        "unit_concurrency": args.unit_concurrency,
        "prompt_dir": args.prompt_dir or None,
        "prompt_hashes": {n: _hash(prompts[n]) for n in _SUMMARY_PROMPTS},
        "prompt_sources": {n: "override" if n in overrides else "policy" for n in _SUMMARY_PROMPTS},
        "judge_prompt_hash": _hash(_JUDGE_PROMPT),
        "meetings": [
            {"id": m.inputs.meeting_id, "source": s, "proposals": len(m.inputs.proposals)}
            for s, m in meetings
        ],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--meetings", default="", help="회의 id 쉼표 목록. 비우면 표본 전부")
    parser.add_argument("--sources", default="")
    parser.add_argument("--max-meetings", type=int, default=0)
    parser.add_argument("--prompt-dir", default="")
    parser.add_argument("--concurrency", type=int, default=1, help="동시에 요약하는 회의 수")
    parser.add_argument(
        "--unit-concurrency", type=int, default=4, help="회의 하나의 안건 해석 동시 호출"
    )
    parser.add_argument("--judge-concurrency", type=int, default=2)
    parser.add_argument(
        "--sections-only",
        action="store_true",
        help="student 요약만 돌려 운영 회의 안건을 sections/ 에 채웁니다. 판정하지 않습니다",
    )
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main())
