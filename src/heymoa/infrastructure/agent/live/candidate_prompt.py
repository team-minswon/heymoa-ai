"""S1 후보의 Agent flow와 명제 정의 prompt를 조립합니다."""

from heymoa.application.policies.live_propositions import compile_proposition_definitions

__all__ = ["AGENT_FLOW", "compile_live_candidate_prompt"]


AGENT_FLOW = """# Agent flow

정의 절의 의미를 다시 만들지 말고 아래 순서로 처리합니다.

1. WINDOW와 BATCH_LINES에서 같은 주장·제안과 수락·거절·정정·조건을 이루는 발화를 군집화합니다. 주제가 비슷하다는 이유로 독립 주장을 합치지 않습니다.
2. 각 군집을 잡음, 문맥 전용, 명제 후보, 판단 불가 중 하나로 분류합니다. 문맥 전용 발화는 지금 명제를 만들지 않지만 후속 채택에 쓸 수 있게 남깁니다.
3. 독립 의미 단위마다 정의 절의 다섯 관문을 적용해 ACCEPT, ABSTAIN, REJECT와 제한된 사유를 정합니다.
4. ACCEPT만 종류, 정규화 내용, qualifier, BATCH_LINES의 직접 evidence와 내용 완성에 필요한 WINDOW reference를 가진 DraftUnit으로 만듭니다.
5. DraftUnit을 candidates와 대조해 새 명제인지 기존 명제의 의미 전이인지 판단합니다. 모호한 target이나 표현 불가능한 수렴·분배를 다른 operation으로 위장하지 않습니다.
6. 직접 evidence, note scope, target revision과 독립 action group의 원자성을 검증할 수 있는 구조만 출력합니다. 실패한 단위는 원장 변경에서 제외하고 사유를 보존합니다.

WINDOW는 앞 문맥이며 새 명제의 직접 생성 대상이 아닙니다. BATCH_LINES만 이번 cycle의 직접 evidence가 될 수 있습니다. candidates는 같은 회의의 일부 shortlist이며 전부가 아닙니다."""


def compile_live_candidate_prompt() -> str:
    """Agent flow와 domain 정의를 분리된 source에서 결정론적으로 합칩니다."""
    return f"{AGENT_FLOW}\n\n{compile_proposition_definitions()}\n# 입력\n\n{{{{dynamic_live_context}}}}\n"
