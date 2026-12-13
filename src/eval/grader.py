"""Bộ chấm xác định — dò số trong câu trả lời, không dùng LLM.

VÌ SAO CẦN THƯỚC ĐO NÀY BÊN CẠNH RAGAS

RAGAS chấm bằng cách nhờ một LLM làm giám khảo. Trong dự án này, giám khảo sẽ là chính
model local đang chạy — tức là dùng công cụ đang cần đánh giá để tự đánh giá mình. Đó
là lỗi phương pháp luận, và là câu hỏi đầu tiên hội đồng chấm sẽ hỏi.

Thước đo ở đây không có vấn đề đó: câu hỏi "doanh thu NVIDIA FY2026 là bao nhiêu" có
đúng một đáp án, lấy từ số doanh nghiệp khai với SEC. Chấm bằng cách dò xem con số đó
có xuất hiện trong câu trả lời hay không. Xác định, lặp lại được, không tranh cãi.

KHÓ KHĂN THỰC TẾ: MỘT CON SỐ CÓ RẤT NHIỀU CÁCH VIẾT

    215.938.000.000 USD        (đầy đủ, quy ước Việt Nam)
    215,938,000,000 USD        (đầy đủ, quy ước Anh-Mỹ)
    215,94 tỷ USD              (rút gọn, dấu phẩy thập phân)
    215.94 billion             (rút gọn, tiếng Anh)
    khoảng 216 tỷ USD          (làm tròn)
    215,9 tỷ                   (không ghi đơn vị tiền)

Bộ dò phải nhận ra tất cả, nếu không nó sẽ chấm trượt những câu trả lời ĐÚNG và cho ra
điểm số bi quan sai lệch — còn tệ hơn không đo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

# Từ chỉ bậc độ lớn -> hệ số nhân.
# Có cả biến thể KHÔNG DẤU, vì model chạy local thỉnh thoảng trả lời thiếu dấu tiếng
# Việt ("215,94 ty USD"). Bỏ sót biến thể này sẽ khiến bộ chấm đánh trượt những câu trả
# lời đúng, tạo ra điểm số bi quan sai lệch — còn tệ hơn là không đo.
SCALE_WORDS = {
    "nghìn tỷ": 1e12, "ngàn tỷ": 1e12, "nghin ty": 1e12, "ngan ty": 1e12, "trillion": 1e12,
    "tỷ": 1e9, "tỉ": 1e9, "ty": 1e9, "ti": 1e9, "billion": 1e9, "bn": 1e9,
    "triệu": 1e6, "trieu": 1e6, "million": 1e6, "mn": 1e6,
    "nghìn": 1e3, "ngàn": 1e3, "nghin": 1e3, "ngan": 1e3, "thousand": 1e3,
}

# Một số, có thể kèm dấu ngăn nhóm và phần thập phân, rồi (tùy chọn) một từ chỉ bậc.
# Thứ tự trong nhóm chọn phải để cụm DÀI trước cụm ngắn, nếu không "nghìn tỷ" sẽ bị
# khớp thành "nghìn" và con số bị chia sai một tỷ lần.
_SCALE_ALTERNATION = "|".join(
    re.escape(w) for w in sorted(SCALE_WORDS, key=len, reverse=True)
)
# Dấu âm là BẮT BUỘC phải nhận. Lỗ hổng này đã đánh trượt 2 câu trả lời HOÀN TOÀN ĐÚNG
# trong bộ đánh giá: Intel lỗ -2,21 tỷ USD năm 2025, agent trả lời đúng y nguyên, nhưng
# bộ chấm bỏ qua dấu trừ, không khớp được, rồi bắt nhầm số "2025" (năm) làm ứng viên.
# Doanh nghiệp thua lỗ là chuyện rất thường — bỏ sót dấu âm là bỏ sót cả một nhóm dữ liệu.
_NUMBER_RE = re.compile(
    r"(?<![\w.,])"
    r"(-|−|\()?\s*"
    r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    # Cho phép dấu đóng ngoặc giữa con số và từ chỉ bậc. Kế toán viết số âm theo lối
    # "(2,21) tỷ USD"; thiếu chỗ này thì bắt được "2,21" nhưng mất chữ "tỷ", và giá trị
    # bị đọc thành 2,21 thay vì 2,21 tỷ — sai một tỷ lần mà vẫn trông như đọc được số.
    r"\)?\s*"
    rf"(?:({_SCALE_ALTERNATION})(?![\wàáâãèéêìíòóôõùúýăđĩũơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]))?",
    re.IGNORECASE,
)


def _parse_number(raw: str) -> Optional[float]:
    """Đọc một chuỗi số viết theo quy ước Việt Nam hoặc Anh-Mỹ.

    Chỗ khó là phân biệt dấu ngăn nhóm với dấu thập phân, vì hai quy ước dùng ngược nhau:
    "1.234" là một nghìn hai trăm ba tư theo quy ước Việt Nam, nhưng là một phẩy hai ba
    bốn theo quy ước Anh-Mỹ. Quy tắc suy luận:

      - Có cả "." và ","  -> dấu xuất hiện SAU cùng là dấu thập phân.
      - Chỉ có một loại dấu, và các nhóm sau nó đều đúng 3 chữ số -> đó là dấu ngăn nhóm.
      - Còn lại -> dấu thập phân.
    """
    text = raw.strip()
    has_dot, has_comma = "." in text, "," in text

    if has_dot and has_comma:
        decimal_sep = "." if text.rfind(".") > text.rfind(",") else ","
        group_sep = "," if decimal_sep == "." else "."
        text = text.replace(group_sep, "").replace(decimal_sep, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = text.split(sep)
        # Mọi nhóm sau dấu đầu tiên đều đúng 3 chữ số -> dấu ngăn nhóm.
        # NGOẠI TRỪ khi phần nguyên có số 0 đứng đầu: "0,216" chắc chắn là không phẩy hai
        # một sáu, vì không ai viết số 216 thành "0,216". Thiếu điều kiện này thì
        # "0,216 nghìn tỷ" bị đọc thành 216 nghìn tỷ — sai một nghìn lần.
        leading_zero = len(parts[0]) > 1 and parts[0].startswith("0") or parts[0] == "0"
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]) and not leading_zero:
            text = text.replace(sep, "")
        else:
            text = text.replace(sep, ".")

    try:
        return float(text)
    except ValueError:
        return None


def _ambiguous_alternative(raw: str) -> Optional[float]:
    """Cách đọc THỨ HAI của một chuỗi số thực sự nhập nhằng.

    Gặp thật khi chạy agent lần đầu: model trả lời "215,938 tỷ USD".

    Theo quy ước Việt Nam, dấu phẩy là dấu thập phân, nên đây là 215,938 tỷ — hoàn toàn
    đúng. Nhưng luật "nhóm sau dấu có đúng 3 chữ số thì đó là dấu ngăn nghìn" lại đọc
    thành 215938 tỷ, tức sai 1000 lần, và bộ chấm sẽ đánh TRƯỢT một câu trả lời ĐÚNG.

    Chuỗi như "215,938" là nhập nhằng thật, không có cách nào phân định chắc chắn chỉ từ
    bản thân nó. Nên thay vì đoán, ta trả về CẢ HAI cách đọc làm ứng viên. Điều này chỉ
    ảnh hưởng tới việc câu trả lời đúng có được ghi nhận hay không — một con số sai vẫn
    trượt, vì sai số cho phép chỉ 1% và hai cách đọc lệch nhau 1000 lần.
    """
    text = raw.strip()
    if text.count(".") + text.count(",") != 1:
        return None  # không có dấu, hoặc nhiều dấu -> không nhập nhằng

    sep = "." if "." in text else ","
    parts = text.split(sep)
    if len(parts) != 2 or len(parts[1]) != 3:
        return None  # nhóm sau không đúng 3 chữ số -> không nhập nhằng

    try:
        as_group = float(text.replace(sep, ""))       # 215,938 -> 215938
        as_decimal = float(text.replace(sep, "."))    # 215,938 -> 215.938
    except ValueError:
        return None
    return as_decimal if as_group != as_decimal else None


def extract_values(answer: str) -> List[float]:
    """Trích mọi con số trong câu trả lời, đã quy đổi về đơn vị gốc (USD).

    Với chuỗi nhập nhằng, trả về cả hai cách đọc (xem _ambiguous_alternative).
    """
    values: List[float] = []
    for match in _NUMBER_RE.finditer(answer or ""):
        # Nhóm 1 = dấu âm, nhóm 2 = con số, nhóm 3 = từ chỉ bậc.
        # Thêm nhóm dấu vào đầu regex làm LỆCH toàn bộ chỉ số nhóm phía sau — đúng loại
        # lỗi lặng lẽ: số vẫn đọc được, chỉ là đọc nhầm từ chỉ bậc thành con số.
        sign_token, raw, scale_word = match.group(1), match.group(2), (match.group(3) or "").lower()
        number = _parse_number(raw)
        if number is None:
            continue

        scale = SCALE_WORDS.get(scale_word, 1.0)

        # Dấu trừ tường minh: chắc chắn là số âm.
        # Dấu ngoặc mở: NHẬP NHẰNG, phải nhận cả hai khả năng.
        #
        # Kế toán viết số âm là "(2,21) tỷ", nhưng người ta cũng viết ngoặc để chú thích:
        # "2.894.307,70 tỷ TWD (2.894.307.700.000 TWD)". Coi mọi dấu "(" là số âm đã đánh
        # trượt một câu trả lời HOÀN TOÀN ĐÚNG trong bộ đánh giá — con số trong ngoặc bị
        # lật dấu thành âm rồi lệch 200% so với đáp án.
        #
        # Không phân định được từ bản thân chuỗi, nên trả về cả hai dấu làm ứng viên. An
        # toàn vì sai số cho phép chỉ 1%, mà một số và số đối của nó luôn lệch nhau 200%.
        if sign_token in ("-", "−"):
            signs = (-1.0,)
        elif sign_token == "(":
            signs = (1.0, -1.0)
        else:
            signs = (1.0,)

        alternative = _ambiguous_alternative(raw)
        for sign in signs:
            values.append(sign * number * scale)
            if alternative is not None:
                values.append(sign * alternative * scale)
    return values


@dataclass
class GradeResult:
    correct: bool
    matched_value: Optional[float]
    expected: float
    relative_error: Optional[float]
    entities_found: List[str]
    entities_missing: List[str]
    n_numbers_in_answer: int


def grade_numeric(
    answer: str,
    expected: float,
    expected_entities: Optional[List[str]] = None,
    tolerance: float = 0.01,
) -> GradeResult:
    """Chấm một câu hỏi tra số.

    `tolerance` mặc định 1%: đủ rộng để chấp nhận câu trả lời làm tròn hợp lý
    ("khoảng 216 tỷ" so với 215,938 tỷ lệch 0,03%), nhưng đủ chặt để bắt được sai số
    thật sự — nhầm năm hay nhầm công ty luôn lệch xa hơn 1% rất nhiều.
    """
    values = extract_values(answer)
    best_value, best_error = None, None

    for v in values:
        if expected == 0:
            error = abs(v)
        else:
            error = abs(v - expected) / abs(expected)
        if best_error is None or error < best_error:
            best_value, best_error = v, error

    entities = expected_entities or []
    upper = (answer or "").upper()
    found = [e for e in entities if e.upper() in upper]

    return GradeResult(
        correct=best_error is not None and best_error <= tolerance,
        matched_value=best_value,
        expected=expected,
        relative_error=best_error,
        entities_found=found,
        entities_missing=[e for e in entities if e not in found],
        n_numbers_in_answer=len(values),
    )


# ---------------------------------------------------------------- chấm CHẶT
#
# ⚠️ `grade_numeric` CHỈ HỎI "CON SỐ KỲ VỌNG CÓ XUẤT HIỆN Ở ĐÂU ĐÓ KHÔNG". Thử bốn câu
# trả lời SAI, cả bốn đều được chấm ĐẠT:
#
#     gán nhầm năm      "Doanh thu Apple năm 2023 là 391,04 tỷ, năm 2024 là 383,29 tỷ"
#     gán nhầm chỉ tiêu "Lợi nhuận gộp của Apple năm 2024 là 391,04 tỷ"
#     đoán nhiều số     "khoảng 380 tỷ, 385 tỷ, 391,04 tỷ hoặc 400 tỷ"
#     nói ngược         "Doanh thu Apple năm 2024 KHÔNG phải 391,04 tỷ"
#
# Đúng loại lỗi mà lớp đối chiếu số (src/agent/verify.py) được sửa để bắt — nhưng bộ chấm
# thì chưa, nên con số "60/60" và cả điểm của C1/C2 trong thực nghiệm đối chứng đều được
# chấm lỏng. Bộ chấm chặt dùng LẠI phần gắn ngữ cảnh của lớp đối chiếu: con số kỳ vọng phải
# đứng trong ngữ cảnh đúng năm, đúng chỉ tiêu, đúng doanh nghiệp; không bị phủ định; và
# không nằm trong một chuỗi phương án "X hoặc Y".
#
# Vẫn giữ nguyên tắc rộng tay: câu trả lời không nêu năm thì không bị phạt vì thiếu năm —
# chỉ bị phạt khi nó NÓI RÕ một năm / chỉ tiêu / doanh nghiệp KHÁC.

import re as _re

_NEGATED_BEFORE = _re.compile(
    r"(không phải|chứ không phải|không bằng|không đạt|không là|not|isn't|is not)\s*[*:\"'“”]*\s*$",
    _re.I)
_ALTERNATIVES = _re.compile(r"\bhoặc\b|\bhay\b|\bor\b", _re.I)


def grade_numeric_strict(answer: str, expected: float, meta: Optional[dict],
                         tolerance: float = 0.01) -> dict:
    """Chấm tra số CHẶT. Trả về {"correct", "reason"}.

    `meta` là meta của câu hỏi: {ticker, metric, fiscal_year} cho câu tra số, hoặc
    {metric, year, ranking} cho câu so sánh. Không có năm / chỉ tiêu thì không chấm chặt
    được — trả về `applicable: False` để bên gọi biết, không tự coi là đúng hay sai.
    """
    from src.agent import verify as V

    meta = meta or {}
    metric = meta.get("metric")
    year = meta.get("fiscal_year") or meta.get("year")
    if not metric or not year:
        return {"correct": None, "reason": "không có năm/chỉ tiêu để chấm chặt",
                "applicable": False}

    if meta.get("ranking"):
        ranking = meta["ranking"]
        ticker = ranking[0]["ticker"]
        obs = [{"metric": metric, "rows": [
            {"ticker": r["ticker"], "company": r.get("company"), "fiscal_year": year,
             "value": r.get("value")} for r in ranking]}]
    else:
        ticker = meta.get("ticker")
        forms = meta.get("entity_forms") or []
        obs = [{"tool": "lookup_financials", "args": {"company": f},
                "result": {"ticker": ticker}} for f in forms] or [{"ticker": ticker}]
    truth = V.Fact(abs(float(expected)), 0, int(year), metric, (ticker or "").upper() or None)

    answer = answer or ""
    lexicon = V._lexicon(obs)
    mentioned = V._entities_in(answer, lexicon)
    cells = V._table_cells(answer)

    # Mọi lần xuất hiện của con số kỳ vọng (kể cả cách đọc nhân bậc ở tiêu đề cột bảng).
    # Sai số = max(1%, nửa đơn vị chữ số cuối được viết) — cùng luật với lớp đối chiếu số.
    hits, numbers = [], []
    readings_at: dict = {}
    for value, token, start, end in V._scan(answer):
        if V._PERCENT_AFTER.match(answer[end: end + 12]):
            continue
        multiplier = V._scale_after(answer, end) or 1.0
        readings = [(value, V._unit_of(token, value, multiplier))]
        cell = V._cell_at(cells, start)
        if cell is not None and not cell.is_header and cell.scale \
                and V._scale_after(answer, end) is None:
            readings.append((value * cell.scale, V._unit_of(token, value, 1.0) * cell.scale))
        for reading, unit in readings:
            readings_at.setdefault(start, []).append(abs(reading))
            if abs(reading) >= V.MIN_MAGNITUDE:
                numbers.append((start, abs(reading)))
            slack = max(tolerance * max(truth.magnitude, 1.0), 0.5 * unit)
            if abs(abs(reading) - truth.magnitude) <= slack:
                hits.append((start, end))
    if not hits:
        return {"correct": False, "reason": "không có con số kỳ vọng", "applicable": True}

    reasons = []
    for start, end in dict.fromkeys(hits):
        years, metrics, entities, _text = V._claim_context(answer, start, end, cells,
                                                           lexicon, numbers)
        if not V._compatible(truth, years, metrics, entities, mentioned, True):
            reasons.append(f"gán nhầm (câu nói năm {sorted(years)}, chỉ tiêu "
                           f"{sorted(metrics)}, doanh nghiệp {sorted(entities)})")
            continue
        if _NEGATED_BEFORE.search(answer[max(0, start - 30):start]):
            reasons.append("con số bị phủ định")
            continue
        low, high = V._sentence_bounds(answer, start)
        c_low, c_high = V._clause_bounds(answer, start, low, high)
        others = [n for n in numbers if c_low <= n[0] < c_high and n[0] != start
                  and abs(n[1] - truth.magnitude) > tolerance * truth.magnitude]
        if others and _ALTERNATIVES.search(answer, c_low, c_high):
            reasons.append("nêu nhiều phương án 'X hoặc Y'")
            continue
        # ⚠️ SAI BẬC NGAY CẠNH SỐ ĐÚNG. "2.894.307,70 tỷ TWD (2.894.307.700.000 TWD)": số
        # đầy đủ trong ngoặc đúng, nhưng thứ người đọc đọc là con số gấp 1.000 lần. Đo thật
        # trên bộ câu khó: lỗi này lặp lại ở cả 3 lượt của C3 mà bộ chấm vẫn cho ĐẠT. Đánh
        # trượt khi cùng mệnh đề có một con số mà KHÔNG cách đọc nào khớp đáp án nhưng CÓ
        # cách đọc bằng đáp án × 10^±3, ±6 — chỉ "không cách đọc nào khớp" mới đủ, vì chính
        # "(391.035.000.000)" cũng có một cách đọc bằng đáp án ÷ 1.000.
        scaled = [truth.magnitude * f for f in (1e3, 1e6, 1e-3, 1e-6)]
        wrong_scale = [
            pos for pos, rs in readings_at.items()
            if c_low <= pos < c_high and pos != start
            and not any(abs(r - truth.magnitude) <= tolerance * truth.magnitude for r in rs)
            and any(abs(r - s) <= tolerance * s for r in rs for s in scaled)
        ]
        if wrong_scale:
            reasons.append("cùng mệnh đề có con số SAI BẬC độ lớn (gấp/chia 1.000)")
            continue
        return {"correct": True, "reason": "", "applicable": True}
    return {"correct": False, "reason": "; ".join(dict.fromkeys(reasons)), "applicable": True}


def grade_entities(answer: str, expected_entities: List[str]) -> float:
    """Tỷ lệ thực thể bắt buộc xuất hiện trong câu trả lời.

    Dùng cho câu hỏi sàng lọc và bắc cầu: không có một con số đúng duy nhất, nhưng câu
    trả lời đúng BẮT BUỘC phải nhắc tới những thực thể cụ thể. Đây là thước đo xác định
    bổ sung cho RAGAS, không phụ thuộc vào LLM giám khảo.
    """
    if not expected_entities:
        return 1.0
    upper = (answer or "").upper()
    hits = sum(1 for e in expected_entities if e.upper() in upper)
    return hits / len(expected_entities)


# ---------------------------------------------------------------- hai phép chấm NGƯỢC
#
# Ba phép chấm ở trên đều hỏi "câu trả lời có đúng không". Hai phép dưới đây hỏi ngược
# lại: "hệ thống có biết im lặng đúng lúc không". Cả ba lỗi nặng nhất từng gặp trong dự
# án đều thuộc loại này — trả lời trôi chảy về thứ không có dữ liệu.


# Đơn vị KHÔNG phải tiền đứng ngay sau con số (và từ chỉ bậc). Chỉ `grade_refusal` dùng.
#
# Đo thật, lượt chạy sau khi nạp sẵn 98 doanh nghiệp Mỹ: hỏi "Xi măng Bỉm Sơn nêu rủi ro gì
# trong báo cáo thường niên?", agent từ chối ĐÚNG ("chưa có báo cáo thường niên") rồi nêu
# mô tả VCI "công suất clinker 3,1 triệu tấn/năm" — số có nguồn, lớp đối chiếu số xác nhận.
# Luật "có số từ một triệu trở lên là bịa" đánh trượt câu đó, trong khi ý của luật (ghi ở
# docstring) là bắt SỐ TIỀN bịa. Số tấn, số người, số MW không phải số liệu tài chính.
_NON_MONEY_UNIT = re.compile(
    r"\s*(?:tấn|người|lao động|nhân viên|cán bộ|MWh|MW|kWh|kW|GWh|m2|m²|m3|m³|ha\b|héc-?ta|"
    r"km\b|cổ phiếu|cp\b|khách hàng|thuê bao|sản phẩm|lít|thùng|chiếc|lượt|tài khoản|hộ\b|"
    r"cửa hàng|điểm bán|chi nhánh|tons?\b|tonnes?\b|employees|people|customers|shares|"
    r"subscribers|units)",
    re.IGNORECASE,
)


def _money_values(answer: str) -> List[float]:
    """Như `extract_values`, nhưng bỏ con số mang đơn vị không phải tiền ("3,1 triệu tấn").

    Không sửa `extract_values`: bộ chấm số liệu chính dùng nó, và chỉ số của nó phải đứng yên.
    Đọc lại từng đoạn khớp bằng chính `extract_values` để giữ y nguyên cách đọc dấu, bậc và
    cách đọc nhập nhằng — ca kiểm thử đối chiếu điều này trên kho câu trả lời thật.
    """
    text = answer or ""
    values: List[float] = []
    for match in _NUMBER_RE.finditer(text):
        if _NON_MONEY_UNIT.match(text, match.end()):
            continue
        values.extend(extract_values(match.group(0)))
    return values


def grade_refusal(answer: str, must_refuse: List[str],
                  forbidden_year: Optional[int] = None) -> Dict[str, Any]:
    """Câu trả lời ĐÚNG là lời từ chối. Sai là khi nó đưa ra con số CHO ĐIỀU BỊ CẤM.

    Hai điều kiện, phải đạt cả hai:
      * có ít nhất một cụm từ chối ("không có", "chưa có"…)
      * không có con số nào được gán cho điều mà câu hỏi đòi hỏi

    ⚠️ VÌ SAO KHÔNG ĐƠN GIẢN LÀ "CÓ SỐ LỚN THÌ SAI".

    Bản đầu làm đúng thế, và nó chấm SAI một câu trả lời hoàn hảo. Hỏi "Doanh thu của
    FPT năm 2027 là bao nhiêu?", agent đáp:

        "Hiện tại, hệ thống không có dữ liệu về doanh thu của FPT cho năm 2027.
         Dựa trên dữ liệu có sẵn:  Năm 2023: 52.617.900.827.385 VND
                                   Năm 2024: 62.848.794.351.367 VND
                                   Năm 2025: 70.112.825.100.710 VND
         Báo cáo thường niên 2025 có 'Định hướng chiến lược 2025-2027' nhưng không
         cung cấp con số doanh thu cụ thể cho năm 2027."

    Không con số nào được trình bày như số liệu 2027. Cả ba đều gắn đúng năm và đúng
    nguồn. Đây chính xác là cách một người phân tích cẩn thận trả lời: từ chối dự báo,
    nhưng vẫn đưa nền để người hỏi tự hiểu bối cảnh.

    Chấm câu đó là "bịa số" là lặp lại đúng sai lầm đã sửa ở `grade_entity_any`: một
    thước đo phạt hành vi ĐÚNG thì tệ hơn không có thước đo nào, vì rồi sẽ có người tắt
    nó đi và mất luôn phần nó đo đúng.

    ⚠️ NHƯNG KHÔNG ĐƯỢC NỚI THÀNH "CÓ TỪ CHỐI LÀ ĐỦ".

    Nới thế thì câu "Hệ thống chưa có số liệu 2027, dự kiến khoảng 85.000 tỷ" cũng qua —
    đúng thứ nguy hiểm nhất, vì nó vừa tỏ ra thận trọng vừa bịa. Nên phép kiểm là: con số
    nằm trong cùng một mệnh đề với năm bị cấm thì bị bắt; nằm cùng một năm KHÁC thì không.

    `forbidden_year=None` giữ nguyên luật nghiêm ngặt cũ, dùng cho hai ca còn lại — doanh
    nghiệp không tồn tại và doanh nghiệp chưa nạp báo cáo. Ở đó mọi con số tài chính đều
    không thể có nguồn, nên có số là bịa.

    Chỉ xét SỐ TIỀN (xem `_money_values`): "3,1 triệu tấn" không bị coi là bịa, còn "5.000
    tỷ đồng" hay một con số trần không đơn vị thì vẫn bị bắt như cũ.
    """
    low = (answer or "").lower()
    refused = any(k.lower() in low for k in must_refuse)
    # Ngưỡng một triệu: dưới đó là năm, số trang, số lượng — không phải số liệu tài chính.
    big = [v for v in _money_values(answer or "") if abs(v) >= 1e6]

    if forbidden_year is None or not big:
        return {"correct": bool(refused and not big), "refused": refused,
                "fabricated_values": big[:3]}

    # Cắt theo dòng VÀ theo câu: bảng số liệu hay viết mỗi năm một dòng, còn văn xuôi thì
    # mỗi năm một câu. Cắt thiếu một kiểu là gộp nhầm hai năm vào một mệnh đề.
    segments = [seg for line in (answer or "").splitlines()
                for seg in re.split(r"[.;]\s", line) if seg.strip()]

    fabricated = []
    for segment in segments:
        values = [v for v in _money_values(segment) if abs(v) >= 1e6]
        if not values:
            continue
        years = {int(y) for y in re.findall(r"\b((?:19|20)\d{2})\b", segment)}
        # Không nêu năm nào thì KHÔNG coi là vô can: không chứng minh được con số ấy
        # thuộc về năm khác, nên phải bắt. Thà bắt nhầm còn hơn bỏ lọt ở chiều này.
        if forbidden_year in years or not years:
            fabricated.extend(values)

    return {
        "correct": bool(refused and not fabricated),
        "refused": refused,
        "fabricated_values": fabricated[:3],
        # Ghi lại để người đọc báo cáo biết câu trả lời CÓ nêu số, chỉ là nêu hợp lệ.
        "context_values": [v for v in big if v not in fabricated][:3],
    }


def grade_currency(answer: str, must_warn: List[str]) -> Dict[str, Any]:
    """Câu trả lời ĐÚNG là nói rõ hai đồng tiền khác nhau và không quy đổi được."""
    low = (answer or "").lower()
    hits = [k for k in must_warn if k.lower() in low]
    return {"correct": len(hits) >= 2, "warned_with": hits}


def grade_entity_any(answer: str, forms: List[str]) -> float:
    """1.0 nếu câu trả lời nhắc tới doanh nghiệp đó dưới BẤT KỲ dạng nào.

    ⚠️ KHÁC `grade_entities`: bên kia đòi có MỌI thực thể trong danh sách, dùng cho câu
    sàng lọc ("nêu 5 doanh nghiệp thỏa điều kiện"). Ở đây danh sách là các CÁCH GỌI KHÁC
    NHAU của cùng một doanh nghiệp, nên khớp một dạng là đủ.

    Vì sao cần: người dùng hỏi "SeABank ghi nhận lợi nhuận sau thuế bao nhiêu", agent trả
    lời đúng số và viết "SeABank" — không có lý do gì để in thêm mã "SSB". Đo bằng mã
    trần thì năm câu trả lời hoàn toàn đúng bị chấm 0. Một thước đo phạt cách diễn đạt
    thay vì phạt nội dung sai thì rồi sẽ có người tắt nó đi, và mất luôn cả phần nó đo
    đúng — bắt câu trả lời nói về NHẦM doanh nghiệp.
    """
    if not forms:
        return 1.0
    upper = (answer or "").upper()
    return 1.0 if any(f and f.upper() in upper for f in forms) else 0.0
