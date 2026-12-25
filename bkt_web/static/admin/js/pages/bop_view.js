/* Menu "Bóp view": tách các acc 0 view / cận 0 view 30 ngày ra khỏi auto-feed để fix tay, hiển thị đầy đủ thông số acc (Pass, Mail, OTP Mail, 2FA live, VPN, Cookie, view/video 30d, nguồn YT, ghi chú fix). API: bkt_web/zero_view.py */
(function () {
  const { api, esc, fmt, toast, card, dataTable, bindActions, confirm, infoBox } = App;
  const tag = (tone, text) => `<span class="badge text-bg-${tone}">${esc(text)}</span>`;

  // Pure-JS RFC 6238 TOTP (SHA-1/HMAC-SHA1) cho mã 2FA real-time
  const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  function b32Decode(str) {
    const clean = String(str || '').toUpperCase().replace(/[^A-Z2-7]/g, '');
    const out = [];
    let bits = 0, val = 0;
    for (let i = 0; i < clean.length; i++) {
      val = (val << 5) | B32.indexOf(clean[i]);
      bits += 5;
      if (bits >= 8) { bits -= 8; out.push((val >>> bits) & 0xff); }
    }
    return new Uint8Array(out);
  }
  function sha1(bytes) {
    const len = bytes.length, bitLen = len * 8;
    const padded = new Uint8Array(Math.ceil((len + 9) / 64) * 64);
    padded.set(bytes);
    padded[len] = 0x80;
    const dv = new DataView(padded.buffer);
    dv.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000), false);
    dv.setUint32(padded.length - 4, bitLen >>> 0, false);
    let h0 = 0x67452301, h1 = 0xefcdab89, h2 = 0x98badcfe, h3 = 0x10325476, h4 = 0xc3d2e1f0;
    const w = new Uint32Array(80);
    for (let off = 0; off < padded.length; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 80; i++) { const x = w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]; w[i] = ((x << 1) | (x >>> 31)) >>> 0; }
      let a = h0, b = h1, c = h2, d = h3, e = h4;
      for (let i = 0; i < 80; i++) {
        let f, k;
        if (i < 20) { f = (b & c) | ((~b) & d); k = 0x5a827999; }
        else if (i < 40) { f = b ^ c ^ d; k = 0x6ed9eba1; }
        else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8f1bbcdc; }
        else { f = b ^ c ^ d; k = 0xca62c1d6; }
        const tmp = ((((a << 5) | (a >>> 27)) >>> 0) + f + e + k + w[i]) >>> 0;
        e = d; d = c; c = ((b << 30) | (b >>> 2)) >>> 0; b = a; a = tmp;
      }
      h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0; h4 = (h4 + e) >>> 0;
    }
    const out = new Uint8Array(20), odv = new DataView(out.buffer);
    odv.setUint32(0, h0, false); odv.setUint32(4, h1, false); odv.setUint32(8, h2, false);
    odv.setUint32(12, h3, false); odv.setUint32(16, h4, false);
    return out;
  }
  function computeTotp(secret, nowSec) {
    const key = b32Decode(secret);
    if (!key.length) return null;
    const k = key.length > 64 ? sha1(key) : key;
    const ctr = Math.floor(nowSec / 30);
    const msg = new Uint8Array(8), mdv = new DataView(msg.buffer);
    mdv.setUint32(0, Math.floor(ctr / 0x100000000), false);
    mdv.setUint32(4, ctr >>> 0, false);
    const inner = new Uint8Array(72), outer = new Uint8Array(84);
    for (let i = 0; i < 64; i++) { const b = i < k.length ? k[i] : 0; inner[i] = b ^ 0x36; outer[i] = b ^ 0x5c; }
    inner.set(msg, 64);
    outer.set(sha1(inner), 64);
    const dig = sha1(outer), off = dig[19] & 0x0f;
    const num = (((dig[off] & 0x7f) << 24) | (dig[off + 1] << 16) | (dig[off + 2] << 8) | dig[off + 3]) >>> 0;
    return { code: String(num % 1000000).padStart(6, '0'), rem: 30 - (nowSec % 30) };
  }

  async function copyText(text, label) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch (_) {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    toast(`Đã copy ${label || text}`, 'success');
  }

  const copyBtn = (val, label) => val
    ? `<button type="button" class="btn btn-link btn-sm p-0 ms-1 text-body-secondary" data-action="copy" data-val="${esc(val)}" data-label="${esc(label)}" title="Copy ${esc(label)}"><i class="bi bi-clipboard"></i></button>`
    : '';

  const FLAGS = { DE: '🇩🇪', GB: '🇬🇧', UK: '🇬🇧', US: '🇺🇸', KR: '🇰🇷', JP: '🇯🇵', VN: '🇻🇳' };
  const provBadge = (p) => ({
    oauth2: tag('primary', 'OAuth2'),
    mailforspam: tag('info', 'MailForSpam'),
    '5phut': tag('success', '5phut'),
    manual: tag('secondary', 'Manual'),
  }[p] || '');

  App.page({
    id: 'bop-view',
    group: 'accounts',
    title: 'Bóp view',
    icon: 'wrench-adjustable-circle',
    desc: 'Các acc bị 0 view / cận 0 view 30 ngày tách riêng để fix tay (tạm dừng auto-upload, đầy đủ thông số đăng nhập & VPN)',
    badge: async () => {
      const r = await api.get('/api/bop-view');
      const n = (r.counts && r.counts.in_menu) || 0;
      return n ? { text: n, tone: 'danger' } : null;
    },
    async render(ctx) {
      let tab = 'in_menu'; // in_menu | candidates
      let country = '';
      let zeroFilter = 'all'; // all | exact0 | near0
      let data = { rows: [], countries: [], counts: {} };
      let clockOffsetMs = 0;
      const mailCodes = new Map();
      const nowSec = () => Math.floor((Date.now() + clockOffsetMs) / 1000);

      ctx.el.innerHTML = `
        <div class="row g-3 mb-3" data-sum></div>
        <ul class="nav nav-tabs mb-3" data-bv-tabs>
          <li class="nav-item">
            <a class="nav-link active" href="#" data-action="switchTab" data-tab="in_menu">
              <i class="bi bi-wrench-adjustable text-danger me-1"></i>Đang ở Bóp view (fix tay)
              <span class="badge text-bg-danger rounded-pill ms-1" data-cnt-in>0</span>
            </a>
          </li>
          <li class="nav-item">
            <a class="nav-link" href="#" data-action="switchTab" data-tab="candidates">
              <i class="bi bi-exclamation-circle text-warning me-1"></i>Phát hiện thêm (chưa chuyển)
              <span class="badge text-bg-warning text-dark rounded-pill ms-1" data-cnt-cand>0</span>
            </a>
          </li>
        </ul>
        <div data-list></div>`;

      const listCard = card({ title: 'Danh sách acc Bóp view — Đầy đủ thông số fix tay', icon: 'tools', body: '' });
      ctx.el.querySelector('[data-list]').append(listCard);

      const renderMailCell = (r) => {
        const mc = mailCodes.get(r.id);
        const btn = r.can_get_mail
          ? `<button type="button" class="btn btn-sm btn-outline-primary text-nowrap" data-action="getMail" data-id="${r.id}"><i class="bi bi-envelope-open me-1"></i>Get OTP</button>`
          : '<span class="text-body-secondary small">—</span>';
        const res = !mc ? '' : (mc.ok
          ? `<div class="mt-1 d-flex align-items-center gap-1"><span class="badge text-bg-success fs-6 mono" role="button" data-action="copy" data-val="${esc(mc.code)}" data-label="Mã Mail">${esc(mc.code)}</span>${copyBtn(mc.code, 'Mã Mail')}</div>`
          : `<div class="small text-danger mt-1">${esc(mc.msg || 'Không có mã')}</div>`);
        return `<div data-mail-cell="${r.id}">${btn}${res}</div>`;
      };

      const renderTotpCell = (r) => {
        if (!r.has_2fa || !r.twofa) return '<span class="text-body-secondary small">—</span>';
        const t = computeTotp(r.twofa, nowSec());
        const code = (t && t.code) || r.totp_code || '------';
        const rem = t ? t.rem : (30 - (nowSec() % 30));
        const warn = rem <= 5;
        return `<div class="d-flex flex-column gap-1" data-totp-secret="${esc(r.twofa)}">
          <div class="d-flex align-items-center gap-1">
            <span class="badge text-bg-${warn ? 'warning' : 'success'} mono" role="button" data-action="copy" data-totp-code data-val="${esc(code)}" data-label="Mã 2FA">${esc(code)}</span>
            <span class="small mono ${warn ? 'text-danger fw-semibold' : 'text-body-secondary'}" data-totp-rem>${rem}s</span>
            <button type="button" class="btn btn-link btn-sm p-0 text-body-secondary" data-action="copy" data-totp-copy data-val="${esc(code)}" data-label="Mã 2FA"><i class="bi bi-clipboard"></i></button>
          </div>
          <div class="cell-sub mono text-truncate" style="max-width:130px" title="${esc(r.twofa)}">${esc(r.twofa)}${copyBtn(r.twofa, 'Secret 2FA')}</div>
        </div>`;
      };

      const table = dataTable(listCard.querySelector('.card-body'), {
        rowKey: 'id',
        pageSize: 50,
        selectable: true,
        toolbar: `
          <select class="form-select form-select-sm" data-country style="width:auto">
            <option value="">Tất cả nước</option>
          </select>
          <select class="form-select form-select-sm" data-zfilter style="width:auto">
            <option value="all">Tất cả (0 & cận 0 view)</option>
            <option value="exact0">Đúng 0 view 30d</option>
            <option value="near0">Cận 0 view (1–20 view)</option>
          </select>
          <button type="button" class="btn btn-sm btn-outline-success" data-action="bulkAction" data-bulk-btn>
            <i class="bi bi-arrow-counterclockwise me-1"></i>Đưa đã chọn về dàn chính
          </button>
          <button type="button" class="btn btn-sm btn-outline-primary" data-action="exportCsv" title="Tải file CSV đầy đủ thông số đang lọc">
            <i class="bi bi-download me-1"></i>Xuất CSV
          </button>
          <button type="button" class="btn btn-sm btn-outline-secondary" data-action="reload">
            <i class="bi bi-arrow-repeat me-1"></i>Tải lại
          </button>`,
        columns: [
          {
            key: 'id', label: 'ID / TikTok', width: '205px',
            text: (r) => `${r.id} ${r.username} ${r.original_username} ${r.country} ${r.status} ${r.session_state} ${r.email} ${r.vpn_config} ${r.source_channel} ${r.fix_note}`,
            render: (r) => {
              const u = String(r.username || '').replace(/^@+/, '').trim();
              const flag = FLAGS[r.country] ? `${FLAGS[r.country]} ` : '';
              const link = u
                ? `<a href="https://www.tiktok.com/@${encodeURIComponent(u)}" target="_blank" rel="noopener" class="fw-semibold text-decoration-none">@${esc(u)} <i class="bi bi-box-arrow-up-right" style="font-size:.72em"></i></a>`
                : '<b>@—</b>';
              const sessTone = String(r.session_state || '').toLowerCase() === 'ok' ? 'success' : 'warning';
              const pauseBadge = r.auto_paused ? tag('secondary', 'Auto OFF') : tag('danger', 'Auto ON');
              return `<div class="d-flex align-items-center gap-1 flex-wrap"><span class="mono text-body-secondary">#${r.id}</span>${link}${copyBtn(u, 'Username')}</div>`
                + `<div class="d-flex align-items-center gap-1 flex-wrap mt-1"><span class="badge text-bg-light border text-body">${flag}${esc(r.country)}</span>${tag(sessTone, `Sess: ${r.session_state || '—'}`)}${pauseBadge}</div>`
                + (r.original_username ? `<div class="cell-sub">Gốc: @${esc(r.original_username)}</div>` : '');
            },
          },
          {
            key: 'views_30d', label: 'Chỉ số 30d', width: '140px',
            render: (r) => {
              const vTone = r.views_30d === 0 ? 'danger' : 'warning text-dark';
              return `<div>${tag(vTone, `${fmt.num(r.views_30d)} view / 30d`)}</div>`
                + `<div class="cell-sub">0-view: ${r.zero_30d}/${r.vids_30d} bài · 7d: ${r.up_7d}</div>`
                + `<div class="cell-sub">FL ${fmt.num(r.followers)} · Like ${fmt.num(r.likes)} · Vid ${fmt.num(r.video_count)}</div>`;
            },
          },
          {
            key: 'password', label: 'Pass TikTok', width: '150px',
            render: (r) => r.password
              ? `<div class="d-flex align-items-center"><span class="mono small text-break">${esc(r.password)}</span>${copyBtn(r.password, 'Pass TikTok')}</div>`
              : '<span class="text-body-secondary small">—</span>',
          },
          {
            key: 'email', label: 'Mail & Pass Mail', width: '215px',
            render: (r) => r.email
              ? `<div class="d-flex align-items-center flex-wrap gap-1"><span class="mono small text-break">${esc(r.email)}</span>${copyBtn(r.email, 'Mail')} ${provBadge(r.mail_provider)}</div>`
                + (r.pass_mail ? `<div class="cell-sub mono">Pass: ${esc(r.pass_mail)}${copyBtn(r.pass_mail, 'Pass Mail')}</div>` : '')
              : '<span class="text-body-secondary small">—</span>',
          },
          { key: 'mail_code', label: 'OTP Mail', width: '115px', sort: false, render: renderMailCell },
          { key: 'totp_code', label: '2FA Live', width: '140px', sort: false, render: renderTotpCell },
          {
            key: 'vpn_config', label: 'VPN / Proxy / Nguồn', width: '205px',
            render: (r) => {
              const vpnShort = (r.vpn_config || '').replace(/^NordLive\//, '').replace(/\.nordvpn\.com\.conf$/, '');
              const ckBtn = r.has_cookie
                ? `<button type="button" class="btn btn-sm btn-outline-secondary py-0 px-1" data-action="copyCookie" data-id="${r.id}" title="Copy Cookie giải mã"><i class="bi bi-cookie me-1"></i>Cookie</button>`
                : '';
              const copyAllBtn = `<button type="button" class="btn btn-sm btn-outline-dark py-0 px-1" data-action="copyRow" data-id="${r.id}" title="Copy nhanh @user|pass|mail|passmail|2fa|vpn"><i class="bi bi-files me-1"></i>Full</button>`;
              return `<div class="small mono text-truncate" style="max-width:195px" title="${esc(r.vpn_location || r.vpn_config)}">${esc(vpnShort || '—')}${copyBtn(r.vpn_config, 'VPN')}</div>`
                + (r.source_channel ? `<div class="cell-sub text-truncate" style="max-width:195px" title="${esc(r.yt_url)}">${esc(r.topic_group || '')} · ${esc(r.source_channel)}</div>` : '')
                + `<div class="mt-1 d-flex gap-1 flex-wrap">${ckBtn}${copyAllBtn}</div>`;
            },
          },
          {
            key: 'fix_note', label: 'Ghi chú / Thao tác', width: '175px', sort: false,
            render: (r) => {
              const actionBtn = r.in_menu
                ? `<button type="button" class="btn btn-sm btn-outline-success text-nowrap" data-action="restoreOne" data-id="${r.id}" title="Đã fix xong — đưa lại dàn chính & bật auto-upload"><i class="bi bi-check2-circle me-1"></i>Fix xong</button>`
                : `<button type="button" class="btn btn-sm btn-outline-danger text-nowrap" data-action="moveOne" data-id="${r.id}" title="Chuyển sang Bóp view & dừng auto-upload"><i class="bi bi-arrow-right-circle me-1"></i>Chuyển</button>`;
              const noteBtn = `<button type="button" class="btn btn-sm btn-outline-secondary" data-action="editNote" data-id="${r.id}" title="Ghi chú tiến độ fix tay"><i class="bi bi-pencil"></i></button>`;
              return `<div class="d-flex gap-1">${actionBtn}${noteBtn}</div>`
                + (r.fix_note ? `<div class="cell-sub text-truncate mt-1" style="max-width:165px" title="${esc(r.fix_note)}">${esc(r.fix_note)}</div>` : `<div class="cell-sub mt-1">${esc(r.reason || '')}</div>`);
            },
          },
        ],
      });

      const view = () => data.rows.filter((r) => {
        if (tab === 'in_menu' && !r.in_menu) return false;
        if (tab === 'candidates' && r.in_menu) return false;
        if (country && r.country !== country) return false;
        if (zeroFilter === 'exact0' && r.views_30d !== 0) return false;
        if (zeroFilter === 'near0' && r.views_30d === 0) return false;
        return true;
      });

      const syncUi = () => {
        const c = data.counts || {};
        ctx.el.querySelectorAll('[data-bv-tabs] [data-tab]').forEach((a) => a.classList.toggle('active', a.dataset.tab === tab));
        ctx.el.querySelector('[data-cnt-in]').textContent = fmt.num(c.in_menu || 0);
        ctx.el.querySelector('[data-cnt-cand]').textContent = fmt.num(c.candidates || 0);
        const btn = ctx.el.querySelector('[data-bulk-btn]');
        if (btn) {
          if (tab === 'in_menu') {
            btn.className = 'btn btn-sm btn-outline-success';
            btn.innerHTML = '<i class="bi bi-arrow-counterclockwise me-1"></i>Đưa đã chọn về dàn chính';
          } else {
            btn.className = 'btn btn-sm btn-outline-danger';
            btn.innerHTML = '<i class="bi bi-arrow-right-circle me-1"></i>Chuyển đã chọn → Bóp view';
          }
        }
        ctx.el.querySelector('[data-sum]').innerHTML = [
          ['Đang ở Bóp view', c.in_menu || 0, 'wrench-adjustable-circle', 'danger'],
          ['Đúng 0 view 30d', c.exact_zero || 0, 'eye-slash-fill', 'dark'],
          ['Cận 0 view (1–20)', c.near_zero || 0, 'graph-down', 'warning'],
          ['Đã dừng Auto-Upload', c.paused || 0, 'pause-circle-fill', 'secondary'],
          ['Có Pass / OTP Mail', `${c.with_pass || 0} / ${c.with_mail || 0}`, 'key-fill', 'info'],
        ].map(([l, v, i, t]) => `<div class="col-md col-6">${infoBox({ label: l, value: typeof v === 'number' ? fmt.num(v) : v, icon: i, tone: t })}</div>`).join('');
      };

      const syncCountries = () => {
        const sel = ctx.el.querySelector('[data-country]');
        const cur = country;
        sel.innerHTML = '<option value="">Tất cả nước</option>' + (data.countries || []).map((cc) => `<option value="${esc(cc)}">${esc(cc)}</option>`).join('');
        sel.value = (data.countries || []).includes(cur) ? cur : '';
        country = sel.value;
      };

      const load = async () => {
        table.setLoading(true);
        data = await api.get('/api/bop-view');
        if (data.server_time) clockOffsetMs = Number(data.server_time) * 1000 - Date.now();
        syncCountries();
        syncUi();
        table.clearSelection();
        table.setRows(view());
      };

      ctx.el.querySelector('[data-country]').addEventListener('change', (e) => { country = e.target.value; table.clearSelection(); table.setRows(view()); });
      ctx.el.querySelector('[data-zfilter]').addEventListener('change', (e) => { zeroFilter = e.target.value; table.clearSelection(); table.setRows(view()); });

      bindActions(ctx.el, {
        reload: () => load(),
        copy: (el) => copyText(el.dataset.val, el.dataset.label),
        switchTab(el) {
          tab = el.dataset.tab === 'candidates' ? 'candidates' : 'in_menu';
          syncUi();
          table.clearSelection();
          table.setRows(view());
        },
        async moveOne(el) {
          const r = await api.post('/api/bop-view/move', { ids: [Number(el.dataset.id)], pause_auto: true });
          toast(r.message, 'success');
          await load();
        },
        async restoreOne(el) {
          const id = Number(el.dataset.id);
          if (!(await confirm(`Đưa acc #${id} quay lại dàn chính và bật lại auto-upload?`))) return;
          const r = await api.post('/api/bop-view/restore', { ids: [id], resume_auto: true });
          toast(r.message, 'success');
          await load();
        },
        async bulkAction() {
          const ids = Array.from(table.selected).map((x) => Number(x)).filter((n) => !Number.isNaN(n));
          if (!ids.length) { toast('Chưa tích chọn acc nào', 'warning'); return; }
          if (tab === 'in_menu') {
            if (!(await confirm(`Đưa ${ids.length} acc đã chọn quay lại dàn chính & bật lại auto-upload?`))) return;
            const r = await api.post('/api/bop-view/restore', { ids, resume_auto: true });
            toast(r.message, 'success');
          } else {
            if (!(await confirm(`Chuyển ${ids.length} acc đã chọn sang menu Bóp view & tạm dừng auto-upload?`))) return;
            const r = await api.post('/api/bop-view/move', { ids, pause_auto: true });
            toast(r.message, 'success');
          }
          await load();
        },
        async getMail(el) {
          const id = Number(el.dataset.id);
          const r = await api.post('/api/account-vault/mail-code', { source: 'channels', id });
          if (r.ok && r.code) {
            mailCodes.set(id, { ok: true, code: r.code });
            copyText(r.code, `Mã Mail (${r.code})`);
          } else {
            mailCodes.set(id, { ok: false, msg: r.message || 'Không có mã' });
            toast(r.message || 'Không thấy mã OTP', 'warning');
          }
          const row = data.rows.find((x) => x.id === id);
          const cell = ctx.el.querySelector(`[data-mail-cell="${id}"]`);
          if (row && cell) cell.outerHTML = renderMailCell(row);
        },
        async copyCookie(el) {
          const id = Number(el.dataset.id);
          const r = await api.get(`/api/bop-view/${id}/cookie`);
          if (r.ok && r.cookie) await copyText(r.cookie, `Cookie #${id}`);
        },
        copyRow(el) {
          const id = Number(el.dataset.id);
          const r = data.rows.find((x) => x.id === id);
          if (!r) return;
          const line = [`#${r.id}`, `@${r.username}`, r.country, r.password, r.email, r.pass_mail, r.twofa, r.vpn_config].join(' | ');
          copyText(line, `Full info #${id}`);
        },
        async editNote(el) {
          const id = Number(el.dataset.id);
          const row = data.rows.find((x) => x.id === id);
          const next = window.prompt(`Ghi chú fix tay cho #${id} @${row ? row.username : ''}:`, (row && row.fix_note) || '');
          if (next === null) return;
          await api.post('/api/bop-view/note', { channel_id: id, fix_note: next });
          toast('Đã lưu ghi chú', 'success');
          await load();
        },
        exportCsv() {
          const rows = view();
          if (!rows.length) { toast('Không có dữ liệu để xuất', 'warning'); return; }
          const cols = ['id', 'username', 'country', 'status', 'session_state', 'views_30d', 'vids_30d', 'zero_30d', 'followers', 'likes', 'video_count', 'password', 'email', 'pass_mail', 'mail_provider', 'twofa', 'vpn_config', 'vpn_location', 'source_channel', 'fix_note'];
          const escCsv = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
          const csv = [cols.join(','), ...rows.map((r) => cols.map((k) => escCsv(r[k])).join(','))].join('\n');
          const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = `bop_view_${new Date().toISOString().slice(0, 10)}.csv`;
          a.click();
          URL.revokeObjectURL(a.href);
        },
      });

      ctx.every(1000, () => {
        const ts = nowSec();
        ctx.el.querySelectorAll('[data-totp-secret]').forEach((box) => {
          const t = computeTotp(box.dataset.totpSecret, ts);
          if (!t) return;
          const warn = t.rem <= 5;
          const cEl = box.querySelector('[data-totp-code]');
          const cpEl = box.querySelector('[data-totp-copy]');
          const rEl = box.querySelector('[data-totp-rem]');
          if (cEl) { cEl.textContent = t.code; cEl.dataset.val = t.code; cEl.className = `badge text-bg-${warn ? 'warning' : 'success'} mono`; }
          if (cpEl) cpEl.dataset.val = t.code;
          if (rEl) { rEl.textContent = `${t.rem}s`; rEl.className = `small mono ${warn ? 'text-danger fw-semibold' : 'text-body-secondary'}`; }
        });
      });

      await load();
    },
  });
})();
