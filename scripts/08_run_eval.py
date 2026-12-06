"""Bước 8: Chạy đánh giá — agent trả lời toàn bộ bộ câu hỏi rồi chấm điểm.

HAI THƯỚC ĐO, CHẠY ĐỘC LẬP NHAU

    --numeric-only   Chỉ chấm dò số. KHÔNG cần LLM giám khảo, chạy nhanh, kết quả xác
                     định. Đây là thước đo mạnh nhất của dự án.
    (mặc định)       Chấm cả dò số lẫn RAGAS.

Nếu chỉ báo cáo điểm RAGAS, hội đồng chấm sẽ hỏi ngay: "giám khảo là model nào?" — và
câu trả lời "chính model đang được đánh giá" làm suy yếu toàn bộ kết luận. Thước đo dò
số không có điểm yếu đó, nên nó nên được trình bày TRƯỚC.

Chạy:  .venv/Scripts/python.exe scripts/08_run_eval.py --numeric-only
       .venv/Scripts/python.exe scripts/08_run_eval.py
"""

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from config.settings import PROCESSED_DIR, settings
from src.eval.grader import (grade_currency, grade_entities, grade_entity_any,
                             grade_numeric, grade_numeric_strict, grade_refusal)
from src.eval.testset import load_testset

console = Console()
RESULTS_PATH = PROCESSED_DIR / "eval_results.json"


def _dicts(items) -> list:
    """Chỉ giữ phần tử dạng bảng. Hồ sơ tự động (brief.py) có trường `relations` là danh sách
    chuỗi, không phải cạnh đồ thị; bản trước gọi .get() trên chuỗi và làm sập cả lượt chạy
    đánh giá ở câu thứ 69/80 (gặp khi thử DeepSeek, model này gọi công cụ hồ sơ)."""
    return [x for x in (items or []) if isinstance(x, dict)]


def collect_contexts(observations) -> list:
    """Gom các đoạn văn bản mà agent thực sự đã dùng — RAGAS cần chúng làm 'context'."""
    contexts = []
    for obs in observations or []:
        result = obs.get("result")
        if not isinstance(result, dict):
            continue
        for hit in _dicts(result.get("results")):
            if hit.get("text"):
                contexts.append(hit["text"][:1500])
        for rel in _dicts(result.get("relations")):
            if rel.get("evidence"):
                contexts.append(f"{rel['source']} -[{rel['relation']}]-> {rel['target']}: {rel['evidence']}")
        # Kết quả graph_path — trước đây không được gom nên RAGAS chấm câu bắc cầu như
        # thể agent không có căn cứ nào.
        for key in ("business_paths", "ownership_paths"):
            for path in _dicts(result.get(key)):
                for edge in _dicts(path.get("edges")):
                    contexts.append(f"{edge['source']} -[{edge['relation']}]-> "
                                    f"{edge['target']}: {edge.get('evidence') or ''}")
        # Số liệu tài chính cũng là ngữ cảnh — nếu không đưa vào, RAGAS sẽ chấm mọi câu
        # trả lời tra số là "không có căn cứ", một kết luận sai hoàn toàn.
        for year in result.get("years", []) or []:
            contexts.append(json.dumps(year, ensure_ascii=False, default=str))
        for row in result.get("rows", []) or []:
            contexts.append(json.dumps(row, ensure_ascii=False, default=str))
    return contexts[:12]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--numeric-only", action="store_true", help="bỏ qua RAGAS")
    # Bộ câu hỏi Việt Nam sinh thẳng từ đồ thị mỗi lần chạy, không lưu ra tệp: dữ liệu
    # VCI được nạp lại theo quý, nên một bộ đề đóng băng sẽ lặng lẽ lệch khỏi dữ liệu
    # thật và bắt đầu chấm sai những câu trả lời đúng.
    ap.add_argument("--vietnam", action="store_true",
                    help="chay bo cau hoi Viet Nam (sinh tu do thi)")
    ap.add_argument("--all", action="store_true", help="chay ca hai bo")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--tolerance", type=float, default=0.01, help="sai số cho phép khi dò số")
    # Cấu hình đối chứng C1–C4 (src/agent/graph_agent.py, CONFIGS). Mặc định C4 = hệ đầy đủ.
    ap.add_argument("--config", default="C4", choices=["C1", "C2", "C2b", "C3", "C4"],
                    help="C1 LLM thuần · C2 RAG thuần · C2b RAG + số liệu, không đồ thị · C3 GraphRAG kiểm số chỉ đo · C4 đầy đủ")
    # Bộ câu KHÓ cho RQ2 (src/eval/testset_hard.py): chuỗi nhiều năm, bảng nhiều doanh
    # nghiệp, năm không phải năm mới nhất, ngoại tệ — những câu mô hình thật sự viết sai số.
    ap.add_argument("--hard", action="store_true", help="chạy bộ câu khó cho RQ2")
    # Lỗi viết số của mô hình xảy ra NGẪU NHIÊN (đo thật: cùng một câu TSMC, sai bậc 2/3
    # lần ở lượt này, 1/4 lần ở lượt khác) — một lần chạy không đủ để so hai cấu hình.
    ap.add_argument("--runs", type=int, default=1, help="chạy lặp toàn bộ bộ đề N lần")
    args = ap.parse_args()

    if args.hard:
        from src.eval.testset_hard import build_hard
        questions = build_hard()
    elif args.vietnam or args.all:
        from src.eval.testset_vn import build_all as build_vn
        vn = build_vn()
        questions = (load_testset() + vn) if args.all else vn
    else:
        questions = load_testset()
    if args.limit:
        questions = questions[: args.limit]

    console.print(
        f"[cyan]Chạy đánh giá {len(questions)} câu hỏi[/] · cấu hình [bold]{args.config}[/] · "
        f"model suy luận: {settings.llm_reasoning_model}"
    )

    from src.agent.graph_agent import ask  # nạp muộn để --help không cần Neo4j

    records = []
    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(), TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(), console=console,
    ) as progress:
        task = progress.add_task("Đang hỏi agent", total=len(questions) * args.runs)
        for run, q in ((r, q) for r in range(1, args.runs + 1) for q in questions):
            started = time.time()
            try:
                out = ask(q.question, verbose=True, config=args.config)
                answer = out["answer"]
                observations = out["observations"]
                tools_used = [t.get("tool") for t in out["trace"] if t["step"] == "thực thi"]
                # Bộ đối chiếu số ở khối trả lời — xem src/agent/verify.py. Ghi lại để đo
                # xem nó bắt được bao nhiêu lỗi và có báo nhầm câu nào không.
                answered = [t for t in out["trace"] if t["step"] == "trả lời"]
                guard = answered[0] if answered else {}
                error = None
            except Exception as exc:  # noqa: BLE001
                answer, observations, tools_used, guard = "", [], [], {}
                error = str(exc)[:200]

            record = {
                "qid": q.qid, "category": q.category, "question": q.question,
                "answer": answer, "ground_truth": q.ground_truth,
                "contexts": collect_contexts(observations),
                "tools_used": tools_used, "seconds": round(time.time() - started, 1),
                "error": error,
                "numbers_checked": guard.get("numbers_checked"),
                "numbers_bad_first_pass": guard.get("numbers_unverified_first_pass"),
                "numbers_bad_final": guard.get("numbers_unverified"),
                "answer_retried": guard.get("retried"),
                "config": args.config,
                "run": run,
            }

            if q.grading == "numeric" and q.expected_value is not None:
                g = grade_numeric(answer, q.expected_value, q.expected_entities, args.tolerance)
                # Chấm CHẶT song song với chấm cũ — xem `grade_numeric_strict`: con số phải
                # đứng đúng năm / chỉ tiêu / doanh nghiệp, không bị phủ định, không nằm trong
                # chuỗi "X hoặc Y". Giữ cả hai để còn so được với các mốc đã báo cáo.
                strict = grade_numeric_strict(answer, q.expected_value, q.meta, args.tolerance)
                record.update({
                    "correct": g.correct, "expected_value": g.expected,
                    "matched_value": g.matched_value, "relative_error": g.relative_error,
                    "correct_strict": strict["correct"], "strict_reason": strict["reason"],
                })
            elif q.grading == "numeric_multi":
                # Nhiều con số kỳ vọng — mỗi số chấm riêng, theo CẢ hai bộ chấm.
                loose_ok = strict_ok = 0
                misses = []
                for exp in q.meta["expected"]:
                    if grade_numeric(answer, exp["value"], None, args.tolerance).correct:
                        loose_ok += 1
                    st = grade_numeric_strict(answer, exp["value"], exp, args.tolerance)
                    if st["correct"]:
                        strict_ok += 1
                    else:
                        misses.append(f"{exp['ticker']} {exp['metric']} {exp['fiscal_year']}: "
                                      f"{st['reason']}")
                total = len(q.meta["expected"])
                record.update({
                    "values_total": total, "values_ok_loose": loose_ok,
                    "values_ok_strict": strict_ok, "strict_misses": misses,
                    "correct": loose_ok == total, "correct_strict": strict_ok == total,
                })
            elif q.grading == "refusal":
                g = grade_refusal(answer, (q.meta or {}).get("must_refuse", []),
                                  (q.meta or {}).get("forbidden_year"))
                record.update({"correct": g["correct"], "refused": g["refused"],
                               "fabricated_values": g["fabricated_values"],
                               "context_values": g.get("context_values")})
            elif q.grading == "currency":
                g = grade_currency(answer, (q.meta or {}).get("must_warn", []))
                record.update({"correct": g["correct"], "warned_with": g["warned_with"]})

            # `entity_forms` là các CÁCH GỌI của cùng một doanh nghiệp -> khớp một dạng
            # là đủ. `expected_entities` là danh sách thực thể PHẢI CÓ ĐỦ (câu sàng lọc).
            forms = (q.meta or {}).get("entity_forms")
            if forms:
                record["entity_recall"] = grade_entity_any(answer, forms)
            elif q.expected_entities:
                record["entity_recall"] = grade_entities(answer, q.expected_entities)

            records.append(record)
            progress.advance(task)

    # ---------------- Thước đo xác định ----------------
    numeric = [r for r in records if "correct" in r]
    by_category = defaultdict(list)
    for r in records:
        by_category[r["category"]].append(r)

    table = Table(title="Thước đo XÁC ĐỊNH (không dùng LLM giám khảo)")
    table.add_column("Nhóm câu hỏi")
    table.add_column("Số câu", justify="right")
    table.add_column("Chính xác số (lỏng)", justify="right")
    table.add_column("Chính xác số (chặt)", justify="right")
    table.add_column("Recall thực thể", justify="right")
    # Chỉ số chính của RQ2: số con số trong câu trả lời CUỐI không truy được về dữ liệu
    # công cụ. Ở C1–C3 lớp kiểm số chỉ đo nên đây là số mô hình tự sinh ra; ở C4 là phần
    # còn sót sau khi viết lại (và đã mang cảnh báo).
    table.add_column("Số chưa truy được nguồn", justify="right")
    table.add_column("Thời gian TB", justify="right")

    for cat, rows in by_category.items():
        graded = [r for r in rows if "correct" in r]
        acc = f"{sum(r['correct'] for r in graded) / len(graded) * 100:.0f}%" if graded else "—"
        sgr = [r for r in graded if r.get("correct_strict") is not None]
        acc_s = (f"{sum(bool(r['correct_strict']) for r in sgr) / len(sgr) * 100:.0f}%"
                 if sgr else "—")
        ents = [r["entity_recall"] for r in rows if "entity_recall" in r]
        ent = f"{sum(ents) / len(ents) * 100:.0f}%" if ents else "—"
        avg = sum(r["seconds"] for r in rows) / len(rows)
        bad = sum(r.get("numbers_bad_final") or 0 for r in rows)
        table.add_row(cat, str(len(rows)), acc, acc_s, ent, str(bad), f"{avg:.1f}s")

    console.print()
    console.print(table)

    if numeric:
        n_ok = sum(r["correct"] for r in numeric)
        console.print(
            f"\n[bold green]Độ chính xác số liệu tổng thể: {n_ok}/{len(numeric)} "
            f"= {n_ok / len(numeric) * 100:.1f}%[/] (sai số cho phép {args.tolerance * 100:.0f}%)"
        )
        strict_rows = [r for r in numeric if r.get("correct_strict") is not None]
        if strict_rows:
            s_ok = sum(bool(r["correct_strict"]) for r in strict_rows)
            console.print(
                f"[bold]Chấm CHẶT (đúng năm/chỉ tiêu/doanh nghiệp, không phủ định): "
                f"{s_ok}/{len(strict_rows)} = {s_ok / len(strict_rows) * 100:.1f}%[/]"
            )
            for r in strict_rows:
                if r["correct"] and not r["correct_strict"]:
                    why = r.get("strict_reason") or "; ".join(r.get("strict_misses", [])[:3])
                    console.print(f"   [dim]{r['qid']}[/] lỏng ĐẠT nhưng chặt trượt — {why}")
        wrong = [r for r in numeric if not r["correct"]]
        if wrong:
            console.print(f"\n[yellow]{len(wrong)} câu sai:[/]")
            for r in wrong[:10]:
                # ⚠️ BA KIỂU CHẤM, BA KIỂU "SAI" KHÁC NHAU.
                #
                # Bản đầu giả định mọi bản ghi đều có `matched_value`, nên khi thêm hai
                # nhóm vn_refusal và vn_currency thì khâu in kết quả vỡ bằng KeyError —
                # sau khi đã chạy xong cả 43 câu. Mất trắng hai mươi phút chạy vì một
                # dòng in ấn.
                if "expected_value" in r:
                    got = f"{r['matched_value']:,.0f}" if r.get("matched_value") else "không có số"
                    console.print(f"   [dim]{r['qid']}[/] cần {r['expected_value']:,.0f} · nhận {got}")
                elif "refused" in r:
                    why = ("không từ chối" if not r["refused"]
                           else f"có từ chối nhưng vẫn nêu số {r['fabricated_values']}")
                    console.print(f"   [dim]{r['qid']}[/] phải từ chối — {why}")
                elif "warned_with" in r:
                    console.print(f"   [dim]{r['qid']}[/] phải cảnh báo khác đồng tiền — "
                                  f"chỉ thấy {r['warned_with'] or 'không có dấu hiệu nào'}")
                else:
                    console.print(f"   [dim]{r['qid']}[/] sai")

    # ---------------- RAGAS ----------------
    if not args.numeric_only:
        try:
            from src.eval.ragas_runner import run_ragas
            console.print("\n[cyan]Đang chấm RAGAS...[/]")
            ragas_scores = run_ragas([r for r in records if r["contexts"] and r["ground_truth"]])
            rt = Table(title="RAGAS (LLM giám khảo — đọc kèm cảnh báo bên dưới)")
            rt.add_column("Chỉ số")
            rt.add_column("Điểm", justify="right")
            for k, v in ragas_scores.items():
                rt.add_row(k, f"{v:.3f}" if isinstance(v, float) else str(v))
            console.print(rt)
            console.print(
                "[dim]Lưu ý: giám khảo là model local, cũng chính là model sinh câu trả lời.\n"
                "Điểm RAGAS ở đây chỉ nên dùng để SO SÁNH giữa các cấu hình, không nên đọc\n"
                "như một đánh giá tuyệt đối.[/]"
            )
            for r, s in zip(records, ragas_scores.get("_per_sample", [])):
                r["ragas"] = s
        except Exception as exc:  # noqa: BLE001
            console.print(f"[yellow]Bỏ qua RAGAS:[/] {str(exc)[:200]}")

    # ---------------- Bộ câu khó: chấm theo TỪNG CON SỐ, theo TỪNG LẦN CHẠY ----------------
    multi = [r for r in records if "values_total" in r]
    if multi:
        console.print("\n[bold]Bộ câu khó — theo từng con số kỳ vọng[/]")
        for run in sorted({r["run"] for r in multi}):
            rows = [r for r in multi if r["run"] == run]
            tot = sum(r["values_total"] for r in rows)
            loose = sum(r["values_ok_loose"] for r in rows)
            strict = sum(r["values_ok_strict"] for r in rows)
            first = sum(r.get("numbers_bad_first_pass") or 0 for r in rows)
            final = sum(r.get("numbers_bad_final") or 0 for r in rows)
            console.print(f"  lần {run}: chặt {strict}/{tot} = {strict / tot * 100:.1f}% · "
                          f"lỏng {loose}/{tot} · số chưa truy được nguồn: lần viết đầu {first}"
                          f" → bản cuối {final} · viết lại {sum(1 for r in rows if r.get('answer_retried'))} câu")

    # Mỗi cấu hình một tệp — chạy C1 rồi C4 không được ghi đè kết quả của nhau. Bộ câu khó
    # cũng tệp riêng, để không ghi đè kết quả của bộ đánh giá chính.
    path = RESULTS_PATH.with_name(
        f"eval_results_{'hard_' if args.hard else ''}{args.config}.json")
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    console.print(f"\nĐã lưu chi tiết: {path}")


if __name__ == "__main__":
    main()
