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

    real_gate = server._llm_gate
    server._llm_gate = NeverFree()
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
        server._llm_gate = real_gate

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


def main() -> int:
    for group in (group_compact, group_direction, group_server, group_stream_rewrite,
                  group_remote_access, group_configs, group_strict_grader):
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
