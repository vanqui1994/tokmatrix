/* Tìm ngách YouTube Shorts → đối chiếu TikTok (Mỏ vàng / Đã có) & Theo dõi kênh nguồn.
 * API: /api/ninesnier/channelsearch/* và /api/ninesnier/getvideo/* (bkt_web/ninesnier_parity.py). */
(function () {
  'use strict';
  const { api, esc, fmt, toast, card, dataTable, bindActions, confirm, modal, formModal, infoBox, tabs } = App;
  const VID_RE = /^[A-Za-z0-9_-]{8,15}$/;

  const FLAGS = { DE: '🇩🇪', GB: '🇬🇧', UK: '🇬🇧', KR: '🇰🇷', JP: '🇯🇵', US: '🇺🇸', FR: '🇫🇷', VN: '🇻🇳' };
  const TOPIC_LABELS = {
    DASHCAM_DE: '🚗 Giao thông / Dashcam Đức',
    POLICE_DE: '🚓 Cảnh sát / Tài liệu Đức',
    MOVIE_DE: '🎬 Phim / Series Đức',
    DASHCAM_GB: '🇬🇧 Giao thông / Dashcam Anh',
    POLICE_GB: '🇬🇧 Cảnh sát / Tài liệu Anh',
    MOVIE_GB: '🇬🇧 Phim / Series Anh',
    EAT_KR: '🍜 Ẩm thực / Mukbang Hàn',
    VLOG_KR: '🏠 Vlog Đời sống Hàn',
    JP: '🎵 Nhật Bản (JP)',
  };
  const AV_COLORS = ['#0284c7', '#111827', '#4338ca', '#065f46', '#9a3412', '#1e3a8a', '#991b1b', '#5b21b6'];

  const safeHttp = (u) => {
    const s = String(u || '').trim();
    return /^https?:\/\//i.test(s) ? s : '';
  };

  const compact = (n) => {
    n = Number(n) || 0;
    if (n >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
    if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
    return String(Math.round(n));
  };

  const effViews = (r) => {
    const tv = Number(r.total_views) || 0;
    return tv > 0 ? tv : (Number(r.avg_views) || 0) * Math.max(1, Number(r.video_count) || 1);
  };

  const isGold = (r) => String(r.tiktok_status || '') !== 'MATCHED_ON_TIKTOK';

  function parseSamples(r) {
    if (Array.isArray(r._samples)) return r._samples;
    const raw = String(r.sample_videos_json || '').trim();
    if (!raw) return r._samplesFetched ? [] : null;
    try {
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      r._samples = arr
        .filter((v) => v && VID_RE.test(String(v.id || '')))
        .slice(0, 6)
        .map((v) => ({ id: String(v.id), title: String(v.title || ''), views: Number(v.views) || 0 }));
      return r._samples;
    } catch (_) {
      return [];
    }
  }

  function thumbsCellHtml(r) {
    const list = parseSamples(r);
    if (list === null) {
      return '<div class="yn-video-strip">'
        + Array.from({ length: 5 }, () => '<span class="skeleton yn-vid-skel"></span>').join('')
        + '</div>';
    }
    if (!list.length) {
      return '<div class="text-body-secondary" style="font-size:.75rem"><i class="bi bi-camera-video-off me-1"></i>Chưa có video mẫu công khai</div>';
    }
    return '<div class="yn-video-strip">'
      + list.slice(0, 5).map((v) => {
        const tip = `${v.title || 'Video mẫu'}${v.views ? ` · ${compact(v.views)} views` : ''}`;
        return `<button type="button" class="yn-vid-thumb" `
          + `data-action="previewVid" data-id="${esc(r.id)}" data-vid="${esc(v.id)}" title="${esc(tip)}">`
          + `<img src="https://i.ytimg.com/vi/${esc(v.id)}/hqdefault.jpg" alt="" loading="lazy">`
          + `<span class="yn-vid-play"><i class="bi bi-play-fill"></i></span>`
          + `<span class="yn-vid-views">${esc(v.views ? compact(v.views) : 'Xem')}</span>`
          + `</button>`;
      }).join('')
      + '</div>';
  }

  function formatDomLabel(r) {
    const srPct = Math.round((Number(r.shorts_ratio) || 0) * 100);
    return String(r.dominant_content_type || '').trim()
      || (srPct >= 50 ? `⚡ Shorts (${srPct}%)` : (srPct > 0 ? `Ngắn & dài (${srPct}%)` : '🎬 Video dài'));
  }

  function tiktokStatusHtml(r, inline = false) {
    const gold = isGold(r);
    const ttH = String(r.tiktok_handle || '').trim();
    const ttFl = Number(r.tiktok_followers) || 0;
    const stHtml = gold
      ? '<span class="badge text-bg-success"><i class="bi bi-gem me-1"></i>Chưa đăng TikTok</span>'
      : `<a href="https://www.tiktok.com/@${encodeURIComponent(ttH.replace(/^@/, ''))}" target="_blank" rel="noopener" class="badge text-bg-warning text-dark text-decoration-none">`
        + `⚠️ Đã có ${esc(ttH || 'TikTok')}${ttFl > 0 ? ` · ${compact(ttFl)} FL` : ''}</a>`;
    const cid = Number(r.assigned_channel_id) || 0;
    const asgBadge = cid > 0
      ? `<span class="badge text-bg-primary">🔗 Acc #${cid} @${esc(String(r.assigned_username || '').replace(/^@/, ''))}</span>`
      : '';
    if (inline) return `<span class="d-inline-flex flex-wrap align-items-center gap-1">${stHtml}${asgBadge}</span>`;
    return stHtml + (asgBadge ? `<div class="mt-1">${asgBadge}</div>` : '');
  }

  function rowActionsHtml(r) {
    return `<div class="btn-group btn-group-sm">
      <button type="button" class="btn btn-outline-primary" data-action="watchOne" data-id="${esc(r.id)}" title="Đưa sang Theo dõi kênh nguồn">+ Theo dõi</button>
      <button type="button" class="btn btn-outline-success" data-action="reupOne" data-id="${esc(r.id)}" title="Mở Auto Reup kênh YouTube này">🚀 Reup</button>
      <button type="button" class="btn btn-outline-secondary" data-action="copyUrl" data-id="${esc(r.id)}" title="Copy link kênh YouTube"><i class="bi bi-clipboard"></i></button>
    </div>`;
  }

  function avatarHtml(r) {
    const name = String(r.name || r.handle || 'YT').trim();
    const words = name.replace(/^@/, '').split(/[\s\-_!|]+/).filter(Boolean);
    const initials = (words.length >= 2 ? words[0][0] + words[1][0] : (words[0] || 'YT').slice(0, 2)).toUpperCase();
    let h = 0;
    for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
    const bg = AV_COLORS[h % AV_COLORS.length];
    const localBase = String(r.avatar_local_path || '').split(/[\\/]/).pop();
    const imgSrc = localBase && /^[A-Za-z0-9._-]+$/.test(localBase)
      ? `/static/channel_avatars/${encodeURIComponent(localBase)}`
      : safeHttp(r.avatar);
    const fallback = `<span class="d-inline-flex align-items-center justify-content-center rounded-circle text-white fw-bold flex-shrink-0" style="width:36px;height:36px;background:${bg};font-size:.75rem">${esc(initials)}</span>`;
    if (!imgSrc) return fallback;
    return `<span class="d-inline-flex align-items-center justify-content-center rounded-circle text-white fw-bold flex-shrink-0 overflow-hidden position-relative" style="width:36px;height:36px;background:${bg};font-size:.75rem">`
      + `<span>${esc(initials)}</span>`
      + `<img src="${esc(imgSrc)}" alt="" loading="lazy" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover" onerror="this.remove()">`
      + `</span>`;
  }

  async function loadLiveChannels() {
    const res = await api.cached('/api/channels', null, 30000).catch(() => []);
    const list = Array.isArray(res) ? res : (res.channels || []);
    return list.filter((c) => c && c.id && c.status !== 'THÙNG RÁC' && !String(c.status || '').toUpperCase().includes('DIE'));
  }

  function channelOptionsHtml(channels, includeAuto = true) {
    const head = (includeAuto ? '<option value="-1">⚡ Tự chia đều vào các acc TikTok</option>' : '')
      + '<option value="0">0 — Chỉ tải về (chưa gắn acc)</option>';
    return head + channels.map((c) =>
      `<option value="${c.id}">#${c.id} @${esc(c.username || '')} (${esc(c.country || '?')})</option>`).join('');
  }

  App.page({
    id: 'youtube-niche',
    group: 'resources',
    title: 'Tìm ngách YouTube',
    icon: 'youtube',
    desc: 'Tìm kênh YouTube Shorts theo từ khóa ngách, đối chiếu TikTok (Mỏ vàng / Đã có) & đẩy sang Theo dõi / Auto Reup',
    async render(ctx) {
      const liveChannels = await loadLiveChannels();
      await tabs(ctx.el, ctx, [
        { id: 'search', label: 'Săn ngách YouTube → TikTok', icon: 'search', render: (el) => renderSearchTab(el, ctx, liveChannels) },
        { id: 'watcher', label: 'Kênh nguồn đang theo dõi', icon: 'broadcast', render: (el) => renderWatcherTab(el, ctx, liveChannels) },
      ]);
    },
  });

  async function renderSearchTab(root, ctx, liveChannels) {
    let allRows = [];
    let settings = {};
    let ccFilter = '';
    let ttFilter = '';
    let topicFilter = '';
    let kwExact = '';

    root.innerHTML = `
      <div class="row g-3 mb-3" data-kpis></div>
      <div data-search-box></div>
      <div data-table-box></div>`;

    root.querySelector('[data-search-box]').append(card({
      title: 'Quét kênh ngách YouTube Shorts mới',
      icon: 'youtube',
      tone: 'danger',
      tools: `
        <button class="btn btn-sm btn-outline-secondary me-1" data-action="cfgModal" title="Cài đặt YouTube Data API Key & ngưỡng lọc">
          <i class="bi bi-key me-1"></i><span data-key-lbl>API Key</span>
        </button>
        <button class="btn btn-sm btn-outline-primary" data-action="importCsv" title="Nạp lại toàn bộ file CSV trong thư mục csv/">
          <i class="bi bi-filetype-csv me-1"></i>Nạp lại CSV
        </button>`,
      body: `
        <form class="row g-2 align-items-end" data-search-form>
          <div class="col-lg-5 col-md-6">
            <label class="form-label small mb-1 fw-semibold">Từ khóa ngách YouTube</label>
            <input type="text" class="form-control form-control-sm" name="keyword" placeholder="VD: dashcam deutschland, polizei doku, korean street food, cat rescue..." required>
          </div>
          <div class="col-auto">
            <label class="form-label small mb-1">Số kênh</label>
            <input type="number" class="form-control form-control-sm" name="max_results" value="15" min="5" max="50" style="width:92px">
          </div>
          <div class="col-auto pb-1">
            <div class="form-check">
              <input class="form-check-input" type="checkbox" name="check_tiktok" id="yn-chk-tt" checked>
              <label class="form-check-label small" for="yn-chk-tt">Dò TikTok song song</label>
            </div>
          </div>
          <div class="col-auto">
            <button type="submit" class="btn btn-sm btn-success fw-semibold" data-action="runSearch">
              <i class="bi bi-rocket-takeoff me-1"></i>Tìm kênh mới
            </button>
          </div>
          <div class="col-12 small text-body-secondary" data-search-status></div>
        </form>`,
    }));

    const tblCard = card({
      title: 'Kho kênh YouTube nguồn',
      icon: 'collection-play',
      body: `
        <div class="d-flex flex-wrap gap-2 align-items-center mb-2" data-filter-pills>
          <div class="tm-country-strip" data-cc-pills></div>
          <div class="tm-country-strip" data-tt-pills></div>
          <select class="form-select form-select-sm" data-topic-sel style="width:auto;max-width:250px"></select>
          <span class="d-none" data-kw-chip></span>
        </div>
        <div class="yn-dt" data-dt-mount></div>`,
    });
    root.querySelector('[data-table-box]').append(tblCard);

    const inflightPreviews = new Set();
    let previewAlive = true;
    if (ctx.onCleanup) ctx.onCleanup(() => { previewAlive = false; });

    const dt = dataTable(tblCard.querySelector('[data-dt-mount]'), {
      rowKey: 'id',
      pageSize: 30,
      selectable: true,
      empty: 'Chưa có kênh YouTube phù hợp — nhập từ khóa ở trên để quét hoặc bấm Nạp lại CSV.',
      onRender(tbody) { loadVisiblePreviews(tbody); },
      toolbar: `
        <select class="form-select form-select-sm" data-target-sel style="width:auto;max-width:230px" title="Kênh TikTok nhận bài khi bấm Theo dõi">
          ${channelOptionsHtml(liveChannels, true)}
        </select>
        <button class="btn btn-sm btn-outline-primary" data-action="probeTikTok" title="Dò lại trên TikTok xem các kênh đang lọc đã có ai đăng chưa">
          <i class="bi bi-radar me-1"></i>Quét lại TikTok
        </button>
        <button class="btn btn-sm btn-info text-white" data-action="watchBatch" title="Đẩy các kênh đã tick (hoặc toàn bộ mỏ vàng đang lọc) sang Theo dõi">
          <i class="bi bi-broadcast me-1"></i>Theo dõi nhóm
        </button>
        <button class="btn btn-sm btn-warning" data-action="assignOneToOne" title="Gán 1-1 kênh YouTube vào acc TikTok cùng quốc gia + tải Avatar">
          <i class="bi bi-diagram-2 me-1"></i>Gán 1-1 theo QG
        </button>`,
      columns: [
        {
          key: 'name',
          label: 'Kênh YouTube & Video mẫu',
          text: (r) => `${r.name || ''} ${r.handle || ''} ${r.keyword || ''} ${r.topic_group || ''} ${r.country || ''}`,
          render: (r) => {
            const url = safeHttp(r.url);
            const cc = String(r.country || '').trim().toUpperCase();
            const ccBadge = cc ? `<span class="badge text-bg-light border">${FLAGS[cc] || '🌐'} ${esc(cc)}</span>` : '';
            const rawTag = r.keyword && !String(r.keyword).startsWith('CSV:')
              ? String(r.keyword).trim()
              : String(r.topic_group || '').trim();
            const kwTag = rawTag && rawTag.toUpperCase() !== cc
              ? `<span class="badge text-bg-light border">${esc(rawTag)}</span>`
              : '';
            const topic = String(r.main_topics || r.category || '').trim();
            const dom = formatDomLabel(r);
            const subs = Number(r.subscribers) || 0;
            const vids = Number(r.video_count) || 0;
            const tot = effViews(r);
            const avg = Number(r.avg_views) || 0;
            const w = Number(r.uploads_week) || 0;
            return `<div class="min-w-0">
              <div class="d-flex align-items-start gap-2">
                ${avatarHtml(r)}
                <div class="min-w-0 flex-grow-1">
                  <div class="d-flex flex-wrap align-items-center gap-1">
                    ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener" class="fw-semibold text-decoration-none text-truncate" style="max-width:240px">${esc(r.name || r.handle)}</a>` : `<span class="fw-semibold">${esc(r.name || r.handle)}</span>`}
                    ${ccBadge}${kwTag}
                  </div>
                  <div class="cell-sub text-truncate">
                    ${esc(r.handle || '')}${topic ? `<span class="d-lg-none">${r.handle ? ' · ' : ''}${esc(topic)}</span>` : ''}
                  </div>
                </div>
              </div>
              <div class="d-md-none mt-2 d-flex flex-wrap align-items-center gap-1 small">
                ${tiktokStatusHtml(r, true)}
                <span class="text-body-secondary w-100" style="font-size:.78rem">
                  <b>${compact(subs)}</b> subs · <b>${fmt.num(vids)}</b> bài · 👁 ${compact(tot)}${avg ? ` (~${compact(avg)}/bài)` : ''}${w ? ` · ⚡ ${w}/tuần` : ''} · ${esc(dom)}
                </span>
              </div>
              <div class="mt-2" data-preview-slot="${esc(r.id)}">${thumbsCellHtml(r)}</div>
              <div class="d-md-none mt-2">${rowActionsHtml(r)}</div>
            </div>`;
          },
        },
        {
          key: 'main_topics',
          label: 'Chủ đề & Định dạng',
          cls: 'd-none d-lg-table-cell',
          width: '210px',
          text: (r) => `${r.main_topics || ''} ${r.category || ''} ${r.dominant_content_type || ''}`,
          render: (r) => {
            const topic = String(r.main_topics || r.category || '').trim();
            const cc = String(r.country || '').trim().toUpperCase();
            const loc = String(r.latest_video_location || '').trim();
            return `<div class="small fw-semibold text-truncate-2">${esc(topic || '—')}</div>`
              + `<div class="cell-sub">${esc(formatDomLabel(r))}</div>`
              + (loc && loc.toUpperCase() !== cc ? `<div class="cell-sub">📍 ${esc(loc)}</div>` : '');
          },
        },
        {
          key: 'total_views',
          label: 'Chỉ số & Tần suất',
          cls: 'd-none d-md-table-cell',
          width: '210px',
          sort: (r) => effViews(r),
          render: (r) => {
            const subs = Number(r.subscribers) || 0;
            const vids = Number(r.video_count) || 0;
            const tot = effViews(r);
            const avg = Number(r.avg_views) || 0;
            const w = Number(r.uploads_week) || 0;
            const la = String(r.last_active || '').trim();
            return `<div class="small"><b>${compact(subs)}</b> subs · <b>${fmt.num(vids)}</b> bài</div>`
              + `<div class="cell-sub">👁 ${compact(tot)} tổng${avg ? ` · ~${compact(avg)}/bài` : ''}</div>`
              + `<div class="cell-sub">${w ? `⚡ ${w} bài/tuần` : '—'}${la ? ` · ${esc(la)}` : ''}</div>`;
          },
        },
        {
          key: 'tiktok_status',
          label: 'Trạng thái TikTok',
          cls: 'd-none d-md-table-cell',
          width: '170px',
          text: (r) => `${r.tiktok_status || ''} ${r.tiktok_handle || ''} ${r.assigned_username || ''}`,
          render: (r) => tiktokStatusHtml(r, false),
        },
        {
          key: '_act',
          label: 'Thao tác',
          cls: 'd-none d-md-table-cell text-end',
          sort: false,
          width: '175px',
          render: (r) => rowActionsHtml(r),
        },
      ],
    });

    function baseFiltered() {
      return allRows.filter((r) => {
        const cc = String(r.country || '').trim().toUpperCase();
        if (ccFilter === '__NEW__' && cc) return false;
        if (ccFilter && ccFilter !== '__NEW__' && cc !== ccFilter) return false;
        if (topicFilter) {
          const tg = `,${String(r.topic_group || '').toUpperCase()},`;
          if (!tg.includes(`,${topicFilter.toUpperCase()},`)) return false;
        }
        if (kwExact && String(r.keyword || '').trim().toLowerCase() !== kwExact.toLowerCase()) return false;
        return true;
      });
    }

    function activeFiltered() {
      return baseFiltered().filter((r) => {
        if (ttFilter === 'GOLD') return isGold(r);
        if (ttFilter === 'MATCHED') return !isGold(r);
        return true;
      });
    }

    function renderPillsAndKpis() {
      const ccCounts = {};
      let noCc = 0;
      const topics = new Set();
      for (const r of allRows) {
        const cc = String(r.country || '').trim().toUpperCase();
        if (cc) ccCounts[cc] = (ccCounts[cc] || 0) + 1;
        else noCc++;
        for (const t of String(r.topic_group || '').split(',')) {
          const s = t.trim().toUpperCase();
          if (s) topics.add(s);
        }
      }
      const ccList = [['', `Tất cả (${allRows.length})`]];
      for (const cc of ['DE', 'GB', 'KR', 'JP', ...Object.keys(ccCounts).filter((x) => !['DE', 'GB', 'KR', 'JP'].includes(x)).sort()]) {
        if (ccCounts[cc]) ccList.push([cc, `${FLAGS[cc] || ''} ${cc} (${ccCounts[cc]})`]);
      }
      if (noCc) ccList.push(['__NEW__', `✨ Mới tìm (${noCc})`]);
      root.querySelector('[data-cc-pills]').innerHTML = ccList.map(([v, lbl]) =>
        `<button type="button" class="tm-country-pill ${ccFilter === v ? 'active' : ''}" data-action="pickCc" data-val="${esc(v)}">${esc(lbl)}</button>`).join('');

      const base = baseFiltered();
      const goldN = base.filter(isGold).length;
      const matN = base.length - goldN;
      root.querySelector('[data-tt-pills]').innerHTML = [
        ['', `Tất cả (${base.length})`, 'active'],
        ['GOLD', `💎 Mỏ vàng (${goldN})`, 'bg-success border-success text-white'],
        ['MATCHED', `⚠️ Đã có (${matN})`, 'bg-warning border-warning text-dark'],
      ].map(([v, lbl, onCls]) =>
        `<button type="button" class="tm-country-pill ${ttFilter === v ? onCls : ''}" data-action="pickTt" data-val="${esc(v)}">${esc(lbl)}</button>`).join('');

      const topicSel = root.querySelector('[data-topic-sel]');
      const sortedTopics = [...topics].sort();
      topicSel.innerHTML = `<option value="">📂 Tất cả chủ đề (${sortedTopics.length})</option>`
        + sortedTopics.map((t) => `<option value="${esc(t)}" ${topicFilter === t ? 'selected' : ''}>${esc(TOPIC_LABELS[t] || t)} (${esc(t)})</option>`).join('');

      const kwChip = root.querySelector('[data-kw-chip]');
      if (kwExact) {
        kwChip.className = 'badge text-bg-info text-dark d-inline-flex align-items-center gap-1';
        kwChip.innerHTML = `Từ khóa: <b>${esc(kwExact)}</b> <button type="button" class="btn-close btn-close-sm ms-1" style="font-size:.6rem" data-action="clearKw" aria-label="Bỏ lọc"></button>`;
      } else {
        kwChip.className = 'd-none';
        kwChip.innerHTML = '';
      }

      const shown = activeFiltered();
      const shownGold = shown.filter(isGold).length;
      const qUsed = Number(settings.quota_used) || 0;
      const qLim = Number(settings.quota_limit) || 10000;
      const hasKey = Boolean(String(settings.api_key || '').trim());
      root.querySelector('[data-key-lbl]').textContent = hasKey ? 'API Key (Đã lưu)' : 'API Key (Miễn phí)';
      root.querySelector('[data-kpis]').innerHTML = [
        ['Kênh đang lọc', fmt.num(shown.length), `Tổng kho: ${fmt.num(allRows.length)} kênh`, 'collection-play', 'primary'],
        ['Mỏ vàng (Chưa đăng TT)', fmt.num(shownGold), 'Ưu tiên khai thác & gán 1-1', 'gem', 'success'],
        ['Đã có trên TikTok', fmt.num(shown.length - shownGold), 'Đã phát hiện handle trùng', 'exclamation-triangle', 'warning'],
        ['Quota YouTube API', `${fmt.num(qUsed)} / ${fmt.num(qLim)}`, hasKey ? `Ngày ${settings.quota_day || '—'} · Có API Key` : 'Chưa gắn key · dùng yt-dlp miễn phí', 'speedometer2', 'info'],
      ].map(([label, value, sub, icon, tone]) =>
        `<div class="col-xl-3 col-6">${infoBox({ label, value, sub, icon, tone })}</div>`).join('');

      dt.setRows(shown);
    }

    async function loadData() {
      dt.setLoading(true);
      const res = await api.get('/api/ninesnier/channelsearch/candidates', { limit: 1500 });
      allRows = res.candidates || [];
      settings = res.settings || {};
      renderPillsAndKpis();
    }

    function resolveTargetId(offset) {
      const selVal = Number(root.querySelector('[data-target-sel]')?.value ?? -1);
      if (selVal >= 0) return selVal;
      if (!liveChannels.length) return 0;
      return Number(liveChannels[offset % liveChannels.length].id) || 0;
    }

    const findRow = (id) => allRows.find((r) => String(r.id) === String(id));

    async function loadVisiblePreviews(tbody) {
      if (!tbody || !previewAlive) return;
      const missingIds = [];
      tbody.querySelectorAll('tr[data-key]').forEach((tr) => {
        const id = tr.dataset.key;
        if (!id || inflightPreviews.has(id)) return;
        const r = findRow(id);
        if (r && parseSamples(r) === null) missingIds.push(id);
      });
      if (!missingIds.length) return;
      const batch = missingIds.slice(0, 30);
      batch.forEach((id) => inflightPreviews.add(id));
      try {
        const resp = await fetch('/api/ninesnier/channelsearch/previews', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify({ ids: batch }),
        });
        if (!resp.ok || !previewAlive) return;
        const data = await resp.json();
        const previews = (data && data.previews) || {};
        for (const id of batch) {
          const r = findRow(id);
          if (!r) continue;
          const items = Array.isArray(previews[id]) ? previews[id] : [];
          r._samples = items
            .filter((v) => v && VID_RE.test(String(v.id || '')))
            .slice(0, 6)
            .map((v) => ({ id: String(v.id), title: String(v.title || ''), views: Number(v.views) || 0 }));
          r._samplesFetched = true;
          const slot = root.querySelector(`[data-preview-slot="${CSS.escape(id)}"]`);
          if (slot) slot.innerHTML = thumbsCellHtml(r);
        }
      } catch (_) {
        // lỗi mạng tạm thời: bỏ khỏi inflight để lần mở sau thử lại
      } finally {
        batch.forEach((id) => inflightPreviews.delete(id));
      }
    }

    async function watchChannelRow(r) {
      if (!r || !r.url) return;
      const tcid = resolveTargetId(0);
      const res = await api.post('/api/ninesnier/getvideo/add', {
        url: r.url,
        name: r.name || r.handle || '',
        target_channel_id: tcid,
        backfill_count: 5,
      });
      if (!res.ok) { toast(res.error || 'Thêm kênh theo dõi lỗi', 'danger'); return; }
      toast(`Đã đưa "${r.name}" vào Kênh nguồn đang theo dõi${tcid ? ` (đích #${tcid})` : ''}`, 'success');
    }

    async function reupChannelRow(r) {
      if (!r || !r.url) return;
      const cc = String(r.country || '').trim().toUpperCase();
      const sameCc = cc ? liveChannels.filter((c) => String(c.country || '').toUpperCase() === cc) : [];
      const ordered = [...sameCc, ...liveChannels.filter((c) => !sameCc.includes(c))];
      if (!ordered.length) { toast('Không có acc TikTok sống nào để Reup', 'warning'); return; }
      await formModal({
        title: `🚀 Auto Reup từ ${r.name || r.handle}`,
        submit: 'Bắt đầu Reup',
        fields: [
          { name: 'source_channel_url', label: 'Link kênh YouTube nguồn', value: r.url, required: true },
          {
            name: 'target_channel_id',
            label: `Acc TikTok nhận bài${sameCc.length ? ` (ưu tiên cùng nước ${cc})` : ''}`,
            type: 'select',
            value: ordered[0].id,
            options: ordered.map((c) => [c.id, `#${c.id} @${c.username || ''} (${c.country || '?'}) · ${fmt.num(c.follower_count || 0)} FL`]),
            required: true,
          },
          { name: 'videos_per_channel', label: 'Số video cần lấy', type: 'number', value: 4, min: 1, max: 20 },
          { name: 'min_duration_sec', label: 'Thời lượng tối thiểu (giây — 0 cho CHƯA BKT, 61 cho BKT)', type: 'number', value: ordered[0].status === 'BKT' ? 61 : 0, min: 0, max: 600 },
          { name: 'schedule_interval_hours', label: 'Giãn cách giữa các bài (giờ)', type: 'number', value: 4, min: 1, max: 24, step: 0.5 },
          { name: 'schedule_on_tiktok', label: 'Hẹn giờ trực tiếp trên TikTok Studio', type: 'checkbox', value: true },
        ],
        async onSubmit(v) {
          const res = await api.post('/api/ninesnier/reup/auto-reup-channel', {
            source_channel_url: v.source_channel_url,
            target_channel_ids: [Number(v.target_channel_id)],
            videos_per_channel: Number(v.videos_per_channel) || 4,
            min_duration_sec: Math.max(0, Number(v.min_duration_sec) || 0),
            schedule_interval_hours: Number(v.schedule_interval_hours) || 4,
            schedule_on_tiktok: Boolean(v.schedule_on_tiktok),
            one_source_per_channel: true,
            headless: true,
            async: true,
          });
          toast(res.message || (res.ok === false ? (res.error || 'Khởi chạy Reup lỗi') : 'Đã khởi chạy Auto Reup — theo dõi tại Lịch đăng / Sơ đồ luồng'), res.ok === false ? 'danger' : 'success', 6000);
        },
      });
    }

    function openPreviewModal(r, startVid) {
      const list = parseSamples(r) || [];
      if (!list.length) return;
      const active = list.find((v) => v.id === startVid) || list[0];
      const chUrl = safeHttp(r.url);
      const bodyHtml = `
        <div class="d-flex flex-column flex-md-row gap-3">
          <div class="flex-shrink-0 text-center" style="max-width:100%">
            <iframe data-yt-frame class="yn-preview-player" src="https://www.youtube.com/embed/${esc(active.id)}?autoplay=1&rel=0"
              allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe>
            <div class="mt-2 small fw-semibold text-start text-truncate-2" data-yt-title style="max-width:300px;margin:0 auto">${esc(active.title || 'Video mẫu')}</div>
            <div class="small text-body-secondary text-start" data-yt-meta style="max-width:300px;margin:0 auto">
              ${active.views ? `👁 ${compact(active.views)} views · ` : ''}<a href="https://www.youtube.com/watch?v=${esc(active.id)}" target="_blank" rel="noopener">Mở trên YouTube</a>
            </div>
          </div>
          <div class="flex-grow-1" style="min-width:0;max-height:560px;overflow-y:auto">
            <div class="small text-body-secondary mb-2">Bấm để chuyển nhanh ${list.length} video gần nhất:</div>
            <div class="d-flex flex-column gap-2 yn-preview-list" data-yt-list>
              ${list.map((v) => `
                <button type="button" data-pick-vid="${esc(v.id)}" class="btn btn-sm text-start d-flex align-items-center gap-2 p-1 border ${v.id === active.id ? 'border-primary bg-primary-subtle' : 'bg-body'}">
                  <img src="https://i.ytimg.com/vi/${esc(v.id)}/hqdefault.jpg" alt="" style="width:48px;height:72px;object-fit:cover;border-radius:6px;flex-shrink:0;background:#111">
                  <div class="min-w-0 flex-grow-1">
                    <div class="small fw-semibold text-wrap" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${esc(v.title || v.id)}</div>
                    <div class="text-body-secondary" style="font-size:.74rem">${v.views ? `👁 ${compact(v.views)} views` : esc(v.id)}</div>
                  </div>
                </button>`).join('')}
            </div>
          </div>
        </div>`;

      modal({
        title: `Xem nhanh: ${r.name || r.handle || 'Kênh YouTube'}`,
        size: 'lg',
        body: bodyHtml,
        onShow(bodyEl) {
          bodyEl.addEventListener('click', (ev) => {
            const btn = ev.target.closest('[data-pick-vid]');
            if (!btn) return;
            const vid = btn.dataset.pickVid;
            const item = list.find((x) => x.id === vid);
            if (!item) return;
            const frame = bodyEl.querySelector('[data-yt-frame]');
            if (frame) frame.src = `https://www.youtube.com/embed/${encodeURIComponent(item.id)}?autoplay=1&rel=0`;
            const tit = bodyEl.querySelector('[data-yt-title]');
            if (tit) tit.textContent = item.title || 'Video mẫu';
            const meta = bodyEl.querySelector('[data-yt-meta]');
            if (meta) meta.innerHTML = `${item.views ? `👁 ${esc(compact(item.views))} views · ` : ''}<a href="https://www.youtube.com/watch?v=${esc(item.id)}" target="_blank" rel="noopener">Mở trên YouTube</a>`;
            bodyEl.querySelectorAll('[data-pick-vid]').forEach((b) => {
              const on = b.dataset.pickVid === item.id;
              b.classList.toggle('border-primary', on);
              b.classList.toggle('bg-primary-subtle', on);
              b.classList.toggle('bg-body', !on);
            });
          });
        },
        buttons: [
          { label: '+ Theo dõi', cls: 'btn-outline-primary', onClick: () => watchChannelRow(r) },
          { label: '🚀 Auto Reup', cls: 'btn-outline-success', onClick: () => { setTimeout(() => reupChannelRow(r), 180); } },
          ...(chUrl ? [{ label: 'Mở kênh YT', cls: 'btn-outline-secondary', onClick: () => { window.open(chUrl, '_blank', 'noopener'); return false; } }] : []),
          { label: 'Đóng', cls: 'btn-secondary', value: null },
        ],
      });
    }

    root.querySelector('[data-topic-sel]').addEventListener('change', (e) => {
      topicFilter = e.target.value;
      kwExact = '';
      dt.clearSelection();
      renderPillsAndKpis();
    });

    root.querySelector('[data-search-form]').addEventListener('submit', (e) => {
      e.preventDefault();
      root.querySelector('[data-action="runSearch"]')?.click();
    });

    bindActions(root, {
      pickCc(el) { ccFilter = el.dataset.val || ''; kwExact = ''; dt.clearSelection(); renderPillsAndKpis(); },
      pickTt(el) { ttFilter = el.dataset.val || ''; dt.clearSelection(); renderPillsAndKpis(); },
      clearKw() { kwExact = ''; renderPillsAndKpis(); },

      async runSearch() {
        const f = root.querySelector('[data-search-form]');
        const kw = (f.keyword.value || '').trim();
        if (!kw) { toast('Nhập từ khóa ngách YouTube trước', 'warning'); return; }
        const maxN = Math.max(5, Math.min(50, parseInt(f.max_results.value, 10) || 15));
        const checkTt = Boolean(f.check_tiktok.checked);
        const stEl = root.querySelector('[data-search-status]');
        stEl.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span>Đang quét kênh YouTube Shorts cho từ khóa <b>${esc(kw)}</b>${checkTt ? ' và dò TikTok song song' : ''}…`;
        const res = await api.post('/api/ninesnier/channelsearch/search', {
          keyword: kw,
          max_results: maxN,
          check_tiktok_match: checkTt,
        });
        if (!res.ok) {
          stEl.innerHTML = `<span class="text-danger">⚠️ ${esc(res.error || 'Tìm kênh thất bại')}</span>`;
          toast(res.error || 'Tìm kênh thất bại', 'danger');
          return;
        }
        const msg = `Tìm thấy ${res.count}/${res.scanned_channels ?? res.count} kênh (${res.goldmine_count || 0} mỏ vàng) · Nguồn: ${res.method || 'yt-dlp'} · ⚡ ${res.shorts_count || 0} Shorts · 🎬 ${res.long_count || 0} video dài`;
        stEl.innerHTML = `<span class="text-success fw-semibold">✅ ${esc(msg)}</span>`;
        toast(msg, 'success', 5500);
        // Lọc thẳng sang từ khóa vừa tìm để kết quả mới hiện ngay trên đầu bảng
        ccFilter = '';
        topicFilter = '';
        ttFilter = '';
        kwExact = kw;
        await loadData();
      },

      async cfgModal() {
        const hasKey = Boolean(String(settings.api_key || '').trim());
        await formModal({
          title: 'Cài đặt YouTube Niche Search',
          submit: 'Lưu cài đặt',
          fields: [
            {
              name: 'api_key',
              label: 'YouTube Data API v3 Key (nhiều key cách nhau bởi dấu phẩy)',
              type: 'password',
              value: '',
              placeholder: hasKey ? 'Đã lưu key — để trống để giữ nguyên, hoặc dán key mới' : 'Để trống để chạy yt-dlp miễn phí',
              help: hasKey ? 'Đang có API Key được lưu trên máy chủ.' : 'Chưa lưu key: hệ thống sẽ tự quét bằng yt-dlp miễn phí.',
            },
            { name: 'min_shorts_ratio', label: 'Ngưỡng nhận diện kênh Shorts (0.1 – 1.0)', type: 'number', value: settings.min_shorts_ratio ?? 0.5, min: 0.1, max: 1, step: 0.05 },
            { name: 'min_avg_views', label: 'View trung bình tối thiểu', type: 'number', value: settings.min_avg_views ?? 1000, min: 0, step: 100 },
          ],
          async onSubmit(v) {
            const keyToSave = String(v.api_key || '').trim() || String(settings.api_key || '').trim();
            settings = await api.post('/api/ninesnier/channelsearch/settings', {
              api_key: keyToSave,
              min_shorts_ratio: v.min_shorts_ratio,
              min_avg_views: v.min_avg_views,
            });
            toast('Đã lưu cài đặt Tìm ngách YouTube', 'success');
            renderPillsAndKpis();
          },
        });
      },

      async importCsv() {
        const res = await api.post('/api/ninesnier/channelsearch/import-csv', {});
        if (!res.ok) { toast(res.error || 'Nạp CSV lỗi', 'danger'); return; }
        const byCc = Object.entries(res.by_country || {}).map(([k, v]) => `${k}: ${v}`).join(', ');
        toast(`Đã nạp ${res.imported || 0} dòng từ ${(res.files || []).length} file CSV (${byCc})`, 'success', 5000);
        kwExact = '';
        await loadData();
      },

      async probeTikTok() {
        const shown = baseFiltered();
        const ccParam = ccFilter === '__NEW__' ? '' : ccFilter;
        const warn = shown.length > 150 ? ' Lưu ý: số kênh lớn nên có thể mất hơn 1 phút — nên lọc theo Quốc gia hoặc Chủ đề trước.' : '';
        if (!(await confirm(`Dò lại trạng thái TikTok (@handle + Follower) cho ${fmt.num(shown.length)} kênh đang lọc?${warn}`))) return;
        const res = await api.post('/api/ninesnier/channelsearch/verify-tiktok', {
          country: ccParam,
          topic_group: topicFilter,
          max_workers: 10,
        });
        toast(`Đã dò ${res.checked || 0} kênh: 💎 ${res.goldmine || 0} Mỏ vàng · ⚠️ ${res.matched || 0} Đã có trên TikTok`, 'success', 5500);
        await loadData();
      },

      async assignOneToOne() {
        const ccParam = ccFilter === '__NEW__' ? '' : ccFilter;
        const onlyGold = ttFilter === 'GOLD';
        const scope = [ccParam || 'DE/GB/KR/JP', topicFilter || 'Tất cả chủ đề', onlyGold ? 'chỉ Mỏ vàng' : 'cả kho lọc'].join(' · ');
        if (!(await confirm(`Gán 1-1 kênh YouTube nguồn (${scope}) vào các acc TikTok cùng quốc gia còn trống, kèm tải Avatar & lưu raise_config?`))) return;
        const res = await api.post('/api/ninesnier/channelsearch/assign-one-to-one', {
          country: ccParam,
          topic_group: topicFilter,
          only_goldmine: onlyGold,
          fetch_avatar: true,
        });
        toast(res.msg || (res.ok ? 'Đã gán 1-1 xong' : 'Không có cặp phù hợp'), res.ok ? 'success' : 'warning', 6000);
        await loadData();
      },

      previewVid(el) {
        const r = findRow(el.dataset.id);
        if (r) openPreviewModal(r, el.dataset.vid || '');
      },

      async watchOne(el) {
        await watchChannelRow(findRow(el.dataset.id));
      },

      async watchBatch() {
        let picks = dt.selected.size
          ? allRows.filter((r) => dt.selected.has(r.id) && r.url)
          : dt.filteredRows().filter((r) => isGold(r) && r.url);
        if (!picks.length) picks = dt.filteredRows().filter((r) => r.url);
        if (!picks.length) { toast('Không có kênh nào để đưa sang Theo dõi', 'warning'); return; }
        if (picks.length > 30) {
          if (!(await confirm(`Bạn sắp đưa ${picks.length} kênh sang Theo dõi kênh nguồn (mỗi kênh gắn acc TikTok theo lựa chọn hiện tại). Tiếp tục?`))) return;
        }
        let ok = 0;
        for (let i = 0; i < picks.length; i++) {
          const r = picks[i];
          const res = await api.post('/api/ninesnier/getvideo/add', {
            url: r.url,
            name: r.name || r.handle || '',
            target_channel_id: resolveTargetId(i),
            backfill_count: 5,
          });
          if (res.ok) ok++;
        }
        toast(`Đã đẩy ${ok}/${picks.length} kênh sang Theo dõi kênh nguồn`, 'success');
        App.go('#/youtube-niche/watcher');
      },

      async reupOne(el) {
        await reupChannelRow(findRow(el.dataset.id));
      },

      async copyUrl(el) {
        const r = findRow(el.dataset.id);
        if (!r || !r.url) return;
        try {
          await navigator.clipboard.writeText(r.url);
          toast(`Đã copy: ${r.url}`, 'info', 2500);
        } catch (_) {
          toast(r.url, 'info', 4000);
        }
      },
    });

    await loadData();
  }

  async function renderWatcherTab(root, ctx, liveChannels) {
    root.innerHTML = `<div data-gv-add></div><div data-gv-list></div>`;

    root.querySelector('[data-gv-add]').append(card({
      title: 'Thêm kênh nguồn cần theo dõi (GetVideo)',
      icon: 'broadcast',
      body: `
        <form class="row g-2 align-items-end" data-gv-form>
          <div class="col-lg-5 col-md-6">
            <label class="form-label small mb-1">Link kênh YouTube / TikTok / IG / FB</label>
            <input type="url" class="form-control form-control-sm" name="url" placeholder="https://www.youtube.com/@handle/shorts" required>
          </div>
          <div class="col-lg-3 col-md-4">
            <label class="form-label small mb-1">Gắn acc TikTok đích</label>
            <select class="form-select form-select-sm" name="target_channel_id">${channelOptionsHtml(liveChannels, false)}</select>
          </div>
          <div class="col-auto">
            <label class="form-label small mb-1">Backfill</label>
            <input type="number" class="form-control form-control-sm" name="backfill_count" value="5" min="1" max="30" style="width:82px">
          </div>
          <div class="col-auto">
            <label class="form-label small mb-1">Max (s)</label>
            <input type="number" class="form-control form-control-sm" name="max_duration" value="180" min="0" max="3600" style="width:88px">
          </div>
          <div class="col-auto">
            <button type="submit" class="btn btn-sm btn-success" data-action="gvAdd"><i class="bi bi-plus-lg me-1"></i>Thêm</button>
          </div>
        </form>`,
    }));

    const listCard = card({ title: 'Danh sách kênh nguồn đang theo dõi', icon: 'list-ul', body: '' });
    root.querySelector('[data-gv-list]').append(listCard);

    const dt = dataTable(listCard.querySelector('.card-body'), {
      rowKey: 'id',
      pageSize: 30,
      empty: 'Chưa theo dõi kênh nguồn nào — thêm ở trên hoặc bấm "+ Theo dõi" ở tab Săn ngách.',
      columns: [
        { key: 'name', label: 'Kênh nguồn', render: (r) => `<b>${esc(r.name || r.id)}</b><div class="cell-sub">${esc(r.platform || 'youtube')}</div>` },
        {
          key: 'url',
          label: 'Link nguồn',
          render: (r) => {
            const u = safeHttp(r.url);
            return u ? `<a href="${esc(u)}" target="_blank" rel="noopener" class="small text-break">${esc(fmt.short(u, 60))}</a>` : esc(r.url || '—');
          },
        },
        {
          key: 'target_channel_id',
          label: 'Acc TikTok đích',
          render: (r) => `<select class="form-select form-select-sm" data-gv-target="${esc(r.id)}" style="min-width:190px">${channelOptionsHtml(liveChannels, false).replace(`value="${Number(r.target_channel_id) || 0}"`, `value="${Number(r.target_channel_id) || 0}" selected`)}</select>`,
        },
        { key: 'downloaded_count', label: 'Đã tải', width: '80px', render: (r) => fmt.num(r.downloaded_count || 0) },
        {
          key: '_act',
          label: 'Thao tác',
          sort: false,
          width: '150px',
          render: (r) => `<div class="btn-group btn-group-sm">
            <button class="btn btn-outline-primary" data-action="gvRefresh" data-id="${esc(r.id)}" title="Quét & tải bài mới"><i class="bi bi-arrow-repeat me-1"></i>Quét</button>
            <button class="btn btn-outline-danger" data-action="gvRemove" data-id="${esc(r.id)}" title="Xoá khỏi danh sách"><i class="bi bi-trash"></i></button>
          </div>`,
        },
      ],
    });

    async function loadGv() {
      dt.setLoading(true);
      const res = await api.get('/api/ninesnier/getvideo/channels');
      dt.setRows(res.channels || []);
    }

    root.querySelector('[data-gv-form]').addEventListener('submit', (e) => {
      e.preventDefault();
      root.querySelector('[data-action="gvAdd"]')?.click();
    });

    listCard.addEventListener('change', async (e) => {
      const sel = e.target.closest('[data-gv-target]');
      if (!sel) return;
      await api.post('/api/ninesnier/getvideo/update-target', {
        id: sel.dataset.gvTarget,
        target_channel_id: Number(sel.value) || 0,
      });
      toast('Đã cập nhật acc TikTok đích', 'success', 2500);
    });

    bindActions(root, {
      async gvAdd() {
        const f = root.querySelector('[data-gv-form]');
        const url = (f.url.value || '').trim();
        if (!url) { toast('Nhập link kênh nguồn trước', 'warning'); return; }
        const res = await api.post('/api/ninesnier/getvideo/add', {
          url,
          target_channel_id: Number(f.target_channel_id.value) || 0,
          backfill_count: Number(f.backfill_count.value) || 5,
          max_duration: Number(f.max_duration.value) || 180,
        });
        if (!res.ok) { toast(res.error || 'Thêm kênh thất bại', 'danger'); return; }
        f.url.value = '';
        toast('Đã thêm kênh nguồn', 'success');
        await loadGv();
      },
      async gvRefresh(el) {
        const res = await api.post('/api/ninesnier/getvideo/refresh', { id: el.dataset.id });
        toast(res.ok ? `Đã quét xong: ${res.downloaded ?? 0} bài mới` : (res.error || 'Quét bài lỗi'), res.ok ? 'success' : 'warning');
        await loadGv();
      },
      async gvRemove(el) {
        if (!(await confirm('Xoá kênh nguồn này khỏi danh sách theo dõi?', { danger: true, ok: 'Xoá' }))) return;
        await api.post('/api/ninesnier/getvideo/remove', { id: el.dataset.id });
        toast('Đã xoá kênh nguồn', 'success');
        await loadGv();
      },
    });

    await loadGv();
  }
})();
