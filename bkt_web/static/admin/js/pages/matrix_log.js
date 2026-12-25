/* Màn hình Log Ma Trận (Matrix Digital Rain HUD) — theo dõi trực tiếp tiến độ SLL HyperFrames Iceberg / Uncanny
 * và hàng đợi ảnh 3D Cutaway / Octane Render trên 4 quốc gia (DE, KO, JA, EN). */
(function () {
  const { api, esc } = App;

  const FLAGS = { de: '🇩🇪 DE', ko: '🇰🇷 KO', ja: '🇯🇵 JA', en: '🇬🇧 EN', vi: '🇻🇳 VI', fr: '🇫🇷 FR' };

  const STYLE_ID = 'tokmatrix-hud-style';
  function ensureMatrixStyles() {
    if (document.getElementById(STYLE_ID)) return;
    const st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = `
      @keyframes mxPulse {
        0%, 100% { opacity: 1; text-shadow: 0 0 8px #00ff41; }
        50% { opacity: 0.4; text-shadow: none; }
      }
      .mx-wrap {
        position: relative;
        overflow: hidden;
        border-radius: 14px;
        border: 1px solid rgba(0, 255, 65, 0.45);
        background: #030a05;
        color: #00ff41;
        font-family: "JetBrains Mono", "Fira Code", "SFMono-Regular", Consolas, monospace;
        box-shadow: 0 0 32px rgba(0, 255, 65, 0.16);
      }
      .mx-rain {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        opacity: 0.22;
        pointer-events: none;
      }
      .mx-scanlines {
        position: absolute;
        inset: 0;
        background: repeating-linear-gradient(
          0deg,
          rgba(0, 0, 0, 0.24) 0px,
          rgba(0, 0, 0, 0.24) 1px,
          transparent 1px,
          transparent 3px
        );
        pointer-events: none;
      }
      .mx-body {
        position: relative;
        z-index: 2;
        padding: 18px;
      }
      .mx-glow { text-shadow: 0 0 8px rgba(0, 255, 65, 0.55); }
      .mx-amber { color: #ffb800; text-shadow: 0 0 8px rgba(255, 184, 0, 0.55); }
      .mx-cyan { color: #00f0ff; text-shadow: 0 0 8px rgba(0, 240, 255, 0.55); }
      .mx-pulse { animation: mxPulse 1.25s infinite ease-in-out; }
      .mx-kpi {
        background: rgba(6, 24, 11, 0.88);
        border: 1px solid rgba(0, 255, 65, 0.35);
        border-radius: 8px;
        padding: 8px 14px;
        font-size: 13px;
      }
      .mx-btn {
        background: #051409;
        color: #00ff41;
        border: 1px solid rgba(0, 255, 65, 0.4);
        border-radius: 6px;
        padding: 4px 11px;
        font-size: 12px;
        cursor: pointer;
        transition: all 0.15s;
      }
      .mx-btn:hover {
        border-color: #00ff41;
        background: rgba(0, 255, 65, 0.14);
      }
      .mx-btn.active {
        background: #00ff41;
        color: #020a04;
        border-color: #00ff41;
        font-weight: 700;
      }
      .mx-table-box {
        max-height: 430px;
        overflow-y: auto;
        border: 1px solid rgba(0, 255, 65, 0.32);
        border-radius: 8px;
        background: rgba(2, 7, 3, 0.92);
      }
      .mx-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 9px 14px;
        border-bottom: 1px solid rgba(0, 255, 65, 0.14);
        font-size: 13px;
        transition: background 0.15s;
      }
      .mx-row:hover {
        background: rgba(0, 255, 65, 0.09);
      }
      .mx-tier-bar {
        display: inline-flex;
        align-items: center;
        gap: 3px;
      }
      .mx-tier-dot {
        display: inline-block;
        width: 9px;
        height: 14px;
        border-radius: 2px;
        background: rgba(0, 255, 65, 0.15);
      }
      .mx-tier-dot.done {
        background: #00ff41;
        box-shadow: 0 0 5px #00ff41;
      }
      .mx-tier-dot.ready {
        background: #00f0ff;
        box-shadow: 0 0 5px #00f0ff;
      }
      .mx-badge {
        display: inline-block;
        padding: 3px 9px;
        border-radius: 5px;
        font-size: 12px;
        font-weight: 700;
        white-space: nowrap;
      }
      .mx-badge-done {
        background: rgba(0, 255, 65, 0.18);
        border: 1px solid #00ff41;
        color: #00ff41;
      }
      .mx-badge-render {
        background: rgba(255, 184, 0, 0.18);
        border: 1px solid #ffb800;
        color: #ffb800;
      }
      .mx-badge-ready {
        background: rgba(0, 240, 255, 0.18);
        border: 1px solid #00f0ff;
        color: #00f0ff;
      }
      .mx-badge-queue {
        background: rgba(0, 255, 65, 0.05);
        border: 1px solid rgba(0, 255, 65, 0.28);
        color: rgba(125, 255, 158, 0.72);
      }
      .mx-log-box {
        border: 1px solid rgba(0, 255, 65, 0.35);
        border-radius: 8px;
        background: rgba(1, 5, 2, 0.96);
        padding: 12px 14px;
        font-size: 12.5px;
      }
      .mx-log-lines {
        max-height: 210px;
        overflow-y: auto;
        line-height: 1.55;
        color: rgba(0, 255, 65, 0.92);
      }
    `;
    document.head.appendChild(st);
  }

  function renderTierDots(count, state) {
    let h = '<span class="mx-tier-bar">';
    for (let i = 1; i <= 10; i++) {
      const cls = i <= count ? (state === 'DONE' ? 'done' : 'ready') : '';
      h += `<span class="mx-tier-dot ${cls}" title="Tier ${i}/10 3D Cutaway"></span>`;
    }
    h += '</span>';
    return h;
  }

  function renderStateBadge(v) {
    if (v.state === 'DONE') return `<span class="mx-badge mx-badge-done">✓ MP4 (${esc(v.mp4SizeMB)}MB)</span>`;
    if (v.state === 'RENDERING') return `<span class="mx-badge mx-badge-render mx-pulse">⚙ ĐANG RENDER</span>`;
    if (v.state === 'READY_RENDER') return `<span class="mx-badge mx-badge-ready">◉ 10/10 3D SẴN</span>`;
    if (v.state === 'BUILDING_3D') return `<span class="mx-badge mx-badge-ready">⏳ VẼ 3D (${esc(v.realImages)}/10)</span>`;
    return `<span class="mx-badge mx-badge-queue">⏳ HÀNG ĐỢI W${esc(v.wave)}</span>`;
  }

  async function mountMatrixHud(container, ctx) {
    ensureMatrixStyles();
    let filterLang = 'all';
    let logMode = 'sll'; // 'sll' | 'batch4'
    let lastData = null;

    container.innerHTML = `
      <div class="mx-wrap">
        <canvas class="mx-rain" data-rain></canvas>
        <div class="mx-scanlines"></div>
        <div class="mx-body">
          <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3" style="border-bottom:1px solid rgba(0,255,65,0.28)">
            <div class="d-flex align-items-center gap-2">
              <span class="d-inline-block rounded-circle mx-pulse" style="width:11px;height:11px;background:#00ff41"></span>
              <span class="fw-bold fs-5 mx-glow">TOKMATRIX // SLL ICEBERG NEURAL CORE</span>
              <span class="badge" style="background:rgba(0,255,65,0.16);border:1px solid rgba(0,255,65,0.45);color:#7dff9e">1 TOPIC = 1 QUỐC GIA / 1 ACC</span>
            </div>
            <div class="d-flex align-items-center gap-3 small">
              <span style="color:#7dff9e">ENGINE: <strong style="color:#00ff41">HyperFrames 30fps · 3D Octane + Uncanny 10-Phase</strong></span>
              <span style="color:rgba(0,255,65,0.35)">|</span>
              <span class="mx-cyan fw-bold" data-clock>--:--:--</span>
            </div>
          </div>

          <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
            <div class="d-flex flex-wrap align-items-center gap-2" data-kpis>
              <div class="mx-kpi">MP4 XUẤT XƯỞNG: <strong class="mx-glow">--/--</strong></div>
              <div class="mx-kpi">ĐANG RENDER: <strong class="mx-amber">--</strong></div>
              <div class="mx-kpi">ẢNH 3D OCTANE: <strong class="mx-cyan">--/-- READY</strong></div>
            </div>
            <div class="d-flex flex-wrap align-items-center gap-1" data-filters>
              <button class="mx-btn active" data-lang="all">ALL</button>
              <button class="mx-btn" data-lang="de">🇩🇪 DE</button>
              <button class="mx-btn" data-lang="ko">🇰🇷 KO</button>
              <button class="mx-btn" data-lang="ja">🇯🇵 JA</button>
              <button class="mx-btn" data-lang="en">🇬🇧 EN</button>
            </div>
          </div>

          <div class="mx-table-box mb-3" data-rows></div>

          <div class="mx-log-box">
            <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-2 mb-2" style="border-bottom:1px solid rgba(0,255,65,0.22);color:#7dff9e">
              <div class="d-flex align-items-center gap-2">
                <span>root@tokmatrix-vps:/opt/tokmatrix/compare_studio#</span>
                <button class="mx-btn active" data-logmode="sll">tail -f logs/sll-survival-iceberg.log</button>
                <button class="mx-btn" data-logmode="batch4">tail -f logs/4countries-batch.log</button>
              </div>
              <span class="mx-pulse" style="color:#00ff41">● LIVE STREAM (3s)</span>
            </div>
            <div class="mx-log-lines" data-logs></div>
          </div>
        </div>
      </div>
    `;

    // Matrix Digital Rain animation
    const canvas = container.querySelector('[data-rain]');
    const cctx = canvas.getContext('2d');
    const glyphs = 'ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789ABCDEF';
    let drops = [];
    const resize = () => {
      canvas.width = canvas.parentElement.clientWidth || 1000;
      canvas.height = canvas.parentElement.clientHeight || 680;
      const cols = Math.floor(canvas.width / 15);
      drops = Array.from({ length: cols }, () => Math.random() * -30);
    };
    resize();
    const rainTimer = setInterval(() => {
      if (!document.body.contains(canvas)) { clearInterval(rainTimer); return; }
      cctx.fillStyle = 'rgba(3, 10, 5, 0.12)';
      cctx.fillRect(0, 0, canvas.width, canvas.height);
      cctx.fillStyle = '#00ff41';
      cctx.font = '13px monospace';
      for (let i = 0; i < drops.length; i++) {
        const ch = glyphs[Math.floor(Math.random() * glyphs.length)];
        cctx.fillText(ch, i * 15, drops[i] * 15);
        if (drops[i] * 15 > canvas.height && Math.random() > 0.96) drops[i] = 0;
        drops[i] += 0.65;
      }
    }, 65);

    const kpisEl = container.querySelector('[data-kpis]');
    const rowsEl = container.querySelector('[data-rows]');
    const logsEl = container.querySelector('[data-logs]');
    const clockEl = container.querySelector('[data-clock]');

    function paint() {
      if (!lastData) return;
      const k = lastData.kpis || {};
      const vids = lastData.videos || [];
      clockEl.textContent = new Date(lastData.updatedAt || Date.now()).toTimeString().slice(0, 8);

      kpisEl.innerHTML = `
        <div class="mx-kpi">MP4 XUẤT XƯỞNG: <strong class="mx-glow">${esc(k.mp4Done ?? 0)}/${esc(k.totalVideos ?? vids.length)}</strong></div>
        <div class="mx-kpi" style="border-color:rgba(255,184,0,0.45)">ĐANG RENDER: <strong class="mx-amber">${esc(k.renderingSlug || 'IDLE')}${k.renderingFrames ? ` (${k.renderingFrames}/${k.totalFrames || 12} cảnh)` : k.elapsedSec ? ` (${k.elapsedSec}s)` : ''}</strong></div>
        <div class="mx-kpi" style="border-color:rgba(0,240,255,0.45)">ẢNH 3D OCTANE: <strong class="mx-cyan">${esc(k.images3dReady ?? 0)}/${esc(k.images3dTotal ?? 0)} READY</strong></div>
      `;

      // Update filter button counts
      container.querySelectorAll('[data-filters] [data-lang]').forEach((btn) => {
        const l = btn.dataset.lang;
        const cnt = l === 'all' ? vids.length : vids.filter((v) => v.lang === l).length;
        const label = l === 'all' ? 'ALL' : (FLAGS[l] || l.toUpperCase());
        btn.textContent = `${label} (${cnt})`;
        btn.classList.toggle('active', l === filterLang);
      });

      const filtered = filterLang === 'all' ? vids : vids.filter((v) => v.lang === filterLang);
      rowsEl.innerHTML = filtered.map((v) => `
        <div class="mx-row">
          <div class="d-flex align-items-center gap-2 min-w-0">
            <span class="badge" style="background:rgba(0,255,65,0.12);color:#7dff9e;border:1px solid rgba(0,255,65,0.3)">W${esc(v.wave)}</span>
            <span>${esc(FLAGS[v.lang] || v.lang)}</span>
            <a href="#/studio/${encodeURIComponent(v.slug)}/preview" class="fw-bold text-decoration-none" style="color:#00ff41">${esc(v.slug)}</a>
            <span class="text-truncate d-none d-md-inline" style="color:rgba(125,255,158,0.78)">· ${esc(v.title)}</span>
          </div>
          <div class="d-flex align-items-center gap-3 flex-shrink-0">
            <div class="d-flex align-items-center gap-2" title="10 tầng ảnh 3D Cutaway / Octane Render">
              <span style="color:#7dff9e;font-size:12px">3D:</span>
              ${renderTierDots(v.realImages || 0, v.state)}
              <span style="color:#7dff9e;font-size:12px">${String(v.realImages || 0).padStart(2, '0')}/10</span>
            </div>
            <span class="d-none d-lg-inline" style="color:rgba(125,255,158,0.85);font-size:12px;min-width:210px;text-align:right">${esc(v.detail || '')}</span>
            ${renderStateBadge(v)}
            <a href="#/studio/${encodeURIComponent(v.slug)}/preview" class="mx-btn text-decoration-none" title="Mở trong Video Studio"><i class="bi bi-play-fill"></i> Studio</a>
          </div>
        </div>
      `).join('');

      const lines = logMode === 'batch4' ? (lastData.batch4Logs || []) : (lastData.logs || []);
      logsEl.innerHTML = lines.slice(-28).map((line) => {
        const hi = /HOÀN TẤT|Completed|Render:trace|✓|MP4/.test(line);
        return `<div class="text-truncate" style="${hi ? 'color:#00ff41;font-weight:700' : 'color:rgba(125,255,158,0.86)'}">${esc(line)}</div>`;
      }).join('');
      logsEl.scrollTop = logsEl.scrollHeight;
    }

    container.querySelectorAll('[data-filters] [data-lang]').forEach((btn) => {
      btn.addEventListener('click', () => {
        filterLang = btn.dataset.lang;
        paint();
      });
    });

    container.querySelectorAll('[data-logmode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        logMode = btn.dataset.logmode;
        container.querySelectorAll('[data-logmode]').forEach((b) => b.classList.toggle('active', b === btn));
        paint();
      });
    });

    async function fetchStatus() {
      try {
        const resp = await fetch(`/static/admin/sll_matrix_status.json?t=${Date.now()}`, { cache: 'no-store' });
        if (resp.ok) {
          lastData = await resp.json();
          paint();
        }
      } catch (_) {}
    }

    await fetchStatus();
    if (ctx && typeof ctx.every === 'function') {
      ctx.every(3000, fetchStatus);
    }
  }

  window.renderMatrixLogHud = mountMatrixHud;

  App.page({
    id: 'matrix-log',
    group: 'production',
    title: 'Màn hình Log Ma Trận',
    icon: 'terminal-fill',
    desc: 'Giám sát trực tiếp lô SLL HyperFrames 65s (3D Cutaway + Mr. Incredible Uncanny 10-Phase) trên 4 quốc gia',
    async badge() {
      try {
        const resp = await fetch(`/static/admin/sll_matrix_status.json?t=${Date.now()}`, { cache: 'no-store' });
        if (!resp.ok) return null;
        const d = await resp.json();
        const k = d.kpis || {};
        return { text: `${k.mp4Done || 0}/${k.totalVideos || 18}`, tone: k.renderingSlug ? 'success' : 'primary' };
      } catch (_) {
        return null;
      }
    },
    async render(ctx) {
      await mountMatrixHud(ctx.el, ctx);
    },
  });
})();
