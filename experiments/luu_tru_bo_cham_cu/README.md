# Lưu trữ: các lần chạy trước bộ chấm chặt

Giữ lại để thấy được lịch sử, **không dùng để so** với các đợt sau. Hai lần chạy này chấm bằng
bộ chấm lỏng (chỉ hỏi "con số kỳ vọng có xuất hiện ở đâu đó không"). Bộ chấm đó đã được chứng
minh cho ĐẠT câu sai: gán số năm 2024 cho năm 2023, đổi chỉ tiêu, liệt kê "X hoặc Y", và câu
"không phải X". Chưa có công tắc cấu hình, nên cả hai đều là hệ đầy đủ ở thời điểm đó.

| Tệp | Ngày | Bộ đề | Chấm lỏng | Trung vị một câu |
|---|---|---|---:|---:|
| `eval_results_2026-09-30.json` | 30/09/2026 | 37 câu Mỹ | 26/26 | 7,3 s |
| `eval_results_2026-10-09_0030.json` | 09/10/2026, 00:30 | 37 câu Mỹ + 43 câu Việt Nam | 60/60 | 3,6 s |

Cả hai đều 100% dù bộ chấm lỏng. Chính việc "lúc nào cũng 100%" đã dẫn tới bộ chấm chặt và
bộ câu khó ở đợt `2026-10-09_C1-C4`.
