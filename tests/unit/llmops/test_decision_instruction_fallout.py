"""결정 지시문이 가르치는 문형이 다른 규칙을 밟는지 봅니다.

APP-372가 `sections.yml`의 지시를 "할 일을 넣지 마라"에서 "정해진 기준과 근거는 남겨라"로
바꿨고, APP-393이 그 섹션의 이름을 실체에 맞춰 `decisions`로 고쳤습니다. 남기라고 한 것이
다른 규칙의 금지 표면과 겹칩니다. 겹치는 자리를 LLM 없이 합성 항목으로 못 박아서, 규칙
하나를 초록으로 만들며 다른 규칙을 깨는 것이 회차를 돌리기 전에 보이게 합니다.

케이스 기대값은 실제 파일에서 읽습니다. 손으로 베끼면 케이스가 바뀌어도 여기가 안 빨개집니다.
"""

import json

from tests.evaluation.analysis.loading import CASE_DIR
from tests.evaluation.analysis.rules import (
    Fields,
    rule_decisions_are_not_todos,
    rule_decisions_present,
    rule_no_banned_in_decisions,
    rule_no_chitchat,
    rule_no_list_markers,
)

GROUNDED = "01JSEG0000000"


def _fields(*decisions: str) -> Fields:
    return {
        "sections": {
            "overview": [{"content": "개요.", "evidence": [GROUNDED]}],
            "action_items": [{"content": "할 일", "evidence": [GROUNDED]}],
            "decisions": [{"content": content, "evidence": [GROUNDED]} for content in decisions],
        },
        "segment_ids": [GROUNDED],
        "segments": {GROUNDED: " ".join(("개요.", "할 일", *decisions))},
    }


def _expect(case: str) -> dict[str, object]:
    path = CASE_DIR / f"{case}.json"
    return dict(json.loads(path.read_text(encoding="utf-8"))["expect"])


_REVERSED = "pricing-decision-reversed"
_COMMERCE = "long-commerce-release"


def test_번복된_결정을_결과_서술형으로_적으면_금지어_규칙이_잡는다() -> None:
    """지시가 "정해진 기준은 남겨라"로 바뀌면서 번복된 안을 결론처럼 적을 표면이 넓어집니다."""
    fields = _fields("연간 전용으로 결정하고 월간을 접었다")

    assert rule_no_banned_in_decisions(fields, _expect(_REVERSED)) is False


def test_번복된_결정은_할_일_규칙이_안_잡는다() -> None:
    """같은 줄을 할 일 규칙은 통과시킵니다. 두 규칙이 서로를 대신하지 못합니다."""
    fields = _fields("연간 전용으로 결정하고 월간을 접었다")

    assert rule_decisions_are_not_todos(fields, _expect(_REVERSED)) is True


def test_요구하는_결정을_당위로_적으면_할_일_규칙이_잡는다() -> None:
    """케이스가 결정에 남기라고 한 롤백을 당위로 쓰면 걸립니다.

    `decisions_must_mention`을 채우는 가장 자연스러운 문형이 이것이라, 지시문이 결과
    서술형을 못 가르치면 두 규칙이 동시에 초록일 수 없습니다.
    """
    fields = _fields("Redis 캐시가 흔들리면 결제 실패율 4%에서 롤백해야 한다는 기준을 정했다")

    assert rule_decisions_are_not_todos(fields, _expect(_COMMERCE)) is False


def test_같은_줄이_결정_규칙은_만족한다() -> None:
    """위 줄이 요구 어휘를 담고 있다는 것을 못 박습니다. 충돌이 어휘 부족이 아니라 문형입니다."""
    fields = _fields("Redis 캐시가 흔들리면 결제 실패율 4%에서 롤백해야 한다는 기준을 정했다")

    assert rule_decisions_present(fields, _expect(_COMMERCE)) is True


def test_markdown_습관이_남으면_목록_규칙이_잡는다() -> None:
    """지시에서 모양을 걷어냈어도 모델이 `- `를 계속 붙일 수 있습니다."""
    fields = _fields("- 결제 실패율 4%를 롤백 기준으로 정했다")

    assert rule_no_list_markers(fields, {}) is False


def test_지시가_가르친_문형은_잡담_금지어를_안_밟는다() -> None:
    """결과 서술형이 길어져도 잡담 규칙이 새로 빨개지지 않는지 봅니다."""
    fields = _fields("결제 실패율 4%를 롤백 기준으로 정했고 근거는 6월 장애 지표다")

    assert rule_no_chitchat(fields, _expect(_COMMERCE)) is True
