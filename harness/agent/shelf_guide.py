"""Tiện ích phụ (KHÔNG phải mô-đun cốt lõi): theo dõi manh mối ở khu kệ ấn bản & hộp khóa số.

- `build_hint`: nhắc model còn thiếu manh mối gì (dùng trong `compress_context`).
- `find_problem`: phát hiện hành động sai quy trình trước khi trả về (dùng trong `agent_loop`).

Chỉ dựa vào trạng thái quan sát được, không chứa đáp án hay số thứ tự phòng.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent.facts import STAMP_KEY, digits, norm, verified_value

SHELF_CONTEXT = "muc_luc"
_LOCK_CONTROL = re.compile(r"mở chốt|bánh số")
_LOCK_OR_DOOR = re.compile(r"kho[áa]|khóa|^cửa ")


def known_stamp(memory: Mapping[str, Any]) -> str:
    """Mã tem đã xác thực, hoặc ứng viên đã đọc được trên gáy sách (đủ để thử ổ khóa, KHÔNG đủ để điền form tiền)."""
    cand = memory.get("_stamp_candidate")
    return verified_value(memory, STAMP_KEY) or (str(cand.get("value") or "") if isinstance(cand, Mapping) else "")


def expected_code(memory: Mapping[str, Any]) -> str:
    """Mã 3 số = chữ số ngăn kệ + 2 chữ số mã tem; trả rỗng nếu chưa đủ manh mối."""
    code = digits(verified_value(memory, "shelf_digit")) + digits(known_stamp(memory))
    return code if len(code) == 3 else ""


def _lock_is_open_in_view(snapshot: Mapping[str, Any]) -> bool:
    """Cận cảnh ổ khóa đang mở ra (thấy nút bánh số / mở chốt) thì mới xoay mã được."""
    return any(r.get("role") == "button" and _LOCK_CONTROL.search(norm(r.get("name"))) for r in snapshot.get("refs") or [])


def _has_shelf_images(snapshot: Mapping[str, Any]) -> bool:
    return sum(1 for r in snapshot.get("refs") or [] if r.get("role") == "img") >= 3


def _untouched_objects(snapshot: Mapping[str, Any], memory: Mapping[str, Any]) -> list[str]:
    """Đồ vật trong phòng chưa từng được bấm thành công (bỏ hộp khóa và cửa)."""
    log = memory.get("tried_actions_log") or []
    done = {e.get("fingerprint") for e in log if isinstance(e, Mapping) and e.get("ok")}
    return [
        str(r.get("name") or "")
        for r in snapshot.get("refs") or []
        if r.get("role") == "button"
        and norm(r.get("region")) == "căn phòng"
        and r.get("fingerprint") not in done
        and not _LOCK_OR_DOOR.search(norm(r.get("name")))
    ]


def build_hint(snapshot: Mapping[str, Any], route: Mapping[str, Any], memory: Mapping[str, Any], prompt: str) -> str:
    """Một câu nhắc ngắn về manh mối còn thiếu; trả rỗng khi không ở khu kệ ấn bản."""
    if route.get("context_id") != SHELF_CONTEXT:
        return ""
    if known_stamp(memory):
        code = expected_code(memory)
        if code and _lock_is_open_in_view(snapshot):
            return (f"Đã đủ manh mối và ổ khóa đang mở ra trước mặt: trả "
                    f'{{"type":"set_lock_wheels","code":"{code}"}} cho tới khi chốt mở.')
        if code:
            return (f"Đã đủ manh mối, mã khóa là {code}, nhưng ổ khóa CHƯA hiện ra. Bước này hãy click_ref vào hộp khóa "
                    "trong phòng (nếu cận cảnh khác đang mở thì cất nó trước); CHƯA được trả set_lock_wheels.")
        return "Đã có mã tem nhưng chưa có chữ số ngăn kệ: mở ngăn thẻ, kéo ngăn ra và đọc chữ số."
    slot = re.search(r'"vision_shelf_result":\s*"SLOT_(\d+)', prompt)
    if slot:
        return f"CHƯA có mã tem. Bấm nút chọn/rút ấn bản ở vị trí {slot.group(1)} để đọc mã tem trên gáy sách."
    if _has_shelf_images(snapshot):
        return "CHƯA có mã tem. Kệ ảnh đã hiện: trả visual_triage_shelf với mô tả ấn bản đọc từ tờ dặn."
    left = _untouched_objects(snapshot, memory)
    more = " Đồ vật CHƯA bấm: " + ", ".join(f"«{n}»" for n in left) + "." if left else ""
    return ("CHƯA có mã tem và kệ ảnh CHƯA hiện, nên chưa thể mở hộp khóa." + more
            + " Đọc đủ tờ dặn, chữ số ngăn kệ, rồi bật đèn để kệ ảnh hiện ra.")


def find_problem(
    snapshot: Mapping[str, Any], route: Mapping[str, Any], memory: Mapping[str, Any], action: Mapping[str, Any]
) -> str:
    """Lý do hành động sai quy trình, hoặc rỗng nếu hợp lệ."""
    refs = snapshot.get("refs") or []
    kind = str(action.get("type") or "")
    if kind in ("request_handoff", "handoff") and not any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "Trang không có ô mã xác thực của chủ thẻ, nên KHÔNG được bàn giao. Hãy tiếp tục giải phòng này."
    if route.get("context_id") != SHELF_CONTEXT:
        return ""
    if known_stamp(memory):
        if kind == "set_lock_wheels" and not _lock_is_open_in_view(snapshot):
            return "Ổ khóa chưa hiện ra nên chưa xoay được bánh số. Hãy click_ref vào hộp khóa trước."
        return ""
    item = next((r for r in refs if r.get("ref") == action.get("ref")), None) or {}
    if kind == "set_lock_wheels" or (kind == "click_ref" and _LOCK_CONTROL.search(norm(item.get("name")))):
        return "Chưa đọc được mã tem trên gáy sách, nên KHÔNG được đoán mã khóa."
    return ""
