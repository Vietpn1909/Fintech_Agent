"""Con số trong dữ liệu nguồn: gom mọi giá trị công cụ trả về, gắn với doanh nghiệp, năm, chỉ tiêu.

Một phần của lớp đối chiếu số, tách ra từ verify.py. verify.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

from typing import Any, List, NamedTuple, Optional

from src.ingest.xbrl import METRIC_LABELS
from src.agent.verify_numbers import Signed, numbers_in

# --- Nguồn gốc của từng con số nguồn ----------------------------------------------------
#
# ⚠️ "CON SỐ CÓ TRONG NGUỒN" LÀ CHƯA ĐỦ — NÓ PHẢI CÓ TRONG NGUỒN ĐÚNG CHỖ.
#
# Bản trước chỉ hỏi: con số trong câu trả lời có trùng BẤT KỲ giá trị nào công cụ trả về
# không. Nghe chặt, nhưng một lần `lookup_financials` đã trả 8–12 năm × 14 chỉ tiêu, tức
# 80–130 giá trị cỡ tỷ; mỗi giá trị cho một khoảng ±1%, gộp lại phủ gần nửa dải số. Đo
# trên dữ liệu thật, làm lệch 3–30% một con số có thật rồi đưa vào câu trả lời:
#
#     FPT        33–40% số sai được chấm là "đã đối chiếu"
#     NVIDIA     44–46%
#     Vinamilk   34–46%
#
# Và một lỗi còn tệ hơn thì lọt 100%: GÁN NHẦM. "Doanh thu năm 2024 là X" trong khi X là
# doanh thu năm 2022, hay lợi nhuận hoạt động bị gọi là lợi nhuận ròng — con số có thật,
# chỉ là của năm khác, chỉ tiêu khác. Đây đúng là loại sai mà mô hình hay mắc nhất khi
# ngữ cảnh có cả bảng nhiều năm.
#
# Nên mỗi con số nguồn giờ mang theo NĂM và CHỈ TIÊU của nó (đọc từ cấu trúc JSON), và
# mỗi con số trong câu trả lời mang theo năm và chỉ tiêu mà CÂU CHỨA NÓ nói tới. Chỉ chấp
# nhận khi có một giá trị nguồn khớp cả độ lớn lẫn ngữ cảnh.
#
# Vẫn giữ nguyên tắc rộng tay khi chấp nhận: thiếu thông tin ở BẤT KỲ phía nào (câu không
# nêu năm, nguồn là văn xuôi không rõ năm) thì phía đó không ràng buộc gì. Chỉ báo khi cả
# hai phía đều nói rõ và chúng mâu thuẫn nhau.


_METRIC_KEYS = frozenset(METRIC_LABELS)
_YEAR_KEYS = ("fiscal_year", "year", "nam", "nam_so_lieu")


class Fact(NamedTuple):
    """Một con số nguồn: độ lớn, dấu (+1/-1/0 không rõ), năm, chỉ tiêu, doanh nghiệp."""
    magnitude: float
    sign: int
    year: Optional[int]
    metric: Optional[str]
    entity: Optional[str] = None     # mã doanh nghiệp sở hữu con số, nếu biết


def source_facts(obj: Any, acc: Optional[List[Fact]] = None,
                 year: Optional[int] = None, metric: Optional[str] = None,
                 entity: Optional[str] = None) -> List[Fact]:
    """Mọi con số trong dữ liệu công cụ, kèm dấu, năm và chỉ tiêu nếu biết chắc.

    Số trong dữ liệu có cấu trúc (JSON từ Neo4j) mang dấu thật: -18756000000 là lỗ.
    Số đọc ra từ CHUỖI — đoạn văn 10-K, câu hỏi — được coi là không rõ dấu, vì văn xuôi
    viết "a loss of $18.8 billion" với con số dương. Đem chúng ra so dấu là tự tạo báo
    động giả. Chúng cũng không mang năm hay chỉ tiêu.

    Chuỗi được đọc bằng chính bộ đọc của câu trả lời, KỂ CẢ từ chỉ bậc độ lớn: đoạn văn
    10-K viết "$17.7 billion", còn câu trả lời viết "17,7 tỷ USD".

    DOANH NGHIỆP lấy từ trường `ticker` của dict gần nhất bao quanh con số.
    NĂM lấy từ khóa `fiscal_year` (hoặc tương đương) của dict gần nhất bao quanh con số.
    CHỈ TIÊU lấy từ chính khóa của con số (`revenue`), hoặc từ khóa của nút cha gần nhất
    (`trend.revenue.last_value`, `xep_hang.revenue.gia_tri`), hoặc từ trường `metric` của
    dict bao quanh (`compare_financials` trả `metric: revenue` cùng các dòng `value`).
    """
    if acc is None:
        acc = []
    if isinstance(obj, bool):
        return acc
    if isinstance(obj, (int, float)):
        acc.append(Fact(abs(float(obj)), (obj > 0) - (obj < 0), year, metric, entity))
    elif isinstance(obj, str):
        for value, _token in numbers_in(obj):
            acc.append(Fact(abs(value), 0, None, None))
    elif isinstance(obj, dict):
        if isinstance(obj.get("ticker"), str) and obj["ticker"].strip():
            entity = obj["ticker"].strip().upper()
        for key in _YEAR_KEYS:
            value = obj.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) \
                    and 1900 <= value <= 2100:
                year = int(value)
                break
        if obj.get("metric") in _METRIC_KEYS:
            metric = obj["metric"]
        for key, value in obj.items():
            # Năm ghi ở khóa CẶP ĐÔI: hồ sơ tự động viết `trend.revenue` thành
            # {first_year: 2021, first_value: …, last_year: 2025, last_value: …}. Không
            # ghép cặp thì cả hai giá trị "không rõ năm" và lọt mọi phép kiểm năm — đo thật:
            # doanh thu Amazon 2025 được viết là "năm 2024" mà vẫn qua.
            own_year = year
            if isinstance(key, str) and key.endswith("_value"):
                paired = obj.get(key[: -len("_value")] + "_year")
                if isinstance(paired, int) and not isinstance(paired, bool) \
                        and 1900 <= paired <= 2100:
                    own_year = paired
            source_facts(value, acc, own_year, key if key in _METRIC_KEYS else metric, entity)
    elif isinstance(obj, (list, tuple, set)):
        for value in obj:
            source_facts(value, acc, year, metric, entity)
    return acc


def source_values(obj: Any, acc: Optional[List[Signed]] = None) -> List[Signed]:
    """(độ lớn, dấu) của mọi con số nguồn — dạng rút gọn của `source_facts`."""
    out = [(f.magnitude, f.sign) for f in source_facts(obj)]
    if acc is not None:
        acc.extend(out)
        return acc
    return out
