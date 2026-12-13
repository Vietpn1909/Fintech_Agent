"""Ngữ cảnh của một con số trong câu trả lời: năm, chỉ tiêu, ô bảng, đơn vị, trích dẫn nguồn.

Một phần của lớp đối chiếu số, tách ra từ verify.py. verify.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import List, NamedTuple, Optional, Set, Tuple

from src.agent.verify_numbers import TOLERANCE, _SCALES, _scale_after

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
