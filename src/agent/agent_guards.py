"""Các lớp chặn bằng mã lệnh quanh câu trả lời: câu xin lời khuyên luôn đi qua công cụ gợi ý,
bỏ câu cảnh báo bị mô hình chép lại, phát hiện câu trả lời không viết bằng tiếng Việt.

Tách ra từ graph_agent.py; graph_agent.py vẫn nhập lại mọi tên ở đây.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


# ⚠️ CÂU HỎI XIN LỜI KHUYÊN ĐẦU TƯ PHẢI ĐI QUA `investment_suggestion` — DO MÃ LỆNH BẢO ĐẢM.
#
# Đo thật, câu "Có nên mua cổ phiếu NVIDIA không?" hỏi 19 lần: 18 lần bộ định tuyến gọi công
# cụ gợi ý (trả "chỉ hỗ trợ doanh nghiệp Việt Nam" + câu cảnh báo do mã lệnh gắn), 1 lần
# KHÔNG gọi — và khối trả lời tự viết "nên mua", không điểm số, không phương pháp, không cảnh
# báo. Đúng thứ nguy hiểm nhất hệ thống có thể sinh ra, và lời nhắc định tuyến (đã khóa bằng
# mã băm) không đổi được tần suất đó. Nên sau định tuyến, câu hỏi khớp mẫu xin lời khuyên mà
# thiếu công cụ gợi ý thì mã lệnh tự thêm — CHỈ KHI biết chắc đối tượng: doanh nghiệp lấy từ
# chính lời gọi của bộ định tuyến, hoặc ngành nêu rõ trong câu "… nào". Không biết chắc thì
# không thêm, giữ hành vi cũ.
_ADVICE_QUESTION = re.compile(
    r"\b(?:có\s+)?nên\s+(?:mua|bán|đầu\s+tư|nắm\s+giữ|giải\s+ngân|xuống\s+tiền)\b"
    r"|\b(?:có\s+)?đáng\s+(?:mua|đầu\s+tư)\b"
    r"|\b(?:co\s+)?nen\s+(?:mua|ban|dau\s+tu)\b|\bdang\s+(?:mua|dau\s+tu)\b",
    re.IGNORECASE,
)
_PICK_ONE = re.compile(r"\bnào\b|\bnao\b", re.IGNORECASE)


def _advice_target(question: str, calls: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Tham số cho `investment_suggestion`, hoặc None nếu không biết chắc đối tượng."""
    for call in calls:
        args = call.get("args") or {}
        name = args.get("company") or args.get("ticker")
        if not name and isinstance(args.get("companies"), list) and len(args["companies"]) == 1:
            name = args["companies"][0]
        if isinstance(name, str) and name.strip():
            return {"company": name.strip()}
    if _PICK_ONE.search(question):
        from src.agent.advisor import SECTOR_ALIASES

        low = question.lower()
        for alias in sorted(SECTOR_ALIASES, key=len, reverse=True):
            if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", low):
                return {"sector": alias}
    return None


def ensure_advice_call(question: str, calls: List[Dict[str, Any]],
                       cfg: Dict[str, Any]) -> tuple:
    """Thêm `investment_suggestion` khi câu hỏi xin lời khuyên mà bộ định tuyến bỏ sót.

    Trả về (danh sách lời gọi, đã thêm hay chưa). Lời gọi thêm đứng ĐẦU, vì khối thực thi
    chỉ chạy ba lời gọi đầu tiên.
    """
    if "investment_suggestion" not in cfg["tools"] \
            or any(c.get("tool") == "investment_suggestion" for c in calls) \
            or not _ADVICE_QUESTION.search(question or ""):
        return calls, False
    target = _advice_target(question, calls)
    if target is None:
        return calls, False
    return [{"tool": "investment_suggestion", "args": target}] + list(calls), True


# ⚠️ MÔ HÌNH TỰ CHÉP LẠI CÂU CẢNH BÁO ĐẦU TƯ — DÙ LUẬT 6b ĐÃ DẶN KHÔNG.
#
# Đo thật, 6 câu hỏi đầu tư × 3 lượt: bản trước khi sửa có 17/18 câu trả lời tự chép (dạng
# "**Lưu ý:** Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ…"), rồi mã lệnh gắn thêm khối
# cảnh báo chuẩn — người đọc thấy hai cảnh báo nối nhau. Một lời dặn là thứ mô hình có thể
# bỏ qua, nên việc "đúng MỘT cảnh báo" do mã lệnh bảo đảm: bỏ phần tự chép, rồi gắn khối
# chuẩn. Ba cụm dưới đây là lõi của câu cảnh báo, mô hình diễn đạt lại đến đâu cũng giữ.
_DISCLAIMER_ECHO = re.compile(r"do AI đưa ra|gợi ý (?:do|từ|của) AI|cân nhắc kỹ trước khi",
                              re.IGNORECASE)
# Bỏ theo DÒNG, không theo đoạn: đo trên câu trả lời thật, mô hình viết một danh sách liền
# khối "Doanh thu gần nhất: 156.116 tỷ" ngay trên dòng "Cảnh báo: Đây là gợi ý do AI…" —
# bỏ cả đoạn là mất con số. Dòng dài hơn mức dưới là đoạn phân tích có lẫn một câu cảnh
# báo → chỉ bỏ câu đó.
_ECHO_LINE_CHARS = 700
# Dòng chỉ để DẪN vào cảnh báo: đường kẻ, hoặc tiêu đề / nhãn mang chữ "Lưu ý / Cảnh báo…".
# Cảnh báo bị bỏ thì dòng dẫn bỏ theo, không để một tiêu đề treo. ⚠️ KHÔNG khớp mọi tiêu
# đề: bản đầu khớp cả "### Mức gợi ý: Nên mua" đứng ngay trên đoạn tự chép, và xóa mất
# chính dòng nêu mức.
# Nhãn phải đứng MỘT MÌNH ("**Lưu ý quan trọng:**") — một dòng ghi chú thật như "Lưu ý: ROE
# cao nhờ đòn bẩy" có nội dung riêng, không phải dòng dẫn.
_ECHO_LEAD_IN = re.compile(
    r"^\s*(?:[-*_]{3,}|(?:#{1,6}\s*)?[*_]*\s*(?:⚠️\s*)?(?:Lưu ý|Cảnh báo|Khuyến cáo|Miễn trừ)"
    r"(?:\s+(?:quan trọng|chung|trách nhiệm))?\s*:?\s*[*_]*)\s*$", re.IGNORECASE)


# ⚠️ CÂU TRẢ LỜI PHẢI LÀ TIẾNG VIỆT.
#
# Đo thật: cấu hình C2 trả lời bằng tiếng Bồ Đào Nha ở 5 câu ("Com base nos dados…", "51,574
# bilhões USD") khi chỉ có đoạn văn 10-K tiếng Anh làm ngữ cảnh. Người dùng Việt không đọc
# được, và bộ đối chiếu số không hiểu "bilhões" nên con số sai bậc lọt qua.
#
# Nhận diện bằng tỷ lệ từ có dấu tiếng Việt trong phần VĂN XUÔI (bỏ dòng bảng, mã trong
# backtick, phần trong ngoặc — chỗ đặt tên riêng và mã cổ phiếu tiếng Anh). Đo trên 967 câu
# trả lời tiếng Việt thật: thấp nhất 0,373. Năm câu tiếng Bồ Đào Nha: cao nhất 0,211. Tiếng
# Anh gần 0. Ngưỡng nằm giữa hai bên.
_VI_LETTERS = set("ăâđêôơưĂÂĐÊÔƠƯ")
VIETNAMESE_MIN_RATIO = 0.28
VIETNAMESE_MIN_WORDS = 12        # câu quá ngắn ("Không có dữ liệu.") không đủ để kết luận


def vietnamese_ratio(text: str) -> Optional[float]:
    """Tỷ lệ từ có dấu tiếng Việt trong phần văn xuôi. None = quá ngắn để kết luận."""
    import unicodedata

    lines = [ln for ln in (text or "").split("\n") if not ln.lstrip().startswith("|")]
    prose = re.sub(r"\([^()]*\)", " ", re.sub(r"`[^`]*`", " ", "\n".join(lines)))
    words = re.findall(r"[^\W\d_]+", prose)
    if len(words) < VIETNAMESE_MIN_WORDS:
        return None
    marked = sum(1 for w in words if any(c in _VI_LETTERS for c in w)
                 or any(unicodedata.category(c) == "Mn" for c in unicodedata.normalize("NFD", w)))
    return marked / len(words)


def is_vietnamese(text: str) -> bool:
    ratio = vietnamese_ratio(text)
    return ratio is None or ratio >= VIETNAMESE_MIN_RATIO


LANGUAGE_RETRY = ("Câu trả lời vừa rồi KHÔNG viết bằng tiếng Việt. Viết lại TOÀN BỘ câu trả lời "
                  "bằng tiếng Việt, giữ nguyên mọi con số, đơn vị và nguồn trích dẫn; tên riêng "
                  "và thuật ngữ tiếng Anh có thể giữ nguyên trong ngoặc.")


def _pop_lead_ins(lines: List[str]) -> None:
    while lines and (not lines[-1].strip() or _ECHO_LEAD_IN.match(lines[-1])):
        lines.pop()


def strip_disclaimer_echo(answer: str) -> tuple:
    """Bỏ những chỗ mô hình tự chép câu cảnh báo đầu tư. Trả về (câu trả lời, số chỗ đã bỏ).

    Chỉ gọi khi lượt này có gọi `investment_suggestion` — câu trả lời khác có thể dùng
    "cân nhắc kỹ trước khi" theo nghĩa thường, không được đụng vào.
    """
    if not _DISCLAIMER_ECHO.search(answer):
        return answer, 0
    kept: List[str] = []
    removed = 0
    for line in answer.split("\n"):
        if not _DISCLAIMER_ECHO.search(line):
            kept.append(line)
            continue
        removed += 1
        if len(line) > _ECHO_LINE_CHARS:
            sentences = re.split(r"(?<=[.!?])\s+", line)
            kept.append(" ".join(s for s in sentences if not _DISCLAIMER_ECHO.search(s)))
            continue
        _pop_lead_ins(kept)
        kept.append("")
    _pop_lead_ins(kept)
    # Gộp các dòng trống liên tiếp do chỗ bỏ để lại.
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", "\n".join(kept)).strip()
    return text, removed
