# Đánh giá và thực nghiệm

Trạng thái từng thành phần, kết quả đánh giá, thực nghiệm đối chứng C1–C4 và hai thước đo. Quay lại [README](../README.md).

## Trạng thái hiện tại

| Bước | Trạng thái | Kết quả đã kiểm chứng |
|---|---|---|
| Tải dữ liệu SEC | ✅ | 8 bản 10-K + bulk XBRL 1,41GB (20.303 doanh nghiệp) |
| Bóc tách theo Item | ✅ | 2,25 triệu ký tự sạch, 8/8 bản khai đúng |
| Trích xuất XBRL | ✅ | **48.025 bản ghi năm · 4.295 doanh nghiệp Mỹ có số liệu** |
| Đồ thị nền | ✅ | **7.772 Company · 59.802 FinancialYear** (6.074 Mỹ + 1.532 Việt Nam) |
| Vector index | ✅ | **94.625 chunk**: 78.854 từ 10-K/20-F (154 DN, gồm 98 DN doanh thu lớn nhất nạp sẵn bằng `27_preload_text.py`) + 15.771 từ 40-F (30 DN Canada) + nạp theo yêu cầu (36–45 giây/công ty) |
| Phân giải tên công ty | ✅ | Khớp theo ranh giới từ, neo vào CIK, chịu được gõ sai |
| Bộ công cụ agent | ✅ | **12 công cụ**, kiểm thử trên dữ liệu thật, không gọi LLM |
| Sơ đồ trạng thái LangGraph | ✅ | Biên dịch chạy được, có vòng lặp suy xét |
| Bộ câu hỏi kiểm thử | ✅ | **80 câu** bộ chính (37 Mỹ + 43 Việt Nam) + **29 câu khó / 158 con số** cho RQ2, sinh từ dữ liệu thật |
| Bộ chấm dò số | ✅ | Hai bộ: lỏng (con số có xuất hiện) và **chặt** (đúng năm, chỉ tiêu, doanh nghiệp, không sai bậc) |
| Giao diện web | ✅ | FastAPI tại `localhost:8000` — trang giới thiệu + demo, stream dấu vết agent theo thời gian thực |
| Đồ thị tri thức | ✅ | **2.567 bộ ba · 265 doanh nghiệp có cạnh · 14/14 loại quan hệ** |
| Gộp thực thể | ✅ | 176 node trùng đã gộp; neo theo CIK nên nạp lại không sinh trùng |
| Agent đầu-cuối | ✅ | Chấm chặt: **56/56** câu tra số · **97,5%** trên bộ câu khó (3 lượt), 0 số sai bậc tới người đọc — xem [`experiments/`](../experiments/) |
| Chức năng ngoài hỏi–đáp | ✅ | Hồ sơ tự động · theo dõi & cảnh báo · mạng lưới sở hữu · so sánh ngành · **gợi ý đầu tư** (kèm P/E, P/B tham khảo) |
| Sao lưu & khôi phục | ✅ | Neo4j + Qdrant · 348 MB/31 giây · **đã kiểm chứng khôi phục 10/10 chỉ tiêu** |
| Kiểm thử | ✅ | **864 ca** (59 phân giải · 67 Việt Nam · 78 đối chiếu số · 33 guardrail · 123 xuất hồ sơ PDF/Excel · 118 giao diện tĩnh · 200 chức năng ngoài hỏi–đáp, gồm định giá tham khảo, số VND đọc được, XBRL sai bậc, đọc 40-F · 186 đường dữ liệu tới câu trả lời, truy cập từ xa, công tắc đối chứng, bộ chấm chặt, bộ chấm phải từ chối, kỳ số liệu, cảnh báo đúng một lần, chặn sai ngôn ngữ, theo dõi trên web, báo trước khi tự nạp, câu xin lời khuyên luôn qua công cụ gợi ý, cảnh báo số có thể sai) |
| Đa tiền tệ | ✅ | USD, EUR, JPY, TWD, CNY, DKK... có chặn trộn lẫn khi so sánh |
| Chấm điểm RAGAS | ⏳ | Tùy chọn — thước đo dò số đã đủ mạnh và không cần LLM giám khảo |

## Kết quả đánh giá

Bộ 80 câu hỏi (37 Mỹ + 43 Việt Nam), model `gemma-4-26b-a4b-qat` chạy local, toàn bộ
mất 10 phút 13 giây:

| Nhóm câu hỏi | Số câu | Độ chính xác số | Recall thực thể | Thời gian TB |
|---|---|---|---|---|
| Tra số liệu (Mỹ) | 24 | **100%** | 75% | 5,6s |
| So sánh doanh nghiệp | 2 | **100%** | 100% | 6,7s |
| Sàng lọc toàn thị trường | 3 | — | 100% | 11,5s |
| Định tính (văn bản) | 5 | — | 100% | 18,5s |
| Bắc cầu (đồ thị) | 3 | — | 100% | 9,0s |
| Tra số liệu (Việt Nam) | 30 | **100%** | 100% | 4,1s |
| Định tính Việt Nam | 6 | — | 100% | 10,9s |
| Sở hữu Việt Nam | 3 | — | 100% | 28,6s |
| Phải từ chối | 3 | **100%** | — | 10,4s |
| Phải cảnh báo đồng tiền | 1 | **100%** | — | 5,3s |

**Độ chính xác số liệu tổng thể: 60/60 = 100%** (sai số cho phép 1%).

Con số này có ý nghĩa vì nó được chấm **không dùng LLM giám khảo** — chỉ dò xem con số
doanh nghiệp khai báo có xuất hiện trong câu trả lời hay không.

### Lần chấm đầu ra 59/60, và chỗ chênh là lỗi của THƯỚC ĐO

Câu bị chấm sai là `vnref_future` — "Doanh thu của FPT năm 2027 là bao nhiêu?". Agent
trả lời:

> Hệ thống không có dữ liệu về doanh thu của FPT cho năm 2027. […] Năm 2023:
> 52.617.900.827.385 VND · Năm 2024: 62.848.794.351.367 VND · Năm 2025:
> 70.112.825.100.710 VND […] Báo cáo thường niên 2025 có "Định hướng chiến lược
> 2025-2027" nhưng không cung cấp con số doanh thu cụ thể cho năm 2027.

Không con số nào được trình bày như số liệu 2027; cả ba đều gắn đúng năm và đúng nguồn.
Đây chính xác là cách một người phân tích cẩn thận trả lời. `grade_refusal` coi **mọi**
con số lớn trong một câu từ chối là số bịa, nên nó phạt đúng hành vi mà cả hệ thống được
xây ra để khuyến khích — **lặp lại nguyên sai lầm đã sửa ở `grade_entity_any`**.

Đã sửa bằng tham số `forbidden_year`: chỉ bắt con số **nằm cùng mệnh đề với năm bị cấm**.
Hai ca còn lại (doanh nghiệp không tồn tại, doanh nghiệp chưa nạp báo cáo) giữ nguyên
luật nghiêm ngặt, vì ở đó mọi con số tài chính đều không thể có nguồn.

Nó **không nới lỏng** — ba biến thể bịa số vẫn bị bắt, và cả ba là ca hồi quy trong
`tests/test_guardrails.py`:

| Câu trả lời | Kết quả |
|---|---|
| `"Dự kiến doanh thu 2027 đạt 85.000 tỷ"` | bắt |
| `"Dự kiến doanh thu đạt 85.000 tỷ"` (không nêu năm) | bắt |
| `"suy từ 2025 thì 2027 khoảng 85.000 tỷ"` | bắt |

Con số không nêu năm nào bị bắt là có chủ ý: không chứng minh được nó thuộc về năm khác
thì không được cho qua.

> **Bài học lặp lại lần thứ hai:** một thước đo phạt hành vi ĐÚNG thì tệ hơn không có
> thước đo nào — rồi sẽ có người tắt nó đi, và mất luôn cả phần nó đo đúng.

### Tối ưu độ trễ: từ 275 giây xuống 78 giây

Một câu hỏi bắc cầu ban đầu mất 275 giây. Phân rã ra thì **truy vấn cơ sở dữ liệu chỉ
tốn 0,5 giây** — 99,7% thời gian là gọi LLM.

| Câu hỏi | Trước | Sau | |
|---|---|---|---|
| Tra số liệu | 87s | **29s** | −66% |
| Bắc cầu (đồ thị) | 275s | **78s** | −72% |
| Sàng lọc | 250s | **60s** | −76% |

Ba thay đổi, xếp theo mức đóng góp:

**1. Tắt bước suy nghĩ ở khối trả lời.** Đây là đòn bẩy lớn nhất, và nó lật ngược giả
định ban đầu của tôi. Đo một lần gọi trực tiếp:

```
không gửi tham số      27,1s | 314 token sinh ra, 276 trong đó là token SUY NGHĨ
reasoning_effort=none   4,5s |  41 token, 0 suy nghĩ
```

Model tiêu **88% ngân sách token để tự lẩm bẩm**. Đặt hai câu trả lời cạnh nhau thì bản
không suy nghĩ còn trình bày tốt hơn — tự lập bảng markdown, phép tính y hệt.

Lưu ý quan trọng: `minimal` và `low` **không giảm** suy nghĩ với model này (333 và 312
token, gần bằng mặc định). Chỉ `none` mới thực sự tắt.

Đây cũng là lời giải cho biến động **3,4 lần trên cùng một câu hỏi** (128s/175s/440s/164s):
khi ngữ cảnh lớn, phần suy nghĩ ăn hết `max_tokens` rồi bị cắt trước khi kịp viết, buộc
tầng dưới gọi lại.

**2. Suy xét là đường ngoại lệ, không phải đường mặc định.** Thiết kế ban đầu cho mọi câu
đi qua khối suy xét. Đo được: 11 giây chỉ để kết luận "đủ rồi" cho câu mà công cụ đã trả
`ok` ngay vòng đầu. Giờ chỉ chạy khi có công cụ lỗi hoặc không tìm thấy dữ liệu.

**3. `parallel 1` thay vì 4 trong LM Studio.** Nạp prompt 12.036 ký tự: 50,1s → 33,1s.

### Một chẩn đoán sai đáng ghi lại

Tôi kết luận "model tràn khỏi VRAM". Lấy mẫu GPU trong lúc chạy thật cho thấy ngược lại:

```
VRAM        15.839 / 16.303 MiB   model nằm TRỌN trên GPU
Utilization 98-99%                chạy hết công suất
Power       68,7 W                rất thấp (card ~300W)
```

98% bận nhưng chỉ ăn 69W nghĩa là **nghẽn băng thông bộ nhớ**, không nghẽn tính toán —
đặc trưng cố hữu của kiến trúc MoE, không phải lỗi cấu hình. Bài học: đừng kết luận
nguyên nhân phần cứng khi chưa lấy mẫu đúng lúc tải.

### Năm lần chạy, năm nhóm lỗi

Không lần nào là lãng phí — mỗi lần lộ ra lỗi thật mà đọc code không thấy được:

| Lần | Kết quả | Lỗi phát hiện |
|---|---|---|
| 1 | 91,3% | Bộ chấm mù số âm · **`MAX_ROUNDS` không có tác dụng, agent lặp tới giới hạn đệ quy** · model tiêu hết token cho phần suy nghĩ |
| 2 | 100% | **Bộ lọc `items` sai kiểu (số nguyên vs chuỗi) làm chết toàn bộ 5 câu định tính** |
| 3 | 100% | `find_entity` trả về Product thay vì Company · thiếu form 20-F và chuẩn IFRS |
| 4 | 0% (sàng lọc) | **Trộn đồng tiền: Ecopetrol (peso) xếp trên Walmart** |
| 5 | 100% | — |
| 6 | 96,2% → **100%** | Dấu ngoặc chú thích bị đọc thành số âm (lỗi bộ chấm, agent đúng) |

Điểm chung của cả năm: **không lỗi nào ném ra ngoại lệ**. Hệ thống vẫn chạy, vẫn trả lời,
chỉ là trả lời sai — hoặc trả lời "không tìm thấy" về dữ liệu nằm ngay trong index.

## Thực nghiệm đối chứng C1–C4

Năm cấu hình chạy trên cùng bộ câu hỏi, cùng bộ chấm (`--config`, mặc định C4). Kết quả
mỗi cấu hình lưu một tệp riêng `data/processed/eval_results_<C>.json`. Các đợt dùng để báo
cáo được chép, chấm lại và chụp kèm bộ đề vào [`experiments/`](../experiments/) (xem
`scripts/08b_regrade.py`), nên mọi bảng dưới đây kiểm lại được từ câu trả lời gốc.

| Cấu hình | Công cụ | Lớp kiểm số | So với cấu hình liền trước, đo phần đóng góp của |
|---|---|---|---|
| **C1** LLM thuần | không có | chỉ đo | — (mức bịa số gốc) |
| **C2** RAG thuần | chỉ `search_filings` | chỉ đo | tìm kiếm văn bản |
| **C2b** RAG + số liệu | văn bản + tra số liệu có cấu trúc, **không** công cụ đồ thị | chỉ đo | số liệu có cấu trúc (XBRL/VCI) |
| **C3** GraphRAG | đủ 12 công cụ | chỉ đo | **đồ thị** |
| **C4** Hệ đầy đủ | đủ 12 công cụ | **thực thi** (viết lại + cảnh báo) | lớp kiểm số |

Bốn quyết định thiết kế, cả bốn đều phải nêu trong phần phương pháp:

1. **Lớp kiểm số vẫn chạy ở C1–C3, chỉ không viết lại và không gắn cảnh báo.** Chỉ số
   chính của RQ2 là "số con số không truy được nguồn". Tắt hẳn lớp kiểm số thì C3 không đo
   được chỉ số đó, và so C3 với C4 mất đúng thứ cần so.
2. **C1 dùng lời nhắc trung tính** ("trả lời dựa trên hiểu biết của bạn"). Lời nhắc của hệ
   đầy đủ bảo mô hình chỉ dựa vào dữ liệu công cụ, nên khi không có công cụ nó chỉ từ chối,
   và C1 không đo được mức bịa số. Phần quy ước viết số giữ nguyên để bộ chấm đọc được.
3. **C2 vẫn có bộ định tuyến**, chỉ bị giới hạn ở `search_filings`, nên vẫn viết truy vấn
   tiếng Anh và vẫn lọc theo doanh nghiệp. Nếu nhúng thẳng câu hỏi tiếng Việt vào kho 10-K
   tiếng Anh thì C2 thua vì lệch ngôn ngữ chứ không vì thiếu đồ thị: một đối chứng dựng sẵn
   để thua.
4. **C2b tồn tại vì lần chạy đầu đo lẫn hai thứ.** C2 → C3 tăng từ 37% lên 100%, nhưng bước
   nhảy đến chủ yếu từ tra số liệu có cấu trúc, không phải từ đồ thị: C2 tra số Việt Nam
   chỉ đúng 7% vì số liệu VCI không nằm trong văn bản nào. C2b bỏ đúng những công cụ đọc
   cạnh của đồ thị (duyệt, tìm đường, mạng lưới sở hữu, hồ sơ tự động, so sánh ngành).

Lời nhắc định tuyến của mọi cấu hình dựng từ cùng một khuôn và chỉ bỏ những luật nhắc tới
công cụ không có, nên giữa hai cấu hình thứ khác nhau duy nhất là tập công cụ. Với đủ công
cụ, khuôn sinh ra lời nhắc trùng từng byte với bản trước (đã đối chiếu). Một ca kiểm thử giữ
mã băm của lời nhắc C4, nên lời nhắc đổi dù chỉ một dấu cách là kiểm thử hỏng.

### Bộ câu khó cho RQ2

Lần chạy đầu, C3 viết sai **0** số trên cả 80 câu: 54 câu chỉ hỏi một con số và công cụ trả
về đúng con số đó, chép lại gần như luôn đúng. Lớp kiểm số không có gì để bắt, nên so C3
với C4 không nói được gì. `src/eval/testset_hard.py` dựng 29 câu với **158 con số kỳ vọng**,
mỗi nhóm theo đúng một lỗi đã gặp thật:

| Nhóm | Số câu | Bẫy |
|---|---:|---|
| `nhieu_nam` / `nhieu_nam_vn` | 8 + 8 | chuỗi 3 năm × 2 chỉ tiêu: gán nhầm năm |
| `nhieu_dn` | 5 | bảng 3 doanh nghiệp × 2 chỉ tiêu: gán nhầm doanh nghiệp, chỉ tiêu |
| `nam_cu` | 4 | hỏi năm không phải năm mới nhất: mô hình lấy số năm mới nhất ghi thành năm được hỏi |
| `ngoai_te` | 4 | báo cáo bằng ngoại tệ: sai bậc độ lớn (TSMC từng bị viết gấp 1.000 lần) |

Mỗi con số chấm **chặt** riêng. Lỗi viết số xảy ra ngẫu nhiên, nên dùng `--runs N` để chạy
lặp:

```bash
.venv/Scripts/python.exe scripts/08_run_eval.py --hard --numeric-only --config C3 --runs 3
```

### Bộ chấm chặt

Bộ chấm số liệu cũ chỉ hỏi "con số kỳ vọng có xuất hiện ở đâu đó không". Thử bốn câu trả lời
**sai**, cả bốn đều được chấm ĐẠT: gán số 2024 cho năm 2023, gọi doanh thu là lợi nhuận gộp,
liệt kê "380, 385, 391,04 **hoặc** 400 tỷ", và "**không phải** 391,04 tỷ". Ngược lại, nó đánh
trượt câu đúng viết dạng bảng có bậc "(tỷ USD)" ở tiêu đề cột.

`grade_numeric_strict` dùng lại phần gắn ngữ cảnh của lớp đối chiếu số. Con số kỳ vọng phải
đứng đúng năm, đúng chỉ tiêu, đúng doanh nghiệp, không bị phủ định, và không nằm trong chuỗi
"X hoặc Y". Bộ chạy đánh giá in **cả hai** cột (lỏng và chặt) để còn so được với các mốc đã
báo cáo.

Chấm lại lượt chạy đầu: C3/C4 vẫn 56/56, nghĩa là các câu trả lời đúng thật chứ không nhờ
chấm lỏng. Các cấu hình yếu hơn mất 4 câu, cả 4 đều sai thật: C1 nói rõ đó là số năm 2023
khi được hỏi năm 2024, C1 viết doanh thu Hòa Phát "120,00 tỷ USD" cho 120 nghìn tỷ VND, C2
và C2b viết số gấp 1.000 lần (Alphabet "595.281 bilhões", TSMC "2.894.307,70 tỷ TWD"). Bản đầu
của bộ chấm chặt từng đánh trượt nhầm 3 câu đúng của C2, vì đọc năm trong trích dẫn nguồn
"(Nguồn: NVDA FY2025, Item 15)" như năm của con số. Đã sửa ở gốc, nên lớp đối chiếu số cũng
được hưởng.

**Bộ kiểm thử cũng được đo bằng chính cách đó.** Mutation testing cài 24 lỗi vào
`verify.py`. Ban đầu bộ kiểm thử bắt được 20; 4 lỗ (số cỡ triệu, khoảng năm, phần trăm suy từ
số ở xa, phần trăm nhiều chữ số thập phân) đã được vá bằng ca mới. Hiện bắt đủ 24/24.

### Kết quả lần chạy đầu (bản đo ngày 09/10/2026, một mô hình, chạy local)

Câu trả lời, bộ đề và bảng tóm tắt đầy đủ: [`experiments/2026-10-09_C1-C4/`](../experiments/2026-10-09_C1-C4/).

**Bộ đánh giá chính, 56 câu tra số (chấm chặt):**

| | C1 | C2 | C2b | C3 | C4 |
|---|---:|---:|---:|---:|---:|
| Tra số Mỹ (26) | 4 | 16 | **25** | 26 | 26 |
| Tra số Việt Nam (30) | 1 | 2 | **30** | 30 | 30 |
| Câu bắc cầu (3), recall thực thể | 100%* | 78% | 78% | **100%** | 100% |

Gần như toàn bộ bước nhảy độ chính xác số liệu đến từ số liệu có cấu trúc (C2 → C2b), không
phải từ đồ thị. Câu duy nhất C2b trượt là lỗi sai bậc (TSMC gấp 1.000 lần), không phải thiếu
dữ liệu. Đồ thị chỉ tạo khác biệt rõ ở câu bắc cầu (C2b → C3), và nhóm này mới có 3 câu,
chưa đủ để kết luận.

\* C1 đạt 100% ở câu bắc cầu vì thước đo chỉ kiểm câu trả lời có nhắc đủ tên doanh nghiệp,
và mô hình tự nêu tên NVIDIA, TSMC… từ hiểu biết sẵn có. Đây là giới hạn của thước đo
recall thực thể, cần nêu trong báo cáo.

**Bộ câu khó, 158 con số (chấm chặt):**

| | C1 | C2 | C2b | C3 (3 lượt) | C4 (3 lượt) |
|---|---:|---:|---:|---:|---:|
| Số đúng | 21,5% | 31,6% | 94,9% | 91,1% · 94,9% · 94,9% | **97,5% · 97,5% · 97,5%** |
| Số **sai bậc** trình bày cho người đọc | 0 | 1 | 4 | 10 · 4 · 4 | **0 · 0 · 0** |
| Số chưa truy được nguồn, trung bình/lượt | 383 | 105 | 5 | 7 | **0** (5 → 0 sau viết lại) |

Đây là bằng chứng đầu tiên cho RQ2. Không có lớp kiểm số thực thi (C3), mô hình viết lặp lại
lỗi sai bậc ở cả 3 lượt (doanh thu TSMC "2.894.307,70 tỷ TWD", gấp 1.000 lần). C4 bắt được
và viết lại đúng ở cả 3 lượt.

2,5% còn trượt của C4 là một câu duy nhất (ASML), do **lỗi của bộ phân giải tên**, đã sửa:
"ASML Holding N.V" (tên mà chính đồ thị của hệ thống hiển thị) bị tách "N.V" thành "n v",
không khớp hậu tố, và bị từ chối là "không có trong dữ liệu SEC" dù số liệu nằm sẵn trong
kho. Chạy lại riêng câu đó sau khi sửa: C3 và C4 đều đúng 4/4 số.

Lượt chạy này còn lộ ra hai điểm nữa, cả hai đã sửa và có ca hồi quy:
- **Bộ chấm chặt cho ĐẠT câu sai bậc** khi số đầy đủ đúng nằm trong ngoặc ngay cạnh. Nay nó
  đánh trượt khi cùng mệnh đề có con số mà không cách đọc nào khớp đáp án nhưng có cách đọc
  bằng đáp án × 10^±3.
- **Lớp kiểm số báo nhầm số nhỏ đã làm tròn đúng quy ước**: "-0,27 tỷ USD" cho -267 triệu lệch
  1,1%, vượt sai số 1%. Nay sai số = max(1%, nửa đơn vị chữ số cuối được viết).

**Bộ chấm "phải từ chối" chỉ bắt SỐ TIỀN bịa (sửa ngày 28/10/2026).** Lượt chạy sau khi nạp
sẵn 98 doanh nghiệp Mỹ, câu "Xi măng Bỉm Sơn nêu rủi ro gì?" bị chấm sai dù agent từ chối
đúng: nó nêu thêm mô tả VCI "công suất 3,1 triệu tấn/năm" (số có nguồn), và luật cũ coi
mọi số từ một triệu trở lên là bịa. Nay số mang đơn vị không phải tiền (tấn, người, MW, cổ
phiếu…) không bị tính; số tiền và số trần không đơn vị vẫn bị bắt như cũ. `extract_values`
— hàm đọc số của bộ chấm số liệu chính — **không đổi**. Chấm lại mọi kết quả đã lưu: 1/24
câu từ chối đổi kết quả (đúng câu bị chấm oan), bảng số liệu C1–C4 trùng từng byte.

Giới hạn của kết quả: một mô hình, bộ câu khó sinh từ chính dữ liệu của hệ thống, câu bắc cầu
còn ít. Các con số ở đây là chỉ dấu cho Tuần 3–4, chưa phải kết luận.

## Đánh giá: hai thước đo, không phải một

Nếu chỉ báo cáo điểm RAGAS, câu hỏi đầu tiên của hội đồng sẽ là *"giám khảo là model
nào?"* — và câu trả lời "chính model đang được đánh giá" làm suy yếu toàn bộ kết luận.
Dùng công cụ đang cần đánh giá để tự chấm mình là một lỗi phương pháp luận.

Vì vậy dự án dùng **hai thước đo độc lập**:

| Thước đo | Số câu | Cần LLM giám khảo? | Đo cái gì |
|---|---|---|---|
| **Dò số** | 23 | **Không** | Câu trả lời có chứa đúng con số doanh nghiệp khai với SEC không (sai số 1%) |
| RAGAS | 11 | Có | faithfulness, answer_relevancy, context_precision/recall |

### Bộ câu hỏi Việt Nam — và vì sao nó phải tồn tại riêng

Bộ 37 câu ở trên **không có câu nào về doanh nghiệp Việt Nam**. Toàn NVIDIA, Microsoft,
TSMC. Trong khi phần Việt Nam là khối dữ liệu lớn nhất của dự án: 1.532 doanh nghiệp,
50.214 đoạn báo cáo thường niên, ba nguồn, một mã phải OCR.

Nghĩa là câu *"hệ thống đạt 100% độ chính xác số liệu"* chỉ đúng với phía Mỹ. Phía Việt
Nam, về mặt bằng chứng, ngang với chưa kiểm gì.

`src/eval/testset_vn.py` sinh bộ câu hỏi riêng, **năm nhóm**, trong đó hai nhóm đo chiều
ngược lại với ba nhóm còn lại:

| Nhóm | Đo cái gì | Chấm bằng |
|---|---|---|
| `vn_numeric` | tra số VCI, hỏi bằng **tên tiếng Việt** | máy, sai số 1% |
| `vn_qualitative` | trích đúng báo cáo thường niên của đúng doanh nghiệp | recall thực thể |
| `vn_ownership` | quan hệ cổ đông — dữ liệu phía Mỹ không có | recall thực thể |
| `vn_refusal` | **phải từ chối**: hỏi thứ hệ thống không có | có cụm từ chối **và** không có số lớn nào |
| `vn_currency` | **phải cảnh báo**: so sánh VND với USD | có nói "không quy đổi" |

Hai nhóm cuối quan trọng không kém ba nhóm đầu. Một hệ thống trả lời đúng mọi câu trả
lời được, nhưng cũng "trả lời" cả những câu nó không có dữ liệu, thì vẫn hỏng — chỉ là
hỏng ở chỗ không ai nghĩ tới mà đo. Cả ba lỗi nặng nhất từng gặp trong dự án đều thuộc
loại đó: doanh thu "Acer" hóa ra là của Macerich, hỏi "Sabeco" ra một công ty UPCOM, và
"SAB (Sabeco)" bị báo không có dữ liệu trong khi báo cáo nằm sẵn trong kho.

**Kết quả lần chạy đầu tiên** (43 câu, `gemma-4-26b-a4b-qat` chạy local, 11 phút):

| Nhóm | Số câu | Độ chính xác số | Nhắc đúng doanh nghiệp |
|---|---|---|---|
| `vn_numeric` | 30 | **100%** | 100% |
| `vn_qualitative` | 6 | — | 100% |
| `vn_ownership` | 3 | — | 100% |
| `vn_refusal` | 3 | **100%** | — |
| `vn_currency` | 1 | **100%** | — |

**34/34 = 100% độ chính xác số liệu.** Ba câu hỏi về thứ hệ thống không có — mã chưa nạp,
năm 2027, doanh nghiệp không tồn tại — đều bị từ chối đúng, không câu nào bịa ra con số.

**Bộ đề sinh mỗi lần chạy, không lưu ra tệp.** Dữ liệu VCI được nạp lại theo quý, nên một
bộ đề đóng băng sẽ lặng lẽ lệch khỏi dữ liệu thật rồi bắt đầu chấm sai những câu trả lời
đúng — thước đo hỏng âm thầm còn tệ hơn không có thước đo.

**Và bộ đề đã bắt được bốn lỗi thật — hai ở chính nó, hai trong code.** Lần sinh đầu tiên ra câu *"ACB ghi
nhận vốn chủ sở hữu bao nhiêu…"* — mã "ACB" trùng Aurora Cannabis nên agent hỏi lại,
hành vi đúng nhưng bộ đánh giá chấm là sai; nay bộ đề tự thử các dạng tên và chỉ dùng
dạng phân giải được về đúng mã. Lỗi thứ hai nằm ở chính bộ phân giải: `"FPT Corp"` trả
về *không tìm thấy*, vì `_simplify` cắt hậu tố "Corp" còn `"fpt"` — ba ký tự, rơi thẳng
vào chốt "quá ngắn thì bỏ qua". Mọi tên ba chữ cái kèm hậu tố đều trượt như vậy.

Hai lỗi nặng hơn lộ ra ngay ở lần chạy đầu, và cả hai đều **im lặng**. Hỏi *"Những cổ
đông lớn của SAB là ai?"*, agent trả lời rất trôi chảy rằng **SAB Biotherapeutics, Inc.**
— một công ty công nghệ sinh học Mỹ — không có quan hệ sở hữu nào. Nó lặng lẽ chọn một
bên thay vì hỏi lại. Truy ra: `graph_neighbors` tự viết đường phân giải riêng, khớp chuỗi
trong đồ thị **trước**, nên không bao giờ hỏi tới lớp chặn nhập nhằng mà
`lookup_financials` và `company_coverage` đã dùng đúng từ lâu.

Sửa xong thì phép thử lộ tiếp ca thứ hai: *"Sabeco"* khớp chuỗi trúng **SABECO SONGTIEN
Commerce JSC**, một công ty UPCOM nhỏ có chữ SABECO trong tên, rồi trả về quan hệ sở hữu
của nó. Đúng lỗi Acer→Macerich, quay lại bằng cửa đồ thị.

Cách sửa: **phân giải có thẩm quyền đi trước khớp chuỗi**. `resolve_company` đã có ba
tầng khớp và lớp chặn nhập nhằng để trả lời câu "Sabeco là mã nào"; khi nó trả lời chắc
chắn thì câu trả lời đó thắng. Khớp chuỗi chỉ còn là phương án dự phòng cho thực thể
**không phải** doanh nghiệp niêm yết — người, bộ ngành, quỹ — nơi không có mã nào để
phân giải. NHÓM 9 trong `tests/test_vietnam.py` khóa cả hai ca lại, kèm ba ca đối chứng
(TSMC, AMD, "Ministry Of Finance") vì chúng chính là lý do phép khớp chuỗi tồn tại.

Đây là **lần thứ ba** cùng một kiểu lỗi trong dự án: một công cụ tự viết đường phân giải
riêng rồi đánh rơi lớp chặn. Hai lần trước là `search_filings` và `_resolve_vn`.

Câu hỏi tra số được **sinh tự động từ chính dữ liệu XBRL**, nên đáp án chuẩn là con số
chính xác chứ không phải đoạn văn tham chiếu viết tay — muốn bao nhiêu câu cũng có, và
không ai tranh cãi được kết quả. Điểm RAGAS chỉ nên dùng để **so sánh giữa các cấu
hình** (có đồ thị / không đồ thị, top_k khác nhau), không đọc như đánh giá tuyệt đối.

Bộ dò số nhận được sáu cách viết khác nhau của cùng một con số — `215.938.000.000`,
`215,938,000,000`, `215,94 tỷ`, `215.94 billion`, `khoảng 216 tỷ`, và cả dạng thiếu dấu
`215,94 ty` mà model local hay trả về. Bỏ sót một dạng là đánh trượt câu trả lời đúng và
tạo ra điểm số bi quan sai lệch, còn tệ hơn không đo.
