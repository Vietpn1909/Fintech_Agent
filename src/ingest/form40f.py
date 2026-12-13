"""Đọc báo cáo năm mẫu 40-F của doanh nghiệp Canada thành các mục như một bản 10-K.

VÌ SAO KHÔNG DÙNG LẠI BỘ TÁCH 10-K

40-F chỉ là tờ bìa: nội dung nằm ở các phụ lục, không đánh số Item, và mỗi doanh nghiệp xếp một
kiểu. Đo trên 12 bản thật: MGA, BCE, SU tách ba phụ lục (AIF, MD&A, báo cáo tài chính); CNQ gộp
tất cả vào tệp chính; RY và TRI gộp MD&A với báo cáo tài chính. Đưa thẳng tệp chính cho
`parse_filing` thì ở phần lớn doanh nghiệp chỉ đọc được tờ bìa, đúng phần không có nội dung.

Mô-đun này cho ra cùng dạng `Dict[str, Section]`, nên phần chia đoạn, nhúng và tìm kiếm dùng
chung với 10-K; bộ lọc "1A" tìm rủi ro chạy như nhau. `parser.py` không bị đụng tới.

CÁCH LÀM, VÀ VÌ SAO KHÔNG DỰA VÀO MỤC LỤC

  1. Phân loại từng tệp theo NỘI DUNG (tên tệp mỗi nơi một kiểu): AIF, MD&A, báo cáo tài
     chính, hay thứ khác (tờ bìa, bộ quy tắc ứng xử, chứng nhận).
  2. Trong AIF và MD&A, tách theo TIÊU ĐỀ THẬT trong thân bài rồi gán về nhãn của 10-K. Mục lục
     đã thử và bỏ: dòng số liệu trong bảng tài chính trông y hệt dòng mục lục, có bản không ghi
     số trang, BN còn có mục lục hai cột.
  3. Cắt phần báo cáo tài chính ở tệp gộp. Số liệu đã lấy từ XBRL; để lại chỉ làm loãng kho.

⚠️ NHÃN MỤC Ở ĐÂY LÀ GẦN ĐÚNG, giống nhánh tiêu đề mô tả của `parser.split_by_headings`: một mục
kéo dài tới tiêu đề nhận ra được kế tiếp. Nội dung vẫn tìm thấy đầy đủ. Không nhận ra được gì
thì giữ dưới nhãn chung của tài liệu — thà mất nhãn còn hơn mất nội dung.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Tuple

from config.settings import RAW_DIR
from src.ingest.chunker import Chunk, make_vector_chunks
from src.ingest.edgar import FilingRef, _get
from src.ingest.parser import Section, html_to_text

FORM = "40-F"
MIN_SPAN_CHARS = 400      # đoạn ngắn hơn giữa hai tiêu đề là dòng mục lục, không phải nội dung
MIN_DOC_CHARS = 15000     # chứng nhận, đồng thuận kiểm toán… không có nội dung phân tích
HEAD_CHARS = 4000         # phần đầu tệp, đủ để thấy tờ bìa hay tên tài liệu được nhắc tới

# Trong 40-F có iXBRL ẩn: `html_to_text` đọc nó thành rác "false FY 0000749098 P5Y…" đầu tệp.
_HIDDEN_XBRL = re.compile(rb"<ix:header\b.*?</ix:header>", re.IGNORECASE | re.DOTALL)
_XBRL_VIEW = re.compile(r"R\d+\.htm", re.IGNORECASE)

ITEM_TITLES = {
    "0": "Annual Information Form",
    "1": "Business",
    "1A": "Risk Factors",
    "3": "Legal Proceedings",
    "7": "Management's Discussion and Analysis",
}

DROP = "drop"            # ban lãnh đạo, cổ tức, kiểm toán… như các mục 10-K không đưa vào kho
DROP_CHARS = 30000       # chỉ bỏ tới mức này sau tiêu đề, xem `split_document`
DEFAULT = "default"      # về nhãn chung của tài liệu (MD&A -> 7, AIF -> 0)
SOFT_RISK = "1A~"        # tiêu đề phụ "… Risks": chỉ giữ nhãn rủi ro trong SOFT_RISK_CHARS đầu
SOFT_RISK_CHARS = 20000  # đo thật: không giới hạn thì đoạn mua lại trái phiếu của BCE thành "rủi ro"

_PREFIX = r"(?:part\s+\w+\s*[-–—:.]?\s*|section\s+\w+\s*[-–—:.]?\s*|item\s+\w+\s*[-–—:.]?\s*|(?-i:[\dA-Z]{1,3}(?:\.\d{1,2})*[A-Z]?)[.)]?\s+)?"

# (mẫu cả dòng, nhãn). Thứ tự quan trọng: mẫu đầu tiên khớp thắng.
_HEADINGS: List[Tuple["re.Pattern[str]", str]] = [(re.compile(rf"^{_PREFIX}(?:{p})\s*$", re.IGNORECASE), label) for p, label in [
    (r"risk factors?(?: and [\w ]+)?|risks? and uncertainties|risks? and risk management"
     r"|(?:principal|key|top|significant|material|business|other)(?: and emerging)?(?: business)? risks?(?: and uncertainties| factors)?"
     r"|business environment and risks|(?:enterprise )?risk management"
     # "Operational Risks", "Risks related to…". TRI trang trí chữ đầu dòng nên tiêu đề bị ngắt
     # giữa từ ("Operati⏎onal Risks"): vẫn nhận được nhờ phần cuối dòng.
     r"|risks? (?:related|relating|associated|specific|inherent)[\w ,&'-]*", "1A"),
    (r"[\w ,&'-]{0,60}\brisks", SOFT_RISK),
    (r"description of (?:the |our |[\w.&' ]{1,40}'s )?business(?:es)?|general development of (?:the |our )?(?:business|company)"
     r"|narrative description of the business|business of the (?:corporation|company)|(?:our )?business(?: overview| and strategy| & strategy)?"
     r"|about [\w.&' ]{2,40}|overview of (?:the |our )?business", "1"),
    (r"legal proceedings(?: and regulatory actions)?", "3"),
    (r"management'?s discussion and analysis[\w ,&'-]*|md&a", "7"),
    (r"(?:critical |material )?accounting (?:policies|estimates)[\w ,&'-]*|controls and procedures|capital management"
     r"|liquidity and capital resources|financial (?:review|performance|condition[\w ]*)|segment results[\w ]*", DEFAULT),
    (r"dividends?(?: and distributions)?[\w ,]*|description of (?:the )?(?:share )?capital(?: structure)?|capital structure"
     r"|market for (?:the )?securities|trading price and volume|directors and (?:executive )?officers|audit committee[\w ]*"
     r"|transfer agents?[\w ,]*|material contracts|interests? of (?:experts|management)[\w ,]*|additional information"
     r"|glossary[\w ]*|corporate structure|(?:cautionary|forward)[\w ,-]*(?:statements?|information)", DROP),
]]

# Tiêu đề báo cáo tài chính trong tệp gộp: từ đây bị cắt, xem `_cut_financials`.
# KHÔNG có "Consolidated Balance Sheet": đo thật, đó là một tiểu mục trong MD&A của TD (ở 42%),
# và cắt từ đó làm mất hơn nửa MD&A.
_FINANCIALS = re.compile(
    r"^(?:consolidated financial statements"
    r"|independent auditor'?s'? report|report of independent registered[\w ,]*"
    r"|management'?s (?:report|responsibility|statement of responsibility)[\w ,]*"
    r"|notes to (?:the )?consolidated financial statements)\s*$", re.IGNORECASE)
_FINANCIALS_FROM = 0.30    # dòng mục lục đầu tệp cũng khớp mẫu trên, nên chỉ tin từ đoạn này trở đi
# Dòng tiếp tục sau báo cáo tài chính: tiêu đề MD&A có thể kèm tên doanh nghiệp và năm
# ("TELUS CORPORATION Management's discussion and analysis 2025").
_MDA_TITLE = re.compile(r"^.{0,40}management'?s? discussion (?:and|&) analysis.{0,30}$", re.IGNORECASE)
_MDA_PHRASES = ("management's discussion", "management discussion")
# "Risks" ở cuối dòng phải viết hoa: "Operational Risks" là tiêu đề, "information about risks"
# là mảnh câu bị ngắt dòng (TD ngắt dòng trong câu, nên mảnh như vậy rất nhiều).
_SOFT_RISK_LINE = re.compile(r"(?:\bRisks|\bRISKS)$")


def read_clean_text(path: Path) -> str:
    """`html_to_text` trên bản đã bỏ iXBRL ẩn. Tệp gốc giữ nguyên để còn đối chiếu."""
    cleaned = _HIDDEN_XBRL.sub(b"", path.read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / "doc.htm"
        tmp_path.write_bytes(cleaned)
        return html_to_text(tmp_path)


def classify(text: str, primary: bool = False) -> str:
    """Tệp này là gì, đọc từ nội dung: "aif", "mda", "fs" hay "other".

    Xét theo từ khóa rời đã thử trên 12 bản thật và gãy: tờ bìa liệt kê tên các phụ lục, phần đầu
    MD&A nhắc "Form 40-F", AIF nhắc "consolidated financial statements".
    """
    if len(text) < MIN_DOC_CHARS:
        return "other"
    low = text.lower()
    aif = low.count("annual information form")
    mda = sum(low.count(p) for p in _MDA_PHRASES)
    fs = low.count("consolidated financial statements")
    if aif >= 20:
        return "aif"              # AIF đầy đủ, kể cả khi gộp trong tệp chính (CNQ)
    if primary:
        return "other"            # tờ bìa do SEC ghi là tài liệu chính: khỏi phải đoán
    # Nhận AIF theo cấu trúc: tên tài liệu có thể bị ngắt dòng giữa từ (TD: "ANNUAL INFOR⏎MATION").
    if re.search(r"^\s*corporate structure\s*$", low, re.M) \
            and re.search(r"^\s*(?:general development|description) of (?:the |our )?business", low, re.M):
        return "aif"
    if mda >= 20:
        return "mda"              # báo cáo năm có MD&A, kể cả đứng sau báo cáo tài chính (TU)
    # Tên tài liệu là cụm được nhắc ĐẦU TIÊN ở đầu tệp.
    head = low[:HEAD_CHARS]
    titles = [("aif", "annual information form"), ("mda", _MDA_PHRASES[0]), ("mda", _MDA_PHRASES[1]),
              ("fs", "consolidated financial statements"), ("fs", "management's responsibility"),
              ("fs", "statement of responsibility"), ("fs", "independent auditor")]
    found = [(head.find(key), kind) for kind, key in titles if key in head]
    if found:
        return min(found)[1]
    return "fs" if fs >= 10 else "other"


def _heading_label(line: str) -> str | None:
    stripped = line.strip().strip("*_ ").replace("’", "'")
    if not 3 <= len(stripped) <= 90:
        return None
    if _SOFT_RISK_LINE.search(stripped):
        # Xét trước: TRI ngắt tiêu đề giữa từ ("Operati⏎onal Risks"), mảnh còn lại viết thường đầu.
        for pattern, label in _HEADINGS:
            if label == "1A" and pattern.match(stripped):
                return label
        return SOFT_RISK
    # Tiêu đề viết hoa đầu dòng. Không có điều kiện này, mảnh câu bị ngắt dòng như "about this
    # metric." hay "and business" đều thành tiêu đề.
    if not stripped[0].isupper() and not stripped[0].isdigit():
        return None
    for pattern, label in _HEADINGS:
        if pattern.match(stripped):
            return label
    return None


def _leading_financials(text: str) -> bool:
    """Tệp mở đầu bằng báo cáo tài chính, MD&A ở phía sau (Telus)."""
    head = text[:HEAD_CHARS].lower()
    fs = head.find("financial statements")
    mda = min((head.find(p) for p in _MDA_PHRASES if p in head), default=-1)
    return fs >= 0 and (mda < 0 or fs < mda)


def _cut_financials(text: str, leading: bool = False) -> str:
    """Bỏ báo cáo tài chính trong tệp gộp, theo KHOẢNG chứ không phải "tới hết tệp".

    CNQ xếp báo cáo tài chính (42%) TRƯỚC MD&A (68%): cắt tới hết tệp là mất trắng MD&A.
    `leading`: báo cáo tài chính đứng đầu tệp, nên bỏ từ đầu tới tiêu đề MD&A đầu tiên.
    """
    start = int(len(text) * _FINANCIALS_FROM)
    kept: List[str] = []
    offset, skipping = 0, leading
    for line in text.split("\n"):
        stripped = line.strip().replace("’", "'")
        if not skipping and offset >= start and _FINANCIALS.match(stripped):
            skipping = True
        elif skipping and _MDA_TITLE.match(stripped):
            skipping = False
        if not skipping:
            kept.append(line)
        offset += len(line) + 1
    return "\n".join(kept)


def split_document(text: str, kind: str) -> Dict[str, str]:
    """Một tệp AIF hoặc MD&A -> {nhãn mục: chữ}. Hàm thuần."""
    base = "7" if kind == "mda" else "0"
    # Tệp mở đầu bằng báo cáo tài chính mà không tìm thấy tiêu đề MD&A thì giữ cả tệp, không
    # để mất trắng vì một tiêu đề viết khác đi.
    cut = _cut_financials(text, leading=True) if kind == "mda" and _leading_financials(text) else ""
    text = cut if len(cut) >= MIN_DOC_CHARS else _cut_financials(text)
    marks: List[Tuple[int, str]] = []
    offset = 0
    for line in text.split("\n"):
        label = _heading_label(line)
        # Trong tệp MD&A, dòng "Management's Discussion and Analysis" là đầu trang lặp lại, không
        # phải tiêu đề mới: đo thật, nó cắt mục rủi ro của Gildan còn đúng một trang.
        if label is not None and not (kind == "mda" and label == "7"):
            # Phần ban lãnh đạo, cổ tức… là của AIF. Trong MD&A, "Dividend yield" chỉ là một chỉ
            # tiêu: đo thật, bỏ theo tiêu đề đó làm mất hàng chục nghìn ký tự phân tích của TD.
            marks.append((offset, DEFAULT if label == DROP and kind == "mda" else label))
        offset += len(line) + 1

    out: Dict[str, List[str]] = {}
    spans = [(0, DEFAULT)] + marks + [(len(text), DEFAULT)]
    for (begin, label), (end, _next) in zip(spans, spans[1:]):
        body = text[begin:end].strip()
        if len(body) < MIN_SPAN_CHARS:
            continue
        if label == DROP:
            # Chỉ bỏ phần đầu: tiêu đề kế tiếp có thể không nhận ra được, và nội dung phía sau
            # không được mất theo — thà mất nhãn còn hơn mất nội dung.
            rest = body[DROP_CHARS:].strip()
            if len(rest) >= MIN_SPAN_CHARS:
                out.setdefault(base, []).append(rest)
            continue
        if label == SOFT_RISK:
            cut = body.find("\n", SOFT_RISK_CHARS)
            head, rest = (body, "") if cut < 0 else (body[:cut], body[cut:].strip())
            out.setdefault("1A", []).append(head)
            if len(rest) >= MIN_SPAN_CHARS:
                out.setdefault(base, []).append(rest)
            continue
        out.setdefault(base if label == DEFAULT else label, []).append(body)
    return {item: "\n\n".join(parts) for item, parts in out.items()}


def parse_documents(paths: List[Path], primary: str = "") -> Dict[str, Section]:
    """Các tệp của một bản 40-F -> các Section như một bản 10-K. `primary`: tên tệp chính."""
    merged: Dict[str, List[str]] = {}
    fallback: List[str] = []
    for path in paths:
        text = read_clean_text(path)
        kind = classify(text, primary=path.name == primary)
        if kind in ("aif", "mda"):
            for item, body in split_document(text, kind).items():
                merged.setdefault(item, []).append(body)
        elif kind == "other" and path.name != primary and len(text) >= MIN_DOC_CHARS:
            fallback.append(text)
    # Không nhận ra AIF hay MD&A nào: giữ tệp không phải báo cáo tài chính dài nhất dưới nhãn
    # chung, thay vì để cả doanh nghiệp không có văn bản trong im lặng. Tờ bìa thì không: nạp nó
    # là hệ thống tưởng doanh nghiệp đã có văn bản và không bao giờ thử lại.
    if not merged and fallback:
        merged["0"] = [max(fallback, key=len)]

    sections: Dict[str, Section] = {}
    cursor = 0
    for item in sorted(merged, key=lambda k: (k != "1", k != "1A", k)):
        body = "\n\n".join(merged[item])
        sections[item] = Section(item=item, title=f"{ITEM_TITLES[item]} (40-F)", text=body,
                                 char_start=cursor, char_end=cursor + len(body))
        cursor += len(body)
    return sections


def _doc_meta(ref: FilingRef) -> Dict[str, str]:
    return {"doc_id": ref.doc_id, "ticker": ref.ticker, "company": ref.company_name,
            "form": ref.form, "fiscal_year": ref.fiscal_year, "filing_date": ref.filing_date,
            "accession": ref.accession, "source_url": ref.url}


def download_documents(ref: FilingRef) -> List[Path]:
    """Tải các tệp nội dung của bản 40-F. Bỏ `R*.htm` (trang XBRL dựng sẵn) và tệp đã có."""
    out_dir = RAW_DIR / ref.ticker / ref.doc_id
    out_dir.mkdir(parents=True, exist_ok=True)
    base = ref.url.rsplit("/", 1)[0]
    items = _get(f"{base}/index.json").json()["directory"]["item"]
    paths: List[Path] = []
    for item in items:
        name = item["name"]
        if not name.lower().endswith((".htm", ".html")) or _XBRL_VIEW.fullmatch(name) \
                or name.startswith(ref.accession):
            continue
        path = out_dir / name
        if not path.exists():
            path.write_bytes(_get(f"{base}/{name}").content)
        paths.append(path)
    (out_dir.parent / f"{ref.doc_id}.meta.json").write_text(
        json.dumps(asdict(ref), indent=2), encoding="utf-8")
    return paths


def process_40f(ref: FilingRef) -> List[Chunk]:
    """Tải, đọc và chia đoạn một bản 40-F, sẵn sàng để nhúng."""
    sections = parse_documents(download_documents(ref), primary=ref.document)
    return make_vector_chunks(sections, _doc_meta(ref))
