"""Bước 27: Nạp sẵn văn bản 10-K / 20-F cho các doanh nghiệp Mỹ lớn nhất.

    .venv/Scripts/python.exe scripts/27_preload_text.py              # chạy thử: in danh sách
    .venv/Scripts/python.exe scripts/27_preload_text.py --apply      # nạp thật (~40 giây/mã)

Không thêm khả năng mới: lần đầu hỏi một câu định tính về doanh nghiệp chưa có văn bản,
`search_filings` vẫn tự tải và lập chỉ mục (36–45 giây). Bước này làm trước việc đó cho
nhóm hay được hỏi nhất, để người dùng không phải chờ.

Dùng ĐÚNG hàm của đường tự nạp (`ingest_company_text`) — cùng cách tách đoạn, cùng kho,
cùng cách đánh dấu mức phủ — nên văn bản nạp sẵn và văn bản tự nạp không khác gì nhau.
Chạy lại được: mã đã có văn bản thì bỏ qua.

CÁCH CHỌN: doanh thu năm gần nhất (từ 2024) lớn nhất, CHỈ doanh nghiệp báo cáo bằng USD —
dự án không quy đổi tỷ giá, nên không xếp doanh thu yên hay Đài tệ chung với đô la.
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console

from config.settings import PROCESSED_DIR, settings  # noqa: F401 — chỉnh stdout sang UTF-8
from src.graph.store import GraphStore
from src.ingest.on_demand import ingest_company_text, is_text_indexed
from src.obs import logs
from src.vector.store import VectorStore

console = Console()
RESULTS_PATH = PROCESSED_DIR / "preload_text.json"

# Loại khỏi danh sách, kèm lý do — không lặng lẽ bỏ.
EXCLUDED = {
    # Doanh thu 81–145 tỷ USD trong khi lãi/lỗ chỉ vài triệu USD: doanh nghiệp khai sai đơn
    # vị (gấp 1.000 lần) trong XBRL. Xếp theo doanh thu thì nó chen vào top 50.
    "TYGO": "số liệu doanh thu khai sai đơn vị trong XBRL",
    # Công ty mẹ của PAA, báo cáo hợp nhất trùng y hệt — nạp cả hai là nạp một nội dung hai lần.
    "PAGP": "trùng báo cáo hợp nhất với PAA",
}


def candidates(store: VectorStore, top: int):
    g = GraphStore()
    try:
        rows = g.run(
            """
            MATCH (c:Company)-[:HAS_FINANCIALS]->(f:FinancialYear)
            WHERE c.cik IS NOT NULL AND coalesce(c.market, 'US') <> 'VN'
              AND f.fiscal_year >= 2024 AND f.revenue IS NOT NULL
              AND coalesce(f.currency, 'USD') = 'USD'
            WITH c, max(f.revenue) AS revenue
            RETURN c.ticker AS ticker, c.name AS name, revenue
            ORDER BY revenue DESC LIMIT $limit
            """,
            limit=top * 3,
        )
    finally:
        g.close()
    picked, skipped = [], []
    for r in rows:
        if r["ticker"] in EXCLUDED:
            skipped.append((r["ticker"], EXCLUDED[r["ticker"]]))
            continue
        # Hỏi thẳng kho văn bản: trường `tier` trong đồ thị không phản ánh đúng việc đã có
        # văn bản hay chưa (đo thật: Apple, NVIDIA có văn bản nhưng tier vẫn là 'graph').
        if is_text_indexed(r["ticker"], store):
            continue
        picked.append(r)
        if len(picked) >= top:
            break
    return picked, skipped


def main() -> None:
    ap = argparse.ArgumentParser(description="Nap san van ban 10-K cho doanh nghiep My lon nhat")
    ap.add_argument("--top", type=int, default=100)
    ap.add_argument("--apply", action="store_true", help="nap that")
    # Doanh nghiệp Canada báo cáo bằng CAD nên không vào được danh sách xếp theo doanh thu USD;
    # muốn nạp sẵn họ thì nêu thẳng mã. Mã đã có văn bản vẫn được bỏ qua.
    ap.add_argument("--tickers", default=None, help="danh sach ma, cach nhau bang dau phay")
    args = ap.parse_args()

    store = VectorStore()
    if args.tickers:
        wanted = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
        picked = [{"ticker": t, "name": t, "revenue": 0.0} for t in wanted
                  if not is_text_indexed(t, store)]
        skipped = []
    else:
        picked, skipped = candidates(store, args.top)
    for t, why in skipped:
        console.print(f"[dim]bỏ {t}: {why}[/]")
    console.print(f"[cyan]{len(picked)} doanh nghiệp chưa có văn bản sẽ được nạp[/]")
    for i, r in enumerate(picked, 1):
        console.print(f"  {i:3} {r['ticker']:8} {r['revenue'] / 1e9:8.1f} tỷ USD  {r['name']}")
    if not args.apply:
        console.print("[yellow]CHẠY THỬ — thêm --apply để nạp thật.[/]")
        return

    results = json.loads(RESULTS_PATH.read_text(encoding="utf-8")) if RESULTS_PATH.exists() else {}
    started = time.time()
    for i, r in enumerate(picked, 1):
        t0 = time.time()
        try:
            out = ingest_company_text(r["ticker"], vector_store=store)
        except Exception as exc:  # noqa: BLE001 — một mã hỏng không được dừng cả lượt
            out = {"ticker": r["ticker"], "status": "error", "error": str(exc)[:200]}
        out["name"] = r["name"]
        results[r["ticker"]] = out
        RESULTS_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        color = "green" if out.get("status") == "indexed" else "red"
        console.print(f"  [{color}]{i:3}/{len(picked)} {r['ticker']:8} {out.get('status'):14}[/] "
                      f"{out.get('chunks', 0):5} đoạn · {time.time() - t0:5.1f}s"
                      + (f" · {out.get('error')}" if out.get("error") else ""))

    ok = [t for t, o in results.items() if o.get("status") == "indexed"]
    bad = {t: o.get("status") for t, o in results.items() if o.get("status") != "indexed"}
    console.print(f"\n[bold]Xong trong {(time.time() - started) / 60:.1f} phút · {len(ok)} mã "
                  f"đã nạp · {len(bad)} mã không nạp được[/] {bad or ''}")
    logs.log_ingest("preload_text", "ok", indexed=len(ok), failed=len(bad))


if __name__ == "__main__":
    main()
