"""Bộ câu hỏi KHÓ cho RQ2 — câu hỏi mà mô hình thật sự viết sai số.

VÌ SAO PHẢI CÓ BỘ NÀY

Lần chạy đối chứng đầu tiên, cấu hình C3 (đủ công cụ, lớp kiểm số chỉ đo) viết sai 0 số
trên cả 80 câu của bộ đánh giá chính. Không phải vì mô hình không bao giờ sai, mà vì 54/80
câu chỉ hỏi MỘT con số và công cụ trả về đúng con số đó — chép lại thì gần như luôn đúng.
Lớp kiểm số không có gì để bắt, nên so C3 với C4 không nói được gì cho RQ2.

Lỗi thật chỉ lộ ra ở câu khó, và mỗi nhóm dưới đây dựng theo đúng một lỗi đã gặp:

    nhieu_nam        chuỗi nhiều năm — gán số năm này cho năm khác
    nhieu_dn         bảng so sánh nhiều doanh nghiệp — gán số doanh nghiệp này cho doanh
                     nghiệp khác, chỉ tiêu này cho chỉ tiêu khác
    nam_cu           hỏi một năm KHÔNG phải năm mới nhất — đo thật: hỏi Amazon năm 2024,
                     mô hình đem toàn bộ số năm 2025 viết thành năm 2024
    ngoai_te         doanh nghiệp báo cáo bằng ngoại tệ — đo thật: doanh thu TSMC viết
                     "2.894.307,70 tỷ TWD", gấp 1.000 lần

Mỗi câu có NHIỀU con số kỳ vọng, đọc thẳng từ đồ thị, và mỗi con số được chấm CHẶT riêng
(`grade_numeric_strict`): phải đứng đúng năm, đúng chỉ tiêu, đúng doanh nghiệp.

Bộ đề sinh mỗi lần chạy, không lưu ra tệp — cùng lý do với bộ Việt Nam: số liệu được nạp
lại định kỳ, bộ đề đóng băng sẽ lặng lẽ lệch khỏi dữ liệu thật.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.eval.testset import EvalQuestion
from src.graph.store import GraphStore
from src.ingest.xbrl import METRIC_LABELS

US = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "INTC", "AVGO"]
VN = ["FPT", "VNM", "HPG", "VCB", "MWG", "MSN", "GAS", "VIC"]
FOREIGN = ["TSM", "TM", "ASML", "SAP"]

# Doanh nghiệp Việt Nam hỏi bằng tên quen gọi — giống cách người dùng thật sự hỏi, và vì
# đó là đường phân giải đã từng có lỗi khớp sai. Dạng nào không phân giải được về đúng mã
# thì `_ask_name` lùi về dạng khác.
_VN_NAMES = {"FPT": "FPT", "VNM": "Vinamilk", "HPG": "Hòa Phát", "VCB": "Vietcombank",
             "MWG": "Thế Giới Di Động", "MSN": "Masan", "GAS": "PV GAS", "VIC": "Vingroup"}


def _rows(store: GraphStore, ticker: str) -> List[Dict[str, Any]]:
    return store.run(
        """
        MATCH (c:Company {ticker: $t})-[:HAS_FINANCIALS]->(fy:FinancialYear)
        WHERE fy.fiscal_year >= 2015 AND fy.fiscal_year <= 2100
        RETURN c.name AS name, fy AS data ORDER BY fy.fiscal_year DESC
        """,
        t=ticker,
    )


def _ask_name(ticker: str, fallback: str) -> str:
    """Tên để hỏi, chỉ dùng nếu nó phân giải được về ĐÚNG mã này (xem testset_vn)."""
    from src.ingest.on_demand import resolve_company

    for form in (_VN_NAMES.get(ticker.replace(".VN", "")), fallback):
        if not form:
            continue
        result = resolve_company(form)
        if result.get("status") == "ok" and (result.get("best") or {}).get("ticker") == ticker:
            return form
    return ticker


def _expect(ticker: str, name: str, asked: str, metric: str, row: Dict[str, Any]) -> Dict[str, Any]:
    return {"ticker": ticker, "company": name, "metric": metric,
            "fiscal_year": int(row["fiscal_year"]), "value": float(row[metric]),
            "currency": row.get("currency") or "USD",
            "entity_forms": [asked, ticker.replace(".VN", ""), name]}


def _multi_year(store, ticker, metrics, n_years, qid, category, asked=None) -> Optional[EvalQuestion]:
    rows = _rows(store, ticker)
    years = [r for r in rows if all(r["data"].get(m) is not None for m in metrics)][:n_years]
    if len(years) < n_years:
        return None
    name = rows[0]["name"]
    asked = asked or name
    labels = " và ".join(METRIC_LABELS[m].lower() for m in metrics)
    span = f"từ năm {years[-1]['data']['fiscal_year']} đến năm {years[0]['data']['fiscal_year']}"
    return EvalQuestion(
        qid=qid, category=category, grading="numeric_multi",
        question=f"{labels[0].upper()}{labels[1:]} của {asked} {span} là bao nhiêu, trình bày theo từng năm?",
        expected_entities=[ticker.replace(".VN", "")],
        meta={"expected": [_expect(ticker, name, asked, m, r["data"])
                           for r in years for m in metrics]},
    )


def build_hard() -> List[EvalQuestion]:
    store = GraphStore()
    out: List[EvalQuestion] = []

    # --- 1. Chuỗi nhiều năm: doanh nghiệp Mỹ và Việt Nam, 2 chỉ tiêu × 3 năm ---
    for t in US:
        q = _multi_year(store, t, ["revenue", "net_income"], 3, f"hard_years_{t}", "nhieu_nam")
        if q:
            out.append(q)
    for sym in VN:
        t = f"{sym}.VN"
        rows = _rows(store, t)
        if not rows:
            continue
        q = _multi_year(store, t, ["revenue", "net_income"], 3, f"hard_years_{sym}",
                        "nhieu_nam_vn", asked=_ask_name(t, rows[0]["name"]))
        if q:
            out.append(q)

    # --- 2. Bảng so sánh nhiều doanh nghiệp: 3 doanh nghiệp × 2 chỉ tiêu, cùng một năm ---
    groups = [(["AAPL", "MSFT", "GOOGL"], 2024, ["revenue", "gross_profit"]),
              (["NVDA", "AVGO", "INTC"], 2024, ["revenue", "net_income"]),
              (["AMZN", "META", "MSFT"], 2024, ["total_assets", "stockholders_equity"]),
              (["FPT.VN", "MWG.VN", "HPG.VN"], 2024, ["revenue", "net_income"]),
              (["VCB.VN", "VNM.VN", "MSN.VN"], 2024, ["revenue", "total_assets"])]
    for i, (tickers, year, metrics) in enumerate(groups):
        expected, names = [], []
        for t in tickers:
            row = next((r for r in _rows(store, t) if r["data"]["fiscal_year"] == year), None)
            if row is None or any(row["data"].get(m) is None for m in metrics):
                expected = []
                break
            asked = _ask_name(t, row["name"]) if t.endswith(".VN") else row["name"]
            names.append(asked)
            expected += [_expect(t, row["name"], asked, m, row["data"]) for m in metrics]
        if not expected:
            continue
        labels = " và ".join(METRIC_LABELS[m].lower() for m in metrics)
        out.append(EvalQuestion(
            qid=f"hard_cmp_{i}", category="nhieu_dn", grading="numeric_multi",
            question=f"Lập bảng so sánh {labels} năm {year} của {', '.join(names)}.",
            expected_entities=[t.replace(".VN", "") for t in tickers],
            meta={"expected": expected}))

    # --- 3. Hỏi một năm KHÔNG phải năm mới nhất, dạng tóm tắt ---
    for t in ["AMZN", "AAPL", "FPT.VN", "VNM.VN"]:
        rows = _rows(store, t)
        if len(rows) < 2:
            continue
        row = rows[1]["data"]             # năm liền trước năm mới nhất
        metrics = [m for m in ("revenue", "net_income", "total_assets", "stockholders_equity")
                   if row.get(m) is not None]
        asked = _ask_name(t, rows[0]["name"]) if t.endswith(".VN") else rows[0]["name"]
        out.append(EvalQuestion(
            qid=f"hard_oldyear_{t.replace('.VN', '')}", category="nam_cu", grading="numeric_multi",
            question=(f"Tóm tắt tình hình tài chính của {asked} năm {row['fiscal_year']} "
                      "theo gạch đầu dòng: doanh thu, lợi nhuận sau thuế, tổng tài sản, "
                      "vốn chủ sở hữu."),
            expected_entities=[t.replace(".VN", "")],
            meta={"expected": [_expect(t, rows[0]["name"], asked, m, row) for m in metrics]}))

    # --- 4. Ngoại tệ: 2 chỉ tiêu × 2 năm ---
    for t in FOREIGN:
        q = _multi_year(store, t, ["revenue", "net_income"], 2, f"hard_fx_{t}", "ngoai_te")
        if q:
            out.append(q)

    store.close()
    return out
