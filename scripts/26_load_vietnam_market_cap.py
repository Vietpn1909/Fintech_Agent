"""Bước 26: Gắn vốn hóa thị trường cho doanh nghiệp Việt Nam (để tính P/E, P/B tham khảo).

    .venv/Scripts/python.exe scripts/26_load_vietnam_market_cap.py --apply

MỘT lần gọi VCI cho cả sàn — chính danh sách niêm yết mà bước 12 vẫn gọi, nay dùng thêm
trường `marketCap` (đồng). Ghi lên node Company hai thuộc tính:

    market_cap        vốn hóa, đồng
    market_cap_asof   ngày LẤY về (YYYY-MM-DD)

⚠️ VCI KHÔNG ghi vốn hóa tính tại ngày nào, nên ngày lưu là ngày hệ thống lấy về. Vốn hóa
đổi theo giá mỗi phiên: chức năng gợi ý đầu tư không dùng vốn hóa quá `MAX_MCAP_AGE_DAYS`
ngày tuổi (xem src/agent/advisor.py), và mọi P/E hiển thị đều kèm ngày này.

Chỉ GHI ĐÈ hai thuộc tính trên, không đụng thuộc tính nào khác của node, không tạo node
hay cạnh mới — nên mọi chức năng đọc đồ thị khác không thấy gì thay đổi.
"""

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows
from src.graph.store import GraphStore
from src.ingest.vietnam import fetch_universe
from src.obs import logs

console = Console()


def market_cap_rows(universe, asof: str):
    """Dòng ghi được: chỉ mã có vốn hóa là số dương. Vốn hóa 0 hay thiếu là KHÔNG BIẾT,
    không phải bằng 0 — ghi 0 vào sẽ cho ra P/E bằng 0 như thể cổ phiếu cho không."""
    rows = []
    for u in universe:
        cap = u.get("market_cap")
        if isinstance(cap, (int, float)) and not isinstance(cap, bool) and cap > 0:
            rows.append({"ticker": f"{u['symbol']}.VN", "market_cap": float(cap), "asof": asof})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Gan von hoa thi truong cho doanh nghiep Viet Nam")
    ap.add_argument("--apply", action="store_true", help="ghi vao Neo4j")
    args = ap.parse_args()

    asof = dt.date.today().isoformat()
    universe = fetch_universe()
    rows = market_cap_rows(universe, asof)
    console.print(f"[cyan]{len(universe):,} mã niêm yết · {len(rows):,} mã có vốn hóa[/] "
                  f"(ngày lấy {asof})")

    if not args.apply:
        console.print("[yellow]CHẠY THỬ — thêm --apply để ghi vào Neo4j.[/]")
        return

    g = GraphStore()
    try:
        # MATCH, không MERGE: mã chưa có trong đồ thị (chưa nạp số liệu) thì bỏ qua, không
        # tạo node Company rỗng chỉ mang vốn hóa.
        written = g.run(
            """
            UNWIND $rows AS row
            MATCH (c:Company {ticker: row.ticker})
            SET c.market_cap = row.market_cap, c.market_cap_asof = row.asof
            RETURN count(c) AS n
            """,
            rows=rows,
        )[0]["n"]
    finally:
        g.close()
    console.print(f"[green]Đã gắn vốn hóa cho {written:,} doanh nghiệp[/]")
    logs.log_ingest("vn_market_cap", "ok", with_cap=len(rows), written=written)


if __name__ == "__main__":
    main()
