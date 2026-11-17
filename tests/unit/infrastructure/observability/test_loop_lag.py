"""루프 지연 보고를 지표로 바꾸는 observer 입니다."""

from typing import cast

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import HistogramDataPoint, InMemoryMetricReader

from heymoa.infrastructure.observability.process.loop_lag import LoopLagObserver


def test_막힌_시간을_밀리초로_남깁니다() -> None:
    reader = InMemoryMetricReader()
    LoopLagObserver(MeterProvider(metric_readers=[reader]).get_meter("t")).report_lag(0.3)
    data = reader.get_metrics_data()
    assert data is not None
    point = cast(
        HistogramDataPoint, data.resource_metrics[0].scope_metrics[0].metrics[0].data.data_points[0]
    )
    assert point.sum == pytest.approx(300)
