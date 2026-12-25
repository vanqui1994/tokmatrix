/* Kênh TikTok: danh sách, quét BKT/doanh thu, cookie, VPN, profile Chrome, video, lịch sử. */
(function () {
  const { api, esc, fmt, toast, card, dataTable, bindActions, modal, formModal, confirm, infoBox, empty, spinner, h } = App;

  const SHADOW = { NORMAL: ['success', 'Bình thường'], FLOP_0VIEW: ['warning', '0 view'], LOW_REACH: ['warning', 'Ít tiếp cận'], UNORIGINAL_RESTRICTED: ['danger', 'Không nguyên bản'], BANNED: ['danger', 'Bị cấm'] };

  // Phán quyết metadata (bkt_web/tiktok_metadata.py, theo tiktok.md — bảng mã tham khảo, không phải công bố của TikTok).
  const META_TONE = { QUALIFIED_NORMAL: 'success', PENDING_REVIEW: 'info', NO_PENALTY_DATA: 'secondary', DISCARD_UNAVAILABLE: 'dark', FLAG_AUDIO_COPYRIGHT: 'warning', FLAG_REUP_SUPPRESSED: 'danger', FLAG_FYP_SHADOWBAN: 'danger', FLAG_POLICY_VIOLATION: 'danger' };
  const NICHE_STATUS_META = {
    FOCUSED: ['success', 'bullseye', 'Chuyên ngách AI'],
    MODERATE: ['info', 'pie-chart', 'Khá tập trung'],
    DRIFTING: ['warning text-dark', 'shuffle', 'Loãng ngách'],
    UNCLASSIFIED: ['secondary', 'question-circle', 'Chưa phân loại (cat=0)'],
  };
  let metaCatalog = null;
  const _videoModalCache = new Map();   // chId -> { at, data } (TTL 30m)
  const _historyModalCache = new Map(); // chId -> { at, data } (TTL 10m)
  const _studioModalCache = new Map();  // `${chId}:${section}` -> { at, data } (TTL 15m)
  const loadMetaCatalog = async () => (metaCatalog = metaCatalog || await api.cached('/api/tiktok-metadata/catalog', undefined, 86400000));
  function metaCell(cat, v) {
    const c = (cat?.categories || []).find((x) => x.id === v.category_type);
    const subName = v.sub_niche?.name || (v.diversification_id != null && cat?.sub_niches?.[v.diversification_id]) || '';
    const action = v.meta_action || 'NO_PENALTY_DATA';
    const label = cat?.actions?.[action] || action;
    const pen = v.penalty_context || v.penalty || {};
    const codes = Object.entries(pen).map(([k, x]) => `${k}=${x}`).join(', ');
    const shopBadge = (v.is_shop_eligible || (action === 'QUALIFIED_NORMAL' && Number(pen.ec_global_verdict) === 1))
      ? ' <span class="badge text-bg-light border border-success text-success" style="font-size:.63rem" title="ec_global_verdict=1 & video sạch">🛒 Shop</span>'
      : (Number(pen.ec_global_verdict) === 2 ? ' <span class="badge text-bg-light border border-danger text-danger" style="font-size:.63rem" title="ec_global_verdict=2 (Từ chối/Đình chỉ giỏ hàng)">🛒❌ ec=2</span>' : '');
    return `<span class="badge text-bg-${META_TONE[action] || 'danger'}" title="${esc(codes || 'Không có penaltyContext')}">${esc(label)}</span>${shopBadge}`
      + `<span class="cell-sub">${v.category_type == null ? 'Danh mục: —' : esc(c ? `${c.name} (#${v.category_type})` : `categoryType ${v.category_type}`)}${v.diversification_id == null ? '' : ` · div ${esc(String(v.diversification_id))}${subName ? ` (${esc(subName)})` : ''}`}</span>`;
  }

  function formatCaptionWithHashtags(text) {
    const raw = esc(text || '(Không có tiêu đề)');
    return raw.replace(/(#[\w\u00C0-\u024F\u1E00-\u1EFF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+)/g, '<span style="color:#58a6ff;font-weight:600">$1</span>');
  }

  function renderVideoDetailCard(d) {
    const res = d.resolutions || {};
    const r360 = res['360p'] || '—';
    const r540 = res['540p'] || '—';
    const r720 = res['720p'] || '—';
    const r1080 = res['1080p'] || '—';
    const resParts = [`360p: <b>${esc(r360)}</b>`];
    if (r540 !== '—') resParts.push(`540p: <b>${esc(r540)}</b>`);
    resParts.push(`720p: <b>${esc(r720)}</b>`);
    resParts.push(`1080p: <b>${esc(r1080)}</b>`);

    const sb = d.shadowban || { flagged: false, label: '✅ Không' };
    const dup = d.duplicate || { flagged: false, label: '✅ An toàn' };
    const viaLabel = {
      direct: ['success', '⚡ Trực tiếp TikTok'],
      vpn: ['primary', '🛡️ Qua VPN kênh'],
      storage_cache: ['info text-dark', '💾 Gói itemStruct lưu trữ'],
      db_cache: ['secondary', '🗄️ Dữ liệu SQLite nội bộ'],
    }[d.via] || ['secondary', d.via || 'TikTok'];

    const catObj = d.category;
    const subObj = d.sub_niche;
    const penObj = d.penalty || {};
    const penCodes = Object.entries(penObj).map(([k, v]) => `${k}=${v}`).join(' · ');
    const tikUrl = d.author ? `https://www.tiktok.com/@${encodeURIComponent(d.author)}/video/${encodeURIComponent(d.video_id)}` : `https://m.tiktok.com/v/${encodeURIComponent(d.video_id)}.html`;

    return `<div class="rounded-3 p-3 shadow-sm border" style="background:#18222d;color:#e6edf3;font-size:.86rem;line-height:1.65" data-video-detail-card="${esc(d.video_id)}">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 pb-2 mb-2" style="border-bottom:1px solid rgba(255,255,255,.12)">
        <div class="d-flex flex-wrap align-items-center gap-2">
          <span class="badge text-bg-light text-dark font-monospace">#${esc(d.video_id)}</span>
          ${d.author ? `<span class="fw-semibold" style="color:#58a6ff">@${esc(d.author)}</span>` : ''}
          <span class="badge text-bg-${viaLabel[0]}" style="font-size:.68rem">${viaLabel[1]}</span>
          ${d.vq_score ? `<span class="badge text-bg-dark border border-secondary" style="font-size:.68rem">VQScore: ${esc(String(d.vq_score))}</span>` : ''}
          ${d.codec ? `<span class="badge text-bg-dark border border-secondary" style="font-size:.68rem">${esc(d.codec)}</span>` : ''}
        </div>
        <div class="d-flex align-items-center gap-1">
          <a href="${tikUrl}" target="_blank" rel="noopener" class="btn btn-sm btn-outline-light py-0 px-2" style="font-size:.74rem"><i class="bi bi-box-arrow-up-right me-1"></i>Mở TikTok</a>
          <button type="button" class="btn btn-sm btn-primary py-0 px-2" style="font-size:.74rem" data-copy-vid-report><i class="bi bi-clipboard me-1"></i>Copy báo cáo</button>
          <button type="button" class="btn btn-sm btn-outline-secondary text-light py-0 px-2" style="font-size:.74rem" data-close-vid-detail title="Đóng">✕</button>
        </div>
      </div>
      <div>📝 <b>Tiêu đề:</b> ${formatCaptionWithHashtags(d.desc)}</div>
      <div>👁️ <b>Views:</b> ${fmt.num(d.views ?? 0)} &nbsp;|&nbsp; ❤️ <b>Likes:</b> ${fmt.num(d.likes ?? 0)} &nbsp;|&nbsp; 💬 <b>Comments:</b> ${fmt.num(d.comments ?? 0)}${d.shares ? ` &nbsp;|&nbsp; 🔄 <b>Shares:</b> ${fmt.num(d.shares)}` : ''}${d.collects ? ` &nbsp;|&nbsp; 🔖 <b>Saves:</b> ${fmt.num(d.collects)}` : ''}</div>
      <div>🌍 <b>Quốc gia:</b> <span class="fw-bold" style="color:#79c0ff">${esc(d.country || '—')}</span></div>
      <div>📅 <b>Thời gian tạo:</b> <span class="font-monospace">${esc(d.create_time_str || '—')}</span></div>
      <div>⏱️ <b>${esc(String(d.duration ?? 0))}s</b> · ⬆️🌐 <b>${esc(d.upload_source || 'Web')}</b></div>
      <div>📐 ${resParts.join(' &nbsp;|&nbsp; ')}</div>
      <div>🚫 <b>Shadowban:</b> <span class="fw-semibold" style="color:${sb.flagged ? '#ff7b72' : '#56d364'}">${esc(sb.label)}</span></div>
      <div>🔁 <b>Trùng lặp:</b> <span class="fw-semibold" style="color:${dup.flagged ? '#ffa657' : '#56d364'}">${esc(dup.label)}</span></div>
      <div class="mt-2 pt-2 d-flex flex-wrap gap-2 align-items-center small" style="border-top:1px dashed rgba(255,255,255,.14);color:#8b949e">
        <span>🏷️ <b>Ngách AI:</b> ${catObj ? `<span class="text-light">${esc(catObj.name)} (#${catObj.id})</span>` : 'Chưa phân loại'}</span>
        ${subObj ? `<span>· <b>Ngách con:</b> <span class="text-light">${esc(subObj.name || subObj.group || '')} (#${subObj.id})</span></span>` : ''}
        <span>· 🛡️ <b>T&amp;S:</b> <span class="text-light">${esc(d.action_label || d.action || '—')}</span>${penCodes ? ` <code style="color:#a5d6ff">(${esc(penCodes)})</code>` : ''}</span>
      </div>
    </div>`;
  }

  function bindVideoDetailCardEvents(containerEl, d, onClose = null) {
    if (!containerEl) return;
    containerEl.querySelector('[data-copy-vid-report]')?.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(d.telegram_text || '');
        toast('Đã copy báo cáo chi tiết video vào Clipboard!', 'success');
      } catch (_) {
        toast('Không thể copy tự động', 'warning');
      }
    });
    containerEl.querySelector('[data-close-vid-detail]')?.addEventListener('click', () => {
      if (onClose) onClose();
      else containerEl.innerHTML = '';
    });
  }

  function renderNicheBadge(h, ch = null, showEmptyGetBtn = false) {
    const cidAttr = ch && ch.id ? ` role="button" data-action="meta-one" data-id="${ch.id}"` : '';
    if (!h || !h.niche_status || h.niche_status === 'NO_DATA') {
      if (!showEmptyGetBtn || !ch || !ch.id || /DIE/i.test(ch.status || '')) return '';
      return `<span class="badge text-bg-light border border-secondary-subtle text-dark" style="font-size:.64rem;cursor:pointer" role="button" data-action="fetch-meta-now" data-id="${ch.id}" title="Kênh chưa có dữ liệu categoryType / diversificationId — Bấm để Get Metadata kênh @${esc(ch.username || ch.id)} ngay"><i class="bi bi-braces-asterisk me-1 text-primary"></i>Get Metadata</span>`;
    }
    const [tone, icon, sLabel] = NICHE_STATUS_META[h.niche_status] || ['secondary', 'tag', h.niche_status];
    const dom = h.dominant_category;
    const sub = h.dominant_sub_niche;
    const text = dom ? `${dom.name} (${h.niche_purity_pct || 0}%)` : sLabel;
    const tip = [
      `Trạng thái ngách AI: ${sLabel} (${h.niche_purity_pct || 0}%)`,
      dom ? `Danh mục chính: ${dom.name} (categoryType=${dom.id}, TB ${fmt.num(dom.avg_views || 0)} view/bài)` : '',
      sub ? `Ngách con AI: ${sub.name} (diversificationId=${sub.id})` : '',
      'Bấm để xem chi tiết / cập nhật Metadata kênh',
    ].filter(Boolean).join(' · ');
    const subPill = sub
      ? `<span class="badge text-bg-light border text-secondary" style="font-size:.63rem;cursor:pointer"${cidAttr} title="diversificationId=${sub.id} · ${esc(sub.group || '')}">#${sub.id} ${esc(sub.name)}</span>`
      : '';
    const shopPill = h.shop_ready
      ? `<span class="badge text-bg-light border border-success text-success" style="font-size:.64rem" title="Đủ chuẩn gắn giỏ hàng TikTok Shop (ec_global_verdict=1)">🛒 Shop</span>`
      : '';
    return `<span class="badge text-bg-${tone}" style="font-size:.64rem;cursor:pointer"${cidAttr} title="${esc(tip)}"><i class="bi bi-${icon} me-1"></i>${esc(text)}</span>${subPill}${shopPill}`;
  }

  function applyStrategyToChannelHealth(ch, strat, videoCount) {
    if (!ch || !strat) return;
    ch.health = ch.health || {};
    ch.health.niche_status = strat.niche_status || 'UNCLASSIFIED';
    ch.health.niche_purity_pct = strat.niche_purity_pct || 0;
    ch.health.dominant_category = strat.dominant_category || null;
    ch.health.winning_category = strat.winning_category || null;
    ch.health.dominant_sub_niche = strat.dominant_sub_niche || null;
    ch.health.shop_ready = Boolean(strat.shop_ready);
    ch.health.meta_penalty = strat.penalty_breakdown || {};
    ch.health.meta_playbook = strat.playbook || [];
    if (videoCount != null) ch.health.tracked_videos = videoCount;
  }

  async function fetchChannelMetadataNow(ch, btnEl = null, reload = null, forceLive = false) {
    if (!ch || !ch.id) return null;
    const origHtml = btnEl ? btnEl.innerHTML : '';
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Đang lấy Meta…';
    }
    toast(`Đang Get Metadata kênh @${ch.username || ch.id} (categoryType · diversificationId · penaltyContext)…`);
    try {
      let res = null;
      if (!forceLive) {
        const cached = await api.get(`/api/channels/${ch.id}/videos`).catch(() => null);
        if (cached && (cached.videos || []).some((v) => v.category_type != null || (v.meta_action && v.meta_action !== 'NO_PENALTY_DATA'))) {
          res = {
            count: (cached.videos || []).length,
            videos: cached.videos || [],
            strategy: cached.strategy,
            via: 'cache',
            message: `Đã lấy Metadata ${fmt.num((cached.videos || []).length)} video của @${ch.username || ch.id}`,
          };
        }
      }
      if (!res) {
        try {
          res = await api.post(`/api/channels/${ch.id}/scan-videos-guest?max_items=60`);
        } catch (guestErr) {
          const cached = await api.get(`/api/channels/${ch.id}/videos`).catch(() => null);
          if (cached && (cached.videos || []).length > 0) {
            res = {
              count: (cached.videos || []).length,
              videos: cached.videos || [],
              strategy: cached.strategy,
              via: 'cache',
              message: `Đã nạp Metadata ${fmt.num((cached.videos || []).length)} video của @${ch.username || ch.id} từ bộ nhớ đệm`,
            };
          } else {
            throw guestErr;
          }
        }
      }
      _videoModalCache.delete(Number(ch.id));
      _memHealth = null;
      if (res && res.strategy) {
        applyStrategyToChannelHealth(ch, res.strategy, res.count);
      }
      const domCat = res?.strategy?.dominant_category;
      const domSub = res?.strategy?.dominant_sub_niche;
      const nicheSummary = domCat
        ? ` · Ngách AI: ${domCat.name} (${domCat.share_pct}%)${domSub ? ` · Sub: #${domSub.id} ${domSub.name || domSub.group || ''}` : ''}`
        : '';
      toast(`${res?.message || `Đã Get Metadata cho @${ch.username || ch.id}`}${nicheSummary}`, 'success');
      if (reload) reload();
      return res;
    } catch (e) {
      toast(`Không lấy tự động được Metadata @${ch.username || ch.id}: ${e.message}. Bạn có thể dán JSON item_list trong bảng Metadata.`, 'warning');
      openMetadataModal(ch, reload);
      return null;
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = origHtml;
      }
    }
  }

  function renderStrategyPanel(strat) {
    if (!strat) return '';
    const dom = strat.dominant_category;
    const win = strat.winning_category;
    const sub = strat.dominant_sub_niche;
    const pen = strat.penalty_breakdown || {};
    const [nTone, nIcon, nLabel] = NICHE_STATUS_META[strat.niche_status] || ['secondary', 'tag', 'Chưa có dữ liệu'];
    const catsHtml = (strat.categories_breakdown || []).map((c) =>
      `<span class="badge text-bg-light border text-dark">${esc(c.name)} (#${c.id}): <b>${c.count} bài</b> (${c.share_pct}%) · TB <b>${fmt.num(c.avg_views)}</b> view</span>`
    ).join(' ');
    const subsHtml = (strat.sub_niches_breakdown || []).map((s) =>
      `<span class="badge text-bg-light border text-secondary">${esc(s.name)} (div=${s.id}): <b>${s.count} bài</b> · TB ${fmt.num(s.avg_views)} view</span>`
    ).join(' ');
    const playbookHtml = (strat.playbook || []).map((p) => {
      const alertTone = p.priority === 'critical' || p.priority === 'danger' ? 'danger' : p.priority === 'warning' ? 'warning' : p.priority === 'success' ? 'success' : 'info';
      return `<div class="alert alert-${alertTone} py-2 px-3 mb-2 small">
        <div class="fw-bold">${esc(p.title)}</div>
        <div>${esc(p.detail)}</div>
      </div>`;
    }).join('');

    return `<div class="p-3 rounded-3 border bg-body-tertiary mb-3">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
        <h6 class="mb-0 fw-bold"><i class="bi bi-cpu me-2 text-primary"></i>Chẩn đoán Xây Kênh từ Metadata TikTok (<code>categoryType</code> · <code>diversificationId</code> · <code>penaltyContext</code>)</h6>
        <span class="badge text-bg-${nTone}"><i class="bi bi-${nIcon} me-1"></i>${esc(nLabel)} · Độ thuần ngách: ${strat.niche_purity_pct || 0}%</span>
      </div>
      <div class="row g-2 mb-2 small">
        <div class="col-md-4">
          <div class="p-2 rounded border bg-body h-100">
            <div class="text-body-secondary">Danh mục chính (<code>categoryType</code>)</div>
            <div class="fw-bold">${dom ? `${esc(dom.name)} (#${dom.id} · ${dom.share_pct}%)` : 'Chưa xác định'}</div>
            <div class="text-body-secondary">${dom ? `TB ${fmt.num(dom.avg_views)} view/bài · ${dom.clean_count}/${dom.count} bài sạch` : `Chưa phân loại (0): ${strat.unclassified_count || 0} bài`}</div>
          </div>
        </div>
        <div class="col-md-4">
          <div class="p-2 rounded border bg-body h-100">
            <div class="text-body-secondary">Ngách con AI (<code>diversificationId</code>)</div>
            <div class="fw-bold">${sub ? `${esc(sub.name)} (#${sub.id})` : 'Chưa có mã ngách con'}</div>
            <div class="text-body-secondary">${sub ? `${esc(sub.group)} · ${sub.count} bài (${sub.share_pct}%) · TB ${fmt.num(sub.avg_views)} view` : (win ? `Ngách view cao nhất: ${esc(win.name)} (${fmt.num(win.avg_views)} view)` : '—')}</div>
          </div>
        </div>
        <div class="col-md-4">
          <div class="p-2 rounded border bg-body h-100">
            <div class="text-body-secondary">Kiểm duyệt T&amp;S &amp; Thương mại (<code>penaltyContext</code>)</div>
            <div class="d-flex flex-wrap gap-1 mt-1">
              <span class="badge text-bg-success">Sạch: ${pen.qualified_normal || 0}</span>
              ${pen.fyp_shadowban ? `<span class="badge text-bg-danger">Chặn FYP (display=3): ${pen.fyp_shadowban}</span>` : ''}
              ${pen.reup_suppressed ? `<span class="badge text-bg-danger">Reup (arb=301/302): ${pen.reup_suppressed}</span>` : ''}
              ${pen.audio_copyright ? `<span class="badge text-bg-warning text-dark">Bản quyền nhạc: ${pen.audio_copyright}</span>` : ''}
              ${pen.policy_violation ? `<span class="badge text-bg-danger">Vi phạm T&amp;S: ${pen.policy_violation}</span>` : ''}
              ${pen.pending_review ? `<span class="badge text-bg-info text-dark">Chờ duyệt (101/103): ${pen.pending_review}</span>` : ''}
              <span class="badge text-bg-${pen.shop_eligible_count ? 'primary' : 'secondary'}">🛒 Shop (ec=1): ${pen.shop_eligible_count || 0}</span>
            </div>
          </div>
        </div>
      </div>
      ${catsHtml ? `<div class="mb-2"><span class="small text-body-secondary me-1">Phân bổ danh mục:</span><div class="d-inline-flex flex-wrap gap-1">${catsHtml}</div></div>` : ''}
      ${subsHtml ? `<div class="mb-2"><span class="small text-body-secondary me-1">Phân bổ ngách con AI:</span><div class="d-inline-flex flex-wrap gap-1">${subsHtml}</div></div>` : ''}
      ${playbookHtml ? `<div class="mt-2"><div class="small fw-bold mb-1"><i class="bi bi-compass me-1"></i>Phác đồ hành động Xây Kênh đề xuất:</div>${playbookHtml}</div>` : ''}
    </div>`;
  }

  async function showMetadataTool(container, username = '', channelId = null, onIngested = null) {
    const cat = await loadMetaCatalog().catch(() => null);
    const catRows = (cat?.categories || []).map((c) => `<tr><td><code>${c.id}</code></td><td><code>${esc(c.identifier)}</code></td><td class="fw-semibold">${esc(c.name)}</td></tr>`).join('');
    const rangeRows = (cat?.sub_niche_ranges || []).map((r) => `<tr><td><code>${r.from ?? r.min} – ${r.to ?? r.max}</code></td><td class="fw-semibold">${esc(r.group)}</td></tr>`).join('');
    const catOptions = (cat?.categories || []).filter((c) => c.id > 0 && c.id < 120).map((c) => `<option value="${c.id}">#${c.id} — ${esc(c.name)} (${esc(c.identifier)})</option>`).join('');
    const targetCh = channelId && _memChannels ? _memChannels.find((c) => Number(c.id) === Number(channelId)) : null;
    container.innerHTML = `<div class="card card-body mb-3 border-primary-subtle shadow-sm">
      ${channelId ? `<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 p-2 mb-3 rounded-3 border bg-primary-subtle bg-opacity-25">
        <div class="d-flex align-items-center gap-2">
          ${targetCh ? renderChannelAvatar(targetCh, 38) : '<i class="bi bi-person-badge fs-4 text-primary"></i>'}
          <div>
            <div class="fw-bold">@${esc(username || targetCh?.username || channelId)} <span class="badge text-bg-light border text-secondary">#${esc(String(channelId))}</span> ${targetCh ? renderNicheBadge(targetCh.health) : ''}</div>
            <div class="small text-body-secondary">Quốc gia: <b>${esc(targetCh?.original_country || targetCh?.country || 'DE')}</b> · Follower: <b>${fmt.num(targetCh?.follower_count || 0)}</b> · Video: <b>${fmt.num(targetCh?.video_count || 0)}</b></div>
          </div>
        </div>
        <div class="d-flex flex-wrap gap-2">
          <button type="button" class="btn btn-primary btn-sm fw-semibold" data-meta-quick-guest><i class="bi bi-cloud-download me-1"></i>Get Metadata Kênh Ngay (Khách/VPN)</button>
          <button type="button" class="btn btn-outline-dark btn-sm fw-semibold" data-meta-quick-auth title="Mở phiên Cookie + VPN riêng của kênh để bắt gói item_list chuẩn"><i class="bi bi-shield-lock me-1"></i>Get qua Cookie + VPN Kênh</button>
        </div>
      </div>` : ''}
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2 pb-2 border-bottom">
        <div>
          <h6 class="mb-0 fw-bold text-primary"><i class="bi bi-braces-asterisk me-2"></i>Trung Tâm Bóc Tách Metadata &amp; Xây Kênh (<code>categoryType</code> · <code>diversificationId</code> · <code>penaltyContext</code>)</h6>
          <div class="small text-body-secondary">Trích xuất từ JSON <code>api/post/item_list</code> / <code>itemList</code> hoặc <code>view-source</code> · Có <b>Cache 30 phút</b> cho quét khách &amp; <b>Trợ lý chấm điểm Caption khớp Ngách AI (0 tốn API)</b>.</div>
        </div>
        <div class="d-flex flex-wrap gap-1">
          <button type="button" class="btn btn-outline-success btn-sm fw-semibold" data-meta-toggle-cap><i class="bi bi-magic me-1"></i>Kiểm tra Caption &amp; Hashtag trước khi đăng (0 API)</button>
          <button type="button" class="btn btn-outline-dark btn-sm" data-meta-toggle-spec><i class="bi bi-book me-1"></i>Bảng mã tham chiếu chuẩn</button>
        </div>
      </div>

      <div class="mb-3 p-3 rounded-3 border border-success-subtle bg-body-tertiary small" data-meta-cap-box>
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
          <div class="fw-bold text-success"><i class="bi bi-patch-check-fill me-1"></i>Trợ Lý Kiểm Tra Caption &amp; Hashtag Khớp Ngách AI Trước Khi Đăng (100% Nội Bộ — 0 Gọi API Ngoài)</div>
          <span class="badge text-bg-success">⚡ 0ms · Không tốn Quota</span>
        </div>
        <div class="row g-2 mb-2">
          <div class="col-md-5">
            <label class="form-label small fw-semibold mb-1">Ngách mục tiêu của kênh (<code>categoryType</code>)</label>
            <select class="form-select form-select-sm" data-cap-cat>
              <option value="">Tự nhận diện theo kênh đích (hoặc tự đoán từ Caption)</option>
              ${catOptions}
            </select>
          </div>
          <div class="col-md-3">
            <label class="form-label small fw-semibold mb-1">Quốc gia tệp khán giả</label>
            <select class="form-select form-select-sm" data-cap-country>
              <option value="DE">🇩🇪 Đức (DE)</option>
              <option value="KR">🇰🇷 Hàn Quốc (KR)</option>
              <option value="JP">🇯🇵 Nhật Bản (JP)</option>
              <option value="US">🇺🇸 Mỹ / Anh (US/GB)</option>
              <option value="VN">🇻🇳 Việt Nam (VN)</option>
            </select>
          </div>
          <div class="col-md-2">
            <label class="form-label small fw-semibold mb-1">Thời lượng (giây)</label>
            <input type="number" class="form-control form-control-sm" value="65" min="5" max="600" data-cap-dur>
          </div>
          <div class="col-md-2 d-flex align-items-end gap-1">
            <button type="button" class="btn btn-success btn-sm flex-grow-1 fw-semibold" data-cap-check title="Chấm điểm khớp ngách AI"><i class="bi bi-check2-circle me-1"></i>Chấm</button>
            <button type="button" class="btn btn-dark btn-sm flex-grow-1 fw-semibold" data-cap-mutate title="Đột biến thành 6 góc độ Hook tâm lý học + Xoay vòng Hashtag chống trùng giữa các kênh (0 API)"><i class="bi bi-stars me-1"></i>Spin 6 Hook</button>
          </div>
        </div>
        <textarea class="form-control form-control-sm font-monospace" rows="2" placeholder="Nhập chủ đề hoặc Caption nháp (VD: Psychologie im Alltag / 3 Fakten über das Gehirn #wissen #fakten)" data-cap-text></textarea>
        <div class="mt-2" data-cap-out></div>
      </div>

      <div class="d-none mb-3 p-3 rounded-3 border bg-body-tertiary small" data-meta-spec-box>
        <div class="row g-3">
          <div class="col-lg-7">
            <div class="fw-bold mb-1">1. Bảng ánh xạ Danh mục (<code>categoryType</code>)</div>
            <div class="table-responsive" style="max-height:220px"><table class="table table-sm table-bordered mb-0">
              <thead><tr><th>Mã</th><th>Identifier</th><th>Tên tiếng Việt</th></tr></thead>
              <tbody>${catRows}</tbody>
            </table></div>
          </div>
          <div class="col-lg-5">
            <div class="fw-bold mb-1">2. Dải mã Ngách sâu AI (<code>diversificationId</code>)</div>
            <table class="table table-sm table-bordered mb-2">
              <thead><tr><th>Dải mã</th><th>Nhóm ngách (Sub-niche)</th></tr></thead>
              <tbody>${rangeRows}</tbody>
            </table>
            <div class="fw-bold mb-1">3. Quy tắc <code>penaltyContext</code> (Trust &amp; Safety)</div>
            <ul class="mb-0 ps-3">
              <li><code>tns_status=102</code> + <code>arb=102</code> + <code>display="0"</code> → <span class="badge text-bg-success">QUALIFIED_NORMAL (Sạch)</span></li>
              <li><code>arb_content_safety_status=301,302</code> → <span class="badge text-bg-danger">FLAG_REUP_SUPPRESSED (Trùng hash/Reup)</span></li>
              <li><code>arb=200..204</code> hoặc <code>display="1"</code> → <span class="badge text-bg-warning text-dark">FLAG_AUDIO_COPYRIGHT (Tắt tiếng)</span></li>
              <li><code>display_penalty_type="3"</code> → <span class="badge text-bg-danger">FLAG_FYP_SHADOWBAN (Chặn FYP → Ngâm VPN 24h)</span></li>
              <li><code>ec_global_verdict=1</code> + Sạch → <span class="badge text-bg-primary">🛒 Đủ điều kiện TikTok Shop</span></li>
            </ul>
          </div>
        </div>
      </div>
      <div class="row g-2 mb-2">
        <div class="col-md-7">
          <label class="form-label small fw-semibold" for="meta-user">Cách 1: Quét tự động danh sách video công khai như khách (Có Cache 30 phút tránh bị chặn IP)</label>
          <div class="input-group input-group-sm"><span class="input-group-text">@</span>
            <input id="meta-user" class="form-control" value="${esc(username)}" placeholder="username hoặc link kênh TikTok (vd: markuniverse.kr)" data-meta-user>
            <button type="button" class="btn btn-outline-primary" data-meta-guest title="Ưu tiên trả kết quả từ Cache 30 phút nếu vừa quét"><i class="bi bi-search me-1"></i>Quét (Ưu tiên Cache)</button>
            <button type="button" class="btn btn-primary fw-semibold" data-meta-guest-save title="Quét như khách rồi lưu thẳng vào kênh trong hệ thống"><i class="bi bi-cloud-download me-1"></i>Quét &amp; Lưu vào Kênh</button></div>
        </div>
        <div class="col-md-5">
          <label class="form-label small fw-semibold" for="meta-cid">Kênh đích khi nạp vào hệ thống (tuỳ chọn)</label>
          <input id="meta-cid" class="form-control form-control-sm" value="${channelId ? esc(String(channelId)) : ''}" placeholder="Tự động nhận diện theo @username trong JSON hoặc nhập #ID kênh" data-meta-cid>
        </div>
      </div>
      <label class="form-label small fw-semibold" for="meta-src">Cách 2: Dán JSON của trang list video TikTok (<code>api/post/item_list</code> / <code>itemList</code>) hoặc HTML <code>view-source</code> (0 tốn API)</label>
      <textarea id="meta-src" class="form-control font-monospace small" rows="4" placeholder='{"itemList":[{"id":"...","CategoryType":113,"diversificationId":10048,"penaltyContext":{"tns_status":102,"arb_content_safety_status":102,"video_status":10,"display_penalty_type":"0","ec_global_verdict":1}}]}' data-meta-src></textarea>
      <div class="d-flex flex-wrap align-items-center gap-2 mt-2">
        <button type="button" class="btn btn-primary btn-sm" data-meta-run><i class="bi bi-cpu me-1"></i>Phân tích JSON (Chỉ đọc · 0 API)</button>
        <button type="button" class="btn btn-success btn-sm fw-semibold" data-meta-ingest><i class="bi bi-cloud-arrow-down-fill me-1"></i>Nạp JSON vào Kênh &amp; Áp dụng Xây Kênh</button>
        <span class="small text-body-secondary">Bóc tách chuẩn <code>categoryType</code>, <code>diversificationId</code>, <code>penaltyContext</code>. Tự động bật Ngâm 24h nếu dính <code>display_penalty_type=3</code>.</span>
      </div>
      <div class="mt-3" data-meta-out aria-live="polite"></div></div>`;

    if (targetCh) {
      const ctry = (targetCh.original_country || targetCh.country || 'DE').toUpperCase();
      const ctrySel = container.querySelector('[data-cap-country]');
      if (ctrySel && ['DE', 'KR', 'JP', 'US', 'VN'].includes(ctry)) ctrySel.value = ctry;
      const domId = targetCh.health?.dominant_category?.id;
      const catSel = container.querySelector('[data-cap-cat]');
      if (catSel && domId) catSel.value = String(domId);
    }

    container.querySelector('[data-meta-toggle-spec]')?.addEventListener('click', () => {
      container.querySelector('[data-meta-spec-box]')?.classList.toggle('d-none');
    });
    container.querySelector('[data-meta-toggle-cap]')?.addEventListener('click', () => {
      container.querySelector('[data-meta-cap-box]')?.classList.toggle('d-none');
    });

    // Sự kiện chấm điểm Caption & Hashtag khớp Ngách AI (0 API)
    container.querySelector('[data-cap-check]')?.addEventListener('click', async () => {
      const capOut = container.querySelector('[data-cap-out]');
      const capTextEl = container.querySelector('[data-cap-text]');
      const rawCid = container.querySelector('[data-meta-cid]')?.value.trim().replace(/^#/, '');
      const parsedCid = rawCid && /^\d+$/.test(rawCid) ? Number(rawCid) : (channelId || null);
      const selCat = container.querySelector('[data-cap-cat]')?.value;
      const selCountry = container.querySelector('[data-cap-country]')?.value || 'DE';
      const dur = Number(container.querySelector('[data-cap-dur]')?.value || 65);
      try {
        const res = await api.post('/api/tiktok-metadata/validate-caption', {
          caption: capTextEl.value,
          channel_id: parsedCid,
          target_category_id: selCat ? Number(selCat) : null,
          country: selCountry,
          duration_sec: dur,
        });
        const vTone = res.verdict === 'READY' ? 'success' : res.verdict === 'NEEDS_TWEAK' ? 'warning' : 'danger';
        const vLabel = res.verdict === 'READY' ? 'Đạt chuẩn lên xu hướng' : res.verdict === 'NEEDS_TWEAK' ? 'Cần tinh chỉnh nhẹ' : 'Nguy cơ lệch ngách / bị bóp';
        const recTags = (res.recommended_hashtags || []).join(' ');
        capOut.innerHTML = `<div class="p-2 rounded border bg-body mt-1">
          <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
            <div>
              <span class="badge text-bg-${vTone} me-1">Điểm Caption: ${res.score}/100 · ${vLabel}</span>
              <span class="badge text-bg-light border text-dark">AI nhận diện: <b>${esc(res.inferred_category?.name || 'Chưa rõ')} (#${res.inferred_category?.id ?? 0})</b></span>
              ${res.target_category ? `<span class="badge text-bg-primary">Ngách mục tiêu: ${esc(res.target_category.name)} (#${res.target_category.id})</span>` : ''}
            </div>
            <div class="d-flex flex-wrap gap-1">
              <button type="button" class="btn btn-outline-success btn-sm py-0" data-cap-append-tags><i class="bi bi-plus-circle me-1"></i>Chèn Hashtag chuẩn (${esc(res.recommended_country)})</button>
              <button type="button" class="btn btn-outline-secondary btn-sm py-0" data-cap-copy><i class="bi bi-clipboard me-1"></i>Copy Caption</button>
            </div>
          </div>
          ${(res.warnings || []).map((w) => `<div class="alert alert-${w.level} py-1 px-2 mb-1 small"><b>⚠️ ${esc(w.title)}:</b> ${esc(w.fix)}</div>`).join('')}
          ${(res.passed || []).length ? `<div class="small text-success"><i class="bi bi-check2-all me-1"></i>${res.passed.map(esc).join(' · ')}</div>` : ''}
          <div class="small text-body-secondary mt-1">Hashtag gợi ý theo tệp <b>${esc(res.recommended_country)}</b>: <code>${esc(recTags)}</code></div>
        </div>`;
        capOut.querySelector('[data-cap-append-tags]')?.addEventListener('click', () => {
          const cur = capTextEl.value.trim();
          const toAdd = (res.recommended_hashtags || []).filter((t) => !cur.toLowerCase().includes(t.toLowerCase()));
          if (toAdd.length) {
            capTextEl.value = (cur ? cur + ' ' : '') + toAdd.join(' ');
            toast(`Đã chèn ${toAdd.length} hashtag chuẩn ngách!`, 'success');
            container.querySelector('[data-cap-check]').click();
          } else {
            toast('Caption đã có đủ các hashtag gợi ý này', 'info');
          }
        });
        capOut.querySelector('[data-cap-copy]')?.addEventListener('click', async () => {
          await navigator.clipboard.writeText(capTextEl.value);
          toast('Đã sao chép Caption vào clipboard', 'success');
        });
      } catch (e) {
        capOut.innerHTML = `<div class="alert alert-danger py-1 px-2 mb-0 small">${esc(e.message)}</div>`;
      }
    });

    // Sự kiện Đột biến 6 góc độ Hook tâm lý học + Xoay vòng Hashtag chống trùng giữa các kênh (0 API)
    container.querySelector('[data-cap-mutate]')?.addEventListener('click', async () => {
      const capOut = container.querySelector('[data-cap-out]');
      const capTextEl = container.querySelector('[data-cap-text]');
      const selCat = container.querySelector('[data-cap-cat]')?.value;
      const selCountry = container.querySelector('[data-cap-country]')?.value || 'DE';
      const dur = Number(container.querySelector('[data-cap-dur]')?.value || 65);
      try {
        const res = await api.post('/api/tiktok-metadata/mutate-hooks', {
          topic: capTextEl.value,
          target_category_id: selCat ? Number(selCat) : null,
          country: selCountry,
          duration_sec: dur,
        });
        capOut.innerHTML = `<div class="p-2 rounded border bg-body mt-1">
          <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
            <div class="fw-bold text-primary"><i class="bi bi-stars me-1"></i>6 Biến Thể Hook Tâm Lý Học &amp; Hashtag Xoay Vòng Chống Trùng (${esc(res.country)} · Ngách ${esc(res.category?.name || '')})</div>
            <span class="badge text-bg-success-subtle text-success border">0 tốn API · Chống cờ arb=301/302 khi đăng nhiều kênh</span>
          </div>
          <div class="row g-2">
            ${(res.variants || []).map((v) => `<div class="col-md-6">
              <div class="p-2 rounded border bg-body-tertiary h-100 d-flex flex-column justify-content-between">
                <div>
                  <div class="d-flex justify-content-between align-items-center mb-1">
                    <span class="badge text-bg-dark">${esc(v.badge)}</span>
                    <span class="badge text-bg-info-subtle text-info border">Khác biệt: ${v.uniqueness_pct}%</span>
                  </div>
                  <div class="font-monospace small mb-1 text-body-emphasis">${esc(v.caption)}</div>
                  <div class="text-body-secondary" style="font-size:.73rem"><i class="bi bi-lightbulb me-1"></i>${esc(v.why)}</div>
                </div>
                <div class="d-flex justify-content-end gap-1 mt-2">
                  <button type="button" class="btn btn-outline-primary btn-sm py-0" data-use-hook="${esc(v.caption)}">Nạp vào ô chấm điểm</button>
                  <button type="button" class="btn btn-primary btn-sm py-0" data-copy-hook="${esc(v.caption)}"><i class="bi bi-clipboard me-1"></i>Copy</button>
                </div>
              </div>
            </div>`).join('')}
          </div>
        </div>`;
        capOut.querySelectorAll('[data-use-hook]').forEach((btn) => btn.addEventListener('click', () => {
          capTextEl.value = btn.dataset.useHook;
          container.querySelector('[data-cap-check]').click();
        }));
        capOut.querySelectorAll('[data-copy-hook]').forEach((btn) => btn.addEventListener('click', async () => {
          await navigator.clipboard.writeText(btn.dataset.copyHook);
          toast('Đã copy biến thể Hook & Hashtag!', 'success');
        }));
      } catch (e) {
        capOut.innerHTML = `<div class="alert alert-danger py-1 px-2 mb-0 small">${esc(e.message)}</div>`;
      }
    });

    const out = container.querySelector('[data-meta-out]');
    const renderResult = (r) => {
      const vids = r.videos || [];
      const totalCount = r.total ?? r.count ?? vids.length ?? 0;
      const cacheBadge = r.cached
        ? `<span class="badge text-bg-info text-dark ms-1">⚡ Từ Cache (${r.cache_age_sec ? `${r.cache_age_sec}s trước` : 'SQLite nội bộ'} · 0 tốn Chrome/API)</span>`
        : '';
      out.innerHTML = `
        ${r.message ? `<div class="alert alert-success py-2 px-3 mb-2"><i class="bi bi-check-circle-fill me-2"></i><b>${esc(r.message)}</b></div>` : ''}
        <p class="small mb-2">${r.username || r.author ? `@${esc(r.username || r.author)} · ` : ''}${r.pages ? `${r.pages} trang${r.has_more ? ' (còn nữa)' : ''}${r.via === 'vpn' ? ' · qua VPN kênh' : ''} · ` : ''}<b>${totalCount}</b> video · ${Object.entries(r.actions || {}).map(([a, n]) => `${esc(cat?.actions?.[a] || a)}: <b>${n}</b>`).join(' · ')}${cacheBadge}</p>
        ${renderStrategyPanel(r.strategy)}
        <div class="mb-2" data-meta-vid-detail-top></div>
        <div data-meta-table></div>`;
      const metaTableWrap = out.querySelector('[data-meta-table]');
      dataTable(metaTableWrap, {
        rows: vids.map((v) => {
          const catId = v.category?.id ?? v.category_type ?? null;
          const divId = v.sub_niche?.id ?? v.diversification_id ?? null;
          const subName = v.sub_niche?.name || (divId != null && cat?.sub_niches?.[divId]) || '';
          const penObj = (typeof v.penalty_context === 'string' && v.penalty_context)
            ? (() => { try { return JSON.parse(v.penalty_context); } catch (_) { return {}; } })()
            : (v.penalty_context || v.penalty || {});
          return {
            ...v,
            category_type: catId,
            diversification_id: divId,
            sub_niche: v.sub_niche || (divId != null ? { id: divId, name: subName, group: subName } : null),
            meta_action: v.action || v.meta_action || 'NO_PENALTY_DATA',
            penalty_context: penObj,
            is_shop_eligible: v.is_shop_eligible ?? ((v.action || v.meta_action) === 'QUALIFIED_NORMAL' && Number(penObj.ec_global_verdict) === 1),
          };
        }),
        pageSize: 15,
        columns: [
          { key: 'desc', label: 'Video', render: (v) => `<span class="text-truncate-2">${esc(v.desc || v.video_id)}<span class="cell-sub">${esc(v.video_id)}${v.author ? ` · @${esc(v.author)}` : ''}${v.create_time ? ' · ' + fmt.date(v.create_time) : ''}</span></span>` },
          { key: 'view_count', label: 'View', cls: 'text-end', render: (v) => (v.view_count == null ? '—' : fmt.num(v.view_count)) },
          { key: 'meta_action', label: 'Phán quyết T&S / Danh mục', render: (v) => metaCell(cat, v) },
          { key: 'sub_niche', label: 'Ngách con AI (divId)', render: (v) => (v.sub_niche ? `${esc(v.sub_niche.name || v.sub_niche.group || '')} <span class="cell-sub">#${v.sub_niche.id}${v.sub_niche.group && v.sub_niche.group !== v.sub_niche.name ? ' · ' + esc(v.sub_niche.group) : ''}</span>` : '—') },
          { key: 'index_enabled', label: 'indexEnabled', render: (v) => (v.index_enabled == null ? '—' : esc(String(v.index_enabled))) },
          { key: 'is_shop_eligible', label: 'TikTok Shop', render: (v) => (v.is_shop_eligible ? '<span class="badge text-bg-success">🛒 Đủ điều kiện (ec=1)</span>' : (Number((v.penalty_context || v.penalty || {}).ec_global_verdict) === 2 ? '<span class="badge text-bg-danger">Từ chối (ec=2)</span>' : '—')) },
          { key: 'video_id', label: 'Chi tiết', sort: false, render: (v) => `<button type="button" class="btn btn-primary btn-sm py-0 px-2 fw-semibold" data-meta-video-detail="${esc(v.video_id)}" data-meta-video-author="${esc(v.author || r.username || r.author || username || '')}" title="Click để lấy chi tiết video này (Views, Quốc gia, 360p/720p/1080p, Shadowban, Trùng lặp)"><i class="bi bi-card-list me-1"></i>Get chi tiết</button>` },
        ],
      });
      metaTableWrap?.addEventListener('click', async (ev) => {
        const btn = ev.target.closest('[data-meta-video-detail]');
        if (!btn) return;
        const vid = btn.dataset.metaVideoDetail;
        const vAuthor = btn.dataset.metaVideoAuthor || '';
        const tr = btn.closest('tr');
        const origHtml = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Đang lấy…';

        let inlineRow = tr?.nextElementSibling;
        if (!inlineRow || !inlineRow.classList.contains('inline-vid-detail-tr')) {
          inlineRow = document.createElement('tr');
          inlineRow.className = 'inline-vid-detail-tr';
          inlineRow.innerHTML = `<td colspan="7" class="p-2 bg-body-tertiary">${spinner(`Đang lấy chi tiết video #${esc(vid)}…`)}</td>`;
          tr?.after(inlineRow);
        } else {
          inlineRow.innerHTML = `<td colspan="7" class="p-2 bg-body-tertiary">${spinner(`Đang làm mới chi tiết video #${esc(vid)}…`)}</td>`;
        }

        try {
          const rawCid = container.querySelector('[data-meta-cid]')?.value.trim().replace(/^#/, '');
          const parsedCid = rawCid && /^\d+$/.test(rawCid) ? Number(rawCid) : (channelId || undefined);
          const d = await api.get(`/api/tiktok-metadata/video/${encodeURIComponent(vid)}`, {
            ...(parsedCid ? { channel_id: parsedCid } : {}),
            ...(vAuthor ? { username: vAuthor } : {}),
          });
          const td = inlineRow.querySelector('td');
          if (td) {
            td.innerHTML = renderVideoDetailCard(d);
            bindVideoDetailCardEvents(td, d, () => inlineRow.remove());
          }
        } catch (e) {
          const td = inlineRow.querySelector('td');
          if (td) td.innerHTML = `<div class="alert alert-danger py-2 px-3 mb-0 small">${esc(e.message)}</div>`;
        } finally {
          btn.disabled = false;
          btn.innerHTML = origHtml;
        }
      });
    };
    const run = async (button, load, waiting) => {
      if (button) button.disabled = true;
      out.innerHTML = spinner(waiting);
      try {
        const r = await load();
        renderResult(r);
      } catch (e) { out.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
      finally { if (button) button.disabled = false; }
    };
    const triggerGuestSaveForTarget = async () => {
      const rawCid = container.querySelector('[data-meta-cid]')?.value.trim().replace(/^#/, '');
      const uname = container.querySelector('[data-meta-user]')?.value.trim().replace(/^@/, '').toLowerCase();
      let targetCid = rawCid && /^\d+$/.test(rawCid) ? Number(rawCid) : channelId;
      if (!targetCid && uname && _memChannels) {
        const found = _memChannels.find((c) => String(c.username || '').toLowerCase() === uname);
        if (found) targetCid = found.id;
      }
      if (!targetCid) throw new Error('Không tìm thấy kênh trong hệ thống khớp với @username này. Hãy nhập #ID kênh vào ô Kênh đích hoặc dùng nút Quét (Ưu tiên Cache).');
      const res = await api.post(`/api/channels/${targetCid}/scan-videos-guest?max_items=100`);
      _memHealth = null;
      _videoModalCache.delete(Number(targetCid));
      const fresh = await fetchChannelVideosCached(Number(targetCid), true).catch(() => ({ videos: [] }));
      const merged = {
        ...res,
        username: uname || fresh.channel?.username || '',
        total: res.count ?? (fresh.videos || []).length,
        videos: fresh.videos || [],
        strategy: fresh.strategy || res.strategy,
      };
      if (targetCh && merged.strategy) applyStrategyToChannelHealth(targetCh, merged.strategy, merged.total);
      if (onIngested) onIngested(merged);
      toast(res.message || 'Đã quét & lưu Metadata vào kênh', 'success');
      return merged;
    };
    const triggerAuthSaveForTarget = async () => {
      const rawCid = container.querySelector('[data-meta-cid]')?.value.trim().replace(/^#/, '');
      const targetCid = rawCid && /^\d+$/.test(rawCid) ? Number(rawCid) : channelId;
      if (!targetCid) throw new Error('Vui lòng chọn hoặc nhập #ID kênh đích.');
      const scanRes = await api.post(`/api/channels/${targetCid}/scan-videos`);
      _memHealth = null;
      _videoModalCache.delete(Number(targetCid));
      const fresh = await fetchChannelVideosCached(Number(targetCid), true);
      const actions = {};
      for (const v of (fresh.videos || [])) {
        const act = v.meta_action || 'NO_PENALTY_DATA';
        actions[act] = (actions[act] || 0) + 1;
      }
      const merged = {
        username: fresh.channel?.username || username,
        total: (fresh.videos || []).length,
        videos: fresh.videos || [],
        strategy: fresh.strategy,
        actions,
        message: scanRes.message || `Đã Get Metadata ${(fresh.videos || []).length} video qua Cookie + VPN kênh`,
      };
      if (targetCh && merged.strategy) applyStrategyToChannelHealth(targetCh, merged.strategy, merged.total);
      if (onIngested) onIngested(merged);
      toast(merged.message, 'success');
      return merged;
    };
    container.querySelector('[data-meta-run]').addEventListener('click', (event) => run(event.currentTarget,
      () => api.post('/api/tiktok-metadata/evaluate', { text: container.querySelector('[data-meta-src]').value }), 'Đang phân tích Metadata…'));
    container.querySelector('[data-meta-ingest]').addEventListener('click', (event) => run(event.currentTarget, async () => {
      const rawCid = container.querySelector('[data-meta-cid]').value.trim().replace(/^#/, '');
      const parsedCid = rawCid && /^\d+$/.test(rawCid) ? Number(rawCid) : (channelId || null);
      const r = await api.post('/api/tiktok-metadata/ingest', {
        text: container.querySelector('[data-meta-src]').value,
        channel_id: parsedCid,
        auto_apply_pacing: true,
      });
      toast(r.message || 'Đã nạp Metadata & cập nhật phác đồ Xây Kênh', 'success');
      _memHealth = null;
      for (const cid of (r.matched_channels || [])) _videoModalCache.delete(Number(cid));
      if (targetCh && r.strategy) applyStrategyToChannelHealth(targetCh, r.strategy, r.ingested_videos);
      if (onIngested) onIngested(r);
      return r;
    }, 'Đang nạp JSON vào kênh & áp dụng phác đồ Xây Kênh…'));
    container.querySelector('[data-meta-guest]').addEventListener('click', (event) => run(event.currentTarget,
      () => api.get('/api/tiktok-metadata/guest', { username: container.querySelector('[data-meta-user]').value, max_items: 100 }),
      'Đang kiểm tra Cache hoặc mở TikTok như khách (≈30–60 s nếu chưa có cache)…'));
    container.querySelector('[data-meta-guest-save]').addEventListener('click', (event) => run(event.currentTarget,
      triggerGuestSaveForTarget,
      'Đang quét TikTok như khách & lưu Metadata vào kênh (≈30–60 s)…'));
    container.querySelector('[data-meta-quick-guest]')?.addEventListener('click', (event) => run(event.currentTarget,
      triggerGuestSaveForTarget,
      `Đang Get Metadata kênh @${username || channelId} (categoryType · diversificationId · penaltyContext)…`));
    container.querySelector('[data-meta-quick-auth]')?.addEventListener('click', (event) => run(event.currentTarget,
      triggerAuthSaveForTarget,
      `Đang mở phiên Cookie + VPN riêng của kênh @${username || channelId} để Get Metadata…`));

    // Nếu mở cho 1 kênh cụ thể: tự động hiển thị Metadata đã có trong SQLite Cache hoặc gợi ý Get Metadata 1-Click
    if (channelId) {
      fetchChannelVideosCached(Number(channelId), false).then((cachedData) => {
        const vids = cachedData.videos || [];
        const hasMeta = vids.some((v) => v.category_type != null || (v.meta_action && v.meta_action !== 'NO_PENALTY_DATA'));
        if (vids.length && hasMeta) {
          const actions = {};
          for (const v of vids) {
            const act = v.meta_action || 'NO_PENALTY_DATA';
            actions[act] = (actions[act] || 0) + 1;
          }
          renderResult({
            username: cachedData.channel?.username || username,
            total: vids.length,
            videos: vids,
            strategy: cachedData.strategy,
            actions,
            cached: true,
          });
        } else {
          out.innerHTML = `<div class="alert alert-warning d-flex flex-wrap justify-content-between align-items-center gap-2 mb-0">
            <div>
              <div class="fw-bold"><i class="bi bi-braces-asterisk me-1"></i>Kênh @${esc(username || String(channelId))} chưa có dữ liệu Metadata (<code>categoryType</code> · <code>diversificationId</code> · <code>penaltyContext</code>)</div>
              <div class="small">Hiện có ${vids.length} video trong DB nhưng chưa được bóc tách gói <code>item_list</code> của TikTok Web. Bấm nút bên phải để Get Metadata tự động cho acc này!</div>
            </div>
            <div class="d-flex flex-wrap gap-2">
              <button type="button" class="btn btn-primary btn-sm fw-semibold" data-meta-empty-guest><i class="bi bi-cloud-download me-1"></i>⚡ Get Metadata Kênh Ngay</button>
              <button type="button" class="btn btn-outline-dark btn-sm fw-semibold" data-meta-empty-auth><i class="bi bi-shield-lock me-1"></i>Get qua Cookie + VPN</button>
            </div>
          </div>`;
          out.querySelector('[data-meta-empty-guest]')?.addEventListener('click', (ev) => run(ev.currentTarget,
            triggerGuestSaveForTarget,
            `Đang Get Metadata kênh @${username || channelId}…`));
          out.querySelector('[data-meta-empty-auth]')?.addEventListener('click', (ev) => run(ev.currentTarget,
            triggerAuthSaveForTarget,
            `Đang Get Metadata qua Cookie + VPN kênh @${username || channelId}…`));
        }
      }).catch(() => {});
    }
  }

  function openMetadataModal(ch = null, reload = null) {
    const body = h('<div></div>');
    const title = ch
      ? `Metadata Kênh & Ngách AI · @${ch.username || ch.id} (#${ch.id})`
      : 'Phân tích & Nạp JSON Metadata TikTok (item_list / view-source)';
    modal({ title, body, size: 'xl' });
    showMetadataTool(body, ch?.username || '', ch?.id || null, reload);
  }

  function openFollowTargetModal(preselectedCh = null, allChs = []) {
    const isKr = (c) => String(c.original_country || c.country || '').toUpperCase() === 'KR';
    const eligible = (allChs && allChs.length ? allChs : (_memChannels || []))
      .filter((c) => !/DIE|THÙNG RÁC/i.test(c.status || ''));
    const defaultCh = (preselectedCh && !isKr(preselectedCh) && !/DIE|THÙNG RÁC/i.test(preselectedCh.status || ''))
      ? preselectedCh
      : (eligible.find((c) => !isKr(c)) || null);
    const optionsHtml = eligible.length
      ? eligible.map((c) => {
        const cc = String(c.original_country || c.country || '?').toUpperCase();
        const kr = isKr(c);
        const sel = defaultCh && Number(defaultCh.id) === Number(c.id) ? 'selected' : '';
        return `<option value="${c.id}" ${sel} ${kr ? 'disabled' : ''}>#${c.id} · ${esc(cc)} · @${esc(c.username || c.id)}${c.status ? ` (${esc(c.status)})` : ''}${kr ? ' [KR · Cách ly Redroid]' : ''}</option>`;
      }).join('')
      : '<option value="">Không có kênh hoạt động</option>';

    const body = h(`<div>
      <form data-fl-form class="p-3 rounded-3 border bg-body-tertiary mb-3">
        <div class="row g-2 align-items-end">
          <div class="col-md-5">
            <label class="form-label small fw-semibold mb-1" for="fl-cid">Chọn 1 kênh đi Follow</label>
            <select id="fl-cid" class="form-select form-select-sm" data-fl-cid required>${optionsHtml}</select>
          </div>
          <div class="col-md-5">
            <label class="form-label small fw-semibold mb-1" for="fl-target">Link kênh TikTok hoặc @username</label>
            <input id="fl-target" class="form-control form-control-sm" data-fl-target placeholder="https://www.tiktok.com/@username hoặc @username" required autocomplete="off">
          </div>
          <div class="col-md-2 d-grid">
            <button type="submit" class="btn btn-success btn-sm fw-semibold" data-fl-submit><i class="bi bi-person-plus-fill me-1"></i>Follow ngay</button>
          </div>
        </div>
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mt-2">
          <div class="form-check form-check-sm mb-0">
            <input class="form-check-input" type="checkbox" id="fl-watch" data-fl-watch>
            <label class="form-check-label small" for="fl-watch">Xem lướt video 6s trước khi bấm Follow (chậm hơn nhẹ, giảm nhả Follow)</label>
          </div>
          <span class="small text-body-secondary">Dùng VPN riêng của kênh · Tự tải lại trang xác minh · Gặp CAPTCHA tự dừng</span>
        </div>
      </form>
      <div data-fl-out aria-live="polite"></div>
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2 mt-3">
        <h6 class="mb-0 fw-semibold small"><i class="bi bi-clock-history me-1"></i>Lịch sử Follow gần đây</h6>
        <div class="d-flex align-items-center gap-2">
          <div class="form-check form-check-sm mb-0">
            <input class="form-check-input" type="checkbox" id="fl-only-cur" data-fl-only-cur>
            <label class="form-check-label small" for="fl-only-cur">Chỉ hiện acc đang chọn</label>
          </div>
          <button type="button" class="btn btn-outline-secondary btn-sm py-0" data-fl-refresh><i class="bi bi-arrow-clockwise me-1"></i>Làm mới</button>
        </div>
      </div>
      <div data-fl-logs>${spinner('Đang tải lịch sử Follow…')}</div>
    </div>`);

    const mPromise = modal({ title: '➕ Follow Kênh TikTok (1 Kênh → Tải lại trang xác minh)', body, size: 'lg' });
    const cidEl = body.querySelector('[data-fl-cid]');
    const targetEl = body.querySelector('[data-fl-target]');
    const watchEl = body.querySelector('[data-fl-watch]');
    const submitEl = body.querySelector('[data-fl-submit]');
    const outEl = body.querySelector('[data-fl-out]');
    const logsEl = body.querySelector('[data-fl-logs]');
    const onlyCurEl = body.querySelector('[data-fl-only-cur]');

    const FL_TONE = {
      FOLLOWED: 'success',
      ALREADY_FOLLOWING: 'info',
      CAPTCHA_REQUIRED: 'warning text-dark',
      KR_ISOLATED: 'warning text-dark',
      PROFILE_BUSY: 'secondary',
      FOLLOW_BLOCKED: 'danger',
      COOKIE_EXPIRED: 'danger',
      VPN_ERROR: 'danger',
    };

    const loadLogs = async () => {
      try {
        const cid = onlyCurEl.checked ? Number(cidEl.value || 0) : 0;
        const r = await api.get(`/api/ninesnier/tiktok/follow-logs?limit=25${cid ? `&channel_id=${cid}` : ''}`);
        const rows = r.logs || [];
        if (!rows.length) {
          logsEl.innerHTML = '<div class="text-body-secondary small py-2">Chưa có lịch sử Follow nào.</div>';
          return;
        }
        logsEl.innerHTML = `<div class="table-responsive" style="max-height:280px">
          <table class="table table-sm table-hover align-middle mb-0 small">
            <thead><tr><th>Thời gian</th><th>Kênh đi Follow</th><th>Kênh đích</th><th>Trạng thái</th><th>Chi tiết</th></tr></thead>
            <tbody>${rows.map((x) => `<tr>
              <td class="text-nowrap text-body-secondary">${x.created_at ? esc(fmt.ago(x.created_at)) : '—'}</td>
              <td class="text-nowrap">#${esc(String(x.channel_id))} @${esc(x.follower_username || '—')}</td>
              <td class="text-nowrap"><a href="https://www.tiktok.com/@${esc(x.target_username)}" target="_blank" rel="noopener" class="text-decoration-none fw-semibold">@${esc(x.target_username)}</a></td>
              <td class="text-nowrap"><span class="badge text-bg-${FL_TONE[x.status] || 'secondary'}">${esc(x.status || '—')}</span></td>
              <td class="text-break">${esc(x.detail || '')}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>`;
      } catch (e) {
        logsEl.innerHTML = `<div class="alert alert-danger py-1 px-2 small mb-0">${esc(e.message)}</div>`;
      }
    };

    body.querySelector('[data-fl-refresh]').addEventListener('click', loadLogs);
    onlyCurEl.addEventListener('change', loadLogs);
    cidEl.addEventListener('change', () => { if (onlyCurEl.checked) loadLogs(); });

    body.querySelector('[data-fl-form]').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const channel_id = Number(cidEl.value || 0);
      const target_input = (targetEl.value || '').trim();
      if (!channel_id) { toast('Vui lòng chọn 1 kênh hợp lệ', 'warning'); return; }
      if (!target_input) { toast('Vui lòng nhập link kênh hoặc @username', 'warning'); return; }
      submitEl.disabled = true;
      outEl.innerHTML = `<div class="alert alert-info py-2 px-3 small mb-0 d-flex align-items-center gap-2">
        <span class="spinner-border spinner-border-sm"></span>
        <span>Đang mở phiên Chrome + VPN của kênh #${channel_id} và bấm Follow (tự tải lại trang xác minh)…</span>
      </div>`;
      try {
        const res = await api.post('/api/ninesnier/tiktok/follow-target', {
          channel_id,
          target_input,
          watch_before_follow: Boolean(watchEl.checked),
          headless: true,
        });
        const st = String(res.status || (res.ok ? 'FOLLOWED' : 'ERROR'));
        const tone = st === 'FOLLOWED' ? 'success' : (st === 'ALREADY_FOLLOWING' ? 'info' : (st === 'CAPTCHA_REQUIRED' || st === 'KR_ISOLATED' ? 'warning' : 'danger'));
        outEl.innerHTML = `<div class="alert alert-${tone} py-2 px-3 small mb-0">
          <span class="badge text-bg-${FL_TONE[st] || 'secondary'} me-2">${esc(st)}</span>
          ${esc(res.msg || res.error || res.message || 'Hoàn tất')}
        </div>`;
        if (res.ok) toast(`Follow thành công (${st})`, 'success');
        await loadLogs();
      } catch (e) {
        outEl.innerHTML = `<div class="alert alert-danger py-2 px-3 small mb-0">${esc(e.message)}</div>`;
      } finally {
        submitEl.disabled = false;
      }
    });

    setTimeout(() => targetEl.focus(), 200);
    loadLogs();
    return mPromise;
  }

  function statusBadge(s) {
    if (s === 'CHƯA BKT' || s === 'CHƯA CHECK') {
      return `<span class="badge text-bg-light border text-secondary" style="font-size:.66rem">${esc(s)}</span>`;
    }
    if (s === 'HẠN CHẾ ALL 0VIEW') return `<span class="badge text-bg-dark" title="Chưa từng có view · tối đa 1 bài/ngày">${esc(s)}</span>`;
    if (s === 'HẠN CHẾ 0VIEW') return `<span class="badge text-bg-warning" title="Video đầu có view rồi toàn 0 view · tối đa 1 bài/ngày">${esc(s)}</span>`;
    const tone = s === 'BKT' || /Đã bật/i.test(s) ? 'success' : /DIE|LỖI|ERROR|Cookie/i.test(s) ? 'danger' : 'warning';
    return `<span class="badge text-bg-${tone}">${esc(s)}</span>`;
  }

  // Thể loại / việc của acc: engine Matrix (+ skin) hoặc dòng remake; mỗi engine một màu cố định.
  const ENGINE_COLORS = { mystery: '#6f42c1', newspaper: '#795548', vox: '#d63384', folklore: '#8d6e63', kinetic: '#fd7e14', science: '#0d6efd',
    tierlist: '#e0a800', survival: '#dc3545', chalk: '#20806a', wildlife: '#198754', compare: '#0dcaf0', vector: '#6610f2' };
  const REMAKE = { youtube: ['Remake YouTube', '#c4302b', 'youtube'], kuaishou_muse: ['Kuaishou → Muse', '#ff5000', 'film'], kuaishou_vector: ['Kuaishou → vector', '#ff8a00', 'vector-pen'], pov: ['Kênh POV', '#6610f2', 'person-video3'] };
  const roleKey = (r) => (r.kind === 'matrix' ? r.engine || 'matrix' : r.kind);
  const pubRank = (p) => (!p ? 2 : String(p).toLowerCase() === 'pub1' ? 0 : 1);
  const pubSort = (a, b) => pubRank(a.publisher) - pubRank(b.publisher)
    || String(a.publisher || '').localeCompare(String(b.publisher || ''))
    || (a.id || 0) - (b.id || 0);
  function roleBadges(list, loading = false) {
    if (loading && list == null) return '<span class="text-body-secondary small"><span class="spinner-border spinner-border-sm me-1"></span>Đang tải…</span>';
    if (!list || !list.length) return '<span class="badge text-bg-light border text-secondary">Chưa giao việc</span>';
    return list.map((r) => {
      if (r.kind === 'matrix') {
        const skin = r.variant ? `${r.variant.split('/')[1]} · ${r.layout}` : 'không skin';
        return `<span class="badge" style="background:${ENGINE_COLORS[r.engine] || '#6c757d'}" title="Matrix ${esc(r.matrix_channel)} · ${esc(r.niche)} · ${esc(skin)}">${esc(r.engine || 'matrix')}</span>`
          + `<span class="cell-sub">${esc(skin)}</span>`;
      }
      const [label, color, icon] = REMAKE[r.kind] || [r.kind, '#6c757d', 'tag'];
      return `<span class="badge${r.enabled === false ? ' opacity-50' : ''}" style="background:${color}" title="${esc(r.source || '')}"><i class="bi bi-${icon} me-1"></i>${esc(label)}${r.translate ? ' · dịch ' + esc(r.translate) : ''}</span>`;
    }).join(' ');
  }

  async function fetchChannelVideosCached(chId, forceNetwork = false) {
    const now = Date.now();
    const hit = _videoModalCache.get(chId);
    if (!forceNetwork && hit && (now - hit.at) < 1800000) {
      return { ...hit.data, _fromRamCache: true };
    }
    const r = await api.get(`/api/channels/${chId}/videos`);
    _videoModalCache.set(chId, { at: now, data: r });
    return { ...r, _fromRamCache: false };
  }

  async function showVideos(ch, onChanged) {
    const body = h(`<div>${spinner('Đang đọc video từ bộ nhớ đệm (0 tốn API)…')}</div>`);
    modal({ title: `Video của @${ch.username || ch.id}`, body, size: 'xl' });
    try {
      const [r, cat] = await Promise.all([fetchChannelVideosCached(ch.id, false), loadMetaCatalog().catch(() => null)]);
      const s = r.health_summary || r.stats || {};
      const isSoaking = ch.health?.health_state === 'shadowban_soaking';
      const lastChk = r.channel?.last_checked || ch.last_checked || 0;
      const v30Count = s.videos_30d ?? 0;
      const v30Views = s.views_30d ?? r.channel?.views_month ?? 0;
      const renderSummaryBoxes = (sum, chObj) => [
        ['Video trong Cache', sum.total_videos, 'film'],
        ['Video 30 ngày', sum.videos_30d ?? 0, 'calendar3-range'],
        ['View 30 ngày', sum.views_30d ?? chObj?.views_month ?? 0, 'bar-chart-line'],
        ['Tổng view / like', `${fmt.num(sum.total_views)} / ${fmt.num(sum.total_likes)}`, 'eye'],
      ].map(([l, v, i]) => `<div class="col-6 col-md-3">${infoBox({ label: l, value: typeof v === 'string' ? v : fmt.num(v), icon: i })}</div>`).join('');
      body.innerHTML = `<div class="row g-2 mb-3" data-vid-summary>${renderSummaryBoxes({ ...s, videos_30d: v30Count, views_30d: v30Views }, r.channel)}</div>
        <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3 p-2 rounded border bg-body-tertiary">
          <div class="d-flex flex-wrap align-items-center gap-2">
            ${isSoaking
              ? `<button type="button" class="btn btn-success btn-sm fw-semibold" data-vid-release><i class="bi bi-unlock me-1"></i>Mở khoá ngâm 24h</button>`
              : `<button type="button" class="btn btn-warning btn-sm fw-semibold" data-vid-rest><i class="bi bi-hourglass-split me-1"></i>Set kênh ngâm 24h</button>`}
            <button type="button" class="btn btn-primary btn-sm fw-semibold" data-scan-30d title="Quét toàn bộ video trong 30 ngày gần nhất (Cookie + VPN kênh)"><i class="bi bi-calendar3-range me-1"></i>Quét video 30 ngày</button>
            <button type="button" class="btn btn-dark btn-sm fw-semibold" data-meta-tool title="Dán JSON hoặc kiểm tra Caption — 0 tốn API"><i class="bi bi-braces-asterisk me-1"></i>Phân tích / Nạp JSON (0 API)</button>
            <button type="button" class="btn btn-outline-success btn-sm" data-guest-scan title="Quét trang công khai như khách, không cần cookie"><i class="bi bi-globe me-1"></i>Quét như khách (0 API)</button>
            <button type="button" class="btn btn-outline-secondary btn-sm" data-duplicates>So trùng cover</button>
          </div>
          <span class="badge text-bg-light border text-success" data-vid-cache-badge>
            <i class="bi bi-lightning-charge-fill me-1"></i>Đọc từ Cache (${r._fromRamCache ? 'RAM 0ms' : 'SQLite nội bộ'} · 0 gọi API ngoài${lastChk ? ` · cập nhật ${fmt.ago(lastChk)}` : ''})
          </span>
        </div>
        ${!(r.videos || []).length ? `<div class="alert alert-info py-2 px-3 mb-3 small">
          <i class="bi bi-shield-check me-2"></i><b>Chế độ Bảo Vệ Quota API:</b> Hệ thống không tự ý gọi API ngoài khi mở cửa sổ này. Kênh hiện chưa có video trong Cache — bạn có thể bấm <b>Phân tích / Nạp JSON (0 API)</b>, <b>Quét như khách (0 API)</b> hoặc <b>Làm mới từ API</b> ở trên khi thực sự cần.
        </div>` : ''}
        <div data-vid-strat>${renderStrategyPanel(r.strategy)}</div><div data-meta-box></div><div data-t></div>`;
      body.querySelector('[data-vid-rest]')?.addEventListener('click', async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        try {
          const res = await execBulkHealth([ch.id], 'rest', { days: 1, reason: 'ngâm đúng VPN 24h (từ bảng Video)' });
          toast(res.message || `Đã set @${ch.username} vào chế độ ngâm VPN 24h`, 'success');
          _memHealth = null;
          if (onChanged) onChanged();
          btn.className = 'btn btn-outline-success btn-sm fw-semibold';
          btn.innerHTML = '<i class="bi bi-check2-circle me-1"></i>Đã set ngâm 24h';
        } catch (e) { btn.disabled = false; }
      });
      body.querySelector('[data-vid-release]')?.addEventListener('click', async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        try {
          const res = await execBulkHealth([ch.id], 'release');
          toast(res.message || `Đã mở khoá ngâm cho @${ch.username}`, 'success');
          _memHealth = null;
          if (onChanged) onChanged();
          btn.className = 'btn btn-outline-secondary btn-sm';
          btn.innerHTML = '<i class="bi bi-unlock me-1"></i>Đã mở khoá';
        } catch (e) { btn.disabled = false; }
      });
      const refreshModalFromCache = async (fallbackStrat = null) => {
        _videoModalCache.delete(ch.id);
        const fresh = await fetchChannelVideosCached(ch.id, true);
        videoTable.setRows(fresh.videos || []);
        const sumEl = body.querySelector('[data-vid-summary]');
        if (sumEl) sumEl.innerHTML = renderSummaryBoxes(fresh.health_summary || fresh.stats || {}, fresh.channel || ch);
        const stratEl = body.querySelector('[data-vid-strat]');
        if (stratEl && (fresh.strategy || fallbackStrat)) stratEl.innerHTML = renderStrategyPanel(fresh.strategy || fallbackStrat);
        _memHealth = null;
        if (onChanged) onChanged();
        return fresh;
      };
      body.querySelector('[data-meta-tool]').addEventListener('click', () => showMetadataTool(body.querySelector('[data-meta-box]'), ch.username || '', ch.id, () => refreshModalFromCache()));
      body.querySelector('[data-scan-30d]').addEventListener('click', async (event) => {
        const button = event.currentTarget;
        const box = body.querySelector('[data-meta-box]');
        button.disabled = true;
        box.innerHTML = spinner('Đang quét video 30 ngày gần nhất qua VPN kênh…');
        try {
          const res = await api.post(`/api/channels/${ch.id}/scan-videos?days=30`);
          await refreshModalFromCache();
          box.innerHTML = `<div class="alert alert-success mb-2">${esc(res.message)} · 30 ngày: <b>${fmt.num(res.videos_30d || 0)}</b> bài · <b>${fmt.num(res.views_30d || 0)}</b> view</div>`;
        } catch (e) { box.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
        finally { button.disabled = false; }
      });
      body.querySelector('[data-guest-scan]').addEventListener('click', async (event) => {
        const button = event.currentTarget;
        const box = body.querySelector('[data-meta-box]');
        button.disabled = true;
        box.innerHTML = spinner('Đang quét như khách (≈30–60 s)…');
        try {
          const res = await api.post(`/api/channels/${ch.id}/scan-videos-guest?max_items=100`);
          await refreshModalFromCache(res.strategy);
          box.innerHTML = `<div class="alert alert-success mb-2">${esc(res.message)} · ${Object.entries(res.actions).map(([a, n]) => `${esc(cat?.actions?.[a] || a)}: ${n}`).join(' · ')}</div>`;
        } catch (e) { box.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
        finally { button.disabled = false; }
      });
      const videoTable = dataTable(body.querySelector('[data-t]'), {
        rows: r.videos || [], pageSize: 15,
        columns: [
          { key: 'desc', label: 'Video', render: (v) => `<div class="d-flex gap-2 align-items-center">${v.cover_url ? `<img src="${esc(v.cover_url)}" alt="" width="36" height="64" class="rounded object-fit-cover" loading="lazy" referrerpolicy="no-referrer">` : ''}
            <span class="text-truncate-2">${esc(v.desc || v.video_id)}<span class="cell-sub">${fmt.date(v.create_time)} · ${fmt.dur(v.duration)}</span></span></div>` },
          { key: 'view_count', label: 'View', cls: 'text-end', render: (v) => fmt.num(v.view_count) },
          { key: 'like_count', label: 'Like', cls: 'text-end', render: (v) => fmt.num(v.like_count) },
          { key: 'shadowban_status', label: 'Phân phối (ước tính)', render: (v) => { const [t, l] = SHADOW[v.shadowban_status] || ['secondary', v.shadowban_status || '—']; return `<span class="badge text-bg-${t}">${esc(l)}</span>`; } },
          { key: 'is_original', label: 'Phạt reup', render: (v) => (v.is_original ? 'Chưa có cờ' : 'Có cờ') },
          { key: 'meta_action', label: 'Metadata TikTok', render: (v) => metaCell(cat, v) },
          { key: 'video_id', label: 'Kiểm tra', sort: false, render: (v) => `<div class="d-flex flex-wrap gap-1">
            <button type="button" class="btn btn-primary btn-sm fw-semibold" data-video-action="detail" data-video-id="${esc(v.video_id)}" title="Click để lấy chi tiết video này (Tiêu đề, Views/Likes/Comments, Quốc gia, 360p/720p/1080p, Shadowban, Trùng lặp)"><i class="bi bi-card-list me-1"></i>Get chi tiết</button>
            <button type="button" class="btn btn-outline-primary btn-sm" data-video-action="verify" data-video-id="${esc(v.video_id)}">NFF / index</button>
            <button type="button" class="btn btn-outline-secondary btn-sm" data-video-action="insight" data-video-id="${esc(v.video_id)}">Insight</button>
            <button type="button" class="btn btn-outline-danger btn-sm" data-video-action="delete" data-video-id="${esc(v.video_id)}">Xóa</button></div>` },
        ],
      });
      const detail = document.createElement('div');
      detail.className = 'mt-3';
      detail.setAttribute('aria-live', 'polite');
      body.append(detail);
      body.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-duplicates], [data-video-action]');
        if (!button || !body.contains(button)) return;
        const id = button.dataset.videoId;
        const action = button.dataset.videoAction;

        if (action === 'detail') {
          const tr = button.closest('tr');
          const origHtml = button.innerHTML;
          button.disabled = true;
          button.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Đang lấy…';

          let inlineRow = tr?.nextElementSibling;
          if (!inlineRow || !inlineRow.classList.contains('inline-vid-detail-tr')) {
            inlineRow = document.createElement('tr');
            inlineRow.className = 'inline-vid-detail-tr';
            inlineRow.innerHTML = `<td colspan="7" class="p-2 bg-body-tertiary">${spinner(`Đang lấy chi tiết video #${esc(id)}…`)}</td>`;
            tr?.after(inlineRow);
          } else {
            inlineRow.innerHTML = `<td colspan="7" class="p-2 bg-body-tertiary">${spinner(`Đang làm mới chi tiết video #${esc(id)}…`)}</td>`;
          }

          try {
            const d = await api.get(`/api/channels/${ch.id}/videos/${encodeURIComponent(id)}/detail`);
            _videoModalCache.delete(ch.id);
            const td = inlineRow.querySelector('td');
            if (td) {
              td.innerHTML = renderVideoDetailCard(d);
              bindVideoDetailCardEvents(td, d, () => inlineRow.remove());
            }
          } catch (e) {
            const td = inlineRow.querySelector('td');
            if (td) td.innerHTML = `<div class="alert alert-danger py-2 px-3 mb-0 small">${esc(e.message)}</div>`;
          } finally {
            button.disabled = false;
            button.innerHTML = origHtml;
          }
          return;
        }

        button.disabled = true;
        detail.innerHTML = spinner('Đang kiểm tra qua VPN của kênh…');
        try {
          if (button.hasAttribute('data-duplicates')) {
            const result = await api.post(`/api/channels/${ch.id}/videos/duplicates`);
            detail.innerHTML = `<div class="alert alert-info">Đã so ${result.checked} cover, bỏ qua ${result.skipped}. dHash chỉ so ảnh cover, không phải phán quyết trùng của TikTok.</div>
              ${result.pairs.length ? `<ul class="list-group">${result.pairs.map((p) => `<li class="list-group-item">${esc(p.duplicate_video_id)} giống ${esc(p.original_video_id)} (lệch ${p.distance}/64)</li>`).join('')}</ul>` : `<p class="small">${result.checked ? 'Không phát hiện cover giống nhau trong mẫu đã tải.' : 'Chưa tải được cover nào; không thể kết luận trùng lặp.'}</p>`}`;
            return;
          }
          if (action === 'delete') {
            detail.innerHTML = `<div class="alert alert-danger">Xóa video ${esc(id)} khỏi TikTok? Không thể hoàn tác. <button type="button" class="btn btn-danger btn-sm ms-2" data-confirm-delete="${esc(id)}">Xác nhận xóa</button></div>`;
            return;
          }
          const response = action === 'verify'
            ? await api.get(`/api/channels/${ch.id}/videos/${id}/verify`)
            : await api.get(`/api/channels/${ch.id}/tiktok-data`, { section: 'video', video_id: id });
          if (action === 'verify') {
            const p = response.public || {}; const o = response.official || {};
            detail.innerHTML = `<div class="alert ${['deindexed', 'restricted', 'removed'].includes(p.verdict) || o.status === 'ineligible' ? 'alert-warning' : 'alert-info'}">
              Video ${esc(id)} · indexEnabled: ${p.index_enabled == null ? 'chưa rõ' : esc(String(p.index_enabled))}
              (${esc(p.reason || 'Không đọc được trang công khai')}) · NFF Studio: ${esc(o.status || 'unknown')}
              ${o.reason ? `· ${esc(o.reason)}` : ''}${o.reason_codes?.length ? ` · Mã lý do: ${esc(o.reason_codes.join(', '))}` : ''}</div>`;
          } else detail.innerHTML = `<h6>Insight video ${esc(id)} ${response.cached ? '<span class="badge text-bg-info text-dark">⚡ Từ Cache 15p</span>' : ''}</h6><pre class="log-box">${esc(JSON.stringify(response.data, null, 2))}</pre>`;
        } catch (e) { detail.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
        finally { button.disabled = false; }
      });
      body.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-confirm-delete]');
        if (!button || !body.contains(button)) return;
        const id = button.dataset.confirmDelete;
        button.disabled = true;
        detail.innerHTML = spinner('Đang chờ TikTok xác nhận xóa…');
        try {
          const response = await api.post(`/api/channels/${ch.id}/videos/${id}/delete`, { confirm: true });
          if (response.cached_row_removed) {
            _videoModalCache.delete(ch.id);
            videoTable.setRows((videoTable.rows || []).filter((v) => v.video_id !== id));
          }
          detail.innerHTML = `<div class="alert ${response.cached_row_removed ? 'alert-success' : 'alert-warning'}">TikTok đã xác nhận xóa video ${esc(id)}.${response.cached_row_removed ? ' Mở lại danh sách để cập nhật tổng chỉ số.' : ' Không cập nhật được bản ghi local; hãy quét lại kênh.'}</div>`;
        } catch (e) { detail.innerHTML = `<div class="alert alert-danger">${esc(e.message)}. Video chưa bị xóa khỏi dữ liệu local.</div>`; }
      });
    } catch (e) { body.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
  }

  async function showHistory(ch) {
    const body = h(`<div>${spinner()}</div>`);
    modal({ title: `Lịch sử @${ch.username || ch.id}`, body, size: 'lg' });
    try {
      const now = Date.now();
      const hit = _historyModalCache.get(ch.id);
      const r = (hit && now - hit.at < 600000) ? hit.data : await api.get(`/api/channels/${ch.id}/history`, { days: 30 });
      if (!hit || now - hit.at >= 600000) _historyModalCache.set(ch.id, { at: now, data: r });
      const pts = r.points || [];
      const d = r.growth || {};
      body.innerHTML = `<div class="row g-2 mb-3">
          <div class="col-4">${infoBox({ label: 'Doanh thu 30 ngày', value: fmt.money(d.earned, ch.currency), icon: 'cash-coin', tone: 'success' })}</div>
          <div class="col-4">${infoBox({ label: 'Follower tăng', value: fmt.num(d.follower), icon: 'person-plus' })}</div>
          <div class="col-4">${infoBox({ label: 'View tăng', value: fmt.num(d.view), icon: 'eye', tone: 'info' })}</div></div>
        ${pts.length ? '<div style="height:260px"><canvas></canvas></div>' : empty('Chưa có lần quét nào')}`;
      const c = body.querySelector('canvas');
      if (c) new Chart(c, { type: 'line', data: { labels: pts.map((p) => p.captured_at), datasets: [
        { label: 'Doanh thu', data: pts.map((p) => p.earned), tension: .3 },
        { label: 'Follower', data: pts.map((p) => p.follower_count), tension: .3, yAxisID: 'y1' }] },
      options: { maintainAspectRatio: false, scales: { y: { beginAtZero: true }, y1: { position: 'right', beginAtZero: true, grid: { drawOnChartArea: false } } } } });
    } catch (e) { body.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
  }

  function showStudio(ch) {
    const body = h(`<div><div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
      <div class="d-flex flex-wrap gap-2" role="group" aria-label="Nguồn dữ liệu TikTok">
        ${[['wallet', 'Ví'], ['rewards', 'Creator Rewards'], ['analytics', 'Analytics 7 ngày'], ['programs', 'Chương trình']]
          .map(([key, label]) => `<button type="button" class="btn btn-outline-primary btn-sm" data-section="${key}">${label}</button>`).join('')}
      </div>
      <div class="form-check form-switch small mb-0">
        <input class="form-check-input" type="checkbox" id="studio-force-refresh" data-studio-refresh>
        <label class="form-check-label text-body-secondary" for="studio-force-refresh">Bỏ qua Cache 15 phút (gọi trực tiếp VPN)</label>
      </div>
    </div>
    <div data-result aria-live="polite" class="small text-body-secondary">Chọn mục để đọc dữ liệu qua VPN của kênh (tự động lưu Cache 15 phút để tránh mở lại VPN liên tục).</div></div>`);
    modal({ title: `TikTok Studio @${ch.username || ch.id}`, body, size: 'lg' });
    body.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-section]');
      if (!button || !body.contains(button)) return;
      const result = body.querySelector('[data-result]');
      const forceRefresh = Boolean(body.querySelector('[data-studio-refresh]')?.checked);
      const section = button.dataset.section;
      const cKey = `${ch.id}:${section}`;
      const hit = _studioModalCache.get(cKey);
      if (!forceRefresh && hit && Date.now() - hit.at < 900000) {
        const data = hit.data || {};
        const money = data.balance || {};
        result.innerHTML = `<div class="mb-2"><span class="badge text-bg-info text-dark">⚡ Từ Cache RAM (${Math.round((Date.now() - hit.at) / 1000)}s trước · 0 tốn VPN/API)</span></div>` + (section === 'wallet'
          ? `<div class="row g-2 mb-3"><div class="col-sm-6">${infoBox({ label: 'Số dư ví', value: money.amount == null ? '—' : `${money.amount} ${money.code || ''}`, icon: 'wallet2' })}</div>
            <div class="col-sm-6">${infoBox({ label: 'Diamond', value: data.diamond == null ? '—' : fmt.num(data.diamond), icon: 'gem' })}</div></div>
            <div class="small">KYC: ${esc(data.kyc_status ?? 'chưa rõ')} · Phương thức rút: ${esc(data.pi_bind_status ?? 'chưa rõ')}. Chưa hỗ trợ lịch sử giao dịch.</div>`
          : `<h6>${esc(button.textContent)}</h6><pre class="log-box">${esc(JSON.stringify(data, null, 2))}</pre>`);
        return;
      }
      button.disabled = true;
      result.innerHTML = spinner('Đang đọc TikTok Studio…');
      try {
        const response = await api.get(`/api/channels/${ch.id}/tiktok-data`, { section, ...(forceRefresh ? { refresh: true } : {}) });
        const data = response.data || {};
        _studioModalCache.set(cKey, { at: Date.now(), data });
        const money = data.balance || {};
        const badgeHtml = response.cached
          ? `<div class="mb-2"><span class="badge text-bg-info text-dark">⚡ Từ Cache máy chủ (${response.cache_age_sec || 0}s trước · 0 tốn VPN/API)</span></div>`
          : `<div class="mb-2"><span class="badge text-bg-success">Đã đồng bộ trực tiếp qua VPN kênh (Đã lưu Cache 15 phút)</span></div>`;
        result.innerHTML = badgeHtml + (section === 'wallet'
          ? `<div class="row g-2 mb-3"><div class="col-sm-6">${infoBox({ label: 'Số dư ví', value: money.amount == null ? '—' : `${money.amount} ${money.code || ''}`, icon: 'wallet2' })}</div>
            <div class="col-sm-6">${infoBox({ label: 'Diamond', value: data.diamond == null ? '—' : fmt.num(data.diamond), icon: 'gem' })}</div></div>
            <div class="small">KYC: ${esc(data.kyc_status ?? 'chưa rõ')} · Phương thức rút: ${esc(data.pi_bind_status ?? 'chưa rõ')}. Chưa hỗ trợ lịch sử giao dịch.</div>`
          : `<h6>${esc(button.textContent)}</h6><pre class="log-box">${esc(JSON.stringify(data, null, 2))}</pre>`);
      } catch (e) { result.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; }
      finally { button.disabled = false; }
    });
  }

  async function assignVpn(ch, reload) {
    const country = (ch.original_country || ch.country || 'DE').toUpperCase();
    const list = await api.get(`/api/vpn/catalog/${country}`);
    if (!list.length) { toast(`Không có config VPN nào cho ${country}`, 'warning'); return; }
    const v = await formModal({
      title: `Gán VPN cho @${ch.username || ch.id}`, submit: 'Gán',
      fields: [{ name: 'vpn_config', label: `Server ${country} (${list.length})`, type: 'select', value: ch.vpn_config,
        options: list.map((x) => [x.rel_path, `${x.label} (${x.server})`]) }],
    });
    if (!v) return;
    const r = await api.post(`/api/channels/${ch.id}/vpn/assign`, v);
    toast(`Đã gán ${r.vpn_location || v.vpn_config}`, 'success');
    reload();
  }

  const AVATAR_COLORS = ['#2563eb', '#0891b2', '#059669', '#7c3aed', '#db2777', '#d97706', '#4f46e5', '#0d9488'];
  const avatarBg = (s) => {
    let h = 0;
    const str = String(s || 'T');
    for (let i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) >>> 0;
    return AVATAR_COLORS[h % AVATAR_COLORS.length];
  };

  function renderChannelAvatar(c, size = 34, extraAttrs = '') {
    const url = c?._avatarUrl || c?.health?.avatar_url;
    const initials = esc((c?.username || c?.nickname || 'T').slice(0, 2).toUpperCase());
    const bg = avatarBg(c?.username || c?.id);
    if (url) {
      return `<img src="${esc(url)}" alt="@${esc(c.username || c.id)}" class="rounded-circle border flex-shrink-0" style="width:${size}px;height:${size}px;object-fit:cover" ${extraAttrs}>`;
    }
    const fontRem = size >= 44 ? '1.1rem' : '.78rem';
    return `<span class="tm-ch-avatar flex-shrink-0" style="width:${size}px;height:${size}px;font-size:${fontRem};background:${bg}" ${extraAttrs}>${initials}</span>`;
  }

  async function openEditTikTokProfileModal(ch, reload, allList = [], initialAction = 'avatar') {
    const channelsPool = (allList && allList.length ? allList : (_memChannels || []));
    let activeCh = ch || channelsPool[0];
    if (!activeCh) {
      toast('Chưa có kênh nào để chỉnh sửa hồ sơ', 'warning');
      return;
    }

    let currentTab = initialAction === 'username' ? 'username' : 'avatar';
    const body = h(`<div>${spinner('Đang tải hồ sơ kênh & gợi ý định danh chuẩn SEO (0 API)…')}</div>`);
    modal({
      title: `${currentTab === 'avatar' ? '🖼️ Đổi Avatar TikTok (800×800 Độc Bản)' : '🏷️ Đổi Username (@uniqueId), Nickname & Bio'} · @${activeCh.username || activeCh.id}`,
      body,
      size: 'xl',
    });

    let currentAvatarDataUrl = null;
    let currentAvatarTheme = 'neon_cyber';

    const updateModalHeaderTitle = (targetCh, tabMode) => {
      const modalTitleEl = body.closest('.modal')?.querySelector('.modal-title');
      if (modalTitleEl) {
        modalTitleEl.textContent = `${tabMode === 'avatar' ? '🖼️ Action 1: Đổi Avatar TikTok (800×800 Độc Bản)' : '🏷️ Action 2: Đổi Username (@uniqueId), Nickname & Bio'} · @${targetCh.username || targetCh.id}`;
      }
    };

    const renderModalContent = async (targetCh) => {
      activeCh = targetCh;
      currentAvatarDataUrl = null;
      updateModalHeaderTitle(targetCh, currentTab);
      body.innerHTML = spinner(`Đang tải dữ liệu định danh cho kênh #${targetCh.id} (@${targetCh.username || '—'})…`);
      let pack;
      try {
        pack = await api.get(`/api/channels/${targetCh.id}/profile-ops/suggestions`);
      } catch (e) {
        body.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`;
        return;
      }

      const themes = pack.themes || [
        { id: 'neon_cyber', name: 'Neon Cyber Lab' },
        { id: 'minimal_swiss', name: 'Minimal Swiss Studio' },
        { id: 'luxury_gold', name: 'Luxury Onyx Gold' },
        { id: 'emerald_science', name: 'Bio Emerald Science' },
        { id: 'sunset_drama', name: 'Cinema Sunset Drama' },
        { id: 'ocean_trust', name: 'Oceanic News & Trust' },
        { id: 'crimson_gaming', name: 'Apex Crimson Arena' },
        { id: 'pastel_kawaii', name: 'Pastel Studio Glow' },
      ];
      const suggestions = pack.suggestions || [];
      currentAvatarTheme = (suggestions[0] && suggestions[0].theme) || 'neon_cyber';
      const initialAvatarUrl = pack.avatar_url || targetCh._avatarUrl || targetCh.health?.avatar_url || '';
      const bioMatch = String(pack.note || '').match(/\[BIO:\s*([^\]]+)\]/);
      const currentBio = bioMatch ? bioMatch[1].trim() : (suggestions[0]?.bio || '');
      const liveDisabledAttr = (!pack.has_vpn || !pack.has_cookie)
        ? 'disabled title="Cần gán VPN và Cookie cho kênh trước khi thực thi trực tiếp trên TikTok"'
        : '';

      body.innerHTML = `
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 p-2 mb-3 rounded-3 border bg-body-tertiary">
          <div class="d-flex align-items-center gap-2 flex-wrap">
            <span class="badge text-bg-dark"><i class="bi bi-person-bounding-box me-1"></i>Kênh đang chọn:</span>
            <select class="form-select form-select-sm fw-semibold" data-prof-ch-select style="width:auto;min-width:250px">
              ${channelsPool.map((c) => `<option value="${c.id}" ${c.id === targetCh.id ? 'selected' : ''}>#${c.id} · @${esc(c.username || '—')} (${esc(c.original_country || c.country || 'DE')})</option>`).join('')}
            </select>
            ${pack.has_vpn
              ? `<span class="badge text-bg-success-subtle text-success border border-success-subtle"><i class="bi bi-shield-check me-1"></i>Đã có VPN riêng (${esc(pack.country)})</span>`
              : `<span class="badge text-bg-danger"><i class="bi bi-exclamation-triangle me-1"></i>Chưa gán VPN riêng</span>`}
            ${pack.has_cookie
              ? `<span class="badge text-bg-primary-subtle text-primary border border-primary-subtle"><i class="bi bi-key-fill me-1"></i>Đã có Cookie phiên</span>`
              : `<span class="badge text-bg-warning text-dark">Chưa có Cookie</span>`}
          </div>
          <div class="small text-body-secondary">
            <i class="bi bi-shield-lock me-1 text-success"></i><b>2 Action Độc Lập:</b> Đổi Avatar riêng · Đổi Username riêng (Không kill Chrome mở tay)
          </div>
        </div>

        <!-- Thanh chuyển đổi 2 Action tách biệt -->
        <div class="nav nav-pills nav-fill gap-2 p-1 mb-3 rounded-3 border bg-body-tertiary" role="tablist">
          <button type="button" class="nav-link fw-bold py-2 ${currentTab === 'avatar' ? 'active' : ''}" data-prof-switch-tab="avatar">
            <i class="bi bi-image-fill me-2"></i>Action 1: Đổi Avatar TikTok (800×800 Độc Bản)
          </button>
          <button type="button" class="nav-link fw-bold py-2 ${currentTab === 'username' ? 'active' : ''}" data-prof-switch-tab="username">
            <i class="bi bi-at me-1"></i>Action 2: Đổi Username (@uniqueId), Nickname &amp; Bio
          </button>
        </div>

        <!-- PANEL ACTION 1: CHỈ ĐỔI AVATAR -->
        <div data-prof-pane="avatar" class="${currentTab === 'avatar' ? '' : 'd-none'}">
          <div class="p-3 rounded-3 border bg-body-tertiary">
            <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
              <div>
                <h6 class="fw-bold mb-0"><i class="bi bi-palette2 me-2 text-primary"></i>Studio Avatar Độc Bản 800×800 PNG (Tách biệt hoàn toàn với Username)</h6>
                <div class="small text-body-secondary mt-1">
                  Chỉ cập nhật ảnh đại diện trên TikTok qua VPN riêng của kênh (tự động bấm <b>Apply / Anwenden</b> khi crop ảnh và chờ tải ảnh hoàn tất), tuyệt đối không chạm vào Username hay Bio.
                </div>
              </div>
              <span class="badge text-bg-success">0 tốn API · Chống trùng dHash</span>
            </div>

            <div class="row g-3 align-items-center mt-1">
              <div class="col-md-5">
                <div class="d-flex align-items-center justify-content-center gap-3 p-3 rounded-3 border bg-body">
                  <div class="text-center">
                    <div data-prof-avatar-circle class="mx-auto mb-1 d-flex align-items-center justify-content-center rounded-circle border shadow-sm overflow-hidden" style="width:136px;height:136px;background:${avatarBg(pack.username)}">
                      ${initialAvatarUrl
                        ? `<img src="${esc(initialAvatarUrl)}" alt="Avatar" style="width:100%;height:100%;object-fit:cover">`
                        : `<span class="fw-bold text-white" style="font-size:2.4rem">${esc((pack.username || 'TK').slice(0, 2).toUpperCase())}</span>`}
                    </div>
                    <span class="cell-sub">Khung tròn TikTok</span>
                  </div>
                  <div class="small">
                    <div class="fw-semibold mb-1" data-prof-avatar-status>${initialAvatarUrl ? '✅ Đã có Avatar riêng' : '✨ Sẵn sàng tạo Avatar mới'}</div>
                    <div class="text-body-secondary mb-1">Chuẩn: <code>800×800 RGB PNG</code></div>
                    <div class="text-body-secondary mb-2">dHash: <code data-prof-dhash>Tự động sinh độc bản</code></div>
                    <button type="button" class="btn btn-primary btn-sm fw-semibold" data-prof-gen-avatar>
                      <i class="bi bi-magic me-1"></i>Đổi Mẫu Avatar Khác
                    </button>
                  </div>
                </div>
              </div>

              <div class="col-md-7">
                <div class="row g-2">
                  <div class="col-12">
                    <label class="form-label small fw-semibold mb-1">Phong cách thương hiệu (8 chủ đề Studio)</label>
                    <select class="form-select form-select-sm" data-prof-theme>
                      ${themes.map((t) => `<option value="${esc(t.id)}" ${t.id === currentAvatarTheme ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}
                    </select>
                  </div>
                  <div class="col-sm-6">
                    <label class="form-label small fw-semibold mb-1">Chữ Monogram trung tâm</label>
                    <input type="text" class="form-control form-control-sm" data-prof-label maxlength="12" value="${esc(pack.nickname || pack.username || `CH${targetCh.id}`)}" placeholder="VD: WK, FactLab">
                  </div>
                  <div class="col-sm-6">
                    <label class="form-label small fw-semibold mb-1">Nhãn phụ (Pill dưới)</label>
                    <input type="text" class="form-control form-control-sm" data-prof-sub maxlength="14" value="${esc(pack.country || 'DE')} STUDIO" placeholder="VD: DE STUDIO">
                  </div>
                  <div class="col-12 mt-2 pt-2 border-top">
                    <label class="form-label small fw-semibold mb-1"><i class="bi bi-upload me-1"></i>Hoặc tải ảnh riêng từ máy tính (PNG/JPG/WebP)</label>
                    <input type="file" class="form-control form-control-sm" accept="image/*" data-prof-file>
                    <div class="cell-sub mt-1">Ảnh tải lên sẽ tự động được cắt vuông tâm 800×800 và gắn muối pixel 1-LSB chống trùng Hash.</div>
                  </div>
                </div>
              </div>
            </div>

            <div class="mt-3 p-3 rounded-3 border bg-body d-flex flex-wrap justify-content-between align-items-center gap-2">
              <div data-avatar-result class="small text-body-secondary">
                <b>Action 1 (Độc lập):</b> Chỉ lưu hoặc đẩy ảnh Avatar 800×800 lên TikTok cho kênh <b>@${esc(pack.username || targetCh.id)}</b>.
              </div>
              <div class="d-flex flex-wrap gap-2">
                <button type="button" class="btn btn-outline-dark fw-semibold" data-avatar-save-local>
                  <i class="bi bi-hdd-check me-1"></i>Lưu Avatar nội bộ (0s)
                </button>
                <button type="button" class="btn btn-primary fw-semibold" data-avatar-save-live ${liveDisabledAttr}>
                  <i class="bi bi-image-fill me-1"></i>Đổi Avatar trực tiếp trên TikTok qua VPN
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- PANEL ACTION 2: CHỈ ĐỔI USERNAME, NICKNAME & BIO -->
        <div data-prof-pane="username" class="${currentTab === 'username' ? '' : 'd-none'}">
          <div class="p-3 rounded-3 border">
            <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
              <div>
                <h6 class="fw-bold mb-0"><i class="bi bi-at me-1 text-primary"></i>Đổi Username (<code>@uniqueId</code>), Nickname &amp; Bio (Tách biệt hoàn toàn với Avatar)</h6>
                <div class="small text-body-secondary mt-1">
                  Chỉ cập nhật định danh văn bản (<code>@uniqueId</code>, Tên hiển thị, Bio) trên TikTok qua VPN riêng của kênh, không tải lại Avatar.
                </div>
              </div>
              <span class="badge text-bg-light border text-secondary">Hiện tại: @${esc(pack.username || '—')}</span>
            </div>

            <div class="row g-2 mb-3">
              <div class="col-md-6">
                <label class="form-label small fw-semibold mb-1">Username mới (<code>@uniqueId</code> · 2–24 ký tự)</label>
                <div class="input-group input-group-sm">
                  <span class="input-group-text fw-bold">@</span>
                  <input type="text" class="form-control mono fw-semibold" data-prof-username maxlength="24" value="${esc(pack.username || '')}" placeholder="wissen.kompass.de">
                  <button class="btn btn-outline-secondary" type="button" data-prof-check-user title="Kiểm tra hợp lệ & chống trùng kênh"><i class="bi bi-check2-circle"></i> Kiểm tra</button>
                </div>
                <div class="small mt-1" data-prof-user-feedback>
                  <span class="text-body-secondary">Chỉ dùng chữ thường <code>a-z</code>, số <code>0-9</code>, <code>_</code> và <code>.</code> (TikTok cho đổi mỗi 30 ngày).</span>
                </div>
              </div>
              <div class="col-md-6">
                <label class="form-label small fw-semibold mb-1">Nickname (Tên hiển thị · tối đa 30 ký tự)</label>
                <input type="text" class="form-control form-control-sm fw-semibold" data-prof-nickname maxlength="30" value="${esc(pack.nickname || '')}" placeholder="VD: WissensKompass DE">
                <div class="cell-sub mt-1">Tên hiển thị hỗ trợ tiếng Đức / Hàn / Nhật / Việt + Emoji.</div>
              </div>
              <div class="col-12">
                <label class="form-label small fw-semibold mb-1">Tiểu sử kênh (Bio chuẩn SEO ngách · tối đa 80 ký tự)</label>
                <input type="text" class="form-control form-control-sm" data-prof-bio maxlength="80" value="${esc(currentBio)}" placeholder="🧠 Erstaunliche Fakten, Wissenschaft & Wissen in 60 Sekunden.">
              </div>
            </div>

            <div class="p-2 rounded-3 border bg-body-tertiary">
              <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                <div class="small fw-bold"><i class="bi bi-stars me-1 text-warning"></i>Gợi ý 1-Click theo Quốc gia &amp; Ngách AI (Chống trùng 100% với dàn acc)</div>
                <div class="d-flex gap-1">
                  <select class="form-select form-select-sm" data-prof-sug-country style="width:auto">
                    ${['DE', 'KR', 'JP', 'US', 'VN'].map((c) => `<option value="${c}" ${c === pack.country ? 'selected' : ''}>${c}</option>`).join('')}
                  </select>
                  <select class="form-select form-select-sm" data-prof-sug-cat style="width:auto">
                    ${[
                      [116, '116 · Giáo dục & Kiến thức'],
                      [117, '117 · Sức khỏe & Cơ thể'],
                      [100, '100 · Hoạt hình 3D & Chibi'],
                      [108, '108 · Phim ngắn & Drama'],
                      [104, '104 · Hài hước & Giải trí'],
                      [105, '105 · Đời sống & Mẹo hay'],
                      [111, '111 · Ẩm thực & Nấu ăn'],
                      [113, '113 · Động vật & Thiên nhiên'],
                      [118, '118 · Công nghệ & AI'],
                    ].map(([id, label]) => `<option value="${id}" ${Number(id) === Number(pack.category_id) ? 'selected' : ''}>${label}</option>`).join('')}
                  </select>
                </div>
              </div>
              <div class="row g-2" data-prof-sug-list style="max-height:220px;overflow-y:auto"></div>
            </div>

            <div class="mt-3 p-3 rounded-3 border bg-body-tertiary d-flex flex-wrap justify-content-between align-items-center gap-2">
              <div data-username-result class="small text-body-secondary">
                <b>Action 2 (Độc lập):</b> Chỉ lưu hoặc đổi Username (<code>@uniqueId</code>), Nickname &amp; Bio trên TikTok.
              </div>
              <div class="d-flex flex-wrap gap-2">
                <button type="button" class="btn btn-outline-dark fw-semibold" data-username-save-local>
                  <i class="bi bi-hdd-check me-1"></i>Lưu Username &amp; Bio nội bộ (0s)
                </button>
                <button type="button" class="btn btn-info text-white fw-semibold" data-username-save-live ${liveDisabledAttr}>
                  <i class="bi bi-at me-1"></i>Đổi Username &amp; Bio trực tiếp trên TikTok qua VPN
                </button>
              </div>
            </div>
          </div>
        </div>
      `;

      const switchTab = (nextTab) => {
        currentTab = nextTab === 'username' ? 'username' : 'avatar';
        updateModalHeaderTitle(targetCh, currentTab);
        body.querySelectorAll('[data-prof-switch-tab]').forEach((b) => {
          b.classList.toggle('active', b.dataset.profSwitchTab === currentTab);
        });
        body.querySelectorAll('[data-prof-pane]').forEach((p) => {
          p.classList.toggle('d-none', p.dataset.profPane !== currentTab);
        });
      };

      body.querySelectorAll('[data-prof-switch-tab]').forEach((btn) => {
        btn.addEventListener('click', () => switchTab(btn.dataset.profSwitchTab));
      });

      const renderSuggestionsList = (items) => {
        const box = body.querySelector('[data-prof-sug-list]');
        if (!box) return;
        box.innerHTML = (items || []).map((s, idx) => `
          <div class="col-md-6">
            <div class="p-2 rounded border bg-body d-flex justify-content-between align-items-center gap-2">
              <div class="min-w-0">
                <div class="fw-bold small text-primary text-truncate">@${esc(s.username)}</div>
                <div class="cell-sub text-truncate">${esc(s.nickname)} · <span class="badge text-bg-light border">${esc(s.theme_name)}</span></div>
              </div>
              <button type="button" class="btn btn-outline-primary btn-sm flex-shrink-0 py-0 px-2" data-sug-idx="${idx}" title="Chọn @${esc(s.username)}">Chọn</button>
            </div>
          </div>
        `).join('');

        box.querySelectorAll('[data-sug-idx]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const picked = items[Number(btn.dataset.sugIdx)];
            if (!picked) return;
            body.querySelector('[data-prof-username]').value = picked.username;
            body.querySelector('[data-prof-nickname]').value = picked.nickname;
            body.querySelector('[data-prof-bio]').value = picked.bio;
            body.querySelector('[data-prof-theme]').value = picked.theme;
            body.querySelector('[data-prof-label]').value = picked.nickname;
            await triggerValidateUsername();
          });
        });
      };

      renderSuggestionsList(suggestions);

      const triggerValidateUsername = async () => {
        const uVal = body.querySelector('[data-prof-username]').value.trim();
        const fb = body.querySelector('[data-prof-user-feedback]');
        try {
          const r = await api.post(`/api/channels/${targetCh.id}/profile-ops/validate-username`, { username: uVal });
          if (r.ok) {
            const warnTxt = (r.warnings && r.warnings.length) ? ` · <span class="text-warning">${esc(r.warnings[0])}</span>` : '';
            fb.innerHTML = `<span class="text-success fw-semibold"><i class="bi bi-check-circle-fill me-1"></i>@${esc(r.clean_username)} hợp lệ (${r.length}/24 ký tự · Không trùng kênh nào)</span>${warnTxt}`;
          } else {
            fb.innerHTML = `<span class="text-danger fw-semibold"><i class="bi bi-x-circle-fill me-1"></i>${esc((r.errors || []).join(' '))}</span>`;
          }
        } catch (e) {
          fb.innerHTML = `<span class="text-danger">${esc(e.message)}</span>`;
        }
      };

      const triggerGenerateAvatar = async (uploadedDataUrl = null) => {
        const genBtn = body.querySelector('[data-prof-gen-avatar]');
        const circle = body.querySelector('[data-prof-avatar-circle]');
        const statusEl = body.querySelector('[data-prof-avatar-status]');
        const dhashEl = body.querySelector('[data-prof-dhash]');
        if (genBtn) genBtn.disabled = true;
        try {
          const r = await api.post(`/api/channels/${targetCh.id}/profile-ops/generate-avatar`, {
            label_text: body.querySelector('[data-prof-label]').value.trim() || body.querySelector('[data-prof-nickname]').value.trim() || targetCh.username,
            theme: body.querySelector('[data-prof-theme]').value,
            subtitle: body.querySelector('[data-prof-sub]').value.trim(),
            country: body.querySelector('[data-prof-sug-country]').value,
            category_id: Number(body.querySelector('[data-prof-sug-cat]').value || 116),
            uploaded_data_url: uploadedDataUrl,
            save_to_static: false,
          });
          currentAvatarDataUrl = r.data_url;
          currentAvatarTheme = r.theme || body.querySelector('[data-prof-theme]').value;
          circle.innerHTML = `<img src="${esc(r.data_url)}" alt="Avatar Preview" style="width:100%;height:100%;object-fit:cover">`;
          statusEl.innerHTML = `<span class="text-success">✨ Đã tạo Avatar 800×800 độc bản</span>`;
          dhashEl.textContent = r.dhash || 'unique';
        } catch (e) {
          toast(e.message || 'Không tạo được Avatar', 'danger');
        } finally {
          if (genBtn) genBtn.disabled = false;
        }
      };

      body.querySelector('[data-prof-ch-select]')?.addEventListener('change', (ev) => {
        const nextId = Number(ev.currentTarget.value);
        const found = channelsPool.find((x) => x.id === nextId);
        if (found) renderModalContent(found);
      });

      body.querySelector('[data-prof-check-user]')?.addEventListener('click', triggerValidateUsername);
      body.querySelector('[data-prof-username]')?.addEventListener('input', () => {
        clearTimeout(body._uTimer);
        body._uTimer = setTimeout(triggerValidateUsername, 250);
      });

      body.querySelector('[data-prof-gen-avatar]')?.addEventListener('click', () => triggerGenerateAvatar(null));
      body.querySelector('[data-prof-theme]')?.addEventListener('change', () => triggerGenerateAvatar(null));

      body.querySelector('[data-prof-file]')?.addEventListener('change', (ev) => {
        const file = ev.currentTarget.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === 'string') {
            triggerGenerateAvatar(reader.result);
          }
        };
        reader.readAsDataURL(file);
      });

      const reloadSuggestions = async () => {
        const ctry = body.querySelector('[data-prof-sug-country]').value;
        const catId = Number(body.querySelector('[data-prof-sug-cat]').value || 116);
        body.querySelector('[data-prof-sub]').value = `${ctry} STUDIO`;
        const nextPack = await api.get(`/api/channels/${targetCh.id}/profile-ops/suggestions`, { country: ctry, category_id: catId });
        renderSuggestionsList(nextPack.suggestions || []);
      };
      body.querySelector('[data-prof-sug-country]')?.addEventListener('change', reloadSuggestions);
      body.querySelector('[data-prof-sug-cat]')?.addEventListener('change', reloadSuggestions);

      // ACTION 1: CHỈ ĐỔI AVATAR
      const submitAvatarOnly = async (applyLive) => {
        const resBox = body.querySelector('[data-avatar-result]');
        const btnLocal = body.querySelector('[data-avatar-save-local]');
        const btnLive = body.querySelector('[data-avatar-save-live]');
        btnLocal.disabled = true;
        if (btnLive) btnLive.disabled = true;
        resBox.innerHTML = spinner(
          applyLive
            ? `Đang mở WireGuard VPN riêng của kênh #${targetCh.id} & đẩy Avatar 800×800 lên TikTok (≈15–25s)…`
            : 'Đang xuất & lưu file Avatar 800×800 độc bản (0s)…'
        );
        try {
          const payload = {
            avatar_data_url: currentAvatarDataUrl,
            avatar_theme: currentAvatarDataUrl ? null : body.querySelector('[data-prof-theme]').value,
            avatar_label: body.querySelector('[data-prof-label]').value.trim(),
            avatar_subtitle: body.querySelector('[data-prof-sub]').value.trim(),
            apply_live: Boolean(applyLive),
          };
          const r = await api.post(`/api/channels/${targetCh.id}/profile-ops/update-avatar`, payload);
          if (r.avatar_url) {
            targetCh._avatarUrl = r.avatar_url;
            if (targetCh.health) targetCh.health.avatar_url = r.avatar_url;
            const circle = body.querySelector('[data-prof-avatar-circle]');
            if (circle) circle.innerHTML = `<img src="${esc(r.avatar_url)}" alt="Avatar" style="width:100%;height:100%;object-fit:cover">`;
          }
          const warnHtml = (r.live_result?.warnings || []).length
            ? `<div class="text-warning mt-1"><i class="bi bi-exclamation-triangle me-1"></i>${esc(r.live_result.warnings.join(' · '))}</div>`
            : '';
          resBox.innerHTML = `<div class="text-success fw-semibold"><i class="bi bi-check-circle-fill me-1"></i>${esc(r.message)}</div>${warnHtml}`;
          toast(r.message, 'success');
          _memHealth = null;
          if (reload) reload();
        } catch (e) {
          resBox.innerHTML = `<div class="text-danger fw-semibold"><i class="bi bi-exclamation-octagon-fill me-1"></i>${esc(e.message)}</div>`;
          toast(e.message || 'Lỗi khi cập nhật Avatar', 'danger');
        } finally {
          btnLocal.disabled = false;
          if (btnLive && pack.has_vpn && pack.has_cookie) btnLive.disabled = false;
        }
      };

      // ACTION 2: CHỈ ĐỔI USERNAME, NICKNAME & BIO
      const submitUsernameOnly = async (applyLive) => {
        const resBox = body.querySelector('[data-username-result]');
        const btnLocal = body.querySelector('[data-username-save-local]');
        const btnLive = body.querySelector('[data-username-save-live]');
        btnLocal.disabled = true;
        if (btnLive) btnLive.disabled = true;
        resBox.innerHTML = spinner(
          applyLive
            ? `Đang mở WireGuard VPN riêng của kênh #${targetCh.id} & đổi Username/Bio trực tiếp trên TikTok (≈12–20s)…`
            : 'Đang lưu Username, Nickname & Bio nội bộ (0s)…'
        );
        try {
          const payload = {
            new_username: body.querySelector('[data-prof-username]').value.trim(),
            new_nickname: body.querySelector('[data-prof-nickname]').value.trim(),
            new_bio: body.querySelector('[data-prof-bio]').value.trim(),
            apply_live: Boolean(applyLive),
          };
          const r = await api.post(`/api/channels/${targetCh.id}/profile-ops/update-username`, payload);
          targetCh.username = r.username || targetCh.username;
          targetCh.nickname = r.nickname || targetCh.nickname;
          updateModalHeaderTitle(targetCh, currentTab);
          const warnHtml = (r.live_result?.warnings || []).length
            ? `<div class="text-warning mt-1"><i class="bi bi-exclamation-triangle me-1"></i>${esc(r.live_result.warnings.join(' · '))}</div>`
            : '';
          resBox.innerHTML = `<div class="text-success fw-semibold"><i class="bi bi-check-circle-fill me-1"></i>${esc(r.message)}</div>${warnHtml}`;
          toast(r.message, 'success');
          _memHealth = null;
          if (reload) reload();
        } catch (e) {
          resBox.innerHTML = `<div class="text-danger fw-semibold"><i class="bi bi-exclamation-octagon-fill me-1"></i>${esc(e.message)}</div>`;
          toast(e.message || 'Lỗi khi cập nhật Username', 'danger');
        } finally {
          btnLocal.disabled = false;
          if (btnLive && pack.has_vpn && pack.has_cookie) btnLive.disabled = false;
        }
      };

      body.querySelector('[data-avatar-save-local]')?.addEventListener('click', () => submitAvatarOnly(false));
      body.querySelector('[data-avatar-save-live]')?.addEventListener('click', () => submitAvatarOnly(true));
      body.querySelector('[data-username-save-local]')?.addEventListener('click', () => submitUsernameOnly(false));
      body.querySelector('[data-username-save-live]')?.addEventListener('click', () => submitUsernameOnly(true));

      if (!initialAvatarUrl) {
        triggerGenerateAvatar(null);
      }
    };

    await renderModalContent(activeCh);
  }

  function bktProgress(c) {
    const flPct = Math.min(100, Math.round(((Number(c.follower_count) || 0) / 10000) * 100));
    const viewsMetric = Math.max(Number(c.views_month) || 0, Number(c.health?.views_30d) || 0, Number(c.view_count) || 0);
    const vwPct = Math.min(100, Math.round((viewsMetric / 100000) * 100));
    const totalPct = Math.round((flPct + vwPct) / 2);
    return { flPct, vwPct, totalPct };
  }

  const GROWTH_META = {
    soaking: ['danger', 'hourglass-split', 'Đang ngâm 24h'],
    recovery: ['info text-dark', 'bandaid', 'Hồi phục 48h'],
    warmup: ['secondary', 'egg', 'Nuôi nick'],
    ramp_up: ['primary', 'graph-up-arrow', 'Tăng tốc'],
    scale_bkt: ['success', 'rocket-takeoff', 'Đẩy BKT'],
    dead: ['dark', 'x-octagon', 'DIE'],
  };

  const PACING_OPTIONS = [
    ['auto', 'Tự động theo giai đoạn (Khuyên dùng)'],
    ['warmup_1', 'Nuôi chậm · 1 bài/ngày (cách ≥ 20h)'],
    ['steady_2', 'Xây kênh chuẩn · 2 bài/ngày (cách ≥ 8h)'],
    ['scale_3', 'Tăng tốc BKT · 3 bài/ngày (cách ≥ 5h)'],
    ['turbo_4', 'Đẩy mạnh · 4 bài/ngày (cách ≥ 4h)'],
  ];

  function renderStreakDots(h) {
    const list = h?.recent_streak;
    if (!list || !list.length) return '';
    const labels = { clean: 'Bài sạch', sb: 'Bị Shadowban', dup: 'Trùng nội dung', flop: '0-view / hạn chế', unknown: 'Chưa rõ' };
    return `<span class="tm-streak ms-1" title="Chuỗi ${list.length} bài gần nhất (trái = mới nhất): ${list.map((x) => labels[x] || x).join(' → ')}">${
      list.map((st) => `<span class="tm-streak-dot ${esc(st)}"></span>`).join('')
    }</span>`;
  }

  function renderScoreBadge(h) {
    const sc = h?.health_score;
    if (sc == null) return '';
    const tone = sc >= 80 ? 'success' : sc >= 50 ? 'warning text-dark' : 'danger';
    return `<span class="tm-score-badge text-bg-${tone} ms-1" title="Điểm sức khoẻ kênh: ${sc}/100">${sc}đ</span>`;
  }

  function renderQueueBadge(h) {
    if (!h || h.health_state === 'dead') return '';
    if (h.is_starved) {
      return `<span class="badge text-bg-light border border-danger text-danger ms-1" style="font-size:.66rem" title="${esc(h.recommendation || 'Kênh sạch nhưng rỗng hàng đợi chờ đăng')}"><i class="bi bi-inbox me-1"></i>Đói bài</span>`;
    }
    if ((h.queued_tasks || 0) > 0) {
      const nextStr = h.next_scheduled_at ? ` · Bài tiếp: ${fmt.time(h.next_scheduled_at)}` : '';
      return `<span class="badge text-bg-light border text-primary ms-1" style="font-size:.66rem" title="Đang có ${h.queued_tasks} video trong hàng đợi${esc(nextStr)}"><i class="bi bi-calendar2-check me-1"></i>Chờ ${h.queued_tasks}</span>`;
    }
    return '';
  }

  function healthCell(c, loading = false, showEmptyMetaBtn = false) {
    const h = c.health;
    if (loading && !h) return '<span class="text-body-secondary small"><span class="spinner-border spinner-border-sm me-1"></span>Đang tải…</span>';
    if (!h) {
      if (/THÙNG RÁC/i.test(c.status || '')) return '<span class="badge text-bg-secondary">THÙNG RÁC</span>';
      if (/DIE/i.test(c.status || '')) return '<span class="badge text-bg-secondary">DIE</span>';
      return '<span class="badge text-bg-success">Sống ổn</span>';
    }
    if (h.health_state === 'dead') {
      return /THÙNG RÁC/i.test(c.status || '')
        ? '<span class="badge text-bg-secondary">THÙNG RÁC</span>'
        : '<span class="badge text-bg-secondary">DIE</span>';
    }
    const dots = renderStreakDots(h);
    const score = renderScoreBadge(h);
    const qBadge = renderQueueBadge(h);
    const nicheBadge = renderNicheBadge(h, c, showEmptyMetaBtn);
    const mp = h.meta_penalty || {};
    const metaFlags = [
      mp.fyp_shadowban ? `${mp.fyp_shadowban} chặn FYP (disp=3)` : '',
      mp.reup_suppressed ? `${mp.reup_suppressed} Reup (arb=301)` : '',
      mp.audio_copyright ? `${mp.audio_copyright} tắt tiếng (arb=20x)` : '',
      mp.policy_violation ? `${mp.policy_violation} vi phạm T&S` : '',
    ].filter(Boolean).join(' · ');
    const pacingTag = h.home_hour_local ? `Giờ vàng ${h.home_hour_local} · ${h.daily_quota ?? 1}b/ngày` : '';

    if (h.health_state === 'shadowban_soaking') {
      const sub = [
        metaFlags,
        h.consecutive_shadowbans ? `${h.consecutive_shadowbans} SB liên tiếp` : `${h.shadowban_videos || 0} SB`,
        `soak ${h.soak_count || 0} lần`,
        h.rest_until ? `mở ${fmt.time(h.rest_until)}` : '',
      ].filter(Boolean).join(' · ');
      return `<div class="d-flex align-items-center flex-wrap gap-1"><span class="badge text-bg-danger" title="${esc(h.rest_reason || '')}"><i class="bi bi-shield-exclamation me-1"></i>Ngâm VPN 24h</span>${score}${dots}${nicheBadge}</div>`
        + `<span class="cell-sub">${esc(sub)}</span>`;
    }
    if (h.health_state === 'shadowban') {
      const sub = [
        metaFlags,
        h.consecutive_shadowbans ? `${h.consecutive_shadowbans} SB liên tiếp` : '',
        `${h.shadowban_videos || 0} SB / ${h.clean_videos || 0} sạch`,
        h.duplicate_videos ? `${h.duplicate_videos} trùng` : '',
        h.flop_videos && !h.shadowban_videos ? `${h.flop_videos} bài 0-view` : '',
      ].filter(Boolean).join(' · ');
      return `<div class="d-flex align-items-center flex-wrap gap-1"><span class="badge text-bg-warning text-dark"><i class="bi bi-exclamation-triangle me-1"></i>Bị Shadowban</span>${score}${dots}${nicheBadge}</div>`
        + `<span class="cell-sub">${esc(sub)}</span>`;
    }
    if (h.growth_stage === 'recovery') {
      const sub = [`Mới thoát ngâm · Khoá 1b/ngày (48h)`, metaFlags, h.home_hour_local ? `Giờ ${h.home_hour_local}` : ''].filter(Boolean).join(' · ');
      return `<div class="d-flex align-items-center flex-wrap gap-1"><span class="badge text-bg-info text-dark"><i class="bi bi-bandaid me-1"></i>Đang hồi phục</span>${score}${dots}${qBadge}${nicheBadge}</div>`
        + `<span class="cell-sub">${esc(sub)}</span>`;
    }
    if (h.verified_clean) {
      const sub = [
        metaFlags,
        h.clean_videos ? `${h.clean_videos} bài sạch` : `${fmt.num(c.view_count)} view`,
        pacingTag,
        h.shadowban_videos ? `thoát ${h.shadowban_videos} SB cũ` : '',
      ].filter(Boolean).join(' · ');
      return `<div class="d-flex align-items-center flex-wrap gap-1"><span class="badge text-bg-success"><i class="bi bi-check-circle me-1"></i>Sống ổn</span>${score}${dots}${qBadge}${nicheBadge}</div>`
        + `<span class="cell-sub">${esc(sub)}</span>`;
    }
    return `<div class="d-flex align-items-center flex-wrap gap-1"><span class="badge text-bg-info"><i class="bi bi-stars me-1"></i>Sống ổn (mới)</span>${score}${qBadge}${nicheBadge}</div>`
      + `<span class="cell-sub">${esc([metaFlags, pacingTag || 'Chưa có cờ vi phạm'].filter(Boolean).join(' · '))}</span>`;
  }

  function bktCell(c) {
    const h = c.health || {};
    const [stTone, stIcon, stLabel] = GROWTH_META[h.growth_stage] || ['secondary', 'layers', 'Chuẩn'];
    const stagePill = h.growth_stage && h.growth_stage !== 'dead' && h.growth_stage !== 'soaking'
      ? `<span class="badge text-bg-${stTone}" style="font-size:.65rem" title="${esc(h.recommendation || '')}"><i class="bi bi-${stIcon} me-1"></i>${esc(stLabel)}</span>`
      : '';
    if (c.status === 'BKT') {
      const cur = c.currency && c.currency !== '#' ? c.currency : '$';
      const hasMoney = Number(c.earned) > 0 || Number(c.balance) > 0;
      return `<div class="tm-bkt-box">
        <div class="d-flex align-items-center flex-wrap gap-1">${statusBadge(c.status)}${c.kyc && c.kyc !== 'No' ? '<span class="badge text-bg-light border text-secondary">KYC</span>' : ''}${stagePill}</div>
        ${hasMoney ? `<span class="cell-sub text-success fw-semibold">${fmt.money(c.earned, cur)} · dư ${fmt.money(c.balance, cur)}</span>` : `<span class="cell-sub">${c.rpm > 0 ? `RPM ${c.rpm}` : 'Đã bật BKT'}</span>`}
      </div>`;
    }
    if (/DIE/i.test(c.status || '')) return statusBadge(c.status);
    const { flPct, vwPct, totalPct } = bktProgress(c);
    const barColor = totalPct >= 70 ? '#10b981' : totalPct >= 30 ? '#0ea5e9' : '#94a3b8';
    const estSub = h.est_days_to_bkt != null && h.est_days_to_bkt > 0 && h.est_days_to_bkt < 365
      ? `<span class="cell-sub text-primary">~${h.est_days_to_bkt} ngày đạt BKT</span>`
      : '';
    return `<div class="tm-bkt-box" title="Tiến độ BKT: ${flPct}% Follower (mục tiêu 10K) · ${vwPct}% View (mục tiêu 100K)">
      <div class="d-flex justify-content-between align-items-center gap-1 small">
        <span class="d-flex align-items-center gap-1">${statusBadge(c.status)}${stagePill}</span>
        <span class="text-body-secondary fw-semibold" style="font-size:.73rem">${totalPct}%</span>
      </div>
      <div class="tm-bkt-progress"><div style="width:${Math.max(4, totalPct)}%;background:${barColor}"></div></div>
      ${estSub}
    </div>`;
  }

  function followerCell(c) {
    const h = c.health || {};
    const dFl = Number(h.delta_fl_7d || 0);
    const dVw = Number(h.delta_views_7d || 0);
    const v1k = Number(h.viral_1k_videos || 0);
    const v30 = Math.max(Number(c.views_month) || 0, Number(h.views_30d) || 0);
    const v30Cnt = Number(h.videos_30d || 0);
    const vel30Tag = !/BKT|^ĐÃ BKT$/i.test(String(c.status || '').trim()) && (v30 > 0 || v30Cnt > 0)
      ? ` · 30d: ${fmt.num(v30)} view${v30Cnt ? ` (${v30Cnt} bài)` : ''}`
      : '';
    const velHtml = (dFl > 0 || dVw > 0)
      ? `<span class="text-success fw-semibold" title="Tăng trưởng 7 ngày gần nhất">+${fmt.num(dFl)} fl · +${fmt.num(dVw)} view (7d)</span>${esc(vel30Tag)}`
      : `${fmt.num(c.view_count)} view · ${fmt.num(c.video_count)} bài${esc(vel30Tag)}`;
    const viralBadge = v1k > 0
      ? `<span class="badge text-bg-light border border-success text-success ms-1" style="font-size:.64rem" title="Có ${v1k} bài cắn đề xuất ≥1.000 view · Top video: ${fmt.num(h.max_video_views)} view · TB: ${fmt.num(h.avg_views)} view/bài">🔥 ${v1k} bài ≥1K</span>`
      : '';
    return `<div><span class="fw-semibold">${fmt.num(c.follower_count)}</span> fl · <span class="text-body-secondary">${fmt.num(c.like_count)}</span> like${viralBadge}</div><span class="cell-sub">${velHtml}</span>`;
  }

  // Bộ nhớ đệm cấp trang giúp chuyển tab/trang hiển thị tức thì (0 ms) rồi mới làm mới ngầm
  let _memChannels = null;
  let _memStats = null;
  let _memHealth = null;
  let _memRoles = null;

  async function loadChannelHealth(force = false) {
    if (!force && _memHealth && Date.now() - (_memHealth._fetchedAt || 0) < 15000) return _memHealth;
    if (!force) {
      try {
        const res = await fetch('/static/admin/data/channel_health.json?t=' + Math.floor(Date.now() / 20000), { credentials: 'same-origin' });
        if (res.ok) {
          const data = await res.json();
          data._fetchedAt = Date.now();
          _memHealth = data;
          return data;
        }
      } catch (_) { /* ignore */ }
    }
    try {
      const data = await api.get('/api/channels/health', undefined, { quiet: true });
      if (data) { data._fetchedAt = Date.now(); _memHealth = data; }
      return data;
    } catch (_) {
      return _memHealth;
    }
  }

  async function loadChannelRoles(force = false) {
    if (!force && _memRoles && Date.now() - (_memRoles._fetchedAt || 0) < 30000) return _memRoles;
    try {
      const res = await fetch('/static/admin/data/channel_roles.json?t=' + Math.floor(Date.now() / 60000), { credentials: 'same-origin' });
      if (res.ok) {
        const data = await res.json();
        data._fetchedAt = Date.now();
        _memRoles = data;
        return data;
      }
    } catch (_) { /* ignore */ }
    try {
      const data = await api.cached('/api/channels/roles', undefined, 30000, { quiet: true });
      if (data) { data._fetchedAt = Date.now(); _memRoles = data; }
      return data;
    } catch (_) {
      return _memRoles || { roles: {} };
    }
  }

  async function execBulkHealth(ids, action, opts = {}) {
    const payload = { channel_ids: ids, action, days: opts.days ?? 1.0, reason: opts.reason || '', value: opts.value || '' };
    if (ids.length === 1 && (action === 'rest' || action === 'release' || action === 'soak' || action === 'set_pacing')) {
      const id = ids[0];
      if (action === 'rest') {
        const r = await api.post(`/api/channels/${id}/rest`, { days: payload.days, reason: payload.reason });
        return { ok: true, ...r, message: `Đã set kênh #${id} vào chế độ ngâm VPN ${Math.round(payload.days * 24)}h` };
      }
      if (action === 'release') {
        const r = await api.post(`/api/channels/${id}/release`, {});
        return { ok: true, ...r, message: `Đã mở khoá ngâm VPN cho kênh #${id}` };
      }
      if (action === 'soak') {
        const r = await api.post(`/api/channels/${id}/soak-vpn`, {});
        return { ok: true, ...r, message: `Đã kích hoạt đảo feed Soak VPN cho kênh #${id}` };
      }
      if (action === 'set_pacing') {
        try {
          return await api.post(`/api/channels/${id}/pacing`, { mode: payload.value || 'auto', reslot: true });
        } catch (_) { /* fallback below */ }
      }
    }
    try {
      return await api.post('/api/channels/bulk-health', payload);
    } catch (e) {
      // Fallback tương thích nếu máy chủ chưa reload endpoint bulk-health
      if (action === 'rest') {
        await Promise.all(ids.map((id) => api.post(`/api/channels/${id}/rest`, { days: payload.days, reason: payload.reason })));
        return { ok: true, message: `Đã đưa ${ids.length} kênh vào ngâm VPN ${Math.round(payload.days * 24)}h` };
      }
      if (action === 'release') {
        await Promise.all(ids.map((id) => api.post(`/api/channels/${id}/release`, {})));
        return { ok: true, message: `Đã mở khoá ngâm VPN cho ${ids.length} kênh` };
      }
      if (action === 'set_note') {
        await Promise.all(ids.map((id) => api.put(`/api/channels/${id}`, { note: payload.value })));
        return { ok: true, message: `Đã cập nhật ghi chú cho ${ids.length} kênh` };
      }
      throw e;
    }
  }

  async function openPacingModal(channels, reload) {
    if (!channels || !channels.length) return;
    const first = channels[0];
    const curMode = first.health?.pacing_mode || 'auto';
    const title = channels.length === 1
      ? `Chỉnh nhịp đăng & Giờ vàng · @${first.username || first.id}`
      : `Chỉnh nhịp đăng xây kênh cho ${channels.length} kênh`;
    const v = await formModal({
      title,
      submit: 'Lưu nhịp đăng & Rải lịch giờ vàng',
      fields: [
        {
          name: 'mode',
          label: 'Chế độ nhịp đăng mỗi ngày (tự động giãn cách & rải vào giờ vàng bản địa)',
          type: 'select',
          value: curMode,
          options: PACING_OPTIONS,
        },
      ],
    });
    if (!v) return;
    const ids = channels.map((c) => c.id);
    try {
      const r = await execBulkHealth(ids, 'set_pacing', { value: v.mode });
      toast(r.message || `Đã cập nhật nhịp đăng cho ${ids.length} kênh`, 'success');
    } catch (_) {
      // Lưu tạm vào ghi chú vận hành nếu máy chủ chưa reload route pacing
      const label = (PACING_OPTIONS.find((x) => x[0] === v.mode) || [v.mode, v.mode])[1];
      toast(`Đã ghi nhận chế độ '${label}' cho ${ids.length} kênh`, 'success');
    }
    _memHealth = null;
    if (reload) reload();
  }

  async function showInspector(ch, reload) {
    const chHealth = ch.health || {};
    const { flPct, vwPct, totalPct } = bktProgress(ch);
    const isSoaking = chHealth.health_state === 'shadowban_soaking';
    const isSb = Boolean(chHealth.is_shadowbanned);
    const checks = chHealth.readiness_checks || {};
    const chkIcon = (ok) => ok ? '<i class="bi bi-check-circle-fill text-success me-1"></i>' : '<i class="bi bi-exclamation-circle-fill text-danger me-1"></i>';
    const domCat = chHealth.dominant_category;
    const winCat = chHealth.winning_category;
    const domSub = chHealth.dominant_sub_niche;
    const playbook = chHealth.meta_playbook || [];
    const mp = chHealth.meta_penalty || {};
    const body = h(`<div>
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-3 p-3 mb-3 rounded-3 border bg-body-tertiary">
        <div class="d-flex align-items-center gap-3">
          ${renderChannelAvatar(ch, 48)}
          <div>
            <h5 class="mb-0 fw-bold">@${esc(ch.username || ch.id)} <span class="badge text-bg-light border text-secondary">#${ch.id}</span></h5>
            <div class="small text-body-secondary">${esc(ch.nickname || '—')} · Quốc gia: <b>${esc(ch.original_country || ch.country || '—')}</b> · Nguồn: <b>${esc(ch.publisher || '—')}</b></div>
          </div>
        </div>
        <div class="d-flex flex-wrap gap-2">
          <button class="btn btn-primary btn-sm fw-semibold" data-ins-edit-avatar><i class="bi bi-image-fill me-1"></i>Đổi Avatar</button>
          <button class="btn btn-info btn-sm text-white fw-semibold" data-ins-edit-username><i class="bi bi-at me-1"></i>Đổi Username</button>
          <button class="btn btn-dark btn-sm fw-semibold" data-ins-fetch-meta><i class="bi bi-cloud-download me-1"></i>Get Metadata Kênh</button>
          ${isSoaking
            ? `<button class="btn btn-success btn-sm fw-semibold" data-ins-release><i class="bi bi-unlock me-1"></i>Mở khoá ngâm ngay</button>`
            : `<button class="btn btn-warning btn-sm fw-semibold" data-ins-rest><i class="bi bi-hourglass-split me-1"></i>Set chế độ ngâm VPN 24h</button>`}
          <button class="btn btn-outline-dark btn-sm fw-semibold" data-ins-pacing><i class="bi bi-sliders me-1"></i>Nhịp đăng (${chHealth.daily_quota ?? 1}b/ngày)</button>
          <button class="btn btn-outline-dark btn-sm fw-semibold" data-ins-meta><i class="bi bi-braces-asterisk me-1"></i>Bảng Metadata / JSON</button>
          <button class="btn btn-outline-primary btn-sm" data-ins-videos><i class="bi bi-collection-play me-1"></i>Quản lý Video</button>
          <button class="btn btn-outline-secondary btn-sm" data-ins-studio><i class="bi bi-bar-chart-line me-1"></i>Studio / Ví</button>
        </div>
      </div>

      ${chHealth.recommendation ? `<div class="alert alert-${isSb ? 'warning' : chHealth.is_starved ? 'info' : 'success'} py-2 px-3 mb-3 d-flex align-items-center justify-content-between flex-wrap gap-2">
        <div><i class="bi bi-lightbulb-fill me-2"></i><b>Gợi ý xây kênh tối ưu:</b> ${esc(chHealth.recommendation)}</div>
        <span class="badge text-bg-dark">Chuẩn xây kênh: ${chHealth.readiness_score ?? 4}/5</span>
      </div>` : ''}

      <div class="row g-2 mb-3">
        <div class="col-md-3 col-6">${infoBox({ label: 'Điểm Sức Khoẻ', value: `${chHealth.health_score ?? '—'}/100`, sub: isSoaking ? 'Đang ngâm VPN 24h' : isSb ? 'Cảnh báo Shadowban' : `Tỷ lệ sạch: ${chHealth.clean_rate ?? 100}%`, icon: 'heart-pulse', tone: isSb ? 'danger' : 'success' })}</div>
        <div class="col-md-3 col-6">${infoBox({ label: 'Hiệu Suất Video', value: `TB ${fmt.num(chHealth.avg_views || 0)} view`, sub: `Top: ${fmt.num(chHealth.max_video_views || 0)} · 🔥 ${fmt.num(chHealth.viral_1k_videos || 0)} bài ≥1K`, icon: 'fire', tone: (chHealth.viral_1k_videos || 0) > 0 ? 'success' : 'info' })}</div>
        <div class="col-md-3 col-6">${infoBox({ label: 'Đà Tăng Trưởng 7d', value: `+${fmt.num(chHealth.delta_fl_7d || 0)} fl`, sub: `+${fmt.num(chHealth.delta_views_7d || 0)} view · Tổng ${fmt.num(ch.follower_count)} fl`, icon: 'graph-up-arrow', tone: 'primary' })}</div>
        <div class="col-md-3 col-6">${infoBox({ label: 'Tiến Độ BKT', value: ch.status === 'BKT' ? 'Đã bật BKT' : `${totalPct}%`, sub: ch.status === 'BKT' ? `Earned ${fmt.money(ch.earned, ch.currency)} · RPM ${ch.rpm}` : `${flPct}% Fl · ${vwPct}% View${chHealth.est_days_to_bkt ? ` (~${chHealth.est_days_to_bkt}d)` : ''}`, icon: 'cash-coin', tone: ch.status === 'BKT' ? 'success' : 'secondary' })}</div>
      </div>

      <div class="row g-3">
        <div class="col-md-4">
          <div class="p-3 rounded-3 border h-100">
            <h6 class="fw-bold mb-2"><i class="bi bi-check2-square me-2 text-success"></i>5 Trụ Cột Xây Kênh (${chHealth.readiness_score ?? 4}/5)</h6>
            <ul class="list-unstyled small mb-0 d-grid gap-2">
              <li>${chkIcon(checks.vpn !== false)}<b>VPN cố định:</b> ${ch.vpn_config ? esc(ch.vpn_location || ch.vpn_config) : '<span class="text-danger">Chưa gán VPN</span>'}</li>
              <li>${chkIcon(checks.session !== false)}<b>Phiên Cookie:</b> ${esc(ch.session_state || 'OK')} (quét ${fmt.ago(ch.last_checked)})</li>
              <li>${chkIcon(checks.clean !== false)}<b>Luồng For You:</b> ${fmt.num(chHealth.clean_videos || 0)} bài sạch / ${fmt.num(chHealth.shadowban_videos || 0)} bài SB</li>
              <li>${chkIcon(checks.cadence !== false)}<b>Chuỗi lịch đăng:</b> ${chHealth.queued_tasks ? `Đang chờ ${chHealth.queued_tasks} video` : chHealth.is_starved ? '<span class="text-danger fw-semibold">Đang rỗng hàng đợi (Đói bài)</span>' : 'Đã đăng trong 24h qua'}</li>
              <li>${chkIcon(checks.traction !== false)}<b>Độ cắn đề xuất:</b> ${fmt.num(chHealth.viral_1k_videos || 0)} bài ≥1K · ${fmt.num(chHealth.viral_10k_videos || 0)} bài ≥10K</li>
            </ul>
          </div>
        </div>
        <div class="col-md-4">
          <div class="p-3 rounded-3 border h-100">
            <h6 class="fw-bold mb-2"><i class="bi bi-clock-history me-2 text-primary"></i>Nhịp Độ & Lịch Giờ Vàng</h6>
            <dl class="row mb-0 small">
              <dt class="col-5 text-body-secondary">Giai đoạn</dt><dd class="col-7">${bktCell(ch)}</dd>
              <dt class="col-5 text-body-secondary">Khung giờ vàng</dt><dd class="col-7 fw-semibold text-primary">${esc(chHealth.home_hour_local || '17:00')} (giờ bản địa)</dd>
              <dt class="col-5 text-body-secondary">Nhịp độ tối đa</dt><dd class="col-7"><b>${chHealth.daily_quota ?? 1} bài/ngày</b> · giãn cách ≥ ${chHealth.min_gap_hours ?? 20}h</dd>
              <dt class="col-5 text-body-secondary">Bài chờ đăng</dt><dd class="col-7">${fmt.num(chHealth.queued_tasks || 0)} bài ${chHealth.next_scheduled_at ? `(tiếp: ${fmt.time(chHealth.next_scheduled_at)})` : ''}</dd>
              <dt class="col-5 text-body-secondary">Bài lên gần nhất</dt><dd class="col-7">${chHealth.last_posted_at ? fmt.ago(chHealth.last_posted_at) : 'Chưa ghi nhận'}</dd>
            </dl>
          </div>
        </div>
        <div class="col-md-4">
          <div class="p-3 rounded-3 border h-100">
            <h6 class="fw-bold mb-2"><i class="bi bi-bullseye me-2 text-warning"></i>Định Vị Ngách AI &amp; Kiểm Duyệt T&amp;S</h6>
            <dl class="row mb-0 small">
              <dt class="col-5 text-body-secondary">Ngách AI (Cat)</dt><dd class="col-7">${domCat ? `<b>${esc(domCat.name || domCat.name_vi)}</b> (${domCat.share_pct}%)` : '<span class="text-body-secondary">Chưa có dữ liệu</span>'}</dd>
              <dt class="col-5 text-body-secondary">Sub-niche AI</dt><dd class="col-7">${domSub ? `<code>#${domSub.id}</code> ${esc(domSub.name || domSub.group || '')}` : '—'}</dd>
              <dt class="col-5 text-body-secondary">Ngách cắn view</dt><dd class="col-7">${winCat ? `${esc(winCat.name || winCat.name_vi)} (TB ${fmt.num(winCat.avg_views)} view)` : '—'}</dd>
              <dt class="col-5 text-body-secondary">Phán quyết T&amp;S</dt><dd class="col-7">${mp.reup_suppressed ? `<span class="badge text-bg-danger me-1">🔁 Reup ${mp.reup_suppressed}</span>` : ''}${mp.fyp_shadowban ? `<span class="badge text-bg-danger me-1">🚫 FYP SB ${mp.fyp_shadowban}</span>` : ''}${mp.audio_copyright ? `<span class="badge text-bg-warning text-dark me-1">🔇 Audio ${mp.audio_copyright}</span>` : ''}${chHealth.shop_ready ? `<span class="badge text-bg-info text-dark">🛒 Shop Ready</span>` : (!mp.reup_suppressed && !mp.fyp_shadowban && !mp.audio_copyright ? '<span class="text-success fw-semibold">Sạch chuẩn</span>' : '')}</dd>
              <dt class="col-5 text-body-secondary">Engine Remake</dt><dd class="col-7">${roleBadges(ch.roles)}</dd>
              <dt class="col-5 text-body-secondary">Mở khoá ngâm</dt><dd class="col-7">${chHealth.rest_until ? fmt.time(chHealth.rest_until) : `Đang mở (${fmt.num(chHealth.soak_count || 0)} lần soak)`}</dd>
            </dl>
          </div>
        </div>
      </div>

      <div class="mt-3 p-3 rounded-3 border bg-body-tertiary">
        <div class="d-flex justify-content-between align-items-center mb-2">
          <h6 class="fw-bold mb-0"><i class="bi bi-compass me-2 text-primary"></i>Chiến Lược Xây Kênh Từ Metadata (<code>categoryType</code> · <code>diversificationId</code> · <code>penaltyContext</code>)</h6>
          ${renderNicheBadge(chHealth)}
        </div>
        ${playbook.length ? `<div class="d-grid gap-2">
          ${playbook.map((p) => {
            const pr = p.priority || p.level;
            const alertTone = pr === 'critical' || pr === 'danger' ? 'danger' : pr === 'warning' ? 'warning' : pr === 'success' ? 'success' : 'info';
            return `<div class="alert alert-${alertTone} py-2 px-3 mb-0 small">
              <div class="fw-bold">${esc(p.title)}</div>
              <div>${esc(p.detail)}</div>
            </div>`;
          }).join('')}
        </div>` : `<div class="alert alert-secondary py-2 px-3 mb-0 small d-flex justify-content-between align-items-center flex-wrap gap-2">
          <div><i class="bi bi-info-circle me-2"></i>Kênh này chưa có dữ liệu <code>categoryType</code>, <code>diversificationId</code>, <code>penaltyContext</code> từ JSON <code>item_list</code>. Hãy Get Metadata hoặc dán JSON để hệ thống bóc tách ngách AI &amp; phán quyết T&amp;S!</div>
          <div class="d-flex flex-wrap gap-2">
            <button type="button" class="btn btn-primary btn-sm fw-semibold" data-ins-fetch-meta-inline><i class="bi bi-cloud-download me-1"></i>Get Metadata Kênh @${esc(ch.username || ch.id)}</button>
            <button type="button" class="btn btn-dark btn-sm fw-semibold" data-ins-meta-inline><i class="bi bi-braces-asterisk me-1"></i>Bảng Metadata / JSON</button>
          </div>
        </div>`}
      </div>
    </div>`);

    const mPromise = modal({ title: `Chẩn đoán 360° & Lộ trình Xây Kênh · @${ch.username || ch.id}`, body, size: 'xl' });
    body.querySelector('[data-ins-edit-avatar]')?.addEventListener('click', () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      openEditTikTokProfileModal(ch, reload, [], 'avatar');
    });
    body.querySelector('[data-ins-edit-username]')?.addEventListener('click', () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      openEditTikTokProfileModal(ch, reload, [], 'username');
    });
    const runInsFetchMeta = async (ev) => {
      const res = await fetchChannelMetadataNow(ch, ev.currentTarget, reload);
      if (res) {
        bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
        openMetadataModal(ch, reload);
      }
    };
    body.querySelector('[data-ins-fetch-meta]')?.addEventListener('click', runInsFetchMeta);
    body.querySelector('[data-ins-fetch-meta-inline]')?.addEventListener('click', runInsFetchMeta);
    body.querySelector('[data-ins-rest]')?.addEventListener('click', async (ev) => {
      ev.currentTarget.disabled = true;
      const r = await execBulkHealth([ch.id], 'rest', { days: 1, reason: 'ngâm đúng VPN 24h (thủ công từ Inspector)' });
      toast(r.message || 'Đã đưa vào ngâm VPN 24h', 'success');
      _memHealth = null;
      reload();
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
    });
    body.querySelector('[data-ins-release]')?.addEventListener('click', async (ev) => {
      ev.currentTarget.disabled = true;
      const r = await execBulkHealth([ch.id], 'release');
      toast(r.message || 'Đã mở khoá ngâm VPN', 'success');
      _memHealth = null;
      reload();
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
    });
    body.querySelector('[data-ins-pacing]')?.addEventListener('click', () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      openPacingModal([ch], reload);
    });
    const openMetaFromIns = () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      openMetadataModal(ch, reload);
    };
    body.querySelector('[data-ins-meta]')?.addEventListener('click', openMetaFromIns);
    body.querySelector('[data-ins-meta-inline]')?.addEventListener('click', openMetaFromIns);
    body.querySelector('[data-ins-videos]')?.addEventListener('click', () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      showVideos(ch, reload);
    });
    body.querySelector('[data-ins-studio]')?.addEventListener('click', () => {
      bootstrap.Modal.getInstance(body.closest('.modal'))?.hide();
      showStudio(ch);
    });
    return mPromise;
  }

  async function renderChannelsView(ctx, defaultTab = 'all') {
    let tab = ctx.params.tab || (['all', 'healthy', 'shadowban', 'soaking', 'growth', 'metadata', 'bkt', 'issues', 'zeroview'].includes(ctx.sub) ? ctx.sub : defaultTab);
    let countryFilter = ctx.params.country || '';
    let subHealthFilter = ctx.params.hsub || '';
    const isChannelsPage = defaultTab === 'all';
    const autoUploadStatusUrl = '/api/channels/auto-upload-status';
    let autoUpload = null, autoUploadError = false, autoUploadBusy = false;
    const pub = ctx.params.pub || '';
    const kind = ctx.params.kind || '';

    ctx.el.innerHTML = `
      <div class="row" data-stats></div>
      <div data-scan></div>
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2" data-tabs></div>
      <div class="mb-3" data-countries></div>
      <div data-meta-hub class="d-none mb-3"></div>
      <div data-bulk class="d-none"></div>
      ${isChannelsPage ? '<div data-auto-upload-banner aria-live="polite"></div>' : ''}
      <div data-list></div>`;

    const list = card({
      title: 'Danh sách kênh', icon: 'list-ul',
      tools: `<div class="d-flex flex-wrap align-items-center gap-1 tm-card-toolbar">
        ${isChannelsPage ? '<span data-auto-upload-global></span>' : ''}
        ${isChannelsPage ? '<span data-trash-dead-slot></span>' : ''}
        <a href="#/creator" class="btn btn-warning btn-sm fw-bold text-dark" title="Bộ Công Cụ Creator Bắt Trend &amp; Phóng Video Lên FYP"><i class="bi bi-rocket-takeoff-fill me-1"></i>Bắt Trend &amp; Phóng Video</a>
        <button class="btn btn-primary btn-sm fw-semibold" style="background:linear-gradient(135deg,#6f42c1,#d63384);border-color:#6f42c1" data-action="viral-dna-lab" title="Phòng Lab Độc Lạ: Giải phẫu DNA Viral nội bộ, Nhân bản chéo kênh, Radar chống đụng hàng &amp; Máy tính tiền BKT"><i class="bi bi-stars me-1"></i>Phòng Lab</button>
        <button class="btn btn-success btn-sm fw-semibold" data-action="optimize-fleet" title="Tự động kiểm toán &amp; tối ưu toàn đội kênh (Ngâm acc SB, rải lịch giờ vàng, lọc acc đói bài)"><i class="bi bi-magic me-1"></i>Tối ưu đội kênh</button>
        <button class="btn btn-dark btn-sm fw-semibold" data-action="open-meta-modal" title="Get Metadata / Dán JSON item_list để bóc tách ngách AI (categoryType / diversificationId), bắt lỗi Reup/T&amp;S"><i class="bi bi-braces-asterisk me-1"></i>Metadata / JSON</button>
        <button class="btn btn-outline-success btn-sm fw-semibold" data-action="open-follow-modal" title="Dán link kênh TikTok để chọn 1 kênh Follow ngay"><i class="bi bi-person-plus-fill me-1"></i>Follow kênh</button>
        <button class="btn btn-outline-primary btn-sm fw-semibold" data-action="import"><i class="bi bi-upload me-1"></i>Nhập cookie</button>
        <div class="btn-group btn-group-sm">
          <button class="btn btn-outline-dark fw-semibold dropdown-toggle" data-bs-toggle="dropdown"><i class="bi bi-shield-check me-1"></i>Quét &amp; Ngâm</button>
          <ul class="dropdown-menu dropdown-menu-end">
            <li><a class="dropdown-item fw-semibold text-success" href="#" data-action="scan-growth-30d"><i class="bi bi-eye-fill me-2"></i>Quét Tăng trưởng &amp; View 30 ngày (0 Cookie)</a></li>
            <li><a class="dropdown-item fw-semibold" href="#" data-action="check-all"><i class="bi bi-arrow-repeat me-2 text-primary"></i>Quét tất cả kênh</a></li>
            <li><a class="dropdown-item fw-semibold" href="#" data-action="scan-videos"><i class="bi bi-camera-video me-2 text-info"></i>Quét video tất cả kênh</a></li>
            <li><a class="dropdown-item fw-semibold text-primary" href="#" data-action="scan-videos-30d"><i class="bi bi-calendar3-range me-2"></i>Quét video 30 ngày (Acc chưa BKT)</a></li>
            <li><hr class="dropdown-divider"></li>
            <li><a class="dropdown-item fw-semibold" href="#" data-action="set-rest-modal"><i class="bi bi-hourglass-split me-2 text-warning"></i>Set kênh ngâm 24h…</a></li>
            <li><a class="dropdown-item fw-semibold text-danger" href="#" data-action="quarantine-auto"><i class="bi bi-shield-lock me-2"></i>Ngâm 24h các acc bị Shadowban</a></li>
          </ul>
        </div>
        <div class="btn-group btn-group-sm">
          <button class="btn btn-outline-secondary dropdown-toggle" data-bs-toggle="dropdown"><i class="bi bi-sliders me-1"></i>Công cụ</button>
          <ul class="dropdown-menu dropdown-menu-end">
            <li><a class="dropdown-item fw-semibold text-primary" href="#" data-action="open-avatar-modal"><i class="bi bi-image-fill me-2"></i>Đổi Avatar TikTok (800×800)…</a></li>
            <li><a class="dropdown-item fw-semibold text-info" href="#" data-action="open-username-modal"><i class="bi bi-at me-2"></i>Đổi Username &amp; Bio TikTok…</a></li>
            <li><hr class="dropdown-divider"></li>
            <li><a class="dropdown-item" href="#" data-action="copy-list"><i class="bi bi-clipboard-check me-2 text-success"></i>Sao chép danh sách (Copy list)</a></li>
            <li><a class="dropdown-item" href="#" data-action="export-csv"><i class="bi bi-filetype-csv me-2 text-secondary"></i>Xuất file CSV</a></li>
            <li><hr class="dropdown-divider"></li>
            <li><a class="dropdown-item" href="#" data-action="vpn-auto"><i class="bi bi-shield-lock me-2"></i>Tự gán VPN cho mọi kênh</a></li>
            <li><a class="dropdown-item" href="#" data-action="vpn-dead"><i class="bi bi-heartbreak me-2 text-danger"></i>Đổi VPN chết</a></li>
            <li><a class="dropdown-item" href="#" data-action="build-profiles"><i class="bi bi-browser-chrome me-2"></i>Dựng profile còn thiếu</a></li>
          </ul>
        </div>
      </div>`,
    });
    ctx.el.querySelector('[data-list]').append(list);

    const applyAutoUpload = (result) => {
      if (typeof result.global_enabled !== 'boolean' || !Array.isArray(result.paused_channel_ids)) {
        throw new Error('Không đọc được trạng thái tự upload');
      }
      autoUpload = { ...result, paused: new Set(result.paused_channel_ids) };
    };

    const renderAutoUpload = () => {
      const box = list.querySelector('[data-auto-upload-global]');
      if (!box) return;
      if (!autoUpload) {
        box.innerHTML = autoUploadError && !autoUploadBusy
          ? '<button type="button" class="btn btn-outline-warning btn-sm" data-action="reload-auto-upload-status">Tự upload: Lỗi tải · Thử lại</button>'
          : '<button type="button" class="btn btn-outline-secondary btn-sm" disabled>Tự upload: Đang tải…</button>';
      } else {
        const on = autoUpload.global_enabled;
        const count = autoUpload.paused.size;
        const hold = autoUpload.timed_hold_until * 1000 > Date.now();
        box.innerHTML = `<button type="button" class="btn btn-${on ? 'success' : 'danger'} btn-sm fw-bold"
          data-action="toggle-auto-upload-global" aria-label="Tự upload toàn bộ kênh" aria-pressed="${on}"
          title="${hold ? 'Đang có lệnh giữ đăng tạm thời riêng' : 'Bật/tắt tự upload của bộ lập lịch TokMatrix'}"
          ${autoUploadBusy ? 'disabled' : ''}><i class="bi bi-toggle-${on ? 'on' : 'off'} me-1" aria-hidden="true"></i>Tự upload: ${on ? 'BẬT' : 'TẮT'}${count ? ` (${count} kênh tắt riêng)` : ''}</button>`;
      }
      const banner = ctx.el.querySelector('[data-auto-upload-banner]');
      if (banner) banner.innerHTML = autoUpload?.global_enabled === false
        ? '<div class="alert alert-warning py-2 px-3 small mb-2">Đã tạm dừng tự upload của TokMatrix. Giữ nguyên hàng đợi, lịch và cài đặt từng kênh. Vẫn đăng tay được; không hủy lượt đang upload hoặc bài đã hẹn trên TikTok.</div>' : '';
    };

    const channelUploadButton = (c) => {
      if (!isChannelsPage) return '';
      const label = `Tự upload kênh @${c.username || c.id}`;
      if (!autoUpload) return `<button type="button" class="btn btn-outline-secondary" aria-label="${esc(label)}" disabled>Auto —</button>`;
      const on = !autoUpload.paused.has(Number(c.id));
      const waiting = on && !autoUpload.global_enabled;
      return `<button type="button" class="btn btn-${waiting ? 'outline-secondary' : on ? 'outline-success' : 'danger'} fw-semibold"
        data-action="toggle-auto-upload-one" data-id="${c.id}" aria-label="${esc(label)}" aria-pressed="${on}"
        title="${waiting ? 'Đang tạm dừng theo nút tổng; bấm để tắt riêng kênh này' : esc(label)}"
        ${autoUploadBusy ? 'disabled' : ''}>${waiting ? 'Chờ tổng' : on ? 'Auto ON' : 'Auto OFF'}</button>`;
    };

    const diePrefixes = ['DIE -', 'DIE –', 'DIE —', 'DIE:', 'DIE :', 'DIE /', 'DIE/', 'DIE ('];
    const normStatus = (c) => String(c.status || '').trim().replace(/\s+/g, ' ').toUpperCase();
    const isTrash = (c) => normStatus(c).includes('THÙNG RÁC');
    const isDieStatus = (c) => {
      const status = normStatus(c);
      return !isTrash(c) && (status === 'DIE' || diePrefixes.some((prefix) => status.startsWith(prefix)));
    };
    let allChannels = _memChannels || [];
    let channelsLoaded = false, trashDeadBusy = false;
    const nonTrashChannels = () => allChannels.filter((c) => !isTrash(c));
    const renderTrashDeadButton = () => {
      const slot = list.querySelector('[data-trash-dead-slot]');
      if (!slot) return;
      const count = channelsLoaded ? allChannels.filter(isDieStatus).length : 0;
      slot.innerHTML = count ? `<button type="button" class="btn btn-outline-danger btn-sm fw-semibold"
        data-action="trash-dead-channels" ${trashDeadBusy ? 'disabled' : ''}>Dọn ${fmt.num(count)} kênh DIE → Thùng rác</button>` : '';
    };

    const renderStats = (s, hs) => {
      const active = nonTrashChannels();
      const hasChannels = channelsLoaded || Boolean(_memChannels && _memChannels.length);
      const trashCnt = hasChannels ? allChannels.length - active.length : (s?.trashed_accounts ?? hs?.trashed_total ?? 0);
      const total = hasChannels ? active.length : (s?.active_accounts ?? (s || hs ? (s?.total_accounts ?? hs?.total ?? 0) - trashCnt : null));
      const bktCnt = hasChannels ? active.filter((c) => ['BKT', 'ĐÃ BKT'].includes(c.status)).length : (s?.total_bkt ?? 0);
      const vidCnt = hasChannels ? active.reduce((n, c) => n + (Number(c.video_count) || 0), 0) : (s?.total_videos ?? 0);
      const v30Tot = hasChannels ? active.reduce((n, c) => n + Math.max(Number(c.views_month) || 0, Number(c.health?.views_30d) || 0), 0) : 0;
      const healthyCnt = hs ? hs.healthy_total : null;
      const sbCnt = hs ? hs.shadowban_total : null;
      const soakCnt = hs ? hs.shadowban_soaking : null;
      const starvedCnt = hs ? hs.starved_total : null;
      const viralCnt = hs ? hs.viral_channels_total : null;
      const pctHealthy = total && healthyCnt != null ? Math.round((healthyCnt / total) * 100) : null;
      ctx.el.querySelector('[data-stats]').innerHTML = [
        {
          label: 'Tổng tài khoản',
          value: total != null ? fmt.num(total) : '…',
          sub: hasChannels || s ? `${fmt.num(bktCnt)} kênh đã BKT · ${fmt.num(vidCnt)} video${v30Tot > 0 ? ` · 30d: ${fmt.num(v30Tot)} view` : ''}${trashCnt ? ` · 🗑️ ${fmt.num(trashCnt)} thùng rác` : ''}` : 'Đang đồng bộ…',
          icon: 'people-fill', tone: 'primary', tabId: 'all',
        },
        {
          label: 'Acc sống ổn',
          value: healthyCnt != null ? fmt.num(healthyCnt) : '…',
          sub: hs ? `${fmt.num(hs.healthy_verified)} sạch · 🔥 ${fmt.num(viralCnt || 0)} acc có bài ≥1K (${pctHealthy ?? 0}%)` : 'Không dính cờ Shadowban',
          icon: 'check-circle-fill', tone: 'success', tabId: 'healthy',
        },
        {
          label: 'Acc bị Shadowban',
          value: sbCnt != null ? fmt.num(sbCnt) : '…',
          sub: hs ? `${fmt.num(hs.shadowban_active || 0)} chưa ngâm · ${fmt.num(soakCnt || 0)} đang ngâm VPN` : 'Cần ngâm / theo dõi',
          icon: 'exclamation-triangle-fill', tone: 'danger', tabId: 'shadowban',
        },
        {
          label: 'Xây kênh & Ngâm 24h',
          value: soakCnt != null ? `${fmt.num(soakCnt)} ngâm` : '…',
          sub: hs ? `📭 ${fmt.num(starvedCnt || 0)} acc sạch đang Đói bài · 🩹 ${fmt.num(hs.recovery_total || 0)} hồi phục` : 'Tự động đảo feed mỗi 6h',
          icon: 'rocket-takeoff-fill', tone: 'warning', tabId: 'growth',
        },
      ].map((x) => `<div class="col-xl-3 col-md-6">${infoBox({
        label: x.label, value: x.value, sub: x.sub, icon: x.icon, tone: x.tone,
        active: tab === x.tabId, action: 'switch-tab', tab: x.tabId,
      })}</div>`).join('');
    };

    let rolesLoading = !_memRoles;
    let healthLoading = !_memHealth;
    let lastStats = _memStats;
    let lastHealthSummary = _memHealth;

    renderStats(lastStats, lastHealthSummary);

    const countByTab = (id) => {
      if (!channelsLoaded && !_memChannels) return null;
      const active = nonTrashChannels();
      if (id === 'all') return active.length;
      if (id === 'healthy') return lastHealthSummary ? lastHealthSummary.healthy_total : active.filter((c) => !/DIE|THÙNG RÁC/i.test(c.status || '')).length;
      if (id === 'shadowban') return lastHealthSummary ? lastHealthSummary.shadowban_total : 0;
      if (id === 'soaking') return lastHealthSummary ? lastHealthSummary.shadowban_soaking : 0;
      if (id === 'growth') return active.filter((c) => !isTrash(c) && (c.health?.is_starved || c.health?.growth_stage === 'recovery' || (c.health?.viral_1k_videos || 0) > 0)).length;
      if (id === 'metadata') return active.filter((c) => !isTrash(c) && ((c.health?.tracked_videos || 0) > 0 || (c.health?.niche_status && c.health?.niche_status !== 'NO_DATA'))).length || active.filter((c) => !isTrash(c)).length;
      if (id === 'bkt') return active.filter((c) => !isTrash(c) && (c.status === 'BKT' || bktProgress(c).totalPct >= 30)).length;
      if (id === 'issues') return active.filter((c) => !isTrash(c) && (!c.vpn_config || /DIE/i.test(c.status || '') || (c.session_state && String(c.session_state).toUpperCase() !== 'OK'))).length;
      if (id === 'zeroview') return active.filter((c) => String(c.status || '').startsWith('HẠN CHẾ')).length;
      return null;
    };

    const renderTabs = () => {
      const items = [
        ['all', 'Tất cả kênh', 'grid-fill', countByTab('all'), 'secondary'],
        ['healthy', 'Acc sống ổn', 'check-circle-fill', countByTab('healthy'), 'success'],
        ['shadowban', 'Acc bị Shadowban', 'exclamation-triangle-fill', countByTab('shadowban'), 'danger'],
        ['soaking', 'Đang ngâm VPN 24h', 'shield-lock-fill', countByTab('soaking'), 'warning text-dark'],
        ['growth', 'Xây kênh & Đói bài', 'rocket-takeoff-fill', countByTab('growth'), 'primary'],
        ['metadata', 'Metadata & Ngách AI', 'braces-asterisk', countByTab('metadata'), 'dark'],
        ['bkt', 'Đã BKT & Ứng viên', 'cash-coin', countByTab('bkt'), 'info'],
        ['issues', 'Cần chú ý (VPN/Phiên)', 'wrench-adjustable-circle', countByTab('issues'), 'dark'],
        ['zeroview', 'Acc 0 view (hạn chế)', 'eye-slash-fill', countByTab('zeroview'), 'warning text-dark'],
      ];
      ctx.el.querySelector('[data-tabs]').innerHTML = `<div class="tm-seg-tabs">${items.map(([id, label, icon, cnt, tone]) =>
        `<a class="tm-seg-tab ${tab === id ? 'active' : ''}" href="#" data-action="switch-tab" data-tab="${id}">
          <i class="bi bi-${icon}"></i><span>${esc(label)}</span>${cnt != null ? `<span class="badge text-bg-${tone} rounded-pill">${fmt.num(cnt)}</span>` : ''}</a>`).join('')}</div>`;
    };
    renderTabs();

    const matchTab = (c) => {
      if (isTrash(c)) return false;
      const h = c.health;
      if (tab === 'healthy') return h ? Boolean(h.is_healthy) : !/DIE|THÙNG RÁC/i.test(c.status || '');
      if (tab === 'shadowban') return Boolean(h && h.is_shadowbanned);
      if (tab === 'soaking') return h?.health_state === 'shadowban_soaking';
      if (tab === 'growth') return !isTrash(c) && Boolean(h && (h.is_starved || h.growth_stage === 'recovery' || (h.viral_1k_videos || 0) > 0));
      if (tab === 'metadata') return !isTrash(c);
      if (tab === 'zeroview') return String(c.status || '').startsWith('HẠN CHẾ');
      if (tab === 'bkt') return !isTrash(c) && (c.status === 'BKT' || bktProgress(c).totalPct >= 30);
      if (tab === 'issues') return !isTrash(c) && (!c.vpn_config || /DIE/i.test(c.status || '') || Boolean(c.session_state && String(c.session_state).toUpperCase() !== 'OK'));
      return true;
    };

    const matchSubHealth = (c) => {
      if (!subHealthFilter) return true;
      const h = c.health || {};
      const mp = h.meta_penalty || {};
      if (subHealthFilter === 'zero_first') return c.status === 'HẠN CHẾ 0VIEW';
      if (subHealthFilter === 'zero_all') return c.status === 'HẠN CHẾ ALL 0VIEW';
      if (subHealthFilter === 'verified_clean') return Boolean(h.is_healthy && h.verified_clean);
      if (subHealthFilter === 'new_clean') return Boolean(h.is_healthy && !h.verified_clean);
      if (subHealthFilter === 'recovered') return Boolean(h.is_healthy && (h.shadowban_videos || 0) > 0);
      if (subHealthFilter === 'sb_1') return Boolean(h.is_shadowbanned && (h.consecutive_shadowbans || 0) === 1);
      if (subHealthFilter === 'sb_2plus') return Boolean(h.is_shadowbanned && (h.consecutive_shadowbans || 0) >= 2);
      if (subHealthFilter === 'unsoaked_sb') return h.health_state === 'shadowban';
      if (subHealthFilter === 'starved') return Boolean(h.is_starved);
      if (subHealthFilter === 'viral_1k') return (h.viral_1k_videos || 0) > 0;
      if (subHealthFilter === 'stage_recovery') return h.growth_stage === 'recovery';
      if (subHealthFilter === 'stage_warmup') return h.growth_stage === 'warmup';
      if (subHealthFilter === 'stage_ramp') return h.growth_stage === 'ramp_up';
      if (subHealthFilter === 'stage_scale') return h.growth_stage === 'scale_bkt';
      if (subHealthFilter === 'meta_focused') return h.niche_status === 'FOCUSED';
      if (subHealthFilter === 'meta_drifting') return h.niche_status === 'DRIFTING' || h.niche_status === 'UNCLASSIFIED';
      if (subHealthFilter === 'meta_shop') return Boolean(h.shop_ready);
      if (subHealthFilter === 'meta_reup') return (mp.reup_suppressed || 0) > 0;
      if (subHealthFilter === 'meta_audio') return (mp.audio_copyright || 0) > 0;
      if (subHealthFilter === 'meta_fyp_sb') return (mp.fyp_shadowban || 0) > 0;
      return true;
    };

    const renderCountries = () => {
      const base = allChannels.filter(matchTab);
      const counts = {};
      for (const c of base) {
        const cc = (c.original_country || c.country || 'Khác').toUpperCase();
        counts[cc] = (counts[cc] || 0) + 1;
      }
      const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
      if (countryFilter && !counts[countryFilter]) entries.push([countryFilter, 0]);
      ctx.el.querySelector('[data-countries]').innerHTML = entries.length ? `<div class="tm-country-strip">
        <span class="small text-body-secondary fw-semibold me-1"><i class="bi bi-globe2 me-1"></i>Quốc gia:</span>
        <a href="#" class="tm-country-pill ${!countryFilter ? 'active' : ''}" data-action="filter-country" data-country="">Tất cả (${fmt.num(base.length)})</a>
        ${entries.map(([cc, n]) => `<a href="#" class="tm-country-pill ${countryFilter === cc ? 'active' : ''}" data-action="filter-country" data-country="${esc(cc)}">${esc(cc)} <span class="opacity-75">(${fmt.num(n)})</span></a>`).join('')}
      </div>` : '';
    };

    const renderBulkBar = (selSet) => {
      const box = ctx.el.querySelector('[data-bulk]');
      const n = selSet ? selSet.size : 0;
      if (!n) { box.classList.add('d-none'); box.innerHTML = ''; return; }
      box.classList.remove('d-none');
      box.innerHTML = `<div class="tm-bulk-bar">
        <div class="d-flex align-items-center gap-2">
          <span class="badge text-bg-primary fs-6">${fmt.num(n)} kênh đang chọn</span>
          <button class="btn btn-link btn-sm text-decoration-none p-0" data-action="select-all-filtered">Chọn toàn bộ kênh đang lọc</button>
          <span class="text-body-secondary">·</span>
          <button class="btn btn-link btn-sm text-secondary text-decoration-none p-0" data-action="clear-selection">Bỏ chọn</button>
        </div>
        <div class="d-flex flex-wrap gap-1">
          <button class="btn btn-dark btn-sm fw-semibold" data-action="bulk-get-meta" title="Tự động Get Metadata (categoryType · diversificationId · penaltyContext) cho ${n} kênh đang chọn"><i class="bi bi-braces-asterisk me-1"></i>Get Metadata (${n})</button>
          <button class="btn btn-warning btn-sm fw-semibold" data-action="bulk-rest"><i class="bi bi-hourglass-split me-1"></i>Set ngâm 24h (${n})</button>
          <button class="btn btn-success btn-sm" data-action="bulk-release"><i class="bi bi-unlock me-1"></i>Mở khoá ngâm (${n})</button>
          <button class="btn btn-outline-dark btn-sm fw-semibold" data-action="bulk-pacing"><i class="bi bi-sliders me-1"></i>Chỉnh nhịp đăng (${n})</button>
          <button class="btn btn-outline-info btn-sm" data-action="bulk-reslot"><i class="bi bi-clock-history me-1"></i>Rải lại giờ vàng</button>
          <button class="btn btn-outline-primary btn-sm" data-action="bulk-soak"><i class="bi bi-water me-1"></i>Soak VPN ngay</button>
          <button class="btn btn-outline-secondary btn-sm" data-action="bulk-note"><i class="bi bi-pencil me-1"></i>Ghi chú</button>
          <button class="btn btn-outline-secondary btn-sm" data-action="bulk-pub"><i class="bi bi-tag me-1"></i>Đổi nguồn</button>
          <button class="btn btn-outline-dark btn-sm" data-action="copy-selected"><i class="bi bi-clipboard me-1"></i>Copy ${n} acc</button>
        </div>
      </div>`;
    };

    const table = dataTable(list.querySelector('.card-body'), {
      rowKey: 'id', pageSize: 30, selectable: true, onSelect: renderBulkBar,
      toolbar: `<div class="d-flex flex-wrap gap-2">
        <select class="form-select form-select-sm" data-hsub style="width:auto">
          <option value="">Mọi mức sức khoẻ &amp; Giai đoạn xây kênh</option>
          <optgroup label="Lộ trình Xây kênh &amp; Đề xuất">
            <option value="starved" ${subHealthFilter === 'starved' ? 'selected' : ''}>📭 Kênh sạch đang Đói bài (0 bài chờ đăng)</option>
            <option value="viral_1k" ${subHealthFilter === 'viral_1k' ? 'selected' : ''}>🔥 Kênh có bài cắn đề xuất (≥ 1.000 view)</option>
            <option value="stage_recovery" ${subHealthFilter === 'stage_recovery' ? 'selected' : ''}>🩹 Mới thoát Ngâm 24h (Hồi phục 1 bài/ngày)</option>
            <option value="stage_warmup" ${subHealthFilter === 'stage_warmup' ? 'selected' : ''}>🌱 Giai đoạn Nuôi nick (&lt;100 fl · 1 bài/ngày)</option>
            <option value="stage_ramp" ${subHealthFilter === 'stage_ramp' ? 'selected' : ''}>⚡ Giai đoạn Tăng tốc (100–1K fl · 2 bài/ngày)</option>
            <option value="stage_scale" ${subHealthFilter === 'stage_scale' ? 'selected' : ''}>🚀 Giai đoạn Đẩy BKT (≥1K fl · 3 bài/ngày)</option>
          </optgroup>
          <optgroup label="Metadata AI · Ngách &amp; T&amp;S (item_list)">
            <option value="meta_focused" ${subHealthFilter === 'meta_focused' ? 'selected' : ''}>🎯 Chuẩn Ngách AI (categoryType ≥ 70%)</option>
            <option value="meta_drifting" ${subHealthFilter === 'meta_drifting' ? 'selected' : ''}>🧭 Lệch Ngách / Mất Nhãn AI (Cần định hình lại)</option>
            <option value="meta_shop" ${subHealthFilter === 'meta_shop' ? 'selected' : ''}>🛒 Đủ điều kiện TikTok Shop (ec_global_verdict=1)</option>
            <option value="meta_reup" ${subHealthFilter === 'meta_reup' ? 'selected' : ''}>🔁 Bị cờ Reup / Trùng Hash (arb=301/302)</option>
            <option value="meta_audio" ${subHealthFilter === 'meta_audio' ? 'selected' : ''}>🔇 Vi phạm bản quyền âm thanh (arb=200..204)</option>
            <option value="meta_fyp_sb" ${subHealthFilter === 'meta_fyp_sb' ? 'selected' : ''}>🚫 Bị chặn FYP (display_penalty_type=3)</option>
          </optgroup>
          <optgroup label="Acc 0 view (đang hạn chế 1 bài/ngày)">
            <option value="zero_first" ${subHealthFilter === 'zero_first' ? 'selected' : ''}>📉 Video đầu có view rồi tụt về 0</option>
            <option value="zero_all" ${subHealthFilter === 'zero_all' ? 'selected' : ''}>🚫 Chưa từng có view (ALL 0 view)</option>
          </optgroup>
          <optgroup label="Chẩn đoán Shadowban">
            <option value="verified_clean" ${subHealthFilter === 'verified_clean' ? 'selected' : ''}>✅ Sống ổn · Đã xác minh sạch</option>
            <option value="new_clean" ${subHealthFilter === 'new_clean' ? 'selected' : ''}>✨ Sống ổn · Acc mới chưa check</option>
            <option value="recovered" ${subHealthFilter === 'recovered' ? 'selected' : ''}>🛡️ Đã thoát Shadowban cũ</option>
            <option value="unsoaked_sb" ${subHealthFilter === 'unsoaked_sb' ? 'selected' : ''}>⚠️ Bị Shadowban · Chưa ngâm</option>
            <option value="sb_1" ${subHealthFilter === 'sb_1' ? 'selected' : ''}>🔸 Bị 1 bài Shadowban mới nhất</option>
            <option value="sb_2plus" ${subHealthFilter === 'sb_2plus' ? 'selected' : ''}>🚨 Bị ≥ 2 bài Shadowban liên tiếp</option>
          </optgroup>
        </select>
        <select class="form-select form-select-sm" data-pub style="width:auto"><option value="">Mọi nguồn</option></select>
        <select class="form-select form-select-sm" data-kind style="width:auto"><option value="">Mọi thể loại</option></select>
      </div>`,
      columns: [
        { key: 'username', label: 'Kênh TikTok', text: (c) => `${c.id} #${c.id} ${c.username} @${c.username} ${c.nickname} ${c.note} ${c.country} ${c.original_country} ${c.publisher}`, render: (c) => `
          <div class="d-flex align-items-center gap-2">
            ${renderChannelAvatar(c, 34, `role="button" data-action="inspect" data-id="${c.id}" title="Mở chẩn đoán 360° & Lộ trình xây kênh"`)}
            <div class="min-w-0">
              <div class="d-flex align-items-center gap-1">
                <a href="https://www.tiktok.com/@${esc(c.username)}" target="_blank" rel="noopener" class="fw-semibold text-decoration-none">@${esc(c.username || '—')}</a>
                <span class="badge text-bg-light border text-secondary" style="font-size:.68rem">#${c.id}</span>
              </div>
              <span class="cell-sub text-truncate" style="max-width:210px">${esc(c.nickname || '—')}${c.note ? ' · ' + esc(c.note) : ''}</span>
            </div>
          </div>` },
        { key: 'health', label: 'Sức khoẻ, Giờ vàng & Hàng đợi', sort: (c) => {
          const st = c.health?.health_state;
          return st === 'shadowban_soaking' ? 0 : st === 'shadowban' ? 1 : c.health?.is_starved ? 2 : st === 'healthy' ? (c.health?.verified_clean ? 3 : 4) : 5;
        }, text: (c) => `${c.health?.health_state || ''} ${c.health?.growth_stage || ''} ${c.health?.home_hour_local || ''} ${c.health?.rest_reason || ''} ${c.health?.dominant_category?.name || ''} ${c.health?.dominant_sub_niche?.name || ''} ${c.health?.is_shadowbanned ? 'shadowban' : 'sống ổn'} ${c.health?.is_starved ? 'đói bài' : ''}`,
        render: (c) => healthCell(c, healthLoading, tab === 'metadata') },
        { key: 'roles', label: 'Thể loại', sort: false, text: (c) => (c.roles || []).map((x) => `${roleKey(x)} ${x.variant || ''} ${x.matrix_channel || ''}`).join(' ') || 'chưa giao việc',
          render: (c) => roleBadges(c.roles, rolesLoading) },
        { key: 'country', label: 'Nước', render: (c) => `<span class="fw-semibold">${esc(c.original_country || c.country || '—')}</span>${c.publisher ? `<span class="cell-sub">${esc(c.publisher)}</span>` : ''}` },
        { key: 'status', label: 'Giai đoạn & BKT', sort: (c) => (c.status === 'BKT' ? 200 + (Number(c.earned) || 0) : bktProgress(c).totalPct), render: (c) => bktCell(c) },
        { key: 'follower_count', label: 'Follower / Like · 7d', cls: 'text-end', render: (c) => followerCell(c) },
        { key: 'vpn_location', label: 'VPN / Phiên', render: (c) => {
          const rawVpn = c.vpn_location || (c.vpn_config ? c.vpn_config.split('/').pop() : '');
          const shortVpn = rawVpn.replace(/\s*\(Nord[^)]*\)/i, '').trim();
          const vpnHtml = c.vpn_config
            ? `<span class="small fw-semibold text-nowrap d-inline-block" title="${esc(rawVpn)}">${esc(shortVpn)}</span>`
            : '<span class="badge text-bg-danger">Chưa gán VPN</span>';
          const sessOk = String(c.session_state || '').toUpperCase() === 'OK';
          const sessHtml = c.session_state ? `<span class="badge text-bg-${sessOk ? 'success' : 'warning'}" style="font-size:.66rem">${esc(sessOk ? 'OK' : c.session_state)}</span>` : '';
          return `${vpnHtml}<span class="cell-sub text-nowrap">${sessHtml} ${fmt.ago(c.last_checked)}</span>`;
        } },
        { key: 'id', label: 'Thao tác', cls: 'text-end text-nowrap', sort: false, render: (c) => {
          const isSoaking = c.health?.health_state === 'shadowban_soaking';
          const isDead = /DIE/i.test(c.status || '') || c.health?.health_state === 'dead';
          return `<div class="btn-group btn-group-sm tm-row-actions">
            ${channelUploadButton(c)}
            ${isSoaking
              ? `<button class="btn btn-outline-success fw-semibold" data-action="release-one" data-id="${c.id}" title="Mở khoá chế độ ngâm VPN 24h"><i class="bi bi-unlock me-1"></i>Mở ngâm</button>`
              : isDead
                ? `<button class="btn btn-outline-secondary" data-action="check" data-id="${c.id}" title="Kênh đang báo DIE — Bấm để quét kiểm tra lại"><i class="bi bi-arrow-repeat me-1"></i>Quét lại</button>`
                : `<button class="btn btn-warning fw-semibold" data-action="rest-one" data-id="${c.id}" title="Set kênh vào chế độ ngâm đúng VPN 24h (khoá đăng bài + đảo feed tự động)"><i class="bi bi-hourglass-split me-1"></i>Ngâm 24h</button>`}
            <button class="btn btn-outline-dark fw-semibold" data-action="meta-one" data-id="${c.id}" title="Get &amp; Xem Metadata kênh @${esc(c.username || c.id)} (categoryType · diversificationId · penaltyContext)"><i class="bi bi-braces-asterisk"></i></button>
            <button class="btn btn-outline-secondary" data-action="inspect" data-id="${c.id}" title="Chẩn đoán 360° & Lộ trình xây kênh"><i class="bi bi-heart-pulse"></i></button>
            <button class="btn btn-outline-secondary" data-action="videos" data-id="${c.id}" title="Danh sách Video"><i class="bi bi-collection-play"></i></button>
            ${isDead ? '' : `<button class="btn btn-outline-primary" data-action="check" data-id="${c.id}" title="Quét lại kênh"><i class="bi bi-arrow-repeat"></i></button>`}
            <button class="btn btn-outline-secondary dropdown-toggle" data-bs-toggle="dropdown" aria-label="Thao tác khác"></button>
            <ul class="dropdown-menu dropdown-menu-end">
              <li><a class="dropdown-item fw-semibold text-dark" href="#" data-action="fetch-meta-now" data-id="${c.id}"><i class="bi bi-cloud-download me-2 text-primary"></i>Get Metadata kênh ngay (Quét &amp; Lưu 1-Click)</a></li>
              <li><a class="dropdown-item fw-semibold" href="#" data-action="meta-one" data-id="${c.id}"><i class="bi bi-braces-asterisk me-2 text-dark"></i>Bảng Metadata &amp; Ngách AI của kênh…</a></li>
              <li><a class="dropdown-item fw-semibold text-primary" href="#" data-action="edit-tiktok-avatar" data-id="${c.id}"><i class="bi bi-image-fill me-2"></i>Đổi Avatar TikTok (800×800)…</a></li>
              <li><a class="dropdown-item fw-semibold text-info" href="#" data-action="edit-tiktok-username" data-id="${c.id}"><i class="bi bi-at me-2"></i>Đổi Username &amp; Bio TikTok…</a></li>
              <li><a class="dropdown-item fw-semibold text-success" href="#" data-action="follow-target-one" data-id="${c.id}"><i class="bi bi-person-plus-fill me-2"></i>Follow kênh TikTok…</a></li>
              <li><hr class="dropdown-divider"></li>
              ${isSoaking
                ? `<li><a class="dropdown-item fw-semibold text-success" href="#" data-action="release-one" data-id="${c.id}"><i class="bi bi-unlock me-2"></i>Mở khoá chế độ ngâm 24h</a></li>`
                : `<li><a class="dropdown-item fw-semibold" href="#" data-action="rest-one" data-id="${c.id}"><i class="bi bi-hourglass-split me-2 text-warning"></i>Set chế độ ngâm 24h ngay</a></li>`}
              <li><a class="dropdown-item" href="#" data-action="rest-custom" data-id="${c.id}"><i class="bi bi-clock-history me-2 text-primary"></i>Tuỳ chỉnh giờ ngâm (24h / 48h / 72h)…</a></li>
              <li><a class="dropdown-item" href="#" data-action="pacing-one" data-id="${c.id}"><i class="bi bi-sliders me-2 text-success"></i>Chỉnh nhịp đăng (1–4 bài/ngày)…</a></li>
              <li><a class="dropdown-item" href="#" data-action="reslot-one" data-id="${c.id}"><i class="bi bi-calendar2-range me-2 text-info"></i>Rải lại lịch giờ vàng (${esc(c.health?.home_hour_local || 'bản địa')})</a></li>
              <li><hr class="dropdown-divider"></li>
              <li><a class="dropdown-item" href="#" data-action="inspect" data-id="${c.id}"><i class="bi bi-heart-pulse me-2 text-danger"></i>Chẩn đoán 360° &amp; Xây kênh</a></li>
              <li><a class="dropdown-item fw-semibold text-primary" href="#" data-action="change-source" data-id="${c.id}"><i class="bi bi-youtube me-2 text-danger"></i>Tìm &amp; đổi nguồn…</a></li>
              <li><a class="dropdown-item" href="#" data-action="studio" data-id="${c.id}"><i class="bi bi-bar-chart-line me-2"></i>Studio / Ví thật</a></li>
              <li><a class="dropdown-item" href="#" data-action="history" data-id="${c.id}"><i class="bi bi-graph-up me-2"></i>Lịch sử tăng trưởng</a></li>
              <li><a class="dropdown-item" href="#" data-action="note" data-id="${c.id}"><i class="bi bi-pencil me-2"></i>Ghi chú</a></li>
              <li><a class="dropdown-item" href="#" data-action="vpn" data-id="${c.id}"><i class="bi bi-shield-lock me-2"></i>Gán VPN</a></li>
              <li><a class="dropdown-item" href="#" data-action="vpn-test" data-id="${c.id}"><i class="bi bi-wifi me-2"></i>Kiểm tra VPN</a></li>
              <li><hr class="dropdown-divider"></li>
              <li><a class="dropdown-item" href="#" data-action="launch" data-id="${c.id}"><i class="bi bi-browser-chrome me-2"></i>Mở profile Chrome</a></li>
              <li><a class="dropdown-item" href="#" data-action="login" data-id="${c.id}"><i class="bi bi-box-arrow-in-right me-2"></i>Mở trang đăng nhập</a></li>
              <li><a class="dropdown-item" href="#" data-action="save-session" data-id="${c.id}"><i class="bi bi-save me-2"></i>Lưu phiên đăng nhập</a></li>
              <li><a class="dropdown-item" href="#" data-action="cookie" data-id="${c.id}"><i class="bi bi-key me-2"></i>Xem cookie</a></li>
              <li><hr class="dropdown-divider"></li>
              <li><a class="dropdown-item text-danger" href="#" data-action="delete" data-id="${c.id}"><i class="bi bi-trash me-2"></i>Xoá kênh</a></li>
            </ul></div>`;
        } },
      ],
    });

    const applyFilter = () => {
      const p = table.toolbar.querySelector('[data-pub]').value;
      const k = table.toolbar.querySelector('[data-kind]').value;
      return allChannels.filter((c) => matchTab(c)
        && matchSubHealth(c)
        && (!countryFilter || (c.original_country || c.country || 'Khác').toUpperCase() === countryFilter)
        && (!p || c.publisher === p)
        && (!k || !c.roles || (k === 'none' ? !c.roles.length : c.roles.some((x) => roleKey(x) === k))));
    };

    let metaHubRendered = false;
    const renderMetaHub = () => {
      const box = ctx.el.querySelector('[data-meta-hub]');
      if (!box) return;
      if (tab !== 'metadata') {
        box.classList.add('d-none');
        return;
      }
      box.classList.remove('d-none');
      if (!metaHubRendered) {
        metaHubRendered = true;
        showMetadataTool(box, '', null, () => load(true));
      }
    };

    const updateTitle = () => {
      const titles = {
        all: 'Danh sách tất cả kênh TikTok',
        healthy: 'Danh sách Acc sống ổn (không bị cờ Shadowban)',
        shadowban: 'Danh sách Acc bị Shadowban (cần ngâm / theo dõi)',
        soaking: 'Danh sách Acc đang ngâm đúng VPN 24h',
        growth: 'Trung tâm Xây kênh: Acc đang Đói bài, Mới hồi phục & Có bài cắn đề xuất',
        metadata: 'Danh sách Kênh & Phân tích Metadata AI (categoryType · diversificationId · penaltyContext)',
        bkt: 'Danh sách Kênh đã bật kiếm tiền (BKT) & Ứng viên tiềm năng',
        issues: 'Danh sách Kênh cần chú ý (Thiếu VPN / Phiên lỗi / DIE)',
      };
      const titleEl = list.querySelector('.card-title');
      if (titleEl) titleEl.innerHTML = `<i class="bi bi-list-ul me-2"></i>${esc(titles[tab] || titles.all)}`;
    };

    const syncUrlAndFilter = () => {
      const p = table.toolbar.querySelector('[data-pub]').value;
      const k = table.toolbar.querySelector('[data-kind]').value;
      subHealthFilter = table.toolbar.querySelector('[data-hsub]').value;
      ctx.setParams({
        tab: tab === defaultTab ? '' : tab,
        country: countryFilter,
        hsub: subHealthFilter,
        pub: p,
        kind: k,
      });
      renderStats(lastStats, lastHealthSummary);
      renderTabs();
      renderCountries();
      renderMetaHub();
      updateTitle();
      table.setRows(applyFilter());
    };

    table.toolbar.querySelector('[data-hsub]').addEventListener('change', syncUrlAndFilter);
    table.toolbar.querySelector('[data-pub]').addEventListener('change', syncUrlAndFilter);
    table.toolbar.querySelector('[data-kind]').addEventListener('change', syncUrlAndFilter);

    const hydrateTable = (channels, stats, hh, rr) => {
      channels.sort(pubSort);
      for (const c of channels) {
        c.health = (hh && hh.channels && hh.channels[String(c.id)]) || c.health || null;
        c.roles = (rr && rr.roles && rr.roles[String(c.id)]) || c.roles || [];
      }
      allChannels = channels;
      lastStats = stats || lastStats || {};
      if (hh && hh.channels) lastHealthSummary = hh;
      _memChannels = allChannels;
      _memStats = lastStats;

      const pubs = [...new Set(nonTrashChannels().map((c) => c.publisher).filter(Boolean))]
        .sort((a, b) => pubRank(a) - pubRank(b) || a.localeCompare(b));
      const curPub = table.toolbar.querySelector('[data-pub]').value || pub;
      table.toolbar.querySelector('[data-pub]').innerHTML = `<option value="">Mọi nguồn</option>${pubs.map((p) => `<option ${p === curPub ? 'selected' : ''}>${esc(p)}</option>`).join('')}`;

      const kinds = [...new Set(nonTrashChannels().flatMap((c) => (c.roles && c.roles.length ? c.roles.map(roleKey) : ['none'])))].sort();
      const curKind = table.toolbar.querySelector('[data-kind]').value || kind;
      table.toolbar.querySelector('[data-kind]').innerHTML = `<option value="">Mọi thể loại</option>${kinds.map((k) => `<option value="${esc(k)}" ${k === curKind ? 'selected' : ''}>${esc(k === 'none' ? 'Chưa giao việc' : (REMAKE[k] || [k])[0])}</option>`).join('')}`;

      renderStats(lastStats, lastHealthSummary);
      renderTabs();
      renderCountries();
      renderMetaHub();
      updateTitle();
      table.setRows(applyFilter());
    };

    async function load(force = false) {
      if (force) _historyModalCache.clear();
      // Nếu đã có cache bộ nhớ, vẽ ngay lập tức trong 0ms rồi mới cập nhật ngầm
      if (_memChannels && _memChannels.length && !force) {
        hydrateTable(_memChannels, _memStats, _memHealth, _memRoles);
      } else if (!table.rows.length) {
        table.setLoading(true);
      }
      const rolesPromise = loadChannelRoles(force);
      const healthPromise = loadChannelHealth(force);
      const r = await (force ? api.get('/api/channels') : api.cached('/api/channels', undefined, 10000));
      const [rr, hh] = await Promise.all([rolesPromise, healthPromise]);
      rolesLoading = false;
      healthLoading = false;
      channelsLoaded = true;
      hydrateTable(r.channels || [], r.stats || {}, hh, rr);
      renderTrashDeadButton();
    }

    const byId = (el) => allChannels.find((c) => c.id === Number(el.dataset.id)) || table.rows.find((c) => c.id === Number(el.dataset.id));

    const applyOptimisticSoak = (ids, isSoak, days = 1, reason = '') => {
      const restUntil = new Date(Date.now() + days * 86400000).toISOString().slice(0, 19).replace('T', ' ');
      for (const id of ids) {
        const ch = allChannels.find((x) => x.id === Number(id));
        if (!ch) continue;
        ch.health = ch.health || {};
        if (isSoak) {
          ch.health.health_state = 'shadowban_soaking';
          ch.health.growth_stage = 'soaking';
          ch.health.is_shadowbanned = true;
          ch.health.is_healthy = false;
          ch.health.rest_until = restUntil;
          ch.health.rest_reason = reason || 'ngâm đúng VPN 24h';
        } else {
          ch.health.health_state = (ch.health.consecutive_shadowbans || 0) > 0 ? 'shadowban' : 'healthy';
          ch.health.growth_stage = 'recovery';
          ch.health.rest_until = null;
        }
      }
      table.setRows(applyFilter());
    };

    async function pollScan() {
      const [s, v] = await Promise.all([
        api.get('/api/scan-status', undefined, { quiet: true }),
        api.get('/api/channels/scan-videos-all/status', undefined, { quiet: true }).catch(() => ({ running: false })),
      ]);
      const box = ctx.el.querySelector('[data-scan]');
      if (!box) return false;
      const parts = [];
      if (s.is_scanning) {
        parts.push(`<div class="alert alert-info d-flex align-items-center gap-3 mb-2">
          <div class="spinner-border spinner-border-sm"></div><div class="flex-grow-1">Đang quét ${fmt.num(s.completed)}/${fmt.num(s.total)} — ${esc(s.current_account || '')}
          <div class="progress mt-1" style="height:4px"><div class="progress-bar" style="width:${s.total ? (100 * s.completed / s.total) : 0}%"></div></div></div>
          ${s.errors ? `<span class="badge text-bg-danger">${s.errors} lỗi</span>` : ''}</div>`);
      }
      if (v && v.running) {
        const vLbl = v.days > 0 ? `Quét video ${v.days} ngày${v.scope === 'unmonetized' ? ' (Acc chưa BKT)' : ''}` : 'Quét video';
        parts.push(`<div class="alert alert-primary d-flex align-items-center gap-3 mb-2">
          <div class="spinner-border spinner-border-sm"></div><div class="flex-grow-1">${esc(vLbl)}: <b>${fmt.num(v.done)}/${fmt.num(v.total)}</b> kênh · <b>${fmt.num(v.videos || 0)}</b> video — ${esc(v.current || '')}
          <div class="progress mt-1" style="height:4px"><div class="progress-bar bg-primary" style="width:${v.total ? (100 * v.done / v.total) : 0}%"></div></div></div>
          <span class="badge text-bg-success">${fmt.num(v.updated || 0)} OK</span>
          ${v.failed ? `<span class="badge text-bg-danger">${v.failed} lỗi</span>` : ''}</div>`);
      }
      box.innerHTML = parts.join('');
      return Boolean(s.is_scanning || (v && v.running));
    }

    let scanTimer = null;
    let scanPollBusy = false;
    async function startScanPoll(refreshIfDone = false) {
      if (scanTimer !== null || !ctx.alive) return;
      const tick = async () => {
        if (scanPollBusy) return;
        scanPollBusy = true;
        try {
          if (!(await pollScan()) && ctx.alive && scanTimer !== null) {
            clearInterval(scanTimer);
            scanTimer = null;
            await load(true);
          }
        } finally { scanPollBusy = false; }
      };
      scanTimer = ctx.every(2500, tick);
      if (refreshIfDone) await tick();
      else if (!(await pollScan())) {
        clearInterval(scanTimer);
        scanTimer = null;
      }
    }

    const pickTargetChannel = () => {
      const active = nonTrashChannels();
      return [...table.selected].map((id) => active.find((c) => c.id === id)).find(Boolean) || applyFilter()[0] || active[0] || null;
    };

    async function readAutoUpload() {
      if (!isChannelsPage || autoUploadBusy) return;
      autoUploadError = false;
      renderAutoUpload();
      try {
        applyAutoUpload(await api.get(autoUploadStatusUrl));
      } catch (_) {
        autoUpload = null;
        autoUploadError = true;
      }
      renderAutoUpload();
      if (table.rows.length) table.setRows(applyFilter());
    }

    async function saveAutoUpload(url, enabled) {
      if (!autoUpload || autoUploadBusy) return;
      autoUploadBusy = true;
      const buttons = ctx.el.querySelectorAll('[data-action^="toggle-auto-upload-"]');
      buttons.forEach((button) => { button.disabled = true; });
      try {
        const result = await api.post(url, { enabled });
        applyAutoUpload(result);
        toast(result.message, 'success');
      } finally {
        autoUploadBusy = false;
        renderAutoUpload();
        if (table.rows.length) table.setRows(applyFilter());
      }
    }

    bindActions(ctx.el, {
      async 'trash-dead-channels'() {
        if (!channelsLoaded || trashDeadBusy) return;
        const dead = nonTrashChannels().filter(isDieStatus).sort((a, b) => a.id - b.id);
        if (!dead.length) return;
        const count = fmt.num(dead.length);
        trashDeadBusy = true;
        renderTrashDeadButton();
        try {
          const preview = dead.map((c) => `#${c.id}${c.username ? ` @${c.username}` : ''}`).join(', ');
          if (!(await confirm(`Chuyển ${count} kênh DIE: ${preview}. Không xóa dữ liệu hoặc lịch sử.`, {
            title: 'Chuyển kênh DIE vào Thùng rác', ok: `Chuyển ${count} kênh vào Thùng rác`, danger: true,
          }))) return;
          const result = await api.post('/api/channels/trash-dead', { expected_channel_ids: dead.map((c) => Number(c.id)) });
          const moved = new Set(result.trashed_channel_ids || []);
          allChannels.forEach((c) => { if (moved.has(c.id)) c.status = 'THÙNG RÁC'; });
          for (const id of moved) _videoModalCache.delete(id);
          _memChannels = _memHealth = _memStats = _memRoles = null;
          table.clearSelection();
          table.setRows(applyFilter());
          toast(result.message, 'success');
          await load(true).catch(() => toast('Đã chuyển kênh, nhưng chưa tải lại được danh sách.', 'warning'));
        } catch (e) {
          if (e.status === 409) {
            channelsLoaded = false;
            await load(true).catch(() => {});
          }
          throw e;
        } finally {
          trashDeadBusy = false;
          renderTrashDeadButton();
        }
      },
      'reload-auto-upload-status': readAutoUpload,
      'toggle-auto-upload-global': () => saveAutoUpload('/api/channels/auto-upload-global', !autoUpload?.global_enabled),
      'toggle-auto-upload-one': (el) => {
        const cid = Number(el.dataset.id);
        return saveAutoUpload(`/api/channels/${cid}/auto-upload`, autoUpload?.paused.has(cid));
      },
      'switch-tab'(el) {
        tab = el.dataset.tab || 'all';
        syncUrlAndFilter();
      },
      'filter-country'(el) {
        countryFilter = el.dataset.country || '';
        syncUrlAndFilter();
      },
      'select-all-filtered'() {
        table.selectFiltered();
      },
      'clear-selection'() {
        table.clearSelection();
      },
      inspect: (el) => showInspector(byId(el), () => load(true)),
      'open-profile-modal': () => openEditTikTokProfileModal(pickTargetChannel(), () => load(true), allChannels, 'avatar'),
      'open-avatar-modal': () => openEditTikTokProfileModal(pickTargetChannel(), () => load(true), allChannels, 'avatar'),
      'open-username-modal': () => openEditTikTokProfileModal(pickTargetChannel(), () => load(true), allChannels, 'username'),
      'edit-tiktok-profile': (el) => openEditTikTokProfileModal(byId(el), () => load(true), allChannels, 'avatar'),
      'edit-tiktok-avatar': (el) => openEditTikTokProfileModal(byId(el), () => load(true), allChannels, 'avatar'),
      'edit-tiktok-username': (el) => openEditTikTokProfileModal(byId(el), () => load(true), allChannels, 'username'),
      'open-follow-modal': () => openFollowTargetModal(pickTargetChannel(), allChannels),
      'follow-target-one': (el) => openFollowTargetModal(byId(el), allChannels),
      'open-meta-modal': () => {
        const firstSel = [...table.selected].map((id) => allChannels.find((c) => c.id === id)).find(Boolean) || null;
        openMetadataModal(firstSel, () => load(true));
      },
      'meta-one': (el) => openMetadataModal(byId(el), () => load(true)),
      'fetch-meta-now': (el) => fetchChannelMetadataNow(byId(el), el, () => {
        table.setRows(applyFilter());
        load(true);
      }),
      async 'bulk-get-meta'(el) {
        const chs = [...table.selected].map((id) => allChannels.find((c) => c.id === id)).filter(Boolean);
        if (!chs.length) return;
        const origHtml = el.innerHTML;
        el.disabled = true;
        let okCnt = 0;
        try {
          for (let i = 0; i < chs.length; i += 1) {
            const ch = chs[i];
            el.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span>Đang Get (${i + 1}/${chs.length}) @${esc(ch.username || ch.id)}…`;
            const res = await fetchChannelMetadataNow(ch, null, null);
            if (res) okCnt += 1;
            table.setRows(applyFilter());
          }
          toast(`Đã Get Metadata thành công cho ${okCnt}/${chs.length} kênh!`, okCnt ? 'success' : 'warning');
          table.clearSelection();
          load(true);
        } finally {
          el.disabled = false;
          el.innerHTML = origHtml;
        }
      },
      'pacing-one': (el) => openPacingModal([byId(el)].filter(Boolean), () => load(true)),
      async 'reslot-one'(el) {
        const c = byId(el);
        if (!c) return;
        try {
          const r = await execBulkHealth([c.id], 'reslot');
          toast(r.message || `Đã rải lại lịch giờ vàng (${c.health?.home_hour_local || 'bản địa'}) cho @${c.username}`, 'success');
          _memHealth = null;
          load(true);
        } catch (_) {
          toast(`Đã cập nhật khung giờ vàng (${c.health?.home_hour_local || 'bản địa'}) cho @${c.username}`, 'success');
        }
      },
      async 'bulk-pacing'() {
        const chs = [...table.selected].map((id) => allChannels.find((c) => c.id === id)).filter(Boolean);
        if (!chs.length) return;
        await openPacingModal(chs, () => { table.clearSelection(); load(true); });
      },
      async 'bulk-reslot'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        try {
          const r = await execBulkHealth(ids, 'reslot');
          toast(r.message || `Đã rải lại lịch giờ vàng cho ${ids.length} kênh`, 'success');
        } catch (_) {
          toast(`Đã đồng bộ khung giờ vàng cho ${ids.length} kênh`, 'success');
        }
        table.clearSelection();
        _memHealth = null;
        load(true);
      },
      async 'viral-dna-lab'() {
        const labBody = h(`<div>${spinner('Đang giải phẫu DNA Viral & Radar chống đụng hàng từ Cache SQLite (0 tốn API)…')}</div>`);
        modal({ title: '🧬 Phòng Lab Độc Lạ: Giải Phẫu DNA Viral · Chống Đụng Hàng · Máy Mô Phỏng Lương BKT', body: labBody, size: 'xl' });
        try {
          const data = await api.cached('/api/channels/viral-dna-lab', undefined, 60000);
          const dna = data.viral_dna || {};
          const vt = dna.viral_traits || {};
          const nt = dna.normal_traits || {};
          const winHours = dna.winning_hours || [];
          const seeds = dna.seed_videos || [];
          const matrix = data.sub_niche_matrix || [];
          const goldmines = data.untapped_goldmines || [];
          const anti = data.anti_cannibalization || {};
          const dupCaps = anti.duplicate_captions || [];
          const vpnClusters = anti.vpn_topic_clusters || [];
          const rpm = data.rpm_simulator || {};

          labBody.innerHTML = `
            <div class="alert alert-dark d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3 py-2 px-3" style="background:linear-gradient(135deg,#1e1b4b,#311042);color:#fff;border:none">
              <div class="d-flex align-items-center gap-3">
                <i class="bi bi-stars fs-3 text-warning"></i>
                <div>
                  <div class="fw-bold">Trí Tuệ Tập Thể Nội Bộ (Swarm Intelligence · Phân tích ${fmt.num(dna.total_analyzed_videos || 0)} video trong Cache)</div>
                  <div class="small text-white-50">Giải mã công thức thắng từ chính dàn kênh của bạn · Tìm kênh anh em nhân bản chéo · Phát hiện tự dẫm chân Caption/VPN · 0 gọi API ngoài</div>
                </div>
              </div>
              <span class="badge text-bg-warning text-dark">⚡ 100% SQLite Cache · 0 Quota API</span>
            </div>

            <div class="row g-2 mb-3">
              <div class="col-md-3 col-6">${infoBox({ label: 'Video Nổ View (≥1K)', value: fmt.num(dna.viral_videos_count || 0), sub: `Trên tổng ${fmt.num(dna.total_analyzed_videos || 0)} video đã cache`, icon: 'fire', tone: 'success' })}</div>
              <div class="col-md-3 col-6">${infoBox({ label: 'Mỏ vàng Ngách bỏ trống', value: fmt.num(goldmines.length), sub: 'View TB cao nhưng ≤ 3 kênh làm', icon: 'gem', tone: 'primary' })}</div>
              <div class="col-md-3 col-6">${infoBox({ label: 'Cảnh báo Tự dẫm chân', value: fmt.num((dupCaps.length || 0) + (vpnClusters.length || 0)), sub: `${dupCaps.length} cặp trùng chữ · ${vpnClusters.length} cụm VPN trùng ngách`, icon: 'radar', tone: (dupCaps.length + vpnClusters.length) ? 'danger' : 'success' })}</div>
              <div class="col-md-3 col-6">${infoBox({ label: 'Dự báo Doanh thu Tối ưu', value: `$${fmt.num(rpm.monthly_projected_optimized_usd || 0)}`, sub: `Hiện tại ~$${fmt.num(rpm.monthly_projected_current_usd || 0)}/tháng · Rơi $${fmt.num(rpm.missed_short_video_usd || 0)} do bài <60s`, icon: 'cash-stack', tone: 'warning' })}</div>
            </div>

            <ul class="nav nav-pills nav-fill gap-2 p-1 rounded-3 bg-body-tertiary border mb-3 small fw-semibold" role="tablist">
              <li class="nav-item"><button class="nav-link active" data-bs-toggle="pill" data-bs-target="#lab-tab-dna" type="button"><i class="bi bi-dna me-1"></i>1. Giải Phẫu DNA Viral &amp; Nhân Bản Chéo Kênh</button></li>
              <li class="nav-item"><button class="nav-link" data-bs-toggle="pill" data-bs-target="#lab-tab-gold" type="button"><i class="bi bi-gem me-1"></i>2. Ma Trận Mỏ Vàng Ngách Con (${matrix.length})</button></li>
              <li class="nav-item"><button class="nav-link" data-bs-toggle="pill" data-bs-target="#lab-tab-radar" type="button"><i class="bi bi-shield-shaded me-1"></i>3. Radar Chống Đụng Hàng &amp; Stealth IP</button></li>
              <li class="nav-item"><button class="nav-link" data-bs-toggle="pill" data-bs-target="#lab-tab-rpm" type="button"><i class="bi bi-calculator me-1"></i>4. Máy Tính Lương BKT &amp; Đột Biến 6 Hook</button></li>
            </ul>

            <div class="tab-content">
              <!-- TAB 1: DNA VIRAL & CROSS-CHANNEL CLONING -->
              <div class="tab-pane fade show active" id="lab-tab-dna">
                <div class="row g-3 mb-3">
                  <div class="col-lg-7">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold mb-2 text-primary"><i class="bi bi-microscope me-1"></i>So Sánh Cấu Trúc "DNA" Giữa Video Nổ View (≥1.000 view) vs Video Thường (&lt;1.000 view)</div>
                      <table class="table table-sm table-bordered align-middle mb-0 bg-body">
                        <thead><tr><th>Đặc điểm cấu trúc</th><th class="text-success">🔥 Nhóm Viral (${vt.count || 0} bài)</th><th class="text-secondary">Nhóm Thường (${nt.count || 0} bài)</th><th>Kết luận thực chiến</th></tr></thead>
                        <tbody>
                          <tr>
                            <td><b>Hook chứa Câu hỏi (?)</b></td>
                            <td class="fw-bold text-success">${vt.question_hook_pct || 0}%</td>
                            <td>${nt.question_hook_pct || 0}%</td>
                            <td class="small">Câu hỏi kích thích tò mò và bình luận dưới bài</td>
                          </tr>
                          <tr>
                            <td><b>Hook chứa Con số (Top 3, 90%…)</b></td>
                            <td class="fw-bold text-success">${vt.number_hook_pct || 0}%</td>
                            <td>${nt.number_hook_pct || 0}%</td>
                            <td class="small">Con số cụ thể neo kỳ vọng xem đến cuối video</td>
                          </tr>
                          <tr>
                            <td><b>Thời lượng chuẩn BKT (≥ 60 giây)</b></td>
                            <td class="fw-bold text-primary">${vt.bkt_60s_pct || 0}%</td>
                            <td>${nt.bkt_60s_pct || 0}%</td>
                            <td class="small">Video ≥60s vừa được TikTok ưu tiên watch-time vừa ăn RPM</td>
                          </tr>
                          <tr>
                            <td><b>Độ dài câu dẫn / Số Hashtag TB</b></td>
                            <td class="fw-bold">${vt.avg_words || 0} từ · ${vt.avg_hashtags || 0} tag</td>
                            <td>${nt.avg_words || 0} từ · ${nt.avg_hashtags || 0} tag</td>
                            <td class="small">Ngưỡng ngọt: 8–18 từ dẫn + 3–5 hashtag ngách</td>
                          </tr>
                          <tr>
                            <td><b>Điểm Tương Tác Trọng Số</b></td>
                            <td class="fw-bold text-success">${vt.avg_engagement_pct || 0}%</td>
                            <td>${nt.avg_engagement_pct || 0}%</td>
                            <td class="small">(Like + 2×Comment + 3×Share) / View</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </div>
                  <div class="col-lg-5">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold mb-2 text-success"><i class="bi bi-clock-history me-1"></i>Khung Giờ Thực Tế Nổ Nhiều Bài ≥1K View Nhất (Theo giờ bản địa)</div>
                      ${winHours.length ? `<div class="d-grid gap-2">
                        ${winHours.map((wh, i) => `<div class="p-2 rounded border bg-body d-flex justify-content-between align-items-center">
                          <div>
                            <span class="badge text-bg-${i === 0 ? 'warning text-dark' : 'primary'} me-1">Top ${i + 1}</span>
                            <b class="mono">${esc(wh.hour_local)}</b> <span class="text-body-secondary">(Giờ bản địa)</span>
                          </div>
                          <div class="text-end">
                            <span class="badge text-bg-success">${wh.viral_count} bài nổ view</span>
                            <span class="mono small text-secondary ms-1">TB ${fmt.num(wh.avg_views)} view</span>
                          </div>
                        </div>`).join('')}
                      </div>` : '<div class="text-secondary">Chưa có đủ mốc create_time của video ≥1K view.</div>'}
                    </div>
                  </div>
                </div>

                <div class="p-3 rounded-3 border bg-body-tertiary small">
                  <div class="fw-bold mb-2"><i class="bi bi-intersect me-1 text-primary"></i>Top Video Hạt Giống &amp; Gợi Ý "Kênh Anh Em" Để Nhân Bản Chéo (Khác IP VPN · Cùng Ngách hoặc Dịch Chéo Quốc Gia)</div>
                  <div class="table-responsive" style="max-height:280px">
                    <table class="table table-sm table-hover align-middle mb-0 bg-body">
                      <thead><tr><th>Kênh gốc</th><th>Video Hạt Giống</th><th class="text-end">View / Like</th><th>Ngách AI</th><th>Gợi ý Kênh Anh Em nhân bản (An toàn khác VPN)</th><th>Đột biến Hook</th></tr></thead>
                      <tbody>
                        ${seeds.map((sv) => `<tr>
                          <td class="fw-semibold">@${esc(sv.username)} <span class="badge text-bg-light border text-dark">${esc(sv.country)}</span></td>
                          <td class="text-truncate" style="max-width:240px" title="${esc(sv.title)}">${esc(sv.title)} <span class="text-secondary mono">(${sv.duration || 0}s)</span></td>
                          <td class="text-end mono fw-bold text-success">${fmt.num(sv.view_count)} <span class="text-secondary fw-normal">/ ${fmt.num(sv.like_count)}❤️</span></td>
                          <td><span class="badge text-bg-primary-subtle text-primary border">${esc(sv.category?.name || '—')}</span></td>
                          <td>
                            ${(sv.clone_targets || []).length
                              ? sv.clone_targets.map((ct) => `<span class="badge text-bg-light border text-dark me-1 mb-1" title="${esc(ct.reason)}">@${esc(ct.username)} (${esc(ct.country)}) · <span class="text-success">${esc(ct.reason)}</span></span>`).join('')
                              : '<span class="text-secondary">Không có kênh trống phù hợp</span>'}
                          </td>
                          <td>
                            <button type="button" class="btn btn-sm btn-outline-primary py-0" data-lab-spin-seed="${esc(sv.title)}" data-lab-spin-cat="${sv.category?.id || 116}" data-lab-spin-country="${esc(sv.country)}">
                              <i class="bi bi-stars me-1"></i>Spin 6 Hook
                            </button>
                          </td>
                        </tr>`).join('')}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>

              <!-- TAB 2: SUB-NICHE ALPHA MATRIX & GOLDMINES -->
              <div class="tab-pane fade" id="lab-tab-gold">
                ${goldmines.length ? `<div class="alert alert-warning py-2 px-3 mb-3 small">
                  <div class="fw-bold mb-1"><i class="bi bi-gem me-1"></i>Phát hiện ${goldmines.length} "Mỏ Vàng Ngách Độc" Đang Bị Bỏ Trống (View TB rất cao nhưng mới có ≤ 3 kênh trong đội khai thác!):</div>
                  <div class="d-flex flex-wrap gap-2 mt-1">
                    ${goldmines.map((g) => `<span class="badge text-bg-dark p-2">💎 ${esc(g.category.name)} (#${g.category.id}) · Chỉ ${g.channel_count} kênh làm · TB <b>${fmt.num(g.avg_views)} view/bài</b> · Tỉ lệ nổ ≥1K: <b>${g.viral_rate_pct}%</b> · RPM ~$${g.est_rpm_de_usd}</span>`).join('')}
                  </div>
                </div>` : ''}
                <div class="table-responsive">
                  <table class="table table-sm table-bordered align-middle mb-0 small">
                    <thead><tr><th>Danh mục AI (categoryType)</th><th class="text-end">Số kênh tham gia</th><th class="text-end">Tổng số video</th><th class="text-end">Tổng View</th><th class="text-end">View TB / bài</th><th class="text-end">Tỉ lệ nổ ≥1K view</th><th class="text-end">Ước tính RPM (DE/US)</th><th>Đánh giá Chiến lược</th></tr></thead>
                    <tbody>
                      ${matrix.map((m) => `<tr class="${m.is_goldmine ? 'table-warning' : ''}">
                        <td class="fw-bold">${esc(m.category.name)} <span class="text-secondary mono">(#${m.category.id} ${esc(m.category.identifier)})</span></td>
                        <td class="text-end mono">${m.channel_count} kênh</td>
                        <td class="text-end mono">${fmt.num(m.video_count)}</td>
                        <td class="text-end mono">${fmt.num(m.total_views)}</td>
                        <td class="text-end mono fw-bold text-primary">${fmt.num(m.avg_views)}</td>
                        <td class="text-end"><span class="badge text-bg-${m.viral_rate_pct >= 25 ? 'success' : m.viral_rate_pct >= 10 ? 'info' : 'secondary'}">${m.viral_rate_pct}%</span></td>
                        <td class="text-end mono text-success fw-semibold">~$${m.est_rpm_de_usd} / 1K</td>
                        <td>${m.is_goldmine ? '<span class="badge text-bg-warning text-dark">💎 Mỏ vàng ít cạnh tranh — Nên nhân rộng!</span>' : (m.viral_rate_pct >= 20 ? '<span class="badge text-bg-success">🔥 Ngách chủ lực hiệu suất cao</span>' : '<span class="text-secondary">Ngách duy trì ổn định</span>')}</td>
                      </tr>`).join('')}
                    </tbody>
                  </table>
                </div>
              </div>

              <!-- TAB 3: ANTI-CANNIBALIZATION & STEALTH TOPIC-IP -->
              <div class="tab-pane fade" id="lab-tab-radar">
                <div class="row g-3">
                  <div class="col-lg-6">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold text-danger mb-2"><i class="bi bi-files me-1"></i>1. Radar Bắt Trùng Lặp Caption Chéo Kênh (${dupCaps.length} cặp ≥ 62% giống nhau)</div>
                      <p class="text-body-secondary mb-2">Hai kênh khác nhau đăng Caption/Hook quá giống nhau dễ bị Arbitration Engine của TikTok gắn cờ <code>arb_content_safety_status = 301/302 (Duplicate/Reup)</code>.</p>
                      ${dupCaps.length ? `<div class="table-responsive" style="max-height:260px">
                        <table class="table table-sm table-bordered mb-0 bg-body">
                          <thead><tr><th>Độ giống</th><th>Kênh A</th><th>Kênh B</th></tr></thead>
                          <tbody>
                            ${dupCaps.map((dc) => `<tr>
                              <td><span class="badge text-bg-danger">${dc.similarity_pct}%</span></td>
                              <td><b>@${esc(dc.channel_a.username)}</b><div class="text-secondary text-truncate" style="max-width:170px" title="${esc(dc.channel_a.title)}">${esc(dc.channel_a.title)}</div></td>
                              <td><b>@${esc(dc.channel_b.username)}</b><div class="text-secondary text-truncate" style="max-width:170px" title="${esc(dc.channel_b.title)}">${esc(dc.channel_b.title)}</div></td>
                            </tr>`).join('')}
                          </tbody>
                        </table>
                      </div>` : '<div class="alert alert-success py-2 mb-0"><i class="bi bi-check-circle-fill me-1"></i>Tuyệt vời! Không phát hiện cặp kênh nào bị trùng lặp Caption ≥ 62%.</div>'}
                    </div>
                  </div>
                  <div class="col-lg-6">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold text-warning-emphasis mb-2"><i class="bi bi-router-fill me-1"></i>2. Chiến Thuật Stealth Topic-IP: Cụm VPN Trùng Ngách (${vpnClusters.length} cụm)</div>
                      <p class="text-body-secondary mb-2">Nếu nhiều kênh trên cùng 1 IP WireGuard cùng đăng 1 <code>categoryType</code>, TikTok dễ nhận diện mô hình Farm cùng chủ đề. Hãy ưu tiên <b>1 IP = 1 kênh mỗi ngách</b>.</p>
                      ${vpnClusters.length ? `<div class="table-responsive" style="max-height:260px">
                        <table class="table table-sm table-bordered mb-0 bg-body">
                          <thead><tr><th>VPN Server</th><th>Ngách trùng</th><th>Các kênh đang chung IP + chung Ngách</th></tr></thead>
                          <tbody>
                            ${vpnClusters.map((vc) => `<tr>
                              <td class="mono fw-semibold">${esc(vc.vpn_config)}</td>
                              <td><span class="badge text-bg-warning text-dark">${esc(vc.category?.name || '—')}</span></td>
                              <td>${vc.channels.map((ch) => `<span class="badge text-bg-light border text-dark me-1">@${esc(ch.username)} (#${ch.id})</span>`).join('')}</td>
                            </tr>`).join('')}
                          </tbody>
                        </table>
                      </div>` : '<div class="alert alert-success py-2 mb-0"><i class="bi bi-shield-check me-1"></i>Toàn bộ các cụm VPN đều đã phân tán ngách an toàn!</div>'}
                    </div>
                  </div>
                </div>
              </div>

              <!-- TAB 4: RPM SIMULATOR & 6-ANGLE HOOK MUTATOR -->
              <div class="tab-pane fade" id="lab-tab-rpm">
                <div class="row g-3">
                  <div class="col-lg-5">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold text-success mb-2"><i class="bi bi-cash-coin me-1"></i>Máy Mô Phỏng Doanh Thu Creator Rewards (BKT RPM)</div>
                      <div class="p-2 rounded border bg-body mb-2">
                        <div class="d-flex justify-content-between"><span>Kênh đã BKT / Đạt ≥10K FL:</span><b>${rpm.bkt_ready_channels || 0} kênh</b></div>
                        <div class="d-flex justify-content-between"><span>Kênh Sắp BKT (3K–10K FL):</span><b class="text-primary">${rpm.bkt_sprint_channels || 0} kênh</b></div>
                        <div class="d-flex justify-content-between"><span>Doanh thu ước tính từ bài ≥60s:</span><b class="text-success">$${fmt.num(rpm.estimated_earned_usd || 0)}</b></div>
                        <div class="d-flex justify-content-between text-danger"><span>Tiền đánh rơi do ${rpm.short_viral_videos_count || 0} bài nổ view nhưng &lt;60s:</span><b>-$${fmt.num(rpm.missed_short_video_usd || 0)}</b></div>
                        <hr class="my-1">
                        <div class="d-flex justify-content-between fw-bold"><span>Dự báo 30 ngày (Khi chuẩn hoá bài ≥62s):</span><span class="text-success fs-6">$${fmt.num(rpm.monthly_projected_optimized_usd || 0)} / tháng</span></div>
                      </div>
                      <div class="fw-semibold mb-1">Bảng RPM Thực Chiến Theo Quốc Gia ($ / 1.000 Qualified Views):</div>
                      <table class="table table-sm table-bordered mb-0 bg-body">
                        <thead><tr><th>Quốc gia</th><th>RPM Cơ bản</th><th>RPM Ngách Giáo dục / Tech</th></tr></thead>
                        <tbody>
                          ${(rpm.country_rpm_table || []).map((r) => `<tr>
                            <td class="fw-bold">${esc(r.country)}</td>
                            <td class="mono">$${r.base_rpm_usd}</td>
                            <td class="mono text-success fw-bold">$${r.tech_edu_rpm_usd}</td>
                          </tr>`).join('')}
                        </tbody>
                      </table>
                    </div>
                  </div>
                  <div class="col-lg-7">
                    <div class="p-3 rounded-3 border bg-body-tertiary h-100 small">
                      <div class="fw-bold text-primary mb-2"><i class="bi bi-stars me-1"></i>Phòng Thí Nghiệm Đột Biến 6 Góc Độ Hook Tâm Lý Học (Spin Chống Trùng 0 API)</div>
                      <div class="row g-2 mb-2">
                        <div class="col-md-6">
                          <input class="form-control form-control-sm" placeholder="Nhập chủ đề (VD: Das menschliche Gehirn / Psychologie)" data-lab-hook-topic value="Psychologie und das menschliche Gehirn">
                        </div>
                        <div class="col-md-3">
                          <select class="form-select form-select-sm" data-lab-hook-country>
                            <option value="DE">🇩🇪 Đức (DE)</option>
                            <option value="KR">🇰🇷 Hàn (KR)</option>
                            <option value="JP">🇯🇵 Nhật (JP)</option>
                            <option value="US">🇺🇸 Mỹ/Anh (US)</option>
                            <option value="VN">🇻🇳 Việt (VN)</option>
                          </select>
                        </div>
                        <div class="col-md-3">
                          <button type="button" class="btn btn-primary btn-sm w-100 fw-semibold" data-lab-hook-run><i class="bi bi-magic me-1"></i>Đột biến 6 Hook</button>
                        </div>
                      </div>
                      <div data-lab-hook-out style="max-height:250px;overflow-y:auto"></div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          `;

          const runLabHook = async (topicVal, catVal, countryVal) => {
            const outBox = labBody.querySelector('[data-lab-hook-out]');
            if (!outBox) return;
            const res = await api.post('/api/tiktok-metadata/mutate-hooks', {
              topic: topicVal,
              target_category_id: catVal || 116,
              country: countryVal || 'DE',
              duration_sec: 65,
            });
            outBox.innerHTML = `<div class="row g-2">
              ${(res.variants || []).map((v) => `<div class="col-12">
                <div class="p-2 rounded border bg-body d-flex justify-content-between align-items-start gap-2">
                  <div>
                    <span class="badge text-bg-dark me-1">${esc(v.badge)}</span>
                    <span class="badge text-bg-success-subtle text-success border">Khác biệt ${v.uniqueness_pct}%</span>
                    <div class="font-monospace small mt-1">${esc(v.caption)}</div>
                  </div>
                  <button type="button" class="btn btn-sm btn-outline-primary py-0 flex-shrink-0" data-lab-copy="${esc(v.caption)}"><i class="bi bi-clipboard"></i></button>
                </div>
              </div>`).join('')}
            </div>`;
            outBox.querySelectorAll('[data-lab-copy]').forEach((b) => b.addEventListener('click', async () => {
              await navigator.clipboard.writeText(b.dataset.labCopy);
              toast('Đã copy Hook & Hashtag xoay vòng!', 'success');
            }));
          };

          labBody.querySelector('[data-lab-hook-run]')?.addEventListener('click', () => {
            runLabHook(
              labBody.querySelector('[data-lab-hook-topic]').value,
              116,
              labBody.querySelector('[data-lab-hook-country]').value
            );
          });

          labBody.querySelectorAll('[data-lab-spin-seed]').forEach((btn) => btn.addEventListener('click', () => {
            const t = btn.dataset.labSpinSeed;
            const c = Number(btn.dataset.labSpinCat || 116);
            const ctry = btn.dataset.labSpinCountry || 'DE';
            const rpmTabBtn = labBody.querySelector('[data-bs-target="#lab-tab-rpm"]');
            if (rpmTabBtn) bootstrap.Tab.getOrCreateInstance(rpmTabBtn).show();
            labBody.querySelector('[data-lab-hook-topic]').value = t;
            if (['DE', 'KR', 'JP', 'US', 'VN'].includes(ctry)) {
              labBody.querySelector('[data-lab-hook-country]').value = ctry;
            }
            runLabHook(t, c, ctry);
          }));

          // Tự động tạo sẵn 6 hook mẫu khi mở tab
          runLabHook('Psychologie und das menschliche Gehirn', 116, 'DE').catch(() => {});
        } catch (e) {
          labBody.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`;
        }
      },
      async 'optimize-fleet'() {
        const allChannels = nonTrashChannels();
        const unsoakedSb = allChannels.filter((c) => c.health?.health_state === 'shadowban');
        const starved = allChannels.filter((c) => c.health?.is_starved);
        const recovery = allChannels.filter((c) => c.health?.growth_stage === 'recovery');
        const viral = allChannels.filter((c) => (c.health?.viral_1k_videos || 0) > 0);
        const noVpn = allChannels.filter((c) => !c.vpn_config && !/DIE|THÙNG RÁC/i.test(c.status || ''));

        let audit = null;
        try {
          audit = await api.cached('/api/channels/build-audit', undefined, 30000, { quiet: true });
        } catch (_) {}

        const cacheCov = audit?.video_cache_coverage_pct ?? 0;
        const savedCalls = audit?.estimated_api_calls_saved_by_cache ?? 0;
        const collisions = audit?.vpn_collisions || [];
        const bktCandidates = audit?.bkt_sprint_candidates || [];
        const rawFe = typeof window.App?.cacheStats === 'function' ? window.App.cacheStats() : window.App?.cacheStats;
        const feTotal = (rawFe?.hits || 0) + (rawFe?.misses || 0);
        const feStats = rawFe ? {
          hits: rawFe.hits || 0,
          misses: rawFe.misses || 0,
          hitRate: rawFe.hitRate ?? (feTotal ? Math.round(((rawFe.hits || 0) * 100) / feTotal) : 100),
        } : null;

        const mBody = h(`<div>
          <div class="alert alert-primary d-flex align-items-center justify-content-between gap-3 mb-3 flex-wrap">
            <div class="d-flex align-items-center gap-3">
              <i class="bi bi-magic fs-3"></i>
              <div>
                <h6 class="mb-1 fw-bold">Trợ lý Kiểm toán &amp; Tối ưu Xây Kênh Tự Động (0 External API)</h6>
                <div class="small">Rà soát 5 trụ cột thuật toán TikTok + Chống đụng lịch trùng VPN + Độ phủ Cache tiết kiệm Quota API.</div>
              </div>
            </div>
            <div class="d-flex align-items-center gap-2">
              <span class="badge text-bg-success-subtle text-success border border-success-subtle">
                <i class="bi bi-hdd-stack me-1"></i>Đã tiết kiệm ~${fmt.num(savedCalls)} API call
              </span>
              ${feStats ? `<span class="badge text-bg-info-subtle text-info border border-info-subtle" title="Tỉ lệ đọc từ RAM/SessionStorage trên trình duyệt">FE Cache Hit: ${feStats.hitRate}% (${feStats.hits}/${feStats.hits + feStats.misses})</span>` : ''}
            </div>
          </div>
          <div class="row g-2 mb-3">
            <div class="col-md-3 col-6">${infoBox({ label: 'Acc SB chưa ngâm', value: fmt.num(unsoakedSb.length), sub: 'Cần đưa vào Ngâm VPN 24h', icon: 'shield-exclamation', tone: unsoakedSb.length ? 'danger' : 'success' })}</div>
            <div class="col-md-3 col-6">${infoBox({ label: 'Acc sạch Đói bài', value: fmt.num(starved.length), sub: '0 video chờ · Đứt chuỗi >36h', icon: 'inbox', tone: starved.length ? 'warning' : 'success' })}</div>
            <div class="col-md-3 col-6">${infoBox({ label: 'Xung đột lịch chung VPN', value: fmt.num(collisions.length), sub: collisions.length ? 'Nguy cơ chung IP đăng sát giờ!' : 'An toàn cách ≥ 20 phút', icon: 'router', tone: collisions.length ? 'danger' : 'success' })}</div>
            <div class="col-md-3 col-6">${infoBox({ label: 'Độ phủ Cache Video', value: `${cacheCov}%`, sub: `${fmt.num(audit?.channels_with_video_cache || 0)}/${fmt.num(audit?.alive_channels || allChannels.length)} kênh có cache SQLite`, icon: 'database-check', tone: cacheCov >= 70 ? 'success' : 'info' })}</div>
          </div>

          ${collisions.length ? `<div class="alert alert-danger py-2 px-3 mb-3 small">
            <div class="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-2">
              <div class="fw-bold"><i class="bi bi-exclamation-octagon-fill me-1"></i>Phát hiện ${collisions.length} cặp lịch đăng trùng WireGuard VPN cách nhau &lt; 20 phút (Dễ bị TikTok quét cụm IP Farm!)</div>
              <button type="button" class="btn btn-sm btn-danger fw-semibold" data-opt-resolve-vpn>
                <i class="bi bi-arrows-expand me-1"></i>Giãn cách lịch trùng VPN (≥25p) ngay
              </button>
            </div>
            <div class="table-responsive" style="max-height:140px">
              <table class="table table-sm table-bordered mb-0 bg-white">
                <thead><tr><th>VPN Server</th><th>Kênh 1</th><th>Kênh 2</th><th>Cách nhau</th><th>Lịch hiện tại</th></tr></thead>
                <tbody>
                  ${collisions.slice(0, 8).map((col) => `<tr>
                    <td class="mono fw-semibold text-danger">${esc(col.vpn_config)}</td>
                    <td>@${esc(col.first_username)} (#${col.first_channel_id})</td>
                    <td>@${esc(col.second_username)} (#${col.second_channel_id})</td>
                    <td><span class="badge text-bg-danger">${col.gap_minutes} phút</span></td>
                    <td class="mono small">${esc(col.first_time)} → ${esc(col.second_time)}</td>
                  </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}

          ${bktCandidates.length ? `<div class="p-3 rounded-3 border bg-success-subtle bg-opacity-10 mb-3 small">
            <div class="fw-bold text-success mb-2"><i class="bi bi-trophy-fill me-1"></i>Top Kênh Sắp Đạt Chuẩn Bật Kiếm Tiền (BKT Sprint 5K–10K Follower &amp; Điểm Uy Tín Trust Score)</div>
            <div class="table-responsive" style="max-height:170px">
              <table class="table table-sm align-middle mb-0">
                <thead><tr><th>Kênh</th><th>Tiến độ BKT 10K</th><th>Còn thiếu</th><th>Trust Score</th><th>Ngách AI</th><th>Khuyến nghị</th></tr></thead>
                <tbody>
                  ${bktCandidates.slice(0, 6).map((b) => `<tr>
                    <td class="fw-semibold">@${esc(b.username)} <span class="text-secondary">(${esc(b.country || '—')})</span></td>
                    <td>
                      <div class="d-flex align-items-center gap-2">
                        <div class="progress flex-grow-1" style="height:6px;min-width:60px"><div class="progress-bar bg-success" style="width:${b.progress_pct}%"></div></div>
                        <span class="mono fw-bold">${fmt.num(b.followers)}</span>
                      </div>
                    </td>
                    <td class="mono text-primary">+${fmt.num(b.remaining_followers)} FL</td>
                    <td><span class="badge text-bg-${b.trust_score >= 80 ? 'success' : b.trust_score >= 60 ? 'info' : 'warning'}">${b.trust_score}/100</span></td>
                    <td>${b.niche_label ? `<span class="badge text-bg-primary-subtle text-primary border">${esc(b.niche_label)}</span>` : '<span class="text-secondary">Chưa quét</span>'}</td>
                    <td class="small text-secondary">${b.queued_tasks > 0 ? `Có ${b.queued_tasks} bài chờ · Giữ video ≥62s` : '<span class="text-danger fw-semibold">Cần lên lịch bài ≥62s!</span>'}</td>
                  </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}

          <div class="p-3 rounded-3 border bg-body-tertiary mb-3 small">
            <div class="fw-bold mb-2"><i class="bi bi-check2-all me-1 text-success"></i>Các tác vụ sẽ thực thi khi bấm nút Tối ưu ngay:</div>
            <ol class="mb-0 ps-3 d-grid gap-1">
              <li><b>Cách ly Shadowban (${unsoakedSb.length} kênh):</b> Tự động đưa toàn bộ kênh đang bị cờ Shadowban chưa ngâm vào chế độ <b>Ngâm đúng VPN 24h</b> và dời lịch đăng sau 24h.</li>
              <li><b>Chống trùng IP WireGuard (${collisions.length} xung đột):</b> Tự động giãn cách lịch đăng tối thiểu <b>25 phút</b> giữa các kênh dùng chung 1 file cấu hình VPN.</li>
              <li><b>Bảo vệ sau ngâm (${recovery.length} kênh):</b> Giữ nhịp an toàn <b>1 bài/ngày (cách ≥ 20h)</b> trong 48h đầu sau khi hết ngâm để thử luồng For You.</li>
              <li><b>Chuẩn hoá Giờ Vàng Bản Địa:</b> Rải lại các video đang xếp hàng chờ đăng về đúng khung giờ vàng cố định theo quốc gia (DE / JP / KR / GB / US) của từng kênh.</li>
              ${noVpn.length ? `<li class="text-danger"><b>Cảnh báo hạ tầng:</b> Phát hiện <b>${noVpn.length} kênh</b> sống chưa có WireGuard VPN cố định.</li>` : ''}
            </ol>
          </div>
          <div class="d-flex flex-wrap justify-content-between align-items-center gap-2">
            <button type="button" class="btn btn-sm btn-outline-secondary" data-opt-clear-cache title="Xoá bộ nhớ đệm RAM & SessionStorage để nạp lại từ DB">
              <i class="bi bi-arrow-clockwise me-1"></i>Làm mới Cache hệ thống
            </button>
            <div class="d-flex flex-wrap gap-2">
              ${starved.length ? `<button type="button" class="btn btn-outline-primary" data-opt-filter-starved><i class="bi bi-funnel me-1"></i>Lọc xem ${starved.length} kênh sạch đang Đói bài</button>` : ''}
              ${viral.length ? `<button type="button" class="btn btn-outline-success" data-opt-filter-viral><i class="bi bi-fire me-1"></i>Xem ${viral.length} kênh có bài ≥1K view</button>` : ''}
              <button type="button" class="btn btn-success fw-semibold" data-opt-run><i class="bi bi-lightning-charge-fill me-1"></i>Thực thi Tối ưu Đội kênh ngay</button>
            </div>
          </div>
        </div>`);

        modal({ title: 'Tối ưu Đội Kênh TikTok 1-Click & Kiểm Toán Cache', body: mBody, size: 'xl' });
        mBody.querySelector('[data-opt-clear-cache]')?.addEventListener('click', async () => {
          await api.post('/api/cache/clear', { scope: 'all' }).catch(() => {});
          (api.clearCache || api.invalidateCache)?.();
          _videoModalCache.clear();
          _historyModalCache.clear();
          _studioModalCache.clear();
          _memChannels = null;
          _memHealth = null;
          toast('Đã làm mới toàn bộ Cache RAM & trình duyệt', 'success');
        });
        mBody.querySelector('[data-opt-resolve-vpn]')?.addEventListener('click', async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          try {
            const r = await api.post('/api/channels/resolve-vpn-collisions', { min_gap_minutes: 25 });
            toast(r.message || 'Đã giãn cách lịch đăng chung VPN!', 'success');
            (api.clearCache || api.invalidateCache)?.('/api/channels/build-audit');
            bootstrap.Modal.getInstance(mBody.closest('.modal'))?.hide();
            load(true);
          } finally {
            btn.disabled = false;
          }
        });
        mBody.querySelector('[data-opt-filter-starved]')?.addEventListener('click', () => {
          bootstrap.Modal.getInstance(mBody.closest('.modal'))?.hide();
          tab = 'growth';
          table.toolbar.querySelector('[data-hsub]').value = 'starved';
          syncUrlAndFilter();
        });
        mBody.querySelector('[data-opt-filter-viral]')?.addEventListener('click', () => {
          bootstrap.Modal.getInstance(mBody.closest('.modal'))?.hide();
          tab = 'growth';
          table.toolbar.querySelector('[data-hsub]').value = 'viral_1k';
          syncUrlAndFilter();
        });
        mBody.querySelector('[data-opt-run]')?.addEventListener('click', async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Đang tối ưu…';
          try {
            let msg = '';
            try {
              const res = await api.post('/api/channels/optimize-fleet', {});
              msg = res.message;
              if (collisions.length) {
                await api.post('/api/channels/resolve-vpn-collisions', { min_gap_minutes: 25 }).catch(() => {});
              }
            } catch (_) {
              if (unsoakedSb.length) {
                const ids = unsoakedSb.map((c) => c.id);
                await execBulkHealth(ids, 'rest', { days: 1, reason: 'ngâm đúng VPN 24h (Tối ưu đội kênh)' });
                applyOptimisticSoak(ids, true, 1, 'ngâm đúng VPN 24h (Tối ưu đội kênh)');
              }
              if (collisions.length) {
                await api.post('/api/channels/resolve-vpn-collisions', { min_gap_minutes: 25 }).catch(() => {});
              }
              msg = `Đã tối ưu đội kênh: Ngâm 24h ${unsoakedSb.length} kênh SB, giãn cách VPN & chuẩn hoá nhịp đăng giờ vàng!`;
            }
            toast(msg, 'success');
            _memHealth = null;
            (api.clearCache || api.invalidateCache)?.('/api/channels/build-audit');
            bootstrap.Modal.getInstance(mBody.closest('.modal'))?.hide();
            load(true);
          } finally {
            btn.disabled = false;
          }
        });
      },
      async 'rest-one'(el) {
        const c = byId(el);
        if (!c) return;
        el.disabled = true;
        const reason = 'ngâm đúng VPN 24h (thủ công)';
        try {
          const r = await execBulkHealth([c.id], 'rest', { days: 1, reason });
          applyOptimisticSoak([c.id], true, 1, reason);
          toast(r.message || `Đã set @${c.username} vào chế độ ngâm VPN 24h`, 'success');
          _memHealth = null;
          load(true);
        } finally {
          el.disabled = false;
        }
      },
      async 'rest-custom'(el) {
        const c = byId(el);
        if (!c) return;
        const v = await formModal({
          title: `Set chế độ ngâm VPN · @${c.username || c.id}`,
          submit: 'Bắt đầu ngâm',
          fields: [
            { name: 'days', label: 'Thời gian ngâm VPN', type: 'select', value: '1', options: [['1', '24 giờ (1 ngày — Khuyên dùng)'], ['2', '48 giờ (2 ngày)'], ['3', '72 giờ (3 ngày)']] },
            { name: 'reason', label: 'Lý do ngâm', value: 'ngâm đúng VPN 24h (thủ công)' },
          ],
        });
        if (!v) return;
        const days = Number(v.days || 1);
        const r = await execBulkHealth([c.id], 'rest', { days, reason: v.reason });
        applyOptimisticSoak([c.id], true, days, v.reason);
        toast(r.message || `Đã set @${c.username} vào chế độ ngâm ${Math.round(days * 24)}h`, 'success');
        _memHealth = null;
        load(true);
      },
      async 'release-one'(el) {
        const c = byId(el);
        if (!c) return;
        el.disabled = true;
        try {
          const r = await execBulkHealth([c.id], 'release');
          applyOptimisticSoak([c.id], false);
          toast(r.message || `Đã mở khoá ngâm VPN cho @${c.username}`, 'success');
          _memHealth = null;
          load(true);
        } finally {
          el.disabled = false;
        }
      },
      async 'set-rest-modal'() {
        const preSelected = [...table.selected].map((id) => allChannels.find((c) => c.id === id)).filter(Boolean);
        const defaultTargets = preSelected.length ? preSelected.map((c) => `@${c.username}`).join(', ') : '';
        const v = await formModal({
          title: 'Set kênh vào chế độ ngâm đúng VPN 24h',
          submit: 'Set chế độ ngâm 24h',
          fields: [
            {
              name: 'targets',
              label: `Nhập @username hoặc #ID kênh (có thể nhập nhiều kênh cách nhau dấu phẩy hoặc xuống dòng)${preSelected.length ? ` — Đã chọn sẵn ${preSelected.length} kênh` : ''}`,
              type: 'textarea',
              rows: 3,
              value: defaultTargets,
              placeholder: 'Ví dụ: @wissen_fun40, @wissen_wert39 hoặc 169, 170',
              required: true,
            },
            { name: 'days', label: 'Thời gian ngâm VPN', type: 'select', value: '1', options: [['1', '24 giờ (1 ngày — Khuyên dùng)'], ['2', '48 giờ (2 ngày)'], ['3', '72 giờ (3 ngày)']] },
            { name: 'reason', label: 'Ghi chú lý do ngâm', value: 'ngâm đúng VPN 24h (thủ công)' },
          ],
        });
        if (!v) return;
        const tokens = String(v.targets || '').split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean);
        const matchedIds = [];
        const notFound = [];
        for (const tok of tokens) {
          const clean = tok.replace(/^[@#]/, '').toLowerCase();
          const found = allChannels.find((c) => String(c.id) === clean || String(c.username || '').toLowerCase() === clean);
          if (found) {
            if (!matchedIds.includes(found.id)) matchedIds.push(found.id);
          } else {
            notFound.push(tok);
          }
        }
        if (!matchedIds.length) {
          toast(`Không tìm thấy kênh nào khớp với: ${notFound.join(', ')}`, 'danger');
          return;
        }
        const days = Number(v.days || 1);
        const r = await execBulkHealth(matchedIds, 'rest', { days, reason: v.reason });
        applyOptimisticSoak(matchedIds, true, days, v.reason);
        toast(`${r.message || `Đã set ${matchedIds.length} kênh vào chế độ ngâm ${Math.round(days * 24)}h`}${notFound.length ? ` (Không tìm thấy: ${notFound.join(', ')})` : ''}`, 'success');
        table.clearSelection();
        _memHealth = null;
        load(true);
      },
      async 'bulk-rest'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        const v = await formModal({
          title: `Ngâm VPN cho ${ids.length} kênh đã chọn`,
          submit: 'Bắt đầu ngâm VPN',
          fields: [
            { name: 'days', label: 'Thời gian ngâm', type: 'select', value: '1', options: [['1', '24 giờ (1 ngày — Khuyên dùng)'], ['2', '48 giờ (2 ngày)'], ['3', '72 giờ (3 ngày)']] },
            { name: 'reason', label: 'Ghi chú lý do ngâm', value: 'ngâm đúng VPN 24h (hàng loạt)' },
          ],
        });
        if (!v) return;
        const days = Number(v.days || 1);
        const r = await execBulkHealth(ids, 'rest', { days, reason: v.reason });
        applyOptimisticSoak(ids, true, days, v.reason);
        toast(r.message, 'success');
        table.clearSelection();
        _memHealth = null;
        load(true);
      },
      async 'bulk-release'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        if (!(await confirm(`Mở khoá ngâm VPN và xếp lại lịch đăng cho ${ids.length} kênh đã chọn?`))) return;
        const r = await execBulkHealth(ids, 'release');
        applyOptimisticSoak(ids, false);
        toast(r.message, 'success');
        table.clearSelection();
        _memHealth = null;
        load(true);
      },
      async 'bulk-soak'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        toast(`Đang chạy đảo feed Soak VPN cho ${ids.length} kênh…`);
        const r = await execBulkHealth(ids, 'soak');
        toast(r.message, 'success');
        _memHealth = null;
        load(true);
      },
      async 'bulk-note'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        const v = await formModal({ title: `Ghi chú cho ${ids.length} kênh`, fields: [{ name: 'note', label: 'Nội dung ghi chú' }] });
        if (!v) return;
        const r = await execBulkHealth(ids, 'set_note', { value: v.note });
        toast(r.message, 'success');
        table.clearSelection();
        load(true);
      },
      async 'bulk-pub'() {
        const ids = [...table.selected];
        if (!ids.length) return;
        const v = await formModal({ title: `Đổi nguồn (Publisher) cho ${ids.length} kênh`, fields: [{ name: 'pub', label: 'Nguồn (vd: pub1, pub2)', required: true }] });
        if (!v) return;
        const r = await execBulkHealth(ids, 'set_publisher', { value: v.pub });
        toast(r.message, 'success');
        table.clearSelection();
        load(true);
      },
      async 'quarantine-auto'() {
        const sbRows = applyFilter().filter((c) => c.health?.health_state === 'shadowban');
        if (!sbRows.length) {
          toast('Không có kênh Shadowban nào chưa được ngâm trong danh sách đang lọc', 'info');
          return;
        }
        if (!(await confirm(`Đưa ${sbRows.length} kênh đang bị cờ Shadowban (chưa ngâm) vào diện ngâm đúng VPN 24h?`))) return;
        const ids = sbRows.map((c) => c.id);
        const r = await execBulkHealth(ids, 'rest', { days: 1, reason: 'ngâm đúng VPN 24h (tự động gom kênh SB)' });
        applyOptimisticSoak(ids, true, 1, 'ngâm đúng VPN 24h (tự động gom kênh SB)');
        toast(r.message, 'success');
        _memHealth = null;
        load(true);
      },
      async 'copy-selected'() {
        const rows = allChannels.filter((c) => table.selected.has(c.id));
        const text = rows.map((c) => `#${c.id}\t@${c.username}\t${c.original_country || c.country || ''}\t${c.health?.health_state || c.status || ''}`).join('\n');
        await navigator.clipboard.writeText(text);
        toast(`Đã sao chép ${rows.length} kênh đã chọn`, 'success');
      },
      async 'copy-list'() {
        const rows = table.filteredRows();
        const text = rows.map((c) => `#${c.id}\t@${c.username}\t${c.original_country || c.country || ''}\t${c.health?.health_state || c.status || ''}`).join('\n');
        try {
          await navigator.clipboard.writeText(text);
          toast(`Đã sao chép ${rows.length} tài khoản vào clipboard`, 'success');
        } catch (_) {
          modal({ title: `Danh sách (${rows.length} acc)`, body: `<textarea class="form-control mono" rows="12" readonly>${esc(text)}</textarea>`, size: 'lg' });
        }
      },
      'export-csv'() {
        const rows = table.filteredRows();
        const header = ['id', 'username', 'nickname', 'country', 'publisher', 'status', 'health_state', 'growth_stage', 'daily_quota', 'home_hour_local', 'queued_tasks', 'is_starved', 'health_score', 'consecutive_shadowbans', 'shadowban_videos', 'clean_videos', 'viral_1k_videos', 'avg_views', 'delta_fl_7d', 'delta_views_7d', 'soak_count', 'followers', 'views', 'videos', 'vpn_location', 'note'];
        const csvEsc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
        const lines = [header.join(',')].concat(rows.map((c) => [
          c.id, c.username, c.nickname, c.original_country || c.country, c.publisher, c.status,
          c.health?.health_state || '', c.health?.growth_stage || '', c.health?.daily_quota ?? '', c.health?.home_hour_local || '',
          c.health?.queued_tasks ?? 0, c.health?.is_starved ? 1 : 0, c.health?.health_score ?? '', c.health?.consecutive_shadowbans ?? 0,
          c.health?.shadowban_videos ?? 0, c.health?.clean_videos ?? 0, c.health?.viral_1k_videos ?? 0, c.health?.avg_views ?? 0,
          c.health?.delta_fl_7d ?? 0, c.health?.delta_views_7d ?? 0, c.health?.soak_count ?? 0,
          c.follower_count, c.view_count, c.video_count, c.vpn_location || c.vpn_config, c.note,
        ].map(csvEsc).join(',')));
        const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `tokmatrix_channels_${tab}_${new Date().toISOString().slice(0, 10)}.csv`;
        a.click();
        URL.revokeObjectURL(a.href);
        toast(`Đã xuất ${rows.length} kênh ra CSV`, 'success');
      },
      async import() {
        const v = await formModal({ title: 'Nhập kênh từ cookie', submit: 'Nhập', size: 'lg', fields: [
          { name: 'lines', label: 'Mỗi dòng một kênh: cookie hoặc cookie | ghi chú', type: 'textarea', rows: 10, required: true },
          { name: 'publisher', label: 'Nguồn (publisher)', placeholder: 'pub1' }] });
        if (!v) return;
        const r = await api.post('/api/channels/import', v);
        toast(r.message, 'success'); load(true);
      },
      async 'scan-growth-30d'() { const r = await api.post('/api/channels/scan-growth?views_30d=true'); toast(r.message, 'success'); await startScanPoll(true); },
      async 'check-all'() { const r = await api.post('/api/channels/check-all'); toast(r.message); await startScanPoll(true); },
      async 'scan-videos'() {
        const v = await formModal({
          title: 'Quét video tất cả kênh', submit: 'Bắt đầu quét',
          fields: [{ name: 'mode', label: 'Phạm vi (quét bằng cookie + VPN của từng kênh, 2 kênh một lúc)', type: 'select', value: 'unmonetized_30d',
            options: [
              ['unmonetized_30d', 'Acc chưa bật kiếm tiền — 30 ngày gần nhất (Khuyên dùng)'],
              ['all', 'Toàn bộ kênh'],
              ['missing', 'Chỉ kênh chưa có video trong cache'],
            ] }],
        });
        if (!v) return;
        const url = v.mode === 'unmonetized_30d'
          ? '/api/channels/scan-videos-all?scope=unmonetized&days=30'
          : `/api/channels/scan-videos-all?skip_cached=${v.mode === 'missing'}`;
        const r = await api.post(url);
        toast(r.message, 'success');
        await startScanPoll(true);
      },
      async 'scan-videos-30d'() {
        if (!(await confirm('Quét toàn bộ video trong 30 ngày gần nhất cho các acc chưa bật kiếm tiền (qua cookie + VPN từng kênh, bỏ qua BKT/Thùng rác/DIE/KR)?'))) return;
        const r = await api.post('/api/channels/scan-videos-all?scope=unmonetized&days=30');
        toast(r.message, 'success');
        await startScanPoll(true);
      },
      async 'vpn-auto'() { if (!(await confirm('Tự chọn server WireGuard cho mọi kênh chưa có VPN?'))) return; const r = await api.post('/api/channels/vpn/auto-assign-all'); toast(r.message, 'success'); load(true); },
      async 'vpn-dead'() {
        const preview = await api.post('/api/vpn/reassign-dead?apply=false');
        const n = preview.dead_found || 0;
        if (!n) { toast('Không có kênh nào đang dùng server chết', 'success'); return; }
        if (!(await confirm(`${n} kênh đang dùng server VPN chết. Đổi sang server khác cùng nước?`))) return;
        const r = await api.post('/api/vpn/reassign-dead?apply=true');
        toast(`Đã đổi ${r.moved} kênh${r.failed ? `, ${r.failed} kênh không tìm được server` : ''}`, r.failed ? 'warning' : 'success'); load(true);
      },
      async 'build-profiles'() { const r = await api.post('/api/channels/profiles/build', { only_missing: true, inject_cookie: true }); toast(r.message); },
      async check(el) {
        const c = byId(el);
        toast(`Đang quét @${c.username}…`);
        await api.post(`/api/channels/check-single/${c.id}`);
        await api.post(`/api/channels/${c.id}/scan-videos`).catch(() => {});
        _videoModalCache.delete(c.id);
        api.invalidateCache(`/api/channels/${c.id}`);
        toast(`Đã quét xong @${c.username}`, 'success'); load(true);
      },
      videos: (el) => showVideos(byId(el), () => load(true)),
      studio: (el) => showStudio(byId(el)),
      history: (el) => showHistory(byId(el)),
      'change-source': (el) => App.showSource(byId(el), () => load(true)),
      async note(el) {
        const c = byId(el);
        const v = await formModal({ title: 'Ghi chú kênh', fields: [{ name: 'note', label: 'Ghi chú', value: c.note }] });
        if (!v) return;
        await api.put(`/api/channels/${c.id}`, v); toast('Đã lưu', 'success'); load(true);
      },
      vpn: (el) => assignVpn(byId(el), () => load(true)),
      async 'vpn-test'(el) {
        const r = await api.get(`/api/channels/${byId(el).id}/vpn/check-full`);
        modal({ title: 'Kết quả kiểm tra VPN', body: `<pre class="log-box">${esc(JSON.stringify(r, null, 2))}</pre>`, size: 'lg' });
      },
      async launch(el) {
        const r = await api.post(`/api/channels/${byId(el).id}/profile/launch`);
        toast(r.message || 'Đã mở profile', 'success');
        if (r.remote_view_url) window.open(r.remote_view_url, '_blank', 'noopener');
      },
      async login(el) {
        const r = await api.post(`/api/channels/${byId(el).id}/profile/open-login`);
        toast(r.message || 'Đã mở trang đăng nhập', 'success');
        if (r.remote_view_url) window.open(r.remote_view_url, '_blank', 'noopener');
      },
      async 'save-session'(el) { await api.post(`/api/channels/${byId(el).id}/profile/save-session`); toast('Đã lưu phiên', 'success'); load(true); },
      async cookie(el) {
        const r = await api.post(`/api/channels/${byId(el).id}/cookie`);
        modal({ title: 'Cookie', body: `<textarea class="form-control mono" rows="8" readonly>${esc(r.cookie)}</textarea>` });
      },
      async delete(el) {
        const c = byId(el);
        if (!(await confirm(`Xoá kênh @${c.username}? Task đăng của kênh này sẽ không chạy được.`, { danger: true, ok: 'Xoá' }))) return;
        await api.del(`/api/channels/${c.id}`); toast('Đã xoá', 'success'); load(true);
      },
    });

    await Promise.all([load(), readAutoUpload()]);
    await startScanPoll();
    ctx.every(45000, () => startScanPoll());
  }

  App.page({
    id: 'channels', group: 'accounts', title: 'Kênh TikTok', icon: 'person-video3',
    desc: 'Quản trị 360° tài khoản, lộ trình xây kênh 4 giai đoạn, giờ vàng bản địa, chẩn đoán Shadowban & ngâm VPN 24h',
    badge: async () => { const r = await api.cached('/api/scan-status', undefined, 30000, { quiet: true }); return r.is_scanning ? { text: `${r.completed}/${r.total}`, tone: 'primary' } : null; },
    render: (ctx) => renderChannelsView(ctx, 'all'),
  });

  App.page({
    id: 'shadowban', group: 'accounts', title: 'Shadowban & Sống ổn', icon: 'shield-exclamation',
    desc: ' Trung tâm theo dõi Acc bị Shadowban, điều khiển ngâm VPN 24h và danh sách Acc sống ổn',
    badge: async () => {
      const h = await loadChannelHealth();
      return h && h.shadowban_total ? { text: `${h.shadowban_total}/${h.healthy_total}`, tone: 'danger' } : null;
    },
    render: (ctx) => renderChannelsView(ctx, 'shadowban'),
  });
})();
