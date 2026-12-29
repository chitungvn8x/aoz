/**
 * The log screen: one row per step of the bot, in plain words; a failure opens with the picture the bot took.
 *
 * Loaded after wall_ui.js. The rows come from aoz_desktop/services/journal.py, which reads them from the log file;
 * the file itself keeps every line for debugging ("Xuất file ZIP").
 */
(function () {
  const app = window.AOZApp;
  const { $, e, ic } = app.wallTools;
  const PAGE = 250;                    // rows drawn at once
  // kind: icon, colour, what it is called
  const KINDS = {
    ok: ['check', 'ok', 'Xong'], skip: ['skip', 'off', 'Bỏ qua'], warn: ['alert', 'warn', 'Cần để ý'],
    error: ['x', 'bad', 'Lỗi'], block: ['lock', 'bad', 'Máy dừng'], run: ['activity', 'run', 'Đang làm'],
    wait: ['clock', 'off', 'Chờ lượt'], info: ['info', 'off', 'Thông báo'], head: ['layers', 'run', 'Bắt đầu kịch bản'],
  };
  const FILTERS = [['all', 'Tất cả', () => true], ['bad', 'Lỗi, cần xem', r => ['error', 'block', 'warn'].includes(r.kind)],
    ['ok', 'Đã xong', r => r.kind === 'ok'], ['skip', 'Bỏ qua', r => r.kind === 'skip']];
  const two = (n) => String(n).padStart(2, '0');
  const clock = (at, seconds) => { const d = new Date(at * 1000); return `${two(d.getHours())}:${two(d.getMinutes())}${seconds ? ':' + two(d.getSeconds()) : ''}`; };
  const dayOf = (at) => {
    const d = new Date(at * 1000);
    const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
    const date = `${two(d.getDate())}/${two(d.getMonth() + 1)}`;
    return days === 0 ? `Hôm nay, ${date}` : days === 1 ? `Hôm qua, ${date}` : date;
  };
  const lasted = (r) => {
    const s = r.end ? Math.round(r.end - r.at) : 0;
    return s < 1 ? '' : s < 60 ? `${s} giây` : `${Math.floor(s / 60)} phút${s % 60 && s < 600 ? ` ${s % 60} giây` : ''}`;
  };
  const call = (name, ...args) => {
    const bridge = app.bridges.dashboard_bridge;
    if (!bridge || typeof bridge[name] !== 'function') return false;
    bridge[name](...args);
    return true;
  };

  Object.assign(app, {
    journal: { rows: new Map(), rev: 0, filter: 'all', phone: 'ALL', search: '', shown: PAGE, open: null, detail: null, busy: false },

    loadJournal: function () {
      const j = this.journal;
      if (j.busy) return;
      j.busy = call('getJournal', j.rev, (raw) => {
        j.busy = false;
        const got = JSON.parse(raw);
        const isNew = got.rev !== j.rev || !j.loaded;
        j.loaded = true;
        j.rev = got.rev;
        got.rows.forEach(r => j.rows.set(r.id, r));
        [...j.rows.keys()].forEach(id => { if (id < got.first) j.rows.delete(id); });
        if (isNew) this.renderJournal();
        const last = j.wantLast && this.journalRows().find(r => ['error', 'block'].includes(r.kind));
        j.wantLast = false;
        if (last) this.openJournalRow(last.id, true);
        else if (got.rows.some(r => r.id === j.open)) this.openJournalRow(j.open, true);
      });
    },

    journalPhone: function (id) {
      const p = this.rowOf(id) || (this.profiles || []).find(x => x.id === id);
      return p ? this.shortName(p) : id;
    },

    journalRows: function () {
      const j = this.journal;
      const search = this.foldText(j.search).trim();
      return [...j.rows.values()].filter(r => (j.phone === 'ALL' || r.profile === j.phone)
        && (!search || this.foldText([this.journalPhone(r.profile), r.city, r.title, r.note, KINDS[r.kind][2]].join(' ')).includes(search)))
        .sort((a, b) => b.at - a.at || b.id - a.id);
    },

    journalRowHtml: function (r) {
      const [icon, tone, label] = KINDS[r.kind];
      const step = [r.step && `việc ${r.step}`, r.extra].filter(Boolean).join(' · ');
      const note = r.note || (r.kind === 'run' ? 'Đang làm…' : r.kind === 'ok' ? 'Xong' : '');
      return `<tr class="wj k-${r.kind} ${r.id === this.journal.open ? 'on' : ''}" data-act="journal" data-row="${r.id}" tabindex="0" style="--c:var(--w-${tone});--cb:var(--w-${tone}bg)">
        <td class="j-at">${clock(r.at)}</td><td class="j-ph"><b class="wcut">${e(this.journalPhone(r.profile))}</b><span class="wmut wcut">${e(r.city)}</span></td>
        <td class="j-tt"><div class="wrow"><span class="wji" data-tip="${label}">${ic(icon)}</span><span class="wgrow"><b>${e(r.title)}</b>${step ? `<span class="wmut"> ${e(step)}</span>` : ''}</span></div></td>
        <td class="j-nt"><div class="wrow"><span class="wgrow">${e(note)}</span>${r.image ? `<span class="wjpic" data-tip="Có ảnh màn hình, bấm để xem">${ic('image')}Ảnh</span>` : ''}</div></td></tr>`;
    },

    renderJournal: function () {
      const body = $('log-table-tbody');
      if (!body) return;
      const j = this.journal;
      const all = this.journalRows();
      const chips = $('log-chips');
      const html = FILTERS.map(([key, label, test]) => `<button type="button" class="wchip ${key === 'bad' ? 't-bad' : ''}" aria-pressed="${key === j.filter}" data-act="journal-filter" data-value="${key}">${label} <b>${all.filter(test).length}</b></button>`).join('');
      if (chips && chips._html !== html) { chips._html = html; chips.innerHTML = html; }
      const rows = all.filter(FILTERS.find(([key]) => key === j.filter)[2]);
      if (!rows.length) {
        body.innerHTML = `<tr id="log-empty-row"><td colspan="4" class="wempty">${j.rows.size ? 'Không có bước nào khớp với bộ lọc.' : 'Chưa có gì trong nhật ký. Khi bot chạy, các bước hiện ở đây.'}</td></tr>`;
        return;
      }
      const wanted = [];
      let day = '';
      rows.slice(0, j.shown).forEach(r => {
        const d = dayOf(r.at);
        if (d !== day) { day = d; wanted.push(['d:' + d, `<tr class="wjday"><td colspan="4">${d}</td></tr>`]); }
        wanted.push(['j:' + r.id, this.journalRowHtml(r)]);
      });
      if (rows.length > j.shown) wanted.push(['more', `<tr class="wjmore"><td colspan="4"><button type="button" class="btn btn-secondary btn-sm" data-act="journal-more">Xem thêm, còn ${rows.length - j.shown} bước cũ hơn</button></td></tr>`]);
      this.syncNodes(body, wanted);
    },

    // The panel on the right: the sentence, the picture, and the technical lines for whoever wants them.
    openJournalRow: function (id, again = false) {
      const j = this.journal;
      const box = $('log-detail');
      const r = j.rows.get(id);
      if (!box || !r) return;
      if (!again && j.open === id) { this.closeJournalRow(); return; }
      const moved = j.open !== id;
      j.open = id;
      box.hidden = false;
      if (moved) this.renderJournal();
      call('getJournalDetail', id, (raw) => {
        if (j.open !== id) return;
        j.detail = JSON.parse(raw);
        this.renderJournalDetail(r, j.detail);
      });
    },

    closeJournalRow: function () {
      this.journal.open = null;
      if ($('log-detail')) $('log-detail').hidden = true;
      this.renderJournal();
    },

    renderJournalDetail: function (r, detail) {
      const box = $('log-detail');
      const [icon, tone, label] = KINDS[r.kind];
      const wants = ['error', 'block', 'warn'].includes(r.kind);
      const facts = [[r.kind === 'head' ? 'Bắt đầu' : 'Lúc', clock(r.at, true)], ['Kéo dài', lasted(r)], ['Tài khoản', r.city], ['Bước', r.step]].filter(([, v]) => v);
      const pictures = detail.images;
      const images = pictures.length
        ? `<button type="button" class="wjimg" data-act="journal-zoom" data-tip="Bấm để phóng to"><img id="log-picture" alt="Màn hình máy lúc đó"></button><div class="wmut wjcap" id="log-picture-at"></div>
           ${pictures.length > 1 ? `<div class="wjthumbs">${pictures.map((p, i) => `<button type="button" class="wchip" data-act="journal-picture" data-value="${i}">${e(p.at)}</button>`).join('')}</div>` : ''}`
        : wants ? `<div class="wjnone">${ic('image')}<span>Không có ảnh cho bước này. Máy chỉ giữ 400 ảnh mới nhất, hoặc lúc đó không chụp được.</span></div>` : '';
      box.innerHTML = `<div class="wrow wtop"><span class="wji big" style="--c:var(--w-${tone});--cb:var(--w-${tone}bg)">${ic(icon)}</span>
          <div class="wgrow"><div class="wmut">${e(this.journalPhone(r.profile))} · ${label}</div><h3>${e(r.title)}</h3></div>
          <button type="button" class="wib q" data-act="journal-close" data-tip="Đóng" aria-label="Đóng">${ic('x')}</button></div>
        ${r.note ? `<p class="wjnote">${e(r.note)}</p>` : ''}${images}
        <dl class="wtech">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${e(v)}</dd>`).join('')}</dl>
        <details class="wjraw"><summary>Chi tiết kỹ thuật</summary>${r.code ? `<div class="wmut">Mã: ${e(r.code)}</div>` : ''}<pre>${detail.raw.map(x => e(x)).join('\n')}</pre></details>`;
      if (pictures.length) this.showJournalPicture(0);
    },

    showJournalPicture: function (index) {
      const picture = this.journal.detail?.images[index];
      if (!picture) return;
      document.querySelectorAll('.wjthumbs .wchip').forEach((b, i) => b.setAttribute('aria-pressed', i === index));
      call('getJournalPicture', picture.path, (url) => {
        const img = $('log-picture');
        if (!img) return;
        img.src = url;
        img.closest('.wjimg').hidden = !url;
        $('log-picture-at').textContent = url ? `Màn hình lúc ${picture.at}` : 'Ảnh này đã được dọn khỏi máy.';
      });
    },

    zoomJournalPicture: function () {
      const url = $('log-picture')?.src;
      const box = $('log-zoom');
      if (!url || !box) return;
      box.innerHTML = `<img src="${url}" alt="Màn hình máy lúc đó">`;
      box.hidden = false;
    },

    // From a card of the dashboard: the last thing that went wrong on this phone.
    openJournalOf: function (profileId) {
      Object.assign(this.journal, { phone: profileId, filter: 'all', search: '', shown: PAGE, wantLast: true });
      if ($('log-search')) $('log-search').value = '';
      const select = $('log-filter-profile');
      if (select) { select.value = profileId; select._aozSelect?.syncFromSelect?.(); }
      this.closeJournalRow();
      window.switchTab('logs');               // reads what is new, then opens the row
    },

    searchJournal: function (text) { this.journal.search = text; this.journal.shown = PAGE; this.renderJournal(); },
    filterJournalPhone: function (id) { this.journal.phone = id; this.journal.shown = PAGE; this.renderJournal(); },

    exportLogs: function () {
      call('exportLogs', (raw) => {
        const got = JSON.parse(raw);
        if (got.success) window.showToast(`Đã lưu ${got.count} tệp nhật ký vào ${got.path}`);
        else if (!got.cancelled) window.showToast('Không lưu được: ' + got.error);
      });
    },

    // Every line the engine reports: the rows follow a moment later.
    appendLogEntry: function () {
      if (this._journalSoon || !$('view-logs')?.classList.contains('active')) return;
      this._journalSoon = setTimeout(() => { this._journalSoon = null; this.loadJournal(); }, 800);
    },
  });

  window.filterLogsByProfile = (id) => app.filterJournalPhone(id);

  const { switchView, runWallAction, updateLogFilterProfiles } = app;
  app.switchView = function (view) { switchView.call(this, view); if (view === 'logs') this.loadJournal(); };
  app.updateLogFilterProfiles = function () {
    updateLogFilterProfiles.call(this);
    const select = $('log-filter-profile');
    if (!select) return;
    [...select.options].forEach(o => { o.textContent = o.value === 'ALL' ? 'Mọi máy' : this.journalPhone(o.value); });
    select._aozSelect?.syncFromSelect?.();
  };
  app.runWallAction = function (act, node) {
    if (act === 'journal') this.openJournalRow(Number(node.dataset.row));
    else if (act === 'journal-filter') { this.journal.filter = node.dataset.value; this.journal.shown = PAGE; this.renderJournal(); }
    else if (act === 'journal-more') { this.journal.shown += PAGE; this.renderJournal(); }
    else if (act === 'journal-close') this.closeJournalRow();
    else if (act === 'journal-picture') this.showJournalPicture(Number(node.dataset.value));
    else if (act === 'journal-zoom') this.zoomJournalPicture();
    else if (act === 'journal-of') { this.closePop(); this.openJournalOf(node.dataset.id); }
    else if (act === 'zoom-close') $('log-zoom').hidden = true;
    else runWallAction.call(this, act, node);
  };

  window.addEventListener('DOMContentLoaded', () => {
    setInterval(() => { if ($('view-logs')?.classList.contains('active') && !document.hidden) app.loadJournal(); }, 3000);
  });
})();
