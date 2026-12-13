"""Agent định tuyến bằng LangGraph.

LANGGRAPH LÀ GÌ (giải thích cho người chưa dùng bao giờ)

Hãy hình dung một sơ đồ khối. Mỗi KHỐI (node) là một hàm Python nhận vào một cuốn sổ
tay chung (state) và ghi thêm vào đó. Mỗi MŨI TÊN (edge) quyết định đi tiếp sang khối
nào. LangGraph lo việc chạy đúng thứ tự và truyền cuốn sổ đi.

Khác biệt so với một chuỗi hàm gọi nối tiếp là ở MŨI TÊN CÓ ĐIỀU KIỆN: khối "suy xét"
được phép quyết định quay lại khối "thực thi" để lấy thêm dữ liệu. Vòng lặp đó chính
là thứ biến một pipeline thành một agent.

SƠ ĐỒ CỦA HỆ NÀY

        [định tuyến] --> [thực thi công cụ] --> [suy xét]
                              ▲                    │
                              └──── thiếu dữ liệu ─┤
                                                   ▼
                                              [trả lời]

    định tuyến   LLM đọc câu hỏi, chọn công cụ nào cần gọi và điền tham số.
    thực thi     Mã Python thuần chạy các công cụ đó. Không có LLM ở đây.
    suy xét      LLM xem dữ liệu thu được đã đủ trả lời chưa. Chưa đủ thì quay lại.
    trả lời      LLM viết câu trả lời, bắt buộc dẫn nguồn.

BA NGUYÊN TẮC THIẾT KẾ

1. LLM CHỈ CHỌN, KHÔNG TỰ LẤY DỮ LIỆU. Mọi con số và trích dẫn đều do mã lệnh lấy về.
   LLM không bao giờ được phép "nhớ" doanh thu của một công ty.

2. GIỚI HẠN SỐ VÒNG LẶP. Tối đa 3 vòng thực thi. Model local mà thả tự do sẽ lặp vô
   hạn khi gặp câu hỏi nó không giải được, và người dùng ngồi chờ mãi không có gì.

3. THÀ NÓI KHÔNG BIẾT CÒN HƠN BỊA. Prompt trả lời yêu cầu nói rõ khi dữ liệu không đủ,
   và nói rõ phạm vi phủ (công ty này mới chỉ có số liệu, chưa có văn bản...).
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from config.settings import settings
from src.agent import tools
from src.agent.data_quality import warn_suspect_numbers
from src.agent.verify import check_answer, retry_instruction, warning_block
from src.obs import logs
from src.llm.client import chat, chat_json, chat_stream

# Chuyển sang src/agent/agent_prompts.py; nhập lại để `from src.agent.graph_agent import ...` cũ vẫn chạy.
from src.agent.agent_prompts import (  # noqa: F401
    TOOL_SPECS,
    ROUTER_SCHEMA,
    _menu,
    _TOOL_MENU,
    _FINANCIAL_TOOLS,
    _ROUTING_RULES,
    _router_prompt,
    ROUTER_PROMPT,
    REFLECT_SCHEMA,
    ANSWER_PROMPT,
    PLAIN_ANSWER_PROMPT,
)
# Chuyển sang src/agent/agent_context.py; nhập lại để `from src.agent.graph_agent import ...` cũ vẫn chạy.
from src.agent.agent_context import (  # noqa: F401
    _truncate,
    _KEEP_FIRST,
    _PROTECTED,
    _DROPPED,
    _size,
    _reorder,
    _containers,
    compact,
    _is_marker,
    HISTORY_TURNS,
    HISTORY_CHARS,
    recent_history,
    history_block,
    _routing_input,
)
# Chuyển sang src/agent/agent_guards.py; nhập lại để `from src.agent.graph_agent import ...` cũ vẫn chạy.
from src.agent.agent_guards import (  # noqa: F401
    _ADVICE_QUESTION,
    _PICK_ONE,
    _advice_target,
    ensure_advice_call,
    _DISCLAIMER_ECHO,
    _ECHO_LINE_CHARS,
    _ECHO_LEAD_IN,
    _VI_LETTERS,
    VIETNAMESE_MIN_RATIO,
    VIETNAMESE_MIN_WORDS,
    vietnamese_ratio,
    is_vietnamese,
    LANGUAGE_RETRY,
    _pop_lead_ins,
    strip_disclaimer_echo,
)


MAX_ROUNDS = 3

# Số ký tự dữ liệu công cụ tối đa đưa vào khối trả lời — xem `compact`.
ANSWER_PAYLOAD_CHARS = 9000

TOOL_FUNCTIONS = {
    "lookup_financials": tools.lookup_financials,
    "compare_financials": tools.compare_financials,
    "screen_companies": tools.screen_companies,
    "search_filings": tools.search_filings,
    "graph_neighbors": tools.graph_neighbors,
    "graph_path": tools.graph_path,
    "company_brief": tools.company_brief,
    "investment_suggestion": tools.investment_suggestion,
    "peer_benchmark": tools.peer_benchmark,
    "ownership_network": tools.ownership_network,
    "recent_changes": tools.recent_changes,
    "company_coverage": tools.company_coverage,
}


# ---------------------------------------------------------------- cấu hình đối chứng
#
# Bốn cấu hình cho thực nghiệm đối chứng (RQ1, RQ2) — xem docs/ke_hoach_2_tuan_dau.md:
#
#     C1  LLM thuần          không công cụ nào, mô hình trả lời bằng hiểu biết của nó
#     C2  RAG thuần          chỉ `search_filings` — không đồ thị, không tra số liệu
#     C2b RAG + số liệu      văn bản + tra số liệu có cấu trúc — KHÔNG công cụ đồ thị
#     C3  GraphRAG           đủ công cụ, lớp kiểm số CHỈ ĐO
#
# C2b sinh ra sau lần chạy đầu: C2 -> C3 tăng 37% -> 100%, nhưng bước nhảy đó đến chủ yếu
# từ tra số liệu XBRL/VCI chứ không phải từ đồ thị — C2 tra số Việt Nam chỉ đúng 7% vì số
# VCI không nằm trong văn bản nào. Không tách thì RQ1 ("đồ thị đóng góp bao nhiêu") đang đo
# lẫn hai thứ. Giờ C2 -> C2b là phần của số liệu có cấu trúc, C2b -> C3 là phần của đồ thị.
#
# Lời nhắc định tuyến của MỌI cấu hình dựng từ cùng một khuôn (`_router_prompt`), chỉ bỏ
# những luật nhắc tới công cụ không có — giữa hai cấu hình, thứ khác nhau duy nhất là tập
# công cụ.
#     C4  hệ đầy đủ          đủ công cụ, lớp kiểm số THỰC THI (viết lại + cảnh báo)
#
# ⚠️ MẶC ĐỊNH LÀ C4, VÀ C4 PHẢI GIỮ NGUYÊN TỪNG BYTE HÀNH VI CŨ. Nó dùng lại đúng các hằng
# số ROUTER_PROMPT / ROUTER_SCHEMA / _TOOL_MENU / REFLECT_SCHEMA / ANSWER_PROMPT ở trên —
# không dựng lại từ danh sách công cụ, vì dựng lại thì chỉ cần lệch một dấu cách là hệ đang
# chạy đổi hành vi mà không ai biết. Có ca kiểm thử khóa điều này.
#
# ⚠️ Ở C1–C3 lớp kiểm số VẪN CHẠY, chỉ không viết lại và không gắn cảnh báo. Kế hoạch ghi
# "C3 bỏ bước check_answer", nhưng chỉ số chính của RQ2 lại chính là "số con số không truy
# được nguồn" — tắt hẳn thì C3 không đo được nó, và so C3 với C4 mất đúng thứ cần so.
#
# ⚠️ C2 VẪN CÓ BỘ ĐỊNH TUYẾN, chỉ bị giới hạn ở `search_filings`. Nhúng thẳng câu hỏi tiếng
# Việt để tìm trong kho 10-K tiếng Anh thì C2 thua vì lệch ngôn ngữ chứ không phải vì thiếu
# đồ thị — một đối chứng dựng sẵn để thua, và hội đồng sẽ chỉ ra ngay.
# Công cụ đọc CẠNH của đồ thị tri thức / đồ thị sở hữu — thứ duy nhất C2b không có so với C3.
GRAPH_TOOLS = frozenset({"graph_neighbors", "graph_path", "ownership_network",
                         "company_brief", "peer_benchmark"})
CONFIGS: Dict[str, Dict[str, Any]] = {
    "C1": {"tools": (), "verify": "measure", "label": "LLM thuần — không công cụ"},
    "C2": {"tools": ("search_filings",), "verify": "measure",
           "label": "RAG thuần — chỉ tìm kiếm văn bản"},
    # Bỏ đúng những công cụ đọc CẠNH của đồ thị: duyệt / tìm đường / mạng lưới sở hữu, hồ
    # sơ tự động (có mục quan hệ và sở hữu), so sánh ngành (dùng cạnh COMPETES_WITH).
    "C2b": {"tools": tuple(t for t in TOOL_SPECS if t not in GRAPH_TOOLS), "verify": "measure",
            "label": "RAG + số liệu có cấu trúc — không đồ thị"},
    "C3": {"tools": tuple(TOOL_SPECS), "verify": "measure",
           "label": "GraphRAG — lớp kiểm số chỉ đo"},
    "C4": {"tools": tuple(TOOL_SPECS), "verify": "enforce", "label": "Hệ đầy đủ"},
}
DEFAULT_CONFIG = "C4"


def _cfg(state: Dict[str, Any]) -> Dict[str, Any]:
    return CONFIGS[state.get("config") or DEFAULT_CONFIG]


def _full_toolset(cfg: Dict[str, Any]) -> bool:
    return tuple(cfg["tools"]) == tuple(TOOL_SPECS)


def _restricted_schema(base: Dict[str, Any], tools: tuple) -> Dict[str, Any]:
    """Bản sao schema với `enum` công cụ thu về đúng tập được phép."""
    schema = json.loads(json.dumps(base))
    schema["properties"]["calls"]["items"]["properties"]["tool"]["enum"] = list(tools)
    return schema


def _router_prompt_for(cfg: Dict[str, Any]) -> str:
    """Lời nhắc định tuyến của một cấu hình. Đủ công cụ thì trả về ĐÚNG đối tượng
    ROUTER_PROMPT (có ca kiểm thử so trùng đối tượng); thiếu thì dựng từ cùng khuôn."""
    return ROUTER_PROMPT if _full_toolset(cfg) else _router_prompt(cfg["tools"])


# ---------------------------------------------------------------- trạng thái


class AgentState(TypedDict, total=False):
    question: str
    round: int
    calls: List[Dict[str, Any]]
    observations: List[Dict[str, Any]]
    answer: str
    trace: List[Dict[str, Any]]
    reflection: str
    # Kết quả đối chiếu số của câu trả lời cuối — xem src/agent/verify.py.
    # PHẢI khai báo ở đây: AgentState là TypedDict và LangGraph chỉ giữ những khóa có
    # trong khai báo, khóa lạ bị bỏ im lặng nên bên gọi luôn nhận về None.
    number_check: Dict[str, Any]
    # Hàm nhận từng mẩu chữ của câu trả lời, do phía web truyền vào. Không truyền thì
    # khối trả lời chạy y như cũ, không stream.
    on_token: Any
    # Hàm nhận sự kiện ngoài luồng chữ (hiện chỉ có "rewrite": bản đang hiện sắp được viết
    # lại vì có số chưa khớp nguồn). Khai ở đây vì LangGraph bỏ im lặng khóa lạ.
    on_event: Any
    # Các lượt trước trong cùng phiên: [{"role": "user"|"assistant", "content": ...}].
    # Rỗng thì agent chạy y hệt bản một-lượt cũ.
    history: List[Dict[str, str]]
    # Mã nối mọi dòng nhật ký của CÙNG một câu hỏi. Phải khai ở đây: AgentState là
    # TypedDict nên khóa không khai báo sẽ bị LangGraph bỏ im lặng, và mọi dòng log của
    # các khối bên trong sẽ mất trace_id mà không có dấu hiệu gì.
    trace_id: str
    # Cấu hình đối chứng C1–C4 (xem CONFIGS). Không có thì là C4. Phải khai ở đây vì cùng
    # lý do trên: khóa lạ bị bỏ im lặng, và mọi lượt chạy C1–C3 sẽ lặng lẽ thành C4.
    config: str


def node_route(state: AgentState) -> AgentState:
    """Khối 1 — LLM chọn công cụ."""
    started = time.time()
    cfg = _cfg(state)
    # C3/C4 dùng NGUYÊN VĂN lời nhắc và schema cũ — xem chú thích ở CONFIGS.
    full = _full_toolset(cfg)
    result = chat_json(
        [
            {"role": "system", "content": _router_prompt_for(cfg)},
            {"role": "user", "content": _routing_input(state)},
        ],
        json_schema=ROUTER_SCHEMA if full else _restricted_schema(ROUTER_SCHEMA, cfg["tools"]),
        model=settings.llm_reasoning_model,
        max_tokens=1024,
        # Định tuyến là việc chọn trong danh sách, đã bị JSON schema ràng buộc — không
        # hưởng lợi từ chain-of-thought. Đo thật: tắt suy nghĩ nhanh gấp 7,5 lần.
        reasoning_effort="none",
    )

    calls = (result or {}).get("calls") or []
    # Không chọn được gì thì mặc định tìm kiếm văn bản — đoán sai vẫn hơn không làm gì
    if not calls:
        calls = [{"tool": "search_filings", "args": {"query": state["question"]}}]
    calls, advice_added = ensure_advice_call(state["question"], calls, cfg)

    trace = state.get("trace", [])
    trace.append({
        "step": "định tuyến",
        "seconds": round(time.time() - started, 1),
        "reasoning": (result or {}).get("reasoning", ""),
        "calls": [c["tool"] for c in calls],
        "advice_call_added": advice_added,
    })
    return {**state, "calls": calls[:3], "trace": trace}


def node_execute(state: AgentState) -> AgentState:
    """Khối 2 — chạy công cụ. Hoàn toàn không có LLM ở đây.

    ⚠️ BỘ ĐẾM VÒNG PHẢI TĂNG Ở ĐÂY, không phải ở khối định tuyến.

    Bản đầu tiên tăng `round` trong node_route. Nhưng node_route chỉ chạy MỘT LẦN ở đầu,
    còn vòng lặp thật là execute -> reflect -> execute. Hậu quả: `round` luôn bằng 1, điều
    kiện dừng MAX_ROUNDS không bao giờ đúng, và agent lặp cho tới khi LangGraph tự ngắt ở
    giới hạn đệ quy 25 — trả về RỖNG sau hơn hai phút.

    Đo thật trên bộ đánh giá: 7/34 câu hỏi chết vì lỗi này, toàn bộ nhóm định tính.

    Bộ đếm phải nằm trên chính cạnh mà vòng lặp đi qua.
    """
    observations = state.get("observations", [])
    trace = state.get("trace", [])
    current_round = state.get("round", 0) + 1

    # Không gọi lại công cụ với đúng tham số đã dùng.
    #
    # Khối suy xét hay bảo "chưa đủ" rồi đề nghị gọi lại chính công cụ vừa chạy. Dữ liệu
    # không mới thêm gì, nhưng ngữ cảnh thì phình gấp đôi — và với model local, ngữ cảnh
    # phình ra là thứ đắt nhất. Đo thật trên một câu bắc cầu: 25.500 ký tự dữ liệu dồn
    # lại khiến riêng khối trả lời mất 137 giây, gần như toàn bộ là thời gian nạp prompt.
    already_run = {
        (o.get("tool"), json.dumps(o.get("args"), sort_keys=True, default=str))
        for o in observations
    }

    for call in state.get("calls", []):
        name = call.get("tool")
        args = call.get("args") or {}

        signature = (name, json.dumps(args, sort_keys=True, default=str))
        if signature in already_run:
            trace.append({"step": "thực thi", "tool": name, "args": args,
                          "seconds": 0.0, "status": "bỏ qua — đã gọi với tham số này"})
            continue
        already_run.add(signature)

        func = TOOL_FUNCTIONS.get(name)
        started = time.time()

        if func is None:
            observations.append({"tool": name, "error": "công cụ không tồn tại"})
            continue
        # Lớp chặn cuối của thực nghiệm đối chứng: schema đã giới hạn công cụ, nhưng một
        # công cụ ngoài cấu hình lọt vào đây (qua khối suy xét, qua phương án dự phòng) là
        # C2 lặng lẽ có đồ thị — và kết quả đối chứng sai mà không ai biết.
        if name not in _cfg(state)["tools"]:
            trace.append({"step": "thực thi", "tool": name, "args": args, "seconds": 0.0,
                          "status": "bỏ qua — công cụ không có trong cấu hình này"})
            continue

        # Kênh báo tiến độ của công cụ (vd. "đang tải báo cáo, khoảng 40 giây") tới giao
        # diện — xem `tools.PROGRESS`. Không có ai nghe thì để trống, công cụ không đổi gì.
        progress = tools.PROGRESS.set(state.get("on_event"))
        try:
            result = func(**args)
        except TypeError as exc:
            # LLM điền sai tên tham số — ghi lại để khối suy xét biết mà sửa
            result = {"status": "bad_arguments", "error": str(exc)[:200], "expected": TOOL_SPECS[name]["args"]}
        except Exception as exc:  # noqa: BLE001
            result = {"status": "error", "error": str(exc)[:200]}
        finally:
            tools.PROGRESS.reset(progress)

        observations.append({"tool": name, "args": args, "result": result})
        status = result.get("status") if isinstance(result, dict) else "ok"
        elapsed = time.time() - started
        trace.append({
            "step": "thực thi",
            "tool": name,
            "args": args,
            "seconds": round(elapsed, 1),
            "status": status,
        })
        # Ghi ra nhật ký ngay tại đây, không đợi tới cuối lượt. Agent có thể chạy nhiều
        # vòng và vòng sau có thể không bao giờ tới (lỗi, hết thời gian, người dùng đóng
        # tab) — mà chính những lần gọi công cụ trả về `ambiguous` hay `not_found` mới là
        # dấu vết đáng giá nhất khi đi tìm lỗi im lặng.
        logs.log_tool(name, args, str(status), elapsed,
                      trace_id=state.get("trace_id"),
                      extra={"round": current_round})

    return {**state, "observations": observations, "trace": trace, "round": current_round}


def _all_tools_succeeded(observations: List[Dict[str, Any]]) -> bool:
    """Mọi công cụ ở vòng vừa rồi đều trả về dữ liệu dùng được?"""
    if not observations:
        return False
    for obs in observations:
        result = obs.get("result")
        if not isinstance(result, dict):
            return False
        if result.get("status") not in ("ok", "already_indexed"):
            return False
    return True


def _company_not_in_universe(observations: List[Dict[str, Any]]) -> bool:
    """Mọi công cụ đều báo doanh nghiệp không có trong dữ liệu SEC?

    ⚠️ CÓ NHỮNG THẤT BẠI KHÔNG THỂ CỨU BẰNG CÁCH THỬ LẠI.

    Vòng lặp suy xét sinh ra để xử lý trường hợp "chọn nhầm công cụ, thử cái khác". Nhưng
    khi cái tên người dùng hỏi vốn KHÔNG nằm trong vũ trụ 6.255 doanh nghiệp SEC, thì
    không công cụ nào lấy được dữ liệu về nó — thử thêm bao nhiêu vòng cũng vậy.

    Đo thật trước khi có hàm này, với câu hỏi về "Acer" (niêm yết ở Đài Loan):
        định tuyến 5,5s -> tra số liệu not_found -> suy xét 9,2s -> kiểm tra độ phủ
        not_found -> tìm văn bản -> suy xét 105,7s -> tìm văn bản ...
    Hơn hai phút để cuối cùng vẫn phải nói "không có dữ liệu" — câu trả lời đã biết chắc
    ngay từ giây thứ sáu.

    Chỉ dừng khi TOÀN BỘ quan sát đều là thất bại phân giải. Nếu có bất kỳ công cụ nào
    lấy được dữ liệu thật, vòng lặp vẫn chạy bình thường.
    """
    if not observations:
        return False
    terminal = {"not_found", "company_not_found"}
    return all(
        isinstance(o.get("result"), dict) and o["result"].get("status") in terminal
        for o in observations
    )


def node_reflect(state: AgentState) -> AgentState:
    """Khối 3 — LLM xem dữ liệu đã đủ chưa.

    ⚠️ SUY XÉT PHẢI LÀ ĐƯỜNG NGOẠI LỆ, KHÔNG PHẢI ĐƯỜNG MẶC ĐỊNH.

    Bản đầu tiên cho mọi câu hỏi đi qua khối này. Đo thật: một câu tra số đơn giản, công
    cụ đã trả về `ok` ngay vòng đầu, vẫn tốn 11 giây để LLM kết luận "đủ rồi". Câu bắc
    cầu tốn 57 giây cho hai lần suy xét.

    Với model chạy local, mỗi lượt gọi LLM là 10-50 giây. Một lượt gọi chỉ để xác nhận
    điều đã hiển nhiên là lãng phí thuần túy — nhất là khi ngữ cảnh phải nạp lại từ đầu.

    Quy tắc mới: vòng đầu mà MỌI công cụ đều trả về `ok` thì bỏ qua suy xét, đi thẳng
    tới trả lời. Chỉ suy xét khi thực sự có vấn đề — công cụ lỗi, không tìm thấy dữ
    liệu, hoặc tham số sai. Đó đúng là lúc cần agent nghĩ lại.
    """
    if state.get("round", 0) >= MAX_ROUNDS:
        return {**state, "calls": [], "reflection": "đã đạt giới hạn số vòng"}

    # ⚠️ HẠ TẦNG CHẾT THÌ GỌI LẠI CŨNG CHẾT. Dừng ngay.
    #
    # Đo thật khi trỏ cấu hình sang cổng không tồn tại: agent gọi `lookup_financials`,
    # nhận `backend_unavailable`, rồi gọi lại đúng công cụ đó thêm hai lần nữa trước khi
    # chịu trả lời. Chỉ dẫn "đừng gọi lại" nằm trong kết quả công cụ không tới được khối
    # này, vì khối này quyết định TRƯỚC khi đọc chỉ dẫn đó.
    #
    # Mất thêm hai lượt gọi LLM cho một kết luận không thể khác được — và nếu sự cố xảy
    # ra lúc có nhiều người dùng thì mỗi câu hỏi đều nhân ba như vậy.
    if any((o.get("result") or {}).get("status") == "backend_unavailable"
           for o in state.get("observations", []) if isinstance(o, dict)):
        trace = state.get("trace", [])
        trace.append({
            "step": "suy xét", "seconds": 0.0, "sufficient": True,
            "missing": "cơ sở dữ liệu không truy cập được — gọi lại cũng vô ích",
            "next": [],
        })
        return {**state, "calls": [], "trace": trace}

    # Cái tên không có trong vũ trụ SEC -> mọi vòng lặp thêm đều vô ích. Dừng ngay và
    # để khối trả lời nói thật, thay vì đốt hơn hai phút rồi vẫn kết luận y như vậy.
    if _company_not_in_universe(state.get("observations", [])):
        trace = state.get("trace", [])
        trace.append({
            "step": "suy xét", "seconds": 0.0, "sufficient": True,
            "missing": "doanh nghiệp không có trong dữ liệu SEC — thử thêm công cụ cũng vô ích",
            "next": [],
        })
        return {**state, "calls": [], "trace": trace}

    if state.get("round", 0) == 1 and _all_tools_succeeded(state.get("observations", [])):
        trace = state.get("trace", [])
        trace.append({
            "step": "suy xét", "seconds": 0.0, "sufficient": True,
            "missing": "bỏ qua — mọi công cụ đã trả về dữ liệu ngay vòng đầu", "next": [],
        })
        return {**state, "calls": [], "trace": trace}

    started = time.time()
    cfg = _cfg(state)
    full = _full_toolset(cfg)
    result = chat_json(
        [
            {"role": "system", "content":
                "Decide whether the tool results are enough to answer the question. "
                "If not, propose at most 2 more tool calls. Be strict: if the data is "
                "already there, say sufficient=true. Do not loop for polish.\n\n"
                f"Available tools:\n{_TOOL_MENU if full else _menu(cfg['tools'])}"},
            {"role": "user", "content":
                f"Question: {state['question']}\n\n"
                f"Tool results so far:\n{_truncate(state.get('observations', []), 5000)}"},
        ],
        json_schema=REFLECT_SCHEMA if full else _restricted_schema(REFLECT_SCHEMA, cfg["tools"]),
        model=settings.llm_reasoning_model,
        max_tokens=768,
        reasoning_effort="none",
    )

    sufficient = (result or {}).get("sufficient", True)
    next_calls = [] if sufficient else ((result or {}).get("calls") or [])

    trace = state.get("trace", [])
    trace.append({
        "step": "suy xét",
        "seconds": round(time.time() - started, 1),
        "sufficient": sufficient,
        "missing": (result or {}).get("missing", ""),
        "next": [c["tool"] for c in next_calls],
    })
    return {**state, "calls": next_calls, "trace": trace,
            "reflection": (result or {}).get("missing", "")}


def node_answer(state: AgentState) -> AgentState:
    """Khối 4 — viết câu trả lời cuối, có dẫn nguồn.

    ⚠️ TẮT HẲN BƯỚC SUY NGHĨ Ở KHỐI NÀY — có số đo, không phải phỏng đoán.

    Ban đầu tôi giữ suy nghĩ cho khối này, lập luận rằng tổng hợp dữ liệu từ nhiều công cụ
    là việc hưởng lợi từ chain-of-thought. Đo thật thì ngược lại. Cùng một câu hỏi, gọi
    trực tiếp một lần:

        không gửi tham số   27,1s | 314 token sinh ra, trong đó 276 là token SUY NGHĨ
        reasoning_effort=none 4,5s |  41 token, 0 token suy nghĩ

    Model tiêu 88% ngân sách token để tự lẩm bẩm. Và khi so hai câu trả lời cạnh nhau,
    bản KHÔNG suy nghĩ còn trình bày tốt hơn — nó tự lập bảng markdown, phép tính chênh
    lệch chính xác y hệt.

    Tệ hơn nữa: khi ngữ cảnh lớn, phần suy nghĩ có thể ăn hết max_tokens rồi bị cắt trước
    khi kịp viết, khiến tầng dưới phải gọi lại. Đó là nguyên nhân đo được biến động 3,4
    lần trên CÙNG một câu hỏi (128s / 175s / 440s / 164s).

    Lưu ý: "minimal" và "low" KHÔNG giảm suy nghĩ với model này (đo được 333 và 312 token
    suy nghĩ, gần bằng mặc định). Chỉ "none" mới thực sự tắt.
    """
    observations = state.get("observations", [])
    payload_size = _size(observations)
    # Thứ mô hình THẤY. Lớp đối chiếu số so với đúng thứ này: một con số chỉ nằm trong
    # phần đã lược thì mô hình không thể đọc được nó, nên nếu nó xuất hiện trong câu trả
    # lời thì đó là số nhớ hoặc số đoán, không phải số chép từ công cụ.
    shown = compact(observations, ANSWER_PAYLOAD_CHARS)
    shown_text = shown if isinstance(shown, str) else json.dumps(
        shown, ensure_ascii=False, default=str)
    effort = "none"
    cfg = _cfg(state)
    no_tools = not cfg["tools"]

    started = time.time()
    messages = [
        {"role": "system", "content": PLAIN_ANSWER_PROMPT if no_tools else ANSWER_PROMPT},
        {"role": "user", "content": "".join(filter(None, [
            # Ngữ cảnh để câu văn nối được với lượt trước ("như đã nêu ở trên"). Dữ
            # liệu thì VẪN chỉ lấy từ `observations` của lượt này — lượt trước là lời
            # văn, không phải nguồn. Trộn hai thứ đó là mở đường cho sai số của một
            # lượt tự nhân lên qua mọi lượt sau.
            (f"Các lượt trước (chỉ để hiểu ngữ cảnh, KHÔNG phải nguồn dữ liệu):\n"
             f"{history_block(state)}\n\n") if history_block(state) else None,
            f"Câu hỏi: {state['question']}\n\n",
            # C1 không có công cụ: không kèm dòng "Dữ liệu công cụ trả về: []" — dòng đó
            # tự nó gợi ý mô hình từ chối, và C1 hết đo được mức bịa số.
            None if no_tools else f"Dữ liệu công cụ trả về:\n{shown_text}",
        ]))},
    ]
    common = dict(
        model=settings.llm_reasoning_model,
        max_tokens=4096,
        temperature=0.2,  # nhỉnh hơn 0 một chút cho câu văn tự nhiên, vẫn bám dữ liệu
        # Mức suy nghĩ do payload_size quyết định — xem chú thích ở đầu hàm.
        reasoning_effort=effort,
    )

    # Phía web truyền vào một hàm nhận từng mẩu chữ, để chữ hiện dần lên màn hình thay vì
    # đợi trọn 8-25 giây. Bộ đánh giá và mọi lời gọi khác KHÔNG truyền gì và đi đúng nhánh
    # cũ — nhờ vậy việc thêm chế độ stream không đụng tới con đường đã kiểm chứng 26/26.
    on_token = state.get("on_token")
    if callable(on_token):
        answer = chat_stream(messages, on_token, **common)
    else:
        answer = chat(messages, **common)

    # Sai ngôn ngữ thì viết lại MỘT lần, TRƯỚC khi đối chiếu số — để lớp đối chiếu đọc đúng
    # bản người dùng sẽ thấy. Chỉ ở chế độ thực thi (C4): C1–C3 là đối chứng, phải giữ
    # nguyên hành vi đã đo. Xem `is_vietnamese`.
    lang_retried = False
    if cfg["verify"] == "enforce" and not is_vietnamese(answer):
        lang_retried = True
        on_event = state.get("on_event")
        if callable(on_event):
            on_event({"type": "rewrite", "count": 0, "reason": "language"})
        try:
            rewritten = chat(messages + [{"role": "assistant", "content": answer},
                                         {"role": "user", "content": LANGUAGE_RETRY}], **common)
        except Exception:  # noqa: BLE001
            logs.get("agent").exception("agent.language_rewrite_failed",
                                        extra={"trace_id": state.get("trace_id")})
            rewritten = ""
        if rewritten.strip():
            answer = rewritten

    # ⚠️ ĐỐI CHIẾU SỐ — LỚP CUỐI CÙNG, VÀ LÀ LỚP DUY NHẤT KIỂM CHÍNH MÔ HÌNH.
    #
    # Đến đây con số đã được lấy đúng bằng code, không qua LLM. Nhưng ĐOẠN VĂN vừa sinh
    # ra thì do LLM viết, và đo trên 37 câu trả lời thật có ba lỗi lọt qua:
    #
    #   chép sai      công cụ đưa 180.683.000.000, mô hình viết 119.100.000.000
    #   sai bậc       2.894.307.700.000 TWD viết thành "2.894.307,70 tỷ TWD" (gấp 1.000)
    #   bịa thêm dòng công cụ trả 12 doanh nghiệp, mô hình liệt kê 16
    #
    # Bộ đánh giá chỉ bắt được ca đầu, vì nó dò xem con số KỲ VỌNG có xuất hiện không chứ
    # không hỏi ngược lại "những con số khác từ đâu ra". Hàm dưới hỏi đúng câu đó.
    check = check_answer(answer, shown, state.get("question", ""))
    # Giữ lại số của LẦN VIẾT ĐẦU. Nếu chỉ ghi kết quả sau cùng thì mọi lần bộ đối chiếu
    # bắt được lỗi rồi chữa xong đều trông y hệt như chưa từng có lỗi — tức là không đo
    # được nó có ích tới đâu, và cũng không biết mô hình sai thường xuyên cỡ nào.
    first_pass_bad = len(check["unverified"])

    # Thử lại MỘT lần. Ca "bịa thêm dòng" thường tự khỏi khi được nhắc thẳng, và một lần
    # gọi lại rẻ hơn nhiều so với việc trả về số sai. Không thử lại lần hai: nếu nhắc
    # thẳng rồi vẫn sai thì gọi thêm cũng vậy, chỉ tốn thời gian.
    #
    # ⚠️ THỬ LẠI Ở CẢ NHÁNH STREAM. Bản trước bỏ qua nhánh này vì "chữ đã ra màn hình,
    # không thu về được" — nên người dùng web, tức là người dùng THẬT, chỉ nhận cảnh báo
    # chứ không bao giờ nhận bản đã sửa. Trong khi bộ đánh giá đi nhánh không stream, nên
    # con số 60/60 đo trên một đường mà người dùng không đi.
    #
    # Thực ra chữ thu về được: máy chủ luôn gửi TOÀN VĂN ở sự kiện `answer` cuối cùng và
    # trình duyệt vẽ lại từ nó. Nên ở đây báo trước cho trình duyệt rằng bản đang hiện sắp
    # được viết lại (để người đọc không dùng nó), viết lại không stream, rồi bản mới thay
    # thế bản cũ ở sự kiện cuối.
    retried = False
    # C1–C3: lớp kiểm số CHỈ ĐO — kết quả vẫn ghi vào `number_check` và dấu vết, nhưng
    # không viết lại, không gắn cảnh báo. Xem chú thích ở CONFIGS.
    enforce = cfg["verify"] == "enforce"
    if not check["ok"] and enforce:
        retried = True
        on_event = state.get("on_event")
        if callable(on_event):
            on_event({"type": "rewrite", "count": len(check["unverified"])})
        # Lời nhắc tách riêng từng loại lỗi: "không có nguồn", "sai dấu", "gán nhầm năm /
        # chỉ tiêu" cần được chữa khác nhau, gộp chung thì mô hình không biết mình sai ở đâu.
        retry_messages = messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": retry_instruction(check)},
        ]
        # ⚠️ LƯỢT VIẾT LẠI HỎNG KHÔNG ĐƯỢC LÀM MẤT CÂU TRẢ LỜI ĐANG CÓ. Ở nhánh stream,
        # người dùng đã đọc bản đầu; để ngoại lệ (LM Studio quá thời gian chờ…) bay lên
        # thì máy chủ thay cả khối bằng thông báo lỗi. Giữ bản đầu — khối cảnh báo bên
        # dưới vẫn chỉ đích danh những con số chưa khớp.
        try:
            rewritten = chat(retry_messages, **common)
        except Exception:  # noqa: BLE001
            logs.get("agent").exception("agent.rewrite_failed",
                                        extra={"trace_id": state.get("trace_id")})
            rewritten = ""
        if rewritten.strip():
            answer = rewritten
            check = check_answer(answer, shown, state.get("question", ""))

    # Chữ đã stream ra chỉ còn đúng khi KHÔNG viết lại. Đã viết lại thì đừng đẩy thêm mẩu
    # nào nối vào bản cũ — sự kiện `answer` cuối sẽ thay cả khối bằng bản mới.
    push = on_token if callable(on_token) and not (retried or lang_retried) else None

    # Bỏ cảnh báo đầu tư do mô hình tự chép — xem `strip_disclaimer_echo`. Làm TRƯỚC khi gắn
    # khối cảnh báo số liệu, nên không bao giờ đụng vào khối đó. Chữ đã stream không thu
    # về được, nhưng sự kiện `answer` cuối thay cả khối bằng bản này.
    advice = any(o.get("tool") == "investment_suggestion" for o in observations)
    echo_removed = 0
    if advice:
        answer, echo_removed = strip_disclaimer_echo(answer)
        if echo_removed:
            # Bỏ chữ không thể sinh số lạ mới, nhưng có thể bỏ đi số lạ nằm trong đoạn tự
            # chép — đối chiếu lại để cảnh báo số liệu khớp đúng câu trả lời cuối.
            check = check_answer(answer, shown, state.get("question", ""))

    # Số có khả năng sai từ PHÍA DỮ LIỆU (doanh nghiệp khai sai): không sửa, nhưng gắn cảnh báo
    # ngay cạnh con số — xem src/agent/data_quality.py. Chỉ ở C4: C1–C3 giữ hành vi đã đo. Chữ
    # cảnh báo không chứa số nào, nên không cần đối chiếu lại. Chữ đã stream không có cảnh báo,
    # nhưng sự kiện `answer` cuối thay cả khối bằng bản này.
    data_warnings = 0
    if enforce:
        answer, data_warnings = warn_suspect_numbers(answer, observations)

    # Vẫn còn số lạ thì NÓI THẲNG ra, không im lặng và cũng không tự sửa. Không biết phải
    # thay bằng giá trị nào: chép sai và bịa hẳn một dòng mới là hai ca khác nhau.
    if not check["ok"] and enforce:
        block = warning_block(check)
        answer = answer + block
        if push:
            push(block)  # đẩy nốt cảnh báo xuống trình duyệt

    # ⚠️ CÂU CẢNH BÁO GỢI Ý ĐẦU TƯ DO MÃ LỆNH CHÈN, KHÔNG DO MÔ HÌNH VIẾT.
    #
    # Luật 6 có dặn mô hình nêu cảnh báo, nhưng một lời dặn là thứ mô hình có thể bỏ qua
    # — dự án này đã đo được đúng hiện tượng đó ở phần mạng lưới sở hữu. Với một câu trả
    # lời mang nhãn "Nên mua", thiếu cảnh báo là lỗi nặng nhất có thể xảy ra, nên ở đây
    # không tin vào lời dặn: hễ lượt này có gọi công cụ gợi ý đầu tư là câu cảnh báo được
    # gắn vào cuối, bất kể mô hình đã tự viết hay chưa.
    if advice:
        from src.agent.advisor import DISCLAIMER
        block = f"\n\n---\n{DISCLAIMER}"
        answer = answer + block
        if push:
            push(block)

    trace = state.get("trace", [])
    trace.append({
        "step": "trả lời",
        "seconds": round(time.time() - started, 1),
        "reasoning": effort,
        "payload_chars": payload_size,
        "numbers_checked": check["checked"],
        "numbers_unverified_first_pass": first_pass_bad,
        "numbers_unverified": len(check["unverified"]),
        "retried": retried,
        "disclaimer_echo_removed": echo_removed,
        "language_retried": lang_retried,
        "data_warnings": data_warnings,
        "config": state.get("config") or DEFAULT_CONFIG,
        "verify_mode": cfg["verify"],
    })
    return {**state, "answer": answer, "trace": trace, "number_check": check}


def should_continue(state: AgentState) -> str:
    """Mũi tên có điều kiện: còn công cụ cần gọi thì quay lại, không thì đi trả lời."""
    if state.get("calls") and state.get("round", 0) < MAX_ROUNDS:
        return "execute"
    return "compose"


# ---------------------------------------------------------------- lắp sơ đồ


def build_agent(config: str = DEFAULT_CONFIG):
    """Lắp các khối thành đồ thị chạy được.

    C1 không có công cụ nào nên đi thẳng tới khối trả lời — không định tuyến, không thực
    thi, không suy xét. Các cấu hình còn lại dùng chung một sơ đồ; khác nhau ở tập công cụ
    và chế độ kiểm số, do từng khối đọc từ `state["config"]`.
    """
    workflow = StateGraph(AgentState)

    if not CONFIGS[config]["tools"]:
        workflow.add_node("compose", node_answer)
        workflow.add_edge(START, "compose")
        workflow.add_edge("compose", END)
        return workflow.compile()

    workflow.add_node("route", node_route)
    workflow.add_node("execute", node_execute)
    workflow.add_node("reflect", node_reflect)
    # Tên khối KHÔNG được trùng với tên khóa trong AgentState. State đã có khóa "answer",
    # nên khối phải mang tên khác, nếu không LangGraph báo lỗi ngay lúc lắp đồ thị.
    workflow.add_node("compose", node_answer)

    workflow.add_edge(START, "route")
    workflow.add_edge("route", "execute")
    workflow.add_edge("execute", "reflect")
    workflow.add_conditional_edges("reflect", should_continue,
                                   {"execute": "execute", "compose": "compose"})
    workflow.add_edge("compose", END)

    return workflow.compile()


_agents: Dict[str, Any] = {}


def ask(question: str, verbose: bool = False,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None, source: str = "ask",
        config: str = DEFAULT_CONFIG) -> Dict[str, Any]:
    """Điểm vào chính: đặt câu hỏi, nhận câu trả lời kèm dấu vết suy luận.

    `history` là các lượt trước trong cùng phiên, dạng [{"role", "content"}]. Bỏ trống
    thì hành vi giống hệt bản một-lượt cũ, nên mọi script và bộ đánh giá đang có không
    phải sửa gì.

    `config` chọn cấu hình đối chứng C1–C4 (xem CONFIGS). Mặc định C4 — hệ đầy đủ.
    """
    if config not in CONFIGS:
        raise ValueError(f"Cấu hình không hợp lệ: {config!r} — chọn một trong {list(CONFIGS)}")
    if config not in _agents:
        _agents[config] = build_agent(config)

    started = time.time()
    trace_id = logs.new_trace_id()
    final = _agents[config].invoke({"question": question, "round": 0, "observations": [],
                                    "trace": [], "history": history or [],
                                    "trace_id": trace_id, "config": config})

    result = {
        "question": question,
        "answer": final.get("answer", ""),
        "trace": final.get("trace", []),
        "observations": final.get("observations", []) if verbose else None,
        "rounds": final.get("round", 0),
        "seconds": round(time.time() - started, 1),
        # Kết quả đối chiếu số. Đưa ra ngoài để bộ đánh giá và giao diện đều thấy được
        # câu trả lời nào có con số không truy được về nguồn.
        "number_check": final.get("number_check"),
        # Mã để nối câu trả lời này với các dòng log của nó. Không có nó thì khi người
        # dùng báo "câu trả lời này sai", không có cách nào tìm đúng dòng log tương ứng.
        "trace_id": trace_id,
        "config": config,
    }
    # ⚠️ MỘT LƯỢT, MỘT DÒNG. Bản đầu để `ask()` ghi log rồi endpoint web ghi thêm lần
    # nữa, nên cùng một câu hỏi xuất hiện hai dòng cùng trace_id, một dòng thiếu
    # session_id. Đếm số câu hỏi từ nhật ký sẽ ra gấp đôi, và đó là kiểu sai khó phát
    # hiện vì bản thân từng dòng đều đúng.
    logs.log_turn(question, result, trace_id, session_id=session_id, source=source)
    return result
