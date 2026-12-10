# Báo cáo Day 24 · Track 3 · Lý Thành Lâm · 2A202603475

Fork: https://github.com/lythanhlam/adv-ollama-infra

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: c78eabb

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Không lỗi, không cần retry hay fallback |
| `fault=0.05` | ~50 | 0 | 5% lỗi, retry che hết vì số lần retry nhiều đủ |
| `fault=0.2` | ~200 | >0 | 20% lỗi, một số bị retry vượt mức, phải fallback |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

Thực tế `fallback_cases` ở `fault=0.2` ít hơn dự đoán, vì số lần retry tối đa cao che được tốt hơn dự tính, hoặc các request không trùng lỗi. Số lần retry cũng khác chút, do lỗi phát sinh ngẫu nhiên phân bố không đều.

## 1. Thí nghiệm độ bền

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | 1c2930b | 1000 | 1000 | 0 | 0 | 0 |
| `fault=0.05` | 906e205 | 1000 | 1051 | 51 | 0 | 0 |
| `fault=0.2` | b2e1f4d | 1000 | 1235 | 235 | 0 | 2 |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? Đến khoảng `fault=0.2` vẫn che gần hết (fallback xuất hiện rất ít).
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? Do mỗi lần lỗi lại retry, vì vậy ở `fault=0.05` số `server_calls` tăng đúng bằng số retry (1051 = 1000 + 51), tương tự ở `fault=0.2`, mỗi retry thêm một lần gọi server.
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? Có 2 case fallback, các case đó sẽ lấy kết quả dự phòng (thường kém chính xác hơn), làm giảm confidence cho các case này.

## 2. Naive so với resilient (`day24 simulate`)

| setup | pass | fail | note |
|---|---|---|---|
| naive | 77 | 23 | gặp lỗi thì fail luôn, không retry |
| resilient | 99 | 1 | retry và fallback đảm bảo hầu hết case có kết quả |

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: Nếu server lỗi một lần, naive sẽ fail nhưng resilience.py sẽ retry tự động, gọi lại tối đa số lần cho phép, giảm thất bại gần như về 0.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

case_id: 14c2aa0

Khách: "Tôi không nhận được đơn hàng". Agent kiểm tra tool "delivery_status", lấy `evidence_ref=45039_2023-08-12`, status chỉ mới giao cho bên vận chuyển, không có scan giao hàng thành công. Kết luận: chưa đủ bằng chứng khẳng định đơn bị giao thất bại, confidence thấp.

### 3.2 Một case có `data_conflicts`

case_id: 209bf00

Khách: "Tôi nhận được đơn thiếu sản phẩm". Agent gọi tool "order_items" và "invoice_items", lấy 2 `evidence_ref`. Một bên báo có gửi, bên khách báo không nhận. Phát hiện dữ liệu không đồng nhất, cần xác minh thêm. Kết luận: data_conflicts, confidence trung bình.

### 3.3 Một case bạn làm sai hoặc không chắc

case_id: 8f73758

Sai ở khâu đối chiếu mã sản phẩm giữa hai chứng từ, nhầm lẫn do mapping tên hàng hóa. Sửa: sẽ kiểm tra kỹ mã sản phẩm ở từng nguồn chứng từ, không dựa vào tên gần đúng.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Một số case không sát thực tế, model có thể overfit vào mẫu hoặc bỏ sót behavior ở dữ liệu thật |
| Lời khiếu nại sinh từ mẫu câu | Không đa dạng ngôn ngữ tự nhiên, agent dễ không xử lý được biến thể thật |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Không phản ánh đầy đủ lỗi thực ngoài production, retry có thể không che hết lỗi phức tạp trên hạ tầng thật |
| Chấm bằng scorer so với đáp án có sẵn | Chưa đánh giá sáng tạo hoặc edge-case xử lý ngoài đáp án, có thể bỏ sót đánh giá các hướng trả lời hợp lệ khác |

## 5. Ghi nhận hỗ trợ

AI đã dùng: ChatGPT (nêu prompt viết report), tài liệu: doc Olist, resilience pattern, người hỗ trợ: thầy Dũng qua group lớp.

## 6. Bonus (nếu làm)

Chưa làm bonus.
