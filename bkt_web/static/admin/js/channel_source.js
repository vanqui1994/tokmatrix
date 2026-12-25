/* Hộp thoại tìm + đổi kênh nguồn, gọi bằng App.showSource(channel, onDone). */
(function () {
  const { api, esc, fmt, toast, bindActions, modal, confirm, empty, spinner, h } = App;

  /** Tìm + đổi kênh nguồn của một kênh TikTok (bkt_web/channel_source.py).
   *  Dùng chung cho trang Kênh TikTok và Tài khoản & OTP. */
  App.showSource = async function showSource(ch, onDone) {
    const base = `/api/channels/${ch.id}/source`;
    const body = h(`<div>${spinner('Đang tải nguồn hiện tại…')}</div>`);
    let closed = false;
    let info = null;
    modal({ title: `Nguồn của #${ch.id} @${ch.username || ''}`, body, size: 'xl' }).then(() => { closed = true; });
    const link = (u) => (/^https?:\/\//i.test(u || '') ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>` : esc(u || 'chưa gán'));

    const result = (job) => {
      if (!job) return '';
      if (job.state === 'running') return spinner(job.step || 'Đang tìm…');
      if (job.state === 'error') return `<div class="alert alert-danger">${esc(job.message || 'Lỗi tìm nguồn')}</div>`;
      const a = job.assigned;
      const top = a ? `<div class="alert alert-success">Đã đổi sang <b>${esc(a.name)}</b> (${link(a.url)}) · chủ đề ${esc(a.topic)}.
          ${a.queued_old ? `<br>Còn ${fmt.num(a.queued_old)} bài từ nguồn cũ trong hàng chờ, vẫn đăng theo lịch.` : ''}</div>`
        : job.message ? `<div class="alert alert-warning">${esc(job.message)}</div>` : '';
      if (a) return top;
      const rows = job.candidates || [];
      if (!rows.length) return `${top}${empty('Không tìm thấy nguồn nào chưa dùng — thử từ khoá khác')}`;
      return `${top}<h6>Kết quả tìm YouTube</h6>${rowsTable(rows)}`;
    };
    const rowsTable = (rows) => `<div class="table-responsive"><table class="table table-sm align-middle"><thead><tr><th>Kênh YouTube</th><th class="text-end">View TB</th><th class="text-end">Sub</th><th>Đánh giá</th><th></th></tr></thead><tbody>
        ${rows.map((r) => `<tr><td><a class="fw-semibold" href="${esc(/^https:\/\//.test(r.url) ? r.url : '#')}" target="_blank" rel="noopener">${esc(r.name)}</a>
            <span class="cell-sub">${r.samples.map((s) => esc(s.title)).join(' · ')}</span></td>
          <td class="text-end">${fmt.num(r.avg_views)}</td><td class="text-end">${r.subscribers ? fmt.num(r.subscribers) : '—'}</td>
          <td>${r.auto_ok ? '<span class="badge text-bg-success">Phù hợp</span>' : r.warnings.map((w) => `<span class="badge text-bg-warning me-1">${esc(w)}</span>`).join('')}</td>
          <td class="text-end"><button class="btn btn-sm btn-outline-primary text-nowrap" data-action="pick" data-yt="${esc(r.yt_channel_id)}" data-name="${esc(r.name)}">Đổi sang nguồn này</button></td></tr>`).join('')}
        </tbody></table></div>`;
    /** Gợi ý có sẵn trong kho: hiện ngay khi mở hộp thoại / đổi chủ đề. */
    const loadSuggest = async () => {
      const box = body.querySelector('[data-suggest]');
      const topic = body.querySelector('#src_topic').value;
      if (!box) return;
      if (!topic) { box.innerHTML = '<div class="text-secondary small">Chọn chủ đề để xem gợi ý.</div>'; return; }
      box.innerHTML = '<div class="text-secondary small">Đang tải gợi ý…</div>';
      let html;
      try {
        const rows = (await api.get(`${base}/suggest`, { topic }, { quiet: true })).candidates || [];
        html = rows.length ? `<h6>Gợi ý kênh có sẵn (${fmt.num(rows.length)})</h6>${rowsTable(rows)}`
          : '<div class="text-secondary small">Kho chưa có gợi ý cho chủ đề này — hãy bấm một từ khoá ở trên để tìm trên YouTube.</div>';
      } catch (e) { html = `<div class="text-danger small">Không tải được gợi ý: ${esc(e.message)}</div>`; }
      if (box.isConnected && body.querySelector('#src_topic').value === topic) box.innerHTML = html;
    };
    const showJob = (job) => {
      const box = body.querySelector('[data-result]');
      if (!box) return;
      box.innerHTML = result(job);
      const busy = Boolean(job && job.state === 'running');
      body.querySelectorAll('[data-find]').forEach((b) => { b.disabled = busy; });
    };
    const draw = (job) => {
      body.innerHTML = `
        <div class="mb-3"><div>Nguồn hiện tại: ${info.name ? `<b>${esc(info.name)}</b> · ` : ''}${link(info.source)}</div>
          <div class="text-secondary small">Chủ đề: ${esc(info.topic || 'chưa có')} · Nước: ${esc(info.country || '—')}${info.previous ? ` · Nguồn trước: ${link(info.previous)}` : ''}</div></div>
        <div class="row g-2 mb-2">
          <div class="col-md-4"><label class="form-label small mb-1" for="src_topic">Chủ đề</label>
            <select class="form-select form-select-sm" id="src_topic">${info.topic ? '' : '<option value="">— chọn chủ đề —</option>'}${info.topics.map((t) => `<option ${t === info.topic ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></div>
          <div class="col-md-8"><label class="form-label small mb-1" for="src_kw">Từ khoá riêng (bỏ trống = tự theo chủ đề)</label>
            <input class="form-control form-control-sm" id="src_kw" maxlength="200"></div>
        </div>
        <div class="d-flex flex-wrap gap-2 mb-3">
          <button class="btn btn-primary btn-sm" data-action="auto" data-find><i class="bi bi-magic me-1"></i>Tự tìm &amp; đổi luôn</button>
          <button class="btn btn-outline-primary btn-sm" data-action="find" data-find><i class="bi bi-search me-1"></i>Tìm để tự chọn</button>
        </div>
        <div class="d-flex flex-wrap align-items-center gap-2 mb-3" data-kws></div>
        <div data-result aria-live="polite"></div>
        <div data-suggest></div>`;
      const sel = body.querySelector('#src_topic');
      const hint = () => {
        const kws = info.keywords[sel.value] || [];
        body.querySelector('#src_kw').placeholder = kws.slice(0, 2).join(', ');
        body.querySelector('[data-kws]').innerHTML = kws.length ? `<span class="small text-secondary">Gợi ý từ khoá:</span>${kws.map((k) =>
          `<button type="button" class="btn btn-sm btn-outline-secondary" data-action="kw" data-kw="${esc(k)}" data-find>${esc(k)}</button>`).join('')}` : '';
        loadSuggest();
      };
      sel.addEventListener('change', hint);
      hint();
      showJob(job);
    };
    const refresh = async () => { info = await api.get(base); };
    const poll = async () => {
      while (!closed && body.isConnected) {
        await new Promise((r) => { setTimeout(r, 2000); });
        if (closed) return;
        let job;
        try { job = (await api.get(base, undefined, { quiet: true })).job; } catch { continue; }
        if (!job) { showJob({ state: 'error', message: 'Lượt tìm bị ngắt (máy chủ khởi động lại), hãy tìm lại.' }); return; }
        if (job.state === 'running') { showJob(job); continue; }
        if (job.assigned) { await refresh(); draw(job); onDone(); } else showJob(job);
        return;
      }
    };
    const start = async (apply) => {
      const topic = body.querySelector('#src_topic').value;
      const keyword = body.querySelector('#src_kw').value.trim();
      if (!topic) { toast('Hãy chọn chủ đề', 'warning'); return; }
      if (apply && !(await confirm(`Tự tìm rồi đổi ngay nguồn của @${ch.username} sang kênh phù hợp nhất (chủ đề ${topic})?`))) return;
      showJob(await api.post(`${base}/find`, { topic, keyword, apply }));
      poll();
    };
    bindActions(body, {
      auto: () => start(true),
      find: () => start(false),
      kw(el) { body.querySelector('#src_kw').value = el.dataset.kw; return start(false); },
      async pick(el) {
        const topic = body.querySelector('#src_topic').value;
        if (!(await confirm(`Đổi nguồn của @${ch.username} sang "${el.dataset.name}" (chủ đề ${topic})?`))) return;
        const assigned = await api.post(base, { yt_channel_id: el.dataset.yt, topic });
        toast('Đã đổi nguồn', 'success');
        await refresh();
        draw({ state: 'done', assigned });
        onDone();
      },
    });
    try { await refresh(); } catch (e) { body.innerHTML = `<div class="alert alert-danger">${esc(e.message)}</div>`; return; }
    draw(info.job && !info.job.assigned ? info.job : null);
    if (info.job && info.job.state === 'running') poll();
  };
})();
