"""Đối chiếu mọi con số trong câu trả lời với dữ liệu công cụ đã trả về.

VÌ SAO PHẢI CÓ BƯỚC NÀY

Cả dự án được xây quanh một lời hứa: *số liệu không bao giờ đi qua mô hình ngôn ngữ*.
Lời hứa đó đúng ở khâu LẤY số — `lookup_financials` đọc thẳng Neo4j, không gọi LLM.

Nhưng CÂU TRẢ LỜI CUỐI thì vẫn do mô hình viết. Nó nhận con số đúng rồi tự gõ ra một
đoạn văn, và không có gì kiểm lại đoạn văn đó. Đo trên 37 câu trả lời thật của bộ đánh
giá, có hai lỗi lọt qua:

  1. CHÉP SAI SỐ.  Công cụ đưa cho mô hình 180.683.000.000 (lợi nhuận gộp Apple FY2024).
     Mô hình viết ra 119.100.000.000. Số nằm sẵn trong ngữ cảnh, chép lại vẫn sai.

  2. SAI BẬC ĐỘ LỚN.  Doanh thu TSMC là 2.894.307.700.000 TWD. Mô hình viết
     "2.894.307,70 tỷ TWD" — gấp 1.000 lần. Nó có kèm số thô đúng trong ngoặc nên bộ
     đánh giá chấm ĐẠT, nhưng người đọc thì đọc con số sai.

Bộ đánh giá không bắt được ca (2) vì nó chỉ dò xem con số kỳ vọng có xuất hiện hay
không — nó không hỏi ngược lại: "những con số KHÁC trong câu trả lời từ đâu ra?"

BA LOẠI LỖI, BA CÁCH BẮT

  không có nguồn   độ lớn của con số không khớp BẤT KỲ giá trị nào công cụ trả về
  gán nhầm         độ lớn khớp, nhưng giá trị đó là của NĂM khác hoặc CHỈ TIÊU khác với
                   điều câu trả lời nói ("doanh thu 2024" mà số là doanh thu 2022)
  sai dấu          khớp cả độ lớn lẫn ngữ cảnh, nhưng câu trả lời nói LÃI trong khi nguồn
                   ghi LỖ (hoặc ngược lại)

Loại thứ hai là lỗ hổng lớn nhất của bản trước, xem chú thích ở `source_facts`.

Loại thứ hai từng là điểm mù có chủ ý. Bộ đọc chỉ bắt chữ số nên dấu trừ rơi mất, và so
có dấu thì báo nhầm ngay một câu trả lời hoàn toàn đúng ("Intel lỗ -18.756.000.000").
Bản đầu chọn so theo độ lớn cho an toàn, chấp nhận mù dấu. Bản này đọc dấu từ CHỮ quanh
con số — dấu trừ đứng sát, hoặc các từ "lỗ", "âm", "loss" đứng trước trong cùng câu —
nên bắt được sai dấu mà không quay lại báo nhầm.

NGUYÊN TẮC: RỘNG TAY KHI CHẤP NHẬN, CHẶT TAY KHI BÁO ĐỘNG

Một cảnh báo sai làm người dùng mất tin vào cả những cảnh báo đúng. Nên:

  · mỗi cụm số được thử MỌI cách hiểu hợp lý (dấu chấm là ngăn cách hay thập phân, có
    kèm "tỷ"/"nghìn tỷ" hay không), và chỉ báo khi KHÔNG cách hiểu nào khớp nguồn;
  · câu hỏi cũng tính là nguồn — "doanh thu trên 200 tỷ USD" thì con số 200 trong câu
    trả lời là nhắc lại điều kiện;
  · số lấy từ VĂN XUÔI (đoạn 10-K, câu hỏi) được coi là không rõ dấu, nên không bao giờ
    sinh cảnh báo sai dấu. Chỉ số từ dữ liệu có cấu trúc — nơi dấu là sự thật — mới được
    đem ra so dấu.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

# Chuyển sang src/agent/verify_numbers.py; nhập lại để `from src.agent.verify import ...` cũ vẫn chạy.
from src.agent.verify_numbers import (  # noqa: F401
    _SCALES,
    _TOKEN,
    MIN_MAGNITUDE,
    MIN_MAGNITUDE_WITH_UNIT,
    _MONEY_AFTER,
    TOLERANCE,
    Signed,
    _NEGATIVE_WORDS,
    _POSITIVE_WORDS,
    _NEGATIVE_AFTER,
    _SENTENCE_BREAKS,
    _readings,
    _scale_after,
    _scan,
    numbers_in,
    _is_negative,
    PERCENT_TOLERANCE,
    _PERCENT_POOL,
    _PERCENT_AFTER,
    _sentence_bounds,
)
# Chuyển sang src/agent/verify_sources.py; nhập lại để `from src.agent.verify import ...` cũ vẫn chạy.
from src.agent.verify_sources import (  # noqa: F401
    _METRIC_KEYS,
    _YEAR_KEYS,
    Fact,
    source_facts,
    source_values,
)
# Chuyển sang src/agent/verify_context.py; nhập lại để `from src.agent.verify import ...` cũ vẫn chạy.
from src.agent.verify_context import (  # noqa: F401
    _YEAR_IN_TEXT,
    _YEARLIKE,
    _RELATIVE_YEAR,
    _PROFITS,
    _METRIC_PHRASES,
    _PHRASE_RE,
    _CITATIONS,
    _strip_citations,
    _mask_citations,
    _years_in,
    _metrics_in,
    _Cell,
    _UNIT_IN_PARENS,
    _NOT_A_SCALE,
    _header_scale,
    _table_cells,
    _cell_at,
    _clause_bounds,
    _LIST_ITEM,
    _is_heading,
    _unit_of,
)
# Chuyển sang src/agent/verify_entities.py; nhập lại để `from src.agent.verify import ...` cũ vẫn chạy.
from src.agent.verify_entities import (  # noqa: F401
    _LEGAL_SUFFIX,
    _GENERIC_HEAD,
    _short_name,
    _lexicon,
    _entities_in,
    _entity_mentions,
    _RESPECTIVELY,
    _OTHER_COMPANY_HINT,
    _METRIC_WORDS,
    _BINDS_TO_NEXT,
    _OWNED_BY_NEXT,
    _COMPARATIVE_BEFORE,
    _bound_entity,
    _COMMON_CAPS,
    _unknown_names,
)
# Chuyển sang src/agent/verify_claims.py; nhập lại để `from src.agent.verify import ...` cũ vẫn chạy.
from src.agent.verify_claims import (  # noqa: F401
    _inherited,
    _claim_context,
    _heading_text,
    _compatible,
    _describe,
)


def check_answer(answer: str, observations: Any, question: str = "") -> Dict[str, Any]:
    """Đối chiếu câu trả lời với nguồn.

    Trả về {"ok", "checked", "unverified": [{"text", "readings", "reason", ...}]}, trong
    đó `reason` là:
        not_in_source     không giá trị nguồn nào khớp độ lớn
        context_mismatch  có giá trị khớp độ lớn nhưng của NĂM / CHỈ TIÊU / DOANH NGHIỆP
                          khác với câu trả lời nói — kèm `actually` cho biết nó thật ra là gì
        sign_mismatch     khớp cả độ lớn lẫn ngữ cảnh, nhưng lãi/lỗ bị đảo
        percent_not_in_source
    """
    answer = answer or ""
    facts = source_facts(observations)
    facts += [Fact(abs(v), 0, None, None) for v, _t in numbers_in(question)]

    def matching(magnitude: float, unit: float = 0.0) -> List[Fact]:
        """Giá trị nguồn khớp `magnitude`, với sai số = max(1%, NỬA đơn vị chữ số cuối).

        ⚠️ Nửa đơn vị là phần làm tròn mà chính con số tự khai. Đo thật trên bộ câu khó:
        lợi nhuận Intel -267 triệu USD được viết "-0,27 tỷ USD" — đúng quy ước làm tròn
        hai chữ số mà lời nhắc yêu cầu, nhưng lệch 1,1%, vượt sai số 1% — và bị báo là
        số không có nguồn, buộc viết lại một câu trả lời đúng. Viết "0,27 tỷ" chỉ khẳng
        định chính xác tới ±0,005 tỷ, nên −267 triệu là khớp.
        """
        return [f for f in facts
                if abs(magnitude - f.magnitude)
                <= max(TOLERANCE * max(f.magnitude, 1.0), 0.5 * unit)]

    def signs_of(magnitude: float) -> Optional[Set[int]]:
        """Dấu của mọi giá trị nguồn khớp độ lớn này. None nghĩa là không khớp gì."""
        found = {f.sign for f in matching(magnitude)}
        return found or None

    cells = _table_cells(answer)
    lexicon = _lexicon(observations)
    # Doanh nghiệp được nhắc ở BẤT KỲ đâu trong câu trả lời bằng tên nhận ra được — chỉ
    # những doanh nghiệp này mới đủ căn cứ để nói "con số này gán nhầm chủ thể".
    mentioned = _entities_in(answer, lexicon)

    # Gom theo TỪNG LẦN XUẤT HIỆN chứ không theo chuỗi: cùng một con số có thể xuất hiện
    # hai chỗ, một chỗ nói lãi một chỗ nói lỗ, một chỗ nói 2024 một chỗ nói 2023.
    occurrences: Dict[Tuple[str, int], Dict[str, Any]] = {}
    small: Dict[Tuple[str, int], List[Fact]] = {}
    for value, token, start, end in _scan(answer):
        # ⚠️ PHẦN TRĂM ĐÃ CÓ NHÁNH RIÊNG — nhánh này phải tránh ra.
        #
        # `_readings` cố ý trả về MỌI cách hiểu một chuỗi số, nên "96,62985909861554%"
        # cho cả 96,63 lẫn 9.662.985.909.861.554 (coi dấu phẩy là ngăn nghìn). Cách hiểu
        # thứ hai vượt ngưỡng một triệu nên rơi vào nhánh này, không khớp gì trong nguồn,
        # và bị báo là số bịa — trong khi 96,63% có sẵn trong dữ liệu.
        if _PERCENT_AFTER.match(answer[end: end + 12]):
            continue
        # Ô bảng không ghi bậc độ lớn thì THÊM một cách đọc nhân bậc ở tiêu đề cột — xem
        # `_table_cells`. THÊM chứ không THAY: trong cột "Doanh thu (tỷ USD)" mô hình vẫn
        # hay viết cả số đầy đủ "215,94 (215.938.000.000 USD)". Thay thì con số đầy đủ
        # bị nhân thêm một tỷ lần và bị báo là bịa — đo được khi rà lại bản đầu.
        multiplier = _scale_after(answer, end) or 1.0
        candidates = [(value, _unit_of(token, value, multiplier))]
        cell = _cell_at(cells, start)
        if (cell is not None and not cell.is_header and cell.scale
                and _scale_after(answer, end) is None and not _YEARLIKE.fullmatch(token)):
            candidates.append((value * cell.scale, _unit_of(token, value, 1.0) * cell.scale))
        has_unit = bool(_MONEY_AFTER.match(answer[end: end + 14]))
        floor = MIN_MAGNITUDE_WITH_UNIT if has_unit else MIN_MAGNITUDE
        for reading, unit in candidates:
            if abs(reading) < floor:
                # ⚠️ Cách đọc NHỎ HƠN ngưỡng vẫn có thể là cách đọc ĐÚNG: "EPS 7,17 USD"
                # cho {717; 7,17}, chỉ 717 vượt ngưỡng nên chỉ nó được đem so, không khớp,
                # và một EPS đúng bị báo là bịa (lỗi có từ bản đầu, bắt được khi chạy thật
                # với Amazon). Nên cách đọc nhỏ vẫn được tính là căn cứ — nhưng CHỈ khi khớp
                # một giá trị EPS có cấu trúc. Cho khớp với mọi số nhỏ trong nguồn (tỷ lệ,
                # phần trăm, số năm…) thì một khoản cổ tức bịa sẽ luôn "trùng" thứ gì đó.
                small.setdefault((token, start), []).extend(
                    f for f in matching(abs(reading)) if f.metric == "eps_diluted")
                continue
            occ = occurrences.setdefault(
                (token, start), {"start": start, "end": end, "readings": set(), "facts": [],
                                 "tight": [], "magnitude": abs(reading)}
            )
            occ["readings"].add(reading)
            loose = matching(abs(reading), unit)
            occ["facts"].extend(loose)
            # ⚠️ KHỚP THEO ĐÚNG ĐỘ CHÍNH XÁC CỦA CON SỐ ĐƯỢC VIẾT. Sai số 1% đủ để chấp nhận
            # một con số làm tròn, nhưng quá rộng để phân biệt hai giá trị nguồn gần nhau:
            # doanh thu 2024 của Walmart (642,64 tỷ) và Amazon (637,96 tỷ) chênh 0,73%, nên
            # tráo cho nhau thì cả hai vẫn "khớp". Viết "637,96 tỷ" là đã nói chính xác tới
            # 0,01 tỷ — chỉ Amazon khớp ở độ chính xác đó. Giá trị khớp CHẶT được ưu tiên khi
            # xét năm / chỉ tiêu / doanh nghiệp; không có thì lùi về sai số 1% như cũ, nên
            # cách này không thể sinh thêm báo động "không có nguồn" nào.
            tight = [f for f in loose
                     if abs(abs(reading) - f.magnitude) <= unit + 1e-9 * f.magnitude]
            if tight:
                occ["tight"].extend(tight)
                occ["magnitude"] = abs(reading)
    for key, facts_small in small.items():
        if key in occurrences:
            occurrences[key]["facts"].extend(facts_small)

    # ⚠️ CHỦ THỂ MẶC ĐỊNH. Câu trả lời về MỘT doanh nghiệp hay viết "**Số liệu năm 2025:**
    # * Doanh thu: X" — tên doanh nghiệp chỉ nằm ở đoạn mở đầu, không ở tiêu đề hay câu
    # chứa số. Không có chủ thể mặc định thì mọi con số như vậy đều "không rõ doanh nghiệp"
    # và số của một doanh nghiệp khác trong nhóm so sánh lọt qua (13% ca đột biến thật).
    # Chỉ dùng khi câu trả lời nhắc ĐÚNG MỘT doanh nghiệp, và nhắc TRƯỚC con số; câu chứa
    # số mà có từ ám chỉ doanh nghiệp khác ("doanh nghiệp đứng thứ hai có doanh thu X") thì
    # không áp — đó là câu nói đúng về một doanh nghiệp không nêu tên.
    primary: Optional[Tuple[str, int]] = None
    if len(mentioned) == 1:
        first = _entity_mentions(answer, lexicon)
        if first:
            primary = (next(iter(mentioned)), first[0][1])

    # Con số của từng lần xuất hiện, theo vị trí — để gắn số với doanh nghiệp trong câu
    # "A và B lần lượt đạt X và Y" (xem `_bound_entity`).
    numbers = [(occ["start"], occ["magnitude"]) for occ in occurrences.values()]
    # Tên riêng người dùng đã gõ trong câu hỏi mà từ điển không nhận ra: nếu chúng xuất
    # hiện ngay chỗ đang xét thì chủ thật có thể đang được gọi bằng tên đó.
    user_names = {
        m.group().lower() for m in re.finditer(r"[\w&'-]+", question or "")
        if m.group()[0].isupper() and m.group().lower() not in _COMMON_CAPS
        and not _entities_in(m.group(), lexicon)
    }

    # --- Phần trăm ---
    #
    # Một phần trăm được coi là có căn cứ nếu: (a) nó CÓ trong dữ liệu nguồn, hoặc (b) nó
    # suy ra được từ những con số nằm ngay trong cùng câu — tức là câu trả lời đã bày sẵn
    # phép tính cho người đọc kiểm lại. Ngoài hai trường hợp đó thì nó là con số do mô
    # hình tự nghĩ ra, đúng thứ mà cả hệ thống này được dựng lên để chặn.
    percent_problems: Dict[str, Dict[str, Any]] = {}
    checked_percent = 0
    for match in _TOKEN.finditer(answer):
        if not _PERCENT_AFTER.match(answer[match.end(): match.end() + 12]):
            continue
        readings = {v for v in _readings(match.group()) if 0 < v <= 1000}
        if not readings:
            continue
        checked_percent += 1
        if any(signs_of(v) is not None for v in readings):
            continue

        low, high = _sentence_bounds(answer, match.start())
        # Lấy tối đa _PERCENT_POOL con số GẦN phần trăm nhất. Bản trước sắp xếp với khóa
        # hằng số (`key=lambda v: 0`) nên thực ra lấy 4 số ĐẦU câu, không phải 4 số gần
        # nhất như chú thích nói.
        near = sorted(
            (abs(st - match.start()), abs(v)) for v, _t, st, _e in _scan(answer)
            if low <= st < high and st != match.start() and abs(v) >= MIN_MAGNITUDE
            and signs_of(abs(v)) is not None
        )
        pool: List[float] = []
        for _dist, v in near:
            if v not in pool:
                pool.append(v)
            if len(pool) == _PERCENT_POOL:
                break
        derived = any(
            b and (abs(100 * a / b - pct) <= PERCENT_TOLERANCE
                   or abs(100 * (a - b) / b - pct) <= PERCENT_TOLERANCE)
            for pct in readings
            for a in pool for b in pool if a != b
        )
        if derived:
            continue
        token = match.group() + "%"
        percent_problems.setdefault(
            token, {"text": token, "readings": set(), "reason": "percent_not_in_source"}
        )["readings"] |= readings

    problems: Dict[str, Dict[str, Any]] = {}
    for (token, _start), occ in occurrences.items():
        extra: Dict[str, Any] = {}
        if not occ["facts"]:
            reason = "not_in_source"
        else:
            years, metrics, entities, entity_text = _claim_context(
                answer, occ["start"], occ["end"], cells, lexicon, numbers)
            if not entities and primary and occ["start"] > primary[1]:
                low, high = _sentence_bounds(answer, occ["start"])
                if not _OTHER_COMPANY_HINT.search(answer[low:high]):
                    entities, entity_text = {primary[0]}, answer[:occ["start"]]
            pool = occ["tight"] or occ["facts"]
            unknown_nearby = _unknown_names(entity_text, lexicon, user_names) \
                if entities else True
            fitting = [f for f in pool
                       if _compatible(f, years, metrics, entities, mentioned, unknown_nearby)]
            if not fitting:
                reason = "context_mismatch"
                seen: List[str] = []
                for f in pool:
                    d = _describe(f)
                    if d not in seen:
                        seen.append(d)
                extra = {"actually": seen[:3],
                         "claimed": {"years": sorted(years), "metrics": sorted(metrics),
                                     "entities": sorted(entities)}}
            else:
                signs = {f.sign for f in fitting}
                if 0 in signs:
                    continue  # có nguồn không rõ dấu khớp -> không đủ căn cứ để nói sai dấu
                said = -1 if _is_negative(answer, occ["start"], occ["end"]) else 1
                if said in signs:
                    continue
                reason = "sign_mismatch"
        item = problems.setdefault(token, {"text": token, "readings": set(), "reason": reason})
        item.update(extra)
        item["readings"] |= occ["readings"]

    problems.update(percent_problems)
    return {
        "ok": not problems,
        "checked": len({token for token, _start in occurrences}) + checked_percent,
        "unverified": [
            {**item, "readings": sorted(item["readings"])} for item in problems.values()
        ],
    }


def retry_instruction(result: Dict[str, Any]) -> str:
    """Lời nhắc gửi lại cho mô hình khi lần viết đầu có số không đối chiếu được."""
    def texts(*reasons: str) -> List[str]:
        return [i["text"] for i in result["unverified"] if i["reason"] in reasons]

    missing = texts("not_in_source", "percent_not_in_source")
    flipped = texts("sign_mismatch")
    # Ca gán nhầm phải nói rõ con số ĐÓ thật ra là gì — chỉ nói "sai" thì mô hình không
    # biết mình nhầm năm hay nhầm chỉ tiêu, và lần viết lại hay nhầm theo cách khác.
    misplaced = [f"{i['text']} (trong dữ liệu đây là {' / '.join(i.get('actually', []))})"
                 for i in result["unverified"] if i["reason"] == "context_mismatch"]
    lines = []
    if missing:
        lines.append("Các số sau KHÔNG có trong dữ liệu công cụ trả về: "
                     + ", ".join(missing[:8]) + ".")
    if misplaced:
        lines.append("Các số sau CÓ trong dữ liệu nhưng bị GẮN NHẦM năm, chỉ tiêu hoặc doanh nghiệp: "
                     + "; ".join(misplaced[:8]) + ". Mỗi con số phải đi với đúng năm "
                     "(`fiscal_year`), đúng chỉ tiêu và đúng doanh nghiệp (`ticker`) của dòng dữ liệu "
                     "chứa nó.")
    if flipped:
        lines.append("Các số sau bị SAI DẤU so với dữ liệu (lãi viết thành lỗ hoặc ngược "
                     "lại — số âm trong dữ liệu nghĩa là lỗ): " + ", ".join(flipped[:8]) + ".")
    lines.append(
        "Viết lại câu trả lời và CHỈ dùng những con số có thật trong dữ liệu ở trên, đúng "
        "cả dấu, đúng năm, đúng chỉ tiêu, đúng doanh nghiệp. Không thêm doanh nghiệp nào ngoài danh sách công "
        "cụ đã trả về. Không suy ra, không nhớ lại, không làm tròn sang bậc độ lớn khác."
    )
    return "\n".join(lines)


def warning_block(result: Dict[str, Any]) -> str:
    """Đoạn cảnh báo gắn vào cuối câu trả lời khi có số không đối chiếu được.

    Cố ý KHÔNG tự sửa hay xóa con số. Không biết phải thay bằng giá trị nào — mô hình có
    thể đã chép sai, có thể đã bịa hẳn một dòng mới, hai ca cần cách xử lý khác nhau.
    Nói thật với người đọc là việc luôn đúng; đoán hộ thì không.
    """
    def listing(*reasons: str) -> str:
        texts = []
        for i in result["unverified"]:
            if i["reason"] not in reasons:
                continue
            note = f" (thật ra là {' / '.join(i['actually'])})" if i.get("actually") else ""
            texts.append(f"`{i['text']}`{note}")
        more = len(texts) - 8
        return ", ".join(texts[:8]) + (f" và {more} số nữa" if more > 0 else "")

    parts = []
    # Phần trăm không có nguồn cũng thuộc nhóm này. Bản trước đếm chúng vào tiêu đề cảnh
    # báo nhưng không liệt kê ở đâu cả, nên người đọc thấy "3 con số" mà chỉ tìm được 2.
    missing = listing("not_in_source", "percent_not_in_source")
    misplaced = listing("context_mismatch")
    flipped = listing("sign_mismatch")
    if missing:
        parts.append(f"Không có trong dữ liệu mà công cụ tra được: {missing}")
    if misplaced:
        parts.append(f"Có trong dữ liệu nhưng gắn nhầm năm, chỉ tiêu hoặc doanh nghiệp: {misplaced}")
    if flipped:
        parts.append(f"Sai dấu so với dữ liệu gốc (lãi/lỗ bị đảo): {flipped}")

    return (
        "\n\n---\n"
        f"⚠️ **Cảnh báo tự động — {len(result['unverified'])} con số chưa đối chiếu được.**\n\n"
        + "\n\n".join(parts)
        + "\n\nChúng có thể do mô hình chép sai hoặc tự thêm vào. **Đừng dùng chúng.** "
        "Những con số còn lại đã được đối chiếu khớp với nguồn."
    )
