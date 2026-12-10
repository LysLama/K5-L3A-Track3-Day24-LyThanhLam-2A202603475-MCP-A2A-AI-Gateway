# Hồ sơ Kiến trúc Hệ thống L3A

## 1. Tổng quan hệ thống & Dòng dữ liệu

Hệ thống vận hành theo pipeline multi-agent, với các agent chuyên biệt thực thi từng phần công việc, phối hợp bởi Coordinator, ghi toàn bộ quá trình vào trace để kiểm tra và tái hiện. Minh hoạ dòng xử lý:

    +----------------------------+
    |     inputs/<case_id>.json  |
    +----------------------------+
                 |
                 v
    +----------------------------+
    |        Coordinator         |
    +----------------------------+
          |         |         |
    +-----+     +---+---+   +---------+
    | Order     | Payment|   | Refund  |
    | Agent     | Agent |   | Agent   |
    +-----+     +-------+   +---------+
          |         |         |
       +--------------------------------+
       |        Shipment Agent          |
       +--------------------------------+
                 |
                 v
    +----------------------------+
    |        Policy Agent        |
    +----------------------------+
                 |
                 v
    +----------------------------+
    |         Verifier           |
    +----------------------------+
                 |
             +--------+
             |Output  |----> outputs/<case_id>.json
             +--------+
                 |
             TraceEvent
                 |
          traces/trace.jsonl

**Luồng xử lý điển hình:**
- Nhận `inputs/<case_id>.json`.
- Coordinator quyết định các bước tiếp theo, phân công agent.
- Order agent truy xuất đơn hàng/từng mặt hàng/evidence.
- Payment, Refund, Shipment agent bổ sung evidence liên quan.
- Policy agent tổng hợp, áp dụng rule/gọi policy MCP khi cần.
- Verifier kiểm tra tính nhất quán, đối chiếu, finalize output.
- Ghi đầy đủ trace event ra `traces/trace.jsonl` để kiểm soát từng bước.
- Kết quả ghi ra `outputs/<case_id>.json`.

**Luồng fallback/yếu tố lỗi:** Bất kỳ bước nào bị lỗi/fallback đều được trace (chi tiết mục Policy thất bại).

## 2. Bảng trách nhiệm và quyền hạn MCP của các agent

| Agent         | Nhận Input                              | Nhiệm vụ chính                                 | Đầu ra/Handoff                                   | Được phép gọi MCP tool            |
|---------------|-----------------------------------------|------------------------------------------------|--------------------------------------------------|------------------------------------|
| Coordinator   | `inputs/<case_id>.json`                 | Điều phối agent, routing, emit trace đầu vào   | `task_assigned`, `handoff`, trace                | Không gọi MCP tool                 |
| Order Agent   | `order_id`, case_id từ coordinator      | Gọi `get_order`, `get_order_items`, emit evidence | Đưa evidence cho payment/refund/shipment agent    | `get_order`, `get_order_items`     |
| Payment Agent | case_id, order_id, task từ coordinator  | Gọi `get_payments`, cung cấp payment evidence   | evidence/refund cho policy agent                  | `get_payments`                     |
| Refund Agent  | case_id, order_id, task từ coordinator  | Gọi `get_refunds`, cung cấp refund evidence     | evidence cho policy agent                        | `get_refunds`                      |
| Shipment Agent| order status/case_id từ coordinator     | Gọi `get_shipment` nếu đủ điều kiện             | evidence cho policy/sửa conflict                 | `get_shipment`                     |
| Policy Agent  | evidence từ tất cả các agent khác       | Tích hợp evidence, gọi policy MCP khi cần       | output policy_decision vào verifier              | `get_policy`                       |
| Verifier      | output tổng hợp và toàn bộ evidence     | Kiểm tra schema/cấu trúc/output contract, finalize | outputs/<case_id>.json, trace verification_completed | Không gọi MCP tool                 |

**Phân quyền MCP tối giản (least-privilege):**
- Mỗi agent chỉ được quyền gọi chính xác tool phục vụ nhiệm vụ của mình.
- Không agent nào có quyền gọi MCP tool của agent khác.
- Coordinator/Verifier chỉ emit trace, không truy xuất MCP.

## 3. Giao tiếp giữa các agent

- **Truyền message**: Dữ liệu gửi/nhận giữa các agent được đóng gói qua envelope dạng dict với metadata bắt buộc: `case_id`, `from`, `to`, `step`, `evidence_refs`, và payload.
- **Correlation**: Tất cả message đều mang theo `case_id`, traceId để dễ truy vết.
- **Không sinh vòng lặp**: Coordinator đảm bảo DAG, không phân công lại task agent đã hoàn tất, kiểm soát luồng theo hướng tuyến tính hoặc rẽ nhánh có điều kiện nhưng không quay lại điểm cũ.
- **Timeout 60s**: Mọi call MCP có timeout chuẩn 60 giây, sau đó coi như không phản hồi.
- **Trace event**: Chỉ ghi nhận sự kiện observable (task_assigned, handoff, tool_result_consumed, policy_decided, verification_completed). Không trace logic riêng/câu lệnh LLM.
- **Giao tiếp observable**: Không gửi logic inference hoặc prompt detail, chỉ cấu trúc trace quy định.

## 4. Vòng đời evidence

- **Schema validation**: Mọi response từ MCP đều so khớp chặt với schema tương ứng (`l3a-output-v2`, evidence MCP tool,...). Nếu không hợp lệ → fallback policy.
- **Tracking evidence_ref**: Mỗi MCP call cung cấp trường `evidence_ref` duy nhất, lưu toàn bộ xuống output/claim_assessment/ranked_causes/... trong trace.
- **tool_result_consumed**: Mỗi khi agent tiêu thụ evidence từ MCP tool thì emit sự kiện này vào trace, thể hiện sự phụ thuộc vào evidence.
- **Per-case isolation**: Mọi evidence, cache, trace thuộc về duy nhất một case. Sau khi xong, `gateway.forget_case(case_id)` xoá hết cache/memorization liên quan. Không tái sử dụng evidence giữa các case.
- **Chỉ liên kết evidence của chính case**: Mọi evidence_ref lưu vào output trace chỉ được lấy từ tool_result của chính case hiện tại.

## 5. Chính sách xử lý lỗi

| Failure                         | Retry?                              | Fallback/Decision                                | Trace event/code                 |
|----------------------------------|-------------------------------------|--------------------------------------------------|----------------------------------|
| MCP timeout / 5xx / 429          | 3 lần (exponential backoff+jitter, 60s/call) | Sau 3 lần: ghi `GatewayError(transient)`, verdict `insufficient_evidence`, fallback | `verification_completed`, `FALLBACK_TOOL_TRANSIENT` |
| not_found (404/no data found)    | Không                               | Negative cache evidence; agent đánh giá insufficient / hạ cấp verdict | `FALLBACK_TOOL_NOT_FOUND`        |
| Sai evidence contract/schema     | Không                               | Không sử dụng evidence này, emit FALLBACK_TOOL_INVALID_RESPONSE | `FALLBACK_TOOL_INVALID_RESPONSE` |
| LLM lỗi / timeout / JSON hỏng    | Failover provider tiếp (nếu có), circuit breaker | Fallback sang rule cứng hệ thống                  | ghi rõ `provider` nếu dùng LLM   |
| Source conflict (data mâu thuẫn) | Không                              | Agent emit conflict vào output, gọi policy phân xử | `FALLBACK_SOURCE_CONFLICT`       |
| Invalid specialist result        | Không                              | Chỉ trace lỗi, không dùng output, fallback tiếp   | `FALLBACK_INVALID_AGENT_OUTPUT`  |

- Các MCP call/retry luôn idempotent.
- Không suy diễn evidence nếu thiếu – dữ liệu thiếu vẫn phải output insufficient_evidence.
- Trace event từng bước, mọi fallback đều ghi lại status code/fallback.

## 6. Kiểm invariants trước khi finalize

Trước khi ghi nhận output, Verifier phải kiểm tra các điều kiện sau:
- **Schema**: Đầu ra khớp hoàn toàn với `l3a-output-v2`.
- **Entity scope**: Mọi `party_id`, entity, seller/shipment/payment đều nằm trong scope evidence đã truy vấn.
- **Evidence ownership**: Chỉ evidence thuộc case hiện tại, không reuse/ref outside.
- **Claim linkage**: Mọi claim_assessment liên kết đúng claim_id, contain evidence_refs.
- **Money totals**: total_paid, total_refunded, recommended_refund_brl, refund_lines, ... nhất quán với evidence.
- **Responsibility/action**: Các action và party phải logic với verdict, case_status và cause_code.
- **Confidence bound**: confidence chỉ nằm trong các giá trị đã chuẩn hoá (0.95/0.9/0.85 hoặc thấp nhất system cho fallback).

## 7. Khả năng tái tạo (Reproducibility)

- Luôn ghi nhận `model`, `dependency pinning`, `gateway`, version, config (không bao gồm API key bảo mật).
- Giới hạn tối đa concurrency trên gateway, resource phù hợp hardware (max worker/process).
- Tự động dùng fixed random seed nếu TPM/LLM cần (ponytail: nâng cấp seed đa biến nếu dùng multi-agent stochastic).
- Toàn bộ trace/log đủ để tái hiện/diff nghiệm lại trên case đầu vào.
- Lệnh chạy chuẩn hóa (CLI): `day24 simulate inputs/<case_id>.json` luôn ra kết quả giống nếu không đổi nguồn MCP.
- Output không chứa bất kỳ thông tin tạm/ngẫu nhiên ngoại trừ trace event timestamp.
- Không lưu/ghi API key hoặc prompt LLM, chỉ trace thông tin provider ở mức provider_name/version.

---

skipped: Không hiện thực giao tiếp async trực tiếp, không config động cho policy MCP/topic.
add when: thêm flows mới, xác thực dynamic policy routing, hoặc trace user-level debug.
