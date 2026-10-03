"""팬아웃된 같은 이름 노드는 합이 아니라 첫 시작부터 마지막 끝까지를 단계 시간으로 봅니다."""

from heymoa.infrastructure.observability.step_timing import stage_seconds


def test_같은_이름의_구간은_겹친_벽시계_시간으로_줄입니다() -> None:
    spans = [("plan", 0.0, 1.0), ("link", 1.0, 4.0), ("link", 1.5, 3.0), ("assemble", 4.0, 4.5)]
    assert stage_seconds(spans) == {"plan": 1.0, "link": 3.0, "assemble": 0.5}
