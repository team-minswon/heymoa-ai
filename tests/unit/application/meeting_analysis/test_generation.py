import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_generation import MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus


class Progress:
    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        return AnalysisProgress(
            LiveProgress(note_id, 4, 4),
            (AnalysisAttempt(Tsid(300), note_id, 1, 4, AttemptStatus.PROCESSED),),
        )


class Generator:
    def __init__(self, failed: AnalysisRegion | None = None, error: BaseException | None = None):
        self.failed = failed
        self.error = error or RuntimeError("provider failure")
        self.calls: list[AnalysisRegion] = []

    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        self.calls.append(region)
        if region is self.failed:
            raise self.error
        if region is AnalysisRegion.RELATIONS:
            return RelationDrafts((), ())
        return EvaluationResult((), "현재 회의", "근거의 충분성", "근거 부족")


@pytest.fixture
def job(meeting: MeetingInput) -> MeetingAnalysisJob:
    return MeetingAnalysisJob(
        Tsid(400),
        Tsid(401),
        meeting,
        "fixture-v1",
        frozenset(AnalysisRegion),
        CallbackTarget("http://server/callback", None),
    )


@pytest.mark.parametrize("failed", list(AnalysisRegion))
async def test_한_영역이_실패해도_다른_결과는_성공으로_남습니다(
    job: MeetingAnalysisJob, failed: AnalysisRegion
) -> None:
    generator = Generator(failed)
    results = dict(
        [
            item
            async for item in MeetingGeneration(
                MeetingReadinessCheck(Progress()), generator, result_version_factory=_versions()
            ).generate(job)
        ]
    )
    assert {region: isinstance(result, RegionFailure) for region, result in results.items()} == {
        region: region is failed for region in AnalysisRegion
    }


@pytest.mark.parametrize("change", ["old_apply", "speaker_source", "incomplete"])
async def test_준비_실패는_모델을_호출하지_않습니다(job: MeetingAnalysisJob, change: str) -> None:
    read = job.inputs.read
    changed = {
        "old_apply": replace(
            read, applies=(replace(read.applies[0], status=ApplyStatus.PARTIAL_RECORDED),)
        ),
        "speaker_source": replace(read, speaker_source_revision=None),
        "incomplete": replace(read, complete=False),
    }[change]
    generator = Generator()
    results = [
        item
        async for item in MeetingGeneration(
            MeetingReadinessCheck(Progress()), generator, result_version_factory=_versions()
        ).generate(replace(job, inputs=replace(job.inputs, read=changed)))
    ]
    assert (generator.calls, all(isinstance(result, RegionFailure) for _, result in results)) == (
        [],
        True,
    )


async def test_평가만_요청하면_관계를_다시_생성하지_않습니다(job: MeetingAnalysisJob) -> None:
    generator = Generator()
    results = [
        item
        async for item in MeetingGeneration(
            MeetingReadinessCheck(Progress()), generator, result_version_factory=_versions()
        ).generate(replace(job, requested=frozenset({AnalysisRegion.EVALUATION})))
    ]
    assert (generator.calls, [region for region, _ in results]) == (
        [AnalysisRegion.EVALUATION],
        [AnalysisRegion.EVALUATION],
    )


async def test_첫_결과를_보관할_기회가_다음_모델_호출보다_먼저입니다(
    job: MeetingAnalysisJob,
) -> None:
    generator = Generator()
    stream = MeetingGeneration(
        MeetingReadinessCheck(Progress()), generator, result_version_factory=_versions()
    ).generate(job)
    try:
        region, result = await anext(stream)
        assert (region, isinstance(result, RegionSuccess), generator.calls) == (
            AnalysisRegion.RELATIONS,
            True,
            [AnalysisRegion.RELATIONS],
        )
    finally:
        await stream.aclose()


async def test_취소는_다음_영역을_실행하지_않습니다(job: MeetingAnalysisJob) -> None:
    generator = Generator(AnalysisRegion.RELATIONS, asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        _ = [
            item
            async for item in MeetingGeneration(
                MeetingReadinessCheck(Progress()), generator, result_version_factory=_versions()
            ).generate(job)
        ]
    assert generator.calls == [AnalysisRegion.RELATIONS]


async def test_정상_빈_회의는_모델_없이_관계_없음과_평가_불가입니다(
    job: MeetingAnalysisJob,
) -> None:
    class EmptyProgress:
        async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
            return AnalysisProgress(None, ())

    generator = Generator()
    empty = replace(
        job.inputs,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(job.inputs.read, boundary_sequence=0, applies=()),
    )
    results = dict(
        [
            item
            async for item in MeetingGeneration(
                MeetingReadinessCheck(EmptyProgress()),
                generator,
                result_version_factory=_versions(),
            ).generate(replace(job, inputs=empty))
        ]
    )
    relations, evaluation = results[AnalysisRegion.RELATIONS], results[AnalysisRegion.EVALUATION]
    assert (
        generator.calls,
        isinstance(relations, RegionSuccess) and relations.result == RelationResult((), ()),
        isinstance(evaluation, RegionSuccess)
        and isinstance(evaluation.result, EvaluationResult)
        and bool(evaluation.result.unavailable_reason),
    ) == ([], True, True)


def _versions() -> Callable[[], Tsid]:
    return iter((Tsid(500), Tsid(501))).__next__


async def test_준비_판정과_결과_버전은_주입한_구현을_사용합니다(job: MeetingAnalysisJob) -> None:
    class Ready:
        async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
            return None

    results = [
        outcome
        async for outcome in MeetingGeneration(
            Ready(), Generator(), result_version_factory=_versions()
        ).generate(job)
    ]
    assert [result.version for _, result in results if isinstance(result, RegionSuccess)] == [
        Tsid(500),
        Tsid(501),
    ]


@pytest.mark.parametrize("stage", ["generation", "validation"])
async def test_출력_거절은_단계를_남기고_응답_본문은_로그에_싣지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    class InvalidGenerator(Generator):
        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
            if region is AnalysisRegion.RELATIONS:
                if stage == "generation":
                    raise ValueError("private-model-response")
                return EvaluationResult((), "private-model-response", "기준", "근거 부족")
            return await super().generate_region(inputs, region, run_id)

    results = dict(
        [
            item
            async for item in MeetingGeneration(
                MeetingReadinessCheck(Progress()),
                InvalidGenerator(),
                result_version_factory=_versions(),
            ).generate(job)
        ]
    )
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionFailure)
    assert isinstance(results[AnalysisRegion.EVALUATION], RegionSuccess)
    assert f"run_id={job.run_id} region=RELATIONS stage={stage}" in caplog.text
    assert "error_type=INVALID_OUTPUT exception_type=ValueError" in caplog.text
    assert "private-model-response" not in caplog.text
