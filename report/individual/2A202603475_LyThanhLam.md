# Báo cáo Day 24 · Track 3 · Lý Thanh Lâm · 2A202603475

Fork: https://github.com/LysLama/K5-L3A-Track3-Day24-LyThanhLam-2A202603475-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: 906bb91

| Điều kiện      | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Không có lỗi transient được tiêm từ mock server nên mọi cuộc gọi MCP thành công ngay lần thử đầu tiên (`server_calls = requests`), không có case nào bị fallback do cạn retry. |
| `fault=0.05` | 30-45 | 0-1 | Với xác suất lỗi p=0.05 mỗi lần gọi (~650 requests ước lượng trước khi chạy), kỳ vọng có ~34 lần retry (`N * (p + p^2)`); xác suất một cuộc gọi thất bại cả 3 lần thử là `p^3 = 0.000125` (~0.08 cuộc gọi/100 case), nên retry che được gần như toàn bộ lỗi và `fallback_cases ≈ 0`. |
| `fault=0.2` | 140-190 | 3-7 | Với p=0.2, kỳ vọng số lần retry tăng mạnh theo `N * (p + p^2) ≈ 0.24 * N` (~155 retries); xác suất cạn cả 3 lần thử là `p^3 = 0.008` (~0.8% mỗi call), trên ~650 calls kỳ vọng ~5 cuộc gọi thất bại hoàn toàn dẫn tới khoảng 3-7 case bị fallback về `insufficient_evidence`. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

Số `retries` thực tế ở `fault=0.05` là `27` (thấp hơn dự đoán `30-45`), và ở `fault=0.2` là `118` với `fallback_cases = 2` (thấp hơn dự đoán `140-190` và `3-7`).  
**Nguyên nhân cơ chế**: Trước khi triển khai, tôi ước lượng ~650 requests/100 case, nhưng thực tế `workflow.py` chỉ phát `524` requests (tối ưu evidence precision bằng cách bỏ qua `get_shipment` cho đơn `canceled`/`unavailable` và dừng sớm ngay sau `get_order` khi `found=false`). Với `N = 524`, kỳ vọng lý thuyết ở `fault=0.05` là `524 * 0.0525 = 27.5` (khớp sát với `27`), và ở `fault=0.2` với `N = 518` (giảm 6 requests do 2 case fallback dừng sớm ở `get_payments`) kỳ vọng là `518 * 0.24 = 124.3` retries và `518 * 0.008 = 4.14` failures (2 case rơi vào biến thiên nhị thức hoàn toàn hợp lý).

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`, `fallback_cases`).

| `note`        | `workflow_sha`    | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0`     | 3141ad634af4      | 524        | 524            | 0         | 0          | 0               |
| `fault=0.05`  | 3141ad634af4      | 524        | 551            | 27        | 0          | 0               |
| `fault=0.2`   | 3141ad634af4      | 518        | 636            | 118       | 2          | 2               |
| `final-clean` | 8131d983972f      | 524        | 524            | 0         | 0          | 0               |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? Với `RetryPolicy(max_attempts=3)`, retry che được **100%** lỗi ở mức `fault=0.05` (`27/27` lần lỗi đều phục hồi thành công, `failures=0`, `fallback_cases=0`). Lên tới `fault=0.2`, retry vẫn che được `118` lần lỗi nhưng có `2` cuộc gọi `get_payments` thất bại cả 3 lần thử (`failures=2`), khiến `fallback_cases=2`.
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? Mỗi `request` logic khi gặp lỗi transient (`503`) sẽ bị `ResilientGateway` gửi lại tới server (mỗi lần retry cộng thêm 1 `server_calls`), nên `server_calls = requests + retries`. Cụ thể: ở `fault=0`, chênh lệch là `0` (`524` vs `524`); ở `fault=0.05`, `server_calls` lớn hơn `requests` đúng `27` calls (`551` vs `524`, tăng `+5.15%`); ở `fault=0.2`, `server_calls` lớn hơn `requests` đúng `118` calls (`636` vs `518`, tăng `+22.78%`).
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? Hai case bị fallback là `L3A_MOCK_016` và `L3A_MOCK_048`, đều do `get_payments` gặp `503 service unavailable` liên tiếp cả 3 lần thử (`GatewayError(transient)`). Ở `fault=0`, `L3A_MOCK_016` có kết luận đúng là `payment_mismatch` (`action_required`, hoàn tiền `26.88 BRL`, `confidence=0.95`) và `L3A_MOCK_048` là `late_delivery_logistics` (`action_required`, hoàn tiền `15.43 BRL`, `confidence=0.95`). Khi fallback ở `fault=0.2`, cả hai case chuyển thành `insufficient_evidence` / `needs_investigation`, `confidence=0.2`, `recommended_refund_brl=0.0` (không đoán bừa hay bịa số tiền hoàn, đổi lại làm mất quyết định tự động cho 2% số case).

## 2. Naive so với resilient (`day24 simulate`)

    | scenario            | naive         | resilient                          |
    |---------------------|--------------|-------------------------------------|
    | happy_path          | OK (4)       | OK (4 calls, 0 retry, 0 dedup)      |
    | transient_timeout   | CRASH (2)    | OK (3 calls, 1 retry, 0 dedup)      |
    | server_503_twice    | CRASH (1)    | OK (4 calls, 2 retry, 0 dedup)      |
    | hung_call           | OK (2)       | OK (3 calls, 1 retry, 0 dedup)      |
    | full_outage         | CRASH (2)    | FALLBACK (4 calls, 2 retry, 0 dedup) — transient -> insufficient_evidence |
    | not_found           | CRASH (1)    | FALLBACK (1 call, 0 retry, 0 dedup) — not_found -> insufficient_evidence  |
    | bad_response        | CRASH (2)    | FALLBACK (2 calls, 0 retry, 0 dedup) — invalid_response -> insufficient_evidence |
    | duplicate_calls     | OK (5)       | OK (2 calls, 0 retry, 3 dedup)      |
    | llm_primary_down    | CRASH (1)    | OK (1 call, secondary)              |
    | llm_bad_json        | CRASH (1)    | OK (1 call, secondary)              |
    | llm_all_down        | CRASH (1)    | FALLBACK (1 call, rule_fallback)    |

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó:

1. Trong `server_503_twice`, luồng naive crash ngay sau 1 cuộc gọi vì gặp `503 service unavailable`; `ResilientGateway` phân loại lỗi này qua `classify()` là `ErrorKind.TRANSIENT` và thử lại tối đa `max_attempts=3` với `RetryPolicy.delay()` (exponential backoff + jitter), phục hồi sau 2 lần retry.
2. Trong `duplicate_calls`, luồng naive gọi server đủ `5` lần cho các truy vấn lặp; `ResilientGateway` dùng `idempotency_key()` (SHA-256 của `(case_id, tool_name, arguments)`) kết hợp cache theo case và inflight deduplication, giảm còn `2` server calls và `3` dedup/cache hits.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

Case: `L3A_MOCK_007`  
- Lời khách: "I paid for order 17730abfa8d9d28e57620c6e99043790 and never heard back. What happened?"  
- Agent & tool: `coordinator` giao cho `order_agent` gọi `get_order(case_id="L3A_MOCK_007", order_id="17730abfa8d9d28e57620c6e99043790")`, nhận `found: false`. Hệ thống dừng sớm (không gọi thêm tool thừa để giữ evidence precision), chuyển qua `policy_agent` và `verifier`.
- `evidence_ref`: `ev_MOCK_aUuCRGNiYq7eAnPBANOeY5TMKwwerOIG`
- Kết luận: `primary_issue="insufficient_evidence"`, `case_status="needs_investigation"`, `recommended_refund_brl=0.0`, `confidence=0.85` (độ tin cậy cao vào kết luận thiếu dữ liệu vì hệ thống đã xác nhận rõ `found: false` từ MCP thay vì lỗi mạng).

### 3.2 Một case có `data_conflicts`

Case: `L3A_MOCK_021`  
- Lời khách: "Order be8e82214fcaada34c6b645f54e20737 arrived 22 days late. I want compensation."
- Agent & tool: `order_agent` gọi `get_order` (ghi `order_delivered_customer_date = 2018-01-08`, `order_estimated_delivery_date = 2017-12-18`) và `get_order_items`; `payment_agent` gọi `get_payments`; `refund_agent` gọi `get_refunds`; `shipment_agent` gọi `get_shipment` (ghi `delivered_at = 2018-01-09`), phát hiện xung đột ngày giao giữa `order` và `shipment`. `policy_agent` gọi `get_policy(topic="data_sources")` (quy định carrier tracking thắng order record -> `resolution_code="PREFER_CARRIER_TRACKING"`, `selected_source="shipment"`) và `get_policy(topic="late_delivery")`. Vì đơn được bàn giao cho đơn vị vận chuyển đúng hạn `shipping_limit_date` nhưng giao trễ hơn ngày dự kiến, lỗi thuộc `logistics_provider`.
- `evidence_refs`: `ev_MOCK_bFalKW0R-bcLcFZDpI_2L_Jf7zVzXwJV`, `ev_MOCK_xmcv02uvwQJpk_1btxAnj5a5bJdtnQbu`, `ev_MOCK_9x1Y8POG9KtPH1q9ag1yHJKWhulyNZLv`, `ev_MOCK_q9s3z9-QnRdnNVp5TY9h9lFeiOpm47VF`, `ev_MOCK_cCvcjUzcPNNvTyv3lR0Ys1E-1b3RQvev`, `ev_MOCK_Zpd0r3Z9RdEw5Y7gleQAKx4kCpwfsjqx`, `ev_MOCK_CZSc0eKMGWnRRMsdN1-846yybLtug0Ls`
- Kết luận: `primary_issue="late_delivery_logistics"`, `case_status="action_required"`, `recommended_refund_brl=14.10` (hoàn phí vận chuyển), `confidence=0.90` (hạ nhẹ từ 0.95 do có xung đột nguồn dữ liệu cần phân giải).

### 3.3 Một case bạn làm sai hoặc không chắc

Case: `L3A_MOCK_045`  
- Lời khách: "I never received order 710f37eedfb2fb87e94a613ba119a086. Refund me now."
- Agent & tool: `order_agent` (`get_order`, `get_order_items`), `payment_agent` (`get_payments`), `refund_agent` (`get_refunds`), `shipment_agent` (`get_shipment`), `policy_agent` (`get_policy(topic="late_delivery")`).
- `evidence_refs`: `ev_MOCK_bxQZDbNNge9HQpBpGPTIKC24FDYx78Za`, `ev_MOCK_ceJiaXE2rLTBRO5b_WrQ9zn0amQYgcYR`, `ev_MOCK_tr4xe2hriBYs8VVQTQr0809hPyEkSPOQ`, `ev_MOCK_GjASS8qUD9bqWqcYo2v3knwJrghQPh85`, `ev_MOCK_wiCcPux-I52gcq2ok40sM4slP5HjJwOv`, `ev_MOCK_VpglEeTmspCAqZBlzWVmJ42bSyb80zYI`
- Kết luận: `primary_issue="unsupported_claim"`, `case_status="no_action"`, `recommended_refund_brl=0.0`, `confidence=0.95`.
- Vì sao không chắc & hướng sửa: Trong dữ liệu MCP, cả `order` và `shipment` đều báo `delivered` đúng hạn nên hệ thống bác bỏ khiếu nại. Tuy nhiên ngoài thực tế khách hàng kêu chưa nhận được hàng dù carrier quét trạng thái `delivered` có thể là mất hàng trước cửa (porch piracy) hoặc giao nhầm địa chỉ. Nếu triển khai production, cần bổ sung tool kiểm tra Proof-of-Delivery (ảnh ký nhận/GPS) và quy trình mở tranh chấp với carrier thay vì chỉ dựa vào trạng thái `delivered`.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng                                                | Hệ quả cho kết luận |
|--------------------------------------------------------------|--------------------|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm    | Phân bố 11 nhóm sự cố cân bằng nhân tạo (9–10 case/nhóm) và quy tắc rõ ràng nên luật tất định đạt độ chính xác rất cao, nhưng không phản ánh đuôi dài (long-tail) hay dữ liệu nhiễu/thiếu trường trong e-commerce thực tế. |
| Lời khiếu nại sinh từ mẫu câu                                | Khách hàng ít nói vòng vo, không trộn nhiều đơn hàng hay mâu thuẫn ngữ nghĩa phức tạp; do đó kết quả tốt không chứng minh được khả năng hiểu ngôn ngữ tự nhiên (NLU) trong môi trường đa ngôn ngữ/nhiều cảm xúc. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate`  | Lỗi độc lập theo từng request (i.i.d.) giúp retry 3 lần dễ dàng che được `fault=0.05` và phần lớn `fault=0.2`; ngoài thực tế lỗi mạng thường xảy ra theo cụm (correlated outage / cascading failure), khi đó cần thêm circuit breaker và hàng đợi bất đồng bộ. |
| Chấm bằng scorer so với đáp án có sẵn                       | Điểm số phản ánh mức độ khớp với hợp đồng schema và chính sách định sẵn, chưa đo lường được trải nghiệm khách hàng, chi phí vận hành thực hay tác động của các trường hợp vùng xám (như tranh chấp giao nhầm hàng). |

## 5. Ghi nhận hỗ trợ

Đã đọc đầy đủ tài liệu trong repo (`README.md`, `RULES.md`, `RUBRIC.md`, `SUBMISSION.md`, `docs/GUIDE.md`, `docs/mock-server.md`, `docs/resilience.md`, các JSON schema trong `contracts/`). Sử dụng trợ lý AI Antigravity để hỗ trợ rà soát schema, gợi ý cấu trúc multi-agent trong `src/student_agent/workflow.py`, định dạng `ruff`, soạn thảo `ARCHITECTURE.md` và đối chiếu số liệu thí nghiệm; toàn bộ code, thí nghiệm (`fault=0`, `0.05`, `0.2`, `final-clean`), `day24 simulate` và kiểm định `day24 verify` đều được chạy thực tế trên máy cá nhân với key `[REDACTED_SECRET]*` và nắm rõ từng dòng logic trong `workflow.py`.

## 6. Bonus (nếu làm)

Không thực hiện bài bonus; tập trung hoàn thiện 100% luồng chính L3A, tối ưu evidence precision, kiểm chứng độ bền đầy đủ 3 mức lỗi và đảm bảo vượt qua toàn bộ 9 kiểm tra của `day24 verify`.
