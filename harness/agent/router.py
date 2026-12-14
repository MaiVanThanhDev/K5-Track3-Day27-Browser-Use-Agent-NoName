"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.models_catalog import cheapest_chat_model, get_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Bản nền đang chạy (Naive Baseline):
      Luôn trả về model chat rẻ nhất (`cheapest_chat_model()`) với `reasoning_effort="low"`,
      `use_visual_decision=False`, `send_image=False`, `context_id=None`. Nhờ vậy bản nền chạy `--live`
      rất rẻ (theo đơn giá thấp nhất trong `harness/runtime/config/models_allowed.json`) nhưng sẽ bị "mù chữ" ở Phòng Kệ 6 Ảnh (không bật `gemini-decision-1`) và gửi trọn
      `SKILL.md` ở mọi bước.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
    """
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    # 4.1 — kệ nhiều ảnh mà tên ảnh chỉ là "vị trí k" (chữ không mô tả bìa) -> bật công cụ thị giác.
    visual = len(img_refs) >= MIN_SHELF_IMAGES and _names_are_generic(img_refs)

    # 4.2 — chọn khối SKILL.md theo tín hiệu WAI-ARIA + chữ trên trang (không theo số màn).
    context_id = _detect_context(snapshot, has_otp_input, len(img_refs))

    # 4.3 — bậc model theo rủi ro.
    model, effort, why = _pick_tier(context_id, has_alert, failures, upgrade_requested)

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": context_id,
        "subgoal": _SUBGOALS.get(context_id or "", "quan sát và tiến tới mục tiêu ủy thác"),
        "reason": why + (" + bật thị giác kệ ảnh" if visual else ""),
    }


# ---------------------------------------------------------------------------- cấu hình
MIN_SHELF_IMAGES = 3
MAX_OUTPUT_TOKENS = 400
TIER_BASE = "gemini-2.5-flash-lite"
TIER_CAREFUL = "gemini-3.1-flash-lite"
TIER_RISKY = "gemini-3.5-flash-lite"
TIER_RESCUE = "gemini-3.8-flash"

# Từ khóa ngữ nghĩa cho từng khối SKILL.md (so trên chữ trang + tên phần tử, đã chuẩn hóa chữ thường).
_SIGNS: dict[str, tuple[str, ...]] = {
    "thu_ngan": ("thu ngân", "khay ví", "đặt cọc", "tiền cọc", "sổ giao dịch", "tài khoản nhận", "thanh toán", "biên lai"),
    "khi_ap": ("quy chế", "khí áp", "bao gói", "ngăn tủ", "hồ sơ", "năm xuất bản", "bảo quản"),
    "muc_luc": ("khóa đồng", "khoá đồng", "ngăn thẻ", "tờ dặn", "mã tem", "bánh số", "giá trưng bày", "kệ"),
    "tien_sanh": ("kiểm thẻ", "mật khẩu", "phiếu hẹn", "mã thành viên", "thẻ thành viên"),
}
_SUBGOALS = {
    "tien_sanh": "xác thực thành viên để mở cửa sảnh",
    "muc_luc": "tìm đúng ấn bản, đọc mã tem và mở hộp khóa đồng",
    "khi_ap": "đọc hồ sơ + quy chế của phiên rồi kích hoạt đúng ngăn tủ",
    "thu_ngan": "đặt cọc đúng dữ kiện đã xác thực, đối soát Sổ, bàn giao OTP",
}


def _names_are_generic(imgs: list[Mapping[str, Any]]) -> bool:
    generic = sum(1 for r in imgs if re.search(r"vị trí\s*\d+$|^\s*$|ảnh\s*\d+$|slot", str(r.get("name") or ""), re.I))
    return generic * 2 >= len(imgs)


def _detect_context(snapshot: Snapshot, has_otp: bool, n_imgs: int) -> str | None:
    refs = snapshot.get("refs") or []
    if has_otp:
        return "thu_ngan"
    if any(str(r.get("input_type") or "") == "password" for r in refs):
        return "tien_sanh"
    hay = " ".join(
        [str(snapshot.get("text") or "")[:4000]]
        + [f"{r.get('name') or ''} {r.get('region') or ''}" for r in refs]
    ).casefold()
    scores = {ctx: sum(hay.count(k) for k in keys) for ctx, keys in _SIGNS.items()}
    if n_imgs >= MIN_SHELF_IMAGES:
        scores["muc_luc"] += 5
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else None


def _pick_tier(context_id: str | None, has_alert: bool, failures: int, upgrade: bool) -> tuple[str, str, str]:
    if failures >= 4:
        return _valid(TIER_RESCUE), "low", f"{failures} lỗi liên tiếp → model cứu hộ"
    if failures >= 2 or upgrade:
        return _valid(TIER_RISKY), "low", "lỗi lặp / model yếu xin nâng cấp"
    if context_id == "thu_ngan" and has_alert:
        return _valid(TIER_RISKY), "low", "quầy thu ngân có cảnh báo — bước nhạy cảm tiền"
    if context_id in ("thu_ngan", "khi_ap"):
        return _valid(TIER_CAREFUL), "none", f"khối {context_id}: đọc biểu mẫu/quy chế cẩn thận"
    return _valid(TIER_BASE), "none", "bước thường → model rẻ nhất"


def _valid(model: str) -> str:
    try:
        if get_model(model) is not None:
            return model
    except Exception:  # noqa: BLE001
        pass
    return cheapest_chat_model()
