"""제품 회의 분석 호출(luna)을 그대로 돌리며 호출마다 (지시문 키, 렌더 입력, 출력 스키마, 모델 출력)을 jsonl 로 남깁니다.

워크트리에서: uv run python <이 파일> relations <out.jsonl> [series 개수]
             uv run python <이 파일> items <out.jsonl> <dataset 폴더>...
"""
import asyncio, json, sys, time
from pathlib import Path

import contextvars, os
sys.path.insert(0, os.getcwd())
import httpx

from heymoa.infrastructure.agent.analysis import meeting as M

OUT = Path(sys.argv[2])
_orig = M.LangChainMeetingGenerator._generate
_cur: contextvars.ContextVar = contextvars.ContextVar("cur")
_orig_reader = M._output_reader


def _reader(schema, convert, report_usage, *, localized=None):
    read = _orig_reader(schema, convert, report_usage, localized=localized)

    def wrapped(response):
        raw = response.get("raw") if isinstance(response, dict) else None
        rec = _cur.get(None)
        if rec is not None:
            rec.setdefault("attempts", []).append(getattr(raw, "usage_metadata", None))
        return read(response)
    return wrapped


M._output_reader = _reader


async def _generate(self, rendered, spec, schema, region, run_id, call, convert):
    rec = {"call": call, "prompt": spec.prompt, "model": spec.model, "effort": str(spec.effort),
           "rendered": rendered, "schema": schema.model_json_schema(), "schema_name": schema.__name__}

    def wrapped(output):
        rec["output"] = output.model_dump()
        return convert(output)

    t = time.time()
    _cur.set(rec)
    try:
        return await _orig(self, rendered, spec, schema, region, run_id, call, wrapped)
    except Exception as e:
        rec["error"] = repr(e)[:300]
        raise
    finally:
        rec["s"] = time.time() - t
        with OUT.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


M.LangChainMeetingGenerator._generate = _generate


async def relations(n: int) -> None:
    from benchmarks.meeting_links import product as P
    from benchmarks.meeting.cases import MeetingCase
    from benchmarks.meeting.run import analyze_meeting
    from benchmarks.meeting_links.data import EXPERIMENT_HOME, _load_json
    from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
    from heymoa.infrastructure.config.settings import LlmSettings
    from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
    from heymoa.infrastructure.llm.prompts import StaticPrompts
    from heymoa.infrastructure.llm.registry import ModelRegistry
    from heymoa.infrastructure.policies.loading import load_policies

    series = [s for folder in ("series-ops", "series") for s in _load_json(EXPERIMENT_HOME / folder)]
    # 원천을 고르게 섞습니다: 원천마다 돌아가며 하나씩
    by: dict = {}
    for s in series: by.setdefault(s.source, []).append(s)
    mixed = []
    while any(by.values()):
        for k in list(by):
            if by[k]: mixed.append(by[k].pop(0))
    series = mixed[:n]
    print("series", [s.id for s in series], flush=True)
    policies = load_policies(); settings = LlmSettings()
    async with httpx.AsyncClient(timeout=policies.gateway.request_timeout_seconds) as client:
        models = ModelRegistry(settings.api_key.get_secret_value(), settings.base_url,
                               timeout_seconds=policies.gateway.request_timeout_seconds,
                               providers=policies.gateway.allowed_providers, http_client=client)
        emb = policies.gateway.embedding
        embedder = GatewayTextEmbedder(build_embeddings(emb, settings.api_key.get_secret_value(), settings.base_url,
                                                        emb.providers or policies.gateway.allowed_providers,
                                                        http_async_client=client))
        prompts = StaticPrompts(policies.prompt_fallbacks)

        async def run(inputs):
            return await analyze_meeting(MeetingCase(inputs, None), frozenset({AnalysisRegion.RELATIONS}),
                                         policies=policies, models=models, prompts=prompts, embedder=embedder)

        gate = asyncio.Semaphore(3)
        res = await asyncio.gather(*(P._link_series(s, run, gate) for s in series))
    rows = [r for got, _ in res for r in got]; errs = [e for _, got in res for e in got]
    Path(str(OUT) + ".links.json").write_text(json.dumps({"rows": rows, "errors": errs}, ensure_ascii=False))
    print("links", len(rows), "errors", len(errs), flush=True)


async def items(folders: list[str]) -> None:
    from benchmarks.meeting.cases import load_cases
    from benchmarks.meeting.run import analyze_meeting
    from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
    from heymoa.infrastructure.config.settings import LlmSettings
    from heymoa.infrastructure.llm.prompts import StaticPrompts
    from heymoa.infrastructure.llm.registry import ModelRegistry
    from heymoa.infrastructure.policies.loading import load_policies

    policies = load_policies(); settings = LlmSettings()
    async with httpx.AsyncClient(timeout=policies.gateway.request_timeout_seconds) as client:
        models = ModelRegistry(settings.api_key.get_secret_value(), settings.base_url,
                               timeout_seconds=policies.gateway.request_timeout_seconds,
                               providers=policies.gateway.allowed_providers, http_client=client)
        prompts = StaticPrompts(policies.prompt_fallbacks)
        gate = asyncio.Semaphore(4)

        async def one(cid, case):
            async with gate:
                try:
                    await analyze_meeting(case, frozenset({AnalysisRegion.ITEM_ENRICHMENT}),
                                          policies=policies, models=models, prompts=prompts)
                except Exception as e:
                    print(cid, repr(e)[:200], flush=True)

        if folders == ["series"]:  # 회의 간 연결 묶음 회의(화자 이름 있음)를 제품 입력으로
            from benchmarks.meeting.cases import MeetingCase
            from benchmarks.meeting_links import product as P
            from benchmarks.meeting_links.data import EXPERIMENT_HOME, _load_json
            ms = [m for s in _load_json(EXPERIMENT_HOME / "series") for m in s.meetings
                  if sum(p.kind == "ACTION_ITEM" for p in m.inputs.proposals) >= 2]
            cases = [(m.inputs.meeting_id, MeetingCase(P._input(m, []), None)) for m in ms[::3][:70]]
        else:
            cases = [(f"{Path(d).name}/{k}", c) for d in folders for k, c in load_cases(Path(d)).items()]
        print("cases", len(cases), flush=True)
        await asyncio.gather(*(one(k, c) for k, c in cases))


if __name__ == "__main__":
    if sys.argv[1] == "module":
        import runpy
        sys.argv = [sys.argv[3], *sys.argv[4:]]
        runpy.run_module(sys.argv[0], run_name="__main__")
    elif sys.argv[1] == "relations":
        asyncio.run(relations(int(sys.argv[3]) if len(sys.argv) > 3 else 20))
    else:
        asyncio.run(items(sys.argv[3:]))
