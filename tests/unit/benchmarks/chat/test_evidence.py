"""채점 근거가 모델에게 흘러간 것 중 실행마다 바뀌는 자리만 담는지 봅니다."""

from langchain_core.messages import HumanMessage, ToolMessage

from benchmarks.chat.runtime.evidence import EvidenceCallback
from heymoa.infrastructure.llm.prompts.template import assemble

PROMPT = "지시입니다.\n예시: 베타 출시일은 11월 4일입니다.\n\n{{scope}}"


def _captured() -> list[str]:
    fixed, shared = assemble(PROMPT, {"scope": "범위 근거"})
    captured: list[str] = []
    callback = EvidenceCallback(captured.append)
    batch = [*fixed, *shared, HumanMessage("질문"), ToolMessage("도구 결과", tool_call_id="t1")]
    callback.on_chat_model_start({}, [batch])
    return captured


def test_지시문의_예시_문장은_근거가_아니다() -> None:
    assert not any("11월 4일" in text for text in _captured())


def test_근거_절과_도구_결과는_근거다() -> None:
    assert _captured() == ["범위 근거", "도구 결과"]
