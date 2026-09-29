from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum
from sqlalchemy import event

from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.observability.database_pool import DatabasePoolObserver
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies


def test_빌려_간_연결_수는_대여에서_반납을_뺀_값입니다() -> None:
    reader = InMemoryMetricReader()
    observer = DatabasePoolObserver(MeterProvider(metric_readers=[reader]).get_meter("test"))

    observer.report_checkout()
    observer.report_checkout()
    observer.report_checkin()

    data = reader.get_metrics_data()
    assert data is not None
    metric = data.resource_metrics[0].scope_metrics[0].metrics[0]
    assert isinstance(metric.data, Sum)
    assert (metric.name, metric.data.data_points[0].value) == ("heymoa.db.pool.checked_out", 1)


def test_엔진의_대여와_반납에_붙습니다() -> None:
    engine = create_engine(
        "postgresql+psycopg://u:p@localhost:1/db", DatabaseSettings(), load_policies().database
    )
    observer = DatabasePoolObserver()

    observer.watch(engine)

    assert event.contains(engine.sync_engine, "checkout", observer.report_checkout)
    assert event.contains(engine.sync_engine, "checkin", observer.report_checkin)
