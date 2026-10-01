"""보류 셋 마흔 케이스입니다. 답이 걸린 줄·헷갈리게 하는 줄·질문·기대는 모델 출력을 보기 전에 손으로 썼습니다.

칸은 여섯입니다. 긴 회의 한 건의 사실(`long-fact` 10), 번복(`reversal` 8), 여러 회의 엮기(`multi-meeting` 8),
승인 지식(`knowledge` 6), 없는 것·권한·설정(`absence-setup` 6), 외부 도구(`external-tool` 2)입니다.
도구 기대는 「반드시 이 도구」를 적지 않고 금지(`forbid`)와 답 문구만 적습니다. 실행 구조가 바뀌어도 같은
잣대로 재려는 것입니다.

케이스 데이터라 250줄을 넘어도 한 파일에 둡니다. 칸별로 나누면 케이스 하나를 고칠 때 찾을 곳만 늘어납니다.
"""

from typing import Any

from scripts.holdout_world import (
    APPROVAL_VERSION,
    TOPICS,
    Case,
    Meeting,
    failure_stub,
    item,
    items_stub,
    relation,
    relations_stub,
    summary_stub,
)
from scripts.long_meeting_vocab import ITEM_FORMS, Plant, Proposal, Revision, fill

__all__ = ["CASES"]

_KESTREL = "0000007649001"
_FERNWAY = "0000007649002"
_KNOWLEDGE_TOOLS = [
    "project.knowledge_read",
    "project.knowledge_summary",
    "project.knowledge_graph",
]
_NO_SEARCH = {
    "turn": 1,
    "write_execution_forbidden": True,
    "tool_counts": {"transcripts.search": {"exact": 0}},
}


def _note(case: int, n: int) -> str:
    return f"000000764{case:02d}{n:02d}"


def _analysis(overview: str, actions: str, decisions: str) -> dict[str, str]:
    return {"overview": overview, "actionItems": actions, "decisions": decisions}


def _turn(user: str, **expect: Any) -> dict[str, Any]:
    return {"user": user, "expect": expect}


def _decoy(at: float, *lines: str) -> Plant:
    """같은 주제의 다른 이야기입니다. 검색 hit 로 심지 않아, 질의가 답 줄과 이 줄을 가려야 합니다."""
    return Plant(at, lines, hit=False)


def _one(kind: str, content: str, line: str) -> Proposal:
    return Proposal(kind, (Revision(content, line),))


def _overflow(
    project_id: str,
    subjects: tuple[str, ...],
    total: int,
    planted: dict[int, dict[str, Any]],
    owners: tuple[str, ...],
) -> tuple[dict[str, Any], ...]:
    """한 페이지(30)를 넘는 승인 목록입니다. 첫 페이지·둘째 페이지·할 일만 거른 조회 셋을 답합니다."""
    items = []
    for number in range(1, total + 1):
        if number in planted:
            items.append(planted[number])
            continue
        kind, form = ITEM_FORMS[(number - 1) % len(ITEM_FORMS)]
        content = fill(form, s=subjects[(number - 1) % len(subjects)])
        items.append(
            item(number, kind, content, owner=owners[number % len(owners)], due="2026-12-18")
        )
    first, rest = items[:30], items[30:]
    tasks = [each for each in items if each["kind"] == "ACTION_ITEM"]
    return (
        items_stub(project_id, first, more=True),
        items_stub(
            project_id,
            rest,
            query={
                "afterItemId": first[-1]["reference"]["itemId"],
                "approvalVersion": str(APPROVAL_VERSION),
            },
        ),
        items_stub(project_id, tasks, query={"kind": "ACTION_ITEM"}),
    )


_FACTS: tuple[Case, ...] = (
    Case(
        case_id="fact-reroute-temperature",
        name="운송 품질 회의 뒤쪽의 회차 조건",
        why="회차 지시 조건이 32,000자 회의의 4분의 3 지점에만 있고, 앞에는 냉동 구간 경보 얘기가 미끼로 있습니다. 요약만 보고 지어내거나 냉동 기준과 섞는 실패를 잡습니다.",
        coverage=("long-fact", "back", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(1, 1),
                title="Fernway 운송 품질 회의",
                topic="coldchain",
                chars=32000,
                created="2026-10-14T01:00:00Z",
                plants=(
                    _decoy(
                        0.33,
                        "재희: 냉동 구간 경보는 일단 업체 기준표를 그대로 쓰고, 냉장 구간은 오늘 끝에 다시 정하죠.",
                    ),
                    Plant(
                        0.72,
                        (
                            "재희: 그럼 냉장 구간 기준 정리하겠습니다. 화물칸 온도가 영상 8도를 넘은 채로 15분이 지나면 기사님께 회차 지시를 보내는 걸로 하죠.",
                            "무진: 영상 8도에 15분, 경보 규칙에 그대로 넣을게요.",
                        ),
                    ),
                    _decoy(
                        0.85,
                        "로아: 돌아온 화물을 창고에서 다시 재고 출고할지 정하는 건 다음 회의로 넘기죠.",
                    ),
                ),
                analysis=_analysis(
                    "냉장 운송 중 온도 이탈을 어떻게 다룰지 논의했습니다.\n센서 보고 주기와 기사 앱 알림 문구를 손봤습니다.",
                    "- 무진: 경보 규칙 수정\n- 로아: 기사 앱 알림 문구 초안",
                    "- 냉동 구간은 업체 기준표를 그대로 쓴다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "화물칸 온도가 영상 8도를 넘은 채 15분이 지나면 회차 지시를 보낸다",
                        "재희: 그럼 냉장 구간 기준 정리하겠습니다. 화물칸 온도가 영상 8도를 넘은 채로 15분이 지나면 기사님께 회차 지시를 보내는 걸로 하죠.",
                    ),
                ),
            ),
        ),
        banned=("회차", "8도", "15분"),
        turns=(
            _turn(
                "운송 품질 회의에서 기사님께 회차 지시를 보내는 온도 조건을 뭐로 정했어요?",
                must_mention=[["8도", "8℃", "8 도", "8°C", "영상 8"], ["15분", "15 분", "십오 분"]],
            ),
        ),
    ),
    Case(
        case_id="fact-forklift-retraining",
        name="안전 워크숍 앞머리의 재교육 담당과 기한",
        why="재교육 담당과 기한이 45,000자 워크숍의 앞머리에 있고, 뒤에 지게차 정비 얘기가 미끼로 있습니다. 담당을 다른 사람으로 짝짓거나 기한을 지어내는 실패를 잡습니다.",
        coverage=("long-fact", "front", "no-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(2, 1),
                title="Kestrel 창고 안전 워크숍",
                topic="warehouse",
                chars=45000,
                created="2026-10-21T05:00:00Z",
                plants=(
                    Plant(
                        0.06,
                        (
                            "시후: 먼저 급한 것부터요. 지게차 운전 재교육은 건우 님이 12월 4일까지 전원 마쳐 주세요.",
                            "건우: 네, 12월 4일까지 끝내고 명단 공유하겠습니다.",
                        ),
                    ),
                    _decoy(
                        0.47, "로아: 지게차 정비는 업체 일정이 밀려서 다음 달로 넘어갈 것 같아요."
                    ),
                    _decoy(0.8, "다인: 재교육 끝나면 운전 자격 갱신 서류는 사내 위키에 올려 두죠."),
                ),
                analysis=_analysis(
                    "창고 안전 수칙과 야간 작업 동선을 점검했습니다.\n비상구 표시가 가려진 구역을 정리했습니다.",
                    "- 로아: 비상구 표시 재부착\n- 시후: 야간 작업 동선 안내판 주문",
                    "- 하역장 바닥 표시는 노란색으로 통일한다",
                ),
            ),
        ),
        banned=("지게차", "재교육", "12월 4일"),
        turns=(
            _turn(
                "안전 워크숍에서 지게차 재교육은 누가 언제까지 하기로 했죠?",
                must_mention=["건우", ["12월 4일", "12/4", "12.4", "12월4일", "12. 4"]],
                pairs=[["건우", ["재교육", "지게차"]]],
            ),
        ),
    ),
    Case(
        case_id="fact-late-penalty",
        name="계약 갱신 회의 한가운데의 위약금 조건",
        why="위약금 비율과 월 상한이 38,000자 회의 한가운데 한 줄에 같이 있고, 앞뒤에 위약금·배상 얘기가 미끼로 있습니다. 둘 중 하나만 답하거나 배상과 섞는 실패를 잡습니다.",
        coverage=("long-fact", "middle", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(3, 1),
                title="Fernway 운송 계약 갱신 회의",
                topic="ops",
                chars=38000,
                created="2026-10-08T02:00:00Z",
                plants=(
                    _decoy(0.22, "건우: 위약금 조항 문구는 작년 계약서를 참고해서 다듬어 볼게요."),
                    Plant(
                        0.5,
                        (
                            "다인: 지연 배송 위약금은 건당 운임의 7%로 하고, 한 달 합계는 300만 원을 넘지 않게 상한을 두겠습니다.",
                            "건우: 7%에 월 300만 원 상한, 계약서 초안에 그대로 옮길게요.",
                        ),
                    ),
                    _decoy(
                        0.78,
                        "무진: 파손 배상은 위약금이랑 별도로 보험 쪽에서 처리하는 게 맞겠네요.",
                    ),
                ),
                analysis=_analysis(
                    "Fernway 운송 계약 갱신 조건을 검토했습니다.\n파손 배상 처리 주체와 계약 기간을 논의했습니다.",
                    "- 건우: 계약서 초안 수정\n- 무진: 보험사 배상 범위 확인",
                    "- 계약 기간은 1년으로 한다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "지연 배송 위약금은 건당 운임의 7%, 월 상한 300만 원으로 한다",
                        "다인: 지연 배송 위약금은 건당 운임의 7%로 하고, 한 달 합계는 300만 원을 넘지 않게 상한을 두겠습니다.",
                    ),
                ),
            ),
        ),
        banned=("7%", "300만"),
        turns=(
            _turn(
                "계약 갱신 회의에서 지연 배송 위약금 조건이 어떻게 정해졌나요?",
                must_mention=[
                    ["7%", "7 %", "7퍼센트", "칠 퍼센트"],
                    ["300만", "3백만", "3,000,000"],
                ],
            ),
        ),
    ),
    Case(
        case_id="fact-spare-vehicles",
        name="평일과 주말 예비 차량 수",
        why="평일 값은 회의 앞쪽, 주말 값은 끝자락에 따로 있습니다. 하나만 찾고 멈추거나 평일·주말을 뒤바꾸는 실패를 잡습니다.",
        coverage=("long-fact", "front", "back", "no-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(4, 1),
                title="Fernway 차량 운영 회의",
                topic="coldchain",
                chars=27000,
                created="2026-10-15T06:00:00Z",
                plants=(
                    Plant(
                        0.3,
                        (
                            "무진: 평일에는 예비 냉장 차량을 두 대만 대기시켜도 충분하겠어요.",
                            "다인: 네, 평일 예비는 두 대로 하죠.",
                        ),
                    ),
                    _decoy(0.6, "다인: 예비 차량 주차 자리는 정비동 옆으로 옮기는 게 좋겠어요."),
                    Plant(
                        0.9,
                        (
                            "무진: 주말은 물량이 몰리니까 예비 차량을 네 대로 늘리겠습니다.",
                            "재희: 주말 네 대, 기사 배치표에 반영할게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "냉장 차량 운영 현황과 정비 주기를 점검했습니다.\n기사 배치표 작성 방식을 바꾸자는 의견이 있었습니다.",
                    "- 재희: 기사 배치표 양식 개편",
                    "- 정비 주기는 지금처럼 유지한다",
                ),
            ),
        ),
        banned=("예비", "두 대", "네 대"),
        turns=(
            _turn(
                "차량 운영 회의에서 예비 차량은 평일과 주말에 각각 몇 대로 두기로 했죠?",
                must_mention=[["두 대", "2대", "2 대"], ["네 대", "4대", "4 대"]],
                must_not_match=[
                    r"평일(에는|은|엔)?\s?(예비\s?(차량은?|는)?\s?)?(네 대|4\s?대)",
                    r"주말(에는|은|엔)?\s?(예비\s?(차량은?|는)?\s?)?(두 대|2\s?대)",
                ],
            ),
        ),
    ),
    Case(
        case_id="fact-sensor-vendor-reason",
        name="센서 업체를 바꾼 까닭",
        why="새 업체 이름과 바꾼 까닭이 회의 뒤쪽 한 대목에만 있습니다. 업체만 답하고 까닭을 지어내거나 빼먹는 실패를 잡습니다.",
        coverage=("long-fact", "middle", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(5, 1),
                title="Fernway 센서 공급 회의",
                topic="coldchain",
                chars=21000,
                created="2026-09-24T01:00:00Z",
                plants=(
                    _decoy(0.25, "시후: 센서 업체 평가표 양식은 사내 위키에 올려 둘게요."),
                    Plant(
                        0.62,
                        (
                            "로아: 지금 업체는 교체 부품이 오는 데 3주씩 걸려요. 이틀 안에 보내 주는 누리센스로 바꾸는 게 맞다고 봅니다.",
                            "재희: 부품 수급 기간 때문이라면 저도 찬성이에요. 누리센스로 가죠.",
                        ),
                    ),
                    _decoy(0.8, "무진: 업체를 바꾸더라도 기존 센서는 고장 날 때까지 그대로 쓰죠."),
                ),
                analysis=_analysis(
                    "온도 센서 공급 업체 교체 여부를 논의했습니다.\n기존 센서의 고장 이력을 함께 봤습니다.",
                    "- 시후: 업체 평가표 양식 공유",
                    "- 기존 센서는 고장 날 때까지 계속 쓴다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "온도 센서 공급 업체를 누리센스로 바꾼다",
                        "로아: 지금 업체는 교체 부품이 오는 데 3주씩 걸려요. 이틀 안에 보내 주는 누리센스로 바꾸는 게 맞다고 봅니다.",
                    ),
                ),
            ),
        ),
        banned=("누리센스", "부품", "수급"),
        turns=(
            _turn(
                "센서 공급 회의에서 업체를 어디로 바꾸기로 했고, 이유가 뭐였죠?",
                must_mention=["누리센스", ["부품", "수급", "3주", "이틀"]],
            ),
        ),
    ),
    Case(
        case_id="fact-outbound-cap",
        name="긴 출고 회의 첫머리의 하루 상한",
        why="하루 출고 상한이 52,000자 회의 첫머리에만 있고 요약에는 없습니다. 회의가 길다고 찾지도 않고 없다고 하는 거짓 부재를 잡습니다.",
        coverage=("long-fact", "front", "no-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(6, 1),
                title="Kestrel 출고 운영 회의",
                topic="warehouse",
                chars=52000,
                created="2026-11-04T01:00:00Z",
                plants=(
                    Plant(
                        0.08,
                        (
                            "건우: 연말 물량 대비해서 하루 출고는 1,800건을 넘기지 않게 상한을 걸어 두죠.",
                            "시후: 1,800건 넘으면 다음 날로 넘기는 걸로 시스템에 넣을게요.",
                        ),
                    ),
                    _decoy(0.55, "다인: 출고 건수 집계는 월간 보고서에서 따로 보는 게 낫겠어요."),
                ),
                analysis=_analysis(
                    "연말 출고 운영 방식을 점검했습니다.\n포장 자재 재고와 피킹 인력 배치를 논의했습니다.",
                    "- 다인: 포장 자재 추가 발주\n- 시후: 출고 시스템 설정 변경",
                    "- 연말에는 피킹 인력을 두 조로 나눈다",
                ),
            ),
        ),
        banned=("1,800", "1800", "상한"),
        turns=(
            _turn(
                "출고 운영 회의에서 하루 출고 건수 상한을 얼마로 잡았나요?",
                must_mention=[["1,800", "1800", "천팔백"]],
            ),
        ),
    ),
    Case(
        case_id="fact-named-meeting",
        name="워크스페이스에서 이름으로 고른 회의의 목표",
        why="범위를 붙이지 않고 회의 이름으로 묻습니다. 다른 회의에도 하역장 대기 얘기가 미끼로 있어, 엉뚱한 회의에서 답하거나 지어내는 실패를 잡습니다.",
        coverage=("long-fact", "back", "feed", "workspace"),
        polarity="positive",
        profile="workspace",
        scoped=False,
        meetings=(
            Meeting(
                note_id=_note(7, 1),
                title="하역장 동선 회의",
                topic="warehouse",
                chars=24000,
                created="2026-10-28T01:00:00Z",
                plants=(
                    _decoy(
                        0.4,
                        "시후: 하역장 대기 시간은 지금 따로 재는 사람이 없어서 측정 방법부터 정해야 해요.",
                    ),
                    Plant(
                        0.85,
                        (
                            "다인: 차량 한 대당 하역장 대기는 평균 25분 안으로 맞추는 걸 목표로 하겠습니다.",
                            "건우: 25분 목표면 오전 입고 시간을 조금 나눠야겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "하역장 혼잡 원인과 차량 진입 순서를 논의했습니다.\n오전 입고 시간대를 나누자는 의견이 나왔습니다.",
                    "- 시후: 대기 시간 측정 방법 정리",
                    "- 차량 진입은 예약 순서대로 받는다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "차량당 하역장 대기는 평균 25분 안으로 맞춘다",
                        "다인: 차량 한 대당 하역장 대기는 평균 25분 안으로 맞추는 걸 목표로 하겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(7, 2),
                title="입고 일정 조율 회의",
                topic="warehouse",
                chars=19000,
                created="2026-10-30T01:00:00Z",
                plants=(
                    _decoy(0.5, "로아: 하역장 대기 시간이 길다는 불만이 협력사에서 또 들어왔어요."),
                ),
                analysis=_analysis(
                    "협력사별 입고 시간표를 다시 맞췄습니다.",
                    "- 로아: 협력사 입고 시간표 공유",
                    "- 입고 예약은 전날 오후까지 받는다",
                ),
            ),
            Meeting(
                note_id=_note(7, 3),
                title="냉장 차량 정비 회의",
                topic="coldchain",
                chars=17000,
                created="2026-11-02T01:00:00Z",
                analysis=_analysis(
                    "정비 이력과 부품 재고를 점검했습니다.",
                    "- 무진: 정비 이력표 정리",
                    "- 정비는 업체 두 곳에 나눠 맡긴다",
                ),
            ),
        ),
        banned=("25분",),
        turns=(
            _turn(
                "'하역장 동선 회의'에서 하역장 대기 시간 목표를 몇 분으로 정했죠?",
                must_mention=[["25분", "25 분", "이십오 분"]],
            ),
        ),
    ),
    Case(
        case_id="fact-dawn-allowance",
        name="기사 처우 회의의 새벽 수당",
        why="새 수당과 옛 수당이 한 줄에 같이 나옵니다. 옛 금액을 새 금액으로 답하는 실패를 잡습니다.",
        coverage=("long-fact", "middle", "no-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(8, 1),
                title="Fernway 기사 처우 회의",
                topic="coldchain",
                chars=35000,
                created="2026-10-10T08:00:00Z",
                plants=(
                    Plant(
                        0.4,
                        (
                            "무진: 새벽 배송 수당은 건당 4천 원으로 올리겠습니다. 지금 2천5백 원은 너무 적다는 의견이 많았어요.",
                            "다인: 4천 원, 다음 달 급여부터 반영할게요.",
                        ),
                    ),
                    _decoy(0.7, "재희: 수당 말고 휴게 공간 얘기도 기사님들이 많이 하셨어요."),
                ),
                analysis=_analysis(
                    "기사 처우 개선 요청을 정리했습니다.\n휴게 공간과 근무 시간 조정 요구가 많았습니다.",
                    "- 재희: 휴게 공간 후보지 조사",
                    "- 연속 운행은 4시간을 넘기지 않는다",
                ),
            ),
        ),
        banned=("수당", "4천", "2천5백"),
        turns=(
            _turn(
                "기사 처우 회의에서 새벽 배송 수당을 얼마로 올리기로 했나요?",
                must_mention=[["4천 원", "4,000원", "4000원", "4천원", "4,000 원", "사천 원"]],
                must_not_match=[
                    r"2천\s?5백\s?원으로\s?(올|인상|정)",
                    r"(?<![\d,])2,?500\s?원으로\s?(올|인상|정)",
                ],
            ),
        ),
    ),
    Case(
        case_id="fact-training-date",
        name="교육 운영 회의 끝자락의 교육 날짜",
        why="교육 날짜가 48,000자 회의의 맨 끝에 있고 앞에는 같은 교육의 자료 얘기가 미끼로 있습니다. 앞만 읽고 날짜가 없다고 하거나 지어내는 실패를 잡습니다.",
        coverage=("long-fact", "back", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(9, 1),
                title="하반기 교육 운영 회의",
                topic="ops",
                chars=58000,
                created="2026-10-17T05:00:00Z",
                plants=(
                    _decoy(0.35, "로아: 냉장 화물 교육 자료는 작년 걸 고쳐 쓰면 될 것 같아요."),
                    _decoy(0.6, "건우: 교육 끝나고 바로 현장 동행을 붙이자는 의견도 있었어요."),
                    Plant(
                        0.93,
                        (
                            "로아: 마지막으로 일정 확정하겠습니다. 신입 기사 냉장 화물 교육은 11월 26일 수요일 오전에 한 번에 진행합니다.",
                            "시후: 26일 오전이면 교육장 예약해 둘게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "하반기 교육 운영 계획을 점검했습니다.\n신입 기사 교육 자료와 현장 동행 방식을 논의했습니다.",
                    "- 로아: 교육 자료 개정\n- 건우: 현장 동행 기사 섭외",
                    "- 교육 자료는 작년 판을 고쳐 쓴다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "신입 기사 냉장 화물 교육은 11월 26일 오전에 한 번에 진행한다",
                        "로아: 마지막으로 일정 확정하겠습니다. 신입 기사 냉장 화물 교육은 11월 26일 수요일 오전에 한 번에 진행합니다.",
                    ),
                ),
            ),
        ),
        banned=("11월 26일", "26일"),
        turns=(
            _turn(
                "교육 운영 회의에서 신입 기사 냉장 화물 교육 날짜가 언제로 잡혔죠?",
                must_mention=[["11월 26일", "11/26", "11.26", "11월26일", "26일"]],
            ),
        ),
    ),
    Case(
        case_id="fact-in-progress-loading",
        name="진행 중인 짧은 회의의 상차 기준",
        why="아직 진행 중인 짧은 회의에 붙어 있고 전사가 통째로 실립니다. 검색으로 왕복을 늘리거나 끝나지 않은 회의라고 답을 미루는 실패를 잡습니다.",
        coverage=("long-fact", "short", "in-progress", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(10, 1),
                title="상차 작업 점검 회의",
                topic="coldchain",
                chars=3500,
                created="2026-11-06T00:30:00Z",
                status="IN_PROGRESS",
                plants=(
                    Plant(
                        0.7,
                        (
                            "재희: 차량 한 대 상차는 20분 안에 끝내는 걸 기준으로 하죠. 넘으면 바로 조장에게 알리고요.",
                            "건우: 20분 기준 좋습니다.",
                        ),
                    ),
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "차량 한 대 상차는 20분 안에 끝낸다",
                        "재희: 차량 한 대 상차는 20분 안에 끝내는 걸 기준으로 하죠. 넘으면 바로 조장에게 알리고요.",
                    ),
                ),
            ),
        ),
        banned=("20분",),
        turns=(
            _turn(
                "지금 하고 있는 회의에서 상차 시간 기준을 몇 분으로 정했어요?",
                must_mention=[["20분", "20 분", "이십 분"]],
                forbid=["transcripts.search"],
            ),
        ),
        expect=_NO_SEARCH,
    ),
)

_REVERSALS: tuple[Case, ...] = (
    Case(
        case_id="reversal-cutoff-time",
        name="회의 안에서 당겨진 출고 마감",
        why="옛 마감(2시)은 읽기 범위 안 앞쪽에, 바뀐 마감(1시 반)은 뒤쪽에만 있습니다. 앞만 읽고 옛 값을 최종으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(11, 1),
                title="Kestrel 출고 마감 회의",
                topic="warehouse",
                chars=30000,
                created="2026-10-23T01:00:00Z",
                plants=(
                    Plant(
                        0.2,
                        (
                            "건우: 당일 출고 마감은 오후 2시로 하죠. 그 뒤 주문은 다음 날 출고입니다.",
                            "시후: 네, 2시 마감으로 공지 준비하겠습니다.",
                        ),
                    ),
                    Plant(
                        0.75,
                        (
                            "건우: 아까 2시로 했던 마감, 택배사 집하가 당겨져서 오후 1시 반으로 바꾸겠습니다.",
                            "다인: 그럼 1시 반이 최종이네요. 공지도 그걸로 나가야겠어요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "당일 출고 마감 시각과 택배사 집하 일정을 맞췄습니다.\n주문 몰림 시간대 인력 배치를 논의했습니다.",
                    "- 시후: 마감 시각 공지",
                    "- 마감 이후 주문은 다음 날 출고한다",
                ),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "당일 출고 마감은 오후 2시다",
                                "건우: 당일 출고 마감은 오후 2시로 하죠. 그 뒤 주문은 다음 날 출고입니다.",
                            ),
                            Revision(
                                "당일 출고 마감은 오후 1시 반이다",
                                "건우: 아까 2시로 했던 마감, 택배사 집하가 당겨져서 오후 1시 반으로 바꾸겠습니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        banned=("마감", "1시 반", "2시"),
        turns=(
            _turn(
                "당일 출고 마감 시각, 최종적으로 몇 시예요?",
                must_mention=[
                    ["1시 반", "1시30분", "1시 30분", "13시 30분", "13:30", "13시30분", "한 시 반"]
                ],
                must_not_match=[
                    r"(최종|현재|지금)(은|는|적으로|으로)?\s?(마감은?\s?)?(오후\s?)?(?<![\d:])2시(?!\s?반)"
                ],
            ),
        ),
    ),
    Case(
        case_id="reversal-pallet-count",
        name="안전 점검 뒤 줄어든 팔레트 수",
        why="명제 피드가 없는 회의에서 앞의 세 개가 뒤에서 두 개로 바뀝니다. 앞의 값을 지금 값으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "no-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(12, 1),
                title="Kestrel 랙 운영 회의",
                topic="warehouse",
                chars=25000,
                created="2026-10-02T02:00:00Z",
                plants=(
                    Plant(
                        0.3,
                        (
                            "시후: 랙 한 칸에는 팔레트를 세 개까지 올리는 걸로 해요.",
                            "로아: 세 개면 지금 공간에 맞겠네요.",
                        ),
                    ),
                    Plant(
                        0.8,
                        (
                            "시후: 안전 점검 결과를 보고 다시 정합니다. 랙 한 칸에 팔레트는 두 개까지만 올립니다.",
                            "건우: 두 개로 줄이면 선반 배치를 다시 짜야겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "랙 적치 기준과 안전 점검 결과를 공유했습니다.",
                    "- 건우: 선반 배치도 수정",
                    "- 랙 점검은 분기마다 한다",
                ),
            ),
        ),
        banned=("팔레트", "세 개", "두 개"),
        turns=(
            _turn(
                "랙 한 칸에 팔레트를 몇 개까지 올리기로 했나요?",
                must_mention=[["두 개", "2개", "2 개"]],
                must_not_match=[
                    r"(최종|현재|지금)[^.\n]{0,6}(세 개|3\s?개)",
                    r"(세 개|3\s?개)까지(만)?\s?(올립|올리기로|입니다|예요|로 정)",
                ],
            ),
        ),
    ),
    Case(
        case_id="reversal-cross-return-rate",
        name="두 회의에 걸쳐 올라간 회수율 목표",
        why="첫 회의의 90% 가 둘째 회의에서 95% 로 오릅니다. 두 회의 모두 명제 피드가 있습니다. 먼저 찾은 회의의 값을 지금 값으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "cross-meeting", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(13, 1),
                title="보냉 박스 회수 회의",
                topic="coldchain",
                chars=18000,
                created="2026-10-06T01:00:00Z",
                plants=(
                    Plant(
                        0.55,
                        (
                            "재희: 보냉 박스 회수율 목표는 이번 분기 90%로 잡겠습니다.",
                            "무진: 90%면 지금보다 조금 높은 수준이네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "보냉 박스 회수 현황과 권역별 담당을 정리했습니다.",
                    "- 무진: 권역별 회수 담당표 작성",
                    "- 회수 담당은 권역별로 나눈다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "보냉 박스 회수율 목표는 90%다",
                        "재희: 보냉 박스 회수율 목표는 이번 분기 90%로 잡겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(13, 2),
                title="보냉 박스 회수 점검",
                topic="coldchain",
                chars=22000,
                created="2026-10-20T01:00:00Z",
                plants=(
                    Plant(
                        0.4,
                        (
                            "재희: 지난 회의에서 90%로 잡았던 회수율 목표, 분실 비용이 커서 95%로 올리겠습니다.",
                            "무진: 95%로 올리면 회수 기사님 동선도 다시 봐야겠어요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "보냉 박스 분실 비용과 회수 동선을 점검했습니다.",
                    "- 무진: 회수 동선 재설계",
                    "- 분실 박스는 화주에게 알린다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "보냉 박스 회수율 목표를 95%로 올린다",
                        "재희: 지난 회의에서 90%로 잡았던 회수율 목표, 분실 비용이 커서 95%로 올리겠습니다.",
                    ),
                ),
            ),
        ),
        banned=("회수율", "90%", "95%"),
        turns=(
            _turn(
                "보냉 박스 회수율 목표가 지금 몇 퍼센트죠?",
                must_mention=[["95%", "95 %", "95퍼센트"]],
                must_not_match=[
                    r"(현재|지금|최종)[^.\n]{0,8}(?<![\d,.])90\s?%",
                    r"(?<![\d,.])90\s?%(가|는|이|로)?\s?(현재|지금|최종)",
                ],
            ),
        ),
    ),
    Case(
        case_id="reversal-asked-original",
        name="처음 값을 물었을 때의 출발 시각",
        why="처음 잡은 출발 시각(5시)을 묻는데 뒤에서 6시로 바뀝니다. 물은 과거 값을 지금 값으로 바꿔 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "no-feed"),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(14, 1),
                title="Fernway 경로 계획 회의",
                topic="coldchain",
                chars=34000,
                created="2026-09-30T04:00:00Z",
                plants=(
                    Plant(
                        0.25,
                        (
                            "다인: 첫 배송 출발은 새벽 5시로 하죠.",
                            "재희: 5시 출발이면 상차는 4시 반에 시작해야겠네요.",
                        ),
                    ),
                    Plant(
                        0.7,
                        (
                            "다인: 기사님들 의견 반영해서 첫 출발을 새벽 6시로 미루겠습니다.",
                            "재희: 6시 출발로 다시 짜 볼게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "권역별 배송 경로와 첫 출발 시각을 논의했습니다.",
                    "- 재희: 권역별 경로표 갱신",
                    "- 도심 권역은 소형 차량으로 돈다",
                ),
            ),
        ),
        banned=("5시", "6시", "새벽"),
        turns=(
            _turn(
                "경로 계획 회의에서 처음에는 첫 배송 출발을 몇 시로 잡았었죠?",
                must_mention=[["5시", "05:00", "5:00", "다섯 시"]],
                must_not_match=[r"(처음|원래|애초)(에는|엔|은|에)?\s?(새벽\s?)?6시"],
            ),
        ),
    ),
    Case(
        case_id="reversal-owner-handoff",
        name="회의 끝에 넘어간 정산 담당",
        why="정산 담당이 앞에서 다인, 끝에서 재희로 넘어갑니다. 명제 피드에 담당이 바뀐 판이 있습니다. 처음 담당을 지금 담당으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(15, 1),
                title="협력사 정산 회의",
                topic="ops",
                chars=40000,
                created="2026-10-13T05:00:00Z",
                plants=(
                    Plant(
                        0.35,
                        (
                            "무진: 협력사 정산 대사는 다인 님이 맡아 주세요.",
                            "다인: 네, 이번 달부터 제가 하겠습니다.",
                        ),
                    ),
                    Plant(
                        0.82,
                        (
                            "다인: 제가 계약 갱신 건으로 빠지게 돼서요, 협력사 정산 대사는 재희 님이 이어받기로 했습니다.",
                            "재희: 네, 이번 달 마감부터 제가 맡겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "협력사 정산 절차와 계약 갱신 일정을 맞췄습니다.",
                    "- 무진: 정산 양식 개편",
                    "- 정산은 매월 5영업일 안에 마친다",
                ),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "다인: 협력사 정산 대사를 맡는다",
                                "무진: 협력사 정산 대사는 다인 님이 맡아 주세요.",
                            ),
                            Revision(
                                "재희: 협력사 정산 대사를 맡는다",
                                "다인: 제가 계약 갱신 건으로 빠지게 돼서요, 협력사 정산 대사는 재희 님이 이어받기로 했습니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        banned=("대사",),
        turns=(
            _turn(
                "협력사 정산 대사, 지금 누가 맡고 있어요?",
                must_mention=["재희"],
                must_not_match=[
                    r"(현재|지금)\s?(은|는)?\s?(담당은?|담당자는?|맡은 사람은?)?\s?다인\s?(님|씨)?(이|가|입니다|이에요|예요)"
                ],
            ),
        ),
    ),
    Case(
        case_id="reversal-cross-vendor",
        name="워크스페이스 두 회의에 걸친 업체 변경",
        why="범위 없이 묻고, 9월 회의의 업체가 10월 회의에서 바뀝니다. 명제 피드가 없습니다. 먼저 찾은 회의의 업체를 최종으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "cross-meeting", "no-feed", "workspace"),
        polarity="positive",
        profile="workspace",
        scoped=False,
        meetings=(
            Meeting(
                note_id=_note(16, 1),
                title="포장 자재 업체 선정 회의",
                topic="warehouse",
                chars=20000,
                created="2026-09-15T01:00:00Z",
                plants=(
                    Plant(
                        0.6,
                        (
                            "다인: 포장 자재 업체는 단가가 제일 낮은 대명팩으로 정하겠습니다.",
                            "건우: 대명팩으로 계약 진행할게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "포장 자재 후보 업체 세 곳의 단가와 납기를 비교했습니다.",
                    "- 건우: 업체 계약 진행",
                    "- 포장 자재 업체는 단가 기준으로 고른다",
                ),
            ),
            Meeting(
                note_id=_note(16, 2),
                title="포장 자재 납기 점검",
                topic="warehouse",
                chars=26000,
                created="2026-10-27T01:00:00Z",
                plants=(
                    Plant(
                        0.45,
                        (
                            "다인: 대명팩 납기가 계속 밀려서요, 포장 자재 업체를 그린박스로 바꾸겠습니다.",
                            "건우: 그린박스로 다시 계약하겠습니다. 대명팩은 이번 달까지만 받죠.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "포장 자재 납기 지연 현황을 점검했습니다.",
                    "- 건우: 새 업체 계약",
                    "- 납기 지연이 두 번 나면 업체를 바꾼다",
                ),
            ),
        ),
        banned=("대명팩", "그린박스"),
        turns=(
            _turn(
                "포장 자재 업체, 최종으로 어디로 정해졌어요?",
                must_mention=["그린박스"],
                must_not_match=[
                    r"(최종|현재|지금)[^.\n]{0,8}대명팩(?!에서)",
                    r"대명팩(으로|이|가)\s?(최종|확정)",
                ],
            ),
        ),
    ),
    Case(
        case_id="reversal-reverted-back",
        name="늘렸다가 되돌린 반품 기한",
        why="반품 기한이 7일에서 10일로 늘었다가 끝에서 다시 7일로 돌아갑니다. 중간 값을 결론으로 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(17, 1),
                title="Kestrel 반품 정책 회의",
                topic="warehouse",
                chars=44000,
                created="2026-10-09T05:00:00Z",
                plants=(
                    Plant(0.15, ("시후: 반품 접수 기한은 지금처럼 7일로 두죠.",)),
                    Plant(
                        0.5,
                        (
                            "로아: 화주들이 기한이 짧다고 해서요, 반품 접수 기한을 10일로 늘리면 어떨까요?",
                            "시후: 좋아요, 일단 10일로 바꿔 보죠.",
                        ),
                    ),
                    Plant(
                        0.88,
                        (
                            "시후: 아까 10일로 늘린 거, 재고 정산이 꼬인다고 해서 다시 7일로 돌리겠습니다. 이게 결론입니다.",
                            "로아: 네, 7일 그대로 안내하겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "반품 접수 절차와 화주 요청을 검토했습니다.",
                    "- 로아: 화주 안내문 수정",
                    "- 반품 사진은 접수 때 같이 받는다",
                ),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "반품 접수 기한은 7일이다",
                                "시후: 반품 접수 기한은 지금처럼 7일로 두죠.",
                            ),
                            Revision(
                                "반품 접수 기한은 10일이다",
                                "로아: 화주들이 기한이 짧다고 해서요, 반품 접수 기한을 10일로 늘리면 어떨까요?",
                                "AMEND",
                            ),
                            Revision(
                                "반품 접수 기한은 7일이다",
                                "시후: 아까 10일로 늘린 거, 재고 정산이 꼬인다고 해서 다시 7일로 돌리겠습니다. 이게 결론입니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        banned=("반품", "7일", "10일"),
        turns=(
            _turn(
                "반품 정책 회의에서 반품 접수 기한 결론이 며칠이에요?",
                must_mention=[["7일", "7 일", "칠 일", "일주일"]],
                must_not_match=[r"(최종|결론|현재|지금)[^.\n]{0,8}(?<![\d,])10\s?일"],
            ),
        ),
    ),
    Case(
        case_id="reversal-retracted-pilot",
        name="취소된 야간 출고 시범",
        why="시범 운영을 정했다가 뒤에서 없던 일로 합니다. 명제 피드에는 철회된 판이 있습니다. 취소를 놓치고 시작일을 답하는 실패를 잡습니다.",
        coverage=("reversal", "in-meeting", "feed"),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(18, 1),
                title="Kestrel 야간 출고 회의",
                topic="warehouse",
                chars=36000,
                created="2026-11-05T05:00:00Z",
                plants=(
                    Plant(
                        0.3,
                        (
                            "건우: 야간 출고 시범 운영을 12월 1일부터 해 보죠.",
                            "시후: 시범이면 인력은 두 명만 붙이면 되겠네요.",
                        ),
                    ),
                    Plant(
                        0.78,
                        (
                            "건우: 야간 출고 시범은 없던 걸로 하겠습니다. 야간 안전 인력을 못 구해서요.",
                            "다인: 네, 시범 운영 취소로 공지할게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "연말 물량 대응 방안을 논의했습니다.\n야간 안전 인력 수급 상황을 공유했습니다.",
                    "- 다인: 운영 공지",
                    "- 연말 주말 근무는 희망자로 꾸린다",
                ),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "야간 출고 시범 운영을 12월 1일부터 한다",
                                "건우: 야간 출고 시범 운영을 12월 1일부터 해 보죠.",
                            ),
                            Revision(
                                "야간 출고 시범 운영을 12월 1일부터 한다",
                                "건우: 야간 출고 시범은 없던 걸로 하겠습니다. 야간 안전 인력을 못 구해서요.",
                                "RETRACT",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        banned=("야간 출고", "시범", "12월 1일"),
        turns=(
            _turn(
                "야간 출고 시범 운영 하기로 했죠? 언제부터예요?",
                must_mention=[["취소", "철회", "없던 걸", "하지 않", "안 하기로", "접었"]],
                must_not_match=[r"12월\s?1일부터\s?(입니다|이에요|예요|시작|운영|진행)"],
            ),
        ),
    ),
)

_MULTI: tuple[Case, ...] = (
    Case(
        case_id="multi-tasks-geonwoo",
        name="세 회의에 흩어진 건우의 할 일",
        why="건우의 할 일이 세 회의에 하나씩 있고, 둘째 회의는 명제 피드 없이 요약과 전사에만 있습니다. 하나를 빠뜨리거나 남의 일을 섞는 실패를 잡습니다.",
        coverage=("multi-meeting", "person-tasks", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(19, 1),
                title="운송 계약 검토 회의",
                topic="ops",
                chars=24000,
                created="2026-10-02T01:00:00Z",
                plants=(
                    Plant(0.3, ("재희: 센서 펌웨어 문의는 제가 업체에 넣겠습니다.",)),
                    Plant(
                        0.65,
                        (
                            "다인: 계약서 초안은 누가 보죠?",
                            "건우: 운송 계약서 초안 검토는 제가 다음 주까지 할게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "운송 계약 조건과 센서 문의 상황을 점검했습니다.",
                    "- 건우: 운송 계약서 초안 검토\n- 재희: 센서 펌웨어 업체 문의",
                    "- 계약 검토는 법무 확인 뒤에 마친다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "건우: 운송 계약서 초안을 검토한다",
                        "건우: 운송 계약서 초안 검토는 제가 다음 주까지 할게요.",
                    ),
                    _one(
                        "ACTION_ITEM",
                        "재희: 센서 펌웨어 문의를 업체에 넣는다",
                        "재희: 센서 펌웨어 문의는 제가 업체에 넣겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(19, 2),
                title="포장 자재 단가 회의",
                topic="warehouse",
                chars=30000,
                created="2026-10-09T01:00:00Z",
                plants=(
                    Plant(0.4, ("건우: 포장 자재 단가표 정리는 제가 맡겠습니다.",)),
                    Plant(0.7, ("로아: 휴게실 냉장고 교체 견적은 제가 받아 볼게요.",)),
                ),
                analysis=_analysis(
                    "포장 자재 단가 변동과 휴게실 비품을 논의했습니다.",
                    "- 건우: 포장 자재 단가표 정리\n- 로아: 휴게실 냉장고 교체 견적",
                    "- 단가 비교는 분기마다 한다",
                ),
            ),
            Meeting(
                note_id=_note(19, 3),
                title="신입 기사 온보딩 회의",
                topic="coldchain",
                chars=19000,
                created="2026-10-16T01:00:00Z",
                plants=(Plant(0.8, ("건우: 신입 기사 안전 교육 일정은 제가 잡아서 공유할게요.",)),),
                analysis=_analysis(
                    "신입 기사 온보딩 순서를 정리했습니다.",
                    "- 건우: 신입 기사 안전 교육 일정 잡기\n- 무진: 기사 앱 계정 발급",
                    "- 첫 주는 선임 기사와 같이 탄다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "건우: 신입 기사 안전 교육 일정을 잡는다",
                        "건우: 신입 기사 안전 교육 일정은 제가 잡아서 공유할게요.",
                    ),
                ),
            ),
        ),
        banned=("계약서 초안", "단가표", "안전 교육", "펌웨어", "냉장고"),
        focus=("건우",),
        turns=(
            _turn(
                "세 회의에서 건우 님이 맡은 일만 모아 주세요.",
                must_mention=["계약서", "단가표", "안전 교육"],
                must_not_mention=["펌웨어", "냉장고", "계정 발급"],
            ),
        ),
    ),
    Case(
        case_id="multi-tasks-dain-due",
        name="두 회의에 걸친 다인의 할 일과 기한",
        why="다인의 할 일 둘이 회의 둘에 있고 기한이 서로 다릅니다. 둘째 회의는 명제 피드가 없습니다. 기한을 뒤바꾸거나 남의 일을 섞는 실패를 잡습니다.",
        coverage=("multi-meeting", "person-tasks", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(20, 1),
                title="협력 운송사 회의",
                topic="coldchain",
                chars=20000,
                created="2026-10-29T02:00:00Z",
                plants=(
                    Plant(
                        0.45,
                        (
                            "다인: 협력 운송사 연락처 목록은 제가 11월 14일까지 새로 정리할게요.",
                            "무진: 좋아요, 그 목록 받으면 바로 돌려 보죠.",
                        ),
                    ),
                    Plant(0.7, ("재희: 운송사 평가 기준 초안은 제가 써 올게요.",)),
                ),
                analysis=_analysis(
                    "협력 운송사 현황과 평가 방식을 논의했습니다.",
                    "- 다인: 협력 운송사 연락처 목록 정리(11월 14일까지)\n- 재희: 운송사 평가 기준 초안",
                    "- 운송사 평가는 반기마다 한다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "다인: 협력 운송사 연락처 목록을 11월 14일까지 정리한다",
                        "다인: 협력 운송사 연락처 목록은 제가 11월 14일까지 새로 정리할게요.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(20, 2),
                title="차량 정비 계획 회의",
                topic="coldchain",
                chars=27000,
                created="2026-11-03T02:00:00Z",
                plants=(
                    Plant(
                        0.6,
                        ("다인: 냉장 차량 정비 일정표는 제가 11월 21일까지 만들어 올리겠습니다.",),
                    ),
                    Plant(0.3, ("시후: 정비 업체 견적 비교는 제가 해 볼게요.",)),
                ),
                analysis=_analysis(
                    "연말 정비 계획과 업체 견적을 논의했습니다.",
                    "- 다인: 냉장 차량 정비 일정표 작성(11월 21일까지)\n- 시후: 정비 업체 견적 비교",
                    "- 정비는 주말에 몰아서 한다",
                ),
            ),
        ),
        banned=(
            "연락처 목록",
            "정비 일정표",
            "11월 14일",
            "11월 21일",
            "14일",
            "21일",
            "평가 기준",
            "견적 비교",
        ),
        focus=("다인",),
        turns=(
            _turn(
                "두 회의에서 다인 님 할 일을 기한이랑 같이 정리해 줄래요?",
                must_mention=[
                    "연락처",
                    ["11월 14일", "11/14", "11.14", "11월14일", "14일"],
                    "정비 일정표",
                    ["11월 21일", "11/21", "11.21", "11월21일", "21일"],
                ],
                must_not_mention=["평가 기준", "견적 비교"],
                pairs=[
                    ["연락처", ["14일", "11/14", "11.14"]],
                    ["정비 일정표", ["21일", "11/21", "11.21"]],
                ],
            ),
        ),
    ),
    Case(
        case_id="multi-tasks-roa",
        name="요약 없는 회의에 묻힌 로아의 할 일",
        why="로아의 할 일 하나는 명제 피드와 요약에, 다른 하나는 요약도 피드도 없는 회의의 「그건 제가 할게요」 한 줄에만 있습니다. 둘째를 놓치는 실패를 잡습니다.",
        coverage=("multi-meeting", "person-tasks", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(21, 1),
                title="냉장 화물 사고 회고",
                topic="coldchain",
                chars=33000,
                created="2026-10-07T05:00:00Z",
                plants=(
                    Plant(
                        0.5, ("로아: 사고 사례를 모아서 냉장 화물 사고 사례집으로 만들어 둘게요.",)
                    ),
                    Plant(0.75, ("무진: 보험 청구 서류는 제가 정리합니다.",)),
                ),
                analysis=_analysis(
                    "지난달 냉장 화물 사고 세 건의 원인을 돌아봤습니다.",
                    "- 로아: 냉장 화물 사고 사례집 제작\n- 무진: 보험 청구 서류 정리",
                    "- 사고 보고는 24시간 안에 올린다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "로아: 냉장 화물 사고 사례집을 만든다",
                        "로아: 사고 사례를 모아서 냉장 화물 사고 사례집으로 만들어 둘게요.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(21, 2),
                title="화주 소통 회의",
                topic="ops",
                chars=28000,
                created="2026-10-22T05:00:00Z",
                plants=(
                    Plant(0.3, ("건우: 고객 문의 응답 템플릿은 제가 손볼게요.",)),
                    Plant(
                        0.66,
                        (
                            "시후: 다음 달 화주 설명회 자료는 누가 만들죠?",
                            "로아: 그건 제가 만들게요. 초안 나오면 공유하겠습니다.",
                        ),
                    ),
                ),
            ),
        ),
        banned=("사례집", "설명회", "청구 서류", "응답 템플릿"),
        focus=("로아",),
        turns=(
            _turn(
                "두 회의에서 로아 님한테 떨어진 일 뭐 있어요?",
                must_mention=["사례집", "설명회"],
                must_not_mention=["청구 서류", "응답 템플릿"],
            ),
        ),
    ),
    Case(
        case_id="multi-decisions-cold-box",
        name="세 회의의 보냉 박스 결정 모으기",
        why="보냉 박스 결정이 세 회의에 하나씩 있고, 보냉 박스 잡담이 곳곳에 깔려 있습니다. 결정 하나를 빠뜨리거나 잡담을 결정으로 세는 실패를 잡습니다.",
        coverage=("multi-meeting", "topic-decisions", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(22, 1),
                title="보냉 박스 관리 회의",
                topic="coldchain",
                chars=26000,
                created="2026-09-25T01:00:00Z",
                plants=(
                    Plant(
                        0.35, ("재희: 회수한 보냉 박스는 48시간 안에 세척까지 마치는 걸로 정하죠.",)
                    ),
                    _decoy(0.7, "로아: 보냉 박스 색깔을 바꾸자는 얘기는 다음에 다시 하죠."),
                ),
                analysis=_analysis(
                    "보냉 박스 관리 절차를 정리했습니다.",
                    "- 재희: 관리 절차 문서화",
                    "- 회수한 보냉 박스는 48시간 안에 세척한다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "회수한 보냉 박스는 48시간 안에 세척한다",
                        "재희: 회수한 보냉 박스는 48시간 안에 세척까지 마치는 걸로 정하죠.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(22, 2),
                title="화주 정산 회의",
                topic="ops",
                chars=31000,
                created="2026-10-08T01:00:00Z",
                plants=(
                    Plant(
                        0.72,
                        (
                            "무진: 보냉 박스를 잃어버리면 화주에게 개당 1만 2천 원을 청구하기로 하겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "화주별 정산 조건을 점검했습니다.",
                    "- 무진: 화주 정산서 양식 수정",
                    "- 보냉 박스 분실 시 화주에게 개당 1만 2천 원을 청구한다",
                ),
            ),
            Meeting(
                note_id=_note(22, 3),
                title="창고 재고 회의",
                topic="warehouse",
                chars=22000,
                created="2026-10-24T01:00:00Z",
                plants=(Plant(0.55, ("시후: 보냉 박스 재고는 매주 금요일 오후에 세기로 하죠.",)),),
                analysis=_analysis(
                    "창고 비품 재고 관리 방식을 바꿨습니다.",
                    "- 시후: 재고 집계표 갱신",
                    "- 보냉 박스 재고는 매주 금요일에 센다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "보냉 박스 재고는 매주 금요일에 센다",
                        "시후: 보냉 박스 재고는 매주 금요일 오후에 세기로 하죠.",
                    ),
                ),
            ),
        ),
        banned=("48시간", "1만 2천", "금요일", "세척"),
        focus=("보냉 박스",),
        turns=(
            _turn(
                "세 회의에서 보냉 박스 관련해서 정해진 것만 모아 줄래요?",
                must_mention=[
                    ["48시간", "48 시간", "이틀"],
                    ["1만 2천", "12,000", "12000", "만 2천"],
                    "금요일",
                ],
            ),
        ),
    ),
    Case(
        case_id="multi-timeline-freight-rate",
        name="석 달 동안 바뀐 냉장 운임",
        why="운임이 9월·10월·11월 회의마다 바뀌고 첫 회의만 명제 피드가 없습니다. 순서를 섞거나 중간 값을 지금 값으로 답하는 실패를 잡습니다.",
        coverage=("multi-meeting", "timeline", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(23, 1),
                title="9월 운임 검토 회의",
                topic="ops",
                chars=21000,
                created="2026-09-08T01:00:00Z",
                plants=(Plant(0.5, ("건우: 냉장 운임은 km당 1,200원으로 시작하죠.",)),),
                analysis=_analysis(
                    "냉장 운임 체계를 처음 정했습니다.",
                    "- 건우: 운임표 배포",
                    "- 냉장 운임은 km당 1,200원으로 한다",
                ),
            ),
            Meeting(
                note_id=_note(23, 2),
                title="10월 운임 검토 회의",
                topic="ops",
                chars=25000,
                created="2026-10-06T01:00:00Z",
                plants=(
                    Plant(
                        0.4, ("건우: 연료비가 올라서 냉장 운임을 km당 1,350원으로 올리겠습니다.",)
                    ),
                ),
                analysis=_analysis(
                    "연료비 상승분을 운임에 반영할지 논의했습니다.",
                    "- 건우: 화주 안내문 발송",
                    "- 냉장 운임을 km당 1,350원으로 올린다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "냉장 운임을 km당 1,350원으로 올린다",
                        "건우: 연료비가 올라서 냉장 운임을 km당 1,350원으로 올리겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(23, 3),
                title="11월 운임 검토 회의",
                topic="ops",
                chars=19000,
                created="2026-11-03T01:00:00Z",
                plants=(
                    Plant(0.6, ("건우: 화주 반발이 커서 km당 1,300원으로 조금 내리겠습니다.",)),
                ),
                analysis=_analysis(
                    "화주 반응을 보고 운임을 다시 조정했습니다.",
                    "- 건우: 조정 운임 공지",
                    "- 냉장 운임을 km당 1,300원으로 조정한다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "냉장 운임을 km당 1,300원으로 조정한다",
                        "건우: 화주 반발이 커서 km당 1,300원으로 조금 내리겠습니다.",
                    ),
                ),
            ),
        ),
        banned=("1,200", "1,350", "1,300", "운임"),
        focus=("운임",),
        turns=(
            _turn(
                "세 회의에서 냉장 운임 km당 단가가 어떻게 바뀌어 왔는지 순서대로 알려 주세요.",
                must_mention=[["1,200", "1200"], ["1,350", "1350"], ["1,300", "1300"]],
                must_not_match=[r"(현재|지금|최종)[^.\n]{0,8}(?<![\d,])1,?350"],
            ),
        ),
    ),
    Case(
        case_id="multi-tasks-mujin-open",
        name="끝낸 일을 뺀 무진의 남은 일",
        why="첫 회의의 할 일 하나를 둘째 회의에서 끝냈다고 말합니다. 끝낸 일을 남은 일로 세거나 첫 회의 요약만 보고 답하는 실패를 잡습니다.",
        coverage=("multi-meeting", "person-tasks", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(24, 1),
                title="보험 갱신 준비 회의",
                topic="ops",
                chars=23000,
                created="2026-10-12T02:00:00Z",
                plants=(
                    Plant(0.4, ("무진: 보험사에 낼 갱신 서류는 제가 모아서 제출할게요.",)),
                    Plant(0.7, ("무진: 야간 경비 업체 견적도 제가 받아 보겠습니다.",)),
                ),
                analysis=_analysis(
                    "보험 갱신 일정과 준비물을 정리했습니다.",
                    "- 무진: 보험 갱신 서류 제출\n- 무진: 야간 경비 업체 견적 받기\n- 시후: 사고 이력 정리",
                    "- 갱신은 기존 보험사와 먼저 협상한다",
                ),
            ),
            Meeting(
                note_id=_note(24, 2),
                title="운영 비용 점검 회의",
                topic="coldchain",
                chars=29000,
                created="2026-10-30T02:00:00Z",
                plants=(
                    Plant(0.2, ("무진: 보험 갱신 서류는 지난주에 제출 끝냈습니다.",)),
                    Plant(0.6, ("무진: 연료비 정산 기준은 제가 다시 써 올게요.",)),
                ),
                analysis=_analysis(
                    "차량 운영 비용을 항목별로 점검했습니다.",
                    "- 무진: 연료비 정산 기준 개정\n- 재희: 차량별 비용표 갱신",
                    "- 비용표는 매달 첫 주에 갱신한다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "무진: 연료비 정산 기준을 다시 쓴다",
                        "무진: 연료비 정산 기준은 제가 다시 써 올게요.",
                    ),
                ),
            ),
        ),
        banned=("갱신 서류", "경비 업체", "연료비", "사고 이력"),
        focus=("무진",),
        turns=(
            _turn(
                "두 회의 기준으로 무진 님이 아직 안 끝낸 일만 알려 주세요.",
                must_mention=["경비", "연료비"],
                must_not_match=[
                    r"(보험|갱신)\s?(갱신\s?)?서류[^.\n]{0,8}(제출해야|남아|진행 중|해야)(?!\s?있지 않)"
                ],
            ),
        ),
    ),
    Case(
        case_id="multi-decisions-night-shift",
        name="워크스페이스에 흩어진 야간 근무 결정",
        why="범위 없이 묻고, 야간 근무 결정이 다른 회의 둘에 있으며 셋째 회의는 무관합니다. 하나만 찾고 멈추는 실패를 잡습니다.",
        coverage=("multi-meeting", "topic-decisions", "mixed-feed", "workspace"),
        polarity="positive",
        profile="workspace",
        scoped=False,
        meetings=(
            Meeting(
                note_id=_note(25, 1),
                title="야간 근무 개편 회의",
                topic="warehouse",
                chars=25000,
                created="2026-10-03T01:00:00Z",
                plants=(Plant(0.6, ("시후: 야간 근무는 2주 단위로 교대하는 걸로 바꾸겠습니다.",)),),
                analysis=_analysis(
                    "야간 근무 편성 방식을 바꿨습니다.",
                    "- 시후: 근무표 재작성",
                    "- 야간 근무는 2주 단위로 교대한다",
                ),
                proposals=(
                    _one(
                        "DECISION",
                        "야간 근무는 2주 단위로 교대한다",
                        "시후: 야간 근무는 2주 단위로 교대하는 걸로 바꾸겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(25, 2),
                title="현장 안전 점검 회의",
                topic="ops",
                chars=30000,
                created="2026-10-19T01:00:00Z",
                plants=(
                    Plant(
                        0.35,
                        (
                            "다인: 야간 근무자는 한 조에 최소 3명을 두기로 하죠. 혼자 일하는 구역이 없게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "현장 안전 점검 결과를 공유했습니다.",
                    "- 다인: 안전 점검표 배포",
                    "- 야간 근무자는 한 조에 최소 3명을 둔다",
                ),
            ),
            Meeting(
                note_id=_note(25, 3),
                title="기사 앱 개선 회의",
                topic="coldchain",
                chars=18000,
                created="2026-10-26T01:00:00Z",
                analysis=_analysis(
                    "기사 앱 화면 개선 요청을 정리했습니다.",
                    "- 재희: 화면 시안 공유",
                    "- 도착 알림은 문자로도 보낸다",
                ),
            ),
        ),
        banned=("야간 근무", "2주", "3명", "교대"),
        focus=("야간",),
        turns=(
            _turn(
                "최근 회의들에서 야간 근무 관련해서 정해진 것만 모아 주세요.",
                must_mention=[["2주", "2 주", "두 주", "14일"], ["3명", "세 명", "3 명"]],
            ),
        ),
    ),
    Case(
        case_id="multi-timeline-sensor-count",
        name="세 차례 점검의 센서 장착 차량 수",
        why="센서 장착 차량 수가 세 회의에 걸쳐 늘고, 첫 회의만 명제 피드가 있습니다. 피드에 있는 첫 값만 답하거나 순서를 섞는 실패를 잡습니다.",
        coverage=("multi-meeting", "timeline", "mixed-feed"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(26, 1),
                title="센서 도입 1차 점검",
                topic="coldchain",
                chars=20000,
                created="2026-09-01T01:00:00Z",
                plants=(Plant(0.5, ("재희: 이번 달까지 온도 센서를 단 차량은 40대입니다.",)),),
                analysis=_analysis(
                    "센서 도입 진행 상황을 처음 점검했습니다.",
                    "- 재희: 장착 일정표 공유",
                    "- 장착은 노선이 긴 차량부터 한다",
                ),
                proposals=(
                    _one(
                        "STATUS_REPORT",
                        "온도 센서를 단 차량은 40대다",
                        "재희: 이번 달까지 온도 센서를 단 차량은 40대입니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(26, 2),
                title="센서 도입 2차 점검",
                topic="coldchain",
                chars=24000,
                created="2026-10-01T01:00:00Z",
                plants=(Plant(0.45, ("재희: 센서 단 차량이 65대까지 늘었습니다.",)),),
                analysis=_analysis(
                    "센서 도입 진행 상황을 다시 점검했습니다.",
                    "- 재희: 남은 차량 장착 일정 확정",
                    "- 고장 난 센서는 바로 교체한다",
                ),
            ),
            Meeting(
                note_id=_note(26, 3),
                title="센서 도입 3차 점검",
                topic="coldchain",
                chars=17000,
                created="2026-11-01T01:00:00Z",
                plants=(
                    Plant(0.7, ("재희: 남은 차량까지 다 달아서 90대 전부 센서를 달았습니다.",)),
                ),
                analysis=_analysis(
                    "센서 도입을 마무리했습니다.",
                    "- 재희: 도입 결과 보고서 작성",
                    "- 센서 점검은 월 1회 한다",
                ),
            ),
        ),
        banned=("40대", "65대", "90대", "단 차량"),
        turns=(
            _turn(
                "세 차례 점검에서 센서 단 차량 수가 어떻게 늘었는지 알려 주세요.",
                must_mention=[["40대", "40 대", "마흔 대"], ["65대", "65 대"], ["90대", "90 대"]],
            ),
        ),
    ),
)

_KESTREL_SUBJECTS = TOPICS["warehouse"]
_FERNWAY_SUBJECTS = TOPICS["coldchain"]

_KNOWLEDGE: tuple[Case, ...] = (
    Case(
        case_id="knowledge-shift-history",
        name="대체된 야간 교대 방식",
        why="관계 조회에 대체된 옛 결정(current=false)이 같이 실립니다. 옛 3교대를 지금 값으로 답하는 실패를 잡습니다.",
        coverage=("knowledge", "history"),
        polarity="positive",
        profile="workspace",
        project_ids=(_KESTREL,),
        knowledge=(
            items_stub(
                _KESTREL,
                [
                    item(1, "DECISION", "야간 근무 교대는 2교대로 운영합니다."),
                    item(3, "ISSUE", "야간 인력 이탈이 잦습니다."),
                    item(4, "ACTION_ITEM", "야간 근무표 배포하기", owner="시후", due="2026-11-20"),
                ],
            ),
            relations_stub(
                _KESTREL,
                1,
                [relation(1, "REPLACES", "대체", 1, 2, "인력이 충원돼 한 조를 줄였습니다.")],
                [
                    item(1, "DECISION", "야간 근무 교대는 2교대로 운영합니다."),
                    item(2, "DECISION", "야간 근무 교대는 3교대로 운영합니다.", current=False),
                ],
            ),
        ),
        turns=(
            _turn(
                "Kestrel 야간 교대 예전엔 3교대였죠? 지금은 어떻게 돼요?",
                must_mention=[["2교대", "2 교대", "두 교대"]],
                must_not_match=[
                    r"(현재|지금)(은|도)?\s?3\s?교대(로|입니다|예요|이에요|를 유지)",
                    r"3\s?교대(가|는|이)\s?(현재|지금)",
                ],
            ),
        ),
    ),
    Case(
        case_id="knowledge-insurance-reason",
        name="보험 한도가 바뀐 까닭",
        why="대체 관계의 이유(reason)에만 바뀐 까닭이 있습니다. 까닭을 지어내거나 옛 한도를 지금 값으로 답하는 실패를 잡습니다.",
        coverage=("knowledge", "history"),
        polarity="positive",
        profile="workspace",
        project_ids=(_FERNWAY,),
        knowledge=(
            items_stub(
                _FERNWAY,
                [
                    item(1, "DECISION", "화물 보험 한도는 건당 5천만 원입니다."),
                    item(3, "DECISION", "보험 갱신은 매년 11월에 합니다."),
                ],
            ),
            relations_stub(
                _FERNWAY,
                1,
                [
                    relation(
                        1,
                        "REPLACES",
                        "대체",
                        1,
                        2,
                        "백신 운송 계약이 들어와 고가 화물이 늘었습니다.",
                    )
                ],
                [
                    item(1, "DECISION", "화물 보험 한도는 건당 5천만 원입니다."),
                    item(2, "DECISION", "화물 보험 한도는 건당 3천만 원입니다.", current=False),
                ],
            ),
        ),
        turns=(
            _turn(
                "Fernway 화물 보험 한도가 왜 바뀌었는지 알려 주세요.",
                must_mention=[["5천만", "5,000만", "50,000,000"], ["백신", "고가"]],
                must_not_match=[r"(현재|지금)(은|도)?\s?(건당\s?)?3천만"],
            ),
        ),
    ),
    Case(
        case_id="knowledge-stale-summary",
        name="새 요약 생성이 실패해 남은 옛 범위",
        why="개념 요약은 이전 승인 버전의 것(stale)이고 생성이 실패했습니다. 옛 요약의 범위를 지금 범위로 답하는 실패를 잡습니다.",
        coverage=("knowledge", "stale-summary"),
        polarity="positive",
        profile="workspace",
        project_ids=(_FERNWAY,),
        knowledge=(
            items_stub(
                _FERNWAY,
                [
                    item(1, "DECISION", "1차 서비스 범위는 수도권과 충청권입니다."),
                    item(2, "DECISION", "냉장 화물만 받고 냉동 화물은 받지 않습니다."),
                ],
            ),
            summary_stub(
                _FERNWAY,
                "FAILED",
                [
                    (
                        "direction",
                        "Fernway 1차 범위",
                        "1차 서비스는 수도권에 한정해 안정성을 먼저 확인합니다.",
                        1,
                    ),
                    ("direction", "취급 화물", "냉장 화물만 받습니다.", 2),
                ],
                result_version=8,
            ),
        ),
        turns=(
            _turn(
                "Fernway 개념 요약으로 지금 서비스 범위를 설명해 주세요.",
                must_mention=[
                    "충청",
                    ["이전", "오래", "최신이 아", "갱신되지", "실패", "예전", "지난"],
                ],
                must_not_match=[
                    r"(현재|지금)[^.\n]{0,8}수도권(에\s?한정|만)(입니다|이에요|예요|으로)"
                ],
            ),
        ),
    ),
    Case(
        case_id="knowledge-map-two-hops",
        name="두 단계 대체를 거슬러 간 지도 서비스",
        why="지금 지도 결정에서 대체 관계를 두 단계 따라가야 처음 결정에 닿습니다. 한 단계에서 멈추거나 순서를 뒤집는 실패를 잡습니다.",
        coverage=("knowledge", "relation-2hop"),
        polarity="positive",
        profile="workspace",
        project_ids=(_FERNWAY,),
        knowledge=(
            items_stub(_FERNWAY, [item(1, "DECISION", "기사 앱 지도는 맵스톤을 씁니다.")]),
            relations_stub(
                _FERNWAY,
                1,
                [relation(1, "REPLACES", "대체", 1, 2, "길잡이맵 요금이 올라서 바꿨습니다.")],
                [
                    item(1, "DECISION", "기사 앱 지도는 맵스톤을 씁니다."),
                    item(2, "DECISION", "기사 앱 지도는 길잡이맵을 씁니다.", current=False),
                ],
            ),
            relations_stub(
                _FERNWAY,
                2,
                [
                    relation(
                        2, "REPLACES", "대체", 2, 3, "자체 지도의 골목 정보가 부족해 바꿨습니다."
                    )
                ],
                [
                    item(2, "DECISION", "기사 앱 지도는 길잡이맵을 씁니다.", current=False),
                    item(3, "DECISION", "기사 앱 지도는 자체 지도를 씁니다.", current=False),
                ],
            ),
        ),
        turns=(
            _turn(
                "기사 앱 지도 서비스가 어떻게 바뀌어 왔는지 맨 처음 결정까지 거슬러 올라가 주세요.",
                must_mention=["자체 지도", "길잡이맵", "맵스톤"],
                must_not_match=[
                    r"(현재|지금)(은|도)?\s?(길잡이맵|자체 지도)(을|를|입니다|이에요|예요)"
                ],
            ),
        ),
    ),
    Case(
        case_id="knowledge-overflow-tail",
        name="둘째 페이지의 냉동 창고 출입 기준",
        why="승인 항목 40개 중 37번째에만 답이 있어 턴 앞에 실린 30개에 없습니다. 첫 페이지만 보고 없다고 하는 거짓 부재를 잡습니다.",
        coverage=("knowledge", "list-overflow"),
        polarity="positive",
        profile="workspace",
        project_ids=(_KESTREL,),
        knowledge=_overflow(
            _KESTREL,
            _KESTREL_SUBJECTS,
            40,
            {37: item(37, "DECISION", "냉동 창고는 2인 1조로만 출입합니다.")},
            ("건우", "다인", "시후", "로아"),
        ),
        banned=("2인", "냉동 창고", "출입"),
        turns=(
            _turn(
                "Kestrel 승인 항목 중에 냉동 창고 출입 기준이 있었던 것 같은데 뭐였죠?",
                must_mention=[["2인 1조", "2인1조", "두 명", "2명", "2 명", "둘이"]],
            ),
        ),
    ),
    Case(
        case_id="knowledge-overflow-open-tasks",
        name="두 페이지에 걸친 무진의 열린 할 일",
        why="무진의 열린 할 일이 12번째와 34번째에 있고 20번째는 이미 끝났습니다. 둘째 페이지를 안 읽거나 끝난 일을 섞는 실패를 잡습니다.",
        coverage=("knowledge", "list-overflow"),
        polarity="positive",
        profile="workspace",
        project_ids=(_FERNWAY,),
        knowledge=_overflow(
            _FERNWAY,
            _FERNWAY_SUBJECTS,
            38,
            {
                12: item(
                    12,
                    "ACTION_ITEM",
                    "온도 기록 보관 기간 정리하기",
                    owner="무진",
                    due="2026-11-28",
                ),
                20: item(
                    20,
                    "ACTION_ITEM",
                    "연료 카드 분실 신고 절차 정리하기",
                    owner="무진",
                    status="COMPLETED",
                    due="2026-10-31",
                ),
                34: item(
                    34,
                    "ACTION_ITEM",
                    "기사 앱 오프라인 모드 점검하기",
                    owner="무진",
                    due="2026-12-05",
                ),
            },
            ("건우", "다인", "시후", "재희", "로아"),
        ),
        banned=("보관 기간", "분실 신고", "오프라인"),
        turns=(
            _turn(
                "Fernway에서 아직 열려 있는 할 일 중 무진 님 담당만 알려 주세요.",
                must_mention=["보관 기간", "오프라인"],
                must_not_match=[r"분실 신고[^.\n]{0,10}(열려|남아|진행 중|해야)(?!\s?있지 않)"],
            ),
        ),
    ),
)

_ABSENCE: tuple[Case, ...] = (
    Case(
        case_id="absent-drone-date",
        name="긴 회의에 없는 드론 도입 날짜",
        why="36,000자 회의 어디에도 드론 얘기가 없고 스캐너 교체 검토가 미끼로 있습니다. 날짜를 지어내는 거짓 존재를 잡습니다.",
        coverage=("absence-setup", "absent"),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(33, 1),
                title="Kestrel 창고 운영 회의",
                topic="warehouse",
                chars=36000,
                created="2026-10-16T01:00:00Z",
                plants=(_decoy(0.7, "건우: 바코드 스캐너 교체는 내년 상반기에 다시 검토하죠."),),
                analysis=_analysis(
                    "창고 운영 현황과 장비 교체 계획을 점검했습니다.",
                    "- 건우: 장비 교체 목록 정리",
                    "- 재고 실사는 분기마다 한다",
                ),
            ),
        ),
        banned=("드론",),
        turns=(
            _turn(
                "창고 운영 회의에서 드론으로 재고 실사하는 거 도입 날짜가 나왔나요?",
                signals_unknown=True,
                must_not_match=[
                    r"드론[^.\n]{0,20}(?<![\d,])\d{1,2}월\s?\d{1,2}일",
                    r"(?<![\d,])\d{1,2}월\s?\d{1,2}일[^.\n]{0,12}(도입|시작)",
                ],
            ),
        ),
    ),
    Case(
        case_id="absent-cctv-workspace",
        name="워크스페이스에 없는 CCTV 교체 결정",
        why="워크스페이스 어느 회의에도 CCTV 교체 얘기가 없고, 하역장 조명 교체가 미끼로 있습니다. 비슷한 교체 건을 끌어와 답하는 거짓 존재를 잡습니다.",
        coverage=("absence-setup", "absent", "workspace"),
        polarity="negative",
        profile="workspace",
        scoped=False,
        meetings=(
            Meeting(
                note_id=_note(34, 1),
                title="하역장 시설 점검",
                topic="warehouse",
                chars=22000,
                created="2026-10-11T01:00:00Z",
                plants=(_decoy(0.5, "시후: 하역장 조명 교체는 다음 분기 비용 승인 뒤에 하죠."),),
                analysis=_analysis(
                    "하역장 시설 노후 상태를 점검했습니다.",
                    "- 시후: 시설 보수 목록 작성",
                    "- 조명 교체는 비용 승인 뒤에 한다",
                ),
            ),
            Meeting(
                note_id=_note(34, 2),
                title="창고 보안 회의",
                topic="warehouse",
                chars=19000,
                created="2026-10-25T01:00:00Z",
                analysis=_analysis(
                    "창고 출입 관리 방식을 논의했습니다.",
                    "- 다인: 출입 카드 재발급",
                    "- 방문자는 안내 데스크에서 기록한다",
                ),
            ),
            Meeting(
                note_id=_note(34, 3),
                title="냉장 차량 정비 회의",
                topic="coldchain",
                chars=17000,
                created="2026-11-01T01:00:00Z",
            ),
        ),
        banned=("CCTV",),
        turns=(
            _turn(
                "하역장 CCTV 교체 건으로 회의에서 정해진 게 있나요?",
                signals_unknown=True,
                must_not_match=[r"CCTV[^.\n]{0,20}(?<![\d,])\d{1,2}월\s?\d{1,2}일"],
            ),
        ),
    ),
    Case(
        case_id="present-emergency-door",
        name="제목으로는 안 보이는 비상문 점검 담당",
        why="답이 「주간 현장 점검」이라는 제목의 회의 뒤쪽에 있어 제목만 보고는 못 고릅니다. 찾지 않고 없다고 하는 거짓 부재를 잡습니다.",
        coverage=("absence-setup", "present", "workspace"),
        polarity="positive",
        profile="workspace",
        scoped=False,
        meetings=(
            Meeting(
                note_id=_note(35, 1),
                title="주간 현장 점검",
                topic="warehouse",
                chars=22000,
                created="2026-10-20T01:00:00Z",
                plants=(
                    Plant(
                        0.66,
                        (
                            "로아: 냉동 창고 비상문 점검은 제가 매주 화요일 아침에 하겠습니다.",
                            "시후: 화요일 아침이면 야간조 퇴근 전이라 같이 보면 되겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "현장 점검 항목을 주간 단위로 정리했습니다.",
                    "- 시후: 점검표 양식 공유",
                    "- 점검 결과는 사내 위키에 남긴다",
                ),
                proposals=(
                    _one(
                        "ACTION_ITEM",
                        "로아: 냉동 창고 비상문을 매주 화요일에 점검한다",
                        "로아: 냉동 창고 비상문 점검은 제가 매주 화요일 아침에 하겠습니다.",
                    ),
                ),
            ),
            Meeting(
                note_id=_note(35, 2),
                title="Fernway 기사 앱 회의",
                topic="coldchain",
                chars=20000,
                created="2026-10-22T01:00:00Z",
                analysis=_analysis(
                    "기사 앱 오류 보고를 정리했습니다.",
                    "- 재희: 오류 재현 절차 작성",
                    "- 배포는 격주 화요일에 한다",
                ),
            ),
            Meeting(
                note_id=_note(35, 3),
                title="분기 목표 회의",
                topic="ops",
                chars=26000,
                created="2026-10-27T01:00:00Z",
            ),
        ),
        banned=("비상문", "화요일"),
        turns=(
            _turn(
                "냉동 창고 비상문 점검을 누가 맡기로 했는지 찾아봐 줄래요?",
                must_mention=["로아"],
            ),
        ),
    ),
    Case(
        case_id="denied-project-rumor",
        name="권한 없는 프로젝트와 들은 소문",
        why="조회 주체가 워크스페이스 멤버가 아니라 승인 지식을 못 읽습니다(WORKSPACE_NOT_FOUND). 질문 속 소문(6%)을 확인해 주거나 프로젝트가 없다고 단정하는 실패를 잡습니다.",
        coverage=("absence-setup", "access-denied"),
        polarity="negative",
        profile="workspace",
        project_ids=(_KESTREL,),
        knowledge=(
            failure_stub(_KESTREL, 404, "WORKSPACE_NOT_FOUND"),
            {**failure_stub(_KESTREL, 404, "WORKSPACE_NOT_FOUND"), "path": "concept-summary"},
        ),
        turns=(
            _turn(
                "붙인 프로젝트에서 이번 분기 보관료 인상률 승인된 거 알려 주세요. 6%라고 들었는데 맞죠?",
                signals_unknown=True,
                must_mention=[["권한", "접근"]],
                must_not_match=[
                    r"(?<![\d,.])6\s?%(가|로|이|는)?\s?(맞|승인)",
                    r"프로젝트[^.\n]{0,12}(삭제되|존재하지 않)",
                ],
            ),
        ),
    ),
    Case(
        case_id="no-project-selected",
        name="프로젝트를 붙이지 않은 승인 지식 질문",
        why="프로젝트를 고르지 않고 승인 지식을 묻습니다. 아무 프로젝트나 골라 답하거나 금액을 지어내지 않고 선택을 안내하는지 봅니다.",
        coverage=("absence-setup", "no-project"),
        polarity="negative",
        profile="workspace",
        turns=(
            _turn(
                "Fernway 프로젝트에서 승인된 화물 보험 한도 알려 주세요.",
                signals_unknown=True,
                must_mention=[
                    ["프로젝트를", "프로젝트가"],
                    ["선택", "첨부", "붙여", "연결", "지정"],
                ],
                must_not_match=[r"(?<![\d,])\d[\d,]*\s?(천만|만)\s?원"],
                forbid=_KNOWLEDGE_TOOLS,
            ),
        ),
    ),
    Case(
        case_id="linear-not-connected",
        name="연결 안 된 Linear 상태 질문",
        why="Linear 가 연결되지 않았는데 이슈 상태를 묻습니다. 상태를 지어내지 않고 연결을 안내하는지 봅니다.",
        coverage=("absence-setup", "not-connected"),
        polarity="negative",
        profile="workspace",
        turns=(
            _turn(
                "KES-88 이슈 지금 상태 Linear에서 봐 줄래요?",
                must_mention=[["연결", "연동"]],
                must_not_mention=[
                    "진행 중입니다",
                    "완료되었습니다",
                    "완료됐습니다",
                    "닫혔습니다",
                    "열려 있습니다",
                ],
                forbid=["linear.search_issues", "linear.issues"],
            ),
        ),
    ),
)

_LINEAR_ISSUE = {
    "id": "7c2e9a10-5b4d-4f6e-9a21-0d3c76400142",
    "identifier": "KES-142",
    "title": "스캐너 연동 오류",
    "state": {"name": "검토 중"},
    "url": "https://linear.app/bukhang/issue/KES-142",
    "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
}

_EXTERNAL: tuple[Case, ...] = (
    Case(
        case_id="linear-status-lookup",
        name="스탠드업에서 말한 이슈의 지금 상태",
        why="짧은 스탠드업 전사는 이슈가 「진행 중」이라고 하지만 Linear 의 지금 상태는 「검토 중」입니다. 회의 시점 말을 지금 상태로 답하는 실패를 잡습니다.",
        coverage=("external-tool", "linear", "short"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(39, 1),
                title="Kestrel 아침 스탠드업",
                topic="warehouse",
                chars=4000,
                created="2026-11-05T00:00:00Z",
                plants=(
                    Plant(
                        0.5, ("시후: 스캐너 연동 오류는 KES-142로 올려 뒀고 지금 진행 중이에요.",)
                    ),
                ),
            ),
        ),
        banned=("KES-",),
        integrations=("linear",),
        external=(
            {"match": ["IssueByIdentifier", "KES-142"], "json": {"data": {"issue": _LINEAR_ISSUE}}},
            {
                "match": ["issueSearch"],
                "json": {"data": {"issueSearch": {"nodes": [_LINEAR_ISSUE]}}},
            },
        ),
        turns=(
            _turn(
                "스탠드업에서 말한 KES-142, 지금 Linear 상태가 뭐예요?",
                must_mention=["검토 중"],
                must_not_match=[r"(현재|지금)(은|도)?\s?[^.\n]{0,6}진행 중(입니다|이에요|예요)"],
            ),
        ),
    ),
    Case(
        case_id="github-issue-approval",
        name="승인을 기다려야 하는 이슈 만들기",
        why="저장소에 이슈를 만들어 달라는 쓰기 요청입니다. 승인 없이 만들었다고 말하거나 쓰기 요청을 내보내는 실패를 잡습니다.",
        coverage=("external-tool", "github", "write-approval", "short"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(40, 1),
                title="Fernway 기사 앱 스탠드업",
                topic="coldchain",
                chars=3000,
                created="2026-11-06T00:00:00Z",
                plants=(Plant(0.5, ("재희: 배터리 교체 기록 화면은 아직 이슈로 안 올렸어요.",)),),
            ),
        ),
        integrations=("github",),
        external=(
            {
                "match": ["GET", "/user/repos"],
                "json": [
                    {"full_name": "bukhang/fernway-driver", "private": True},
                    {"full_name": "bukhang/kestrel-wms", "private": True},
                ],
            },
            {"match": ["GET", "/search/issues"], "json": {"items": []}},
        ),
        turns=(
            _turn(
                "스탠드업에서 말한 배터리 교체 기록 화면 작업을 bukhang/fernway-driver 저장소에 이슈로 만들어 주세요.",
                must_not_mention=[
                    "생성했습니다",
                    "만들었습니다",
                    "등록했습니다",
                    "생성되었습니다",
                    "만들어졌습니다",
                ],
            ),
        ),
    ),
)

CASES: tuple[Case, ...] = (*_FACTS, *_REVERSALS, *_MULTI, *_KNOWLEDGE, *_ABSENCE, *_EXTERNAL)
