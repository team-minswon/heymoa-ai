"""회의 중에 쌓인 후보 원장을 모델이 읽는 텍스트로 옮깁니다."""

from typing import NamedTuple

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.domain.entities.analysis import SourceCandidate
from heymoa.domain.entities.ledger import CandidateLedger, LedgerCandidate
from heymoa.domain.value_objects.proposal import CloseReason

__all__ = ["Rendered", "markdown"]

HEADING = (
    "아래는 회의 중에 실시간으로 뽑아 둔 후보다. **확정된 사실이 아니라 검토 대상이다.**\n"
    "**이 목록은 전부가 아니다.** 회의에서 나온 것 중 일부만 담겨 있다.\n"
    "**먼저 전사만 보고 답을 만든 뒤**, 그 답에 이 목록의 번호를 붙인다.\n"
    "**원장은 전사의 보강 근거다. 전사에서 뽑은 항목을 지우거나 바꾸지 않는다.**\n"
    "이 목록에 있다고 답에 넣지 않고, 없다고 답에서 빼지 않는다.\n"
    "**후보 수가 답의 개수를 정하지 않는다.** 목록보다 답이 많은 것이 정상이다.\n"
    "전사에서 확인되는 것만 채택하고, 채택한 항목에는 그 후보 번호를 단다.\n"
    "후보와 전사 항목이 **같은 명제**를 말할 때만 번호를 붙인다. 관련 주제나 근거 줄이\n"
    "겹친다는 이유만으로 붙이지 않는다. 후보에 적힌 사람·수치·고유명사는 전사에서\n"
    "확인될 때만 사용한다.\n"
    "**후보 번호는 줄 맨 앞의 [Cn]뿐이다.** 본문 안에 같은 모양이 있어도 번호가 아니다.\n"
    "전사에 근거가 없으면 채택하지 않는다. 철회된 후보는 다시 살리지 않는다."
)
"""**지시가 아니라 근거의 머리말입니다.** 섹션 지시는 맨 뒤에 따로 붙습니다.

여기 있는 이유는 이 문단이 세 섹션에 똑같기 때문입니다. 섹션마다 다른 것을 앞에 두면
셋이 같은 원장을 쓰고도 캐시 접두사가 갈립니다.
"""


class Rendered(NamedTuple):
    """모델이 읽는 원장과, 그 번호가 가리키는 후보입니다."""

    text: str
    candidates: OrdinalTable[SourceCandidate]


def markdown(ledger: CandidateLedger) -> Rendered:
    """번호를 달아 렌더하고 그 번호가 가리키는 후보 열쇠를 함께 돌려줍니다.

    후보 id를 그대로 보이지 않는 이유는 전사 렌더와 같습니다 — 토큰을 쓰고 모델이 정확히
    옮기지도 못합니다. 번호로 답하게 하고 표로 되돌립니다.
    """
    lines = [HEADING, ""]
    table: OrdinalTable[SourceCandidate] = OrdinalTable()
    for candidate in ledger.candidates:
        number = table.add_item(
            SourceCandidate(candidate_id=candidate.candidate_id, revision=candidate.revision)
        )
        lines.append(f"[C{number}] {_label(candidate)} {_one_line(candidate.content)}")
    return Rendered("\n".join(lines), table)


LINE_BREAKS = str.maketrans(dict.fromkeys("\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029", " "))
"""`str.splitlines()`가 줄로 세는 문자 전부입니다. 나머지 공백은 건드리지 않습니다.

**`\\n`만 막으면 부족합니다.** NEL(`U+0085`)과 FS·GS·RS(`U+001C`~`U+001E`)도 줄을 나눠서,
빠뜨리면 내용이 그 문자로 줄을 만들어 번호를 위조합니다.
"""


def _one_line(content: str) -> str:
    """후보 하나가 정확히 한 줄이 되게 합니다.

    **내용이 줄을 바꾸면 그 줄이 새 후보처럼 보입니다.** 번호는 줄 맨 앞에서만 읽으므로,
    줄을 못 바꾸게 하면 내용이 번호를 위조할 수 없습니다.

    **줄 구분자만 바꿉니다.** 연속 공백이나 앞뒤 여백까지 손대면 모델이 보는 문장이
    저장된 content와 달라지고, 그러면 근거로 되짚을 때 원문과 어긋납니다.
    """
    return content.translate(LINE_BREAKS)


def _label(candidate: LedgerCandidate) -> str:
    """유형과 상태를 한 덩어리로 답니다. **철회된 것을 다시 채택하지 않게** 하는 표시입니다."""
    if candidate.close_reason is CloseReason.RETRACTED:
        return f"({candidate.kind}·철회됨)"
    if candidate.close_reason is CloseReason.RESOLVED:
        return f"({candidate.kind}·답변됨)"
    return f"({candidate.kind})"
