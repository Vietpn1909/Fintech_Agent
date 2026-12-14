"""Một câu hỏi đang chạy, và cách người dùng DỪNG nó.

VÌ SAO KHÔNG CHỈ NGẮT KẾT NỐI Ở TRÌNH DUYỆT

Trình duyệt ngắt luồng SSE thì chữ ngừng hiện, nhưng luồng agent vẫn chạy tới cùng: vẫn gọi mô
hình (tốn lượt, tốn token), vẫn giữ cổng LLM nên câu kế tiếp phải xếp hàng, và câu trả lời đã bỏ
vẫn được ghi vào lịch sử. Nên dừng là một lệnh gửi tới máy chủ.

DỪNG Ở ĐÂU

Không hủy được một lời gọi đang chờ giữa chừng (tra cứu, định tuyến). Luồng agent tự kiểm cờ ở
ba chỗ: giữa hai khối, ở từng mẩu chữ mô hình đẩy ra, và trước khi viết lại câu trả lời. Phía
người dùng thì dừng NGAY: `stop()` đẩy sự kiện `stopped` và đóng luồng SSE, không đợi luồng agent.

⚠️ Công cụ đang nạp báo cáo vào kho thì KHÔNG bị cắt ngang: cắt giữa lúc ghi để lại một doanh
nghiệp nạp dở mà trông như đã nạp xong. Nó chạy hết rồi luồng agent mới dừng.

⚠️ CHỮ DỞ DANG KHÔNG PHẢI CÂU TRẢ LỜI. Lớp đối chiếu số và câu cảnh báo đầu tư chỉ chạy khi viết
xong, nên phần đã hiện chưa qua kiểm tra nào. Nó được lưu với cờ `stopped` để giao diện nói rõ
điều đó, và `history_for` bỏ nó khỏi ngữ cảnh của các lượt sau.
"""

from __future__ import annotations

import queue
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional

from src.obs import logs


class StopRequested(Exception):
    """Ném trong luồng agent khi người dùng đã bấm dừng."""


def _drop_cut_row(text: str) -> str:
    """Bỏ hàng bảng đang viết dở ở cuối: thiếu dấu | đóng thì nó hiện thành một dòng chữ lạc ngoài bảng."""
    head, _, last = text.rpartition("\n")
    return head.rstrip() if last.lstrip().startswith("|") and not last.rstrip().endswith("|") else text


class Run:
    """Trạng thái của một lượt hỏi. Đúng MỘT trong hai bên thắng: agent trả lời xong, hoặc người
    dùng dừng. Cả hai cùng đổi trạng thái dưới một khóa nên không có lượt nào vừa được trả lời vừa
    bị ghi là đã dừng."""

    def __init__(self, question: str, session_id: Optional[str], store: Any = None,
                 on_stop: Optional[Callable[[], None]] = None) -> None:
        """`store`: kho phiên máy chủ đang dùng (src/chat/store.py). Chỉ cần khi có `session_id`."""
        self.id = uuid.uuid4().hex
        self.question = question
        self.session_id = session_id
        self._store = store
        self.events: "queue.Queue[Optional[tuple]]" = queue.Queue()
        self._on_stop = on_stop
        self._lock = threading.Lock()
        self._state = "running"          # running | answered | stopped
        self._parts: List[str] = []
        self._discarded = False          # bản đã hiện đang bị viết lại vì có số chưa khớp
        self._advice = False             # lượt này có gọi công cụ gợi ý đầu tư
        self._question_saved = False

    # ------------------------------------------------------------ phía luồng agent

    @property
    def stopped(self) -> bool:
        return self._state == "stopped"

    def check(self) -> None:
        if self.stopped:
            raise StopRequested()

    def save_question(self) -> None:
        with self._lock:
            self.check()
            self._save_question()

    def token(self, piece: str) -> None:
        with self._lock:
            self.check()
            self._parts.append(piece)
            self.events.put(("token", piece))

    def rewrite(self, count: int, reason: str) -> None:
        with self._lock:
            self.check()
            # Bản đang hiện có số chưa khớp nguồn hoặc sai ngôn ngữ: dừng lúc này thì không giữ nó.
            self._discarded = True
            self.events.put(("rewrite", count, reason))

    def saw_tool(self, tool: Optional[str]) -> None:
        self._advice = self._advice or tool == "investment_suggestion"

    def finish(self) -> None:
        """Agent đã có câu trả lời. Ném `StopRequested` nếu người dùng dừng trước."""
        with self._lock:
            self.check()
            self._state = "answered"

    # ------------------------------------------------------------ phía người dùng

    def stop(self) -> bool:
        """True nếu lượt này vừa được dừng; False nếu nó đã xong hoặc đã dừng từ trước."""
        with self._lock:
            if self._state != "running":
                return False
            self._state = "stopped"
            text = "" if self._discarded else _drop_cut_row("".join(self._parts).strip())
            if text and self._advice:
                # Chữ dở dang có thể đã mang nhãn "Nên mua" trong khi câu cảnh báo chỉ được gắn ở
                # cuối — xem `node_answer`.
                from src.agent.advisor import DISCLAIMER

                text += f"\n\n---\n{DISCLAIMER}"
            # Ghi NGAY, không để luồng agent ghi: nó có thể còn kẹt vài giây trong một lời gọi, và
            # câu hỏi kế tiếp của người dùng sẽ chen vào trước trong lịch sử.
            try:
                self._save_question()
                if self.session_id:
                    self._store.add_message(self.session_id, "assistant", text, {"stopped": True})
            except Exception:  # noqa: BLE001
                logs.get("web").exception("web.stop_save_failed", extra={"run_id": self.id})
            self.events.put(("stopped", text))
            self.events.put(None)
        logs.get("web").info("web.stopped", extra={
            "run_id": self.id, "session_id": self.session_id, "partial_chars": len(text)})
        if self._on_stop:
            self._on_stop()
        return True

    # ------------------------------------------------------------ dùng chung, đã giữ khóa

    def _save_question(self) -> None:
        if self.session_id and not self._question_saved:
            self._store.add_message(self.session_id, "user", self.question)
            self._question_saved = True


class Registry:
    """Các lượt đang chạy, tra theo mã. Luồng agent tự gỡ lượt của nó khi kết thúc."""

    def __init__(self) -> None:
        self._runs: Dict[str, Run] = {}
        self._lock = threading.Lock()

    def add(self, run: Run) -> None:
        with self._lock:
            self._runs[run.id] = run

    def remove(self, run: Run) -> None:
        with self._lock:
            self._runs.pop(run.id, None)

    def stop(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
        return run.stop() if run else False

