/* FinGraph — vẽ biểu đồ kèm câu trả lời.
 *
 * Số tới từ máy chủ, dựng bằng mã lệnh từ kết quả công cụ (src/agent/chart_data.py). Tệp này chỉ vẽ,
 * không tính và không đọc số từ chữ của câu trả lời.
 *
 * Tự viết bằng SVG thay vì thêm thư viện: chỉ có ba dạng, và trang cam kết không tải gì từ bên ngoài.
 * Mọi nhãn đi vào trang bằng textContent, không qua innerHTML: tên doanh nghiệp là dữ liệu ngoài.
 */

'use strict';

window.FinCharts = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  const REDUCED = matchMedia('(prefers-reduced-motion:reduce)').matches;

  const svg = (tag, attrs = {}, text) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const html = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  };

  /* Số chữ số lẻ theo độ lớn: 70.113 · 416,2 · 13,37. */
  function fmt(value, unit) {
    if (value === null || value === undefined) return '—';
    const v = value / unit.divisor;
    const digits = Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1 : 2;
    return v.toLocaleString('vi-VN', { maximumFractionDigits: digits });
  }
  const short = (value, unit) => (unit.label === '%' ? `${fmt(value, unit)}%` : fmt(value, unit));
  const withUnit = (value, unit) => {
    if (value === null || value === undefined) return 'không có số liệu';
    return unit.label === '%' ? short(value, unit) : `${fmt(value, unit)} ${unit.label}`;
  };

  /* Vạch chia tròn số, luôn gồm số 0: cột không bắt đầu từ 0 làm chênh lệch nhỏ trông thành lớn. */
  function scaleTicks(values, unit) {
    const nums = values.filter((v) => v !== null).map((v) => v / unit.divisor);
    const lo = Math.min(0, ...nums);
    const hi = Math.max(0, ...nums);
    const raw = ((hi - lo) || 1) / 4;
    const base = 10 ** Math.floor(Math.log10(raw));
    const step = base * [1, 2, 2.5, 5, 10].find((m) => m * base >= raw - 1e-12);
    const from = Math.floor(lo / step + 1e-9);
    const to = Math.max(Math.ceil(hi / step - 1e-9), from + 1);
    return Array.from({ length: to - from + 1 }, (_, i) => (from + i) * step);
  }
  const tickText = (t) => t.toLocaleString('vi-VN', { maximumFractionDigits: 2 });
  /* Đo bằng chính phông của trang. Ước theo số ký tự thì mã toàn chữ hoa ("MBB") bị cắt mất mép. */
  const ruler = document.createElement('canvas').getContext('2d');
  function textWidth(s, size = 12) {
    ruler.font = `600 ${size}px ${getComputedStyle(document.body).fontFamily}`;
    return Math.ceil(ruler.measureText(String(s)).width);
  }

  function wrap(label, width, size = 12) {
    const lines = [''];
    for (const word of String(label).split(' ')) {
      const last = lines[lines.length - 1];
      const next = last ? `${last} ${word}` : word;
      if (!last || textWidth(next, size) <= width) lines[lines.length - 1] = next;
      else lines.push(word);
    }
    return lines;
  }

  /* Cột bo góc ở đầu mang số liệu, vuông ở đường gốc. */
  function bar(x, y, w, h, side) {
    const r = Math.min(4, w / 2, h / 2);
    const R = x + w, B = y + h;
    if (side === 'up') return `M${x},${B}V${y + r}Q${x},${y} ${x + r},${y}H${R - r}Q${R},${y} ${R},${y + r}V${B}Z`;
    if (side === 'down') return `M${x},${y}V${B - r}Q${x},${B} ${x + r},${B}H${R - r}Q${R},${B} ${R},${B - r}V${y}Z`;
    if (side === 'right') return `M${x},${y}H${R - r}Q${R},${y} ${R},${y + r}V${B - r}Q${R},${B} ${R - r},${B}H${x}Z`;
    return `M${R},${y}H${x + r}Q${x},${y} ${x},${y + r}V${B - r}Q${x},${B} ${x + r},${B}H${R}Z`;
  }

  // ───────────────────────────────────────────── cột và đường: trục ngang là năm hoặc chỉ tiêu

  function drawVertical(c, W) {
    const ticks = scaleTicks(c.series.flatMap((s) => s.values), c.unit);
    const lo = ticks[0], hi = ticks[ticks.length - 1];
    const lines = c.form === 'lines';
    const top = 22, plot = 190;
    const left = Math.max(...ticks.map((t) => textWidth(tickText(t)))) + 12;
    const y = (v) => top + plot * (1 - (v / c.unit.divisor - lo) / (hi - lo));
    // Tên ở cuối đường, chỉ khi mọi đường tới năm cuối và các đầu đường cách nhau đủ xa; không thì
    // chú giải đã đủ, và biểu đồ khỏi chừa chỗ trống bên phải.
    const ends = lines ? c.series.map((s) => ({ name: s.name, v: s.values[s.values.length - 1] })) : [];
    const spread = ends.filter((e) => e.v !== null).map((e) => y(e.v)).sort((a, b) => a - b);
    const named = spread.length === ends.length && spread.every((v, k) => !k || v - spread[k - 1] >= 16);
    const right = lines && named ? Math.max(...ends.map((e) => textWidth(e.name, 12.5))) + 4 : 4;
    const band = (W - left - right) / c.x.length;
    const years = c.x.every((x) => /^\d{4}$/.test(x));
    const labels = c.x.map((x) => (years ? [x] : wrap(x, band - 8)));
    const H = top + plot + 14 + 15 * Math.max(...labels.map((l) => l.length));
    const cx = (i) => left + band * (i + 0.5);
    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H });

    for (const t of ticks) {
      const ty = y(t * c.unit.divisor);
      root.append(svg('line', { x1: left, x2: W - right, y1: ty, y2: ty, class: t === 0 ? 'ax' : 'gl' }),
        svg('text', { x: left - 8, y: ty + 4, 'text-anchor': 'end', class: 'tk' }, tickText(t)));
    }
    // Năm chật quá thì bỏ bớt nhãn, luôn giữ năm cuối.
    const every = years ? Math.ceil((textWidth('2025') * 1.35) / band) : 1;
    labels.forEach((ls, i) => {
      if ((c.x.length - 1 - i) % every) return;
      const t = svg('text', { x: cx(i), y: top + plot + 20, 'text-anchor': 'middle', class: 'tk' });
      ls.forEach((l, k) => t.append(svg('tspan', { x: cx(i), dy: k ? 15 : 0 }, l)));
      root.append(t);
    });

    const cross = svg('line', { y1: top, y2: top + plot, class: 'cross', visibility: 'hidden' });
    const groups = c.x.map(() => []);
    const peak = c.x.map((_, i) => Math.min(...c.series.map((s) => (s.values[i] === null ? top + plot : y(s.values[i])))));

    if (lines) {
      root.append(cross);
      c.series.forEach((s, k) => {
        let d = '', pen = false;
        s.values.forEach((v, i) => {
          if (v === null) { pen = false; return; }
          d += `${pen ? 'L' : 'M'}${cx(i)},${y(v)}`;
          pen = true;
        });
        root.append(svg('path', { d, class: `ln s${k + 1}` }));
      });
      c.series.forEach((s, k) => {
        const last = s.values.findLastIndex((v) => v !== null);
        s.values.forEach((v, i) => {
          if (v === null) return;
          // Điểm lẻ loi giữa hai năm trống không có đoạn thẳng nào đi qua: phải có chấm mới thấy.
          const alone = (s.values[i - 1] ?? null) === null && (s.values[i + 1] ?? null) === null;
          const dot = svg('circle', { cx: cx(i), cy: y(v), r: 5, class: `mk s${k + 1}` });
          if (i !== last && !alone) { dot.setAttribute('visibility', 'hidden'); groups[i].push(dot); }
          root.append(dot);
        });
      });
      if (named) {
        for (const e of ends) root.append(svg('text', { x: cx(c.x.length - 1) + 10, y: y(e.v) + 4, class: 'lb' }, e.name));
      }
    } else {
      const n = c.series.length;
      const w = Math.max(2, Math.min(24, (band * 0.74 - 2 * (n - 1)) / n));
      const start = (i) => cx(i) - (n * w + 2 * (n - 1)) / 2;
      const zero = y(0);
      c.series.forEach((s, k) => s.values.forEach((v, i) => {
        if (v === null) return;
        const vy = y(v);
        const p = svg('path', {
          d: bar(start(i) + k * (w + 2), Math.min(vy, zero), w, Math.max(Math.abs(vy - zero), 1), v < 0 ? 'down' : 'up'),
          class: `br s${k + 1} ${v < 0 ? 'neg' : 'pos'}`, style: `--i:${i}`,
        });
        groups[i].push(p);
        root.append(p);
      }));
      // Một nhãn mỗi nhóm, đặt trên cột cao nhất nên không đè cột bên cạnh. Trục năm chỉ ghi năm cuối.
      c.x.forEach((_, i) => {
        if (years && i !== c.x.length - 1) return;
        let best = -1;
        c.series.forEach((s, k) => {
          if (s.values[i] !== null && (best < 0 || s.values[i] > c.series[best].values[i])) best = k;
        });
        if (best < 0 || c.series[best].values[i] < 0) return;
        const value = c.series[best].values[i];
        const text = short(value, c.unit);
        const half = textWidth(text, 12.5) / 2 + 2;
        const lx = Math.max(left + half, Math.min(W - half, start(i) + best * (w + 2) + w / 2));
        root.append(svg('text', { x: lx, y: y(value) - 7, 'text-anchor': 'middle', class: 'lb' }, text));
      });
    }

    const show = (i) => {
      groups.forEach((g, k) => g.forEach((el) => {
        if (lines) el.setAttribute('visibility', k === i ? 'visible' : 'hidden');
        else el.classList.toggle('dim', i >= 0 && k !== i);
      }));
      cross.setAttribute('visibility', lines && i >= 0 ? 'visible' : 'hidden');
      if (i >= 0) { cross.setAttribute('x1', cx(i)); cross.setAttribute('x2', cx(i)); }
    };
    const at = (px) => (px < left - 4 || px > W - right + 8 ? -1
      : Math.max(0, Math.min(c.x.length - 1, Math.floor((px - left) / band))));
    return { root, show, at, anchor: (i) => [cx(i), peak[i]] };
  }

  // ───────────────────────────────────────────── thanh ngang: xếp hạng

  function drawBars(c, W) {
    const values = c.series[0].values;
    const lo = Math.min(0, ...values) / c.unit.divisor;
    const hi = c.max ?? Math.max(0, ...values) / c.unit.divisor;
    const names = c.x.map((x) => wrap(x, Math.min(150, W * 0.34), 13));
    const left = Math.max(...names.flat().map((l) => textWidth(l, 13))) + 12;
    const right = Math.max(...values.map((v) => textWidth(fmt(v, c.unit), 13))) + 12;
    const row = 32, H = row * c.x.length + 4;
    const px = (v) => left + (W - left - right) * ((v / c.unit.divisor - lo) / ((hi - lo) || 1));
    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H });
    const zero = px(0);
    const bars = values.map((v, i) => {
      const mid = i * row + row / 2 + 2;
      const label = svg('text', { x: left - 10, y: mid + 4.5 - (names[i].length - 1) * 7, 'text-anchor': 'end', class: 'nm' });
      names[i].forEach((l, k) => label.append(svg('tspan', { x: left - 10, dy: k ? 14 : 0 }, l)));
      const p = svg('path', {
        d: bar(Math.min(px(v), zero), mid - 9, Math.max(Math.abs(px(v) - zero), 1), 18, v < 0 ? 'left' : 'right'),
        class: `br s1 ${v < 0 ? 'lneg' : 'lpos'}`, style: `--i:${i}`,
      });
      root.append(label, p, svg('text', { x: Math.max(px(v), zero) + 8, y: mid + 4.5, class: 'lb' }, short(v, c.unit)));
      return p;
    });
    root.append(svg('line', { x1: zero, x2: zero, y1: 2, y2: H - 2, class: 'ax' }));
    return {
      root,
      show: (i) => bars.forEach((b, k) => b.classList.toggle('dim', i >= 0 && k !== i)),
      at: (_x, y) => { const i = Math.floor((y - 2) / row); return i >= 0 && i < c.x.length ? i : -1; },
      anchor: (i) => [(px(values[i]) + zero) / 2, i * row + 6],
    };
  }

  // ───────────────────────────────────────────── khung chung

  function dataTable(c) {
    const box = html('details', 'chart-data');
    box.append(html('summary', '', 'Xem bảng số'));
    const head = html('tr');
    head.append(html('th', '', c.x_label));
    for (const s of c.series) {
      head.append(html('th', 'num', `${c.form === 'bars' ? 'Giá trị' : s.name} (${c.unit.label})`));
    }
    const thead = html('thead');
    thead.append(head);
    const body = html('tbody');
    c.x.forEach((x, i) => {
      const tr = html('tr');
      tr.append(html('td', '', c.x_names ? `${x} · ${c.x_names[i]}` : x));
      for (const s of c.series) tr.append(html('td', 'num', fmt(s.values[i], c.unit)));
      body.append(tr);
    });
    const table = html('table');
    table.append(thead, body);
    box.append(table);
    return box;
  }

  function legend(c) {
    const box = html('div', 'chart-legend');
    c.series.forEach((s, k) => {
      const item = html('span');
      item.append(html('i', `${c.form === 'lines' ? 'key-line' : 'key-box'} s${k + 1}`), document.createTextNode(s.name));
      if (s.full_name) item.title = s.full_name;
      box.append(item);
    });
    return box;
  }

  function card(c) {
    const fig = html('figure', 'chart');
    const cap = html('figcaption');
    cap.append(html('span', 'chart-title', c.title), html('span', 'chart-unit', `Đơn vị: ${c.unit.label}`));
    fig.append(cap);
    if (c.series.length > 1) fig.append(legend(c));

    const plot = html('div', 'chart-plot');
    plot.tabIndex = 0;
    plot.setAttribute('role', 'group');
    plot.setAttribute('aria-label', `Biểu đồ: ${c.title}. Đơn vị ${c.unit.label}. Dùng phím mũi tên để đọc từng mốc, hoặc mở bảng số bên dưới.`);
    const tip = html('div', 'chart-tip');
    tip.setAttribute('role', 'status');
    tip.hidden = true;
    fig.append(plot);

    const foot = [...(c.notes || []), c.source ? `Nguồn: ${c.source}.` : ''].filter(Boolean);
    if (foot.length) fig.append(html('p', 'chart-note', foot.join(' ')));
    fig.append(dataTable(c));

    let view = null, active = -1, width = 0;
    const select = (i) => {
      if (i === active || !view) return;
      active = i;
      view.show(i);
      tip.hidden = i < 0;
      if (i < 0) return;
      tip.replaceChildren(html('div', 'tip-x', c.x_names ? c.x_names[i] : c.x[i]));
      c.series.forEach((s, k) => {
        const row = html('div', 'tip-row');
        row.append(html('i', `key-line s${k + 1}`), html('b', '', withUnit(s.values[i], c.unit)));
        if (c.form !== 'bars') row.append(html('span', '', s.name));
        tip.append(row);
      });
      const [ax, ay] = view.anchor(i);
      const tw = tip.offsetWidth, th = tip.offsetHeight;
      tip.style.left = `${Math.max(0, Math.min(width - tw, ax - tw / 2))}px`;
      tip.style.top = `${ay - th - 26}px`;
    };
    const draw = () => {
      const next = Math.floor(plot.clientWidth);
      if (!next || next === width) return;
      const first = !width;
      select(-1);
      width = next;
      view = (c.form === 'bars' ? drawBars : drawVertical)(c, width);
      view.root.setAttribute('aria-hidden', 'true');
      if (first && !REDUCED) view.root.classList.add('enter');
      plot.replaceChildren(view.root, tip);
    };
    const follow = (e) => {
      const r = plot.getBoundingClientRect();
      if (view) select(view.at(e.clientX - r.left, e.clientY - r.top));
    };
    plot.addEventListener('pointermove', follow);
    plot.addEventListener('pointerdown', follow);
    plot.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') select(-1); });
    plot.addEventListener('blur', () => select(-1));
    plot.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') select(-1);
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      const end = c.x.length - 1;
      select(active < 0 ? (step > 0 ? 0 : end) : Math.max(0, Math.min(end, active + step)));
    });
    new ResizeObserver(draw).observe(plot);
    return fig;
  }

  /* Một biểu đồ hỏng không được kéo câu trả lời hỏng theo. */
  function render(items) {
    const box = document.createDocumentFragment();
    for (const item of items || []) {
      try { box.append(card(item)); } catch (err) { console.error('Không vẽ được biểu đồ', err); }
    }
    return box;
  }

  return { render };
})();
