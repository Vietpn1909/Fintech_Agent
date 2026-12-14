/* FinGraph — trang trò chuyện.
 *
 * Các việc chính:
 *   1. Đọc luồng SSE từ /api/ask và cập nhật trạng thái NGAY KHI từng bước xong.
 *   2. Dựng HTML từ Markdown mà mô hình trả về (tự viết bộ dựng nhỏ, xem bên dưới).
 *   3. Gấp dấu vết suy luận lại dưới mỗi câu trả lời — giữ được, mà không làm rối mắt.
 *   4. Dừng câu đang chạy, sao chép câu trả lời, tìm và đổi tên trong lịch sử.
 *
 * Biểu đồ vẽ ở charts.js.
 */

'use strict';

const $ = (s) => document.querySelector(s);
const nf = new Intl.NumberFormat('vi-VN');

/* Mọi thứ đi vào innerHTML đều phải qua đây trước.
 * Câu trả lời do mô hình sinh ra từ văn bản hồ sơ SEC — tức là dữ liệu ngoài tầm kiểm
 * soát. Nhét thẳng vào innerHTML là mở cửa cho XSS. Thoát trước, rồi mới cho phép đúng
 * những thẻ mình tự tạo ra ở bước dựng Markdown. */
function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// ══════════════════════════════════════════════ dựng Markdown

/* Ô bảng chứa một con số -> canh phải và dùng font đều, nếu không bảng tài chính không
 * đọc được. Phải chấp nhận cả đuôi nhiều chữ như "34,59 tỷ USD" hay "1.234 triệu TWD":
 * số liệu ở đây gần như luôn đi kèm bậc độ lớn RỒI mới tới đơn vị tiền tệ.
 *
 * Viết bằng regex literal chứ không ghép chuỗi: trong template literal của JavaScript,
 * `\s` và `\d` là escape không hợp lệ và bị rút gọn thành "s", "d" — regex vẫn chạy,
 * chỉ là khớp sai, âm thầm. */
const NUM_CELL =
  /^[\s$€¥₫()+\-−]*\d[\d.,\s]*(?:\s*(?:tỷ|ty|triệu|trieu|nghìn|nghin|bn|tr))?(?:\s*(?:USD|EUR|JPY|TWD|VND|KRW|CNY|GBP|CHF|SEK|COP|đ|\$|%))?[\s).%]*$/i;

/* VÌ SAO TỰ VIẾT THAY VÌ DÙNG THƯ VIỆN
 *
 * Câu trả lời của agent chỉ dùng một tập Markdown rất hẹp: đậm, danh sách, tiêu đề,
 * bảng, mã. Kéo về một thư viện 40 KB cho ngần ấy là không đáng, và mỗi phụ thuộc CDN
 * là thêm một thứ có thể chết đúng lúc đang demo.
 *
 * Thứ tự xử lý quan trọng: thoát ký tự TRƯỚC, rồi mới chèn thẻ. Làm ngược lại thì chính
 * thẻ mình vừa tạo sẽ bị thoát thành chữ. */
function md(src) {
  const lines = String(src || '').split('\n');
  const out = [];
  let list = null;      // 'ul' | 'ol' | null
  let table = null;     // mảng các hàng đang gom

  const isNum = (c) => NUM_CELL.test(c.trim());
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };

  const flushTable = () => {
    if (!table) return;
    // Hàng thứ hai của bảng Markdown là dòng gạch ngang ngăn cách — bỏ đi.
    const rows = table.filter((r) => !/^[\s|:\-]+$/.test(r));
    const cells = rows.map((r) => r.replace(/^\||\|$/g, '').split('|').map((c) => c.trim()));
    if (cells.length) {
      const head = cells.shift();
      out.push('<table><thead><tr>' +
        head.map((c) => `<th${isNum(c) ? ' class="num"' : ''}>${inline(c)}</th>`).join('') +
        '</tr></thead><tbody>');
      for (const row of cells) {
        out.push('<tr>' + row.map((c) => `<td${isNum(c) ? ' class="num"' : ''}>${inline(c)}</td>`).join('') + '</tr>');
      }
      out.push('</tbody></table>');
    }
    table = null;
  };

  /* Mô hình đôi khi nhả cú pháp LaTeX ($\rightarrow$) dù prompt không hề yêu cầu — hay
   * gặp nhất ở câu hỏi bắc cầu, đúng câu người ta hay dùng để thử. Trang này không dựng
   * LaTeX, nên đổi vài macro mũi tên thành ký tự Unicode thay vì để lộ mã nguồn. */
  const delatex = (t) => String(t)
    .replace(/\$\s*\\(?:rightarrow|longrightarrow|Rightarrow|to)\s*\$/g, ' → ')
    .replace(/\\(?:rightarrow|longrightarrow|Rightarrow|to)\b/g, '→');

  const inline = (t) => esc(delatex(t))
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>');

  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '');

    if (/^\s*\|.*\|\s*$/.test(line)) { closeList(); (table ||= []).push(line.trim()); continue; }
    flushTable();

    if (!line.trim()) { closeList(); continue; }

    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) { closeList(); const lv = Math.min(h[1].length + 2, 5); out.push(`<h${lv}>${inline(h[2])}</h${lv}>`); continue; }

    const ul = line.match(/^\s*[-*•·]\s+(.*)$/);
    if (ul) { if (list !== 'ul') { closeList(); out.push('<ul>'); list = 'ul'; } out.push(`<li>${inline(ul[1])}</li>`); continue; }

    const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (ol) { if (list !== 'ol') { closeList(); out.push('<ol>'); list = 'ol'; } out.push(`<li>${inline(ol[1])}</li>`); continue; }

    closeList();
    out.push(`<p>${inline(line)}</p>`);
  }
  closeList();
  flushTable();
  return out.join('');
}

// ══════════════════════════════════════════════ câu hỏi gợi ý

const SAMPLES = [
  { tag: 'Số liệu', cls: 'tag-num', q: 'Doanh thu và lợi nhuận của NVIDIA năm tài chính 2026 là bao nhiêu?' },
  { tag: 'So sánh', cls: 'tag-num', q: 'So sánh chi phí R&D của Apple, Microsoft và Alphabet năm 2025' },
  { tag: 'Văn bản', cls: 'tag-text', q: 'NVIDIA nêu rủi ro gì về kiểm soát xuất khẩu chip sang Trung Quốc?' },
  { tag: 'Bắc cầu', cls: 'tag-graph', q: 'Nếu TSMC gián đoạn sản xuất thì ảnh hưởng tới Microsoft qua những mắt xích nào?' },
  // Ba câu dưới đây dẫn tới các công cụ agent TỰ CHẠY NHIỀU BƯỚC. Để chúng trong danh
  // sách gợi ý là cách duy nhất người dùng biết những chức năng ấy tồn tại — không ai tự
  // nghĩ ra việc hỏi "ai thực sự đứng sau" nếu chưa từng thấy hệ thống trả lời được.
  { tag: 'Hồ sơ', cls: 'tag-auto', q: 'Phân tích giúp tôi doanh nghiệp Hòa Phát' },
  { tag: 'Sở hữu', cls: 'tag-auto', q: 'Ai thực sự đứng sau Vinamilk, kể cả qua công ty trung gian?' },
  { tag: 'Ngành', cls: 'tag-auto', q: 'FPT mạnh hay yếu so với các doanh nghiệp cùng ngành?' },
];

function renderSuggestions() {
  const box = $('#suggest');
  if (!box) return;
  box.innerHTML = '';
  SAMPLES.forEach((s, i) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'sg';
    b.style.setProperty('--i', i);
    b.innerHTML = `<span class="tag ${s.cls}">${esc(s.tag)}</span><span>${esc(s.q)}</span>`;
    b.addEventListener('click', () => { if (!busy) submit(s.q); });
    box.appendChild(b);
  });
}

// ══════════════════════════════════════════════ khung hội thoại

const thread = $('#thread');
const scroller = $('#scroller');
let busy = false;

/* Chỉ tự cuộn xuống khi người dùng ĐANG ở gần đáy. Nếu họ cuộn ngược lên đọc lại câu
 * trước, kéo họ về đáy mỗi lần có chữ mới là một trong những thứ khó chịu nhất mà một
 * khung chat có thể làm. */
function scrollDown(force) {
  const near = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 140;
  if (force || near) scroller.scrollTop = scroller.scrollHeight;
}

/* Câu trả lời vừa xong, biểu đồ và các nút hiện thêm bên dưới. Cuộn xuống để thấy chúng, nhưng dừng khi
 * câu hỏi chạm mép trên: kéo hẳn xuống đáy thì phần đầu của câu trả lời dài trôi mất. Không bao giờ
 * cuộn ngược lên, người dùng có thể đang đọc ở đoạn cuối.
 * `add` phải chạy bên trong: thêm xong mới đo thì một khối cao 500px làm người đang ở đáy bị tính
 * nhầm thành đã cuộn đi chỗ khác. */
function settle(body, add) {
  const pinned = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 240;
  add();
  if (!pinned) return;
  const question = body.closest('.msg').previousElementSibling || body;
  const top = question.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 20;
  scroller.scrollTop = Math.max(scroller.scrollTop, Math.min(top, scroller.scrollHeight - scroller.clientHeight));
}

function addUser(text) {
  const el = document.createElement('div');
  el.className = 'msg m-user';
  el.innerHTML = `<div class="bubble">${esc(text)}</div>`;
  thread.appendChild(el);
  scrollDown(true);
}

const BOT_ICON = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v3M5.5 5.5 7.6 7.6M2 12h3M18.5 5.5 16.4 7.6M22 12h-3"/><rect x="6" y="10" width="12" height="10" rx="3"/></svg>`;

function addBot() {
  const el = document.createElement('div');
  el.className = 'msg m-bot';
  el.innerHTML = `<div class="avatar">${BOT_ICON}</div>
    <div class="body"><div class="working"><span class="spin"></span><em>đang định tuyến…</em></div></div>`;
  thread.appendChild(el);
  scrollDown(true);
  return el.querySelector('.body');
}

// ══════════════════════════════════════════════ dấu vết, gấp lại

function stepHTML(d) {
  const secs = d.seconds !== undefined ? `<span class="step-s">${d.seconds}s</span>` : '';
  let inner;

  if (d.phase === 'route') {
    inner = `<div class="step-t">Định tuyến${secs}</div>
             <div class="step-d">chọn công cụ: <b>${esc((d.calls || []).join(', ') || 'không có')}</b></div>`;
  } else if (d.phase === 'execute') {
    const m = d.tool_meta || { label: d.tool, source: '' };
    const args = d.args && Object.keys(d.args).length
      ? `<div class="args">${esc(JSON.stringify(d.args))}</div>` : '';
    inner = `<div class="step-t">${esc(m.label)}${secs}</div>
             ${m.source ? `<span class="src">${esc(m.source)}</span>` : ''}${args}`;
  } else if (d.phase === 'reflect') {
    const ok = d.sufficient !== false;
    inner = `<div class="step-t">Suy xét${secs}</div>
             <div class="step-d ${ok ? 'ok' : 'more'}">${ok ? '✓ đủ dữ liệu để trả lời' : '↻ cần lấy thêm — quay lại thực thi'}</div>`;
  } else if (d.phase === 'compose') {
    inner = `<div class="step-t">Viết câu trả lời${secs}</div>
             <div class="step-d">tổng hợp ${nf.format(d.payload_chars || 0)} ký tự dữ liệu</div>`;
  } else {
    inner = `<div class="step-t">${esc(d.label || d.step || '?')}${secs}</div>`;
  }

  const skip = String(d.status || '').startsWith('bỏ qua') ? ' skip' : '';
  return `<div class="step s-${d.phase || 'other'}${skip}">${inner}</div>`;
}

function addTrace(body, steps, secs, rounds) {
  if (!steps.length) return;
  const tools = steps.filter((s) => s.phase === 'execute').length;
  const el = document.createElement('details');
  el.className = 'trace';
  el.innerHTML = `
    <summary>
      <svg class="chev" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg>
      <span>Trợ lý đã làm gì · <b>${tools} truy vấn</b> · ${secs}s · ${rounds} vòng</span>
    </summary>
    <div class="trace-body">${steps.map(stepHTML).join('')}</div>`;
  body.appendChild(el);
}

/* Kỳ số liệu: mỗi doanh nghiệp, năm tài chính mới nhất trong dữ liệu đã dùng.
 * Hệ thống chỉ có số liệu NĂM — người đọc phải thấy câu trả lời dựa trên năm nào ngay
 * cạnh nó. Nằm ngoài chữ câu trả lời (xem src/agent/data_period.py). */
function addPeriod(body, data) {
  const items = (data && data.items) || [];
  if (!items.length) return;
  const byYear = new Map();
  for (const it of items) {
    if (!byYear.has(it.nam)) byYear.set(it.nam, []);
    byYear.get(it.nam).push(it.ticker);
  }
  const parts = [...byYear.entries()]
    .sort((a, b) => b[0] - a[0])
    .map(([y, ts]) => `năm tài chính <b>${esc(String(y))}</b>: ${esc(ts.join(', '))}`);
  const more = data.them ? ` · và ${Number(data.them)} doanh nghiệp khác` : '';
  const el = document.createElement('div');
  el.className = 'period';
  el.innerHTML = `Số liệu mới nhất đã dùng — ${parts.join(' · ')}${more}. Hệ thống chỉ có số liệu theo năm, chưa có số quý.`;
  body.appendChild(el);
}

/* Tải hồ sơ doanh nghiệp: người dùng chọn PDF hoặc Excel. Danh sách mã lấy từ chính kỳ số liệu
 * của câu trả lời, nên chỉ hiện với doanh nghiệp vừa có số liệu trong câu trả lời đó. */
function addExport(row, data) {
  const tickers = ((data && data.items) || []).map((it) => it.ticker);
  if (!tickers.length) return;
  const picker = tickers.length > 1
    ? `<select class="export-ticker" aria-label="Chọn doanh nghiệp">${tickers.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join('')}</select>`
    : `<b class="export-ticker" data-ticker="${esc(tickers[0])}">${esc(tickers[0])}</b>`;
  const el = document.createElement('div');
  el.className = 'export';
  el.innerHTML = `<span>Tải hồ sơ</span>${picker}
    <button type="button" data-format="pdf">PDF</button>
    <button type="button" data-format="xlsx">Excel</button>
    <span class="export-msg" role="status"></span>`;
  row.appendChild(el);
}

/* Mọi thứ nằm dưới chữ của câu trả lời, cùng một thứ tự cho lượt vừa trả lời và lượt mở lại. */
function addExtras(body, text, { charts, period }) {
  if (charts && charts.length && window.FinCharts) body.appendChild(window.FinCharts.render(charts));
  addPeriod(body, period);
  const row = document.createElement('div');
  row.className = 'actions';
  row.innerHTML = `<button type="button" class="copy-btn">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M5 15h-.5A1.5 1.5 0 0 1 3 13.5v-9A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V5"/></svg>
      <span role="status">Sao chép</span></button>`;
  addExport(row, period);
  body.appendChild(row);
  copySource.set(body, text);
}

/* Câu trả lời bị dừng giữa chừng. Chữ dở dang chưa qua lớp đối chiếu số, phải nói ra ngay dưới nó:
 * không có dòng này thì nó trông y hệt một câu trả lời đã kiểm tra. */
const STOPPED_PARTIAL = 'Bạn đã dừng câu trả lời này. Phần trên còn dở dang và chưa được đối chiếu với dữ liệu nguồn, đừng dùng làm căn cứ.';
const STOPPED_EMPTY = 'Bạn đã dừng trước khi có câu trả lời.';
function renderStopped(body, text) {
  body.innerHTML = `${md(text)}<p class="stopped">${esc(text ? STOPPED_PARTIAL : STOPPED_EMPTY)}</p>`;
}

// ══════════════════════════════════════════════ sao chép

const copySource = new WeakMap();   // khối câu trả lời -> Markdown gốc

/* Bản chữ thuần: bỏ ký hiệu Markdown, bảng thành các cột cách nhau bằng tab để dán vào Excel. */
function plainText(src) {
  return String(src || '').split('\n')
    .filter((l) => !/^\s*\|[\s|:\-]+\|\s*$/.test(l))
    .map((l) => (/^\s*\|.*\|\s*$/.test(l)
      ? l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim()).join('\t') : l))
    .map((l) => l.replace(/^#{1,6}\s+/, '').replace(/^-{3,}$/, '')
      .replace(/\*\*([^*]+)\*\*/g, '$1').replace(/`([^`]+)`/g, '$1'))
    .join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

/* Trình duyệt chỉ mở navigator.clipboard trên https và localhost. Mở qua địa chỉ mạng LAN (http) thì
 * không có, nên phải có đường dự phòng là lệnh sao chép kiểu cũ. */
async function copyAnswer(body) {
  const src = copySource.get(body) || '';
  const period = body.querySelector('.period')?.textContent || '';
  const plain = [plainText(src), period].filter(Boolean).join('\n\n');
  const rich = md(src) + (period ? `<p>${esc(period)}</p>` : '');
  if (navigator.clipboard && window.ClipboardItem) {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        'text/plain': new Blob([plain], { type: 'text/plain' }),
        'text/html': new Blob([rich], { type: 'text/html' }),
      })]);
      return true;
    } catch (_) { /* bị từ chối quyền: thử cách dưới */ }
  }
  let written = false;
  const onCopy = (e) => {
    e.preventDefault();
    e.clipboardData.setData('text/plain', plain);
    e.clipboardData.setData('text/html', rich);
    written = true;
  };
  document.addEventListener('copy', onCopy);
  try { return document.execCommand('copy') && written; } finally { document.removeEventListener('copy', onCopy); }
}

async function onCopyClick(btn) {
  const label = btn.querySelector('span');
  const ok = await copyAnswer(btn.closest('.body')).catch(() => false);
  label.textContent = ok ? 'Đã chép' : 'Không chép được';
  btn.classList.toggle('done', ok);
  clearTimeout(btn.resetTimer);
  btn.resetTimer = setTimeout(() => { label.textContent = 'Sao chép'; btn.classList.remove('done'); }, 1800);
}

/* Tải bằng fetch thay vì một đường dẫn thẳng: lỗi (mã không có số liệu, máy chủ hỏng) hiện ngay
 * cạnh nút, thay vì trình duyệt lưu một tệp hỏng hoặc rời khỏi trang đang đọc. */
async function saveProfile(btn) {
  const box = btn.closest('.export');
  const picker = box.querySelector('.export-ticker');
  const ticker = picker.value || picker.dataset.ticker;
  const format = btn.dataset.format;
  const msg = box.querySelector('.export-msg');
  const buttons = box.querySelectorAll('button');
  buttons.forEach((b) => { b.disabled = true; });
  msg.className = 'export-msg';
  msg.textContent = 'đang tạo tệp…';
  try {
    const res = await fetch(`/api/export/profile?ticker=${encodeURIComponent(ticker)}&format=${format}`);
    if (!res.ok) {
      const detail = await res.json().catch(() => ({}));
      throw new Error(typeof detail.detail === 'string' ? detail.detail : `Máy chủ báo lỗi ${res.status}.`);
    }
    const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
    const url = URL.createObjectURL(await res.blob());
    const link = document.createElement('a');
    link.href = url;
    link.download = name ? name[1] : `ho_so_${ticker}.${format}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    msg.textContent = '';
  } catch (err) {
    msg.className = 'export-msg err-text';
    msg.textContent = err.message || 'Không tải được hồ sơ.';
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

thread.addEventListener('click', (e) => {
  const btn = e.target.closest('.export button');
  if (btn) saveProfile(btn);
  const copy = e.target.closest('.copy-btn');
  if (copy) onCopyClick(copy);
});

// ══════════════════════════════════════════════ vòng hỏi–đáp

const MIN_QUESTION = 3;

/* Lỗi HTTP thành một câu đọc được. Lỗi 4xx nghĩa là máy chủ vẫn chạy và đã từ chối yêu cầu, nên
 * không được kèm lời nhắc kiểm tra LM Studio: lời nhắc đó làm người dùng đi sửa sai chỗ. */
async function requestError(res) {
  let detail = null;
  try { detail = (await res.json()).detail; } catch (_) { /* không phải JSON */ }
  let message = `Máy chủ báo lỗi ${res.status}.`;
  if (res.status === 422 && Array.isArray(detail)) {
    const tooShort = detail.find((d) => d.type === 'string_too_short');
    const tooLong = detail.find((d) => d.type === 'string_too_long');
    if (tooShort) message = `Câu hỏi quá ngắn, cần ít nhất ${tooShort.ctx?.min_length ?? MIN_QUESTION} ký tự.`;
    else if (tooLong) message = `Câu hỏi quá dài, tối đa ${tooLong.ctx?.max_length ?? 1000} ký tự.`;
  } else if (typeof detail === 'string') {
    message = detail;
  }
  const err = new Error(message);
  err.rejected = res.status >= 400 && res.status < 500;
  return err;
}

/* Lượt đang chạy. `id` do máy chủ cấp ở sự kiện đầu tiên; bấm dừng trước lúc đó thì ghi lại ý định
 * rồi gửi ngay khi có mã. */
let run = null;

function stopRun() {
  if (!run || run.stopping) return;
  run.stopping = true;
  $('#stopBtn').disabled = true;
  run.status('đang dừng…');
  if (run.id) sendStop(run);
}

/* Máy chủ quyết định: câu trả lời vừa xong trước lệnh dừng thì vẫn tới như thường. Chỉ tự ngắt khi
 * máy chủ không đáp, để người dùng không bị kẹt. */
async function sendStop(r) {
  try {
    const res = await fetch(`/api/ask/${encodeURIComponent(r.id)}/stop`,
      { method: 'POST', signal: AbortSignal.timeout(5000) });
    if (!res.ok) throw new Error(String(res.status));
  } catch (_) {
    r.abort.abort();
  }
}

function setBusy(on) {
  busy = on;
  const stop = $('#stopBtn');
  const hadFocus = document.activeElement === stop;
  $('#sendBtn').hidden = on;
  stop.hidden = !on;
  stop.disabled = false;
  // Nút đang giữ con trỏ bàn phím vừa biến mất: đưa về ô nhập, không để rơi ra ngoài trang.
  if (!on && hadFocus) input.focus();
}

async function submit(question) {
  if (busy) return;
  // Chưa có phiên nào thì tạo ngay, TRƯỚC khi gửi câu hỏi — nếu tạo sau thì câu đầu tiên
  // không có chỗ để lưu và người dùng mất đúng câu mở đầu cuộc trò chuyện.
  setBusy(true);
  try {
    if (!currentSession) await newSession();
  } catch (_) { /* máy chủ không đáp: lời gọi bên dưới sẽ báo lỗi ngay trong khung chat */ }
  $('#welcome')?.remove();

  addUser(question);
  const body = addBot();
  const steps = [];

  const status = (txt) => {
    const t = body.querySelector('.working em');
    if (t) t.textContent = txt;
  };

  /* Chữ chạy dần.
   *
   * Dựng lại Markdown cho TOÀN BỘ văn bản mỗi lần có mẩu mới là O(n²), và với câu trả
   * lời vài nghìn ký tự thì trình duyệt giật thấy rõ. Nên gom lại và chỉ vẽ mỗi khung
   * hình một lần — mắt người không phân biệt nổi nhanh hơn thế.
   *
   * Vẽ lại từ đầu chứ không nối thêm, vì Markdown không cắt được: một bảng hay một khối
   * đậm có thể đang dở dang, phải dựng lại cả chuỗi mới ra đúng. */
  let streamed = '';
  let painting = false;
  // Đặt khi máy chủ báo đang viết lại: một khung hình đã hẹn trước đó không được vẽ đè
  // mất dòng thông báo "đang viết lại".
  let frozen = false;
  let rewriting = false;
  const paint = () => {
    painting = false;
    if (frozen) return;
    body.innerHTML = md(streamed);
    scrollDown();
  };
  const appendToken = (piece) => {
    streamed += piece;
    if (!painting) { painting = true; requestAnimationFrame(paint); }
  };
  const current = { id: null, stopping: false, abort: new AbortController(), status };
  run = current;
  const fail = (msg, hint) => {
    body.innerHTML = `<div class="err"><b>Không hoàn thành được</b>
      <p>${esc(msg)}</p>${hint ? `<p>${esc(hint)}</p>` : ''}</div>`;
    scrollDown();
  };

  try {
    const res = await fetch('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, session_id: currentSession }),
      signal: current.abort.signal,
    });
    if (!res.ok || !res.body) throw await requestError(res);

    /* Đọc SSE bằng tay thay vì dùng EventSource, vì EventSource CHỈ làm được GET — mà
     * câu hỏi phải đi bằng POST (dài, và không nên nằm trong URL hay log máy chủ). */
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let secs = 0, rounds = 0;
    let charts = null, extrasAdded = false;
    const finish = (period) => {
      if (extrasAdded) return;
      extrasAdded = true;
      addExtras(body, streamed, { charts, period });
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });

      // Mỗi sự kiện SSE kết thúc bằng một dòng trống. Phần đuôi chưa trọn vẹn thì giữ
      // lại chờ mảnh sau — TCP không đảm bảo cắt gói đúng ranh giới sự kiện.
      const parts = buf.split('\n\n');
      buf = parts.pop();

      for (const part of parts) {
        const line = part.split('\n').find((l) => l.startsWith('data:'));
        if (!line) continue;

        let ev;
        try { ev = JSON.parse(line.slice(5).trim()); } catch (_) { continue; }

        if (ev.type === 'run') {
          current.id = ev.id;
          if (current.stopping) sendStop(current);
        } else if (ev.type === 'stopped') {
          frozen = true;
          settle(body, () => renderStopped(body, ev.text));
        } else if (ev.type === 'queued') {
          status(`đang xếp hàng — còn ${ev.position} câu phía trước`);
        } else if (ev.type === 'start') {
          status('đang đọc câu hỏi…');
        } else if (ev.type === 'step') {
          const d = ev.data;
          steps.push(d);
          status(
            d.phase === 'route' ? 'đang truy vấn dữ liệu…' :
            d.phase === 'execute' ? `${d.tool_meta?.label || 'đang chạy'}…` :
            d.phase === 'reflect' ? (d.sufficient === false ? 'cần thêm dữ liệu, đang lấy tiếp…' : 'đang soạn câu trả lời…') :
            'đang soạn câu trả lời…'
          );
          scrollDown();
        } else if (ev.type === 'ingest') {
          /* Lần đầu hỏi về doanh nghiệp này: hệ thống đang tải và lập chỉ mục báo cáo. Nói
           * trước thời gian chờ để người dùng không tưởng hệ thống treo. */
          const secs = Number(ev.expected_seconds) || 40;
          status(`lần đầu hỏi về ${ev.company || ev.ticker}: đang tải và lập chỉ mục báo cáo năm — khoảng ${secs} giây…`);
          scrollDown();
        } else if (ev.type === 'token') {
          appendToken(ev.text);
        } else if (ev.type === 'rewrite') {
          /* Bản vừa chạy ra có số chưa khớp nguồn, máy chủ đang cho viết lại. Làm mờ bản
           * cũ và nói rõ vì sao, để người đọc không chép một con số sắp bị thay. Bản mới
           * tới ở sự kiện `answer` và thay cả khối này. */
          frozen = true;
          rewriting = true;
          const why = ev.reason === 'language'
            ? 'Câu trả lời chưa viết bằng tiếng Việt — đang viết lại…'
            : `Phát hiện ${Number(ev.count) || 0} con số chưa khớp dữ liệu nguồn — đang viết lại câu trả lời…`;
          body.innerHTML = `<div class="rewriting" style="opacity:.45">${md(streamed)}</div>
            <p class="err" style="margin-top:8px">${esc(why)}</p>`;
          scrollDown();
        } else if (ev.type === 'answer') {
          // Toàn văn từ máy chủ là bản chuẩn — vẽ lại một lần cuối từ nó, để kết quả
          // không phụ thuộc vào việc ghép các mẩu có sót gì không.
          streamed = ev.text;
          // Không còn chữ nào tới sau bản này. Một khung hình đã hẹn từ mẩu cuối mà vẽ sau
          // dòng này sẽ dựng lại cả khối và xóa mất biểu đồ, kỳ số liệu và các nút gắn phía dưới.
          frozen = true;
          body.innerHTML = md(ev.text);
          scrollDown();
        } else if (ev.type === 'charts') {
          charts = ev.items;
        } else if (ev.type === 'period') {
          settle(body, () => finish(ev.data));
        } else if (ev.type === 'done') {
          secs = ev.seconds; rounds = ev.rounds;
          settle(body, () => {
            finish(null);
            addTrace(body, steps, secs, rounds);
          });
        } else if (ev.type === 'error') {
          fail(ev.message, ev.hint);
        }
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      frozen = true;
      renderStopped(body, rewriting ? '' : streamed);
      return;
    }
    // Máy chủ đã đọc và từ chối câu hỏi thì lỗi nằm ở câu hỏi, không phải ở LM Studio hay Docker.
    fail(String(err.message || err), err.rejected ? '' :
      llmLocal ? 'Kiểm tra máy chủ còn chạy không, và LM Studio đã bật server chưa (tab Developer → Start Server).'
               : 'Kiểm tra máy chủ còn chạy không, và dịch vụ mô hình còn truy cập được không (khóa API, hạn mức, mạng).');
  } finally {
    setBusy(false);
    run = null;
    // Làm mới danh sách để tiêu đề phiên (lấy từ câu hỏi đầu tiên) hiện ra ngay.
    loadSessions();
  }
}

// ══════════════════════════════════════════════ đèn trạng thái

// Mô hình chạy trên máy (LM Studio) hay qua API — để lời nhắc khi lỗi chỉ đúng chỗ cần sửa.
let llmLocal = true;

async function loadHealth() {
  const box = $('#status');
  const paint = (cls, text, title) => {
    box.innerHTML = `<span class="dot ${cls}"></span><span>${text}</span>`;
    box.title = title || '';
  };
  try {
    const h = await (await fetch('/api/health')).json();
    llmLocal = h.llm_local !== false;
    if (h.ready) { paint('dot-ok', 'sẵn sàng', 'Neo4j, Qdrant và mô hình ngôn ngữ đều phản hồi'); return; }

    const down = [];
    if (!h.neo4j) down.push('Neo4j');
    if (!h.qdrant) down.push('Qdrant');
    // Chỉ nhắc LM Studio khi máy chủ đang dùng nó; dùng dịch vụ ngoài thì lỗi là ở khóa hoặc mạng.
    const llmName = llmLocal ? 'LM Studio' : 'mô hình ngôn ngữ';
    if (!h.llm) down.push(llmName);
    paint('dot-bad', 'thiếu: ' + down.join(', '),
      !h.llm
        ? (h.llm_local === false ? `Không gọi được dịch vụ mô hình: ${(h.detail && h.detail.llm) || 'kiểm tra khóa API và mạng'}`
                                 : 'Bật LM Studio → tab Developer → Start Server')
        : 'Chạy: docker compose up -d');
  } catch (_) {
    paint('dot-bad', 'máy chủ không phản hồi');
  }
}

// ══════════════════════════════════════════════ ô nhập

const input = $('#input');
input.addEventListener('input', () => {
  input.setCustomValidity('');
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 160) + 'px';
});
// Enter gửi, Shift+Enter xuống dòng — quy ước quen thuộc của mọi khung chat.
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#composer').requestSubmit(); }
});

$('#composer').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = input.value.trim();
  if (!q || busy) return;
  // Máy chủ chỉ nhận câu hỏi từ MIN_QUESTION ký tự (AskRequest trong web/server.py). Chặn ngay ở
  // đây: gửi đi thì chỉ nhận lại lỗi 422 và một phiên trò chuyện rỗng.
  if (q.length < MIN_QUESTION) {
    input.setCustomValidity(`Câu hỏi cần ít nhất ${MIN_QUESTION} ký tự, ví dụ "Doanh thu FPT năm 2025".`);
    input.reportValidity();
    return;
  }
  input.value = '';
  input.style.height = 'auto';
  submit(q);
});

$('#stopBtn').addEventListener('click', stopRun);
$('#newBtn').addEventListener('click', () => { if (!busy) startNew(); });

renderSuggestions();
loadHealth();
setInterval(loadHealth, 30000);


// ══════════════════════════════════════════════ phiên trò chuyện
//
// Lịch sử nằm ở máy chủ (SQLite) chứ không ở localStorage. Lý do: chính agent cần đọc
// lại các lượt trước để hiểu "còn năm trước thì sao" đang hỏi về ai, mà agent chạy ở
// máy chủ. Để lịch sử ở trình duyệt thì mỗi câu hỏi phải gửi kèm toàn bộ cuộc trò
// chuyện, và đóng tab là mất sạch.

let currentSession = null;
let sessions = [];

const SB = {
  list: $('#sbList'),
  toggle: $('#sbToggle'),
  newBtn: $('#sbNew'),
};

function fmtWhen(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  if (sameDay) return d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
  return d.toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit' });
}

const ICON_EDIT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4"/></svg>';
const ICON_DELETE = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>';
const UNTITLED = 'Cuộc trò chuyện mới';

let searchText = '';        // đang lọc danh sách theo từ này
let renaming = null;        // mã phiên đang sửa tên; vẽ lại danh sách lúc này là mất chữ đang gõ

function renderSessions() {
  if (!SB.list || renaming) return;
  if (!sessions.length) {
    SB.list.innerHTML = searchText
      ? `<p class="sb-empty">Không có cuộc trò chuyện nào chứa “${esc(searchText)}”.</p>`
      : '<p class="sb-empty">Chưa có cuộc trò chuyện nào. Hỏi một câu để bắt đầu.</p>';
    return;
  }
  SB.list.innerHTML = sessions.map((x) => {
    const title = esc(x.title || UNTITLED);
    const on = x.id === currentSession;
    return `
    <div class="sb-item${on ? ' on' : ''}" data-id="${esc(x.id)}">
      <button class="sb-open" type="button" title="${title}"${on ? ' aria-current="true"' : ''}>
        <span class="sb-title">${title}</span>
        ${x.snippet ? `<span class="sb-snippet">${esc(x.snippet)}</span>` : ''}
        <span class="sb-when">${fmtWhen(x.updated_at)}</span>
      </button>
      <button class="sb-act" type="button" data-rename="${esc(x.id)}" title="Đổi tên" aria-label="Đổi tên: ${title}">${ICON_EDIT}</button>
      <button class="sb-act sb-del" type="button" data-del="${esc(x.id)}" title="Xóa cuộc trò chuyện này" aria-label="Xóa: ${title}">${ICON_DELETE}</button>
    </div>`;
  }).join('');
}

let listRequest = 0;
async function loadSessions() {
  const mine = ++listRequest;
  try {
    const res = await fetch('/api/sessions' + (searchText ? `?q=${encodeURIComponent(searchText)}` : ''));
    if (!res.ok) return;
    const data = await res.json();
    // Gõ nhanh thì nhiều lời gọi chồng nhau; lời gọi cũ về sau không được đè kết quả mới.
    if (mine !== listRequest) return;
    sessions = data.sessions || [];
    renderSessions();
  } catch { /* không có danh sách thì trang vẫn hỏi đáp được */ }
}

/* Sửa tên ngay tại chỗ: Enter hoặc bấm ra ngoài để lưu, Esc để bỏ. */
function startRename(id) {
  const item = [...SB.list.querySelectorAll('.sb-item')].find((el) => el.dataset.id === id);
  const session = sessions.find((x) => x.id === id);
  if (!item || !session || renaming) return;
  renaming = id;
  const field = document.createElement('input');
  field.className = 'sb-rename';
  field.maxLength = 60;                       // bằng TITLE_CHARS trong src/chat/store.py
  field.value = session.title || '';
  field.setAttribute('aria-label', 'Tên mới của cuộc trò chuyện');
  item.replaceChildren(field);
  field.focus();
  field.select();

  let closing = false;
  const close = async (save) => {
    if (closing) return;
    closing = true;
    const title = field.value.trim();
    if (save && title && title !== session.title) {
      const res = await fetch('/api/sessions/' + encodeURIComponent(id), {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title }),
      }).catch(() => null);
      if (!res || (!res.ok && res.status !== 404)) {
        // Giữ ô sửa và chữ đã gõ, không âm thầm quay về tên cũ.
        closing = false;
        field.setCustomValidity('Chưa đổi được tên. Nhấn Enter để thử lại, Esc để bỏ.');
        field.reportValidity();
        return;
      }
      if (res.ok) session.title = (await res.json()).title;
    }
    renaming = null;
    renderSessions();
    loadSessions();
  };
  field.addEventListener('input', () => field.setCustomValidity(''));
  field.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); close(true); }
    if (e.key === 'Escape') close(false);
  });
  field.addEventListener('blur', () => close(true));
}

// ⚠️ KHÔNG TẠO PHIÊN KHI BẤM "MỚI".
//
// Bản đầu gọi luôn POST /api/sessions, và chỉ sau vài lần thử đã thấy danh sách đầy
// những dòng "Cuộc trò chuyện mới" rỗng — bấm nhầm một cái là để lại rác vĩnh viễn.
// Phiên chỉ nên ra đời khi có nội dung, nên nút này chỉ dọn màn hình và bỏ phiên hiện
// tại; `submit()` mới là chỗ tạo phiên, ngay trước câu hỏi đầu tiên.
function startNew() {
  currentSession = null;
  thread.innerHTML = '';
  renderWelcome();
  renderSessions();
}

async function newSession() {
  const data = await (await fetch('/api/sessions', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  })).json();
  currentSession = data.id;
  return data.id;
}

// Dựng lại màn hình chào. Trước đây nút "Mới" gọi location.reload() nên không cần hàm
// này; giờ chuyển phiên không tải lại trang thì phải tự dựng.
function renderWelcome() {
  // Giữ giống hệt phần .welcome trong chat.html, để bấm "Mới" không ra một màn chào khác.
  thread.innerHTML = `<div class="welcome" id="welcome">
      <div class="welcome-mark" aria-hidden="true">
        <svg viewBox="0 0 32 32">
          <rect x="1" y="1" width="30" height="30" rx="9" fill="#1652f0"/>
          <rect x="8" y="17" width="4" height="8" rx="1.5" fill="#fff"/>
          <rect x="14" y="12" width="4" height="13" rx="1.5" fill="#fff"/>
          <rect x="20" y="7" width="4" height="18" rx="1.5" fill="#19c8b0"/>
        </svg>
      </div>
      <h1>Hôm nay bạn muốn tìm hiểu doanh nghiệp nào?</h1>
      <p>Hỏi về số liệu tài chính, nội dung báo cáo thường niên, hoặc quan hệ giữa các doanh nghiệp. Trợ lý tự chọn nguồn dữ liệu phù hợp.</p>
      <div class="suggest" id="suggest"></div>
    </div>`;
  renderSuggestions();
}

async function openSession(id) {
  if (busy) return;
  const data = await (await fetch('/api/sessions/' + encodeURIComponent(id))).json();
  currentSession = id;
  thread.innerHTML = '';
  if (!data.messages || !data.messages.length) {
    renderWelcome();
  } else {
    for (const m of data.messages) {
      if (m.role === 'user') {
        addUser(m.content);
      } else {
        const body = addBot();
        // Ghi đè cả khối nên khung "đang chạy" của addBot cũng mất. Lượt cũ không còn dấu vết các bước.
        const meta = m.meta || {};
        if (meta.stopped) {
          renderStopped(body, m.content);
        } else {
          body.innerHTML = md(m.content);
          addExtras(body, m.content, { charts: meta.charts, period: meta.data_period });
        }
      }
    }
  }
  renderSessions();
  scrollDown(true);
}

async function deleteSession(id) {
  await fetch('/api/sessions/' + encodeURIComponent(id), { method: 'DELETE' });
  if (id === currentSession) {
    currentSession = null;
    thread.innerHTML = '';
    renderWelcome();
  }
  await loadSessions();
}

SB.list?.addEventListener('click', (e) => {
  const del = e.target.closest('[data-del]');
  if (del) { deleteSession(del.dataset.del); return; }
  const edit = e.target.closest('[data-rename]');
  if (edit) { startRename(edit.dataset.rename); return; }
  const item = e.target.closest('.sb-item');
  if (item && item.dataset.id !== renaming) openSession(item.dataset.id);
});

let searchTimer = 0;
$('#sbSearch').addEventListener('input', (e) => {
  searchText = e.target.value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadSessions, searchText ? 220 : 0);
});

SB.newBtn?.addEventListener('click', () => { if (!busy) startNew(); });
SB.toggle?.addEventListener('click', () => {
  const narrow = window.matchMedia('(max-width:900px)').matches;
  document.body.classList.toggle(narrow ? 'sb-on' : 'sb-off');
});

loadSessions();
