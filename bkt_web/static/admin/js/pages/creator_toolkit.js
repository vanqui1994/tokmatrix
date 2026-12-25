/* ==========================================================================
   TokMatrix Admin — Bắt Trend & Phóng Video (#/creator)
   Giao diện 3 Tab thân thiện + Trình soạn 4 bước + Xem trước điện thoại TikTok:
   - Tab 1 (Mặc định): 🚀 Soạn & Phóng Video (4 bước trực quan + Điện thoại xem trước)
   - Tab 2: 💡 Ý Tưởng Trend & Kịch Bản 65s (Gợi ý Phần 2 + Khung lời đọc 6 đoạn)
   - Tab 3: 🏆 Tiến Độ Bật Kiếm Tiền BKT (Theo dõi 10.000 Follow & 100.000 Views)
   ========================================================================== */
(() => {
  const { api, esc, fmt, toast, confirm, bindActions } = window.App;

  const COUNTRIES = [
    { id: 'ALL', label: 'Tất cả', flag: '🌍' },
    { id: 'DE', label: 'Đức', flag: '🇩🇪' },
    { id: 'KR', label: 'Hàn Quốc', flag: '🇰🇷' },
    { id: 'JP', label: 'Nhật Bản', flag: '🇯🇵' },
    { id: 'US', label: 'Mỹ', flag: '🇺🇸' },
    { id: 'VN', label: 'Việt Nam', flag: '🇻🇳' },
  ];

  const FLAGS = { DE: '🇩🇪', KR: '🇰🇷', JP: '🇯🇵', US: '🇺🇸', VN: '🇻🇳', GB: '🇬🇧', UK: '🇬🇧', FR: '🇫🇷' };

  const CATEGORIES = [
    { id: 117, name: 'Sức khỏe & Thể hình (117)' },
    { id: 116, name: 'Giáo dục & Kiến thức (116)' },
    { id: 111, name: 'Ẩm thực & Dinh dưỡng (111)' },
    { id: 118, name: 'Công nghệ & AI (118)' },
    { id: 113, name: 'Động vật & Thiên nhiên (113)' },
    { id: 100, name: 'Hoạt hình 2D/3D (100)' },
  ];

  const FRAMEWORKS = [
    { id: 'reverse_ranking', name: 'Xếp hạng ngược (Top 5 → Top 1 gây bất ngờ)' },
    { id: 'myth_buster', name: 'Bóc trần lầm tưởng phổ biến' },
    { id: 'versus_showdown', name: 'So sánh đối đầu (A vs B)' },
    { id: 'body_inside_journey', name: 'Hành trình bên trong cơ thể (0s → 24h)' },
    { id: 'mystery_3_layers', name: 'Giải mã 3 tầng bí ẩn' },
    { id: 'survival_protocol', name: 'Mẹo sinh tồn 60 giây' },
  ];

  const QUICK_TAGS = ['#fyp', '#viral', '#xuhuong', '#foryou', '#learnontiktok'];

  App.page({
    id: 'creator',
    group: 'publish',
    title: 'Bắt Trend & Phóng Video',
    desc: 'Chọn video, tối ưu Caption Hạng S và lên lịch đón khung giờ vàng của từng quốc gia',
    icon: 'rocket-takeoff-fill',
    badge: () => ({ text: 'MỚI', tone: 'primary' }),

    async render(ctx) {
      const state = {
        tab: ['launch', 'ideas', 'bkt'].includes(ctx.sub) ? ctx.sub : (ctx.params.tab || 'launch'),
        country: (ctx.params && ctx.params.country) || 'DE',
        categoryId: Number((ctx.params && ctx.params.cat) || 117),
        frameworkId: 'reverse_ranking',
        topic: 'Cơ chế tự làm sạch tế bào khi nhịn ăn gián đoạn 16 tiếng',
        durationSec: 65,
        radar: null,
        bktAudit: null,
        bktScan: null,
        bktFilter: 'ALL',
        videos: [],
        videoQuery: '',
        selectedVideo: null,
        selectedVideoPath: '',
        selectedChannels: new Set(),
        channelQuery: '',
        channelFilter: 'ready', // 'ready' | 'all'
        blueprint: null,
        score: null,
        showScoreDetail: false,
        showAdvanced: false,
        caption: '',
        hashtags: '',
        scheduleMode: 'prime_wave',
        staggerMinutes: 18,
        mutatePerChannel: true,
        mutateVideoHash: true,
        enforceNicheGuard: true,
        aiGenerated: false,
        lastDispatch: null,
      };

      const root = ctx.el || ctx.root;

      function targetCountry() {
        return state.country === 'ALL' ? 'DE' : state.country;
      }

      function evalNiche(ch) {
        const dom = Number(ch.dominant_category_id || 0);
        if (ch.is_new_untyped || dom <= 0) {
          return { ok: true, label: 'Kênh mới', tone: 'info' };
        }
        if (dom === Number(state.categoryId)) {
          return { ok: true, label: 'Đúng chủ đề', tone: 'success' };
        }
        return { ok: false, label: `Khác chủ đề (#${dom})`, tone: 'warning' };
      }

      // ------------------------------------------------------------------ Nạp dữ liệu
      async function fetchAll() {
        const [radar, bkt, lib] = await Promise.all([
          api.get('/api/creator/radar', { country: state.country }),
          api.get('/api/creator/bkt-audit', { country: state.country }),
          state.videos.length ? Promise.resolve({ videos: state.videos }) : api.get('/api/upload/library-videos').catch(() => ({ videos: [] })),
        ]);
        state.radar = radar;
        state.bktAudit = bkt;
        state.videos = (lib && lib.videos) || [];
        if (!state.selectedVideo && state.videos.length) {
          state.selectedVideo = state.videos[0];
          state.selectedVideoPath = state.videos[0].video_path;
        }
      }

      async function generateBlueprint(customTopic) {
        if (customTopic !== undefined) state.topic = customTopic;
        const bp = await api.post('/api/creator/script-blueprint', {
          topic: state.topic,
          country: targetCountry(),
          category_id: Number(state.categoryId || 117),
          framework_id: state.frameworkId,
          duration_sec: Number(state.durationSec || 65),
        });
        state.blueprint = bp;
        if (!state.caption.trim() || customTopic !== undefined) {
          state.caption = bp.recommended_caption || '';
        }
        if (!state.hashtags.trim() || customTopic !== undefined) {
          state.hashtags = bp.recommended_hashtags || '';
        }
        await refreshScore(false);
      }

      async function refreshScore(autoBoost = false) {
        const sc = await api.post('/api/creator/preflight-score', {
          caption: state.caption,
          hashtags: state.hashtags,
          duration_sec: Number(state.durationSec || 65),
          country: targetCountry(),
          target_category_id: Number(state.categoryId || 117),
          video_path: state.selectedVideoPath || null,
          auto_boost: Boolean(autoBoost),
        });
        state.score = sc;
        if (autoBoost && sc.boosted) {
          state.caption = sc.caption || state.caption;
          state.hashtags = sc.hashtags || state.hashtags;
          toast(`Đã tối ưu Caption & Hashtag lên Hạng ${sc.grade} (${sc.total_score}/100 điểm)!`, 'success');
        }
      }

      function autoSelectTopChannels(silent = false) {
        const chs = (state.radar && state.radar.prime_launch_channels) || [];
        state.selectedChannels.clear();
        const best = chs.filter((c) => c.ready_to_launch && evalNiche(c).ok).slice(0, 5);
        const fallback = best.length ? best : chs.filter((c) => c.ready_to_launch).slice(0, 3);
        fallback.forEach((c) => state.selectedChannels.add(c.channel_id));
        if (!silent) {
          toast(
            state.selectedChannels.size
              ? `Đã chọn ${state.selectedChannels.size} kênh khỏe & sẵn sàng đăng!`
              : 'Chưa có kênh nào rảnh và sẵn sàng trong thị trường này.',
            state.selectedChannels.size ? 'success' : 'warning'
          );
        }
      }

      // ------------------------------------------------------------------ Dựng khung trang
      function renderShell() {
        const clocks = (state.radar && state.radar.wave_clock) || [];
        const triggers = (state.radar && state.radar.viral_followup_triggers) || [];
        const bktSum = (state.bktAudit && state.bktAudit.summary) || {};

        root.innerHTML = `
          <!-- Thanh chuyển Tab + Chọn Quốc Gia -->
          <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
            <div class="tm-seg-tabs">
              <a href="#" class="tm-seg-tab ${state.tab === 'launch' ? 'active' : ''}" data-action="switch-tab" data-tab="launch">
                <i class="bi bi-rocket-takeoff-fill text-primary"></i>
                <span>1. Soạn & Phóng Video</span>
              </a>
              <a href="#" class="tm-seg-tab ${state.tab === 'ideas' ? 'active' : ''}" data-action="switch-tab" data-tab="ideas">
                <i class="bi bi-lightbulb-fill text-warning"></i>
                <span>2. Ý Tưởng & Kịch Bản 65s</span>
                ${triggers.length ? `<span class="badge rounded-pill text-bg-danger">${triggers.length} sóng</span>` : ''}
              </a>
              <a href="#" class="tm-seg-tab ${state.tab === 'bkt' ? 'active' : ''}" data-action="switch-tab" data-tab="bkt">
                <i class="bi bi-award-fill text-success"></i>
                <span>3. Tiến Độ Bật Kiếm Tiền (BKT)</span>
                ${bktSum.ready_to_apply_clean ? `<span class="badge rounded-pill text-bg-success">${bktSum.ready_to_apply_clean} đạt</span>` : ''}
              </a>
            </div>

            <div class="tm-country-strip">
              ${COUNTRIES.map((c) => `
                <button type="button" class="tm-country-pill ${state.country === c.id ? 'active' : ''}" data-action="pick-country" data-country="${c.id}">
                  <span>${c.flag}</span><span>${esc(c.label)}</span>
                </button>
              `).join('')}
              <button type="button" class="btn btn-sm btn-outline-secondary ms-1" data-action="refresh-all" title="Cập nhật dữ liệu">
                <i class="bi bi-arrow-clockwise"></i>
              </button>
            </div>
          </div>

          <!-- Dải Đồng Hồ Giờ Vàng 5 Quốc Gia (Gọn, dễ đọc trong 2 giây) -->
          <div class="row row-cols-2 row-cols-md-5 g-2 mb-3">
            ${clocks.map((c) => {
              const active = state.country === c.country;
              const isGolden = c.wave_state === 'GOLDEN_LAUNCH_WINDOW';
              const isPeak = c.wave_state === 'IN_PEAK_WAVE';
              const statusHtml = isGolden
                ? `<span class="badge text-bg-warning">🔥 Đang khung vàng đăng bài</span>`
                : isPeak
                  ? `<span class="badge text-bg-success">🌊 Đang giờ cao điểm</span>`
                  : `<span class="badge text-bg-light border text-body-secondary">⏰ Khung vàng sau ${c.recommended_post_in_minutes}p (${esc(c.recommended_post_local)})</span>`;
              return `
                <div class="col">
                  <div class="card h-100 mb-0 ${active ? 'border-primary shadow-sm' : ''}" style="cursor:pointer" data-action="pick-country" data-country="${esc(c.country)}">
                    <div class="card-body p-2">
                      <div class="d-flex justify-content-between align-items-center mb-1">
                        <span class="fw-semibold small">${c.flag} ${esc(c.name_vi)}</span>
                        <span class="mono small fw-bold text-primary">${esc(c.local_time)}</span>
                      </div>
                      <div class="mb-1">${statusHtml}</div>
                      <div class="cell-sub d-flex justify-content-between">
                        <span>Giờ đăng đẹp: <b>${esc(c.recommended_post_local)}</b></span>
                        <span class="text-success fw-semibold">RPM ${esc(c.rpm_range)}</span>
                      </div>
                    </div>
                  </div>
                </div>`;
            }).join('')}
          </div>

          <!-- Vùng nội dung theo Tab -->
          <div id="creator-tab-body"></div>
        `;

        renderActiveTab();
      }

      function renderActiveTab() {
        const body = root.querySelector('#creator-tab-body');
        if (!body) return;
        if (state.tab === 'launch') renderLaunchTab(body);
        else if (state.tab === 'ideas') renderIdeasTab(body);
        else renderBktTab(body);
      }

      // ------------------------------------------------------------------ TAB 1: SOẠN & PHÓNG VIDEO (4 BƯỚC + ĐIỆN THOẠI)
      function renderLaunchTab(container) {
        const ideas = ((state.radar && state.radar.trend_ideas) || []).slice(0, 4);
        const hooks = (state.blueprint && state.blueprint.hook_variants) || [];
        const sc = state.score;
        const gradeColor = !sc ? 'secondary' : sc.grade === 'S' ? 'success' : sc.grade === 'A' ? 'primary' : sc.grade === 'B' ? 'warning' : 'danger';

        const qv = state.videoQuery.trim().toLowerCase();
        const filteredVideos = state.videos.filter((v) =>
          !qv || `${v.title || ''} ${v.slug || ''} ${v.video_path || ''} ${v.source || ''}`.toLowerCase().includes(qv)
        );

        const allChannels = (state.radar && state.radar.prime_launch_channels) || [];
        const qc = state.channelQuery.trim().toLowerCase();
        const visibleChannels = allChannels.filter((c) => {
          if (state.channelFilter === 'ready' && !c.ready_to_launch) return false;
          if (qc && !`${c.username || ''} ${c.country || ''} ${c.channel_id}`.toLowerCase().includes(qc)) return false;
          return true;
        });

        const firstCh = allChannels.find((c) => state.selectedChannels.has(c.channel_id));
        const activeClock = ((state.radar && state.radar.wave_clock) || []).find((w) => w.country === targetCountry());

        container.innerHTML = `
          <div class="row g-3">
            <!-- Cột Trái: Trình soạn 4 bước -->
            <div class="col-xl-8">
              <div class="card card-outline card-primary mb-3">
                <div class="card-header">
                  <h3 class="card-title"><i class="bi bi-rocket-takeoff me-2 text-primary"></i>Soạn & Phóng Video Đón Giờ Vàng</h3>
                  <div class="card-tools">
                    <span class="badge text-bg-light border">Thị trường: ${FLAGS[targetCountry()] || '🌍'} ${esc(targetCountry())}</span>
                  </div>
                </div>

                <div class="card-body vstack gap-4">
                  <!-- BƯỚC 1: CHỌN VIDEO -->
                  <section>
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <h6 class="up-step mb-0">
                        <span>1</span>Chọn video muốn đăng
                        <small class="text-body-secondary fw-normal ms-1">(${filteredVideos.length} video sẵn có)</small>
                      </h6>
                      <div class="d-flex gap-2 align-items-center">
                        <input type="search" class="form-control form-control-sm" style="width:220px" placeholder="Tìm tên video…" value="${esc(state.videoQuery)}" data-input="video-q">
                      </div>
                    </div>

                    <div class="up-lib mb-2">
                      ${filteredVideos.slice(0, 36).map((v, idx) => {
                        const isOn = state.selectedVideoPath === v.video_path;
                        return `
                          <button type="button" class="up-lib-item ${isOn ? 'on' : ''}" data-action="pick-video" data-idx="${idx}" title="${esc(v.title || v.slug)}">
                            <span class="up-lib-thumb" style="${v.thumbnail_url ? `background-image:url('${esc(v.thumbnail_url)}')` : ''}">
                              ${v.thumbnail_url ? '' : '<i class="bi bi-film fs-3"></i>'}
                            </span>
                            <span class="up-lib-title text-truncate w-100">${esc(fmt.short(v.title || v.slug || 'Video', 40))}</span>
                            <span class="cell-sub">${esc(v.source_label || v.source || 'MP4')} · ${v.size_mb || 0} MB</span>
                          </button>`;
                      }).join('') || `<div class="text-body-secondary small py-3">Chưa có video trong kho hoặc không khớp từ khóa. Bạn có thể nhập đường dẫn file ở ô bên dưới.</div>`}
                    </div>

                    <div class="input-group input-group-sm">
                      <span class="input-group-text"><i class="bi bi-folder2-open me-1"></i>Đường dẫn MP4</span>
                      <input type="text" class="form-control mono" placeholder="Chọn hình video ở trên hoặc dán đường dẫn file MP4…" value="${esc(state.selectedVideoPath)}" data-input="video-path">
                    </div>
                  </section>

                  <!-- BƯỚC 2: CHỌN KÊNH ĐĂNG -->
                  <section>
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <h6 class="up-step mb-0">
                        <span>2</span>Chọn kênh nhận video
                        <small class="fw-semibold ${state.selectedChannels.size ? 'text-primary' : 'text-body-secondary'} ms-1">
                          (Đã chọn ${state.selectedChannels.size} kênh)
                        </small>
                      </h6>
                      <div class="d-flex flex-wrap gap-1">
                        <button type="button" class="btn btn-sm btn-primary fw-semibold" data-action="auto-pick-channels">
                          <i class="bi bi-magic me-1"></i>Tự chọn Top 5 kênh tốt nhất
                        </button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-action="select-all-channels">Chọn hết</button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-action="clear-channels">Bỏ chọn</button>
                      </div>
                    </div>

                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <div class="btn-group btn-group-sm">
                        <button type="button" class="btn ${state.channelFilter === 'ready' ? 'btn-dark' : 'btn-outline-secondary'}" data-action="filter-channels" data-filter="ready">
                          🚀 Chỉ kênh rảnh & sẵn sàng (${allChannels.filter((c) => c.ready_to_launch).length})
                        </button>
                        <button type="button" class="btn ${state.channelFilter === 'all' ? 'btn-dark' : 'btn-outline-secondary'}" data-action="filter-channels" data-filter="all">
                          Tất cả kênh khoẻ (${allChannels.length})
                        </button>
                      </div>
                      <div class="d-flex gap-2 align-items-center">
                        <select class="form-select form-select-sm" style="width:220px" data-input="category-id" title="Chủ đề video để kiểm tra khớp ngách kênh">
                          ${CATEGORIES.map((c) => `<option value="${c.id}" ${Number(state.categoryId) === c.id ? 'selected' : ''}>Chủ đề: ${esc(c.name)}</option>`).join('')}
                        </select>
                        <input type="search" class="form-control form-control-sm" style="width:180px" placeholder="Tìm @username…" value="${esc(state.channelQuery)}" data-input="channel-q">
                      </div>
                    </div>

                    <div class="up-chips p-2 rounded border bg-body-tertiary">
                      ${visibleChannels.map((c) => {
                        const on = state.selectedChannels.has(c.channel_id);
                        const niche = evalNiche(c);
                        const dot = niche.ok ? '🟢' : '🟡';
                        return `
                          <button type="button" class="up-chip ${on ? 'on' : ''}" data-action="toggle-channel" data-id="${c.channel_id}" title="Điểm kênh: ${c.launch_score}đ · ${niche.label} · VPN: ${c.vpn_config || 'Chưa gán'}">
                            ${FLAGS[c.country] || '🌐'} <b>@${esc(c.username)}</b>
                            <small>${dot} ${fmt.num(c.followers)} flw${c.queued_tasks ? ` · ${c.queued_tasks} chờ` : ''}</small>
                          </button>`;
                      }).join('') || `<span class="text-body-secondary small py-2">Không có kênh nào khớp bộ lọc hiện tại. Hãy bấm "Tất cả kênh khoẻ" hoặc đổi quốc gia ở thanh trên cùng.</span>`}
                    </div>
                    <div class="form-text mt-1">
                      <span>🟢 Đúng chủ đề kênh hoặc kênh mới</span> · <span>🟡 Khác chủ đề thường đăng của kênh</span> · <span>Đã tự động ẩn các kênh lỗi cookie hoặc đang nghỉ ngâm VPN 24h.</span>
                    </div>
                  </section>

                  <!-- BƯỚC 3: CAPTION, HOOK & CHẤM ĐIỂM FYP -->
                  <section>
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                      <h6 class="up-step mb-0">
                        <span>3</span>Caption & Hashtag chuẩn xu hướng
                      </h6>
                      <div class="d-flex align-items-center gap-2">
                        ${sc ? `
                          <span class="badge text-bg-${gradeColor} fs-6">
                            Hạng ${esc(sc.grade)} · ${sc.total_score}/100đ
                          </span>` : ''}
                        <button type="button" class="btn btn-sm btn-warning fw-semibold" data-action="boost-score">
                          <i class="bi bi-stars me-1"></i>Tự tối ưu lên Hạng S
                        </button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-action="toggle-score-detail">
                          ${state.showScoreDetail ? 'Ẩn chi tiết điểm' : 'Xem chi tiết điểm'}
                        </button>
                      </div>
                    </div>

                    <!-- Gợi ý nhanh chủ đề đang hot -->
                    ${ideas.length ? `
                      <div class="mb-2">
                        <div class="cell-sub mb-1"><i class="bi bi-fire text-danger me-1"></i><b>Chủ đề đang hot tại ${esc(targetCountry())}</b> (Bấm để tự viết Caption & bộ Hook mới):</div>
                        <div class="d-flex flex-wrap gap-1">
                          ${ideas.map((it, idx) => `
                            <button type="button" class="btn btn-sm btn-light border text-truncate" style="max-width:260px" data-action="quick-idea" data-idx="${idx}" title="${esc(it.topic)}">
                              ⚡ ${esc(fmt.short(it.topic, 38))}
                            </button>`).join('')}
                        </div>
                      </div>` : ''}

                    <!-- Gợi ý 6 câu mở đầu (Hook 3s) -->
                    ${hooks.length ? `
                      <div class="mb-2">
                        <div class="cell-sub mb-1"><i class="bi bi-chat-quote-fill text-primary me-1"></i><b>Đổi nhanh câu mở đầu 3 giây đầu (Hook):</b></div>
                        <div class="d-flex flex-wrap gap-1">
                          ${hooks.map((hk, idx) => `
                            <button type="button" class="btn btn-sm btn-outline-primary" data-action="pick-hook" data-idx="${idx}" title="${esc(hk.text)}">
                              🎣 ${esc(hk.label)} <span class="badge text-bg-light ms-1">${hk.power_score}đ</span>
                            </button>`).join('')}
                        </div>
                      </div>` : ''}

                    <textarea class="form-control mb-2" rows="3" maxlength="2200" placeholder="Nhập nội dung Caption (nên có câu mở đầu gây tò mò + câu hỏi cuối bài)…" data-input="caption">${esc(state.caption)}</textarea>

                    <div class="input-group input-group-sm mb-1">
                      <span class="input-group-text"><i class="bi bi-hash"></i>Hashtag</span>
                      <input type="text" class="form-control mono" placeholder="#fyp #viral … (khuyên dùng 4–6 thẻ)" value="${esc(state.hashtags)}" data-input="hashtags">
                    </div>
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-1">
                      <div class="d-flex flex-wrap gap-1">
                        ${QUICK_TAGS.map((t) => `<button type="button" class="btn btn-sm btn-light border py-0 px-2 small" data-action="add-tag" data-tag="${t}">${t}</button>`).join('')}
                      </div>
                      <small class="text-body-secondary" data-cap-len>${state.caption.length} / 2200 ký tự</small>
                    </div>

                    <!-- Bảng chi tiết 5 tiêu chí chấm điểm (chỉ mở khi người dùng bấm xem) -->
                    ${state.showScoreDetail && sc ? `
                      <div class="p-3 rounded border bg-body-tertiary mt-2">
                        <div class="fw-semibold small mb-2">${esc(sc.grade_label)} (${sc.total_score}/100 điểm)</div>
                        <div class="row g-2">
                          ${(sc.breakdown || []).map((b) => {
                            const pct = Math.round((b.score / b.max_score) * 100);
                            const cls = b.status === 'PASS' ? 'bg-success' : b.status === 'WARN' ? 'bg-warning' : 'bg-danger';
                            return `
                              <div class="col-12 col-md-6">
                                <div class="p-2 rounded border bg-body h-100">
                                  <div class="d-flex justify-content-between small fw-semibold mb-1">
                                    <span>${esc(b.label)}</span>
                                    <span class="mono">${b.score}/${b.max_score}đ</span>
                                  </div>
                                  <div class="progress mb-1" style="height:5px"><div class="progress-bar ${cls}" style="width:${pct}%"></div></div>
                                  <div class="cell-sub">${esc(b.tip)}</div>
                                </div>
                              </div>`;
                          }).join('')}
                        </div>
                      </div>` : ''}
                  </section>

                  <!-- BƯỚC 4: HẸN GIỜ & BẢO VỆ TỰ ĐỘNG -->
                  <section>
                    <h6 class="up-step"><span>4</span>Thời điểm đăng & Chế độ an toàn cho kênh</h6>
                    <div class="row g-2 mb-2">
                      <div class="col-12 col-md-6">
                        <button type="button" class="btn w-100 text-start p-2 ${state.scheduleMode === 'prime_wave' ? 'btn-primary' : 'btn-outline-secondary'}" data-action="set-schedule-mode" data-mode="prime_wave">
                          <div class="fw-bold"><i class="bi bi-sunrise-fill me-1"></i>Đón Giờ Vàng Bản Địa (Khuyên dùng)</div>
                          <div class="small opacity-75">Tự động hẹn trước giờ cao điểm 20 phút (${activeClock ? `dự kiến ${esc(activeClock.recommended_post_local)}` : 'theo múi giờ kênh'})</div>
                        </button>
                      </div>
                      <div class="col-12 col-md-6">
                        <button type="button" class="btn w-100 text-start p-2 ${state.scheduleMode === 'immediate_stagger' ? 'btn-primary' : 'btn-outline-secondary'}" data-action="set-schedule-mode" data-mode="immediate_stagger">
                          <div class="fw-bold"><i class="bi bi-lightning-charge-fill me-1"></i>Đăng Ngay Rải Đều</div>
                          <div class="small opacity-75">Kênh đầu tiên chạy sau 2 phút, các kênh tiếp theo cách nhau ${state.staggerMinutes} phút</div>
                        </button>
                      </div>
                    </div>

                    <div class="d-flex flex-wrap justify-content-between align-items-center p-2 rounded border bg-body-tertiary small">
                      <div>
                        <i class="bi bi-shield-check text-success me-1"></i>
                        <b>Bảo vệ tự động đang bật:</b>
                        ${state.mutateVideoHash ? 'Đổi mã Hash MP4 từng kênh' : 'Giữ nguyên MP4'} ·
                        ${state.mutatePerChannel ? 'Xoay câu mở đầu riêng' : 'Chung Caption'} ·
                        ${state.enforceNicheGuard ? 'Chặn đăng lệch chủ đề' : 'Bỏ khóa chủ đề'} ·
                        Giãn cách ${state.staggerMinutes}p
                      </div>
                      <button type="button" class="btn btn-sm btn-link text-decoration-none p-0" data-action="toggle-advanced">
                        <i class="bi bi-sliders me-1"></i>${state.showAdvanced ? 'Thu gọn' : 'Tuỳ chỉnh nâng cao'}
                      </button>
                    </div>

                    ${state.showAdvanced ? `
                      <div class="p-3 rounded border mt-2 bg-body">
                        <div class="row g-3">
                          <div class="col-12 col-md-4">
                            <label class="form-label small fw-semibold mb-1">Giãn cách giữa các kênh (phút)</label>
                            <input type="number" class="form-control form-control-sm" min="5" max="120" value="${state.staggerMinutes}" data-input="stagger">
                            <div class="form-text">Nếu 2 kênh chung VPN, hệ thống luôn giãn tối thiểu 16 phút.</div>
                          </div>
                          <div class="col-12 col-md-8 vstack gap-2">
                            <div class="form-check form-switch">
                              <input class="form-check-input" type="checkbox" id="sw-hash" data-check="mutateVideoHash" ${state.mutateVideoHash ? 'checked' : ''}>
                              <label class="form-check-label small" for="sw-hash"><b>Tạo mã Hash MP4 riêng cho mỗi kênh</b> (Tránh bị TikTok quét trùng file khi đăng nhiều kênh)</label>
                            </div>
                            <div class="form-check form-switch">
                              <input class="form-check-input" type="checkbox" id="sw-hook" data-check="mutatePerChannel" ${state.mutatePerChannel ? 'checked' : ''}>
                              <label class="form-check-label small" for="sw-hook"><b>Tự xoay biến thể câu mở đầu & thứ tự Hashtag</b> giữa các kênh</label>
                            </div>
                            <div class="form-check form-switch">
                              <input class="form-check-input" type="checkbox" id="sw-niche" data-check="enforceNicheGuard" ${state.enforceNicheGuard ? 'checked' : ''}>
                              <label class="form-check-label small" for="sw-niche"><b>Khóa đúng chủ đề kênh (Niche Guard)</b> — Tự bỏ qua kênh chuyên chủ đề khác</label>
                            </div>
                            <div class="form-check form-switch">
                              <input class="form-check-input" type="checkbox" id="sw-aigc" data-check="aiGenerated" ${state.aiGenerated ? 'checked' : ''}>
                              <label class="form-check-label small text-body-secondary" for="sw-aigc">Bật nhãn "Nội dung do AI tạo" (Khuyên tắt với video hoạt họa/2D để không bị giảm RPM)</label>
                            </div>
                          </div>
                        </div>
                      </div>` : ''}
                  </section>
                </div>

                <div class="card-footer d-flex flex-wrap justify-content-between align-items-center gap-2">
                  <div class="small text-body-secondary">
                    Sẵn sàng lên lịch cho <b>${state.selectedChannels.size} kênh</b>
                    ${state.selectedVideoPath ? ` · Video: <code>${esc(state.selectedVideoPath.split('/').pop())}</code>` : ''}
                  </div>
                  <button type="button" class="btn btn-success px-4 fw-bold" data-action="dispatch-wave">
                    <i class="bi bi-rocket-takeoff-fill me-1"></i>Lên Lịch Phóng Video (${state.selectedChannels.size} kênh)
                  </button>
                </div>
              </div>

              <!-- Kết quả sau khi bấm Phóng -->
              ${state.lastDispatch ? renderDispatchResult(state.lastDispatch) : ''}
            </div>

            <!-- Cột Phải: Xem trước Điện Thoại TikTok + Tóm tắt kiểm tra -->
            <div class="col-xl-4">
              <div class="up-phone mb-3">
                <div class="up-phone-screen" data-phone-screen>
                  ${state.selectedVideo && state.selectedVideo.stream_url
                    ? `<video src="${esc(state.selectedVideo.stream_url)}" muted autoplay loop playsinline></video>`
                    : state.selectedVideo && state.selectedVideo.thumbnail_url
                      ? `<img src="${esc(state.selectedVideo.thumbnail_url)}" alt="">`
                      : `<div class="text-center text-white-50 p-3"><i class="bi bi-phone fs-1 d-block mb-2"></i>Chọn video ở Bước 1 để xem trước</div>`}
                </div>
                <div class="up-phone-overlay">
                  <div class="fw-semibold" data-phone-user>${firstCh ? `@${esc(firstCh.username)}` : '@ten_kenh'}</div>
                  <div class="small text-truncate-2" data-phone-cap>${esc(state.caption || 'Caption sẽ hiển thị tại đây…')}</div>
                  <div class="small opacity-75 text-truncate" data-phone-tags>${esc(state.hashtags || '#fyp #viral')}</div>
                </div>
                <div class="up-phone-actions">
                  <i class="bi bi-heart-fill"></i>
                  <i class="bi bi-chat-dots-fill"></i>
                  <i class="bi bi-bookmark-fill"></i>
                  <i class="bi bi-share-fill"></i>
                </div>
              </div>

              <div class="card">
                <div class="card-header py-2">
                  <h3 class="card-title small fw-bold mb-0"><i class="bi bi-check2-circle text-success me-1"></i>Kiểm Tra Nhanh Trước Khi Đăng</h3>
                </div>
                <ul class="list-group list-group-flush small">
                  <li class="list-group-item d-flex justify-content-between align-items-center">
                    <span>Thời lượng chuẩn BKT (≥ 60s)</span>
                    <span class="badge text-bg-success">${sc && sc.measured_from_mp4 ? `${sc.effective_duration_sec}s (Đo từ MP4)` : 'Đạt chuẩn 65s'}</span>
                  </li>
                  <li class="list-group-item d-flex justify-content-between align-items-center">
                    <span>Điểm Caption & Hashtag</span>
                    <span class="badge text-bg-${gradeColor}">${sc ? `Hạng ${sc.grade} (${sc.total_score}/100đ)` : 'Đang chấm…'}</span>
                  </li>
                  <li class="list-group-item d-flex justify-content-between align-items-center">
                    <span>Chống trùng lặp file MP4</span>
                    <span class="badge text-bg-info">${state.mutateVideoHash ? 'Đổi Hash riêng từng kênh' : 'Tắt'}</span>
                  </li>
                  <li class="list-group-item d-flex justify-content-between align-items-center">
                    <span>Khung giờ vàng dự kiến</span>
                    <span class="mono fw-semibold text-primary">${activeClock ? `${esc(activeClock.recommended_post_local)} (${esc(activeClock.country)})` : 'Ngay'}</span>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        `;

        bindLaunchInputs(container, filteredVideos, ideas, hooks);
      }

      function renderDispatchResult(res) {
        return `
          <div class="card border-success mb-3">
            <div class="card-header bg-success text-white py-2 d-flex justify-content-between align-items-center">
              <span class="fw-bold small"><i class="bi bi-check-circle-fill me-1"></i>${esc(res.message)}</span>
              <a href="#/upload" class="btn btn-sm btn-light fw-semibold py-0">Mở Lịch Đăng <i class="bi bi-arrow-right"></i></a>
            </div>
            ${res.bkt_duration_warning ? `<div class="alert alert-danger m-2 py-2 small fw-semibold">${esc(res.bkt_duration_warning)}</div>` : ''}
            ${res.niche_warnings && res.niche_warnings.length ? `<div class="alert alert-warning m-2 py-2 small">${esc(res.niche_warnings.join(' · '))}</div>` : ''}
            <div class="table-responsive">
              <table class="table table-sm align-middle mb-0 small">
                <thead>
                  <tr>
                    <th>Mã Task</th>
                    <th>Kênh</th>
                    <th>Giờ Đăng Dự Kiến</th>
                    <th>Mã Hash Video</th>
                    <th>Caption Đã Tạo</th>
                  </tr>
                </thead>
                <tbody>
                  ${(res.dispatched || []).map((d) => `
                    <tr>
                      <td class="mono fw-bold">#${d.task_id}</td>
                      <td><b>@${esc(d.username)}</b> (${esc(d.country)})</td>
                      <td class="mono text-success fw-semibold">${esc(d.schedule_local)}</td>
                      <td><span class="badge text-bg-info">${esc(d.video_hash_badge || 'Độc bản')}</span></td>
                      <td class="text-truncate" style="max-width:260px" title="${esc(d.caption)}">${esc(d.caption)}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
          </div>`;
      }

      function bindLaunchInputs(container) {
        const vq = container.querySelector('[data-input="video-q"]');
        if (vq) vq.addEventListener('input', (e) => { state.videoQuery = e.target.value; renderLaunchTab(container); });

        const vp = container.querySelector('[data-input="video-path"]');
        if (vp) vp.addEventListener('input', (e) => { state.selectedVideoPath = e.target.value.trim(); });

        const cq = container.querySelector('[data-input="channel-q"]');
        if (cq) cq.addEventListener('input', (e) => { state.channelQuery = e.target.value; renderLaunchTab(container); });

        const catSel = container.querySelector('[data-input="category-id"]');
        if (catSel) {
          catSel.addEventListener('change', async (e) => {
            state.categoryId = Number(e.target.value || 117);
            await refreshScore(false);
            renderLaunchTab(container);
          });
        }

        const capEl = container.querySelector('[data-input="caption"]');
        if (capEl) {
          capEl.addEventListener('input', (e) => {
            state.caption = e.target.value;
            const phoneCap = container.querySelector('[data-phone-cap]');
            const capLen = container.querySelector('[data-cap-len]');
            if (phoneCap) phoneCap.textContent = state.caption || 'Caption sẽ hiển thị tại đây…';
            if (capLen) capLen.textContent = `${state.caption.length} / 2200 ký tự`;
          });
        }

        const tagEl = container.querySelector('[data-input="hashtags"]');
        if (tagEl) {
          tagEl.addEventListener('input', (e) => {
            state.hashtags = e.target.value;
            const phoneTags = container.querySelector('[data-phone-tags]');
            if (phoneTags) phoneTags.textContent = state.hashtags || '#fyp #viral';
          });
        }

        const stagEl = container.querySelector('[data-input="stagger"]');
        if (stagEl) {
          stagEl.addEventListener('change', (e) => {
            state.staggerMinutes = Math.max(5, Math.min(120, Number(e.target.value) || 18));
          });
        }

        container.querySelectorAll('[data-check]').forEach((chk) => {
          chk.addEventListener('change', (e) => {
            state[chk.dataset.check] = Boolean(e.target.checked);
          });
        });
      }

      // ------------------------------------------------------------------ TAB 2: Ý TƯỞNG TREND & KỊCH BẢN 65 GIÂY
      function renderIdeasTab(container) {
        const triggers = (state.radar && state.radar.viral_followup_triggers) || [];
        const ideas = (state.radar && state.radar.trend_ideas) || [];
        const feed = (state.radar && state.radar.fleet_velocity_feed) || [];
        const bp = state.blueprint;

        container.innerHTML = `
          <div class="vstack gap-3">
            <!-- Cơ hội làm Phần 2 khi có video đang tăng view nhanh -->
            ${triggers.length ? `
              <div class="card border-warning">
                <div class="card-header bg-warning bg-opacity-10 py-2">
                  <h3 class="card-title small fw-bold mb-0">
                    <i class="bi bi-fire text-danger me-1"></i>Kênh Đang Có Video Tăng Trưởng Nhanh — Nên Đăng Ngay Phần 2 Để Đón Khách Vào Kênh
                  </h3>
                </div>
                <div class="card-body p-2">
                  <div class="row g-2">
                    ${triggers.slice(0, 4).map((t, idx) => `
                      <div class="col-12 col-md-6">
                        <div class="p-2 rounded border d-flex justify-content-between align-items-center gap-2">
                          <div class="small">
                            <div class="fw-bold">@${esc(t.username)} (${esc(t.country)}) · <span class="text-success">${fmt.num(t.source_views)} views (${fmt.num(t.views_per_hour)}/giờ)</span></div>
                            <div class="text-primary fw-semibold">${esc(t.part2_topic)}</div>
                            <div class="cell-sub">${t.queued_tasks === 0 ? '🚨 Kênh đang trống lịch chờ — Nên lên bài ngay' : `Đang có ${t.queued_tasks} bài chờ`}</div>
                          </div>
                          <button type="button" class="btn btn-sm btn-danger text-nowrap" data-action="use-followup" data-idx="${idx}">
                            Làm Phần 2 →
                          </button>
                        </div>
                      </div>`).join('')}
                  </div>
                </div>
              </div>` : ''}

            <div class="row g-3">
              <!-- Cột Trái: Kho Ý Tưởng & Video Đội Kênh Đang Lên Xu Hướng -->
              <div class="col-12 col-xl-5 vstack gap-3">
                <div class="card mb-0">
                  <div class="card-header py-2">
                    <h3 class="card-title small fw-bold mb-0"><i class="bi bi-lightbulb-fill text-warning me-1"></i>Ý Tưởng Chủ Đề Đang Thịnh Hành</h3>
                  </div>
                  <div class="card-body p-2 vstack gap-2">
                    ${ideas.map((it, idx) => `
                      <div class="p-2 rounded border">
                        <div class="d-flex justify-content-between align-items-center mb-1">
                          <span class="badge text-bg-light border">${FLAGS[it.country] || '🌍'} ${esc(it.country)} · ${esc(it.category_name)}</span>
                          <span class="badge text-bg-success">Độ hot ${it.velocity_score}/100</span>
                        </div>
                        <div class="fw-semibold small mb-1">${esc(it.topic)}</div>
                        <div class="cell-sub fst-italic mb-2">"${esc(it.hook_preview)}"</div>
                        <div class="d-flex justify-content-between align-items-center">
                          <code class="small">${esc(it.hashtags)}</code>
                          <div class="btn-group btn-group-sm">
                            <button type="button" class="btn btn-outline-primary" data-action="idea-to-script" data-idx="${idx}">Tạo kịch bản 65s</button>
                            <button type="button" class="btn btn-primary" data-action="idea-to-launch" data-idx="${idx}">Dùng để đăng →</button>
                          </div>
                        </div>
                      </div>
                    `).join('') || `<div class="text-body-secondary small p-3 text-center">Chưa có ý tưởng cho bộ lọc này.</div>`}
                  </div>
                </div>

                <div class="card mb-0">
                  <div class="card-header py-2">
                    <h3 class="card-title small fw-bold mb-0"><i class="bi bi-graph-up-arrow text-success me-1"></i>Video Đội Kênh Đang Cắn Đề Xuất (14 Ngày Qua)</h3>
                  </div>
                  <div class="card-body p-0">
                    ${feed.length ? `
                      <ul class="list-group list-group-flush small">
                        ${feed.slice(0, 6).map((v, idx) => `
                          <li class="list-group-item d-flex justify-content-between align-items-center gap-2">
                            <div class="min-w-0">
                              <div class="fw-semibold">@${esc(v.username)} <span class="badge text-bg-light border">${esc(v.country)}</span></div>
                              <div class="text-truncate text-body-secondary" style="max-width:260px" title="${esc(v.desc)}">${esc(v.desc || '—')}</div>
                            </div>
                            <div class="text-end text-nowrap">
                              <div class="mono fw-bold text-success">${fmt.num(v.views)} views (${fmt.num(v.views_per_hour)}/h)</div>
                              <button type="button" class="btn btn-sm btn-link p-0 text-decoration-none" data-action="clone-feed-video" data-idx="${idx}">Nhân bản chủ đề →</button>
                            </div>
                          </li>`).join('')}
                      </ul>` : `<div class="text-body-secondary small p-3 text-center">Chưa có dữ liệu video mới trong 14 ngày qua.</div>`}
                  </div>
                </div>
              </div>

              <!-- Cột Phải: Khung Tạo Kịch Bản 65 Giây (6 Đoạn Giữ Chân) -->
              <div class="col-12 col-xl-7">
                <div class="card mb-0">
                  <div class="card-header py-2">
                    <h3 class="card-title small fw-bold mb-0"><i class="bi bi-magic text-primary me-1"></i>Soạn Kịch Bản 65 Giây Chuẩn BKT (Chia Sẵn 6 Đoạn Giữ Chân)</h3>
                    <div class="card-tools">
                      <button type="button" class="btn btn-sm btn-primary" data-action="generate-blueprint">
                        <i class="bi bi-sparkles me-1"></i>Tạo Kịch Bản Mới
                      </button>
                    </div>
                  </div>
                  <div class="card-body">
                    <div class="row g-2 mb-3">
                      <div class="col-12">
                        <label class="form-label small fw-semibold mb-1">Chủ đề bạn muốn làm</label>
                        <input type="text" class="form-control form-control-sm" value="${esc(state.topic)}" data-idea-input="topic" placeholder="Nhập chủ đề bất kỳ hoặc chọn ở cột bên trái…">
                      </div>
                      <div class="col-6 col-md-5">
                        <label class="form-label small fw-semibold mb-1">Chủ đề kênh</label>
                        <select class="form-select form-select-sm" data-idea-input="category">
                          ${CATEGORIES.map((c) => `<option value="${c.id}" ${Number(state.categoryId) === c.id ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}
                        </select>
                      </div>
                      <div class="col-6 col-md-5">
                        <label class="form-label small fw-semibold mb-1">Cách dẫn chuyện</label>
                        <select class="form-select form-select-sm" data-idea-input="framework">
                          ${FRAMEWORKS.map((f) => `<option value="${f.id}" ${state.frameworkId === f.id ? 'selected' : ''}>${esc(f.name)}</option>`).join('')}
                        </select>
                      </div>
                      <div class="col-12 col-md-2">
                        <label class="form-label small fw-semibold mb-1">Độ dài (s)</label>
                        <input type="number" class="form-control form-control-sm" min="60" max="180" value="${state.durationSec}" data-idea-input="duration">
                      </div>
                    </div>

                    ${bp ? `
                      <div class="d-flex flex-wrap justify-content-between align-items-center p-2 rounded border bg-body-tertiary mb-3 gap-2">
                        <div class="small">
                          <b>${esc(bp.framework_name)}</b> · <span class="badge text-bg-success">${bp.duration_sec} giây (Đủ chuẩn BKT)</span>
                        </div>
                        <div class="d-flex gap-2">
                          <button type="button" class="btn btn-sm btn-outline-secondary" data-action="copy-voiceover">
                            <i class="bi bi-clipboard me-1"></i>Copy lời đọc
                          </button>
                          <button type="button" class="btn btn-sm btn-success fw-semibold" data-action="send-bp-to-launch">
                            Đẩy Caption sang Tab Phóng Video <i class="bi bi-arrow-right ms-1"></i>
                          </button>
                        </div>
                      </div>

                      <div class="vstack gap-2">
                        ${(bp.beats || []).map((b) => `
                          <div class="p-2 rounded border">
                            <div class="d-flex justify-content-between align-items-center mb-1">
                              <span class="fw-bold small text-primary">${esc(b.phase)}</span>
                              <span class="badge text-bg-dark mono">${esc(b.time_range)} (${b.duration_sec}s)</span>
                            </div>
                            <div class="small fw-semibold mb-1">${esc(b.spoken_line)}</div>
                            <div class="cell-sub d-flex flex-wrap justify-content-between gap-2">
                              <span>🖥 Chữ trên màn hình: <b>${esc(b.on_screen_text)}</b></span>
                              <span class="text-success">🎯 ${esc(b.retention_goal)}</span>
                            </div>
                          </div>
                        `).join('')}
                      </div>` : ''}
                  </div>
                </div>
              </div>
            </div>
          </div>
        `;

        const topicInp = container.querySelector('[data-idea-input="topic"]');
        if (topicInp) topicInp.addEventListener('input', (e) => { state.topic = e.target.value; });
        const catInp = container.querySelector('[data-idea-input="category"]');
        if (catInp) catInp.addEventListener('change', (e) => { state.categoryId = Number(e.target.value || 117); });
        const fwInp = container.querySelector('[data-idea-input="framework"]');
        if (fwInp) fwInp.addEventListener('change', (e) => { state.frameworkId = e.target.value; });
        const durInp = container.querySelector('[data-idea-input="duration"]');
        if (durInp) durInp.addEventListener('change', (e) => { state.durationSec = Math.max(60, Number(e.target.value) || 65); });
      }

      // ------------------------------------------------------------------ TAB 3: TIẾN ĐỘ BẬT KIẾM TIỀN (BKT)
      function renderBktTab(container) {
        const sum = (state.bktAudit && state.bktAudit.summary) || {};
        const allRows = (state.bktAudit && state.bktAudit.channels) || [];
        const rows = state.bktFilter === 'ALL' ? allRows : allRows.filter((r) => r.verdict === state.bktFilter);

        const cards = [
          { key: 'ALL', label: 'Tất cả kênh đang theo dõi', val: allRows.length, tone: 'secondary', icon: 'collection' },
          { key: 'READY_TO_APPLY_CLEAN', label: 'Đủ 10K/100K & Sạch (Nộp đơn ngay)', val: sum.ready_to_apply_clean || 0, tone: 'success', icon: 'check-circle-fill' },
          { key: 'READY_BUT_MUST_CLEAN', label: 'Đủ chỉ số nhưng cần xóa bài vi phạm', val: sum.ready_but_must_clean || 0, tone: 'warning', icon: 'exclamation-triangle-fill' },
          { key: 'BKT_ACTIVE_SAFE', label: 'Đã bật BKT & Hồ sơ an toàn', val: sum.bkt_active_safe || 0, tone: 'info', icon: 'award-fill' },
          { key: 'GROWING_ON_TRACK', label: 'Đang nuôi lên 10K Follow / 100K Views', val: sum.growing_on_track || 0, tone: 'primary', icon: 'graph-up-arrow' },
        ];

        container.innerHTML = `
          <div class="row row-cols-2 row-cols-md-5 g-2 mb-3">
            ${cards.map((c) => `
              <div class="col">
                <div class="card h-100 mb-0 ${state.bktFilter === c.key ? 'border-primary shadow-sm' : ''}" style="cursor:pointer" data-action="filter-bkt" data-verdict="${c.key}">
                  <div class="card-body p-2 d-flex align-items-center gap-2">
                    <span class="badge text-bg-${c.tone} p-2 fs-5"><i class="bi bi-${c.icon}"></i></span>
                    <div>
                      <div class="fs-5 fw-bold lh-1">${fmt.num(c.val)}</div>
                      <div class="cell-sub">${esc(c.label)}</div>
                    </div>
                  </div>
                </div>
              </div>
            `).join('')}
          </div>

          <div class="card mb-0">
            <div class="card-header py-2 d-flex flex-wrap justify-content-between align-items-center gap-2">
              <h3 class="card-title small fw-bold mb-0">Bảng Theo Dõi Điều Kiện Bật Kiếm Tiền (10.000 Follow & 100.000 Views / 30 Ngày)</h3>
              <div class="d-flex align-items-center gap-2">
                <span class="small text-body-secondary">Hiển thị ${rows.length} kênh</span>
                <button type="button" class="btn btn-primary btn-sm fw-semibold" data-action="scan-unmonetized-30d" ${state.bktScan && state.bktScan.running ? 'disabled' : ''}>
                  <i class="bi bi-calendar3-range me-1"></i>Quét video 30 ngày (Chưa BKT)
                </button>
              </div>
            </div>
            ${state.bktScan && (state.bktScan.running || state.bktScan.done > 0) ? `
              <div class="alert alert-${state.bktScan.running ? 'info' : 'success'} py-2 px-3 m-2 mb-0 small d-flex align-items-center justify-content-between gap-2">
                <span>
                  ${state.bktScan.running ? '<span class="spinner-border spinner-border-sm me-2"></span>Đang quét 30 ngày: ' : '✅ Hoàn tất quét 30 ngày: '}
                  <b>${fmt.num(state.bktScan.done || 0)}/${fmt.num(state.bktScan.total || 0)}</b> kênh · <b>${fmt.num(state.bktScan.videos || 0)}</b> video
                  ${state.bktScan.running && state.bktScan.current ? ` · ${esc(state.bktScan.current)}` : ''}
                </span>
                ${state.bktScan.failed ? `<span class="badge text-bg-danger">${fmt.num(state.bktScan.failed)} lỗi</span>` : ''}
              </div>` : ''}
            <div class="table-responsive">
              <table class="table table-hover align-middle mb-0 small">
                <thead>
                  <tr>
                    <th>Kênh</th>
                    <th style="width:180px">Mốc 10.000 Follow</th>
                    <th style="width:180px">Mốc 100.000 Views</th>
                    <th class="text-center">Video ≥ 60s</th>
                    <th class="text-center">Bài Vi Phạm</th>
                    <th>Đánh Giá & Hướng Dẫn Xử Lý</th>
                  </tr>
                </thead>
                <tbody>
                  ${rows.map((c) => {
                    const tone = c.verdict === 'READY_TO_APPLY_CLEAN'
                      ? 'success'
                      : c.verdict === 'READY_BUT_MUST_CLEAN'
                        ? 'warning'
                        : c.verdict === 'BKT_AT_RISK'
                          ? 'danger'
                          : c.verdict === 'BKT_ACTIVE_SAFE'
                            ? 'info'
                            : 'secondary';
                    return `
                      <tr>
                        <td>
                          <div class="fw-semibold">${FLAGS[c.country] || '🌐'} @${esc(c.username)}</div>
                          <div class="cell-sub">#${c.channel_id} · ${esc(c.status || '—')}</div>
                        </td>
                        <td>
                          <div class="d-flex justify-content-between mono small">
                            <span>${fmt.num(c.followers)}</span><span>${c.follower_pct}%</span>
                          </div>
                          <div class="progress" style="height:6px">
                            <div class="progress-bar bg-primary" style="width:${Math.min(100, c.follower_pct)}%"></div>
                          </div>
                        </td>
                        <td>
                          <div class="d-flex justify-content-between mono small">
                            <span>${fmt.num(c.views_30d)}</span><span>${c.views_pct}%</span>
                          </div>
                          <div class="progress" style="height:6px">
                            <div class="progress-bar bg-success" style="width:${Math.min(100, c.views_pct)}%"></div>
                          </div>
                        </td>
                        <td class="text-center">
                          <span class="badge text-bg-${c.bkt_duration_rate_pct >= 75 ? 'success' : 'warning'}">${c.bkt_duration_rate_pct}%</span>
                        </td>
                        <td class="text-center">
                          ${c.toxic_video_count > 0
                            ? `<span class="badge text-bg-danger">${c.toxic_video_count} bài lỗi</span>`
                            : `<span class="badge text-bg-success">Sạch</span>`}
                        </td>
                        <td>
                          <span class="badge text-bg-${tone} mb-1">${esc(c.verdict_label)}</span>
                          <div class="cell-sub">${esc(c.action_advice)}</div>
                        </td>
                      </tr>`;
                  }).join('') || `<tr><td colspan="6" class="text-center text-body-secondary py-4">Không có kênh nào trong nhóm này.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>
        `;
      }

      // ------------------------------------------------------------------ Sự kiện click toàn trang
      bindActions(root, {
        'switch-tab'(el) {
          state.tab = el.dataset.tab || 'launch';
          if (ctx.setParams) ctx.setParams({ tab: state.tab });
          renderShell();
        },
        async 'pick-country'(el) {
          state.country = el.dataset.country || 'DE';
          if (ctx.setParams) ctx.setParams({ country: state.country });
          await fetchAll();
          await generateBlueprint();
          renderShell();
        },
        async 'refresh-all'() {
          await fetchAll();
          await refreshScore(false);
          renderShell();
          toast('Đã làm mới dữ liệu giờ vàng và danh sách kênh!', 'info');
        },
        async 'pick-video'(el) {
          const qv = state.videoQuery.trim().toLowerCase();
          const filtered = state.videos.filter((v) =>
            !qv || `${v.title || ''} ${v.slug || ''} ${v.video_path || ''} ${v.source || ''}`.toLowerCase().includes(qv)
          );
          const v = filtered[Number(el.dataset.idx)];
          if (!v) return;
          state.selectedVideo = v;
          state.selectedVideoPath = v.video_path;
          if (!state.caption.trim() && v.title) state.caption = v.title;
          if (!state.hashtags.trim() && v.hashtags) state.hashtags = v.hashtags;
          await refreshScore(false);
          renderActiveTab();
        },
        'auto-pick-channels'() {
          autoSelectTopChannels(false);
          renderActiveTab();
        },
        'select-all-channels'() {
          const allChannels = (state.radar && state.radar.prime_launch_channels) || [];
          const qc = state.channelQuery.trim().toLowerCase();
          allChannels
            .filter((c) => (state.channelFilter !== 'ready' || c.ready_to_launch) && (!qc || `${c.username || ''} ${c.country || ''} ${c.channel_id}`.toLowerCase().includes(qc)))
            .forEach((c) => state.selectedChannels.add(c.channel_id));
          renderActiveTab();
        },
        'clear-channels'() {
          state.selectedChannels.clear();
          renderActiveTab();
        },
        'filter-channels'(el) {
          state.channelFilter = el.dataset.filter || 'ready';
          renderActiveTab();
        },
        'toggle-channel'(el) {
          const id = Number(el.dataset.id);
          if (state.selectedChannels.has(id)) state.selectedChannels.delete(id);
          else state.selectedChannels.add(id);
          renderActiveTab();
        },
        async 'quick-idea'(el) {
          const ideas = ((state.radar && state.radar.trend_ideas) || []).slice(0, 4);
          const it = ideas[Number(el.dataset.idx)];
          if (!it) return;
          state.categoryId = Number(it.category_id || 117);
          state.frameworkId = it.framework_id || 'reverse_ranking';
          await generateBlueprint(it.topic);
          renderActiveTab();
          toast(`Đã tạo Caption & Hook cho chủ đề "${it.topic}"!`, 'success');
        },
        async 'pick-hook'(el) {
          const hooks = (state.blueprint && state.blueprint.hook_variants) || [];
          const hk = hooks[Number(el.dataset.idx)];
          if (!hk) return;
          const cta = (state.blueprint && state.blueprint.beats && state.blueprint.beats[4] && state.blueprint.beats[4].spoken_line) || '';
          state.caption = `${hk.text} 📌 ${cta}`.slice(0, 260);
          await refreshScore(false);
          renderActiveTab();
          toast(`Đã áp dụng câu mở đầu "${hk.label}"!`, 'info');
        },
        'add-tag'(el) {
          const t = el.dataset.tag;
          if (!t) return;
          const parts = state.hashtags.split(/\s+/).filter(Boolean);
          if (!parts.includes(t)) {
            state.hashtags = [...parts, t].join(' ');
            renderActiveTab();
          }
        },
        async 'boost-score'() {
          await refreshScore(true);
          renderActiveTab();
        },
        'toggle-score-detail'() {
          state.showScoreDetail = !state.showScoreDetail;
          renderActiveTab();
        },
        'set-schedule-mode'(el) {
          state.scheduleMode = el.dataset.mode || 'prime_wave';
          renderActiveTab();
        },
        'toggle-advanced'() {
          state.showAdvanced = !state.showAdvanced;
          renderActiveTab();
        },
        async 'dispatch-wave'() {
          if (!state.selectedVideoPath) {
            toast('Vui lòng chọn 1 video ở Bước 1 trước khi lên lịch!', 'warning');
            return;
          }
          if (!state.selectedChannels.size) {
            toast('Vui lòng chọn ít nhất 1 kênh ở Bước 2!', 'warning');
            return;
          }
          const res = await api.post('/api/creator/dispatch-wave', {
            video_path: state.selectedVideoPath,
            channel_ids: [...state.selectedChannels],
            base_caption: state.caption.trim(),
            base_hashtags: state.hashtags.trim(),
            topic: state.topic.trim(),
            target_category_id: Number(state.categoryId || 117),
            schedule_mode: state.scheduleMode,
            stagger_minutes: Number(state.staggerMinutes || 18),
            mutate_per_channel: Boolean(state.mutatePerChannel),
            mutate_video_hash: Boolean(state.mutateVideoHash),
            enforce_niche_guard: Boolean(state.enforceNicheGuard),
            ai_generated: state.aiGenerated ? 1 : 0,
          });
          state.lastDispatch = res;
          toast(res.message || `Đã lên lịch đăng cho ${res.dispatched_count} kênh!`, 'success');
          await fetchAll();
          renderShell();
        },

        // Tab 2 actions
        async 'use-followup'(el) {
          const triggers = (state.radar && state.radar.viral_followup_triggers) || [];
          const t = triggers[Number(el.dataset.idx)];
          if (!t) return;
          if (t.category_id) state.categoryId = Number(t.category_id);
          state.selectedChannels.clear();
          state.selectedChannels.add(t.channel_id);
          await generateBlueprint(t.part2_topic);
          state.tab = 'launch';
          renderShell();
          toast(`Đã tạo kịch bản Phần 2 và chọn sẵn kênh @${t.username}!`, 'success');
        },
        async 'idea-to-script'(el) {
          const ideas = (state.radar && state.radar.trend_ideas) || [];
          const it = ideas[Number(el.dataset.idx)];
          if (!it) return;
          state.categoryId = Number(it.category_id || 117);
          state.frameworkId = it.framework_id || 'reverse_ranking';
          await generateBlueprint(it.topic);
          renderActiveTab();
          toast('Đã tạo kịch bản 65 giây ở cột bên phải!', 'success');
        },
        async 'idea-to-launch'(el) {
          const ideas = (state.radar && state.radar.trend_ideas) || [];
          const it = ideas[Number(el.dataset.idx)];
          if (!it) return;
          state.categoryId = Number(it.category_id || 117);
          state.frameworkId = it.framework_id || 'reverse_ranking';
          await generateBlueprint(it.topic);
          state.tab = 'launch';
          renderShell();
          toast('Đã nạp Caption & Hashtag sang Tab Phóng Video!', 'success');
        },
        async 'clone-feed-video'(el) {
          const feed = (state.radar && state.radar.fleet_velocity_feed) || [];
          const v = feed[Number(el.dataset.idx)];
          if (!v) return;
          const cleanTopic = (v.desc || '').replace(/#\S+/g, '').trim() || 'Chủ đề xu hướng mới';
          if (v.category_type && v.category_type > 0) state.categoryId = Number(v.category_type);
          await generateBlueprint(cleanTopic);
          renderActiveTab();
          toast('Đã tạo kịch bản 65 giây mới từ chủ đề đang cắn đề xuất!', 'info');
        },
        async 'generate-blueprint'() {
          await generateBlueprint(state.topic);
          renderActiveTab();
          toast('Đã tạo kịch bản 65 giây mới!', 'success');
        },
        'copy-voiceover'() {
          const text = (state.blueprint && state.blueprint.full_voiceover_script) || '';
          navigator.clipboard.writeText(text);
          toast('Đã sao chép lời đọc 65 giây!', 'success');
        },
        async 'send-bp-to-launch'() {
          if (state.blueprint) {
            state.caption = state.blueprint.recommended_caption || state.caption;
            state.hashtags = state.blueprint.recommended_hashtags || state.hashtags;
            await refreshScore(false);
          }
          state.tab = 'launch';
          renderShell();
          toast('Đã chuyển Caption & Hashtag sang Tab Soạn & Phóng Video!', 'success');
        },

        // Tab 3 actions
        'filter-bkt'(el) {
          state.bktFilter = el.dataset.verdict || 'ALL';
          renderActiveTab();
        },
        async 'scan-unmonetized-30d'() {
          if (!(await confirm('Quét video 30 ngày gần nhất cho toàn bộ acc chưa bật kiếm tiền (qua cookie + VPN từng kênh)?'))) return;
          const r = await api.post('/api/channels/scan-videos-all?scope=unmonetized&days=30');
          toast(r.message, 'success');
          state.bktScan = { running: true, total: r.total || 0, done: r.done || 0, videos: r.videos || 0, failed: r.failed || 0, current: r.current || '' };
          renderActiveTab();
          const poll = async () => {
            if (!ctx.alive) return;
            const s = await api.get('/api/channels/scan-videos-all/status', undefined, { quiet: true }).catch(() => null);
            if (!s) return;
            state.bktScan = s;
            if (!s.running) {
              clearInterval(timer);
              await fetchAll();
            }
            if (state.tab === 'bkt') renderActiveTab();
          };
          const timer = ctx.every(2500, poll);
        },
      });

      // Khởi tạo dữ liệu lần đầu
      await fetchAll();
      autoSelectTopChannels(true);
      await generateBlueprint(state.topic);
      renderShell();
    },
  });
})();
