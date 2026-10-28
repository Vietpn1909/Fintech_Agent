"""Bước 28: Sửa số liệu XBRL bị khai sai bậc (×1.000) trong đồ thị — chỉ những chỗ đã đổi.

    .venv/Scripts/python.exe scripts/28_fix_xbrl_scale.py            # chạy thử: liệt kê
    .venv/Scripts/python.exe scripts/28_fix_xbrl_scale.py --apply    # ghi vào Neo4j

`extract_facts_from_data` nay bắt trường hợp doanh nghiệp khai cùng một con số bằng hai mã
lệch nhau đúng 1.000 lần (xem `_resolve_scale_conflicts` trong src/ingest/xbrl.py). Số đã
nạp trước đó vẫn mang giá trị sai. Script này tách lại số liệu của MỌI doanh nghiệp Mỹ đang
có trong đồ thị bằng mã mới, so với giá trị đang lưu, và chỉ ghi lại doanh nghiệp có khác
biệt — bằng đúng đường ghi của bước 05 (`facts_to_year_rows` → `upsert_financial_years`).
Không nạp lại toàn bộ: bước 05 ghi đè cả 6.000 doanh nghiệp, ở đây chỉ chạm chỗ cần sửa.
"""

import argparse
import json
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console

from config.settings import RAW_DIR, settings  # noqa: F401 — chỉnh stdout sang UTF-8
from src.graph.store import GraphStore
from src.ingest.xbrl import METRIC_TAGS, extract_facts_from_data, facts_to_year_rows
from src.obs import logs

console = Console()
ZIP_PATH = RAW_DIR / "companyfacts.zip"
MIN_YEAR = 2015                       # cùng ngưỡng mặc định của bước 05
METRICS = tuple(METRIC_TAGS)

_zip: Optional[zipfile.ZipFile] = None


def _init() -> None:
    global _zip
    _zip = zipfile.ZipFile(ZIP_PATH)


def _rows(args: Tuple[str, str, str]) -> Tuple[str, List[dict]]:
    ticker, cik, name = args
    try:
        data = json.loads(_zip.read(f"CIK{int(cik):010d}.json"))
    except Exception:  # noqa: BLE001 — không có trong zip: bước 05 cũng bỏ qua
        return ticker, []
    rows = facts_to_year_rows(extract_facts_from_data(data, ticker), name=name)
    return ticker, [r for r in rows if r["fiscal_year"] >= MIN_YEAR]


def main() -> None:
    ap = argparse.ArgumentParser(description="Sua so lieu XBRL khai sai bac trong do thi")
    ap.add_argument("--apply", action="store_true", help="ghi vao Neo4j")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    g = GraphStore()
    try:
        companies = g.run("MATCH (c:Company) WHERE c.cik IS NOT NULL AND coalesce(c.market,'US') <> 'VN' "
                          "RETURN c.ticker AS t, c.cik AS cik, c.name AS name")
        stored: Dict[str, dict] = {}
        for r in g.run("MATCH (c:Company)-[:HAS_FINANCIALS]->(f:FinancialYear) "
                       "WHERE c.cik IS NOT NULL RETURN f.key AS key, f AS f"):
            stored[r["key"]] = dict(r["f"])
    finally:
        g.close()
    console.print(f"[cyan]{len(companies):,} doanh nghiệp Mỹ · {len(stored):,} bản ghi năm đang lưu[/]")

    changed: Dict[str, List[dict]] = {}
    diffs: List[tuple] = []
    payload = [(c["t"], c["cik"], c["name"]) for c in companies]
    with ProcessPoolExecutor(max_workers=args.workers, initializer=_init) as pool:
        for ticker, rows in pool.map(_rows, payload, chunksize=25):
            for row in rows:
                old = stored.get(row["key"])
                if old is None:
                    continue          # năm chưa từng nạp: không phải việc của bước sửa này
                for m in METRICS:
                    if m in row and old.get(m) != row[m]:
                        diffs.append((ticker, row["fiscal_year"], m, old.get(m), row[m]))
                        changed.setdefault(ticker, rows)

    for t, y, m, a, b in sorted(diffs):
        console.print(f"  {t:8} {y} {m:20} {a!s:>22} → {b!s:>18}")
    console.print(f"[bold]{len(diffs)} con số ở {len(changed)} doanh nghiệp khác với đồ thị[/]")

    if not args.apply:
        console.print("[yellow]CHẠY THỬ — thêm --apply để ghi vào Neo4j.[/]")
        return
    g = GraphStore()
    try:
        # Chỉ ghi các năm ĐÃ có trong đồ thị — không tự thêm năm mới qua bước sửa.
        rows = [r for t in changed for r in changed[t] if r["key"] in stored]
        written = g.upsert_financial_years(rows)
    finally:
        g.close()
    console.print(f"[green]Đã ghi lại {written} bản ghi năm của {len(changed)} doanh nghiệp[/]")
    logs.log_ingest("fix_xbrl_scale", "ok", values=len(diffs), companies=len(changed))


if __name__ == "__main__":
    main()
