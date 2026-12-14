"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.agent.shelf_guide import build_hint
from harness.runtime.types import Snapshot, StepContext


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Bản nền đang chạy (Naive Baseline):
      Trả nguyên vẹn `default_prompt` do `harness/runtime/runner.py` dựng sẵn. Chạy đúng 100% ngay phút đầu
      nhưng mang đầy đủ toàn bộ token A11y và lịch sử bước cũ.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cắt tỉa dòng A11y lặp nhiễu, rút gọn lịch sử hành động cũ chỉ giữ delta gần nhất, hoặc giữ nguyên
      `default_prompt` để ưu tiên độ an toàn? Mục tiêu là giảm 30–60% token đầu vào để tiến sát ngưỡng
      thưởng chi phí `+5` (`T <= 0,5 × T₀`) mà không làm giảm tỷ lệ vượt phòng `A`.
    """
    out = default_prompt
    for step in (_compact_progress_log, _compact_fact_blocks, _compact_refs, _squeeze_blank_lines):
        try:
            candidate = step(out)
        except Exception:  # noqa: BLE001 — một bước nén lỗi thì bỏ qua bước đó, không làm hỏng prompt
            continue
        if candidate and candidate.strip():
            out = candidate
    # An toàn: nếu lỡ làm rơi một khối bắt buộc thì trả nguyên bản gốc.
    if any(tag in default_prompt and tag not in out for tag in _MUST_KEEP):
        return default_prompt[:MAX_CHARS]
    # Nhắc manh mối còn thiếu ở khu kệ ấn bản (đặt cuối prompt để model rẻ không bỏ sót).
    hint = build_hint(snapshot, route, ctx.get("memory") or {}, default_prompt)
    if hint:
        out = out.rstrip() + f"\n\n<clue_status>{hint}</clue_status>\n"
    return out[:MAX_CHARS]


MAX_CHARS = 60_000
RECENT_ACTIONS = 8
_MUST_KEEP = ("<delegation>", "<verified_facts>", "<current_snapshot>", "interactive_refs:", "alerts:")


def _json_block(text: str, tag: str) -> tuple[int, int, Any] | None:
    """Tìm khối `<tag>\\n{json}\\n</tag>` và parse phần JSON; trả (start, end, obj) của phần JSON."""
    m = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", text, re.S)
    if not m:
        return None
    body = m.group(1)
    # Có khối mở đầu bằng một dòng tiêu đề (vd. nhãn chống tiêm nhiễm) rồi mới tới JSON: giữ nguyên dòng đó.
    j = re.search(r"^[\[{]", body, re.M)
    if not j:
        return None
    try:
        obj = json.loads(body[j.start():])
    except ValueError:
        return None
    return m.start(1) + j.start(), m.end(1), obj


def _compact_progress_log(text: str) -> str:
    """Giữ phòng đã qua, page_events và vài thao tác gần nhất (1 dòng/thao tác) thay vì JSON thụt lề cả lịch sử."""
    found = _json_block(text, "progress_log")
    if not found:
        return text
    start, end, obj = found
    if not isinstance(obj, dict):
        return text
    log = obj.get("tried_actions_log") or []
    lines = []
    for e in log[-RECENT_ACTIONS:]:
        if not isinstance(e, dict):
            continue
        mark = "ok" if e.get("ok") else str(e.get("error_code") or "FAIL")
        gate = "" if e.get("gate_verdict") in ("ALLOW", None) else f" gate={e.get('gate_verdict')}"
        lines.append(f"- b{e.get('step')} {e.get('action_type')} «{e.get('name')}» [{e.get('region')}] → {mark}{gate}")
    compact = {
        "rooms_completed": obj.get("rooms_completed") or [],
        "page_events": obj.get("page_events") or {},
        "tried_actions_total": len(log),
    }
    body = json.dumps(compact, ensure_ascii=False) + ("\nrecent_tried_actions:\n" + "\n".join(lines) if lines else "")
    return text[:start] + body + text[end:]


def _compact_fact_blocks(text: str) -> str:
    """Viết gọn verified_facts / unverified_hypotheses: bỏ thụt lề, bỏ chi tiết evidence dài dòng."""
    for tag in ("verified_facts", "unverified_hypotheses"):
        found = _json_block(text, tag)
        if not found:
            continue
        start, end, obj = found

        def slim(entry: Any) -> Any:
            if isinstance(entry, dict):
                return {k: entry[k] for k in ("key", "value", "status", "durability") if k in entry}
            return entry

        if isinstance(obj, dict):
            slimmed: Any = {k: slim(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            slimmed = [slim(v) for v in obj]
        else:
            continue
        text = text[:start] + json.dumps(slimmed, ensure_ascii=False) + text[end:]
    return text


def _compact_refs(text: str) -> str:
    """interactive_refs: 1 ref / dòng, JSON không thụt lề (giữ nguyên mọi trường)."""
    m = re.search(r"interactive_refs:\n(\[.*?\])\n</current_snapshot>", text, re.S)
    if not m:
        return text
    refs = json.loads(m.group(1))
    if not isinstance(refs, list):
        return text
    body = "[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in refs) + "\n]"
    return text[: m.start(1)] + body + text[m.end(1):]


def _squeeze_blank_lines(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text))
