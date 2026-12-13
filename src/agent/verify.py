"""Đối chiếu mọi con số trong câu trả lời với dữ liệu công cụ đã trả về.

VÌ SAO PHẢI CÓ BƯỚC NÀY

Cả dự án được xây quanh một lời hứa: *số liệu không bao giờ đi qua mô hình ngôn ngữ*.
Lời hứa đó đúng ở khâu LẤY số — `lookup_financials` đọc thẳng Neo4j, không gọi LLM.

Nhưng CÂU TRẢ LỜI CUỐI thì vẫn do mô hình viết. Nó nhận con số đúng rồi tự gõ ra một
đoạn văn, và không có gì kiểm lại đoạn văn đó. Đo trên 37 câu trả lời thật của bộ đánh
giá, có hai lỗi lọt qua:

  1. CHÉP SAI SỐ.  Công cụ đưa cho mô hình 180.683.000.000 (lợi nhuận gộp Apple FY2024).
     Mô hình viết ra 119.100.000.000. Số nằm sẵn trong ngữ cảnh, chép lại vẫn sai.

  2. SAI BẬC ĐỘ LỚN.  Doanh thu TSMC là 2.894.307.700.000 TWD. Mô hình viết
     "2.894.307,70 tỷ TWD" — gấp 1.000 lần. Nó có kèm số thô đúng trong ngoặc nên bộ
     đánh giá chấm ĐẠT, nhưng người đọc thì đọc con số sai.

Bộ đánh giá không bắt được ca (2) vì nó chỉ dò xem con số kỳ vọng có xuất hiện hay
không — nó không hỏi ngược lại: "những con số KHÁC trong câu trả lời từ đâu ra?"

BA LOẠI LỖI, BA CÁCH BẮT

  không có nguồn   độ lớn của con số không khớp BẤT KỲ giá trị nào công cụ trả về
  gán nhầm         độ lớn khớp, nhưng giá trị đó là của NĂM khác hoặc CHỈ TIÊU khác với
                   điều câu trả lời nói ("doanh thu 2024" mà số là doanh thu 2022)
  sai dấu          khớp cả độ lớn lẫn ngữ cảnh, nhưng câu trả lời nói LÃI trong khi nguồn
                   ghi LỖ (hoặc ngược lại)

Loại thứ hai là lỗ hổng lớn nhất của bản trước, xem chú thích ở `source_facts`.

Loại thứ hai từng là điểm mù có chủ ý. Bộ đọc chỉ bắt chữ số nên dấu trừ rơi mất, và so
có dấu thì báo nhầm ngay một câu trả lời hoàn toàn đúng ("Intel lỗ -18.756.000.000").
Bản đầu chọn so theo độ lớn cho an toàn, chấp nhận mù dấu. Bản này đọc dấu từ CHỮ quanh
con số — dấu trừ đứng sát, hoặc các từ "lỗ", "âm", "loss" đứng trước trong cùng câu —
nên bắt được sai dấu mà không quay lại báo nhầm.

NGUYÊN TẮC: RỘNG TAY KHI CHẤP NHẬN, CHẶT TAY KHI BÁO ĐỘNG

Một cảnh báo sai làm người dùng mất tin vào cả những cảnh báo đúng. Nên:

  · mỗi cụm số được thử MỌI cách hiểu hợp lý (dấu chấm là ngăn cách hay thập phân, có
    kèm "tỷ"/"nghìn tỷ" hay không), và chỉ báo khi KHÔNG cách hiểu nào khớp nguồn;
  · câu hỏi cũng tính là nguồn — "doanh thu trên 200 tỷ USD" thì con số 200 trong câu
    trả lời là nhắc lại điều kiện;
  · số lấy từ VĂN XUÔI (đoạn 10-K, câu hỏi) được coi là không rõ dấu, nên không bao giờ
    sinh cảnh báo sai dấu. Chỉ số từ dữ liệu có cấu trúc — nơi dấu là sự thật — mới được
    đem ra so dấu.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

from src.ingest.xbrl import METRIC_LABELS

# Từ chỉ bậc độ lớn đứng ngay sau con số. Xếp cụm dài trước để "nghìn tỷ" không bị
# "tỷ" cướp mất.
_SCALES: List[Tuple[str, float]] = [
    ("nghìn tỷ", 1e12), ("ngàn tỷ", 1e12), ("nghìn tỉ", 1e12), ("ngàn tỉ", 1e12),
    ("trillion", 1e12),
    ("tỷ", 1e9), ("tỉ", 1e9), ("billion", 1e9),
    ("triệu", 1e6), ("million", 1e6),
]

_TOKEN = re.compile(r"\d[\d.,]*\d|\d")

# Dưới ngưỡng này không xét. Năm (2024), phần trăm (12,5), số lượng (16 doanh nghiệp),
# số hiệu hồ sơ — tất cả đều nhỏ, và xét chúng chỉ sinh nhiễu chứ không bắt được lỗi
# nào đáng kể. Mọi lỗi thật đo được đều ở bậc tỷ.
MIN_MAGNITUDE = 1e6

# ⚠️ TRỪ KHI CON SỐ CÓ ĐƠN VỊ TIỀN ĐI NGAY SAU.
#
# Ngưỡng một triệu ở trên đúng với số trần, nhưng nó để lọt cả một loại số quan trọng:
# "tạm ứng cổ tức 2.500 đồng mỗi cổ phiếu", "giá mục tiêu 85.000 đồng". Đây đúng là
# những con số người đọc sẽ dùng để ra quyết định, mà lại nhỏ hơn ngưỡng.
#
# Đơn vị tiền đứng ngay sau là dấu hiệu đủ chắc để phân biệt chúng với năm (2024), số
# trang, hay số lượng doanh nghiệp — những thứ mà xét vào chỉ sinh báo động giả.
MIN_MAGNITUDE_WITH_UNIT = 100
_MONEY_AFTER = re.compile(r"^\s*(đồng|đ\b|vnd|usd|dollar|cent|nghìn đồng|ngàn đồng)", re.I)

# Cùng dung sai với bộ đánh giá, để hai bên nói cùng một ngôn ngữ.
TOLERANCE = 0.01

# Dấu của một con số lấy từ nguồn: +1 dương, -1 âm, 0 KHÔNG RÕ (văn xuôi, hoặc bằng 0).
Signed = Tuple[float, int]

# Từ cho biết con số đứng sau là âm / dương. Chỉ xét trong cùng một câu, và từ nào đứng
# GẦN con số hơn thì thắng — để "chuyển từ lỗ sang lãi 5,2 tỷ" được hiểu là lãi.
_NEGATIVE_WORDS = re.compile(r"\b(lỗ|âm|tổn thất|loss|losses|negative|deficit)\b")
_POSITIVE_WORDS = re.compile(r"\b(lãi|dương|profit|gain)\b")
# "18,76 tỷ USD (lỗ)" — dấu đặt SAU con số, trong ngoặc.
_NEGATIVE_AFTER = re.compile(r"^[^()\n]{0,16}\(\s*(lỗ|âm|loss)\b")
_SENTENCE_BREAKS = ("\n", ". ", ";", "|")


def _readings(token: str) -> Set[float]:
    """Mọi cách hiểu hợp lý của một cụm chữ số.

    "180.683.000.000" -> {180683000000}          (dấu chấm là ngăn cách nghìn)
    "180,68"          -> {18068, 180.68}         (chưa biết dấu phẩy là gì)
    "2.894.307,70"    -> {289430770, 2894307.7}

    Trả về nhiều nghĩa là cố ý: chỉ báo động khi MỌI nghĩa đều trượt.
    """
    out: Set[float] = set()
    plain = token.strip(".,")
    if not plain:
        return out

    stripped = re.sub(r"[.,]", "", plain)
    if stripped.isdigit():
        out.add(float(stripped))

    # Dấu ngăn cách cuối cùng có thể là dấu thập phân
    for sep in (",", "."):
        idx = plain.rfind(sep)
        if idx <= 0:
            continue
        head, tail = plain[:idx], plain[idx + 1:]
        head_digits = re.sub(r"[.,]", "", head)
        if tail.isdigit() and head_digits.isdigit():
            out.add(float(f"{head_digits}.{tail}"))
    return out


def _scale_after(text: str, end: int) -> Optional[float]:
    """Bậc độ lớn ("tỷ", "triệu"...) đứng ngay sau vị trí `end`, nếu có."""
    after = text[end: end + 16].lower().lstrip()
    for word, factor in _SCALES:
        if after.startswith(word):
            return factor
    return None


def _scan(text: str) -> Iterator[Tuple[float, str, int, int]]:
    """(giá trị, cụm chữ số gốc, vị trí đầu, vị trí cuối) — mỗi cách hiểu một mục."""
    text = text or ""
    for match in _TOKEN.finditer(text):
        token = match.group()
        multiplier = _scale_after(text, match.end()) or 1.0
        for value in _readings(token):
            yield value * multiplier, token, match.start(), match.end()


def numbers_in(text: str) -> List[Tuple[float, str]]:
    """[(giá trị, cụm chữ số gốc)] — mỗi cách hiểu là một mục riêng."""
    return [(value, token) for value, token, _s, _e in _scan(text)]


def _is_negative(text: str, start: int, end: int) -> bool:
    """Câu trả lời có đang nói con số ở [start:end] là số ÂM không.

    Ba dấu hiệu, xét theo thứ tự:
      1. dấu trừ đứng sát ngay trước ("-18756000000")
      2. "(lỗ)" / "(âm)" ngay sau ("18,76 tỷ USD (lỗ)")
      3. từ chỉ lỗ/lãi đứng trước trong cùng câu — từ nào GẦN con số hơn thì thắng

    Dấu trừ chỉ được tính khi ký tự trước nó KHÔNG phải chữ số: "150-200 tỷ" là khoảng
    giá trị, không phải số âm.
    """
    before = text[max(0, start - 40): start]
    tail = before.rstrip()
    if (
        tail.endswith(("-", "−", "–"))
        and len(before) - len(tail) <= 1
        and not tail[:-1].rstrip()[-1:].isdigit()
    ):
        return True

    if _NEGATIVE_AFTER.search(text[end: end + 30].lower()):
        return True

    for brk in _SENTENCE_BREAKS:
        cut = before.rfind(brk)
        if cut >= 0:
            before = before[cut + len(brk):]
    low = before.lower()
    neg = [m.end() for m in _NEGATIVE_WORDS.finditer(low)]
    pos = [m.end() for m in _POSITIVE_WORDS.finditer(low)]
    return bool(neg) and max(neg) > (max(pos) if pos else -1)


# --- Phần trăm: kiểm riêng, vì luật khác hẳn -------------------------------------------
#
# ⚠️ VÌ SAO KHÔNG ĐƯỢC CHO PHÉP "SUY RA TỪ DỮ LIỆU NGUỒN".
#
# Ý đầu tiên là: chấp nhận một phần trăm nếu nó bằng a/b hoặc (a-b)/b với a, b nào đó
# trong dữ liệu nguồn. Đo thử trên một lần gọi công cụ thật (185 giá trị nguồn, dung sai
# 0,5 điểm phần trăm): 100% các phần trăm SINH NGẪU NHIÊN đều "suy ra được". Với chừng
# ấy con số thì mọi tỷ lệ đều trúng một cặp nào đó — phép kiểm hóa ra không kiểm gì cả.
#
# Nên phạm vi suy luận bị thu hẹp về ĐÚNG CÂU chứa phần trăm đó, tức là những con số mà
# chính câu trả lời đã bày ra để người đọc tự nhẩm lại. Đo lại mức lọt lưới theo số lượng
# số trong câu: 2 số -> 1,8% · 3 số -> 4,6% · 4 số -> 8,7% · 6 số -> 20%. Vì vậy chỉ lấy
# tối đa 4 con số gần phần trăm nhất.
PERCENT_TOLERANCE = 0.5      # điểm phần trăm; LLM hay làm tròn 16,23% thành 16%
_PERCENT_POOL = 4            # số lượng con số tối đa được dùng để suy ra một phần trăm
_PERCENT_AFTER = re.compile(r"^\s*(%|phần trăm|percent|pct\b)", re.I)


def _sentence_bounds(text: str, pos: int) -> Tuple[int, int]:
    """Khoảng của câu chứa vị trí `pos` — dùng để giới hạn phạm vi suy luận."""
    start = 0
    for mark in _SENTENCE_BREAKS:
        idx = text.rfind(mark, 0, pos)
        if idx != -1:
            start = max(start, idx + len(mark))
    end = len(text)
    for mark in _SENTENCE_BREAKS:
        idx = text.find(mark, pos)
        if idx != -1:
            end = min(end, idx)
    return start, end


# --- Nguồn gốc của từng con số nguồn ----------------------------------------------------
#
# ⚠️ "CON SỐ CÓ TRONG NGUỒN" LÀ CHƯA ĐỦ — NÓ PHẢI CÓ TRONG NGUỒN ĐÚNG CHỖ.
#
# Bản trước chỉ hỏi: con số trong câu trả lời có trùng BẤT KỲ giá trị nào công cụ trả về
# không. Nghe chặt, nhưng một lần `lookup_financials` đã trả 8–12 năm × 14 chỉ tiêu, tức
# 80–130 giá trị cỡ tỷ; mỗi giá trị cho một khoảng ±1%, gộp lại phủ gần nửa dải số. Đo
# trên dữ liệu thật, làm lệch 3–30% một con số có thật rồi đưa vào câu trả lời:
#
#     FPT        33–40% số sai được chấm là "đã đối chiếu"
#     NVIDIA     44–46%
#     Vinamilk   34–46%
#
# Và một lỗi còn tệ hơn thì lọt 100%: GÁN NHẦM. "Doanh thu năm 2024 là X" trong khi X là
# doanh thu năm 2022, hay lợi nhuận hoạt động bị gọi là lợi nhuận ròng — con số có thật,
# chỉ là của năm khác, chỉ tiêu khác. Đây đúng là loại sai mà mô hình hay mắc nhất khi
# ngữ cảnh có cả bảng nhiều năm.
#
# Nên mỗi con số nguồn giờ mang theo NĂM và CHỈ TIÊU của nó (đọc từ cấu trúc JSON), và
# mỗi con số trong câu trả lời mang theo năm và chỉ tiêu mà CÂU CHỨA NÓ nói tới. Chỉ chấp
# nhận khi có một giá trị nguồn khớp cả độ lớn lẫn ngữ cảnh.
#
# Vẫn giữ nguyên tắc rộng tay khi chấp nhận: thiếu thông tin ở BẤT KỲ phía nào (câu không
# nêu năm, nguồn là văn xuôi không rõ năm) thì phía đó không ràng buộc gì. Chỉ báo khi cả
# hai phía đều nói rõ và chúng mâu thuẫn nhau.

_METRIC_KEYS = frozenset(METRIC_LABELS)
_YEAR_KEYS = ("fiscal_year", "year", "nam", "nam_so_lieu")


class Fact(NamedTuple):
    """Một con số nguồn: độ lớn, dấu (+1/-1/0 không rõ), năm, chỉ tiêu, doanh nghiệp."""
    magnitude: float
    sign: int
    year: Optional[int]
    metric: Optional[str]
    entity: Optional[str] = None     # mã doanh nghiệp sở hữu con số, nếu biết


def source_facts(obj: Any, acc: Optional[List[Fact]] = None,
                 year: Optional[int] = None, metric: Optional[str] = None,
                 entity: Optional[str] = None) -> List[Fact]:
    """Mọi con số trong dữ liệu công cụ, kèm dấu, năm và chỉ tiêu nếu biết chắc.

    Số trong dữ liệu có cấu trúc (JSON từ Neo4j) mang dấu thật: -18756000000 là lỗ.
    Số đọc ra từ CHUỖI — đoạn văn 10-K, câu hỏi — được coi là không rõ dấu, vì văn xuôi
    viết "a loss of $18.8 billion" với con số dương. Đem chúng ra so dấu là tự tạo báo
    động giả. Chúng cũng không mang năm hay chỉ tiêu.

    Chuỗi được đọc bằng chính bộ đọc của câu trả lời, KỂ CẢ từ chỉ bậc độ lớn: đoạn văn
    10-K viết "$17.7 billion", còn câu trả lời viết "17,7 tỷ USD".

    DOANH NGHIỆP lấy từ trường `ticker` của dict gần nhất bao quanh con số.
    NĂM lấy từ khóa `fiscal_year` (hoặc tương đương) của dict gần nhất bao quanh con số.
    CHỈ TIÊU lấy từ chính khóa của con số (`revenue`), hoặc từ khóa của nút cha gần nhất
    (`trend.revenue.last_value`, `xep_hang.revenue.gia_tri`), hoặc từ trường `metric` của
    dict bao quanh (`compare_financials` trả `metric: revenue` cùng các dòng `value`).
    """
    if acc is None:
        acc = []
    if isinstance(obj, bool):
        return acc
    if isinstance(obj, (int, float)):
        acc.append(Fact(abs(float(obj)), (obj > 0) - (obj < 0), year, metric, entity))
    elif isinstance(obj, str):
        for value, _token in numbers_in(obj):
            acc.append(Fact(abs(value), 0, None, None))
    elif isinstance(obj, dict):
        if isinstance(obj.get("ticker"), str) and obj["ticker"].strip():
            entity = obj["ticker"].strip().upper()
        for key in _YEAR_KEYS:
            value = obj.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) \
                    and 1900 <= value <= 2100:
                year = int(value)
                break
        if obj.get("metric") in _METRIC_KEYS:
            metric = obj["metric"]
        for key, value in obj.items():
            # Năm ghi ở khóa CẶP ĐÔI: hồ sơ tự động viết `trend.revenue` thành
            # {first_year: 2021, first_value: …, last_year: 2025, last_value: …}. Không
            # ghép cặp thì cả hai giá trị "không rõ năm" và lọt mọi phép kiểm năm — đo thật:
            # doanh thu Amazon 2025 được viết là "năm 2024" mà vẫn qua.
            own_year = year
            if isinstance(key, str) and key.endswith("_value"):
                paired = obj.get(key[: -len("_value")] + "_year")
                if isinstance(paired, int) and not isinstance(paired, bool) \
                        and 1900 <= paired <= 2100:
                    own_year = paired
            source_facts(value, acc, own_year, key if key in _METRIC_KEYS else metric, entity)
    elif isinstance(obj, (list, tuple, set)):
        for value in obj:
            source_facts(value, acc, year, metric, entity)
    return acc


def source_values(obj: Any, acc: Optional[List[Signed]] = None) -> List[Signed]:
    """(độ lớn, dấu) của mọi con số nguồn — dạng rút gọn của `source_facts`."""
    out = [(f.magnitude, f.sign) for f in source_facts(obj)]
    if acc is not None:
        acc.extend(out)
        return acc
    return out


# --- Ngữ cảnh mà câu trả lời gắn cho từng con số ----------------------------------------

_YEAR_IN_TEXT = re.compile(r"(?<![\d.,])((?:19|20)\d{2})(?!\d)(?![.,]\d)")
_YEARLIKE = re.compile(r"(?:19|20)\d{2}")
# Câu so sánh với năm trước mà không nêu số năm: "tăng 19% so với năm trước (52,6 nghìn
# tỷ)". Con số trong ngoặc là của năm liền trước, nên năm đó cũng phải được chấp nhận.
_RELATIVE_YEAR = re.compile(
    r"năm trước|năm ngoái|cùng kỳ|kỳ trước|năm liền trước|so với|trước đó|"
    r"tăng từ|giảm từ|từ mức|"
    r"prior year|previous year|year earlier|a year ago", re.I)

# Cụm chữ -> chỉ tiêu. Cụm dài khớp trước và "ăn" mất phần chữ của nó, để "lợi nhuận gộp"
# không bị tính thêm là "lợi nhuận" chung chung. "Lợi nhuận" đứng một mình thì chưa rõ là
# loại nào, nên được hiểu là MỘT TRONG ba loại — rộng tay khi chấp nhận.
_PROFITS = {"gross_profit", "operating_income", "net_income"}
_METRIC_PHRASES: List[Tuple[str, Set[str]]] = sorted([
    ("doanh thu", {"revenue"}), ("doanh số", {"revenue"}), ("revenue", {"revenue"}),
    ("net sales", {"revenue"}), ("tổng thu nhập hoạt động", {"revenue"}),
    ("thu nhập hoạt động", {"revenue"}),
    ("giá vốn", {"cost_of_revenue"}), ("cost of revenue", {"cost_of_revenue"}),
    ("cost of sales", {"cost_of_revenue"}),
    ("lợi nhuận gộp", {"gross_profit"}), ("lãi gộp", {"gross_profit"}),
    ("gross profit", {"gross_profit"}),
    ("lợi nhuận hoạt động", {"operating_income"}),
    ("lợi nhuận từ hoạt động kinh doanh", {"operating_income"}),
    ("lợi nhuận thuần từ hoạt động", {"operating_income"}),
    ("lợi nhuận thuần", {"operating_income", "net_income"}),
    ("operating income", {"operating_income"}),
    ("lợi nhuận sau thuế", {"net_income"}), ("lợi nhuận ròng", {"net_income"}),
    ("lãi ròng", {"net_income"}), ("lỗ ròng", {"net_income"}), ("lnst", {"net_income"}),
    ("net income", {"net_income"}), ("net loss", {"net_income"}),
    ("lợi nhuận", _PROFITS), ("profit", _PROFITS),
    ("r&d", {"rnd_expense"}), ("nghiên cứu", {"rnd_expense"}),
    ("research and development", {"rnd_expense"}),
    ("chi phí bán hàng", {"sga_expense"}), ("chi phí quản lý", {"sga_expense"}),
    ("sg&a", {"sga_expense"}),
    ("tổng tài sản", {"total_assets"}), ("total assets", {"total_assets"}),
    # Kế toán Việt Nam: tổng nguồn vốn = tổng tài sản (hai vế của bảng cân đối).
    ("tổng nguồn vốn", {"total_assets"}), ("tổng cộng nguồn vốn", {"total_assets"}),
    ("thu nhập ròng", {"net_income"}), ("lãi thuần", {"net_income", "operating_income"}),
    ("nợ phải trả", {"total_liabilities"}), ("tổng nợ", {"total_liabilities"}),
    ("total liabilities", {"total_liabilities"}),
    ("vốn chủ sở hữu", {"stockholders_equity"}), ("vốn chủ", {"stockholders_equity"}),
    ("stockholders' equity", {"stockholders_equity"}),
    ("tiền và tương đương tiền", {"cash_and_equivalents"}),
    ("tiền mặt", {"cash_and_equivalents"}), ("cash and cash equivalents", {"cash_and_equivalents"}),
    ("dòng tiền từ hoạt động kinh doanh", {"operating_cash_flow"}),
    ("dòng tiền kinh doanh", {"operating_cash_flow"}),
    ("dòng tiền hoạt động", {"operating_cash_flow"}),
    ("lưu chuyển tiền thuần từ hoạt động kinh doanh", {"operating_cash_flow"}),
    ("operating cash flow", {"operating_cash_flow"}),
    ("cash from operations", {"operating_cash_flow"}),
    ("chi đầu tư", {"capex"}), ("đầu tư tài sản cố định", {"capex"}),
    ("mua sắm tài sản cố định", {"capex"}), ("capex", {"capex"}),
    ("capital expenditure", {"capex"}),
    ("eps", {"eps_diluted"}), ("lãi cơ bản trên", {"eps_diluted"}),
    ("lãi trên mỗi cổ phiếu", {"eps_diluted"}), ("lãi trên cổ phiếu", {"eps_diluted"}),
    ("lợi nhuận trên mỗi cổ phiếu", {"eps_diluted"}),
    ("thu nhập trên mỗi cổ phiếu", {"eps_diluted"}),
    ("trên mỗi cổ phần", {"eps_diluted"}),
], key=lambda pm: -len(pm[0]))
_PHRASE_RE = [(re.compile(r"(?<!\w)" + re.escape(p) + r"(?!\w)"), keys)
              for p, keys in _METRIC_PHRASES]


# ⚠️ NĂM TRONG TRÍCH DẪN NGUỒN LÀ NĂM CỦA TÀI LIỆU, KHÔNG PHẢI NĂM CỦA CON SỐ.
#
# "Doanh thu năm tài chính 2024: 60,92 tỷ USD (Nguồn: NVDA FY2025, Item 15)" — báo cáo
# 10-K năm 2025 có trình bày số năm 2024 để so sánh, nên câu này ĐÚNG. Đọc "FY2025" như năm
# của con số thì nó bị coi là gán nhầm năm. Bắt được khi chấm lại thực nghiệm đối chứng:
# ba câu trả lời đúng của cấu hình RAG thuần bị chấm trượt vì đúng lý do này.
#
# Chỉ bỏ những đoạn CHẮC CHẮN là trích dẫn: ngoặc có dấu hiệu nguồn (Nguồn:, Item, trang,
# BCTN, 10-K, bản khai…), và cụm "MÃ FY2025, Item 7". "(FY2024)" đứng một mình thì GIỮ —
# đó là cách mô hình hay ghi năm của chính con số.
_CITATIONS = [
    re.compile(r"\([^()]*\b(?:nguồn|source|item|trang|page|bctn|10-k|20-f|40-f|bản khai|"
               r"báo cáo thường niên|annual report)\b[^()]*\)", re.I),
    re.compile(r"\b[A-Z]{1,6}(?:\.VN)?\s+FY\s?\d{4}\s*,?\s*Item\s*[\w.]+", re.I),
    re.compile(r"\bFY\s?\d{4}\s*,\s*Item\s*[\w.]+", re.I),
]


def _strip_citations(text: str) -> str:
    for pattern in _CITATIONS:
        text = pattern.sub(" ", text)
    return text


@lru_cache(maxsize=64)
def _mask_citations(text: str) -> str:
    """Thay mọi trích dẫn bằng khoảng trắng CÙNG ĐỘ DÀI — vị trí ký tự giữ nguyên.

    Phải che trên TOÀN văn bản trước khi cắt câu / mệnh đề: trích dẫn "(Nguồn: NVDA
    FY2025, Item 15)" có dấu ", " ở giữa, nên cắt mệnh đề trước thì mỗi mệnh đề chỉ còn
    nửa trích dẫn, mất dấu ngoặc đóng, và mẫu nhận diện trích dẫn không còn khớp.
    """
    for pattern in _CITATIONS:
        text = pattern.sub(lambda m: " " * len(m.group()), text)
    return text


def _years_in(text: str) -> Set[int]:
    out = set()
    text = _strip_citations(text)
    for m in _YEAR_IN_TEXT.finditer(text):
        if _scale_after(text, m.end()) is None:      # "2024 tỷ" là số tiền, không phải năm
            out.add(int(m.group(1)))
    return out


def _metrics_in(text: str) -> Set[str]:
    low = text.lower()
    found: Set[str] = set()
    taken: List[Tuple[int, int]] = []
    for pattern, keys in _PHRASE_RE:
        for m in pattern.finditer(low):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append(m.span())
            found |= keys
    return found


# --- Doanh nghiệp: con số có thật, nhưng của doanh nghiệp KHÁC ---------------------------
#
# "Doanh thu Apple 2024 là 245,12 tỷ USD" khi 245,12 tỷ là doanh thu Microsoft: đúng năm,
# đúng chỉ tiêu, chỉ sai chủ thể — loại sai mà so sánh nhiều doanh nghiệp rất hay mắc, và
# là đúng lỗi Acer→Macerich của bộ phân giải, chỉ là lần này nằm ở khâu VIẾT.
#
# Nhận diện tên trong câu trả lời bằng một từ điển bí danh DỰNG TỪ CHÍNH DỮ LIỆU CÔNG CỤ
# (mã, tên đầy đủ, tên bỏ hậu tố pháp lý, tên người dùng đã gõ khi gọi công cụ, bảng viết
# tắt của ontology) — không cần cơ sở dữ liệu, và chỉ biết những doanh nghiệp thực sự có
# mặt trong lượt này.
#
# ⚠️ CHỐT AN TOÀN: mô hình hay gọi doanh nghiệp bằng tên mà từ điển không có ("Vinamilk"
# cho "Vietnam Dairy Products JSC" khi người dùng không gõ chữ đó). Nếu câu "Vinamilk đạt
# X trong khi FPT đạt Y" chỉ nhận ra FPT, thì X (của Vinamilk) sẽ bị coi là gán cho FPT
# và báo nhầm. Nên chỉ kết luận "sai doanh nghiệp" khi doanh nghiệp THẬT SỰ sở hữu con số
# cũng được nhắc ở đâu đó trong câu trả lời bằng một tên nhận ra được. Không nhận ra được
# chủ thật thì không đủ căn cứ, không báo.

_LEGAL_SUFFIX = re.compile(
    r"(?:[,.]?\s+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|n\.?v|"
    r"s\.?a|ag|se|llc|lp|holdings?|group|joint stock company|jsc|com)\.?|\s*/[a-z]{2,3}/?)$",
    re.I)
# Từ đầu tên quá chung để làm bí danh một mình: "Taiwan", "Vietnam", "Advanced"...
_GENERIC_HEAD = frozenset("""
vietnam viet taiwan advanced international united american general national first global
china bank the saigon hanoi asia pacific new digital data energy power capital financial
investment development technology technologies industries industrial holding holdings
group company joint stock texas southern northern western eastern royal state japan korea
hong kong southeast north south east west petro petroleum real estate commercial trade
""".split())


def _short_name(name: str) -> str:
    prev, out = None, name.strip()
    while prev != out:
        prev, out = out, _LEGAL_SUFFIX.sub("", out).strip(" ,.")
    return out


def _lexicon(observations: Any) -> Dict[str, List["re.Pattern[str]"]]:
    """{mã doanh nghiệp: [mẫu nhận diện tên]} dựng từ dữ liệu công cụ của lượt này."""
    names: Dict[str, Set[str]] = {}

    def add(ticker: str, alias: Any) -> None:
        if isinstance(alias, str) and len(alias.strip()) >= 3:
            names.setdefault(ticker, set()).add(alias.strip())

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            ticker = obj.get("ticker")
            if isinstance(ticker, str) and ticker.strip():
                t = ticker.strip().upper()
                names.setdefault(t, set())
                for key in ("company", "name", "ten"):
                    add(t, obj.get(key))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, (list, tuple)):
            for value in obj:
                walk(value)

    walk(observations)
    # Tên người dùng đã gõ khi gọi công cụ một doanh nghiệp: "Vinamilk" -> VNM.VN.
    for obs in observations if isinstance(observations, list) else []:
        if not isinstance(obs, dict):
            continue
        args, result = obs.get("args") or {}, obs.get("result")
        if isinstance(args, dict) and isinstance(result, dict) \
                and isinstance(result.get("ticker"), str):
            add(result["ticker"].strip().upper(), args.get("company"))

    from src.graph.schema import CANONICAL_COMPANIES

    patterns: Dict[str, List["re.Pattern[str]"]] = {}
    for ticker, aliases in names.items():
        forms: Set[str] = set()
        for full in aliases:
            short = _short_name(full)
            forms |= {full.lower(), short.lower()}
            head = short.split()[0] if short.split() else ""
            if len(head) >= 4 and head.lower() not in _GENERIC_HEAD:
                forms.add(head.lower())
        for abbr, canonical in CANONICAL_COMPANIES.items():
            if canonical.lower() in forms or _short_name(canonical).lower() in forms:
                forms.add(abbr)
        pats = [re.compile(r"(?<!\w)" + re.escape(f) + r"(?!\w)", re.I)
                for f in forms if len(f) >= 3]
        # Mã chứng khoán: chỉ nhận dạng VIẾT HOA và từ 3 ký tự, để "ON", "A", "MS" hay
        # chữ thường trong câu không bị hiểu thành mã.
        base = ticker.split(".")[0]
        if len(base) >= 3:
            pats.append(re.compile(r"(?<![\w.])" + re.escape(base) + r"(?![\w])"))
        patterns[ticker] = pats
    return patterns


def _entities_in(text: str, lexicon: Dict[str, List["re.Pattern[str]"]]) -> Set[str]:
    return {t for t, pats in lexicon.items() if any(p.search(text) for p in pats)}


class _Cell(NamedTuple):
    start: int
    end: int
    header: str          # tiêu đề CỘT của ô
    row_head: str        # ô đầu tiên của HÀNG
    is_header: bool
    scale: Optional[float]   # bậc độ lớn ghi ở tiêu đề cột, ví dụ "Doanh thu (tỷ USD)"
    row_start: int           # vị trí đầu dòng của hàng chứa ô
    row_text: str            # cả dòng của hàng


_UNIT_IN_PARENS = re.compile(r"\(([^)]*)\)")
_NOT_A_SCALE = re.compile(r"tỷ (lệ|trọng|suất|giá)|tỉ (lệ|trọng|suất|giá)")


def _header_scale(header: str) -> Optional[float]:
    """Bậc độ lớn ghi trong NGOẶC ở tiêu đề cột: "Doanh thu (nghìn tỷ VND)" -> 1e12.

    Chỉ nhận trong ngoặc, và loại "tỷ lệ / tỷ trọng / tỷ suất / tỷ giá" — đó là chữ
    "tỷ" của tỷ số, không phải của tỷ đồng.
    """
    for inner in _UNIT_IN_PARENS.findall(header.lower()):
        if _NOT_A_SCALE.search(inner):
            continue
        for word, factor in _SCALES:
            if re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", inner):
                return factor
    return None


def _table_cells(text: str) -> List[_Cell]:
    """Mọi ô của mọi bảng Markdown trong câu trả lời, kèm tiêu đề cột và đầu hàng.

    ⚠️ BẢNG CẦN ĐỌC THEO HAI CHIỀU. Ở văn xuôi, năm và chỉ tiêu nằm cạnh con số trong
    cùng câu. Ở bảng thì không: "| 2024 | 391,04 |" chỉ có năm, chỉ tiêu nằm tận tiêu đề
    cột "Doanh thu (tỷ USD)". Đọc bảng như văn xuôi thì mọi ô đều "không rõ chỉ tiêu",
    và — tệ hơn — bậc "tỷ" ghi ở tiêu đề bị bỏ qua, nên con số 391,04 nhỏ hơn ngưỡng một
    triệu và KHÔNG được đối chiếu gì cả. Đó là một lỗ hổng riêng: mô hình rất hay viết
    bảng đúng kiểu đó.
    """
    cells: List[_Cell] = []
    offset = 0
    block: List[Tuple[int, str]] = []

    def flush() -> None:
        rows = [(pos, line) for pos, line in block
                if not re.fullmatch(r"[\s|:\-]+", line)]
        if not rows:
            return
        parsed = []
        for pos, line in rows:
            bars = [i for i, ch in enumerate(line) if ch == "|"]
            spans = [(pos + a + 1, pos + b) for a, b in zip(bars, bars[1:])]
            parsed.append(spans)
        header_spans = parsed[0]
        headers = [text[s:e].strip() for s, e in header_spans]
        for r, spans in enumerate(parsed):
            row_pos, row_line = rows[r]
            row_head = text[spans[0][0]:spans[0][1]].strip() if spans else ""
            for c, (s, e) in enumerate(spans):
                head = headers[c] if c < len(headers) else ""
                # Bậc độ lớn ở tiêu đề cột ("Doanh thu (tỷ USD)" làm cột), hoặc ở ô đầu
                # hàng khi bảng xoay chiều (năm làm cột, chỉ tiêu làm hàng).
                scale = _header_scale(head) or (_header_scale(row_head) if c > 0 else None)
                cells.append(_Cell(s, e, head, row_head, r == 0, scale, row_pos, row_line))

    for line in text.split("\n"):
        if line.strip().startswith("|"):
            block.append((offset, line))
        else:
            flush()
            block = []
        offset += len(line) + 1
    flush()
    return cells


def _cell_at(cells: List[_Cell], pos: int) -> Optional[_Cell]:
    for cell in cells:
        if cell.start <= pos < cell.end:
            return cell
    return None


def _clause_bounds(text: str, pos: int, low: int, high: int) -> Tuple[int, int]:
    """Mệnh đề chứa `pos` trong câu [low, high) — tách ở ", " (dấu phẩy thập phân kiểu
    Việt Nam không có khoảng trắng đi sau, nên không bị tách nhầm)."""
    start = text.rfind(", ", low, pos)
    end = text.find(", ", pos, high)
    return (start + 2 if start != -1 else low), (end if end != -1 else high)


_LIST_ITEM = re.compile(r"^(\s*)(?:[-*•+]|\d+[.)])\s+")


def _is_heading(line: str) -> bool:
    """Dòng tiêu đề: `# …`, hoặc dòng kết thúc bằng dấu hai chấm ("**Năm 2023:**")."""
    s = line.strip()
    return s.startswith("#") or s.rstrip("*").rstrip().endswith(":")


def _inherited(text: str, pos: int,
               lexicon: Optional[Dict[str, List["re.Pattern[str]"]]] = None,
               ) -> Tuple[Set[int], Set[str], Set[str]]:
    """Năm / chỉ tiêu / doanh nghiệp mà một dòng gạch đầu dòng (hoặc hàng bảng) thừa
    hưởng từ tiêu đề ("### Apple" rồi "- Doanh thu 2024: X").

    ⚠️ ĐO TRÊN CÂU TRẢ LỜI THẬT: đây là khuôn trình bày mô hình hay dùng nhất, và bản đầu
    của lớp gắn ngữ cảnh bỏ lọt nó hoàn toàn.

        **1. Năm tài chính 2023:**                     <- năm nằm ở đây
        *   Doanh thu: 60.368.915.511.155,00 VND       <- con số nằm ở đây
        *   Lợi nhuận sau thuế: 8.873.812.416.864,00 VND

        Các doanh nghiệp có doanh thu cao nhất năm 2024:   <- chỉ tiêu và năm ở đây
        1. **Walmart Inc. (WMT):** 642,64 tỷ USD          <- con số ở đây

    Phép thử đột biến trên chính các câu trả lời thật (thay một con số bằng giá trị của
    năm khác / chỉ tiêu khác) cho thấy phần lớn ca lọt là đúng hai khuôn này.

    Chỉ thừa hưởng khi dòng chứa con số là MỤC DANH SÁCH hoặc HÀNG BẢNG, và đi ngược lên
    chỉ qua các mục danh sách / hàng bảng / dòng trống. Gặp một đoạn văn thường thì dừng:
    đoạn kết luận viết sau một danh sách theo năm không thuộc về tiêu đề năm của danh sách
    đó, và gán năm cho nó là tự tạo báo động giả.
    """
    line_start = text.rfind("\n", 0, pos) + 1
    line_end = text.find("\n", pos)
    line = text[line_start: line_end if line_end != -1 else len(text)]
    item = _LIST_ITEM.match(line)
    if not item and not line.lstrip().startswith("|"):
        return set(), set(), set()
    indent = len(item.group(1)) if item else 0

    years: Set[int] = set()
    metrics: Set[str] = set()
    entities: Set[str] = set()
    for prev in reversed(text[:line_start].split("\n")[:-1] if line_start else []):
        if not prev.strip() or prev.lstrip().startswith("|"):
            continue
        prev_item = _LIST_ITEM.match(prev)
        # Mục danh sách thụt ÍT hơn là mục cha: "- Năm 2023" bao lấy "  - Doanh thu: X".
        is_parent = prev_item is not None and len(prev_item.group(1)) < indent
        if _is_heading(prev) or is_parent:
            years = years or _years_in(prev)
            metrics = metrics or _metrics_in(prev)
            entities = entities or (_entities_in(prev, lexicon) if lexicon else set())
            # Dừng ở TIÊU ĐỀ gần nhất. Tiêu đề xa hơn có thể thuộc một phần khác của câu
            # trả lời; chỉ đi tiếp qua mục cha của danh sách lồng nhau.
            if _is_heading(prev) or (years and metrics):
                break
            indent = len(prev_item.group(1))
            continue
        if prev_item is not None:
            continue
        break   # đoạn văn thường -> không thừa hưởng qua nó
    return years, metrics, entities


def _unit_of(token: str, value: float, multiplier: float) -> float:
    """Đơn vị của chữ số CUỐI CÙNG được viết, theo cách đọc ra `value`.

        "637,96" × 1e9  -> 0,01 tỷ = 1e7        "391.035.000.000" -> 1
        "216" × 1e9     -> 1 tỷ                  "642,6" × 1e9     -> 1e8
    """
    plain = token.strip(".,")
    options = []
    digits = re.sub(r"[.,]", "", plain)
    if digits.isdigit():
        options.append((float(digits), 1.0))
    for sep in (",", "."):
        idx = plain.rfind(sep)
        if idx > 0:
            head, tail = re.sub(r"[.,]", "", plain[:idx]), plain[idx + 1:]
            if head.isdigit() and tail.isdigit():
                options.append((float(f"{head}.{tail}"), 10.0 ** -len(tail)))
    if not options:
        return abs(value) * TOLERANCE
    base, unit = min(options, key=lambda o: abs(o[0] * multiplier - value))
    return unit * multiplier


def _entity_mentions(text: str, lexicon: Dict[str, List["re.Pattern[str]"]],
                     low: int = 0, high: Optional[int] = None) -> List[Tuple[int, int, str]]:
    """(đầu, cuối, mã) của mọi lần một doanh nghiệp được gọi tên trong text[low:high]."""
    high = len(text) if high is None else high
    out = []
    for ticker, pats in lexicon.items():
        for p in pats:
            for m in p.finditer(text, low, high):
                out.append((m.start(), m.end(), ticker))
    return sorted(out)


_RESPECTIVELY = re.compile(r"lần lượt|tương ứng|respectively", re.I)
# Câu ám chỉ một doanh nghiệp KHÁC mà không nêu tên — không được gán chủ thể mặc định.
_OTHER_COMPANY_HINT = re.compile(
    r"doanh nghiệp|công ty|đối thủ|đối tác|nhóm|ngành|trung vị|trung bình|đứng thứ|hạng|"
    r"xếp thứ|dẫn đầu|cùng loại|so sánh|khách hàng|nhà cung cấp|cổ đông|công ty con|"
    r"competitor|peer|median|average|rank", re.I)
# Giữa tên doanh nghiệp và con số chỉ được có dấu câu / định dạng, một động từ nối ngắn,
# tên chỉ tiêu và năm: "Apple ghi nhận doanh thu năm 2024 là 391,04 tỷ".
_METRIC_WORDS = "|".join(re.escape(p) for p, _k in _METRIC_PHRASES)
_BINDS_TO_NEXT = re.compile(
    r"^[\s*:(\[\-–—]*(?:(?:là|đạt|ghi nhận|có)\s*)?"
    r"(?:(?:" + _METRIC_WORDS + r")\s*)?"
    r"(?:(?:trong\s+)?(?:năm tài chính|năm|fy)\s*\d{4}\s*)?"
    r"(?:(?:là|đạt|ở mức)\s*)?[\s*:(\[\-–—]*$", re.I)
# Sở hữu ĐỨNG SAU con số: "391,04 tỷ USD của Alphabet". Không mơ hồ như chủ ngữ đứng
# trước, nên không cần chốt từ so sánh ("so với 391,04 tỷ của Alphabet" vẫn là số của
# Alphabet).
_OWNED_BY_NEXT = re.compile(
    r"^\s*(?:nghìn tỷ|ngàn tỷ|tỷ|tỉ|triệu|billion|million)?\s*"
    r"(?:usd|vnd|đồng|twd|eur|jpy|krw|cny)?\s*\)?\s*của\s*\**\s*$", re.I)
# "vượt Microsoft", "cao hơn Microsoft": tên đứng sau từ so sánh là ĐỐI TƯỢNG được so,
# không phải chủ thể của con số đứng sau nó.
_COMPARATIVE_BEFORE = re.compile(
    r"(hơn|vượt|vượt qua|vượt xa|so với|kém|sau|bằng|gấp|trên|dưới|than|over|vs\.?)\s*\**\s*$",
    re.I)


def _bound_entity(text: str, start: int, c_low: int, c_high: int,
                  lexicon: Dict[str, List["re.Pattern[str]"]],
                  numbers: List[Tuple[int, float]]) -> Optional[str]:
    """Doanh nghiệp mà con số ở `start` GẮN CHẶT vào, khi mệnh đề nêu nhiều doanh nghiệp.

    ⚠️ Mệnh đề nêu hai doanh nghiệp thì bản trước chấp nhận số của bên nào cho bên nào
    cũng được, nên tráo số giữa hai bên trong "A và B lần lượt đạt X và Y" lọt hoàn toàn.
    Chỉ gắn khi cấu trúc KHÔNG mơ hồ:

      lần lượt     "A và B lần lượt đạt X và Y" -> doanh nghiệp thứ i đi với số thứ i, chỉ
                   khi số doanh nghiệp bằng số con số (các cách viết cùng một số, như
                   "391,04 tỷ (391.035.000.000)", tính là một)
      sát ngay     "Apple (391,04 tỷ) và Microsoft (245,12 tỷ)", "Apple đạt 391,04 tỷ" —
                   giữa tên và số chỉ có dấu câu và một động từ nối ngắn, và tên KHÔNG đứng
                   sau từ so sánh ("vượt Microsoft với 391 tỷ" — 391 tỷ là của bên vượt)

    Ngoài hai cấu trúc đó trả None, và mệnh đề vẫn được hiểu rộng tay như cũ.
    """
    mentions = _entity_mentions(text, lexicon, c_low, c_high)
    order: List[str] = []
    for _s, _e, t in mentions:
        if t not in order:
            order.append(t)
    if len(order) < 2:
        return None

    if _RESPECTIVELY.search(text, c_low, c_high):
        groups: List[Tuple[float, List[int]]] = []
        for pos, mag in sorted(n for n in numbers if c_low <= n[0] < c_high):
            if groups and abs(mag - groups[-1][0]) <= TOLERANCE * max(groups[-1][0], 1.0):
                groups[-1][1].append(pos)
            else:
                groups.append((mag, [pos]))
        if len(groups) == len(order):
            for i, (_mag, positions) in enumerate(groups):
                if start in positions:
                    return order[i]
        return None

    # "… 391,04 tỷ USD của Alphabet" — tên đứng ngay SAU con số, nối bằng "của".
    number_end = start + len(re.match(r"[\d.,]+", text[start:]).group())
    after = [m for m in mentions if m[0] >= number_end]
    if after and _OWNED_BY_NEXT.match(text[number_end:after[0][0]]):
        return after[0][2]

    before = [m for m in mentions if m[1] <= start]
    if not before:
        return None
    m_start, m_end, ticker = before[-1]
    if _BINDS_TO_NEXT.match(text[m_end:start]) \
            and not _COMPARATIVE_BEFORE.search(text[max(c_low, m_start - 25):m_start]):
        return ticker
    return None


# Từ viết hoa KHÔNG phải tên doanh nghiệp: chữ đầu câu thông dụng, đơn vị tiền, viết tắt
# chuyên môn, địa danh. Dùng cho `_unknown_names`.
_COMMON_CAPS = frozenset("""
doanh năm lợi tổng theo dựa trong các công hệ như ngoài tuy đây tiền vốn nợ giá chi dòng
biên tăng giảm so với và của là có kết nhìn tóm thông số chỉ mức ghi đạt cho về từ khi nhưng
bảng xếp hạng nhóm ngành quý kỳ lưu nguồn tình hình phân tích đánh vị trí rủi ro chiến lược
cơ cấu sở hữu quan hệ điều này một hai ba bốn năm sáu đối thị trường khoản lãi lỗ thu nhập
cổ phiếu tài sản báo cáo thường niên ngân hàng gợi ý cảnh mục item trang ghi chú tham khảo
dữ liệu hiện tại sau trước giai đoạn xu hướng tốc độ trung bình vị lưu ý tuy nhiên đồng thời
usd vnd twd eur jpy krw cny gbp dkk chf sek sec xbrl vci fy eps roe roa cagr bctn ar etf ai
gpu cpu fred hose hnx upcom vn30 ocr sic tp q1 q2 q3 q4 ii iii iv việt nam mỹ hoa kỳ trung
quốc nhật bản đài loan hàn châu á âu hà nội chí minh sài gòn dưới đây bao gồm cụ thể
inc corp corporation co company ltd limited plc llc jsc group holdings holding nv sa ag se
lp joint stock
vn ci sga tmcp r&d sg&a net operating gross income revenue revenues profit total assets
cash flow equity liabilities stockholders stockholders' expenses expense margin earnings
technology banks insurance financial services real estate telecommunications oil gas
utilities basic materials industrials consumer goods health care
tập đoàn thương mại đầu tư cổ phần ngân hàng dịch vụ sản xuất kinh doanh xuất nhập khẩu
""".split())


def _unknown_names(text: str, lexicon: Dict[str, List["re.Pattern[str]"]],
                   user_names: Set[str]) -> bool:
    """text có chứa TÊN RIÊNG mà từ điển không nhận ra không ("Vinamilk", "FPT Retail")?

    Có thì có thể đó là chủ thật của con số được gọi bằng tên lạ, nên không đủ căn cứ để
    nói "số này gán nhầm doanh nghiệp". Rộng tay: mọi từ viết hoa không thông dụng đều bị
    coi là tên lạ — đoán thừa chỉ làm bỏ lọt một ca, đoán thiếu thì sinh báo nhầm.
    """
    known = [(s, e) for s, e, _t in _entity_mentions(text, lexicon)]
    for m in re.finditer(r"[\w&'-]+", text):
        word = m.group()
        if any(s <= m.start() < e for s, e in known):
            continue
        low = word.lower()
        if low in user_names:
            return True
        # Từ có chữ số (FY2024, VN30, Q4) là nhãn kỳ / chỉ số, không phải tên doanh nghiệp.
        if any(ch.isdigit() for ch in word):
            continue
        if word[0].isupper() and low not in _COMMON_CAPS and len(word) >= 2:
            return True
    return False


def _claim_context(text: str, start: int, end: int, cells: List[_Cell],
                   lexicon: Optional[Dict[str, List["re.Pattern[str]"]]] = None,
                   numbers: Optional[List[Tuple[int, float]]] = None,
                   ) -> Tuple[Set[int], Set[str], Set[str], str]:
    """Năm, chỉ tiêu và doanh nghiệp mà câu trả lời gắn cho con số ở [start:end].

    Mệnh đề trước, cả câu sau: "Doanh thu năm 2024 đạt X, lợi nhuận sau thuế đạt Y" thì
    X là doanh thu, Y là lợi nhuận — xét cả câu thì cả hai đều thành "doanh thu hoặc lợi
    nhuận" và mất khả năng bắt nhầm chỉ tiêu. Nhưng "Năm 2024, doanh thu đạt X" thì năm
    nằm ở mệnh đề khác, nên mệnh đề không nêu gì thì lùi ra cả câu.
    """
    cell = _cell_at(cells, start)
    if cell is not None:
        # Năm lấy từ tiêu đề cột và TOÀN HÀNG trừ chính ô này — cột năm không nhất thiết
        # là cột đầu ("| NVIDIA | 2026 | 215,94 |"). Chỉ tiêu thì chỉ lấy từ tiêu đề cột và
        # ô đầu hàng: các ô khác trong hàng là số của chỉ tiêu KHÁC.
        row_rest = cell.row_text[: cell.start - cell.row_start] + " " + \
            cell.row_text[cell.end - cell.row_start:]
        years = _years_in(f"{cell.header} {row_rest}")
        metrics = _metrics_in(f"{cell.header} {cell.row_head}")
        # Doanh nghiệp: ô đầu hàng ("| Apple | 391,04 |") hoặc tiêu đề cột
        # ("| Chỉ tiêu | Apple | Microsoft |").
        entity_text = f"{cell.header} {cell.row_head}"
        entities = _entities_in(entity_text, lexicon) if lexicon else set()
    else:
        low, high = _sentence_bounds(text, start)
        c_low, c_high = _clause_bounds(text, start, low, high)
        clause = text[c_low:start] + " " + text[end:c_high]
        sentence = text[low:start] + " " + text[end:high]
        # Năm đọc trên bản ĐÃ CHE trích dẫn — xem `_mask_citations`.
        masked = _mask_citations(text)
        years = (_years_in(masked[c_low:start] + " " + masked[end:c_high])
                 or _years_in(masked[low:start] + " " + masked[end:high]))
        metrics = _metrics_in(clause) or _metrics_in(sentence)
        entities, entity_text = set(), ""
        if lexicon:
            bound = _bound_entity(text, start, c_low, c_high, lexicon, numbers or [])
            if bound:
                entities, entity_text = {bound}, text[c_low:c_high]
            elif _entities_in(clause, lexicon):
                entities, entity_text = _entities_in(clause, lexicon), clause
            else:
                entities, entity_text = _entities_in(sentence, lexicon), sentence
    # Dòng không tự nêu năm / chỉ tiêu / doanh nghiệp thì thừa hưởng từ tiêu đề.
    if not years or not metrics or not entities:
        up_years, up_metrics, up_entities = _inherited(text, start, lexicon)
        years = years or up_years
        metrics = metrics or up_metrics
        if not entities and up_entities:
            entities = up_entities
            entity_text = _heading_text(text, start)
    if cell is None:
        sentence = text[low:start] + " " + text[end:high]
        if years and _RELATIVE_YEAR.search(sentence):
            years |= {y - 1 for y in years}
    # Khoảng năm ("2021–2025", "từ 2021 đến 2025"): mọi năm ở giữa đều hợp lệ.
    if len(years) >= 2:
        years |= set(range(min(years), max(years) + 1))
    return years, metrics, entities, entity_text


def _heading_text(text: str, pos: int) -> str:
    """Đoạn từ tiêu đề gần nhất tới hết dòng chứa `pos` — nơi để soi tên lạ khi doanh
    nghiệp được thừa hưởng từ tiêu đề. Lấy rộng (cả các mục anh em phía trên) là cố ý:
    soi rộng chỉ làm bộ kiểm dè dặt hơn, không bao giờ làm nó báo nhầm."""
    line_end = text.find("\n", pos)
    line_end = len(text) if line_end == -1 else line_end
    line_start = text.rfind("\n", 0, pos) + 1
    cursor = line_start
    for prev in reversed(text[:line_start].split("\n")[:-1] if line_start else []):
        cursor -= len(prev) + 1
        if prev.strip() and not prev.lstrip().startswith("|") \
                and (_is_heading(prev) or not _LIST_ITEM.match(prev)):
            break
    return text[max(cursor, 0):line_end]


def _compatible(fact: Fact, years: Set[int], metrics: Set[str],
                entities: Set[str] = frozenset(), mentioned: Set[str] = frozenset(),
                unknown_nearby: bool = True) -> bool:
    """Giá trị nguồn này có thể là cái câu trả lời đang nói tới không.

    Thiếu thông tin ở bất kỳ phía nào thì phía đó không ràng buộc — chỉ loại khi CẢ HAI
    phía cùng nói rõ và mâu thuẫn.

    Riêng doanh nghiệp: câu nói rõ chủ thể mà chủ thể đó không sở hữu con số thì là gán
    nhầm — TRỪ KHI chủ thật có thể đang được gọi bằng một tên lạ ngay đó. Hai trường hợp
    đủ căn cứ để loại trừ khả năng ấy:
      · chủ thật được nhắc ĐÂU ĐÓ trong câu trả lời bằng tên nhận ra được (`mentioned`)
        — tức mô hình biết gọi nó đúng tên mà ở đây lại gọi tên khác;
      · chỗ đó KHÔNG có tên riêng lạ nào (`unknown_nearby` = False) — tức không có chỗ
        nào để chủ thật ẩn sau một tên mà từ điển không biết.
    Bản trước chỉ có điều kiện đầu, nên số của một doanh nghiệp trong nhóm so sánh mà câu
    trả lời không nhắc tới thì lọt hết (24% ca đột biến trên câu trả lời thật).
    """
    year_ok = not years or fact.year is None or fact.year in years
    metric_ok = not metrics or fact.metric is None or fact.metric in metrics
    entity_ok = (not entities or fact.entity is None or fact.entity in entities
                 or (fact.entity not in mentioned and unknown_nearby))
    return year_ok and metric_ok and entity_ok


def _describe(fact: Fact) -> str:
    label = METRIC_LABELS.get(fact.metric or "", fact.metric or "một chỉ tiêu khác")
    who = f" của {fact.entity}" if fact.entity else ""
    return f"{label}{who} năm {fact.year}" if fact.year else f"{label}{who}"


def check_answer(answer: str, observations: Any, question: str = "") -> Dict[str, Any]:
    """Đối chiếu câu trả lời với nguồn.

    Trả về {"ok", "checked", "unverified": [{"text", "readings", "reason", ...}]}, trong
    đó `reason` là:
        not_in_source     không giá trị nguồn nào khớp độ lớn
        context_mismatch  có giá trị khớp độ lớn nhưng của NĂM / CHỈ TIÊU / DOANH NGHIỆP
                          khác với câu trả lời nói — kèm `actually` cho biết nó thật ra là gì
        sign_mismatch     khớp cả độ lớn lẫn ngữ cảnh, nhưng lãi/lỗ bị đảo
        percent_not_in_source
    """
    answer = answer or ""
    facts = source_facts(observations)
    facts += [Fact(abs(v), 0, None, None) for v, _t in numbers_in(question)]

    def matching(magnitude: float, unit: float = 0.0) -> List[Fact]:
        """Giá trị nguồn khớp `magnitude`, với sai số = max(1%, NỬA đơn vị chữ số cuối).

        ⚠️ Nửa đơn vị là phần làm tròn mà chính con số tự khai. Đo thật trên bộ câu khó:
        lợi nhuận Intel -267 triệu USD được viết "-0,27 tỷ USD" — đúng quy ước làm tròn
        hai chữ số mà lời nhắc yêu cầu, nhưng lệch 1,1%, vượt sai số 1% — và bị báo là
        số không có nguồn, buộc viết lại một câu trả lời đúng. Viết "0,27 tỷ" chỉ khẳng
        định chính xác tới ±0,005 tỷ, nên −267 triệu là khớp.
        """
        return [f for f in facts
                if abs(magnitude - f.magnitude)
                <= max(TOLERANCE * max(f.magnitude, 1.0), 0.5 * unit)]

    def signs_of(magnitude: float) -> Optional[Set[int]]:
        """Dấu của mọi giá trị nguồn khớp độ lớn này. None nghĩa là không khớp gì."""
        found = {f.sign for f in matching(magnitude)}
        return found or None

    cells = _table_cells(answer)
    lexicon = _lexicon(observations)
    # Doanh nghiệp được nhắc ở BẤT KỲ đâu trong câu trả lời bằng tên nhận ra được — chỉ
    # những doanh nghiệp này mới đủ căn cứ để nói "con số này gán nhầm chủ thể".
    mentioned = _entities_in(answer, lexicon)

    # Gom theo TỪNG LẦN XUẤT HIỆN chứ không theo chuỗi: cùng một con số có thể xuất hiện
    # hai chỗ, một chỗ nói lãi một chỗ nói lỗ, một chỗ nói 2024 một chỗ nói 2023.
    occurrences: Dict[Tuple[str, int], Dict[str, Any]] = {}
    small: Dict[Tuple[str, int], List[Fact]] = {}
    for value, token, start, end in _scan(answer):
        # ⚠️ PHẦN TRĂM ĐÃ CÓ NHÁNH RIÊNG — nhánh này phải tránh ra.
        #
        # `_readings` cố ý trả về MỌI cách hiểu một chuỗi số, nên "96,62985909861554%"
        # cho cả 96,63 lẫn 9.662.985.909.861.554 (coi dấu phẩy là ngăn nghìn). Cách hiểu
        # thứ hai vượt ngưỡng một triệu nên rơi vào nhánh này, không khớp gì trong nguồn,
        # và bị báo là số bịa — trong khi 96,63% có sẵn trong dữ liệu.
        if _PERCENT_AFTER.match(answer[end: end + 12]):
            continue
        # Ô bảng không ghi bậc độ lớn thì THÊM một cách đọc nhân bậc ở tiêu đề cột — xem
        # `_table_cells`. THÊM chứ không THAY: trong cột "Doanh thu (tỷ USD)" mô hình vẫn
        # hay viết cả số đầy đủ "215,94 (215.938.000.000 USD)". Thay thì con số đầy đủ
        # bị nhân thêm một tỷ lần và bị báo là bịa — đo được khi rà lại bản đầu.
        multiplier = _scale_after(answer, end) or 1.0
        candidates = [(value, _unit_of(token, value, multiplier))]
        cell = _cell_at(cells, start)
        if (cell is not None and not cell.is_header and cell.scale
                and _scale_after(answer, end) is None and not _YEARLIKE.fullmatch(token)):
            candidates.append((value * cell.scale, _unit_of(token, value, 1.0) * cell.scale))
        has_unit = bool(_MONEY_AFTER.match(answer[end: end + 14]))
        floor = MIN_MAGNITUDE_WITH_UNIT if has_unit else MIN_MAGNITUDE
        for reading, unit in candidates:
            if abs(reading) < floor:
                # ⚠️ Cách đọc NHỎ HƠN ngưỡng vẫn có thể là cách đọc ĐÚNG: "EPS 7,17 USD"
                # cho {717; 7,17}, chỉ 717 vượt ngưỡng nên chỉ nó được đem so, không khớp,
                # và một EPS đúng bị báo là bịa (lỗi có từ bản đầu, bắt được khi chạy thật
                # với Amazon). Nên cách đọc nhỏ vẫn được tính là căn cứ — nhưng CHỈ khi khớp
                # một giá trị EPS có cấu trúc. Cho khớp với mọi số nhỏ trong nguồn (tỷ lệ,
                # phần trăm, số năm…) thì một khoản cổ tức bịa sẽ luôn "trùng" thứ gì đó.
                small.setdefault((token, start), []).extend(
                    f for f in matching(abs(reading)) if f.metric == "eps_diluted")
                continue
            occ = occurrences.setdefault(
                (token, start), {"start": start, "end": end, "readings": set(), "facts": [],
                                 "tight": [], "magnitude": abs(reading)}
            )
            occ["readings"].add(reading)
            loose = matching(abs(reading), unit)
            occ["facts"].extend(loose)
            # ⚠️ KHỚP THEO ĐÚNG ĐỘ CHÍNH XÁC CỦA CON SỐ ĐƯỢC VIẾT. Sai số 1% đủ để chấp nhận
            # một con số làm tròn, nhưng quá rộng để phân biệt hai giá trị nguồn gần nhau:
            # doanh thu 2024 của Walmart (642,64 tỷ) và Amazon (637,96 tỷ) chênh 0,73%, nên
            # tráo cho nhau thì cả hai vẫn "khớp". Viết "637,96 tỷ" là đã nói chính xác tới
            # 0,01 tỷ — chỉ Amazon khớp ở độ chính xác đó. Giá trị khớp CHẶT được ưu tiên khi
            # xét năm / chỉ tiêu / doanh nghiệp; không có thì lùi về sai số 1% như cũ, nên
            # cách này không thể sinh thêm báo động "không có nguồn" nào.
            tight = [f for f in loose
                     if abs(abs(reading) - f.magnitude) <= unit + 1e-9 * f.magnitude]
            if tight:
                occ["tight"].extend(tight)
                occ["magnitude"] = abs(reading)
    for key, facts_small in small.items():
        if key in occurrences:
            occurrences[key]["facts"].extend(facts_small)

    # ⚠️ CHỦ THỂ MẶC ĐỊNH. Câu trả lời về MỘT doanh nghiệp hay viết "**Số liệu năm 2025:**
    # * Doanh thu: X" — tên doanh nghiệp chỉ nằm ở đoạn mở đầu, không ở tiêu đề hay câu
    # chứa số. Không có chủ thể mặc định thì mọi con số như vậy đều "không rõ doanh nghiệp"
    # và số của một doanh nghiệp khác trong nhóm so sánh lọt qua (13% ca đột biến thật).
    # Chỉ dùng khi câu trả lời nhắc ĐÚNG MỘT doanh nghiệp, và nhắc TRƯỚC con số; câu chứa
    # số mà có từ ám chỉ doanh nghiệp khác ("doanh nghiệp đứng thứ hai có doanh thu X") thì
    # không áp — đó là câu nói đúng về một doanh nghiệp không nêu tên.
    primary: Optional[Tuple[str, int]] = None
    if len(mentioned) == 1:
        first = _entity_mentions(answer, lexicon)
        if first:
            primary = (next(iter(mentioned)), first[0][1])

    # Con số của từng lần xuất hiện, theo vị trí — để gắn số với doanh nghiệp trong câu
    # "A và B lần lượt đạt X và Y" (xem `_bound_entity`).
    numbers = [(occ["start"], occ["magnitude"]) for occ in occurrences.values()]
    # Tên riêng người dùng đã gõ trong câu hỏi mà từ điển không nhận ra: nếu chúng xuất
    # hiện ngay chỗ đang xét thì chủ thật có thể đang được gọi bằng tên đó.
    user_names = {
        m.group().lower() for m in re.finditer(r"[\w&'-]+", question or "")
        if m.group()[0].isupper() and m.group().lower() not in _COMMON_CAPS
        and not _entities_in(m.group(), lexicon)
    }

    # --- Phần trăm ---
    #
    # Một phần trăm được coi là có căn cứ nếu: (a) nó CÓ trong dữ liệu nguồn, hoặc (b) nó
    # suy ra được từ những con số nằm ngay trong cùng câu — tức là câu trả lời đã bày sẵn
    # phép tính cho người đọc kiểm lại. Ngoài hai trường hợp đó thì nó là con số do mô
    # hình tự nghĩ ra, đúng thứ mà cả hệ thống này được dựng lên để chặn.
    percent_problems: Dict[str, Dict[str, Any]] = {}
    checked_percent = 0
    for match in _TOKEN.finditer(answer):
        if not _PERCENT_AFTER.match(answer[match.end(): match.end() + 12]):
            continue
        readings = {v for v in _readings(match.group()) if 0 < v <= 1000}
        if not readings:
            continue
        checked_percent += 1
        if any(signs_of(v) is not None for v in readings):
            continue

        low, high = _sentence_bounds(answer, match.start())
        # Lấy tối đa _PERCENT_POOL con số GẦN phần trăm nhất. Bản trước sắp xếp với khóa
        # hằng số (`key=lambda v: 0`) nên thực ra lấy 4 số ĐẦU câu, không phải 4 số gần
        # nhất như chú thích nói.
        near = sorted(
            (abs(st - match.start()), abs(v)) for v, _t, st, _e in _scan(answer)
            if low <= st < high and st != match.start() and abs(v) >= MIN_MAGNITUDE
            and signs_of(abs(v)) is not None
        )
        pool: List[float] = []
        for _dist, v in near:
            if v not in pool:
                pool.append(v)
            if len(pool) == _PERCENT_POOL:
                break
        derived = any(
            b and (abs(100 * a / b - pct) <= PERCENT_TOLERANCE
                   or abs(100 * (a - b) / b - pct) <= PERCENT_TOLERANCE)
            for pct in readings
            for a in pool for b in pool if a != b
        )
        if derived:
            continue
        token = match.group() + "%"
        percent_problems.setdefault(
            token, {"text": token, "readings": set(), "reason": "percent_not_in_source"}
        )["readings"] |= readings

    problems: Dict[str, Dict[str, Any]] = {}
    for (token, _start), occ in occurrences.items():
        extra: Dict[str, Any] = {}
        if not occ["facts"]:
            reason = "not_in_source"
        else:
            years, metrics, entities, entity_text = _claim_context(
                answer, occ["start"], occ["end"], cells, lexicon, numbers)
            if not entities and primary and occ["start"] > primary[1]:
                low, high = _sentence_bounds(answer, occ["start"])
                if not _OTHER_COMPANY_HINT.search(answer[low:high]):
                    entities, entity_text = {primary[0]}, answer[:occ["start"]]
            pool = occ["tight"] or occ["facts"]
            unknown_nearby = _unknown_names(entity_text, lexicon, user_names) \
                if entities else True
            fitting = [f for f in pool
                       if _compatible(f, years, metrics, entities, mentioned, unknown_nearby)]
            if not fitting:
                reason = "context_mismatch"
                seen: List[str] = []
                for f in pool:
                    d = _describe(f)
                    if d not in seen:
                        seen.append(d)
                extra = {"actually": seen[:3],
                         "claimed": {"years": sorted(years), "metrics": sorted(metrics),
                                     "entities": sorted(entities)}}
            else:
                signs = {f.sign for f in fitting}
                if 0 in signs:
                    continue  # có nguồn không rõ dấu khớp -> không đủ căn cứ để nói sai dấu
                said = -1 if _is_negative(answer, occ["start"], occ["end"]) else 1
                if said in signs:
                    continue
                reason = "sign_mismatch"
        item = problems.setdefault(token, {"text": token, "readings": set(), "reason": reason})
        item.update(extra)
        item["readings"] |= occ["readings"]

    problems.update(percent_problems)
    return {
        "ok": not problems,
        "checked": len({token for token, _start in occurrences}) + checked_percent,
        "unverified": [
            {**item, "readings": sorted(item["readings"])} for item in problems.values()
        ],
    }


def retry_instruction(result: Dict[str, Any]) -> str:
    """Lời nhắc gửi lại cho mô hình khi lần viết đầu có số không đối chiếu được."""
    def texts(*reasons: str) -> List[str]:
        return [i["text"] for i in result["unverified"] if i["reason"] in reasons]

    missing = texts("not_in_source", "percent_not_in_source")
    flipped = texts("sign_mismatch")
    # Ca gán nhầm phải nói rõ con số ĐÓ thật ra là gì — chỉ nói "sai" thì mô hình không
    # biết mình nhầm năm hay nhầm chỉ tiêu, và lần viết lại hay nhầm theo cách khác.
    misplaced = [f"{i['text']} (trong dữ liệu đây là {' / '.join(i.get('actually', []))})"
                 for i in result["unverified"] if i["reason"] == "context_mismatch"]
    lines = []
    if missing:
        lines.append("Các số sau KHÔNG có trong dữ liệu công cụ trả về: "
                     + ", ".join(missing[:8]) + ".")
    if misplaced:
        lines.append("Các số sau CÓ trong dữ liệu nhưng bị GẮN NHẦM năm, chỉ tiêu hoặc doanh nghiệp: "
                     + "; ".join(misplaced[:8]) + ". Mỗi con số phải đi với đúng năm "
                     "(`fiscal_year`), đúng chỉ tiêu và đúng doanh nghiệp (`ticker`) của dòng dữ liệu "
                     "chứa nó.")
    if flipped:
        lines.append("Các số sau bị SAI DẤU so với dữ liệu (lãi viết thành lỗ hoặc ngược "
                     "lại — số âm trong dữ liệu nghĩa là lỗ): " + ", ".join(flipped[:8]) + ".")
    lines.append(
        "Viết lại câu trả lời và CHỈ dùng những con số có thật trong dữ liệu ở trên, đúng "
        "cả dấu, đúng năm, đúng chỉ tiêu, đúng doanh nghiệp. Không thêm doanh nghiệp nào ngoài danh sách công "
        "cụ đã trả về. Không suy ra, không nhớ lại, không làm tròn sang bậc độ lớn khác."
    )
    return "\n".join(lines)


def warning_block(result: Dict[str, Any]) -> str:
    """Đoạn cảnh báo gắn vào cuối câu trả lời khi có số không đối chiếu được.

    Cố ý KHÔNG tự sửa hay xóa con số. Không biết phải thay bằng giá trị nào — mô hình có
    thể đã chép sai, có thể đã bịa hẳn một dòng mới, hai ca cần cách xử lý khác nhau.
    Nói thật với người đọc là việc luôn đúng; đoán hộ thì không.
    """
    def listing(*reasons: str) -> str:
        texts = []
        for i in result["unverified"]:
            if i["reason"] not in reasons:
                continue
            note = f" (thật ra là {' / '.join(i['actually'])})" if i.get("actually") else ""
            texts.append(f"`{i['text']}`{note}")
        more = len(texts) - 8
        return ", ".join(texts[:8]) + (f" và {more} số nữa" if more > 0 else "")

    parts = []
    # Phần trăm không có nguồn cũng thuộc nhóm này. Bản trước đếm chúng vào tiêu đề cảnh
    # báo nhưng không liệt kê ở đâu cả, nên người đọc thấy "3 con số" mà chỉ tìm được 2.
    missing = listing("not_in_source", "percent_not_in_source")
    misplaced = listing("context_mismatch")
    flipped = listing("sign_mismatch")
    if missing:
        parts.append(f"Không có trong dữ liệu mà công cụ tra được: {missing}")
    if misplaced:
        parts.append(f"Có trong dữ liệu nhưng gắn nhầm năm, chỉ tiêu hoặc doanh nghiệp: {misplaced}")
    if flipped:
        parts.append(f"Sai dấu so với dữ liệu gốc (lãi/lỗ bị đảo): {flipped}")

    return (
        "\n\n---\n"
        f"⚠️ **Cảnh báo tự động — {len(result['unverified'])} con số chưa đối chiếu được.**\n\n"
        + "\n\n".join(parts)
        + "\n\nChúng có thể do mô hình chép sai hoặc tự thêm vào. **Đừng dùng chúng.** "
        "Những con số còn lại đã được đối chiếu khớp với nguồn."
    )
