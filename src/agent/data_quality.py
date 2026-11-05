"""Cảnh báo ngay cạnh con số có khả năng sai từ PHÍA DỮ LIỆU.

Lớp đối chiếu số chỉ kiểm câu trả lời có khớp dữ liệu công cụ không. Khi chính doanh nghiệp
khai sai trong XBRL, câu trả lời khớp hoàn hảo một con số sai, và không lớp nào kêu. Hệ thống
KHÔNG tự sửa những số này: không có số thứ hai để đối chiếu thì sửa chỉ là đoán. Việc làm được
là nói thật với người đọc, ngay tại con số đó.

⚠️ VÌ SAO KHÔNG DÙNG LUẬT "LỆCH 1.000 LẦN SO VỚI CÁC NĂM KHÁC".

Đo trên đồ thị: luật đó báo 1.245 số ở 666 doanh nghiệp, phần lớn là số ĐÚNG — công ty nhỏ lên
lớn, VPBank Securities trước khi tăng vốn, doanh nghiệp đổi cách làm tròn. Cảnh báo phủ lên số
đúng thì người đọc học cách bỏ qua nó. Nên ngoài độ lệch còn phải có dấu hiệu từ DẠNG CHỮ SỐ:

  thiếu ×1.000  số lẻ, trong khi các năm khác tròn nghìn, VÀ (cùng năm các chỉ tiêu khác đều
                tròn nghìn, HOẶC cả năm trước lẫn năm sau đều lớn hơn cỡ 1.000 lần). Công ty
                SPAC hay công ty nhỏ báo cáo tới từng đô-la thì MỌI chỉ tiêu năm đó đều lẻ,
                và chỉ nhỏ ở đầu chuỗi năm — không bị bắt.
  thừa ×1.000   số tròn triệu, trong khi các năm khác chỉ tròn nghìn.

Đo lại: 30 số ở 24 doanh nghiệp, gồm số khai sai bậc thật (Alpha Pro Tech 2021: tài sản 67,6
tỷ USD, các năm khác cỡ 52 triệu) và dòng dữ liệu trộn hai pháp nhân (Aeva 2019: tổng tài sản
106.895 USD là của công ty SPAC trước sáp nhập). Cả hai đều đúng với câu "có thể bị sai". Luật
cố ý thiên về CHÍNH XÁC: nó bỏ sót được, nên không có cảnh báo KHÔNG có nghĩa là số chắc đúng.

Cảnh báo gắn bằng mã lệnh, sau khi đã đối chiếu số: chữ cảnh báo không chứa con số nào, và
chỉ con số khớp đúng doanh nghiệp, năm, chỉ tiêu mới được gắn.
"""

from __future__ import annotations

import re
import statistics
from typing import Any, Dict, List, Tuple

from src.agent import verify as V

WARNING = "⚠️ số liệu này có thể bị sai"
MIN_YEARS = 3                  # dưới mức này không có gì để so
LOW, HIGH = 300.0, 3000.0      # độ lệch quanh 1.000 lần so với trung vị
ROUND_SHARE = 0.75             # tỷ lệ số "tròn nghìn" để coi doanh nghiệp làm tròn đến nghìn
MILLION_SHARE = 0.25           # các năm khác ít khi tròn triệu thì số tròn triệu mới là lạ
METRICS = ("total_assets", "total_liabilities", "stockholders_equity", "cash_and_equivalents",
           "revenue", "cost_of_revenue", "gross_profit", "operating_income", "net_income",
           "rnd_expense", "sga_expense", "operating_cash_flow", "capex")


def _is_round(value: float, unit: float) -> bool:
    return float(value) % unit == 0


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and bool(value)


def _share_round(values: List[float], unit: float) -> float:
    return sum(_is_round(v, unit) for v in values) / len(values)


def suspect_values(years: Dict[int, Dict[str, Any]]) -> List[Tuple[int, str, float]]:
    """Các (năm, chỉ tiêu, giá trị) đáng ngờ của MỘT doanh nghiệp. Hàm thuần."""
    out: List[Tuple[int, str, float]] = []
    for metric in METRICS:
        series = {y: abs(float(row[metric])) for y, row in years.items() if _number(row.get(metric))}
        if len(series) < MIN_YEARS:
            continue
        for year, value in series.items():
            others = [v for y, v in series.items() if y != year]
            median = statistics.median(others)
            if median <= 0 or _share_round(others, 1000) < ROUND_SHARE:
                continue
            if LOW <= median / value <= HIGH and not _is_round(value, 1000):
                before = [v for y, v in series.items() if y < year]
                after = [v for y, v in series.items() if y > year]
                between = bool(before and after) \
                    and LOW <= statistics.median(before) / value <= HIGH \
                    and LOW <= statistics.median(after) / value <= HIGH
                same_year = [abs(float(years[year][m])) for m in METRICS
                             if m != metric and _number(years[year].get(m))]
                mixed = len(same_year) >= 3 and _share_round(same_year, 1000) >= ROUND_SHARE
                if between or mixed:
                    out.append((year, metric, float(years[year][metric])))
            elif LOW <= value / median <= HIGH and _is_round(value, 1e6) \
                    and _share_round(others, 1e6) <= MILLION_SHARE:
                out.append((year, metric, float(years[year][metric])))
    return out


def _load_suspects(observations: List[Dict[str, Any]]) -> List[V.Fact]:
    """Số đáng ngờ của những doanh nghiệp Mỹ xuất hiện trong dữ liệu công cụ lượt này."""
    tickers = {f.entity for o in observations if isinstance(o, dict)
               for f in V.source_facts(o.get("result")) if f.entity}
    # Số liệu VCI là số đầy đủ tới từng đồng, không có khái niệm "tròn nghìn" để so.
    tickers = sorted(t for t in tickers if not t.endswith(".VN"))
    if not tickers:
        return []
    from src.agent.tools import graph

    rows = graph().run(
        """
        UNWIND $tickers AS t
        MATCH (:Company {ticker: t})-[:HAS_FINANCIALS]->(f:FinancialYear)
        WHERE f.fiscal_year >= 1990 AND f.fiscal_year <= 2100
        RETURN t AS ticker, f AS data
        """,
        tickers=tickers,
    )
    by_ticker: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for r in rows:
        by_ticker.setdefault(r["ticker"], {})[int(r["data"]["fiscal_year"])] = dict(r["data"])
    return [V.Fact(abs(value), 0, year, metric, ticker)
            for ticker, years in by_ticker.items()
            for year, metric, value in suspect_values(years)]


# Phần đi liền sau con số còn thuộc về nó: bậc độ lớn, đơn vị, dấu đóng in đậm.
_TAIL = re.compile(r"\s*(?:nghìn\s+tỷ|ngàn\s+tỷ|tỷ|tỉ|triệu|nghìn|ngàn|billion|million|thousand)?"
                   r"(?:\s*(?:USD|VND|VNĐ|đồng|CAD|EUR|TWD|JPY|CNY|DKK|GBP|\$))?(?:\*{1,2}|_{1,2})?",
                   re.IGNORECASE)
_FULL_FORM = re.compile(r"\s*\(\s*$")


def annotate(answer: str, suspects: List[V.Fact], observations: List[Dict[str, Any]]) -> Tuple[str, int]:
    """Gắn cảnh báo ngay sau các con số khớp `suspects`. Trả về (câu trả lời, số chỗ đã gắn)."""
    if not suspects or not answer:
        return answer, 0
    lexicon = V._lexicon(observations)
    mentioned = V._entities_in(answer, lexicon)
    cells = V._table_cells(answer)
    scanned, numbers = [], []
    for value, token, start, end in V._scan(answer):
        if V._PERCENT_AFTER.match(answer[end: end + 12]):
            continue
        multiplier = V._scale_after(answer, end) or 1.0
        # `_scan` trả giá trị ĐÃ tính bậc độ lớn — cùng cách đọc với `grade_numeric_strict`.
        readings = [(value, V._unit_of(token, value, multiplier))]
        cell = V._cell_at(cells, start)
        if cell is not None and not cell.is_header and cell.scale and V._scale_after(answer, end) is None:
            readings.append((value * cell.scale, V._unit_of(token, value, 1.0) * cell.scale))
        scanned.append((readings, start, end))
        for reading, _unit in readings:
            if abs(reading) >= V.MIN_MAGNITUDE:
                numbers.append((start, abs(reading)))

    hits: List[Tuple[int, int]] = []
    for readings, start, end in scanned:
        for fact in suspects:
            close = any(abs(abs(r) - fact.magnitude) <= max(0.01 * fact.magnitude, 0.5 * u)
                        for r, u in readings)
            if not close:
                continue
            years, metrics, entities, _text = V._claim_context(answer, start, end, cells, lexicon, numbers)
            if V._compatible(fact, years, metrics, entities, mentioned, True):
                hits.append((start, end))
                break
    if not hits:
        return answer, 0

    # Cùng một số viết hai dạng, "67,57 tỷ USD (67.573.000.000 USD)": chỉ gắn MỘT cảnh báo, sau
    # dấu đóng ngoặc. Duyệt từ cuối lên để vị trí phía trước không bị xê dịch khi chèn.
    hits.sort()

    def tail_end(pos: int) -> int:
        # Bỏ khoảng trắng thừa ở cuối, không thì cảnh báo dính liền vào chữ phía sau.
        return pos + len(_TAIL.match(answer, pos).group(0).rstrip())

    marks: List[int] = []
    for i, (start, end) in enumerate(hits):
        stop = tail_end(end)
        if i + 1 < len(hits) and _FULL_FORM.fullmatch(answer[stop: hits[i + 1][0]]):
            continue
        if i and _FULL_FORM.fullmatch(answer[tail_end(hits[i - 1][1]): start]) \
                and answer[stop:].lstrip().startswith(")"):
            stop = answer.index(")", stop) + 1
        marks.append(stop)
    out = answer
    for stop in sorted(marks, reverse=True):
        out = f"{out[:stop]} ({WARNING}){out[stop:]}"
    return out, len(marks)


def warn_suspect_numbers(answer: str, observations: List[Dict[str, Any]]) -> Tuple[str, int]:
    """Điểm vào cho khối trả lời. Phần phụ: hỏng thì trả nguyên câu trả lời, không ném lỗi."""
    try:
        return annotate(answer, _load_suspects(observations), observations)
    except Exception:  # noqa: BLE001
        from src.obs import logs

        logs.get("agent").exception("agent.data_quality_failed")
        return answer, 0
