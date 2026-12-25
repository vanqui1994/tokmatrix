/* Bảng điều khiển trung tâm: 12 KPI toàn diện (Kênh, Chủ đề, Gán kênh, Kịch bản, Video đã gen, Video đăng, Job đang chạy, Queue, Hình gen), biểu đồ đa chế độ, nhà máy nội dung & ngâm VPN 24h. */
(function () {
  const { api, esc, fmt, statBox, card, empty, toast } = App;

  const COUNTRY_FLAGS = {
    DE: '🇩🇪 DE',
    GB: '🇬🇧 GB',
    UK: '🇬🇧 UK',
    JP: '🇯🇵 JP',
    KR: '🇰🇷 KR',
    US: '🇺🇸 US',
    FR: '🇫🇷 FR',
    VN: '🇻🇳 VN',
  };

  const NICHE_LABELS = {
    ancient_mythology: 'Thần thoại cổ đại',
    dark_psychology: 'Tâm lý học tối',
    deep_space: 'Vũ trụ sâu',
    economy_empires: 'Đế chế kinh tế',
    extreme_survival: 'Sinh tồn khắc nghiệt',
    extreme_wildlife: 'Thiên nhiên hoang dã',
    folklore_legends: 'Truyền thuyết dân gian',
    forbidden_experiments: 'Thí nghiệm cấm',
    geopolitics_maps: 'Địa chính trị & Bản đồ',
    infamous_figures: 'Nhân vật khét tiếng',
    lost_civilizations: 'Nền văn minh đã mất',
    medical_anomalies: 'Bí ẩn y học',
    mega_catastrophes: 'Thảm hoạ lịch sử',
    military_arsenal: 'Kho vũ khí quân sự',
    ocean_mysteries: 'Bí ẩn đại dương',
    philosophy_paradox: 'Nghịch lý triết học',
    tech_ai_future: 'Công nghệ & AI tương lai',
    unsolved_mysteries: 'Bí ẩn chưa lời giải',
  };

  function flagLabel(cc) {
    const k = String(cc || '').trim().toUpperCase();
    return COUNTRY_FLAGS[k] || (k || '—');
  }

  function nicheLabel(id) {
    return NICHE_LABELS[id] ? `${NICHE_LABELS[id]} (${id})` : id;
  }

  function formatDelta(val) {
    const n = Number(val || 0);
    if (n > 0) return `<span class="text-success fw-semibold">+${fmt.num(n)}</span>`;
    if (n < 0) return `<span class="text-danger fw-semibold">${fmt.num(n)}</span>`;
    return `<span class="text-body-secondary">0</span>`;
  }

  function restRemaining(untilTs) {
    const rem = Math.max(0, Number(untilTs || 0) - Math.floor(Date.now() / 1000));
    if (!rem) return 'Sắp xong';
    const h = Math.floor(rem / 3600);
    const m = Math.floor((rem % 3600) / 60);
    return h > 0 ? `còn ${h}h${m > 0 ? m + 'p' : ''}` : `còn ${m}p`;
  }

  /** KPI box có thêm thanh biểu đồ tỷ lệ trực quan (multi-segment mini chart bar) ngay trong thẻ */
  function kpiChartBox({ value, label, sub = '', icon = 'circle', tone = 'primary', href = '', segments = [], badgeText = '' }) {
    const total = segments.reduce((acc, s) => acc + Math.max(0, Number(s.value || 0)), 0);
    const barHtml = total > 0 ? `
      <div class="mt-2 pt-1">
        <div class="progress bg-dark bg-opacity-25" style="height: 6px; border-radius: 999px; overflow: hidden;">
          ${segments.map((s) => {
            const v = Math.max(0, Number(s.value || 0));
            const pct = total > 0 ? Math.max(v > 0 ? 3 : 0, Math.round((v / total) * 100)) : 0;
            return pct > 0
              ? `<div class="progress-bar" style="width:${pct}%;background:${s.color || '#fff'}" title="${esc(s.label)}: ${fmt.num(v)} (${pct}%)"></div>`
              : '';
          }).join('')}
        </div>
        <div class="d-flex justify-content-between align-items-center mt-1" style="font-size: 0.7rem; opacity: 0.92;">
          <div class="d-flex flex-wrap gap-2">
            ${segments.filter((s) => Number(s.value || 0) > 0).slice(0, 3).map((s) => `
              <span class="d-inline-flex align-items-center gap-1">
                <span style="width:7px;height:7px;border-radius:50%;background:${s.color || '#fff'};display:inline-block"></span>
                ${esc(s.label)}: <b>${fmt.num(s.value)}</b>
              </span>
            `).join('')}
          </div>
          ${badgeText ? `<span class="badge bg-dark bg-opacity-25 text-white border border-light border-opacity-25">${esc(badgeText)}</span>` : ''}
        </div>
      </div>
    ` : '';

    return `
      <div class="small-box text-bg-${tone} mb-0 h-100 d-flex flex-column justify-content-between shadow-sm">
        <div class="inner">
          <div class="d-flex justify-content-between align-items-start">
            <h3 class="mb-1">${esc(value)}</h3>
          </div>
          <p class="mb-0 fw-semibold">${esc(label)}</p>
          <div class="small-box-sub">${esc(sub) || '&nbsp;'}</div>
          ${barHtml}
        </div>
        <i class="small-box-icon bi bi-${icon}"></i>
        ${href ? `<a href="${href}" class="small-box-footer link-light link-underline-opacity-0 mt-1">Xem chi tiết <i class="bi bi-arrow-right-circle"></i></a>` : ''}
      </div>`;
  }

  App.page({
    id: 'dashboard',
    group: 'overview',
    title: 'Bảng điều khiển',
    icon: 'speedometer2',
    desc: 'Trung tâm điều hành đội kênh TikTok, Chủ đề, Kịch bản, Nhà máy Video/Hình AI, Job Queue & Ngâm VPN 24h',
    async render(ctx) {
      const days = Number(ctx.params.days || 30);
      let chartMode = ctx.params.mode || 'audience';

      const [sum, hist] = await Promise.all([
        api.cached('/api/dashboard/summary', undefined, 5000),
        api.cached('/api/channels/history-summary', { days }, 15000).catch(() => ({ days: [] })),
      ]);
      const ap = null;

      const d = sum.data || {};
      const ch = d.channels || {};
      const hl = d.health || {};
      const up = d.upload || {};
      const pr = d.production || {};
      const fc = d.factory || {};
      const fTopics = fc.topics || {};
      const fAssign = fc.assignments || {};
      const fScripts = fc.scripts || {};
      const fVgen = fc.videos_gen || {};
      const fVpub = fc.videos_pub || {};
      const fJobs = fc.jobs || {};
      const fJobsRun = fJobs.running_breakdown || {};
      const fJobsQueue = fJobs.queued_breakdown || {};
      const fImgs = fc.images_gen || {};

      const vp = pr.vector_pipeline || {};
      const vpVids = vp.videos || {};
      const vl = pr.vector_learner || {};
      const tv = pr.tracked_videos || {};
      const histDays = (hist && hist.days) || [];

      const totalCh = Number(ch.total || 0);
      const healthyPct = totalCh > 0 ? Math.round(((hl.healthy_total || 0) / totalCh) * 100) : 0;
      const soakPct = totalCh > 0 ? Math.round(((hl.shadowban_soaking || 0) / totalCh) * 100) : 0;
      const sbPct = totalCh > 0 ? Math.round(((hl.shadowban_active || 0) / totalCh) * 100) : 0;
      const mappedPct = totalCh > 0 ? Math.round(((fAssign.autopilot_mapped || 0) / totalCh) * 100) : 0;

      const langMap = fAssign.by_language || {};
      const langSummary = Object.entries(langMap).map(([k, v]) => `${k.toUpperCase()}: ${fmt.num(v)}`).join(' · ') || '—';
      const countries = ch.by_country || [];

      ctx.el.innerHTML = `
        <!-- Thanh điều hành nhanh 1-Click -->
        <div class="card mb-3 border-0 shadow-sm">
          <div class="card-body py-2 px-3 d-flex flex-wrap align-items-center justify-content-between gap-2">
            <div class="d-flex align-items-center gap-2 flex-wrap">
              <span class="fw-semibold text-body-secondary small text-uppercase"><i class="bi bi-lightning-charge-fill text-warning me-1"></i>Điều hành nhanh:</span>
              <button class="btn btn-sm btn-primary" data-act="optimize-fleet" title="Tự động đưa kênh dính cờ SB vào ngâm đúng VPN 24h và rải lại lịch chờ đăng về khung giờ vàng bản địa">
                <i class="bi bi-magic me-1"></i>Tối ưu đội kênh 1-Click
              </button>
              <button class="btn btn-sm btn-outline-info" data-act="soak-due" title="Kích hoạt đảo feed ngầm qua đúng cụm VPN cho các kênh đang nghỉ 24h">
                <i class="bi bi-shield-check me-1"></i>Ngâm VPN theo cụm (${fmt.num(hl.shadowban_soaking || 0)})
              </button>
              <button class="btn btn-sm btn-outline-success" data-act="vector-tick" title="Quét nguồn Kuaishou và đẩy tiếp hàng đợi dựng hoạt hình Vector">
                <i class="bi bi-film me-1"></i>Quét & dựng Vector
              </button>
              <button class="btn btn-sm btn-outline-secondary" data-act="vector-learn" title="Cho AI học ngay 1 đối tượng Vector đang chờ (tự động chuyển Gemini Web nếu API hết quota)">
                <i class="bi bi-cpu me-1"></i>Học ngay 1 rig (${fmt.num(vl.pending || 0)} chờ)
              </button>
            </div>
            <div class="d-flex align-items-center gap-2">
              <span class="badge text-bg-light border text-body-secondary" title="Số kênh đã quét cập nhật số liệu trong hôm nay">
                <i class="bi bi-check2-all me-1 text-success"></i>Quét hôm nay: <b>${fmt.num(ch.checked_today || 0)}/${fmt.num(totalCh)}</b>
              </span>
              <button class="btn btn-sm btn-light border" data-act="refresh" title="Làm mới toàn bộ số liệu Bảng điều khiển">
                <i class="bi bi-arrow-clockwise"></i>
              </button>
            </div>
          </div>
        </div>

        <!-- Hàng 1: 4 KPI Kênh, Gán Kênh, Khán Giả & Sức Khoẻ (kèm mini-bar trực quan) -->
        <div class="row g-3 mb-3">
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: `${fmt.num(fAssign.autopilot_mapped || 0)} / ${fmt.num(totalCh)}`,
              label: 'Kênh Đã Gán / Tổng Kênh',
              sub: `Gán Autopilot: ${fmt.num(fAssign.autopilot_mapped || 0)} (${langSummary}) · ${fmt.num(ch.monetized || 0)} BKT · ${fmt.num(ch.dead || 0)} DIE`,
              icon: 'diagram-3-fill',
              tone: 'primary',
              href: '#/channels',
              badgeText: `${mappedPct}% đã gán`,
              segments: [
                { label: 'DE', value: langMap.de || 0, color: '#ffc107' },
                { label: 'EN', value: langMap.en || 0, color: '#20c997' },
                { label: 'Chưa gán', value: fAssign.unassigned_autopilot || 0, color: 'rgba(255,255,255,0.45)' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(ch.views || 0),
              label: 'Tổng Lượt Xem Toàn Đội',
              sub: `${fmt.num(ch.videos || 0)} video trên kênh · ${fmt.num(hl.viral_channels_total || 0)} kênh có bài >1K view`,
              icon: 'play-btn-fill',
              tone: 'info',
              href: '#/account-stats',
              badgeText: `${fmt.num(tv.normal || 0)} bài sạch`,
              segments: countries.slice(0, 3).map((c, i) => ({
                label: c.country,
                value: c.views || 0,
                color: ['#ffffff', '#ffd43b', '#63e6be'][i] || '#fff',
              })),
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(ch.followers || 0),
              label: 'Tổng Follower & Tương Tác',
              sub: `${fmt.num(ch.likes || 0)} lượt thích · ${fmt.num(ch.vpn_assigned || 0)}/${fmt.num(totalCh)} kênh gắn VPN`,
              icon: 'heart-fill',
              tone: 'danger',
              href: '#/account-stats',
              badgeText: `VPN ${totalCh ? Math.round(((ch.vpn_assigned || 0) / totalCh) * 100) : 0}%`,
              segments: [
                { label: 'Đà BKT/Scale', value: (hl.ramp_up_total || 0) + (hl.scale_bkt_total || 0), color: '#51cf66' },
                { label: 'Warmup', value: hl.warmup_total || 0, color: '#ffd43b' },
                { label: 'Khôi phục', value: hl.recovery_total || 0, color: '#74c0fc' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: `${fmt.num(hl.healthy_total || 0)} / ${fmt.num(totalCh)}`,
              label: 'Kênh Sạch & Ngâm VPN 24h',
              sub: `${fmt.num(hl.shadowban_soaking || 0)} đang ngâm VPN · ${fmt.num(hl.shadowban_active || 0)} cờ SB · ${fmt.num(hl.starved_total || 0)} rỗng lịch`,
              icon: 'shield-fill-check',
              tone: (hl.shadowban_active || 0) > 0 ? 'warning' : 'success',
              href: '#/channels',
              badgeText: `${healthyPct}% sạch`,
              segments: [
                { label: 'Sạch', value: hl.healthy_total || 0, color: '#ffffff' },
                { label: 'Ngâm 24h', value: hl.shadowban_soaking || 0, color: '#74c0fc' },
                { label: 'SB/DIE', value: (hl.shadowban_active || 0) + (ch.dead || 0), color: '#ff8787' },
              ],
            })}
          </div>
        </div>

        <!-- Hàng 2: 4 KPI Chủ Đề, Kịch Bản, Video Đã Gen & Video Đã Đăng -->
        <div class="row g-3 mb-3">
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fTopics.total || 0),
              label: 'Kho Chủ Đề (Topics)',
              sub: `${fmt.num(fTopics.curated || 0)} gốc + ${fmt.num(fTopics.ai_generated || 0)} AI gen + ${fmt.num(fTopics.matrix_ready || 0)} Matrix · Đã dùng ${fmt.num(fTopics.used_history || 0)}`,
              icon: 'lightbulb-fill',
              tone: 'warning',
              href: '#/flow',
              badgeText: `${fmt.num(fTopics.niches_count || 0)} ngách`,
              segments: [
                { label: 'AI gen', value: fTopics.ai_generated || 0, color: '#0d6efd' },
                { label: 'Gốc', value: fTopics.curated || 0, color: '#198754' },
                { label: 'Matrix', value: fTopics.matrix_ready || 0, color: '#6f42c1' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fScripts.total || 0),
              label: 'Kịch Bản Đang Có & Đã Gen',
              sub: `${fmt.num(fScripts.matrix_scripts || 0)} Matrix · ${fmt.num(fScripts.studio_scripts || 0)} Studio · ${fmt.num(fScripts.vector_ai_scripts || 0)} Vector · ${fmt.num(fScripts.generating_now || 0)} đang viết`,
              icon: 'journal-richtext',
              tone: 'primary',
              href: '#/studio',
              badgeText: `${fmt.num(fScripts.generating_now || 0)} đang viết`,
              segments: [
                { label: 'Matrix', value: fScripts.matrix_scripts || 0, color: '#ffd43b' },
                { label: 'Studio', value: fScripts.studio_scripts || 0, color: '#63e6be' },
                { label: 'Vector', value: fScripts.vector_ai_scripts || 0, color: '#ff8787' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fVgen.total_mp4_on_disk || 0),
              label: 'Tổng Video Đã Gen (MP4)',
              sub: `${fmt.num(fVgen.studio_rendered || 0)} Studio · ${fmt.num(fVgen.matrix_completed || 0)} Matrix · ${fmt.num(fVgen.story_remake_mp4 || 0)} Story · ${fmt.num(fVgen.muse_mp4 || 0)} Muse · ${fmt.num(fVgen.vector_remake_done || 0)} Vector`,
              icon: 'film',
              tone: 'success',
              href: '#/studio',
              badgeText: `${fmt.num(fVgen.matrix_completed || 0)} Matrix xong`,
              segments: [
                { label: 'Muse', value: fVgen.muse_mp4 || 0, color: '#ffd43b' },
                { label: 'Story', value: fVgen.story_remake_mp4 || 0, color: '#74c0fc' },
                { label: 'Studio', value: fVgen.studio_rendered || 0, color: '#ffffff' },
                { label: 'Vector', value: fVgen.vector_remake_done || 0, color: '#ff8787' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fVpub.published_tasks || up.success || 0),
              label: 'Số Video Đã Đăng TikTok',
              sub: `+${fmt.num(up.published_24h || 0)} bài 24h qua · ${fmt.num(ch.videos || 0)} bài trên kênh · ${fmt.num(up.failed || 0)} lỗi · ${fmt.num(up.needs_check || 0)} cần KT`,
              icon: 'cloud-check-fill',
              tone: 'info',
              href: '#/upload?status=SUCCESS',
              badgeText: `+${fmt.num(up.published_24h || 0)} hôm nay`,
              segments: [
                { label: 'Đã đăng', value: up.success || 0, color: '#ffffff' },
                { label: 'Chờ đăng', value: up.queued || 0, color: '#ffd43b' },
                { label: 'Lỗi/KT', value: (up.failed || 0) + (up.needs_check || 0), color: '#ff6b6b' },
              ],
            })}
          </div>
        </div>

        <!-- Hàng 3: 4 KPI Job Đang Chạy, Hàng Đợi Queue, Hình Đã Gen & AI Vector Rig -->
        <div class="row g-3 mb-3">
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fJobs.running_total || 0),
              label: 'Số Job Đang Chạy (Active)',
              sub: `${fmt.num(fJobsRun.autopilot_producing || 0)} Autopilot · ${fmt.num(fJobsRun.matrix_jobs || 0)} Matrix · ${fmt.num(fJobsRun.vector_remake || 0)} Vector · ${fmt.num(fJobsRun.uploading || 0)} đang đăng`,
              icon: 'gear-wide-connected',
              tone: (fJobs.running_total || 0) > 0 ? 'primary' : 'secondary',
              href: '#/flow',
              badgeText: 'Real-time',
              segments: [
                { label: 'Autopilot', value: fJobsRun.autopilot_producing || 0, color: '#ffd43b' },
                { label: 'Matrix', value: fJobsRun.matrix_jobs || 0, color: '#63e6be' },
                { label: 'Vector', value: (fJobsRun.vector_remake || 0) + (fJobsRun.vector_learner || 0), color: '#ff8787' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fJobs.queued_total || 0),
              label: 'Tổng Đang Trong Queue',
              sub: `${fmt.num(up.queued || 0)} chờ đăng (${fmt.num(up.due_24h || 0)} bài 24h) · ${fmt.num(fJobsQueue.autopilot_planned || 0)} plan · ${fmt.num((fJobsQueue.source_remake_queue || 0) + (fJobsQueue.kuaishou_vector_available || 0))} Vector`,
              icon: 'hourglass-split',
              tone: 'warning',
              href: '#/upload',
              badgeText: `${fmt.num(up.due_24h || 0)} bài 24h tới`,
              segments: [
                { label: 'Plan', value: fJobsQueue.autopilot_planned || 0, color: '#0d6efd' },
                { label: 'Chờ đăng', value: up.queued || 0, color: '#198754' },
                { label: 'Vector', value: (fJobsQueue.source_remake_queue || 0) + (fJobsQueue.kuaishou_vector_available || 0), color: '#dc3545' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: fmt.num(fImgs.total_generated || 0),
              label: 'Số Hình Đã Gen & Queue',
              sub: `${fmt.num(fImgs.matrix_scene_images || 0)} ảnh Matrix · ${fmt.num(fImgs.generated_images_disk || 0)} ảnh AI · ${fmt.num((fImgs.queue_pending || 0) + (fImgs.queue_processing || 0))} trong queue`,
              icon: 'images',
              tone: 'success',
              href: '#/ai-images',
              badgeText: `${fmt.num(fImgs.asset_ledger || 0)} pHash`,
              segments: [
                { label: 'Scene', value: fImgs.matrix_scene_images || 0, color: '#ffffff' },
                { label: 'Canvas/SVG', value: fImgs.matrix_graphics || 0, color: '#ffd43b' },
                { label: 'AI Disk', value: fImgs.generated_images_disk || 0, color: '#74c0fc' },
              ],
            })}
          </div>
          <div class="col-xl-3 col-md-6">
            ${kpiChartBox({
              value: `${fmt.num(vl.learned_rigs || 0)} rig`,
              label: 'AI Học Vector & Hạ Tầng',
              sub: `${fmt.num(vl.pending || 0)} rig chờ học · Engine: ${vl.engine === 'gemini_web' ? 'Gemini Web' : 'Gemini API'} · Trống ${ap && ap.disk ? ap.disk.free_gb + ' GB' : '—'}`,
              icon: 'cpu-fill',
              tone: ap && ap.disk && ap.disk.low ? 'danger' : 'secondary',
              href: '#/remake/learn',
              badgeText: vl.engine === 'gemini_web' ? 'Gemini Web' : 'Gemini API',
              segments: [
                { label: 'Đã học', value: vl.learned_rigs || 0, color: '#51cf66' },
                { label: 'Chờ học', value: vl.pending || 0, color: '#ffd43b' },
                { label: 'Lỗi', value: vl.failed || 0, color: '#ff6b6b' },
              ],
            })}
          </div>
        </div>

        <!-- Hàng 3.5: 4 BIỂU ĐỒ TRỰC QUAN (Chart.js) CHO ĐỘI KÊNH, SẢN LƯỢNG VIDEO, TẢI JOB & NGÁCH CHỦ ĐỀ -->
        <div class="row g-3 mb-3">
          <div class="col-xl-3 col-md-6" data-slot="vc-fleet"></div>
          <div class="col-xl-3 col-md-6" data-slot="vc-videos"></div>
          <div class="col-xl-3 col-md-6" data-slot="vc-jobs"></div>
          <div class="col-xl-3 col-md-6" data-slot="vc-topics"></div>
        </div>

        <!-- Hàng 4: Nhà Máy Sản Xuất Nội Dung (Chủ đề, Gán kênh, Kịch bản, Video, Hình gen, Job Queue) -->
        <div class="row g-3 mb-3">
          <div class="col-12" data-slot="factory"></div>
        </div>

        <!-- Hàng 5: Biểu đồ tăng trưởng đa chế độ + Bảng Sức khoẻ & Ngâm VPN 24h -->
        <div class="row g-3 mb-3">
          <div class="col-lg-8" data-slot="chart"></div>
          <div class="col-lg-4" data-slot="health"></div>
        </div>

        <!-- Hàng 6: 3 Bảng Điều Hành Chi Tiết -->
        <div class="row g-3">
          <div class="col-lg-4" data-slot="schedule"></div>
          <div class="col-lg-4" data-slot="leaders"></div>
          <div class="col-lg-4" data-slot="alerts"></div>
        </div>
      `;

      // Bind các nút Điều hành nhanh
      const bindAction = (sel, fn) => {
        const btn = ctx.el.querySelector(sel);
        if (!btn) return;
        btn.addEventListener('click', async () => {
          const orig = btn.innerHTML;
          btn.disabled = true;
          btn.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span>Đang chạy…`;
          try {
            await fn();
          } catch (err) {
            toast(err.message || String(err), 'danger');
          } finally {
            btn.disabled = false;
            btn.innerHTML = orig;
          }
        });
      };

      bindAction('[data-act="optimize-fleet"]', async () => {
        const res = await api.post('/api/channels/optimize-fleet', {});
        toast(res.message || 'Đã tối ưu đội kênh thành công!', 'success');
        await this.render(ctx);
      });

      bindAction('[data-act="soak-due"]', async () => {
        const res = await api.post('/api/channels/soak-due', {});
        toast(res.message || 'Đã kích hoạt ngâm VPN theo cụm!', 'info');
      });

      bindAction('[data-act="vector-tick"]', async () => {
        await api.post('/api/remake/vector-pipeline/tick', {});
        toast('Đã kích hoạt quét & dựng dây chuyền Vector!', 'success');
        await this.render(ctx);
      });

      bindAction('[data-act="vector-learn"]', async () => {
        await api.post('/api/remake/vector-learn/run', {});
        toast('Đã kích hoạt học ngay 1 rig Vector (tự động dùng Gemini Web nếu API 429)!', 'success');
        setTimeout(() => this.render(ctx), 1500);
      });

      bindAction('[data-act="refresh"]', async () => {
        await this.render(ctx);
        toast('Đã cập nhật số liệu mới nhất', 'info');
      });

      // --- 0A. 4 Biểu đồ trực quan (Chart.js) ngay dưới các thẻ KPI ---
      const nicheRows = fTopics.by_niche || [];
      const engineRows = fVgen.matrix_by_engine || [];
      const extraCharts = [];
      ctx.onLeave(() => {
        extraCharts.forEach((c) => { try { c.destroy(); } catch (_) {} });
      });

      // Biểu đồ 1: Cơ cấu Đội Kênh & Sức Khoẻ (Doughnut có nút chuyển Sức khoẻ / Quốc gia)
      const vcFleetCard = card({
        title: 'Biểu Đồ Đội Kênh',
        icon: 'pie-chart-fill',
        tools: `<div class="btn-group btn-group-sm" data-fleet-tabs>
          <button type="button" class="btn btn-primary py-0 px-2" data-ft="health">Sức khoẻ</button>
          <button type="button" class="btn btn-outline-secondary py-0 px-2" data-ft="country">Quốc gia</button>
        </div>`,
        body: `<div style="height:210px;position:relative"><canvas data-cv="fleet"></canvas></div>`,
      });
      ctx.el.querySelector('[data-slot="vc-fleet"]').append(vcFleetCard);

      // Biểu đồ 2: Cơ cấu Video Đã Gen & Kịch Bản (Doughnut có nút chuyển Nguồn MP4 / Engine / Kịch bản)
      const vcVideoCard = card({
        title: 'Cơ Cấu Video & Kịch Bản',
        icon: 'disc-fill',
        tools: `<div class="btn-group btn-group-sm" data-video-tabs>
          <button type="button" class="btn btn-primary py-0 px-2" data-vt="source">Nguồn MP4</button>
          <button type="button" class="btn btn-outline-secondary py-0 px-2" data-vt="engine">Engine</button>
          <button type="button" class="btn btn-outline-secondary py-0 px-2" data-vt="script">Kịch bản</button>
        </div>`,
        body: `<div style="height:210px;position:relative"><canvas data-cv="videos"></canvas></div>`,
      });
      ctx.el.querySelector('[data-slot="vc-videos"]').append(vcVideoCard);

      // Biểu đồ 3: Job Đang Chạy vs Đang Trong Queue (Horizontal Bar)
      const vcJobsCard = card({
        title: 'Tải Job: Active vs Queue',
        icon: 'bar-chart-steps',
        tools: `<span class="badge text-bg-primary">${fmt.num(fJobs.running_total || 0)} chạy</span> <span class="badge text-bg-warning">${fmt.num(fJobs.queued_total || 0)} chờ</span>`,
        body: `<div style="height:210px;position:relative"><canvas data-cv="jobs"></canvas></div>`,
      });
      ctx.el.querySelector('[data-slot="vc-jobs"]').append(vcJobsCard);

      // Biểu đồ 4: Kho Chủ Đề & Đã Dùng Theo Ngách (Stacked Bar)
      const vcTopicsCard = card({
        title: 'Kho Chủ Đề Theo Ngách',
        icon: 'bar-chart-line-fill',
        tools: `<span class="badge text-bg-warning">${fmt.num(fTopics.total || 0)} chủ đề</span>`,
        body: `<div style="height:210px;position:relative"><canvas data-cv="topics"></canvas></div>`,
      });
      ctx.el.querySelector('[data-slot="vc-topics"]').append(vcTopicsCard);

      if (window.Chart) {
        // 1. Render Fleet Doughnut
        let fleetChart = null;
        const cvFleet = vcFleetCard.querySelector('canvas');
        const drawFleet = (mode) => {
          vcFleetCard.querySelectorAll('[data-ft]').forEach((b) => {
            b.className = `btn py-0 px-2 ${b.dataset.ft === mode ? 'btn-primary' : 'btn-outline-secondary'}`;
          });
          if (fleetChart) fleetChart.destroy();
          const isHealth = mode === 'health';
          const labels = isHealth
            ? ['Kênh sạch', 'Ngâm VPN 24h', 'Cờ Shadowban', 'Kênh DIE']
            : countries.map((c) => c.country);
          const values = isHealth
            ? [hl.healthy_total || 0, hl.shadowban_soaking || 0, hl.shadowban_active || 0, ch.dead || 0]
            : countries.map((c) => c.count || 0);
          const colors = isHealth
            ? ['#198754', '#0dcaf0', '#ffc107', '#dc3545']
            : ['#0d6efd', '#20c997', '#ffc107', '#fd7e14', '#6f42c1', '#dc3545'];
          fleetChart = new Chart(cvFleet, {
            type: 'doughnut',
            data: { labels, datasets: [{ data: values, backgroundColor: colors, borderWidth: 2 }] },
            options: {
              maintainAspectRatio: false,
              cutout: '62%',
              plugins: {
                legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 11 } } },
              },
            },
          });
          extraCharts.push(fleetChart);
        };
        drawFleet('health');
        vcFleetCard.querySelectorAll('[data-ft]').forEach((b) => b.addEventListener('click', () => drawFleet(b.dataset.ft)));

        // 2. Render Videos / Engines / Scripts Doughnut
        let videoChart = null;
        const cvVideos = vcVideoCard.querySelector('canvas');
        const drawVideos = (mode) => {
          vcVideoCard.querySelectorAll('[data-vt]').forEach((b) => {
            b.className = `btn py-0 px-2 ${b.dataset.vt === mode ? 'btn-primary' : 'btn-outline-secondary'}`;
          });
          if (videoChart) videoChart.destroy();
          let labels = [], values = [];
          if (mode === 'source') {
            labels = ['Muse MP4', 'Story Remake', 'Matrix Xong', 'Studio MP4', 'Vector MP4'];
            values = [
              fVgen.muse_mp4 || 0,
              fVgen.story_remake_mp4 || 0,
              fVgen.matrix_completed || 0,
              fVgen.studio_rendered || 0,
              fVgen.vector_remake_done || 0,
            ];
          } else if (mode === 'engine') {
            const topE = engineRows.slice(0, 6);
            labels = topE.map((e) => e.engine);
            values = topE.map((e) => e.count || 0);
          } else {
            labels = ['Matrix Scripts', 'Studio Scripts', 'Vector AI', 'Mẫu/Đã duyệt', 'Đang viết'];
            values = [
              fScripts.matrix_scripts || 0,
              fScripts.studio_scripts || 0,
              fScripts.vector_ai_scripts || 0,
              fScripts.catalog_and_verified || 0,
              fScripts.generating_now || 0,
            ];
          }
          const palette = ['#20c997', '#0d6efd', '#ffc107', '#6f42c1', '#fd7e14', '#0dcaf0', '#dc3545'];
          videoChart = new Chart(cvVideos, {
            type: 'doughnut',
            data: { labels, datasets: [{ data: values, backgroundColor: palette.slice(0, labels.length), borderWidth: 2 }] },
            options: {
              maintainAspectRatio: false,
              cutout: '60%',
              plugins: {
                legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 11 } } },
              },
            },
          });
          extraCharts.push(videoChart);
        };
        drawVideos('source');
        vcVideoCard.querySelectorAll('[data-vt]').forEach((b) => b.addEventListener('click', () => drawVideos(b.dataset.vt)));

        // 3. Render Jobs Active vs Queue Horizontal Bar
        const cvJobs = vcJobsCard.querySelector('canvas');
        const jobsChart = new Chart(cvJobs, {
          type: 'bar',
          data: {
            labels: ['Autopilot', 'Đăng TikTok', 'Vector', 'Matrix', 'Học Rig'],
            datasets: [
              {
                label: 'Đang chạy',
                data: [
                  fJobsRun.autopilot_producing || 0,
                  fJobsRun.uploading || 0,
                  fJobsRun.vector_remake || 0,
                  fJobsRun.matrix_jobs || 0,
                  fJobsRun.vector_learner || 0,
                ],
                backgroundColor: '#0d6efd',
              },
              {
                label: 'Trong Queue',
                data: [
                  fJobsQueue.autopilot_planned || 0,
                  fJobsQueue.upload_queue || 0,
                  (fJobsQueue.source_remake_queue || 0) + (fJobsQueue.kuaishou_vector_available || 0),
                  fJobsQueue.matrix_retry_wait || 0,
                  fJobsQueue.vector_learner_pending || 0,
                ],
                backgroundColor: '#ffc107',
              },
            ],
          },
          options: {
            indexAxis: 'y',
            maintainAspectRatio: false,
            plugins: {
              legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 11 } } },
            },
            scales: {
              x: { stacked: true, ticks: { precision: 0, font: { size: 10 } } },
              y: { stacked: true, ticks: { font: { size: 11 } } },
            },
          },
        });
        extraCharts.push(jobsChart);

        // 4. Render Top Niches Topics Stacked Bar
        const cvTopics = vcTopicsCard.querySelector('canvas');
        const topNiches = nicheRows.slice(0, 7);
        const topicsChart = new Chart(cvTopics, {
          type: 'bar',
          data: {
            labels: topNiches.map((r) => (NICHE_LABELS[r.niche_id] || r.niche_id).slice(0, 12)),
            datasets: [
              {
                label: 'Chủ đề gốc',
                data: topNiches.map((r) => r.curated || 0),
                backgroundColor: '#198754',
              },
              {
                label: 'AI đã gen',
                data: topNiches.map((r) => r.ai_generated || 0),
                backgroundColor: '#0dcaf0',
              },
              {
                label: 'Đã dùng',
                data: topNiches.map((r) => r.used || 0),
                backgroundColor: '#fd7e14',
              },
            ],
          },
          options: {
            maintainAspectRatio: false,
            plugins: {
              legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 11 } } },
            },
            scales: {
              x: { ticks: { font: { size: 10 }, maxRotation: 28, minRotation: 20 } },
              y: { beginAtZero: true, ticks: { precision: 0, font: { size: 10 } } },
            },
          },
        });
        extraCharts.push(topicsChart);
      }

      // --- 0. Bảng Nhà Máy Sản Xuất Nội Dung (3 Tab: Chủ Đề & Gán Kênh | Job Đang Chạy & Queue | Kịch Bản, Video & Hình Gen) ---
      const factoryTabsHtml = `
        <ul class="nav nav-tabs small px-3 pt-2" role="tablist">
          <li class="nav-item">
            <button class="nav-link active py-2 fw-semibold" data-bs-toggle="tab" data-bs-target="#tab-fac-topics" type="button">
              <i class="bi bi-lightbulb me-1 text-warning"></i>Chủ Đề &amp; Gán Kênh (${fmt.num(fTopics.niches_count || nicheRows.length)} ngách · ${fmt.num(fAssign.autopilot_mapped || 0)} kênh gán)
            </button>
          </li>
          <li class="nav-item">
            <button class="nav-link py-2 fw-semibold" data-bs-toggle="tab" data-bs-target="#tab-fac-jobs" type="button">
              <i class="bi bi-cpu me-1 text-primary"></i>Job Đang Chạy (${fmt.num(fJobs.running_total || 0)}) &amp; Hàng Đợi Queue (${fmt.num(fJobs.queued_total || 0)})
            </button>
          </li>
          <li class="nav-item">
            <button class="nav-link py-2 fw-semibold" data-bs-toggle="tab" data-bs-target="#tab-fac-assets" type="button">
              <i class="bi bi-collection-play me-1 text-success"></i>Kịch Bản (${fmt.num(fScripts.total || 0)}) · Video Đã Gen (${fmt.num(fVgen.total_mp4_on_disk || 0)}) · Hình Gen (${fmt.num(fImgs.total_generated || 0)})
            </button>
          </li>
        </ul>
        <div class="tab-content p-3">
          <!-- Tab 1: Chủ đề & Gán kênh -->
          <div class="tab-pane fade show active" id="tab-fac-topics">
            <div class="row g-2 mb-3 small">
              <div class="col-md-3 col-6">
                <div class="p-2 border rounded bg-body-tertiary">
                  <div class="text-body-secondary">Tổng kho chủ đề</div>
                  <div class="fs-5 fw-bold text-primary">${fmt.num(fTopics.total || 0)}</div>
                  <div class="cell-sub">${fmt.num(fTopics.curated || 0)} gốc · ${fmt.num(fTopics.ai_generated || 0)} AI gen · ${fmt.num(fTopics.matrix_ready || 0)} Matrix</div>
                </div>
              </div>
              <div class="col-md-3 col-6">
                <div class="p-2 border rounded bg-body-tertiary">
                  <div class="text-body-secondary">Chủ đề đã xuất bản / dùng</div>
                  <div class="fs-5 fw-bold text-success">${fmt.num(fTopics.used_history || 0)}</div>
                  <div class="cell-sub">Lưu vết chống trùng theo từng ngách</div>
                </div>
              </div>
              <div class="col-md-3 col-6">
                <div class="p-2 border rounded bg-body-tertiary">
                  <div class="text-body-secondary">Gán kênh Autopilot 1:1</div>
                  <div class="fs-5 fw-bold text-info">${fmt.num(fAssign.autopilot_mapped || 0)} / ${fmt.num(totalCh)}</div>
                  <div class="cell-sub">Ngôn ngữ: ${esc(langSummary)} · Chưa gán: ${fmt.num(fAssign.unassigned_autopilot || 0)}</div>
                </div>
              </div>
              <div class="col-md-3 col-6">
                <div class="p-2 border rounded bg-body-tertiary">
                  <div class="text-body-secondary">Gán nguồn Remake &amp; Cấu hình</div>
                  <div class="fs-5 fw-bold">${fmt.num(fAssign.matrix_configs || 0)} config</div>
                  <div class="cell-sub">Kuaishou Vector: ${fmt.num(fAssign.kuaishou_vector_sources || 0)} · Muse: ${fmt.num(fAssign.muse_sources || 0)} · POV: ${fmt.num(fAssign.pov_sources || 0)}</div>
                </div>
              </div>
            </div>
            <div class="table-responsive" style="max-height: 290px;">
              <table class="table table-sm table-hover align-middle mb-0 small">
                <thead class="table-light sticky-top">
                  <tr>
                    <th>Ngách chủ đề (Niche)</th>
                    <th class="text-center">Số kênh gán</th>
                    <th class="text-end">Chủ đề gốc (.txt)</th>
                    <th class="text-end">Chủ đề AI đã gen</th>
                    <th class="text-end">Tổng kho</th>
                    <th class="text-end">Lượt đã dùng</th>
                  </tr>
                </thead>
                <tbody>
                  ${nicheRows.map((r) => `
                    <tr>
                      <td class="fw-semibold">${esc(nicheLabel(r.niche_id))}</td>
                      <td class="text-center">
                        <span class="badge ${r.channels > 0 ? 'text-bg-primary' : 'text-bg-secondary'}">${fmt.num(r.channels)} kênh</span>
                      </td>
                      <td class="text-end">${fmt.num(r.curated)}</td>
                      <td class="text-end text-info fw-semibold">+${fmt.num(r.ai_generated)}</td>
                      <td class="text-end fw-bold">${fmt.num(r.total_pool)}</td>
                      <td class="text-end text-success">${fmt.num(r.used)}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
          </div>

          <!-- Tab 2: Job đang chạy & Hàng đợi Queue -->
          <div class="tab-pane fade" id="tab-fac-jobs">
            <div class="table-responsive">
              <table class="table table-sm table-bordered align-middle mb-0 small">
                <thead class="table-light">
                  <tr>
                    <th>Dây chuyền / Bộ phận xử lý</th>
                    <th class="text-end">Đang chạy (Active)</th>
                    <th class="text-end">Đang trong Queue</th>
                    <th class="text-end">Đã hoàn tất / Xuất bản</th>
                    <th>Ghi chú trạng thái</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-robot me-1 text-warning"></i>Kế hoạch Autopilot (Plans)</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.autopilot_producing || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num(fJobsQueue.autopilot_planned || 0)}</td>
                    <td class="text-end text-success">${fmt.num(fVgen.matrix_completed || 0)}</td>
                    <td class="text-body-secondary">Tự động sinh chủ đề, kịch bản và dựng video mỗi ngày</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-boxes me-1 text-info"></i>Matrix Factory Jobs (12 Engine)</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.matrix_jobs || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num(fJobsQueue.matrix_retry_wait || 0)} (Retry wait)</td>
                    <td class="text-end text-success">${fmt.num(fVgen.matrix_completed || 0)}</td>
                    <td class="text-body-secondary">Đang viết kịch bản / QA: ${fmt.num(fScripts.generating_now || 0)} job</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-bezier2 me-1 text-success"></i>Vector Remake &amp; Kuaishou Vector</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.vector_remake || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num((fJobsQueue.source_remake_queue || 0) + (fJobsQueue.kuaishou_vector_available || 0))}</td>
                    <td class="text-end text-success">${fmt.num(fVgen.vector_remake_done || 0)}</td>
                    <td class="text-body-secondary">Source Remake queue: ${fmt.num(fJobsQueue.source_remake_queue || 0)} · Kuaishou sẵn có: ${fmt.num(fJobsQueue.kuaishou_vector_available || 0)}</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-cpu me-1 text-secondary"></i>AI Tự Học Rig Vector (Vector Learner)</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.vector_learner || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num(fJobsQueue.vector_learner_pending || 0)}</td>
                    <td class="text-end text-success">${fmt.num(vl.learned_rigs || 0)} rig</td>
                    <td class="text-body-secondary">Engine: <b>${vl.engine === 'gemini_web' ? 'Gemini Web' : 'Gemini API'}</b> ${vl.busy ? `· Đang vẽ: ${esc(vl.busy)}` : ''}</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-camera-reels me-1 text-danger"></i>Dây chuyền Kuaishou &rarr; Muse Remake</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.muse_remake || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num(fJobsQueue.muse_queue || 0)} (+${fmt.num(fJobsQueue.muse_available || 0)} nguồn)</td>
                    <td class="text-end text-success">${fmt.num(fVgen.muse_mp4 || 0)} MP4</td>
                    <td class="text-body-secondary">${fmt.num(fAssign.muse_sources || 0)} profile nguồn Kuaishou Muse</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-cloud-upload me-1 text-primary"></i>Hàng Đợi Đăng TikTok (Upload Tasks)</td>
                    <td class="text-end fw-bold text-primary">${fmt.num(fJobsRun.uploading || 0)}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num(fJobsQueue.upload_queue || 0)} (${fmt.num(up.due_24h || 0)} bài 24h tới)</td>
                    <td class="text-end text-success">${fmt.num(up.success || 0)}</td>
                    <td class="text-body-secondary">Đã đăng 24h qua: +${fmt.num(up.published_24h || 0)} · Lỗi: ${fmt.num(up.failed || 0)} · Cần KT: ${fmt.num(up.needs_check || 0)}</td>
                  </tr>
                  <tr>
                    <td class="fw-semibold"><i class="bi bi-images me-1 text-info"></i>Hàng Đợi Tạo Ảnh AI &amp; Render</td>
                    <td class="text-end fw-bold text-primary">${fmt.num((fJobsRun.ai_images || 0) + (fJobsRun.render_tasks || 0))}</td>
                    <td class="text-end fw-semibold text-warning">${fmt.num((fJobsQueue.ai_images_queue || 0) + (fJobsQueue.render_queue || 0))}</td>
                    <td class="text-end text-success">${fmt.num(fImgs.total_generated || 0)} ảnh</td>
                    <td class="text-body-secondary">Asset Ledger: ${fmt.num(fImgs.asset_ledger || 0)} ảnh đối soát SHA256/pHash</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Tab 3: Kịch bản, Video đã gen theo Engine & Hình ảnh -->
          <div class="tab-pane fade" id="tab-fac-assets">
            <div class="row g-3 small">
              <div class="col-md-4">
                <div class="border rounded p-3 h-100 bg-body-tertiary">
                  <div class="fw-bold text-uppercase text-body-secondary mb-2"><i class="bi bi-journal-text me-1"></i>Kịch Bản &amp; Lồng Tiếng (${fmt.num(fScripts.total || 0)})</div>
                  <dl class="row kv mb-0">
                    <dt class="col-8">Kịch bản Matrix Factory</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fScripts.matrix_scripts || 0)}</dd>
                    <dt class="col-8">Kịch bản dự án Studio</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fScripts.studio_scripts || 0)}</dd>
                    <dt class="col-8">Kịch bản Vector AI (Storyboard)</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fScripts.vector_ai_scripts || 0)}</dd>
                    <dt class="col-8">Kịch bản mẫu &amp; Đã duyệt</dt><dd class="col-4 text-end">${fmt.num(fScripts.catalog_and_verified || 0)}</dd>
                    <dt class="col-8">Kịch bản đang viết / QA</dt><dd class="col-4 text-end text-primary fw-bold">${fmt.num(fScripts.generating_now || 0)}</dd>
                    <dt class="col-8">Phân cảnh chữ (Scene Text)</dt><dd class="col-4 text-end">${fmt.num(fScripts.scene_texts || 0)}</dd>
                    <dt class="col-8">File lồng tiếng (Narration TTS)</dt><dd class="col-4 text-end text-success fw-semibold">${fmt.num(fScripts.narrations || 0)}</dd>
                  </dl>
                </div>
              </div>
              <div class="col-md-4">
                <div class="border rounded p-3 h-100 bg-body-tertiary">
                  <div class="fw-bold text-uppercase text-body-secondary mb-2"><i class="bi bi-film me-1"></i>Video Đã Gen (${fmt.num(fVgen.total_mp4_on_disk || 0)} MP4)</div>
                  <dl class="row kv mb-2">
                    <dt class="col-8">Studio đã render MP4</dt><dd class="col-4 text-end fw-semibold text-success">${fmt.num(fVgen.studio_rendered || 0)} / ${fmt.num(fVgen.studio_projects || 0)}</dd>
                    <dt class="col-8">Matrix hoàn tất (Scheduled/Ready)</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fVgen.matrix_completed || 0)}</dd>
                    <dt class="col-8">Story Remake MP4</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fVgen.story_remake_mp4 || 0)}</dd>
                    <dt class="col-8">Muse Remake &amp; Muse Films</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fVgen.muse_mp4 || 0)}</dd>
                    <dt class="col-8">Vector Remake hoàn tất</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fVgen.vector_remake_done || 0)}</dd>
                    <dt class="col-8">POV / Mascot / Dola MP4</dt><dd class="col-4 text-end">${fmt.num(fVgen.pov_and_other_mp4 || 0)}</dd>
                  </dl>
                  <div class="small text-body-secondary mb-1">Phân bổ theo 12 Engine Matrix:</div>
                  <div class="d-flex flex-wrap gap-1">
                    ${engineRows.map((e) => `<span class="badge text-bg-light border">${esc(e.engine)}: <b>${fmt.num(e.count)}</b></span>`).join('')}
                  </div>
                </div>
              </div>
              <div class="col-md-4">
                <div class="border rounded p-3 h-100 bg-body-tertiary">
                  <div class="fw-bold text-uppercase text-body-secondary mb-2"><i class="bi bi-images me-1"></i>Kho Hình Đã Gen (${fmt.num(fImgs.total_generated || 0)})</div>
                  <dl class="row kv mb-0">
                    <dt class="col-8">Ảnh phân cảnh Matrix (Scene Image)</dt><dd class="col-4 text-end fw-semibold text-success">${fmt.num(fImgs.matrix_scene_images || 0)}</dd>
                    <dt class="col-8">Đồ hoạ Canvas &amp; SVG Matrix</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fImgs.matrix_graphics || 0)}</dd>
                    <dt class="col-8">File ảnh AI trên đĩa (generated_images)</dt><dd class="col-4 text-end fw-semibold">${fmt.num(fImgs.generated_images_disk || 0)}</dd>
                    <dt class="col-8">Ảnh đối soát Asset Ledger (pHash)</dt><dd class="col-4 text-end text-info fw-semibold">${fmt.num(fImgs.asset_ledger || 0)}</dd>
                    <dt class="col-8">Hàng đợi Ảnh AI đang chờ / xử lý</dt><dd class="col-4 text-end text-warning fw-bold">${fmt.num((fImgs.queue_pending || 0) + (fImgs.queue_processing || 0))}</dd>
                    <dt class="col-8">Ảnh AI hoàn tất / Thư viện DB</dt><dd class="col-4 text-end">${fmt.num(fImgs.queue_completed || 0)} / ${fmt.num(fImgs.library_db || 0)}</dd>
                  </dl>
                </div>
              </div>
            </div>
          </div>
        </div>
      `;

      ctx.el.querySelector('[data-slot=factory]').append(card({
        title: 'Nhà Máy Sản Xuất Nội Dung: Chủ Đề · Gán Kênh · Kịch Bản · Video Gen · Hình Gen · Job Queue',
        icon: 'buildings',
        bodyCls: 'p-0',
        tools: `<a class="btn btn-tool" href="#/flow" title="Mở Dây chuyền"><i class="bi bi-box-arrow-up-right"></i></a>`,
        body: factoryTabsHtml,
      }));

      // --- 1. Biểu đồ đa chế độ (Lượt xem & Follower | Lượt thích & Video | Doanh thu & RPM) ---
      const firstPt = histDays.length ? histDays[0] : null;
      const lastPt = histDays.length ? histDays[histDays.length - 1] : null;
      const deltaViews = firstPt && lastPt ? (lastPt.views || 0) - (firstPt.views || 0) : 0;
      const deltaFollowers = firstPt && lastPt ? (lastPt.followers || 0) - (firstPt.followers || 0) : 0;
      const deltaLikes = firstPt && lastPt ? (lastPt.likes || 0) - (firstPt.likes || 0) : 0;
      const deltaVideos = firstPt && lastPt ? (lastPt.videos || 0) - (firstPt.videos || 0) : 0;

      const chartTools = `
        <div class="d-flex align-items-center gap-2 flex-wrap">
          <div class="btn-group btn-group-sm" role="group" data-chart-modes>
            <button type="button" class="btn ${chartMode === 'audience' ? 'btn-primary' : 'btn-outline-secondary'}" data-mode="audience">Lượt xem & Follower</button>
            <button type="button" class="btn ${chartMode === 'engagement' ? 'btn-primary' : 'btn-outline-secondary'}" data-mode="engagement">Lượt thích & Video</button>
            <button type="button" class="btn ${chartMode === 'revenue' ? 'btn-primary' : 'btn-outline-secondary'}" data-mode="revenue">Doanh thu & RPM</button>
          </div>
          <select class="form-select form-select-sm" data-days style="width:auto">
            ${[7, 30, 90].map((n) => `<option value="${n}" ${n === days ? 'selected' : ''}>${n} ngày</option>`).join('')}
          </select>
        </div>`;

      const chartSummaryBar = histDays.length >= 2 ? `
        <div class="row g-2 mb-3 text-center bg-body-tertiary rounded p-2 mx-0 small">
          <div class="col-3 border-end">
            <div class="text-body-secondary">Tăng trưởng View (${days}d)</div>
            <div class="fs-6">${formatDelta(deltaViews)} <span class="text-body-secondary small">(tổng ${fmt.num(lastPt.views || ch.views || 0)})</span></div>
          </div>
          <div class="col-3 border-end">
            <div class="text-body-secondary">Tăng trưởng Follower</div>
            <div class="fs-6">${formatDelta(deltaFollowers)} <span class="text-body-secondary small">(tổng ${fmt.num(lastPt.followers || ch.followers || 0)})</span></div>
          </div>
          <div class="col-3 border-end">
            <div class="text-body-secondary">Tăng trưởng Tim</div>
            <div class="fs-6">${formatDelta(deltaLikes)} <span class="text-body-secondary small">(tổng ${fmt.num(lastPt.likes || ch.likes || 0)})</span></div>
          </div>
          <div class="col-3">
            <div class="text-body-secondary">Thêm Video Mới</div>
            <div class="fs-6">${formatDelta(deltaVideos)} <span class="text-body-secondary small">(tổng ${fmt.num(lastPt.videos || ch.videos || 0)})</span></div>
          </div>
        </div>` : '';

      const chartCard = card({
        title: 'Biểu đồ tăng trưởng toàn đội kênh (đã khử nhiễu ngày quét lẻ)',
        icon: 'graph-up-arrow',
        tools: chartTools,
        body: histDays.length
          ? `${chartSummaryBar}<div style="height:275px"><canvas></canvas></div>`
          : empty('Chưa có lịch sử quét kênh'),
      });
      ctx.el.querySelector('[data-slot=chart]').append(chartCard);

      chartCard.querySelector('[data-days]').addEventListener('change', (e) => {
        location.hash = `#/dashboard?days=${e.target.value}&mode=${chartMode}`;
      });

      let chartInstance = null;
      const canvas = chartCard.querySelector('canvas');
      const renderChartMode = (mode) => {
        chartMode = mode;
        chartCard.querySelectorAll('[data-mode]').forEach((b) => {
          b.className = `btn ${b.dataset.mode === mode ? 'btn-primary' : 'btn-outline-secondary'}`;
        });
        if (!canvas || !window.Chart) return;
        if (chartInstance) chartInstance.destroy();
        const style = getComputedStyle(document.body);
        const cPrimary = style.getPropertyValue('--bs-primary').trim() || '#0d6efd';
        const cInfo = style.getPropertyValue('--bs-info').trim() || '#0dcaf0';
        const cSuccess = style.getPropertyValue('--bs-success').trim() || '#198754';
        const cDanger = style.getPropertyValue('--bs-danger').trim() || '#dc3545';
        const cWarning = style.getPropertyValue('--bs-warning').trim() || '#ffc107';

        let datasets = [];
        if (mode === 'audience') {
          datasets = [
            {
              label: 'Tổng Lượt xem',
              data: histDays.map((x) => x.views || 0),
              borderColor: cInfo,
              backgroundColor: 'rgba(13, 202, 240, 0.12)',
              fill: true,
              tension: 0.3,
              yAxisID: 'y',
            },
            {
              label: 'Tổng Follower',
              data: histDays.map((x) => x.followers || 0),
              borderColor: cPrimary,
              backgroundColor: 'transparent',
              tension: 0.3,
              yAxisID: 'y1',
            },
          ];
        } else if (mode === 'engagement') {
          datasets = [
            {
              label: 'Tổng Lượt thích (Tim)',
              data: histDays.map((x) => x.likes || 0),
              borderColor: cDanger,
              backgroundColor: 'rgba(220, 53, 69, 0.10)',
              fill: true,
              tension: 0.3,
              yAxisID: 'y',
            },
            {
              label: 'Tổng số Video trên kênh',
              data: histDays.map((x) => x.videos || 0),
              borderColor: cWarning,
              backgroundColor: 'transparent',
              tension: 0.3,
              yAxisID: 'y1',
            },
          ];
        } else {
          datasets = [
            {
              label: 'Doanh thu cộng gộp',
              data: histDays.map((x) => x.earned || 0),
              borderColor: cSuccess,
              backgroundColor: 'rgba(25, 135, 84, 0.10)',
              fill: true,
              tension: 0.3,
              yAxisID: 'y',
            },
            {
              label: 'RPM trung bình',
              data: histDays.map((x) => x.rpm || 0),
              borderColor: cPrimary,
              backgroundColor: 'transparent',
              tension: 0.3,
              yAxisID: 'y1',
            },
          ];
        }

        chartInstance = new Chart(canvas, {
          type: 'line',
          data: {
            labels: histDays.map((x) => x.day.slice(5)),
            datasets,
          },
          options: {
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
              tooltip: {
                callbacks: {
                  afterBody(items) {
                    const idx = items[0] ? items[0].dataIndex : -1;
                    const row = histDays[idx];
                    if (!row) return '';
                    return `Quét trong ngày: ${row.channels} kênh (Đội kênh: ${row.fleet_channels || row.channels} kênh)`;
                  },
                },
              },
            },
            scales: {
              y: { beginAtZero: false, ticks: { precision: 0 } },
              y1: { position: 'right', beginAtZero: false, ticks: { precision: 0 }, grid: { drawOnChartArea: false } },
            },
          },
        });
      };

      renderChartMode(chartMode);
      chartCard.querySelectorAll('[data-mode]').forEach((btn) => {
        btn.addEventListener('click', () => renderChartMode(btn.dataset.mode));
      });
      ctx.onLeave(() => {
        if (chartInstance) chartInstance.destroy();
      });

      // --- 2. Bảng Sức Khoẻ Đội Kênh & Ngâm VPN 24h ---
      const soakingList = hl.soaking_list || [];
      const healthBody = `
        <div class="mb-3">
          <div class="d-flex justify-content-between small mb-1">
            <span><i class="bi bi-check-circle-fill text-success me-1"></i>Kênh sạch hoạt động: <b>${fmt.num(hl.healthy_total || 0)}</b> (${healthyPct}%)</span>
            <span><i class="bi bi-shield-lock-fill text-info me-1"></i>Ngâm VPN 24h: <b>${fmt.num(hl.shadowban_soaking || 0)}</b></span>
          </div>
          <div class="progress" style="height: 10px;">
            <div class="progress-bar bg-success" style="width: ${healthyPct}%" title="Kênh sạch: ${hl.healthy_total || 0}"></div>
            <div class="progress-bar bg-info" style="width: ${soakPct}%" title="Đang ngâm VPN 24h: ${hl.shadowban_soaking || 0}"></div>
            <div class="progress-bar bg-warning" style="width: ${sbPct}%" title="Đang dính cờ Shadowban: ${hl.shadowban_active || 0}"></div>
          </div>
        </div>

        <div class="row g-2 mb-3 text-center small">
          <div class="col-4">
            <div class="border rounded p-2 bg-body-tertiary">
              <div class="text-body-secondary">Nuôi nick (&lt;100 fl)</div>
              <div class="fw-bold fs-6 text-primary">${fmt.num(hl.warmup_total || 0)}</div>
            </div>
          </div>
          <div class="col-4">
            <div class="border rounded p-2 bg-body-tertiary">
              <div class="text-body-secondary">Tăng tốc / Đà BKT</div>
              <div class="fw-bold fs-6 text-success">${fmt.num((hl.ramp_up_total || 0) + (hl.scale_bkt_total || 0))}</div>
            </div>
          </div>
          <div class="col-4">
            <div class="border rounded p-2 bg-body-tertiary">
              <div class="text-body-secondary">Sạch rỗng lịch</div>
              <div class="fw-bold fs-6 text-warning">${fmt.num(hl.starved_total || 0)}</div>
            </div>
          </div>
        </div>

        <div class="mb-3">
          <div class="small fw-semibold text-body-secondary mb-1">Phân bổ Quốc gia & Lượt xem:</div>
          <div class="d-flex flex-wrap gap-1">
            ${countries.map((c) => `
              <span class="badge text-bg-light border text-body">
                ${esc(flagLabel(c.country))}: <b>${fmt.num(c.count)}</b> kênh · <span class="text-info">${fmt.num(c.views)} view</span>
              </span>
            `).join('')}
          </div>
        </div>

        <div>
          <div class="d-flex justify-content-between align-items-center mb-1">
            <span class="small fw-semibold text-body-secondary">Kênh đang ngâm đúng VPN 24h (${fmt.num(hl.shadowban_soaking || 0)}):</span>
            <a href="#/channels" class="small text-decoration-none">Xem tất cả &rarr;</a>
          </div>
          ${soakingList.length ? `
            <ul class="list-group list-group-flush small border rounded">
              ${soakingList.slice(0, 4).map((s) => `
                <li class="list-group-item py-1 px-2 d-flex justify-content-between align-items-center">
                  <div class="text-truncate">
                    <span class="fw-semibold">@${esc(s.username)}</span>
                    <span class="badge text-bg-light border ms-1">${esc(s.country)}</span>
                    <div class="cell-sub text-truncate">${esc(s.vpn_config || 'Chưa gắn VPN')} · Đảo feed ${fmt.num(s.soak_count || 0)} lần</div>
                  </div>
                  <div class="text-end text-nowrap ms-2">
                    <span class="badge text-bg-info">${esc(restRemaining(s.rest_until))}</span>
                  </div>
                </li>
              `).join('')}
            </ul>
          ` : `<div class="text-body-secondary small fst-italic py-2">Không có kênh nào đang khoá ngâm VPN.</div>`}
        </div>
      `;

      ctx.el.querySelector('[data-slot=health]').append(card({
        title: 'Sức khoẻ Đội Kênh & Ngâm VPN',
        icon: 'heart-pulse',
        tools: `<a class="btn btn-tool" href="#/channels" title="Quản lý kênh"><i class="bi bi-box-arrow-up-right"></i></a>`,
        body: healthBody,
      }));

      // --- 3. Panel Lịch sắp đăng & Chẩn đoán video kênh ---
      const nextList = up.next || [];
      const scheduleHtml = `
        <ul class="nav nav-tabs nav-fill small px-2 pt-2" role="tablist">
          <li class="nav-item">
            <button class="nav-link active py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-next" type="button">
              <i class="bi bi-clock-history me-1"></i>Sắp đăng (${fmt.num(nextList.length)})
            </button>
          </li>
          <li class="nav-item">
            <button class="nav-link py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-pipe" type="button">
              <i class="bi bi-cpu me-1"></i>Dây chuyền & AI
            </button>
          </li>
        </ul>
        <div class="tab-content">
          <div class="tab-pane fade show active" id="tab-dash-next">
            ${nextList.length ? `
              <ul class="list-group list-group-flush small">
                ${nextList.map((t) => `
                  <li class="list-group-item d-flex justify-content-between align-items-center gap-2 py-2">
                    <div class="text-truncate">
                      <div class="fw-semibold text-truncate">
                        <span class="badge text-bg-light border me-1">${esc(flagLabel(t.country))}</span>
                        @${esc(t.username)}
                        ${t.is_resting ? '<span class="badge text-bg-info ms-1">Đang ngâm VPN</span>' : ''}
                      </div>
                      <div class="text-body-secondary text-truncate" title="${esc(t.caption)}">${esc(t.caption || '(không caption)')}</div>
                    </div>
                    <div class="text-end text-nowrap">
                      <div class="small fw-semibold">${fmt.time(t.schedule_time)}</div>
                      <div class="cell-sub">#${t.id}</div>
                    </div>
                  </li>
                `).join('')}
              </ul>
            ` : empty('Không có bài nào đang chờ')}
          </div>
          <div class="tab-pane fade p-3 small" id="tab-dash-pipe">
            <div class="mb-2 fw-semibold text-uppercase text-body-secondary">Dây chuyền Kuaishou &rarr; Vector</div>
            <dl class="row kv mb-3">
              <dt class="col-7">Trạng thái worker</dt>
              <dd class="col-5 text-end">${vp.running ? '<span class="badge text-bg-success">Đang chạy</span>' : '<span class="badge text-bg-secondary">Dừng</span>'}</dd>
              <dt class="col-7">Nguồn Kuaishou</dt>
              <dd class="col-5 text-end fw-semibold">${fmt.num(vp.sources || 0)} profile</dd>
              <dt class="col-7">Video Vector hoàn tất</dt>
              <dd class="col-5 text-end text-success fw-semibold">${fmt.num(vpVids.done || 0)}</dd>
              <dt class="col-7">Nguồn sẵn sàng dựng</dt>
              <dd class="col-5 text-end">${fmt.num(vpVids.available || 0)} chờ · ${fmt.num(vpVids.making || 0)} đang dựng</dd>
            </dl>
            <div class="mb-2 fw-semibold text-uppercase text-body-secondary">AI Tự học Vector (Remake Learn)</div>
            <dl class="row kv mb-3">
              <dt class="col-7">Engine đang dùng</dt>
              <dd class="col-5 text-end">
                <span class="badge ${vl.engine === 'gemini_web' ? 'text-bg-info' : 'text-bg-primary'}">
                  ${vl.engine === 'gemini_web' ? 'Gemini Web (Bản Web)' : 'Gemini API'}
                </span>
              </dd>
              <dt class="col-7">Đang vẽ đối tượng</dt>
              <dd class="col-5 text-end">${vl.busy ? `<span class="badge text-bg-warning">${esc(vl.busy)}</span>` : 'Rảnh'}</dd>
              <dt class="col-7">Tổng rig đã học</dt>
              <dd class="col-5 text-end fw-semibold text-success">${fmt.num(vl.learned_rigs || 0)} rig</dd>
              <dt class="col-7">Hàng đợi chờ học</dt>
              <dd class="col-5 text-end">${fmt.num(vl.pending || 0)} chờ · ${fmt.num(vl.generating || 0)} đang tạo</dd>
            </dl>
            <div class="mb-2 fw-semibold text-uppercase text-body-secondary">Chẩn đoán Video Kênh (${fmt.num(tv.total || 0)} bài)</div>
            <div class="d-flex gap-2 flex-wrap">
              <span class="badge text-bg-success">Sạch (NORMAL): ${fmt.num(tv.normal || 0)}</span>
              <span class="badge text-bg-warning">Ít đề xuất: ${fmt.num(tv.low_reach || 0)}</span>
              <span class="badge text-bg-danger">0 View / Cờ: ${fmt.num(tv.flop || 0)}</span>
            </div>
          </div>
        </div>
      `;

      ctx.el.querySelector('[data-slot=schedule]').append(card({
        title: 'Lịch sắp đăng & Dây chuyền',
        icon: 'calendar-check',
        bodyCls: 'p-0',
        tools: `<a class="btn btn-tool" href="#/upload" title="Mở lịch đăng"><i class="bi bi-box-arrow-up-right"></i></a>`,
        body: scheduleHtml,
      }));

      // --- 4. Panel Top Kênh & Top Video Hiệu Quả Nhất ---
      const topCh = d.top_channels || [];
      const topVd = d.top_videos || [];
      const leadersHtml = `
        <ul class="nav nav-tabs nav-fill small px-2 pt-2" role="tablist">
          <li class="nav-item">
            <button class="nav-link active py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-topch" type="button">
              <i class="bi bi-trophy me-1"></i>Top Kênh (${fmt.num(topCh.length)})
            </button>
          </li>
          <li class="nav-item">
            <button class="nav-link py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-topvd" type="button">
              <i class="bi bi-fire me-1"></i>Top Video (${fmt.num(topVd.length)})
            </button>
          </li>
        </ul>
        <div class="tab-content">
          <div class="tab-pane fade show active" id="tab-dash-topch">
            ${topCh.length ? `
              <ul class="list-group list-group-flush small">
                ${topCh.map((c, idx) => `
                  <li class="list-group-item d-flex justify-content-between align-items-center py-2">
                    <div class="text-truncate">
                      <span class="badge ${idx < 3 ? 'text-bg-warning' : 'text-bg-light border'} me-1">#${idx + 1}</span>
                      <a href="#/channels" class="fw-semibold text-decoration-none">@${esc(c.username)}</a>
                      <span class="badge text-bg-light border ms-1">${esc(flagLabel(c.country))}</span>
                      <div class="cell-sub">${fmt.num(c.followers)} follower · ${fmt.num(c.likes)} tim · ${fmt.num(c.videos)} video</div>
                    </div>
                    <div class="text-end text-nowrap ms-2">
                      <div class="fw-bold text-info">${fmt.num(c.views)}</div>
                      <div class="cell-sub">lượt xem</div>
                    </div>
                  </li>
                `).join('')}
              </ul>
            ` : empty('Chưa có dữ liệu kênh')}
          </div>
          <div class="tab-pane fade" id="tab-dash-topvd">
            ${topVd.length ? `
              <ul class="list-group list-group-flush small">
                ${topVd.map((v, idx) => `
                  <li class="list-group-item d-flex justify-content-between align-items-center py-2">
                    <div class="text-truncate">
                      <div>
                        <span class="badge ${idx < 3 ? 'text-bg-danger' : 'text-bg-light border'} me-1">#${idx + 1}</span>
                        <span class="fw-semibold">@${esc(v.username)}</span>
                        <span class="badge text-bg-light border ms-1">${esc(flagLabel(v.country))}</span>
                      </div>
                      <div class="text-body-secondary text-truncate" title="${esc(v.desc)}">
                        ${v.video_url ? `<a href="${esc(v.video_url)}" target="_blank" rel="noopener" class="text-decoration-none">${esc(v.desc || v.video_id)}</a>` : esc(v.desc || v.video_id)}
                      </div>
                    </div>
                    <div class="text-end text-nowrap ms-2">
                      <div class="fw-bold text-primary">${fmt.num(v.views)} view</div>
                      <div class="cell-sub">${fmt.num(v.likes)} tim · ${fmt.num(v.comments)} cmt</div>
                    </div>
                  </li>
                `).join('')}
              </ul>
            ` : empty('Chưa có video nào được quét')}
          </div>
        </div>
      `;

      ctx.el.querySelector('[data-slot=leaders]').append(card({
        title: 'Bảng Xếp Hạng Hiệu Suất',
        icon: 'award',
        bodyCls: 'p-0',
        tools: `<a class="btn btn-tool" href="#/account-stats" title="Xem thống kê chi tiết"><i class="bi bi-box-arrow-up-right"></i></a>`,
        body: leadersHtml,
      }));

      // --- 5. Panel Cảnh Báo Sức Khoẻ & Lỗi Gần Đây ---
      const attList = hl.attention_list || [];
      const errList = d.recent_errors || [];
      const alertsHtml = `
        <ul class="nav nav-tabs nav-fill small px-2 pt-2" role="tablist">
          <li class="nav-item">
            <button class="nav-link active py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-att" type="button">
              <i class="bi bi-shield-exclamation me-1"></i>Cần xử lý (${fmt.num(attList.length)})
            </button>
          </li>
          <li class="nav-item">
            <button class="nav-link py-1" data-bs-toggle="tab" data-bs-target="#tab-dash-err" type="button">
              <i class="bi bi-exclamation-triangle me-1"></i>Lỗi đăng/dựng (${fmt.num(errList.length)})
            </button>
          </li>
        </ul>
        <div class="tab-content">
          <div class="tab-pane fade show active" id="tab-dash-att">
            ${attList.length ? `
              <ul class="list-group list-group-flush small">
                ${attList.map((a) => `
                  <li class="list-group-item py-2 d-flex justify-content-between align-items-start gap-2">
                    <div class="text-truncate">
                      <div>
                        <a href="#/channels" class="fw-semibold text-decoration-none">@${esc(a.username)}</a>
                        <span class="badge text-bg-light border ms-1">${esc(flagLabel(a.country))}</span>
                        <span class="badge ${a.health_state === 'shadowban' ? 'text-bg-danger' : 'text-bg-warning'} ms-1">
                          ${a.health_state === 'shadowban' ? 'Cờ Shadowban' : (a.queued_tasks === 0 ? 'Rỗng lịch' : 'Cần chú ý')}
                        </span>
                      </div>
                      <div class="text-body-secondary text-wrap small mt-1">${esc(a.recommendation)}</div>
                    </div>
                    ${a.health_state === 'shadowban' ? `
                      <button class="btn btn-xs btn-outline-info text-nowrap" data-soak-ch="${a.channel_id}" title="Đưa kênh này vào ngâm đúng VPN 24h">
                        Ngâm 24h
                      </button>
                    ` : ''}
                  </li>
                `).join('')}
              </ul>
            ` : empty('Toàn bộ kênh đều đang ở trạng thái tốt', 'emoji-smile')}
          </div>
          <div class="tab-pane fade" id="tab-dash-err">
            ${errList.length ? `
              <ul class="list-group list-group-flush small">
                ${errList.map((e) => `
                  <li class="list-group-item py-2">
                    <div class="d-flex justify-content-between align-items-center mb-1">
                      <span>
                        <span class="badge text-bg-danger me-1">${esc(e.kind)} #${e.id}</span>
                        ${e.username ? `<span class="fw-semibold">@${esc(e.username)}</span>` : ''}
                      </span>
                      <span class="cell-sub">${fmt.ago(e.at)}</span>
                    </div>
                    <div class="text-body-secondary text-break">${esc(e.message)}</div>
                  </li>
                `).join('')}
              </ul>
            ` : empty('Không có lỗi gần đây', 'emoji-smile')}
          </div>
        </div>
      `;

      const alertsCard = card({
        title: 'Khuyến nghị & Cảnh báo',
        icon: 'bell',
        tone: (hl.shadowban_active || 0) > 0 || errList.length > 0 ? 'warning' : '',
        bodyCls: 'p-0',
        tools: `<a class="btn btn-tool" href="#/upload?status=FAILED" title="Xem task lỗi"><i class="bi bi-box-arrow-up-right"></i></a>`,
        body: alertsHtml,
      });
      ctx.el.querySelector('[data-slot=alerts]').append(alertsCard);

      alertsCard.querySelectorAll('[data-soak-ch]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const cid = Number(btn.dataset.soakCh);
          btn.disabled = true;
          try {
            const res = await api.post(`/api/channels/${cid}/rest`, { days: 1.0, reason: 'ngâm đúng VPN 24h từ Dashboard' });
            toast(res.message || `Đã đưa kênh #${cid} vào ngâm VPN 24h`, 'success');
            await this.render(ctx);
          } catch (err) {
            toast(err.message || String(err), 'danger');
            btn.disabled = false;
          }
        });
      });

      ctx.every(60000, () => App.refreshBadges());
    },
  });
})();
