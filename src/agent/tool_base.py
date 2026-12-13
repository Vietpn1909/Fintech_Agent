"""Nền chung của các công cụ: kết nối Neo4j, Qdrant (nạp chậm, dùng chung một bản), phân giải tên
doanh nghiệp, báo tiến độ khi phải tự nạp báo cáo.

Tách ra từ tools.py. tools.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Callable, Dict, Optional

from src.graph.store import GraphStore
from src.ingest.on_demand import (
    BackendUnavailable, resolve_company,
)
from src.vector.store import (
    VN_PROFILE_COLLECTION, VN_REPORT_COLLECTION, VN_REPORT_DIM, VN_REPORT_MODEL,
    VectorStore,
)


# Câu nhắc gửi kèm mọi kết quả "không tìm thấy doanh nghiệp".
#
# Không chỉ để hiển thị: nó nói thẳng với khối suy xét rằng đây là kết luận DỨT ĐIỂM.
# Thiếu nó, agent thấy công cụ trả về not_found sẽ tưởng mình chọn nhầm công cụ rồi thử
# tiếp công cụ khác cho cùng cái tên — đo thật một lần lặp như vậy tốn 105 giây, mà kết
# quả không thể khác được vì cái tên đó vốn không có trong dữ liệu SEC.
_NOT_IN_SEC_HINT = (
    "Doanh nghiệp này KHÔNG có trong dữ liệu SEC. Gọi thêm công cụ khác cho cùng cái "
    "tên đó cũng vô ích — hãy trả lời ngay rằng hệ thống không có dữ liệu, và nêu các "
    "gợi ý nếu có."
)

# Kênh báo tiến độ tới giao diện, do khối thực thi (`node_execute`) đặt trong lúc chạy một
# công cụ. Lần đầu hỏi về một doanh nghiệp Mỹ chưa có văn bản, `search_filings` phải tải
# và lập chỉ mục 10-K mất 36–45 giây — không báo thì người dùng nhìn một vòng quay không
# lời giải thích và tưởng hệ thống treo. Bộ đánh giá và dòng lệnh không đặt gì: kênh rỗng.
PROGRESS: ContextVar[Optional[Callable[[Dict[str, Any]], None]]] = ContextVar(
    "tool_progress", default=None)
INGEST_EXPECTED_SECONDS = {"40-F": 60}   # đo trên 24 hồ sơ thật: trung vị 54 giây, lâu nhất 70
INGEST_DEFAULT_SECONDS = 40


def _progress(event: Dict[str, Any]) -> None:
    """Báo một sự kiện tiến độ. Phần phụ: hỏng thì bỏ qua, không làm hỏng công cụ."""
    hook = PROGRESS.get()
    if callable(hook):
        try:
            hook(event)
        except Exception:  # noqa: BLE001
            pass

_graph: Optional[GraphStore] = None
_vectors: Optional[VectorStore] = None
_profiles: Optional[VectorStore] = None
_vn_reports: Optional[VectorStore] = None


def graph() -> GraphStore:
    global _graph
    if _graph is None:
        _graph = GraphStore()
    return _graph


def vectors() -> VectorStore:
    global _vectors
    if _vectors is None:
        _vectors = VectorStore()
    return _vectors


def profiles() -> VectorStore:
    """Kho mô tả doanh nghiệp Việt Nam — collection riêng, xem VN_PROFILE_COLLECTION."""
    global _profiles
    if _profiles is None:
        _profiles = VectorStore(collection=VN_PROFILE_COLLECTION)
        # Dùng chung bộ nhúng với kho 10-K: cùng một model, nạp hai lần chỉ tốn RAM.
        _profiles.embedder = vectors().embedder
    return _profiles


def vn_reports() -> VectorStore:
    """Kho báo cáo thường niên Việt Nam.

    KHÔNG dùng chung bộ nhúng với kho 10-K như `profiles()`: kho này chạy model đa ngữ
    khác hẳn. Dùng nhầm model để nhúng câu hỏi thì Qdrant vẫn nhận (cùng 384 chiều) và
    vẫn trả về kết quả — chỉ là kết quả vô nghĩa, không có lỗi nào báo ra.
    """
    global _vn_reports
    if _vn_reports is None:
        _vn_reports = VectorStore(
            collection=VN_REPORT_COLLECTION, model_name=VN_REPORT_MODEL, dim=VN_REPORT_DIM
        )
    return _vn_reports


# --------------------------------------------------------------------- tra cứu số liệu


def _resolve(name: str, **kwargs: Any) -> Dict[str, Any]:
    """Phân giải tên, và biến sự cố hạ tầng thành một TRẠNG THÁI RIÊNG.

    Không có lớp này thì mọi công cụ đều báo `not_found` khi cơ sở dữ liệu chết, và agent
    nói với người dùng rằng hệ thống không có dữ liệu — xem chú thích ở
    `BackendUnavailable`.
    """
    try:
        return resolve_company(name, **kwargs)
    except BackendUnavailable as exc:
        return {"status": "backend_unavailable", "query": name, "error": str(exc)}


def _resolution_failure(query, resolved: Dict[str, Any]) -> Dict[str, Any]:
    """Biến một lần phân giải KHÔNG thành công thành kết quả công cụ nói rõ vì sao.

    Hai lý do khác hẳn nhau, và agent phải phản ứng khác nhau:

      not_found  không có doanh nghiệp nào tên như vậy -> nói thẳng là không có dữ liệu
      ambiguous  có nhiều hơn một doanh nghiệp khớp (mã trùng giữa sàn Mỹ và sàn Việt
                 Nam) -> HỎI LẠI người dùng, tuyệt đối không tự chọn một bên

    Gộp hai trường hợp này làm một là quay lại đúng lỗi đã sửa: im lặng chọn bừa.
    """
    # Sự cố hạ tầng KHÔNG được trình bày như thiếu dữ liệu.
    if resolved.get("status") == "backend_unavailable":
        return {
            "status": "backend_unavailable",
            "query": query,
            "error": resolved.get("error", ""),
            # Phải nói rõ đây là kết luận DỨT ĐIỂM, y như `_NOT_IN_SEC_HINT`. Thiếu câu
            # đó, agent tưởng mình gọi sai rồi gọi lại đúng công cụ ấy — đo thật: hai
            # lần thử lại vô ích trước khi chịu trả lời.
            "hint": ("Cơ sở dữ liệu tạm thời không truy cập được. Gọi lại công cụ này "
                     "hay bất kỳ công cụ nào khác đều sẽ hỏng y như vậy — hãy trả lời "
                     "NGAY. TUYỆT ĐỐI không nói với người dùng rằng hệ thống không có "
                     "dữ liệu về doanh nghiệp này; hãy nói rõ đây là sự cố kỹ thuật "
                     "tạm thời và đề nghị thử lại sau."),
        }
    if resolved.get("status") == "ambiguous":
        return {
            "status": "ambiguous",
            "query": query,
            "options": [
                {"ticker": o["ticker"], "company": o["name"],
                 "market": o.get("market", "US")}
                for o in resolved.get("options", [])
            ],
            "hint": resolved.get("hint", ""),
        }
    return {
        "status": "not_found",
        "query": query,
        "suggestions": [s["name"] for s in resolved.get("suggestions", [])],
        "hint": _NOT_IN_SEC_HINT,
    }
