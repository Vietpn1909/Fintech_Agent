"""Kiểm phần xuất hồ sơ doanh nghiệp ra PDF và Excel.

Một tệp gửi đi không còn lớp đối chiếu số nào đứng cạnh, nên điều phải chứng minh là: số trong
tệp đúng với dữ liệu, cảnh báo không bị rơi mất, và phần này không chạm gì vào phần đang chạy.

Nhóm 1–5 dùng dữ liệu giả, không cần dịch vụ. Nhóm 6 cần Neo4j; không kết nối được thì tự bỏ
qua và nói rõ là đã bỏ qua.

Chạy:  .venv/Scripts/python.exe tests/test_export.py
"""

import io
import sys
import unicodedata
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pypdfium2 as pdfium

from src.agent import advisor, data_quality
from src.agent import export_profile as E
from web import server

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


def year(fy: int, **values) -> dict:
    return {"fiscal_year": fy, "period_end": f"{fy}-12-31", "currency": "VND",
            "accession": f"VCI:AAA:{fy}", "derived": [], **values}


def vn_years(count: int = 5) -> list:
    return [year(2026 - count + i, revenue=1000e9 + 100e9 * i, net_income=100e9 + 20e9 * i,
                 total_assets=2000e9, stockholders_equity=1000e9, total_liabilities=1000e9,
                 cash_and_equivalents=200e9, operating_cash_flow=120e9, operating_income=130e9)
            for i in range(count)]


def rated(name: str = "Công ty Thử nghiệm", ticker: str = "AAA.VN", years=None, **extra) -> dict:
    """Hồ sơ giả có điểm, chấm bằng chính `score_company` để luôn đúng hình dạng thật."""
    years = years or vn_years()
    company = {"ticker": ticker, "name": name, "sector": "Technology", "years": years,
               "market_cap": 1500e9, "market_cap_asof": "2099-01-01"}
    ctx = {"sector": "Technology", "by_year": {}, "pe_pool": [],
           "macro": {"status": "thieu", "ly_do": "không có"},
           "global": {"status": "thieu", "ly_do": "không có"}}
    rating = advisor.score_company(company, ctx)
    rating.update(canh_bao=advisor.DISCLAIMER, chua_xet=advisor._not_considered(rating),
                  phuong_phap=advisor._methodology())
    return {"status": "ok", "ticker": ticker, "company": name, "company_vi": name, "exchange": "HSX",
            "sector": "Technology", "generated_at": "2026-11-06 09:30", "source": E.SOURCE_VN,
            "years": years, "metrics": [m for m in E.METRIC_LABELS if any(y.get(m) is not None for y in years)],
            "suspects": set(), "rating": rating, "not_rated_reason": None, **extra}


def unrated(name: str = "Sample Inc", ticker: str = "SMPL", years=None, **extra) -> dict:
    years = years or [dict(year(2020 + i, revenue=1e8 + i * 1e7, total_assets=5e8), currency="USD",
                           accession=f"0000-{i}", eps_diluted=1.25) for i in range(5)]
    return {"status": "ok", "ticker": ticker, "company": name, "company_vi": None, "exchange": "NYSE",
            "sector": "Software", "generated_at": "2026-11-06 09:30", "source": E.SOURCE_US, "years": years,
            "metrics": [m for m in E.METRIC_LABELS if any(y.get(m) is not None for y in years)],
            "suspects": set(), "rating": None, "not_rated_reason": E.NOT_RATED, **extra}


def pdf_text(content: bytes) -> str:
    doc = pdfium.PdfDocument(content)
    out = []
    for i in range(len(doc)):
        page = doc[i]
        textpage = page.get_textpage()
        out.append(textpage.get_text_range())
        textpage.close()
        page.close()
    doc.close()
    return unicodedata.normalize("NFC", "\n".join(out))


def squeezed(text: str) -> str:
    """Bỏ mọi khoảng trắng: chữ xuống dòng trong PDF vẫn so được với câu gốc."""
    return "".join(text.split())


def xlsx_all_text(content: bytes) -> str:
    wb = load_workbook(io.BytesIO(content))
    return "\n".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)


def financial_cell(wb, metric: str, fy: int):
    ws = wb["Số liệu tài chính"]
    columns = {c.value: c.column for c in ws[4] if c.value}
    label = E.METRIC_LABELS[metric]
    for row in ws.iter_rows(min_row=5, max_col=1):
        if str(row[0].value).startswith(label):
            return ws.cell(row=row[0].row, column=columns[fy])
    return None


# ======================================================================================
# NHÓM 1 — Cách viết con số
# ======================================================================================

def group_1() -> None:
    header("NHÓM 1 — Cách viết con số trong bản PDF")
    check("số lẻ theo kiểu Việt Nam", E.vn_number(1234567.5) == "1.234.567,50", E.vn_number(1234567.5))
    check("số âm giữ dấu", E.vn_number(-1234.5) == "-1.234,50", E.vn_number(-1234.5))
    check("số nguyên không thêm phần lẻ", E.vn_number(7) == "7")
    check("thiếu số là dấu gạch, không phải 0", E.vn_number(None) == "—")
    check("True không bị đọc thành 1", E.vn_number(True) == "—")
    check("VND theo tỷ đồng", E.money_scale("VND") == ("tỷ đồng", 1e9))
    check("USD theo triệu", E.money_scale("USD") == ("triệu USD", 1e6))
    check("đồng tiền khác giữ nguyên, không quy đổi", E.money_scale("TWD") == ("triệu TWD", 1e6))

    row = year(2025, revenue=107486475936000.0)
    check("cùng cách làm tròn với khung chat (`_vnd_text`)",
          f"{E._metric_cell('revenue', row)} tỷ đồng" == advisor._vnd_text(107486475936000.0),
          E._metric_cell("revenue", row))
    check("ô thiếu số là dấu gạch", E._metric_cell("capex", row) == "—")
    check("số 0 thật vẫn hiện là 0", E._metric_cell("capex", year(2025, capex=0.0)) == "0,00")
    usd = dict(year(2025, revenue=2_500_000.0, eps_diluted=7.46), currency="USD")
    check("USD chia theo triệu", E._metric_cell("revenue", usd) == "2,50")
    check("EPS không bị chia theo triệu", E._metric_cell("eps_diluted", usd) == "7,46")
    check("số suy ra có dấu †",
          E._metric_cell("gross_profit", year(2025, gross_profit=5e9, derived=["gross_profit"])) == "5,00 †")
    check("ngày viết kiểu Việt Nam", E._date_vn("2025-12-31") == "31/12/2025")
    check("ngày thiếu không làm hỏng", E._date_vn(None) == "—")
    check("tên tệp sạch ký tự lạ", E.filename_for('BRK/B"x', "pdf", "2026-11-06 09:30") == "ho_so_BRK_B_x_2026-11-06.pdf")
    check("tên tệp giữ dấu chấm của mã", E.filename_for("FPT.VN", "xlsx", "2026-11-06 09:30") == "ho_so_FPT.VN_2026-11-06.xlsx")


# ======================================================================================
# NHÓM 2 — Excel
# ======================================================================================

def group_2() -> None:
    header("NHÓM 2 — Bản Excel")
    report = rated()
    content = E.to_xlsx(report)
    wb = load_workbook(io.BytesIO(content))
    text = xlsx_all_text(content)
    check("hồ sơ có điểm đủ bốn sheet",
          wb.sheetnames == ["Tổng quan", "Điểm chi tiết", "Số liệu tài chính", "Ghi chú"], str(wb.sheetnames))
    check("mức gợi ý có trong tệp", report["rating"]["muc"] in text)
    check("cảnh báo đầy đủ không bị cắt", advisor.DISCLAIMER in text)
    check("nêu rõ những gì chưa xét", all(x in text for x in report["rating"]["chua_xet"]))
    check("tác giả tệp không lộ thông tin cá nhân", wb.properties.creator == "FinGraph", wb.properties.creator)

    raw = 107486475936123.0  # chữ số lẻ tới hàng đơn vị đồng, đúng dạng số VCI
    years = vn_years()
    years[-1]["revenue"] = raw
    wb2 = load_workbook(io.BytesIO(E.to_xlsx(rated(years=years))))
    check("số gốc giữ nguyên, không làm tròn", financial_cell(wb2, "revenue", 2025).value == raw,
          str(financial_cell(wb2, "revenue", 2025).value))
    check("chỉ tiêu không có số thì bỏ dòng", financial_cell(wb2, "capex", 2025) is None)

    us = unrated()
    us["years"][0].pop("revenue")
    wb3 = load_workbook(io.BytesIO(E.to_xlsx(us)))
    check("hồ sơ không có điểm chỉ hai sheet", wb3.sheetnames == ["Tổng quan", "Số liệu tài chính"], str(wb3.sheetnames))
    check("năm thiếu số để trống, không điền 0", financial_cell(wb3, "revenue", 2020).value is None)
    check("nói rõ vì sao không có điểm", E.NOT_RATED in xlsx_all_text(E.to_xlsx(us)))

    # Tên doanh nghiệp đến từ nguồn ngoài; người nhận tệp mở ra thì công thức sẽ chạy.
    evil = rated(name='=HYPERLINK("http://x","bấm")', ticker="AAA.VN")
    wb4 = load_workbook(io.BytesIO(E.to_xlsx(evil)))
    title = wb4["Tổng quan"]["A1"]
    check("chữ bắt đầu bằng = không thành công thức", title.data_type == "s", title.data_type)
    bad = {**unrated(), "company_vi": "=1+1"}
    wb5 = load_workbook(io.BytesIO(E.to_xlsx(bad)))
    cells = [c for row in wb5["Tổng quan"].iter_rows() for c in row if c.value == "=1+1"]
    check("ô tên tiếng Việt cũng là chữ", cells and all(c.data_type == "s" for c in cells))
    try:
        E.to_xlsx(unrated(name="Tên\x01có\x08ký tự điều khiển"))
        check("ký tự điều khiển không làm hỏng tệp", True)
    except Exception as exc:  # noqa: BLE001
        check("ký tự điều khiển không làm hỏng tệp", False, repr(exc))

    # Cảnh báo số liệu đi theo đúng ô đó.
    flagged = unrated()
    flagged["suspects"] = {(2022, "total_assets")}
    wb6 = load_workbook(io.BytesIO(E.to_xlsx(flagged)))
    cell = financial_cell(wb6, "total_assets", 2022)
    clean = financial_cell(wb6, "total_assets", 2023)
    check("ô đáng ngờ có ghi chú cảnh báo", cell.comment and data_quality.WARNING in cell.comment.text)
    check("ô đáng ngờ được tô màu", cell.fill.fgColor.rgb.endswith("FEE2E2"), cell.fill.fgColor.rgb)
    check("ô bên cạnh không bị gắn nhầm", clean.comment is None)
    check("cảnh báo nêu lại bằng chữ, gọi đúng năm và chỉ tiêu",
          f"{data_quality.WARNING} (các ô tô đỏ): Tổng tài sản năm 2022." in xlsx_all_text(E.to_xlsx(flagged)))

    derived = vn_years()
    derived[-1].update(gross_profit=5e9, derived=["gross_profit"])
    cell = financial_cell(load_workbook(io.BytesIO(E.to_xlsx(rated(years=derived)))), "gross_profit", 2025)
    check("số hệ thống tự suy ra có ghi chú", cell.comment and "tự suy ra" in cell.comment.text)

    mixed = unrated()
    mixed["years"][0]["currency"] = "TWD"
    ws = load_workbook(io.BytesIO(E.to_xlsx(mixed)))["Số liệu tài chính"]
    check("đồng tiền ghi theo từng năm", (ws["B5"].value, ws["C5"].value) == ("TWD", "USD"),
          f"{ws['B5'].value}, {ws['C5'].value}")
    basis = vn_years()
    basis[-1]["revenue_basis"] = "Tổng thu nhập hoạt động (báo cáo ngân hàng)"
    check("nói rõ 'doanh thu' của ngân hàng là chỉ tiêu nào",
          "Tổng thu nhập hoạt động (báo cáo ngân hàng)" in xlsx_all_text(E.to_xlsx(rated(years=basis))))


# ======================================================================================
# NHÓM 3 — PDF
# ======================================================================================

def group_3() -> None:
    header("NHÓM 3 — Bản PDF")
    report = rated(name="Công ty Cổ phần Thử Nghiệm Đầu Tư Ưu Việt")
    content = E.to_pdf(report)
    text = pdf_text(content)
    check("là tệp PDF", content.startswith(b"%PDF"))
    check("dấu tiếng Việt đọc lại đúng", "Công ty Cổ phần Thử Nghiệm Đầu Tư Ưu Việt" in text)
    check("font được nhúng vào tệp", b"BeVietnamPro" in content)
    check("mức gợi ý có trong tệp", report["rating"]["muc"] in text, text[:300])
    check("tổng điểm đúng", E.vn_number(report["rating"]["diem_tong"], 1) in text)
    expected = advisor.DISCLAIMER.replace("⚠️", "")
    check("cảnh báo đầy đủ không bị cắt", squeezed(expected) in squeezed(text))
    check("mọi dòng chưa xét đều có", all(squeezed(x) in squeezed(text) for x in report["rating"]["chua_xet"]))
    check("không còn ký hiệu font không có", "⚠" not in text)
    check("mỗi trang đều nhắc đây là gợi ý của AI",
          text.count("Gợi ý do AI đưa ra") >= len(pdfium.PdfDocument(content)))
    doc = pdfium.PdfDocument(content)
    check("tác giả tệp không lộ thông tin cá nhân", doc.get_metadata_value("Author") == "FinGraph")
    bitmap = doc[0].render(scale=0.5).to_pil().convert("L")
    check("trang có nội dung, không trắng trơn", bitmap.getextrema()[0] < 100, str(bitmap.getextrema()))
    doc.close()

    decomposed = unicodedata.normalize("NFD", "Công ty Đầu Tư Ưu Việt")
    check("chữ tổ hợp rời được ghép lại trước khi dựng", E._safe(decomposed) == "Công ty Đầu Tư Ưu Việt", E._safe(decomposed))
    amp = pdf_text(E.to_pdf(unrated(name="AT&T <Holdings>")))
    check("tên có & và < không làm hỏng tệp", "AT&T <Holdings>" in amp, amp[:200])
    check("ký tự font không có thành dấu hỏi, không ném lỗi", "Tên ? mới" in pdf_text(E.to_pdf(unrated(name="Tên 漢 mới"))))
    try:
        check("ký tự điều khiển không làm hỏng PDF", E.to_pdf(unrated(name="Tên\x01có\x08lạ")).startswith(b"%PDF"))
    except Exception as exc:  # noqa: BLE001
        check("ký tự điều khiển không làm hỏng PDF", False, repr(exc))
    try:
        check("tên rất dài vẫn tạo được tệp", E.to_pdf(unrated(name="Rất Dài " * 60)).startswith(b"%PDF"))
    except Exception as exc:  # noqa: BLE001
        check("tên rất dài vẫn tạo được tệp", False, repr(exc))

    us = pdf_text(E.to_pdf(unrated()))
    check("hồ sơ không có điểm nói rõ lý do", squeezed(E.NOT_RATED) in squeezed(us))
    check("hồ sơ không có điểm không hiện khối mức", "TỔNG ĐIỂM" not in us and "Chưa xếp mức" not in us)
    check("hồ sơ không có điểm không mạo nhận là gợi ý", "Gợi ý do AI" not in us and E.PLAIN_NOTICE in us)

    long_years = [year(2014 + i, revenue=(1000 + i) * 1e9) for i in range(12)]
    long_text = pdf_text(E.to_pdf(rated(years=long_years)))
    head = long_text.split("Số liệu tài chính")[1]
    check("PDF hiện đúng năm năm mới nhất", "2025" in head and "2021" in head and "2020" not in head.split("Kỳ kết thúc")[0])
    check("nói rõ PDF rút gọn, Excel có đủ", "5 năm gần nhất trong 12 năm" in long_text)

    mixed = unrated()
    mixed["years"][-1]["currency"] = "TWD"
    mixed_text = pdf_text(E.to_pdf(mixed))
    check("đơn vị đi theo từng cột", "triệu TWD" in mixed_text and "triệu USD" in mixed_text)

    flagged = unrated()
    flagged["suspects"] = {(2022, "total_assets")}
    flagged_text = pdf_text(E.to_pdf(flagged))
    check("số đáng ngờ có cảnh báo ngay tại ô", E.PDF_WARNING in flagged_text.split("Nguồn:")[0])
    check("không có số đáng ngờ thì không có cảnh báo", E.PDF_WARNING not in pdf_text(E.to_pdf(unrated())))
    older = pdf_text(E.to_pdf({**rated(years=long_years), "suspects": {(2015, "revenue")}}))
    check("số đáng ngờ ngoài năm năm vẫn được nêu", squeezed("Doanh thu thuần năm 2015") in squeezed(older))

    hint = {**rated()}
    hint["rating"] = {**hint["rating"], "ly_do_khong_xep_muc": ["Lý do một"], "muc": None}
    hinted = pdf_text(E.to_pdf(hint))
    check("chưa xếp mức thì nói rõ và nêu lý do", E.LEVELLESS in hinted and "Lý do một" in hinted)
    level_text = {name: E.to_pdf({**rated(), "rating": {**rated()["rating"], "muc": name}})
                  for name in ("Nên mua", "Theo dõi", "Tránh")}
    check("đủ ba mức đều tạo được", all(name in pdf_text(pdf) for name, pdf in level_text.items()))
    no_cap = rated()
    no_cap["rating"]["dinh_gia"] = {"status": "thieu_du_lieu", "ly_do": "chưa có vốn hóa"}
    check("thiếu vốn hóa thì nói lý do", "chưa có vốn hóa" in pdf_text(E.to_pdf(no_cap)))


# ======================================================================================
# NHÓM 4 — Điểm cuối
# ======================================================================================

def group_4() -> None:
    header("NHÓM 4 — Điểm cuối tải hồ sơ")
    client = TestClient(server.app, raise_server_exceptions=False)
    token = {"X-Access-Token": server.ACCESS_TOKEN}
    url = "/api/export/profile"

    check("từ xa không có mã truy cập thì bị chặn",
          client.get(url, params={"ticker": "AAA.VN", "format": "pdf"}).status_code == 401)
    check("thiếu định dạng bị từ chối", client.get(url, params={"ticker": "A"}, headers=token).status_code == 422)
    check("định dạng lạ bị từ chối",
          client.get(url, params={"ticker": "A", "format": "exe"}, headers=token).status_code == 422)
    check("mã quá dài bị từ chối",
          client.get(url, params={"ticker": "A" * 33, "format": "pdf"}, headers=token).status_code == 422)
    check("chỉ nhận GET", client.post(url, params={"ticker": "A", "format": "pdf"}, headers=token).status_code == 405)

    with mock.patch.object(E, "build_report", return_value=rated()):
        pdf = client.get(url, params={"ticker": "AAA.VN", "format": "pdf"}, headers=token)
        xlsx = client.get(url, params={"ticker": "AAA.VN", "format": "xlsx"}, headers=token)
        # Tải hồ sơ không gọi LLM, không được xếp hàng sau câu hỏi đang chạy.
        server._llm_gate.acquire()
        try:
            busy = client.get(url, params={"ticker": "AAA.VN", "format": "pdf"}, headers=token)
        finally:
            server._llm_gate.release()
    check("bản PDF đúng loại tệp", pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf")
    check("bản PDF đúng tên tệp",
          pdf.headers["content-disposition"] == 'attachment; filename="ho_so_AAA.VN_2026-11-06.pdf"',
          pdf.headers.get("content-disposition"))
    check("bản PDF đọc được", pdf.content.startswith(b"%PDF"))
    check("bản Excel đúng loại tệp", xlsx.status_code == 200 and "spreadsheetml" in xlsx.headers["content-type"])
    check("bản Excel đọc được", "Số liệu tài chính" in load_workbook(io.BytesIO(xlsx.content)).sheetnames)
    check("cổng LLM đang bận vẫn tải được", busy.status_code == 200)

    failed = {"status": "not_found", "ticker": "X", "message": "Không có doanh nghiệp mã X trong hệ thống."}
    with mock.patch.object(E, "build_report", return_value=failed):
        missing = client.get(url, params={"ticker": "X", "format": "pdf"}, headers=token)
    check("mã không có trả 404 kèm lời giải thích",
          missing.status_code == 404 and missing.json()["detail"] == failed["message"], missing.text)
    with mock.patch.object(E, "build_report", side_effect=RuntimeError("bolt://secret:7687 sập")):
        broken = client.get(url, params={"ticker": "AAA.VN", "format": "pdf"}, headers=token)
    check("lỗi bên trong trả 503", broken.status_code == 503, str(broken.status_code))
    check("lỗi không lộ chi tiết bên trong", "secret" not in broken.text, broken.text)


# ======================================================================================
# NHÓM 5 — Luật cảnh báo số liệu theo thị trường
# ======================================================================================

class FakeGraph:
    """Đồ thị giả cho `build_report`: một doanh nghiệp với chuỗi năm cho trước."""

    def __init__(self, years: list) -> None:
        self.years = years

    def run(self, query: str, **_params) -> list:
        if "HAS_FINANCIALS" in query:
            return [{"data": y} for y in self.years]
        return [{"name": "Doanh nghiệp giả", "name_vi": None, "exchange": "X", "sector": "Y", "sic_desc": None}]


def group_5() -> None:
    header("NHÓM 5 — Luật cảnh báo số liệu theo thị trường")
    # Tổng tài sản 2022 nhỏ cỡ 1.000 lần và số lẻ, mọi số khác tròn nghìn: đúng dạng khai sai bậc.
    years = [dict(year(2020 + i, total_assets=52_000_000.0 + i * 1000, revenue=9_000_000.0,
                       net_income=1_000_000.0, stockholders_equity=30_000_000.0), currency="USD")
             for i in range(5)]
    years[2]["total_assets"] = 52_345.0

    with mock.patch.object(E, "graph", return_value=FakeGraph(years)):
        foreign = E.build_report("XYZ")
        with mock.patch.object(advisor, "assess", return_value={"status": "ok", "ticker": "XYZ.VN", "nhom": {}}):
            domestic = E.build_report("XYZ.VN")
    check("doanh nghiệp ngoài Việt Nam: số sai bậc bị gắn cảnh báo", foreign["suspects"] == {(2022, "total_assets")},
          str(foreign["suspects"]))
    check("doanh nghiệp Việt Nam: không áp luật này (số VCI không có 'tròn nghìn' để so)",
          domestic["suspects"] == set(), str(domestic["suspects"]))


# ======================================================================================
# NHÓM 6 — Dữ liệu thật
# ======================================================================================

def group_6() -> None:
    header("NHÓM 6 — Dữ liệu thật (cần Neo4j)")
    from src.agent.tools import graph
    try:
        g = graph()
        g.run("RETURN 1")
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA nhóm 6: không kết nối được Neo4j ({str(exc)[:80]})")
        skipped.append("nhóm 6")
        return

    def counts() -> tuple:
        nodes = g.run("MATCH (n) RETURN count(n) AS n")[0]["n"]
        rels = g.run("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        return nodes, rels

    before = counts()

    # Mức và điểm phải trùng với khung chat: cùng một hàm, nhưng khóa lại cho chắc.
    for ticker in ("FPT.VN", "VCB.VN", "HPG.VN"):
        report = E.build_report(ticker)
        direct = advisor.assess(ticker)
        check(f"{ticker}: mức trùng khung chat", report["rating"]["muc"] == direct["muc"])
        check(f"{ticker}: tổng điểm trùng khung chat", report["rating"]["diem_tong"] == direct["diem_tong"])
        check(f"{ticker}: điểm từng nhóm trùng khung chat", report["rating"]["nhom"] == direct["nhom"])
        check(f"{ticker}: định giá trùng khung chat", report["rating"]["dinh_gia"] == direct["dinh_gia"])

        content = E.to_xlsx(report)
        wb = load_workbook(io.BytesIO(content))
        rows = g.run("MATCH (:Company {ticker: $t})-[:HAS_FINANCIALS]->(f:FinancialYear) RETURN f AS d", t=ticker)
        wrong = []
        total = 0
        for row in rows:
            data = dict(row["d"])
            for metric in E.METRIC_LABELS:
                if data.get(metric) is None:
                    continue
                total += 1
                cell = financial_cell(wb, metric, data["fiscal_year"])
                if cell is None or cell.value != float(data[metric]):
                    wrong.append((data["fiscal_year"], metric, data[metric], cell.value if cell else None))
        check(f"{ticker}: {total} ô Excel trùng từng số với đồ thị", total > 20 and not wrong, str(wrong[:3]))

        text = pdf_text(E.to_pdf(report))
        latest = report["years"][-1]
        shown = E._metric_cell("revenue", latest)
        check(f"{ticker}: PDF có doanh thu năm mới nhất ({shown})", shown in text)
        check(f"{ticker}: PDF có đúng mức và điểm",
              direct["muc"] in text and E.vn_number(direct["diem_tong"], 1) in text)
        check(f"{ticker}: không lộ lời nhắc cho người vận hành", "scripts/" not in text and "scripts/" not in xlsx_all_text(content))

    bank = E.build_report("VCB.VN")
    check("ngân hàng không có nhóm chất lượng lợi nhuận", "chat_luong_ln" not in bank["rating"]["nhom"])
    check("ngân hàng ghi rõ 'doanh thu' là chỉ tiêu nào", "báo cáo ngân hàng" in pdf_text(E.to_pdf(bank)))

    fpt = E.build_report("FPT.VN")
    valuation = fpt["rating"]["dinh_gia"]
    if valuation.get("status") == "ok":
        check("FPT: PDF có P/E và P/B", E.vn_number(valuation["pe"]) in pdf_text(E.to_pdf(fpt)))
    else:
        check("FPT: vốn hóa quá hạn thì nêu lý do", valuation["ly_do"] in pdf_text(E.to_pdf(fpt)))

    aapl = E.build_report("AAPL")
    check("doanh nghiệp Mỹ không có điểm", aapl["status"] == "ok" and aapl["rating"] is None)
    check("doanh nghiệp Mỹ ghi đúng nguồn", aapl["source"] == E.SOURCE_US)

    apt = E.build_report("APT")
    expected = data_quality.suspect_values({y["fiscal_year"]: y for y in apt["years"]})
    check("Alpha Pro Tech: bắt đúng số tổng tài sản 2021 khai sai bậc", (2021, "total_assets") in apt["suspects"])
    check("cảnh báo cùng luật với khung chat", apt["suspects"] == {(y, m) for y, m, _ in expected})
    check("Alpha Pro Tech: PDF cảnh báo tại ô", E.PDF_WARNING in pdf_text(E.to_pdf(apt)).split("Nguồn:")[0])
    check("doanh nghiệp Việt Nam không áp luật cảnh báo XBRL", fpt["suspects"] == set())

    # Phân giải tên bên trong `assess` mà trả về doanh nghiệp khác thì phải dừng, không xuất nhầm.
    other = {"status": "ok", "ticker": "VCB.VN", "muc": "Tránh", "nhom": {}, "dinh_gia": {}}
    with mock.patch.object(advisor, "assess", return_value=other):
        check("chấm nhầm sang doanh nghiệp khác thì từ chối, không xuất",
              E.build_report("FPT.VN")["status"] == "not_matched")
    hinted = {"status": "ok", "ticker": "FPT.VN", "muc": None, "nhom": {},
              "chua_xet": ["Định giá P/E, P/B không tính được: chưa có vốn hóa (chạy scripts/26_x.py)."],
              "dinh_gia": {"status": "thieu_du_lieu", "ly_do": "chưa có vốn hóa (chạy scripts/26_x.py)"}}
    with mock.patch.object(advisor, "assess", return_value=hinted):
        cleaned = E.build_report("FPT.VN")["rating"]
    check("lời nhắc người vận hành bị gỡ khỏi hồ sơ",
          "scripts/" not in cleaned["chua_xet"][0] and cleaned["dinh_gia"]["ly_do"] == "chưa có vốn hóa",
          str(cleaned["dinh_gia"]))

    check("mã không có: báo not_found", E.build_report("KHONGCOMANAY")["status"] == "not_found")
    check("không dò tên gần giống sang doanh nghiệp khác", E.build_report("Apple")["status"] == "not_found")
    check("phân biệt hoa thường, không đoán", E.build_report("fpt.vn")["status"] == "not_found")
    no_fin = g.run("MATCH (c:Company) WHERE c.ticker IS NOT NULL AND NOT (c)-[:HAS_FINANCIALS]->() "
                   "RETURN c.ticker AS t LIMIT 1")
    if no_fin:
        check("mã không có số liệu: báo no_data", E.build_report(no_fin[0]["t"])["status"] == "no_data")

    bad_year = g.run("MATCH (c:Company)-[:HAS_FINANCIALS]->(f:FinancialYear) WHERE f.fiscal_year > 2100 "
                     "RETURN c.ticker AS t LIMIT 1")
    if bad_year:
        report = E.build_report(bad_year[0]["t"])
        check("năm khai sai (quá xa) không vào hồ sơ",
              report["status"] != "ok" or all(y["fiscal_year"] <= 2100 for y in report["years"]))

    check("xuất hồ sơ không ghi gì vào đồ thị", counts() == before, f"{before} -> {counts()}")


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
