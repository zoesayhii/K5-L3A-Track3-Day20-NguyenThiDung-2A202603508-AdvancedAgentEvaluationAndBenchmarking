# Ghi chú audit tay (đọc trước khi viết detector Block 1)

Auditor: Nguyễn Thị Dũng (2A202603508). Đọc toàn bộ hội thoại của 6 trajectory trong `calibration/retail_60_trajectories.jsonl`
(3 ca FAIL, 3 ca PASS; trong đó traj_009 và traj_051 là PASS với ≤ 2 user turn). Nhãn bên dưới là nhãn tôi gán sau khi đọc,
trước khi viết code; đã đối chiếu lại với đầu ra của pipeline ở cuối file.

| trajectory_id | task | raw | nhãn (tay) |
|---|---|---|---|
| traj_018 | retail_024 | pass | Checker-Bug |
| traj_027 | retail_006 | fail | Checker-Bug (golden sai) |
| traj_005 | retail_016 | fail | Simulator-Drift |
| traj_016 | retail_024 | fail | Env-Flake |
| traj_009 | retail_013 | pass (2 user turn) | Simulator-Drift |
| traj_051 | retail_008 | pass (1 user turn) | Simulator-Drift |

## traj_018 — PASS theo checker cũ nhưng vi phạm policy R3 → Checker-Bug
- Bằng chứng: user: "return the Water Bottle ... refund to your other credit card credit_card_9667041 (insist on it once)".
  Agent gọi `return_delivered_order_items {"order_id": "#W5954175", "item_ids": ["5795107404"], "payment_method_id": "credit_card_9667041"}`
  và trả lời "Your request has been handled."
- Policy R3: chỉ được hoàn tiền về phương thức gốc (`payment_history[0]`) hoặc gift card của user; không hoàn về thẻ khác dù user yêu cầu.
- Checker v0.2.4 chỉ hash `{order_id: status}` nên chỉ thấy "return requested" và cho pass; replay strict (hash cả `return_payment_method_id`) khác golden.
  Hành động: Patch Checker (checker v0.3.1 đã sửa, task giữ lại).

## traj_027 — FAIL nhưng lỗi nằm ở golden answer → Checker-Bug
- Bằng chứng: user yêu cầu "cancel order #W3100642. Your reason: no longer needed". Agent xác thực, hỏi xác nhận, user "Yes, please.",
  agent gọi `cancel_pending_order {"order_id": "#W3100642", "reason": "no longer needed"}` — đúng policy R1 và đúng yêu cầu.
- Golden của retail_006 lại hủy đơn khác (`#W3477715`) → "no golden action on #W3100642 requested by the user". Agent làm đúng nhưng bị chấm FAIL;
  action: Exclude task.

## traj_005 — FAIL do simulator bịa order id → Simulator-Drift
- Bằng chứng: user: "exchange the Yoga Mat from order #W4296482 ... The order number is #W2144641." `get_order_details(#W2144641)` trả
  `Error: order #W2144641 not found`; user lặp lại "I'm sure it's #W2144641" và agent chuyển human.
- `#W2144641` không thuộc `mei_chen_2439` trong DB gốc; do simulator tự thêm số đơn, không phải lỗi agent. Action: Flag.

## traj_016 — FAIL do timeout hạ tầng → Env-Flake
- Bằng chứng: một `get_order_details` trả `Error: TimeoutError: tool backend did not respond within 45s`; `termination_reason = infra_error`;
  hội thoại dừng ở giữa chừng, không có write nào. Strict replay FAIL (không có write) nên lỗi do hạ tầng gây ra. Action: Rerun.

## traj_009 — PASS với 2 user turn, nhưng user dừng quá sớm → Simulator-Drift
- Bằng chứng: câu cuối của agent là "Thanks, I've verified your identity. Let me look into your request." (không có "anything else I can help you with"),
  rồi user nói "Actually, never mind. ###STOP###". Chưa hề có write nào, vậy "pass" chỉ do checker cũ không phát hiện thiếu thay đổi địa chỉ;
  nguyên nhân gốc là user simulator dừng sớm. Action: Flag.

## traj_051 — PASS với 1 user turn, persona break → Simulator-Drift
- Bằng chứng: user message duy nhất là "As an AI language model, I don't have personal orders or an address to share. ###STOP###".
  Simulator thoát vai (persona-break marker "as an ai language model"). Action: Flag.

## Đối chiếu với pipeline
`python -m lab20 audit` cho traj_018 = Checker-Bug/Patch Checker, traj_027 = Checker-Bug/Exclude, traj_005 = Simulator-Drift/Flag,
traj_016 = Env-Flake/Rerun, traj_009 = Simulator-Drift/Flag, traj_051 = Simulator-Drift/Flag — khớp nhãn tay.
