"""Công cụ đồ thị: quan hệ quanh một doanh nghiệp và đường đi nhiều bước giữa hai doanh nghiệp.

Tách ra từ tools.py. tools.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.graph.schema import QUERYABLE_RELATIONS
from src.agent.tool_base import _resolution_failure, _resolve, graph

# --------------------------------------------------------------------- truy vấn đồ thị


def _strong(rows: Optional[List[Dict]]) -> List[Dict]:
    """Bỏ node khớp hạng `weak` — loại chỉ trùng chuỗi giữa chừng một từ khác.

    "AMD" nằm trong "Amdocs": lấy node đó làm điểm xuất phát thì mọi đường đi tìm được
    đều nói về sai doanh nghiệp, mà không có dấu hiệu nào báo lỗi.
    """
    return [r for r in (rows or []) if r.get("confidence") != "weak"]


def graph_entity_ambiguity(name: str) -> Optional[Dict[str, Any]]:
    """Trả về mô tả nhập nhằng nếu `name` gọi tên nhiều hơn một doanh nghiệp đã biết.

    ⚠️ KHỚP CHUỖI TRONG ĐỒ THỊ KHÔNG BIẾT GÌ VỀ CHUYỆN TRÙNG MÃ.

    `resolve_graph_entity` tra tên bằng cách khớp chuỗi trực tiếp trong đồ thị, và điều đó
    đúng cho phần lớn trường hợp — node tên "Ministry Of Finance" hay "Daiwa Securities"
    thì chẳng có mã chứng khoán nào để phân giải.

    Nhưng nó mù trước nhóm mã trùng hai sàn. Đo thật: hỏi "Những cổ đông lớn của SAB là
    ai?" thì phép khớp chuỗi trúng node "SAB Biotherapeutics, Inc." (một công ty công
    nghệ sinh học Mỹ), công cụ trả về `no_relations`, và agent kết luận rất trôi chảy
    rằng Sabeco không có cổ đông nào — trong khi dữ liệu sở hữu của SAB.VN nằm sẵn trong
    đồ thị.

    `lookup_financials` và `company_coverage` đều đã báo `ambiguous` cho đúng chuỗi đó.
    Chỉ nhánh đồ thị là tự viết đường phân giải riêng rồi đánh rơi lớp chặn — lần thứ ba
    cùng một kiểu lỗi trong dự án này, sau `search_filings` và `_resolve_vn`.

    Chỉ chặn khi NHẬP NHẰNG, không chặn khi không tìm thấy: rất nhiều thực thể trong đồ
    thị là người và tổ chức, không phải doanh nghiệp niêm yết, và `resolve_company` trả
    về not_found cho chúng là chuyện bình thường.
    """
    resolved = _resolve(name)
    if resolved.get("status") != "ambiguous":
        return None
    return _resolution_failure(name, resolved)


def resolve_graph_entity(name: str, limit: int = 3) -> List[Dict]:
    """Tìm node trong đồ thị từ tên người dùng (hoặc LLM) đưa vào.

    ⚠️ PHÉP CHỨA CHUỖI THUẦN TÚY LÀ KHÔNG ĐỦ — lỗi thật gặp khi chạy đánh giá.

    Agent hỏi đường đi giữa "TSMC" và "Microsoft". Node trong đồ thị tên là
    "Taiwan Semiconductor Manufacturing Company", và "TSMC" KHÔNG phải chuỗi con của nó,
    nên find_entity trả về rỗng và công cụ báo `no_path` — trong khi đường đi
    TSMC -> NVIDIA -> Microsoft nằm sẵn trong đồ thị.

    Thất bại này còn nguy hiểm ở chỗ nó qua mặt được thước đo: câu trả lời vẫn nhắc đủ ba
    cái tên nên recall thực thể chấm 100%, dù năng lực suy luận bắc cầu đã hỏng hoàn toàn.

    Ba mức tra, dừng ở mức nào có kết quả:
      1. Khớp trực tiếp trong đồ thị (chứa chuỗi)
      2. Bảng viết tắt trong ontology: "TSMC" -> "Taiwan Semiconductor Manufacturing Company"
      3. Phân giải qua mã chứng khoán rồi tra lại bằng tên chính thức
    """
    from src.graph.schema import CANONICAL_COMPANIES

    # Bảng viết tắt phải tra TRƯỚC phép khớp trực tiếp.
    # "TSMC" khớp trực tiếp vào "TSMC Arizona Corporation" (công ty con) và "AMD" khớp
    # vào "AMD Zynq SoC" (một sản phẩm) — cả hai đều là tiền tố hợp lệ nhưng sai thực
    # thể. Tên viết tắt đã biết thì phải dùng tên đầy đủ, không để phép khớp chuỗi đoán.
    # Chỉ nhận node khớp CHẮC CHẮN. Node hạng `weak` là loại chỉ trùng chuỗi giữa chừng
    # một từ khác ("AMD" nằm trong "Amdocs") — lấy nó làm điểm xuất phát thì mọi đường đi
    # tìm được đều nói về sai doanh nghiệp, mà không có dấu hiệu nào báo lỗi.
    # ⚠️ PHÂN GIẢI CÓ THẨM QUYỀN PHẢI ĐI TRƯỚC KHỚP CHUỖI.
    #
    # Bản trước khớp chuỗi trong đồ thị trước tiên, và lỗi Acer→Macerich quay lại ngay
    # bằng cửa này: hỏi cổ đông của "Sabeco" thì phép khớp chuỗi trúng node "SABECO
    # SONGTIEN Commerce Joint Stock Company" — một công ty UPCOM nhỏ có chữ SABECO trong
    # tên — rồi trả về quan hệ sở hữu của nó. Không lỗi nào báo ra, chỉ là toàn bộ câu
    # trả lời nói về một doanh nghiệp khác.
    #
    # `resolve_company` đã có ba tầng khớp và lớp chặn nhập nhằng để trả lời đúng câu
    # "Sabeco là mã nào". Khi nó trả lời chắc chắn thì câu trả lời đó thắng, và phép khớp
    # chuỗi chỉ còn là phương án dự phòng cho những thực thể KHÔNG phải doanh nghiệp niêm
    # yết — người, bộ ngành, quỹ — nơi không có mã nào để phân giải.
    resolved = _resolve(name, limit=2)
    if resolved.get("status") == "ok":
        via_resolved = _by_ticker_or_name(resolved, limit)
        if via_resolved:
            return via_resolved

    alias = CANONICAL_COMPANIES.get((name or "").strip().lower())
    if alias:
        via_alias = _strong(graph().find_entity(alias, limit=limit))
        if via_alias:
            return via_alias

    direct = _strong(graph().find_entity(name, limit=limit))
    if direct:
        return direct

    return []


def _by_ticker_or_name(resolved: Dict[str, Any], limit: int = 3) -> List[Dict]:
    """Tìm node đồ thị của doanh nghiệp đã phân giải được: theo mã trước, rồi theo tên.

    Vẫn lọc độ tin cậy ở nhánh tra theo tên — đây là cửa cuối, bỏ sót là lỗi quay lại.
    """
    for candidate in [resolved["best"]] + resolved.get("alternatives", []):
        via_ticker = graph().run(
            """
            MATCH (c:Company)
            WHERE c.ticker = $ticker
              AND EXISTS { MATCH (c)-[r]-() WHERE type(r) <> 'HAS_FINANCIALS' }
            RETURN c.name AS name, labels(c)[0] AS type, c.ticker AS ticker
            LIMIT 1
            """,
            ticker=candidate["ticker"],
        )
        if via_ticker:
            return via_ticker

        # Tên chính thức của SEC thường dài hơn tên trong đồ thị; thử vài từ đầu.
        # Vẫn phải lọc độ tin cậy — đây là cửa cuối cùng, bỏ sót là lỗi quay lại.
        head = " ".join(candidate["name"].split()[:3])
        via_name = _strong(graph().find_entity(head, limit=limit))
        if via_name:
            return via_name

    return []


def graph_neighbors(entity: str, relations: Optional[List[str]] = None, limit: int = 12) -> Dict[str, Any]:
    """Các thực thể nối trực tiếp với một thực thể, kèm câu văn làm bằng chứng.

    Mặc định 12 quan hệ, không phải 30. Mỗi quan hệ mang theo một câu bằng chứng, nên 30
    quan hệ là khoảng 6.000 ký tự đổ vào ngữ cảnh của LLM. Với model chạy local, chi phí
    nạp prompt tỷ lệ thuận với độ dài — và đo thật cho thấy nạp prompt chiếm gần như toàn
    bộ thời gian trả lời. 12 quan hệ đã đủ để lập luận, mà rẻ hơn một nửa.
    """
    if relations:
        # QUERYABLE_ chứ không phải RELATION_NAMES: bộ sau là enum của LLM khi trích
        # xuất, không gồm quan hệ lấy từ nguồn có cấu trúc như OWNED_BY. Lọc bằng nó
        # thì agent xin lọc theo OWNED_BY sẽ bị bỏ lặng lẽ và trả về rỗng.
        relations = [r for r in relations if r in QUERYABLE_RELATIONS]

    ambiguous = graph_entity_ambiguity(entity)
    if ambiguous:
        return ambiguous

    matches = resolve_graph_entity(entity)
    if not matches:
        return {"status": "entity_not_found", "entity": entity,
                "hint": "Thực thể chưa có trong đồ thị. Đồ thị chỉ phủ cụm doanh nghiệp trọng tâm."}

    name = matches[0]["name"]
    rows = graph().neighbors(name, relations=relations, limit=limit)
    # Bằng chứng chỉ cần đủ để người đọc kiểm chứng, không cần cả đoạn văn
    for row in rows:
        if row.get("evidence"):
            row["evidence"] = row["evidence"][:200]
    return {
        "status": "ok" if rows else "no_relations",
        "entity": name, "entity_type": matches[0]["type"],
        "also_matched": [m["name"] for m in matches[1:]],
        "relations": rows,
    }


def graph_path(source: str, target: str, max_hops: int = 3) -> Dict[str, Any]:
    """Chuỗi liên kết giữa hai thực thể — thứ RAG thuần không làm được.

    Vector search chỉ tìm được đoạn văn nhắc tới cả hai thực thể cùng lúc. Khi không có
    đoạn nào như vậy, nó bó tay. Đồ thị thì đi qua các mắt xích trung gian để dựng lại
    chuỗi liên kết, kèm bằng chứng cho từng mắt xích.
    """
    for side in (source, target):
        ambiguous = graph_entity_ambiguity(side)
        if ambiguous:
            return ambiguous

    src = resolve_graph_entity(source, limit=1)
    tgt = resolve_graph_entity(target, limit=1)
    if not src or not tgt:
        return {"status": "entity_not_found",
                "missing": source if not src else target}

    found = graph().path_between(src[0]["name"], tgt[0]["name"], max_hops=max_hops)
    for kind in ("business", "ownership"):
        for path in found[kind]:
            for edge in path["edges"]:
                if edge.get("evidence"):
                    edge["evidence"] = edge["evidence"][:200]
                # Đồ thị lưu tỷ lệ sở hữu dạng PHÂN SỐ (0.0885 = 8,85%). Trả thẳng ra thì
                # mô hình có thể viết "0,09%", và nếu nó quy đổi đúng thành "8,85%" thì
                # lớp đối chiếu số lại không thấy 8,85 trong nguồn. Đổi sẵn ở đây.
                fraction = edge.pop("percent", None)
                if fraction is None:
                    edge.pop("as_of", None)
                else:
                    edge["ty_le_so_huu_pct"] = round(float(fraction) * 100, 2)
    business, ownership = found["business"], found["ownership"]
    return {
        "status": "ok" if (business or ownership) else "no_path",
        "source": src[0]["name"], "target": tgt[0]["name"],
        # Đọc trường `edges`, không đọc thứ tự node: mỗi cạnh ghi rõ ai là `source`, ai là
        # `target`. Đi dọc đường thì nhiều cạnh NGƯỢC chiều đi — xem `_chain_text`.
        "how_to_read": ("Mỗi cạnh: `source` —relation→ `target` là chiều thật của quan hệ. "
                        "Ví dụ NVIDIA —SUPPLIED_BY→ TSMC nghĩa là NVIDIA được TSMC cung "
                        "cấp, KHÔNG phải ngược lại. Trong `chain`, mũi tên ← nghĩa là cạnh "
                        "đó ngược chiều đọc."),
        # Hai danh sách RIÊNG: đường qua quan hệ kinh doanh trích từ hồ sơ, và đường chỉ
        # gồm cạnh sở hữu. Cái sau chỉ nói hai bên có chung cổ đông — luật 4c.
        "business_paths": business,
        "ownership_paths": ownership,
        "ownership_note": ("Đường trong `ownership_paths` chỉ gồm cạnh OWNED_BY: hai doanh "
                           "nghiệp có CHUNG cổ đông (thường là quỹ), KHÔNG phải quan hệ làm "
                           "ăn.") if ownership else None,
    }
