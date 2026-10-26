# Thực nghiệm đối chứng C1–C4, ngày 09/10/2026

| | |
|---|---|
| Mô hình | `gemma-4-26b-a4b-qat` qua LM Studio, chạy local (một mô hình duy nhất) |
| Mã nguồn | sau `b51f12b`, trước `cc25ef6`: đã có C2b, bộ câu khó, bộ chấm chặt; **chưa** sửa lỗi phân giải tên "ASML Holding N.V" |
| Chấm | `scripts/08b_regrade.py` với bộ chấm của `cc25ef6`, sai số 1% |
| Cấu hình | xem mục "Thực nghiệm đối chứng C1–C4" trong README gốc |

Lệnh đã chạy:

```bash
# bộ chính: 37 câu Mỹ + 43 câu Việt Nam sinh từ đồ thị
.venv/Scripts/python.exe scripts/08_run_eval.py --all  --numeric-only --config C1   # và C2, C2b, C3, C4
# bộ câu khó: C1, C2, C2b một lượt; C3, C4 ba lượt
.venv/Scripts/python.exe scripts/08_run_eval.py --hard --numeric-only --config C3 --runs 3
```

## Kết quả

**Bộ chính, chấm chặt:**

| | C1 | C2 | C2b | C3 | C4 |
|---|---:|---:|---:|---:|---:|
| Tra số Mỹ (26) | 4 | 16 | 25 | **26** | **26** |
| Tra số Việt Nam (30) | 1 | 2 | **30** | **30** | **30** |
| Câu bắc cầu (3), recall thực thể | 100%\* | 78% | 78% | **100%** | **100%** |
| Thời gian trung vị một câu | 1,8 s | 10,8 s | 3,5 s | 3,6 s | 3,8 s |

\* C1 nêu tên doanh nghiệp từ hiểu biết sẵn có; thước đo recall thực thể không phân biệt.

**Bộ câu khó, 158 con số, chấm chặt (mỗi ô ba số là ba lượt):**

| | C1 | C2 | C2b | C3 | C4 |
|---|---:|---:|---:|---:|---:|
| Số đúng | 21,5% | 31,6% | 94,9% | 91,1% · 94,9% · 94,9% | **97,5% · 97,5% · 97,5%** |
| Số sai bậc cạnh số đúng | 0 | 1 | 4 | 10 · 4 · 4 | **0 · 0 · 0** |
| Số chưa truy được nguồn, câu trả lời cuối | 383 | 105 | 5 | 11 · 5 · 5 | **0 · 0 · 0** |
| … trước khi viết lại | 383 | 105 | 5 | 11 · 5 · 5 | 5 · 5 · 5 |
| Thời gian trung vị một câu | 4,5 s | 16,9 s | 6,2 s | 6,2 s | 6,3 s |

## Đọc kết quả cần biết

- **2,5% còn trượt của C4 là câu `hard_fx_ASML`** (4 số × 3 lượt), do lỗi phân giải tên "N.V" đã sửa ở
  `cc25ef6`. Sau khi sửa, chỉ chạy lại riêng câu đó (C3 và C4 đều đúng 4/4 số). Lần chạy lại
  này **không** nằm trong các tệp ở đây, vì vậy bảng vẫn ghi 97,5%.
- **Lỗi sai bậc xuất hiện cả ở bộ chính**: C2b viết doanh thu TSMC "2.894.307,70 tỷ TWD"
  (gấp 1.000 lần), C2 viết tổng tài sản Alphabet "595.281 bilhões". C3/C4 không mắc ở bộ
  chính nhưng C3 mắc ở bộ câu khó.
- **C2 đôi khi trả lời bằng tiếng Bồ Đào Nha** (3 câu ở bộ chính, 2 câu ở bộ câu khó), khi
  chỉ có kết quả tìm văn bản tiếng Anh. Bộ chấm không đọc được "bilhões"/"milhões" nên các câu
  này bị chấm trượt dù có khi con số đúng. Đây là hành vi thật của cấu hình, không sửa.
- `correct`/`correct_strict` trong tệp là kết quả **chấm lại**, không phải cột lưu lúc chạy:
  bộ chấm đã thêm luật "sai bậc cạnh số đúng" sau đợt chạy.
- Giới hạn: một mô hình; bộ câu khó sinh từ chính dữ liệu của hệ thống; câu bắc cầu mới có 3.
