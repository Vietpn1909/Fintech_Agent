"""Tầng giao tiếp với LLM chạy local qua LM Studio.

LM Studio expose một API tương thích chuẩn OpenAI, nên ta dùng thẳng thư viện `openai`
và chỉ đổi base_url. Nhờ vậy nếu sau này bạn muốn chuyển sang OpenAI thật, Anthropic,
hay Ollama, chỉ cần đổi biến trong .env chứ không phải sửa code.

HAI TẦNG MODEL

    extraction  — gọi hàng trăm lần khi xây đồ thị. Việc của nó là đọc một đoạn văn và
                  xuất ra JSON đúng khuôn. Đây là việc máy móc, model 12-14B làm tốt và
                  quan trọng là phải NẰM TRỌN trong VRAM để chạy nhanh.
    reasoning   — gọi vài lần cho mỗi câu hỏi. Việc của nó là suy luận và viết câu trả
                  lời. Đây là lúc cần model to.

Đo bằng scripts/00_benchmark_llm.py rồi hãy quyết định, đừng đoán.

ÉP ĐỊNH DẠNG JSON

LM Studio hỗ trợ response_format kiểu json_schema: nó ràng buộc quá trình sinh token
sao cho kết quả BẮT BUỘC hợp lệ theo schema. Đây là khác biệt lớn so với việc chỉ viết
"hãy trả lời bằng JSON" trong prompt — model nhỏ rất hay kèm thêm lời dẫn hoặc bọc
```json quanh kết quả. Code dưới đây thử ép schema trước; nếu server không hỗ trợ thì
tự lùi về chế độ json_object rồi cuối cùng là bóc JSON từ văn bản thô.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from openai import OpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import settings

_client: Optional[OpenAI] = None


def get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=float(settings.llm_timeout),
            max_retries=0,  # tự quản lý retry bằng tenacity để kiểm soát nhịp
        )
    return _client


def is_local() -> bool:
    """Mô hình chạy trên chính máy này (LM Studio) hay ở dịch vụ bên ngoài."""
    from urllib.parse import urlparse

    return (urlparse(settings.llm_base_url).hostname or "") in ("localhost", "127.0.0.1", "::1")


_PROVIDERS = {
    "generativelanguage.googleapis.com": "Google Gemini",
    "ai-gateway.edgeone.link": "Tencent EdgeOne",
    "openrouter.ai": "OpenRouter",
    "router.requesty.ai": "Requesty",
}


def _has_free_object(schema: Any) -> bool:
    """Khuôn có chỗ nào là đối tượng không liệt kê thuộc tính (tham số tự do) không."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" and "properties" not in schema:
            return True
        return any(_has_free_object(v) for v in schema.values())
    if isinstance(schema, list):
        return any(_has_free_object(v) for v in schema)
    return False


def provider_name() -> str:
    """Tên nơi chạy mô hình, để hiện trên trang và trong lời báo lỗi."""
    from urllib.parse import urlparse

    if is_local():
        return "LM Studio"
    host = urlparse(settings.llm_base_url).hostname or ""
    return _PROVIDERS.get(host, host or "dịch vụ mô hình")


def _api_error(exc: BaseException) -> Optional[BaseException]:
    """Lỗi gốc từ thư viện openai, bóc qua lớp RetryError của tenacity và chuỗi __cause__."""
    import openai

    seen, stack = set(), [exc]
    while stack:
        e = stack.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, (openai.APIStatusError, openai.APIConnectionError, openai.APITimeoutError)):
            return e
        attempt = getattr(e, "last_attempt", None)
        if attempt is not None:
            stack.append(attempt.exception())
        stack += [e.__cause__, e.__context__]
    return None


def explain_error(exc: BaseException) -> Tuple[str, str]:
    """(lời báo, gợi ý) đọc được cho người dùng. Trả None-tương-đương ("", "") nếu không phải lỗi mô hình.

    Bản trước đưa thẳng str(exc) lên trang, nên người dùng thấy "RetryError[<Future ... raised
    APIStatusError>]" khi tài khoản hết hạn mức — không ai đoán ra được phải làm gì.
    """
    import openai

    e = _api_error(exc)
    if e is None:
        return "", ""
    who = provider_name()
    if isinstance(e, (openai.APIConnectionError, openai.APITimeoutError)):
        if is_local():
            return ("Không kết nối được tới LM Studio.",
                    "Kiểm tra LM Studio đã bật server chưa (tab Developer → Start Server).")
        return f"Không kết nối được tới {who}.", "Kiểm tra mạng rồi hỏi lại."
    code = getattr(e, "status_code", 0)
    text = str(e).lower()
    switch = "Có thể đổi sang nhà cung cấp khác hoặc LM Studio bằng các biến LLM_* trong .env."
    flat = text.replace(" ", "").replace("_", "")
    # Gói miễn phí giới hạn theo phút và theo ngày; lỗi 429 của Gemini ghi rõ loại nào.
    if code == 429 and "perminute" in flat:
        return f"Đã vượt số lượt gọi mỗi phút của {who}.", "Đợi khoảng một phút rồi hỏi lại."
    if code == 429 and "perday" in flat:
        return (f"Đã dùng hết số lượt gọi trong ngày của {who}.",
                f"Hạn mức thường được cấp lại sau nửa đêm theo giờ của nhà cung cấp. {switch}")
    if code == 402 or "quota" in text or "credit" in text or "balance" in text:
        return f"Tài khoản {who} đã hết hạn mức hoặc hết tiền.", f"Chờ hạn mức được cấp lại hoặc nạp thêm. {switch}"
    if code == 429:
        return f"Đã vượt giới hạn số lượt gọi của {who}.", "Đợi khoảng một phút rồi hỏi lại."
    if code in (401, 403):
        return f"Khóa API của {who} bị từ chối.", "Kiểm tra LLM_API_KEY trong .env, khóa có thể đã hết hạn hoặc bị xóa."
    if code >= 500:
        return f"{who} đang quá tải hoặc gặp sự cố (HTTP {code}).", "Thử lại sau ít phút."
    return f"{who} từ chối yêu cầu (HTTP {code}).", ""


def ping(timeout: float = 5.0) -> Tuple[bool, str]:
    """Máy chủ mô hình có phản hồi và nhận khóa không. Không tốn token nào.

    ⚠️ KHÔNG ĐƯỢC ĐÒI `/models` TRẢ 200. LM Studio và OpenRouter có đường này, nhưng cổng
    Tencent EdgeOne thì không (404) dù gọi mô hình vẫn chạy bình thường; đòi 200 thì đèn trạng
    thái báo "thiếu" suốt và bộ kiểm thử bỏ qua cả bộ guardrail. Nên 404 vẫn tính là sống, còn
    401/403 (khóa bị từ chối) và lỗi máy chủ thì không.
    """
    import httpx

    try:
        resp = httpx.get(f"{settings.llm_base_url}/models", timeout=timeout,
                         headers={"Authorization": f"Bearer {settings.llm_api_key}"})
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:200]
    if resp.status_code in (200, 404):
        return True, ""
    if resp.status_code in (401, 403):
        return False, f"khóa API bị từ chối (HTTP {resp.status_code})"
    return False, f"HTTP {resp.status_code}"


def list_models() -> List[str]:
    """Các model LM Studio đang nạp sẵn. Dùng để kiểm tra kết nối."""
    return [m.id for m in get_client().models.list().data]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=15))
def chat(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    reasoning_effort: Optional[str] = None,
) -> str:
    """Gọi LLM, trả về nội dung văn bản.

    ⚠️ MODEL CÓ BƯỚC SUY NGHĨ (Gemma 4, Qwen3, DeepSeek-R1...) — cái bẫy lớn.

    Những model này sinh ra hai luồng token riêng biệt:

        reasoning_content   phần tự lẩm bẩm suy nghĩ, KHÔNG phải câu trả lời
        content             câu trả lời thật

    Đo thật với Gemma 4 26B, câu hỏi "Say hello in 5 words":
        max_tokens=50   -> 47 token suy nghĩ, 0 token nội dung, content RỖNG
        max_tokens=800  -> 506 token suy nghĩ, 12 token nội dung

    Tức là tỷ lệ lãng phí 42:1, và nếu max_tokens quá chặt thì model dùng hết ngân sách
    cho phần suy nghĩ rồi bị cắt trước khi kịp trả lời — trả về chuỗi rỗng mà KHÔNG báo
    lỗi gì. Đây là kiểu hỏng tệ nhất: im lặng.

    `reasoning_effort="none"` tắt hẳn phần suy nghĩ. Dùng cho việc máy móc như trích xuất
    JSON (đã có schema ràng buộc, không hưởng lợi từ chain-of-thought). Giữ suy nghĩ cho
    bước viết câu trả lời cuối, nơi nó thực sự cải thiện chất lượng.
    """
    kwargs: Dict[str, Any] = {
        "model": model or settings.llm_reasoning_model,
        "messages": messages,
        "temperature": settings.llm_temperature if temperature is None else temperature,
        "max_tokens": max_tokens or settings.llm_max_tokens,
    }

    effort = reasoning_effort if reasoning_effort is not None else settings.llm_reasoning_effort
    if effort and effort != "default":
        kwargs["reasoning_effort"] = effort

    if json_schema is not None and not is_local() and _has_free_object(json_schema):
        # ⚠️ ÉP KHUÔN CHẶT LÀM RỖNG THAM SỐ CÔNG CỤ Ở GEMINI VÀ CLAUDE.
        #
        # Khuôn định tuyến khai báo `args` là {"type": "object"} không liệt kê thuộc tính, vì mỗi
        # công cụ có bộ tham số riêng. Ở chế độ strict, Gemini và Claude hiểu đó là "đối tượng
        # không có thuộc tính nào" và luôn trả `args: {}` — agent gọi lookup_financials không có
        # tên công ty rồi xin lỗi người dùng. Đo thật với gemini-3.1-flash-lite, cùng một lời
        # nhắc: strict -> {"args": {}}; json_object -> {"args": {"company": "FPT", ...}}.
        # LM Studio (Gemma) và DeepSeek điền đủ ở strict, nên LM Studio giữ nguyên đường cũ và các
        # số đo đã công bố không đổi. Bước thực thi vẫn chặn tên công cụ lạ.
        kwargs["response_format"] = {"type": "json_object"}
        kwargs["messages"] = list(messages) + [{"role": "user", "content": (
            "Chỉ trả về một đối tượng JSON đúng khuôn sau, điền đủ tham số cho từng công cụ: "
            + json.dumps(json_schema, ensure_ascii=False))}]
    elif json_schema is not None:
        kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "result", "strict": True, "schema": json_schema},
        }

    try:
        resp = get_client().chat.completions.create(**kwargs)
    except Exception as exc:  # noqa: BLE001
        message = str(exc).lower()
        # Một số bản LM Studio / model chưa hỗ trợ json_schema -> lùi về json_object
        if json_schema is not None and "json_schema" in message:
            kwargs["response_format"] = {"type": "json_object"}
            resp = get_client().chat.completions.create(**kwargs)
        # Model không phải loại có reasoning thì tham số này gây lỗi -> bỏ đi rồi thử lại
        elif "reasoning_effort" in message:
            kwargs.pop("reasoning_effort", None)
            resp = get_client().chat.completions.create(**kwargs)
        else:
            raise

    choice = resp.choices[0]
    content = choice.message.content or ""

    # Nội dung rỗng mà lý do dừng là "length" -> model đã tiêu hết ngân sách token cho
    # phần suy nghĩ và bị cắt trước khi kịp trả lời.
    #
    # Thử lại y hệt là vô nghĩa: lần sau model cũng sẽ suy nghĩ dài như thế. Cách cứu
    # đúng là TẮT SUY NGHĨ rồi gọi lại — mất một phần chất lượng lập luận, nhưng có câu
    # trả lời còn hơn trả về rỗng. Đo thật: lỗi này làm chết câu hỏi sàng lọc có ngữ cảnh
    # dài, nơi model tiêu sạch 4096 token để suy nghĩ.
    if not content.strip() and choice.finish_reason == "length":
        if kwargs.get("reasoning_effort") != "none":
            kwargs["reasoning_effort"] = "none"
            retry_resp = get_client().chat.completions.create(**kwargs)
            content = retry_resp.choices[0].message.content or ""
            if content.strip():
                return content
        raise RuntimeError(
            "Model dùng hết token cho phần suy nghĩ mà chưa kịp trả lời, "
            "kể cả khi đã tắt suy nghĩ. Cần tăng max_tokens."
        )

    return content


def chat_stream(
    messages: List[Dict[str, str]],
    on_token: Callable[[str], None],
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    reasoning_effort: Optional[str] = None,
) -> str:
    """Như `chat()`, nhưng gọi `on_token` cho từng mẩu chữ ngay khi model sinh ra.

    VÌ SAO CẦN: tổng thời gian KHÔNG đổi, nhưng CẢM GIÁC chờ thì đổi hẳn.

    Khối trả lời mất 8-25 giây. Chờ trọn từng ấy giây rồi mới thấy chữ hiện ra một lúc
    khiến người dùng tưởng hệ thống treo. Chữ chạy dần từ giây thứ hai thì cùng một
    khoảng thời gian đó lại thấy ngắn — đây là cải thiện rẻ nhất cho trải nghiệm, vì
    không phải tối ưu gì trong mô hình cả.

    ⚠️ CHỈ ĐẨY `delta.content`, KHÔNG ĐẨY `delta.reasoning_content`.

    Model có bước suy nghĩ trả về hai luồng token riêng. Đẩy nhầm luồng suy nghĩ ra màn
    hình thì người dùng đọc được phần model tự lẩm bẩm — vừa rối vừa lộ ra những suy đoán
    chưa kiểm chứng. Đây chính là cái bẫy đã làm hỏng script benchmark trước đây, chỉ là
    theo chiều ngược lại: nó ĐẾM THIẾU vì bỏ qua reasoning_content.

    Trả về toàn văn, để phía gọi dùng y như `chat()`.
    """
    kwargs: Dict[str, Any] = {
        "model": model or settings.llm_reasoning_model,
        "messages": messages,
        "temperature": settings.llm_temperature if temperature is None else temperature,
        "max_tokens": max_tokens or settings.llm_max_tokens,
        "stream": True,
    }
    effort = reasoning_effort if reasoning_effort is not None else settings.llm_reasoning_effort
    if effort and effort != "default":
        kwargs["reasoning_effort"] = effort

    def _run(call_kwargs: Dict[str, Any]) -> tuple:
        parts: List[str] = []
        finish = None
        stream = get_client().chat.completions.create(**call_kwargs)
        # `on_token` ném lỗi khi người dùng bấm dừng (web/runs.py). Đóng kết nối ngay thì phía mô
        # hình mới ngừng sinh chữ; để bộ dọn rác lo thì nó còn sinh tiếp một lúc.
        try:
            for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                piece = getattr(choice.delta, "content", None)
                if piece:
                    parts.append(piece)
                    on_token(piece)
                if choice.finish_reason:
                    finish = choice.finish_reason
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
        return "".join(parts), finish

    try:
        content, finish_reason = _run(kwargs)
    except Exception as exc:  # noqa: BLE001
        # Model không phải loại có reasoning thì tham số này gây lỗi -> bỏ đi rồi thử lại
        if "reasoning_effort" in str(exc).lower():
            kwargs.pop("reasoning_effort", None)
            content, finish_reason = _run(kwargs)
        else:
            raise

    # Cùng cái bẫy mà `chat()` xử lý: model tiêu hết ngân sách token cho phần suy nghĩ
    # rồi bị cắt trước khi kịp trả lời. Lúc này chưa đẩy ra chữ nào nên thử lại vẫn an
    # toàn — người dùng không thấy văn bản bị viết đè.
    if not content.strip() and finish_reason == "length":
        if kwargs.get("reasoning_effort") != "none":
            kwargs["reasoning_effort"] = "none"
            content, _ = _run(kwargs)
            if content.strip():
                return content
        raise RuntimeError(
            "Model dùng hết token cho phần suy nghĩ mà chưa kịp trả lời, "
            "kể cả khi đã tắt suy nghĩ. Cần tăng max_tokens."
        )

    return content


def _strip_fences(text: str) -> str:
    """Bóc phần ```json ... ``` mà model nhỏ hay tự thêm vào."""
    fenced = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.DOTALL)
    return fenced.group(1) if fenced else text


def chat_json(
    messages: List[Dict[str, str]],
    json_schema: Optional[Dict[str, Any]] = None,
    model: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
    **kwargs: Any,
) -> Optional[Any]:
    """Gọi LLM và parse kết quả thành đối tượng Python. Trả về None nếu không parse nổi.

    Trả None thay vì ném lỗi là có chủ đích: khi xây đồ thị ta gọi hàm này hàng trăm
    lần, và một chunk lỗi định dạng không đáng làm sập cả mẻ chạy 2 tiếng.
    """
    raw = chat(messages, model=model, json_schema=json_schema,
               reasoning_effort=reasoning_effort, **kwargs)
    if not raw.strip():
        return None

    candidate = _strip_fences(raw).strip()

    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass

    # Cứu vãn: lấy khối {...} hoặc [...] dài nhất trong văn bản
    for pattern in (r"\{.*\}", r"\[.*\]"):
        match = re.search(pattern, candidate, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                continue

    return None
