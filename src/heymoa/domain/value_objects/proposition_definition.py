"""HeyMoa가 새로 생성하는 명제 종류의 의미 정본입니다."""

from dataclasses import dataclass

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["CREATED_PROPOSITION_KINDS", "PropositionDefinition", "proposition_definition"]


@dataclass(frozen=True, slots=True)
class PropositionDefinition:
    """한 명제 종류의 제품 역할과 판정 경계를 함께 보존합니다."""

    kind: ProposalKind
    product_role: str
    required_meaning: str
    exclusions: tuple[str, ...]
    normalization: str
    positive: str
    hard_negative: str


CREATED_PROPOSITION_KINDS = (
    ProposalKind.DECISION,
    ProposalKind.ACTION_ITEM,
    ProposalKind.ISSUE,
    ProposalKind.STATUS_REPORT,
    ProposalKind.INSIGHT,
)

_DEFINITIONS = {
    ProposalKind.DECISION: PropositionDefinition(
        kind=ProposalKind.DECISION,
        product_role="현재 유효한 선택과 변경 이력을 유지합니다.",
        required_meaning="팀이나 권한 있는 참여자가 범위와 조건 안에서 선택·규칙·값을 실제로 채택했고 그 채택 근거가 완결됐습니다.",
        exclusions=("제안", "선호", "비교 후보", "외부 사례", "검토 중인 가정"),
        normalization="채택한 주체·대상·값·조건을 직접 근거가 지지하는 범위에서 선언문으로 씁니다.",
        positive="‘점진 배포를 제안합니다’ 뒤 권한 있는 참여자가 ‘그 안으로 하죠’라고 수락하면 두 발화를 근거로 채택된 운영 결정을 남깁니다.",
        hard_negative="‘점진 배포도 검토해 봅시다’는 후보일 뿐이므로 결정으로 만들지 않습니다.",
    ),
    ProposalKind.ACTION_ITEM: PropositionDefinition(
        kind=ProposalKind.ACTION_ITEM,
        product_role="후속 실행과 책임을 추적합니다.",
        required_meaning="담당 주체·행동·대상을 확인할 수 있는 미래 행동을 실제로 약속했거나 할당했고 담당자가 수락했습니다.",
        exclusions=("일반적 필요", "미수락 요청", "가능성", "검토 제안", "설명용 예시"),
        normalization="담당 주체·행동·대상과 발화가 확정한 기한·조건만 보존합니다.",
        positive="‘제가 배포 점검표를 금요일까지 작성하겠습니다’는 실행 약속입니다.",
        hard_negative="‘배포 점검표가 필요합니다’는 필요 진술이며 실행 약속이 아닙니다.",
    ),
    ProposalKind.ISSUE: PropositionDefinition(
        kind=ProposalKind.ISSUE,
        product_role="다음 회의까지 이어질 미해결 상태를 유지합니다.",
        required_meaning="회의가 추적 대상으로 받아들인 현재의 격차·충돌·장애가 있고 해결·결정·행동·검증이 필요합니다.",
        exclusions=("질문 행위 자체", "막연한 우려", "미발생 위험", "근거 없는 추측"),
        normalization="현재 문제의 대상·격차·영향을 쓰며 근거가 없는 시점이나 해결책을 보충하지 않습니다.",
        positive="‘왜 실패했죠?’라는 질문 뒤 배포 실패가 확인되고 원인 검증을 이어가기로 하면 질문이 아니라 지속되는 실패 상태를 남깁니다. 별도 기한이 없어도 이슈입니다.",
        hard_negative="‘미처리 항목이 생길 수도 있다’는 미발생 위험이므로 이슈가 아닙니다.",
    ),
    ProposalKind.STATUS_REPORT: PropositionDefinition(
        kind=ProposalKind.STATUS_REPORT,
        product_role="낡은 프로젝트 상태를 현재 관찰로 갱신합니다.",
        required_meaning="기존 항목의 진행·완료·실패·변화를 근거 시점에 관찰해 보고했습니다.",
        exclusions=("계획", "예측", "일반 사실", "확인되지 않은 완료", "미채택 목표"),
        normalization="관찰된 대상·상태·수치·근거 시점을 보존하고 계획이나 후속 결정을 섞지 않습니다.",
        positive="관찰된 완료율 보고는 후속 결정이나 행동이 없어도 현재 이해를 바꾸면 상태 보고입니다.",
        hard_negative="‘완료율을 올릴 예정입니다’는 계획이며 상태 보고가 아닙니다.",
    ),
    ProposalKind.INSIGHT: PropositionDefinition(
        kind=ProposalKind.INSIGHT,
        product_role="이후 판단에 재사용할 이유와 제약을 보존합니다.",
        required_meaning="관찰·비교 근거가 있는 해석·인과·제약이며 후속 판단에 영향을 줍니다.",
        exclusions=("개인 의견", "일반 상식", "미검증 추측", "설명용 예시", "나머지 종류의 대체"),
        normalization="관찰 근거와 그로부터 도출된 원인·제약·판단 기준의 범위를 함께 씁니다.",
        positive="측정 비교로 캐시 미적용 구간이 병목임을 확인했다면 판단 근거로 남깁니다.",
        hard_negative="‘캐시가 원래 빠르다’는 일반 지식이며 이 회의의 통찰이 아닙니다.",
    ),
}


def proposition_definition(kind: ProposalKind) -> PropositionDefinition:
    """새 생성이 허용된 종류의 정의만 반환합니다."""
    try:
        return _DEFINITIONS[kind]
    except KeyError as error:
        raise ValueError(f"새 명제로 생성하지 않는 종류입니다: {kind.value}") from error
