"""제한 재시도의 백오프 규칙입니다."""

from heymoa.application.policies.retry import RetryPolicy

POLICY = RetryPolicy(max_attempts=5, initial_backoff_seconds=0.5, max_backoff_seconds=3.0)


def test_백오프는_두_배씩_늘고_상한에서_멈춥니다() -> None:
    assert [POLICY.delay(attempt) for attempt in range(1, 6)] == [0.5, 1.0, 2.0, 3.0, 3.0]
