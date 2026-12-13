"""Ghép ngữ cảnh của một con số: năm, chỉ tiêu, doanh nghiệp, rồi xét nó có khớp một con số nguồn không.

Một phần của lớp đối chiếu số, tách ra từ verify.py. verify.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple

from src.ingest.xbrl import METRIC_LABELS
from src.agent.verify_numbers import _sentence_bounds
from src.agent.verify_sources import Fact
from src.agent.verify_entities import _bound_entity, _entities_in
from src.agent.verify_context import (_RELATIVE_YEAR, _LIST_ITEM, _Cell, _cell_at, _clause_bounds,
                                       _is_heading, _mask_citations, _metrics_in, _years_in)


def _inherited(text: str, pos: int,
               lexicon: Optional[Dict[str, List["re.Pattern[str]"]]] = None,
               ) -> Tuple[Set[int], Set[str], Set[str]]:
    """Năm / chỉ tiêu / doanh nghiệp mà một dòng gạch đầu dòng (hoặc hàng bảng) thừa
    hưởng từ tiêu đề ("### Apple" rồi "- Doanh thu 2024: X").

    ⚠️ ĐO TRÊN CÂU TRẢ LỜI THẬT: đây là khuôn trình bày mô hình hay dùng nhất, và bản đầu
    của lớp gắn ngữ cảnh bỏ lọt nó hoàn toàn.

        **1. Năm tài chính 2023:**                     <- năm nằm ở đây
        *   Doanh thu: 60.368.915.511.155,00 VND       <- con số nằm ở đây
        *   Lợi nhuận sau thuế: 8.873.812.416.864,00 VND

        Các doanh nghiệp có doanh thu cao nhất năm 2024:   <- chỉ tiêu và năm ở đây
        1. **Walmart Inc. (WMT):** 642,64 tỷ USD          <- con số ở đây

    Phép thử đột biến trên chính các câu trả lời thật (thay một con số bằng giá trị của
    năm khác / chỉ tiêu khác) cho thấy phần lớn ca lọt là đúng hai khuôn này.

    Chỉ thừa hưởng khi dòng chứa con số là MỤC DANH SÁCH hoặc HÀNG BẢNG, và đi ngược lên
    chỉ qua các mục danh sách / hàng bảng / dòng trống. Gặp một đoạn văn thường thì dừng:
    đoạn kết luận viết sau một danh sách theo năm không thuộc về tiêu đề năm của danh sách
    đó, và gán năm cho nó là tự tạo báo động giả.
    """
    line_start = text.rfind("\n", 0, pos) + 1
    line_end = text.find("\n", pos)
    line = text[line_start: line_end if line_end != -1 else len(text)]
    item = _LIST_ITEM.match(line)
    if not item and not line.lstrip().startswith("|"):
        return set(), set(), set()
    indent = len(item.group(1)) if item else 0

    years: Set[int] = set()
    metrics: Set[str] = set()
    entities: Set[str] = set()
    for prev in reversed(text[:line_start].split("\n")[:-1] if line_start else []):
        if not prev.strip() or prev.lstrip().startswith("|"):
            continue
        prev_item = _LIST_ITEM.match(prev)
        # Mục danh sách thụt ÍT hơn là mục cha: "- Năm 2023" bao lấy "  - Doanh thu: X".
        is_parent = prev_item is not None and len(prev_item.group(1)) < indent
        if _is_heading(prev) or is_parent:
            years = years or _years_in(prev)
            metrics = metrics or _metrics_in(prev)
            entities = entities or (_entities_in(prev, lexicon) if lexicon else set())
            # Dừng ở TIÊU ĐỀ gần nhất. Tiêu đề xa hơn có thể thuộc một phần khác của câu
            # trả lời; chỉ đi tiếp qua mục cha của danh sách lồng nhau.
            if _is_heading(prev) or (years and metrics):
                break
            indent = len(prev_item.group(1))
            continue
        if prev_item is not None:
            continue
        break   # đoạn văn thường -> không thừa hưởng qua nó
    return years, metrics, entities


def _claim_context(text: str, start: int, end: int, cells: List[_Cell],
                   lexicon: Optional[Dict[str, List["re.Pattern[str]"]]] = None,
                   numbers: Optional[List[Tuple[int, float]]] = None,
                   ) -> Tuple[Set[int], Set[str], Set[str], str]:
    """Năm, chỉ tiêu và doanh nghiệp mà câu trả lời gắn cho con số ở [start:end].

    Mệnh đề trước, cả câu sau: "Doanh thu năm 2024 đạt X, lợi nhuận sau thuế đạt Y" thì
    X là doanh thu, Y là lợi nhuận — xét cả câu thì cả hai đều thành "doanh thu hoặc lợi
    nhuận" và mất khả năng bắt nhầm chỉ tiêu. Nhưng "Năm 2024, doanh thu đạt X" thì năm
    nằm ở mệnh đề khác, nên mệnh đề không nêu gì thì lùi ra cả câu.
    """
    cell = _cell_at(cells, start)
    if cell is not None:
        # Năm lấy từ tiêu đề cột và TOÀN HÀNG trừ chính ô này — cột năm không nhất thiết
        # là cột đầu ("| NVIDIA | 2026 | 215,94 |"). Chỉ tiêu thì chỉ lấy từ tiêu đề cột và
        # ô đầu hàng: các ô khác trong hàng là số của chỉ tiêu KHÁC.
        row_rest = cell.row_text[: cell.start - cell.row_start] + " " + \
            cell.row_text[cell.end - cell.row_start:]
        years = _years_in(f"{cell.header} {row_rest}")
        metrics = _metrics_in(f"{cell.header} {cell.row_head}")
        # Doanh nghiệp: ô đầu hàng ("| Apple | 391,04 |") hoặc tiêu đề cột
        # ("| Chỉ tiêu | Apple | Microsoft |").
        entity_text = f"{cell.header} {cell.row_head}"
        entities = _entities_in(entity_text, lexicon) if lexicon else set()
    else:
        low, high = _sentence_bounds(text, start)
        c_low, c_high = _clause_bounds(text, start, low, high)
        clause = text[c_low:start] + " " + text[end:c_high]
        sentence = text[low:start] + " " + text[end:high]
        # Năm đọc trên bản ĐÃ CHE trích dẫn — xem `_mask_citations`.
        masked = _mask_citations(text)
        years = (_years_in(masked[c_low:start] + " " + masked[end:c_high])
                 or _years_in(masked[low:start] + " " + masked[end:high]))
        metrics = _metrics_in(clause) or _metrics_in(sentence)
        entities, entity_text = set(), ""
        if lexicon:
            bound = _bound_entity(text, start, c_low, c_high, lexicon, numbers or [])
            if bound:
                entities, entity_text = {bound}, text[c_low:c_high]
            elif _entities_in(clause, lexicon):
                entities, entity_text = _entities_in(clause, lexicon), clause
            else:
                entities, entity_text = _entities_in(sentence, lexicon), sentence
    # Dòng không tự nêu năm / chỉ tiêu / doanh nghiệp thì thừa hưởng từ tiêu đề.
    if not years or not metrics or not entities:
        up_years, up_metrics, up_entities = _inherited(text, start, lexicon)
        years = years or up_years
        metrics = metrics or up_metrics
        if not entities and up_entities:
            entities = up_entities
            entity_text = _heading_text(text, start)
    if cell is None:
        sentence = text[low:start] + " " + text[end:high]
        if years and _RELATIVE_YEAR.search(sentence):
            years |= {y - 1 for y in years}
    # Khoảng năm ("2021–2025", "từ 2021 đến 2025"): mọi năm ở giữa đều hợp lệ.
    if len(years) >= 2:
        years |= set(range(min(years), max(years) + 1))
    return years, metrics, entities, entity_text


def _heading_text(text: str, pos: int) -> str:
    """Đoạn từ tiêu đề gần nhất tới hết dòng chứa `pos` — nơi để soi tên lạ khi doanh
    nghiệp được thừa hưởng từ tiêu đề. Lấy rộng (cả các mục anh em phía trên) là cố ý:
    soi rộng chỉ làm bộ kiểm dè dặt hơn, không bao giờ làm nó báo nhầm."""
    line_end = text.find("\n", pos)
    line_end = len(text) if line_end == -1 else line_end
    line_start = text.rfind("\n", 0, pos) + 1
    cursor = line_start
    for prev in reversed(text[:line_start].split("\n")[:-1] if line_start else []):
        cursor -= len(prev) + 1
        if prev.strip() and not prev.lstrip().startswith("|") \
                and (_is_heading(prev) or not _LIST_ITEM.match(prev)):
            break
    return text[max(cursor, 0):line_end]


def _compatible(fact: Fact, years: Set[int], metrics: Set[str],
                entities: Set[str] = frozenset(), mentioned: Set[str] = frozenset(),
                unknown_nearby: bool = True) -> bool:
    """Giá trị nguồn này có thể là cái câu trả lời đang nói tới không.

    Thiếu thông tin ở bất kỳ phía nào thì phía đó không ràng buộc — chỉ loại khi CẢ HAI
    phía cùng nói rõ và mâu thuẫn.

    Riêng doanh nghiệp: câu nói rõ chủ thể mà chủ thể đó không sở hữu con số thì là gán
    nhầm — TRỪ KHI chủ thật có thể đang được gọi bằng một tên lạ ngay đó. Hai trường hợp
    đủ căn cứ để loại trừ khả năng ấy:
      · chủ thật được nhắc ĐÂU ĐÓ trong câu trả lời bằng tên nhận ra được (`mentioned`)
        — tức mô hình biết gọi nó đúng tên mà ở đây lại gọi tên khác;
      · chỗ đó KHÔNG có tên riêng lạ nào (`unknown_nearby` = False) — tức không có chỗ
        nào để chủ thật ẩn sau một tên mà từ điển không biết.
    Bản trước chỉ có điều kiện đầu, nên số của một doanh nghiệp trong nhóm so sánh mà câu
    trả lời không nhắc tới thì lọt hết (24% ca đột biến trên câu trả lời thật).
    """
    year_ok = not years or fact.year is None or fact.year in years
    metric_ok = not metrics or fact.metric is None or fact.metric in metrics
    entity_ok = (not entities or fact.entity is None or fact.entity in entities
                 or (fact.entity not in mentioned and unknown_nearby))
    return year_ok and metric_ok and entity_ok


def _describe(fact: Fact) -> str:
    label = METRIC_LABELS.get(fact.metric or "", fact.metric or "một chỉ tiêu khác")
    who = f" của {fact.entity}" if fact.entity else ""
    return f"{label}{who} năm {fact.year}" if fact.year else f"{label}{who}"
