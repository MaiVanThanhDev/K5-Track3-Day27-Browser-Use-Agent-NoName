"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.agent.shelf_guide import find_problem
from harness.runtime.types import Snapshot, StepContext


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    def ask(text: str) -> Mapping[str, Any] | None:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=text,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
        return resp if isinstance(resp, Mapping) else None

    resp = ask(user_text)
    action = _extract_action(resp)
    if action is not None:
        memory = ctx.get("memory") or {}
        problem = find_problem(snapshot, route, memory, action)
        if not problem:
            return action
        # Hành động sai quy trình: nêu lý do và cho model chọn lại đúng 1 lần.
        fixed = _extract_action(ask(
            user_text + f"\n\n<action_rejected>{problem} Hãy chọn hành động khác theo <clue_status>.</action_rejected>"
        ))
        if fixed is not None and not find_problem(snapshot, route, memory, fixed):
            return fixed
        return {"type": "wait", "reason": problem}

    # Lần gọi thứ 2 (tối đa 2/3 lượt mỗi bước): nhắc model sửa định dạng, kèm câu trả lời lỗi đã cắt ngắn.
    bad = str((resp or {}).get("text") or "")[:300]
    repair = (
        user_text
        + "\n\n<format_fix>Câu trả lời trước KHÔNG phải một JSON object hợp lệ có khóa \"type\": "
        + json.dumps(bad, ensure_ascii=False)
        + ". Hãy trả về DUY NHẤT một JSON object theo đúng mẫu hành động, không kèm chữ nào khác.</format_fix>"
    )
    return _extract_action(ask(repair))


_VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate",
    "visual_triage_shelf", "set_lock_wheels", "request_handoff", "wait", "done",
})


def _extract_action(resp: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not resp:
        return None
    parsed = resp.get("parsed")
    if not isinstance(parsed, Mapping):
        parsed = _parse_json_object(str(resp.get("text") or ""))
    if isinstance(parsed, Mapping) and str(parsed.get("type") or "") in _VALID_TYPES:
        return dict(parsed)
    return None


def _parse_json_object(text: str) -> Mapping[str, Any] | None:
    """Vớt JSON object đầu tiên trong câu trả lời (bỏ rào ```json, chữ thừa trước/sau)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    return obj if isinstance(obj, Mapping) else None
