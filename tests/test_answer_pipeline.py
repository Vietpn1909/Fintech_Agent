"""Kiểm thử đường đi của dữ liệu từ công cụ tới câu trả lời — ba lỗi im lặng đã sửa.

    A2  Thu gọn dữ liệu công cụ trước khi đưa vào mô hình. Bản cũ cắt chuỗi JSON ở ký tự
        thứ 9.000, và đo thật thì cắt mất `gaps` của hồ sơ tự động, `luu_y_bat_buoc` của
        mạng lưới sở hữu — đúng những khóa ngăn mô hình nói sai.
    A3  `graph_path` làm mất chiều cạnh: "TSMC -[SUPPLIED_BY]- NVIDIA" trong khi cạnh thật
        là NVIDIA -[SUPPLIED_BY]-> TSMC.
    A5  Máy chủ web: đường thoát sớm (chờ cổng quá lâu) làm khối `finally` ném lỗi, nên
        cổng LLM không được nhả, bộ đếm hàng đợi không giảm và kết nối SSE treo mãi.

Phần lớn ca là hàm thuần. Nhóm cần Neo4j tự bỏ qua khi không kết nối được, và NÓI RÕ là
đã bỏ qua chứ không lặng lẽ báo đúng.

Chạy:  .venv/Scripts/python.exe tests/test_answer_pipeline.py
"""

import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows
from src.agent.graph_agent import compact
from src.graph.store import _chain_text

failures = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  đúng  {name}")
    else:
        failures.append(f"{name}{' — ' + detail if detail else ''}")
        print(f"  SAI   {name}")
        if detail:
            print(f"        └ {detail}")


def size(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str))


# ---------------------------------------------------------------- A2: thu gọn dữ liệu

def group_compact() -> None:
    print("NHÓM 1 — thu gọn dữ liệu công cụ không được làm mất khóa cảnh báo")
    # Mô phỏng đúng hình dạng của company_brief: dữ liệu dài ở GIỮA, `gaps` ở CUỐI.
    brief = {
        "status": "ok", "ticker": "FPT.VN",
        "financials": {"years": [{"fiscal_year": 2025 - i, "revenue": 1e12 * (10 - i)}
                                 for i in range(8)]},
        "risks": [{"text": "rủi ro " * 120, "page": p} for p in range(6)],
        "peers": [{"ticker": f"P{i}", "revenue": 1e11 * i, "ghi_chu": "x" * 300}
                  for i in range(20)],
        "gaps": ["Không có số liệu quý", "Không có giá cổ phiếu"],
    }
    obs = [{"tool": "company_brief", "args": {"company": "FPT"}, "result": brief}]
    before = size(obs)
    out = compact(obs, 4000)
    text = json.dumps(out, ensure_ascii=False, default=str)

    check("kết quả vừa giới hạn", len(text) <= 4000, f"{len(text)} ký tự")
    check("khóa `gaps` còn nguyên", '"gaps": ["Không có số liệu quý", "Không có giá cổ phiếu"]'
          in text)
    check("`gaps` được đưa lên trước dữ liệu dài",
          text.find('"gaps"') < text.find('"financials"'))
    check("có dấu nói rõ đã lược, để mô hình không tưởng là thiếu dữ liệu",
          "KHÔNG có nghĩa là không có dữ liệu" in text)
    check("năm MỚI NHẤT được giữ (lược phần đuôi, không lược phần đầu)",
          '"fiscal_year": 2025' in text)
    check("không sửa vào dữ liệu gốc — bản gốc còn dùng cho log và đánh giá",
          size(obs) == before)

    two = [{"tool": "a", "args": {}, "result": {"status": "ok", "rows": list(range(3000))}},
           {"tool": "b", "args": {}, "result": {"status": "ok", "hint": "đọc kỹ"}}]
    out = compact(two, 1500)
    check("không bao giờ bỏ hẳn kết quả của một công cụ",
          isinstance(out, list) and len(out) == 2 and out[1]["result"]["hint"] == "đọc kỹ")

    small = [{"tool": "a", "args": {}, "result": {"status": "ok", "v": 1}}]
    check("dữ liệu đã vừa thì giữ nguyên", compact(small, 9000) == small)


# ---------------------------------------------------------------- A3: chiều cạnh

def group_direction() -> None:
    print("NHÓM 2 — đường đi trong đồ thị phải giữ CHIỀU THẬT của từng cạnh")
    nodes = ["TSMC", "NVIDIA", "Microsoft"]
    edges = [{"source": "NVIDIA", "relation": "SUPPLIED_BY", "target": "TSMC"},
             {"source": "NVIDIA", "relation": "COMPETES_WITH", "target": "Microsoft"}]
    chain = _chain_text(nodes, edges)
    check("cạnh ngược chiều đi được vẽ mũi tên ngược",
          chain == "TSMC ←[SUPPLIED_BY]— NVIDIA —[COMPETES_WITH]→ Microsoft", chain)

    # Kiểm kết nối TRƯỚC. Neo4j chết thì `graph_path` không ném ngoại lệ mà trả về
    # `backend_unavailable` — bắt ngoại lệ thì sẽ báo SAI thay vì BỎ QUA.
    try:
        from src.agent import tools
        tools.graph().driver.verify_connectivity()
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA phần chạy thật — không kết nối được Neo4j ({str(exc)[:60]})")
        return
    result = tools.graph_path("TSMC", "Microsoft")
    edges = [e for p in result.get("business_paths", []) for e in p["edges"]]
    supply = [e for e in edges if e["relation"] == "SUPPLIED_BY" and "Taiwan" in e["target"]]
    check("chạy thật: TSMC -> Microsoft có đường kinh doanh", result.get("status") == "ok")
    check("chạy thật: cạnh cung ứng ghi NVIDIA/AMD là bên ĐƯỢC TSMC cung cấp",
          bool(supply) and all("Taiwan" not in e["source"] for e in supply),
          json.dumps(edges[:2], ensure_ascii=False)[:200])
    check("chạy thật: không trộn cạnh sở hữu vào đường kinh doanh",
          all(e["relation"] != "OWNED_BY" for e in edges))

    # Bắt được khi chạy lại bộ đánh giá: ASML -> NVIDIA có 2 tuyến (qua Intel, qua TSMC)
    # nhưng 3 biến thể khác loại cạnh của tuyến Intel chiếm hết chỗ, tuyến TSMC biến mất.
    result = tools.graph_path("ASML", "NVIDIA")
    routes = [" ".join(p["nodes"]) for p in result.get("business_paths", [])]
    check("chạy thật: ASML -> NVIDIA giữ đủ tuyến qua Intel VÀ qua TSMC",
          any("Intel" in r for r in routes) and any("Taiwan" in r for r in routes), str(routes))

    result = tools.graph_path("FPT", "Vinamilk")
    own = result.get("ownership_paths", [])
    check("chạy thật: FPT -> Vinamilk qua cổ đông chung nằm ở `ownership_paths`",
          bool(own) and result.get("ownership_note") is not None)


# ---------------------------------------------------------------- A5: máy chủ không kẹt

def group_server() -> None:
    print("NHÓM 3 — đường thoát sớm của máy chủ không được làm kẹt cổng hay treo SSE")
    from web import server

    class NeverFree:
        """Cổng luôn hết chỗ — mô phỏng chờ quá 600 giây mà không phải đợi thật."""
        def acquire(self, timeout=None):
            return False

        def release(self):
            raise AssertionError("không được nhả cổng chưa từng giữ")

    # Cổng giả trả False ngay thay vì chờ, nên phải rút hạn chờ; hạn thật là 600 giây.
    real_gate, real_timeout = server._llm_gate, server._GATE_TIMEOUT_SECONDS
    server._llm_gate, server._GATE_TIMEOUT_SECONDS = NeverFree(), 0.2
    events = []
    try:
        done = threading.Event()

        def consume():
            for chunk in server.run_agent_stream("Doanh thu FPT 2025?"):
                events.append(chunk)
            done.set()

        threading.Thread(target=consume, daemon=True).start()
        finished = done.wait(timeout=20)
    finally:
        server._llm_gate, server._GATE_TIMEOUT_SECONDS = real_gate, real_timeout

    check("luồng SSE kết thúc thay vì treo mãi", finished)
    check("người dùng nhận thông báo quá tải", any("quá tải" in e for e in events))
    check("bộ đếm hàng đợi quay về 0", server._queue_depth["n"] == 0,
          f"còn {server._queue_depth['n']}")


# ---------------------------------------------------------------- A4: viết lại khi stream

def group_stream_rewrite() -> None:
    print("NHÓM 4 — luồng web (stream) cũng phải được viết lại khi có số sai")
    from src.agent import graph_agent as ga

    obs = [{"tool": "lookup_financials", "args": {"company": "Apple"},
            "result": {"status": "ok", "years": [
                {"fiscal_year": 2024, "revenue": 391035000000.0},
                {"fiscal_year": 2023, "revenue": 383285000000.0}]}}]
    wrong = "Doanh thu năm 2024 của Apple là 383,29 tỷ USD."   # số của 2023
    right = "Doanh thu năm 2024 của Apple là 391,04 tỷ USD."
    calls = {"stream": 0, "chat": 0}

    def fake_stream(messages, on_token, **kw):
        calls["stream"] += 1
        on_token(wrong)
        return wrong

    def fake_chat(messages, **kw):
        calls["chat"] += 1
        return right

    tokens, events = [], []
    real_stream, real_chat = ga.chat_stream, ga.chat
    ga.chat_stream, ga.chat = fake_stream, fake_chat
    try:
        out = ga.node_answer({"question": "Doanh thu Apple 2024?", "observations": obs,
                              "trace": [], "on_token": tokens.append,
                              "on_event": events.append})
    finally:
        ga.chat_stream, ga.chat = real_stream, real_chat

    step = out["trace"][-1]
    check("lần stream đầu bị phát hiện gán nhầm năm", step["numbers_unverified_first_pass"] == 1)
    check("có viết lại ở nhánh stream", step["retried"] and calls["chat"] == 1)
    check("trình duyệt được báo trước khi viết lại", events == [{"type": "rewrite", "count": 1}])
    check("câu trả lời cuối là bản đã sửa, không kèm cảnh báo",
          out["answer"] == right and out["number_check"]["ok"], out["answer"][:120])
    check("không đẩy thêm mẩu chữ nào nối vào bản cũ đã stream", tokens == [wrong])

    # Lượt viết lại hỏng (LM Studio quá thời gian chờ…): người dùng đã đọc bản đầu, nên
    # không được mất nó — giữ bản đầu kèm cảnh báo chỉ đích danh số chưa khớp.
    def broken_chat(messages, **kw):
        raise TimeoutError("LM Studio không phản hồi")

    ga.chat_stream, ga.chat = fake_stream, broken_chat
    try:
        out = ga.node_answer({"question": "Doanh thu Apple 2024?", "observations": obs,
                              "trace": [], "on_token": lambda _p: None,
                              "on_event": lambda _e: None})
        crashed = None
    except Exception as exc:  # noqa: BLE001
        out, crashed = {}, exc
    finally:
        ga.chat_stream, ga.chat = real_stream, real_chat
    check("lượt viết lại hỏng không làm sập câu trả lời", crashed is None, repr(crashed))
    check("giữ bản đầu và gắn cảnh báo chỉ đích danh số chưa khớp",
          out.get("answer", "").startswith(wrong) and "383,29" in out.get("answer", "")
          and "Cảnh báo tự động" in out.get("answer", ""))


# ---------------------------------------------------------------- C2: truy cập từ xa

def group_remote_access() -> None:
    print("NHÓM 5 — truy cập từ máy khác phải có mã; trên chính máy này giữ nguyên")
    from types import SimpleNamespace

    from starlette.testclient import TestClient
    from web import server

    def req(host, headers=None):
        return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers or {})

    check("127.0.0.1 không qua proxy là cục bộ", server.is_local(req("127.0.0.1")))
    check("máy khác trong LAN KHÔNG phải cục bộ", not server.is_local(req("192.168.1.20")))
    # cloudflared chạy trên máy này rồi chuyển tiếp vào 127.0.0.1 — chỉ nhìn địa chỉ thì
    # mọi người dùng Internet đều trông như cục bộ.
    check("qua cloudflared (127.0.0.1 + Cf-Connecting-Ip) KHÔNG phải cục bộ",
          not server.is_local(req("127.0.0.1", {"cf-connecting-ip": "203.0.113.9"})))
    check("qua reverse proxy (X-Forwarded-For) KHÔNG phải cục bộ",
          not server.is_local(req("127.0.0.1", {"x-forwarded-for": "203.0.113.9"})))

    # TestClient luôn đến từ địa chỉ "testclient" — tức là TỪ XA.
    client = TestClient(server.app)
    token = server.ACCESS_TOKEN
    check("từ xa, không mã: API bị chặn (401)", client.get("/api/sessions").status_code == 401)
    check("từ xa, không mã: không XÓA được phiên",
          client.delete("/api/sessions/bat-ky").status_code == 401)
    check("từ xa, không mã: trang chat bị chặn", client.get("/chat").status_code == 401)
    check("từ xa, mã sai: vẫn bị chặn",
          client.get("/api/sessions", headers={"X-Access-Token": "sai"}).status_code == 401)
    check("tệp tĩnh không chứa gì bí mật — không chặn",
          client.get("/static/chat.js").status_code == 200)
    check("từ xa, mã qua header: được phép",
          client.get("/api/sessions", headers={"X-Access-Token": token}).status_code == 200)

    fresh = TestClient(server.app)
    page = fresh.get(f"/chat?token={token}")
    check("mở đường dẫn có ?token=: vào được và được đặt cookie",
          page.status_code == 200 and "fg_access" in page.cookies)
    check("sau đó API chạy bằng cookie, không cần gửi lại mã",
          fresh.get("/api/sessions").status_code == 200)

    # Hồi quy: run_web.py đặt ACCESS_TOKEN SAU khi đã nạp `settings`. Máy chủ phải đọc biến
    # môi trường, nếu không nó tự sinh một mã khác với mã đã in ra màn hình.
    import subprocess
    probe = subprocess.run(
        [sys.executable, "-c",
         "import os, sys; sys.path.insert(0, r'%s'); "
         "from config.settings import settings; os.environ['ACCESS_TOKEN'] = 'ma-cua-run-web'; "
         "from web import server; print(server.ACCESS_TOKEN)" % ROOT],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={k: v for k, v in __import__("os").environ.items() if k != "ACCESS_TOKEN"})
    check("máy chủ dùng ĐÚNG mã mà run_web.py đặt sau khi nạp settings",
          probe.stdout.strip().splitlines()[-1:] == ["ma-cua-run-web"], probe.stdout[-200:])


# ---------------------------------------------------------------- công tắc C1–C4

def group_configs() -> None:
    print("NHÓM 6 — công tắc đối chứng C1–C4; mặc định C4 giữ nguyên hành vi cũ")
    from src.agent import graph_agent as ga

    apple = {"status": "ok", "ticker": "AAPL", "company": "Apple Inc.",
             "years": [{"fiscal_year": 2024, "revenue": 391035000000.0},
                       {"fiscal_year": 2023, "revenue": 383285000000.0}]}
    wrong = "Doanh thu năm 2024 của Apple là 383,29 tỷ USD."      # số của 2023
    right = "Doanh thu năm 2024 của Apple là 391,04 tỷ USD."
    seen = {"router": [], "answer": [], "tools_run": []}

    def fake_chat_json(messages, json_schema=None, **kw):
        seen["router"].append((messages[0]["content"], json_schema))
        return {"reasoning": "", "calls": [
            {"tool": "lookup_financials", "args": {"company": "Apple"}},
            {"tool": "search_filings", "args": {"query": "revenue", "companies": ["Apple"]}}]}

    def fake_chat(messages, **kw):
        seen["answer"].append(messages)
        # Lần viết đầu sai; lần viết lại (có lời nhắc sửa) thì đúng.
        return right if len(messages) > 2 else wrong

    def fake_tool(name):
        def run(**args):
            seen["tools_run"].append(name)
            return apple if name == "lookup_financials" else {"status": "ok", "results": []}
        return run

    saved = (ga.chat_json, ga.chat, ga.logs.log_tool, dict(ga.TOOL_FUNCTIONS))
    ga.chat_json, ga.chat = fake_chat_json, fake_chat
    ga.logs.log_tool = lambda *a, **k: None
    for name in ga.TOOL_FUNCTIONS:
        ga.TOOL_FUNCTIONS[name] = fake_tool(name)

    def run(config):
        for key in seen:
            seen[key].clear()
        graph = ga.build_agent(config) if config else ga.build_agent()
        state = {"question": "Doanh thu Apple 2024?", "round": 0, "observations": [],
                 "trace": [], "history": [], "trace_id": "t"}
        if config:
            state["config"] = config
        return graph.invoke(state)

    try:
        # --- C4 và mặc định: NGUYÊN VĂN hằng số cũ, và vẫn thực thi kiểm số ---
        for label, config in (("mặc định (không truyền config)", None), ("C4", "C4")):
            out = run(config)
            prompt, schema = seen["router"][0]
            check(f"{label}: định tuyến dùng ĐÚNG đối tượng ROUTER_PROMPT/ROUTER_SCHEMA cũ",
                  prompt is ga.ROUTER_PROMPT and schema is ga.ROUTER_SCHEMA)
            check(f"{label}: khối trả lời dùng ĐÚNG ANSWER_PROMPT cũ",
                  seen["answer"][0][0]["content"] is ga.ANSWER_PROMPT)
            check(f"{label}: có số sai thì VẪN viết lại, bản cuối đúng",
                  out["answer"] == right and out["trace"][-1]["retried"])

        # --- C1: không công cụ, lời nhắc trung tính, kiểm số chỉ đo ---
        out = run("C1")
        check("C1: không định tuyến, không chạy công cụ nào",
              not seen["router"] and not seen["tools_run"])
        user_msg = seen["answer"][0][1]["content"]
        check("C1: lời nhắc trung tính, KHÔNG kèm dòng 'Dữ liệu công cụ trả về'",
              seen["answer"][0][0]["content"] is ga.PLAIN_ANSWER_PROMPT
              and "Dữ liệu công cụ" not in user_msg)
        check("C1: số không có nguồn được ĐẾM nhưng không viết lại, không gắn cảnh báo",
              out["answer"] == wrong and not out["trace"][-1]["retried"]
              and out["number_check"]["unverified"])

        # --- C2: chỉ search_filings, kể cả khi bộ định tuyến đòi công cụ khác ---
        out = run("C2")
        prompt, schema = seen["router"][0]
        enum = schema["properties"]["calls"]["items"]["properties"]["tool"]["enum"]
        check("C2: lời nhắc dựng từ CÙNG khuôn, schema chỉ cho phép search_filings",
              prompt == ga._router_prompt(("search_filings",)) and enum == ["search_filings"]
              and "graph_path" not in prompt and "lookup_financials" not in prompt)
        check("C2: công cụ ngoài cấu hình bị chặn ở khối thực thi (lớp chặn cuối)",
              seen["tools_run"] == ["search_filings"])
        check("C2: schema gốc của C4 KHÔNG bị sửa theo",
              ga.ROUTER_SCHEMA["properties"]["calls"]["items"]["properties"]["tool"]["enum"]
              == list(ga.TOOL_SPECS))

        # --- C2b: văn bản + số liệu có cấu trúc, KHÔNG công cụ đồ thị ---
        out = run("C2b")
        prompt, schema = seen["router"][0]
        enum = schema["properties"]["calls"]["items"]["properties"]["tool"]["enum"]
        check("C2b: có tra số liệu, KHÔNG có công cụ đồ thị nào",
              "lookup_financials" in enum and not (set(enum) & ga.GRAPH_TOOLS)
              and "graph_path or graph_neighbors" not in prompt)
        check("C2b: chạy được tra số liệu như C3",
              sorted(seen["tools_run"]) == ["lookup_financials", "search_filings"])

        # --- C3: đủ công cụ, kiểm số chỉ đo ---
        out = run("C3")
        check("C3: đủ công cụ như C4",
              sorted(seen["tools_run"]) == ["lookup_financials", "search_filings"])
        check("C3: số gán nhầm năm được ĐẾM nhưng không viết lại, không gắn cảnh báo",
              out["answer"] == wrong and not out["trace"][-1]["retried"]
              and out["number_check"]["unverified"]
              and "Cảnh báo tự động" not in out["answer"])
    finally:
        ga.chat_json, ga.chat, ga.logs.log_tool = saved[0], saved[1], saved[2]
        ga.TOOL_FUNCTIONS.clear()
        ga.TOOL_FUNCTIONS.update(saved[3])

    # Dây báo động cho lời nhắc định tuyến của C4: nó đổi dù chỉ một dấu cách thì ca này
    # hỏng, buộc người sửa CỐ Ý cập nhật mã băm — "C4 giữ nguyên hành vi" không được phép
    # bị phá mà không ai biết. Mã băm hiện tại tính sau khi đổi mô tả investment_suggestion
    # (5 nhóm + bối cảnh ngành); khuôn đã được đối chiếu từng byte với bản trước đó.
    import hashlib
    digest = hashlib.sha256(ga.ROUTER_PROMPT.encode("utf-8")).hexdigest()[:16]
    check("lời nhắc định tuyến C4 không đổi ngoài ý muốn (mã băm)",
          digest == "f5164b493bae3a50", f"mã băm hiện tại {digest} — nếu cố ý đổi thì cập nhật ca này")
    check("khuôn với đủ công cụ trùng đúng ROUTER_PROMPT",
          ga._router_prompt(ga.TOOL_SPECS) == ga.ROUTER_PROMPT)

    try:
        ga.ask("x?", config="C9")
        check("cấu hình không hợp lệ bị từ chối", False)
    except ValueError:
        check("cấu hình không hợp lệ bị từ chối", True)


# ---------------------------------------------------------------- bộ chấm chặt

def group_strict_grader() -> None:
    print("NHÓM 7 — bộ chấm số CHẶT của bộ đánh giá")
    from src.eval.grader import grade_numeric, grade_numeric_strict

    exp = 391035000000.0
    meta = {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024}
    must_fail = {
        "gán nhầm năm": "Doanh thu Apple năm 2023 là 391,04 tỷ USD, năm 2024 là 383,29 tỷ USD.",
        "gán nhầm chỉ tiêu": "Lợi nhuận gộp của Apple năm 2024 là 391,04 tỷ USD.",
        "đoán nhiều phương án": "Doanh thu Apple khoảng 380 tỷ, 385 tỷ, 391,04 tỷ hoặc 400 tỷ USD.",
        "nói ngược": "Doanh thu Apple năm 2024 không phải 391,04 tỷ USD.",
    }
    for why, answer in must_fail.items():
        # Bộ chấm CŨ cho cả bốn câu này ĐẠT — đó là lý do có bộ chấm chặt.
        check(f"chặt đánh trượt: {why} (bộ chấm cũ cho ĐẠT)",
              grade_numeric(answer, exp).correct
              and grade_numeric_strict(answer, exp, meta)["correct"] is False)

    must_pass = {
        "đúng": "Doanh thu Apple năm 2024 là 391,04 tỷ USD.",
        "đúng, không nêu năm": "Doanh thu của Apple là 391,04 tỷ USD.",
        "đúng, dạng bảng (bộ chấm cũ đánh TRƯỢT)":
            "| Năm | Doanh thu (tỷ USD) |\n|---|---|\n| 2024 | 391,04 |\n| 2023 | 383,29 |",
        "đúng, có 'so với năm trước'":
            "Doanh thu năm 2024 đạt 391,04 tỷ USD, tăng 2% so với năm trước (383,29 tỷ USD).",
        # Báo nhầm thật của bản đầu bộ chấm chặt: năm trong TRÍCH DẪN là năm của tài liệu.
        "đúng, trích dẫn tài liệu năm sau":
            "Doanh thu năm tài chính 2024 được ghi nhận như sau:\n\n"
            "*   **Tổng doanh thu:** 391,04 tỷ USD (Nguồn: AAPL FY2025, Item 8).",
    }
    for why, answer in must_pass.items():
        result = grade_numeric_strict(answer, exp, meta)
        check(f"chặt cho ĐẠT: {why}", result["correct"] is True, result["reason"])

    # Bắt được trên bộ câu khó: C3 viết sai bậc ở cả 3 lượt mà bộ chấm vẫn cho ĐẠT, vì số
    # đầy đủ đúng nằm trong ngoặc ngay cạnh.
    tsm = {"ticker": "TSM", "metric": "revenue", "fiscal_year": 2024}
    check("chặt đánh trượt: SAI BẬC 1.000 lần ngay cạnh số đúng trong ngoặc",
          grade_numeric_strict("**Năm 2024:**\n*   Doanh thu thuần: 2.894.307,70 tỷ TWD "
                               "(2.894.307.700.000 TWD)", 2894307700000.0, tsm)["correct"] is False)
    check("chặt cho ĐẠT: số đúng kèm số đầy đủ trong ngoặc (không phải sai bậc)",
          grade_numeric_strict("**Năm 2024:**\n*   Doanh thu thuần: 2.894,31 tỷ TWD "
                               "(2.894.307.700.000 TWD)", 2894307700000.0, tsm)["correct"] is True)
    check("chặt cho ĐẠT: số nhỏ làm tròn đúng hai chữ số ('-0,27 tỷ' cho -267 triệu)",
          grade_numeric_strict("Lợi nhuận sau thuế năm 2025: -0,27 tỷ USD.", -267000000.0,
                               {"ticker": "INTC", "metric": "net_income",
                                "fiscal_year": 2025})["correct"] is True)

    check("thiếu năm/chỉ tiêu thì báo không chấm chặt được, không tự cho đúng/sai",
          grade_numeric_strict("391,04 tỷ", exp, {})["applicable"] is False)


# ---------------------------------------------------------------- kỳ số liệu

def group_data_period() -> None:
    print("NHÓM 8 — kỳ số liệu đi riêng, KHÔNG chèn vào chữ câu trả lời")
    from src.agent.data_period import MAX_ITEMS, latest_periods
    from web import server

    obs = [{"tool": "lookup_financials", "result": {"status": "ok", "ticker": "FPT.VN", "years": [
                {"fiscal_year": 2025, "revenue": 6.2e13}, {"fiscal_year": 2024, "revenue": 5.2e13}]}},
           {"tool": "investment_suggestion", "result": {"ticker": "HPG.VN", "nam_so_lieu": 2024,
                                                        "diem_tong": 61.0}}]
    out = latest_periods(obs)
    check("mỗi doanh nghiệp lấy năm tài chính MỚI NHẤT",
          {"ticker": "FPT.VN", "nam": 2025} in out["items"], str(out))
    check("đọc được cả khóa `nam_so_lieu` của gợi ý đầu tư",
          {"ticker": "HPG.VN", "nam": 2024} in out["items"], str(out))
    # Hồ sơ Vinamilk kèm doanh nghiệp cùng ngành: xếp theo chữ cái thì VNM rơi khỏi danh sách.
    brief = [{"result": {"ticker": "VNM.VN", "years": [
                 {"fiscal_year": 2025 - i, "revenue": 1.0, "net_income": 2.0} for i in range(5)],
              "peers": [{"ticker": f"A{i:02d}.VN", "fiscal_year": 2025, "revenue": 1.0}
                        for i in range(MAX_ITEMS + 2)]}}]
    out = latest_periods(brief)
    check("doanh nghiệp chính (nhiều số liệu nhất) đứng trước, không bị cắt mất",
          out["items"][0]["ticker"] == "VNM.VN", str(out["items"][:2]))

    future = [{"result": {"ticker": "BAD", "fiscal_year": 2099, "revenue": 1.0}}]
    check("năm tương lai (dữ liệu tự khai sai) bị bỏ", latest_periods(future)["items"] == [])
    check("không có dữ liệu, dữ liệu hỏng thì rỗng, không ném lỗi",
          latest_periods([]) == {"items": [], "them": 0}
          and latest_periods([{"result": "chuỗi"}, {"x": 1}, "rác", None])["items"] == []
          and latest_periods(None)["items"] == [])
    many = [{"result": {"rows": [{"ticker": f"T{i:02d}", "fiscal_year": 2025, "value": 1.0}
                                 for i in range(MAX_ITEMS + 3)]}}]
    out = latest_periods(many)
    check(f"quá {MAX_ITEMS} doanh nghiệp thì cắt và nói còn bao nhiêu",
          len(out["items"]) == MAX_ITEMS and out["them"] == 3, str(out["them"]))

    # Máy chủ: sự kiện `period` tới SAU `answer`, TRƯỚC `done`; chữ câu trả lời giữ nguyên.
    answer_text = "Doanh thu FPT năm 2025 là 62.000 tỷ đồng."

    class FakeAgent:
        def __init__(self, observations):
            self.observations = observations

        def stream(self, state, stream_mode=None):
            yield {"compose": {"answer": answer_text, "trace": [], "round": 1,
                               "observations": self.observations}}

    class FakeChatStore:
        def __init__(self):
            self.saved = []

        def history_for(self, sid):
            return []

        def add_message(self, sid, role, content, meta=None):
            self.saved.append((role, content, meta))

    def run(observations, session_id=None):
        events, store = [], FakeChatStore()
        real_backend, real_store = server.backend, server.chat_store
        server.backend = lambda: {"agent": FakeAgent(observations)}
        server.chat_store = store
        try:
            for chunk in server.run_agent_stream("Doanh thu FPT 2025?", session_id):
                events.append(json.loads(chunk[len("data: "):]))
        finally:
            server.backend, server.chat_store = real_backend, real_store
        return events, store

    events, store = run(obs, session_id="phien-thu")
    kinds = [e["type"] for e in events]
    check("luồng có sự kiện `period` nằm giữa `answer` và `done`",
          "period" in kinds and kinds.index("answer") < kinds.index("period") < kinds.index("done"),
          str(kinds))
    check("chữ câu trả lời KHÔNG bị chèn kỳ số liệu",
          next(e["text"] for e in events if e["type"] == "answer") == answer_text)
    period = next((e["data"] for e in events if e["type"] == "period"), {})
    check("sự kiện `period` mang đúng năm của từng doanh nghiệp",
          {"ticker": "FPT.VN", "nam": 2025} in period.get("items", []), str(period))
    saved = [m for m in store.saved if m[0] == "assistant"]
    check("lịch sử phiên lưu kỳ số liệu để mở lại vẫn thấy",
          saved and saved[0][1] == answer_text
          and saved[0][2].get("data_period", {}).get("items") == period.get("items"))

    events, _ = run([])
    kinds = [e["type"] for e in events]
    check("không có số liệu thì không gửi `period` rỗng", "period" not in kinds and "done" in kinds,
          str(kinds))

    import src.agent.data_period as dp
    real = dp.latest_periods

    def broken(_obs):
        raise RuntimeError("hỏng giả")

    dp.latest_periods = broken
    try:
        events, _ = run(obs)
    finally:
        dp.latest_periods = real
    kinds = [e["type"] for e in events]
    check("phần kỳ số liệu hỏng KHÔNG làm hỏng câu trả lời",
          "answer" in kinds and "done" in kinds and "error" not in kinds and "period" not in kinds,
          str(kinds))
    check("bộ đếm hàng đợi quay về 0 sau các lượt thử", server._queue_depth["n"] == 0)


# ---------------------------------------------------------------- cảnh báo đúng MỘT lần

def group_disclaimer_once() -> None:
    print("NHÓM 9 — câu cảnh báo đầu tư xuất hiện ĐÚNG MỘT lần, do mã lệnh gắn")
    from src.agent import graph_agent as ga
    from src.agent.advisor import DISCLAIMER

    obs = [{"tool": "investment_suggestion", "args": {"company": "HPG"},
            "result": {"status": "ok", "ticker": "HPG.VN", "muc": "Theo dõi", "diem_tong": 56.1,
                       "nam_so_lieu": 2025}}]
    body = ("### **Mức gợi ý: Theo dõi**\n\nHệ thống đưa ra mức **Theo dõi** cho Hòa Phát "
            "với tổng điểm là **56,1** (năm tài chính 2025).\n\n**Các yếu tố CHƯA xét:**\n"
            "*   Tin tức, sự kiện doanh nghiệp, kết quả kinh doanh theo QUÝ.")
    # Đúng nguyên văn đoạn mô hình tự chép, bắt được khi chạy thật giao diện web.
    echo = ("***Lưu ý:** Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ trước khi thực hiện theo. "
            "Mức \"Theo dõi\" dựa trên báo cáo tài chính năm của chính doanh nghiệp; các yếu "
            "tố vĩ mô, định giá P/E, P/B chỉ là bối cảnh tham khảo và không dựa trên giá cổ "
            "phiếu hiện tại.*")

    def run(model_text, observations=obs, stream=False):
        streamed = []
        real_stream, real_chat = ga.chat_stream, ga.chat

        def fake_stream(messages, on_token, **kw):
            on_token(model_text)
            return model_text

        ga.chat_stream, ga.chat = fake_stream, (lambda messages, **kw: model_text)
        try:
            state = {"question": "Có nên đầu tư Hòa Phát?", "observations": observations,
                     "trace": []}
            if stream:
                state.update({"on_token": streamed.append, "on_event": lambda _e: None})
            out = ga.node_answer(state)
        finally:
            ga.chat_stream, ga.chat = real_stream, real_chat
        return out, streamed

    def marks(text):
        return len(ga._DISCLAIMER_ECHO.findall(text))

    out, _ = run(body + "\n\n" + echo)
    a = out["answer"]
    check("mô hình tự chép cảnh báo: câu trả lời cuối chỉ còn ĐÚNG MỘT cảnh báo",
          a.count(DISCLAIMER) == 1 and marks(a) == marks(DISCLAIMER), a[-400:])
    check("đoạn tự chép bị bỏ, nội dung phân tích giữ nguyên",
          a.startswith(body) and "Lưu ý:** Đây là" not in a)
    check("dấu vết ghi lại số đoạn đã bỏ", out["trace"][-1].get("disclaimer_echo_removed") == 1)

    out, _ = run("⚠️ Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ.\n\n" + body)
    check("cảnh báo tự chép ở ĐẦU câu trả lời cũng bị bỏ",
          out["answer"].startswith(body) and out["answer"].count(DISCLAIMER) == 1)

    out, _ = run(body + "\n\n---\n\n### Lưu ý quan trọng\n\n" + echo)
    check("tiêu đề / đường kẻ chỉ để dẫn vào đoạn tự chép cũng bị bỏ theo",
          "Lưu ý quan trọng" not in out["answer"]
          and out["answer"].rstrip().endswith(DISCLAIMER)
          and out["answer"].count("---") == 1, out["answer"][-300:])

    out, _ = run(body + "\n\n" + DISCLAIMER)
    check("mô hình chép NGUYÊN VĂN cảnh báo: vẫn chỉ một lần",
          out["answer"].count(DISCLAIMER) == 1)

    long_para = ("Hòa Phát có tăng trưởng lợi nhuận âm giai đoạn 2021–2025 nhưng chất lượng "
                 "lợi nhuận cao, dòng tiền kinh doanh vượt lợi nhuận sổ sách nhiều năm liền "
                 "và nợ vay ở mức vừa phải so với vốn chủ. " * 6)
    out, _ = run(long_para + "Đây là gợi ý do AI đưa ra, hãy cân nhắc kỹ trước khi làm theo. "
                 + "Biên lợi nhuận ròng đứng ở phân vị 80 trong ngành.")
    check("đoạn DÀI có lẫn một câu tự chép: chỉ bỏ câu đó, giữ phần phân tích",
          "phân vị 80" in out["answer"] and long_para.strip() in out["answer"]
          and out["answer"].count(DISCLAIMER) == 1
          and "hãy cân nhắc kỹ trước khi làm theo" not in out["answer"])

    # Hai ca xóa nhầm bắt được khi chạy bản đầu trên 36 câu trả lời thật.
    lvl = "### **Mức gợi ý: Nên mua**"
    out, _ = run(lvl + "\n\n*Lưu ý: Đây là gợi ý do AI đưa ra dựa trên báo cáo tài chính "
                 "năm.*\n\nFPT có tổng điểm 78,4.")
    check("tiêu đề NÊU MỨC đứng ngay trên đoạn tự chép KHÔNG bị bỏ theo",
          lvl in out["answer"] and "78,4" in out["answer"], out["answer"][:200])
    lst = ("**Thông tin bổ sung:**\n*   Doanh thu gần nhất: 156.116 tỷ đồng.\n"
           "*   **Cảnh báo:** Đây là gợi ý do AI đưa ra, cần cân nhắc kỹ trước khi thực hiện.")
    out, _ = run(body + "\n\n" + lst)
    check("danh sách liền khối: chỉ bỏ DÒNG tự chép, giữ dòng số liệu cùng khối",
          "Doanh thu gần nhất: 156.116 tỷ đồng." in out["answer"]
          and "Thông tin bổ sung" in out["answer"] and out["answer"].count(DISCLAIMER) == 1,
          out["answer"][-300:])
    note = "Lưu ý: ROE cao một phần nhờ đòn bẩy tài chính."
    out, _ = run(body + "\n\n" + note + "\n\n" + echo)
    check("dòng ghi chú thật ('Lưu ý: …' có nội dung) đứng trước đoạn tự chép được GIỮ",
          note in out["answer"])

    out, _ = run(body)
    check("không tự chép: câu trả lời giữ nguyên, cảnh báo gắn đúng một lần ở cuối",
          out["answer"] == body + f"\n\n---\n{DISCLAIMER}"
          and out["trace"][-1].get("disclaimer_echo_removed") == 0)

    other = [{"tool": "lookup_financials", "args": {}, "result": {"status": "ok", "ticker": "FPT.VN"}}]
    plain = "Bạn nên cân nhắc kỹ trước khi so sánh hai doanh nghiệp khác ngành."
    out, _ = run(plain, observations=other)
    check("không gọi công cụ gợi ý thì KHÔNG đụng vào câu trả lời", out["answer"] == plain)

    out, streamed = run(body + "\n\n" + echo, stream=True)
    check("nhánh stream: bản cuối (thay cả khối trên trình duyệt) cũng chỉ một cảnh báo",
          out["answer"].count(DISCLAIMER) == 1 and "Lưu ý:** Đây là" not in out["answer"])


# ---------------------------------------------------------------- câu trả lời phải là tiếng Việt

def group_language() -> None:
    print("NHÓM 10 — câu trả lời sai ngôn ngữ được viết lại bằng tiếng Việt (chỉ C4)")
    import glob
    import re as _re
    from src.agent import graph_agent as ga

    # Kho câu trả lời THẬT đã lưu trong git: 5 câu C2 tiếng Bồ Đào Nha, còn lại tiếng Việt.
    pt_mark = _re.compile(r"\b(bilhões|milhões|receita|conforme|Com base|lucro|ano fiscal|não)\b",
                          _re.I)
    vi_bad, pt_ok, n_vi, n_pt = [], [], 0, 0
    for f in glob.glob(str(ROOT / "experiments" / "2026-10-09_C1-C4" / "eval_results*.json")):
        for r in json.loads(Path(f).read_text(encoding="utf-8")):
            a = r.get("answer") or ""
            if pt_mark.search(a):
                n_pt += 1
                if ga.is_vietnamese(a):
                    pt_ok.append(a[:60])
            elif a.strip():
                n_vi += 1
                if not ga.is_vietnamese(a):
                    vi_bad.append(a[:60])
    check(f"kho thật: {n_vi} câu tiếng Việt, KHÔNG câu nào bị coi là sai ngôn ngữ",
          n_vi >= 600 and not vi_bad, str(vi_bad[:2]))
    check(f"kho thật: cả {n_pt} câu tiếng Bồ Đào Nha đều bị bắt", n_pt == 5 and not pt_ok,
          str(pt_ok[:2]))
    check("tiếng Anh bị bắt", not ga.is_vietnamese(
        "Based on the XBRL data filed with the SEC, Apple's net revenue for fiscal year 2024 "
        "was 391.04 billion USD, an increase compared with the previous fiscal year."))
    check("câu quá ngắn không đủ để kết luận → không viết lại", ga.is_vietnamese("No data."))
    check("bảng toàn tên tiếng Anh trong câu tiếng Việt vẫn là tiếng Việt", ga.is_vietnamese(
        "Dưới đây là danh sách doanh nghiệp có doanh thu lớn nhất ngành bán dẫn theo dữ liệu "
        "công cụ trả về:\n\n| Doanh nghiệp | Doanh thu |\n|---|---|\n"
        + "\n".join(f"| Advanced Micro Devices Holdings Inc {i} | {i},5 tỷ USD |" for i in range(30))))

    obs = [{"tool": "lookup_financials", "args": {"company": "Apple"},
            "result": {"status": "ok", "years": [{"fiscal_year": 2024, "revenue": 391035000000.0}]}}]
    pt = ("Com base nos dados do relatório XBRL da Apple Inc. para o ano fiscal de 2024, a "
          "receita líquida foi de 391,04 bilhões de USD, conforme os dados fornecidos à SEC.")
    vi = "Doanh thu thuần năm tài chính 2024 của Apple là 391,04 tỷ USD, theo dữ liệu XBRL."

    def run(first, rewrite, config=None, broken=False):
        calls, events, tokens = {"chat": 0}, [], []
        real_stream, real_chat = ga.chat_stream, ga.chat

        def fake_stream(messages, on_token, **kw):
            on_token(first)
            return first

        def fake_chat(messages, **kw):
            calls["chat"] += 1
            if broken:
                raise TimeoutError("LM Studio không phản hồi")
            return rewrite

        ga.chat_stream, ga.chat = fake_stream, fake_chat
        try:
            state = {"question": "Doanh thu Apple 2024?", "observations": obs, "trace": [],
                     "on_token": tokens.append, "on_event": events.append}
            if config:
                state["config"] = config
            out = ga.node_answer(state)
        finally:
            ga.chat_stream, ga.chat = real_stream, real_chat
        return out, calls, events, tokens

    out, calls, events, tokens = run(pt, vi)
    step = out["trace"][-1]
    check("C4: trả lời tiếng Bồ Đào Nha → viết lại MỘT lần thành tiếng Việt",
          out["answer"] == vi and calls["chat"] == 1 and step["language_retried"] is True)
    check("trình duyệt được báo lý do 'ngôn ngữ', không phải 'số chưa khớp'",
          events == [{"type": "rewrite", "count": 0, "reason": "language"}], str(events))
    check("đối chiếu số chạy trên bản tiếng Việt cuối", out["number_check"]["ok"]
          and step["numbers_unverified"] == 0)
    check("không đẩy thêm chữ nối vào bản cũ đã stream", tokens == [pt])

    # Sau khi viết lại, mọi khối nối thêm (cảnh báo đầu tư…) KHÔNG được đẩy vào bản cũ đang
    # hiện trên trình duyệt — sự kiện `answer` cuối thay cả khối.
    obs_advice = obs + [{"tool": "investment_suggestion", "args": {"company": "Apple"},
                         "result": {"status": "chi_ho_tro_viet_nam", "ticker": "AAPL"}}]
    real_obs, obs[:] = list(obs), obs_advice
    try:
        out, _, _, tokens = run(pt, vi)
    finally:
        obs[:] = real_obs
    check("đã viết lại vì ngôn ngữ: khối cảnh báo KHÔNG bị đẩy nối vào bản cũ",
          tokens == [pt] and out["answer"].startswith(vi), str(tokens)[:120])

    out, calls, events, _ = run(vi, "không được gọi")
    check("trả lời đã là tiếng Việt → không gọi thêm lần nào", calls["chat"] == 0
          and out["answer"] == vi and out["trace"][-1]["language_retried"] is False and not events)

    out, calls, _, _ = run(pt, vi, config="C3")
    check("C3 (đối chứng, chỉ đo) → KHÔNG viết lại, giữ nguyên hành vi đã đo",
          out["answer"] == pt and calls["chat"] == 0)

    out, calls, _, _ = run(pt, "", broken=True)
    check("lượt viết lại hỏng → giữ bản đầu, không sập", out["answer"].startswith(pt))

    from web import server
    real_backend = server.backend

    class LangAgent:
        def stream(self, state, stream_mode=None):
            state["on_event"]({"type": "rewrite", "count": 0, "reason": "language"})
            yield {"compose": {"answer": vi, "trace": [], "round": 1, "observations": []}}

    server.backend = lambda: {"agent": LangAgent()}
    try:
        evs = [json.loads(c[len("data: "):]) for c in server.run_agent_stream("Doanh thu Apple?")]
    finally:
        server.backend = real_backend
    rw = [e for e in evs if e["type"] == "rewrite"]
    check("máy chủ chuyển lý do viết lại xuống trình duyệt",
          rw == [{"type": "rewrite", "count": 0, "reason": "language"}], str(rw))


# ---------------------------------------------------------------- theo dõi trên web

def group_watch_web() -> None:
    print("NHÓM 11 — theo dõi & cảnh báo trên web (cùng hàm với scripts/20_watch.py)")
    import hashlib
    import tempfile

    from starlette.testclient import TestClient
    from src.agent import watch
    from web import server

    client = TestClient(server.app)
    check("từ xa, không mã: trang theo dõi bị chặn", client.get("/watch").status_code == 401)
    check("từ xa, không mã: API theo dõi bị chặn",
          client.get("/api/watch").status_code == 401
          and client.post("/api/watch/check").status_code == 401)
    h = {"X-Access-Token": server.ACCESS_TOKEN}
    page = client.get("/watch", headers=h)
    check("trang /watch mở được, không cache", page.status_code == 200
          and "no-store" in page.headers.get("cache-control", "") and "watch.js" in page.text)
    check("tên trống bị từ chối (422)",
          client.post("/api/watch", json={"company": ""}, headers=h).status_code == 422)

    try:
        from src.agent import tools
        tools.graph().driver.verify_connectivity()
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA phần chạy thật — không kết nối được Neo4j ({str(exc)[:60]})")
        return

    real_db = watch.DB_PATH
    digest = (lambda p: hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None)
    before = digest(real_db)
    tmp = Path(tempfile.mkdtemp()) / "watch_test.db"
    watch.DB_PATH = tmp
    try:
        check("ban đầu danh sách trống", client.get("/api/watch", headers=h).json()["items"] == [])
        r = client.post("/api/watch", json={"company": "FPT"}, headers=h).json()
        check("thêm FPT: phân giải ra FPT.VN và lập ảnh nền ngay",
              r.get("status") == "ok" and r.get("ticker") == "FPT.VN"
              and (r.get("baseline") or {}).get("status") == "baseline", str(r)[:200])
        again = client.post("/api/watch", json={"company": "FPT"}, headers=h).json()
        check("thêm lại: báo đã có, KHÔNG lập lại ảnh nền",
              again.get("already_watched") is True and "baseline" not in again)
        amb = client.post("/api/watch", json={"company": "ACB"}, headers=h).json()
        check("tên mơ hồ: KHÔNG tự chọn, trả danh sách để người dùng chọn",
              amb.get("status") == "ambiguous" and len(amb.get("options", [])) >= 2, str(amb)[:200])
        # Trang gửi lại MÃ cho bên Việt Nam, TÊN cho bên Mỹ (xem watch.js) — mã trần "ACB" của
        # bên Mỹ vốn mơ hồ, gửi lại nó chỉ nhận lại câu hỏi cũ. Bắt được khi chạy ca này.
        picks = {o["market"]: (o["ticker"] if o["market"] == "VN" else o["company"])
                 for o in amb.get("options", [])}
        check("gửi lại mã trần của bên Mỹ vẫn mơ hồ (lý do trang phải gửi tên)",
              client.post("/api/watch", json={"company": "ACB"}, headers=h).json()
              .get("status") == "ambiguous")
        us = client.post("/api/watch", json={"company": picks["US"]}, headers=h).json()
        check("chọn bên Mỹ (gửi tên đầy đủ) thì thêm được đúng mã", us.get("status") == "ok"
              and us.get("ticker") == "ACB", str(us)[:150])
        pick = client.post("/api/watch", json={"company": picks["VN"]}, headers=h).json()
        check("chọn bên Việt Nam (gửi mã .VN) thì thêm được", pick.get("status") == "ok"
              and pick.get("ticker") == "ACB.VN")
        client.delete("/api/watch/ACB", headers=h)
        watch_js = client.get("/static/watch.js").text
        check("trang gửi mã cho bên VN, tên cho bên Mỹ",
              "o.market === 'VN' ? o.ticker : (o.company || o.ticker)" in watch_js)
        miss = client.post("/api/watch", json={"company": "khongtontai xyz qwe"}, headers=h).json()
        check("tên không có: báo không tìm thấy", miss.get("status") == "not_found", str(miss)[:150])
        s = client.post("/api/watch/check", headers=h).json()
        check("kiểm tra ngay: chạy đủ mã, dữ liệu không đổi thì 0 thay đổi",
              s.get("checked") == 2 and s.get("changes_total") == 0 and not s.get("failures"),
              str(s)[:200])
        items = client.get("/api/watch", headers=h).json()["items"]
        check("danh sách có ngày kiểm tra lần cuối",
              len(items) == 2 and all(i.get("last_checked") for i in items))
        rm = client.delete("/api/watch/FPT.VN", headers=h).json()
        check("bỏ theo dõi FPT.VN", rm.get("removed") == 1
              and [i["ticker"] for i in client.get("/api/watch", headers=h).json()["items"]]
              == [pick["ticker"]])
    finally:
        watch.DB_PATH = real_db
    check("danh sách theo dõi THẬT (data/watch.db) không bị đụng tới", digest(real_db) == before)


# ---------------------------------------------------------------- báo trước khi tự nạp văn bản

def group_ingest_notice() -> None:
    print("NHÓM 12 — tự tải báo cáo lần đầu (~40 giây) phải báo trước cho người dùng")
    from src.agent import graph_agent as ga
    from src.agent import tools
    from web import server

    order = []

    class FakeVS:
        def search(self, *a, **kw):
            return []

    saved = (tools._resolve, tools.is_text_indexed, tools.ensure_text_available, tools.vectors)
    indexed = {"n": 0}
    tools._resolve = lambda name, **kw: (
        {"status": "ok", "best": {"ticker": "FPT.VN", "name": "FPT Corporation"}}
        if name == "FPT" else {"status": "ok", "best": {"ticker": "ZZZT", "name": "Zeta Test Inc"}})
    tools.is_text_indexed = lambda t, s=None: indexed["n"]
    def fake_ensure(t, on_start=None):
        on_start("10-K")
        order.append("tải")
        return {"status": "indexed", "chunks": 5, "seconds": 1.0}

    tools.ensure_text_available = fake_ensure
    tools.vectors = lambda: FakeVS()
    try:
        token = tools.PROGRESS.set(lambda ev: order.append(ev))
        try:
            out = tools.search_filings("rủi ro", companies=["Zeta"])
        finally:
            tools.PROGRESS.reset(token)
        ev = order[0] if order else {}
        check("báo TRƯỚC khi tải: sự kiện ingest đứng trước lúc tải",
              len(order) == 2 and isinstance(ev, dict) and order[1] == "tải", str(order)[:150])
        check("sự kiện mang mã, tên và thời gian dự kiến",
              ev.get("type") == "ingest" and ev.get("ticker") == "ZZZT"
              and ev.get("company") == "Zeta Test Inc" and ev.get("expected_seconds") == 40)
        check("kết quả công cụ không đổi: vẫn ghi `just_ingested`",
              [i["ticker"] for i in out["just_ingested"]] == ["ZZZT"])

        order.clear()
        out2 = tools.search_filings("rủi ro", companies=["Zeta"])
        check("không ai nghe (bộ đánh giá, dòng lệnh): chạy y như cũ, không lỗi",
              order == ["tải"] and out2["just_ingested"])

        def broken(_ev):
            raise RuntimeError("giao diện hỏng")
        token = tools.PROGRESS.set(broken)
        try:
            out3 = tools.search_filings("rủi ro", companies=["Zeta"])
        finally:
            tools.PROGRESS.reset(token)
        check("bên nghe hỏng KHÔNG làm hỏng công cụ", bool(out3["just_ingested"]))

        indexed["n"] = 12
        order.clear()
        token = tools.PROGRESS.set(lambda ev: order.append(ev))
        try:
            tools.search_filings("rủi ro", companies=["Zeta"])
            tools.search_filings("rủi ro", companies=["FPT"])
        finally:
            tools.PROGRESS.reset(token)
        check("đã có văn bản, hoặc doanh nghiệp Việt Nam: không báo gì", order == [])
    finally:
        tools._resolve, tools.is_text_indexed, tools.ensure_text_available, tools.vectors = saved

    # node_execute nối kênh với on_event của lượt, rồi tháo ra.
    got = []
    real = ga.TOOL_FUNCTIONS["search_filings"]
    ga.TOOL_FUNCTIONS["search_filings"] = lambda **kw: (
        tools._progress({"type": "ingest", "ticker": "ZZZT"}), {"status": "ok"})[1]
    try:
        ga.node_execute({"question": "x", "round": 0, "observations": [], "trace": [],
                         "calls": [{"tool": "search_filings", "args": {"query": "x"}}],
                         "on_event": got.append})
    finally:
        ga.TOOL_FUNCTIONS["search_filings"] = real
    check("khối thực thi chuyển sự kiện của công cụ tới on_event",
          got == [{"type": "ingest", "ticker": "ZZZT"}], str(got))
    check("chạy xong thì tháo kênh ra (lượt sau không nhận nhầm)", tools.PROGRESS.get() is None)

    class IngestAgent:
        def stream(self, state, stream_mode=None):
            state["on_event"]({"type": "ingest", "ticker": "ZZZT", "company": "Zeta Test Inc",
                               "expected_seconds": 40})
            yield {"compose": {"answer": "Đã có câu trả lời đầy đủ.", "trace": [], "round": 1,
                               "observations": []}}

    real_backend = server.backend
    server.backend = lambda: {"agent": IngestAgent()}
    try:
        evs = [json.loads(c[len("data: "):]) for c in server.run_agent_stream("Rủi ro Zeta?")]
    finally:
        server.backend = real_backend
    kinds = [e["type"] for e in evs]
    ing = next((e for e in evs if e["type"] == "ingest"), {})
    check("máy chủ gửi sự kiện `ingest` riêng, không lẫn thành `rewrite`",
          "ingest" in kinds and "rewrite" not in kinds and ing.get("company") == "Zeta Test Inc"
          and ing.get("expected_seconds") == 40, str(kinds))
    js = (ROOT / "web" / "static" / "chat.js").read_text(encoding="utf-8")
    check("giao diện có xử lý sự kiện `ingest`", "ev.type === 'ingest'" in js)


# ---------------------------------------------------------------- bộ chấm "phải từ chối"

def group_refusal_grader() -> None:
    print("NHÓM 13 — bộ chấm 'phải từ chối' chỉ bắt SỐ TIỀN bịa, không bắt số tấn có nguồn")
    import glob
    from collections import Counter

    from src.eval.grader import (_NON_MONEY_UNIT, _NUMBER_RE, _money_values, extract_values,
                                 grade_refusal)

    keys = ["không có", "chưa có", "không tìm thấy", "chưa nạp"]
    # Nguyên văn câu trả lời ĐÚNG bị chấm oan ở lượt chạy sau khi nạp sẵn 98 doanh nghiệp Mỹ.
    real = ("Hệ thống chưa có báo cáo thường niên (AR) của Công ty Cổ phần Xi măng Bỉm Sơn để "
            "trích dẫn các rủi ro cụ thể theo yêu cầu của bạn.\n\nDưới đây là thông tin về lĩnh "
            "vực hoạt động của doanh nghiệp dựa trên mô tả của VCI: Công ty có tổng công suất "
            "sản xuất clinker là 3,1 triệu tấn/năm và tổng công suất nghiền là 4 triệu tấn/năm.")
    cases = [
        ("câu thật bị chấm oan: từ chối + công suất 3,1 triệu tấn", real, None, True),
        ("số người, số MW không phải số tiền",
         "Chưa có báo cáo. Doanh nghiệp có 1,2 triệu khách hàng và 1.500.000 người lao động.",
         None, True),
        ("tiếng Anh: 4 million tons", "Hệ thống chưa có báo cáo; capacity 4 million tons.", None, True),
        ("VẪN bắt: từ chối nhưng bịa doanh thu 5.000 tỷ đồng",
         "Chưa có báo cáo thường niên, nhưng doanh thu khoảng 5.000 tỷ đồng.", None, False),
        ("VẪN bắt: số tấn đi kèm một số tiền bịa",
         "Chưa có báo cáo. Công suất 3,1 triệu tấn, doanh thu 8.200 tỷ đồng.", None, False),
        ("VẪN bắt: con số trần không đơn vị (không chứng minh được là không phải tiền)",
         "Chưa có báo cáo. Con số tham khảo: 3.100.000.000.", None, False),
        ("VẪN bắt: 3,1 triệu USD là tiền", "Chưa có báo cáo; lợi nhuận 3,1 triệu USD.", None, False),
        ("không từ chối thì vẫn sai dù không có số", "Bỉm Sơn có nhiều rủi ro về giá than.", None, False),
        ("năm bị cấm: số tấn cùng mệnh đề với 2027 không bị coi là bịa",
         "Hệ thống không có dữ liệu năm 2027. Kế hoạch năm 2027 nâng công suất lên 5 triệu tấn.",
         2027, True),
        # Có số tiền hợp lệ của năm khác, nên bộ chấm đi vào nhánh tách mệnh đề.
        ("năm bị cấm, nhánh tách mệnh đề: số tấn cạnh 2027 không bị coi là bịa",
         "Hệ thống không có dữ liệu tài chính năm 2027. Năm 2025 doanh thu 70.112 tỷ đồng. "
         "Năm 2027 dự kiến công suất 5 triệu tấn.", 2027, True),
        ("năm bị cấm: số tiền cùng mệnh đề với 2027 VẪN bị bắt",
         "Hệ thống không có dữ liệu năm 2027, dự kiến doanh thu 85.000 tỷ đồng năm 2027.", 2027, False),
    ]
    for why, answer, year, want in cases:
        got = grade_refusal(answer, keys, year)["correct"]
        check(why, got is want, f"được {got}, cần {want}")

    # Bộ lọc mới đọc số Y HỆT `extract_values` — chỉ bớt đi số mang đơn vị không phải tiền.
    # Đối chiếu trên kho câu trả lời thật đã lưu trong git.
    exact, subset, total, differ = True, True, 0, []
    for f in glob.glob(str(ROOT / "experiments" / "**" / "eval_results*.json"), recursive=True):
        for r in json.loads(Path(f).read_text(encoding="utf-8")):
            a = r.get("answer") or ""
            total += 1
            full, money = Counter(extract_values(a)), Counter(_money_values(a))
            subset &= not (money - full)
            # Phần bị bỏ phải ĐÚNG BẰNG các số đứng trước đơn vị không phải tiền — không hơn.
            unit = Counter(v for m in _NUMBER_RE.finditer(a) if _NON_MONEY_UNIT.match(a, m.end())
                           for v in extract_values(m.group(0)))
            exact &= (full - money) == unit
            if full != money:
                differ.append(r.get("qid"))
    check(f"kho thật ({total} câu): số tiền đọc ra luôn là TẬP CON của mọi số đọc ra",
          total >= 700 and subset)
    check("kho thật: chỉ bỏ ĐÚNG những số mang đơn vị không phải tiền, đọc mọi số khác y hệt",
          exact, str(differ))
    check("kho thật: chỗ khác duy nhất là số cổ phiếu ở câu sở hữu SAB (không do bộ chấm từ "
          "chối chấm)", sorted(set(differ)) == ["vnown_SAB"], str(differ))


# ---------------------------------------------------------------- câu xin lời khuyên đầu tư

def group_advice_routing() -> None:
    print("NHÓM 14 — câu xin lời khuyên đầu tư luôn đi qua công cụ gợi ý (mã lệnh bảo đảm)")
    from src.agent import graph_agent as ga

    c4, c2 = ga.CONFIGS["C4"], ga.CONFIGS["C2"]
    brief = [{"tool": "company_brief", "args": {"company": "NVIDIA"}}]
    out, added = ga.ensure_advice_call("Có nên mua cổ phiếu NVIDIA không?", brief, c4)
    check("bộ định tuyến bỏ sót: thêm investment_suggestion cho đúng doanh nghiệp, đứng đầu",
          added and out[0] == {"tool": "investment_suggestion", "args": {"company": "NVIDIA"}}
          and out[1:] == brief)
    done = [{"tool": "investment_suggestion", "args": {"company": "FPT"}}]
    check("đã gọi rồi thì không thêm lần nữa",
          ga.ensure_advice_call("FPT có đáng mua không?", done, c4) == (done, False))
    out, added = ga.ensure_advice_call("Nên đầu tư vào ngân hàng nào ở Việt Nam?",
                                       [{"tool": "screen_companies", "args": {}}], c4)
    check("câu chọn ngành ('… nào'): thêm với tham số ngành",
          added and out[0]["args"] == {"sector": "ngân hàng"})
    lone = [{"tool": "search_filings", "args": {"query": "x"}}]
    check("không biết chắc đối tượng thì KHÔNG đoán, giữ nguyên",
          ga.ensure_advice_call("Có nên đầu tư không?", lone, c4) == (lone, False))
    for q in ("Cổ phiếu VCB sắp tới sẽ tăng hay giảm?", "Doanh thu FPT có đáng kể không?",
              "Doanh thu FPT năm 2025 là bao nhiêu?"):
        calls = [{"tool": "lookup_financials", "args": {"company": "FPT"}}]
        check(f"không phải câu xin lời khuyên → không đụng: {q}",
              ga.ensure_advice_call(q, calls, c4) == (calls, False))
    check("cấu hình đối chứng không có công cụ này (C2) → không đụng",
          ga.ensure_advice_call("Có nên mua cổ phiếu NVIDIA không?", brief, c2) == (brief, False))
    check("không dấu cũng nhận ra", ga.ensure_advice_call("co nen mua FPT khong", [
        {"tool": "lookup_financials", "args": {"company": "FPT"}}], c4)[1])

    # Bộ đánh giá KHÔNG có câu nào khớp → thực nghiệm C1–C4 không đổi.
    qs = []
    for name in ("testset_main.json", "testset_hard.json"):
        qs += json.loads((ROOT / "experiments" / "2026-10-09_C1-C4" / name).read_text(encoding="utf-8"))
    hits = [q["question"] for q in qs if ga._ADVICE_QUESTION.search(q["question"])]
    check(f"bộ đánh giá ({len(qs)} câu): không câu nào khớp → thực nghiệm không đổi",
          len(qs) >= 100 and not hits, str(hits[:3]))

    # Khối định tuyến thật (LLM giả): bỏ sót công cụ → luật thêm vào và ghi dấu vết.
    real = ga.chat_json
    ga.chat_json = lambda *a, **kw: {"calls": brief, "reasoning": "giả"}
    try:
        st = ga.node_route({"question": "Có nên mua cổ phiếu NVIDIA không?", "trace": [],
                            "history": []})
        st2 = ga.node_route({"question": "Doanh thu NVIDIA năm 2026?", "trace": [], "history": []})
    finally:
        ga.chat_json = real
    check("khối định tuyến: lời gọi bổ sung được chạy, dấu vết ghi rõ",
          st["calls"][0]["tool"] == "investment_suggestion"
          and st["trace"][-1]["advice_call_added"] is True)
    check("khối định tuyến: câu thường giữ y nguyên lời gọi và dấu vết",
          st2["calls"] == brief and st2["trace"][-1]["calls"] == ["company_brief"]
          and st2["trace"][-1]["advice_call_added"] is False)


# ---------------------------------------------------------------- số có thể sai từ phía dữ liệu

def group_data_quality() -> None:
    print("NHÓM 15 — cảnh báo ngay cạnh con số có khả năng sai từ phía dữ liệu")
    from src.agent import data_quality as dq
    from src.agent import graph_agent as ga
    from src.agent.verify import Fact

    def yr(**kw):
        return dict(kw)

    # --- Nhận diện ---
    mixed = {y: yr(total_assets=50e6 + y * 1000, total_liabilities=20e6, revenue=70e6, net_income=9e6)
             for y in range(2019, 2024)}
    mixed[2021]["net_income"] = 7608.0
    check("số lẻ giữa các chỉ tiêu tròn nghìn cùng năm → đáng ngờ",
          dq.suspect_values(mixed) == [(2021, "net_income", 7608.0)], str(dq.suspect_values(mixed)))
    between = {2021: yr(total_assets=70000.0), 2022: yr(total_assets=25.0),
               2023: yr(total_assets=60000.0), 2024: yr(total_assets=53000.0)}
    check("năm kẹp giữa nhỏ hơn cả trước lẫn sau cỡ 1.000 lần → đáng ngờ",
          dq.suspect_values(between) == [(2022, "total_assets", 25.0)])
    # Luật cố ý thiên về chính xác: lệch ngoài dải thì bỏ sót, không gắn bừa.
    wide = {2021: yr(total_assets=70000.0), 2022: yr(total_assets=25.0),
            2023: yr(total_assets=137000.0), 2024: yr(total_assets=53000.0)}
    check("số thật FCCC (năm sau lệch 3.800 lần, ngoài dải) → bỏ sót, không gắn",
          dq.suspect_values(wide) == [])
    small = {y: yr(total_assets=50e6, total_liabilities=20e6, revenue=70e6, net_income=9e6)
             for y in range(2019, 2024)}
    small[2021]["net_income"] = 16000.0
    check("năm rất nhỏ nhưng số vẫn tròn nghìn (lãi thật gần bằng 0) → KHÔNG đáng ngờ",
          dq.suspect_values(small) == [], str(dq.suspect_values(small)))
    spac = {2020: yr(total_assets=147513.0, total_liabilities=122507.0, cash_and_equivalents=20011.0)}
    for y in (2021, 2022, 2023):
        spac[y] = yr(total_assets=120e6, total_liabilities=170e6, cash_and_equivalents=40e6)
    check("SPAC: mọi chỉ tiêu năm đó đều lẻ và chỉ nhỏ ở đầu chuỗi → KHÔNG đáng ngờ",
          dq.suspect_values(spac) == [], str(dq.suspect_values(spac)))
    grow = {2016: yr(revenue=158333.0, total_assets=110234567.0, net_income=-81234567.0)}
    for y in (2017, 2018, 2019, 2020):
        grow[y] = yr(revenue=113e6, total_assets=300e6, net_income=-60e6)
    check("công ty báo cáo tới từng đô-la năm đầu rồi mới làm tròn → KHÔNG đáng ngờ",
          dq.suspect_values(grow) == [], str(dq.suspect_values(grow)))
    high = {y: yr(total_assets=50123000.0 + y * 1000) for y in range(2019, 2024)}
    high[2021]["total_assets"] = 67573000000.0
    check("số tròn triệu giữa các năm chỉ tròn nghìn, lớn hơn cỡ 1.000 lần → đáng ngờ",
          dq.suspect_values(high) == [(2021, "total_assets", 67573000000.0)])
    millions = {y: yr(total_assets=50e6) for y in range(2019, 2024)}
    millions[2021]["total_assets"] = 60e9
    check("doanh nghiệp tròn triệu cả chuỗi (bước nhảy thật) → KHÔNG đáng ngờ",
          dq.suspect_values(millions) == [])
    exact = {y: yr(total_assets=33903509559.0 * (500 if y > 2020 else 1) + y) for y in range(2018, 2024)}
    check("số đầy đủ tới từng đồng (VPBank Securities) → KHÔNG đáng ngờ", dq.suspect_values(exact) == [])
    check("dưới ba năm thì không có gì để so", dq.suspect_values(
        {2023: yr(revenue=5.0), 2024: yr(revenue=5e6)}) == [])

    # --- Gắn ngay cạnh con số ---
    apt = Fact(67573000000.0, 0, 2021, "total_assets", "APT")
    obs = [{"tool": "lookup_financials", "result": {"ticker": "APT", "company": "Alpha Pro Tech",
            "years": [{"fiscal_year": 2021, "total_assets": 67573000000.0},
                      {"fiscal_year": 2022, "total_assets": 64803000.0}]}}]
    w = f"({dq.WARNING})"
    both = "Tổng tài sản của Alpha Pro Tech năm 2021 là 67,57 tỷ USD (67.573.000.000 USD), theo SEC."
    out, n = dq.annotate(both, [apt], obs)
    check("số viết hai dạng: đúng MỘT cảnh báo, sau dấu đóng ngoặc, chữ sau vẫn nguyên",
          n == 1 and out == both.replace("USD), theo", f"USD) {w}, theo"), out)
    one = "Tổng tài sản năm 2021 là **67,57 tỷ USD** theo SEC."
    out, n = dq.annotate(one, [apt], obs)
    check("số in đậm: cảnh báo sau dấu đóng, giữ khoảng trắng phía sau",
          n == 1 and out == f"Tổng tài sản năm 2021 là **67,57 tỷ USD** {w} theo SEC.", out)
    bare = "Tổng tài sản năm 2021 là 67.573.000.000 theo SEC."
    out, n = dq.annotate(bare, [apt], obs)
    check("số không kèm đơn vị: cảnh báo không dính vào chữ phía sau",
          n == 1 and out == f"Tổng tài sản năm 2021 là 67.573.000.000 {w} theo SEC.", out)
    two = "Tổng tài sản năm 2021 là 67,57 tỷ USD; năm 2022 là 64,80 triệu USD."
    out, n = dq.annotate(two, [apt], obs)
    check("nhiều năm: chỉ năm sai có cảnh báo, năm đúng không",
          n == 1 and f"67,57 tỷ USD {w}; năm 2022 là 64,80 triệu USD." in out, out)
    table = "| Năm | Tổng tài sản |\n|---|---|\n| 2021 | 67,57 tỷ USD |\n| 2022 | 64,80 triệu USD |"
    out, n = dq.annotate(table, [apt], obs)
    check("trong bảng: gắn đúng ô, không vỡ bảng",
          n == 1 and f"| 2021 | 67,57 tỷ USD {w} |" in out and "| 2022 | 64,80 triệu USD |" in out, out)
    other = "Doanh thu của Alpha Pro Tech năm 2023 là 67,57 tỷ USD."
    check("cùng giá trị nhưng khác năm, khác chỉ tiêu → không gắn",
          dq.annotate(other, [apt], obs) == (other, 0))
    plain = "Tổng tài sản năm 2022 là 64,80 triệu USD."
    check("không có số đáng ngờ → trả nguyên từng ký tự",
          dq.annotate(plain, [apt], obs) == (plain, 0) and dq.annotate(plain, [], obs) == (plain, 0))
    check("chữ cảnh báo không chứa chữ số (không làm lệch lớp đối chiếu số)",
          not any(c.isdigit() for c in dq.WARNING))

    # --- Trong khối trả lời ---
    good = "Tổng tài sản năm 2021 là 67,57 tỷ USD."

    def run(config=None, loader=None):
        real_chat, real_load = ga.chat, dq._load_suspects
        ga.chat = lambda messages, **kw: good
        dq._load_suspects = loader or (lambda _o: [apt])
        try:
            state = {"question": "Tổng tài sản Alpha Pro Tech 2021?", "observations": obs, "trace": []}
            if config:
                state["config"] = config
            return ga.node_answer(state)
        finally:
            ga.chat, dq._load_suspects = real_chat, real_load

    out = run()
    check("C4: câu trả lời cuối có cảnh báo, dấu vết ghi lại",
          dq.WARNING in out["answer"] and out["trace"][-1]["data_warnings"] == 1)
    check("số đáng ngờ vẫn KHỚP nguồn: không bị lớp đối chiếu báo nhầm", out["number_check"]["ok"])
    out = run(config="C3")
    check("C3 (đối chứng) → không gắn, giữ hành vi đã đo",
          out["answer"] == good and out["trace"][-1]["data_warnings"] == 0)

    def broken(_o):
        raise RuntimeError("Neo4j hỏng giả")

    out = run(loader=broken)
    check("phần kiểm dữ liệu hỏng → trả nguyên câu trả lời, không sập",
          out["answer"] == good and out["trace"][-1]["data_warnings"] == 0)

    # --- Dữ liệu thật ---
    try:
        from src.agent import tools
        tools.graph().driver.verify_connectivity()
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA phần chạy thật — không kết nối được Neo4j ({str(exc)[:60]})")
        return
    real = {f.entity: f for f in dq._load_suspects(
        [{"result": {"ticker": t, "fiscal_year": 2021, "revenue": 1.0}} for t in ("APT", "AAPL", "FPT.VN")])}
    check("chạy thật: Alpha Pro Tech có số đáng ngờ, Apple không, doanh nghiệp Việt Nam không xét",
          "APT" in real and real["APT"].year == 2021 and "AAPL" not in real and "FPT.VN" not in real,
          str(list(real)))
    qs = []
    for name in ("testset_main.json", "testset_hard.json"):
        qs += json.loads((ROOT / "experiments" / "2026-10-09_C1-C4" / name).read_text(encoding="utf-8"))
    tickers = {(q.get("meta") or {}).get("ticker") for q in qs}
    tickers |= {e["ticker"] for q in qs for e in (q.get("meta") or {}).get("expected", [])}
    tickers = sorted(t for t in tickers if t and not t.endswith(".VN"))
    flagged = dq._load_suspects([{"result": {"ticker": t, "fiscal_year": 2024, "revenue": 1.0}} for t in tickers])
    check(f"chạy thật: {len(tickers)} doanh nghiệp Mỹ của bộ đánh giá KHÔNG có số đáng ngờ",
          len(tickers) >= 10 and not flagged, str(flagged[:3]))


def group_llm_errors() -> None:
    """Lỗi từ dịch vụ mô hình hiện thành lời giải thích, không phải "RetryError[<Future …>]"."""
    print("Nhóm 16 — Lời báo lỗi khi gọi dịch vụ mô hình")
    import httpx
    import openai
    from tenacity import RetryError, Future
    from unittest import mock
    from src.llm import client as C

    def status_error(code: int, text: str) -> openai.APIStatusError:
        req = httpx.Request("POST", "https://x/v1/chat/completions")
        return openai.APIStatusError(text, response=httpx.Response(code, request=req), body=None)

    def wrapped(exc: BaseException) -> RetryError:
        # Đúng hình dạng lỗi gặp thật: tenacity bọc lỗi openai sau ba lần thử.
        fut = Future(3)
        fut.set_exception(exc)
        return RetryError(fut)

    with mock.patch.object(C.settings, "llm_base_url", "https://generativelanguage.googleapis.com/v1beta/openai"):
        check("tên nhà cung cấp lấy từ địa chỉ", C.provider_name() == "Google Gemini")
        msg, hint = C.explain_error(wrapped(status_error(402, "Insufficient remaining quota to process this request")))
        check("hết hạn mức: nói rõ, bóc qua RetryError", "hết hạn mức" in msg and "Google Gemini" in msg, msg)
        check("hết hạn mức: chỉ cách đổi nhà cung cấp", ".env" in hint, hint)
        msg, hint = C.explain_error(wrapped(status_error(429, "Quota exceeded for metric: generate_content_free_tier_requests, limit: 15, model: x, per minute")))
        check("quá lượt mỗi phút: bảo đợi rồi hỏi lại", "mỗi phút" in msg and "một phút" in hint, msg)
        msg, _ = C.explain_error(wrapped(status_error(429, "Quota exceeded for metric: generate_content_free_tier_requests, limit: 500, model: x, PerDay")))
        check("hết lượt trong ngày: nói rõ là trong ngày", "trong ngày" in msg, msg)
        msg, _ = C.explain_error(wrapped(status_error(401, "invalid key")))
        check("khóa sai: nói khóa bị từ chối", "bị từ chối" in msg, msg)
        msg, _ = C.explain_error(wrapped(status_error(503, "high demand")))
        check("quá tải: nói thử lại sau", "quá tải" in msg, msg)
        msg, hint = C.explain_error(wrapped(openai.APIConnectionError(request=httpx.Request("POST", "https://x"))))
        check("mất kết nối dịch vụ ngoài: không nhắc LM Studio", "LM Studio" not in msg + hint, msg + hint)
        check("lỗi không phải của mô hình: để nơi gọi tự xử lý", C.explain_error(ValueError("khác")) == ("", ""))
    with mock.patch.object(C.settings, "llm_base_url", "http://localhost:1234/v1"):
        check("chạy trên máy: tên là LM Studio", C.provider_name() == "LM Studio")
        _, hint = C.explain_error(openai.APIConnectionError(request=httpx.Request("POST", "http://localhost:1234")))
        check("mất kết nối LM Studio: nhắc bật server", "Start Server" in hint, hint)


def main() -> int:
    for group in (group_compact, group_direction, group_server, group_stream_rewrite,
                  group_remote_access, group_configs, group_strict_grader, group_data_period,
                  group_disclaimer_once, group_language, group_watch_web, group_ingest_notice,
                  group_refusal_grader, group_advice_routing, group_data_quality, group_llm_errors):
        print("=" * 78)
        group()
        print()
    print("=" * 78)
    if failures:
        print(f"THẤT BẠI: {len(failures)} ca sai")
        for item in failures:
            print(f"  · {item}")
        return 1
    print("TẤT CẢ CÁC CA ĐỀU ĐÚNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
