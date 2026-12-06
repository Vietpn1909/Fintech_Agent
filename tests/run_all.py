"""Chạy TOÀN BỘ kiểm thử bằng một lệnh, và nói rõ bộ nào đã BỎ QUA vì sao.

VÌ SAO CẦN

Các bộ kiểm thử là những script rời, mỗi bộ cần một tập dịch vụ khác nhau: bộ đối chiếu số
không cần gì, bộ phân giải tên cần Neo4j, bộ guardrail cần cả LM Studio. Chạy tay từng
tệp thì sớm muộn sẽ quên một tệp — và hồi quy nằm đúng ở tệp bị quên.

⚠️ "BỎ QUA" KHÁC "ĐÚNG". Thiếu dịch vụ thì bộ đó không chạy, và bảng tổng kết ghi rõ là
đã bỏ qua kèm lý do — không bao giờ tính là đã qua. Lệnh chỉ trả mã 0 khi mọi bộ ĐÃ CHẠY
đều qua; muốn chắc chắn mọi bộ đều chạy thì thêm `--strict` (bỏ qua cũng tính là hỏng).

Chạy:
    .venv/Scripts/python.exe tests/run_all.py              # mọi bộ chạy được
    .venv/Scripts/python.exe tests/run_all.py --offline    # chỉ các bộ không cần dịch vụ
    .venv/Scripts/python.exe tests/run_all.py --strict     # thiếu dịch vụ cũng là hỏng
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: E402 — chỉnh stdout sang UTF-8 cho Windows

# (tệp, các dịch vụ bắt buộc). Bộ nào có nhóm cần dịch vụ nhưng TỰ bỏ qua nhóm đó khi
# thiếu thì không liệt kê dịch vụ ở đây — nó vẫn chạy được phần còn lại.
SUITES = [
    ("test_verify.py", ()),
    ("test_answer_pipeline.py", ()),
    ("test_features.py", ()),
    ("test_export.py", ()),
    ("test_web_pages.py", ()),
    ("test_resolver.py", ("neo4j",)),
    ("test_vietnam.py", ("neo4j", "qdrant")),
    ("test_guardrails.py", ("neo4j", "qdrant", "llm")),
]


def _probe() -> dict:
    """Dịch vụ nào đang sống. Kiểm riêng từng cái để nói đúng cái nào thiếu."""
    import httpx

    alive = {}
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(settings.neo4j_uri,
                                      auth=(settings.neo4j_user, settings.neo4j_password))
        driver.verify_connectivity()
        driver.close()
        alive["neo4j"] = True
    except Exception:  # noqa: BLE001
        alive["neo4j"] = False
    for name, url in (("qdrant", f"{settings.qdrant_url}/collections"),
                      ("llm", f"{settings.llm_base_url}/models")):
        try:
            alive[name] = httpx.get(url, timeout=5).status_code == 200
        except Exception:  # noqa: BLE001
            alive[name] = False
    return alive


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="chỉ chạy các bộ không cần dịch vụ")
    ap.add_argument("--strict", action="store_true", help="bộ bị bỏ qua cũng tính là hỏng")
    args = ap.parse_args()

    alive = {"neo4j": False, "qdrant": False, "llm": False} if args.offline else _probe()
    print("Dịch vụ: " + " · ".join(f"{k} {'sống' if v else 'KHÔNG'}" for k, v in alive.items()))
    print()

    rows = []
    for name, needs in SUITES:
        missing = [n for n in needs if not alive.get(n)]
        if missing:
            rows.append((name, "BỎ QUA", f"thiếu {', '.join(missing)}", 0.0))
            print(f"  BỎ QUA  {name:26s} thiếu {', '.join(missing)}")
            continue
        started = time.time()
        proc = subprocess.run([sys.executable, str(ROOT / "tests" / name)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=ROOT)
        elapsed = time.time() - started
        lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
        last = lines[-1].strip() if lines else "(không có kết quả)"
        status = "ĐÚNG" if proc.returncode == 0 else "HỎNG"
        rows.append((name, status, last, elapsed))
        print(f"  {status:6s}  {name:26s} {elapsed:6.1f}s  {last}")
        if proc.returncode != 0:
            # In phần cuối để thấy ngay ca nào hỏng mà không phải chạy lại tệp đó.
            tail = "\n".join(proc.stdout.strip().splitlines()[-15:])
            print("          " + tail.replace("\n", "\n          "))
            if proc.stderr.strip():
                print("          [stderr] " + proc.stderr.strip().splitlines()[-1])

    failed = [r for r in rows if r[1] == "HỎNG"]
    skipped = [r for r in rows if r[1] == "BỎ QUA"]
    print()
    print(f"Tổng kết: {len(rows) - len(failed) - len(skipped)} bộ đúng · "
          f"{len(failed)} bộ hỏng · {len(skipped)} bộ bỏ qua")
    if skipped:
        print("⚠️  Bộ bị bỏ qua KHÔNG được tính là đã qua — "
              "bật đủ dịch vụ rồi chạy lại (hoặc dùng --strict).")
    return 1 if failed or (args.strict and skipped) else 0


if __name__ == "__main__":
    raise SystemExit(main())
