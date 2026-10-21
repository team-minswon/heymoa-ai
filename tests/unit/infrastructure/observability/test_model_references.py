"""없는 번호로 버린 답을 호출 지점별로 셉니다. 계열은 첫 사건 전에 0 으로 있어야 합니다."""

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, NumberDataPoint

from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver


def _points(reader: InMemoryMetricReader) -> dict[str, float]:
    data = reader.get_metrics_data()
    assert data is not None
    return {
        str(point.attributes["call"]): point.value
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if metric.name == "heymoa.model.unknown_reference"
        for point in metric.data.data_points
        if isinstance(point, NumberDataPoint) and point.attributes
    }


def _observer() -> tuple[UnknownReferenceObserver, InMemoryMetricReader]:
    reader = InMemoryMetricReader()
    meter = MeterProvider(metric_readers=[reader]).get_meter(__name__)
    return UnknownReferenceObserver(meter), reader


def test_등록한_호출_지점은_사건_전에_0으로_있다() -> None:
    observer, reader = _observer()
    observer.register_call("live-agenda")
    assert _points(reader) == {"live-agenda": 0}


def test_버린_답마다_그_호출_지점만_오른다() -> None:
    observer, reader = _observer()
    observer.register_call("live-agenda")
    observer.register_call("live-relate")
    observer.report_unknown("live-relate")
    observer.report_unknown("live-relate")
    assert _points(reader) == {"live-agenda": 0, "live-relate": 2}
