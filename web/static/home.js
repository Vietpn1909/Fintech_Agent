/* FinGraph — trang chủ.
 *
 * Ba việc: đổ số liệu thật vào trang, hiện đèn trạng thái hệ thống, và chạy phần chuyển động.
 *
 * Chuyển động ở đây chỉ là lớp phủ: HTML đã đọc được trọn vẹn khi tắt JS, và lỗi ở phần này
 * không được làm mất số liệu hay đèn trạng thái. Bật "giảm chuyển động" thì mọi thứ đứng yên.
 */

'use strict';

const $ = (s) => document.querySelector(s);
const nf = new Intl.NumberFormat('vi-VN');
const nf2 = new Intl.NumberFormat('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// ══════════════════════════════════════════════ số liệu thật

async function loadStats() {
  try {
    const r = await fetch('/api/stats');
    if (!r.ok) throw new Error('stats ' + r.status);
    const s = await r.json();

    const values = {
      companies: s.companies,
      // Ba con số tách bạch thay vì một tổng gộp. `companies` là tổng số node Company,
      // trong đó có cả những tổ chức chỉ ĐƯỢC NHẮC TỚI trong hồ sơ (Samsung, OpenAI,
      // Azure) — chúng không niêm yết và không có số liệu, nên không được đem ra làm
      // con số quảng bá năng lực.
      companies_us: s.companies_us,
      companies_vn: s.companies_vn,
      companies_listed: s.companies_listed,
      financial_years: s.financial_years,
      text_chunks: s.text_chunks,
      knowledge_edges: s.knowledge_edges,
      relation_types: s.relation_types,
      tier_graph: s.tiers.graph,
      // Tách hai nguồn: đồ thị trích từ hồ sơ 10-K (thưa, giàu ngữ nghĩa) và đồ thị
      // sở hữu lấy từ dữ liệu có cấu trúc (dày, chỉ nói ai nắm bao nhiêu của ai).
      // Gộp làm một con số là ngầm khoe phần đắt tiền lớn gấp 17 lần thực tế.
      tier_graph_filings: s.tiers.graph_from_filings,
      tier_graph_ownership: s.tiers.graph_from_ownership,
      ownership_edges: s.ownership_edges,
    };
    // Trang HTML có sẵn số dự phòng để vẫn đọc được khi backend chưa chạy — ở đây chỉ
    // ghi đè bằng số THẬT lấy từ Neo4j và Qdrant.
    for (const [key, val] of Object.entries(values)) {
      if (val == null) continue;
      document.querySelectorAll(`[data-stat="${key}"]`)
        .forEach((el) => { el.textContent = nf.format(val); });
    }
    if (s.model) $('#modelName').textContent = s.model;
    // Tên mô hình và nơi chạy lấy từ cấu hình máy chủ: đổi nhà cung cấp không phải sửa trang.
    if (s.model) {
      const where = s.llm_provider ? ` qua ${s.llm_provider}` : '';
      document.querySelectorAll('[data-llm]').forEach((el) => { el.textContent = s.model + where; });
      document.querySelectorAll('[data-llm-model]').forEach((el) => { el.textContent = s.model; });
    }
    if (s.llm_provider) document.querySelectorAll('[data-llm-provider]').forEach((el) => { el.textContent = s.llm_provider; });
  } catch (_) { /* trang giới thiệu vẫn phải đọc được khi Docker chưa bật */ }
}

// ══════════════════════════════════════════════ đèn trạng thái

async function loadHealth() {
  const box = $('#status');
  const paint = (cls, text, title) => {
    box.innerHTML = `<span class="dot ${cls}"></span><span>${text}</span>`;
    box.title = title || '';
  };
  try {
    const h = await (await fetch('/api/health')).json();
    if (h.ready) { paint('dot-ok', 'sẵn sàng', 'Neo4j, Qdrant và mô hình ngôn ngữ đều phản hồi'); return; }

    const down = [];
    if (!h.neo4j) down.push('Neo4j');
    if (!h.qdrant) down.push('Qdrant');
    // Chỉ nhắc LM Studio khi máy chủ đang dùng nó; dùng dịch vụ ngoài thì lỗi là ở khóa hoặc mạng.
    const llmName = h.llm_local === false ? 'mô hình ngôn ngữ' : 'LM Studio';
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

// ══════════════════════════════════════════════ thanh điều hướng

/* Đổ bóng chỉ xuất hiện khi trang đã cuộn — ở đỉnh trang thanh nav phải hòa vào nền.
 * passive:true báo cho trình duyệt biết listener này không gọi preventDefault, nhờ đó
 * nó không phải chờ ta xử lý xong mới cuộn tiếp. */
const nav = $('#nav');
const onScroll = () => nav.classList.toggle('scrolled', window.scrollY > 8);
window.addEventListener('scroll', onScroll, { passive: true });
onScroll();

// ══════════════════════════════════════════════ hiện dần khi cuộn tới

function setupReveal() {
  const items = [...document.querySelectorAll('[data-reveal]')];
  // Thẻ cùng một hàng hiện lệch nhau một nhịp, tính từ vị trí trong nhóm anh em.
  for (const el of items) {
    const siblings = [...el.parentElement.children].filter((c) => c.hasAttribute('data-reveal'));
    el.style.setProperty('--d', Math.min(siblings.indexOf(el), 5));
  }
  const pipeline = $('#pipeline');
  if (REDUCED || !('IntersectionObserver' in window)) {
    items.forEach((el) => el.classList.add('in'));
    pipeline?.classList.add('in');
    return;
  }
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      e.target.classList.add('in');
      io.unobserve(e.target);
    }
  }, { threshold: 0.12, rootMargin: '0px 0px -6% 0px' });
  items.forEach((el) => io.observe(el));
  if (pipeline) io.observe(pipeline);
}

// ══════════════════════════════════════════════ số đếm lên

const easeOut = (t) => 1 - Math.pow(1 - t, 4);

function countTo(el, target, ms = 1300) {
  const start = performance.now();
  el.classList.add('counted');
  const frame = (now) => {
    const t = Math.min(1, (now - start) / ms);
    // Khung cuối luôn ghi ĐÚNG số thật, không phải số đã nhân với hệ số làm mượt.
    el.textContent = t < 1 ? nf.format(Math.round(target * easeOut(t))) : nf.format(target);
    if (t < 1) requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

function setupCounters() {
  const items = [...document.querySelectorAll('[data-count]')];
  const parse = (el) => Number(el.textContent.replace(/\D/g, ''));
  if (REDUCED || !('IntersectionObserver' in window)) {
    items.forEach((el) => el.classList.add('counted'));
    return;
  }
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      io.unobserve(e.target);
      const target = parse(e.target);
      if (Number.isFinite(target) && target > 0) countTo(e.target, target);
      else e.target.classList.add('counted');
    }
  }, { threshold: 0.4 });
  items.forEach((el) => io.observe(el));
}

// ══════════════════════════════════════════════ vùng sáng theo con trỏ

function setupSpotlight() {
  if (REDUCED || !window.matchMedia('(hover: hover)').matches) return;
  document.addEventListener('pointermove', (e) => {
    const card = e.target.closest?.('.spot');
    if (!card) return;
    const r = card.getBoundingClientRect();
    card.style.setProperty('--mx', `${e.clientX - r.left}px`);
    card.style.setProperty('--my', `${e.clientY - r.top}px`);
  }, { passive: true });
}

// ══════════════════════════════════════════════ màn minh họa câu trả lời

/* Lặp qua vài ví dụ thật: gõ câu hỏi, các bước sáng dần, số đếm lên, đóng dấu khớp nguồn.
 *
 * Tạm dừng khi người dùng bấm nút dừng, khi cuộn khỏi màn hình và khi chuyển tab. Nút dừng là bắt
 * buộc: nội dung tự chuyển động quá năm giây phải có cách dừng lại. */
function setupDemo() {
  const root = $('#demo');
  const raw = $('#demoData');
  if (!root || !raw || REDUCED) return;

  let examples;
  try { examples = JSON.parse(raw.textContent); } catch (_) { return; }
  if (!Array.isArray(examples) || !examples.length) return;

  const q = $('#demoQ');
  const qText = $('#demoQText');
  const steps = [...$('#demoSteps').children];
  const rows = [...$('#demoRows').children];
  const source = $('#demoSource');
  const stamp = $('#demoStamp');
  const toggle = $('#demoToggle');

  let paused = false;
  let onScreen = true;

  // Cả nhịp thời gian đi qua hàm này, nên dừng ở đâu cũng đứng lại đúng chỗ đó rồi chạy tiếp.
  const running = () => !paused && onScreen && !document.hidden;
  const wait = async (ms) => {
    let left = ms;
    while (left > 0) {
      const slice = Math.min(left, 60);
      await new Promise((r) => setTimeout(r, slice));
      if (running()) left -= slice;
    }
  };

  const reset = () => {
    steps.forEach((s) => s.classList.remove('done'));
    rows.forEach((r) => r.classList.add('off'));
    source.classList.add('off');
    stamp.classList.add('off');
    stamp.classList.remove('hit');
    qText.textContent = '';
  };

  const countRow = async (row, data) => {
    const value = row.querySelector('[data-demo-value]');
    row.querySelector('.demo-label').textContent = data.label;
    row.querySelector('[data-demo-unit]').textContent = data.unit;
    value.textContent = nf2.format(0);
    row.classList.remove('off');
    const total = 700;
    for (let spent = 0; spent < total; spent += 40) {
      value.textContent = nf2.format(data.value * easeOut(spent / total));
      await wait(40);
    }
    value.textContent = nf2.format(data.value);
  };

  const play = async (ex) => {
    reset();
    await wait(300);
    q.classList.add('typing');
    for (const ch of ex.q) {
      qText.textContent += ch;
      await wait(26);
    }
    q.classList.remove('typing');
    await wait(240);
    for (const s of steps) {
      s.classList.add('done');
      await wait(340);
    }
    for (let i = 0; i < rows.length; i++) await countRow(rows[i], ex.rows[i]);
    source.textContent = ex.source;
    source.classList.remove('off');
    await wait(180);
    stamp.classList.remove('off');
    stamp.classList.add('hit');
    await wait(3400);
  };

  toggle.hidden = false;
  toggle.addEventListener('click', () => {
    paused = !paused;
    toggle.setAttribute('aria-pressed', String(paused));
    const label = paused ? 'Tiếp tục chuyển động' : 'Tạm dừng chuyển động';
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
    toggle.querySelector('[data-icon="pause"]').toggleAttribute('hidden', paused);
    toggle.querySelector('[data-icon="play"]').toggleAttribute('hidden', !paused);
    document.documentElement.classList.toggle('motion-paused', paused);
  });

  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; }, { threshold: 0.1 }).observe(root);
  }

  (async () => {
    // Ví dụ đầu đã nằm sẵn trong HTML: để người đọc thấy trọn một lượt rồi mới bắt đầu lặp.
    await wait(2600);
    for (let i = 1; ; i++) await play(examples[i % examples.length]);
  })();
}

// ══════════════════════════════════════════════ khởi động

setupReveal();
setupSpotlight();
setupDemo();
// Đếm số sau khi đã có số thật. API hỏng thì đếm tới số dự phòng trong HTML.
loadStats().finally(setupCounters);
loadHealth();
setInterval(loadHealth, 30000);
