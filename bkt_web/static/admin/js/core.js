/* TokMatrix Admin — lõi: API client, router theo URL, khung trang, các thành phần giao diện dùng chung.
 *
 * Mỗi trang là một file trong js/pages/ gọi App.page({...}). Router đọc location.hash (#/trang/phần-con?x=1),
 * nên reload hay Back/Forward luôn mở đúng trang. Hẹn giờ/poll tạo qua ctx.every() tự dừng khi rời trang.
 */
(function () {
  'use strict';

  // ------------------------------------------------------------------ tiện ích
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function h(html) {
    const t = document.createElement('template');
    t.innerHTML = html.trim();
    return t.content.childElementCount === 1 ? t.content.firstElementChild : t.content;
  }

  const toDate = (v) => {
    if (v == null || v === '' || v === 0) return null;
    if (typeof v === 'number') return new Date(v < 1e12 ? v * 1000 : v);
    const d = new Date(v);
    return isNaN(d) ? null : d;
  };
  const fmt = {
    num: (n) => (Number(n) || 0).toLocaleString('vi-VN'),
    money: (n, cur = '') => `${(Number(n) || 0).toLocaleString('vi-VN', { maximumFractionDigits: 2 })}${cur ? ' ' + cur : ''}`,
    time(v) {
      const d = toDate(v);
      return d ? d.toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }) : '—';
    },
    date(v) { const d = toDate(v); return d ? d.toLocaleDateString('vi-VN') : '—'; },
    ago(v) {
      const d = toDate(v);
      if (!d) return '—';
      const s = Math.round((Date.now() - d.getTime()) / 1000);
      const a = Math.abs(s), sign = s < 0 ? 'nữa' : 'trước';
      if (a < 60) return s < 0 ? 'sắp tới' : 'vừa xong';
      if (a < 3600) return `${Math.round(a / 60)} phút ${sign}`;
      if (a < 86400) return `${Math.round(a / 3600)} giờ ${sign}`;
      return `${Math.round(a / 86400)} ngày ${sign}`;
    },
    dur(sec) {
      sec = Math.round(Number(sec) || 0);
      if (sec < 60) return `${sec}s`;
      if (sec < 3600) return `${Math.floor(sec / 60)}m${String(sec % 60).padStart(2, '0')}s`;
      return `${Math.floor(sec / 3600)}h${String(Math.floor(sec % 3600 / 60)).padStart(2, '0')}m`;
    },
    bytes(n) {
      n = Number(n) || 0;
      const u = ['B', 'KB', 'MB', 'GB', 'TB'];
      let i = 0;
      while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
      return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
    },
    short: (s, n = 60) => { s = String(s ?? ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; },
  };

  // ------------------------------------------------------------------ API
  class ApiError extends Error {
    constructor(status, message, data) { super(message); this.status = status; this.data = data; }
  }

  // Thanh tiến trình trên cùng: hiện khi có request đang chạy quá 150 ms (request nhanh không nháy).
  let inflight = 0, barTimer = null, background = 0; // background > 0: đang chạy poll/huy hiệu, không hiện thanh
  function busy(delta) {
    inflight = Math.max(0, inflight + delta);
    const bar = document.getElementById('top-progress');
    if (!bar) return;
    clearTimeout(barTimer);
    if (inflight) barTimer = setTimeout(() => bar.classList.add('on'), 150);
    else { bar.classList.remove('on'); }
  }

  async function request(method, path, body, opts = {}) {
    if (opts.quiet || background) return requestRaw(method, path, body, opts);
    busy(1);
    try { return await requestRaw(method, path, body, opts); } finally { busy(-1); }
  }

  async function requestRaw(method, path, body, opts = {}) {
    const init = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin', signal: opts.signal };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(path, init); }
    catch (e) { if (e.name === 'AbortError') throw e; throw new ApiError(0, 'Không kết nối được máy chủ'); }
    if (res.status === 401) {
      location.href = '/login?next=' + encodeURIComponent(location.pathname + location.hash);
      throw new ApiError(401, 'Phiên đăng nhập đã hết');
    }
    const text = await res.text();
    let data = text;
    try { data = text ? JSON.parse(text) : {}; } catch (_) { /* không phải JSON */ }
    if (!res.ok || (data && data.success === false && opts.strict !== false)) {
      const d = data && typeof data === 'object' ? (data.detail ?? data.message ?? data.error) : text;
      let msg = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg || JSON.stringify(x)).join('; ') : (d && d.message) || `Lỗi HTTP ${res.status}`;
      if (typeof msg === 'string' && (/^\s*</.test(msg) || /Cloudflare|origin web server/i.test(msg))) {
        msg = `Máy chủ hoặc TikTok phản hồi chậm (HTTP ${res.status}) — vui lòng thử lại sau vài giây`;
      }
      throw new ApiError(res.status, msg || `Lỗi HTTP ${res.status}`, data);
    }
    return data;
  }
  const qs = (params) => {
    const p = Object.entries(params || {}).filter(([, v]) => v !== undefined && v !== null && v !== '');
    return p.length ? '?' + new URLSearchParams(p).toString() : '';
  };
  const _getCache = new Map();
  const _inflightGet = new Map();
  const CACHE_STORAGE_PREFIX = 'tm_cache_v2:';
  const _cacheCounters = { hits: 0, misses: 0 };
  function cacheStats() {
    const total = _cacheCounters.hits + _cacheCounters.misses;
    return {
      hits: _cacheCounters.hits,
      misses: _cacheCounters.misses,
      hitRate: total ? Math.round((_cacheCounters.hits * 100) / total) : 100,
    };
  }
  Object.defineProperties(cacheStats, {
    hits: { get: () => _cacheCounters.hits, set: (v) => { _cacheCounters.hits = v; } },
    misses: { get: () => _cacheCounters.misses, set: (v) => { _cacheCounters.misses = v; } },
  });

  function clearApiCache(prefix = '') {
    if (!prefix) {
      const keepCatalog = _getCache.get('/api/tiktok-metadata/catalog');
      _getCache.clear();
      if (keepCatalog) _getCache.set('/api/tiktok-metadata/catalog', keepCatalog);
      try {
        for (let i = sessionStorage.length - 1; i >= 0; i--) {
          const k = sessionStorage.key(i);
          if (k && k.startsWith(CACHE_STORAGE_PREFIX) && !k.endsWith('/api/tiktok-metadata/catalog')) {
            sessionStorage.removeItem(k);
          }
        }
      } catch (_) {}
      return;
    }
    for (const k of _getCache.keys()) if (k.startsWith(prefix)) _getCache.delete(k);
    try {
      for (let i = sessionStorage.length - 1; i >= 0; i--) {
        const k = sessionStorage.key(i);
        if (k && k.startsWith(CACHE_STORAGE_PREFIX + prefix)) sessionStorage.removeItem(k);
      }
    } catch (_) {}
  }

  async function cachedGet(p, params, ttlMs = 15000, o = {}) {
    const url = p + qs(params);
    const now = Date.now();
    const effectiveTtl = url.startsWith('/api/tiktok-metadata/catalog') ? 86400000 : ttlMs;
    const hit = _getCache.get(url);
    if (hit && now - hit.at < effectiveTtl) {
      _cacheCounters.hits++;
      return hit.data;
    }
    // Đọc L2 sessionStorage nếu vừa F5 trang và cache còn hạn
    try {
      const raw = sessionStorage.getItem(CACHE_STORAGE_PREFIX + url);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && now - parsed.at < effectiveTtl) {
          _getCache.set(url, parsed);
          _cacheCounters.hits++;
          return parsed.data;
        }
      }
    } catch (_) {}

    if (_inflightGet.has(url)) return _inflightGet.get(url);
    _cacheCounters.misses++;
    const pr = request('GET', url, undefined, o).then((data) => {
      const entry = { at: Date.now(), data };
      _getCache.set(url, entry);
      if (url.length < 180) {
        try {
          const serialized = JSON.stringify(entry);
          if (serialized.length < 350000) sessionStorage.setItem(CACHE_STORAGE_PREFIX + url, serialized);
        } catch (_) {}
      }
      return data;
    }).finally(() => _inflightGet.delete(url));
    _inflightGet.set(url, pr);
    return pr;
  }
  const api = {
    get: (p, params, o) => request('GET', p + qs(params), undefined, o),
    cached: cachedGet,
    clearCache: clearApiCache,
    invalidateCache: clearApiCache,
    post: (p, b, o) => { clearApiCache(); return request('POST', p, b === undefined ? {} : b, o); },
    put: (p, b, o) => { clearApiCache(); return request('PUT', p, b === undefined ? {} : b, o); },
    patch: (p, b, o) => { clearApiCache(); return request('PATCH', p, b === undefined ? {} : b, o); },
    del: (p, b, o) => { clearApiCache(); return request('DELETE', p, b, o); },
    ApiError,
  };

  // ------------------------------------------------------------------ thông báo, hộp thoại
  function toast(message, type = 'info', ms = 4000) {
    const icon = { success: 'check-circle-fill', danger: 'x-octagon-fill', warning: 'exclamation-triangle-fill', info: 'info-circle-fill' }[type] || 'info-circle-fill';
    const el = h(`<div class="toast align-items-center text-bg-${type === 'info' ? 'primary' : type} border-0" role="status" aria-live="polite">
      <div class="d-flex"><div class="toast-body"><i class="bi bi-${icon} me-2"></i>${esc(message)}</div>
      <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Đóng"></button></div></div>`);
    $('#toasts').append(el);
    const t = new bootstrap.Toast(el, { delay: ms });
    el.addEventListener('hidden.bs.toast', () => el.remove());
    t.show();
  }
  const notifyError = (e) => { if (e && e.name !== 'AbortError') toast(e.message || String(e), 'danger', 6000); };

  /** Hộp thoại chung. body: chuỗi HTML hoặc Node. buttons: [{label, cls, value, onClick}] — onClick trả false để giữ mở. */
  function modal({ title, body, size = '', buttons = [{ label: 'Đóng', cls: 'btn-secondary', value: null }], onShow } = {}) {
    return new Promise((resolve) => {
      const el = h(`<div class="modal fade" tabindex="-1"><div class="modal-dialog modal-dialog-scrollable ${size ? 'modal-' + size : ''}">
        <div class="modal-content"><div class="modal-header"><h5 class="modal-title">${esc(title)}</h5>
        <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Đóng"></button></div>
        <div class="modal-body"></div><div class="modal-footer"></div></div></div></div>`);
      const bodyEl = $('.modal-body', el);
      if (body instanceof Node) bodyEl.append(body); else bodyEl.innerHTML = body || '';
      let result = null;
      const m = new bootstrap.Modal(el);
      for (const b of buttons) {
        const btn = h(`<button type="button" class="btn ${b.cls || 'btn-primary'}">${b.label}</button>`);
        btn.addEventListener('click', async () => {
          if (b.onClick) {
            btn.disabled = true;
            try { const r = await b.onClick(bodyEl); if (r === false) return; result = r === undefined ? b.value : r; }
            catch (e) { notifyError(e); return; }
            finally { btn.disabled = false; }
          } else result = b.value;
          m.hide();
        });
        $('.modal-footer', el).append(btn);
      }
      el.addEventListener('hidden.bs.modal', () => { el.remove(); resolve(result); });
      document.body.append(el);
      m.show();
      if (onShow) onShow(bodyEl);
    });
  }
  const confirmBox = (message, { title = 'Xác nhận', ok = 'Đồng ý', danger = false } = {}) => modal({
    title, body: `<p class="mb-0">${esc(message)}</p>`,
    buttons: [{ label: 'Huỷ', cls: 'btn-outline-secondary', value: false }, { label: ok, cls: danger ? 'btn-danger' : 'btn-primary', value: true }],
  }).then(Boolean);

  /** Form trong hộp thoại: fields [{name, label, type, value, options, help, required, rows, placeholder}] → object hoặc null. */
  function formModal({ title, fields, submit = 'Lưu', size = '', onSubmit }) {
    const form = h(`<form class="vstack gap-3"></form>`);
    for (const f of fields) form.append(field(f));
    form.addEventListener('submit', (e) => e.preventDefault());
    return modal({
      title, body: form, size,
      buttons: [{ label: 'Huỷ', cls: 'btn-outline-secondary', value: null }, {
        label: submit, cls: 'btn-primary', onClick: async () => {
          if (!form.reportValidity()) return false;
          const v = readForm(form, fields);
          if (onSubmit) { const r = await onSubmit(v); return r === undefined ? v : r; }
          return v;
        },
      }],
    });
  }

  function field(f) {
    const id = 'f_' + f.name + '_' + Math.random().toString(36).slice(2, 7);
    const req = f.required ? 'required' : '';
    const ph = f.placeholder ? `placeholder="${esc(f.placeholder)}"` : '';
    let input;
    if (f.type === 'select') {
      input = `<select class="form-select" id="${id}" name="${f.name}" ${req}>${(f.options || []).map((o) => {
        const [v, l] = Array.isArray(o) ? o : typeof o === 'object' ? [o.value, o.label] : [o, o];
        return `<option value="${esc(v)}" ${String(v) === String(f.value ?? '') ? 'selected' : ''}>${esc(l)}</option>`;
      }).join('')}</select>`;
    } else if (f.type === 'textarea') {
      input = `<textarea class="form-control" id="${id}" name="${f.name}" rows="${f.rows || 4}" ${req} ${ph}>${esc(f.value ?? '')}</textarea>`;
    } else if (f.type === 'checkbox') {
      return h(`<div class="form-check form-switch"><input class="form-check-input" type="checkbox" id="${id}" name="${f.name}" ${f.value ? 'checked' : ''}>
        <label class="form-check-label" for="${id}">${esc(f.label)}</label>${f.help ? `<div class="form-text">${esc(f.help)}</div>` : ''}</div>`);
    } else {
      input = `<input class="form-control" type="${f.type || 'text'}" id="${id}" name="${f.name}" value="${esc(f.value ?? '')}" ${req} ${ph}
        ${f.min != null ? `min="${f.min}"` : ''} ${f.max != null ? `max="${f.max}"` : ''} ${f.step != null ? `step="${f.step}"` : ''}>`;
    }
    return h(`<div><label class="form-label" for="${id}">${esc(f.label)}</label>${input}${f.help ? `<div class="form-text">${esc(f.help)}</div>` : ''}</div>`);
  }
  function readForm(form, fields) {
    const out = {};
    for (const f of fields) {
      const el = form.elements[f.name];
      if (!el) continue;
      if (f.type === 'checkbox') out[f.name] = el.checked;
      else if (f.type === 'number') out[f.name] = el.value === '' ? null : Number(el.value);
      else out[f.name] = el.value;
    }
    return out;
  }

  // ------------------------------------------------------------------ thành phần hiển thị
  const STATUS = {
    success: ['SUCCESS', 'DONE', 'COMPLETED', 'done', 'completed', 'success', 'ok', 'live', 'LIVE', 'PUBLISHED', 'READY_TO_PUBLISH', 'running', 'active', 'idle'],
    primary: ['UPLOADING', 'PROCESSING', 'processing', 'RUNNING', 'producing', 'shooting', 'rendering', 'DOWNLOADING', 'SUBMITTING', 'SCHEDULED', 'claimed'],
    warning: ['QUEUED', 'PENDING', 'pending', 'queued', 'WAITING_RENDER', 'planned', 'paused', 'NEEDS_CHECK', 'partial', 'TIMEOUT', 'waiting', 'stopping'],
    danger: ['FAILED', 'ERROR', 'error', 'failed', 'DEAD_LETTER', 'dead', 'blocked', 'disabled'],
    secondary: ['CANCELLED', 'cancelled', 'stopped', 'skipped', 'deleted', 'archived'],
  };
  const STATUS_LABEL = {
    SUCCESS: 'Thành công', DONE: 'Xong', COMPLETED: 'Xong', done: 'Xong', completed: 'Xong', QUEUED: 'Chờ', PENDING: 'Chờ', pending: 'Chờ',
    UPLOADING: 'Đang đăng', PROCESSING: 'Đang xử lý', processing: 'Đang xử lý', FAILED: 'Lỗi', ERROR: 'Lỗi', error: 'Lỗi', failed: 'Lỗi',
    WAITING_RENDER: 'Chờ render', NEEDS_CHECK: 'Cần kiểm tra', CANCELLED: 'Đã huỷ', SCHEDULED: 'Đã lên lịch', READY_TO_PUBLISH: 'Sẵn sàng đăng',
    running: 'Đang chạy', idle: 'Rảnh', paused: 'Tạm dừng', stopped: 'Đã dừng', disabled: 'Tắt', stopping: 'Đang dừng', planned: 'Đã lên kế hoạch',
    producing: 'Đang sản xuất', partial: 'Một phần', shooting: 'Đang quay', skipped: 'Bỏ qua', DEAD_LETTER: 'Hỏng hẳn',
  };
  function statusTone(s) {
    for (const [tone, list] of Object.entries(STATUS)) if (list.includes(s)) return tone;
    return 'secondary';
  }
  const badge = (s, label) => `<span class="badge text-bg-${statusTone(s)}">${esc(label ?? STATUS_LABEL[s] ?? s ?? '—')}</span>`;

  /** Ô số liệu kiểu AdminLTE small-box. */
  const statBox = ({ value, label, sub = '', icon = 'bar-chart', tone = 'primary', href }) => `
    <div class="small-box text-bg-${tone}">
      <div class="inner"><h3>${esc(value)}</h3><p class="mb-0">${esc(label)}</p><div class="small-box-sub">${esc(sub) || '&nbsp;'}</div></div>
      <i class="small-box-icon bi bi-${icon}"></i>
      ${href ? `<a href="${href}" class="small-box-footer link-light link-underline-opacity-0">Xem chi tiết <i class="bi bi-arrow-right-circle"></i></a>` : ''}
    </div>`;

  const infoBox = ({ value, label, sub = '', icon = 'info', tone = 'primary', active = false, action = '', tab = '' }) => `
    <div class="info-box tm-kpi-card ${active ? 'tm-kpi-active border-' + tone : ''}" ${action ? `data-action="${esc(action)}" data-tab="${esc(tab)}" role="button"` : ''}>
      <span class="info-box-icon text-bg-${tone} shadow-sm"><i class="bi bi-${icon}"></i></span>
      <div class="info-box-content">
        <span class="info-box-text">${esc(label)}</span>
        <span class="info-box-number">${esc(value)}</span>
        ${sub ? `<span class="tm-kpi-sub">${esc(sub)}</span>` : ''}
      </div>
    </div>`;

  /** Card AdminLTE. tools: HTML các nút ở góc phải. */
  function card({ title, icon, tools = '', body = '', footer = '', tone = '', cls = '', bodyCls = '' }) {
    return h(`<div class="card ${tone ? 'card-outline card-' + tone : ''} ${cls} mb-4">
      ${title ? `<div class="card-header"><h3 class="card-title">${icon ? `<i class="bi bi-${icon} me-2"></i>` : ''}${esc(title)}</h3><div class="card-tools">${tools}</div></div>` : ''}
      <div class="card-body ${bodyCls}">${typeof body === 'string' ? body : ''}</div>
      ${footer ? `<div class="card-footer">${footer}</div>` : ''}</div>`);
  }

  const empty = (text = 'Chưa có dữ liệu', icon = 'inbox') =>
    `<div class="text-center text-body-secondary py-5"><i class="bi bi-${icon} fs-1 d-block mb-2 opacity-50"></i>${esc(text)}</div>`;
  const spinner = (text = 'Đang tải…') =>
    `<div class="page-spinner text-center text-body-secondary py-5"><div class="spinner-border spinner-border-sm me-2"></div>${esc(text)}</div>`;
  /** Lớp phủ đang tải trên một card (AdminLTE .overlay) — trả hàm gỡ. */
  function cardLoading(cardEl, text = '') {
    const o = h(`<div class="overlay"><div class="text-center"><div class="spinner-border text-primary"></div>${text ? `<div class="small mt-2">${esc(text)}</div>` : ''}</div></div>`);
    cardEl.append(o);
    return () => o.remove();
  }

  /**
   * Bảng dữ liệu có ô tìm kiếm (đánh chỉ mục trước), sắp xếp, phân trang linh hoạt, chọn nhiều dòng (selectable).
   * columns: [{key, label, render(row) → HTML, sort(row) → giá trị, cls, width}]
   */
  function dataTable(container, { columns, rows, pageSize = 25, search = true, empty: emptyText = 'Không có dòng nào', rowKey, toolbar = '', onRender, selectable = false, onSelect }) {
    const selected = new Set();
    const state = { q: '', sortKey: null, dir: 1, page: 0, pageSize, rows: rows || [], loading: rows === undefined };
    const val = (c, r) => (c.sort ? c.sort(r) : r[c.key]);
    const indexRows = (list) => {
      for (const r of list) {
        r._dtSearch = columns.map((c) => String(c.text ? c.text(r) : val(c, r) ?? '')).join(' ').toLowerCase();
      }
    };
    if (state.rows.length) indexRows(state.rows);

    container.innerHTML = `
      <div class="d-flex flex-wrap gap-2 align-items-center mb-2 tm-dt-bar">
        ${search ? `<div class="input-group input-group-sm tm-search-box" style="min-width:280px;max-width:360px;flex:1 1 280px"><span class="input-group-text"><i class="bi bi-search"></i></span>
          <input type="search" class="form-control" placeholder="Tìm nhanh @username, #ID, nước, ghi chú…" data-dt-q></div>` : ''}
        <div class="ms-auto d-flex flex-wrap gap-2 align-items-center" data-dt-toolbar>${toolbar}</div>
      </div>
      <div class="table-responsive"><table class="table table-sm table-hover align-middle mb-0 tm-table">
        <thead><tr>
          ${selectable && rowKey ? '<th style="width:32px" class="text-center"><input type="checkbox" class="form-check-input" data-dt-check-all title="Chọn/bỏ chọn trang này"></th>' : ''}
          ${columns.map((c) => `<th class="${c.cls || ''} ${c.sort !== false ? 'dt-sortable' : ''}" style="${c.width ? 'width:' + c.width : ''}" data-key="${c.key}">${esc(c.label)}</th>`).join('')}
        </tr></thead>
        <tbody></tbody></table></div>
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mt-2 small text-body-secondary" data-dt-foot></div>`;
    const tbody = $('tbody', container), foot = $('[data-dt-foot]', container), checkAllEl = $('[data-dt-check-all]', container);

    function view() {
      let list = state.rows;
      if (state.q) {
        const terms = state.q.toLowerCase().split(/\s+/).filter(Boolean);
        list = list.filter((r) => {
          const hay = r._dtSearch ?? columns.map((c) => String(c.text ? c.text(r) : val(c, r) ?? '')).join(' ').toLowerCase();
          return terms.every((t) => hay.includes(t));
        });
      }
      if (state.sortKey) {
        const c = columns.find((x) => x.key === state.sortKey);
        list = [...list].sort((a, b) => {
          const x = val(c, a), y = val(c, b);
          return (x == null) - (y == null) || (x > y ? 1 : x < y ? -1 : 0) * state.dir;
        });
      }
      return list;
    }

    function syncCheckAll(slice) {
      if (!checkAllEl || !rowKey) return;
      if (!slice.length) { checkAllEl.checked = false; checkAllEl.indeterminate = false; return; }
      const checkedCount = slice.filter((r) => selected.has(r[rowKey])).length;
      checkAllEl.checked = checkedCount === slice.length;
      checkAllEl.indeterminate = checkedCount > 0 && checkedCount < slice.length;
    }

    function notifySelect() {
      if (onSelect) onSelect(selected);
    }

    function render() {
      const colSpan = columns.length + (selectable && rowKey ? 1 : 0);
      if (state.loading) {
        tbody.innerHTML = Array.from({ length: 6 }, () => `<tr class="skeleton-row">${Array.from({ length: colSpan }, () => '<td><span class="skeleton"></span></td>').join('')}</tr>`).join('');
        foot.innerHTML = '<span><span class="spinner-border spinner-border-sm me-1"></span>Đang tải…</span>';
        return;
      }
      const list = view();
      const effSize = state.pageSize > 0 ? state.pageSize : Math.max(1, list.length);
      const pages = Math.max(1, Math.ceil(list.length / effSize));
      state.page = Math.min(state.page, pages - 1);
      const slice = list.slice(state.page * effSize, (state.page + 1) * effSize);
      if (window.bootstrap?.Dropdown) {
        $$('[data-bs-toggle="dropdown"]', tbody).forEach((el) => window.bootstrap.Dropdown.getInstance(el)?.dispose());
      }
      tbody.innerHTML = slice.length ? slice.map((r) => {
        const rk = rowKey ? r[rowKey] : null;
        const isSel = rk != null && selected.has(rk);
        return `<tr ${rk != null ? `data-key="${esc(rk)}"` : ''} class="${isSel ? 'table-active tm-row-selected' : ''}">
          ${selectable && rowKey ? `<td class="text-center"><input type="checkbox" class="form-check-input" data-dt-check="${esc(rk)}" ${isSel ? 'checked' : ''}></td>` : ''}
          ${columns.map((c) => `<td class="${c.cls || ''}">${c.render ? c.render(r) : esc(r[c.key] ?? '')}</td>`).join('')}
        </tr>`;
      }).join('') : `<tr><td colspan="${colSpan}">${empty(emptyText)}</td></tr>`;
      const tblWrap = tbody.closest('.table-responsive');
      if (tblWrap) tblWrap.scrollTop = 0;
      if (window.bootstrap?.Dropdown) {
        $$('[data-bs-toggle="dropdown"]', tbody).forEach((el) => {
          window.bootstrap.Dropdown.getOrCreateInstance(el, {
            popperConfig(def) { return { ...(def || {}), strategy: 'fixed' }; },
          });
        });
      }

      syncCheckAll(slice);
      const sizes = [[30, '30/trang'], [50, '50/trang'], [100, '100/trang'], [0, 'Tất cả']];
      foot.innerHTML = `<div class="d-flex align-items-center gap-2">
          <span>Hiển thị <b>${fmt.num(slice.length)}</b> / <b>${fmt.num(list.length)}</b> dòng${list.length !== state.rows.length ? ` (lọc từ ${fmt.num(state.rows.length)})` : ''}</span>
          ${selected.size ? `<span class="badge text-bg-primary">Đã chọn ${fmt.num(selected.size)}</span>` : ''}
        </div>
        <div class="d-flex align-items-center gap-2">
          <select class="form-select form-select-sm" data-dt-size style="width:auto;padding-top:.1rem;padding-bottom:.1rem;font-size:.78rem">
            ${sizes.map(([v, l]) => `<option value="${v}" ${state.pageSize === v ? 'selected' : ''}>${l}</option>`).join('')}
          </select>
          ${pages > 1 ? `<div class="btn-group btn-group-sm"><button class="btn btn-outline-secondary" data-p="-1" ${state.page ? '' : 'disabled'}><i class="bi bi-chevron-left"></i></button>
          <span class="btn btn-outline-secondary disabled">${state.page + 1}/${pages}</span>
          <button class="btn btn-outline-secondary" data-p="1" ${state.page < pages - 1 ? '' : 'disabled'}><i class="bi bi-chevron-right"></i></button></div>` : ''}
        </div>`;
      $$('th[data-key]', container).forEach((th) => {
        th.classList.toggle('dt-asc', th.dataset.key === state.sortKey && state.dir === 1);
        th.classList.toggle('dt-desc', th.dataset.key === state.sortKey && state.dir === -1);
      });
      if (onRender) onRender(tbody);
    }

    const q = $('[data-dt-q]', container);
    let qRaf = 0;
    if (q) q.addEventListener('input', () => {
      cancelAnimationFrame(qRaf);
      qRaf = requestAnimationFrame(() => { state.q = q.value.trim(); state.page = 0; render(); });
    });
    $$('th.dt-sortable', container).forEach((th) => th.addEventListener('click', () => {
      state.dir = state.sortKey === th.dataset.key ? -state.dir : 1;
      state.sortKey = th.dataset.key;
      render();
    }));
    if (checkAllEl && rowKey) {
      checkAllEl.addEventListener('change', () => {
        const list = view();
        const effSize = state.pageSize > 0 ? state.pageSize : Math.max(1, list.length);
        const slice = list.slice(state.page * effSize, (state.page + 1) * effSize);
        for (const r of slice) {
          if (checkAllEl.checked) selected.add(r[rowKey]);
          else selected.delete(r[rowKey]);
        }
        render();
        notifySelect();
      });
    }
    tbody.addEventListener('change', (e) => {
      const cb = e.target.closest('[data-dt-check]');
      if (!cb || !rowKey) return;
      const rawKey = cb.dataset.dtCheck;
      const matchRow = state.rows.find((r) => String(r[rowKey]) === rawKey);
      const keyVal = matchRow ? matchRow[rowKey] : rawKey;
      if (cb.checked) selected.add(keyVal);
      else selected.delete(keyVal);
      const tr = cb.closest('tr');
      if (tr) tr.classList.toggle('table-active', cb.checked);
      const list = view();
      const effSize = state.pageSize > 0 ? state.pageSize : Math.max(1, list.length);
      syncCheckAll(list.slice(state.page * effSize, (state.page + 1) * effSize));
      notifySelect();
    });
    foot.addEventListener('click', (e) => { const b = e.target.closest('[data-p]'); if (b) { state.page += Number(b.dataset.p); render(); } });
    foot.addEventListener('change', (e) => {
      const s = e.target.closest('[data-dt-size]');
      if (s) { state.pageSize = Number(s.value); state.page = 0; render(); }
    });
    render();
    return {
      setRows(r) {
        state.rows = r || [];
        indexRows(state.rows);
        state.loading = false;
        if (tbody.querySelector('.dropdown-menu.show')) {
          tbody.addEventListener('hidden.bs.dropdown', () => render(), { once: true });
          return;
        }
        render();
      },
      setLoading(v = true) { state.loading = v; render(); },
      get rows() { return state.rows; },
      filteredRows: view,
      selected,
      clearSelection() { selected.clear(); render(); notifySelect(); },
      selectFiltered() { for (const r of view()) if (rowKey && r[rowKey] != null) selected.add(r[rowKey]); render(); notifySelect(); },
      toolbar: $('[data-dt-toolbar]', container),
      refresh: () => { indexRows(state.rows); render(); },
    };
  }

  /** Gắn xử lý click theo data-action trong một vùng: actions = {ten: async (el, ev) => {}} */
  function bindActions(root, actions) {
    root.addEventListener('click', async (ev) => {
      const el = ev.target.closest('[data-action]');
      if (!el || !root.contains(el)) return;
      const fn = actions[el.dataset.action];
      if (!fn) return;
      ev.preventDefault();
      if (el.disabled) return;
      const isBtn = el.tagName === 'BUTTON';
      let icon = null, timer = null;
      if (isBtn) {
        el.disabled = true;
        // Chỉ hiện spinner nếu thao tác lâu hơn 200 ms (bấm mở hộp thoại không nháy).
        timer = setTimeout(() => {
          icon = el.querySelector('i.bi');
          const sp = document.createElement('span');
          sp.className = 'spinner-border spinner-border-sm btn-spin';
          if (icon) { icon.classList.add('d-none'); icon.after(sp); } else el.prepend(sp);
        }, 200);
      }
      try { await fn(el, ev); } catch (e) { notifyError(e); } finally {
        clearTimeout(timer);
        if (isBtn && el.isConnected) { el.disabled = false; el.querySelector('.btn-spin')?.remove(); icon?.classList.remove('d-none'); }
      }
    });
  }

  /** Nhóm tab trong trang; chọn tab ghi vào URL (#/trang/tab) để reload giữ đúng tab. */
  function tabs(container, ctx, items) {
    const current = items.some((i) => i.id === ctx.sub) ? ctx.sub : items[0].id;
    container.innerHTML = `<ul class="nav nav-tabs mb-3">${items.map((i) =>
      `<li class="nav-item"><a class="nav-link ${i.id === current ? 'active' : ''}" href="#/${ctx.id}/${i.id}">${i.icon ? `<i class="bi bi-${i.icon} me-1"></i>` : ''}${esc(i.label)}</a></li>`).join('')}</ul><div data-tab-body></div>`;
    const item = items.find((i) => i.id === current);
    const body = $('[data-tab-body]', container);
    body.innerHTML = spinner();
    return Promise.resolve(item.render(body)).then((r) => { const s = body.querySelector(':scope > .page-spinner'); if (s && body.childElementCount > 1) s.remove(); return r; });
  }

  // ------------------------------------------------------------------ router + trang
  const GROUPS = [];
  const PAGES = new Map();
  let active = null;

  /** Đăng ký nhóm menu theo thứ tự hiển thị. */
  function group(id, label) { GROUPS.push({ id, label }); }

  /** Đăng ký trang: {id, group, title, icon, desc, render(ctx), badge() → Promise<text|null>} */
  function page(def) { PAGES.set(def.id, def); }

  function parseHash() {
    const raw = location.hash.replace(/^#\/?/, '');
    const [path, query = ''] = raw.split('?');
    const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
    return { id: parts[0] || 'dashboard', sub: parts[1] || '', rest: parts.slice(2), params: Object.fromEntries(new URLSearchParams(query)) };
  }

  function buildMenu() {
    const ul = $('#side-menu');
    ul.innerHTML = GROUPS.map((g) => {
      const items = [...PAGES.values()].filter((p) => p.group === g.id && !p.hidden);
      if (!items.length) return '';
      return `<li class="nav-header">${esc(g.label)}</li>` + items.map((p) => `
        <li class="nav-item"><a href="#/${p.id}" class="nav-link" data-page="${p.id}">
          <i class="nav-icon bi bi-${p.icon || 'circle'}"></i><p>${esc(p.title)}<span class="nav-badge badge text-bg-secondary float-end d-none" data-badge="${p.id}"></span></p></a></li>`).join('');
    }).join('');
  }

  /** Chạy fn như việc nền: request bên trong không bật thanh tiến trình. */
  function quietly(fn) {
    background++;
    let p;
    try { p = Promise.resolve(fn()); } catch (e) { p = Promise.reject(e); }
    return p.catch(() => {}).finally(() => { background--; });
  }

  async function refreshBadges() {
    await Promise.allSettled([...PAGES.values()].map(async (p) => {
      if (!p.badge) return;
      const el = $(`[data-badge="${p.id}"]`);
      if (!el) return;
      try {
        const b = await p.badge();
        const v = b && typeof b === 'object' ? b : { text: b };
        el.classList.toggle('d-none', v.text == null || v.text === '' || v.text === 0);
        el.textContent = v.text ?? '';
        el.className = `nav-badge badge float-end text-bg-${v.tone || 'secondary'}` + (v.text == null || v.text === '' || v.text === 0 ? ' d-none' : '');
      } catch (_) { /* huy hiệu không quan trọng */ }
    }));
  }

  async function route() {
    const r = parseHash();
    const def = PAGES.get(r.id) || PAGES.get('dashboard');
    if (active) active.leave();
    // Mỗi lần vào trang dùng một bản sao MỚI của #page. bindActions gắn click lên chính phần tử này và không bao giờ gỡ; nếu giữ
    // nguyên, mọi phiên bản trang cũ (vd Lịch đăng mở ở tab Hàng đợi) vẫn xử lý click của trang mới và ghi giao diện của chúng đè
    // lên (13/10: tab "Lịch tháng" sáng nhưng thân trang là Hàng đợi sau khi bấm sang tháng khác). cloneNode không sao chép
    // listener; phiên bản cũ ghi tiếp vào phần tử đã tách khỏi cây nên vô hại. Giữ nội dung cũ (cloneNode(true)) cho hiệu ứng rời trang.
    const oldPage = $('#page'), page = oldPage.cloneNode(true);
    oldPage.replaceWith(page);
    const timers = [], leaves = [], ctrl = new AbortController();
    let alive = true;
    const ctx = {
      id: def.id, sub: r.sub, rest: r.rest, params: r.params, el: page, signal: ctrl.signal,
      /** Lặp fn mỗi ms khi tab đang hiển thị; tự dừng khi rời trang. */
      every(ms, fn) {
        const t = setInterval(() => { if (!document.hidden && alive) quietly(fn); }, ms);
        timers.push(t);
        return t;
      },
      onLeave(fn) { leaves.push(fn); },
      get alive() { return alive; },
      /** Đổi tham số URL mà không render lại trang (giữ bộ lọc khi reload). */
      setParams(p) {
        const next = { ...r.params, ...p };
        Object.keys(next).forEach((k) => (next[k] === '' || next[k] == null) && delete next[k]);
        const q = new URLSearchParams(next).toString();
        history.replaceState(null, '', `#/${def.id}${r.sub ? '/' + r.sub : ''}${q ? '?' + q : ''}`);
        Object.assign(r.params, p);
      },
    };
    active = { ctx, leave() { alive = false; ctrl.abort(); timers.forEach(clearInterval); leaves.forEach((f) => { try { f(); } catch (_) {} }); } };

    const g = GROUPS.find((x) => x.id === def.group);
    $('#page-title').textContent = def.title;
    $('#page-desc').textContent = def.desc || '';
    $('#hdr-title').textContent = def.title;
    document.title = `${def.title} · TokMatrix`;
    $('#page-crumbs').innerHTML = `<li class="breadcrumb-item"><a href="#/dashboard">Trang chủ</a></li>
      ${g ? `<li class="breadcrumb-item">${esc(g.label)}</li>` : ''}<li class="breadcrumb-item active" aria-current="page">${esc(def.title)}</li>`;
    $$('#side-menu .nav-link').forEach((a) => a.classList.toggle('active', a.dataset.page === def.id));
    document.body.classList.remove('sidebar-open');

    ctx.el.classList.add('page-leaving');
    const slow = setTimeout(() => { if (alive) { ctx.el.classList.remove('page-leaving'); ctx.el.innerHTML = spinner(); } }, 300);
    const settle = () => { clearTimeout(slow); ctx.el.classList.remove('page-leaving'); };
    const firstPaint = new MutationObserver(() => { settle(); firstPaint.disconnect(); });
    firstPaint.observe(ctx.el, { childList: true });
    ctx.onLeave(() => { clearTimeout(slow); firstPaint.disconnect(); });
    try { await def.render(ctx); if (alive) settle(); }
    catch (e) {
      if (!alive || e.name === 'AbortError') return;
      settle();
      ctx.el.innerHTML = `<div class="alert alert-danger"><i class="bi bi-exclamation-octagon me-2"></i>Không tải được trang: ${esc(e.message)}</div>`;
    }
  }

  // ------------------------------------------------------------------ khởi động
  function initTheme() {
    const saved = (() => { try { return localStorage.getItem('tm-theme'); } catch (_) { return null; } })();
    const apply = (t) => {
      document.documentElement.setAttribute('data-bs-theme', t);
      $('#theme-toggle i').className = t === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
    };
    apply(saved || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
    $('#theme-toggle').addEventListener('click', (e) => {
      e.preventDefault();
      const t = document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
      apply(t);
      try { localStorage.setItem('tm-theme', t); } catch (_) {}
    });
  }

  function start() {
    initTheme();
    buildMenu();
    document.addEventListener('pointerdown', (e) => {
      const btn = e.target.closest('.table-responsive [data-bs-toggle="dropdown"]');
      if (btn && window.bootstrap?.Dropdown) {
        window.bootstrap.Dropdown.getOrCreateInstance(btn, {
          popperConfig(def) { return { ...(def || {}), strategy: 'fixed' }; },
        });
      }
    }, true);
    window.addEventListener('hashchange', route);
    if (!location.hash) history.replaceState(null, '', '#/dashboard');
    route();
    setTimeout(() => quietly(refreshBadges), 1500);
    setInterval(() => { if (!document.hidden) quietly(refreshBadges); }, 60000);
    const clock = () => { $('#hdr-clock').textContent = new Date().toLocaleString('vi-VN', { weekday: 'short', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }); };
    clock(); setInterval(clock, 30000);
    api.get('/api/auth/me').then((me) => { if (me && me.username) $('#hdr-user span').textContent = me.username; }).catch(() => {});
    $('#btn-logout').addEventListener('click', async (e) => {
      e.preventDefault();
      try { await api.post('/api/auth/logout'); } catch (_) {}
      location.href = '/login';
    });
  }

  window.App = {
    api, esc, $, $$, h, fmt, toast, notifyError, modal, confirm: confirmBox, formModal, field, readForm,
    badge, statusTone, STATUS_LABEL, statBox, infoBox, card, empty, spinner, cardLoading, dataTable, bindActions, tabs,
    group, page, start, refreshBadges, cacheStats, go: (hash) => { location.hash = hash; },
  };
})();
