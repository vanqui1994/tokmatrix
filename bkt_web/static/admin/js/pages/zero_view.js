/* Acc 0 view: acc có video liên tục 0 view → hạn chế (HẠN CHẾ 0VIEW + 1 bài/ngày) hoặc gỡ. API: bkt_web/zero_view.py */
(function () {
  const { api, esc, fmt, toast, card, dataTable, bindActions, confirm, infoBox } = App;
  const tag = (tone, text) => `<span class="badge text-bg-${tone}">${esc(text)}</span>`;

  App.page({
    id: 'zero-view', group: 'accounts', title: 'Acc 0 view', icon: 'eye-slash',
    desc: 'Acc có video liên tục 0 view: hạn chế 1 bài/ngày hoặc gỡ hạn chế',
    badge: async () => {
      const r = await api.get('/api/zero-view');
      return r.counts.new ? { text: r.counts.new, tone: 'warning' } : null;
    },
    async render(ctx) {
      const crit = { min_videos: 4, ratio: 0.8, age_hours: 24 };
      let filter = 'all';
      let data = { rows: [], counts: {} };

      ctx.el.innerHTML = `
        <div class="row g-3 mb-3" data-sum></div>
        <div data-crit></div>
        <div data-list></div>`;

      ctx.el.querySelector('[data-crit]').append(card({ title: 'Tiêu chí & thao tác', icon: 'sliders', body: `
        <form class="row g-2 align-items-end" data-form>
          <div class="col-auto"><label class="form-label small mb-1">Số video tối thiểu</label>
            <input type="number" min="1" class="form-control form-control-sm" name="min_videos" value="${crit.min_videos}" style="width:110px"></div>
          <div class="col-auto"><label class="form-label small mb-1">Tỉ lệ 0 view ≥ (%)</label>
            <input type="number" min="0" max="100" class="form-control form-control-sm" name="ratio" value="${crit.ratio * 100}" style="width:110px"></div>
          <div class="col-auto"><label class="form-label small mb-1">Chỉ tính video cũ hơn (giờ)</label>
            <input type="number" min="0" class="form-control form-control-sm" name="age_hours" value="${crit.age_hours}" style="width:120px"></div>
          <div class="col-auto"><button class="btn btn-sm btn-primary" data-action="apply"><i class="bi bi-funnel me-1"></i>Lọc lại</button></div>
          <div class="col-auto ms-auto d-flex gap-2 flex-wrap">
            <button class="btn btn-sm btn-outline-secondary" data-action="scan" title="Quét video mọi acc bằng cookie + VPN của từng acc (30–50 phút)"><i class="bi bi-arrow-repeat me-1"></i>Quét lại video</button>
            <button class="btn btn-sm btn-warning" data-action="markNew"><i class="bi bi-slash-circle me-1"></i>Hạn chế tất cả acc mới</button>
          </div>
          <div class="col-12 small text-body-secondary" data-scan></div>
        </form>` }));

      const listCard = card({ title: 'Danh sách', icon: 'list-ul', body: '' });
      ctx.el.querySelector('[data-list]').append(listCard);
      const table = dataTable(listCard.querySelector('.card-body'), {
        rowKey: 'id', pageSize: 50, selectable: true,
        toolbar: `
          <select class="form-select form-select-sm" data-filter style="width:auto">
            <option value="all">Tất cả</option>
            <option value="new">Mới phát hiện (chưa hạn chế)</option>
            <option value="marked">Đang hạn chế</option>
            <option value="recovered">Đang hạn chế nhưng có view trở lại</option>
            <option value="allzero">Chưa từng có view (ALL 0 view)</option>
            <option value="firstonly">Video đầu có view rồi tụt về 0</option>
          </select>
          <button class="btn btn-sm btn-outline-warning" data-action="markSel"><i class="bi bi-slash-circle me-1"></i>Hạn chế acc đã chọn</button>
          <button class="btn btn-sm btn-outline-success" data-action="unmarkSel"><i class="bi bi-check-circle me-1"></i>Gỡ hạn chế acc đã chọn</button>`,
        columns: [
          { key: 'id', label: '#', width: '70px', render: (r) => `<span class="mono">#${r.id}</span>` },
          { key: 'username', label: 'Acc', render: (r) => `<b>@${esc(r.username)}</b><span class="cell-sub">${esc(r.country)} · ${esc(r.topic || '—')}</span>` },
          { key: 'status', label: 'Trạng thái', render: (r) => r.marked
            ? (r.match ? tag('warning', 'Đang hạn chế') : tag('success', 'Hạn chế · có view lại'))
            : tag('danger', 'Mới · chưa hạn chế') },
          { key: 'zero_pct', label: '0 view', render: (r) => `${r.zero}/${r.videos} <span class="cell-sub">${r.zero_pct}%</span>` },
          { key: 'first_views', label: 'Video đầu', render: (r) => (r.all_zero ? tag('dark', 'ALL 0 view') : `${fmt.num(r.first_views)} view`) },
          { key: 'max_views', label: 'View cao nhất', render: (r) => fmt.num(r.max_views) },
          { key: 'total_views', label: 'Tổng view', render: (r) => fmt.num(r.total_views) },
          { key: 'followers', label: 'Follower', render: (r) => fmt.num(r.followers) },
          { key: 'last_video_at', label: 'Video gần nhất', render: (r) => (r.last_video_at ? fmt.ago(r.last_video_at) : '—') },
        ],
      });

      const view = () => data.rows.filter((r) => filter === 'all'
        || (filter === 'new' && r.match && !r.marked)
        || (filter === 'marked' && r.marked)
        || (filter === 'recovered' && r.marked && !r.match)
        || (filter === 'allzero' && r.all_zero)
        || (filter === 'firstonly' && !r.all_zero && r.first_views > 0));

      const renderSum = () => {
        const c = data.counts;
        ctx.el.querySelector('[data-sum]').innerHTML = [
          ['Đang hạn chế', c.marked, 'slash-circle', 'warning'],
          ['Mới phát hiện', c.new, 'exclamation-triangle', c.new ? 'danger' : 'success'],
          ['Chưa từng có view', c.all_zero, 'eye-slash', 'dark'],
          ['Có view trở lại', c.recovered, 'graph-up-arrow', 'success'],
          ['Acc đã xét', c.checked, 'people', 'info'],
        ].map(([l, v, i, t]) => `<div class="col-md col-6">${infoBox({ label: l, value: fmt.num(v || 0), icon: i, tone: t })}</div>`).join('');
      };

      const load = async () => {
        table.setLoading(true);
        data = await api.get(`/api/zero-view?min_videos=${crit.min_videos}&ratio=${crit.ratio}&age_hours=${crit.age_hours}`);
        renderSum();
        table.clearSelection();
        table.setRows(view());
      };

      const pollScan = async () => {
        const s = await api.get('/api/channels/scan-videos-all/status');
        const box = ctx.el.querySelector('[data-scan]');
        if (box) box.innerHTML = s.running
          ? `<span class="spinner-border spinner-border-sm me-1"></span>Đang quét video ${fmt.num(s.done)}/${fmt.num(s.total)} acc (lỗi ${fmt.num(s.failed)})`
          : (s.finished_at ? `Lần quét video gần nhất xong ${fmt.ago(s.finished_at)}: ${fmt.num(s.updated)}/${fmt.num(s.total)} acc, lỗi ${fmt.num(s.failed)}` : '');
        return s.running;
      };

      const post = async (url, ids, msg) => {
        if (!ids.length) { toast('Chưa chọn acc nào', 'warning'); return; }
        if (!(await confirm(msg(ids.length)))) return;
        const r = await api.post(url, { ids });
        toast(r.message, 'success');
        await load();
      };

      ctx.el.querySelector('[data-filter]').addEventListener('change', (e) => { filter = e.target.value; table.clearSelection(); table.setRows(view()); });
      bindActions(ctx.el, {
        async apply() {
          const f = ctx.el.querySelector('[data-form]');
          crit.min_videos = Math.max(1, parseInt(f.min_videos.value, 10) || 4);
          crit.ratio = Math.min(1, Math.max(0, (parseFloat(f.ratio.value) || 80) / 100));
          crit.age_hours = Math.max(0, parseFloat(f.age_hours.value) || 0);
          await load();
        },
        async scan() {
          if (!(await confirm('Quét lại video của mọi acc bằng cookie + VPN riêng của từng acc? Mất khoảng 30–50 phút.'))) return;
          const r = await api.post('/api/channels/scan-videos-all?skip_cached=false');
          toast(r.message, 'success');
          pollScan();
        },
        markNew: () => post('/api/zero-view/mark', data.rows.filter((r) => r.match && !r.marked).map((r) => r.id),
          (n) => `Hạn chế ${n} acc mới phát hiện (trạng thái HẠN CHẾ 0VIEW, tối đa 1 bài/ngày)?`),
        markSel: () => post('/api/zero-view/mark', Array.from(table.selected),
          (n) => `Hạn chế ${n} acc đã chọn (trạng thái HẠN CHẾ 0VIEW, tối đa 1 bài/ngày)?`),
        unmarkSel: () => post('/api/zero-view/unmark', Array.from(table.selected),
          (n) => `Gỡ hạn chế ${n} acc đã chọn (về CHƯA BKT, nhịp đăng tự động)?`),
      });

      await load();
      await pollScan();
      ctx.every(15000, pollScan);
    },
  });
})();
