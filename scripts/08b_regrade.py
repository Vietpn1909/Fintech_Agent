"""Bước 8b: Chấm lại các câu trả lời đã lưu bằng bộ chấm HIỆN TẠI — không hỏi lại agent.

Bộ chấm thay đổi sau khi đã chạy (vd. thêm luật "sai bậc ngay cạnh số đúng"), nên cột chấm
lưu lúc chạy có thể là của bộ chấm cũ. Chạy lại cả bộ đề mất hàng giờ và cho câu trả lời
khác (mô hình viết số ngẫu nhiên); chấm lại thì giữ nguyên câu trả lời, chỉ đổi thước đo.

Kết quả ghi vào một thư mục thực nghiệm (experiments/<ngày>_<mô tả>/) kèm BẢN CHỤP bộ đề:
bộ đề Việt Nam và bộ câu khó sinh từ đồ thị, dữ liệu VCI nạp lại theo quý thì đáp án đổi.
Có bản chụp thì người khác chấm lại được mà không cần Neo4j, và đúng đáp án lúc chạy.

Chạy:  .venv/Scripts/python.exe scripts/08b_regrade.py --out experiments/2026-10-09_C1-C4
       .venv/Scripts/python.exe scripts/08b_regrade.py --out experiments/2026-10-09_C1-C4 --from-snapshot
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import PROCESSED_DIR
from src.eval.grader import grade_numeric, grade_numeric_strict
from src.eval.testset import EvalQuestion

CONFIGS = ["C1", "C2", "C2b", "C3", "C4"]
TOLERANCE = 0.01


def _questions(out: Path, from_snapshot: bool) -> dict:
    """{"main": [...], "hard": [...]} — từ bản chụp, hoặc dựng từ đồ thị rồi chụp lại."""
    sets = {}
    for name in ("main", "hard"):
        path = out / f"testset_{name}.json"
        if from_snapshot:
            sets[name] = [EvalQuestion(**d) for d in json.loads(path.read_text(encoding="utf-8"))]
            continue
        if name == "main":
            from src.eval.testset import load_testset
            from src.eval.testset_vn import build_all
            sets[name] = load_testset() + build_all()
        else:
            from src.eval.testset_hard import build_hard
            sets[name] = build_hard()
        path.write_text(json.dumps([q.to_dict() for q in sets[name]], ensure_ascii=False,
                                   indent=1), encoding="utf-8")
    return sets


def regrade(record: dict, q: EvalQuestion) -> dict:
    answer = record["answer"]
    if q.grading == "numeric" and q.expected_value is not None:
        strict = grade_numeric_strict(answer, q.expected_value, q.meta, TOLERANCE)
        record.update({
            "correct": grade_numeric(answer, q.expected_value, q.expected_entities,
                                     TOLERANCE).correct,
            "correct_strict": strict["correct"], "strict_reason": strict["reason"],
        })
    elif q.grading == "numeric_multi":
        loose_ok = strict_ok = scale = 0
        misses = []
        for exp in q.meta["expected"]:
            loose_ok += grade_numeric(answer, exp["value"], None, TOLERANCE).correct
            st = grade_numeric_strict(answer, exp["value"], exp, TOLERANCE)
            if st["correct"]:
                strict_ok += 1
                continue
            misses.append(f"{exp['ticker']} {exp['metric']} {exp['fiscal_year']}: {st['reason']}")
            # Chỉ đếm sai bậc mà bộ chấm chặt nhận ra (số sai bậc đứng cạnh số đúng). Dò mọi
            # con số bằng đáp án × 1.000 thì báo nhầm: "51,574 bilhões" — mô hình trả lời
            # tiếng Bồ Đào Nha, bộ đọc đơn vị không biết "bilhões".
            scale += "SAI BẬC" in st["reason"]
        total = len(q.meta["expected"])
        record.update({
            "values_total": total, "values_ok_loose": loose_ok, "values_ok_strict": strict_ok,
            "values_wrong_scale": scale, "strict_misses": misses,
            "correct": loose_ok == total, "correct_strict": strict_ok == total,
        })
    record["graded_by"] = "scripts/08b_regrade.py"
    return record


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(PROCESSED_DIR), help="thư mục chứa eval_results_*.json")
    ap.add_argument("--out", required=True, help="thư mục thực nghiệm để ghi kết quả")
    ap.add_argument("--from-snapshot", action="store_true",
                    help="đọc bộ đề từ testset_*.json trong --out thay vì dựng từ đồ thị")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    src, out = Path(args.src), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sets = _questions(out, args.from_snapshot)

    print("Bộ chính (chấm chặt):")
    print("| | " + " | ".join(CONFIGS) + " |")
    rows = defaultdict(list)
    for c in CONFIGS:
        name = f"eval_results_{c}.json"
        # --from-snapshot chấm lại chính các tệp trong thư mục thực nghiệm.
        path = (out if args.from_snapshot else src) / name
        qs = {q.qid: q for q in sets["main"]}
        records = [regrade(r, qs[r["qid"]]) for r in json.loads(path.read_text(encoding="utf-8"))]
        (out / name).write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
        for label, cats in (("tra số Mỹ", ("numeric", "comparison")), ("tra số Việt Nam", ("vn_numeric",))):
            graded = [r for r in records if r["category"] in cats and r.get("correct_strict") is not None]
            rows[label].append(f"{sum(r['correct_strict'] for r in graded)}/{len(graded)}")
        hop = [r["entity_recall"] for r in records if r["category"] == "multihop"]
        rows["multihop recall"].append(f"{sum(hop) / len(hop):.0%}" if hop else "—")
    for label, cells in rows.items():
        print(f"| {label} | " + " | ".join(cells) + " |")

    print("\nBộ câu khó (chấm chặt, mỗi ô một lượt):")
    print("| | " + " | ".join(CONFIGS) + " |")
    rows = defaultdict(list)
    for c in CONFIGS:
        name = f"eval_results_hard_{c}.json"
        path = (out if args.from_snapshot else src) / name
        qs = {q.qid: q for q in sets["hard"]}
        records = [regrade(r, qs[r["qid"]]) for r in json.loads(path.read_text(encoding="utf-8"))]
        (out / name).write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
        by_run = defaultdict(list)
        for r in records:
            by_run[r.get("run") or 1].append(r)
        ok, scale, bad, first = [], [], [], []
        for run in sorted(by_run):
            rr = by_run[run]
            total = sum(r["values_total"] for r in rr)
            ok.append(f"{sum(r['values_ok_strict'] for r in rr) / total:.1%}")
            scale.append(str(sum(r["values_wrong_scale"] for r in rr)))
            bad.append(str(sum(r.get("numbers_bad_final") or 0 for r in rr)))
            first.append(str(sum(r.get("numbers_bad_first_pass") or 0 for r in rr)))
        rows["số đúng"].append(" · ".join(ok))
        rows["số sai bậc"].append(" · ".join(scale))
        rows["chưa truy được nguồn (cuối)"].append(" · ".join(bad))
        rows["chưa truy được nguồn (lượt đầu)"].append(" · ".join(first))
    for label, cells in rows.items():
        print(f"| {label} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
