# Các chức năng ngoài hỏi–đáp

Hồ sơ tự động, theo dõi và cảnh báo, mạng lưới sở hữu, so sánh ngành, gợi ý đầu tư: cách hoạt động và vì sao thiết kế như vậy. Quay lại [README](../README.md).

## Năm chức năng vượt ra ngoài hỏi–đáp

Ba tầng dữ liệu và bảy công cụ đầu tiên đều phục vụ MỘT việc: người dùng hỏi, agent trả
lời. Điều đó đặt toàn bộ gánh nặng lên người dùng — họ phải biết trước cần hỏi gì. Năm
chức năng dưới đây đảo lại: agent tự chạy một chuỗi bước đã định sẵn.

Cả năm đi theo cùng một nguyên tắc, và nguyên tắc ấy là điều quan trọng nhất cần nhớ:

> **Mã lệnh quyết định chạy gì và tính mọi con số. LLM chỉ viết lời, và lời đó vẫn phải
> qua lớp đối chiếu số.**

Lý do: ở hỏi–đáp, câu hỏi có thể là bất cứ thứ gì nên phải để LLM chọn công cụ. Ở đây câu
hỏi luôn cố định ("doanh nghiệp này thế nào", "ai đứng sau nó", "nó mạnh hay yếu so với
ngành"), nên danh sách việc phải làm viết sẵn được. Để LLM tự chọn chỉ thêm một chỗ hỏng
mà không thêm khả năng nào.

### 1. Hồ sơ phân tích tự động — `scripts/19_company_brief.py`

Đưa một cái tên, agent chạy bảy bước thu thập rồi dựng hồ sơ bảy mục: quy mô và xu hướng,
vị trí trong ngành, rủi ro doanh nghiệp tự nêu, chiến lược, cơ cấu sở hữu, quan hệ kinh
doanh, và **điều hệ thống KHÔNG biết**.

Mục cuối là mục quan trọng nhất, và nó được **sinh từ chính dữ liệu thiếu** chứ không viết
tay: không có số liệu quý, không có giá cổ phiếu, báo cáo mới nhất đã mấy năm tuổi, chữ do
OCR. Một hồ sơ trông đầy đủ khiến người đọc mặc định phần không được nhắc là không đáng kể.

### 2. Theo dõi & cảnh báo — `scripts/20_watch.py`

Giữ một danh sách doanh nghiệp, chụp ảnh nền dữ liệu của từng mã, và mỗi lần cập nhật thì
so với ảnh nền để báo cái gì đã đổi. Chạy tự động ở cuối mỗi lần `18_refresh.py --apply`.

Sáu loại thay đổi được phát hiện, và loại **đáng giá nhất là loại không ai để ý**: `so_cu_bi_sua`
— một năm tài chính đã nằm trong kho từ lâu bỗng mang giá trị khác, tức doanh nghiệp khai
lại hoặc nguồn sửa số. Không có gì khác trong hệ thống báo ra việc này, trong khi mọi câu
trả lời đã đưa dựa trên con số cũ đều sai từ lúc đó.

Hai quy tắc được viết cứng vào thiết kế:

* **Cảnh báo nói DỮ LIỆU đổi, không nói THẾ GIỚI đổi.** Hôm nay xuất hiện báo cáo 2024
  không có nghĩa doanh nghiệp vừa công bố hôm nay — rất có thể họ công bố từ tháng ba còn
  hệ thống tới nay mới nạp. Ngày trong cảnh báo là ngày *phát hiện*.
* **Chưa theo dõi ≠ không có thay đổi.** Công cụ `recent_changes` trả trạng thái riêng
  `not_watched`, vì trả lời "không có thay đổi nào" cho một mã chưa từng chụp ảnh nền là
  câu trả lời của một hệ thống chưa hề nhìn.

### 3. Mạng lưới sở hữu — `scripts/21_ownership.py`

Đi ngược chuỗi `OWNED_BY` nhiều tầng để tìm ai đứng sau một doanh nghiệp qua pháp nhân
trung gian — phép toán mà cơ sở dữ liệu quan hệ làm rất tệ còn đồ thị làm rất tự nhiên.
Đo được trong đồ thị: 891 cạnh sở hữu doanh nghiệp↔doanh nghiệp, 511 chuỗi hai tầng, 283
chuỗi ba tầng.

**Phân biệt quan trọng nhất của cả chức năng này:**

| | Quyền lợi kinh tế | Quyền kiểm soát |
|---|---|---|
| Là gì | tích các tỷ lệ dọc chuỗi — phần lãi thực nhận | mọi mắt xích đều trên 50% |
| Trường | `quyen_loi_kinh_te_pct` | `chuoi_kiem_soat` (boolean) |

A nắm 51% của B, B nắm 51% của C: quyền lợi kinh tế của A trong C là **26,01%**, nhưng A
**kiểm soát C hoàn toàn**. Nhân phần trăm rồi gọi kết quả là "mức độ kiểm soát" làm một
quan hệ chi phối tuyệt đối trông như khoản đầu tư nhỏ.

Ca thật trong dữ liệu, dùng làm ca kiểm thử: Vinamilk → Vilico (68,94%) → Mocchau Milk
(59,3%) — quyền lợi kinh tế 40,88%, **kiểm soát: CÓ**. Cùng qua Vilico nhưng sang Lâm Đồng
Foodstuffs (38,3%) thì 26,4% và **kiểm soát: KHÔNG**. Con số đơn thuần không phân biệt được
hai trường hợp này.

#### Một lỗi đo được, và vì sao nó không sửa được bằng lời nhắc

Hỏi thử *"Vinamilk kiểm soát Mộc Châu Milk ở mức nào?"*, agent trả lời **"Vinamilk không
kiểm soát"** — ngược hẳn sự thật. Nó đọc `chuoi_nay_kiem_soat: false` của chuỗi trực tiếp
8,85%, một trong 14 chuỗi trả về, và bỏ qua chuỗi qua Vilico có `true`.

Trước đó kết quả đã mang sẵn một dòng `luu_y_bat_buoc` dặn đúng việc ấy, và mô hình vẫn
bỏ qua. Ba lần sửa, mỗi lần một bậc:

1. **Thêm `chain_between`** — hỏi về hai doanh nghiệp trước đó chỉ đi tìm *cổ đông chung*,
   không hề hỏi *bên này có nắm bên kia không*. Câu trả lời thiếu hẳn chuỗi 40,88%.
2. **Đổi tên trường thành `chuoi_nay_kiem_soat`** — chữ "này" nói rõ nó đúng cho RIÊNG một
   chuỗi, và thêm `ket_luan` viết sẵn bằng lời ở mức quan hệ.
3. **Tách hẳn hai danh sách** `cac_chuoi_kiem_soat_doanh_nghiep_nay` và
   `cac_chuoi_doanh_nghiep_nay_kiem_soat`, chỉ chứa chuỗi kiểm soát.

Chỉ sau bước 3 câu trả lời mới đúng. Bài học: **lời nhắc trong prompt là thứ mô hình có
thể bỏ qua; một trường dữ liệu chỉ chứa kết luận thì không.** Khi 12/14 chuỗi là nhiễu,
việc lọc phải do mã lệnh làm, không phải giao cho mô hình rồi dặn nó cẩn thận.

### 4. So sánh ngành tự động — `scripts/22_peers.py`

"Biên lợi nhuận ròng 11%" không nói lên điều gì cho tới khi biết ngành đạt bao nhiêu. Tự
tìm nhóm so sánh theo hai cách, và **nói rõ đang dùng cách nào**:

* **ngành** — doanh nghiệp Việt Nam có sẵn trường `sector`, 13 ngành, 1.532 doanh nghiệp
* **`COMPETES_WITH`** — doanh nghiệp Mỹ không có trường ngành, nhưng có 215 cạnh đối thủ do
  LLM trích từ chính hồ sơ 10-K. Đây là đối thủ **doanh nghiệp tự nêu tên**, chính xác hơn
  hẳn một ô phân loại, nên nó được ưu tiên.

Bốn chốt chặn, mỗi chốt chặn một cách cho ra con số sai mà không báo lỗi:

* **Không bao giờ so giữa hai đồng tiền.** Doanh thu tính bằng VND đặt cạnh doanh thu tính
  bằng USD cho ra thứ tự hoàn toàn bịa. Số doanh nghiệp bị loại được **đếm và nêu ra**.
* **Mẫu số riêng cho từng chỉ tiêu.** Đo được: 28/28 ngân hàng Việt Nam không có
  `gross_profit`. Xếp hạng trên chỉ tiêu mà nửa nhóm không có sẽ cho "đứng thứ 3" trong khi
  chỉ có 4 doanh nghiệp tham gia.
* **Chọn năm so sánh theo độ phủ của nhóm**, không theo năm mới nhất của riêng doanh nghiệp
  đang xét — nếu không thì doanh nghiệp công bố sớm được so với vài doanh nghiệp cũng công
  bố sớm, rồi gọi đó là "xếp hạng ngành".
* **Dưới 3 doanh nghiệp thì không dựng bảng.** "Đứng thứ 2 trong 3" là câu vô dụng đội lốt
  một con số. Trả về lý do thay vì một bảng trông thuyết phục.

### 5. Gợi ý đầu tư — `scripts/25_suggest.py`

> ⚠️ **Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ trước khi thực hiện theo.** Mức gợi ý
> **không dựa trên giá cổ phiếu** — một doanh nghiệp tốt vẫn có thể là khoản đầu tư tệ nếu
> giá đã quá cao.

Ba mức **Nên mua / Theo dõi / Tránh**, chỉ cho doanh nghiệp **niêm yết tại Việt Nam**.
Doanh nghiệp Mỹ tham gia với vai trò tín hiệu ngành, không được xếp mức riêng. Hai chế độ:
một doanh nghiệp (*"Có nên mua FPT không?"*) và xếp hạng cả ngành (*"Nên đầu tư vào ngân
hàng nào?"*).

#### Bảng chấm điểm — công bố, không giấu trong mô hình

| Nhóm | Chỉ tiêu | Trọng số |
|---|---|---:|
| Tăng trưởng | CAGR doanh thu, CAGR lợi nhuận (tối đa 5 năm) | 20 |
| Sinh lời | ROE, biên ròng — kèm **phân vị trong ngành** | 20 |
| Sức khỏe tài chính | Nợ phải trả/vốn chủ, tiền mặt/tổng tài sản | 15 |
| Chất lượng lợi nhuận | Dòng tiền kinh doanh/lợi nhuận, lợi nhuận hoạt động/lợi nhuận sau thuế | 10 |
| Ổn định | Số năm lỗ, hệ số biến động biên lợi nhuận | 10 |

Ngưỡng: **≥70 Nên mua · 45–70 Theo dõi · <45 Tránh**, tính trên 5 nhóm của **chính doanh
nghiệp**. Hai nhóm dưới là **bối cảnh ngành**: vẫn tính, vẫn hiển thị kèm đánh giá thuận lợi /
trung tính / bất lợi, nhưng **không cộng vào điểm**:

| Bối cảnh | Nguồn |
|---|---|
| **Ngành toàn cầu** | Trung vị doanh nghiệp **Mỹ** cùng ngành: tăng trưởng doanh thu, thay đổi biên |
| **Vĩ mô thế giới** | 9 chỉ số **FRED**, quy về ngành qua bảng độ nhạy |

**Vì sao không cộng vào điểm.** Bản đầu tính hai nhóm này với trọng số 10 + 15. Nhưng chúng
giống hệt nhau cho mọi doanh nghiệp trong một ngành: cả 28 ngân hàng cùng nhận vĩ mô 38
điểm, ngành Mỹ 81,1 điểm. Vì vậy chúng không đổi thứ hạng trong ngành nhưng kéo cả ngành qua
ngưỡng cùng lúc. Mô phỏng trên dữ liệu thật: điểm vĩ mô +20 sau một đợt FRED cập nhật thì ngân
hàng "Nên mua" từ 7 lên 10, trong khi không ngân hàng nào thay đổi gì trong kinh doanh. Với
backtest (điểm năm N có dự báo kết quả năm N+1 không), phần đó là nhiễu chung của cả ngành.
Ca kiểm thử khóa tính chất: đổi vĩ mô và ngành Mỹ từ 0 lên 100 thì điểm và mức không đổi.

Mã lệnh tính mọi điểm; LLM chỉ chép lại mức và viết lời giải thích. Lý do vẫn như các chức
năng trước: người đọc không đồng ý với phương pháp thì thấy ngay chỗ để không đồng ý, thay
vì phải tin một mức do mô hình "cảm thấy".

#### Bốn quyết định thiết kế, mỗi cái chặn một kiểu sai

**"Không biết" không được giả làm "trung tính".** Nhóm thiếu dữ liệu bị **loại** và trọng
số chia lại cho các nhóm còn lại — không được cho 50 điểm. Tính được dưới 70% tổng trọng
số thì **không xếp mức nào**. Cho điểm trên một nền thiếu là đoán, và một lời đoán mang
nhãn "Nên mua" là thứ nguy hiểm nhất hệ thống này có thể sinh ra.

**Ngân hàng và bảo hiểm chấm bằng bảng riêng.** Đo được: dòng tiền kinh doanh / lợi nhuận
của VCB nhảy từ **−1,16 (2023) lên 3,30 (2025)** — tiền gửi và cho vay đều chảy qua dòng
tiền kinh doanh, nên tỷ lệ ấy vô nghĩa với ngân hàng. Nợ cao cũng là bản chất ngành. Áp
chung một bảng thì mọi ngân hàng bị chấm "Tránh".

**Hai chốt chặn cứng:** đang lỗ năm gần nhất hoặc vốn chủ âm thì **không bao giờ "Nên
mua"**. Trên dữ liệu thật, chốt này **chưa kích hoạt lần nào**: bảng điểm tự nó đã đủ khắt
khe với doanh nghiệp lỗ, chốt chặn là lưới an toàn cuối cùng.

**Doanh nghiệp quá nhỏ không được gắn mức, kể cả khi hỏi riêng.** Chế độ xếp hạng ngành bỏ
doanh nghiệp doanh thu dưới 500 tỷ đồng (không có dữ liệu thanh khoản, quy mô là chỉ dấu thay
thế). Bản đầu thì hỏi riêng một mã vẫn gắn mức đầy đủ: HPD (doanh thu 52 tỷ đồng) đạt 73,1
điểm và nhận "Nên mua" trong khi không có mặt trong danh sách ngành của chính nó. Nay hai chế
độ cùng một luật; hỏi riêng thì vẫn nêu điểm từng nhóm để tham khảo.

**Câu cảnh báo do mã lệnh chèn, không do mô hình viết.** Luật 6 có dặn mô hình nêu cảnh
báo, nhưng dự án này đã đo được ở phần mạng lưới sở hữu rằng lời dặn là thứ mô hình có
thể bỏ qua. Nên `node_answer` tự gắn câu cảnh báo vào cuối hễ lượt đó có gọi công cụ gợi ý.

**Và cảnh báo xuất hiện đúng MỘT lần.** Chiều ngược lại cũng xảy ra: luật 6b dặn mô hình
*không* tự chép cảnh báo, nhưng đo 6 câu hỏi đầu tư × 3 lượt thì 17/18 câu trả lời vẫn tự
chép ("**Lưu ý:** Đây là gợi ý do AI đưa ra…"), rồi mã lệnh gắn thêm khối chuẩn — người đọc
thấy hai cảnh báo nối nhau. `strip_disclaimer_echo` bỏ phần tự chép trước khi gắn khối chuẩn,
theo từng DÒNG chứ không theo đoạn. Bản đầu bỏ theo đoạn và chạy thử trên 36 câu trả lời
thật thì xóa nhầm hai chỗ: tiêu đề "Mức gợi ý: Nên mua" đứng ngay trên đoạn tự chép, và dòng
"Doanh thu gần nhất: 156.116 tỷ" nằm chung khối với một dòng cảnh báo. Cả hai thành ca hồi quy.

**Câu xin lời khuyên luôn đi qua công cụ gợi ý.** Hỏi "Có nên mua cổ phiếu NVIDIA không?" 19
lần, bộ định tuyến bỏ sót `investment_suggestion` một lần — và khối trả lời tự viết "nên mua",
không điểm số, không cảnh báo. Lời nhắc định tuyến đã khóa bằng mã băm nên không sửa ở đó;
`ensure_advice_call` chạy sau định tuyến: câu khớp mẫu xin lời khuyên ("có nên mua/đầu tư",
"đáng mua"…) mà thiếu công cụ thì mã lệnh tự thêm, CHỈ khi biết chắc đối tượng (doanh nghiệp
trong chính lời gọi của bộ định tuyến, hoặc ngành nêu rõ trong câu "… nào"). Không câu nào
trong 109 câu của bộ đánh giá khớp mẫu, nên thực nghiệm không đổi.

**Số tiền VND trong kết quả gợi ý có bản đọc được.** 11/18 câu trả lời đầu tư vẫn chép
"107.486.475.936.000,0 VND" dù lời nhắc dặn viết "tỷ đồng". Kết quả công cụ nay kèm trường
`*_hien_thi` ("107.486,48 tỷ đồng") cạnh số gốc — số gốc giữ nguyên vì lớp đối chiếu số so với
nó. Đo lại: 0/18. Toàn bộ đầu ra cũ của 13 ngành và 154 mã trùng từng byte khi gỡ trường mới.

#### Vĩ mô thế giới — số chính thức, có ngày, và có hạn tuổi

Mô hình local không lên mạng được và kiến thức dừng ở ngày huấn luyện; hỏi nó "lãi suất
Fed hiện bao nhiêu" thì nó trả lời bằng con số quá khứ, rất tự tin. Nên vĩ mô lấy từ **FRED**:

| Chỉ số | Mã FRED | Đơn vị thay đổi | Hạn tuổi |
|---|---|---|---:|
| Lãi suất Fed · Lợi suất TPCP Mỹ 10 năm | `DFF` · `DGS10` | **điểm phần trăm** | 14 ngày |
| Sức mạnh đồng USD · Dầu Brent | `DTWEXBGS` · `DCOILBRENTEU` | % | 14–21 ngày |
| CPI Mỹ · PPI sắt thép · Bán lẻ Mỹ | `CPIAUCSL` · `WPU101` · `RSAFS` | % | 100 ngày |
| Giá đồng · Giá cao su thế giới | `PCOPPUSDM` · `PRUBBUSDM` | % | 130 ngày |

Lãi suất đo bằng **điểm phần trăm**, không phải phần trăm thay đổi: từ 3% lên 4% là "tăng 1
điểm", tính theo phần trăm thì thành "tăng 33%" và nghe như thảm họa. Chuỗi quá hạn tuổi
bị **loại** chứ không dùng số của ba tháng trước như tình hình hôm nay.

**Bảng độ nhạy ngành–vĩ mô là giả định của tác giả**, viết rõ trong `SENSITIVITY` của
`src/agent/macro.py` kèm lý do từng dòng — lãi suất tăng thì bất động sản thiệt, bảo hiểm
có khi lợi. Không có cách "đúng" khách quan để quy một chỉ số vĩ mô thành điểm ngành, nên
giả định phải công bố để phản biện được.

**FRED không có số liệu Việt Nam** — đã thử tỷ giá VND/USD và CPI Việt Nam, cả hai "series
does not exist". Nên đây là vĩ mô **thế giới tác động lên** Việt Nam, và mọi kết quả nói rõ
điều đó.

#### Doanh nghiệp Mỹ cùng ngành — vì sao liên quan

Ngành ở hai nước chịu chung chu kỳ: giá thép thế giới đi xuống thì Hòa Phát lẫn Nucor
cùng chịu; khách Mỹ cắt ngân sách công nghệ thì FPT lẫn các hãng IT Mỹ cùng mất đơn.
Doanh nghiệp Mỹ công bố đầy đủ và nhanh qua SEC, nên tình hình của họ là chỉ dấu sớm.

Cần mã ngành cho doanh nghiệp Mỹ — trước đó chưa có. `scripts/24_load_us_sectors.py` lấy
**mã SIC chính thức từ SEC**: 5.660/6.074 doanh nghiệp có mã, 0 lỗi. 13 ngành Việt Nam
được ánh xạ sang khoảng mã SIC trong `SECTOR_SIC`; mỗi ngành dựa trên **84–587 doanh
nghiệp Mỹ**. Chỉ dùng **tỷ lệ không đơn vị** và **trung vị** — không đặt doanh thu VND cạnh
doanh thu USD.

#### Kết quả trên toàn bộ dữ liệu Việt Nam

1.532 doanh nghiệp → **759 được xếp mức** (741 bỏ vì doanh thu dưới 500 tỷ đồng, 32 bỏ vì
thiếu dữ liệu):

| Nên mua | Theo dõi | Tránh |
|---:|---:|---:|
| 251 (33%) | 351 (46%) | 157 (21%) |

Bản đầu (cộng cả vĩ mô và ngành Mỹ vào điểm) cho 29% / 58% / 13%. Bỏ 25 điểm chung cả ngành
thì mức phân tán rộng hơn: điểm phản ánh khác biệt giữa các doanh nghiệp chứ không bị kéo
về giữa. Độ nhạy của ngưỡng "Nên mua": **≥70 → 33%**, **≥75 → 22%**, **≥80 → 12%**. Ngưỡng
sẽ được chọn lại trên tập 2021–2022 khi backtest (Tuần 5–6). Toàn bộ 13 ngành chấm xong
trong 1,5 giây.

#### Một lỗi im lặng có sẵn từ trước, lộ ra nhờ ĐO TRƯỚC KHI XÂY

Trước khi viết bảng điểm, đo độ phủ từng chỉ tiêu: **dòng tiền kinh doanh của doanh nghiệp
Việt Nam = 0%**. Không phải VCI thiếu dữ liệu — VCI viết tiêu đề
`"Net cash inflows/(outflows) from operating activities"` **có dấu ngoặc đơn**, còn code tìm
chuỗi **không ngoặc**; ngân hàng thì viết `"Net cash from operating activities"`. Cả hai
trượt, và thiếu một chỉ tiêu trông y hệt doanh nghiệp không công bố chỉ tiêu ấy — không gì
báo lỗi. Sửa xong và nạp lại: **0% → 100%**. Chạy chức năng theo dõi ở chế độ thử ngay sau
đó xác nhận lần nạp lại chỉ **thêm** dòng tiền, không đổi con số cũ nào.

Không đo trước thì nhóm "chất lượng lợi nhuận" vẫn chạy, vẫn ra điểm — chỉ là điểm ấy được
tính từ một nửa số chỉ tiêu mà không ai biết.

#### Định giá tham khảo: P/E, P/B — hiển thị, KHÔNG tính điểm

Một doanh nghiệp tốt ở P/E gấp ba trung vị ngành là một câu chuyện khác, nên người đọc cần
thấy định giá. `scripts/26_load_vietnam_market_cap.py` lấy **vốn hóa** từ chính danh sách
niêm yết VCI (một lần gọi cho cả sàn, 1.513/1.532 doanh nghiệp có vốn hóa) và ghi lên node
Company kèm ngày lấy; `18_refresh.py` chạy bước này mỗi ngày. Mỗi kết quả gợi ý mang thêm
khóa `dinh_gia`: P/E, P/B, trung vị P/E ngành, và "cao hơn / gần / thấp hơn trung vị ngành"
(lệch quá ±20%). Không dùng chữ "rẻ / đắt": P/E thấp có thể vì thị trường chờ lợi nhuận
giảm, đó là nhận định chứ không phải dữ kiện.

Ba quyết định:

1. **Không cộng vào điểm.** Chỉ có vốn hóa của một ngày, không có lịch sử giá, nên không
   kiểm được P/E thấp có đi trước lợi suất tốt không. Và cộng vào thì mức gợi ý đổi theo giá
   mỗi phiên dù doanh nghiệp không đổi gì, đúng cái lỗi đã gỡ khỏi vĩ mô. Đo trước/sau trên
   759 doanh nghiệp xếp mức và 154 mã hỏi riêng: điểm, mức, điểm từng nhóm **trùng từng byte**.
2. **P/E = vốn hóa hôm nay / lợi nhuận thuộc cổ đông công ty mẹ của năm tài chính gần
   nhất**, không phải bốn quý gần nhất như bảng giá. Năm đó được ghi kèm để không ai đem so
   thẳng với P/E trên bảng giá.
3. **Vốn hóa quá 7 ngày tuổi thì không tính P/E** và nói rõ vì sao. Giá có thể đi 20–30%
   trong một tháng; P/E trên vốn hóa cũ trông chính xác tới hai chữ số mà sai về bản chất.

#### Điều gợi ý này KHÔNG xét — và mọi kết quả đều tự liệt kê

* Xu hướng giá, thanh khoản, giá mục tiêu — chỉ có vốn hóa của một ngày (P/E, P/B ở trên chỉ
  để tham khảo)
* Vĩ mô trong nước (lãi suất, tỷ giá, lạm phát Việt Nam)
* Tin tức, sự kiện, kết quả kinh doanh theo quý
* Khẩu vị rủi ro, khung thời gian và danh mục của người dùng
* **Tính đúng của khuyến nghị chưa được kiểm chứng** — muốn biết phải backtest (chấm bằng
  dữ liệu năm trước rồi so với kết quả năm sau). Thứ đã kiểm chứng là **tính nhất quán**
  (cùng một doanh nghiệp ra cùng điểm dù hỏi riêng hay trong danh sách) và **các chốt chặn**.

### Dùng thử

```bash
.venv/Scripts/python.exe scripts/19_company_brief.py FPT              # ho so day du
.venv/Scripts/python.exe scripts/19_company_brief.py NVDA --no-narrate  # thuan du lieu, 2 giay
.venv/Scripts/python.exe scripts/20_watch.py --add FPT --add "Hoa Phat"
.venv/Scripts/python.exe scripts/20_watch.py --check
.venv/Scripts/python.exe scripts/20_watch.py --history --days 7
.venv/Scripts/python.exe scripts/21_ownership.py Vinamilk
.venv/Scripts/python.exe scripts/21_ownership.py FPT --common "FPT Retail"
.venv/Scripts/python.exe scripts/22_peers.py FPT
.venv/Scripts/python.exe scripts/22_peers.py "Hoa Phat" --year 2024
.venv/Scripts/python.exe scripts/25_suggest.py FPT                     # goi y mot ma
.venv/Scripts/python.exe scripts/25_suggest.py --sector "ngan hang"    # xep hang ca nganh
```

Hoặc hỏi thẳng trong khung chat — agent tự chọn công cụ:
*"Phân tích giúp tôi doanh nghiệp Hòa Phát"* · *"Ai thực sự đứng sau Vinamilk?"* ·
*"FPT mạnh hay yếu so với ngành?"* · *"Có gì mới với FPT không?"* ·
*"Có nên mua cổ phiếu FPT không?"* · *"Nên đầu tư vào ngân hàng nào?"*
