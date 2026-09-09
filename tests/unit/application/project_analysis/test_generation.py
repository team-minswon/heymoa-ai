import asyncio
from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import RegionFailure
from heymoa.application.dto.project_analysis.comparison import ProjectComparison, UnresolvedReview
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectPurpose,
)
from heymoa.application.dto.project_analysis.links import CrossProjectLinks
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.project_generation import ProjectGeneration
from tests.unit.application.project_analysis import test_references as references

meeting = references.meeting
snapshot = references.snapshot
inputs = references.inputs


class Ready:
    calls = 0

    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        self.calls += 1
        return None


class Generator:
    def __init__(self, error: BaseException | None = None) -> None:
        self.calls: list[str] = []
        self.error = error

    async def compare(self, inputs: ProjectInput, run_id: Tsid) -> ProjectComparison:
        self.calls.append("comparison")
        if self.error:
            raise self.error
        review = inputs.meeting.review if inputs.meeting else None
        return ProjectComparison(
            (),
            (),
            (),
            unresolved=tuple(
                UnresolvedReview(item.reference, "추가 확인 필요")
                for item in review.items
                if item.included
            )
            if review
            else (),
        )

    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        self.calls.append("summary")
        if self.error:
            raise self.error
        return ProjectSummary((), "원본 기준", "추가 근거 필요")

    async def link(self, inputs: ProjectInput, run_id: Tsid) -> CrossProjectLinks:
        self.calls.append("links")
        if self.error:
            raise self.error
        return CrossProjectLinks((), (), ("근거가 겹치는 항목이 없습니다",))


def job(inputs: ProjectInput) -> ProjectAnalysisJob:
    purpose = (
        ProjectPurpose.COMPARISON
        if inputs.meeting
        else ProjectPurpose.CROSS_PROJECT_LINKS
        if inputs.related
        else ProjectPurpose.CONCEPT_SUMMARY
    )
    return ProjectAnalysisJob(
        ProjectAnalysisRequest(
            Tsid(50), purpose, inputs, CallbackTarget("http://server/callback", None)
        ),
        Tsid(51),
        "input-1",
    )


async def test_요약은_회의_준비와_비교_생성을_실행하지_않습니다(inputs: ProjectInput) -> None:
    ready, generator = Ready(), Generator()
    result = await ProjectGeneration(ready, generator).generate(job(replace(inputs, meeting=None)))
    assert (ready.calls, generator.calls, isinstance(result, ProjectSummary)) == (
        0,
        ["summary"],
        True,
    )


async def test_불완전_승인본을_빈_첫_프로젝트로_판정하지_않습니다(inputs: ProjectInput) -> None:
    ready, generator = Ready(), Generator()
    changed = replace(inputs, project=replace(inputs.project, complete=False))
    result = await ProjectGeneration(ready, generator).generate(job(changed))
    assert (ready.calls, generator.calls, isinstance(result, ProjectFailure) and result.code) == (
        0,
        [],
        "NEW_SOURCE_REQUIRED",
    )


async def test_요약할_원본이_없으면_모델_없이_불가_사유를_보존합니다(inputs: ProjectInput) -> None:
    generator = Generator()
    project = replace(inputs.project, items=(), relations=(), evidence=())
    result = await ProjectGeneration(Ready(), generator).generate(job(ProjectInput(project)))
    assert (
        generator.calls,
        isinstance(result, ProjectSummary) and bool(result.unavailable_reason),
    ) == ([], True)


@pytest.mark.parametrize(
    "error,code",
    [
        (ValueError("private-output"), "INVALID_OUTPUT"),
        (ProjectInputTooLargeError("private-input"), "INPUT_TOO_LARGE"),
        (TimeoutError(), "GENERATION_TIMEOUT"),
        (OSError("private-provider"), "GENERATION_FAILED"),
    ],
)
async def test_비교_실패는_요약을_실행하지_않고_본문을_노출하지_않습니다(
    inputs: ProjectInput, error: Exception, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    generator = Generator(error)
    result = await ProjectGeneration(Ready(), generator).generate(job(inputs))
    assert (
        generator.calls,
        isinstance(result, ProjectFailure) and result.code,
        "private-" in caplog.text,
    ) == (["comparison"], code, False)


async def test_취소를_실패나_성공_결과로_바꾸지_않습니다(inputs: ProjectInput) -> None:
    with pytest.raises(asyncio.CancelledError):
        await ProjectGeneration(Ready(), Generator(asyncio.CancelledError())).generate(job(inputs))


async def test_첫_승인본이_비어_있어도_검토_항목별_판정은_남습니다(inputs: ProjectInput) -> None:
    changed = replace(inputs, project=replace(inputs.project, items=(), relations=(), evidence=()))
    result = await ProjectGeneration(Ready(), Generator()).generate(job(changed))
    assert isinstance(result, ProjectComparison) and len(result.unresolved) == 2


def related(inputs: ProjectInput) -> ProjectInput:
    """다른 프로젝트 하나를 함께 읽는 프로젝트 간 연결 입력입니다."""
    other = replace(inputs.project, project_id=Tsid(77))
    return ProjectInput(inputs.project, None, (other,))


async def test_프로젝트_간_연결은_회의_준비_없이_link_만_부릅니다(inputs: ProjectInput) -> None:
    ready, generator = Ready(), Generator()

    result = await ProjectGeneration(ready, generator).generate(job(related(inputs)))

    assert (ready.calls, generator.calls, isinstance(result, CrossProjectLinks)) == (
        0,
        ["links"],
        True,
    )


async def test_관련_프로젝트_하나가_불완전하면_전체를_성공으로_돌려주지_않습니다(
    inputs: ProjectInput,
) -> None:
    generator = Generator()
    changed = related(inputs)
    changed = replace(changed, related=(replace(changed.related[0], consistent=False),))

    result = await ProjectGeneration(Ready(), generator).generate(job(changed))

    assert (generator.calls, isinstance(result, ProjectFailure) and result.code) == (
        [],
        "NEW_SOURCE_REQUIRED",
    )
