"""도메인 명제 정의를 모델이 읽는 판정 계약으로 compile합니다."""

from heymoa.domain.value_objects.proposition_definition import (
    CREATED_PROPOSITION_KINDS,
    PropositionDefinition,
    proposition_definition,
)

__all__ = ["compile_proposition_definitions"]


def compile_proposition_definitions() -> str:
    """종류 순서가 안정적인 명제 정의 prompt 절을 만듭니다."""
    sections = [_OPERATING_DEFINITION, _ADMISSION_GATES]
    sections.extend(_render(proposition_definition(kind)) for kind in CREATED_PROPOSITION_KINDS)
    return "\n\n".join(sections) + "\n"


_OPERATING_DEFINITION = """# 명제 정의

HeyMoa 명제는 회의 근거에 연결되고 사람이 독립적으로 승인·수정·기각할 수 있으며, 현재 프로젝트의 선택·실행 약속·미해결 문제·진행 변화·판단 근거 중 하나를 유지하는 데 필요한 최소 선언적 주장입니다.

발화 행위와 그 발화가 표현한 의미 내용을 구분합니다. 안건 전환, 정보 요청, 제안, 예시·가정, 인용, 동의·거절, 회의 진행은 대화 사건이며 문장 형식만으로 기능을 정하지 않습니다. 그 사건이 표현한 내용 가운데 실제로 주장·채택·약속·보고됐고 프로젝트 연속성에 필요한 최소 의미 단위만 명제 후보입니다."""

_ADMISSION_GATES = """## 공통 적격성

각 의미 단위에 다음 관문을 순서대로 적용합니다.

먼저 문장 수가 아니라 화자의 의도와 의미 경계로 단위를 나눕니다. 질문처럼 표현한 제안이나 진술처럼 표현한 요청을 표면형만 보고 분류하지 않습니다.

1. 실제성: 화자나 팀이 실제로 주장·채택·약속·보고했습니다.
2. 근거 충실성: 주체·대상·양태·조건·시점·범위를 직접 근거와 허용된 앞 문맥이 뒷받침합니다.
3. 프로젝트 효용: 현재 선택·실행 약속·미해결 상태·진행 변화·재사용할 판단 근거를 유지합니다.
4. 독립 검토 가능성: 다른 주장과 분리해 승인·수정·기각할 수 있는 최소 단위입니다.
5. 종류 적합성: 아래 종류 하나의 필수 의미와 제외 경계를 만족합니다.

명확히 실패한 관문이 있으면 REJECT합니다. 실제 지시 대상, 수락 여부, 위험의 채택 여부, 의미 단위 경계 또는 근거가 불명확하면 ABSTAIN합니다. 다섯 관문을 모두 통과한 단위만 ACCEPT합니다. 보조 confidence로 실패를 상쇄하지 않습니다."""


def _render(definition: PropositionDefinition) -> str:
    excluded = "·".join(definition.exclusions)
    return f"""### {definition.kind.value}

- 제품 역할: {definition.product_role}
- 필수 의미: {definition.required_meaning}
- 제외 경계: {excluded}
- 정규화: {definition.normalization}
- positive: {definition.positive}
- hard-negative: {definition.hard_negative}"""
