import anyio
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum

from heymoa.application.services.limited_single_flight import LimitedSingleFlight
from heymoa.infrastructure.observability.analysis_capacity import AnalysisCapacityObserver


async def test_실제_확보와_포화_판정을_서로_다른_지표로_남깁니다() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    observer = AnalysisCapacityObserver("project", provider.get_meter("test"))
    running = LimitedSingleFlight(1, observer.report_claim)

    async def competing() -> None:
        async with running.claim("second"):
            pass

    try:
        async with running.claim("first"):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(competing)
        async with running.claim("next"):
            pass
        result = reader.get_metrics_data()
        values = {
            tuple((point.attributes or {}).items()): point.value
            for resource in (result.resource_metrics if result else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }
        assert values == {
            (("available", True), ("pool", "project")): 2,
            (("available", False), ("pool", "project")): 1,
        }
    finally:
        provider.shutdown()
