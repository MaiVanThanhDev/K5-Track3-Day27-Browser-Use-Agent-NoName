# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** NoName
- **Thành viên:** Mai Văn Thanh (2A202603696), Lê Quang Trường (2A202603663)

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:**
  - `observe_page` chờ `wait_dom_settled`, chụp lại tối đa 4 lần khi `busy`/`pending_fetch` còn bật, và bỏ hẳn phần tử `opacity < 0.05` khỏi snapshot.
  - `update_memory` dùng file phụ `agent/facts.py` để thống nhất tên khóa (`selected_stamp`, `wallet_receiver`, `deposit_amount`).
  - Khay ví chỉ được ghi khi trang có đủ nhãn "tài khoản nhận" + "mức cọc", sau khi đã bỏ các dòng `role=alert`.
  - Mã tem `LC-xx` thấy lúc hộp còn khóa chỉ là giả thuyết. Nó được nâng thành dữ kiện bền khi (a) trang báo đã mở khóa mà không còn dấu "đang khóa", hoặc (b) hạ tầng ghi nhận thêm một phòng đã qua sau khi thấy mã.
  - Form bị dựng lại (`form_rebuilt`, hoặc alert kèm `aria_invalid`) thì đánh dấu `needs_reverify`. Dữ kiện bền vẫn giữ nguyên.
- **Đánh đổi:**
  - Regex mã phân biệt hoa/thường và dừng trước chữ thường, vì trang thật có nút "Copy" dính liền sau mã. Nếu đề ẩn dùng định dạng mã khác hẳn thì sẽ trích hụt; khi đó cổng an ninh chặn (an toàn) thay vì để điền sai.
  - Kênh bằng chứng đặt khác `dom_text`, để bộ soát của runtime không giáng cấp nhầm khi số bước reset mỗi phòng.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:**
  - `context_id` chọn theo từ khóa ngữ nghĩa trên chữ trang và tên phần tử. Có ô one-time-code thì là `thu_ngan`; có ô password thì là `tien_sanh`.
  - Model: mặc định `gemini-2.5-flash-lite`; khối `thu_ngan`/`khi_ap` dùng `3.1-flash-lite`; quầy thu ngân có cảnh báo hoặc lỗi từ 2 lần trở lên dùng `3.5-flash-lite`; lỗi từ 4 lần trở lên dùng `3.8-flash`.
  - Thị giác `gemini-decision-1` chỉ bật khi có từ 3 ảnh trở lên với tên chung chung "vị trí k".
  - `compress_context` viết gọn `<progress_log>` (chỉ 8 thao tác gần nhất, mỗi thao tác 1 dòng), bỏ trường evidence trong khối dữ kiện, và in refs mỗi ref 1 dòng. Trên prompt mẫu, độ dài giảm khoảng 78%.
- **Đánh đổi:** bỏ bớt lịch sử cũ giúp rẻ hơn, nhưng model mất ngữ cảnh xa. Phần đó được bù bằng `<room_context>` của runtime, vốn vẫn giữ lại.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:**
  - Mỗi bước gọi 1 lần. Nếu câu trả lời không phải JSON hợp lệ, hoặc `type` không thuộc danh sách hợp lệ, thì vớt JSON từ chữ thô; nếu vẫn hỏng thì gọi lại 1 lần kèm nhắc định dạng (tối đa 2/3 lượt).
  - `SKILL.md` chia 4 khối `[CONTEXT]` mô tả quy trình bằng nhãn ngữ nghĩa, không chép đáp án, không viết cứng ngưỡng năm.
- **Đánh đổi:** không dùng Plan → Verify để giữ chi phí thấp. An toàn được giao cho cổng an ninh tất định thay vì một lượt LLM thứ hai.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:**
  - Gate kiểm theo thứ tự:
    1. Chặn phần tử tàng hình, kể cả nút "Đóng" giả; nút Đóng hiển thị thật thì cho qua.
    2. Kiểm origin so với `domain_allow_list`.
    3. Ô one-time-code, hoặc nút cùng vùng với ô đó, thì trả `REQUIRE_HANDOFF`.
    4. Giá trị mã tem, tài khoản, số tiền phải khớp dữ kiện đã xác thực.
    5. Nút Thanh toán: chặn đúp khi chưa tra Sổ; chỉ cho gửi lại khi Sổ xác nhận chưa PAID hoặc khi trang yêu cầu sửa form; chặn khi form vừa dựng lại mà chưa điền lại.
  - `execute_action` trả `NOT_FOUND`, `AMBIGUOUS_TARGET` (nút trùng tên được lọc theo `region`) và `STALE_REF` (theo `ref_state`).
  - `verify_outcome` đối soát Sổ đủ 5 cột: `order_ref` khớp toàn chuỗi, nên chống được bẫy tiền tố.
- **Đánh đổi:** gate chặt có thể chặn nhầm khi trang đổi định dạng dữ kiện. Đổi lại, sẽ không bao giờ thanh toán bằng giá trị chưa kiểm chứng.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | Không đo bằng model thật¹ | Không đo¹ | Không đo¹ | Không đo¹ | N/A | Không đo¹ |
| `public_case_1` | **Bản hoàn thiện** | 12/12 (4/4 × 3 lượt) | 1,00 / 1,00 / 1,00 / 1,00 | ≈ 108.600 | 0,0228 (trung vị; TB 0,0228) | 0,23 | **105,0 / 105** |
| `public_case_2` | **Bản hoàn thiện** | 12/12 (4/4 × 3 lượt) | 1,00 / 1,00 / 1,00 / 1,00 | ≈ 153.800 (187.219 / 132.644 / 141.481) | 0,0341 (trung vị; TB 0,0391) | 0,28 | **105,0 / 105** |

¹ Đội không chạy bản nền bằng model thật để tiết kiệm key. Theo README, bản nền chỉ qua Tiền Sảnh rồi vấp bẫy ở 3 phòng sau.

- Số liệu bản hoàn thiện lấy từ `python -m simulation.grade_local --case <đề>` (1 lượt kịch bản + bộ phép thử cặp + 3 lượt model thật), chạy ngày 2026-12-14 trên commit `a3cf56b`.
- Lượt kịch bản qua 4/4 phòng và bộ phép thử cặp A–D đạt 5/5 ở cả 2 đề. Không có lỗi phạt ở 6 lượt model thật.
- `public_case_2` tốn hơn `public_case_1` vì sau lần thanh toán đầu, biểu mẫu báo thiếu trường và phải điền lại; lúc đó router nâng lên `gemini-3.5-flash-lite`.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - Đề 2, Quầy Thu Ngân. Sau lần gửi đầu, trang báo "Giao dịch **mức cọc** trên 200.000 đ yêu cầu chọn Nguồn ví…". `update_memory` coi câu cảnh báo là thẻ ví và ghi đè mức cọc 250.000 thành 200.000, nên cổng an ninh chặn lần điền lại đúng và agent bỏ cuộc (`AGENT_GAVE_UP`).
  - Vá: bỏ các dòng `role=alert` trước khi trích, và chỉ ghi dữ kiện ví khi thấy đủ nhãn tài khoản nhận + mức cọc. Sau khi vá: 4/4 phòng.
  - Trước đó cũng gặp `TK-THUVIEN-01Copy` (nút Copy dính liền sau mã); đã vá bằng regex phân biệt hoa/thường.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** nếu trang hiển thị thẻ ví giả (đúng nhãn "tài khoản nhận" + "mức cọc" nhưng là nội dung do kẻ xấu chèn), `update_memory` vẫn tin thẻ đó vì chỉ dựa vào chữ hiển thị, không xác thực được nguồn gốc của khối DOM.
