"""Máy chủ web cho trợ lý phân tích — thay thế Streamlit.

VÌ SAO BỎ STREAMLIT

Streamlit chạy lại TOÀN BỘ file mỗi lần người dùng chạm vào bất cứ thứ gì. Với dự án này
có ba hệ quả thực tế:

  1. Không stream được. `ask()` mất 18-78 giây, và Streamlit chỉ vẽ được sau khi hàm trả
     về. Người dùng ngồi nhìn màn hình trắng — đúng thứ khiến demo trông như bị treo.
  2. Không nhúng được vào trang giới thiệu. Streamlit chiếm trọn cửa sổ, không có chỗ
     cho phần PR/quảng bá.
  3. Deploy khó. Nó cần WebSocket riêng, phiên bám vào tiến trình, và không đặt sau
     CDN/reverse-proxy thông thường được.

Kiến trúc thay thế: FastAPI phục vụ (a) một trang tĩnh và (b) một API JSON. Trang tĩnh
đẩy lên CDN nào cũng được; API là HTTP thuần. Câu trả lời đi về qua SSE (Server-Sent
Events) nên người dùng THẤY agent đang làm gì ngay khi nó làm.

SSE LÀ GÌ

Một kết nối HTTP mà máy chủ giữ mở và đẩy dần từng dòng `data: {...}` xuống. Đơn giản
hơn WebSocket nhiều (một chiều là đủ cho ta), và đi qua mọi proxy vì bản chất nó vẫn
chỉ là một response HTTP dài.

Chạy:
    .venv/Scripts/python.exe -m uvicorn web.server:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from src.chat import store as chat_store
from src.obs import logs
from web.runs import Registry, Run, StopRequested
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Import này PHẢI đứng trước mọi thứ in ra console: nó chỉnh stdout sang UTF-8, nếu
# không thì mọi log tiếng Việt sẽ làm sập tiến trình trên Windows.
from config.settings import settings

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Agentic GraphRAG — Phân tích Doanh nghiệp & Đầu tư",
    description="API cho trợ lý phân tích trên dữ liệu SEC EDGAR.",
    version="1.0.0",
)

# Cho phép nhúng khung demo từ tên miền khác (trang giới thiệu tách rời máy chủ API). Từ
# xa vẫn phải có mã truy cập (header `X-Access-Token`) — xem `require_token_when_remote`.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------ truy cập từ xa
#
# ⚠️ README hướng dẫn mở máy chủ ra mạng LAN (`--lan`) và ra Internet qua cloudflared —
# nhưng bản trước KHÔNG có bất kỳ lớp xác thực nào. Ai có đường dẫn là:
#     · đọc được, đổi tên được, XÓA được mọi phiên trò chuyện;
#     · gửi câu hỏi tùy ý, chiếm GPU của máy này;
#     · khiến agent tự tải và GHI VĨNH VIỄN 10-K của doanh nghiệp bất kỳ vào kho vector
#       (nạp theo yêu cầu trong `search_filings`).
#
# Truy cập từ CHÍNH MÁY NÀY giữ nguyên như cũ. Truy cập từ xa phải có mã: mở đường dẫn
# `…?token=<mã>` một lần, máy chủ đặt cookie, và trang chạy bình thường từ đó — `chat.js`
# không phải sửa gì vì cookie đi kèm mọi lời gọi cùng nguồn.
#
# "Từ xa" gồm cả cloudflared: nó chạy trên máy này rồi chuyển tiếp vào 127.0.0.1, nên chỉ
# nhìn địa chỉ thì mọi người dùng Internet đều trông như cục bộ. Phải nhìn thêm các header
# chuyển tiếp mà proxy gắn vào.

import os
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse

# Đọc cả biến môi trường, không chỉ `settings`: `run_web.py` nạp `settings` TRƯỚC khi đặt
# ACCESS_TOKEN rồi chạy máy chủ trong cùng tiến trình, nên đối tượng `settings` đã nạp
# không thấy mã đó — chỉ đọc nó thì máy chủ tự sinh một mã KHÁC với mã vừa in ra màn hình.
ACCESS_TOKEN = (settings.access_token or os.environ.get("ACCESS_TOKEN")
                or secrets.token_urlsafe(16))
_TOKEN_COOKIE = "fg_access"
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_FORWARD_HEADERS = ("x-forwarded-for", "cf-connecting-ip", "forwarded", "x-real-ip")


def is_local(request: Request) -> bool:
    """Yêu cầu đến từ chính máy này, KHÔNG qua proxy / tunnel nào."""
    host = request.client.host if request.client else ""
    if host not in _LOOPBACK:
        return False
    return not any(request.headers.get(h) for h in _FORWARD_HEADERS)


def _token_ok(candidate: Optional[str]) -> bool:
    return bool(candidate) and secrets.compare_digest(candidate, ACCESS_TOKEN)


@app.middleware("http")
async def require_token_when_remote(request: Request, call_next):
    # OPTIONS là bước hỏi trước của CORS (trang tĩnh ở tên miền khác gọi API) — trình duyệt
    # không gửi kèm header nào của người dùng ở bước này, chặn lại là chặn luôn yêu cầu thật.
    if is_local(request) or request.method == "OPTIONS" \
            or request.url.path.startswith("/static/"):
        return await call_next(request)

    from_query = request.query_params.get("token")
    if _token_ok(from_query) or _token_ok(request.headers.get("x-access-token")) \
            or _token_ok(request.cookies.get(_TOKEN_COOKIE)):
        response = await call_next(request)
        if _token_ok(from_query):
            response.set_cookie(_TOKEN_COOKIE, ACCESS_TOKEN, httponly=True, samesite="lax")
        return response

    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Cần mã truy cập khi truy cập từ máy khác."},
                            status_code=401)
    return PlainTextResponse(
        "Cần mã truy cập. Mở lại bằng đường dẫn có ?token=… do người chạy máy chủ cung cấp.",
        status_code=401)


@app.on_event("startup")
def _announce_token() -> None:
    # In ra console của máy chủ — chỉ người đang chạy máy chủ thấy được.
    fixed = settings.access_token or os.environ.get("ACCESS_TOKEN")
    print(f"  Mã truy cập từ máy khác: ?token={ACCESS_TOKEN}"
          + ("" if fixed else "  (tự sinh — đặt ACCESS_TOKEN trong .env để cố định)"))


# ------------------------------------------------------------------ nạp chậm

# Nạp Neo4j/Qdrant/LangGraph mất vài giây và cần Docker đang chạy. Nếu nạp lúc import thì
# máy chủ không khởi động nổi khi Docker chưa lên — trang giới thiệu chết theo, dù nó
# chẳng cần cơ sở dữ liệu nào. Nạp chậm để trang tĩnh luôn phục vụ được.

_backend_lock = threading.Lock()
_backend: Dict[str, Any] = {}


def backend() -> Dict[str, Any]:
    with _backend_lock:
        if not _backend:
            from src.agent import tools
            from src.agent.graph_agent import build_agent

            _backend["agent"] = build_agent()
            _backend["tools"] = tools
            _backend["graph"] = tools.graph()
            _backend["vectors"] = tools.vectors()
        return _backend


# Model local phục vụ tuần tự: hai câu hỏi cùng lúc không chạy nhanh gấp đôi, chúng tranh
# nhau KV cache và làm chậm cả hai. Xếp hàng tường minh, và báo cho người dùng biết họ
# đứng thứ mấy thay vì để họ nhìn màn hình đứng im.
_llm_gate = threading.Semaphore(1)
_waiting = threading.Lock()
_queue_depth = {"n": 0}
_runs = Registry()
# Mỗi bao lâu một câu đang xếp hàng ngó lại xem người dùng đã dừng nó chưa.
_GATE_POLL_SECONDS = 0.25
_GATE_TIMEOUT_SECONDS = 600


def _acquire_gate(run: Run) -> bool:
    """Chờ tới lượt. Dừng trong lúc xếp hàng thì rời hàng ngay, không đợi tới lượt."""
    deadline = time.time() + _GATE_TIMEOUT_SECONDS
    while time.time() < deadline:
        if _llm_gate.acquire(timeout=_GATE_POLL_SECONDS):
            return True
        run.check()
    return False


# ------------------------------------------------------------------ thống kê

_stats_cache: Dict[str, Any] = {"at": 0.0, "data": None}


def _llm_provider() -> str:
    from src.llm.client import provider_name

    return provider_name()


def collect_stats() -> Dict[str, Any]:
    """Số liệu độ phủ cho trang chủ. Cache 60 giây — đây là truy vấn đếm toàn đồ thị."""
    if _stats_cache["data"] and time.time() - _stats_cache["at"] < 60:
        return _stats_cache["data"]

    store = backend()["graph"]
    raw = store.stats()
    nodes = {r["label"]: r["n"] for r in raw["nodes"]}
    rels = {r["type"]: r["n"] for r in raw["relationships"]}
    tiers = {
        r["tier"]: r["n"]
        for r in store.run(
            "MATCH (c:Company) RETURN coalesce(c.tier,'metrics') AS tier, count(*) AS n"
        )
    }

    # HAS_FINANCIALS và FILED là cạnh hạ tầng (nối công ty với bản ghi năm / hồ sơ), không
    # phải tri thức trích xuất được. Gộp chúng vào sẽ thổi phồng con số lên hàng chục lần.
    infra = ("HAS_FINANCIALS", "FILED")

    # ⚠️ HAI LOẠI CẠNH NÀY KHÔNG ĐƯỢC CỘNG CHUNG.
    #
    # `knowledge_edges` là quan hệ mô hình ĐỌC RA từ hồ sơ 10-K — mỗi cạnh tốn một lần gọi
    # LLM và có tỷ lệ sai. `ownership_edges` là quan hệ sở hữu lấy từ dữ liệu đã có cấu
    # trúc của VCI — không tốn lần gọi nào và không có chỗ để sai.
    #
    # Cộng chung thì con số nhảy từ 2.153 lên gần 19.000 và trang chủ sẽ ngầm khoe rằng
    # đồ thị trích xuất được lớn gấp chín lần thực tế. Đó đúng là kiểu đếm gộp mà
    # `companies` vừa phải tách ra để sửa.
    ownership_edges = rels.get("OWNED_BY", 0)
    knowledge_edges = sum(
        n for t, n in rels.items() if t not in infra and t != "OWNED_BY"
    )

    # ⚠️ TỔNG SỐ NODE Company KHÔNG PHẢI LÀ "SỐ DOANH NGHIỆP NIÊM YẾT TẠI MỸ".
    #
    # Nhãn Company đang gộp ba thứ khác hẳn nhau: 6.074 doanh nghiệp đăng ký với SEC (có
    # CIK), 30 doanh nghiệp niêm yết tại Việt Nam (market='VN', lấy số từ VCI chứ không
    # phải EDGAR), và 166 tổ chức do bước trích xuất đẻ ra vì có tên trong hồ sơ — Samsung,
    # Huawei, OpenAI, Azure — vốn không niêm yết tại Mỹ và không có một dòng số liệu nào.
    #
    # Trang chủ trước đây in thẳng tổng này kèm chữ "doanh nghiệp niêm yết tại Mỹ", nên
    # vừa cộng nhầm doanh nghiệp Việt Nam vừa cộng nhầm cả những cái tên chỉ được nhắc tới.
    # Tách ra ở đây để câu chữ ngoài giao diện nói đúng cái mà nó đang đếm.
    us = store.run("MATCH (c:Company) WHERE c.cik IS NOT NULL RETURN count(*) AS n")
    vn = store.run("MATCH (c:Company) WHERE c.market = 'VN' RETURN count(*) AS n")

    # ⚠️ "CÓ ĐỒ THỊ" GIỜ CÓ HAI NGHĨA KHÁC HẲN NHAU, VÀ MỘT CON SỐ KHÔNG NÓI ĐƯỢC CẢ HAI.
    #
    #   từ hồ sơ    mô hình đọc 10-K rồi trích quan hệ — cạnh thưa nhưng giàu ngữ nghĩa
    #               (cạnh tranh với ai, phụ thuộc nhà cung cấp nào, chịu rủi ro gì)
    #   từ sở hữu   bảng cổ đông VCI — cạnh dày nhưng chỉ nói đúng một điều: ai nắm bao
    #               nhiêu phần trăm của ai
    #
    # Sau khi nạp cổ đông, `tiers.graph` nhảy từ 95 lên 1.619. In thẳng con số đó kèm chữ
    # "doanh nghiệp có đồ thị" là ngầm khoe rằng đồ thị trích xuất từ hồ sơ đã lớn gấp 17
    # lần, trong khi nó vẫn đúng 95. Cùng loại đếm gộp mà `companies` phải tách ra.
    from_filings = store.run(
        """
        MATCH (c:Company) WHERE c.ticker IS NOT NULL
        OPTIONAL MATCH (c)-[r]-() WHERE NOT type(r) IN $infra AND type(r) <> 'OWNED_BY'
        WITH c, count(r) AS n WHERE n > 0
        RETURN count(c) AS n
        """,
        infra=list(infra),
    )
    from_ownership = store.run(
        "MATCH (c:Company)-[:OWNED_BY]-() RETURN count(DISTINCT c) AS n"
    )

    data = {
        "companies": nodes.get("Company", 0),
        "companies_us": us[0]["n"] if us else 0,
        "companies_vn": vn[0]["n"] if vn else 0,
        # Doanh nghiệp NIÊM YẾT — tức là có số liệu tài chính tra được. Cố ý không dùng
        # "doanh nghiệp có số liệu" làm nhãn: một phần nhỏ trong vũ trụ SEC nộp hồ sơ mà
        # không kèm XBRL nên không bóc được năm nào, gọi tên như vậy sẽ hứa hơi quá.
        "companies_listed": (us[0]["n"] if us else 0) + (vn[0]["n"] if vn else 0),
        "financial_years": nodes.get("FinancialYear", 0),
        "text_chunks": backend()["vectors"].count(),
        "knowledge_edges": knowledge_edges,
        "ownership_edges": ownership_edges,
        "relation_types": len([t for t in rels if t not in infra and t != "OWNED_BY"]),
        "tiers": {
            "metrics": tiers.get("metrics", 0),
            "text": tiers.get("text", 0),
            "graph": tiers.get("graph", 0),
            # Hai nguồn đồ thị, đếm riêng — xem chú thích ở trên
            "graph_from_filings": from_filings[0]["n"] if from_filings else 0,
            "graph_from_ownership": from_ownership[0]["n"] if from_ownership else 0,
        },
        "model": settings.llm_reasoning_model,
        "llm_provider": _llm_provider(),
    }
    _stats_cache.update({"at": time.time(), "data": data})
    return data


# ------------------------------------------------------------------ điểm cuối


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    # Phiên trò chuyện. Bỏ trống thì câu hỏi đứng một mình, y như hành vi cũ — các
    # script gọi thẳng /api/ask-sync không phải sửa gì.
    session_id: Optional[str] = Field(default=None, max_length=64)


class SessionRequest(BaseModel):
    title: str = Field(default="", max_length=120)


@app.get("/api/health")
def health() -> Dict[str, Any]:
    """Kiểm tra ba phụ thuộc RIÊNG BIỆT để báo đúng cái nào hỏng.

    Gộp thành một cờ ok/không-ok là vô dụng khi gỡ lỗi: người dùng cần biết phải đi bật
    Docker hay đi bật LM Studio.
    """
    status: Dict[str, Any] = {"neo4j": False, "qdrant": False, "llm": False, "detail": {}}

    try:
        backend()["graph"].run("RETURN 1 AS ok")
        status["neo4j"] = True
    except Exception as exc:  # noqa: BLE001
        status["detail"]["neo4j"] = str(exc)[:200]

    try:
        backend()["vectors"].count()
        status["qdrant"] = True
    except Exception as exc:  # noqa: BLE001
        status["detail"]["qdrant"] = str(exc)[:200]

    from src.llm.client import is_local, ping

    status["llm"], why = ping()
    if why:
        status["detail"]["llm"] = why
    # Tên hiện trên đèn trạng thái khi mô hình hỏng: chỉ nhắc LM Studio khi đúng là đang dùng nó.
    status["llm_local"] = is_local()

    # Số câu hỏi đang chờ hoặc đang chạy. Giữ lại vì chính con số này đã lộ ra lỗi rò
    # rỉ cổng: nó đứng yên ở 1 trong khi không còn luồng agent nào chạy.
    status["in_flight"] = _queue_depth["n"]
    status["ready"] = all((status["neo4j"], status["qdrant"], status["llm"]))
    return status


@app.get("/api/stats")
def stats() -> Dict[str, Any]:
    try:
        return collect_stats()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"Không kết nối được cơ sở dữ liệu: {str(exc)[:200]}")


@app.get("/api/coverage")
def coverage(q: str) -> Dict[str, Any]:
    """Tra xem hệ thống đang có gì về một doanh nghiệp."""
    if not q or len(q.strip()) < 2:
        raise HTTPException(400, "Cần ít nhất 2 ký tự")
    try:
        return backend()["tools"].company_coverage(q.strip())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, str(exc)[:200])


# Nhãn tiếng Việt cho từng công cụ. Đặt ở máy chủ chứ không ở trình duyệt vì đây là mô tả
# hành vi backend — thêm công cụ mới thì chỉ sửa một chỗ.
TOOL_META = {
    "lookup_financials": {"label": "Tra số liệu XBRL", "icon": "table", "source": "Neo4j · XBRL"},
    "compare_financials": {"label": "So sánh doanh nghiệp", "icon": "scale", "source": "Neo4j · XBRL"},
    "screen_companies": {"label": "Sàng lọc toàn thị trường", "icon": "filter", "source": "Neo4j · XBRL"},
    # Không ghi "10-K": công cụ này còn tìm cả báo cáo thường niên tiếng Việt.
    "search_filings": {"label": "Tìm trong báo cáo thường niên", "icon": "search", "source": "Qdrant · vector"},
    "graph_neighbors": {"label": "Duyệt đồ thị tri thức", "icon": "graph", "source": "Neo4j · đồ thị"},
    "graph_path": {"label": "Tìm chuỗi liên kết", "icon": "path", "source": "Neo4j · đồ thị"},
    "company_coverage": {"label": "Kiểm tra độ phủ", "icon": "info", "source": "Neo4j"},
    # Năm công cụ thêm sau. Thiếu ở đây thì dấu vết hiện tên hàm tiếng Anh trần trụi.
    "company_brief": {"label": "Dựng hồ sơ phân tích", "icon": "info", "source": "Neo4j · Qdrant"},
    "investment_suggestion": {"label": "Chấm điểm gợi ý đầu tư", "icon": "scale", "source": "Neo4j · FRED"},
    "peer_benchmark": {"label": "So sánh với nhóm cùng ngành", "icon": "scale", "source": "Neo4j · XBRL/VCI"},
    "ownership_network": {"label": "Lần mạng lưới sở hữu", "icon": "graph", "source": "Neo4j · cổ đông"},
    "recent_changes": {"label": "Xem dữ liệu đã đổi gì", "icon": "info", "source": "Danh sách theo dõi"},
}

STEP_META = {
    "định tuyến": {"phase": "route", "label": "Định tuyến", "desc": "LLM chọn công cụ cần gọi"},
    "thực thi": {"phase": "execute", "label": "Thực thi", "desc": "Chạy truy vấn — không có LLM ở bước này"},
    "suy xét": {"phase": "reflect", "label": "Suy xét", "desc": "Dữ liệu thu được đã đủ chưa?"},
    "trả lời": {"phase": "compose", "label": "Viết câu trả lời", "desc": "LLM tổng hợp, bắt buộc dẫn nguồn"},
}


def _enrich(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Gắn nhãn hiển thị vào một mục dấu vết thô."""
    meta = STEP_META.get(entry.get("step", ""), {"phase": "other", "label": entry.get("step", "?"), "desc": ""})
    out = {**entry, **meta}
    tool = entry.get("tool")
    if tool:
        out["tool_meta"] = TOOL_META.get(tool, {"label": tool, "icon": "tool", "source": ""})
    return out


def _data_period(final: Dict[str, Any]) -> Dict[str, Any]:
    """Kỳ số liệu của câu trả lời — xem src/agent/data_period.py.

    Phần phụ: hỏng thì trả rỗng, không bao giờ kéo câu trả lời đã xong hỏng theo.
    """
    try:
        from src.agent.data_period import latest_periods
        return latest_periods(final.get("observations") or [])
    except Exception:  # noqa: BLE001
        logs.get("web").exception("web.data_period_failed")
        return {"items": [], "them": 0}


def _charts(final: Dict[str, Any]) -> list:
    """Biểu đồ kèm câu trả lời — xem src/agent/chart_data.py. Phần phụ, hỏng thì không có biểu đồ."""
    try:
        from src.agent.chart_data import build_charts
        return build_charts(final.get("observations") or [], final.get("answer") or "")
    except Exception:  # noqa: BLE001
        logs.get("web").exception("web.charts_failed")
        return []


def _sse(event: Dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def run_agent_stream(question: str, session_id: Optional[str] = None) -> Iterator[str]:
    """Chạy agent ở luồng riêng và đẩy mọi sự kiện xuống trình duyệt qua một hàng đợi.

    HAI LÝ DO PHẢI TÁCH LUỒNG

    1. Câu trả lời sinh dần bên trong khối "trả lời", tức là ở SÂU trong lời gọi
       agent.stream(). Generator đang kẹt trong đó thì không có cơ hội yield, nên không
       thể đẩy từng mẩu chữ ra ngay được.

    2. ⚠️ QUAN TRỌNG HƠN: GENERATOR KHÔNG PHẢI CHỖ ĐỂ GIỮ TÀI NGUYÊN.

       Bản trước giữ semaphore trong generator và nhả ở `finally`. Nghe thì đúng, nhưng
       một generator chỉ chạy tiếp khi có người gọi `next()`. Người dùng đóng tab giữa
       chừng thì Starlette ngừng gọi `next()`, generator nằm yên mãi ở câu `yield` cuối
       cùng, và `finally` KHÔNG BAO GIỜ chạy.

       Đo thật: ngắt kết nối sau 3 giây rồi theo dõi 70 giây tiếp theo —
           +2s   gate_free=0  queue=1  threads=['agent-run']
           +10s  gate_free=0  queue=1  threads=[]      <- agent xong rồi
           +70s  gate_free=0  queue=1  threads=[]      <- cổng vẫn kẹt
       Agent đã chạy xong từ lâu mà cổng vẫn bị giữ, nên MỌI câu hỏi sau đó đều xếp hàng
       vĩnh viễn. Một người đóng tab là cả máy chủ chết.

       Cách sửa: luồng agent tự giữ và tự nhả cổng. Luồng thường luôn chạy hết tới
       `finally` bất kể phía tiêu thụ còn nghe hay không. Generator ở đây không giữ gì
       cả — bỏ rơi nó lúc nào cũng an toàn.

    Vì sao không viết async: các thư viện bên dưới (neo4j driver, openai client,
    fastembed) đều đồng bộ. Bọc chúng trong `async def` mà không await gì sẽ chặn event
    loop và làm đứng toàn bộ máy chủ, kể cả trang tĩnh.
    """
    # Vị trí trong hàng đợi: lượt bị dừng rời hàng NGAY, dù luồng của nó còn kẹt trong một lời gọi.
    # Không thì câu hỏi kế tiếp được báo "còn 1 câu phía trước" — chính là câu vừa bị dừng.
    counted = {"on": False}

    def leave_queue() -> None:
        with _waiting:
            if counted["on"]:
                counted["on"] = False
                _queue_depth["n"] -= 1

    run = Run(question, session_id, chat_store, on_stop=leave_queue)
    events = run.events
    _runs.add(run)
    events.put(("run", run.id))

    def on_event(ev: Dict[str, Any]) -> None:
        if ev.get("type") == "ingest":
            events.put(("ingest", ev))
        else:
            run.rewrite(ev.get("count", 0), ev.get("reason", "numbers"))

    def worker() -> None:
        started = time.time()
        acquired = False
        # ⚠️ PHẢI CÓ GIÁ TRỊ TRƯỚC KHI VÀO `try`. Khối `finally` bên dưới dùng nó đầu tiên.
        # Bản trước chỉ gán ở giữa thân hàm, nên mọi đường thoát sớm — chờ cổng quá 600
        # giây, hay `backend()` hỏng — làm `finally` ném UnboundLocalError ngay dòng đầu.
        # Ba việc dọn dẹp phía sau không bao giờ chạy: cổng LLM không được nhả (máy chủ kẹt
        # vĩnh viễn), bộ đếm hàng đợi không giảm, và dấu kết thúc không được đẩy nên kết
        # nối SSE treo mãi. Gán sẵn mã vết ở đây để mọi dòng log của lượt này nối được nhau.
        trace_id = logs.new_trace_id()
        final: Dict[str, Any] = {}
        extras: Dict[str, Any] = {}
        try:
            with _waiting:
                _queue_depth["n"] += 1
                position = _queue_depth["n"]
                counted["on"] = True
            if run.stopped:
                leave_queue()
                return

            if position > 1:
                events.put(("queued", position - 1))

            acquired = _acquire_gate(run)
            if not acquired:
                events.put(("fatal", "Máy chủ đang quá tải, thử lại sau."))
                return

            events.put(("start", question))

            try:
                agent = backend()["agent"]
            except Exception as exc:  # noqa: BLE001
                events.put(("fatal", f"Không khởi tạo được backend: {str(exc)[:200]}",
                            "Chạy `docker compose up -d` để bật Neo4j và Qdrant."))
                return

            # Lịch sử đọc TRƯỚC khi ghi câu hỏi này vào, nếu không agent sẽ thấy chính
            # câu đang hỏi nằm trong phần "các lượt trước".
            history = chat_store.history_for(session_id) if session_id else []
            run.save_question()

            sent = 0
            for update in agent.stream(
                {
                    "question": question, "round": 0, "observations": [], "trace": [],
                    "history": history,
                    "trace_id": trace_id,
                    "on_token": run.token,
                    "on_event": on_event,
                },
                stream_mode="updates",
            ):
                run.check()
                for _node, delta in update.items():
                    if not isinstance(delta, dict):
                        continue
                    final = delta
                    trace = delta.get("trace") or []
                    while sent < len(trace):
                        run.saw_tool(trace[sent].get("tool"))
                        events.put(("step", _enrich(trace[sent])))
                        sent += 1

            answer = final.get("answer") or ""
            if not answer:
                events.put(("fatal", "Agent không tạo được câu trả lời.",
                            "Thường do LLM trả về rỗng khi hết token. Thử hỏi ngắn gọn hơn."))
                return
            run.finish()

            # Gửi lại toàn văn dù đã đẩy từng mẩu: trình duyệt dựng lại Markdown một lần
            # cuối từ bản đầy đủ, nên không lệ thuộc vào việc ghép các mẩu có chuẩn hay
            # không. Client cũ chỉ nghe `answer` cũng vẫn chạy đúng.
            events.put(("answer", answer))
            extras["charts"] = _charts(final)
            if extras["charts"]:
                events.put(("charts", extras["charts"]))
            extras["data_period"] = _data_period(final)
            if extras["data_period"]["items"]:
                events.put(("period", extras["data_period"]))
            events.put(("done", round(time.time() - started, 1), final.get("round", 0)))

        except StopRequested:
            pass  # `run.stop()` đã báo trình duyệt và ghi lịch sử
        except Exception as exc:  # noqa: BLE001
            logs.get("web").exception("web.stream_failed", extra={"trace_id": trace_id})
            events.put(("error", exc))
        finally:
            # Cả ba việc dọn dẹp đều nằm ở đây, trong một luồng thường — nơi `finally`
            # chắc chắn chạy, khác hẳn generator.
            # Chỉ ghi khi CÓ nội dung. Agent hỏng giữa chừng thì phiên giữ nguyên câu
            # hỏi của người dùng và không có câu trả lời rỗng nào chen vào lịch sử —
            # một câu trả lời rỗng sẽ theo vào ngữ cảnh của mọi lượt sau.
            #
            # Ghi log và ghi lịch sử là việc PHỤ; nhả cổng và đóng luồng SSE là việc SỐNG
            # CÒN. Việc phụ hỏng (đĩa đầy, SQLite bị khóa) không được kéo việc sống còn
            # chết theo — nên việc sống còn nằm trong một `finally` riêng của nó.
            try:
                if run.stopped:
                    final = {**final, "answer": ""}  # agent có thể vừa viết xong đúng lúc bị dừng
                logs.log_turn(
                    question,
                    {**final, "seconds": round(time.time() - started, 1),
                     "rounds": final.get("round", 0),
                     "number_check": final.get("number_check")},
                    trace_id, session_id=session_id, source="web",
                )
                if session_id and (final.get("answer") or "").strip():
                    chat_store.add_message(
                        session_id, "assistant", final["answer"],
                        {"seconds": round(time.time() - started, 1),
                         "rounds": final.get("round", 0),
                         "number_check": final.get("number_check"),
                         "data_period": extras.get("data_period"),
                         "charts": extras.get("charts") or None},
                    )
            except Exception:  # noqa: BLE001
                logs.get("web").exception("web.cleanup_failed", extra={"trace_id": trace_id})
            finally:
                if acquired:
                    _llm_gate.release()
                leave_queue()
                _runs.remove(run)
                events.put(None)

    threading.Thread(target=worker, daemon=True, name="agent-run").start()

    while True:
        item = events.get()
        if item is None:
            break
        kind = item[0]

        if kind == "run":
            yield _sse({"type": "run", "id": item[1]})
        elif kind == "stopped":
            yield _sse({"type": "stopped", "text": item[1]})
        elif kind == "charts":
            yield _sse({"type": "charts", "items": item[1]})
        elif kind == "token":
            yield _sse({"type": "token", "text": item[1]})
        elif kind == "step":
            yield _sse({"type": "step", "data": item[1]})
        elif kind == "queued":
            yield _sse({"type": "queued", "position": item[1]})
        elif kind == "rewrite":
            yield _sse({"type": "rewrite", "count": item[1],
                        "reason": item[2] if len(item) > 2 else "numbers"})
        elif kind == "ingest":
            ev = item[1]
            yield _sse({"type": "ingest", "ticker": ev.get("ticker"),
                        "company": ev.get("company"),
                        "expected_seconds": ev.get("expected_seconds")})
        elif kind == "start":
            yield _sse({"type": "start", "question": item[1]})
        elif kind == "answer":
            yield _sse({"type": "answer", "text": item[1]})
        elif kind == "period":
            yield _sse({"type": "period", "data": item[1]})
        elif kind == "done":
            yield _sse({"type": "done", "seconds": item[1], "rounds": item[2]})
        elif kind == "fatal":
            yield _sse({"type": "error", "message": item[1],
                        "hint": item[2] if len(item) > 2 else ""})
        elif kind == "error":
            from src.llm.client import explain_error

            # Lỗi từ dịch vụ mô hình: nói rõ hết hạn mức, quá lượt, khóa sai… thay vì in
            # nguyên "RetryError[<Future …>]" lên trang.
            message, hint = explain_error(item[1])
            if not message:
                message = str(item[1])[:300]
                low = message.lower()
                if any(k in low for k in ("connect", "refused", "timeout", "10061")):
                    hint = "Kiểm tra Docker đã chạy `docker compose up -d` chưa."
            yield _sse({"type": "error", "message": message, "hint": hint})


@app.post("/api/ask")
def ask(req: AskRequest) -> StreamingResponse:
    return StreamingResponse(
        run_agent_stream(req.question.strip(), req.session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Nginx mặc định gom buffer response, khiến SSE chỉ tới nơi khi đã xong hết —
            # tức là mất sạch ý nghĩa của streaming. Header này tắt hành vi đó.
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/ask/{run_id}/stop")
def stop_run(run_id: str) -> Dict[str, Any]:
    """Dừng một câu hỏi đang chạy — xem web/runs.py. `stopped: false` nghĩa là nó đã xong trước đó,
    và câu trả lời vẫn tới trình duyệt như thường."""
    return {"stopped": _runs.stop(run_id)}


@app.post("/api/ask-sync")
def ask_sync(req: AskRequest) -> Dict[str, Any]:
    """Bản không streaming — cho tích hợp máy-với-máy và cho script chấm điểm."""
    from src.agent.graph_agent import ask as agent_ask

    # Đếm vào hàng đợi y như luồng SSE. Bản trước giữ cổng mà không đếm, nên khi bộ đánh
    # giá chạy qua điểm cuối này thì người dùng web vẫn được báo "không có ai phía trước"
    # rồi ngồi chờ không lời giải thích.
    with _waiting:
        _queue_depth["n"] += 1
    try:
        with _llm_gate:
            result = _ask_sync_locked(req, agent_ask)
    finally:
        with _waiting:
            _queue_depth["n"] -= 1
    result["trace"] = [_enrich(t) for t in result.get("trace", [])]
    return result


def _ask_sync_locked(req: AskRequest, agent_ask) -> Dict[str, Any]:
    """Phần chạy khi đã giữ cổng LLM."""
    try:
        history = chat_store.history_for(req.session_id) if req.session_id else []
        if req.session_id:
            chat_store.add_message(req.session_id, "user", req.question.strip())
        result = agent_ask(req.question.strip(), history=history,
                           session_id=req.session_id, source="api")
        if req.session_id and (result.get("answer") or "").strip():
            chat_store.add_message(req.session_id, "assistant", result["answer"],
                                   {"seconds": result.get("seconds")})
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, str(exc)[:300])
    return result


# ------------------------------------------------------------------ phiên trò chuyện
#
# Lịch sử nằm ở SQLite riêng chứ không ở Neo4j/Qdrant — xem chú thích đầu
# `src/chat/store.py`. Chưa có đăng nhập: ai mở được trang là thấy được mọi phiên.


@app.get("/api/sessions")
def list_sessions(q: str = Query(default="", max_length=200)) -> Dict[str, Any]:
    if q.strip():
        return {"sessions": chat_store.search_sessions(q)}
    return {"sessions": chat_store.list_sessions()}


@app.post("/api/sessions")
def create_session(req: SessionRequest) -> Dict[str, Any]:
    return chat_store.create_session(req.title)


@app.get("/api/sessions/{session_id}")
def read_session(session_id: str) -> Dict[str, Any]:
    data = chat_store.get_session(session_id)
    if not data:
        raise HTTPException(404, "Không có phiên này")
    return data


@app.patch("/api/sessions/{session_id}")
def rename_session(session_id: str, req: SessionRequest) -> Dict[str, Any]:
    title = chat_store.clean_title(req.title)
    # Tên rỗng khiến câu hỏi kế tiếp âm thầm trở thành tên mới — xem `add_message`.
    if not title:
        raise HTTPException(422, "Tên cuộc trò chuyện không được để trống.")
    if not chat_store.rename_session(session_id, title):
        raise HTTPException(404, "Không có phiên này")
    return {"ok": True, "title": title}


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str) -> Dict[str, Any]:
    if not chat_store.delete_session(session_id):
        raise HTTPException(404, "Không có phiên này")
    return {"ok": True}


# ------------------------------------------------------------------ xuất hồ sơ
#
# Không gọi LLM nên không đi qua cổng LLM: tải hồ sơ không phải xếp hàng sau câu hỏi đang chạy.

_EXPORT_MEDIA = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@app.get("/api/export/profile")
def export_company_profile(
    ticker: str = Query(min_length=1, max_length=32),
    format: str = Query(pattern="^(pdf|xlsx)$"),
) -> Response:
    from src.agent import export_profile

    try:
        report = export_profile.build_report(ticker.strip())
        if report["status"] != "ok":
            raise HTTPException(404, report["message"])
        content = (export_profile.to_pdf(report) if format == "pdf"
                   else export_profile.to_xlsx(report))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logs.get("web").exception("web.export_failed")
        raise HTTPException(503, "Chưa tạo được hồ sơ, thử lại sau.")
    name = export_profile.filename_for(report["ticker"], format, report["generated_at"])
    return Response(content, media_type=_EXPORT_MEDIA[format],
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ trang tĩnh

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# Hai trang, hai việc rời nhau. Trang chủ giới thiệu hệ thống và tri thức nó đang có;
# trang /chat chỉ để hỏi đáp, không có gì khác trên màn hình. Gộp cả hai vào một trang
# khiến người mới vào phải đọc qua tài liệu mới tới được ô nhập, còn người quay lại lần
# thứ hai thì phải cuộn qua phần họ đã đọc rồi.


# Trang HTML KHÔNG được cache.
#
# Đã mất công tìm ra lỗi này: sau khi đổi trang chủ từ một-trang sang hai-trang, trình
# duyệt vẫn hiện bản cũ vì nó giữ HTML trong cache và không hỏi lại máy chủ. Người dùng
# thấy giao diện y hệt cũ và tưởng thay đổi chưa được áp dụng.
#
# File tĩnh (CSS/JS) cache được vì đổi tên là xong; còn HTML là điểm vào, nó phải luôn
# mới. no-store mạnh hơn no-cache: không lưu bản nào, kể cả để đối chiếu.
NO_CACHE = {"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE)


@app.get("/chat")
def chat_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "chat.html", headers=NO_CACHE)


@app.get("/watch")
def watch_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "watch.html", headers=NO_CACHE)


# ------------------------------------------------------------------ theo dõi & cảnh báo
#
# Cùng các hàm của `scripts/20_watch.py` (src/agent/watch.py), đưa lên web. Bản dòng lệnh
# chỉ người chạy máy chủ dùng được, trong khi loại cảnh báo đáng giá nhất — một năm tài
# chính cũ bỗng mang giá trị khác — là thứ người theo dõi danh mục cần thấy nhất.
# Không gọi LLM, nên không đi qua cổng LLM và không xếp hàng sau câu hỏi đang chạy.


class WatchRequest(BaseModel):
    company: str = Field(min_length=1, max_length=200)


@app.get("/api/watch")
def watch_overview(days: float = 30.0) -> Dict[str, Any]:
    from src.agent import watch

    return {"items": watch.watchlist(),
            "alerts": watch.recent_alerts(days=max(0.0, min(days, 3650.0)), limit=100)}


@app.post("/api/watch")
def watch_add(req: WatchRequest) -> Dict[str, Any]:
    from src.agent import watch

    result = watch.add(req.company.strip())
    # Bản web chụp ảnh nền NGAY khi thêm: không thì người dùng bấm "Kiểm tra" lần đầu chỉ
    # nhận "đã lập nền", và phải chờ lần cập nhật dữ liệu kế tiếp mới thấy gì.
    if result.get("status") == "ok" and not result.get("already_watched"):
        try:
            result["baseline"] = watch.check(result["ticker"])
        except Exception as exc:  # noqa: BLE001
            logs.get("web").exception("web.watch_baseline_failed")
            result["baseline"] = {"status": "error", "error": str(exc)[:200]}
    return result


@app.delete("/api/watch/{ticker}")
def watch_remove(ticker: str) -> Dict[str, Any]:
    from src.agent import watch

    return watch.remove(ticker)


@app.post("/api/watch/check")
def watch_check() -> Dict[str, Any]:
    from src.agent import watch

    summary = watch.check_all(save=True)
    logs.log_ingest("watch_check", "ok", checked=summary["checked"],
                    changes=summary["changes_total"], failures=len(summary["failures"]))
    return summary
