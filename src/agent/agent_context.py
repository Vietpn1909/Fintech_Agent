"""Thu gọn dữ liệu công cụ cho vừa lời nhắc, và lịch sử hội thoại đưa vào các lượt sau.

Tách ra từ graph_agent.py; graph_agent.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # chỉ cho chú thích kiểu; nạp thật thì thành vòng với graph_agent
    from src.agent.graph_agent import AgentState


def _truncate(obj: Any, limit: int = 3500) -> str:
    """Kết quả công cụ dạng chữ, vừa `limit` ký tự — xem `compact`."""
    data = compact(obj, limit)
    return data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)


# ⚠️ CẮT CHUỖI THÔ LÀ CẮT MẤT ĐÚNG PHẦN QUAN TRỌNG NHẤT.
#
# Phải rút gọn: search_filings trả 6 đoạn × 1.200 ký tự cho MỘT lần gọi, và model local
# chạy cửa sổ 16k — tràn thì LM Studio âm thầm cắt phần ĐẦU, tức cắt mất chỉ dẫn hệ thống.
#
# Nhưng bản trước rút gọn bằng cách cắt chuỗi JSON ở ký tự thứ 9.000. Đo thật:
#     company_brief(FPT)            15.835 ký tự -> khóa `gaps` ("điều hệ thống KHÔNG biết",
#                                   mục mà README gọi là quan trọng nhất) bắt đầu ở 14.978
#     ownership_network(Vinamilk)   10.916 ký tự -> `luu_y_bat_buoc` và `gaps` nằm sau 10.291
#     tra số NVIDIA + tìm văn bản    15.000 ký tự -> nửa số đoạn trích biến mất
# Mô hình không bao giờ thấy những khóa đó, nên không có cách nào làm theo chúng — và
# không có gì báo ra, vì phần còn lại vẫn là dữ liệu hợp lệ.
#
# Cách làm mới: (1) đưa các khóa cảnh báo/kết luận lên ĐẦU mỗi kết quả, (2) khi quá dài
# thì lược bớt PHẦN ĐUÔI của danh sách dài nhất (kết quả tìm kiếm xếp theo điểm, năm tài
# chính xếp mới nhất trước — nên phần đuôi là phần ít giá trị nhất), rồi mới rút ngắn
# những đoạn văn quá dài. Mỗi chỗ lược đều để lại dấu nói rõ đã lược bao nhiêu, để mô hình
# không tưởng phần thiếu là "không có dữ liệu".
_KEEP_FIRST = (
    "status", "hint", "warning", "gaps", "luu_y_bat_buoc", "ket_luan", "ket_luan_kiem_soat",
    "mixed_currency_warning", "missing_metric", "unresolved_names", "relaxed_filter",
    "just_ingested", "vietnam_note", "how_to_read", "ownership_note", "source", "note",
    "muc", "ly_do_khong_xep_muc", "chot_chan", "chua_xet", "ly_do", "tool", "args",
)
# Khóa KHÔNG BAO GIỜ bị lược hay rút ngắn: chúng là chỉ dẫn và kết luận, không phải dữ liệu
# thô — mất chúng là mất đúng thứ ngăn mô hình nói sai.
_PROTECTED = frozenset((
    "status", "hint", "warning", "gaps", "luu_y_bat_buoc", "ket_luan", "ket_luan_kiem_soat",
    "mixed_currency_warning", "missing_metric", "unresolved_names", "how_to_read",
    "ownership_note", "chua_xet", "ly_do_khong_xep_muc", "chot_chan", "vietnam_note",
))
_DROPPED = "[… đã lược {n} mục cuối để vừa ngữ cảnh — KHÔNG có nghĩa là không có dữ liệu]"


def _size(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str))


def _reorder(obj: Any) -> Any:
    """Bản sao sâu, với khóa cảnh báo/kết luận đứng đầu mỗi dict."""
    if isinstance(obj, dict):
        head = [k for k in _KEEP_FIRST if k in obj]
        return {k: _reorder(obj[k]) for k in head + [k for k in obj if k not in head]}
    if isinstance(obj, (list, tuple)):
        return [_reorder(x) for x in obj]
    return obj


def _containers(obj: Any, protected: bool = False, root: bool = False):
    """Mọi danh sách và mọi chuỗi KHÔNG nằm dưới khóa được bảo vệ.

    Danh sách gốc (các lần gọi công cụ) không bao giờ là ứng viên để lược: lược nó là bỏ
    hẳn kết quả của một công cụ.
    """
    if isinstance(obj, dict):
        for key, value in obj.items():
            guard = protected or key in _PROTECTED
            if isinstance(value, str) and not guard:
                yield ("str", obj, key)
            else:
                yield from _containers(value, guard)
    elif isinstance(obj, list):
        if not protected and not root:
            yield ("list", obj, None)
        for i, value in enumerate(obj):
            if isinstance(value, str) and not protected:
                yield ("str", obj, i)
            else:
                yield from _containers(value, protected)


def compact(obj: Any, limit: int) -> Any:
    """Thu gọn dữ liệu công cụ về dưới `limit` ký tự JSON mà không mất khóa cảnh báo.

    Trả về CẤU TRÚC (không phải chuỗi), để lớp đối chiếu số đối chiếu với đúng cái mô
    hình đã thấy chứ không phải với phần đã bị lược.
    """
    data = _reorder(obj)
    dropped: Dict[int, int] = {}
    for _ in range(400):
        if _size(data) <= limit:
            return data
        # Danh sách dài nhất (theo số ký tự) còn lược được -> giữ một nửa phần đầu.
        lists = [c for kind, c, _k in _containers(data, root=True)
                 if kind == "list" and len([x for x in c if not _is_marker(x)]) > 1]
        if lists:
            target = max(lists, key=_size)
            items = [x for x in target if not _is_marker(x)]
            keep = max(1, len(items) // 2)
            dropped[id(target)] = dropped.get(id(target), 0) + len(items) - keep
            target[:] = items[:keep] + [_DROPPED.format(n=dropped[id(target)])]
            continue
        # Hết danh sách để lược -> rút ngắn đoạn văn dài nhất.
        strings = [(c, k) for kind, c, k in _containers(data, root=True)
                   if kind == "str" and len(c[k]) > 300 and not _is_marker(c[k])]
        if not strings:
            break
        parent, key = max(strings, key=lambda ck: len(ck[0][ck[1]]))
        text = parent[key]
        parent[key] = text[: int(len(text) * 0.6)] + " …[đã rút ngắn]"
    # Lối thoát cuối cùng — chỉ tới đây khi chính các khóa được bảo vệ đã quá dài.
    text = json.dumps(data, ensure_ascii=False, default=str)
    return text[:limit] + f"... [đã cắt bớt, còn {len(text) - limit} ký tự]"


def _is_marker(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("[… đã lược ")


# ---------------------------------------------------------------- các khối xử lý


# ⚠️ HỎI TIẾP LÀ CHUYỆN BÌNH THƯỜNG, VÀ NÓ HỎNG THEO KIỂU KHÓ THẤY.
#
# Bản một-lượt trả lời đúng "Doanh thu FPT 2025 là bao nhiêu?" rồi tắc ở câu kế tiếp
# "còn năm trước thì sao?" — không có chủ ngữ thì không biết đang hỏi doanh nghiệp nào.
# Nhưng nó KHÔNG báo lỗi: khối định tuyến vẫn chọn một công cụ, vẫn trả về một câu trả
# lời, chỉ là về một doanh nghiệp nào đó nó tự đoán.
#
# Vì vậy ngữ cảnh phải vào khối ĐỊNH TUYẾN chứ không chỉ khối viết câu: chỗ cần biết
# "FPT" là chỗ chọn tham số cho công cụ. Đưa muộn hơn thì công cụ đã lấy sai dữ liệu rồi.
#
# Chỉ giữ vài lượt gần nhất và cắt ngắn từng lượt. Model local chạy cửa sổ 16k, mà lịch
# sử dài sẽ đẩy chính chỉ dẫn hệ thống ra ngoài cửa sổ — đúng cái bẫy đã mô tả ở
# `_truncate`, chỉ khác nguồn gây tràn.
HISTORY_TURNS = 6
HISTORY_CHARS = 700


def recent_history(state: "AgentState") -> List[Dict[str, str]]:
    turns = [m for m in (state.get("history") or [])
             if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    return turns[-HISTORY_TURNS:]


def history_block(state: "AgentState") -> str:
    """Vài lượt gần nhất dạng chữ, để nhét vào prompt. Rỗng nếu đây là câu đầu phiên."""
    turns = recent_history(state)
    if not turns:
        return ""
    lines = []
    for turn in turns:
        who = "Người dùng" if turn["role"] == "user" else "Trợ lý"
        text = " ".join((turn.get("content") or "").split())[:HISTORY_CHARS]
        lines.append(f"{who}: {text}")
    return "\n".join(lines)


def _routing_input(state: "AgentState") -> str:
    """Câu hỏi kèm ngữ cảnh, và yêu cầu model gỡ tham chiếu trước khi chọn tham số."""
    block = history_block(state)
    if not block:
        return f"User question (may be in Vietnamese):\n{state['question']}"
    return (
        "Earlier turns in this conversation (context only):\n"
        f"{block}\n\n"
        "Latest user question (may be in Vietnamese, and may refer back to the turns "
        f"above by pronoun or ellipsis):\n{state['question']}\n\n"
        "Before choosing tool arguments, resolve every reference to a company, year or "
        "metric using the turns above. If the latest question names no company but an "
        "earlier turn did, use that company."
    )
