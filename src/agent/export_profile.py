"""Xuất hồ sơ MỘT doanh nghiệp ra PDF hoặc Excel, để nhà đầu tư lưu lại hoặc gửi đi.

⚠️ HỒ SƠ KHÔNG ĐI QUA MÔ HÌNH NGÔN NGỮ.

Mọi con số lấy thẳng từ đồ thị và từ `advisor.assess` — đúng hàm khung chat đang dùng. Một tệp
gửi cho người khác không có lớp đối chiếu số nào đứng cạnh, nên không được có chỗ nào để mô hình
chép sai hay diễn đạt lại. Hệ quả dễ kiểm: mức và điểm trong tệp luôn trùng với khung chat.

CHỈ ĐỌC. Không ghi gì vào cơ sở dữ liệu, không gọi LLM, không đổi hàm nào của phần chấm điểm.

HAI BẢN, HAI VIỆC

    PDF    để đọc và gửi đi: số đã làm tròn theo tỷ đồng / triệu, năm năm gần nhất.
    Excel  để tính tiếp: số GỐC chưa làm tròn, đủ mọi năm, mỗi năm ghi mã hồ sơ nguồn.

⚠️ ĐỒNG TIỀN THEO TỪNG NĂM, KHÔNG THEO DOANH NGHIỆP. Đo được 52 doanh nghiệp có nhiều đồng tiền
trong chuỗi năm của mình. Một dòng "đơn vị: triệu USD" cho cả bảng sẽ sai với các doanh nghiệp đó,
nên đơn vị đi theo từng cột. Không quy đổi tỷ giá — số nào đồng tiền nấy.

⚠️ CẢNH BÁO SỐ LIỆU ĐI THEO CHÍNH CON SỐ, cùng luật với khung chat (`data_quality.suspect_values`,
chỉ áp cho doanh nghiệp ngoài Việt Nam). Câu cảnh báo chung cuối tệp thì người đọc sẽ không nối
được với con số nào.
"""

from __future__ import annotations

import io
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.sax.saxutils import escape

from src.agent import advisor, data_quality
from src.agent.tools import graph
from src.ingest.xbrl import METRIC_LABELS

FONT_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"
FONT_REGULAR, FONT_BOLD = "BeVietnamPro", "BeVietnamPro-SemiBold"

PDF_YEARS = 5
MIN_YEAR = 1990  # năm "tương lai" và năm quá xa là dữ liệu tự khai sai (đã gặp năm 43830)

NOT_RATED = ("Chức năng gợi ý hiện chỉ xếp mức cho doanh nghiệp niêm yết tại Việt Nam, nên hồ sơ "
             "này chỉ có số liệu tài chính đã báo cáo, không có điểm và mức.")
PLAIN_NOTICE = "Số liệu chỉ để tham khảo, không phải lời khuyên đầu tư."
DERIVED_NOTE = ("Dấu † : hệ thống tự suy ra từ các chỉ tiêu khác (Lợi nhuận gộp = Doanh thu − Giá "
                "vốn), doanh nghiệp không khai trực tiếp số này.")
PDF_WARNING = "có thể bị sai"
LEVELLESS = "Chưa xếp mức"

SOURCE_VN = "Báo cáo tài chính doanh nghiệp niêm yết tại Việt Nam (nguồn VCI)"
SOURCE_US = "XBRL do doanh nghiệp khai báo với SEC"

# Trong kho `chua_xet` có lời nhắc dành cho người vận hành; người đọc hồ sơ không làm gì được với nó.
_OPERATOR_HINT = re.compile(r"\s*\(chạy scripts/[^)]*\)")


# ------------------------------------------------------------------------ dựng hồ sơ


def _failed(status: str, ticker: str, message: str) -> Dict[str, Any]:
    return {"status": status, "ticker": ticker, "message": message}


def build_report(ticker: str) -> Dict[str, Any]:
    """Toàn bộ nội dung hồ sơ. Khớp ĐÚNG mã, không dò tên gần giống.

    Mã đến từ một nút bấm dưới câu trả lời, không phải từ người gõ. Khớp mờ ở đây chỉ có một
    hậu quả: người dùng tải về hồ sơ của doanh nghiệp khác mà tên tệp vẫn trông bình thường.
    """
    company = graph().run(
        """
        MATCH (c:Company {ticker: $t})
        RETURN c.name AS name, c.name_vi AS name_vi, c.exchange AS exchange,
               c.sector AS sector, c.sic_desc AS sic_desc
        """,
        t=ticker,
    )
    if not company:
        return _failed("not_found", ticker, f"Không có doanh nghiệp mã {ticker} trong hệ thống.")

    rows = graph().run(
        "MATCH (:Company {ticker: $t})-[:HAS_FINANCIALS]->(f:FinancialYear) RETURN f AS data",
        t=ticker,
    )
    ceiling = time.localtime().tm_year + 1
    years = sorted((dict(r["data"]) for r in rows
                    if MIN_YEAR <= int(r["data"].get("fiscal_year") or 0) <= ceiling),
                   key=lambda y: y["fiscal_year"])
    if not years:
        return _failed("no_data", ticker, f"Mã {ticker} chưa có số liệu tài chính để lập hồ sơ.")

    is_vn = ticker.endswith(".VN")
    rating, reason = None, NOT_RATED
    if is_vn:
        rating = advisor.assess(ticker)
        if rating.get("ticker") != ticker:
            return _failed("not_matched", ticker,
                           f"Không xác định được chắc chắn doanh nghiệp mã {ticker}.")
        if rating.get("status") not in ("ok", "khong_xep_muc"):
            rating, reason = None, f"Chưa chấm được doanh nghiệp này (trạng thái {rating.get('status')})."
        else:
            reason = None
            rating["chua_xet"] = [_OPERATOR_HINT.sub("", x) for x in rating.get("chua_xet") or []]
            valuation = rating.get("dinh_gia") or {}
            if valuation.get("ly_do"):
                valuation["ly_do"] = _OPERATOR_HINT.sub("", valuation["ly_do"])

    info = company[0]
    # Số VCI là số đầy đủ tới từng đồng, không có khái niệm "tròn nghìn" để so — cùng luật
    # với `data_quality._load_suspects`.
    suspects = set() if is_vn else {
        (year, metric) for year, metric, _value in
        data_quality.suspect_values({y["fiscal_year"]: y for y in years})}
    return {
        "status": "ok",
        "ticker": ticker,
        "company": info["name"] or ticker,
        "company_vi": info.get("name_vi"),
        "exchange": info.get("exchange"),
        "sector": info.get("sector") or info.get("sic_desc"),
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "source": SOURCE_VN if is_vn else SOURCE_US,
        "years": years,
        "metrics": [m for m in METRIC_LABELS if any(y.get(m) is not None for y in years)],
        "suspects": suspects,
        "rating": rating,
        "not_rated_reason": reason,
    }


# ------------------------------------------------------------------- cách viết con số


def vn_number(value: Any, digits: int = 2) -> str:
    """1234567.5 -> '1.234.567,50'. Số nguyên thì không thêm phần lẻ."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    if isinstance(value, int):
        digits = 0
    return f"{value:,.{digits}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def money_scale(currency: Optional[str]) -> Tuple[str, float]:
    """(đơn vị hiển thị, số chia) cho bản PDF. VND theo tỷ đồng, đồng khác theo triệu."""
    if (currency or "VND") == "VND":
        return "tỷ đồng", 1e9
    return f"triệu {currency}", 1e6


def _date_vn(text: Any) -> str:
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(text or ""))
    return f"{match.group(3)}/{match.group(2)}/{match.group(1)}" if match else str(text or "—")


def _metric_cell(metric: str, year: Dict[str, Any]) -> str:
    """Một ô số liệu của bản PDF: đã chia theo đơn vị của cột."""
    value = year.get(metric)
    if value is None:
        return "—"
    if metric == "eps_diluted":  # tính trên một cổ phiếu, không chia theo triệu
        return vn_number(float(value))
    text = vn_number(float(value) / money_scale(year.get("currency"))[1])
    return f"{text} †" if metric in (year.get("derived") or []) else text


def _level_of(report: Dict[str, Any]) -> str:
    rating = report.get("rating") or {}
    return rating.get("muc") or LEVELLESS


def _groups_in_order(rating: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    groups = rating.get("nhom") or {}
    return [(k, groups[k]) for k in advisor.WEIGHTS if k in groups]


def _valuation_rows(valuation: Dict[str, Any]) -> List[Tuple[str, str, Any]]:
    """(nhãn, chữ hiển thị, số gốc) — dùng chung cho hai bản để không lệch nhau."""
    if valuation.get("status") != "ok":
        return [("Định giá P/E, P/B", valuation.get("ly_do") or "không tính được", None)]
    rows = [("Vốn hóa", valuation.get("von_hoa_hien_thi") or "—", valuation.get("von_hoa")),
            ("Ngày lấy vốn hóa", _date_vn(valuation.get("von_hoa_ngay")), None),
            ("P/E", vn_number(valuation["pe"]) if valuation.get("pe") is not None
             else valuation.get("pe_ly_do", "—"), valuation.get("pe")),
            ("P/B", vn_number(valuation["pb"]) if valuation.get("pb") is not None
             else valuation.get("pb_ly_do", "—"), valuation.get("pb"))]
    if valuation.get("pe_trung_vi_nganh") is not None:
        rows.append((f"Trung vị P/E ngành ({valuation.get('so_dn_tinh_pe')} doanh nghiệp)",
                     vn_number(valuation["pe_trung_vi_nganh"]), valuation["pe_trung_vi_nganh"]))
    if valuation.get("so_voi_nganh"):
        rows.append(("So với ngành", valuation["so_voi_nganh"], None))
    return rows


def _context_rows(rating: Dict[str, Any]) -> List[Tuple[str, str, Any]]:
    rows = []
    for key in advisor.CONTEXT_GROUPS:
        group = (rating.get("boi_canh") or {}).get(key)
        if not group:
            continue
        if group.get("status") == "ok":
            rows.append((group.get("ten") or key,
                         f"{group.get('danh_gia')} ({vn_number(group.get('diem'), 1)} điểm)",
                         group.get("diem")))
        else:
            rows.append((group.get("ten") or key, f"không có: {group.get('ly_do', '')}", None))
    return rows


def _method_lines(rating: Dict[str, Any]) -> List[str]:
    method = rating.get("phuong_phap") or {}
    weights = ", ".join(f"{name} {weight:g}" for name, weight in (method.get("trong_so") or {}).items())
    levels = ", ".join(f"{name} từ {vn_number(float(floor), 0)} điểm"
                       for name, floor in (method.get("nguong") or {}).items())
    lines = []
    if weights:
        lines.append(f"Trọng số gốc: {weights}. Nhóm thiếu dữ liệu bị loại và trọng số chia lại "
                     "cho các nhóm còn lại.")
    if levels:
        lines.append(f"Ngưỡng mức: {levels}.")
    if method.get("chot_chan"):
        lines.append(f"Chốt chặn: {method['chot_chan']}")
    if method.get("do_phu_toi_thieu_pct") is not None:
        lines.append(f"Phải tính được tối thiểu {vn_number(float(method['do_phu_toi_thieu_pct']), 0)}% "
                     "trọng số mới xếp mức.")
    return lines


def _suspect_lines(report: Dict[str, Any]) -> List[str]:
    return [f"{METRIC_LABELS.get(metric, metric)} năm {year}"
            for year, metric in sorted(report.get("suspects") or ())]


def _revenue_basis_lines(report: Dict[str, Any]) -> List[str]:
    """Ngân hàng không có "doanh thu thuần"; số trong dòng đó là chỉ tiêu tương đương."""
    bases = {y["revenue_basis"] for y in report["years"] if y.get("revenue_basis")}
    return [f"Dòng \"{METRIC_LABELS['revenue']}\" của doanh nghiệp này là: {basis}."
            for basis in sorted(bases)]


def filename_for(ticker: str, extension: str, generated_at: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9.\-]", "_", ticker)
    return f"ho_so_{safe}_{generated_at[:10]}.{extension}"


# ------------------------------------------------------------------------------- PDF

_INK, _BODY, _MUTED = "#0a2540", "#334155", "#64748b"
_LINE, _BG_SOFT, _SKY = "#dbe4ee", "#eff8ff", "#0369a1"
_WARN_BG, _WARN_INK, _RED = "#fff7ed", "#9a3412", "#b91c1c"
_LEVEL_COLOR = {"Nên mua": "#15803d", "Theo dõi": "#b45309", "Tránh": "#b91c1c", LEVELLESS: _MUTED}


def _register_fonts() -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if FONT_REGULAR in pdfmetrics.getRegisteredFontNames():
        return
    pdfmetrics.registerFont(TTFont(FONT_REGULAR, str(FONT_DIR / "BeVietnamPro-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "BeVietnamPro-SemiBold.ttf")))
    pdfmetrics.registerFontFamily(FONT_REGULAR, normal=FONT_REGULAR, bold=FONT_BOLD,
                                  italic=FONT_REGULAR, boldItalic=FONT_BOLD)


def _safe(value: Any) -> str:
    """Chữ an toàn cho PDF: tổ hợp dấu tiếng Việt, ký tự font có, đã thoát XML.

    ⚠️ Phải NFC: bộ dựng không ghép dấu rời, chữ tổ hợp sẽ hiện dấu lệch khỏi chữ cái.
    ⚠️ Phải thoát `&` và `<`: tên như "AT&T" làm Paragraph ném lỗi, cả tệp không tạo được.
    Ký tự font không có thì thành "?" — còn hơn một ô vuông trông như dữ liệu.
    """
    from reportlab.pdfbase import pdfmetrics

    text = unicodedata.normalize("NFC", str(value if value is not None else "—"))
    text = text.replace("⚠️", "").replace("⚠", "").replace("️", "").replace("→", "->").strip()
    glyphs = pdfmetrics.getFont(FONT_REGULAR).face.charToGlyph
    return escape("".join(ch if ord(ch) in glyphs else "?" for ch in text))


def _pdf_styles() -> Dict[str, Any]:
    from reportlab.lib.colors import HexColor as C
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle as S

    body = S("body", fontName=FONT_REGULAR, fontSize=9, leading=13, textColor=C(_BODY))
    return {
        "body": body,
        "brand": S("brand", parent=body, fontName=FONT_BOLD, fontSize=8.5, textColor=C(_SKY)),
        "title": S("title", parent=body, fontName=FONT_BOLD, fontSize=19, leading=24,
                   textColor=C(_INK), spaceBefore=2, spaceAfter=2),
        "sub": S("sub", parent=body, fontSize=9, leading=13, textColor=C(_MUTED)),
        "h2": S("h2", parent=body, fontName=FONT_BOLD, fontSize=11.5, leading=15, textColor=C(_INK),
                spaceBefore=11, spaceAfter=4, keepWithNext=1),
        "small": S("small", parent=body, fontSize=7.8, leading=11, textColor=C(_MUTED)),
        "label": S("label", parent=body, fontSize=7.5, leading=10, textColor=C(_MUTED)),
        "big": S("big", parent=body, fontName=FONT_BOLD, fontSize=15, leading=20, textColor=C(_INK)),
        "warn": S("warn", parent=body, fontSize=8.3, leading=12, textColor=C(_WARN_INK)),
        "head": S("head", parent=body, fontName=FONT_BOLD, fontSize=8, leading=11, textColor=C(_INK)),
        "head_r": S("head_r", parent=body, fontName=FONT_BOLD, fontSize=8, leading=11,
                    textColor=C(_INK), alignment=TA_RIGHT),
        "cell": S("cell", parent=body, fontSize=8.3, leading=11.5),
        "num": S("num", parent=body, fontSize=8.3, leading=11.5, alignment=TA_RIGHT),
        "group": S("group", parent=body, fontName=FONT_BOLD, fontSize=8.5, leading=12, textColor=C(_INK)),
        "bullet": S("bullet", parent=body, fontSize=8.5, leading=12.5, leftIndent=9, bulletIndent=0,
                    spaceAfter=2),
    }


def _grid(data: List[List[Any]], widths: List[float], extra: Iterable[Tuple] = ()) -> Any:
    from reportlab.lib.colors import HexColor as C
    from reportlab.platypus import Table, TableStyle

    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, C(_LINE)),
        ("BACKGROUND", (0, 0), (-1, 0), C(_BG_SOFT)),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
        *extra,
    ]))
    return table


def _pdf_verdict(report: Dict[str, Any], st: Dict[str, Any], width: float) -> List[Any]:
    """Khối đầu trang: mức, điểm, và ngay dưới nó là lời cảnh báo — không để cuối tệp."""
    from reportlab.lib.colors import HexColor as C
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph as P, Spacer, Table, TableStyle

    rating = report.get("rating")
    if not rating:
        box = Table([[P(_safe(report["not_rated_reason"]), st["warn"])]], colWidths=[width])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(_WARN_BG)),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                 ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        return [Spacer(1, 8), box]

    level = _level_of(report)
    level_style = ParagraphStyle("level", parent=st["big"], textColor=C(_LEVEL_COLOR.get(level, _MUTED)))
    score = rating.get("diem_tong")
    card = Table([[
        [P("MỨC GỢI Ý", st["label"]), P(_safe(level), level_style)],
        [P("TỔNG ĐIỂM", st["label"]),
         P(f"{_safe(vn_number(score, 1))} <font size=9 color='{_MUTED}'>/ 100</font>", st["big"])],
        [P("ĐỘ PHỦ TRỌNG SỐ", st["label"]), P(f"{_safe(vn_number(rating.get('do_phu_trong_so'), 1))}%", st["big"])],
        [P("NĂM SỐ LIỆU", st["label"]), P(_safe(rating.get("nam_so_lieu")), st["big"])],
    ]], colWidths=[width * 0.31, width * 0.23, width * 0.25, width * 0.21])
    card.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, C(_LINE)), ("INNERGRID", (0, 0), (-1, -1), 0.4, C(_LINE)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    notes = [P(_safe(rating.get("canh_bao")), st["warn"])]
    notes += [P(_safe(r), st["warn"]) for r in rating.get("ly_do_khong_xep_muc") or []]
    if rating.get("chot_chan"):
        notes.append(P(_safe(rating["chot_chan"]), st["warn"]))
    box = Table([[notes]], colWidths=[width])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(_WARN_BG)),
                             ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                             ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    out = [Spacer(1, 8), card, Spacer(1, 6), box]
    strengths = rating.get("diem_manh") or []
    weaknesses = rating.get("diem_yeu") or []
    if strengths or weaknesses:
        out.append(Spacer(1, 6))
        out.append(P(f"<b>Điểm mạnh:</b> {_safe(', '.join(strengths) or 'không có nhóm nổi bật')}"
                     f" &nbsp;·&nbsp; <b>Điểm yếu:</b> {_safe(', '.join(weaknesses) or 'không có nhóm nổi bật')}",
                     st["body"]))
    return out


def _pdf_groups(rating: Dict[str, Any], st: Dict[str, Any], width: float) -> List[Any]:
    from reportlab.lib.colors import HexColor as C
    from reportlab.platypus import Paragraph as P

    data = [[P("Chỉ tiêu", st["head"]), P("Giá trị", st["head_r"]), P("Điểm", st["head_r"]),
             P("Giải thích", st["head"])]]
    extra = []
    for _key, group in _groups_in_order(rating):
        row = len(data)
        if group.get("status") == "ok":
            title = (f"{_safe(group['ten'])} — {_safe(vn_number(group.get('diem'), 1))} điểm · trọng số "
                     f"{group.get('trong_so_goc'):g}, sau khi chia lại {_safe(vn_number(group.get('trong_so_thuc'), 1))}%")
        else:
            title = f"{_safe(group['ten'])} — không tính được: {_safe(group.get('ly_do', ''))}"
        data.append([P(title, st["group"]), "", "", ""])
        extra += [("SPAN", (0, row), (-1, row)), ("BACKGROUND", (0, row), (-1, row), C("#f6f9fc"))]
        for item in group.get("chi_tieu") or []:
            value = item.get("hien_thi") or vn_number(item.get("gia_tri"))
            data.append([P(_safe(item.get("ten")), st["cell"]), P(_safe(value), st["num"]),
                         P(_safe(vn_number(item.get("diem"), 1)), st["num"]),
                         P(_safe(item.get("giai_thich") or ""), st["cell"])])
    return [P("Điểm từng nhóm", st["h2"]),
            _grid(data, [width * 0.36, width * 0.17, width * 0.09, width * 0.38], extra)]


def _pdf_pairs(title: str, rows: List[Tuple[str, str, Any]], note: Optional[str],
               st: Dict[str, Any], width: float) -> List[Any]:
    from reportlab.platypus import KeepTogether, Paragraph as P, Spacer

    if not rows:
        return []
    data = [[P("Chỉ tiêu", st["head"]), P("Giá trị", st["head"])]]
    data += [[P(_safe(label), st["cell"]), P(_safe(text), st["cell"])] for label, text, _ in rows]
    parts = [P(title, st["h2"]), _grid(data, [width * 0.42, width * 0.58])]
    if note:
        parts += [Spacer(1, 3), P(_safe(note), st["small"])]
    return [KeepTogether(parts)]


def _pdf_financials(report: Dict[str, Any], st: Dict[str, Any], width: float) -> List[Any]:
    from reportlab.lib.colors import HexColor as C
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepTogether, Paragraph as P, Spacer

    shown = report["years"][-PDF_YEARS:]
    label_width = width * 0.32
    column = (width - label_width) / max(len(shown), 1)
    flag = ParagraphStyle("flag", parent=st["num"], textColor=C(_RED), fontSize=8.3)

    data = [[P("Chỉ tiêu", st["head"])] + [
        P(f"{y['fiscal_year']}<br/><font size=7 color='{_MUTED}'>{_safe(money_scale(y.get('currency'))[0])}</font>",
          st["head_r"]) for y in shown]]
    data.append([P("Kỳ kết thúc", st["cell"])] + [P(_safe(_date_vn(y.get("period_end"))), st["num"]) for y in shown])
    has_derived = False
    # Chỉ tiêu chỉ có ở các năm cũ không có số nào trong khoảng này: bỏ dòng, Excel vẫn đủ.
    for metric in (m for m in report["metrics"] if any(y.get(m) is not None for y in shown)):
        label = METRIC_LABELS.get(metric, metric)
        if metric == "eps_diluted":
            label += " (trên một cổ phiếu)"
        row = [P(_safe(label), st["cell"])]
        for y in shown:
            text = _metric_cell(metric, y)
            has_derived = has_derived or text.endswith("†")
            if (y["fiscal_year"], metric) in report["suspects"]:
                row.append(P(f"{_safe(text)}<br/><font size=6.8>{PDF_WARNING}</font>", flag))
            else:
                row.append(P(_safe(text), st["num"]))
        data.append(row)

    notes = [f"Nguồn: {report['source']}. Số liệu theo năm tài chính, chưa quy đổi đồng tiền."]
    if len(report["years"]) > PDF_YEARS:
        notes.append(f"Bản PDF hiện {PDF_YEARS} năm gần nhất trong {len(report['years'])} năm hệ thống có; "
                     "bản Excel có đủ mọi năm và số gốc chưa làm tròn.")
    if has_derived:
        notes.append(DERIVED_NOTE)
    notes += _revenue_basis_lines(report)
    suspects_shown = [(y, m) for y, m in sorted(report["suspects"])
                      if any(row["fiscal_year"] == y for row in shown)]
    if suspects_shown:
        notes.append(f"Số ghi \"{PDF_WARNING}\" lệch bất thường so với các năm khác. Hệ thống không có số "
                     "thứ hai để đối chiếu nên giữ nguyên số doanh nghiệp đã khai.")
    hidden = [f"{METRIC_LABELS.get(m, m)} năm {y}" for y, m in sorted(report["suspects"])
              if (y, m) not in suspects_shown]
    if hidden:
        notes.append(f"Ngoài {PDF_YEARS} năm trên còn số có thể bị sai: {', '.join(hidden)}.")
    return [KeepTogether([P("Số liệu tài chính", st["h2"]),
                          _grid(data, [label_width] + [column] * len(shown)),
                          Spacer(1, 3)] + [P(_safe(n), st["small"]) for n in notes])]


def to_pdf(report: Dict[str, Any]) -> bytes:
    from reportlab.lib.colors import HexColor as C
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph as P, SimpleDocTemplate

    _register_fonts()
    st = _pdf_styles()
    buffer = io.BytesIO()
    margin = 18 * mm
    width = A4[0] - 2 * margin
    rating = report.get("rating")
    generated = _date_vn(report["generated_at"])

    def footer(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont(FONT_REGULAR, 7.2)
        canvas.setFillColor(C(_MUTED))
        notice = ("Gợi ý do AI đưa ra, cần cân nhắc kỹ trước khi thực hiện theo." if rating else PLAIN_NOTICE)
        canvas.drawString(margin, 10 * mm, f"FinGraph · {report['ticker']} · xuất ngày {generated} · {notice}")
        canvas.drawRightString(A4[0] - margin, 10 * mm, f"Trang {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Hồ sơ {report['company']} ({report['ticker']})",
                            author="FinGraph", subject="Hồ sơ doanh nghiệp", creator="FinGraph")

    subtitle = [report["ticker"], report.get("exchange"), report.get("sector"), report.get("company_vi")]
    story = [P("FINGRAPH · HỒ SƠ DOANH NGHIỆP", st["brand"]),
             P(_safe(report["company"]), st["title"]),
             P(_safe(" · ".join(str(x) for x in subtitle if x)), st["sub"]),
             P(f"Xuất ngày {_safe(generated)} · số liệu lấy trực tiếp từ dữ liệu của hệ thống", st["sub"])]
    story += _pdf_verdict(report, st, width)
    if rating:
        story += _pdf_groups(rating, st, width)
        valuation = rating.get("dinh_gia") or {}
        story += _pdf_pairs("Định giá tham khảo", _valuation_rows(valuation),
                            valuation.get("ghi_chu") or "Không tính vào điểm và mức.", st, width)
        story += _pdf_pairs("Bối cảnh ngành", _context_rows(rating),
                            "Bối cảnh chung của cả ngành, không tính vào điểm và mức.", st, width)
    story += _pdf_financials(report, st, width)
    if rating:
        story.append(P("Những gì gợi ý này chưa xét", st["h2"]))
        story += [P(_safe(x), st["bullet"], bulletText="•") for x in rating.get("chua_xet") or []]
        story.append(P("Cách chấm", st["h2"]))
        story += [P(_safe(x), st["bullet"], bulletText="•") for x in _method_lines(rating)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


# ----------------------------------------------------------------------------- Excel


def _put(ws: Any, row: int, column: int, value: Any, *, bold: bool = False, wrap: bool = False,
         fmt: Optional[str] = None, fill: Optional[str] = None, color: Optional[str] = None,
         align: Optional[str] = None) -> Any:
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill

    cell = ws.cell(row=row, column=column)
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", unicodedata.normalize("NFC", value))
        # ⚠️ Không để chữ thành công thức. Tên doanh nghiệp đến từ nguồn ngoài; "=HYPERLINK(...)"
        # gán thẳng vào ô sẽ chạy khi người nhận mở tệp.
        cell.data_type = "s"
    else:
        cell.value = value
    cell.font = Font(name="Arial", size=10, bold=bold, color=color)
    cell.alignment = Alignment(wrap_text=wrap, vertical="top", horizontal=align)
    if fmt:
        cell.number_format = fmt
    if fill:
        cell.fill = PatternFill("solid", start_color=fill, end_color=fill)
    return cell


def _number_format(value: Any) -> str:
    return "#,##0" if float(value).is_integer() else "#,##0.00"


def _xlsx_title(ws: Any, report: Dict[str, Any], title: str) -> int:
    _put(ws, 1, 1, f"{report['company']} ({report['ticker']})", bold=True, color="0A2540")
    _put(ws, 2, 1, f"{title} · xuất ngày {_date_vn(report['generated_at'])}", color="64748B")
    return 4


def _xlsx_overview(wb: Any, report: Dict[str, Any]) -> None:
    ws = wb.active
    ws.title = "Tổng quan"
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 95
    row = _xlsx_title(ws, report, "Hồ sơ doanh nghiệp")

    def line(label: str, value: Any, fmt: Optional[str] = None, **kw: Any) -> None:
        nonlocal row
        _put(ws, row, 1, label, wrap=True, color="64748B")
        _put(ws, row, 2, value, fmt=fmt, wrap=isinstance(value, str), align="left", **kw)
        row += 1

    def section(title: str) -> None:
        nonlocal row
        row += 1
        _put(ws, row, 1, title, bold=True, fill="EFF8FF", color="0A2540")
        _put(ws, row, 2, None, fill="EFF8FF")
        row += 1

    rating = report.get("rating")
    notice = (rating or {}).get("canh_bao") or report.get("not_rated_reason")
    _put(ws, row, 1, "Lưu ý", bold=True, color="9A3412", fill="FFF7ED")
    _put(ws, row, 2, notice, wrap=True, color="9A3412", fill="FFF7ED")
    row += 1

    section("Thông tin chung")
    line("Mã", report["ticker"])
    if report.get("company_vi"):
        line("Tên tiếng Việt", report["company_vi"])
    if report.get("exchange"):
        line("Sàn", report["exchange"])
    if report.get("sector"):
        line("Ngành", report["sector"])
    line("Năm tài chính mới nhất", int(report["years"][-1]["fiscal_year"]), fmt="0")
    line("Nguồn số liệu", report["source"])

    if rating:
        section("Gợi ý")
        line("Mức gợi ý", _level_of(report), bold=True)
        if rating.get("diem_tong") is not None:
            line("Tổng điểm (trên 100)", rating["diem_tong"], fmt="0.0")
        line("Độ phủ trọng số (%)", rating.get("do_phu_trong_so"), fmt="0.0")
        for reason in rating.get("ly_do_khong_xep_muc") or []:
            line("Lý do chưa xếp mức", reason)
        if rating.get("chot_chan"):
            line("Chốt chặn", rating["chot_chan"])
        line("Điểm mạnh", ", ".join(rating.get("diem_manh") or []) or "không có nhóm nổi bật")
        line("Điểm yếu", ", ".join(rating.get("diem_yeu") or []) or "không có nhóm nổi bật")

        section("Định giá tham khảo (không tính vào điểm và mức)")
        for label, text, raw in _valuation_rows(rating.get("dinh_gia") or {}):
            if label == "Vốn hóa":  # ô này giữ số gốc tính bằng đồng, không phải tỷ đồng
                line("Vốn hóa (đồng)", raw, fmt=_number_format(raw))
            elif isinstance(raw, (int, float)):
                line(label, raw, fmt=_number_format(raw))
            else:
                line(label, text)
        if (rating.get("dinh_gia") or {}).get("ghi_chu"):
            line("Ghi chú", rating["dinh_gia"]["ghi_chu"])

        section("Bối cảnh ngành (không tính vào điểm và mức)")
        for label, text, _raw in _context_rows(rating):
            line(label, text)


def _xlsx_scores(wb: Any, report: Dict[str, Any]) -> None:
    rating = report["rating"]
    ws = wb.create_sheet("Điểm chi tiết")
    for column, width in zip("ABCDEF", (24, 48, 20, 9, 14, 62)):
        ws.column_dimensions[column].width = width
    row = _xlsx_title(ws, report, "Điểm từng nhóm")
    for column, title in enumerate(("Nhóm", "Chỉ tiêu", "Giá trị", "Điểm", "Trọng số thực (%)", "Giải thích"), 1):
        _put(ws, row, column, title, bold=True, fill="EFF8FF", wrap=True)
    ws.freeze_panes = ws.cell(row=row + 1, column=1)
    row += 1
    for _key, group in _groups_in_order(rating):
        ok = group.get("status") == "ok"
        _put(ws, row, 1, group.get("ten"), bold=True, fill="F6F9FC")
        _put(ws, row, 2, "Điểm nhóm" if ok else "Không tính được", bold=True, fill="F6F9FC")
        _put(ws, row, 3, None, fill="F6F9FC")
        _put(ws, row, 4, group.get("diem"), bold=True, fmt="0.0", fill="F6F9FC")
        _put(ws, row, 5, group.get("trong_so_thuc"), fmt="0.0", fill="F6F9FC")
        _put(ws, row, 6, "" if ok else group.get("ly_do", ""), wrap=True, fill="F6F9FC")
        row += 1
        for item in group.get("chi_tieu") or []:
            value = item.get("gia_tri")
            _put(ws, row, 1, group.get("ten"), color="64748B")
            _put(ws, row, 2, item.get("ten"), wrap=True)
            _put(ws, row, 3, value, fmt=_number_format(value) if isinstance(value, (int, float)) else None)
            _put(ws, row, 4, item.get("diem"), fmt="0.0")
            why = item.get("giai_thich") or ""
            if item.get("hien_thi"):
                why = f"{item['hien_thi']}. {why}" if why else item["hien_thi"]
            _put(ws, row, 6, why, wrap=True)
            row += 1


def _xlsx_financials(wb: Any, report: Dict[str, Any]) -> None:
    from openpyxl.comments import Comment
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet("Số liệu tài chính")
    years = report["years"]
    ws.column_dimensions["A"].width = 38
    for column in range(2, len(years) + 2):
        ws.column_dimensions[get_column_letter(column)].width = 22
    _xlsx_title(ws, report, "Số gốc theo năm tài chính, chưa làm tròn, chưa quy đổi đồng tiền")
    row = 4
    _put(ws, row, 1, "Chỉ tiêu", bold=True, fill="EFF8FF")
    for column, y in enumerate(years, 2):
        _put(ws, row, column, int(y["fiscal_year"]), bold=True, fmt="0", fill="EFF8FF")
    for label, field in (("Đồng tiền", "currency"), ("Kỳ kết thúc", "period_end"), ("Mã hồ sơ nguồn", "accession")):
        row += 1
        _put(ws, row, 1, label, color="64748B")
        for column, y in enumerate(years, 2):
            _put(ws, row, column, y.get(field) or "—", color="64748B")
    ws.freeze_panes = ws.cell(row=5, column=2)

    for metric in report["metrics"]:
        row += 1
        label = METRIC_LABELS.get(metric, metric)
        _put(ws, row, 1, f"{label} (trên một cổ phiếu)" if metric == "eps_diluted" else label)
        for column, y in enumerate(years, 2):
            value = y.get(metric)
            if value is None:
                continue
            suspect = (y["fiscal_year"], metric) in report["suspects"]
            cell = _put(ws, row, column, float(value),
                        fmt="0.00" if metric == "eps_diluted" else _number_format(value),
                        fill="FEE2E2" if suspect else None, color="B91C1C" if suspect else None)
            notes = []
            if suspect:
                notes.append(data_quality.WARNING)
            if metric in (y.get("derived") or []):
                notes.append("Hệ thống tự suy ra, doanh nghiệp không khai trực tiếp số này.")
            if notes:
                cell.comment = Comment("\n".join(notes), "FinGraph")

    row += 2
    lines = [f"Nguồn: {report['source']}."] + _revenue_basis_lines(report)
    if any(m in (y.get("derived") or []) for y in years for m in report["metrics"]):
        lines.append("Ô có ghi chú đính kèm là số hệ thống tự suy ra từ các chỉ tiêu khác.")
    for line in lines:
        _put(ws, row, 1, line, color="64748B")
        row += 1
    # Ô tô đỏ và ghi chú đính kèm dễ bị bỏ sót khi in hoặc mở trên điện thoại, nên nêu lại bằng chữ.
    suspects = _suspect_lines(report)
    if suspects:
        _put(ws, row, 1, f"{data_quality.WARNING} (các ô tô đỏ): {'; '.join(suspects)}.", color="B91C1C")


def _xlsx_notes(wb: Any, report: Dict[str, Any]) -> None:
    rating = report["rating"]
    ws = wb.create_sheet("Ghi chú")
    ws.column_dimensions["A"].width = 120
    row = _xlsx_title(ws, report, "Giới hạn và cách chấm")
    for title, lines in (("Những gì gợi ý này chưa xét", rating.get("chua_xet") or []),
                         ("Cách chấm", _method_lines(rating))):
        _put(ws, row, 1, title, bold=True, fill="EFF8FF")
        row += 1
        for line in lines:
            _put(ws, row, 1, line, wrap=True)
            row += 1
        row += 1


def to_xlsx(report: Dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    wb = Workbook()
    wb.properties.creator = "FinGraph"
    wb.properties.title = ILLEGAL_CHARACTERS_RE.sub("", f"Hồ sơ {report['company']} ({report['ticker']})")
    _xlsx_overview(wb, report)
    if report.get("rating"):
        _xlsx_scores(wb, report)
    _xlsx_financials(wb, report)
    if report.get("rating"):
        _xlsx_notes(wb, report)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
