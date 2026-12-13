"""Công cụ số liệu: tra số liệu một doanh nghiệp, so sánh nhiều doanh nghiệp, sàng lọc toàn thị
trường, và hệ thống đang có gì về một doanh nghiệp.

Tách ra từ tools.py. tools.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.graph.schema import INFRA_RELATIONS, STRUCTURED_RELATIONS
from src.ingest.on_demand import (
    is_text_indexed,
)
from src.ingest.xbrl import METRIC_LABELS
from src.agent.tool_base import _resolution_failure, _resolve, graph, profiles, vectors, vn_reports


# Toán tử cho phép trong bộ lọc sàng lọc. Danh sách trắng, không nhận chuỗi tùy ý.
_OPERATORS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "="}


def lookup_financials(
    company: str,
    metrics: Optional[List[str]] = None,
    years: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Tra số liệu tài chính chính xác từ dữ liệu XBRL đã nạp.

    Đây là công cụ agent PHẢI dùng cho mọi câu hỏi về con số. Số trả về là số doanh
    nghiệp tự khai với SEC, kèm số hiệu bản khai để truy vết.
    """
    # Dùng resolve_company chứ KHÔNG phải resolve_ticker[0].
    #
    # Lỗi cũ: hỏi "Acer" -> trả về doanh thu của MACERICH (bất động sản) với status ok.
    # Nguyên nhân là lấy thẳng ứng viên đầu tiên mà không xét chất lượng khớp. Giờ khớp
    # yếu sẽ ra not_found kèm gợi ý, thay vì một con số đúng gắn nhầm doanh nghiệp.
    resolved = _resolve(company)
    if resolved["status"] != "ok":
        return _resolution_failure(company, resolved)

    best = resolved["best"]
    rows = graph().run(
        """
        MATCH (c:Company {ticker: $ticker})-[:HAS_FINANCIALS]->(fy:FinancialYear)
        WHERE $years IS NULL OR fy.fiscal_year IN $years
        RETURN fy AS data, c.market AS market ORDER BY fy.fiscal_year DESC LIMIT 12
        """,
        ticker=best["ticker"], years=years,
    )
    if not rows:
        return {"status": "no_data", "ticker": best["ticker"], "company": best["name"]}

    market = rows[0].get("market")
    wanted = metrics or list(METRIC_LABELS.keys())
    records = []
    for row in rows:
        data = row["data"]
        entry = {
            "fiscal_year": data.get("fiscal_year"),
            "period_end": data.get("period_end"),
            "accession": data.get("accession"),
            # ⚠️ ĐỒNG TIỀN PHẢI ĐI KÈM TỪNG NĂM.
            #
            # Luật 4b trong ANSWER_PROMPT bảo agent "LUÔN ghi rõ đồng tiền (trường
            # `currency`)" — nhưng công cụ này chưa bao giờ trả trường đó. Với doanh
            # nghiệp Việt Nam thì câu mô tả nguồn có nhắc "đơn vị VND" nên agent đoán
            # được; với TSMC (TWD) và ASML (EUR) thì không có gì cả, và con số đi ra
            # trần trụi — đúng thứ mà luật 4b được viết ra để chặn.
            #
            # Đồ thị có sẵn `currency` cho 100% bản ghi, chỉ là chỗ này không chép sang.
            "currency": data.get("currency"),
            "derived": data.get("derived", []),
        }
        for m in wanted:
            if data.get(m) is not None:
                entry[m] = data[m]
        records.append(entry)

    return {
        "status": "ok",
        "ticker": best["ticker"],
        "company": best["name"],
        "matched_by": best.get("match"),
        # Có nhiều doanh nghiệp cùng khớp mạnh -> nêu ra để agent nói rõ nó đã chọn ai.
        "alternatives": [a["name"] for a in resolved.get("alternatives", [])[:3]],
        # ⚠️ NGUỒN PHẢI ĐÚNG VỚI TỪNG THỊ TRƯỜNG.
        #
        # Trước khi có dữ liệu Việt Nam, chuỗi này được ghi cứng là "khai báo với SEC" và
        # điều đó đúng với mọi doanh nghiệp trong hệ thống. Sau khi thêm VN30 thì không
        # còn đúng nữa: hỏi doanh thu FPT, agent vẫn dẫn nguồn là "XBRL khai báo với SEC"
        # — trong khi FPT không hề nộp hồ sơ nào cho SEC.
        #
        # Con số thì đúng, nguồn thì sai, và không có gì báo lỗi. Đúng loại hỏng mà cả dự
        # án được xây ra để ngăn, chỉ khác là nó nằm ở phần dẫn nguồn chứ không ở con số.
        "source": (
            "Báo cáo tài chính doanh nghiệp niêm yết tại Việt Nam (nguồn VCI), đơn vị VND"
            if market == "VN"
            else "XBRL do doanh nghiệp khai báo với SEC"
        ),
        "years": records,
    }


def compare_financials(
    companies: List[str], metric: str = "revenue", year: Optional[int] = None
) -> Dict[str, Any]:
    """So sánh một chỉ tiêu giữa nhiều doanh nghiệp trong cùng một năm.

    Công cụ này BÁO RÕ doanh nghiệp nào không có số liệu, thay vì lặng lẽ bỏ qua.

    Lý do: không phải doanh nghiệp nào cũng khai đủ mọi chỉ tiêu. Amazon không dùng mã
    ResearchAndDevelopmentExpense — họ gộp vào khoản "Technology and infrastructure".
    Nếu công cụ im lặng bỏ Amazon ra khỏi bảng so sánh chi phí R&D, agent sẽ kết luận
    "Apple chi cho R&D nhiều nhất trong nhóm", một câu SAI mà không ai phát hiện được.
    Trả về danh sách thiếu để agent nói rõ phạm vi so sánh.
    """
    resolved, name_map, unresolved = [], {}, []
    for name in companies:
        # Khớp yếu bị coi như KHÔNG phân giải được. So sánh mà lẫn một doanh nghiệp sai
        # vào bảng còn tệ hơn là thiếu nó: agent sẽ xếp hạng và kết luận trên số của
        # công ty khác mà không ai phát hiện.
        r = _resolve(name)
        # Hạ tầng chết thì dừng hẳn, đừng xếp cả danh sách vào "không phân giải được" —
        # so sánh vài doanh nghiệp trong khi thiếu những doanh nghiệp còn lại là ra một
        # bảng xếp hạng sai mà trông vẫn hoàn chỉnh.
        if r["status"] == "backend_unavailable":
            return _resolution_failure(name, r)
        if r["status"] == "ok":
            best = r["best"]
            resolved.append(best["ticker"])
            name_map[best["ticker"]] = best["name"]
        else:
            unresolved.append(name)

    if not resolved:
        return {"status": "not_found", "query": companies}

    result = graph().run(
        """
        MATCH (c:Company)-[:HAS_FINANCIALS]->(fy:FinancialYear)
        WHERE c.ticker IN $tickers AND fy[$metric] IS NOT NULL
          AND ($year IS NULL OR fy.fiscal_year = $year)
        RETURN c.ticker AS ticker, c.name AS company,
               fy.fiscal_year AS fiscal_year, fy[$metric] AS value,
               coalesce(fy.currency, 'USD') AS currency
        ORDER BY fy.fiscal_year DESC, value DESC
        """,
        tickers=resolved, metric=metric, year=year,
    )
    found = {r["ticker"] for r in result}

    # ⚠️ KHÔNG BAO GIỜ ĐƯỢC XẾP HẠNG SỐ LIỆU KHÁC ĐỒNG TIỀN.
    #
    # Doanh nghiệp ngoài Mỹ khai theo tiền bản địa: Toyota bằng JPY, ASML bằng EUR, TSMC
    # bằng TWD. Câu Cypher ORDER BY value DESC sẽ xếp Toyota (48.036 tỷ JPY) đứng trên
    # Apple (416 tỷ USD) — sai hoàn toàn, vì 48.036 tỷ JPY chỉ khoảng 320 tỷ USD.
    #
    # Hệ thống không có tỷ giá nên KHÔNG quy đổi. Thay vào đó nó nói thật: tách kết quả
    # theo đồng tiền và báo rõ rằng không so sánh trực tiếp được.
    currencies = sorted({r["currency"] for r in result})
    mixed = len(currencies) > 1
    return {
        "status": "ok" if result else "no_data",
        "metric": metric,
        "label": METRIC_LABELS.get(metric, metric),
        "rows": result,
        "currencies": currencies,
        "mixed_currency_warning": (
            "Các doanh nghiệp này báo cáo bằng những đồng tiền khác nhau "
            f"({', '.join(currencies)}). Hệ thống KHÔNG quy đổi tỷ giá, nên không được "
            "xếp hạng hay so sánh trực tiếp các con số này với nhau."
        ) if mixed else None,
        # Hai trường dưới đây để agent nói thật về phạm vi so sánh
        "missing_metric": [
            {"ticker": t, "company": name_map[t]} for t in resolved if t not in found
        ],
        "unresolved_names": unresolved,
    }


def screen_companies(
    filters: List[Dict[str, Any]],
    fiscal_year: int,
    order_by: str = "revenue",
    limit: int = 20,
    currency: str = "USD",
) -> Dict[str, Any]:
    """Sàng lọc toàn bộ ~6.000 doanh nghiệp theo điều kiện số liệu.

    filters: [{"metric": "revenue", "op": "gt", "value": 1e10}, ...]

    Đây là công cụ tận dụng độ phủ rộng của tầng số liệu — trả lời được những câu như
    "doanh nghiệp nào có doanh thu trên 10 tỷ và chi R&D trên 20% doanh thu năm 2024",
    điều mà vector search không bao giờ làm được.

    Tên chỉ tiêu và toán tử đều được kiểm tra với danh sách trắng trước khi ghép vào
    câu Cypher, nên không có đường chèn lệnh.

    ⚠️ BẮT BUỘC LỌC THEO ĐỒNG TIỀN, và đây là lỗi tôi đã sửa ở một chỗ mà bỏ sót ở đây.

    Sau khi hỗ trợ đa tiền tệ, câu hỏi "doanh nghiệp nào doanh thu trên 200 tỷ USD năm
    2024" trả về:

        EC    ECOPETROL S.A.              133.330  <- peso Colombia
        KEP   KOREA ELECTRIC POWER        92.578   <- won Hàn Quốc
        TM    TOYOTA MOTOR                45.095   <- yên Nhật

    Không một doanh nghiệp Mỹ nào lọt vào top 8, vì con số danh nghĩa bằng tiền bản địa
    luôn lớn hơn. Ngưỡng "200 tỷ" trở nên vô nghĩa khi mỗi dòng một đơn vị khác nhau.

    Đây là cùng một lớp lỗi đã được chặn ở compare_financials và ở câu kiểm chứng của
    script 05 — nhưng sửa triệu chứng ở hai nơi mà bỏ sót gốc rễ ở đây thì hệ thống vẫn
    trả lời sai. Mặc định lọc USD; muốn sàng lọc theo đồng tiền khác thì nêu rõ.
    """
    conditions, params = [], {
        "year": int(fiscal_year), "limit": int(limit), "currency": currency,
    }

    for i, f in enumerate(filters):
        metric, op = f.get("metric"), f.get("op", "gt")
        if metric not in METRIC_LABELS or op not in _OPERATORS:
            continue
        params[f"v{i}"] = float(f["value"])
        conditions.append(f"fy.`{metric}` IS NOT NULL AND fy.`{metric}` {_OPERATORS[op]} $v{i}")

    if not conditions:
        return {"status": "invalid_filters", "allowed_metrics": list(METRIC_LABELS.keys())}

    if order_by not in METRIC_LABELS:
        order_by = "revenue"

    rows = graph().run(
        f"""
        MATCH (c:Company)-[:HAS_FINANCIALS]->(fy:FinancialYear)
        WHERE fy.fiscal_year = $year
          AND coalesce(fy.currency, 'USD') = $currency
          AND {' AND '.join(conditions)}
        RETURN c.ticker AS ticker, c.name AS company, c.tier AS tier,
               coalesce(fy.currency, 'USD') AS currency,
               fy.revenue AS revenue, fy.net_income AS net_income,
               fy.`{order_by}` AS order_value
        ORDER BY order_value DESC LIMIT $limit
        """,
        **params,
    )
    return {
        "status": "ok", "fiscal_year": fiscal_year, "currency": currency,
        "matches": len(rows), "rows": rows,
        "note": f"Chỉ xét doanh nghiệp báo cáo bằng {currency}. "
                "Doanh nghiệp dùng đồng tiền khác không nằm trong kết quả này.",
    }


# --------------------------------------------------------------------- tiện ích


def company_coverage(company: str) -> Dict[str, Any]:
    """Cho biết hệ thống đang có gì về một doanh nghiệp — để agent nói thật với người dùng.

    ⚠️ ĐỌC CÁC CON SỐ, ĐỪNG CHỈ ĐỌC `tier`.

    `tier` là thang bậc metrics < text < graph đo độ phủ HỒ SƠ SEC. Nó không nói gì về
    quan hệ sở hữu hay mô tả doanh nghiệp Việt Nam — hai thứ không phải hồ sơ. Bản trước
    chỉ trả `tier` kèm `text_chunks`, và sau khi nạp cổ đông FPT hiện ra tier='graph' với
    text_chunks=0: agent có lý do để tưởng tìm văn bản FPT sẽ ra kết quả.

    Giờ mỗi tầng một con số riêng, cộng một bản tóm tắt bằng lời để agent nhắc lại cho
    người dùng mà không phải tự diễn giải.
    """
    resolved = _resolve(company)
    if resolved["status"] != "ok":
        return _resolution_failure(company, resolved)

    best = resolved["best"]
    ticker = best["ticker"]
    cands = [best] + resolved.get("alternatives", [])
    rows = graph().run(
        """
        MATCH (c:Company {ticker: $ticker})
        OPTIONAL MATCH (c)-[:HAS_FINANCIALS]->(fy:FinancialYear)
        WITH c, count(fy) AS years,
             min(fy.fiscal_year) AS first_year, max(fy.fiscal_year) AS last_year
        OPTIONAL MATCH (c)-[k]-()
          WHERE NOT type(k) IN $infra AND NOT type(k) IN $structured
        WITH c, years, first_year, last_year, count(k) AS knowledge
        OPTIONAL MATCH (c)-[o:OWNED_BY]-()
        RETURN c.tier AS tier, years, first_year, last_year, knowledge,
               count(o) AS ownership
        """,
        ticker=ticker, infra=INFRA_RELATIONS, structured=STRUCTURED_RELATIONS,
    )
    info = rows[0] if rows else {}
    years = info.get("years") or 0
    knowledge = info.get("knowledge") or 0
    ownership = info.get("ownership") or 0
    first, last = info.get("first_year"), info.get("last_year")
    text_chunks = is_text_indexed(ticker, vectors())
    is_vn = ticker.endswith(".VN")
    profile_chunks = profiles().count_for(ticker) if is_vn else 0
    report_chunks = vn_reports().count_for(ticker) if is_vn else 0

    summary = [
        f"số liệu tài chính: {years} năm ({first}–{last})" if years
        else "chưa có số liệu tài chính",
        f"văn bản báo cáo thường niên (10-K, SEC): {text_chunks} đoạn" if text_chunks
        else (f"báo cáo thường niên tiếng Việt: {report_chunks} đoạn" if report_chunks
              else "CHƯA có văn bản báo cáo thường niên"),
        f"quan hệ trích từ hồ sơ: {knowledge}" if knowledge
        else "chưa có quan hệ trích từ hồ sơ",
    ]
    if ownership:
        summary.append(f"quan hệ sở hữu (cổ đông): {ownership} — KHÔNG phải quan hệ kinh doanh")
    if is_vn:
        summary.append("mô tả doanh nghiệp do VCI biên soạn: có" if profile_chunks
                       else "chưa có mô tả doanh nghiệp")

    return {
        "status": "ok",
        "ticker": ticker, "company": best["name"],
        "tier": info.get("tier", "chưa có trong đồ thị"),
        "tier_meaning": "độ phủ HỒ SƠ SEC: metrics < text < graph — không tính quan hệ sở hữu",
        "financial_years": years,
        "year_range": [first, last],
        "text_chunks": text_chunks,
        "knowledge_relations": knowledge,
        "ownership_relations": ownership,
        "profile_chunks": profile_chunks,
        "annual_report_chunks": report_chunks,
        "summary": summary,
        "alternatives": [{"ticker": c["ticker"], "name": c["name"]} for c in cands[1:4]],
    }
