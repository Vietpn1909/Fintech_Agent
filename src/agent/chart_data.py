"""Dữ liệu biểu đồ đi kèm câu trả lời, dựng bằng MÃ LỆNH từ chính kết quả công cụ.

⚠️ KHÔNG ĐỌC SỐ TỪ CHỮ CỦA CÂU TRẢ LỜI. Chữ do mô hình viết, có thể chép sai; biểu đồ vẽ theo nó là
nhân đôi con số sai lên một hình trông rất thuyết phục. Ở đây chữ chỉ được dùng để biết câu trả lời
nói về NĂM NÀO, còn mọi con số lấy từ quan sát của công cụ.

Các dạng (`form`), mỗi dạng một việc:

  columns   vài chỉ tiêu của một doanh nghiệp qua các năm, hoặc doanh nghiệp so với trung vị ngành
  lines     một chỉ tiêu của nhiều doanh nghiệp qua các năm
  bars      xếp hạng doanh nghiệp theo một chỉ tiêu

Bốn chốt chặn, mỗi cái chặn một kiểu hình vẽ gây hiểu sai:

  * Mỗi biểu đồ MỘT đồng tiền, một trục. Khác đồng tiền thì tách biểu đồ; không quy đổi.
  * Năm thiếu số liệu để trống (None), không nối thẳng qua và không vẽ thành 0.
  * Số đáng ngờ từ phía dữ liệu (`data_quality`) không vẽ: một cột cao gấp 1.000 lần vừa sai vừa
    ép mọi cột khác thành vạch phẳng. Chỗ bỏ được nêu tên trong ghi chú.
  * Dưới hai điểm thì không có biểu đồ. Một con số đứng một mình đọc bằng chữ rõ hơn.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from src.ingest.xbrl import METRIC_LABELS

MAX_CHARTS = 2
MAX_METRICS = 3        # nhiều hơn thì cột quá mảnh để đọc
MAX_LINES = 4          # bảng màu đã kiểm cho bốn chuỗi
MAX_BARS = 10
MAX_YEARS = 10
DEFAULT_METRICS = ("revenue", "net_income")
PER_SHARE = {"eps_diluted"}

Suspects = Set[Tuple[str, int, str]]


# ------------------------------------------------------------------ tiện ích


def short_ticker(ticker: str) -> str:
    return ticker[:-3] if ticker.endswith(".VN") else ticker


def _source_of(tickers: Iterable[str]) -> str:
    """Nguồn số liệu theo thị trường. Công cụ so sánh và sàng lọc không kèm nguồn như `lookup_financials`."""
    vn = {t.endswith(".VN") for t in tickers if t}
    return "; ".join(filter(None, [
        "XBRL do doanh nghiệp khai báo với SEC" if False in vn else "",
        "báo cáo tài chính doanh nghiệp niêm yết tại Việt Nam (VCI)" if True in vn else ""]))


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _valid_year(value: Any) -> Optional[int]:
    # Năm "tương lai" là dữ liệu tự khai sai (đã gặp năm 43465) — cùng luật với data_period.py.
    if isinstance(value, int) and 1990 <= value <= time.localtime().tm_year + 1:
        return value
    return None


def _unit(values: Iterable[Optional[float]], currency: str, per_share: bool = False) -> Dict[str, Any]:
    """Bậc độ lớn để hiển thị. Giá trị gửi đi vẫn là số gốc; trình duyệt chia khi vẽ."""
    money = "đồng" if currency == "VND" else currency
    if per_share:
        return {"label": f"{money}/cổ phiếu", "divisor": 1}
    top = max((abs(v) for v in values if v is not None), default=0)
    if top >= 1e9:
        return {"label": f"tỷ {money}", "divisor": 1e9}
    if top >= 1e6:
        return {"label": f"triệu {money}", "divisor": 1e6}
    return {"label": money, "divisor": 1}


def _label(metric: str) -> str:
    return METRIC_LABELS.get(metric, metric)


def _lower_first(text: str) -> str:
    # "Chi phí R&D" giữa câu viết "chi phí R&D"; "EPS pha loãng" giữ nguyên.
    return text if text[:2].isupper() else text[:1].lower() + text[1:]


def _points(chart: Dict[str, Any]) -> int:
    """Số vị trí trên trục có ít nhất một giá trị."""
    return sum(any(s["values"][i] is not None for s in chart["series"]) for i in range(len(chart["x"])))


def _years_in(answer: str) -> Set[int]:
    return {int(y) for y in re.findall(r"(?<![\d.,])(?:19|20)\d{2}(?![\d]|[.,]\d)", answer or "")}


def _range_in(answer: str, known: Set[int]) -> Optional[Tuple[int, int]]:
    """Khoảng năm mà câu trả lời nói tới, None nếu nó chỉ nói về một năm.

    `known` là mọi năm có số liệu của MỌI doanh nghiệp lượt này: nó loại "thành lập năm 1988", mà vẫn
    giữ mốc 2025 cho doanh nghiệp mới có số tới 2024 khi đặt cạnh một doanh nghiệp đã có 2025.

    Công cụ trả tới 12 năm, trong khi người dùng có thể chỉ hỏi "5 năm qua" hoặc đúng một năm. Vẽ
    cả 12 năm cạnh một câu trả lời về năm 2025 là trả lời một câu không ai hỏi.
    """
    mentioned = _years_in(answer) & known
    return (min(mentioned), max(mentioned)) if len(mentioned) >= 2 else None


def _span(years: List[int], wanted: Tuple[int, int]) -> List[int]:
    return [y for y in years if wanted[0] <= y <= wanted[1]][-MAX_YEARS:]


# ------------------------------------------------------------------ gom dữ liệu nhiều năm


class _Company:
    """Mọi số liệu theo năm của một doanh nghiệp mà lượt này đã lấy được."""

    def __init__(self, ticker: str, name: str) -> None:
        self.ticker, self.name = ticker, name
        self.rows: Dict[int, Dict[str, Any]] = {}
        self.metrics: List[str] = []

    def add(self, years: List[Dict[str, Any]], metrics: List[str]) -> None:
        for row in years:
            year = _valid_year(row.get("fiscal_year"))
            if year:
                self.rows.setdefault(year, {}).update(row)
        self.metrics += [m for m in metrics if m in METRIC_LABELS and m not in self.metrics]

    @property
    def currency(self) -> str:
        return self.rows[max(self.rows)].get("currency") or "USD"

    def series(self, metric: str, years: List[int], suspects: Suspects,
               hidden: List[str]) -> List[Optional[float]]:
        out: List[Optional[float]] = []
        for y in years:
            row = self.rows.get(y) or {}
            value = _number(row.get(metric))
            if value is not None and (row.get("currency") or "USD") != self.currency:
                value = None  # doanh nghiệp đổi đồng tiền báo cáo giữa chừng
            if value is not None and (self.ticker, y, metric) in suspects:
                hidden.append(f"{_lower_first(_label(metric))} {short_ticker(self.ticker)} năm {y}")
                value = None
            out.append(value)
        return out


def _collect(observations: List[Dict[str, Any]]) -> Dict[str, _Company]:
    companies: Dict[str, _Company] = {}

    def take(result: Dict[str, Any], metrics: Optional[List[str]]) -> None:
        ticker = result.get("ticker")
        if result.get("status") != "ok" or not ticker or not result.get("years"):
            return
        company = companies.setdefault(ticker, _Company(ticker, result.get("company") or ticker))
        company.add(result["years"], list(metrics or DEFAULT_METRICS))

    for obs in observations:
        result, args = obs.get("result"), obs.get("args") or {}
        if not isinstance(result, dict) or result.get("status") != "ok":
            continue
        if obs.get("tool") == "lookup_financials":
            take(result, args.get("metrics"))
        elif obs.get("tool") == "company_brief":
            # Hồ sơ chỉ mang năm đầu và năm cuối của mỗi chỉ tiêu. Lấy các năm ở giữa từ chính công
            # cụ đã cấp số cho hồ sơ, đúng những năm hồ sơ phủ.
            from src.agent.tools_financial import lookup_financials

            covered = (result.get("financials") or {}).get("years_covered")
            if covered and result.get("ticker"):
                take(lookup_financials(result["ticker"], list(DEFAULT_METRICS), covered),
                     list(DEFAULT_METRICS))
    return companies


# ------------------------------------------------------------------ từng loại biểu đồ


def _hidden_note(hidden: List[str]) -> List[str]:
    if not hidden:
        return []
    return [f"Không vẽ {', '.join(sorted(set(hidden)))}: số liệu doanh nghiệp khai có thể bị sai."]


def _one_company(company: _Company, wanted: Tuple[int, int], suspects: Suspects) -> Optional[Dict[str, Any]]:
    years = _span(sorted(company.rows), wanted)
    if len(years) < 2:
        return None
    metrics = [m for m in company.metrics if any(company.rows[y].get(m) is not None for y in years)]
    money = [m for m in metrics if m not in PER_SHARE]
    # EPS khác đơn vị với mọi chỉ tiêu còn lại: chỉ vẽ khi nó đứng một mình.
    chosen = (money or metrics)[:MAX_METRICS]
    if not chosen:
        return None
    hidden: List[str] = []
    series = [{"name": _label(m), "values": company.series(m, years, suspects, hidden)} for m in chosen]
    notes = _hidden_note(hidden)
    if len(metrics) > len(chosen):
        left = ", ".join(_lower_first(_label(m)) for m in metrics if m not in chosen)
        notes.append(f"Chưa vẽ: {left}.")
    title = " và ".join(filter(None, [", ".join(
        [_label(chosen[0])] + [_lower_first(_label(m)) for m in chosen[1:-1]]),
        _lower_first(_label(chosen[-1])) if len(chosen) > 1 else ""]))
    return {
        "form": "columns",
        "title": f"{title} của {company.name} ({short_ticker(company.ticker)})",
        "x": [str(y) for y in years], "x_label": "Năm tài chính", "series": series,
        "unit": _unit((v for s in series for v in s["values"]), company.currency, not money),
        "source": _source_of([company.ticker]), "notes": notes,
    }


def _many_companies(companies: List[_Company], metric: str, wanted: Tuple[int, int],
                    suspects: Suspects) -> Optional[Dict[str, Any]]:
    """Một chỉ tiêu, nhiều doanh nghiệp CÙNG đồng tiền. Trục năm liền mạch để khoảng trống lộ ra."""
    have = [c for c in companies if any(r.get(metric) is not None for r in c.rows.values())]
    if not 2 <= len(have) <= MAX_LINES:
        return None
    years = _span(sorted({y for c in have for y, r in c.rows.items() if r.get(metric) is not None}), wanted)
    if len(years) < 2:
        return None
    years = list(range(years[0], years[-1] + 1))
    hidden: List[str] = []
    series = [{"name": short_ticker(c.ticker), "full_name": c.name,
               "values": c.series(metric, years, suspects, hidden)} for c in have]
    return {
        "form": "lines", "title": f"{_label(metric)} qua các năm",
        "x": [str(y) for y in years], "x_label": "Năm tài chính", "series": series,
        "unit": _unit((v for s in series for v in s["values"]), have[0].currency, metric in PER_SHARE),
        "source": _source_of(c.ticker for c in have), "notes": _hidden_note(hidden),
    }


def _trends(companies: Dict[str, _Company], answer: str, suspects: Suspects) -> List[Dict[str, Any]]:
    wanted = _range_in(answer, {y for c in companies.values() for y in c.rows})
    if wanted is None:
        return []
    by_currency: Dict[str, List[_Company]] = {}
    for c in companies.values():
        if c.rows:
            by_currency.setdefault(c.currency, []).append(c)
    charts = []
    for group in by_currency.values():
        if len(group) == 1:
            charts.append(_one_company(group[0], wanted, suspects))
            continue
        shared = [m for m in group[0].metrics if all(m in c.metrics for c in group)]
        charts += [_many_companies(group, m, wanted, suspects) for m in shared[:MAX_CHARTS]]
    return [c for c in charts if c]


def _ranking(title: str, rows: List[Tuple[str, str, Optional[float]]], unit: Dict[str, Any],
             notes: Optional[List[str]] = None,
             fixed_max: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """`rows`: (mã, tên đầy đủ, giá trị). Giá trị lớn lên trước."""
    rows = sorted((r for r in rows if r[2] is not None), key=lambda r: -r[2])
    if len(rows) < 2:
        return None
    notes = list(notes or [])
    if len(rows) > MAX_BARS:
        notes.append(f"Hiện {MAX_BARS} trên {len(rows)} doanh nghiệp.")
        rows = rows[:MAX_BARS]
    chart = {
        "form": "bars", "title": title, "x": [short_ticker(r[0]) for r in rows],
        "x_names": [r[1] or r[0] for r in rows], "x_label": "Doanh nghiệp",
        "series": [{"name": title, "values": [r[2] for r in rows]}],
        "unit": unit, "source": _source_of(r[0] for r in rows), "notes": notes,
    }
    if fixed_max is not None:
        chart["max"] = fixed_max
    return chart


def _compare(result: Dict[str, Any], answer: str, suspects: Suspects) -> List[Dict[str, Any]]:
    metric = result.get("metric") or ""
    rows = [r for r in result.get("rows") or [] if _valid_year(r.get("fiscal_year"))]
    if len({r["fiscal_year"] for r in rows}) > 1:
        # Không nêu năm: công cụ trả mọi năm của mọi doanh nghiệp, tức là các chuỗi theo năm.
        companies: Dict[str, _Company] = {}
        for r in rows:
            c = companies.setdefault(r["ticker"], _Company(r["ticker"], r.get("company") or r["ticker"]))
            c.add([{"fiscal_year": r["fiscal_year"], "currency": r.get("currency"), metric: r.get("value")}],
                  [metric])
        lines = _trends(companies, answer, suspects)
        if lines:
            return lines
        # Câu trả lời chỉ nói về một năm, hoặc quá nhiều doanh nghiệp để vẽ đường: xếp hạng năm đó.
        mentioned = _years_in(answer) & {r["fiscal_year"] for r in rows}
        year = max(mentioned or {r["fiscal_year"] for r in rows})
        rows = [r for r in rows if r["fiscal_year"] == year]
    charts = []
    for currency in sorted({r.get("currency") or "USD" for r in rows}):
        same = [r for r in rows if (r.get("currency") or "USD") == currency]
        hidden: List[str] = []
        values = []
        for r in same:
            value = _number(r.get("value"))
            if (r["ticker"], r["fiscal_year"], metric) in suspects:
                hidden.append(f"{short_ticker(r['ticker'])} năm {r['fiscal_year']}")
                value = None
            values.append((r["ticker"], r.get("company") or "", value))
        if values:
            charts.append(_ranking(
                f"{_label(metric)} năm tài chính {same[0]['fiscal_year']}", values,
                _unit((v[2] for v in values), currency, metric in PER_SHARE), notes=_hidden_note(hidden)))
    return [c for c in charts if c]


def _screen(result: Dict[str, Any], args: Dict[str, Any], suspects: Suspects) -> List[Dict[str, Any]]:
    metric = args.get("order_by") if args.get("order_by") in METRIC_LABELS else "revenue"
    year = result.get("fiscal_year")
    hidden: List[str] = []
    rows = []
    for r in result.get("rows") or []:
        value = _number(r.get("order_value"))
        if (r.get("ticker"), year, metric) in suspects:
            hidden.append(f"{short_ticker(r['ticker'])} năm {year}")
            value = None
        rows.append((r["ticker"], r.get("company") or "", value))
    chart = _ranking(f"{_label(metric)} năm tài chính {year}", rows,
                     _unit((r[2] for r in rows), result.get("currency") or "USD", metric in PER_SHARE),
                     notes=_hidden_note(hidden))
    return [chart] if chart else []


def _peers(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Chỉ các TỶ LỆ: cùng đơn vị %, và không bị quy mô doanh nghiệp che mất."""
    ranks = [r for r in (result.get("xep_hang") or {}).values()
             if r and r.get("la_ty_le") and _number(r.get("gia_tri")) is not None
             and _number(r.get("trung_vi_nhom")) is not None]
    if len(ranks) < 2:
        return []
    name = short_ticker(result.get("ticker") or "")
    return [{
        "form": "columns",
        "title": f"{name} so với trung vị nhóm {result.get('mo_ta_nhom') or 'so sánh'}, năm {result.get('nam')}",
        "x": [re.sub(r"\s*\(.*\)$", "", r["nhan"]) for r in ranks], "x_label": "Chỉ tiêu",
        "series": [{"name": name, "full_name": result.get("company"), "values": [r["gia_tri"] for r in ranks]},
                   {"name": "Trung vị nhóm", "values": [r["trung_vi_nhom"] for r in ranks]}],
        "unit": {"label": "%", "divisor": 1}, "source": _source_of([result.get("ticker") or ""]),
        "notes": [f"Nhóm so sánh có {result.get('so_doanh_nghiep_cung_loai')} doanh nghiệp."],
    }]


def _suggestion(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    unit = {"label": "điểm", "divisor": 1}
    if result.get("danh_sach"):
        rows = [(r.get("ticker") or "", r.get("company") or "", _number(r.get("diem_tong")))
                for r in result["danh_sach"]]
        chart = _ranking("Điểm chấm theo báo cáo tài chính, thang 100", rows, unit,
                         notes=["Điểm không xét giá cổ phiếu."], fixed_max=100)
        return [chart] if chart else []
    groups = [g for g in (result.get("nhom") or {}).values()
              if g.get("status") == "ok" and _number(g.get("diem")) is not None]
    # Không xếp được mức (doanh nghiệp nhỏ, thiếu dữ liệu) thì không vẽ: hình trông như một kết luận.
    if len(groups) < 2 or not result.get("muc"):
        return []
    return [{
        "form": "bars", "title": f"Điểm từng nhóm chỉ tiêu của {short_ticker(result.get('ticker') or '')}, thang 100",
        "x": [g["ten"] for g in groups], "x_label": "Nhóm chỉ tiêu",
        "series": [{"name": "Điểm", "values": [g["diem"] for g in groups]}],
        "unit": unit, "source": _source_of([result.get("ticker") or ""]), "notes": ["Điểm không xét giá cổ phiếu."], "max": 100,
    }]


# ------------------------------------------------------------------ điểm vào


def build_charts(observations: List[Dict[str, Any]], answer: str,
                 suspects: Optional[Suspects] = None) -> List[Dict[str, Any]]:
    """Tối đa `MAX_CHARTS` biểu đồ cho một câu trả lời. `suspects` chỉ để kiểm thử truyền sẵn."""
    observations = [o for o in observations or [] if isinstance(o, dict)
                    and isinstance(o.get("result"), dict) and o["result"].get("status") == "ok"]
    if not observations or not (answer or "").strip():
        return []
    if suspects is None:
        from src.agent import data_quality

        suspects = {(f.entity, f.year, f.metric) for f in data_quality._load_suspects(observations)}

    charts = _trends(_collect(observations), answer, suspects)
    for obs in observations:
        result, args = obs["result"], obs.get("args") or {}
        tool = obs.get("tool")
        if tool == "compare_financials":
            charts += _compare(result, answer, suspects)
        elif tool == "screen_companies":
            charts += _screen(result, args, suspects)
        elif tool == "peer_benchmark":
            charts += _peers(result)
        elif tool == "investment_suggestion":
            charts += _suggestion(result)

    out: List[Dict[str, Any]] = []
    for chart in charts:
        key = (chart["form"], chart["title"], chart["unit"]["label"])
        if _points(chart) >= 2 and key not in [(c["form"], c["title"], c["unit"]["label"]) for c in out]:
            out.append(chart)
    return out[:MAX_CHARTS]
