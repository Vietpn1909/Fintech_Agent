# FinGraph — Trợ lý phân tích doanh nghiệp & đầu tư (Agentic GraphRAG)

Trợ lý hỏi đáp về doanh nghiệp niêm yết tại Mỹ và Việt Nam. Một agent tự chọn nguồn tri thức phù
hợp cho từng câu hỏi: số liệu tài chính có cấu trúc, văn bản báo cáo năm, hoặc đồ thị quan hệ
giữa các doanh nghiệp. Mọi con số trong câu trả lời được đối chiếu lại với dữ liệu nguồn trước khi
tới tay người đọc.

> Đồ án tốt nghiệp. Gợi ý đầu tư trong hệ thống là gợi ý do AI đưa ra, chưa được kiểm định ngược,
> không phải lời khuyên tài chính.

## Tính năng

- **Hỏi đáp tiếng Việt** về số liệu tài chính, nội dung báo cáo năm (10-K, 20-F, 40-F, báo cáo
  thường niên VN30) và quan hệ giữa các doanh nghiệp. Câu trả lời hiện dần, kèm dấu vết agent đã làm gì.
- **Đối chiếu số tự động:** con số không khớp nguồn thì câu trả lời được viết lại; số có dấu hiệu
  khai sai từ phía dữ liệu được gắn cảnh báo ngay cạnh.
- **Hồ sơ tự động, so sánh ngành, mạng lưới sở hữu nhiều tầng.**
- **Gợi ý đầu tư** (Nên mua / Theo dõi / Tránh) cho doanh nghiệp Việt Nam theo công thức công bố,
  kèm P/E, P/B tham khảo và danh sách những gì chưa xét.
- **Biểu đồ kèm câu trả lời**, vẽ từ số gốc trong cơ sở dữ liệu chứ không từ chữ mô hình viết.
- **Dừng câu đang chạy, sao chép câu trả lời, tìm và đổi tên** trong lịch sử trò chuyện.
- **Xuất hồ sơ doanh nghiệp ra PDF hoặc Excel**, dựng thẳng từ dữ liệu, không qua mô hình ngôn ngữ.
- **Theo dõi & cảnh báo** khi số liệu của doanh nghiệp thay đổi, kể cả năm cũ bị khai lại.
- **Nạp theo yêu cầu:** hỏi về doanh nghiệp Mỹ chưa có văn bản thì agent tự tải và lập chỉ mục báo cáo.

## Cách hoạt động

Ba tầng tri thức, chi phí xây chênh nhau hàng nghìn lần:

| Tầng | Trả lời loại câu hỏi | Nguồn và công nghệ | Độ phủ |
|---|---|---|---|
| **Số liệu** | *"Doanh thu NVIDIA năm 2026?"* | XBRL của SEC, API VCI → Neo4j | 6.074 DN Mỹ + 1.532 DN Việt Nam, 59.802 bản ghi năm |
| **Văn bản** | *"NVIDIA nói gì về kiểm soát xuất khẩu?"* | Báo cáo năm → Qdrant + bge-small | 94.625 đoạn văn |
| **Đồ thị** | *"TSMC gián đoạn thì Microsoft ảnh hưởng qua đường nào?"* | LLM trích quan hệ → Neo4j | 2.153 quan hệ kinh doanh + 10.701 quan hệ sở hữu |

Agent là một sơ đồ trạng thái LangGraph bốn bước: **định tuyến** (chọn trong 12 công cụ) →
**thực thi** (truy vấn viết sẵn, không có LLM) → **suy xét** (đủ dữ liệu chưa, thiếu thì quay lại,
tối đa 3 vòng) → **trả lời** (bắt buộc dẫn nguồn, rồi qua lớp đối chiếu số).

Nguyên tắc xuyên suốt: **mã lệnh tra và tính mọi con số, mô hình ngôn ngữ chỉ viết lời.** Mô hình
không được tự sinh truy vấn Cypher. Chi tiết: [docs/kien_truc.md](docs/kien_truc.md).

## Kết quả

Đo với Gemma 4 26B chạy trên một GPU 16 GB, chấm bằng mã lệnh (không dùng LLM làm giám khảo):

| Thước đo | Kết quả |
|---|---|
| Câu tra số, chấm chặt (đúng năm, chỉ tiêu, doanh nghiệp) | **56/56** |
| Bộ câu khó: chuỗi nhiều năm, nhiều doanh nghiệp, ngoại tệ (158 con số, 3 lượt) | **97,5%** |
| Con số sai bậc tới tay người đọc khi bật lớp đối chiếu số | **0** (tắt đi: tới 10) |
| Thời gian trung vị một câu tra số | khoảng 4 giây |
| Kiểm thử tự động | **864 ca**, 8 bộ |

Thực nghiệm đối chứng C1–C4 (LLM thuần → RAG → GraphRAG → hệ đầy đủ) và cách chấm:
[docs/danh_gia.md](docs/danh_gia.md). Câu trả lời gốc của các lượt chạy: [experiments/](experiments/).

## Công nghệ

Python 3.13 · LangGraph · Neo4j · Qdrant · fastembed (bge-small, chạy CPU) · FastAPI + SSE ·
HTML/CSS/JS thuần (không framework) · mô hình ngôn ngữ qua API tương thích OpenAI (LM Studio trên
máy, hoặc Gemini, Tencent EdgeOne, OpenRouter…) · ReportLab, openpyxl cho xuất hồ sơ.

## Cài đặt

Cần: Python 3.13, Docker, và LM Studio **hoặc** khóa API của một dịch vụ mô hình tương thích OpenAI.

```bash
docker compose up -d                      # Neo4j + Qdrant
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-pipeline.txt
cp .env.example .env
```

Các nhóm phụ thuộc: `requirements.txt` chỉ để chạy ứng dụng web; `requirements-pipeline.txt` thêm
những gì các script dựng dữ liệu cần; `requirements-dev.txt` thêm công cụ kiểm tra mã;
`requirements-eval.txt` cho RAGAS.

Trong `.env`:

- `SEC_USER_AGENT`: tên và email thật. SEC từ chối mọi yêu cầu không khai danh tính.
- Mô hình ngôn ngữ, chọn một trong hai:
  - **Trên máy:** bật LM Studio → Developer → Start Server, Context Length ≥ 16384, giữ
    `LLM_BASE_URL=http://localhost:1234/v1`.
  - **Qua API:** đặt `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_REASONING_MODEL`, `LLM_EXTRACTION_MODEL`
    theo nhà cung cấp. Mô hình phải tắt được phần suy nghĩ và trả được JSON. Câu hỏi và dữ liệu
    công cụ sẽ được gửi tới nhà cung cấp.
- `FRED_API_KEY` (tùy chọn): số liệu vĩ mô cho phần gợi ý đầu tư.

Các con số ở mục Kết quả đo với Gemma 4 26B. Đổi mô hình thì chạy lại `scripts/08_run_eval.py` và
`tests/test_guardrails.py` trước khi dùng các con số đó.

## Chạy

Dựng dữ liệu (chỉ cần làm một lần; đầy đủ các bước và thời gian ở [docs/van_hanh.md](docs/van_hanh.md)):

```bash
# Số liệu Mỹ: tải companyfacts.zip của SEC vào data/raw/ rồi nạp
.venv/Scripts/python.exe scripts/05_load_full_universe.py --workers 8
# Số liệu, cổ đông, báo cáo thường niên Việt Nam
.venv/Scripts/python.exe scripts/12_load_vietnam_metrics.py --resume --apply
.venv/Scripts/python.exe scripts/13_load_vietnam_shareholders.py --resume --apply
# Chỉ mục văn bản
.venv/Scripts/python.exe scripts/06_build_text_index.py --tier ecosystem
```

Mở giao diện web:

```bash
.venv/Scripts/python.exe run_web.py           # http://localhost:8000
.venv/Scripts/python.exe run_web.py --lan     # cho máy khác trong mạng LAN (cần mã truy cập)
```

Trang chủ giới thiệu hệ thống, `/chat` để hỏi đáp, `/watch` để theo dõi doanh nghiệp, `/docs` là
tài liệu API tự sinh.

## Kiểm thử

```bash
.venv/Scripts/python.exe tests/run_all.py            # bộ nào thiếu dịch vụ thì báo BỎ QUA
.venv/Scripts/python.exe tests/run_all.py --strict   # thiếu dịch vụ cũng tính là hỏng
```

Riêng `test_guardrails.py` gọi mô hình thật nên tốn token khi dùng API.

## Cấu trúc

```
config/        cấu hình, đọc từ .env
src/ingest/    tải và bóc tách SEC EDGAR, XBRL, 40-F, dữ liệu Việt Nam
src/vector/    Qdrant + fastembed
src/graph/     ontology, trích quan hệ, truy vấn Neo4j
src/agent/     agent LangGraph, 12 công cụ, đối chiếu số, gợi ý đầu tư, xuất hồ sơ
src/llm/       gọi mô hình theo chuẩn OpenAI
src/eval/      bộ câu hỏi và bộ chấm
web/           máy chủ FastAPI và giao diện
scripts/       các bước chạy, đánh số theo thứ tự
tests/         kiểm thử
experiments/   kết quả thực nghiệm đã lưu
docs/          tài liệu chi tiết
```

Mô tả từng tệp: [docs/kien_truc.md](docs/kien_truc.md#cấu-trúc-mã-nguồn).

## Giới hạn

- Báo cáo thường niên Việt Nam mới phủ rổ VN30; các mã khác chỉ có số liệu, cổ đông và mô tả.
- Chỉ có số liệu theo năm, chưa có số quý.
- Không quy đổi tỷ giá: số liệu giữ nguyên đồng tiền doanh nghiệp báo cáo.
- Đồ thị quan hệ kinh doanh trích từ hồ sơ chỉ phủ khoảng 95 doanh nghiệp.
- Gợi ý đầu tư chưa được kiểm định ngược; P/E, P/B chỉ để tham khảo, không tính vào điểm.

## Tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [docs/kien_truc.md](docs/kien_truc.md) | Ba tầng dữ liệu, chọn đoạn trước khi gọi LLM, các lớp chặn số sai, thứ tự pipeline, dữ liệu Việt Nam, cấu trúc mã nguồn |
| [docs/chuc_nang.md](docs/chuc_nang.md) | Hồ sơ tự động, theo dõi, mạng lưới sở hữu, so sánh ngành, gợi ý đầu tư và bảng chấm điểm |
| [docs/van_hanh.md](docs/van_hanh.md) | Toàn bộ các bước dựng dữ liệu, giao diện web, API, deploy, nhật ký, cập nhật định kỳ, sao lưu |
| [docs/danh_gia.md](docs/danh_gia.md) | Trạng thái từng thành phần, kết quả đánh giá, thực nghiệm C1–C4 |
| [docs/bai_hoc_du_lieu.md](docs/bai_hoc_du_lieu.md) | Chín cái bẫy dữ liệu SEC và các lỗi im lặng đã tìm ra |
| [docs/nguon_du_lieu_viet_nam.md](docs/nguon_du_lieu_viet_nam.md) | Nguồn dữ liệu doanh nghiệp Việt Nam |

## Giấy phép

Mã nguồn: **MIT** (xem [LICENSE](LICENSE)). Giấy phép này không áp dụng cho dữ liệu mà mã tải về:

| Nguồn | Tình trạng |
|---|---|
| Hồ sơ SEC EDGAR | Tài liệu công, phạm vi công cộng; phải tuân Fair Access Policy (khai danh tính, tối đa 10 yêu cầu/giây) |
| Báo cáo thường niên doanh nghiệp Việt Nam | Bản quyền của chính doanh nghiệp; chỉ tải về máy để phân tích, không phân phối lại |
| Số liệu và cổ đông từ VCI | Theo điều khoản sử dụng của VCI |
