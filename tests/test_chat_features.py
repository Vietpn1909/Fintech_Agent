"""Kiểm dừng câu trả lời, tìm và đổi tên phiên, và dữ liệu biểu đồ.

Không cần dịch vụ nào: agent được thay bằng bản giả, lịch sử ghi vào tệp tạm. Phần vẽ trong trình
duyệt không nằm ở đây; ở đây kiểm SỐ đưa cho nó.

Chạy:  .venv/Scripts/python.exe tests/test_chat_features.py
"""

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: F401,E402 — chỉnh stdout sang UTF-8 cho Windows
from src.obs import logs  # noqa: E402

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
logs.LOG_DIR = Path(_TMP.name) / "logs"

from src.chat import store  # noqa: E402

store.DB_PATH = Path(_TMP.name) / "chat.db"

from fastapi.testclient import TestClient  # noqa: E402

from src.agent import chart_data  # noqa: E402
from src.agent.advisor import DISCLAIMER  # noqa: E402
from web import server  # noqa: E402
from web.runs import Run, StopRequested  # noqa: E402

failures = []


def check(name: str, condition: bool, detail: object = "") -> None:
    print(f"  {'đúng ' if condition else 'SAI  '} {name}")
    if not condition:
        failures.append(name)
        if detail != "":
            print(f"        └ {str(detail)[:400]}")


def header(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


# ======================================================================================
# NHÓM 1 — Dừng câu trả lời, chạy qua đúng luồng SSE của máy chủ
# ======================================================================================


class FakeAgent:
    """Thay agent: đẩy `tokens` từng mẩu, có thể chặn lại ở giữa để kiểm đúng thời điểm."""

    def __init__(self, tokens, tool="lookup_financials", before=None, rewrite=False, after=None):
        self.tokens, self.tool, self.before = tokens, tool, before
        self.rewrite, self.after = rewrite, after
        self.sent = 0

    def stream(self, state, stream_mode=None):
        if self.before:
            self.before()
        trace = [{"step": "thực thi", "tool": self.tool, "args": {}, "seconds": 0.0, "status": "ok"}]
        yield {"execute": {"trace": trace, "round": 1}}
        for t in self.tokens:
            state["on_token"](t)
            self.sent += 1
            time.sleep(0.005)
        if self.rewrite:
            state["on_event"]({"type": "rewrite", "count": 2})
            time.sleep(0.3)
        if self.after:
            self.after()
        yield {"compose": {"trace": trace, "round": 1, "answer": "".join(self.tokens), "observations": []}}


def ask(agent, question, session, on_event=None):
    """Chạy một câu hỏi qua `run_agent_stream`, trả về mọi sự kiện. `on_event(ev, mã)` để bấm dừng."""
    server._backend.clear()
    server._backend["agent"] = agent
    events, run_id = [], None
    for raw in server.run_agent_stream(question, session):
        ev = json.loads(raw[len("data: "):])
        events.append(ev)
        run_id = ev.get("id") or run_id
        if on_event:
            on_event(ev, run_id)
    return events


def wait_idle():
    """Đợi luồng agent dọn xong: cổng LLM nhả, hàng đợi về 0, sổ lượt rỗng."""
    for _ in range(400):
        if server._llm_gate._value == 1 and server._queue_depth["n"] == 0 and not server._runs._runs:
            return True
        time.sleep(0.01)
    return False


def group_1() -> None:
    header("NHÓM 1 — Dừng câu trả lời")
    client = TestClient(server.app, headers={"X-Access-Token": server.ACCESS_TOKEN})
    stop = lambda run_id: client.post(f"/api/ask/{run_id}/stop").json()["stopped"]  # noqa: E731

    # Không dừng: hành vi cũ giữ nguyên.
    sid = store.create_session()["id"]
    evs = ask(FakeAgent(["Xin ", "chào"]), "Câu hỏi thường", sid)
    check("không dừng: đủ sự kiện, đúng thứ tự",
          [e["type"] for e in evs] == ["run", "start", "step", "token", "token", "answer", "done"],
          [e["type"] for e in evs])
    check("không dừng: lịch sử có câu hỏi và câu trả lời",
          [(m["role"], m["content"]) for m in store.get_session(sid)["messages"]]
          == [("user", "Câu hỏi thường"), ("assistant", "Xin chào")])
    check("không dừng: cổng LLM được nhả", wait_idle())
    check("dừng một lượt đã xong: không có tác dụng", stop(evs[0]["id"]) is False)
    check("dừng một mã không tồn tại: không lỗi", stop("khong-co") is False)

    # Dừng khi đang viết.
    sid = store.create_session()["id"]
    agent = FakeAgent([f"chữ{i} " for i in range(400)])
    count = {"n": 0, "ok": None}

    def at_fifth(ev, run_id):
        count["n"] += ev["type"] == "token"
        if count["n"] == 5 and count["ok"] is None:
            count["ok"] = stop(run_id)

    evs = ask(agent, "Viết dài", sid, at_fifth)
    check("dừng khi đang viết: máy chủ xác nhận", count["ok"] is True)
    check("dừng khi đang viết: sự kiện cuối là `stopped`, không có `answer`",
          evs[-1]["type"] == "stopped" and not any(e["type"] in ("answer", "done", "error") for e in evs))
    check("dừng khi đang viết: luồng agent thoát, nhả cổng", wait_idle())
    check("dừng khi đang viết: mô hình ngừng sớm, không viết hết", agent.sent < 100, agent.sent)
    msgs = store.get_session(sid)["messages"]
    check("phần dở dang được lưu kèm cờ đã dừng",
          len(msgs) == 2 and msgs[1]["meta"] == {"stopped": True} and msgs[1]["content"] == evs[-1]["text"], msgs)
    check("phần dở dang KHÔNG vào ngữ cảnh lượt sau, câu hỏi thì có",
          store.history_for(sid) == [{"role": "user", "content": "Viết dài"}], store.history_for(sid))

    # Dừng khi công cụ còn đang chạy: người dùng không phải đợi nó.
    sid = store.create_session()["id"]
    entered, release = threading.Event(), threading.Event()

    def slow_tool():
        entered.set()
        release.wait(5)

    started = time.time()
    evs = ask(FakeAgent(["muộn"], before=slow_tool), "Công cụ chậm", sid,
              lambda ev, rid: entered.wait(5) and stop(rid) if ev["type"] == "start" else None)
    check("công cụ đang chạy: người dùng được trả lại ngay",
          evs[-1] == {"type": "stopped", "text": ""} and time.time() - started < 2)
    check("công cụ đang chạy: lượt đã dừng rời hàng đợi ngay", server._queue_depth["n"] == 0)
    check("công cụ đang chạy: cổng vẫn giữ tới khi nó xong", server._llm_gate._value == 0)
    release.set()
    check("công cụ đang chạy: xong thì nhả cổng", wait_idle())
    check("công cụ đang chạy: không ghi thêm câu trả lời muộn", len(store.get_session(sid)["messages"]) == 2)

    # Dừng khi đang xếp hàng sau câu khác.
    sid = store.create_session()["id"]
    server._llm_gate.acquire()
    with server._waiting:
        server._queue_depth["n"] += 1
    agent = FakeAgent(["không được chạy"])
    evs = ask(agent, "Đang xếp hàng", sid, lambda ev, rid: stop(rid) if ev["type"] == "queued" else None)
    check("đang xếp hàng: dừng được", evs[-1]["type"] == "stopped")
    time.sleep(0.5)
    check("đang xếp hàng: agent không hề chạy", agent.sent == 0 and not server._runs._runs)
    check("đang xếp hàng: câu hỏi vẫn vào lịch sử, đúng thứ tự",
          [m["role"] for m in store.get_session(sid)["messages"]] == ["user", "assistant"])
    server._llm_gate.release()
    with server._waiting:
        server._queue_depth["n"] -= 1

    # Đang viết lại vì có số chưa khớp: bản đã hiện là bản sai, không giữ.
    sid = store.create_session()["id"]
    evs = ask(FakeAgent(["Doanh thu 999 tỷ"], rewrite=True), "Có số sai", sid,
              lambda ev, rid: stop(rid) if ev["type"] == "rewrite" else None)
    check("dừng khi đang viết lại: bỏ bản có số chưa khớp", evs[-1] == {"type": "stopped", "text": ""}, evs[-1])
    wait_idle()

    # Bấm dừng đúng lúc agent vừa xong: phải có MỘT kết cục, không phải cả hai.
    sid = store.create_session()["id"]
    holder = {}
    agent = FakeAgent(["xong"], after=lambda: holder.update(ok=stop(holder["id"])))
    evs = ask(agent, "Dừng sát nút", sid, lambda ev, rid: holder.setdefault("id", rid))
    wait_idle()
    check("dừng sát lúc xong: chỉ có `stopped`, và lịch sử chỉ có bản đã dừng",
          holder["ok"] is True and evs[-1]["type"] == "stopped" and not any(e["type"] == "answer" for e in evs)
          and [m["meta"] for m in store.get_session(sid)["messages"]] == [None, {"stopped": True}])

    # Không có phiên thì không ghi gì, và không lỗi.
    evs = ask(FakeAgent(["a"] * 50), "Không phiên", None, lambda ev, rid: stop(rid) if ev["type"] == "token" else None)
    check("không có phiên: dừng được, không lỗi", evs[-1]["type"] == "stopped" and wait_idle())


def group_2() -> None:
    header("NHÓM 2 — Nội dung của phần dở dang")
    run = Run("q", None)
    run.saw_tool("investment_suggestion")
    run.token("**Nên mua** FPT")
    run.stop()
    check("gợi ý đầu tư dở dang vẫn kèm câu cảnh báo", list(run.events.queue)[-2] == (
        "stopped", f"**Nên mua** FPT\n\n---\n{DISCLAIMER}"))
    run = Run("q", None)
    run.token("Bảng:\n\n| Năm | Doanh thu |\n|---|---|\n| 2024 | 62.849 |\n| 2025 | 70.1")
    run.stop()
    check("hàng bảng viết dở bị bỏ, hàng đủ thì giữ", list(run.events.queue)[-2][1].endswith("| 2024 | 62.849 |"))
    try:
        run.token("thêm")
        check("đã dừng thì mẩu chữ kế tiếp bị chặn", False)
    except StopRequested:
        check("đã dừng thì mẩu chữ kế tiếp bị chặn", True)
    check("dừng lần hai không làm gì", run.stop() is False)
    try:
        run.finish()
        check("đã dừng thì câu trả lời tới muộn bị bỏ", False)
    except StopRequested:
        check("đã dừng thì câu trả lời tới muộn bị bỏ", True)
    run = Run("q", None)
    run.finish()
    check("đã trả lời xong thì không dừng được nữa", run.stop() is False)


# ======================================================================================
# NHÓM 3 — Tìm kiếm và đổi tên
# ======================================================================================


def group_3() -> None:
    header("NHÓM 3 — Tìm kiếm và đổi tên phiên")
    client = TestClient(server.app, headers={"X-Access-Token": server.ACCESS_TOKEN})
    a, b = store.create_session()["id"], store.create_session()["id"]
    store.add_message(a, "user", "Doanh thu của Hòa Phát năm 2025?")
    store.add_message(a, "assistant", "Doanh thu là **156.116 tỷ đồng**, giá vốn cũng tăng theo giá quặng sắt.")
    store.add_message(b, "user", "Ai đứng sau Đạm Cà Mau?")
    find = lambda q: [s["id"] for s in client.get("/api/sessions", params={"q": q}).json()["sessions"]]  # noqa: E731
    for q in ("Hòa Phát", "hoa phat", "HOA PHAT", "phat hoa", "hòa phát"):
        check(f"tìm “{q}” ra đúng phiên", find(q) == [a], find(q))
    check("đ và d coi như nhau", find("dam ca mau") == [b] and find("ĐẠM") == [b])
    check("tìm trong nội dung câu trả lời", find("quang sat") == [a])
    check("từ nằm vắt qua dấu in đậm vẫn khớp", find("la 156.116") == [a])
    check("không có thì trả rỗng", find("khongcogi") == [])
    check("ký tự đặc biệt của LIKE không khớp bừa", find("%") == [] and find("_") == [])
    found = client.get("/api/sessions", params={"q": "quang sat"}).json()["sessions"][0]
    check("khớp ở nội dung thì kèm đoạn trích có từ đó", "quặng sắt" in (found["snippet"] or ""), found)
    check("khớp ở tên thì không cần đoạn trích",
          client.get("/api/sessions", params={"q": "hoa phat"}).json()["sessions"][0]["snippet"] is None)
    check("ô tìm trống trả cả danh sách", {a, b} <= set(find("")) and {a, b} <= set(find("   ")))
    for text in ("Ngân hàng Á Châu", "ĐẠM Phú Mỹ", "İstanbul", "ấx"):
        check(f"bỏ dấu giữ nguyên độ dài: {text!r}", len(store._fold(text)) == len(text))

    before = store.get_session(a)["updated_at"]
    res = client.patch(f"/api/sessions/{a}", json={"title": "  Theo dõi   HPG  "})
    check("đổi tên: gọn khoảng trắng, trả lại tên đã lưu",
          res.json()["title"] == "Theo dõi HPG" == store.get_session(a)["title"])
    check("đổi tên không đẩy phiên lên đầu danh sách", store.get_session(a)["updated_at"] == before)
    check("tên mới tìm được, tên cũ vẫn tìm được qua câu hỏi", find("theo doi") == [a] and find("hoa phat") == [a])
    check("tên rỗng bị từ chối, tên cũ còn nguyên",
          client.patch(f"/api/sessions/{a}", json={"title": "   "}).status_code == 422
          and store.get_session(a)["title"] == "Theo dõi HPG")
    store.add_message(a, "user", "Câu hỏi tiếp theo")
    check("hỏi tiếp không ghi đè tên đã đặt", store.get_session(a)["title"] == "Theo dõi HPG")
    long = client.patch(f"/api/sessions/{a}", json={"title": "x" * 100}).json()["title"]
    check("tên quá dài bị cắt, và giao diện nhận đúng tên đã cắt", long == "x" * store.TITLE_CHARS)
    check("phiên không tồn tại: 404", client.patch("/api/sessions/khong", json={"title": "a"}).status_code == 404)


# ======================================================================================
# NHÓM 4 — Dữ liệu biểu đồ
# ======================================================================================


def lookup(ticker, rows, metrics=("revenue",), currency="USD", name=None):
    years = [{"fiscal_year": y, "currency": currency, **dict(zip(metrics, v if isinstance(v, tuple) else (v,)))}
             for y, v in sorted(rows.items(), reverse=True)]
    return {"tool": "lookup_financials", "args": {"company": ticker, "metrics": list(metrics)},
            "result": {"status": "ok", "ticker": ticker, "company": name or ticker, "years": years}}


def build(observations, answer, suspects=frozenset()):
    return chart_data.build_charts(observations, answer, set(suspects))


def group_4() -> None:
    header("NHÓM 4 — Dữ liệu biểu đồ")
    fpt = lookup("FPT.VN", {2021: (35e12, 4e12), 2022: (44e12, 5e12), 2023: (52e12, 6e12), 2024: (62e12, 7e12),
                            2025: (70e12, 9e12)}, ("revenue", "net_income"), "VND", "FPT Corporation")
    charts = build([fpt], "Từ 2022 đến 2025, doanh thu tăng.")
    c = charts[0]
    check("một doanh nghiệp: cột theo năm, xếp từ cũ tới mới", c["form"] == "columns"
          and c["x"] == ["2022", "2023", "2024", "2025"])
    check("giá trị là số gốc của công cụ, không làm tròn",
          c["series"][0]["values"] == [44e12, 52e12, 62e12, 70e12] and c["series"][1]["values"] == [5e12, 6e12, 7e12, 9e12])
    check("đơn vị VND viết “tỷ đồng”", c["unit"] == {"label": "tỷ đồng", "divisor": 1e9})
    check("câu trả lời chỉ nói một năm: không có biểu đồ", build([fpt], "Doanh thu năm 2025 là 70.000 tỷ.") == [])
    check("năm trong một con số không bị hiểu là năm", build([fpt], "Năm 2025: 2.024 tỷ, và 2022,5 tỷ.") == [])
    check("năm ngoài dữ liệu không kéo dài trục",
          build([fpt], "Thành lập năm 1988; từ 2024 đến 2025.")[0]["x"] == ["2024", "2025"])
    check("không có câu trả lời thì không có biểu đồ", build([fpt], "") == [])

    us = lookup("NVDA", {2023: 27e9, 2024: 61e9, 2025: 130e9})
    tw = lookup("TSM", {2023: 2.1e12, 2024: 2.9e12}, currency="TWD")
    charts = build([us, tw], "Từ 2023 đến 2025.")
    check("khác đồng tiền: tách hai biểu đồ, không chung trục",
          [x["unit"]["label"] for x in charts] == ["tỷ USD", "tỷ TWD"] and all(len(x["series"]) == 1 for x in charts))
    check("doanh nghiệp thiếu năm cuối vẫn có biểu đồ riêng", charts[1]["x"] == ["2023", "2024"])

    amd = lookup("AMD", {2023: 22e9, 2025: 30e9})
    c = build([us, amd], "Từ 2023 đến 2025.")[0]
    check("cùng đồng tiền: hai đường chung biểu đồ", c["form"] == "lines" and [s["name"] for s in c["series"]] == ["NVDA", "AMD"])
    check("năm thiếu để trống, không thành 0", c["series"][1]["values"] == [22e9, None, 30e9])
    c = build([lookup("A", {2022: 1e9, 2025: 2e9}), lookup("B", {2022: 3e9, 2025: 4e9})], "2022 và 2025")[0]
    check("năm KHÔNG doanh nghiệp nào có vẫn chiếm chỗ trên trục", c["x"] == ["2022", "2023", "2024", "2025"], c["x"])

    apt = lookup("APT", {2020: 68e6, 2021: 67.5e9, 2022: 64e6}, ("total_assets",))
    c = build([apt], "2020 đến 2022", {("APT", 2021, "total_assets")})[0]
    check("số đáng ngờ không được vẽ, và nói rõ đã bỏ", c["series"][0]["values"] == [68e6, None, 64e6]
          and "2021" in c["notes"][0])
    check("số đáng ngờ không làm sai bậc của trục", c["unit"]["label"] == "triệu USD", c["unit"])

    mixed = lookup("X", {2022: 5e9, 2023: 6e9, 2024: 7e9})
    mixed["result"]["years"][-1]["currency"] = "EUR"
    check("năm báo cáo bằng đồng tiền khác không vẽ chung",
          build([mixed], "2022 đến 2024")[0]["series"][0]["values"] == [None, 6e9, 7e9])

    eps = lookup("A", {2024: (1e9, 2.5), 2025: (2e9, 3.5)}, ("revenue", "eps_diluted"))
    c = build([eps], "2024, 2025")[0]
    check("EPS không chung trục với doanh thu, và nói là chưa vẽ",
          [s["name"] for s in c["series"]] == ["Doanh thu thuần"] and "EPS" in c["notes"][0], c)

    junk = lookup("J", {2024: 1e9, 2025: 2e9, 43465: 3e9})
    check("năm khai sai (43465) không lên trục", build([junk], "2024 và 2025")[0]["x"] == ["2024", "2025"])

    def compare(rows, metric="revenue"):
        return {"tool": "compare_financials", "args": {}, "result": {"status": "ok", "metric": metric, "rows": [
            {"ticker": t, "company": t + " Inc", "fiscal_year": y, "value": v, "currency": cur} for t, y, v, cur in rows]}}

    charts = build([compare([("A", 2025, 1e9, "USD"), ("B", 2025, 3e9, "USD"), ("T", 2025, 9e12, "JPY"),
                             ("U", 2025, 8e12, "JPY")])], "Năm 2025.")
    check("so sánh một năm: xếp hạng, mỗi đồng tiền một biểu đồ",
          [(x["form"], x["x"]) for x in charts] == [("bars", ["T", "U"]), ("bars", ["B", "A"])], charts)
    check("một doanh nghiệp đơn độc không thành biểu đồ xếp hạng",
          build([compare([("A", 2025, 1e9, "USD"), ("T", 2025, 9e12, "JPY")])], "2025") == [])
    many = compare([(t, y, i * 1e9, "USD") for i, t in enumerate("ABCDEF", 1) for y in (2024, 2025)])
    c = build([many], "2024 và 2025")[0]
    check("quá nhiều doanh nghiệp để vẽ đường: xếp hạng năm mới nhất", c["form"] == "bars" and "2025" in c["title"])

    rows = [{"ticker": f"C{i}", "company": f"C{i}", "order_value": i * 1e9} for i in range(1, 16)]
    c = build([{"tool": "screen_companies", "args": {"order_by": "net_income"},
                "result": {"status": "ok", "fiscal_year": 2024, "currency": "USD", "rows": rows}}], "x")[0]
    check("sàng lọc: đúng chỉ tiêu sắp xếp, 10 dòng đầu, nói rõ đã cắt",
          c["title"].startswith("Lợi nhuận sau thuế") and c["x"][0] == "C15" and len(c["x"]) == 10
          and "10 trên 15" in c["notes"][0], c)

    groups = {"a": {"status": "ok", "ten": "Tăng trưởng", "diem": 80.0}, "b": {"status": "ok", "ten": "Sinh lời", "diem": 60.0}}
    tip = {"tool": "investment_suggestion", "args": {}, "result": {"status": "ok", "ticker": "X.VN", "muc": "Theo dõi", "nhom": groups}}
    check("điểm gợi ý: thang cố định 100", build([tip], "x")[0]["max"] == 100)
    tip["result"]["muc"] = None
    check("không xếp được mức thì không vẽ điểm", build([tip], "x") == [])

    peer = {"tool": "peer_benchmark", "args": {}, "result": {"status": "ok", "ticker": "X.VN", "nam": 2025, "xep_hang": {
        "revenue": {"nhan": "Doanh thu", "gia_tri": 9e12, "la_ty_le": False, "trung_vi_nhom": 1e12},
        "roe": {"nhan": "ROE (lợi nhuận / vốn chủ)", "gia_tri": 21.0, "la_ty_le": True, "trung_vi_nhom": 3.0},
        "roa": {"nhan": "ROA", "gia_tri": 10.0, "la_ty_le": True, "trung_vi_nhom": 1.0}}}}
    c = build([peer], "x")[0]
    check("so với ngành: chỉ vẽ tỷ lệ phần trăm, không lẫn số tiền", c["x"] == ["ROE", "ROA"] and c["unit"]["label"] == "%")

    check("tối đa hai biểu đồ", len(build([fpt, us, tw, tip, peer], "2023 đến 2025")) <= chart_data.MAX_CHARTS)
    check("cùng một biểu đồ không lặp lại", len(build([peer, peer], "x")) == 1)
    check("công cụ lỗi hoặc văn bản: không có biểu đồ",
          build([{"tool": "search_filings", "result": {"status": "ok", "hits": []}},
                 {"tool": "lookup_financials", "result": {"status": "not_found"}}, {"tool": "x"}], "2024 2025") == [])
    check("dữ liệu gửi đi được bằng JSON chuẩn", bool(json.dumps(build([us, amd], "2023 2025"), allow_nan=False)))

    real, chart_data.build_charts = chart_data.build_charts, lambda *_a: 1 / 0
    try:
        check("dựng biểu đồ hỏng không kéo câu trả lời hỏng theo", server._charts({"answer": "a", "observations": []}) == [])
    finally:
        chart_data.build_charts = real


if __name__ == "__main__":
    group_1()
    group_2()
    group_3()
    group_4()
    print()
    if failures:
        print(f"CÓ {len(failures)} CA SAI")
        for failure in failures:
            print(f"  - {failure}")
        raise SystemExit(1)
    print("TẤT CẢ CÁC CA ĐỀU ĐÚNG")
