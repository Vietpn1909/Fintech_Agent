"""Đọc con số trong câu trả lời: bậc độ lớn (tỷ, triệu…), dấu âm, phần trăm, ranh giới câu.

Một phần của lớp đối chiếu số, tách ra từ verify.py. verify.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import re
from typing import Iterator, List, Optional, Set, Tuple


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
