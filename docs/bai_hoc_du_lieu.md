# Những cái bẫy dữ liệu và lỗi im lặng

Các lỗi đã gặp thật khi xử lý dữ liệu SEC và khi tự rà lại hệ thống: lỗi không báo gì nhưng cho kết quả sai. Quay lại [README](../README.md).

## Chín cái bẫy đã gặp thật khi xử lý dữ liệu SEC

Ghi lại vì đây là loại lỗi âm thầm — không báo lỗi, chỉ lặng lẽ cho ra kết quả sai.

### 1. Trường `fy` trong XBRL không phải năm của số liệu

Nó là năm của **bản khai** chứa số liệu đó. Mỗi bản 10-K trình bày 3 năm để so sánh, nên
cùng một `fy=2024` có cả số của FY2022, FY2023 và FY2024:

```
fy=2024  end=2022-09-24  val=394,33B   <- FY2022
fy=2024  end=2023-09-30  val=383,29B   <- FY2023
fy=2024  end=2024-09-28  val=391,04B   <- FY2024 (đúng)
```

### 2. Doanh nghiệp đổi mã khai báo giữa chừng

NVIDIA khai doanh thu bằng `RevenueFromContractWithCustomerExcludingAssessedTax` cho các
năm cũ rồi chuyển sang `Revenues`; Alphabet đi ngược lại. Duyệt danh sách mã ưu tiên rồi
**dừng ở mã đầu tiên có dữ liệu** sẽ khóa vào đúng cái mã đã bị bỏ dùng và mất trắng
những năm gần nhất. Phải **gộp dữ liệu của tất cả các mã theo từng năm**.

### 3. Không có quy tắc ngày tháng nào suy ra được năm tài chính

Cái bẫy này chỉ lộ ra khi mở rộng từ 4 lên 6.000 doanh nghiệp:

```
Walmart     kết thúc 31/01/2025 -> họ gọi là fiscal 2025   (theo năm KẾT THÚC)
NVIDIA      kết thúc 26/01/2025 -> họ gọi là fiscal 2025   (theo năm KẾT THÚC)
Target      kết thúc 01/02/2025 -> họ gọi là fiscal 2024   (theo năm BẮT ĐẦU)
Home Depot  kết thúc 02/02/2025 -> họ gọi là fiscal 2024   (theo năm BẮT ĐẦU)
```

Bốn doanh nghiệp, ngày kết thúc chênh nhau hai ngày, hai cách đặt tên ngược nhau. Lấy
năm của ngày kết thúc khiến Target và Home Depot lệch một năm.

**Cách lấy đúng:** trong mỗi bản khai, kỳ có ngày kết thúc muộn nhất chính là kỳ mà `fy`
đang mô tả. Gán `fy` của bản khai cho kỳ đó, làm vậy cho mọi bản khai của doanh nghiệp →
mỗi năm được gán đúng cái tên mà chính doanh nghiệp dùng.

### 4. Không phải 10-K nào cũng đánh số Item

Intel viết báo cáo theo lối tường thuật với tiêu đề mô tả thuần túy ("Risk Factors"),
rồi đặt một bảng "Form 10-K Cross-Reference Index" ở **cuối** tài liệu trỏ Item sang số
trang. SEC chấp nhận cách này. Bộ tách theo Item gặp bản khai như vậy trả về gần như
rỗng → **Intel biến mất khỏi hệ thống trong im lặng**, không một thông báo lỗi.

Cách xử lý: ba chiến lược theo thứ tự tin cậy giảm dần — tách theo số hiệu Item, rồi
tách theo tiêu đề mô tả, cuối cùng coi cả tài liệu là một mục. Thà mất nhãn mục còn hơn
mất cả doanh nghiệp.

### 5. Model có bước suy nghĩ trả token vào một luồng KHÁC

Gemma 4, Qwen3, DeepSeek-R1 sinh ra hai luồng token riêng: `reasoning_content` (phần tự
lẩm bẩm) và `content` (câu trả lời thật). Code đọc `content` sẽ nhận chuỗi rỗng.

Đo thật với Gemma 4 26B, câu hỏi *"Say hello in 5 words"*:

```
max_tokens=50   ->  47 token suy nghĩ,   0 token nội dung, content RỖNG
max_tokens=800  -> 506 token suy nghĩ,  12 token nội dung
```

Tỷ lệ lãng phí 42:1. Và nếu `max_tokens` quá chặt, model tiêu hết ngân sách cho phần suy
nghĩ rồi bị cắt trước khi kịp trả lời — **trả về rỗng mà không báo lỗi gì**. Benchmark đầu
tiên của tôi vì thế báo *0 tok/s* cho một model đang chạy hoàn toàn bình thường.

Cách xử lý: `reasoning_effort="none"` cho việc máy móc (trích xuất JSON, định tuyến —
nhanh gấp **7,5 lần** và còn trích được nhiều quan hệ hơn), giữ suy nghĩ cho khối viết câu
trả lời cuối. Thêm kiểm tra: `content` rỗng + `finish_reason=length` thì ném lỗi thay vì
im lặng trả về chuỗi rỗng.

### 6. Model dịch tên thực thể sang tiếng Việt

Tìm thấy node rủi ro `"gián đoạn chuỗi cung ứng"` nằm lẫn giữa các tên tiếng Anh. Cùng một
khái niệm thành hai node rời, đồ thị đứt mạch mà không có dấu hiệu gì. Chặn ở tầng kiểm
tra bằng regex ký tự có dấu, kèm luật trong prompt cấm dịch tên.

### 7. Tiêu đề mục bị ngắt dòng giữa từ

Microsoft đặt tiêu đề trong ô bảng và HTML ngắt dòng ngay giữa một từ (`ITEM 1A. RIS` /
`K FACTORS`). So khớp chuỗi thô sẽ trượt và mất trắng mục Risk Factors dài 61k ký tự.
Phải so khớp sau khi **bỏ hết ký tự không phải chữ/số**.

### 8. Cùng một con số, hai mã, lệch đúng 1.000 lần

Tigo Energy (TYGO) khai doanh thu FY2025 là 103.536.000 USD ở mã `Revenues` và
103.536.000.000 USD ở mã `RevenueFromContractWithCustomerExcludingAssessedTax` — cùng kỳ,
cùng bản khai. Mã thứ hai đứng trước trong danh sách ưu tiên nên thắng, và hệ thống ghi
103,5 **tỷ** USD doanh thu cho một doanh nghiệp tổng tài sản 78 triệu, đủ để chen vào top 50
doanh nghiệp Mỹ lớn nhất.

`_resolve_scale_conflicts` chỉ can thiệp khi hai mã cùng năm, cùng đơn vị lệch nhau đúng
10³ hoặc 10⁶, rồi chọn giá trị cùng cỡ với tổng tài sản năm đó. Bản đầu chạy trên toàn bộ
20.303 doanh nghiệp trong `companyfacts.zip` lộ ra hai lỗi của chính nó, nên thêm hai chốt:
**mốc phải đáng tin** (FCCC khai tổng tài sản FY2022 là 25 USD — chính mốc cũng sai bậc) và
**không lật dấu** (AppTech khai lỗ ở mã này, lãi ở mã kia). Bản cuối đổi 23 con số ở 13 doanh
nghiệp, đều đúng hướng; trong đồ thị (từ 2015) là 8 con số ở 4 doanh nghiệp — TYGO, Identiv,
Jaguar Health, Smart Sand — sửa bằng `scripts/28_fix_xbrl_scale.py`, chỉ ghi lại doanh nghiệp
có khác biệt. Đối chiếu toàn bộ 59.802 bản ghi năm trước/sau: đúng 9 trường đổi (8 số + số
hiệu bản khai của Smart Sand 2016, vì doanh thu nay lấy từ bản khai khác).

**Khi chỉ có một mã thì không có gì để đối chiếu, nên không sửa mà cảnh báo.** Sai sót thuộc
về dữ liệu doanh nghiệp khai, nên hệ thống giữ nguyên số và ghi "(⚠️ số liệu này có thể bị
sai)" ngay cạnh con số trong câu trả lời (`src/agent/data_quality.py`, chỉ ở C4). Luật đơn
giản "lệch 1.000 lần so với các năm khác" báo 1.245 số ở 666 doanh nghiệp, phần lớn là số
đúng; thêm dấu hiệu từ dạng chữ số (số lẻ giữa các năm và các chỉ tiêu tròn nghìn) còn 30 số
ở 24 doanh nghiệp, gồm số khai sai bậc và dòng dữ liệu trộn hai pháp nhân sau sáp nhập SPAC.
Luật thiên về chính xác nên **bỏ sót được: không có cảnh báo không có nghĩa là số chắc đúng**.
Số tính từ số đáng ngờ (CAGR, phân vị) không được gắn. Không doanh nghiệp nào của bộ đánh giá
nằm trong danh sách.

### 9. Doanh nghiệp Canada nộp 40-F, và 40-F chỉ là tờ bìa

141 doanh nghiệp trong đồ thị có báo cáo năm gần nhất là mẫu 40-F (RBC, TD, Suncor, Magna…).
Số liệu XBRL vẫn có, nhưng văn bản thì không: bước tải chỉ lấy 10-K/20-F, và kể cả lấy về thì
tệp chính chỉ là tờ bìa. Nội dung nằm ở phụ lục, không đánh số Item, mỗi nơi xếp một kiểu: MGA,
BCE tách ba phụ lục; CNQ gộp hết vào tệp chính và đặt báo cáo tài chính TRƯỚC MD&A; RY, TRI gộp
MD&A với báo cáo tài chính.

`src/ingest/form40f.py` đọc riêng mẫu này và cho ra cùng dạng mục như 10-K, nên chia đoạn, nhúng
và bộ lọc "1A" dùng chung; `parser.py`, `chunker.py` không đổi một dòng. Phân loại từng tệp theo
cụm được nhắc đầu tiên ở đầu tệp, tách mục theo tiêu đề thật trong thân bài, cắt báo cáo tài
chính theo KHOẢNG (cắt tới hết tệp thì CNQ mất trắng MD&A). Dựa vào mục lục đã thử và bỏ: dòng
số liệu trong bảng trông y hệt dòng mục lục. Viết trên 6 bản mẫu, kiểm chứng trên 6 bản khác
ngành: cả 12 đều có mục rủi ro. **Nhãn mục là gần đúng**, nội dung vẫn tìm thấy đầy đủ.

Bước nạp tra cả ba mẫu trong một lượt gọi SEC và lấy bản mới nhất. Bản đầu chỉ thử 40-F khi không
có 10-K/20-F, nên GFL (đã sang 40-F) bị nạp báo cáo 20-F năm 2020. Thông báo "đang tải" nay chỉ
hiện khi đã biết chắc có hồ sơ.

**Đã nạp sẵn 30 doanh nghiệp hoạt động có tổng tài sản lớn nhất, 15.771 đoạn** (`27_preload_text.py
--tickers`); các mã 40-F còn lại tự nạp khi có người hỏi, trung vị 54 giây. Số đoạn của 24 mã đầu
làm lộ 6 lỗi mà 12 bản mẫu không lộ, vì "đã nạp xong" không có nghĩa là đã đọc đủ: Fortis viết
"Management Discussion" không có 's, Telus đặt MD&A sau báo cáo tài chính, đầu trang MD&A lặp lại
cắt cụt mục rủi ro của Gildan… Giới hạn còn lại: Rogers dẫn chiếu MD&A sang hồ sơ khác nên chỉ có
AIF; AIF của Equinox không có xuống dòng nên không tách được mục, nội dung nằm ở nhãn chung.

## Hai lỗi "im lặng" nặng nhất, tìm ra khi tự rà lại hệ thống

Cả hai đều trả về `status: ok`. Không exception, không cảnh báo, không có gì trong log.
Chúng chỉ lộ ra khi đi kiểm tra thủ công những cái tên nằm ngoài nhóm quen thuộc.

### A. Phân giải tên doanh nghiệp khớp sai một cách tự tin

```
Hỏi "Acer"    ->  trả về MACERICH CO (MAC)       status: ok, doanh thu đầy đủ
Hỏi "Altera"  ->  trả về ALTRIA GROUP (MO)       status: ok, doanh thu đầy đủ
```

Macerich là quỹ bất động sản trung tâm thương mại. Altria là thuốc lá.

Đây là kiểu hỏng tệ nhất trong cả hệ thống, vì nó **vô hiệu hóa chính nguyên tắc trung
tâm của dự án**. Cả kiến trúc được dựng lên để con số không bao giờ đi qua mô hình ngôn
ngữ — nhưng công sức đó thành vô nghĩa nếu con số đúng bị gắn nhầm tên doanh nghiệp.

Có **hai** nhánh cùng sai, không phải một:

| Nhánh | Ví dụ đo được | Vì sao sai |
|---|---|---|
| `substring` | `acer` ⊂ **Ma**cer**ich** · `asco` ⊂ **M**asco · `ey` ⊂ A**ey**e | Trùng ký tự ngẫu nhiên giữa chừng một từ khác |
| `fuzzy` ngưỡng 0,82 | altera~altria `0,833` · *acacia* communications ~ *saga* communications `0,850` | Từ chung ở đuôi ("communications") kéo điểm lên hộ, phần phân biệt thì khác hẳn |

**Sửa ở ba tầng**, vì siết luật khớp thôi là chưa đủ — bảng mã SEC có hơn 10.000 tên,
sớm muộn vẫn sẽ có ca tình cờ giống nhau:

1. **Luật khớp**: `substring` bị hạ xuống hạng không đáng tin; `fuzzy` nâng ngưỡng lên
   0,88 **và** bắt buộc từ đầu tiên cũng phải giống ≥ 0,80, **và** chuỗi phải dài ≥ 5 ký tự.
2. **Nhãn độ tin cậy**: mỗi ứng viên mang `confidence: high | weak`.
3. **Lớp chặn ở tầng gọi** — quan trọng nhất: `resolve_company()` **từ chối** khớp yếu,
   trả về `not_found` kèm gợi ý. Mọi công cụ đều đi qua nó. Dù luật khớp có sai trong
   tương lai, hệ thống sẽ nói "không chắc" chứ không nói sai một cách tự tin.

Ngưỡng 0,88 không phải số chọn bừa: nó nằm **trên** cả ba ca sai đo được (0,833 / 0,848 /
0,850) và **dưới** các ca gõ sai cần giữ (`microsft`→Microsoft 0,941, `teslla`→Tesla 0,909).

Có một chỗ cố ý **không** nới: `amazn` bị từ chối. Nới đủ để nhận `amazn` thì `azure` sẽ
khớp `Azul` (hãng bay Brazil, độ giống 0,889) — đúng loại lỗi đang sửa. Thay vào đó, lời
từ chối kèm gợi ý để người dùng tự chọn.

Nguy hiểm nhất không phải `lookup_financials` mà là `ensure_text_available`: nó **tải về
và ghi vĩnh viễn** 10-K vào vector store. Khớp nhầm ở đó nghĩa là báo cáo của doanh
nghiệp khác nằm lại trong chỉ mục dưới mã sai, và mọi câu hỏi sau đều lấy nhầm nguồn.

Khóa lại bằng `tests/test_resolver.py`: **16 ca phải từ chối · 30 ca phải vẫn nhận đúng**.
Nhóm thứ hai quan trọng ngang nhóm thứ nhất — sửa lỗi mà làm hỏng chức năng đang chạy thì
không phải là sửa.

### B. `graph_neighbors` bị cạnh hạ tầng nhấn chìm

Đo trước khi sửa, với `limit=12`:

| Thực thể | Cạnh trả về |
|---|---|
| NVIDIA | 12/12 hạ tầng · **0 tri thức** |
| Microsoft | 12/12 hạ tầng · **0 tri thức** |
| Apple | 12/12 hạ tầng · **0 tri thức** |

Công cụ duyệt đồ thị tri thức trả về **không một quan hệ tri thức nào** cho ba doanh
nghiệp được phủ tốt nhất — mà vẫn báo `status: ok`, nên agent tin là đã tra xong và kết
luận chúng không có quan hệ nào trong đồ thị.

Hai nguyên nhân chồng lên nhau:

- Truy vấn khớp **mọi** loại cạnh, kể cả 59.802 cạnh `HAS_FINANCIALS` — nhiều gấp 28 lần
  toàn bộ tri thức trích từ hồ sơ cộng lại.
- `ORDER BY r.confidence DESC` — trong Neo4j, `NULL` được xếp **lên đầu** khi sắp giảm
  dần, mà cạnh hạ tầng thì không có thuộc tính `confidence`. Chúng chiếm sạch 12 chỗ.

Sửa: loại `INFRA_RELATIONS` ngay trong mệnh đề `WHERE`, và đổi sang
`ORDER BY coalesce(r.confidence, 0) DESC` để cạnh thiếu điểm không nhảy lên đầu lần nữa.
Sau khi sửa: **0 hạ tầng + 12 tri thức** cho cả sáu doanh nghiệp đã thử.

### C. `graph_path` đọc ngược chiều cạnh

`graph_neighbors` đã được sửa để giữ chiều thật của cạnh, nhưng `graph_path` thì chưa. Nó
dùng mẫu vô hướng và chỉ trả về tên loại cạnh, nên câu hỏi bắc cầu chủ lực ra:

```
TSMC -[SUPPLIED_BY]- NVIDIA -[COMPETES_WITH]- Microsoft     <- đọc thành "TSMC được NVIDIA cung cấp"
```

trong khi cạnh thật là `NVIDIA -[SUPPLIED_BY]-> TSMC`. Nó cũng chỉ trả **một** đường ngắn
nhất trên mọi loại cạnh, nên với doanh nghiệp Việt Nam đường đó gần như luôn đi qua một quỹ
ETF nắm cả hai (FPT → Norges Bank → Vinamilk).

Nay mỗi cạnh ghi rõ `source` / `target`, và đường đi được viết với mũi tên chỉ chiều thật:
`TSMC ←[SUPPLIED_BY]— NVIDIA —[COMPETES_WITH]→ Microsoft`. Đường kinh doanh
(`business_paths`) và đường sở hữu (`ownership_paths`) được tìm riêng. Đây là lần thứ tư
cùng một kiểu lỗi: một chỗ đã sửa, chỗ tương tự bên cạnh thì chưa.

Bản sửa đầu giới hạn 3 **đường**, và chạy lại bộ đánh giá lộ ra ngay một lỗi mới. ASML →
NVIDIA có 5 đường ngắn nhất nhưng chỉ 2 **tuyến** (qua Intel, qua TSMC). Ba biến thể khác
loại cạnh của tuyến Intel chiếm hết chỗ, nên tuyến qua TSMC (đúng mắt xích chuỗi cung ứng
chip AI) biến mất và recall câu đó tụt còn 67%. Nay giới hạn theo tuyến: mỗi chuỗi node một
đường đại diện, các quan hệ khác của cùng tuyến ghi ở `other_relations`. Chạy lại 3 câu bắc
cầu × 3 lần: 9/9 đạt recall 100%.
