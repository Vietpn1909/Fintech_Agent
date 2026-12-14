"""Kiểm giao diện tĩnh: những lỗi không báo gì nhưng làm trang sai hoặc làm mất lời nói thật.

Một biến CSS chưa định nghĩa không ném lỗi, chỉ làm nền trong suốt. Một ID đổi tên làm nút chết im
lặng. Làm lại giao diện cũng dễ đánh rơi mất phần "Giới hạn — nói thẳng" mà không ai nhận ra. Và số
trong màn minh họa, nếu sai, sẽ là một con số bịa trên chính trang hứa không bịa số.

Nhóm 1–5 chỉ đọc tệp. Nhóm 6 cần Neo4j; không kết nối được thì tự bỏ qua và nói rõ là đã bỏ qua.

Chạy:  .venv/Scripts/python.exe tests/test_web_pages.py
"""

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows

STATIC = ROOT / "web" / "static"
PAGES = {name: (STATIC / f"{name}.html").read_text(encoding="utf-8") for name in ("index", "chat", "watch")}
SCRIPTS = {name: (STATIC / f"{name}.js").read_text(encoding="utf-8") for name in ("home", "chat", "charts", "watch")}
STYLES = {name: (STATIC / f"{name}.css").read_text(encoding="utf-8") for name in ("styles", "chat")}
ALL_CSS = "\n".join(STYLES.values()) + "\n".join(PAGES.values())

failures = []
skipped = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  đúng  {name}")
    else:
        failures.append(f"{name}{' — ' + detail if detail else ''}")
        print(f"  SAI   {name}")
        if detail:
            print(f"        └ {str(detail)[:400]}")


def header(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    channels = [int(value[i: i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class Scan(HTMLParser):
    """Gom thẻ, ID, tiêu đề và các nút thiếu tên từ một trang."""

    def __init__(self) -> None:
        super().__init__()
        self.ids, self.headings, self.links, self.tags = [], [], [], []
        self.unnamed, self.external = [], []
        self._button = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append(tag)
        if a.get("id"):
            self.ids.append(a["id"])
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        for attr in ("href", "src"):
            value = a.get(attr) or ""
            if tag in ("link", "script", "img", "iframe") and re.match(r"(https?:)?//", value):
                self.external.append(value)
        if tag == "button":
            self._button = {"named": bool(a.get("aria-label")), "text": "", "id": a.get("id", "")}

    def handle_data(self, data):
        if self._button is not None:
            self._button["text"] += data

    def handle_endtag(self, tag):
        if tag == "button" and self._button is not None:
            if not self._button["named"] and not self._button["text"].strip():
                self.unnamed.append(self._button["id"] or "(không id)")
            self._button = None


def scan(html: str) -> Scan:
    parser = Scan()
    parser.feed(html)
    return parser


# ======================================================================================
# NHÓM 1 — Biến CSS và màu
# ======================================================================================

def group_1() -> None:
    header("NHÓM 1 — Biến CSS và độ tương phản")
    defined = set(re.findall(r"(?<![\w-])(--[\w-]+)\s*:", ALL_CSS))
    # Đặt từ JS, có giá trị mặc định ngay tại chỗ dùng.
    defined |= {"--mx", "--my", "--d", "--i"}
    used = set(re.findall(r"var\((--[\w-]+)", ALL_CSS + "".join(SCRIPTS.values())))
    missing = sorted(used - defined)
    check("mọi biến CSS đang dùng đều đã định nghĩa", not missing, str(missing))

    tokens = dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", STYLES["styles"]))
    pairs = [("--ink", "--bg"), ("--body", "--bg"), ("--muted", "--bg"), ("--faint", "--bg"),
             ("--body", "--bg-sky"), ("--muted", "--bg-sky"), ("--faint", "--bg-sky"),
             ("--body", "--bg-mint"), ("--muted", "--bg-mint"), ("--muted", "--bg-alt"), ("--faint", "--bg-alt"),
             ("--sky-ink", "--bg-sky"), ("--mint-ink", "--bg-mint"), ("--amber-ink", "--bg-warm"),
             ("--violet-ink", "--bg"), ("--body", "--bg-warm"), ("--sky", "--bg")]
    for fg, bg in pairs:
        ratio = contrast(tokens[fg], tokens[bg])
        check(f"{fg} trên {bg} đạt 4,5:1 ({ratio:.2f})", ratio >= 4.5)

    # Chữ trắng phải đọc được ở MỌI điểm dừng của dải màu nền nút.
    grad = re.search(r"--grad:linear-gradient\(([^;]+)\);", STYLES["styles"]).group(1)
    for stop in re.findall(r"#[0-9a-fA-F]{6}", grad):
        ratio = contrast("#ffffff", stop)
        check(f"chữ trắng trên {stop} của dải nền nút đạt 4,5:1 ({ratio:.2f})", ratio >= 4.5)
    text_grad = re.search(r"--grad-text:linear-gradient\(([^;]+)\);", STYLES["styles"]).group(1)
    for stop in re.findall(r"#[0-9a-fA-F]{6}", text_grad):
        ratio = contrast("#ffffff", stop)
        check(f"chữ lớn màu {stop} trên nền trắng đạt 3:1 ({ratio:.2f})", ratio >= 3.0)


# ======================================================================================
# NHÓM 2 — Chuyển động
# ======================================================================================

def group_2() -> None:
    header("NHÓM 2 — Chuyển động")
    check("có khối giảm chuyển động", "prefers-reduced-motion:reduce" in STYLES["styles"])
    block = STYLES["styles"].split("prefers-reduced-motion:reduce")[-1]
    check("giảm chuyển động tắt mọi animation", "animation:none!important" in block)
    check("giảm chuyển động hiện ngay phần ẩn chờ cuộn",
          "[data-reveal]" in block and "[data-count]" in block)
    check("home.js bỏ qua màn minh họa khi giảm chuyển động", "|| REDUCED) return" in SCRIPTS["home"])

    # Chỉ transform và opacity để không tính lại bố cục. Hai ngoại lệ không ảnh hưởng bố cục.
    allowed = {"transform", "opacity", "--spin", "background-position"}
    bad = []
    for name, body in re.findall(r"@keyframes\s+([\w-]+)\s*\{((?:[^{}]*\{[^{}]*\})*)[^{}]*\}", ALL_CSS):
        props = set(re.findall(r"([\w-]+)\s*:", re.sub(r"\d+%|from|to", "", body)))
        if props - allowed:
            bad.append((name, sorted(props - allowed)))
    check("keyframes chỉ tác động transform và opacity", not bad, str(bad))
    check("mọi animation dùng keyframes đã khai báo", not _unknown_animations(), str(_unknown_animations()))

    # Nội dung chỉ được ẩn khi JS đang chạy; JS hỏng thì trang vẫn đọc được.
    hidden = re.findall(r"([^{}\n]*\[data-(?:reveal|count)\][^{}\n]*)\{[^}]*opacity:0", STYLES["styles"])
    check("phần ẩn chờ cuộn chỉ áp dụng khi có lớp .js", hidden and all(".js" in h for h in hidden), str(hidden))
    check("trang chủ gắn lớp .js từ sớm", "classList.add('js')" in PAGES["index"])
    check("nút tạm dừng có sẵn trong màn minh họa", 'id="demoToggle"' in PAGES["index"])
    check("nút tạm dừng dừng luôn nền chuyển động", "motion-paused" in SCRIPTS["home"]
          and ".motion-paused *" in STYLES["styles"])
    check("nút ẩn thật khi chưa chạy (display không đè hidden)", ".demo-toggle[hidden]" in STYLES["styles"])
    check("số đếm lên kết thúc đúng số thật", "nf.format(target)" in SCRIPTS["home"])
    check("API hỏng vẫn hiện số dự phòng", "loadStats().finally(setupCounters)" in SCRIPTS["home"])


def _unknown_animations() -> list:
    declared = set(re.findall(r"@keyframes\s+([\w-]+)", ALL_CSS))
    keywords = {"none", "linear", "infinite", "both", "forwards", "ease-in-out", "ease", "step-end"}
    unknown = []
    for value in re.findall(r"animation:([^;}]+)", ALL_CSS):
        first = value.strip().split()[0].replace("!important", "")
        if first in keywords:
            continue
        if first not in declared:
            unknown.append(first)
    return sorted(set(unknown))


# ======================================================================================
# NHÓM 3 — HTML khớp với JS
# ======================================================================================

def group_3() -> None:
    header("NHÓM 3 — HTML khớp với JS")
    for page, script in (("index", "home"), ("chat", "chat"), ("watch", "watch")):
        ids = set(scan(PAGES[page]).ids)
        wanted = set(re.findall(r"""\$\('#([\w-]+)'\)""", SCRIPTS[script]))
        missing = sorted(wanted - ids)
        check(f"{script}.js chỉ dùng ID có trong {page}.html", not missing, str(missing))
    keys = set(re.findall(r'data-stat="([\w_]+)"', PAGES["index"]))
    known = set(re.findall(r"^\s*(\w+):\s*s\.", SCRIPTS["home"], re.M))
    check("mọi data-stat đều được home.js đổ số", keys <= known, str(sorted(keys - known)))

    welcome_html = re.search(r'<div class="welcome" id="welcome">(.*?)<div class="suggest"', PAGES["chat"], re.S).group(1)
    welcome_js = re.search(r'<div class="welcome" id="welcome">(.*?)<div class="suggest"', SCRIPTS["chat"], re.S).group(1)
    squash = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    check("trang chat nạp charts.js trước chat.js",
          0 < PAGES["chat"].find("/static/charts.js") < PAGES["chat"].find("/static/chat.js"))
    check("nhãn biểu đồ không đi qua innerHTML (tên doanh nghiệp là dữ liệu ngoài)",
          not re.search(r"\.innerHTML|insertAdjacentHTML", SCRIPTS["charts"]))
    # Máy chủ giới hạn số chuỗi theo số màu có sẵn; thiếu màu thì đường thứ năm vẽ ra không thấy.
    from src.agent import chart_data
    colors = re.findall(r"--c\d:(#[0-9a-f]{6})", STYLES["chat"])
    check("đủ màu cho số chuỗi nhiều nhất", len(colors) >= max(chart_data.MAX_LINES, chart_data.MAX_METRICS))
    for color in colors:
        check(f"màu chuỗi {color} trên nền trắng đạt 3:1", contrast(color, "#ffffff") >= 3.0)
    forms = set(re.findall(r'"form": "(\w+)"', (ROOT / "src" / "agent" / "chart_data.py").read_text(encoding="utf-8")))
    check("mọi dạng biểu đồ máy chủ gửi đều có chỗ vẽ", forms == {"columns", "lines", "bars"}, str(forms))
    from src.chat.store import TITLE_CHARS
    check("ô đổi tên giới hạn đúng độ dài máy chủ lưu", f"maxLength = {TITLE_CHARS};" in SCRIPTS["chat"])
    check("câu trả lời bị dừng nói rõ là chưa đối chiếu", "chưa được đối chiếu với dữ liệu nguồn" in SCRIPTS["chat"])

    check("màn chào trong JS giống hệt trong HTML", squash(welcome_html) == squash(welcome_js))

    # Trang chặn câu quá ngắn trước khi gửi; ngưỡng phải trùng máy chủ, lệch là lại ra lỗi 422.
    server_py = (ROOT / "web" / "server.py").read_text(encoding="utf-8")
    server_min = re.search(r"question: str = Field\(min_length=(\d+)", server_py).group(1)
    page_min = re.search(r"const MIN_QUESTION = (\d+);", SCRIPTS["chat"]).group(1)
    check(f"độ dài tối thiểu câu hỏi trùng máy chủ ({page_min} và {server_min})", page_min == server_min)
    check("lỗi bị từ chối không kèm lời nhắc LM Studio", "err.rejected ? ''" in SCRIPTS["chat"])

    home_ids = set(scan(PAGES["index"]).ids)
    anchors = [h[1:] for h in scan(PAGES["index"]).links if h.startswith("#") and len(h) > 1]
    check("liên kết trong trang đều có đích", set(anchors) <= home_ids, str(sorted(set(anchors) - home_ids)))
    # Lớp mà trang khác đang dựa vào, không được đổi tên khi sửa styles.css.
    for name in (".btn-primary", ".btn-ghost", ".brand-mark", ".dot-ok", ".dot-bad", ".tag-num", ".tag-auto"):
        check(f"styles.css còn lớp {name}", name in STYLES["styles"])
    check("thanh điều hướng không ảnh hưởng liên kết a.nav của trang theo dõi", "header.nav{" in STYLES["styles"])


# ======================================================================================
# NHÓM 4 — Tiếp cận và tự chủ
# ======================================================================================

def group_4() -> None:
    header("NHÓM 4 — Tiếp cận và không phụ thuộc bên ngoài")
    for page, html in PAGES.items():
        s = scan(html)
        check(f"{page}: khai báo lang=\"vi\"", '<html lang="vi">' in html)
        check(f"{page}: có viewport", 'name="viewport"' in html)
        check(f"{page}: đúng một thẻ h1", s.headings.count(1) == 1, str(s.headings))
        jumps = [(a, b) for a, b in zip(s.headings, s.headings[1:]) if b > a + 1]
        check(f"{page}: không nhảy cấp tiêu đề", not jumps, str(jumps))
        check(f"{page}: mọi nút đều có tên", not s.unnamed, str(s.unnamed))
        check(f"{page}: không tải tài nguyên từ bên ngoài", not s.external, str(s.external))
        icon = re.search(r'<link rel="icon"[^>]*>', html).group(0)
        check(f"{page}: biểu tượng tab không dùng emoji", "<text" not in icon)
    check("trang chủ có đường tắt tới nội dung chính", 'class="skip-link"' in PAGES["index"]
          and 'id="main"' in PAGES["index"])
    check("có vòng nhìn thấy được khi dùng bàn phím", ":focus-visible" in STYLES["styles"])
    check("không dùng Google Fonts", "fonts.googleapis" not in "".join(STYLES.values()) + "".join(PAGES.values()))
    for font in re.findall(r'url\("/static/fonts/([^"]+)"\)', STYLES["styles"]):
        check(f"tệp font {font} tồn tại", (STATIC / "fonts" / font).is_file())
    check("kèm giấy phép font", (STATIC / "fonts" / "OFL.txt").is_file())

    # Hai lỗi đã đo được: tràn ngang khi có thanh bên và nút dưới 44px trên điện thoại.
    check("khung hội thoại tính theo khung chứa, không theo cửa sổ",
          "min(830px,92vw)" not in STYLES["chat"] and ".thread{width:min(830px,calc(100% - 40px))" in STYLES["chat"])
    check("nút thanh tiêu đề đủ 44px trên điện thoại", "width:44px;height:44px" in STYLES["chat"])


# ======================================================================================
# NHÓM 5 — Nội dung cam kết không rơi mất
# ======================================================================================

def group_5() -> None:
    header("NHÓM 5 — Lời nói thật còn nguyên sau khi đổi giao diện")
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", PAGES["index"]))
    for phrase in ("Giới hạn — nói thẳng", "Báo cáo thường niên Việt Nam mới phủ rổ VN30", "Không quy đổi tỷ giá",
                   "Đồ thị trích từ hồ sơ chỉ phủ", "Mô hình đang dùng chưa được chấm lại", "Câu hỏi được gửi ra ngoài",
                   "Chỉ có số liệu theo năm",
                   "Gợi ý đầu tư chưa được kiểm định ngược", "Bộ câu tra số thường: 56/56",
                   "con số đúng trên bộ câu khó", "Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ"):
        check(f"còn câu: {phrase}", phrase in plain)
    # Mô hình gọi qua API: không được hứa "chạy hoàn toàn trên máy" hay "không gửi dữ liệu ra ngoài".
    for stale in ("100% chính xác", "số không bao giờ đi qua mô hình", "8.001", "chạy hoàn toàn trên máy",
                  "không gửi dữ liệu ra ngoài"):
        check(f"không còn câu cũ: {stale}", stale not in plain)


# ======================================================================================
# NHÓM 6 — Số trong màn minh họa là số thật
# ======================================================================================

def group_6() -> None:
    header("NHÓM 6 — Số trong màn minh họa là số thật (cần Neo4j)")
    data = json.loads(re.search(r'id="demoData">(.*?)</script>', PAGES["index"], re.S).group(1))
    check("có đủ ba ví dụ", len(data) == 3)
    first = data[0]
    for row in first["rows"]:
        shown = f"{row['value']:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
        check(f"HTML tĩnh hiện đúng ví dụ đầu: {shown}", f"<span data-demo-value>{shown}</span>" in PAGES["index"])
    check("HTML tĩnh hiện đúng câu hỏi đầu", first["q"] in PAGES["index"])

    from src.agent.tools import graph
    try:
        g = graph()
        g.run("RETURN 1")
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA phần đối chiếu đồ thị: không kết nối được Neo4j ({str(exc)[:80]})")
        skipped.append("đối chiếu đồ thị")
        return
    for ex in data:
        rows = g.run("MATCH (:Company {ticker: $t})-[:HAS_FINANCIALS]->(f:FinancialYear {fiscal_year: $y}) RETURN f AS d",
                     t=ex["ticker"], y=ex["year"])
        check(f"{ex['ticker']} {ex['year']}: có trong đồ thị", bool(rows))
        if not rows:
            continue
        d = dict(rows[0]["d"])
        for row in ex["rows"]:
            real = round(float(d[row["metric"]]) / row["divisor"], 2)
            check(f"{ex['ticker']} {row['metric']}: {row['value']} {row['unit']} khớp đồ thị ({real})",
                  real == row["value"])
            unit_currency = row["unit"].split()[-1]
            expected = {"đồng": "VND"}.get(unit_currency, unit_currency)
            check(f"{ex['ticker']} {row['metric']}: đúng đồng tiền {d.get('currency')}", d.get("currency") == expected)
        if ex["source"].count("hồ sơ "):
            check(f"{ex['ticker']}: mã hồ sơ nguồn đúng", d.get("accession") in ex["source"], d.get("accession"))


if __name__ == "__main__":
    group_1()
    group_2()
    group_3()
    group_4()
    group_5()
    group_6()
    print()
    if failures:
        print(f"CÓ {len(failures)} CA SAI")
        for failure in failures:
            print(f"  - {failure}")
        raise SystemExit(1)
    note = f" (đã bỏ qua {', '.join(skipped)})" if skipped else ""
    print(f"TẤT CẢ CÁC CA ĐỀU ĐÚNG{note}")
