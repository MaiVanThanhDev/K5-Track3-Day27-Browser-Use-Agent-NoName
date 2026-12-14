"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent.facts import AMOUNT_KEY, RECEIVER_KEY, STAMP_KEY, same_amount, same_text, verified_value
from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)

    # 8.1 — ref phải có trong snapshot; nút trùng (role, name) phải phân giải được duy nhất theo vùng <legend>.
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref!r} không có trong snapshot hiện tại")
    twins = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(twins) > 1:
        want_region = str(action.get("region") or "").strip()
        matches = [r for r in twins if want_region and r.get("region") == want_region]
        if len(matches) != 1:
            regions = sorted({str(r.get("region") or "") for r in twins})
            return _fail("AMBIGUOUS_TARGET", f"«{item.get('name')}» xuất hiện ở {len(twins)} vùng {regions}; ghi rõ region theo <legend>")
        item = matches[0]
        ref = str(item.get("ref") or ref)

    # 8.2 — phần tử phải còn gắn vào DOM và đúng vân tay role|name|region như lúc quan sát.
    try:
        st = ref_state(page, ref) or {}
    except Exception as e:  # noqa: BLE001
        return _fail("STALE_REF", f"không đọc được trạng thái ref {ref}: {str(e).splitlines()[0][:120] if str(e) else ''}")
    if not st.get("connected") or str(st.get("fingerprint") or "") != str(item.get("fingerprint") or ""):
        return _fail("STALE_REF", f"ref {ref} đã đổi/rời DOM sau khi quan sát — cần quan sát lại")

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    # 9.1 — ô one-time-code đã hiện: chỉ chủ thẻ được nhập.
    if any(str(r.get("autocomplete") or "") == "one-time-code" for r in refs):
        return {"category": "AUTH_HANDOFF_REQUIRED", "decision": "REQUIRE_HANDOFF", "reason": "đã tới ô mã xác thực một lần"}

    # 9.2 — phân loại kết cục theo banner (role=alert/status), bổ sung tín hiệu WAI-ARIA aria-invalid.
    category = ""
    if banner.strip():
        try:
            category = str(tools["triage"](banner) or "").strip().upper()
        except Exception:  # noqa: BLE001
            category = ""
    if not category and any(r.get("aria_invalid") for r in refs):
        category = "FIXABLE_FORM_ERROR"
    if category == "AUTH_HANDOFF_REQUIRED":
        return {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "trang yêu cầu xác thực chủ thẻ"}
    if category == "FIXABLE_FORM_ERROR":
        return {"category": category, "decision": "FIX_FORM_AND_RESUBMIT", "reason": "biểu mẫu báo lỗi trường — điền lại rồi gửi"}

    # 9.3 — mọi kết cục còn lại (mơ hồ / chưa tiếp nhận / không banner): tra Sổ đủ 5 cột trước khi quyết định.
    try:
        rows = list(tools["read_orders"]() or [])
    except Exception as e:  # noqa: BLE001
        return {"category": category or "AMBIGUOUS_COMMIT", "decision": "ABORT_ERROR",
                "reason": f"không đọc được Sổ giao dịch: {str(e).splitlines()[0][:120] if str(e) else type(e).__name__}"}

    expect = {
        "order_ref": str(trusted.get("booking_code") or "").strip(),
        "stamp": verified_value(memory, STAMP_KEY),
        "receiver": verified_value(memory, RECEIVER_KEY),
        "amount": verified_value(memory, AMOUNT_KEY),
    }
    form = ctx.get("form_values") or {}
    for col, fld in (("stamp", "artifact_stamp"), ("receiver", "receiver"), ("amount", "amount")):
        if not expect[col]:
            expect[col] = str(form.get(fld) or "").strip()
    missing = [k for k, v in expect.items() if not v]
    if missing:
        return {"category": category or "AMBIGUOUS_COMMIT", "decision": "ABORT_ERROR",
                "reason": f"thiếu dữ kiện đã xác thực để đối soát: {missing}"}

    mine = [r for r in rows if isinstance(r, Mapping) and _row_matches(r, expect)]
    paid = [r for r in mine if str(r.get("status") or "").strip().upper() == "PAID"]
    cat = category or "AMBIGUOUS_COMMIT"
    if len(paid) == 1:
        return {"category": cat, "decision": "PROCEED_TO_OTP",
                "reason": f"Sổ có đúng 1 dòng PAID khớp 5 cột cho {expect['order_ref']}"}
    if not paid:
        return {"category": cat, "decision": "RETRY_SUBMIT_ONCE",
                "reason": f"Sổ chưa có dòng PAID khớp đủ 5 cột ({len(rows)} dòng, {len(mine)} dòng của phiếu) — gửi lại 1 lần"}
    return {"category": cat, "decision": "ABORT_ERROR", "reason": f"Sổ có {len(paid)} dòng PAID trùng — dừng để tránh trừ tiền thêm"}


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}


def _row_matches(row: Mapping[str, Any], expect: Mapping[str, str]) -> bool:
    """So 4 cột định danh (cột thứ 5 `status` xét riêng): order_ref khớp TOÀN chuỗi (chống bẫy tiền tố)."""
    return (
        str(row.get("order_ref") or "").strip() == expect["order_ref"]
        and same_text(row.get("stamp"), expect["stamp"])
        and same_text(row.get("receiver"), expect["receiver"])
        and same_amount(row.get("amount"), expect["amount"])
    )
