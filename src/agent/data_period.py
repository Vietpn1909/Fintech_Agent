"""Kỳ số liệu của một câu trả lời: mỗi doanh nghiệp, năm tài chính MỚI NHẤT trong dữ liệu
công cụ đã dùng.

Hệ thống chỉ có số liệu NĂM, nên một câu trả lời hôm nay có thể dựa trên số của năm tài
chính kết thúc hơn một năm trước. Người đọc cần thấy điều đó ngay cạnh câu trả lời, không
phải tự suy ra.

⚠️ KHÔNG chèn vào chữ của câu trả lời. Dòng này đi thành một sự kiện riêng của giao diện
(`period`), vì chữ câu trả lời là thứ lớp đối chiếu số và bộ chấm đọc — thêm một dòng đầy
năm vào đó là đổi đầu vào của cả hai. Tách riêng thì chúng không thấy gì thay đổi.

Đọc bằng chính `verify.source_facts`: nó đã biết gắn mỗi con số với doanh nghiệp (trường
`ticker` gần nhất) và năm (`fiscal_year`, `nam_so_lieu`…) — cùng một cách hiểu dữ liệu với
lớp đối chiếu số, không viết thêm một bộ đọc thứ hai.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List

from src.agent.verify import source_facts

MAX_ITEMS = 8


def latest_periods(observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """{"items": [{"ticker", "nam"}...], "them": số doanh nghiệp không liệt kê}."""
    latest: Dict[str, int] = {}
    weight: Dict[str, int] = {}
    # Năm "tương lai" là dữ liệu tự khai sai (đã gặp năm 43465), không phải kỳ số liệu.
    ceiling = time.localtime().tm_year + 1
    for obs in observations or []:
        result = obs.get("result") if isinstance(obs, dict) else None
        if not isinstance(result, (dict, list)):
            continue
        for fact in source_facts(result):
            if fact.entity and fact.year and fact.year <= ceiling:
                latest[fact.entity] = max(latest.get(fact.entity, 0), fact.year)
                weight[fact.entity] = weight.get(fact.entity, 0) + 1
    # Doanh nghiệp mang nhiều số liệu nhất lên trước: hồ sơ Vinamilk kèm 10 doanh nghiệp
    # cùng ngành, xếp theo chữ cái thì chính VNM rơi khỏi danh sách hiển thị.
    order = sorted(latest, key=lambda t: (-weight[t], t))
    items = [{"ticker": t, "nam": latest[t]} for t in order]
    return {"items": items[:MAX_ITEMS], "them": max(0, len(items) - MAX_ITEMS)}
