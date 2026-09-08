import logging
from collections.abc import AsyncGenerator, Callable

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingGenerator, MeetingReadiness
from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.application.services.meeting_references import validate_evaluation, validate_relations

__all__ = ["MeetingGeneration"]

logger = logging.getLogger(__name__)


class MeetingGeneration:
    def __init__(
        self,
        readiness: MeetingReadiness,
        generator: MeetingGenerator,
        *,
        result_version_factory: Callable[[], Tsid],
    ) -> None:
        self._readiness = readiness
        self._result_version_factory = result_version_factory
        self._generator = generator

    async def generate(
        self, job: MeetingAnalysisJob
    ) -> AsyncGenerator[
        tuple[AnalysisRegion, RegionSuccess[RelationResult | EvaluationResult] | RegionFailure]
    ]:
        """영역 하나를 끝낼 때마다 반환해 호출자가 다음 생성 전에 보관할 수 있게 합니다."""
        failure = await self._readiness.find_failure(job.inputs)
        for region in AnalysisRegion:
            if region not in job.requested:
                continue
            if failure is not None:
                yield region, failure
            else:
                yield region, await self._generate_region(job, region)

    async def _generate_region(
        self, job: MeetingAnalysisJob, region: AnalysisRegion
    ) -> RegionSuccess[RelationResult | EvaluationResult] | RegionFailure:
        stage = "generation"
        try:
            result = (
                _empty_result(region)
                if not job.inputs.utterances and not job.inputs.analysis_items
                else await self._generator.generate_region(job.inputs, region, job.run_id)
            )
            stage = "validation"
            if region is AnalysisRegion.RELATIONS and isinstance(result, RelationResult):
                result = validate_relations(job.inputs, result)
            elif region is AnalysisRegion.EVALUATION and isinstance(result, EvaluationResult):
                result = validate_evaluation(job.inputs, result)
            else:
                raise ValueError("요청 영역과 생성 결과가 다릅니다")
            return RegionSuccess(self._result_version_factory(), result)
        except MeetingInputTooLargeError:
            return RegionFailure("INPUT_TOO_LARGE", "회의 전체 입력이 처리 한도를 넘었습니다.")
        except TimeoutError:
            return RegionFailure("GENERATION_TIMEOUT", "영역 생성 제한 시간을 넘었습니다.")
        except ValueError as error:
            logger.warning(
                "회의 영역 출력 거절: run_id=%s region=%s stage=%s error_type=INVALID_OUTPUT exception_type=%s",
                job.run_id,
                region.value,
                stage,
                type(error).__name__,
            )
            return RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
        except Exception:
            return RegionFailure("GENERATION_FAILED", "영역을 생성하지 못했습니다.")


def _empty_result(region: AnalysisRegion) -> RelationResult | EvaluationResult:
    if region is AnalysisRegion.RELATIONS:
        return RelationResult((), ())
    return EvaluationResult(
        (),
        "현재 회의 전체",
        "결정의 명확성·할 일의 구체성·남은 논점",
        "정상 빈 회의로 평가할 명제와 전사가 없습니다.",
    )
