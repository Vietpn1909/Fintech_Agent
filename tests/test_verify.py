"""Kiểm thử bộ đối chiếu số ở câu trả lời cuối.

Bộ này khoá lại HAI hành vi ngược nhau, và cả hai đều quan trọng như nhau:

  PHẢI BẮT     con số mô hình tự sinh ra — chép sai, sai bậc độ lớn, bịa hẳn, hoặc
               GÁN NHẦM (số có thật nhưng của năm khác / chỉ tiêu khác)
  KHÔNG ĐƯỢC BÁO  con số hợp lệ được viết theo cách khác — làm tròn, đổi bậc, số âm,
                  hoặc nhắc lại điều kiện trong chính câu hỏi

Vế thứ hai mới là vế khó, và cũng là vế quyết định bộ này có dùng được hay không. Một
cảnh báo sai làm người dùng mất tin vào MỌI cảnh báo, kể cả những cái đúng. Mỗi ca "không
được báo" dưới đây đều lấy từ một lần báo nhầm THẬT đã xảy ra khi chạy trên dữ liệu thật.

Chạy:  .venv/Scripts/python.exe tests/test_verify.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows
from src.agent.verify import check_answer

# Kết quả `compare_financials` thật cho Apple / Microsoft năm 2024 — dùng cho nhiều ca.
_CMP_APPLE_MSFT = {"metric": "revenue", "rows": [
    {"ticker": "AAPL", "company": "Apple Inc.", "fiscal_year": 2024, "value": 391035000000.0},
    {"ticker": "MSFT", "company": "MICROSOFT CORP", "fiscal_year": 2024, "value": 245122000000.0},
]}

# Doanh thu 2024 thật của Walmart và Amazon — chênh nhau 0,73%, trong sai số 1%.
_WMT_AMZN = {"metric": "revenue", "rows": [
    {"ticker": "WMT", "company": "Walmart Inc.", "fiscal_year": 2024, "value": 642637000000.0},
    {"ticker": "AMZN", "company": "AMAZON COM INC", "fiscal_year": 2024, "value": 637959000000.0},
]}

# ---------------------------------------------------------------- PHẢI BẮT

MUST_FLAG = [
    (
        # Lỗ hổng cũ: bộ đối chiếu chỉ xét số từ một triệu trở lên, nên mọi tỷ lệ phần
        # trăm đều lọt. Đây là loại số người đọc tin nhất mà lại không được kiểm gì cả.
        "phần trăm KHÔNG có trong nguồn và không suy ra được từ câu",
        "Ngân hàng đặt mục tiêu tăng trưởng tín dụng 45% trong năm 2026.",
        [{"credit_growth_pct": 16.0}],
        "",
        "45%",
    ),
    (
        # Suy luận chỉ được phép dùng số TRONG CÙNG CÂU. Cho phép suy từ toàn bộ dữ liệu
        # nguồn thì đo được: 100% phần trăm sinh ngẫu nhiên đều "suy ra được" — vô dụng.
        "phần trăm suy từ số ở CÂU KHÁC thì không tính là có căn cứ",
        "Doanh thu năm nay 100.000.000.000 đồng. Năm trước 86.000.000.000 đồng. "
        "Mức tăng là 16,3%.",
        [{"now": 100000000000.0, "prev": 86000000000.0}],
        "",
        "16,3%",
    ),
    (
        # Số nhỏ có đơn vị tiền: cổ tức, giá mục tiêu — dưới ngưỡng cũ nên từng lọt hết.
        "cổ tức mỗi cổ phiếu sai so với nguồn",
        "Tạm ứng cổ tức đợt 1 với mức 3.500 đồng mỗi cổ phiếu.",
        [{"dividend_per_share": 2500}],
        "",
        "3.500",
    ),
    (
        "chép sai số dù nguồn nằm ngay trong ngữ cảnh",
        "Lợi nhuận gộp của Apple FY2024 là 119.100.000.000 USD.",
        [{"gross_profit": 180683000000.0}],
        "",
        "119.100.000.000",
    ),
    (
        "sai bậc độ lớn 1.000 lần — số thô đúng nhưng cách đọc sai",
        "Doanh thu TSMC FY2024 là 2.894.307,70 tỷ TWD.",
        [{"revenue": 2894307700000.0}],
        "",
        "2.894.307,70",
    ),
    (
        "bịa thêm một doanh nghiệp không có trong kết quả công cụ",
        "1. Walmart: 642.637.000.000 USD\n2. Cigna: 247.121.000.000 USD",
        [{"ticker": "WMT", "revenue": 642637000000.0}],
        "",
        "247.121.000.000",
    ),
    # Hai ca sai dấu dưới đây là điểm mù của bản đầu: nó so theo độ lớn nên "lãi 18,76
    # tỷ" và "lỗ 18,76 tỷ" đều được coi là khớp nguồn -18.756.000.000.
    (
        "SAI DẤU — nói lãi trong khi nguồn ghi lỗ",
        "Intel FY2024 lãi ròng 18,76 tỷ USD.",
        [{"net_income": -18756000000.0}],
        "",
        "18,76",
    ),
    (
        "SAI DẤU — không có chữ nào, số dương trần trong khi nguồn ghi lỗ",
        "Lợi nhuận sau thuế của Intel năm 2024 là 18.756.000.000 USD.",
        [{"net_income": -18756000000.0}],
        "",
        "18.756.000.000",
    ),
    # --- GÁN NHẦM: con số có thật, nhưng của năm khác / chỉ tiêu khác ---
    # Bản trước chỉ hỏi "con số có trong nguồn không", nên cả ba ca dưới đều lọt 100%. Đo
    # trên dữ liệu thật, cách kiểm đó còn để lọt 33–46% số bị làm lệch 3–30%.
    (
        "GÁN NHẦM NĂM — doanh thu 2023 được nói là của 2024",
        "Doanh thu của Apple năm tài chính 2024 là 383,29 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
        "383,29",
    ),
    (
        "GÁN NHẦM CHỈ TIÊU — lợi nhuận hoạt động được gọi là lợi nhuận sau thuế",
        "Lợi nhuận sau thuế năm 2024 của Apple đạt 123,22 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "operating_income": 123216000000.0,
                     "net_income": 93736000000.0}]}],
        "",
        "123,22",
    ),
    (
        # Bậc "tỷ" nằm ở tiêu đề cột, ô chỉ ghi "380,00" — trước đây nhỏ hơn ngưỡng một
        # triệu nên KHÔNG được đối chiếu gì cả.
        "BẢNG ghi bậc ở tiêu đề cột — số sai trong ô",
        "| Năm | Doanh thu (tỷ USD) |\n|---|---|\n| 2024 | 391,04 |\n| 2023 | 370,00 |",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
        "370,00",
    ),
    (
        # Hai khuôn dưới là khuôn mô hình hay dùng nhất, lấy từ câu trả lời thật: năm / chỉ
        # tiêu nằm ở dòng tiêu đề, con số nằm ở gạch đầu dòng bên dưới.
        "TIÊU ĐỀ NĂM — gạch đầu dòng bên dưới mang số của năm khác",
        "**1. Năm tài chính 2023:**\n*   Doanh thu: 391.035.000.000 USD\n",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
        "391.035.000.000",
    ),
    (
        "CÂU DẪN — danh sách xếp hạng doanh thu mang số lợi nhuận",
        "Các doanh nghiệp có doanh thu lớn nhất năm 2024:\n\n"
        "1.  **Walmart Inc. (WMT):** 15,51 tỷ USD\n",
        [{"fiscal_year": 2024, "rows": [{"ticker": "WMT", "revenue": 642637000000.0,
                                         "net_income": 15511000000.0}]}],
        "",
        "15,51",
    ),
    (
        # Bắt được khi chạy thật: hỏi Amazon 2024, mô hình đem số 2025 trong `trend` của hồ
        # sơ tự động viết thành 2024. Năm nằm ở khóa CẶP ĐÔI `last_year`.
        "năm ở khóa cặp đôi (`last_value` ↔ `last_year`) — gán nhầm năm",
        "**Năm 2024:**\n*   Doanh thu: 716.924.000.000 USD",
        [{"trend": {"revenue": {"first_year": 2021, "first_value": 469822000000.0,
                                "last_year": 2025, "last_value": 716924000000.0}}}],
        "",
        "716.924.000.000",
    ),
    (
        # Cách đọc nhỏ chỉ được khớp với EPS có cấu trúc — không được "trùng" tỷ lệ 3,5%.
        "cổ tức bịa không được lọt nhờ trùng một số nhỏ bất kỳ trong nguồn",
        "Tạm ứng cổ tức đợt 1 với mức 3.500 đồng mỗi cổ phiếu.",
        [{"dividend_per_share": 2500, "trend": {"revenue": {"cagr_pct": 3.5}}}],
        "",
        "3.500",
    ),
    # --- GÁN NHẦM DOANH NGHIỆP: đúng năm, đúng chỉ tiêu, sai chủ thể ---
    (
        "so sánh hai doanh nghiệp — số của Microsoft gán cho Apple",
        "Doanh thu năm 2024: Apple đạt 245,12 tỷ USD; Microsoft đạt 391,04 tỷ USD.",
        [_CMP_APPLE_MSFT],
        "",
        "245,12",
    ),
    (
        "bảng so sánh — hai hàng bị đảo số",
        "| Doanh nghiệp | Doanh thu 2024 (tỷ USD) |\n|---|---|\n"
        "| Apple | 245,12 |\n| Microsoft | 391,04 |",
        [_CMP_APPLE_MSFT],
        "",
        "245,12",
    ),
    (
        # (Walmart 642,64 và Amazon 637,96 tỷ chênh 0,73% — nằm trong sai số 1%, nên
        # KHÔNG phân biệt được; ca này dùng hai doanh nghiệp có số cách xa nhau.)
        "danh sách xếp hạng — số của UnitedHealth ghi cho Walmart",
        "Các doanh nghiệp có doanh thu lớn nhất năm 2024:\n\n"
        "1.  **Walmart Inc. (WMT):** 400,28 tỷ USD\n"
        "2.  **UNITEDHEALTH GROUP INC (UNH):** 642,64 tỷ USD",
        [{"fiscal_year": 2024, "rows": [
            {"ticker": "WMT", "company": "Walmart Inc.", "revenue": 642637000000.0},
            {"ticker": "UNH", "company": "UNITEDHEALTH GROUP INC", "revenue": 400278000000.0}]}],
        "",
        "400,28",
    ),
    (
        "tiêu đề doanh nghiệp — gạch đầu dòng bên dưới mang số của doanh nghiệp kia",
        "### NVIDIA\n- Doanh thu năm 2024: 25,79 tỷ USD\n\n"
        "### AMD\n- Doanh thu năm 2024: 60,92 tỷ USD",
        [{"metric": "revenue", "rows": [
            {"ticker": "NVDA", "company": "NVIDIA CORP", "fiscal_year": 2024, "value": 60922000000.0},
            {"ticker": "AMD", "company": "ADVANCED MICRO DEVICES INC", "fiscal_year": 2024,
             "value": 25785000000.0}]}],
        "",
        "25,79",
    ),
    (
        # Tên viết tắt chỉ có trong bảng viết tắt của ontology, không có trong dữ liệu.
        "viết tắt TSMC — số của TSMC gán cho NVIDIA",
        "Năm 2024, doanh thu của NVIDIA là 2.894,31 tỷ TWD. TSMC có doanh thu 60,92 tỷ USD.",
        [{"metric": "revenue", "rows": [
            {"ticker": "NVDA", "company": "NVIDIA CORP", "fiscal_year": 2024, "value": 60922000000.0},
            {"ticker": "TSM", "company": "Taiwan Semiconductor Manufacturing Company",
             "fiscal_year": 2024, "value": 2894307700000.0}]}],
        "",
        "2.894,31",
    ),
    # --- Hai ca dưới vá lỗ do mutation testing chỉ ra: cài lỗi vào verify.py mà bộ kiểm
    # thử không phát hiện ---
    (
        # Lỗi cài "nâng ngưỡng xét từ 1 triệu lên 1 tỷ" lọt vì không có ca nào cỡ triệu.
        "số cỡ TRIỆU bị chép sai",
        "Lợi nhuận sau thuế năm 2024 của công ty đạt 850 triệu đồng.",
        [{"years": [{"fiscal_year": 2024, "net_income": 650000000.0}]}],
        "",
        "850",
    ),
    (
        # Lỗi cài "cho suy phần trăm từ mọi con số trong câu" lọt vì không có câu dài. Ở
        # đây 16,3% chỉ suy ra được từ hai số ở ĐẦU câu (100 và 86), không từ bốn số gần nó.
        "phần trăm bịa chỉ 'suy ra được' từ những số ở xa trong câu dài",
        "Doanh thu các năm lần lượt là 100.000.000.000, 86.000.000.000, 410.000.000.000, "
        "470.000.000.000, 530.000.000.000 và 590.000.000.000 đồng, tăng 16,3%.",
        [{"a": 100000000000.0, "b": 86000000000.0, "c": 410000000000.0,
          "d": 470000000000.0, "e": 530000000000.0, "f": 590000000000.0}],
        "",
        "16,3%",
    ),
    (
        # Chốt ngược của việc nới "nửa đơn vị chữ số cuối": 0,30 tỷ cho giá trị thật 267
        # triệu lệch 33 triệu — vượt xa nửa đơn vị (5 triệu) — vẫn phải bị bắt.
        "số nhỏ làm tròn SAI vẫn bị bắt dù có nới nửa đơn vị",
        "Lợi nhuận sau thuế năm 2025 của Intel là -0,30 tỷ USD.",
        [{"ticker": "INTC", "years": [{"fiscal_year": 2025, "net_income": -267000000.0}]}],
        "",
        "0,30",
    ),
    # --- Ba giới hạn của bản đầu kiểm nhầm doanh nghiệp ---
    (
        # Walmart 642,64 tỷ và Amazon 637,96 tỷ chênh 0,73% — trong sai số 1%. Khớp theo độ
        # chính xác của con số được viết (0,01 tỷ) thì chỉ Amazon khớp.
        "số gần nhau dưới 1% — Walmart / Amazon bị tráo",
        "Năm 2024: Walmart đạt doanh thu 637,96 tỷ USD; Amazon đạt 642,64 tỷ USD.",
        [_WMT_AMZN],
        "",
        "637,96",
    ),
    (
        "'lần lượt' — tráo số giữa hai doanh nghiệp trong CÙNG mệnh đề",
        "Apple và Microsoft có doanh thu năm 2024 lần lượt là 245,12 tỷ và 391,04 tỷ USD.",
        [_CMP_APPLE_MSFT],
        "",
        "245,12",
    ),
    (
        "số trong ngoặc ngay sau tên — tráo trong cùng mệnh đề",
        "Doanh thu năm 2024 của Apple (245,12 tỷ USD) và Microsoft (391,04 tỷ USD).",
        [_CMP_APPLE_MSFT],
        "",
        "245,12",
    ),
    (
        # Câu trả lời chỉ nói về FPT; con số của một doanh nghiệp trong nhóm so sánh được
        # viết dưới tiêu đề năm, không có tên nào khác ở gần.
        "chủ thể mặc định — số của doanh nghiệp cùng nhóm ghi cho FPT",
        "FPT là doanh nghiệp công nghệ lớn nhất Việt Nam.\n\n"
        "**Số liệu năm 2025:**\n*   Doanh thu: 30.187.223.919.710 VND",
        [{"ticker": "FPT.VN", "company": "FPT Corporation", "nam": 2025,
          "revenue": 70112825100710.0,
          "bang_cung_loai": [{"ticker": "TMB.VN", "company": "Than Mien Bac",
                              "revenue": 30187223919710.0}]}],
        "",
        "30.187.223.919.710",
    ),
    (
        # Chốt ngược của việc bỏ năm trong trích dẫn: "(FY2023)" đứng một mình là năm của
        # CHÍNH con số, không phải trích dẫn — vẫn phải bắt khi gán nhầm.
        "'(FY2023)' đứng một mình vẫn là năm của con số",
        "Doanh thu của NVIDIA là 60,92 tỷ USD (FY2023).",
        [{"ticker": "NVDA", "years": [{"fiscal_year": 2024, "revenue": 60922000000.0},
                                      {"fiscal_year": 2023, "revenue": 26974000000.0}]}],
        "",
        "60,92",
    ),
    (
        "BẢNG xoay chiều (năm ở tiêu đề cột) — gán nhầm năm",
        "| Chỉ tiêu | 2023 | 2024 |\n|---|---|---|\n"
        "| Doanh thu (tỷ USD) | 391,04 | 383,29 |",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
        "383,29",
    ),
]

# ---------------------------------------------------------- KHÔNG ĐƯỢC BÁO

MUST_PASS = [
    (
        "số làm tròn kèm từ chỉ bậc",
        "Lợi nhuận gộp là 180,68 tỷ USD (180.683.000.000 USD).",
        [{"gross_profit": 180683000000.0}],
        "",
    ),
    (
        # Từng báo nhầm thật: bộ đọc cắt mất dấu trừ nên so 18.756 tỷ với -18.756 tỷ.
        "số ÂM — Intel lỗ trong năm 2024",
        "Intel FY2024 ghi nhận lợi nhuận sau thuế là -18756000000.0 USD.",
        [{"net_income": -18756000000.0}],
        "",
    ),
    (
        # Từng báo nhầm thật: ngưỡng lọc do người dùng nêu ra, không phải số liệu.
        "ngưỡng nhắc lại từ chính câu hỏi",
        "Các doanh nghiệp có doanh thu trên 200 tỷ USD gồm: Walmart 642.637.000.000 USD.",
        [{"ticker": "WMT", "revenue": 642637000000.0}],
        "Những doanh nghiệp nào có doanh thu trên 200 tỷ USD năm 2024?",
    ),
    (
        # Từng báo nhầm thật: nguồn là văn xuôi 10-K viết "$17.7 billion", câu trả lời
        # viết "17,7 tỷ USD". Không đọc từ chỉ bậc ở phía nguồn thì hai bên không khớp.
        "nguồn là văn xuôi tiếng Anh, câu trả lời là tiếng Việt",
        "Microsoft chi 17,7 tỷ USD cho hạ tầng.",
        ["Capital expenditures were $17.7 billion driven by AI infrastructure."],
        "",
    ),
    (
        "năm và số lượng — dưới ngưỡng, không xét",
        "Năm 2024 có 16 doanh nghiệp, trang 132 nêu 5 nhóm rủi ro.",
        [{"revenue": 642637000000.0}],
        "",
    ),
    (
        "phần trăm CÓ trong dữ liệu nguồn",
        "Biên lợi nhuận gộp đạt 73,4% trong năm tài chính 2024.",
        [{"gross_margin_pct": 73.4}],
        "",
    ),
    (
        "phần trăm SUY RA ĐƯỢC từ hai con số nêu ngay trong câu",
        "Doanh thu tăng từ 86.000.000.000 lên 100.000.000.000 đồng, tức 16,3%.",
        [{"prev": 86000000000.0, "now": 100000000000.0}],
        "",
    ),
    (
        "cổ tức đúng — số nhỏ nhưng có đơn vị tiền, vẫn phải qua",
        "Tạm ứng cổ tức đợt 1 với mức 2.500 đồng mỗi cổ phiếu.",
        [{"dividend_per_share": 2500}],
        "",
    ),
    (
        "đổi bậc: nguồn ghi số thô, câu trả lời ghi nghìn tỷ",
        "Doanh thu Petrolimex năm 2024 là 284,0 nghìn tỷ VND.",
        [{"revenue": 284000000000000.0}],
        "",
    ),
    # --- Các ca dưới khóa lại phần đọc dấu: mỗi ca là một cách viết "lỗ" đúng ---
    (
        "lỗ nói bằng chữ, không có dấu trừ",
        "Intel ghi nhận khoản lỗ ròng 18,76 tỷ USD trong năm 2024.",
        [{"net_income": -18756000000.0}],
        "",
    ),
    (
        "lỗ ghi trong ngoặc SAU con số",
        "Lợi nhuận sau thuế FY2024: 18,76 tỷ USD (lỗ).",
        [{"net_income": -18756000000.0}],
        "",
    ),
    (
        "từ gần nhất thắng: 'chuyển từ lỗ sang lãi' là lãi",
        "Công ty chuyển từ lỗ sang lãi 5,2 tỷ USD năm 2024.",
        [{"net_income": 5200000000.0}],
        "",
    ),
    (
        "một câu nói cả lãi lẫn lỗ cho hai doanh nghiệp khác nhau",
        "Apple lãi 93,74 tỷ USD, trong khi Intel lỗ 18,76 tỷ USD.",
        [{"net_income": 93736000000.0}, {"net_income": -18756000000.0}],
        "",
    ),
    (
        # Văn xuôi 10-K viết "a net loss of $18.8 billion" với con số dương. Số từ văn xuôi
        # phải được coi là không rõ dấu, nếu không thì mọi câu trả lời định tính đều bị
        # báo sai dấu.
        "nguồn văn xuôi không rõ dấu — không được so dấu",
        "Intel cho biết mức lỗ là 18,8 tỷ USD.",
        ["The company reported a net loss of $18.8 billion for the year."],
        "",
    ),
    (
        "dấu gạch nối là KHOẢNG giá trị, không phải số âm",
        "Doanh thu dự kiến 150-200 tỷ USD.",
        [{"low": 150000000000.0, "high": 200000000000.0}],
        "",
    ),
    # --- Các ca dưới khóa lại phần gắn NĂM / CHỈ TIÊU: mỗi ca là một cách viết đúng mà
    # một bộ kiểm ngữ cảnh ngây thơ sẽ báo nhầm ---
    (
        "'so với năm trước' — số trong ngoặc là của năm liền trước",
        "Doanh thu năm 2024 đạt 391,04 tỷ USD, tăng 2% so với năm trước (383,29 tỷ USD).",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
    ),
    (
        "năm nằm ở mệnh đề khác: 'Năm 2024, doanh thu đạt X'",
        "Năm 2024, doanh thu đạt 391,04 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0}]}],
        "",
    ),
    (
        "khoảng năm: số đầu kỳ và cuối kỳ cùng một câu",
        "Doanh thu FPT tăng từ 35,66 nghìn tỷ đồng (2021) lên 70,11 nghìn tỷ đồng (2025).",
        [{"years": [{"fiscal_year": 2025, "revenue": 70112825100710.0},
                    {"fiscal_year": 2021, "revenue": 35657262545027.0}]}],
        "",
    ),
    (
        "hai chỉ tiêu, hai mệnh đề — mỗi số đúng với mệnh đề của nó",
        "Năm 2024, doanh thu đạt 391,04 tỷ USD, lợi nhuận sau thuế đạt 93,74 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0,
                     "net_income": 93736000000.0}]}],
        "",
    ),
    (
        "'lần lượt' — hai chỉ tiêu trong cùng mệnh đề",
        "Doanh thu và lợi nhuận sau thuế năm 2024 lần lượt là 391,04 tỷ và 93,74 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0,
                     "net_income": 93736000000.0}]}],
        "",
    ),
    (
        "'lợi nhuận' trần — có thể là bất kỳ loại lợi nhuận nào",
        "Năm 2024 Apple có lợi nhuận 93,74 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "net_income": 93736000000.0}]}],
        "",
    ),
    (
        "bảng đúng, bậc ở tiêu đề cột",
        "| Năm | Doanh thu (tỷ USD) | Lợi nhuận sau thuế (tỷ USD) |\n|---|---|---|\n"
        "| 2024 | 391,04 | 93,74 |\n| 2023 | 383,29 | 97,00 |",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0, "net_income": 93736000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0, "net_income": 96995000000.0}]}],
        "",
    ),
    (
        "tiêu đề năm, các gạch đầu dòng đúng năm",
        "**1. Năm tài chính 2023:**\n*   Doanh thu: 383.285.000.000 USD\n"
        "**2. Năm tài chính 2024:**\n*   Doanh thu: 391.035.000.000 USD\n",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
    ),
    (
        # Đoạn kết luận sau một danh sách theo năm KHÔNG thuộc tiêu đề năm của danh sách.
        "đoạn văn sau danh sách không thừa hưởng năm của tiêu đề",
        "**Năm tài chính 2023:**\n*   Doanh thu: 383.285.000.000 USD\n\n"
        "Nhìn chung doanh thu đã đạt 391.035.000.000 USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
    ),
    (
        "danh sách lồng nhau — năm ở mục cha",
        "- Năm 2024\n  - Doanh thu: 391.035.000.000 USD\n  - Lợi nhuận sau thuế: 93.736.000.000 USD",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0,
                     "net_income": 93736000000.0}]}],
        "",
    ),
    # Ba ca dưới là báo nhầm THẬT của bản đầu lớp gắn ngữ cảnh, tìm ra khi tự rà lại code
    # (bộ 92 câu trả lời thật tình cờ không chạm tới chúng).
    (
        "cột ghi '(tỷ USD)' nhưng ô vẫn có số đầy đủ trong ngoặc",
        "| Năm | Doanh thu (tỷ USD) |\n|---|---|\n| 2026 | 215,94 (215.938.000.000 USD) |",
        [{"years": [{"fiscal_year": 2026, "revenue": 215938000000.0}]}],
        "",
    ),
    (
        "'tổng nguồn vốn' là tổng tài sản theo kế toán Việt Nam",
        "Tổng nguồn vốn năm 2025 đạt 88,14 nghìn tỷ đồng, trong đó vốn chủ sở hữu chiếm một nửa.",
        [{"years": [{"fiscal_year": 2025, "total_assets": 88141991634625.0}]}],
        "",
    ),
    (
        "'tăng từ X' không nêu năm cũ — X là của năm trước",
        "Năm 2024 doanh thu đạt 391,04 tỷ USD, tăng từ 383,29 tỷ USD.",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                    {"fiscal_year": 2023, "revenue": 383285000000.0}]}],
        "",
    ),
    (
        "bảng có cột năm ở giữa, tiêu đề phía trên nêu năm khác",
        "**So sánh với năm 2023:**\n\n| Doanh nghiệp | Năm | Doanh thu (tỷ USD) |\n"
        "|---|---|---|\n| Apple | 2024 | 391,04 |",
        [{"years": [{"fiscal_year": 2024, "revenue": 391035000000.0}]}],
        "",
    ),
    (
        # Báo nhầm có từ bản đầu: "7,17" đọc thành {717; 7,17}, chỉ 717 vượt ngưỡng nên chỉ
        # nó được so. Bắt được khi chạy thật với Amazon.
        "EPS nhỏ có đơn vị tiền — cách đọc thập phân mới là cách đúng",
        "Lãi trên mỗi cổ phiếu (EPS) pha loãng năm 2025 là 7,17 USD.",
        [{"years": [{"fiscal_year": 2025, "eps_diluted": 7.17}]}],
        "",
    ),
    (
        "năm ở khóa cặp đôi — số đầu kỳ đúng với năm đầu kỳ",
        "Doanh thu năm 2021 là 469,82 tỷ USD, năm 2025 là 716,92 tỷ USD.",
        [{"trend": {"revenue": {"first_year": 2021, "first_value": 469822000000.0,
                                "last_year": 2025, "last_value": 716924000000.0}}}],
        "",
    ),
    # --- Doanh nghiệp: các cách viết đúng mà một bộ kiểm ngây thơ sẽ báo nhầm ---
    (
        "so sánh đúng, mỗi doanh nghiệp một câu",
        "Doanh thu năm 2024: Apple đạt 391,04 tỷ USD; Microsoft đạt 245,12 tỷ USD.",
        [_CMP_APPLE_MSFT],
        "",
    ),
    (
        "'lần lượt' — hai doanh nghiệp trong cùng mệnh đề",
        "Apple và Microsoft có doanh thu năm 2024 lần lượt là 391,04 tỷ và 245,12 tỷ USD.",
        [_CMP_APPLE_MSFT],
        "",
    ),
    (
        # CHỐT AN TOÀN: "Vinamilk" không có trong dữ liệu (tên chính thức là Vietnam Dairy
        # Products) và người dùng không gõ chữ đó — bộ kiểm không nhận ra chủ thật của số
        # thứ nhất, nên KHÔNG được coi nó là số gán cho FPT.
        "tên lạ không nhận ra — không đủ căn cứ, không được báo",
        "Năm 2024 Vinamilk đạt doanh thu 61,78 nghìn tỷ đồng trong khi FPT đạt 62,85 nghìn tỷ đồng.",
        [{"metric": "revenue", "rows": [
            {"ticker": "VNM.VN", "company": "Vietnam Dairy Products Joint Stock Company",
             "fiscal_year": 2024, "value": 61783000000000.0},
            {"ticker": "FPT.VN", "company": "FPT Corporation", "fiscal_year": 2024,
             "value": 62849000000000.0}]}],
        "",
    ),
    (
        # Tên người dùng gõ khi gọi công cụ ("Vinamilk") được học làm bí danh.
        "tên học từ tham số công cụ — đúng chủ thể",
        "Doanh thu năm 2024 của Vinamilk là 61,78 nghìn tỷ đồng; của FPT là 62,85 nghìn tỷ đồng.",
        [{"tool": "lookup_financials", "args": {"company": "Vinamilk"},
          "result": {"ticker": "VNM.VN", "company": "Vietnam Dairy Products Joint Stock Company",
                     "years": [{"fiscal_year": 2024, "revenue": 61783000000000.0}]}},
         {"tool": "lookup_financials", "args": {"company": "FPT"},
          "result": {"ticker": "FPT.VN", "company": "FPT Corporation",
                     "years": [{"fiscal_year": 2024, "revenue": 62849000000000.0}]}}],
        "",
    ),
    (
        # Trung vị nhóm nằm DƯỚI dict của FPT trong `peer_benchmark` nên mang nhãn FPT —
        # câu nói về nhóm lẫn FPT phải qua.
        "trung vị nhóm ngành đứng cạnh tên doanh nghiệp đang xét",
        "FPT đứng đầu nhóm với doanh thu 70,11 nghìn tỷ đồng, trong khi trung vị nhóm chỉ "
        "522,91 tỷ đồng.",
        [{"ticker": "FPT.VN", "company": "FPT Corporation", "nam": 2025,
          "xep_hang": {"revenue": {"gia_tri": 70112825100710.0,
                                   "trung_vi_nhom": 522909547513.0}}}],
        "",
    ),
    (
        "viết tắt TSMC — đúng chủ thể",
        "Năm 2024, doanh thu của TSMC là 2.894,31 tỷ TWD. NVIDIA có doanh thu 60,92 tỷ USD.",
        [{"metric": "revenue", "rows": [
            {"ticker": "NVDA", "company": "NVIDIA CORP", "fiscal_year": 2024, "value": 60922000000.0},
            {"ticker": "TSM", "company": "Taiwan Semiconductor Manufacturing Company",
             "fiscal_year": 2024, "value": 2894307700000.0}]}],
        "",
    ),
    # --- Hai ca dưới vá lỗ do mutation testing chỉ ra ---
    (
        # Lỗi cài "bỏ việc chấp nhận năm ở giữa khoảng" lọt vì không có ca nào nêu số của
        # năm GIỮA khi câu chỉ ghi năm đầu và năm cuối.
        "khoảng năm — số của năm ở GIỮA khoảng",
        "Từ năm 2021 đến năm 2025, doanh thu FPT liên tục tăng, có năm đạt 52,62 nghìn tỷ đồng.",
        [{"years": [{"fiscal_year": 2021, "revenue": 35657262545027.0},
                    {"fiscal_year": 2023, "revenue": 52617900827385.0},
                    {"fiscal_year": 2025, "revenue": 70112825100710.0}]}],
        "",
    ),
    (
        # Báo nhầm THẬT từng gặp khi dựng hồ sơ tự động: "96,62985909861554%" cũng đọc
        # được thành 9.662.985.909.861.554 (dấu phẩy là ngăn nghìn) — vượt ngưỡng một triệu
        # và bị báo là số bịa. Lỗi cài "bỏ nhánh phần trăm riêng" lọt vì chưa có ca này.
        "phần trăm nhiều chữ số thập phân",
        "Tỷ lệ thanh toán đạt 96,62985909861554%.",
        [{"ty_le_pct": 96.62985909861554}],
        "",
    ),
    (
        # Bắt được khi chấm lại thực nghiệm đối chứng: năm trong TRÍCH DẪN là năm của tài
        # liệu (10-K năm 2025 trình bày số năm 2024 để so sánh), không phải năm của con số.
        "năm trong trích dẫn nguồn không phải năm của con số",
        "Doanh thu thuần năm tài chính 2024 được ghi nhận như sau:\n\n"
        "*   **Tổng doanh thu thuần:** 60,92 tỷ USD (Nguồn: NVDA FY2025, Item 15).",
        [{"ticker": "NVDA", "years": [{"fiscal_year": 2024, "revenue": 60922000000.0},
                                      {"fiscal_year": 2025, "revenue": 130497000000.0}]}],
        "",
    ),
    (
        # Báo nhầm thật trên bộ câu khó: làm tròn đúng quy ước hai chữ số ở hàng "tỷ" làm số
        # nhỏ lệch hơn 1% (0,27 so với 0,267). "0,27 tỷ" chỉ khẳng định chính xác tới ±0,005
        # tỷ — nên khớp. Trước khi sửa, câu trả lời đúng này bị buộc viết lại.
        "số nhỏ làm tròn đúng hai chữ số ở hàng tỷ",
        "Lợi nhuận sau thuế năm 2025 của Intel là -0,27 tỷ USD.",
        [{"ticker": "INTC", "years": [{"fiscal_year": 2025, "net_income": -267000000.0}]}],
        "",
    ),
    (
        "số gần nhau dưới 1% — viết đúng thì qua",
        "Năm 2024: Walmart đạt doanh thu 642,64 tỷ USD; Amazon đạt 637,96 tỷ USD.",
        [_WMT_AMZN],
        "",
    ),
    (
        # Làm tròn thô thì không còn phân biệt được hai bên — phải lùi về sai số 1%, không
        # được báo nhầm.
        "làm tròn thô 'khoảng 640 tỷ' — không đủ chính xác để kết luận, phải qua",
        "Năm 2024, doanh thu của Amazon khoảng 640 tỷ USD.",
        [_WMT_AMZN],
        "",
    ),
    (
        "số trong ngoặc ngay sau tên — đúng chủ thể",
        "Doanh thu năm 2024 của Apple (391,04 tỷ USD) và Microsoft (245,12 tỷ USD).",
        [_CMP_APPLE_MSFT],
        "",
    ),
    (
        # "vượt Microsoft đạt 391,04 tỷ": tên đứng sau từ so sánh là đối tượng được so,
        # con số thuộc về bên VƯỢT — không được gắn số vào tên đứng sát nó.
        "từ so sánh — con số thuộc về bên vượt, không phải tên đứng sát",
        "Năm 2024, Apple vượt Microsoft đạt doanh thu 391,04 tỷ USD.",
        [_CMP_APPLE_MSFT],
        "",
    ),
    (
        # Câu nói ĐÚNG về một doanh nghiệp không nêu tên — không được gán chủ thể mặc định.
        "chủ thể mặc định không áp cho câu ám chỉ doanh nghiệp khác",
        "FPT là doanh nghiệp công nghệ lớn nhất Việt Nam.\n\n"
        "**Số liệu năm 2025:**\n*   Doanh nghiệp đứng thứ hai trong nhóm có doanh thu "
        "30.187.223.919.710 VND",
        [{"ticker": "FPT.VN", "company": "FPT Corporation", "nam": 2025,
          "revenue": 70112825100710.0,
          "bang_cung_loai": [{"ticker": "TMB.VN", "company": "Than Mien Bac",
                              "revenue": 30187223919710.0}]}],
        "",
    ),
    (
        "'tỷ lệ' trong tiêu đề cột không phải bậc 'tỷ'",
        "| Chỉ tiêu | Tỷ lệ (%) |\n|---|---|\n| Biên lợi nhuận gộp | 46,21 |",
        [{"gross_margin_pct": 46.21}],
        "",
    ),
    (
        # Chỉ tiêu nằm ở KHÓA CHA, năm không có — kiểu `company_brief.financials.trend`.
        "chỉ tiêu ở khóa cha, nguồn không ghi năm",
        "Doanh thu năm 2025 đạt 70,11 nghìn tỷ đồng.",
        [{"trend": {"revenue": {"first_value": 35657262545027.0,
                                "last_value": 70112825100710.0}}}],
        "",
    ),
    (
        # `compare_financials` ghi chỉ tiêu ở trường `metric`, các dòng chỉ có `value`.
        "chỉ tiêu ghi ở trường `metric` của dict bao quanh",
        "Doanh thu năm 2024 của Microsoft là 245,12 tỷ USD.",
        [{"metric": "revenue", "rows": [{"ticker": "MSFT", "fiscal_year": 2024,
                                         "value": 245122000000.0}]}],
        "",
    ),
]


def main() -> int:
    failures = []

    print("=" * 78)
    print("NHÓM 1 — PHẢI BẮT được số do mô hình tự sinh")
    print("=" * 78)
    for why, answer, obs, question, expect in MUST_FLAG:
        result = check_answer(answer, obs, question)
        found = [item["text"] for item in result["unverified"]]
        if expect in found:
            print(f"  đúng  {why}")
            print(f"        └ bắt được: {found}")
        else:
            failures.append(f"KHÔNG bắt được {expect!r} ({why}); chỉ thấy {found}")
            print(f"  SAI   {why}")
            print(f"        └ lẽ ra phải bắt {expect!r}, nhận được {found}")

    print()
    print("=" * 78)
    print("NHÓM 2 — KHÔNG ĐƯỢC báo nhầm số hợp lệ")
    print("=" * 78)
    for why, answer, obs, question in MUST_PASS:
        result = check_answer(answer, obs, question)
        if result["ok"]:
            print(f"  đúng  {why}  (đã đối chiếu {result['checked']} số)")
        else:
            found = [item["text"] for item in result["unverified"]]
            failures.append(f"BÁO NHẦM {found} ({why})")
            print(f"  SAI   {why}")
            print(f"        └ báo nhầm: {found}")

    print()
    print("=" * 78)
    total = len(MUST_FLAG) + len(MUST_PASS)
    if failures:
        print(f"THẤT BẠI: {len(failures)}/{total} ca sai")
        for item in failures:
            print(f"  · {item}")
        return 1
    print(f"TẤT CẢ {total} CA ĐỀU ĐÚNG "
          f"({len(MUST_FLAG)} ca phải bắt · {len(MUST_PASS)} ca không được báo)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
