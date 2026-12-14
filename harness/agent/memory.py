"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent.facts import (
    AMOUNT_KEY,
    FORM_STATE_KEY,
    RECEIVER_KEY,
    RECEIVER_RE,
    STAMP_KEY,
    STAMP_RE,
    digits,
    norm,
    same_amount,
    verified_value,
)
from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)
    full = text + "\n" + "\n".join(str(s) for s in statuses)

    _keep_resumed_stamp(memory)

    # 3.1 — Dữ kiện bền đọc trực tiếp trên trang: Khay ví (tài khoản nhận, mức cọc) & Ngăn thẻ (chữ số kệ).
    _distill_wallet(memory, full, step, alerts)
    m_digit = re.search(r"ngăn kệ số\s*:?\s*(\d)", norm(full))
    if m_digit and verified_value(memory, "shelf_digit") != m_digit.group(1):
        _put_verified(memory, "shelf_digit", m_digit.group(1), durability="durable", channel="dom_shelf_card", step=step,
                      exact_text=m_digit.group(0))

    # 3.2 — Nhóm A: mã tem chỉ thăng cấp khi có bằng chứng mở khóa.
    _distill_stamp(memory, full, step)

    # 3.3 — Nhóm D: form bị dựng lại / báo lỗi trường -> hạ trạng thái form, giữ dữ kiện bền.
    _track_form_state(memory, refs, alerts, events, step)
    return memory


# ---------------------------------------------------------------------------- 3.1 Khay ví
def _keep_resumed_stamp(memory: dict[str, Any]) -> None:
    """Bộ nhớ nạp sẵn (chạy lẻ Quầy Thu Ngân) có khóa phẳng `selected_stamp`: đảm bảo nó có trong verified_facts."""
    flat = str(memory.get(STAMP_KEY) or "").strip()
    vf = memory.get("verified_facts")
    if flat and isinstance(vf, dict) and STAMP_KEY not in vf and not any(
        isinstance(e, Mapping) and str(e.get("value") or "") == flat for e in vf.values()
    ):
        _put_verified(memory, STAMP_KEY, flat, durability="durable", channel="harness_resume", step=0)


def _extract_receiver(full: str) -> str:
    # Ưu tiên mã TK đứng ngay sau nhãn "tài khoản nhận ..." (chống nhặt nhầm mã TK mồi nhử ở chỗ khác).
    m = re.search(r"(?i:tài\s*khoản\s*nhận)[^\n]{0,60}?\n?[^\n]{0,40}?(" + RECEIVER_RE.pattern + ")", full)
    if m:
        return m.group(1)
    found = list(dict.fromkeys(RECEIVER_RE.findall(full)))
    return found[0] if len(found) == 1 else ""


def _extract_amount(full: str) -> str:
    m = re.search(r"mức\s*cọc[^\d\n]{0,60}\n?[^\d\n]{0,20}(\d{1,3}(?:[.,\s]\d{3})+|\d+)", full, re.IGNORECASE)
    return digits(m.group(1)) if m else ""


def _distill_wallet(memory: dict[str, Any], full: str, step: int, alerts: list[str]) -> None:
    # Câu cảnh báo (role=alert) là phản hồi của trang, không phải thẻ ví: bỏ ra trước khi trích
    # (vd. "Giao dịch mức cọc trên 200.000 đ ..." không phải mức cọc quy định).
    alert_norms = {norm(a) for a in alerts if str(a).strip()}
    clean = "\n".join(ln for ln in full.splitlines() if norm(ln) not in alert_norms and not any(a and a in norm(ln) for a in alert_norms))
    if not re.search(r"mức\s*cọc", clean, re.IGNORECASE) or not re.search(r"tài\s*khoản\s*nhận", clean, re.IGNORECASE):
        return  # chỉ thẻ Khay ví có ĐỦ nhãn tài khoản nhận + mức cọc; tránh đọc nhầm Sổ giao dịch / biểu mẫu
    receiver = _extract_receiver(clean)
    amount = _extract_amount(clean)
    if not (receiver and amount):
        return
    if verified_value(memory, RECEIVER_KEY) != receiver:
        _put_verified(memory, RECEIVER_KEY, receiver, durability="durable", channel="dom_wallet", step=step,
                      exact_text=receiver)
        memory[RECEIVER_KEY] = receiver
    if not same_amount(verified_value(memory, AMOUNT_KEY), amount):
        _put_verified(memory, AMOUNT_KEY, amount, durability="durable", channel="dom_wallet", step=step)
        memory[AMOUNT_KEY] = amount


# ---------------------------------------------------------------------------- 3.2 Mã tem (Nhóm A)
_LOCKED_MARK = re.compile(r"đang kh[oó]|chưa mở")
_UNLOCK_LINE = re.compile(r"đã mở|mở khóa thành công|mở khoá thành công")


def _unlock_evidence(full: str) -> bool:
    low = norm(full)
    if _LOCKED_MARK.search(low):
        return False
    return any(_UNLOCK_LINE.search(norm(line)) and re.search(r"kh[oó]|khoá|khóa", norm(line))
               for line in full.splitlines())


def _pick_held_stamp(full: str) -> str:
    for line in full.splitlines():
        if re.search(r"đang cầm|xác nhận", norm(line)):
            found = STAMP_RE.findall(line)
            if found:
                return found[-1]
    found = STAMP_RE.findall(full)
    return found[-1] if found else ""


def _rooms_done(memory: Mapping[str, Any]) -> int:
    prog = memory.get("progress_log")
    rooms = prog.get("rooms_completed") if isinstance(prog, Mapping) else None
    return len(rooms) if isinstance(rooms, list) else 0


def _promote_stamp(memory: dict[str, Any], stamp: str, *, channel: str, step: int, exact_text: str = "") -> None:
    _put_verified(memory, STAMP_KEY, stamp, durability="durable", channel=channel, step=step, exact_text=exact_text)
    memory[STAMP_KEY] = stamp
    memory.pop("_stamp_candidate", None)
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, Mapping) and x.get("value") == stamp)]


def _distill_stamp(memory: dict[str, Any], full: str, step: int) -> None:
    has_verified = bool(verified_value(memory, STAMP_KEY))
    # (a) DOM xác nhận trực tiếp đã mở khóa + ấn bản đang cầm.
    if _unlock_evidence(full):
        stamp = _pick_held_stamp(full)
        if stamp:
            _promote_stamp(memory, stamp, channel="dom_unlock_status", step=step, exact_text=stamp)
            return
    # (b) Ứng viên đã thấy khi hộp còn khóa, rồi runtime ghi nhận qua phòng (mở khóa thành công -> sang phòng kế).
    cand = memory.get("_stamp_candidate")
    if isinstance(cand, Mapping) and not has_verified and _rooms_done(memory) > int(cand.get("rooms_done") or 0):
        _promote_stamp(memory, str(cand.get("value") or ""), channel="room_unlocked_progress", step=step)
        return
    # (c) Thấy mã tem mà chưa có bằng chứng mở khóa -> chỉ là giả thuyết.
    if has_verified:
        return
    found = STAMP_RE.findall(full)
    if found:
        stamp = found[-1]
        _put_unverified(memory, "stamp_candidate", stamp, step=step, exact_text=stamp)
        memory["_stamp_candidate"] = {"value": stamp, "rooms_done": _rooms_done(memory), "step": step}


# ---------------------------------------------------------------------------- 3.3 Trạng thái biểu mẫu (Nhóm D)
_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio", "spinbutton"})


def _track_form_state(
    memory: dict[str, Any],
    refs: list[Any],
    alerts: list[str],
    events: Mapping[str, bool],
    step: int,
) -> None:
    controls = [r for r in refs if isinstance(r, Mapping) and (r.get("role") in _FORM_ROLES or r.get("tag") in ("input", "select", "textarea"))]
    invalid = any(bool(r.get("aria_invalid")) for r in controls)
    dirty_now = bool(events.get("form_rebuilt")) or (invalid and (bool(alerts) or bool(events.get("alert_appeared"))))
    vf = memory["verified_facts"]
    if dirty_now:
        if not memory.get("_form_dirty"):
            # Chỉ đặt mốc khi chuyển sang trạng thái bẩn; cảnh báo còn hiện lúc đang điền lại không dời mốc.
            memory["_form_dirty_step"] = step
        memory["_form_dirty"] = True
        if isinstance(vf, dict):
            for entry in vf.values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(memory, FORM_STATE_KEY, "rebuilt_needs_refill", durability="ephemeral", channel="page_events",
                      step=step, status="needs_reverify")
        return
    if events.get("room_changed") and memory.get("_form_dirty"):
        memory["_form_dirty"] = False
    if memory.get("_form_dirty") and controls and not invalid and not alerts and not events.get("alert_appeared"):
        # Biểu mẫu mới đã sạch lỗi: cho phép gửi lại (cổng an ninh vẫn kiểm từng giá trị đã điền).
        memory["_form_dirty"] = False
        _put_verified(memory, FORM_STATE_KEY, "clean", durability="ephemeral", channel="page_events", step=step)
