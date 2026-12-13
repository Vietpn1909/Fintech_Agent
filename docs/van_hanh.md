# Cài đặt, chạy và vận hành

Toàn bộ các bước dựng dữ liệu, giao diện web và API, phiên trò chuyện, deploy, nhật ký, cập nhật định kỳ và sao lưu. Quay lại [README](../README.md).

## Cài đặt

```bash
docker compose up -d
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
cp .env.example .env
```

Mở `.env` và điền `SEC_USER_AGENT` bằng **tên + email thật** — SEC trả về 403 cho mọi
request không khai danh tính (Fair Access Policy).

Bật LM Studio → tab **Developer** → **Start Server**, đặt **Context Length ≥ 16384**
(mặc định 4096 sẽ cắt cụt chunk và làm hỏng bước trích xuất đồ thị).

**Hoặc gọi mô hình qua API.** Mã gọi mô hình theo chuẩn OpenAI, nên đổi nơi chạy chỉ là đổi bốn
biến `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_REASONING_MODEL`, `LLM_EXTRACTION_MODEL` trong `.env` rồi
khởi động lại máy chủ. Hiện máy chủ web dùng DeepSeek V4 Flash qua Tencent EdgeOne Makers
(`https://ai-gateway.edgeone.link/v1`, model `@makers/deepseek-v4-flash`); dòng LM Studio cũ giữ
lại dưới dạng chú thích để quay về. Cần biết khi đổi:

- **Các con số đánh giá trong README đo với Gemma 4 26B chạy local.** Đổi mô hình là phải chạy lại
  `08_run_eval.py` và `test_guardrails.py` trước khi dùng các con số đó cho mô hình mới. DeepSeek V4.1
  Flash (qua OpenRouter) đã đạt 60/60, 56/56 và 158/158 câu khó; bản V4 đang dùng chưa được chấm.
- **Câu hỏi và dữ liệu công cụ được gửi tới nhà cung cấp.** Cơ sở dữ liệu, chỉ mục và lịch sử trò
  chuyện vẫn ở trên máy.
- **Mô hình phải tắt được phần suy nghĩ** (`reasoning_effort="none"`) và nhận ép khuôn JSON. Gemma 4
  31B miễn phí trên Requesty không tắt được nên chậm gấp bốn lần; Claude Haiku 5.5 qua OpenRouter gọi
  công cụ thiếu tham số.
- **Cổng không có `/models`** (như EdgeOne) vẫn được tính là sống, xem `src/llm/client.py:ping`.

## Chạy pipeline

```bash
.venv/Scripts/python.exe scripts/00_benchmark_llm.py
```
Đo tốc độ thực tế của model đang nạp rồi điền `LLM_EXTRACTION_MODEL` và
`LLM_REASONING_MODEL` trong `.env` theo số đo. **Đừng bỏ qua** — chênh lệch giữa 8 tok/s
và 40 tok/s là chênh lệch giữa chạy qua đêm và chạy trong một tiếng.

```bash
# --- Tầng số liệu: toàn bộ 6.074 doanh nghiệp, không cần LLM ---
curl -L -H "User-Agent: Ten Ban email@cua.ban" -o data/raw/companyfacts.zip \
     https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip
.venv/Scripts/python.exe scripts/05_load_full_universe.py --workers 8

# --- Tầng văn bản ---
.venv/Scripts/python.exe scripts/06_build_text_index.py --tier ecosystem
.venv/Scripts/python.exe scripts/06_build_text_index.py --top-revenue 500   # tùy chọn

# --- Tầng đồ thị (cần LM Studio) ---
# ⚠️ Ba bước này là MỘT khối, phải chạy đủ và đúng thứ tự — xem mục "Thứ tự pipeline".
.venv/Scripts/python.exe scripts/04_build_knowledge_graph.py --limit 10   # chạy thử
.venv/Scripts/python.exe scripts/04_build_knowledge_graph.py --resume     # chạy thật
.venv/Scripts/python.exe scripts/09_resolve_entities.py                   # gộp node tách đôi
.venv/Scripts/python.exe scripts/11_merge_graph_entities.py --apply       # gộp vào bản ghi SEC

# --- Tầng số liệu Việt Nam (không cần LM Studio) ---
.venv/Scripts/python.exe scripts/12_load_vietnam_metrics.py --resume --apply      # 1.532 mã · ~37 phút
.venv/Scripts/python.exe scripts/13_load_vietnam_shareholders.py --resume --apply # cổ đông · ~9 phút
.venv/Scripts/python.exe scripts/14_load_vietnam_profiles.py --resume --apply     # mô tả DN · ~11 phút
.venv/Scripts/python.exe scripts/15_load_vietnam_annual_reports.py --apply   # báo cáo thường niên · ~12 phút

# --- Bon chuc nang vuot ra ngoai hoi-dap ---
.venv/Scripts/python.exe scripts/19_company_brief.py FPT   # ho so phan tich tu dong
.venv/Scripts/python.exe scripts/20_watch.py --add FPT     # theo doi mot doanh nghiep
.venv/Scripts/python.exe scripts/20_watch.py --check       # du lieu da doi nhung gi
.venv/Scripts/python.exe scripts/21_ownership.py Vinamilk  # mang luoi so huu nhieu tang
.venv/Scripts/python.exe scripts/22_peers.py FPT           # so sanh voi nhom cung nganh
.venv/Scripts/python.exe scripts/24_load_us_sectors.py --apply  # ma nganh SIC cho DN My (~45 phut, 1 lan)
.venv/Scripts/python.exe scripts/25_suggest.py FPT         # goi y dau tu (can FRED_API_KEY)
.venv/Scripts/python.exe scripts/26_load_vietnam_market_cap.py --apply  # von hoa VN cho P/E, P/B (vai giay)
.venv/Scripts/python.exe scripts/27_preload_text.py --apply  # nap san 10-K cho 100 DN My lon nhat (~70 phut, chay lai duoc)
.venv/Scripts/python.exe scripts/28_fix_xbrl_scale.py --apply  # sua so XBRL khai sai bac (chi DN co khac biet)

# --- Vận hành ---
.venv/Scripts/python.exe scripts/23_backup.py --backup     # sao luu Neo4j + Qdrant (~31 giay)
.venv/Scripts/python.exe scripts/23_backup.py --list       # cac ban dang co
.venv/Scripts/python.exe scripts/23_backup.py --check      # doi chieu tep voi manifest
.venv/Scripts/python.exe scripts/18_refresh.py             # chay thu, xem cai gi da cu
.venv/Scripts/python.exe scripts/18_refresh.py --apply     # cap nhat that
.venv/Scripts/python.exe scripts/17_show_logs.py --tail 10 # 10 luot gan nhat
.venv/Scripts/python.exe scripts/17_show_logs.py --tools   # thong ke trang thai cong cu

# --- Kiểm thử: một lệnh cho cả sáu bộ ---
.venv/Scripts/python.exe tests/run_all.py            # mọi bộ chạy được, bộ thiếu dịch vụ báo BỎ QUA
.venv/Scripts/python.exe tests/run_all.py --strict   # thiếu dịch vụ cũng tính là hỏng

# --- Đánh giá ---
.venv/Scripts/python.exe scripts/07_build_testset.py                 # sinh 34 câu hỏi
.venv/Scripts/python.exe scripts/08_run_eval.py --numeric-only       # chấm xác định (Mỹ)
.venv/Scripts/python.exe scripts/08_run_eval.py --vietnam --numeric-only   # bộ Việt Nam
.venv/Scripts/python.exe scripts/08_run_eval.py --all --numeric-only       # cả hai bộ
.venv/Scripts/python.exe scripts/08_run_eval.py --all --numeric-only --config C2   # đối chứng C1–C4
.venv/Scripts/python.exe scripts/08_run_eval.py                      # thêm RAGAS

# --- Giao diện web ---
.venv/Scripts/python.exe run_web.py          # mo http://localhost:8000
.venv/Scripts/python.exe run_web.py --lan    # cho may khac trong mang LAN xem
```

Xem đồ thị: <http://localhost:7474> (neo4j / fintech123) · Qdrant: <http://localhost:6333/dashboard>

## Giao diện web

`http://localhost:8000` — một trang duy nhất gồm phần giới thiệu (dùng cho PR, quảng bá,
slide bảo vệ) và khung demo hoạt động thật.

### Vì sao bỏ Streamlit

Bản đầu dùng Streamlit. Nó tiện để dựng nhanh nhưng hỏng ở ba điểm đúng lúc cần nhất:

| | Streamlit | FastAPI + trang tĩnh |
|---|---|---|
| Hiện tiến trình khi agent đang chạy | không — chỉ vẽ sau khi `ask()` trả về, tức là sau 18–78 giây màn hình trắng | có — mỗi bước hiện ngay khi bước đó xong, qua SSE |
| Nhúng phần giới thiệu | không, nó chiếm trọn cửa sổ | có, cùng một trang |
| Deploy | cần WebSocket riêng, phiên bám vào tiến trình, khó đặt sau CDN/reverse-proxy | HTTP thuần, trang tĩnh đẩy lên CDN nào cũng được |

Nguyên nhân gốc là mô hình thực thi: Streamlit chạy lại **toàn bộ file** mỗi lần người
dùng chạm vào bất cứ thứ gì. Với một agent chạy hàng chục giây, mô hình đó không diễn tả
được trạng thái "đang làm dở".

### Hai trang, hai việc

| Trang | Việc duy nhất của nó |
|---|---|
| `/` — trang chủ | Người mới vào hiểu agent biết những gì, trả lời được loại câu hỏi nào, hoạt động ra sao, và vì sao tin được kết quả. Kết thúc bằng một nút dẫn sang trang chat. |
| `/chat` — trò chuyện | Chỉ có hội thoại. Không bảng số liệu, không sơ đồ, không gì để đọc ngoài câu trả lời. |

Gộp cả hai vào một trang là sai ở cả hai chiều: người vào lần đầu phải cuộn qua ô nhập
mới đọc được phần giới thiệu, còn người quay lại lần thứ hai phải cuộn qua phần giới
thiệu mới tới được ô nhập.

Dấu vết suy luận vẫn giữ ở trang chat, nhưng **gấp lại** dưới mỗi câu trả lời
(*"Trợ lý đã làm gì · 3 truy vấn · 42s · 2 vòng"*). Nó là điểm mạnh của hệ thống nên
không bỏ được, nhưng người dùng bình thường không cần nhìn — ai muốn xem thì bấm mở.

**Trang `/watch` — theo dõi & cảnh báo trên web.** Cùng các hàm của `scripts/20_watch.py`,
nay người dùng web cũng thêm / bỏ doanh nghiệp, bấm "Kiểm tra ngay" và đọc cảnh báo 30 ngày
qua. Khác bản dòng lệnh ở một chỗ: thêm mã là chụp ảnh nền ngay, không đợi lần kiểm tra đầu.
Tên mơ hồ (ACB vừa là ngân hàng Việt Nam vừa là Aurora Cannabis) thì trang hiện lựa chọn,
không tự chọn; chọn bên Mỹ thì trang gửi lại TÊN đầy đủ chứ không gửi mã trần "ACB" — mã trần
vốn mơ hồ, gửi lại nó chỉ nhận lại đúng câu hỏi cũ (bắt được khi viết ca kiểm thử).

**Giao diện: tông sáng, chuyển động có ý nghĩa.** Điểm nhấn ở trang chủ là màn minh họa một câu
trả lời: câu hỏi được gõ ra, các bước sáng dần, con số đếm lên, rồi đóng dấu khớp nguồn. Số trong đó
là số thật, `tests/test_web_pages.py` đối chiếu với đồ thị nên không thể lệch âm thầm. Chuyển động chỉ
dùng transform và opacity, có nút tạm dừng, và đứng yên khi bật "giảm chuyển động". Tắt JavaScript
hay API hỏng thì trang vẫn đọc được với số dự phòng. Font tự lưu trong `web/static/fonts/`, trang
không tải gì từ bên ngoài.

**Tải hồ sơ doanh nghiệp: PDF hoặc Excel.** Dưới câu trả lời có số liệu là dòng "Tải hồ sơ", người
dùng chọn mã (nếu câu trả lời có nhiều doanh nghiệp) rồi bấm PDF hoặc Excel. PDF để đọc và gửi đi:
số đã làm tròn, năm năm gần nhất. Excel để tính tiếp: số gốc chưa làm tròn, đủ mọi năm, mỗi năm ghi
mã hồ sơ nguồn. Hồ sơ dựng trực tiếp từ đồ thị và `advisor.assess`, không qua LLM, nên mức và điểm
luôn trùng khung chat, và không phải xếp hàng sau câu hỏi đang chạy. Số "có thể bị sai" được đánh
dấu ngay tại ô. Doanh nghiệp Mỹ chỉ có số liệu, không có điểm và mức. Không quy đổi đồng tiền; đơn
vị đi theo từng năm vì 52 doanh nghiệp có nhiều đồng tiền trong chuỗi năm của mình. Mã lệnh ở
[src/agent/export_profile.py](../src/agent/export_profile.py).

**Báo trước khi phải tự tải báo cáo.** Lần đầu hỏi về một doanh nghiệp Mỹ chưa có văn bản,
`search_filings` tải và lập chỉ mục 10-K mất 36–45 giây. Nay trang chat hiện "lần đầu hỏi về
X: đang tải và lập chỉ mục báo cáo năm — khoảng 40 giây…" thay cho một vòng quay không lời
giải thích. Công cụ báo qua kênh `tools.PROGRESS` mà khối thực thi gắn vào `on_event` của
lượt; bộ đánh giá và dòng lệnh không gắn gì nên chạy y như cũ.

**Câu trả lời phải là tiếng Việt.** Cấu hình C2 từng trả lời bằng tiếng Bồ Đào Nha ("51,574
bilhões USD"). Ở C4, câu trả lời có tỷ lệ từ mang dấu tiếng Việt dưới 0,28 thì được viết lại
một lần trước khi đối chiếu số. Ngưỡng đo trên kho câu trả lời thật: tiếng Việt thấp nhất
0,373, tiếng Bồ Đào Nha cao nhất 0,211. C1–C3 giữ nguyên để không đổi thực nghiệm đối chứng.

**Số tiền VND viết gọn:** "70.112,83 tỷ đồng" thay cho "70.112.825.100.710,00 VND". Lớp đối
chiếu số và bộ chấm đều đọc được dạng này, và vẫn bắt được bản sai bậc ("70.112,83 triệu").

**Kỳ số liệu ngay dưới câu trả lời** (*"Số liệu mới nhất đã dùng — năm tài chính 2025:
FPT.VN"*). Hệ thống chỉ có số liệu năm, nên một câu trả lời hôm nay có thể dựa trên năm tài
chính đã kết thúc hơn một năm trước; người đọc phải thấy điều đó mà không cần tự suy.
`src/agent/data_period.py` đọc năm mới nhất của từng doanh nghiệp trong dữ liệu công cụ
bằng chính bộ đọc của lớp đối chiếu số. Dòng này đi bằng sự kiện SSE riêng (`period`) và
được lưu cùng lịch sử phiên, **không chèn vào chữ câu trả lời**: chữ đó là đầu vào của
lớp đối chiếu số và bộ chấm, chèn thêm một dòng đầy năm là đổi đầu vào của cả hai.

### Có gì trong đó

- **Câu trả lời chạy dần ra màn hình.** Tổng thời gian không đổi, nhưng chữ bắt đầu
  hiện từ giây thứ 3-5 thay vì chờ trọn 8-25 giây rồi mới thấy cả khối. Đây là cải thiện
  trải nghiệm rẻ nhất trong dự án — không phải tối ưu gì trong mô hình.
- **Dấu vết suy luận** — định tuyến chọn công cụ nào, mỗi công cụ nhận tham số gì, truy
  vấn nguồn nào, mất bao lâu, khối suy xét kết luận đủ hay phải quay lại. Với hội đồng
  chấm, phần này quan trọng ngang câu trả lời: nó chứng minh hệ thống **thực sự định
  tuyến** chứ không phải truy hồi một lần rồi nhét hết vào prompt.
- **Số liệu độ phủ lấy trực tiếp từ Neo4j và Qdrant**, không phải số viết cứng.
- **Đèn trạng thái** trên thanh điều hướng, kiểm tra ba phụ thuộc **riêng biệt** — thiếu
  cái nào nó nói tên cái đó và lệnh cần chạy, thay vì một chữ "lỗi" chung chung.
- **Tra độ phủ một doanh nghiệp** trước khi hỏi, để biết công ty đó đang ở tầng nào.
- **Xếp hàng tường minh**: model local phục vụ tuần tự, nên câu hỏi thứ hai được báo
  "đang xếp hàng, còn N câu phía trước" thay vì để người dùng nhìn màn hình đứng im.

### API

| Điểm cuối | Việc |
|---|---|
| `GET /api/health` | trạng thái Neo4j / Qdrant / mô hình ngôn ngữ, tách riêng từng cái; `llm_local` cho biết mô hình chạy trên máy hay qua API |
| `GET /api/stats` | số liệu độ phủ (cache 60 giây) |
| `GET /api/coverage?q=` | hệ thống đang có gì về một doanh nghiệp |
| `POST /api/ask` | hỏi, nhận luồng SSE từng bước |
| `POST /api/ask-sync` | hỏi, nhận một JSON khi xong — cho tích hợp máy-với-máy |
| `GET /api/sessions` · `POST` | danh sách phiên trò chuyện · tạo phiên mới |
| `GET` · `PATCH` · `DELETE /api/sessions/{id}` | đọc đủ hội thoại · đổi tên · xóa |
| `GET /` · `GET /chat` | hai trang giao diện |

Tài liệu tự sinh: `http://localhost:8000/docs`

### Phiên trò chuyện

Trang `/chat` giữ nhiều cuộc trò chuyện như các trợ lý quen thuộc: thanh bên liệt kê
phiên, tiêu đề lấy từ câu hỏi đầu tiên, mở lại phiên cũ dựng lại đủ hội thoại.

**Hỏi tiếp được là thay đổi thật sự, không phải trang trí.** Trước đó mỗi câu đứng một
mình: hỏi *"Doanh thu FPT 2025?"* thì đúng, hỏi tiếp *"còn năm trước thì sao?"* thì hỏng
— và hỏng theo kiểu khó thấy nhất, vì nó **không báo lỗi**: khối định tuyến vẫn chọn một
công cụ, vẫn trả về một câu trả lời, chỉ là về một doanh nghiệp nào đó nó tự đoán.

Vì vậy ngữ cảnh đi vào **khối định tuyến**, không chỉ khối viết câu. Chỗ cần biết "FPT"
là chỗ chọn tham số cho công cụ; đưa muộn hơn thì công cụ đã lấy sai dữ liệu rồi và khối
viết câu chỉ còn việc diễn đạt cái sai đó cho trôi chảy.

**Lịch sử không được trở thành nguồn dữ liệu.** Các lượt trước vào prompt để hiểu ngữ
cảnh, nhưng số liệu để trả lời vẫn chỉ lấy từ công cụ của lượt hiện tại, và lớp đối chiếu
số vẫn chỉ so với dữ liệu của lượt này. Coi câu trả lời cũ là nguồn hợp lệ thì một con số
sai ở lượt một sẽ tự hợp thức hóa ở mọi lượt sau.

Lưu ở SQLite riêng (`data/chat.db`) chứ không nhét vào Neo4j/Qdrant: hai kho đó lưu tri
thức, đây là nhật ký hội thoại. Trộn vào nhau thì thống kê độ phủ ở trang chủ bắt đầu
lẫn, và một lần nạp lại dữ liệu có thể cuốn mất lịch sử chat.

⚠️ **Chưa có tài khoản người dùng.** Cột `owner` có sẵn và luôn mang giá trị `local` để sau
này thêm tài khoản mà không phải chuyển đổi dữ liệu. Ai vào được trang là thấy mọi phiên,
nên truy cập từ máy khác phải có mã (mục dưới).

### Deploy

Khi dùng LM Studio, ràng buộc quyết định mọi thứ là **mô hình ngôn ngữ chạy trên GPU của máy
này**: máy chủ web phải nằm ở nơi gọi được LM Studio. Khi gọi mô hình qua API thì ràng buộc này
không còn, nhưng máy chủ vẫn cần Neo4j và Qdrant chạy cùng.

```bash
# Trong mạng LAN — đủ cho demo trước lớp hoặc hội đồng
.venv/Scripts/python.exe run_web.py --lan

# Mở ra Internet tạm thời, giữ máy chủ ở lại máy có GPU
cloudflared tunnel --url http://localhost:8000
```

**Truy cập từ máy khác bắt buộc có mã.** Bản trước không có lớp xác thực nào, nên ai có
đường dẫn LAN hay tunnel là xóa được mọi phiên trò chuyện, chiếm được GPU, và khiến agent
tự tải rồi **ghi vĩnh viễn** 10-K của doanh nghiệp bất kỳ vào kho vector.

Cách hoạt động:
- Dùng trên chính máy chạy máy chủ: không đổi gì.
- Từ máy khác: mở đường dẫn `…/chat?token=<mã>` một lần, máy chủ đặt cookie, sau đó trang
  chạy bình thường. `run_web.py --lan` in sẵn đường dẫn đầy đủ.
- Mã đặt trong `.env` (`ACCESS_TOKEN=`). Để trống thì máy chủ tự sinh mỗi lần khởi động và
  in ra console.
- Truy cập qua cloudflared cũng tính là **từ xa**, dù nó chuyển tiếp vào 127.0.0.1. Máy chủ
  nhận ra nhờ header `Cf-Connecting-Ip` / `X-Forwarded-For`.

Nếu cần một trang giới thiệu **luôn online**: `web/static/` là HTML/CSS/JS thuần, không
có bước build, đẩy thẳng lên GitHub Pages hay bất kỳ CDN nào cũng chạy. Chỉ phần demo cần
máy chủ có GPU: sửa `fetch('/api/...')` thành URL của tunnel và gửi kèm header
`X-Access-Token` (CORS đã mở sẵn ở `web/server.py`).

## Vận hành: nhật ký và cập nhật định kỳ

### Nhật ký

Trước đây `grep -rn "import logging" src/ web/` trả về **rỗng**. Mỗi câu trả lời có kèm
dấu vết các bước agent đã đi, nhưng nó chỉ sống trong một lần gọi rồi biến mất — nên khi
có người dùng thật báo một câu trả lời sai, không còn gì để lần lại.

Điều đó quan trọng vì phần lớn lỗi nặng của dự án này đều **im lặng**: hỏi "Sabeco" ra
một công ty UPCOM, hỏi cổ đông "SAB" ra một công ty Mỹ, "FPT Corp" báo không tìm thấy.
Không cái nào ném ngoại lệ.

Ghi ra JSON Lines (`logs/app.jsonl`), mỗi lượt một dòng, nối với nhau bằng **mã vết**:

```
scripts/17_show_logs.py --tail 10       10 lượt gần nhất
scripts/17_show_logs.py --errors        chỉ lượt có số chưa truy được về nguồn
scripts/17_show_logs.py --trace ab43c4   mọi dòng của một câu hỏi
scripts/17_show_logs.py --tools --since 7d   thống kê trạng thái công cụ
```

`--tools` là mục đáng xem nhất. `ambiguous` / `company_not_found` / `no_data` không phải
ngoại lệ, từng lần riêng lẻ trông hoàn toàn bình thường — nhưng đếm chúng theo thời gian
là cách sớm nhất phát hiện một nhánh dữ liệu đang hỏng.

Không ghi: nội dung câu trả lời (đã có trong `data/chat.db`), khóa và mật khẩu, toàn văn
tài liệu. Câu hỏi thì có ghi — không lần lại được câu hỏi thì không tái hiện được lỗi.
Tắt bằng `LOG_QUESTIONS=false`.

### Cập nhật định kỳ

`scripts/18_refresh.py` là một lệnh duy nhất, tự biết cái gì đã cũ:

| Bước | Nhịp | Vì sao nhịp đó |
|---|---|---|
| `sec_filings` | 1 ngày | hồ sơ nộp bất cứ lúc nào |
| `vn_metrics` | 7 ngày | VCI cập nhật theo quý |
| `vn_shareholders` | 30 ngày | thay đổi vài lần một năm |
| `vn_reports` | 30 ngày | báo cáo thường niên công bố khoảng tháng Tư |
| `vn_profiles` | 90 ngày | gần như không đổi |

Nó **đo dữ liệu thật thay vì tin sổ ghi chép**: chụp số đếm từ Neo4j/Qdrant trước và sau
mỗi bước rồi báo phần chênh lệch. Script chạy xong không có nghĩa dữ liệu vào được — nó
có thể chạy ở chế độ thử, có thể hỏng giữa chừng. "Chạy 2 ngày trước nhưng số bản ghi
không đổi" chính là tín hiệu cần nhìn.

**Một lỗi thiết kế bắt được khi thử.** Lượt tự động chạy bước báo cáo thường niên với
`--no-browser` (Playwright quá nặng để chạy không người trông). Nhưng ACB, SHB, SSB, TPB
có bản 2025 **chỉ lấy được qua trình duyệt**; bỏ trình duyệt thì ứng viên tốt nhất tụt về
bản VietStock của 2021, 2020, 2019. Nếu cứ thế ghi đè, **mỗi đêm chạy tự động sẽ làm dữ
liệu cũ đi** — script vẫn báo "nạp thành công", số đoạn vẫn khớp. Đây là kiểu hỏng tệ
nhất có thể có ở một cơ chế cập nhật: nó chạy đúng như thiết kế và phá dữ liệu.

Nay bước nạp so năm đang có trong kho trước khi ghi, và bỏ qua mọi ứng viên **không mới
hơn**. Tác dụng phụ tốt: lượt định kỳ gần như miễn phí, chỉ báo cáo thật sự mới mới phải
nhúng lại. Đo thật: chạy `--only vn_reports --apply --force` mất 7,7 phút và kho giữ
nguyên 50.214 đoạn, ACB/SHB/SSB/TPB vẫn ở 2025.

**Kiểm chất lượng chạy mỗi lượt**, kể cả khi mọi bước đều bỏ qua — cập nhật đều đặn mà
không kiểm thì chỉ là tích thêm rác đều đặn. Nó vừa tìm ra 3 bản ghi có năm tài chính vô
lý: PRTH mang hai giá trị 43465 và 43830, đó là **số sê-ri ngày của Excel** (2018-12-31
và 2019-12-31) lọt vào từ XBRL do doanh nghiệp khai sai. Chúng vô hình trước mọi phép
đếm, nhưng `max(fiscal_year)` thì trả về 43830.

Chạy định kỳ trên Windows:

```
schtasks /Create /TN "FinGraph refresh" /SC DAILY /ST 02:00 ^
  /TR "\"D:\FinTech Agent\.venv\Scripts\python.exe\" \"D:\FinTech Agent\scripts\18_refresh.py\" --apply"
```

### Sao lưu — thứ duy nhất trong dự án không dựng lại được

Mọi thứ khác đều tái tạo được từ mã nguồn và dữ liệu nguồn. Trừ **hơn tám giờ chạy nhúng
vector**: 50.214 đoạn báo cáo thường niên tiếng Việt, 23.869 đoạn 10-K, 1.527 đoạn mô tả
doanh nghiệp.

**Tám giờ là chi phí TẠO LẠI, không phải thời gian sao lưu.** Đo thật trên máy này:

| | Dung lượng | Sao lưu còn | Thời gian |
|---|---:|---:|---:|
| Neo4j (`neo4j-admin database dump`) | 879 MB | 72 MB | 6 giây |
| Qdrant (API snapshot, 3 collection) | 1,08 GB | 276 MB | 4 giây |
| **Một lần chạy đầy đủ** | **2,0 GB** | **348 MB** | **31 giây** |

Nhầm hai con số này với nhau là lý do người ta trì hoãn việc sao lưu.

#### Hai kho, hai cách, và không được làm giống nhau

* **Qdrant** có API snapshot — chụp được **khi đang chạy**, không gián đoạn gì.
* **Neo4j bản Community KHÔNG có sao lưu nóng.** Phải dừng container khoảng 20 giây.

Chép thẳng thư mục dữ liệu Neo4j lúc nó đang chạy thì vẫn ra tệp, kích thước trông hợp
lý, không lỗi nào báo ra — nhưng nếu đúng lúc đó nó đang ghi dở một trang thì bản sao ấy
hỏng, và chỉ phát hiện vào ngày cần khôi phục. Đúng loại lỗi im lặng mà cả dự án này
được dựng lên để chặn.

#### Một bản sao lưu chưa từng khôi phục thành công thì chưa phải bản sao lưu

Nó chỉ là một tệp nằm đó. Nên mỗi bản mang theo `manifest.json` ghi **số đếm thật** lúc
chụp, và quy trình kiểm chứng là khôi phục rồi đếm lại.

Bản đầu tiên (`2026-10-01_0916`) đã được kiểm chứng bằng cách dựng **một cặp container
tạm trên cổng khác** (7688/6343) rồi khôi phục vào đó — không động gì tới dữ liệu đang
chạy. Kết quả **10/10 chỉ tiêu khớp tuyệt đối**:

```
companies_us        6074 -> 6074      chunks_10k          23869 -> 23869
companies_vn        1532 -> 1532      chunks_vn_profile    1527 ->  1527
financial_years    59802 -> 59802     chunks_vn_reports   50214 -> 50214
ownership_edges    10701 -> 10701     latest_filing_date  2026-07-29 -> 2026-07-29
```

Số đếm khớp vẫn chưa đủ — vector có thể còn đó mà hỏng. Nên bước cuối là **tìm kiếm ngữ
nghĩa thật** trên bản khôi phục: hỏi *"rủi ro tỷ giá và lãi suất"* trả về đúng đoạn của
VCB (báo cáo 2024, trang 45) và CTG (2025, trang 171 và 35), điểm 0,85.

#### Hai chi tiết nhỏ nhưng quan trọng

* **Sao lưu chạy SAU các bước nạp** trong `18_refresh.py --apply`, không phải trước. Sao
  lưu trước thì bản mới nhất luôn thiếu đúng phần dữ liệu vừa tốn công lấy về.
* **`--restore` bắt gõ lại đúng mốc thời gian**, không phải gõ "y". Gõ "y" là phản xạ;
  gõ lại một chuỗi ngày giờ thì buộc phải đọc xem mình đang khôi phục bản nào.

#### Điều việc này KHÔNG giải quyết

Bản sao lưu đang nằm **cùng ổ đĩa** với dữ liệu gốc. Nó chống được xóa nhầm, nạp hỏng và
dữ liệu bị sửa sai — nhưng **không chống được hỏng ổ đĩa**. Muốn chống thì phải chép
`backups/` sang ổ ngoài hoặc đám mây, và đó là việc chưa tự động hóa.
