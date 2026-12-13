"""Con số thuộc doanh nghiệp nào: tên gọi tắt, tên nhắc trong câu, tên đứng gần con số.

Một phần của lớp đối chiếu số, tách ra từ verify.py. verify.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from src.agent.verify_numbers import TOLERANCE
from src.agent.verify_context import _METRIC_PHRASES

# --- Doanh nghiệp: con số có thật, nhưng của doanh nghiệp KHÁC ---------------------------
#
# "Doanh thu Apple 2024 là 245,12 tỷ USD" khi 245,12 tỷ là doanh thu Microsoft: đúng năm,
# đúng chỉ tiêu, chỉ sai chủ thể — loại sai mà so sánh nhiều doanh nghiệp rất hay mắc, và
# là đúng lỗi Acer→Macerich của bộ phân giải, chỉ là lần này nằm ở khâu VIẾT.
#
# Nhận diện tên trong câu trả lời bằng một từ điển bí danh DỰNG TỪ CHÍNH DỮ LIỆU CÔNG CỤ
# (mã, tên đầy đủ, tên bỏ hậu tố pháp lý, tên người dùng đã gõ khi gọi công cụ, bảng viết
# tắt của ontology) — không cần cơ sở dữ liệu, và chỉ biết những doanh nghiệp thực sự có
# mặt trong lượt này.
#
# ⚠️ CHỐT AN TOÀN: mô hình hay gọi doanh nghiệp bằng tên mà từ điển không có ("Vinamilk"
# cho "Vietnam Dairy Products JSC" khi người dùng không gõ chữ đó). Nếu câu "Vinamilk đạt
# X trong khi FPT đạt Y" chỉ nhận ra FPT, thì X (của Vinamilk) sẽ bị coi là gán cho FPT
# và báo nhầm. Nên chỉ kết luận "sai doanh nghiệp" khi doanh nghiệp THẬT SỰ sở hữu con số
# cũng được nhắc ở đâu đó trong câu trả lời bằng một tên nhận ra được. Không nhận ra được
# chủ thật thì không đủ căn cứ, không báo.


_LEGAL_SUFFIX = re.compile(
    r"(?:[,.]?\s+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|n\.?v|"
    r"s\.?a|ag|se|llc|lp|holdings?|group|joint stock company|jsc|com)\.?|\s*/[a-z]{2,3}/?)$",
    re.I)
# Từ đầu tên quá chung để làm bí danh một mình: "Taiwan", "Vietnam", "Advanced"...
_GENERIC_HEAD = frozenset("""
vietnam viet taiwan advanced international united american general national first global
china bank the saigon hanoi asia pacific new digital data energy power capital financial
investment development technology technologies industries industrial holding holdings
group company joint stock texas southern northern western eastern royal state japan korea
hong kong southeast north south east west petro petroleum real estate commercial trade
""".split())


def _short_name(name: str) -> str:
    prev, out = None, name.strip()
    while prev != out:
        prev, out = out, _LEGAL_SUFFIX.sub("", out).strip(" ,.")
    return out


def _lexicon(observations: Any) -> Dict[str, List["re.Pattern[str]"]]:
    """{mã doanh nghiệp: [mẫu nhận diện tên]} dựng từ dữ liệu công cụ của lượt này."""
    names: Dict[str, Set[str]] = {}

    def add(ticker: str, alias: Any) -> None:
        if isinstance(alias, str) and len(alias.strip()) >= 3:
            names.setdefault(ticker, set()).add(alias.strip())

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            ticker = obj.get("ticker")
            if isinstance(ticker, str) and ticker.strip():
                t = ticker.strip().upper()
                names.setdefault(t, set())
                for key in ("company", "name", "ten"):
                    add(t, obj.get(key))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, (list, tuple)):
            for value in obj:
                walk(value)

    walk(observations)
    # Tên người dùng đã gõ khi gọi công cụ một doanh nghiệp: "Vinamilk" -> VNM.VN.
    for obs in observations if isinstance(observations, list) else []:
        if not isinstance(obs, dict):
            continue
        args, result = obs.get("args") or {}, obs.get("result")
        if isinstance(args, dict) and isinstance(result, dict) \
                and isinstance(result.get("ticker"), str):
            add(result["ticker"].strip().upper(), args.get("company"))

    from src.graph.schema import CANONICAL_COMPANIES

    patterns: Dict[str, List["re.Pattern[str]"]] = {}
    for ticker, aliases in names.items():
        forms: Set[str] = set()
        for full in aliases:
            short = _short_name(full)
            forms |= {full.lower(), short.lower()}
            head = short.split()[0] if short.split() else ""
            if len(head) >= 4 and head.lower() not in _GENERIC_HEAD:
                forms.add(head.lower())
        for abbr, canonical in CANONICAL_COMPANIES.items():
            if canonical.lower() in forms or _short_name(canonical).lower() in forms:
                forms.add(abbr)
        pats = [re.compile(r"(?<!\w)" + re.escape(f) + r"(?!\w)", re.I)
                for f in forms if len(f) >= 3]
        # Mã chứng khoán: chỉ nhận dạng VIẾT HOA và từ 3 ký tự, để "ON", "A", "MS" hay
        # chữ thường trong câu không bị hiểu thành mã.
        base = ticker.split(".")[0]
        if len(base) >= 3:
            pats.append(re.compile(r"(?<![\w.])" + re.escape(base) + r"(?![\w])"))
        patterns[ticker] = pats
    return patterns


def _entities_in(text: str, lexicon: Dict[str, List["re.Pattern[str]"]]) -> Set[str]:
    return {t for t, pats in lexicon.items() if any(p.search(text) for p in pats)}


def _entity_mentions(text: str, lexicon: Dict[str, List["re.Pattern[str]"]],
                     low: int = 0, high: Optional[int] = None) -> List[Tuple[int, int, str]]:
    """(đầu, cuối, mã) của mọi lần một doanh nghiệp được gọi tên trong text[low:high]."""
    high = len(text) if high is None else high
    out = []
    for ticker, pats in lexicon.items():
        for p in pats:
            for m in p.finditer(text, low, high):
                out.append((m.start(), m.end(), ticker))
    return sorted(out)


_RESPECTIVELY = re.compile(r"lần lượt|tương ứng|respectively", re.I)
# Câu ám chỉ một doanh nghiệp KHÁC mà không nêu tên — không được gán chủ thể mặc định.
_OTHER_COMPANY_HINT = re.compile(
    r"doanh nghiệp|công ty|đối thủ|đối tác|nhóm|ngành|trung vị|trung bình|đứng thứ|hạng|"
    r"xếp thứ|dẫn đầu|cùng loại|so sánh|khách hàng|nhà cung cấp|cổ đông|công ty con|"
    r"competitor|peer|median|average|rank", re.I)
# Giữa tên doanh nghiệp và con số chỉ được có dấu câu / định dạng, một động từ nối ngắn,
# tên chỉ tiêu và năm: "Apple ghi nhận doanh thu năm 2024 là 391,04 tỷ".
_METRIC_WORDS = "|".join(re.escape(p) for p, _k in _METRIC_PHRASES)
_BINDS_TO_NEXT = re.compile(
    r"^[\s*:(\[\-–—]*(?:(?:là|đạt|ghi nhận|có)\s*)?"
    r"(?:(?:" + _METRIC_WORDS + r")\s*)?"
    r"(?:(?:trong\s+)?(?:năm tài chính|năm|fy)\s*\d{4}\s*)?"
    r"(?:(?:là|đạt|ở mức)\s*)?[\s*:(\[\-–—]*$", re.I)
# Sở hữu ĐỨNG SAU con số: "391,04 tỷ USD của Alphabet". Không mơ hồ như chủ ngữ đứng
# trước, nên không cần chốt từ so sánh ("so với 391,04 tỷ của Alphabet" vẫn là số của
# Alphabet).
_OWNED_BY_NEXT = re.compile(
    r"^\s*(?:nghìn tỷ|ngàn tỷ|tỷ|tỉ|triệu|billion|million)?\s*"
    r"(?:usd|vnd|đồng|twd|eur|jpy|krw|cny)?\s*\)?\s*của\s*\**\s*$", re.I)
# "vượt Microsoft", "cao hơn Microsoft": tên đứng sau từ so sánh là ĐỐI TƯỢNG được so,
# không phải chủ thể của con số đứng sau nó.
_COMPARATIVE_BEFORE = re.compile(
    r"(hơn|vượt|vượt qua|vượt xa|so với|kém|sau|bằng|gấp|trên|dưới|than|over|vs\.?)\s*\**\s*$",
    re.I)


def _bound_entity(text: str, start: int, c_low: int, c_high: int,
                  lexicon: Dict[str, List["re.Pattern[str]"]],
                  numbers: List[Tuple[int, float]]) -> Optional[str]:
    """Doanh nghiệp mà con số ở `start` GẮN CHẶT vào, khi mệnh đề nêu nhiều doanh nghiệp.

    ⚠️ Mệnh đề nêu hai doanh nghiệp thì bản trước chấp nhận số của bên nào cho bên nào
    cũng được, nên tráo số giữa hai bên trong "A và B lần lượt đạt X và Y" lọt hoàn toàn.
    Chỉ gắn khi cấu trúc KHÔNG mơ hồ:

      lần lượt     "A và B lần lượt đạt X và Y" -> doanh nghiệp thứ i đi với số thứ i, chỉ
                   khi số doanh nghiệp bằng số con số (các cách viết cùng một số, như
                   "391,04 tỷ (391.035.000.000)", tính là một)
      sát ngay     "Apple (391,04 tỷ) và Microsoft (245,12 tỷ)", "Apple đạt 391,04 tỷ" —
                   giữa tên và số chỉ có dấu câu và một động từ nối ngắn, và tên KHÔNG đứng
                   sau từ so sánh ("vượt Microsoft với 391 tỷ" — 391 tỷ là của bên vượt)

    Ngoài hai cấu trúc đó trả None, và mệnh đề vẫn được hiểu rộng tay như cũ.
    """
    mentions = _entity_mentions(text, lexicon, c_low, c_high)
    order: List[str] = []
    for _s, _e, t in mentions:
        if t not in order:
            order.append(t)
    if len(order) < 2:
        return None

    if _RESPECTIVELY.search(text, c_low, c_high):
        groups: List[Tuple[float, List[int]]] = []
        for pos, mag in sorted(n for n in numbers if c_low <= n[0] < c_high):
            if groups and abs(mag - groups[-1][0]) <= TOLERANCE * max(groups[-1][0], 1.0):
                groups[-1][1].append(pos)
            else:
                groups.append((mag, [pos]))
        if len(groups) == len(order):
            for i, (_mag, positions) in enumerate(groups):
                if start in positions:
                    return order[i]
        return None

    # "… 391,04 tỷ USD của Alphabet" — tên đứng ngay SAU con số, nối bằng "của".
    number_end = start + len(re.match(r"[\d.,]+", text[start:]).group())
    after = [m for m in mentions if m[0] >= number_end]
    if after and _OWNED_BY_NEXT.match(text[number_end:after[0][0]]):
        return after[0][2]

    before = [m for m in mentions if m[1] <= start]
    if not before:
        return None
    m_start, m_end, ticker = before[-1]
    if _BINDS_TO_NEXT.match(text[m_end:start]) \
            and not _COMPARATIVE_BEFORE.search(text[max(c_low, m_start - 25):m_start]):
        return ticker
    return None


# Từ viết hoa KHÔNG phải tên doanh nghiệp: chữ đầu câu thông dụng, đơn vị tiền, viết tắt
# chuyên môn, địa danh. Dùng cho `_unknown_names`.
_COMMON_CAPS = frozenset("""
doanh năm lợi tổng theo dựa trong các công hệ như ngoài tuy đây tiền vốn nợ giá chi dòng
biên tăng giảm so với và của là có kết nhìn tóm thông số chỉ mức ghi đạt cho về từ khi nhưng
bảng xếp hạng nhóm ngành quý kỳ lưu nguồn tình hình phân tích đánh vị trí rủi ro chiến lược
cơ cấu sở hữu quan hệ điều này một hai ba bốn năm sáu đối thị trường khoản lãi lỗ thu nhập
cổ phiếu tài sản báo cáo thường niên ngân hàng gợi ý cảnh mục item trang ghi chú tham khảo
dữ liệu hiện tại sau trước giai đoạn xu hướng tốc độ trung bình vị lưu ý tuy nhiên đồng thời
usd vnd twd eur jpy krw cny gbp dkk chf sek sec xbrl vci fy eps roe roa cagr bctn ar etf ai
gpu cpu fred hose hnx upcom vn30 ocr sic tp q1 q2 q3 q4 ii iii iv việt nam mỹ hoa kỳ trung
quốc nhật bản đài loan hàn châu á âu hà nội chí minh sài gòn dưới đây bao gồm cụ thể
inc corp corporation co company ltd limited plc llc jsc group holdings holding nv sa ag se
lp joint stock
vn ci sga tmcp r&d sg&a net operating gross income revenue revenues profit total assets
cash flow equity liabilities stockholders stockholders' expenses expense margin earnings
technology banks insurance financial services real estate telecommunications oil gas
utilities basic materials industrials consumer goods health care
tập đoàn thương mại đầu tư cổ phần ngân hàng dịch vụ sản xuất kinh doanh xuất nhập khẩu
""".split())


def _unknown_names(text: str, lexicon: Dict[str, List["re.Pattern[str]"]],
                   user_names: Set[str]) -> bool:
    """text có chứa TÊN RIÊNG mà từ điển không nhận ra không ("Vinamilk", "FPT Retail")?

    Có thì có thể đó là chủ thật của con số được gọi bằng tên lạ, nên không đủ căn cứ để
    nói "số này gán nhầm doanh nghiệp". Rộng tay: mọi từ viết hoa không thông dụng đều bị
    coi là tên lạ — đoán thừa chỉ làm bỏ lọt một ca, đoán thiếu thì sinh báo nhầm.
    """
    known = [(s, e) for s, e, _t in _entity_mentions(text, lexicon)]
    for m in re.finditer(r"[\w&'-]+", text):
        word = m.group()
        if any(s <= m.start() < e for s, e in known):
            continue
        low = word.lower()
        if low in user_names:
            return True
        # Từ có chữ số (FY2024, VN30, Q4) là nhãn kỳ / chỉ số, không phải tên doanh nghiệp.
        if any(ch.isdigit() for ch in word):
            continue
        if word[0].isupper() and low not in _COMMON_CAPS and len(word) >= 2:
            return True
    return False
