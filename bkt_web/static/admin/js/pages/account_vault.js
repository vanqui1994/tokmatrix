/* Tab Tài khoản & OTP: đồng bộ 2 tab Acc sống ổn / Acc bị Shadowban với tab Channels, hiển thị ID, Quốc gia, Pass TikTok, Mail, 2FA + Get Code Mail, Code 2FA real-time & chuyển trạng thái 2 chiều. */
(function () {
  const { api, esc, fmt, toast, card, dataTable, bindActions, confirm, infoBox } = App;
  const tag = (tone, text) => `<span class="badge text-bg-${tone}">${esc(text)}</span>`;

  // Pure-JS RFC 6238 TOTP (SHA-1/HMAC-SHA1) — chạy real-time trên cả HTTP lẫn HTTPS, khớp 100% browser_engine.get_2fa
  const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  function b32Decode(str) {
    const clean = String(str || '').toUpperCase().replace(/[^A-Z2-7]/g, '');
    const out = [];
    let bits = 0, val = 0;
    for (let i = 0; i < clean.length; i++) {
      val = (val << 5) | B32.indexOf(clean[i]);
      bits += 5;
      if (bits >= 8) {
        bits -= 8;
        out.push((val >>> bits) & 0xff);
      }
    }
    return new Uint8Array(out);
  }

  function sha1(bytes) {
    const len = bytes.length;
    const bitLen = len * 8;
    const paddedLen = Math.ceil((len + 9) / 64) * 64;
    const buf = new Uint8Array(paddedLen);
    buf.set(bytes);
    buf[len] = 0x80;
    const dv = new DataView(buf.buffer);
    dv.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
    dv.setUint32(paddedLen - 4, bitLen >>> 0, false);

    let h0 = 0x67452301, h1 = 0xefcdab89, h2 = 0x98badcfe, h3 = 0x10325476, h4 = 0xc3d2e1f0;
    const w = new Uint32Array(80);
    for (let off = 0; off < paddedLen; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 80; i++) {
        const x = w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16];
        w[i] = ((x << 1) | (x >>> 31)) >>> 0;
      }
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
    const out = new Uint8Array(20);
    const odv = new DataView(out.buffer);
    odv.setUint32(0, h0, false); odv.setUint32(4, h1, false); odv.setUint32(8, h2, false);
    odv.setUint32(12, h3, false); odv.setUint32(16, h4, false);
    return out;
  }

  function hmacSha1(key, msg) {
    const k = key.length > 64 ? sha1(key) : key;
    const inner = new Uint8Array(64 + msg.length);
    const outer = new Uint8Array(64 + 20);
    for (let i = 0; i < 64; i++) {
      const b = i < k.length ? k[i] : 0;
      inner[i] = b ^ 0x36;
      outer[i] = b ^ 0x5c;
    }
    inner.set(msg, 64);
    outer.set(sha1(inner), 64);
    return sha1(outer);
  }

  function computeTotp(secret, nowSec) {
    const key = b32Decode(secret);
    if (!key.length) return null;
    const ctr = Math.floor(nowSec / 30);
    const msg = new Uint8Array(8);
    const dv = new DataView(msg.buffer);
    dv.setUint32(0, Math.floor(ctr / 0x100000000), false);
    dv.setUint32(4, ctr >>> 0, false);
    const dig = hmacSha1(key, msg);
    const off = dig[19] & 0x0f;
    const num = (((dig[off] & 0x7f) << 24) | (dig[off + 1] << 16) | (dig[off + 2] << 8) | dig[off + 3]) >>> 0;
    return { code: String(num % 1000000).padStart(6, '0'), rem: 30 - (nowSec % 30) };
  }

  async function copyText(text, label) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast(`Đã copy ${label || text}`, 'success');
    } catch (_) {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.append(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      toast(`Đã copy ${label || text}`, 'success');
    }
  }

  const copyBtn = (val, label) => val
    ? `<button type="button" class="btn btn-link btn-sm p-0 ms-1 text-body-secondary" data-action="copy" data-val="${esc(val)}" data-label="${esc(label)}" title="Copy ${esc(label)}"><i class="bi bi-clipboard"></i></button>`
    : '';

  const provBadge = (p) => ({
    oauth2: tag('primary', 'OAuth2'),
    mailforspam: tag('info', 'MailForSpam'),
    '5phut': tag('success', '5phut'),
    manual: tag('secondary', 'Manual'),
  }[p] || '');

  const FLAGS = { DE: '🇩🇪', GB: '🇬🇧', UK: '🇬🇧', US: '🇺🇸', KR: '🇰🇷', JP: '🇯🇵', FR: '🇫🇷', VN: '🇻🇳' };
  const countryCell = (cc) => {
    const c = String(cc || '').toUpperCase();
    return c ? `<span class="badge text-bg-light border text-body">${FLAGS[c] ? FLAGS[c] + ' ' : ''}${esc(c)}</span>` : '<span class="text-body-secondary">—</span>';
  };

  App.page({
    id: 'account-vault',
    group: 'accounts',
    title: 'Tài khoản & OTP',
    icon: 'key-fill',
    desc: 'Đồng bộ toàn bộ kênh từ tab Channels — xem ID, Quốc gia, Pass, Mail, mã Mail OTP & Code 2FA real-time',
    async render(ctx) {
      const normTab = (s) => (s === 'shadowban' || s === 'zero-view') ? 'shadowban' : (s === 'healthy' || s === 'dead' || s === 'all') ? s : 'all';
      let tab = normTab(ctx.sub);
      let source = 'channels';
      let country = '';
      let onlyFilter = 'all';
      let data = { rows: [], countries: [], counts: {} };
      let sources = {};
      let clockOffsetMs = 0;
      const mailCodes = new Map();

      const nowSec = () => Math.floor((Date.now() + clockOffsetMs) / 1000);

      ctx.el.innerHTML = `
        <div class="row g-3 mb-3" data-sum></div>
        <ul class="nav nav-tabs mb-3" data-vault-tabs>
          <li class="nav-item">
            <a class="nav-link ${tab === 'all' ? 'active' : ''}" href="#" data-action="switchTab" data-tab="all">
              <i class="bi bi-grid-fill text-primary me-1"></i>Tất cả kênh
              <span class="badge text-bg-primary rounded-pill ms-1" data-cnt-all>0</span>
            </a>
          </li>
          <li class="nav-item">
            <a class="nav-link ${tab === 'healthy' ? 'active' : ''}" href="#" data-action="switchTab" data-tab="healthy">
              <i class="bi bi-check-circle-fill text-success me-1"></i>Acc sống ổn
              <span class="badge text-bg-success rounded-pill ms-1" data-cnt-healthy>0</span>
            </a>
          </li>
          <li class="nav-item">
            <a class="nav-link ${tab === 'shadowban' ? 'active' : ''}" href="#" data-action="switchTab" data-tab="shadowban">
              <i class="bi bi-exclamation-triangle-fill text-danger me-1"></i>Acc bị Shadowban
              <span class="badge text-bg-danger rounded-pill ms-1" data-cnt-sb>0</span>
            </a>
          </li>
          <li class="nav-item d-none" data-li-dead>
            <a class="nav-link ${tab === 'dead' ? 'active' : ''}" href="#" data-action="switchTab" data-tab="dead">
              <i class="bi bi-slash-circle-fill text-secondary me-1"></i>Acc DIE
              <span class="badge text-bg-secondary rounded-pill ms-1" data-cnt-dead>0</span>
            </a>
          </li>
        </ul>
        <div data-list></div>`;

      const listCard = card({ title: 'Danh sách tài khoản TikTok', icon: 'shield-lock', body: '' });
      ctx.el.querySelector('[data-list]').append(listCard);

      const renderMailCell = (r) => {
        const mc = mailCodes.get(r.key);
        const btn = r.can_get_mail
          ? `<button type="button" class="btn btn-sm btn-outline-primary" data-action="getMail" data-key="${esc(r.key)}" data-src="${esc(r.source)}" data-id="${r.id}"><i class="bi bi-envelope-open me-1"></i>Get Code Mail</button>`
          : `<span class="text-body-secondary small">—</span>`;
        if (!mc) return `<div data-mail-cell="${esc(r.key)}">${btn}</div>`;
        const resHtml = mc.ok
          ? `<div class="mt-1 d-flex align-items-center gap-1"><span class="badge text-bg-success fs-6 mono" role="button" data-action="copy" data-val="${esc(mc.code)}" data-label="Mã Mail">${esc(mc.code)}</span>${copyBtn(mc.code, 'Mã Mail')}</div>${mc.subject ? `<div class="cell-sub text-truncate" style="max-width:190px" title="${esc(mc.subject)}">${esc(mc.subject)}</div>` : ''}`
          : `<div class="small text-danger mt-1">${esc(mc.msg || 'Không có mã')}</div>`;
        return `<div data-mail-cell="${esc(r.key)}">${btn}${resHtml}</div>`;
      };

      const renderTotpCell = (r) => {
        if (!r.has_2fa || !r.twofa) return '<span class="text-body-secondary small">—</span>';
        const t = computeTotp(r.twofa, nowSec());
        const code = (t && t.code) || r.totp_code || '------';
        const rem = t ? t.rem : (30 - (nowSec() % 30));
        const warn = rem <= 5;
        return `<div class="d-flex align-items-center gap-1" data-totp-secret="${esc(r.twofa)}">
          <span class="badge text-bg-${warn ? 'warning' : 'success'} fs-6 mono" role="button" data-action="copy" data-totp-code data-val="${esc(code)}" data-label="Mã 2FA" title="Bấm để copy mã 2FA">${esc(code)}</span>
          <span class="small mono ${warn ? 'text-danger fw-semibold' : 'text-body-secondary'}" data-totp-rem>${rem}s</span>
          <button type="button" class="btn btn-link btn-sm p-0 text-body-secondary" data-action="copy" data-totp-copy data-val="${esc(code)}" data-label="Mã 2FA" title="Copy Mã 2FA"><i class="bi bi-clipboard"></i></button>
        </div>`;
      };

      const renderSwitchCell = (r) => {
        if (r.is_dead) {
          return '<span class="badge text-bg-secondary" title="Kênh đang ở trạng thái DIE trên tab Channels">DIE</span>';
        }
        return r.is_shadowbanned
          ? `<button type="button" class="btn btn-sm btn-outline-success text-nowrap" data-action="moveOne" data-target="healthy" data-src="${esc(r.source)}" data-id="${r.id}" title="Gỡ Shadowban / ngâm VPN → Acc sống ổn"><i class="bi bi-arrow-left-circle me-1"></i>Sống ổn</button>`
          : `<button type="button" class="btn btn-sm btn-outline-danger text-nowrap" data-action="moveOne" data-target="shadowban" data-src="${esc(r.source)}" data-id="${r.id}" title="Đưa sang Acc bị Shadowban (ngâm VPN 24h)"><i class="bi bi-arrow-right-circle me-1"></i>Shadowban</button>`;
      };

      const sourceOf = (r) => (r.source === 'channels' ? sources[r.id] : null);
      const renderSourceCell = (r) => {
        const s = sourceOf(r);
        if (!s) return '<span class="text-body-secondary small">—</span>';
        const label = s.name || s.source;
        const src = !s.source ? '<span class="badge text-bg-warning">Chưa có nguồn</span>'
          : /^https?:\/\//i.test(s.source) ? `<a href="${esc(s.source)}" target="_blank" rel="noopener" class="text-decoration-none">${esc(label)}</a>` : esc(label);
        return `<div class="text-truncate" style="max-width:180px" title="${esc(s.source)}">${src}</div>
          <div class="cell-sub">${esc(s.topic || 'chưa có chủ đề')}</div>
          ${r.is_dead ? '' : `<button type="button" class="btn btn-sm btn-outline-primary text-nowrap mt-1" data-action="changeSource" data-key="${esc(r.key)}"><i class="bi bi-search me-1"></i>Tìm &amp; đổi nguồn</button>`}`;
      };

      const patchCell = (attr, key, renderFn) => {
        const row = data.rows.find((x) => x.key === key);
        const cur = ctx.el.querySelector(`[${attr}="${CSS.escape(key)}"]`);
        if (row && cur) cur.outerHTML = renderFn(row);
        else table.setRows(view());
      };

      const table = dataTable(listCard.querySelector('.card-body'), {
        rowKey: 'key',
        pageSize: 50,
        selectable: true,
        toolbar: `
          <select class="form-select form-select-sm" data-source style="width:auto">
            <option value="channels">Kênh chính (channels)</option>
            <option value="staged">Acc chờ duyệt (staged)</option>
            <option value="tiktok_accounts">Kho TikTokAccounts</option>
            <option value="all">Tất cả (gộp)</option>
          </select>
          <select class="form-select form-select-sm" data-country style="width:auto">
            <option value="">Tất cả nước</option>
          </select>
          <select class="form-select form-select-sm" data-only style="width:auto">
            <option value="all">Tất cả acc</option>
            <option value="mail">Chỉ acc có Mail</option>
            <option value="getmail">Chỉ acc lấy được Code Mail</option>
            <option value="2fa">Chỉ acc có 2FA</option>
            <option value="nosource">Chỉ acc chưa có nguồn</option>
          </select>
          <button type="button" class="btn btn-sm btn-outline-danger" data-action="moveSel" data-bulk-btn>
            <i class="bi bi-arrow-right-circle me-1"></i>Chuyển đã chọn → Shadowban
          </button>
          <button type="button" class="btn btn-sm btn-outline-primary" data-action="syncChannels" title="Đồng bộ Pass, Mail OTP & 2FA từ tab Channels">
            <i class="bi bi-arrow-left-right me-1"></i>Đồng bộ Channels
          </button>
          <button type="button" class="btn btn-sm btn-outline-secondary" data-action="reload"><i class="bi bi-arrow-repeat me-1"></i>Tải lại</button>`,
        columns: [
          {
            key: 'id', label: 'ID / TikTok', width: '195px',
            text: (r) => `${r.id} ${r.username} ${r.original_username || ''} ${r.status} ${r.health_reason || ''}`,
            render: (r) => {
              const u = String(r.username || '').replace(/^@+/, '').trim();
              const userHtml = u
                ? `<a href="https://www.tiktok.com/@${encodeURIComponent(u)}" target="_blank" rel="noopener" class="fw-semibold text-decoration-none" title="Mở https://www.tiktok.com/@${esc(u)}">@${esc(u)} <i class="bi bi-box-arrow-up-right" style="font-size:.72em"></i></a>`
                : '<b>@—</b>';
              const subTitle = `${r.health_reason || r.status || ''}${r.original_username ? ` · gốc: @${r.original_username}` : ''}`;
              return `<div class="d-flex align-items-center gap-1"><span class="mono text-body-secondary">#${r.id}</span>${userHtml}${copyBtn(u, 'ID TikTok')}</div>`
                + `<div class="cell-sub text-truncate" style="max-width:185px" title="${esc(subTitle)}">${esc(r.status || '—')}${r.health_reason ? ` · ${esc(r.health_reason)}` : ''}</div>`;
            },
          },
          {
            key: 'yt_source', label: 'Nguồn / Chủ đề', width: '195px',
            sort: (r) => { const s = sourceOf(r); return s ? `${s.topic} ${s.name}` : ''; },
            text: (r) => { const s = sourceOf(r); return s ? `${s.name} ${s.source} ${s.topic}` : ''; },
            render: renderSourceCell,
          },
          { key: 'country', label: 'Quốc gia', width: '92px', render: (r) => countryCell(r.country) },
          {
            key: 'password', label: 'Pass TikTok', width: '160px',
            render: (r) => r.password
              ? `<span class="mono">${esc(r.password)}</span>${copyBtn(r.password, 'Pass TikTok')}`
              : '<span class="text-body-secondary">—</span>',
          },
          {
            key: 'email', label: 'Mail',
            text: (r) => `${r.email} ${r.pass_mail} ${r.mail_provider}`,
            render: (r) => r.email
              ? `<div><span class="mono small">${esc(r.email)}</span>${copyBtn(r.email, 'Mail')} ${provBadge(r.mail_provider)}</div>`
                + (r.pass_mail ? `<div class="cell-sub mono">Pass mail: ${esc(r.pass_mail)}${copyBtn(r.pass_mail, 'Pass Mail')}</div>` : '')
              : '<span class="text-body-secondary">—</span>',
          },
          {
            key: 'twofa', label: '2FA', width: '170px',
            render: (r) => r.twofa
              ? `<span class="mono small text-break">${esc(r.twofa)}</span>${copyBtn(r.twofa, 'Secret 2FA')}`
              : '<span class="text-body-secondary">—</span>',
          },
          { key: 'mail_code', label: 'Code Mail', width: '175px', sort: false, render: renderMailCell },
          { key: 'totp_code', label: 'Code 2FA (Live)', width: '145px', sort: false, render: renderTotpCell },
          { key: 'switch_st', label: 'Trạng thái', width: '120px', sort: false, render: renderSwitchCell },
        ],
      });

      const view = () => data.rows.filter((r) => {
        if (tab === 'healthy' && !r.is_healthy) return false;
        if (tab === 'shadowban' && !r.is_shadowbanned) return false;
        if (tab === 'dead' && !r.is_dead) return false;
        if (country && r.country !== country) return false;
        if (onlyFilter === 'mail' && !r.email) return false;
        if (onlyFilter === 'getmail' && !r.can_get_mail) return false;
        if (onlyFilter === '2fa' && !r.has_2fa) return false;
        if (onlyFilter === 'nosource' && (!sourceOf(r) || sourceOf(r).source)) return false;
        return true;
      });

      const syncTabUi = () => {
        ctx.el.querySelectorAll('[data-vault-tabs] [data-tab]').forEach((a) => {
          a.classList.toggle('active', a.dataset.tab === tab);
        });
        const allCnt = data.rows.length;
        const hCnt = data.rows.filter((r) => r.is_healthy).length;
        const sbCnt = data.rows.filter((r) => r.is_shadowbanned).length;
        const deadCnt = data.rows.filter((r) => r.is_dead).length;
        const elAll = ctx.el.querySelector('[data-cnt-all]');
        const elH = ctx.el.querySelector('[data-cnt-healthy]');
        const elS = ctx.el.querySelector('[data-cnt-sb]');
        const elD = ctx.el.querySelector('[data-cnt-dead]');
        const liDead = ctx.el.querySelector('[data-li-dead]');
        if (elAll) elAll.textContent = fmt.num(allCnt);
        if (elH) elH.textContent = fmt.num(hCnt);
        if (elS) elS.textContent = fmt.num(sbCnt);
        if (elD) elD.textContent = fmt.num(deadCnt);
        if (liDead) liDead.classList.toggle('d-none', deadCnt === 0 && tab !== 'dead');

        const bulkBtn = ctx.el.querySelector('[data-bulk-btn]');
        if (bulkBtn) {
          if (tab === 'dead') {
            bulkBtn.className = 'btn btn-sm btn-outline-danger d-none';
          } else if (tab === 'shadowban') {
            bulkBtn.className = 'btn btn-sm btn-outline-success';
            bulkBtn.innerHTML = '<i class="bi bi-arrow-left-circle me-1"></i>Chuyển đã chọn → Sống ổn';
          } else {
            bulkBtn.className = 'btn btn-sm btn-outline-danger';
            bulkBtn.innerHTML = '<i class="bi bi-arrow-right-circle me-1"></i>Chuyển đã chọn → Shadowban';
          }
        }
      };

      const renderSum = () => {
        const c = data.counts || {};
        ctx.el.querySelector('[data-sum]').innerHTML = [
          {
            label: 'Tổng tài khoản',
            value: fmt.num(c.total || 0),
            sub: `Có Pass: ${fmt.num(c.with_pass || 0)}/${fmt.num(c.total || 0)} kênh`,
            icon: 'people-fill', tone: 'primary', active: tab === 'all', action: 'switchTab', tab: 'all',
          },
          {
            label: 'Acc sống ổn',
            value: fmt.num(c.healthy || 0),
            sub: 'Đồng bộ trực tiếp với Channels',
            icon: 'check-circle-fill', tone: 'success', active: tab === 'healthy', action: 'switchTab', tab: 'healthy',
          },
          {
            label: 'Acc bị Shadowban',
            value: fmt.num(c.shadowban || 0),
            sub: c.dead ? `${fmt.num(c.dead)} acc DIE` : 'Không có acc DIE',
            icon: 'exclamation-triangle-fill', tone: 'danger', active: tab === 'shadowban', action: 'switchTab', tab: 'shadowban',
          },
          {
            label: 'Mail OTP & 2FA Live',
            value: `${fmt.num(c.can_get_mail || 0)} Mail · ${fmt.num(c.with_2fa || 0)} 2FA`,
            sub: `Có Mail: ${fmt.num(c.with_mail || 0)}/${fmt.num(c.total || 0)} kênh`,
            icon: 'shield-lock-fill', tone: 'info',
          },
        ].map((x) => `<div class="col-md-3 col-6">${infoBox(x)}</div>`).join('');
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
        [data, sources] = await Promise.all([
          api.get(`/api/account-vault?source=${encodeURIComponent(source)}`),
          api.get('/api/channel-sources', undefined, { quiet: true }).then((r) => r.sources || {}, () => ({})),
        ]);
        if (data.server_time) clockOffsetMs = Number(data.server_time) * 1000 - Date.now();
        renderSum();
        syncCountries();
        syncTabUi();
        table.clearSelection();
        table.setRows(view());
      };

      const moveStatus = async (items, target) => {
        if (!items.length) { toast('Chưa chọn tài khoản nào', 'warning'); return; }
        const r = await api.post('/api/account-vault/status', { items, target });
        toast(r.message || 'Đã cập nhật trạng thái', 'success');
        await load();
      };

      ctx.el.querySelector('[data-source]').addEventListener('change', (e) => { source = e.target.value; load(); });
      ctx.el.querySelector('[data-country]').addEventListener('change', (e) => { country = e.target.value; table.clearSelection(); table.setRows(view()); });
      ctx.el.querySelector('[data-only]').addEventListener('change', (e) => { onlyFilter = e.target.value; table.clearSelection(); table.setRows(view()); });

      bindActions(ctx.el, {
        reload: () => load(),
        changeSource(el) {
          const r = data.rows.find((x) => x.key === el.dataset.key);
          if (r) App.showSource({ id: r.id, username: r.username }, load);
        },
        async syncChannels(el) {
          el.disabled = true;
          try {
            const r = await api.post('/api/account-vault/sync', {});
            toast(r.message || 'Đã đồng bộ dữ liệu từ Channels', 'success');
            await load();
          } finally {
            el.disabled = false;
          }
        },
        copy: (el) => copyText(el.dataset.val, el.dataset.label),
        switchTab(el) {
          tab = normTab(el.dataset.tab);
          renderSum();
          syncTabUi();
          table.clearSelection();
          table.setRows(view());
        },
        async moveOne(el) {
          await moveStatus([{ source: el.dataset.src, id: Number(el.dataset.id) }], el.dataset.target);
        },
        async moveSel() {
          if (tab === 'dead') return;
          const target = tab === 'shadowban' ? 'healthy' : 'shadowban';
          const deadKeys = new Set(data.rows.filter((r) => r.is_dead).map((r) => r.key));
          const items = Array.from(table.selected)
            .filter((k) => !deadKeys.has(k))
            .map((k) => {
              const [src, id] = String(k).split(':');
              return { source: src, id: Number(id) };
            }).filter((x) => x.source && !Number.isNaN(x.id));
          if (!items.length) { toast('Chưa tích chọn tài khoản hợp lệ nào', 'warning'); return; }
          const lbl = target === 'shadowban' ? 'Acc bị Shadowban' : 'Acc sống ổn';
          if (!(await confirm(`Chuyển ${items.length} tài khoản đã chọn sang "${lbl}"?`))) return;
          await moveStatus(items, target);
        },
        async getMail(el) {
          const key = el.dataset.key;
          const r = await api.post('/api/account-vault/mail-code', { source: el.dataset.src, id: Number(el.dataset.id) });
          if (r.ok && r.code) {
            mailCodes.set(key, { ok: true, code: r.code, subject: r.subject || '' });
            copyText(r.code, `Mã Mail (${r.code})`);
          } else {
            mailCodes.set(key, { ok: false, msg: r.message || 'Không thấy mã OTP' });
            toast(r.message || 'Không thấy mã OTP', 'warning');
          }
          patchCell('data-mail-cell', key, renderMailCell);
        },
      });

      // Cập nhật toàn bộ mã 2FA đang hiển thị real-time từng giây, tự đổi mã mới khi sang chu kỳ 30s
      ctx.every(1000, () => {
        const nodes = ctx.el.querySelectorAll('[data-totp-secret]');
        if (!nodes.length) return;
        const ts = nowSec();
        nodes.forEach((box) => {
          const t = computeTotp(box.dataset.totpSecret, ts);
          if (!t) return;
          const warn = t.rem <= 5;
          const codeEl = box.querySelector('[data-totp-code]');
          const copyEl = box.querySelector('[data-totp-copy]');
          const remEl = box.querySelector('[data-totp-rem]');
          if (codeEl) {
            if (codeEl.textContent !== t.code) {
              codeEl.textContent = t.code;
              codeEl.dataset.val = t.code;
            }
            codeEl.className = `badge text-bg-${warn ? 'warning' : 'success'} fs-6 mono`;
          }
          if (copyEl && copyEl.dataset.val !== t.code) copyEl.dataset.val = t.code;
          if (remEl) {
            remEl.textContent = `${t.rem}s`;
            remEl.className = `small mono ${warn ? 'text-danger fw-semibold' : 'text-body-secondary'}`;
          }
        });
      });

      await load();
    },
  });
})();
