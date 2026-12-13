# Kết quả thực nghiệm

Mỗi đợt chạy một thư mục `<ngày>_<mô tả>/`, **không ghi đè** đợt cũ. Bộ chạy đánh giá
(`scripts/08_run_eval.py`) vẫn ghi vào `data/processed/` (không lên git); khi một đợt dùng
để báo cáo, chép nó vào đây bằng `scripts/08b_regrade.py`, script đó chấm lại bằng bộ chấm
hiện tại và chụp kèm bộ đề.

| Thư mục | Nội dung |
|---|---|
| [`2026-10-09_C1-C4/`](2026-10-09_C1-C4/) | Thực nghiệm đối chứng C1, C2, C2b, C3, C4 trên bộ chính (80 câu) và bộ câu khó (29 câu, 158 con số). Số liệu của README gốc lấy từ đây. |
| [`luu_tru_bo_cham_cu/`](luu_tru_bo_cham_cu/) | Hai lần chạy trước khi có bộ chấm chặt và các cấu hình. Chỉ để lưu lịch sử, **không so được** với các đợt sau. |

## Mỗi tệp kết quả có gì

Mỗi dòng là một câu hỏi (một lượt nếu chạy `--runs N`):

- `question`, `answer`: câu hỏi và câu trả lời cuối cùng người dùng nhìn thấy.
- `contexts`, `tools_used`: dữ liệu công cụ trả về và công cụ đã gọi.
- `correct` / `correct_strict`: chấm lỏng (con số có xuất hiện không) và chặt (đúng năm,
  chỉ tiêu, doanh nghiệp, không phủ định, không "X hoặc Y", không sai bậc ngay cạnh).
- `strict_reason`, `strict_misses`: vì sao trượt chấm chặt.
- `numbers_bad_first_pass` / `numbers_bad_final`: số con số không truy được về dữ liệu công
  cụ, trước và sau khi lớp kiểm số viết lại (chỉ C4 viết lại).
- `seconds`: thời gian trả lời một câu.

Đáp án nằm ở `testset_main.json` / `testset_hard.json` trong cùng thư mục: một phần bộ đề
sinh từ đồ thị, và dữ liệu VCI nạp lại theo quý thì đáp án đổi, nên phải chụp lại đúng bộ đề
lúc chạy.

## Chấm lại không cần Neo4j

```bash
.venv/Scripts/python.exe scripts/08b_regrade.py --out experiments/2026-10-09_C1-C4 --from-snapshot
```

Lệnh này đọc bộ đề và câu trả lời ngay trong thư mục, chấm lại, ghi đè cột chấm và in bảng
tóm tắt. Dùng khi bộ chấm thay đổi: câu trả lời giữ nguyên, chỉ đổi thước đo.
