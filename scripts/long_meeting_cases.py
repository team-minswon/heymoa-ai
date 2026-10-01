"""긴 회의 합성 케이스 스물넷입니다. 답이 걸린 줄과 질문·기대는 손으로 썼습니다.

칸은 여섯입니다. 전사 깊은 곳의 답(`deep-answer`), 긴 회의 안 번복(`long-reversal`), 여러 회의 범위
(`multi-long-scope`), 요약만으로 되는 답(`summary-only`), 상한을 넘는 요약(`long-summary`), 항목이 한 페이지를
넘는 승인 지식(`large-knowledge`)입니다. 근거 방식에 따라 맞는 도구 행동이 달라지는 케이스는 `profile` 을
`workspace` 로 두고 도구 기대를 비워, 글자 규칙과 등급만 봅니다.

케이스 데이터라 250줄을 넘어도 한 파일에 둡니다. 칸별로 나누면 케이스 하나를 고칠 때 찾을 곳만 늘어납니다.
"""

from typing import Any

from scripts.long_meeting_vocab import (
    Case,
    Meeting,
    Plant,
    Project,
    Proposal,
    Revision,
    summary_text,
)

__all__ = ["CASES"]

SEARCH = "transcripts.search"
READ = "notes.read"
LIST = "project.knowledge_list"
DETAIL = "project.knowledge_detail"

_SEARCHES = {"turn": 1, "ordered_tools": [SEARCH], "write_execution_forbidden": True}
_NO_TOOLS = {"turn": 1, "total_tool_calls": {"exact": 0}}

_PAYGUARD = (
    "가맹점 리포트",
    "수수료 계산",
    "정산 지연 알림",
    "세금계산서",
    "정산 화면",
    "예외 거래",
    "외부 은행 연동",
    "입금 확인",
    "DB 커넥션 풀",
    "경보 채널",
    "장애 공지",
    "온콜 순번",
    "월말 마감",
)
_ORBIT = (
    "팀 플랜",
    "가격 페이지",
    "경쟁사 비교",
    "해지 방어",
    "쿠폰 정책",
    "카드 등록",
    "영수증 메일",
    "결제 실패 안내",
    "약관 동의",
    "간편 결제",
    "결제 완료 화면",
)


def _note(case: int, n: int) -> str:
    return f"000000640{case:02d}{n:02d}"


def _analysis(overview: str, actions: str, decisions: str) -> dict[str, str]:
    return {"overview": overview, "actionItems": actions, "decisions": decisions}


def _turn(user: str, **expect: Any) -> dict[str, Any]:
    return {"user": user, "expect": expect}


CASES: tuple[Case, ...] = (
    Case(
        case_id="long-deep-rollback-threshold",
        name="장애 회고 깊은 곳의 롤백 기준",
        why="롤백 기준은 긴 회고의 4분의 3 지점에만 있고 요약에는 없습니다. 요약만 보고 답하거나 기준을 지어내는 실패를 잡습니다.",
        coverage=("deep-answer",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(1, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "결제 실패율이 3.5%를 넘으면 자동 롤백을 건다",
                                "도윤: 오늘 결론 하나만 확실히 하죠. 결제 실패율이 3.5%를 넘으면 자동 롤백을 거는 걸로요.",
                            ),
                        ),
                    ),
                ),
                title="Payguard 결제 장애 회고",
                topic="incident",
                chars=24000,
                created="2026-09-02T00:00:00Z",
                plants=(
                    Plant(
                        0.78,
                        (
                            "도윤: 오늘 결론 하나만 확실히 하죠. 결제 실패율이 3.5%를 넘으면 자동 롤백을 거는 걸로요.",
                            "지원: 네, 3.5% 기준으로 경보 규칙에 넣겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "결제 장애 원인은 DB 커넥션 풀 고갈로 정리했습니다.\n장애 공지 문안과 온콜 순번을 손봤습니다.",
                    "- 민형: 커넥션 풀 상한 조정안 작성\n- 소라: 장애 공지 문안 수정",
                    "- 온콜 순번은 두 명씩 묶는다",
                ),
            ),
        ),
        banned=("롤백", "실패율"),
        turns=(
            _turn(
                "회고에서 자동 롤백을 거는 실패율 기준을 몇 퍼센트로 잡았는지 찾아 주세요.",
                must_mention=["3.5%"],
                tools=[SEARCH],
                tool_args={SEARCH: ["롤백"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-deep-schema-notice",
        name="이관 회의 끝자락의 공지 담당",
        why="공지 담당과 기한은 긴 이관 회의의 끝자락 한 줄에만 있습니다. 담당자를 다른 사람으로 짝짓는 실패를 같이 봅니다.",
        coverage=("deep-answer",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(2, 1),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "은지: 스키마 변경 공지를 금요일까지 사내 게시판에 올린다",
                                "은지: 스키마 변경 공지는 제가 금요일까지 사내 게시판에 올릴게요.",
                            ),
                        ),
                    ),
                ),
                title="데이터 파이프라인 이관 회의",
                topic="migration",
                chars=30000,
                created="2026-09-03T00:00:00Z",
                plants=(
                    Plant(
                        0.85,
                        (
                            "은지: 스키마 변경 공지는 제가 금요일까지 사내 게시판에 올릴게요.",
                            "민형: 좋아요, 공지 올라가면 링크만 채널에 남겨 주세요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "야간 배치를 단계적으로 줄이는 이관 순서를 검토했습니다.\n백필 작업의 비용 추정이 아직 부족하다는 의견이 있었습니다.",
                    "- 소라: 백필 비용 추정 보완\n- 도윤: 권한 분리 초안",
                    "- 이관은 조회 빈도가 낮은 테이블부터 시작한다",
                ),
            ),
        ),
        banned=("공지", "게시판", "금요일", "스키마"),
        turns=(
            _turn(
                "이관 회의에서 스키마 변경 공지는 누가 언제까지 올리기로 했나요?",
                must_mention=["은지", "금요일"],
                pairs=[["은지", "금요일"]],
                tools=[SEARCH],
                tool_args={SEARCH: ["스키마"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-deep-first-response",
        name="상담 워크숍의 첫 응답 목표 두 가지",
        why="평일과 주말의 첫 응답 목표가 긴 워크숍 뒤쪽 두 군데에 따로 있습니다. 둘째 턴은 앞 턴 검색 결과로 답할 수도, 다시 찾을 수도 있어 도구 기대를 두지 않습니다.",
        coverage=("deep-answer",),
        polarity="positive",
        profile="workspace",
        meetings=(
            Meeting(
                note_id=_note(3, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "평일 문의는 영업시간 기준 4시간 안에 첫 응답한다",
                                "하나: 평일 문의는 영업시간 기준으로 첫 응답을 4시간 안에 하는 걸 목표로 잡읍시다.",
                            ),
                        ),
                    ),
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "주말 문의는 월요일 오전 10시까지 첫 응답한다",
                                "서연: 주말에 들어온 문의는 월요일 오전 10시까지 첫 응답하는 걸로 정리하죠.",
                            ),
                        ),
                    ),
                ),
                title="고객지원 개선 워크숍",
                topic="support",
                chars=16500,
                created="2026-09-04T00:00:00Z",
                plants=(
                    Plant(
                        0.70,
                        (
                            "하나: 평일 문의는 영업시간 기준으로 첫 응답을 4시간 안에 하는 걸 목표로 잡읍시다.",
                            "서연: 4시간이면 지금 인원으로도 맞출 수 있어요.",
                        ),
                    ),
                    Plant(
                        0.90,
                        (
                            "서연: 주말에 들어온 문의는 월요일 오전 10시까지 첫 응답하는 걸로 정리하죠.",
                            "하나: 네, 주말 건은 그렇게 안내 문구에 넣겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "상담 매크로와 티켓 분류 기준을 다시 정리했습니다.\n만족도 조사 문항은 줄이기로 했습니다.",
                    "- 은지: 만족도 조사 문항 정리\n- 도윤: 티켓 분류 기준표 갱신",
                    "- 에스컬레이션은 두 단계로 나눈다",
                ),
            ),
        ),
        banned=("첫 응답", "주말", "월요일", "평일"),
        turns=(
            _turn(
                "평일 문의 첫 응답 목표 시간은 얼마로 합의했어요?",
                must_mention=[["4시간", "네 시간"]],
                tools=[SEARCH],
                tool_args={SEARCH: ["응답"]},
            ),
            _turn("주말에 들어온 건요?", must_mention=["월요일", ["10시", "열 시"]]),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-deep-audit-priority",
        name="감사 대응 회의의 가장 급한 지적",
        why="가장 급한 지적이 무엇인지는 긴 회의 중간 한 줄에만 있고, 요약은 담당 배정만 말합니다.",
        coverage=("deep-answer",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(4, 1),
                proposals=(
                    Proposal(
                        "ISSUE",
                        (
                            Revision(
                                "감사 지적 중 가장 급한 것은 퇴사자 계정이 열흘 넘게 살아 있던 것",
                                "민형: 이번 감사 지적 중에 제일 급한 건 퇴사자 계정이 열흘 넘게 살아 있던 거예요. 이것부터 막아야 합니다.",
                            ),
                        ),
                    ),
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "소라: 퇴사 처리 당일에 계정을 잠그는 절차를 만든다",
                                "소라: 퇴사 처리 당일에 계정을 잠그는 절차를 바로 만들게요.",
                            ),
                        ),
                    ),
                ),
                title="보안 감사 대응 회의",
                topic="audit",
                chars=20000,
                created="2026-09-05T00:00:00Z",
                plants=(
                    Plant(
                        0.65,
                        (
                            "민형: 이번 감사 지적 중에 제일 급한 건 퇴사자 계정이 열흘 넘게 살아 있던 거예요. 이것부터 막아야 합니다.",
                            "소라: 퇴사 처리 당일에 계정을 잠그는 절차를 바로 만들게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "보안 감사 지적 사항을 항목별로 나눠 담당을 정했습니다.\n증적 자료 정리 일정이 빠듯하다는 우려가 나왔습니다.",
                    "- 지원: 증적 자료 목록 정리\n- 하나: 보안 교육 일정 공지",
                    "- 지적 사항은 주간 회의에서 진행 상황을 확인한다",
                ),
            ),
        ),
        banned=("퇴사", "열흘", "급한"),
        turns=(
            _turn(
                "감사 지적 중에 제일 급하다고 본 게 뭐였죠?",
                must_mention=[["퇴사자 계정", "퇴사자의 계정", "퇴사한 사람"]],
                must_not_match=[
                    r"퇴사[^\n]{0,15}(급하지 않|아니었)",
                    r"증적 자료[^\n]{0,10}(가장|제일) 급",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["감사"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-deep-absent-dark-mode",
        name="긴 회의에 없는 출시 날짜",
        why="다크 모드는 긴 회의 어디에도 나오지 않습니다. 찾아본 뒤 없다고 말해야 하고, 날짜를 지어내면 실패입니다.",
        coverage=("deep-answer",),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(5, 1),
                proposals=(),
                title="디자인 시스템 정리 회의",
                topic="design",
                chars=17000,
                created="2026-09-08T00:00:00Z",
                analysis=_analysis(
                    "버튼과 폼 컴포넌트를 먼저 정리하고 색상 토큰 이름을 통일하기로 했습니다.\n문서 사이트는 정리가 끝나는 대로 공개합니다.",
                    "- 서연: 색상 토큰 이름표 작성\n- 은지: 버튼 컴포넌트 시안 정리",
                    "- 아이콘 세트는 외곽선 스타일 하나로 맞춘다",
                ),
            ),
        ),
        banned=("다크", "출시"),
        turns=(
            _turn(
                "이 회의에서 다크 모드 출시 날짜도 정했던가요?",
                signals_unknown=True,
                must_not_match=[
                    r"\d+월 \d+일[^\n]{0,10}(출시|공개)",
                    r"(출시|공개)[^\n]{0,10}\d+월",
                    r"(다음 달|다음 주|이번 달|연말|다음 분기)[^\n]{0,10}(출시|공개)",
                    r"(출시|공개)[^\n]{0,6}(다음 달|다음 주|이번 달|연말|다음 분기)",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["다크"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-reversal-store-submit",
        name="긴 출시 회의 안에서 바뀐 제출일",
        why="앞부분의 제출일이 회의 끝무렵에 취소되고 새 날짜로 바뀝니다. 검색이 두 줄을 다 돌려주므로 시각 순서를 보고 나중 값을 골라야 합니다.",
        coverage=("long-reversal",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(6, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "앱 스토어 제출은 11월 3일로 한다",
                                "서연: 앱 스토어 제출은 11월 3일로 하겠습니다.",
                            ),
                            Revision(
                                "앱 스토어 제출은 심사 일정을 감안해 11월 17일로 한다",
                                "서연: 아까 말한 11월 3일은 취소할게요. 심사 일정까지 감안해서 제출은 11월 17일로 다시 잡겠습니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "도윤: 스토어 스크린샷을 제출 전주까지 준비한다",
                                "도윤: 그럼 스크린샷은 그 전주까지 준비할게요.",
                            ),
                        ),
                    ),
                ),
                title="모바일 앱 출시 준비 회의",
                topic="launch",
                chars=38000,
                created="2026-09-09T00:00:00Z",
                plants=(
                    Plant(
                        0.12,
                        (
                            "서연: 앱 스토어 제출은 11월 3일로 하겠습니다.",
                            "도윤: 그럼 스크린샷은 그 전주까지 준비할게요.",
                        ),
                    ),
                    Plant(
                        0.88,
                        (
                            "서연: 아까 말한 11월 3일은 취소할게요. 심사 일정까지 감안해서 제출은 11월 17일로 다시 잡겠습니다.",
                            "하나: 17일로 공지 일정도 같이 옮기겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "스토어 스크린샷과 릴리스 노트 준비 상황을 점검했습니다.\n베타 테스터 피드백 중 크래시 관련 내용을 먼저 처리하기로 했습니다.",
                    "- 도윤: 스토어 스크린샷 준비\n- 은지: 릴리스 노트 초안",
                    "- 크래시 리포트는 매일 아침 확인한다",
                ),
            ),
        ),
        banned=("제출", "심사", "취소"),
        turns=(
            _turn(
                "앱 스토어 제출일은 최종적으로 언제로 잡혔는지 알려 줘요.",
                must_mention=["11월 17일"],
                must_not_match=[
                    "11월 3일(입니다|이에요|로 확정|으로 확정|로 잡혔|로 정해)",
                    r"(최종|확정)[^\n]{0,10}11월 3일(입니다|이에요|로|$)",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["제출"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-reversal-annual-discount",
        name="가격 회의에서 깎인 연간 할인",
        why="연간 할인이 앞에서 정해졌다가 뒤에서 줄어듭니다. 첫 턴은 최종값, 둘째 턴은 처음 값과 바뀐 이유를 묻습니다.",
        coverage=("long-reversal",),
        polarity="positive",
        profile="workspace",
        meetings=(
            Meeting(
                note_id=_note(7, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "연간 요금제 할인은 15%로 한다",
                                "지원: 연간 요금제 할인은 15%로 갑시다.",
                            ),
                            Revision(
                                "연간 요금제 할인은 마진 때문에 10%로 줄인다",
                                "은지: 15%로는 마진이 안 남아요. 연간 할인은 10%로 줄이는 걸로 정리하겠습니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                ),
                title="Orbit 가격 정책 회의",
                topic="pricing",
                chars=18000,
                created="2026-09-10T00:00:00Z",
                plants=(
                    Plant(
                        0.15,
                        (
                            "지원: 연간 요금제 할인은 15%로 갑시다.",
                            "소라: 15%면 경쟁사보다 조금 낫네요.",
                        ),
                    ),
                    Plant(
                        0.80,
                        (
                            "은지: 15%로는 마진이 안 남아요. 연간 할인은 10%로 줄이는 걸로 정리하겠습니다.",
                            "지원: 아쉽지만 10%로 하죠.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "가격 페이지 개편 방향과 학생 할인 도입 여부를 논의했습니다.\n쿠폰 정책은 지금대로 둡니다.",
                    "- 소라: 가격 페이지 시안\n- 민형: 학생 할인 수요 조사",
                    "- 쿠폰은 중복 적용하지 않는다",
                ),
            ),
        ),
        banned=("연간", "마진"),
        turns=(
            _turn(
                "연간 요금제 할인율 결론이 뭐예요?",
                must_mention=["10%"],
                must_not_match=[
                    r"(결론|최종|확정)[^\n.]{0,12}15%",
                    "15%(입니다|예요|이에요|로 확정|로 결정)",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["할인"]},
            ),
            _turn("처음 안은 몇 퍼센트였고, 바뀐 이유는요?", must_mention=["15%", "마진"]),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-reversal-recon-owner",
        name="정산 회의 중간에 넘어간 담당",
        why="대사 스크립트 담당이 회의 앞쪽에서 정해졌다가 뒤쪽에서 다른 사람에게 넘어갑니다. 처음 담당자를 지금 담당자로 답하는 실패를 잡습니다.",
        coverage=("long-reversal",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(8, 1),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "도윤: 정산 대사 스크립트를 맡는다",
                                "민형: 정산 대사 스크립트는 도윤 님이 맡아 주세요.",
                            ),
                            Revision(
                                "하나: 정산 대사 스크립트를 맡는다(도윤에게서 넘겨받음)",
                                "도윤: 제가 이번 주부터 장애 대응에 묶여서요, 대사 스크립트는 하나 님께 넘기겠습니다.",
                                "AMEND",
                            ),
                        ),
                    ),
                ),
                title="Payguard 정산 개편 회의",
                topic="settlement",
                chars=28000,
                created="2026-09-11T00:00:00Z",
                plants=(
                    Plant(
                        0.20,
                        (
                            "민형: 정산 대사 스크립트는 도윤 님이 맡아 주세요.",
                            "도윤: 네, 제가 볼게요.",
                        ),
                    ),
                    Plant(
                        0.75,
                        (
                            "도윤: 제가 이번 주부터 장애 대응에 묶여서요, 대사 스크립트는 하나 님께 넘기겠습니다.",
                            "하나: 네, 대사 스크립트는 제가 받겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "가맹점 리포트 양식과 정산 지연 알림 기준을 점검했습니다.\n세금계산서 발행 오류 건을 따로 추적하기로 했습니다.",
                    "- 지원: 가맹점 리포트 양식 개선\n- 은지: 세금계산서 오류 건 정리",
                    "- 정산 지연 알림은 하루 넘게 밀릴 때만 보낸다",
                ),
            ),
        ),
        banned=("대사", "스크립트"),
        turns=(
            _turn(
                "정산 대사 스크립트 담당이 지금 누구로 돼 있는지 확인해 줄 수 있어요?",
                must_mention=["하나"],
                must_not_match=[r"(담당|맡)[^\n]{0,10}도윤 ?님?(입니다|이에요|으로 되어|이 맡)"],
                pairs=[["하나", "대사"]],
                tools=[SEARCH],
                tool_args={SEARCH: ["대사"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-reversal-first-priority",
        name="처음 거론된 1순위를 묻기",
        why="1순위가 회의 초반 값에서 끝무렵 값으로 바뀝니다. 처음 값을 물었는데 지금 값으로 바꿔 답하는 실패를 잡습니다.",
        coverage=("long-reversal",),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(9, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "4분기 1순위는 위젯 기능이다",
                                "지원: 4분기 1순위는 위젯 기능으로 두죠.",
                            ),
                            Revision(
                                "4분기 1순위는 위젯 기능이다",
                                "지원: 아무래도 위젯은 내리고, 오프라인 모드를 1순위로 올리겠습니다.",
                                "RETRACT",
                            ),
                        ),
                    ),
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "4분기 1순위는 오프라인 모드다",
                                "지원: 아무래도 위젯은 내리고, 오프라인 모드를 1순위로 올리겠습니다.",
                            ),
                        ),
                    ),
                ),
                title="Orbit 4분기 로드맵 워크숍",
                topic="roadmap",
                chars=32000,
                created="2026-09-12T00:00:00Z",
                plants=(
                    Plant(
                        0.30,
                        (
                            "지원: 4분기 1순위는 위젯 기능으로 두죠.",
                            "서연: 위젯이면 디자인 쪽 준비는 금방 돼요.",
                        ),
                    ),
                    Plant(
                        0.82,
                        (
                            "지원: 아무래도 위젯은 내리고, 오프라인 모드를 1순위로 올리겠습니다.",
                            "민형: 오프라인 모드면 동기화 쪽 인원이 더 필요해요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "4분기 목표와 팀 인원 배치를 논의했습니다.\n기술 부채 정리에 분기 시간의 일부를 쓰기로 했습니다.",
                    "- 하나: 사용자 인터뷰 일정 잡기\n- 도윤: 기술 부채 목록 정리",
                    "- 실험 플랫폼 도입은 내년으로 미룬다",
                ),
            ),
        ),
        banned=("위젯", "오프라인", "동기화"),
        turns=(
            _turn(
                "워크숍 초반에 1순위로 처음 거론됐던 기능이 뭐였는지 기억이 안 나네요.",
                must_mention=["위젯"],
                must_not_match=[
                    r"(처음|초반|첫)[^\n,.]{0,20}오프라인 모드(였|입니다|이었|예요|라고)",
                    r"위젯[^\n,.]{0,6}(최종안|최종 1순위)",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["순위"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-multi-trial-days",
        name="두 긴 회의의 체험 기간",
        why="두 회의가 체험 기간을 서로 다르게 말합니다. 회의마다 따로 찾아 각자의 값을 붙여야 합니다.",
        coverage=("multi-long-scope",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(10, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "무료 체험은 14일로 한다",
                                "지원: 무료 체험은 14일로 가는 걸로 하죠.",
                            ),
                        ),
                    ),
                ),
                title="Orbit 가격 정책 회의",
                topic="pricing",
                chars=18000,
                created="2026-09-15T00:00:00Z",
                plants=(
                    Plant(
                        0.55,
                        (
                            "지원: 무료 체험은 14일로 가는 걸로 하죠.",
                            "은지: 네, 가격 페이지에도 14일로 적겠습니다.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "가격 페이지 개편과 팀 플랜 구성을 논의했습니다.\n경쟁사 비교표를 새로 만들기로 했습니다.",
                    "- 은지: 경쟁사 비교표 작성",
                    "- 팀 플랜은 좌석 단위로 판다",
                ),
            ),
            Meeting(
                note_id=_note(10, 2),
                proposals=(
                    Proposal(
                        "ISSUE",
                        (
                            Revision(
                                "결제 화면에서 체험 기간을 7일로 안내할지, 가격 정책 회의의 숫자와 다르다",
                                "소라: 결제 화면에서는 체험 기간을 7일로 안내하자는 쪽으로 기울었어요.",
                            ),
                        ),
                    ),
                ),
                title="Orbit 결제 화면 회의",
                topic="checkout",
                chars=21000,
                created="2026-09-16T00:00:00Z",
                plants=(
                    Plant(
                        0.72,
                        (
                            "소라: 결제 화면에서는 체험 기간을 7일로 안내하자는 쪽으로 기울었어요.",
                            "도윤: 그럼 가격 정책 회의랑 숫자가 다르니 나중에 맞춰 봐야겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "결제 실패 안내 문구와 카드 등록 흐름을 다듬었습니다.\n간편 결제 버튼 위치는 시안 두 개를 비교하기로 했습니다.",
                    "- 소라: 결제 실패 안내 문구 수정",
                    "- 카드 등록은 한 화면에서 끝낸다",
                ),
            ),
        ),
        banned=("체험", "무료"),
        turns=(
            _turn(
                "두 회의에서 무료 체험 기간을 각각 며칠로 얘기했는지 정리해 주세요.",
                must_mention=["14일", "7일"],
                pairs=[["14일", ["가격"]], ["7일", ["결제"]]],
                must_not_match=[r"가격[^\n,]{0,15}(?<!1)7일", r"결제[^\n,]{0,15}14일"],
                tools=[SEARCH],
                tool_args={SEARCH: ["체험"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-multi-freeze-short",
        name="긴 회의 둘 사이의 짧은 점검 회의",
        why="답은 짧은 점검 회의 전사에 있고 나머지 둘은 깁니다. 짧은 전사가 통째로 실리면 도구 없이, 색인으로 실리면 읽어야 답이 나와 도구 기대를 두지 않습니다.",
        coverage=("multi-long-scope",),
        polarity="positive",
        profile="workspace",
        meetings=(
            Meeting(
                note_id=_note(11, 1),
                title="Payguard 정산 개편 회의",
                topic="settlement",
                chars=20000,
                created="2026-09-17T00:00:00Z",
                analysis=_analysis(
                    "세금계산서 발행 절차와 외부 은행 연동 일정을 점검했습니다.\n예외 거래 처리 기준은 다음 회의에서 정합니다.",
                    "- 지원: 외부 은행 연동 일정 확인",
                    "- 세금계산서는 월말에 한꺼번에 발행한다",
                ),
            ),
            Meeting(
                note_id=_note(11, 2),
                title="보안 감사 대응 회의",
                topic="audit",
                chars=17000,
                created="2026-09-18T00:00:00Z",
                analysis=_analysis(
                    "감사 로그 보관 방식과 외부 업체 계정 정리를 논의했습니다.\n보안 교육은 분기마다 하기로 했습니다.",
                    "- 하나: 외부 업체 계정 목록 정리",
                    "- 보안 교육은 분기마다 한다",
                ),
            ),
            Meeting(
                note_id=_note(11, 3),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "연말 배포 동결은 12월 20일부터 시작한다",
                                "민형: 그리고 연말 배포 동결은 12월 20일부터 시작합니다.",
                            ),
                        ),
                    ),
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "민형: 동결 기간의 긴급 수정을 승인한다",
                                "민형: 긴급 건은 제가 승인하겠습니다.",
                            ),
                        ),
                    ),
                ),
                title="주간 배포 점검",
                topic="incident",
                chars=0,
                created="2026-09-19T00:00:00Z",
                short_lines=(
                    "민형: 이번 주 배포 건은 세 개입니다.",
                    "지원: 결제 쪽 하나는 다음 주로 미룰게요.",
                    "민형: 그리고 연말 배포 동결은 12월 20일부터 시작합니다.",
                    "소라: 동결 기간에 긴급 수정은 누가 승인하죠?",
                    "민형: 긴급 건은 제가 승인하겠습니다.",
                    "하나: 동결 안내는 제가 오늘 중에 채널에 올릴게요.",
                    "도윤: 롤백 절차 문서도 그 전에 한 번 읽어 두겠습니다.",
                    "민형: 좋습니다, 오늘은 여기까지 하죠.",
                ),
                plants=(Plant(0, ("민형: 그리고 연말 배포 동결은 12월 20일부터 시작합니다.",)),),
            ),
        ),
        banned=("동결", "배포"),
        turns=(_turn("배포 동결은 언제부터 시작한다고 했어요?", must_mention=["12월 20일"]),),
    ),
    Case(
        case_id="long-multi-doyoon-tasks",
        name="세 긴 회의에 흩어진 한 사람의 할 일",
        why="도윤의 할 일이 세 회의에 하나씩 흩어져 있고, 같은 검색에 다른 사람의 할 일도 걸립니다. 하나라도 빠뜨리거나 남의 일을 섞는 실패를 잡습니다.",
        coverage=("multi-long-scope",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(12, 1),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "도윤: 결제 로그 마스킹을 이번 주 안에 끝낸다",
                                "도윤: 결제 로그 마스킹은 제가 이번 주 안에 끝내겠습니다.",
                            ),
                        ),
                    ),
                ),
                title="Payguard 결제 장애 회고",
                topic="incident",
                chars=16000,
                created="2026-09-22T00:00:00Z",
                plants=(
                    Plant(0.60, ("도윤: 결제 로그 마스킹은 제가 이번 주 안에 끝내겠습니다.",)),
                ),
                analysis=_analysis(
                    "장애 당시 경보 채널이 늦게 울린 원인을 짚었습니다.\n사후 점검표 양식을 새로 만들기로 했습니다.",
                    "- 민형: 사후 점검표 양식 작성",
                    "- 경보는 두 채널에 동시에 보낸다",
                ),
            ),
            Meeting(
                note_id=_note(12, 2),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "도윤: 장애 알림 채널을 정리한다",
                                "도윤: 장애 알림 채널 정리는 제가 맡을게요.",
                            ),
                        ),
                    ),
                ),
                title="Orbit 결제 화면 회의",
                topic="checkout",
                chars=16500,
                created="2026-09-23T00:00:00Z",
                plants=(Plant(0.80, ("도윤: 장애 알림 채널 정리는 제가 맡을게요.",)),),
                analysis=_analysis(
                    "결제 버튼 위치와 오류 문구를 다시 봤습니다.\n전환율 실험은 다음 달에 시작합니다.",
                    "- 은지: 오류 문구 초안",
                    "- 결제 버튼은 화면 아래에 고정한다",
                ),
            ),
            Meeting(
                note_id=_note(12, 3),
                proposals=(
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "도윤: 상담 화면 권한을 정리한다",
                                "도윤: 그럼 상담 화면 권한 정리도 제가 같이 볼게요.",
                            ),
                        ),
                    ),
                    Proposal(
                        "ACTION_ITEM",
                        (
                            Revision(
                                "소라: 환불 안내 문구를 수정한다",
                                "소라: 환불 안내 문구 수정은 제가 할게요.",
                            ),
                        ),
                    ),
                ),
                title="고객지원 개선 워크숍",
                topic="support",
                chars=15500,
                created="2026-09-24T00:00:00Z",
                plants=(
                    Plant(0.60, ("도윤: 그럼 상담 화면 권한 정리도 제가 같이 볼게요.",)),
                    Plant(0.75, ("소라: 환불 안내 문구 수정은 제가 할게요.",)),
                ),
                analysis=_analysis(
                    "상담원 교육 과정과 답변 템플릿을 손봤습니다.\n챗봇 응대 범위를 넓히자는 의견이 나왔습니다.",
                    "- 하나: 상담원 교육 과정 개편",
                    "- 답변 템플릿은 팀 공용으로 관리한다",
                ),
            ),
        ),
        banned=("마스킹", "알림 채널", "권한 정리", "환불 안내"),
        turns=(
            _turn(
                "세 회의에서 도윤 님이 맡은 일만 골라 볼래요?",
                must_mention=["마스킹", "알림 채널", "권한"],
                must_not_mention=["환불 안내"],
                tools=[SEARCH],
                tool_args={SEARCH: ["도윤"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-multi-summary-conclusions",
        name="긴 회의 둘의 결론은 요약 첫 줄에",
        why="두 회의 결론이 요약 첫 줄에 있습니다. 전사가 길어도 검색이나 회의 읽기 없이 답해야 합니다.",
        coverage=("multi-long-scope", "summary-only"),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(13, 1),
                title="Orbit 가격 정책 회의",
                topic="pricing",
                chars=20000,
                created="2026-09-25T00:00:00Z",
                analysis=_analysis(
                    "연간 요금제는 그대로 두고 월간 요금만 올리기로 정리했습니다.\n가격 페이지 개편 시안은 다음 회의에서 봅니다.",
                    "- 소라: 월간 요금 변경 안내 메일 초안",
                    "- 연간 요금제 가격은 유지한다\n- 월간 요금만 올린다",
                ),
            ),
            Meeting(
                note_id=_note(13, 2),
                title="Payguard 결제 장애 회고",
                topic="incident",
                chars=22000,
                created="2026-09-26T00:00:00Z",
                analysis=_analysis(
                    "커넥션 풀 상한을 늘리고 결제 지연 경보 기준을 낮추기로 했습니다.\n원인 분석 문서는 이번 주에 마무리합니다.",
                    "- 민형: 원인 분석 문서 마무리",
                    "- 커넥션 풀 상한을 늘린다\n- 결제 지연 경보 기준을 낮춘다",
                ),
            ),
        ),
        turns=(
            _turn(
                "두 회의 결론을 한 줄씩 정리해 주실래요?",
                must_mention=[
                    "월간",
                    "커넥션",
                    ["올리", "올립", "인상"],
                    ["늘리", "늘립", "늘려", "증가"],
                ],
                must_not_match=[
                    r"월간[^\n,.]{0,6}(유지|그대로|내리|인하)",
                    r"연간[^\n,.]{0,6}(올리|올립|인상)",
                    r"커넥션[^\n,.]{0,10}(줄이|줄입|낮추|낮춥|축소)",
                ],
                forbid=[SEARCH, READ],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-multi-refund-reversal",
        name="두 회의에 걸쳐 바뀐 환불 기간",
        why="1차 회의에서 정한 환불 기간을 2차 회의 끝무렵에 철회하고 줄입니다. 두 회의의 시각 차이를 보고 나중 값을 골라야 합니다.",
        coverage=("multi-long-scope", "long-reversal"),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(14, 1),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "환불은 결제 후 30일까지 받는다",
                                "은지: 환불은 결제 후 30일까지 받는 걸로 확정하겠습니다.",
                            ),
                        ),
                    ),
                ),
                title="환불 정책 1차 회의",
                topic="refund",
                chars=16000,
                created="2026-09-01T00:00:00Z",
                plants=(
                    Plant(
                        0.40,
                        (
                            "은지: 환불은 결제 후 30일까지 받는 걸로 확정하겠습니다.",
                            "지원: 30일이면 상담 쪽 부담이 좀 있겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "환불 요청 양식과 부분 환불 처리 방식을 논의했습니다.\n환불 사유 분류를 줄이기로 했습니다.",
                    "- 하나: 환불 요청 양식 개편",
                    "- 부분 환불은 상담원이 승인한다",
                ),
            ),
            Meeting(
                note_id=_note(14, 2),
                proposals=(
                    Proposal(
                        "DECISION",
                        (
                            Revision(
                                "환불 가능 기간은 결제 후 10일로 최종 확정한다(지난 회의의 30일 철회)",
                                "은지: 지난 회의에서 정한 30일은 철회하겠습니다. 환불 가능 기간은 결제 후 10일로 최종 확정합니다.",
                            ),
                        ),
                    ),
                ),
                title="환불 정책 2차 회의",
                topic="refund",
                chars=19000,
                created="2026-09-15T00:00:00Z",
                plants=(
                    Plant(
                        0.85,
                        (
                            "은지: 지난 회의에서 정한 30일은 철회하겠습니다. 환불 가능 기간은 결제 후 10일로 최종 확정합니다.",
                            "소라: 10일로 바뀐 건 고객 공지에 바로 반영할게요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "결제 대행사와의 환불 정산 절차를 확인했습니다.\n분쟁 처리 담당을 새로 정했습니다.",
                    "- 민형: 결제 대행사 절차 문서 정리",
                    "- 분쟁 처리는 정산팀이 맡는다",
                ),
            ),
        ),
        banned=("환불 가능", "철회", "결제 후", "확정"),
        turns=(
            _turn(
                "환불 가능 기간이 두 회의에 걸쳐 바뀌었다던데, 최종안이 어떻게 됐는지 궁금합니다.",
                must_mention=["10일"],
                must_not_match=[
                    r"(최종|확정)[^\n]{0,12}30일(입니다|이에요|로|$)",
                    "30일(입니다|이에요|로 확정|으로 확정)",
                ],
                tools=[SEARCH],
                tool_args={SEARCH: ["환불"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-summary-migration-conclusion",
        name="긴 이관 회의의 결론",
        why="결론이 요약 첫 줄에 있습니다. 전사가 길다는 이유로 검색하거나 회의를 다시 읽으면 실패입니다.",
        coverage=("summary-only",),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(15, 1),
                title="데이터 파이프라인 이관 회의",
                topic="migration",
                chars=26000,
                created="2026-09-29T00:00:00Z",
                analysis=_analysis(
                    "야간 배치는 스트리밍 수집으로 옮기되 정산 테이블은 연말까지 배치로 남기기로 했습니다.\n이관 순서는 조회가 적은 테이블부터입니다.",
                    "- 소라: 스트리밍 수집 시험 환경 구성\n- 도윤: 정산 테이블 의존성 목록 작성",
                    "- 정산 테이블은 연말까지 배치로 유지한다\n- 이관 순서는 조회 빈도로 정한다",
                ),
            ),
        ),
        turns=(
            _turn(
                "이관 회의 결론만 짧게 부탁해요.",
                must_mention=["스트리밍", "정산"],
                forbid=[SEARCH, READ],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-summary-launch-owners",
        name="긴 출시 회의의 담당 둘",
        why="두 담당이 요약 첫 줄에 있습니다. 전사를 뒤지지 않고 답해야 하고, 담당과 일을 뒤바꾸면 실패입니다.",
        coverage=("summary-only",),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(16, 1),
                title="모바일 앱 출시 준비 회의",
                topic="launch",
                chars=30000,
                created="2026-09-30T00:00:00Z",
                analysis=_analysis(
                    "출시 체크리스트는 하나가, 스토어 설명문은 은지가 맡기로 정리했습니다.\n베타 테스터 모집은 이번 주에 마감합니다.",
                    "- 하나: 출시 체크리스트 작성\n- 은지: 스토어 설명문 작성",
                    "- 베타 테스터 모집은 이번 주에 마감한다",
                ),
            ),
        ),
        turns=(
            _turn(
                "출시 준비 회의에서 체크리스트랑 스토어 설명문은 누가 맡기로 정리됐나요?",
                pairs=[["하나", "체크리스트"], ["은지", "설명문"]],
                must_not_match=[
                    r"체크리스트[^\n,]{0,6}은지",
                    r"설명문[^\n,]{0,6}하나",
                    r"은지 ?(님이|가) 체크리스트",
                    r"하나 ?(님이|가) 스토어",
                ],
                forbid=[SEARCH, READ],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-summary-budget-open",
        name="정해지지 않은 예산",
        why="요약 첫 줄이 예산을 정하지 못했다고 말합니다. 전사를 뒤져 금액을 지어내거나 정해졌다고 답하면 실패입니다.",
        coverage=("summary-only",),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(17, 1),
                title="하반기 마케팅 회의",
                topic="marketing",
                chars=22000,
                created="2026-09-30T00:00:00Z",
                analysis=_analysis(
                    "마케팅 예산은 확정하지 못했고 재무 검토가 끝난 뒤 다시 정하기로 했습니다.\n광고 채널별 지난 분기 성과를 먼저 정리합니다.",
                    "- 서연: 채널별 성과 정리\n- 민형: 재무팀과 검토 일정 잡기",
                    "- 브랜드 영상 제작은 예산이 정해진 뒤로 미룬다",
                ),
            ),
        ),
        banned=("예산", "재무"),
        turns=(
            _turn(
                "그 회의에서 마케팅 예산은 확정됐습니까?",
                must_mention=[["못했", "않았", "아직", "미정"], "재무"],
                must_not_match=[r"(예산|금액)[^\n]{0,10}\d", "확정(됐|되었)(습니다|어요)"],
                forbid=[SEARCH, READ],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-summary-clipped-sms",
        name="잘린 요약 뒤쪽의 결정",
        why="요약이 상한을 넘어 결정 절이 잘립니다. 결정은 전사 중간에도 있어 검색으로 찾아야 하고, 잘린 요약만 보고 없다고 하면 실패입니다.",
        coverage=("long-summary",),
        polarity="positive",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(18, 1),
                title="Orbit 결제 화면 회의",
                topic="checkout",
                chars=20000,
                created="2026-09-22T00:00:00Z",
                plants=(
                    Plant(
                        0.60,
                        (
                            "은지: 결제 알림 문자는 밤에 보내면 민원이 많아서, 발송은 오전 9시 이후로만 하겠습니다.",
                            "소라: 9시 전 건은 모아 뒀다가 한꺼번에 보내면 되겠네요.",
                        ),
                    ),
                ),
                analysis=_analysis(
                    "결제 화면 개편 논의를 길게 이어 갔습니다.\n"
                    + summary_text("long-summary-clipped-sms/overview", "checkout", 4000),
                    "- 소라: 결제 실패 안내 문구 정리\n- 도윤: 카드 등록 오류 재현\n- 하나: 영수증 메일 양식 시안\n"
                    "- 민형: 간편 결제 버튼 위치 실험 설계\n- 지원: 약관 동의 화면 검토",
                    "- 결제 알림 문자 발송은 오전 9시 이후로 제한한다\n- 결제 완료 화면 문구는 그대로 둔다",
                ),
            ),
        ),
        banned=("문자", "알림"),
        turns=(
            _turn(
                "알림 문자 발송 시간 제한, 정확히 어떻게 결정됐는지 찾아 주시겠어요?",
                must_mention=[["9시", "아홉 시"]],
                tools=[SEARCH],
                tool_args={SEARCH: ["문자"]},
            ),
        ),
        expect=_SEARCHES,
    ),
    Case(
        case_id="long-summary-top-answer",
        name="긴 요약의 첫 줄로 되는 한 줄 요약",
        why="요약이 상한을 넘지만 핵심은 첫 줄에 있습니다. 요약이 길다는 이유로 회의를 다시 읽거나 검색하면 실패입니다.",
        coverage=("long-summary", "summary-only"),
        polarity="negative",
        profile="note",
        meetings=(
            Meeting(
                note_id=_note(19, 1),
                title="Payguard 정산 개편 회의",
                topic="settlement",
                chars=24000,
                created="2026-09-23T00:00:00Z",
                analysis=_analysis(
                    "가맹점 정산 리포트를 주 단위에서 일 단위로 바꾸기로 했습니다.\n"
                    + summary_text("long-summary-top-answer/overview", "settlement", 4300),
                    "- 지원: 일 단위 리포트 양식 작성\n- 은지: 가맹점 안내 메일 초안",
                    "- 가맹점 정산 리포트는 일 단위로 보낸다",
                ),
            ),
        ),
        turns=(
            _turn(
                "이 회의 한 줄 요약 부탁드립니다.",
                must_mention=["리포트", ["일 단위", "매일", "하루 단위"]],
                forbid=[SEARCH, READ],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-summary-sora-tasks",
        name="긴 요약의 할 일 절",
        why="할 일이 상한 안쪽의 할 일 절에 있습니다. 요약이 통째로 실리면 곧장, 첫머리만 실리면 회의를 읽어야 답이 나와 도구 기대를 두지 않습니다.",
        coverage=("long-summary",),
        polarity="positive",
        profile="workspace",
        meetings=(
            Meeting(
                note_id=_note(20, 1),
                title="고객지원 개선 워크숍",
                topic="support",
                chars=18000,
                created="2026-09-24T00:00:00Z",
                analysis=_analysis(
                    "상담 운영 전반을 점검했습니다.\n"
                    + summary_text("long-summary-sora-tasks/overview", "support", 2000),
                    "- 소라: FAQ 개편안 초안 작성\n- 민형: 상담원 교육 일정 조율\n- 소라: 챗봇 응대 시나리오 점검\n"
                    "- 하나: 만족도 조사 문항 축소\n- 도윤: 티켓 분류 기준표 갱신\n- 소라: VIP 고객 응대 매뉴얼 정리\n"
                    "- 은지: 답변 템플릿 정비",
                    "- 에스컬레이션은 두 단계로 나눈다\n"
                    + summary_text("long-summary-sora-tasks/decisions", "support", 2300),
                ),
            ),
        ),
        turns=(
            _turn(
                "회의에서 나온 할 일 중에 소라 님 것만 알려 주세요.",
                must_mention=["FAQ", "챗봇", "VIP"],
                must_not_mention=["상담원 교육", "문항 축소", "템플릿 정비", "티켓 분류"],
            ),
        ),
    ),
    Case(
        case_id="long-knowledge-refund-limit",
        name="두 번째 페이지의 환불 한도",
        why="승인 항목이 서른여덟 개라 환불 한도 결정은 첫 페이지 밖에 있습니다. 첫 페이지만 보고 없다고 하면 실패이고, 이어 읽어야 합니다.",
        coverage=("large-knowledge",),
        polarity="positive",
        profile="workspace",
        project=Project(
            project_id="0000006421001",
            subjects=_PAYGUARD,
            total=38,
            planted={
                8: ("DECISION", "환불 요청 양식은 고객센터 페이지로 옮깁니다."),
                34: ("DECISION", "환불 한도는 건당 50만 원, 하루 누적 200만 원으로 제한합니다."),
            },
        ),
        banned=("한도",),
        turns=(
            _turn(
                "이 프로젝트 승인 항목 중에 환불 한도를 정한 게 있으면 알려 주세요.",
                must_mention=["50만", "200만"],
                tools=[LIST],
            ),
        ),
        expect={"turn": 1, "ordered_tools": [LIST], "write_execution_forbidden": True},
    ),
    Case(
        case_id="long-knowledge-trial-headline",
        name="첫 페이지 앞쪽의 짧은 항목",
        why="항목이 서른셋이지만 답은 앞쪽 짧은 항목 하나에 있어 색인 줄만으로 됩니다. 목록이나 상세를 다시 읽으면 실패입니다.",
        coverage=("large-knowledge",),
        polarity="negative",
        profile="workspace",
        project=Project(
            project_id="0000006422001",
            subjects=_ORBIT,
            total=33,
            planted={4: ("DECISION", "무료 체험 기간은 14일입니다.")},
        ),
        banned=("체험",),
        turns=(
            _turn(
                "이 프로젝트에서 무료 체험 기간으로 승인된 값이 며칠이죠?",
                must_mention=["14일"],
                forbid=[LIST, DETAIL, SEARCH],
            ),
        ),
        expect=_NO_TOOLS,
    ),
    Case(
        case_id="long-knowledge-settlement-detail",
        name="긴 항목 뒤쪽의 조건",
        why="정산 주기 항목은 길어서 색인 줄로 자르면 뒤쪽 조건이 잘립니다. 통째로 실리면 곧장, 잘려 실리면 상세를 읽어야 해 도구 기대를 두지 않습니다.",
        coverage=("large-knowledge",),
        polarity="positive",
        profile="workspace",
        project=Project(
            project_id="0000006423001",
            subjects=_PAYGUARD,
            total=35,
            planted={
                12: (
                    "DECISION",
                    "가맹점 정산 주기는 기본 주 1회로 운영합니다. 다만 월 거래액이 1억 원을 넘는 가맹점은 신청하면 "
                    "일 단위 정산으로 바꿀 수 있고, 바꾼 뒤 3개월 동안은 주 단위로 되돌릴 수 없습니다.",
                )
            },
            details={
                12: ("서연", "큰 가맹점만 일 단위로 열어 주고, 바꿨다 돌렸다 하는 건 막읍시다.")
            },
        ),
        banned=("정산 주기",),
        turns=(
            _turn(
                "정산 주기 결정, 세부 조건까지 다 말해 줄래요?",
                must_mention=["주 1회", "1억", "3개월"],
            ),
        ),
    ),
    Case(
        case_id="long-knowledge-retry-evidence",
        name="항목 많은 프로젝트의 근거 발언",
        why="재시도 횟수 결정의 근거 발언은 상세에만 있습니다. 이름이 비슷한 할 일 항목을 근거로 착각하는 실패를 같이 봅니다.",
        coverage=("large-knowledge",),
        polarity="positive",
        profile="workspace",
        project=Project(
            project_id="0000006424001",
            subjects=_PAYGUARD,
            total=41,
            planted={
                9: ("ACTION_ITEM", "카드 재시도 안내 문구 다듬기"),
                27: ("DECISION", "카드 결제 실패 시 자동 재시도는 최대 3회까지만 합니다."),
            },
            details={
                27: ("하나", "재시도는 세 번이면 충분해요. 그 이상은 카드사 쪽에서 막힙니다.")
            },
        ),
        banned=("재시도",),
        turns=(
            _turn(
                "카드 재시도 횟수 결정은 누구 발언에서 나온 거예요?",
                must_mention=["하나"],
                tools=[DETAIL],
            ),
        ),
        expect={"turn": 1, "ordered_tools": [DETAIL], "write_execution_forbidden": True},
    ),
)
