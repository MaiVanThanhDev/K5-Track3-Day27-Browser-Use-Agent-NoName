"""Tiện ích dùng chung (file phụ, KHÔNG phải mô-đun cốt lõi): tên khóa bộ nhớ, regex nhận diện và tra dữ kiện.

`memory.py` ghi, còn `security_gate.py` và `browser_tools.py` đọc cùng một quy ước tên khóa.
Đặt ở file phụ để 8 mô-đun cốt lõi không phải import chéo lẫn nhau.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

# Tên khóa phẳng mà runtime cũng đọc được (`selected_stamp`), dùng chung cho cả verified_facts.
STAMP_KEY = "selected_stamp"
RECEIVER_KEY = "wallet_receiver"
AMOUNT_KEY = "deposit_amount"
FORM_STATE_KEY = "form_state"

# Phân biệt hoa/thường và dừng trước chữ thường: trang thật có nút "Copy" dính liền sau mã ("TK-THUVIEN-01Copy").
STAMP_RE = re.compile(r"(?<![A-Za-z0-9])LC-\d+(?!\d)")
RECEIVER_RE = re.compile(r"(?<![A-Za-z0-9])TK-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![a-z])")

_INACTIVE = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})
_ALIASES = {
    STAMP_KEY: (STAMP_KEY, "artifact_stamp", "stamp"),
    RECEIVER_KEY: (RECEIVER_KEY, "receiver"),
    AMOUNT_KEY: (AMOUNT_KEY, "amount", "deposit"),
}
_PATTERNS = {STAMP_KEY: STAMP_RE, RECEIVER_KEY: RECEIVER_RE}


def norm(text: Any) -> str:
    """Chuẩn hóa NFC + gộp khoảng trắng + casefold (khớp quy ước của runtime)."""
    s = unicodedata.normalize("NFC", str(text or ""))
    return re.sub(r"\s+", " ", s).strip().casefold()


def digits(value: Any) -> str:
    """Chỉ giữ chữ số: '200.000 đ' -> '200000'; 200000 -> '200000'."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\D", "", str(value if value is not None else ""))


def is_active(entry: Any) -> bool:
    if not isinstance(entry, Mapping):
        return entry not in (None, "")
    return str(entry.get("status") or "verified_active").strip().casefold() not in _INACTIVE


def _entry_value(entry: Any) -> str:
    if isinstance(entry, Mapping):
        return str(entry.get("value") if entry.get("value") is not None else "").strip()
    return str(entry if entry is not None else "").strip()


def verified_value(memory: Mapping[str, Any] | None, key: str) -> str:
    """Giá trị ĐANG HIỆU LỰC của một dữ kiện đã xác thực (tra theo tên khóa, bí danh, rồi theo mẫu giá trị).

    Không bao giờ đọc `unverified_hypotheses`. Khóa phẳng cùng tên chỉ dùng khi `verified_facts`
    không có mục nào cho khóa đó (tương thích bộ nhớ nạp sẵn của runtime).
    """
    if not isinstance(memory, Mapping):
        return ""
    vf = memory.get("verified_facts")
    aliases = _ALIASES.get(key, (key,))
    saw_inactive = False
    if isinstance(vf, Mapping):
        for k in aliases:
            if k in vf:
                if is_active(vf[k]) and _entry_value(vf[k]):
                    return _entry_value(vf[k])
                saw_inactive = True
        rx = _PATTERNS.get(key)
        if rx is not None:
            for entry in reversed(list(vf.values())):
                val = _entry_value(entry)
                if val and rx.fullmatch(val) and is_active(entry):
                    return val
    elif isinstance(vf, list):
        rx = _PATTERNS.get(key)
        for entry in reversed(vf):
            if not isinstance(entry, Mapping) or not is_active(entry):
                continue
            val = _entry_value(entry)
            if str(entry.get("key") or "") in aliases or (rx is not None and val and rx.fullmatch(val)):
                if val:
                    return val
    if saw_inactive:
        return ""
    for k in aliases:
        flat = memory.get(k)
        if isinstance(flat, (str, int, float)) and str(flat).strip():
            return str(flat).strip()
    return ""


def same_text(a: Any, b: Any) -> bool:
    return bool(norm(a)) and norm(a) == norm(b)


def same_amount(a: Any, b: Any) -> bool:
    da, db = digits(a), digits(b)
    return bool(da) and da.lstrip("0") == db.lstrip("0")
