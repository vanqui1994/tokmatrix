/* Canvas Remake:
   1. Video & Nguồn Vector (kuaishou_vector + source_remake)
   2. Tự học Remake Canvas (vector_learner + vector_learning + vector_learned)
   3. Dự án Canvas thủ công (remake_pipeline) */
(function () {
  const { api, esc, fmt, toast, card, dataTable, bindActions, modal, formModal, confirm, badge, empty, tabs, statBox } = App;
  const KEY = 'tm-remake-tasks';
  const tracked = () => { try { return JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (_) { return []; } };
  const track = (ids) => { try { localStorage.setItem(KEY, JSON.stringify(ids.slice(0, 20))); } catch (_) {} };

  async function renderVectorTab(body, ctx) {
    body.innerHTML = `
      <div class="row g-3 mb-3" data-kpis></div>
      <div data-sources></div>
      <div data-videos></div>`;

    const srcCard = card({
      title: 'Nguồn Kuaishou / TikTok → Vector theo tài khoản',
      icon: 'diagram-3',
      tools: `<div class="btn-group btn-group-sm">
        <button class="btn btn-primary" data-action="tick"><i class="bi bi-play-fill me-1"></i>Quét & dựng ngay</button>
        <button class="btn btn-outline-info" data-action="fromUrlVec"><i class="bi bi-tiktok me-1"></i>Remake từ Link TikTok / Kênh</button>
        <button class="btn btn-outline-success" data-action="uploadVec"><i class="bi bi-cloud-upload me-1"></i>Tạo job từ file</button>
        <button class="btn btn-outline-warning" data-action="retryAll"><i class="bi bi-arrow-clockwise me-1"></i>Làm lại tất cả lỗi</button>
        <a class="btn btn-outline-secondary" href="#/story_remake/sources"><i class="bi bi-link-45deg me-1"></i>Gán nguồn</a>
        <a class="btn btn-outline-secondary" href="/static/remake_vector_library.html" target="_blank" rel="noopener"><i class="bi bi-palette me-1"></i>Thư viện Vector</a>
      </div>`,
    });
    body.querySelector('[data-sources]').append(srcCard);

    const vidCard = card({
      title: 'Danh sách Video & Tiến trình Dựng Vector',
      icon: 'film',
      tools: `<div class="btn-group btn-group-sm" data-filter-group>
        <button class="btn btn-outline-secondary active" data-action="filterStatus" data-status="">Tất cả</button>
        <button class="btn btn-outline-primary" data-action="filterStatus" data-status="making">Đang dựng</button>
        <button class="btn btn-outline-warning" data-action="filterStatus" data-status="available">Chờ dựng</button>
        <button class="btn btn-outline-success" data-action="filterStatus" data-status="done">Hoàn tất</button>
        <button class="btn btn-outline-danger" data-action="filterStatus" data-status="error">Lỗi</button>
      </div>`,
    });
    body.querySelector('[data-videos]').append(vidCard);

    let state = { channels: [], videos: [], jobs: [], statusFilter: '' };

    const srcTable = dataTable(srcCard.querySelector('.card-body'), {
      pageSize: 10,
      search: false,
      empty: 'Chưa có nguồn Kuaishou → Vector nào',
      columns: [
        { key: 'account_name', label: 'Tài khoản TikTok', render: (s) => `<b>@${esc(s.account_name || s.channel_id)}</b><span class="cell-sub">ID #${s.channel_id}</span>` },
        { key: 'matrix_channel_id', label: 'Kênh Matrix Vector', render: (s) => `<code>${esc(s.matrix_channel_id)}</code>` },
        { key: 'profile_url', label: 'Profile Kuaishou', render: (s) => `<a href="${esc(s.profile_url)}" target="_blank" rel="noopener" class="text-truncate d-inline-block" style="max-width:280px">${esc(s.profile_url)}</a>` },
        { key: 'per_day', label: 'Bài/ngày', render: (s) => `${s.per_day} bài/ngày` },
        { key: 'counts', label: 'Thống kê video', sort: false, render: (s) => {
          const c = s.counts || {};
          return `<span class="badge text-bg-success me-1">Xong: ${c.done || 0}</span>` +
                 `<span class="badge text-bg-primary me-1">Đang dựng: ${(c.making || 0) + (c.queued || 0)}</span>` +
                 `<span class="badge text-bg-secondary me-1">Chờ: ${c.available || 0}</span>` +
                 (c.error ? `<span class="badge text-bg-danger">Lỗi: ${c.error}</span>` : '');
        } },
        { key: 'last_scan', label: 'Quét gần nhất', render: (s) => `${s.last_scan ? fmt.ago(s.last_scan) : 'Chưa quét'}${s.scan_error ? `<div class="text-danger small">${esc(fmt.short(s.scan_error, 80))}</div>` : ''}` },
      ],
    });

    const vidTable = dataTable(vidCard.querySelector('.card-body'), {
      pageSize: 25,
      empty: 'Chưa có video vector nào',
      columns: [
        { key: 'id', label: 'Video / Tiêu đề', render: (v) => {
          const title = v.job?.title || v.title || v.ks_id || v.job_id || `#${v.id}`;
          const srcUrl = v.url || v.job?.source_url || '';
          const srcLabel = srcUrl.includes('tiktok.com') ? 'Gốc TikTok' : 'Gốc Kuaishou';
          return `<b>${esc(fmt.short(title, 70))}</b><div class="cell-sub">${srcUrl ? `<a href="${esc(srcUrl)}" target="_blank" rel="noopener">${srcLabel}</a> · ` : ''}${v.duration ? fmt.dur(v.duration) + ' · ' : ''}${v.job_id ? `Job <code>${esc(v.job_id)}</code>` : `KS <code>${esc(v.ks_id || '')}</code>`}</div>`;
        } },
        { key: 'account_name', label: 'Kênh đích', render: (v) => `<b>${v.account_name ? '@' + esc(v.account_name) : 'Thủ công'}</b><span class="cell-sub"><code>${esc(v.matrix_channel_id || v.job?.channel || '')}</code>${v.job?.language ? ` · ${esc(v.job.language.toUpperCase())}` : ''}${v.job?.niche ? ` · ${esc(v.job.niche)}` : ''}</span>` },
        { key: 'status', label: 'Trạng thái', render: (v) => {
          const st = v.status;
          const jst = v.job?.status;
          const step = v.job?.step || (jst && jst !== st ? jst : '');
          return `${badge(st === 'making' ? 'processing' : st === 'available' ? 'pending' : st, st === 'making' ? 'Đang dựng' : st === 'available' ? 'Chờ dựng' : undefined)}` +
                 (v.upload_task_id ? ` <span class="badge text-bg-info">Task #${v.upload_task_id}</span>` : '') +
                 (step ? `<div class="cell-sub text-primary">${esc(step)}</div>` : '');
        } },
        { key: 'gaps', label: 'Đối tượng tự học', sort: false, render: (v) => {
          const gaps = v.job?.gaps || [];
          if (!gaps.length) return '<span class="text-body-secondary small">—</span>';
          return gaps.map((g) => `<span class="badge text-bg-light border me-1">${esc(g)}</span>`).join('');
        } },
        { key: 'error', label: 'Chi tiết / Lỗi', render: (v) => {
          const err = v.error || v.job?.error || '';
          if (err) return `<span class="text-danger small">${esc(fmt.short(err, 120))}</span>`;
          if (v.job?.lines_count) return `<span class="text-success small">${v.job.lines_count} cảnh hoạt hình</span>`;
          return '<span class="text-body-secondary small">—</span>';
        } },
        { key: 'updated', label: 'Cập nhật', render: (v) => fmt.ago(v.updated) },
        { key: 'actions', label: '', sort: false, cls: 'text-end', render: (v) => {
          const canPlay = v.has_final || v.job?.has_output;
          return `<div class="btn-group btn-group-sm">
            ${canPlay ? `<button class="btn btn-outline-primary" data-action="previewVec" data-vid="${v.id || ''}" data-jid="${esc(v.job_id || '')}" title="Xem video"><i class="bi bi-play-fill"></i></button>` : ''}
            ${v.job_id ? `<button class="btn btn-outline-secondary" data-action="rerenderJob" data-jid="${esc(v.job_id)}" title="Dựng lại với rig mới (giữ lời dẫn)"><i class="bi bi-brush"></i></button>` : ''}
            ${v.id ? `<button class="btn btn-outline-warning" data-action="retryVid" data-vid="${v.id}" title="Làm lại từ đầu"><i class="bi bi-arrow-clockwise"></i></button>` : (v.job_id ? `<button class="btn btn-outline-warning" data-action="retryJobFull" data-jid="${esc(v.job_id)}" title="Làm lại từ đầu"><i class="bi bi-arrow-clockwise"></i></button>` : '')}
          </div>`;
        } },
      ],
    });

    function applyFilter() {
      const f = state.statusFilter;
      const rows = f ? state.videos.filter((v) => v.status === f) : state.videos;
      vidTable.setRows(rows);
    }

    async function load() {
      const d = await api.get('/api/remake/vector-pipeline');
      state.channels = d.channels || [];
      const kv = d.kv_status || {};
      const vc = kv.videos || {};
      const knownJobIds = new Set((d.videos || []).map((v) => v.job_id).filter(Boolean));
      const statusRank = { rendering: 0, writing: 1, transcribing: 2, done: 3, error: 4, queued: 5 };
      const standaloneJobs = (d.jobs || [])
        .filter((j) => !knownJobIds.has(j.id))
        .sort((a, b) => (statusRank[a.status] ?? 9) - (statusRank[b.status] ?? 9) || (b.created || 0) - (a.created || 0))
        .map((j) => {
          const isActive = j.status === 'rendering' || j.status === 'writing' || j.status === 'transcribing';
          const mappedStatus = j.status === 'done' ? 'done' : j.status === 'error' ? 'error' : isActive ? 'making' : 'available';
          const mProf = (j.source_url || '').match(/tiktok\.com\/@([A-Za-z0-9._-]+)/);
          return {
            id: 0,
            job_id: j.id,
            url: j.source_url || '',
            title: j.title,
            status: mappedStatus,
            matrix_channel_id: j.channel,
            account_name: mProf ? mProf[1] : 'tiktok',
            updated: j.finished || j.created,
            error: j.error,
            has_final: j.has_output,
            job: j,
          };
        });
      const stMaking = standaloneJobs.filter((j) => j.status === 'making').length;
      const stQueued = standaloneJobs.filter((j) => j.status === 'available').length;
      const stDone = standaloneJobs.filter((j) => j.status === 'done').length;
      const stErr = standaloneJobs.filter((j) => j.status === 'error').length;
      body.querySelector('[data-kpis]').innerHTML = [
        statBox({ value: (vc.making || 0) + (vc.queued || 0) + stMaking, label: 'Đang dựng Vector', sub: `${(d.sources || []).length} nguồn (TikTok + Kuaishou)`, icon: 'cpu', tone: 'primary' }),
        statBox({ value: (vc.done || 0) + stDone, label: 'Video hoàn tất', sub: `${(d.sources || []).length} nguồn đang hoạt động`, icon: 'check2-circle', tone: 'success' }),
        statBox({ value: (vc.available || 0) + stQueued, label: 'Trong kho chờ dựng', sub: 'Tự động dựng nối tiếp', icon: 'hourglass-split', tone: 'warning' }),
        statBox({ value: (vc.error || 0) + stErr, label: 'Video lỗi', sub: 'Tự thử lại hoặc bấm Làm lại', icon: 'exclamation-triangle', tone: ((vc.error || 0) + stErr) > 0 ? 'danger' : 'secondary' }),
      ].map((x) => `<div class="col-6 col-lg-3">${x}</div>`).join('');

      srcTable.setRows(d.sources || []);
      state.videos = [...standaloneJobs, ...(d.videos || [])];
      applyFilter();
    }

    bindActions(body, {
      async tick() {
        const r = await api.post('/api/remake/vector-pipeline/tick');
        toast(r.message || 'Đã kích hoạt', 'success');
        setTimeout(load, 1000);
      },
      async retryAll() {
        const r = await api.post('/api/remake/vector-pipeline/retry-all-errors');
        toast(`Đã xếp làm lại ${r.retried_videos || 0} video, ${r.retried_jobs || 0} job`, 'success');
        load();
      },
      async fromUrlVec() {
        const chOpts = state.channels.map((c) => [c.id, `${c.id} (${c.language.toUpperCase()} · ${c.niche})`]);
        if (!chOpts.length) { toast('Không tìm thấy kênh Matrix hỗ trợ vector', 'warning'); return; }
        const defaultCh = (state.channels.find((c) => c.id === 'folklore_legends_01') || state.channels[0]).id;
        const form = await formModal({
          title: 'Remake Vector từ Link TikTok / Kênh (@bachquytoanthu...)',
          submitLabel: 'Tải & Dựng Vector',
          fields: [
            { name: 'url', label: 'Link kênh TikTok hoặc video TikTok', value: 'https://www.tiktok.com/@bachquytoanthu', placeholder: 'https://www.tiktok.com/@bachquytoanthu hoặc link video...', required: true },
            { name: 'matrix_channel_id', label: 'Kênh Matrix Vector đích (Ngôn ngữ & Niche)', type: 'select', options: chOpts, value: defaultCh },
            { name: 'limit', label: 'Số video lấy (nếu nhập link kênh)', type: 'number', value: 3, min: 1, max: 15 },
            { name: 'title', label: 'Tiêu đề gợi ý (tuỳ chọn, để trống Gemini tự đặt)', placeholder: '' },
          ],
        });
        if (!form) return;
        const r = await api.post('/api/remake/vector-pipeline/from-url', {
          url: form.url.trim(),
          matrix_channel_id: form.matrix_channel_id,
          limit: Number(form.limit || 3),
          title: (form.title || '').trim(),
        });
        toast(r.message || 'Đã tạo job Vector Remake', 'success');
        load();
      },
      async uploadVec() {
        const chOpts = state.channels.map((c) => [c.id, `${c.id} (${c.language.toUpperCase()} · ${c.niche})`]);
        if (!chOpts.length) { toast('Không tìm thấy kênh Matrix hỗ trợ vector', 'warning'); return; }
        const formHtml = `<form class="vstack gap-3">
          <div><label class="form-label">File video nguồn (MP4/MOV/WebM)</label><input class="form-control" type="file" name="file" accept="video/*" required></div>
          <div><label class="form-label">Kênh Matrix Vector</label><select class="form-select" name="matrix_channel_id" required>${chOpts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('')}</select></div>
          <div><label class="form-label">Tiêu đề gợi ý (tuỳ chọn)</label><input class="form-control" type="text" name="title" placeholder="Để trống Gemini tự đặt theo lời dẫn"></div>
        </form>`;
        await modal({
          title: 'Tạo job Vector Remake từ file video',
          body: formHtml,
          buttons: [
            { label: 'Huỷ', cls: 'btn-outline-secondary', value: false },
            {
              label: 'Tải lên & Dựng Vector',
              cls: 'btn-primary',
              onClick: async (mBody) => {
                const f = mBody.querySelector('form');
                if (!f.reportValidity()) return false;
                const fd = new FormData();
                fd.append('file', f.file.files[0]);
                const qs = new URLSearchParams({
                  matrix_channel_id: f.matrix_channel_id.value,
                  title: f.title.value.trim(),
                }).toString();
                const res = await fetch(`/api/remake/vector-pipeline/upload?${qs}`, { method: 'POST', body: fd });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
                toast(data.message || 'Đã tạo job', 'success');
                load();
                return true;
              },
            },
          ],
        });
      },
      filterStatus(btn) {
        state.statusFilter = btn.dataset.status || '';
        body.querySelectorAll('[data-filter-group] button').forEach((b) => b.classList.toggle('active', b === btn));
        applyFilter();
      },
      previewVec(btn) {
        const vid = Number(btn.dataset.vid || 0);
        const jid = btn.dataset.jid || '';
        const src = vid ? `/api/remake/vector-pipeline/ks-video/${vid}` : `/api/remake/vector-pipeline/job-video/${encodeURIComponent(jid)}`;
        modal({
          title: `Xem Video Vector ${jid ? '#' + jid : '#' + vid}`,
          size: 'lg',
          body: `<div class="text-center"><video src="${esc(src)}" controls autoplay style="max-height:72vh;border-radius:8px;background:#000"></video></div>`,
        });
      },
      async rerenderJob(btn) {
        await api.post(`/api/remake/vector-pipeline/retry-job/${encodeURIComponent(btn.dataset.jid)}`, { rerender_only: true });
        toast('Đã xếp dựng lại hình/TTS cho job', 'success');
        load();
      },
      async retryJobFull(btn) {
        await api.post(`/api/remake/vector-pipeline/retry-job/${encodeURIComponent(btn.dataset.jid)}`, { rerender_only: false });
        toast('Đã xếp làm lại từ đầu', 'success');
        load();
      },
      async retryVid(btn) {
        await api.post(`/api/remake/vector-pipeline/retry-video/${btn.dataset.vid}`, { rerender_only: false });
        toast('Đã xếp làm lại video', 'success');
        load();
      },
    });

    await load();
    ctx.every(6000, load);
  }

  async function renderLearnTab(body, ctx) {
    body.innerHTML = `
      <div class="row g-3 mb-3" data-learn-kpis></div>
      <div data-learned-rigs></div>
      <div data-learn-queue></div>`;

    const rigsCard = card({
      title: 'Rig Vector đã tự học (vector_learned)',
      icon: 'stars',
      tools: `<div class="btn-group btn-group-sm">
        <button class="btn btn-primary" data-action="learnNext"><i class="bi bi-lightning-charge-fill me-1"></i>Học ngay 1 đối tượng</button>
        <button class="btn btn-outline-success" data-action="addLearnItem"><i class="bi bi-plus-lg me-1"></i>Thêm đối tượng cần học</button>
        <button class="btn btn-outline-warning" data-action="retryFailedLearn"><i class="bi bi-arrow-clockwise me-1"></i>Thử lại mục lỗi</button>
      </div>`,
    });
    body.querySelector('[data-learned-rigs]').append(rigsCard);

    const queueCard = card({
      title: 'Hàng đợi đối tượng cần học (vector_learning)',
      icon: 'list-check',
      tools: `<div class="btn-group btn-group-sm" data-learn-filter>
        <button class="btn btn-outline-secondary active" data-action="filterLearn" data-status="">Tất cả</button>
        <button class="btn btn-outline-warning" data-action="filterLearn" data-status="pending">Chờ học</button>
        <button class="btn btn-outline-primary" data-action="filterLearn" data-status="generating">Đang học</button>
        <button class="btn btn-outline-success" data-action="filterLearn" data-status="learned">Đã học</button>
        <button class="btn btn-outline-danger" data-action="filterLearn" data-status="failed">Lỗi</button>
        <button class="btn btn-outline-secondary" data-action="filterLearn" data-status="skipped">Bỏ qua</button>
      </div>`,
    });
    body.querySelector('[data-learn-queue]').append(queueCard);

    let state = { items: [], rigs: [], niches: [], filter: '' };

    const rigsTable = dataTable(rigsCard.querySelector('.card-body'), {
      pageSize: 12,
      empty: 'Chưa có rig nào được học. Bấm "Học ngay 1 đối tượng" hoặc chờ worker tự học.',
      columns: [
        { key: 'rig_id', label: 'Hình mẫu / Rig ID', render: (r) => {
          const thumb = r.has_sheet
            ? `<img src="/api/remake/vector-learn/sheet/${esc(r.rig_id)}" alt="${esc(r.name)}" style="width:48px;height:64px;object-fit:contain;background:#fff;border:1px solid #dee2e6;border-radius:6px" class="me-2">`
            : `<span class="badge text-bg-info me-2">Alias</span>`;
          return `<div class="d-flex align-items-center">${thumb}<div><b>${esc(r.name)}</b><div class="cell-sub"><code>${esc(r.rig_id)}</code></div></div></div>`;
        } },
        { key: 'group', label: 'Loại', render: (r) => r.alias_of ? `<span class="badge text-bg-info">Dùng lại: ${esc(r.alias_of)}</span>` : `<span class="badge text-bg-primary">Vẽ mới (${esc(r.group)})</span>` },
        { key: 'niches', label: 'Chủ đề (Niche)', sort: false, render: (r) => (r.niches || []).map((n) => `<span class="badge text-bg-secondary me-1">${esc(n)}</span>`).join('') || '—' },
        { key: 'score', label: 'Điểm QA', render: (r) => r.score != null ? `<b>${r.score}/10</b> (${r.rounds || 1} vòng)` : 'Rig chuẩn có sẵn' },
        { key: 'created', label: 'Học lúc', render: (r) => r.created ? fmt.ago(r.created) : '—' },
        { key: 'actions', label: '', sort: false, cls: 'text-end', render: (r) => `<div class="btn-group btn-group-sm">
          ${r.has_sheet || r.code ? `<button class="btn btn-outline-primary" data-action="viewRig" data-id="${esc(r.rig_id)}" title="Xem chi tiết"><i class="bi bi-eye"></i></button>` : ''}
          <button class="btn btn-outline-danger" data-action="delRig" data-id="${esc(r.rig_id)}" title="Xoá rig này"><i class="bi bi-trash"></i></button>
        </div>` },
      ],
    });

    const queueTable = dataTable(queueCard.querySelector('.card-body'), {
      pageSize: 25,
      empty: 'Không có mục nào trong hàng đợi',
      columns: [
        { key: 'name', label: 'Đối tượng (tiếng Anh)', render: (it) => `<b>${esc(it.name)}</b>${it.rig_id ? `<div class="cell-sub">→ <code>${esc(it.rig_id)}</code></div>` : ''}` },
        { key: 'niches', label: 'Niche cần dùng', sort: false, render: (it) => (it.niches || []).map((n) => `<span class="badge text-bg-secondary me-1">${esc(n)}</span>`).join('') || '—' },
        { key: 'seen', label: 'Tần suất gặp', render: (it) => `<b>${it.seen}</b> lần · ${(it.jobs || []).length} job chờ` },
        { key: 'status', label: 'Trạng thái', render: (it) => {
          const map = { pending: ['warning', 'Chờ học'], generating: ['primary', 'Đang học…'], learned: ['success', 'Đã học'], failed: ['danger', 'Lỗi'], skipped: ['secondary', 'Bỏ qua'] };
          const [tone, lbl] = map[it.status] || ['secondary', it.status];
          return `<span class="badge text-bg-${tone}">${lbl}</span> <span class="cell-sub">(${it.attempts || 0} lần thử)</span>`;
        } },
        { key: 'error', label: 'Kết quả / Lỗi', render: (it) => it.error ? `<span class="text-danger small">${esc(fmt.short(it.error, 120))}</span>` : (it.rig_id ? `<span class="text-success small">Đã gắn <code>${esc(it.rig_id)}</code></span>` : '—') },
        { key: 'updated', label: 'Cập nhật', render: (it) => fmt.ago(it.updated) },
        { key: 'actions', label: '', sort: false, cls: 'text-end', render: (it) => `<div class="btn-group btn-group-sm">
          <button class="btn btn-outline-primary" data-action="learnOne" data-name="${esc(it.name)}" title="Học ngay đối tượng này"><i class="bi bi-play-fill"></i></button>
          ${it.status !== 'pending' ? `<button class="btn btn-outline-warning" data-action="setItemStatus" data-name="${esc(it.name)}" data-status="pending" title="Đưa về Chờ học"><i class="bi bi-arrow-counterclockwise"></i></button>` : ''}
          ${it.status !== 'skipped' ? `<button class="btn btn-outline-secondary" data-action="setItemStatus" data-name="${esc(it.name)}" data-status="skipped" title="Bỏ qua (không phải vật thể vẽ được)"><i class="bi bi-slash-circle"></i></button>` : ''}
        </div>` },
      ],
    });

    function applyQueueFilter() {
      const f = state.filter;
      queueTable.setRows(f ? state.items.filter((i) => i.status === f) : state.items);
    }

    async function load() {
      const d = await api.get('/api/remake/vector-learn');
      state.items = d.items || [];
      state.rigs = d.rigs || [];
      state.niches = d.niches || [];
      const lr = d.learner || {};
      const c = d.counts || {};
      const engLabel = lr.engine === 'gemini_web' ? '🌐 Gemini bản Web (dự phòng 429)' : '⚡ Gemini API (tự chuyển Web khi 429)';
      body.querySelector('[data-learn-kpis]').innerHTML = [
        statBox({
          value: lr.busy ? `Đang vẽ: ${lr.busy}` : (lr.running ? 'Đang trực' : 'Đã dừng'),
          label: `Worker Tự học (${engLabel})`,
          sub: lr.last || 'Tự động khớp catalog hoặc vẽ rig mới bằng Gemini + Playwright',
          icon: 'robot',
          tone: lr.busy ? 'primary' : (lr.running ? 'success' : 'secondary'),
        }),
        statBox({ value: state.rigs.length, label: 'Rig đã học & kích hoạt', sub: `${c.learned || 0} mục hoàn tất`, icon: 'check2-all', tone: 'success' }),
        statBox({ value: c.pending || 0, label: 'Đối tượng chờ học', sub: 'Ưu tiên học mục gặp ở nhiều video nhất', icon: 'hourglass-split', tone: 'warning' }),
        statBox({ value: c.failed || 0, label: 'Mục chưa đạt QA', sub: `${c.skipped || 0} mục đã bỏ qua`, icon: 'bug', tone: (c.failed || 0) > 0 ? 'danger' : 'secondary' }),
      ].map((x) => `<div class="col-6 col-lg-3">${x}</div>`).join('');

      rigsTable.setRows(state.rigs);
      applyQueueFilter();
    }

    bindActions(body, {
      async learnNext() {
        const r = await api.post('/api/remake/vector-learn/run', { name: '' });
        toast(r.message || 'Đã kích hoạt học', 'success');
        setTimeout(load, 800);
      },
      async learnOne(btn) {
        const name = btn.dataset.name;
        const r = await api.post('/api/remake/vector-learn/run', { name });
        toast(r.message || `Đang học ${name}`, 'success');
        setTimeout(load, 800);
      },
      async addLearnItem() {
        const nicheOpts = [['ocean_mysteries', 'ocean_mysteries'], ...state.niches.filter((n) => n !== 'ocean_mysteries').map((n) => [n, n])];
        const v = await formModal({
          title: 'Thêm đối tượng cho AI tự học vẽ Vector',
          submit: 'Thêm & Học ngay',
          fields: [
            { name: 'names', label: 'Tên đối tượng (tiếng Anh, phân cách bằng dấu phẩy hoặc xuống dòng)', type: 'textarea', rows: 3, required: true, placeholder: 'Ví dụ: sea cucumber, hydrothermal vent, anglerfish' },
            { name: 'niche', label: 'Gắn vào chủ đề (Niche)', type: 'select', value: 'ocean_mysteries', options: nicheOpts },
          ],
        });
        if (!v) return;
        const names = v.names.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean);
        const r = await api.post('/api/remake/vector-learn/report', { names, niche: v.niche });
        toast(r.message || 'Đã thêm', 'success');
        load();
      },
      async retryFailedLearn() {
        const r = await api.post('/api/remake/vector-learn/retry-failed');
        toast(r.message || 'Đã đưa về hàng đợi', 'success');
        load();
      },
      filterLearn(btn) {
        state.filter = btn.dataset.status || '';
        body.querySelectorAll('[data-learn-filter] button').forEach((b) => b.classList.toggle('active', b === btn));
        applyQueueFilter();
      },
      async setItemStatus(btn) {
        await api.post('/api/remake/vector-learn/item-status', { name: btn.dataset.name, status: btn.dataset.status });
        toast(`Đã chuyển '${btn.dataset.name}' sang ${btn.dataset.status}`, 'info');
        load();
      },
      viewRig(btn) {
        const r = state.rigs.find((x) => x.rig_id === btn.dataset.id);
        if (!r) return;
        modal({
          title: `Rig đã học: ${r.name} (${r.rig_id})`,
          size: 'lg',
          body: `<div class="row g-3">
            ${r.has_sheet ? `<div class="col-md-5 text-center"><img src="/api/remake/vector-learn/sheet/${esc(r.rig_id)}" class="img-fluid rounded border bg-white p-2" style="max-height:420px"></div>` : ''}
            <div class="${r.has_sheet ? 'col-md-7' : 'col-12'}">
              <p class="mb-2"><b>Nhãn:</b> ${esc(r.label)} · <b>Nhóm:</b> <code>${esc(r.group)}</code> · <b>Niche:</b> ${(r.niches || []).join(', ') || '—'}</p>
              ${r.alias_of ? `<div class="alert alert-info">Dùng lại rig chuẩn trong catalog: <code>${esc(r.alias_of)}</code></div>` : `<pre class="bg-body-tertiary p-2 rounded small" style="max-height:340px;overflow:auto"><code>${esc(r.code)}</code></pre>`}
            </div>
          </div>`,
        });
      },
      async delRig(btn) {
        if (!(await confirm(`Xoá rig ${btn.dataset.id}?`, { danger: true, ok: 'Xoá' }))) return;
        await api.del(`/api/remake/vector-learn/rigs/${encodeURIComponent(btn.dataset.id)}`);
        toast('Đã xoá rig', 'info');
        load();
      },
    });

    await load();
    ctx.every(5000, load);
  }

  async function renderProjectsTab(body, ctx) {
    body.innerHTML = '<div class="row"><div class="col-lg-5" data-a></div><div class="col-lg-7" data-b></div></div><div data-c></div>';
    const up = card({ title: 'Tạo remake mới', icon: 'cloud-upload', body: `<form class="vstack gap-3">
      <input class="form-control" type="file" name="file" accept="video/*" required>
      <div class="form-text">Tối đa 500 MB. Pipeline tự phân tích, viết lời, dựng nhân vật và render.</div>
      <div class="progress d-none" style="height:6px"><div class="progress-bar"></div></div>
      <button class="btn btn-primary align-self-start" data-action="upload"><i class="bi bi-play-fill me-1"></i>Tải lên và chạy</button></form>
      <hr><a href="/static/remake_vector_library.html" target="_blank" rel="noopener"><i class="bi bi-box-arrow-up-right me-1"></i>Thư viện nhân vật vector</a>` });
    body.querySelector('[data-a]').append(up);
    const tasksBox = card({ title: 'Tác vụ gần đây', icon: 'hourglass-split', bodyCls: 'p-0' });
    body.querySelector('[data-b]').append(tasksBox);
    const proj = card({ title: 'Dự án', icon: 'folder2-open' });
    body.querySelector('[data-c]').append(proj);

    const t = dataTable(proj.querySelector('.card-body'), { pageSize: 20, columns: [
      { key: 'name', label: 'Dự án', render: (p) => `<b>${esc(p.name)}</b><span class="cell-sub">${esc(p.source)} · ${fmt.dur(p.duration)} · ${p.cues_count} câu · ${esc(p.voice || '')}</span>` },
      { key: 'theme_label', label: 'Chủ đề', render: (p) => `${esc(p.theme_label || p.theme || '')}<span class="cell-sub">${esc(p.script_source_label || '')}</span>` },
      { key: 'locales', label: 'Ngôn ngữ', sort: false, render: (p) => (p.locales || []).map((l) => `<span class="badge text-bg-secondary me-1">${esc(l)}</span>`).join('') },
      { key: 'badge', label: 'Trạng thái', render: (p) => `<span class="badge text-bg-warning">${esc(p.badge || p.fidelity || '')}</span>` },
      { key: 'created_at', label: 'Tạo lúc' },
      { key: 'id', label: '', sort: false, cls: 'text-end', render: (p) => `<div class="btn-group btn-group-sm">
        <a class="btn btn-outline-primary" href="${esc(p.demo_url)}" target="_blank" rel="noopener" title="Xem"><i class="bi bi-play-fill"></i></a>
        <button class="btn btn-outline-secondary" data-action="localize" data-id="${esc(p.id)}" title="Lồng tiếng nước khác"><i class="bi bi-translate"></i></button>
        <button class="btn btn-outline-success" data-action="publish" data-id="${esc(p.id)}" title="Đăng"><i class="bi bi-send"></i></button>
        <button class="btn btn-outline-danger" data-action="del" data-id="${esc(p.id)}"><i class="bi bi-trash"></i></button></div>` },
    ] });
    const loadProjects = async () => t.setRows((await api.get('/api/remake/projects')).projects);

    async function loadTasks() {
      const ids = tracked();
      if (!ids.length) { tasksBox.querySelector('.card-body').innerHTML = empty('Chưa có tác vụ nào'); return; }
      const rows = await Promise.all(ids.map((id) => api.get(`/api/remake/status/${id}`).catch(() => null)));
      tasksBox.querySelector('.card-body').innerHTML = `<ul class="list-group list-group-flush">${rows.filter(Boolean).map((x) => `
        <li class="list-group-item"><div class="d-flex justify-content-between gap-2"><span class="text-truncate">${esc(x.project_name || x.video_path || x.id)}</span>${badge(x.status)}</div>
        <div class="progress my-1" style="height:4px"><div class="progress-bar" style="width:${x.progress || 0}%"></div></div>
        <div class="cell-sub">${esc(x.current_step || '')}${x.error ? ` · <span class="text-danger">${esc(fmt.short(x.error, 120))}</span>` : ''}</div>
        ${x.status === 'error' ? `<button class="btn btn-sm btn-outline-warning mt-1" data-action="retry" data-id="${esc(x.id)}">Chạy lại</button>` : ''}</li>`).join('')}</ul>`;
      if (rows.some((x) => x && x.status === 'completed')) loadProjects();
    }

    bindActions(body, {
      async upload() {
        const f = up.querySelector('form');
        if (!f.reportValidity()) return;
        const fd = new FormData();
        fd.append('file', f.file.files[0]);
        const bar = up.querySelector('.progress');
        bar.classList.remove('d-none');
        const r = await new Promise((resolve, reject) => {
          const x = new XMLHttpRequest();
          x.open('POST', '/api/remake/auto');
          x.upload.onprogress = (e) => { bar.firstElementChild.style.width = `${100 * e.loaded / e.total}%`; };
          x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch (_) {} x.status < 300 ? resolve(d) : reject(new Error(d.detail || `HTTP ${x.status}`)); };
          x.onerror = () => reject(new Error('Mất kết nối khi tải lên'));
          x.send(fd);
        }).finally(() => bar.classList.add('d-none'));
        toast(r.message || 'Đã bắt đầu', 'success');
        track([r.task_id, ...tracked().filter((i) => i !== r.task_id)]);
        f.reset(); loadTasks();
      },
      async retry(b) { await api.post(`/api/remake/status/${b.dataset.id}/retry`); loadTasks(); },
      async localize(b) {
        const c = await api.get('/api/remake/countries');
        const v = await formModal({ title: 'Lồng tiếng nước khác', fields: [{ name: 'locale', label: 'Ngôn ngữ', type: 'select', options: c.countries.map((x) => [x.code, `${x.country} · ${x.language}`]) }] });
        if (!v) return;
        const r = await api.post(`/api/remake/projects/${encodeURIComponent(b.dataset.id)}/localize`, { locales: [v.locale] });
        track([r.task_id, ...tracked()]); toast('Đang lồng tiếng', 'success'); loadTasks();
      },
      async publish(b) {
        const chs = await api.get('/api/channels');
        const v = await formModal({ title: 'Đăng dự án', fields: [
          { name: 'channel_id', label: 'Kênh', type: 'select', required: true, options: [['', '— chọn kênh —'], ...chs.channels.map((c) => [c.id, `@${c.username || c.id}`])] },
          { name: 'caption', label: 'Caption', type: 'textarea', rows: 3 },
          { name: 'hashtags', label: 'Hashtag', value: '#fyp #viral' }] });
        if (!v) return;
        const r = await api.post(`/api/remake/projects/${encodeURIComponent(b.dataset.id)}/publish`, { ...v, channel_id: Number(v.channel_id) });
        toast(r.message || 'Đã xếp đăng', 'success');
      },
      async del(b) { if (await confirm('Xoá dự án này?', { danger: true, ok: 'Xoá' })) { await api.del(`/api/remake/projects/${encodeURIComponent(b.dataset.id)}`); loadProjects(); } },
    });
    await Promise.all([loadProjects(), loadTasks()]);
    ctx.every(5000, loadTasks);
  }

  App.page({
    id: 'remake', group: 'production', title: 'Canvas Remake', icon: 'brush',
    desc: 'Dây chuyền Kuaishou → Vector Remake, AI Tự học Rig Vector mới & Dự án Canvas 2D',
    async badge() {
      try {
        const d = await api.get('/api/remake/vector-pipeline');
        const vc = d.kv_status?.videos || {};
        const active = (vc.making || 0) + (vc.queued || 0);
        if (active > 0) return { text: active, tone: 'primary' };
        if ((vc.error || 0) > 0) return { text: vc.error, tone: 'danger' };
        return { text: vc.done || 0, tone: 'success' };
      } catch (_) { return null; }
    },
    render(ctx) {
      return tabs(ctx.el, ctx, [
        { id: 'vector', label: 'Video & Nguồn Vector', icon: 'film', render: (b) => renderVectorTab(b, ctx) },
        { id: 'learn', label: 'Tự học Remake Canvas', icon: 'magic', render: (b) => renderLearnTab(b, ctx) },
        { id: 'projects', label: 'Dự án Canvas thủ công', icon: 'folder2-open', render: (b) => renderProjectsTab(b, ctx) },
        { id: 'matrix', label: 'Màn hình Log Ma Trận', icon: 'terminal-fill', render: (b) => window.renderMatrixLogHud ? window.renderMatrixLogHud(b, ctx) : null },
      ]);
    },
  });
})();
