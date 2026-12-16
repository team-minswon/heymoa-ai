"""웹 연결 지도가 그리는 안건 간 연결(`agenda_links`)을 제품 경로로 만들고 두 계열 정답에 견줍니다.

    # 1. 묶음의 회의를 순서대로 SUMMARY 로 돌려 안건과 제품 연결을 남깁니다
    uv run python -m benchmarks.meeting_links.agenda_map generate --tag map-base --split tune --max-series 3
    # 2. 이번 안건마다 정답을 고릅니다(구독 판정, 캐시)
    uv run python -m benchmarks.meeting_links.agenda_map judge --run <폴더>
    # 3. 같은 안건 위에서 지시문만 바꿔 연결을 다시 냅니다
    uv run python -m benchmarks.meeting_links.agenda_map relink --run <폴더> --variant cand --overrides o.json
    # 4. 변형마다 지표를 냅니다
    uv run python -m benchmarks.meeting_links.agenda_map score --run <폴더> --variants product,base,cand

앞 회의는 이 실행이 그 회의의 SUMMARY 로 만든 안건과 그 안건의 연결(`previous`)을 `prior_notes` 로 싣습니다.
화면이 server 에 저장된 제품 안건을 보여 주기 때문입니다. `relink` 는 SUMMARY 가 만든 안건을 고정하고 안건
연결 그래프만 다시 돌려, 지시문 변화를 안건 생성의 흔들림과 떼어 잽니다. 결과는
`EXPERIMENT_HOME/runs/<시각>-<tag>/` 에 남습니다.
"""

import argparse
import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from benchmarks.experiment.overrides import apply_overrides
from benchmarks.meeting.cases import MeetingCase
from benchmarks.meeting.run import analyze_meeting
from benchmarks.meeting_links.agenda_map_judge import judge_meeting
from benchmarks.meeting_links.agenda_map_score import score, without_failed
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import (
    EXPERIMENT_HOME,
    Meeting,
    Section,
    Series,
    _load_json,
    split_of,
)
from benchmarks.meeting_links.product import _input, _note_id
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDto,
    PriorAgendaLinkDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    AgendaSegment,
    ProposalTimeline,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

_RUN_ID = Tsid(9)
type _Saved = dict[str, list[dict[str, Any]]]
"""회의 id → 그 회의 안건(`key`·`ordinal`·`title`·`members`)입니다."""
type _Links = dict[str, str]
"""이번 안건 key → 앞 안건 key 입니다."""
type _Step = Callable[[Meeting, MeetingInputDto], Awaitable[tuple[list[dict[str, Any]], Any]]]


def agenda_key(meeting_id: str, ordinal: int) -> str:
    return f"{meeting_id}#{ordinal}"


def prior_inputs(
    meeting: Meeting, done: Sequence[Meeting], saved: _Saved, links: _Links
) -> MeetingInputDto:
    """앞 회의를 저장한 안건과 그 안건의 연결로 싣습니다. 명제 쪽은 `product._input` 을 그대로 씁니다."""
    priors = [
        replace(
            past,
            sections=tuple(
                Section(s["title"], tuple(s["members"])) for s in saved[past.inputs.meeting_id]
            ),
        )
        for past in done
    ]
    base = _input(meeting, priors)
    notes = tuple(
        _with_previous(note, past.inputs.meeting_id, links)
        for note, past in zip(base.prior_notes, priors, strict=True)
    )
    return replace(base, prior_notes=notes)


def _with_previous(note: PriorNoteDto, meeting_id: str, links: _Links) -> PriorNoteDto:
    agendas = []
    for ordinal, agenda in enumerate(note.agendas, start=1):
        target = links.get(agenda_key(meeting_id, ordinal))
        if target is not None:
            target_meeting = target.rsplit("#", 1)[0]
            agenda = replace(
                agenda, previous=PriorAgendaLinkDto(_note_id(target_meeting), _note_id(target))
            )
        agendas.append(agenda)
    return replace(note, agendas=tuple(agendas))


def link_keys(
    links: Sequence[AgendaLinkDto], refs: Mapping[str, str], done: Sequence[Meeting], saved: _Saved
) -> _Links:
    """제품 연결을 안건 key 쌍으로 옮깁니다. 앞 회의 안건 id 는 `product._prior` 와 같은 규칙으로 만들었습니다."""
    prior_ids = {
        _note_id(agenda_key(past.inputs.meeting_id, s["ordinal"])): s["key"]
        for past in done
        for s in saved[past.inputs.meeting_id]
    }
    out = {}
    for link in links:
        source = refs.get(link.source_ref or "")
        if link.target_ref is not None:
            target = refs.get(link.target_ref)
        else:
            target = prior_ids.get(link.target_agenda_id) if link.target_agenda_id else None
        if source and target:
            out[source] = target
    return out


async def _walk(series: Series, saved: _Saved, step: _Step, errors: list[dict[str, Any]]) -> _Links:
    """회의를 순서대로 돌리며 앞 회의의 안건·연결을 다음 회의에 싣습니다."""
    links: _Links = {}
    done: list[Meeting] = []
    for meeting in series.meetings:
        try:
            sections, got = await step(meeting, prior_inputs(meeting, done, saved, links))
        except Exception as error:  # noqa: BLE001 — 한 회의의 실패를 다음 회의와 격리합니다
            errors.append({"meeting": meeting.inputs.meeting_id, "error": repr(error)[:300]})
            sections, got = saved.get(meeting.inputs.meeting_id, []), {}
        saved[meeting.inputs.meeting_id] = sections
        links |= got
        if sections:
            done.append(meeting)
    return links


def _generate_step(
    policies: Policies, models: ModelRegistry, embedder: GatewayTextEmbedder, saved: _Saved
) -> _Step:
    prompts = StaticPrompts(policies.prompt_fallbacks)

    async def step(
        meeting: Meeting, inputs: MeetingInputDto
    ) -> tuple[list[dict[str, Any]], _Links]:
        outcomes = await analyze_meeting(
            MeetingCase(inputs, None),
            frozenset({AnalysisRegion.SUMMARY}),
            policies=policies,
            models=models,
            prompts=prompts,
            embedder=embedder,
        )
        result = next(o for _, o in outcomes)
        if isinstance(result, RegionFailureDto):
            raise RuntimeError(result.code)
        summary = result.result
        if not isinstance(summary, SummaryResultDto):
            raise TypeError("SUMMARY 영역이 요약 결과를 내지 않았습니다")
        ids = {parse_tsid(p.id): p.id for p in meeting.inputs.proposals}
        mid = meeting.inputs.meeting_id
        sections = [
            {
                "key": agenda_key(mid, s.ordinal),
                "ordinal": s.ordinal,
                "title": s.title,
                "link_title": None if (s.ref or "").startswith("split-") else s.title,
                "members": [ids[m.id] for m in s.members],
            }
            for s in summary.sections
        ]
        refs = {s.ref: agenda_key(mid, s.ordinal) for s in summary.sections if s.ref}
        return sections, link_keys(summary.agenda_links, refs, _done(meeting, saved), saved)

    return step


def _relink_step(
    policies: Policies, models: ModelRegistry, embedder: GatewayTextEmbedder, saved: _Saved
) -> _Step:
    policy = policies.meeting_analysis
    generator = build_meeting_models(
        policy,
        models,
        StaticPrompts(policies.prompt_fallbacks),
        summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
        phrases=policies.phrases,
        call_limit=ModelCallCapacity(policy.agenda_summary.max_concurrency),
    )
    linker = LangGraphMeetingLinker(
        generator.links, embedder, policy.meeting_links, policy.agenda_summary.max_concurrency
    )

    async def step(
        meeting: Meeting, inputs: MeetingInputDto
    ) -> tuple[list[dict[str, Any]], _Links]:
        sections = saved[meeting.inputs.meeting_id]
        # 운영의 안건 연결은 실시간 확정 제목을 보므로 요약 제목을 씁니다. 개수로 잘라 만든 안건이면
        # 제품 생성 때는 제목이 없었으니(`link_title`) product 연결과는 입력이 다릅니다.
        segments = tuple(
            AgendaSegment(
                s["title"],
                None,
                f"r{s['ordinal']}",
                True,
                tuple(ProposalReferenceDto(parse_tsid(m), 1) for m in s["members"]),
            )
            for s in sections
        )
        agendas = Agendas(
            segments, {p.reference: p for p in inputs.current_items}, ProposalTimeline.of(inputs)
        )
        links = await linker.link_agendas(inputs, agendas, _RUN_ID)
        refs = {f"r{s['ordinal']}": s["key"] for s in sections}
        return sections, link_keys(links, refs, _done(meeting, saved), saved)

    return step


def _done(meeting: Meeting, saved: _Saved) -> list[Meeting]:
    """`_walk` 가 지금 회의 앞에 실은 회의입니다. 안건을 저장한 앞 회의만 실립니다."""
    series = _SERIES_OF[meeting.inputs.meeting_id]
    index = series.meetings.index(meeting)
    return [m for m in series.meetings[:index] if saved.get(m.inputs.meeting_id)]


_SERIES_OF: dict[str, Series] = {}


def _series(args: argparse.Namespace) -> list[Series]:
    found = [s for folder in ("series", "series-ops") for s in _load_json(EXPERIMENT_HOME / folder)]
    for s in found:
        for m in s.meetings:
            _SERIES_OF[m.inputs.meeting_id] = s
    if getattr(args, "max_meetings", 0):
        found = [replace(s, meetings=s.meetings[: args.max_meetings]) for s in found]
    if getattr(args, "series", ""):
        wanted = args.series.split(",")
        return [s for s in found if s.id in wanted]
    picked = [s for s in found if split_of(s.id) == args.split and s.source != "ops"]
    if args.sources:
        picked = [s for s in picked if s.source in args.sources.split(",")]
    return picked[: args.max_series] if args.max_series else picked


async def _with_models(
    policies: Policies, work: Callable[[ModelRegistry, GatewayTextEmbedder], Awaitable[Any]]
) -> Any:
    settings = LlmSettings()
    key = settings.api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=policies.gateway.request_timeout_seconds) as client:
        models = ModelRegistry(
            key,
            settings.base_url,
            timeout_seconds=policies.gateway.request_timeout_seconds,
            providers=policies.gateway.allowed_providers,
            http_client=client,
        )
        embedding = policies.gateway.embedding
        embedder = GatewayTextEmbedder(
            build_embeddings(
                embedding,
                key,
                settings.base_url,
                embedding.providers or policies.gateway.allowed_providers,
                http_async_client=client,
            )
        )
        return await work(models, embedder)


def _policies(overrides: Path | None) -> Policies:
    policies = load_policies()
    return (
        apply_overrides(policies, json.loads(overrides.read_text("utf-8")))
        if overrides
        else policies
    )


async def _run_variant(
    out: Path,
    variant: str,
    series: list[Series],
    make: Any,
    policies: Policies,
    saved: _Saved,
    concurrency: int,
) -> None:
    errors: list[dict[str, Any]] = []
    gate = asyncio.Semaphore(concurrency)

    async def work(models: ModelRegistry, embedder: GatewayTextEmbedder) -> list[_Links]:
        step = make(policies, models, embedder, saved)

        async def one(s: Series) -> _Links:
            async with gate:
                started = time.monotonic()
                links = await _walk(s, saved, step, errors)
                print(
                    f"{time.strftime('%H:%M:%S')} {variant} {s.id} 연결 {len(links)} · {time.monotonic() - started:.0f}s",
                    flush=True,
                )
                return links

        return await asyncio.gather(*(one(s) for s in series))

    results = await _with_models(policies, work)
    links = {k: v for got in results for k, v in got.items()}
    (out / f"links-{variant}.json").write_text(
        json.dumps({"links": links, "errors": errors}, ensure_ascii=False, indent=1), "utf-8"
    )
    print(f"{variant}: 연결 {len(links)} · 실패 {len(errors)}", flush=True)


async def _generate(args: argparse.Namespace) -> None:
    series = _series(args)
    out = EXPERIMENT_HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.tag}"
    out.mkdir(parents=True)
    saved: _Saved = {}
    await _run_variant(
        out, "product", series, _generate_step, _policies(args.overrides), saved, args.concurrency
    )
    (out / "agendas.json").write_text(
        json.dumps(
            {
                "series": [s.id for s in series],
                "max_meetings": args.max_meetings,
                "agendas": saved,
            },
            ensure_ascii=False,
            indent=1,
        ),
        "utf-8",
    )
    print(out)


async def _relink(args: argparse.Namespace) -> None:
    raw = json.loads((args.run / "agendas.json").read_text("utf-8"))
    args.series = ",".join(raw["series"])
    args.max_meetings = raw.get("max_meetings", 0)
    series = _series(args)
    saved: _Saved = raw["agendas"]
    await _run_variant(
        args.run,
        args.variant,
        series,
        _relink_step,
        _policies(args.overrides),
        dict(saved),
        args.concurrency,
    )


async def _judge(args: argparse.Namespace) -> None:
    raw = json.loads((args.run / "agendas.json").read_text("utf-8"))
    args.series = ",".join(raw["series"])
    args.max_meetings = raw.get("max_meetings", 0)
    saved: _Saved = raw["agendas"]
    codex = CodexRegistry("gpt-6-sol", effort="medium")
    gates = {"codex": asyncio.Semaphore(2), "sonnet": asyncio.Semaphore(2)}
    rows: list[dict[str, Any]] = []

    async def one(s: Series) -> None:
        points: list[dict[str, Any]] = []
        meetings = [m for m in s.meetings if saved.get(m.inputs.meeting_id)]
        for index, meeting in enumerate(meetings, start=1):
            heres = _points(meeting, saved[meeting.inputs.meeting_id], index)
            got = await judge_meeting(points, heres, codex, gates)
            rows.extend(
                {"key": h["key"], "source": s.source, "series": s.id, "title": h["title"]}
                | got[h["key"]]
                for h in heres
            )
            points += heres
        print(f"{time.strftime('%H:%M:%S')} 판정 {s.id}", flush=True)

    await asyncio.gather(*(one(s) for s in _series(args)))
    (args.run / "judgments.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), "utf-8"
    )
    missing = sum(1 for r in rows if "codex" not in r or "sonnet" not in r)
    print(f"판정 {len(rows)} · 한 계열 이상 빠짐 {missing}")


def _points(meeting: Meeting, sections: list[dict[str, Any]], index: int) -> list[dict[str, Any]]:
    by_id = {p.id: p for p in meeting.inputs.proposals}
    return [
        {
            "key": s["key"],
            "order": [index, s["ordinal"]],
            "title": s["title"],
            "lines": [f"({by_id[m].kind}) {by_id[m].content}" for m in s["members"] if m in by_id],
        }
        for s in sections
        if s["members"]
    ]


def _score(args: argparse.Namespace) -> None:
    judgments = [
        json.loads(line) for line in (args.run / "judgments.jsonl").read_text("utf-8").splitlines()
    ]
    report: dict[str, Any] = {}
    lines = [
        "| 변형 | 묶음 | B | 애매 | 연결 수 | 줄기 정확도 | 줄기 회수 | 바로 앞 단계 정확도 | 줄기 정확도(관대) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    variants = args.variants.split(",")
    saved = {v: json.loads((args.run / f"links-{v}.json").read_text("utf-8")) for v in variants}
    # 변형끼리 같은 회의 표본으로 맞대도록, 어느 변형에서든 실패한 회의는 모두에서 뺍니다.
    kept = without_failed(judgments, [e for v in variants for e in saved[v].get("errors", [])])
    if dropped := len(judgments) - len(kept):
        print(f"연결이 실패한 회의의 안건 {dropped}개를 모든 변형의 채점에서 뺐습니다")
    for variant in variants:
        report[variant] = score(kept, saved[variant]["links"])
        for group, m in sorted(report[variant].items(), key=lambda kv: kv[0] != "전체"):
            lines.append(
                f"| {variant} | {group} | {m['agendas']} | {_pct(m['ambiguous_rate'])} | {m.get('linked', 0)} | "
                f"{_pct(m['stream_accuracy'])} | {_pct(m['stream_recall'])} | {_pct(m['previous_accuracy'])} | {_pct(m['stream_accuracy_lenient'])} |"
            )
    (args.run / f"score-{args.variants.replace(',', '-')}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), "utf-8"
    )
    print("\n".join(lines))


def _pct(rate: Mapping[str, Any]) -> str:
    if rate["value"] is None:
        return "-"
    low, high = rate["ci"]
    return f"{rate['value']:.0%} ({rate['hits']}/{rate['total']}, {low:.0%}~{high:.0%})"


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("--tag", required=True)
    gen.add_argument("--split", choices=("tune", "holdout"), default="tune")
    gen.add_argument("--sources", default="")
    gen.add_argument("--series", default="", help="묶음 id 를 쉼표로. 주면 분할·원천을 무시합니다")
    gen.add_argument("--max-series", type=int, default=0)
    gen.add_argument(
        "--max-meetings", type=int, default=0, help="묶음마다 앞에서부터 이만큼만 돌립니다"
    )
    gen.add_argument("--concurrency", type=int, default=3)
    gen.add_argument("--overrides", type=Path, default=None)
    for name in ("judge", "relink", "score"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--run", type=Path, required=True)
    relink = sub.choices["relink"]
    relink.add_argument("--variant", required=True)
    relink.add_argument("--overrides", type=Path, default=None)
    relink.add_argument("--concurrency", type=int, default=3)
    sub.choices["score"].add_argument("--variants", default="product")
    return parser.parse_args()


def main() -> None:
    args = _args()
    if args.command == "score":
        _score(args)
        return
    commands = {"generate": _generate, "judge": _judge, "relink": _relink}
    asyncio.run(commands[args.command](args))


if __name__ == "__main__":
    main()
