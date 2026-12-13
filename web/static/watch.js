/* Trang theo dõi & cảnh báo — gọi các điểm cuối /api/watch (web/server.py). */

const $ = (s) => document.querySelector(s);

/* Mọi thứ đi vào innerHTML đều phải qua đây trước — tên doanh nghiệp và nội dung cảnh báo
 * đến từ dữ liệu bên ngoài. */
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const SEV = { cao: 'Cao', vua: 'Vừa', thap: 'Thấp' };

function when(ts) {
  if (!ts) return 'chưa lần nào';
  return new Date(ts * 1000).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' });
}

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return res.json();
}

function renderList(items) {
  $('#listTitle').textContent = items.length ? `Đang theo dõi ${items.length} doanh nghiệp` : 'Đang theo dõi';
  $('#checkBtn').disabled = !items.length;
  if (!items.length) {
    $('#list').innerHTML = '<p class="empty">Chưa theo dõi doanh nghiệp nào. Thêm ở ô phía trên.</p>';
    return;
  }
  $('#list').innerHTML = `<table>
    <thead><tr><th>Mã</th><th>Doanh nghiệp</th><th class="hide-sm">Kiểm tra lần cuối</th><th></th></tr></thead>
    <tbody>${items.map((r) => `<tr>
      <td class="t">${esc(r.ticker)}</td><td>${esc(r.company)}</td>
      <td class="hide-sm">${esc(when(r.last_checked))}</td>
      <td><button class="rm" type="button" data-ticker="${esc(r.ticker)}" title="Bỏ theo dõi">Bỏ</button></td>
    </tr>`).join('')}</tbody></table>`;
}

function renderAlerts(alerts) {
  if (!alerts.length) {
    $('#alerts').innerHTML = '<p class="empty">Không có thay đổi nào trong 30 ngày qua.</p>';
    return;
  }
  $('#alerts').innerHTML = alerts.map((a) => `<div class="alert">
    <div class="top"><span class="sev sev-${esc(a.severity)}">${esc(SEV[a.severity] || a.severity)}</span>
      <span class="title"><b>${esc(a.ticker)}</b> — ${esc(a.title)}</span></div>
    <div class="meta">${esc(when(a.created_at))}</div>
    ${a.detail ? `<div class="detail">${esc(a.detail)}</div>` : ''}
  </div>`).join('');
}

async function load() {
  try {
    const data = await api('/api/watch');
    renderList(data.items || []);
    renderAlerts(data.alerts || []);
  } catch (err) {
    $('#list').innerHTML = `<p class="empty">Không tải được danh sách (${esc(err.message)}). Kiểm tra máy chủ còn chạy không.</p>`;
    $('#alerts').innerHTML = '';
  }
}

async function add(company) {
  const msg = $('#addMsg');
  msg.className = 'msg';
  msg.textContent = 'Đang thêm và chụp ảnh nền…';
  $('#addBtn').disabled = true;
  try {
    const r = await api('/api/watch', { method: 'POST', body: JSON.stringify({ company }) });
    if (r.status === 'ok') {
      msg.textContent = r.already_watched
        ? `${r.ticker} — ${r.company} đã có trong danh sách.`
        : `Đã theo dõi ${r.ticker} — ${r.company}. Đã lưu ảnh nền; thay đổi sẽ được báo từ lần kiểm tra sau.`;
      $('#company').value = '';
    } else if (r.status === 'ambiguous') {
      // Không tự chọn khi tên mơ hồ — đúng nguyên tắc của cả hệ thống.
      msg.className = 'msg err';
      // Gửi lại MÃ cho bên Việt Nam ("ACB.VN" là duy nhất), TÊN ĐẦY ĐỦ cho bên Mỹ: mã trần
      // "ACB" vốn mơ hồ (Aurora Cannabis / ngân hàng ACB), gửi lại nó chỉ nhận lại câu hỏi cũ.
      const opts = r.options || [];
      msg.innerHTML = `“${esc(company)}” khớp nhiều doanh nghiệp — chọn đúng mã:
        <div class="opts">${opts.map((o) => {
          const pick = o.market === 'VN' ? o.ticker : (o.company || o.ticker);
          return `<button type="button" data-pick="${esc(pick)}">${esc(o.ticker)} — ${esc(o.company || '')}</button>`;
        }).join('')}</div>`;
    } else if (r.status === 'backend_unavailable') {
      msg.className = 'msg err';
      msg.textContent = 'Cơ sở dữ liệu tạm thời không truy cập được — thử lại sau.';
    } else {
      msg.className = 'msg err';
      msg.textContent = `Không tìm thấy doanh nghiệp “${company}” trong dữ liệu.`;
    }
  } catch (err) {
    msg.className = 'msg err';
    msg.textContent = 'Không thêm được: ' + err.message;
  } finally {
    $('#addBtn').disabled = false;
    load();
  }
}

$('#addForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const v = $('#company').value.trim();
  if (v) add(v);
});

$('#addMsg').addEventListener('click', (e) => {
  const t = e.target.closest('[data-pick]');
  if (t) add(t.dataset.pick);
});

$('#list').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-ticker]');
  if (!b) return;
  b.disabled = true;
  try { await api('/api/watch/' + encodeURIComponent(b.dataset.ticker), { method: 'DELETE' }); } catch (_) { /* tải lại vẫn cho thấy trạng thái thật */ }
  load();
});

$('#checkBtn').addEventListener('click', async () => {
  const msg = $('#checkMsg');
  msg.className = 'msg';
  msg.textContent = 'Đang kiểm tra…';
  $('#checkBtn').disabled = true;
  try {
    const s = await api('/api/watch/check', { method: 'POST' });
    const fails = (s.failures || []).length;
    msg.textContent = `Đã kiểm tra ${s.checked} mã · ${s.changes_total} thay đổi` + (fails ? ` · ${fails} mã lỗi` : '') + '.';
    if (fails) msg.className = 'msg err';
  } catch (err) {
    msg.className = 'msg err';
    msg.textContent = 'Kiểm tra không thành công: ' + err.message;
  } finally {
    load();
  }
});

load();
