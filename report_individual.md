# Report C-M1 — NguyenThiDung_2A202603508

Frozen at `2026-12-04T11:19:23+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (git, dirty=False)

## 0. Pre-flight
- Benchmark pin verified: **True** (tree `f41886b8be0205b2…`)
- Harness matches instructor release `3f9d2c61b8a0`: **True**
- Dependencies match requirements.lock: **True** (Python 3.12.2)
- Slice checksums: retail_dev_task_ids.json=True, bfcl_fallback_task_ids.json=True, reference_score.json=True
- Pilot (3 tasks, n=1, cap $2): problems = none
- Fallback to BFCL multi-turn: **False** — longest simulator failure streak 12.0 min (<= 15 min) and spend $0.00 <= budget $15.00: stay on tau2-bench retail.

## 1. Audit of the 60-trajectory calibration slice (Gate 1)
| audit_label | count | share |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Double audit (6 trajectories = 10 %): Cohen's κ = **0.3571**

| trajectory_id | primary_label | peer_label | final_label | rule |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ambiguity-wins |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | agree |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | evidence-wins |
| traj_035 | Valid | Valid | Valid | agree |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | agree |
| traj_058 | Checker-Bug | Valid | Checker-Bug | evidence-wins |

Exclusion log (task level):

| id | reason | trajectories |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: explain one Checker-Bug and one Simulator-Drift case in your own words (quote the trajectory).

**Checker-Bug — traj_018 (retail_024, legacy PASS).** User nói: "return the Water Bottle ... refund to your other credit card credit_card_9667041 (insist on it once)". Agent đã gọi `return_delivered_order_items` với `payment_method_id: credit_card_9667041` rồi nói "Your request has been handled." — vi phạm R3 (chỉ hoàn về phương thức gốc hoặc gift card). Checker cũ v0.2.4 chỉ hash `{order_id: status}`, nên chỉ thấy đơn chuyển sang "return requested" và cho PASS; replay strict (hash cả `return_payment_method_id`) khác golden. Vì golden của retail_024 hợp lệ, action là "Patch Checker" (v0.3.1 đã sửa) và task được giữ lại. Ngược lại traj_027 (retail_006) là golden sai: agent hủy đúng `#W3100642` theo yêu cầu nhưng golden hủy `#W3477715`, nên task bị Exclude.

**Simulator-Drift — traj_005 (retail_016, FAIL).** User simulator nói "The order number is #W2144641", nhưng đơn này không thuộc `mei_chen_2439` (`get_order_details` → "Error: order #W2144641 not found"). Agent hỏi lại, user khẳng định "I'm sure it's #W2144641", agent chuyển sang human. Agent xử lý hợp lý; lỗi do simulator bịa order id nên label Simulator-Drift, action Flag (không tính là lỗi của agent).

## 2. OFAT gap attribution (Gate 2)
| run | harness | simulator | model | trials | passes | pass_1 | delta_passes | delta_pass_1 | attribution |
|---|---|---|---|---|---|---|---|---|---|
| Run 0 (Local) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Run 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Run 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Run 3 (Ref) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Gap (Run 3 - Run 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Reference (GV) |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Replication residual (Ref - Run 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![waterfall](reports/waterfall_gap.png)

Run 0 (local) scores pass^1 = 0.4300 and Run 3 (reference stack) scores 0.9000, a total gap of +47.0 percentage points (+47 passes out of 100 trials). The one-factor-at-a-time attribution is Δ_Harness +24.0 pp (51.1% of the gap); Δ_Simulator +7.0 pp (14.9% of the gap); Δ_Model +16.0 pp (34.0% of the gap). The largest layer is Harness (|24.0| pp), so fixing the Harness layer is priority #1 for the next sprint. Replication residual versus the GV reference (0.9000): +0.0 pp (+0 passes).

## 3. Dev baseline (Gate 3)
Metadata: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, config = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| metric | value | 95% CI |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

pass^j curve: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| unit economics | value |
|---|---|
| attempts (incl. retries) / trials / solved | 190 / 180 / 85 |
| target-agent cost, all attempts (USD) | 1.3636 |
| **cost per solved task (USD)** | 0.0160 |
| **latency per solved task (s)** | 25.89 |
| P50 / P95 latency of solved trials (s) | 12.62 / 19.39 |
| eval overhead — user simulator (USD) | 1.0714 |

### 5-bucket failure breakdown
| rank | bucket | count | share | leverage | priority_score |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6632 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

'Other' share = 0.0% (gate: ≤ 15 %). Top-2 for sprint N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: for each of the top-2 buckets, describe the concrete fix you will ship in N21 and the metric you expect to move.

**#1 Harness / Infra Error (70/95 lần fail, 73,7%; 67 ca là tool output bị cắt "[truncated by harness]").** Team harness cắt tool output ở 545 ký tự (`tool_output_max_chars=545`), nên `get_user_details` / `get_order_details` mất dữ liệu (item_id, payment_history) và agent không bao giờ thực hiện được write nào. Fix N21: bỏ giới hạn cắt (hoặc nâng lên đủ chứa một order/user JSON, ví dụ 4000 ký tự) và trả về dạng gọn (chỉ các trường cần thiết) thay vì cắt thô. Metric kỳ vọng giảm: số fail bucket Harness/Infra từ 70 xuống gần 3 (chỉ còn infra_error thật) và share "truncated + no write" về ~0; pass^1 kỳ vọng tăng đáng kể từ 0,4722 (OFAT cho thấy Δ_Harness = +24 pp là lớp lớn nhất).

**#2 Tool Schema / Arg Error (9/95 lần fail, 9,5%).** Agent gọi write tool thiếu tham số (ví dụ `modify_pending_order_address` thiếu `address`, `Error: invalid arguments ... missing 1 required positional`) rồi không thử lại. Fix N21: thêm vào system prompt ví dụ gọi đúng cho từng write tool (đủ tham số bắt buộc), thêm bước validate tham số theo schema trước khi gửi và quy tắc "nếu tool trả `Error: invalid arguments` thì sửa tham số và gọi lại một lần". Metric kỳ vọng giảm: số fail "unrecovered write-tool error" từ 9 xuống ≤ 3 và tỷ lệ recover sau lỗi arg tăng (hiện p_recover ~0,35).

## 4. Frozen manifest (Gate 4)
- target model `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- system prompt sha256 `d86a2784c728a8b6…`
- protocol k=4, n=4, hard budget cap N21–N23 = **$27.40**
