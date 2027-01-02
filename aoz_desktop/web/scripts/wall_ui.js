/**
 * The "wall of phones" look: dashboard cards, profile wall, detail panel, theme and layout.
 *
 * Loaded after app.js. It replaces a few renderers of AOZApp (the older ones stay in app.js because the
 * contract tests run them); data loading, commands and dialogs are still those of app.js.
 */
(function () {
  const app = window.AOZApp;
  const ICONS = {
    home: '<path d="M3 10l9-7 9 7v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="M9 21v-8h6v8"/>',
    phone: '<rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18.5h2"/>',
    layers: '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    log: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/>',
    idcard: '<rect x="2.5" y="4.5" width="19" height="15" rx="2.5"/><circle cx="8.5" cy="11" r="2.2"/><path d="M5 16.2c.6-1.6 1.9-2.4 3.5-2.4s2.9.8 3.5 2.4M15 10h3.5M15 14h3.5"/>',
    wifi: '<path d="M2.5 9a14.5 14.5 0 0 1 19 0M5.8 12.7a9.5 9.5 0 0 1 12.4 0M9 16.3a4.6 4.6 0 0 1 6 0M12 20h.01"/>',
    wifioff: '<path d="M3 3l18 18M2.5 9a14.5 14.5 0 0 1 4.7-2.8M11 5.5a14.5 14.5 0 0 1 10.5 3.5M5.8 12.7a9.5 9.5 0 0 1 4.2-2.1M15.5 11.1l2.7 1.6M9 16.3a4.6 4.6 0 0 1 6 0M12 20h.01"/>',
    activity: '<path d="M2 12h4.5l3-8.5 5 17 3-8.5H22"/>',
    city: '<path d="M3 21V9l5-3v15M8 21V4l7-2v19M15 9l6 3v9M2 21h20M11.5 7v.01M11.5 11v.01M11.5 15v.01M18 15v.01M18 18v.01"/>',
    play: '<path d="M7 4l13 8-13 8z" fill="currentColor"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"/>',
    clock: '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2"/>',
    alert: '<path d="M12 3l10 17.5H2zM12 10v4.5M12 17.5h.01"/>',
    check: '<path d="M4 12.5l5.5 5.5L20 6.5"/>',
    unlock: '<rect x="4" y="11" width="16" height="10.5" rx="2.5"/><path d="M8 11V7a4 4 0 0 1 7.7-1.5"/>',
    lock: '<rect x="4" y="11" width="16" height="10.5" rx="2.5"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M16.5 16.5L21 21"/>',
    refresh: '<path d="M20.5 11A8.5 8.5 0 0 0 5.5 6.5L3 9M3 4v5h5M3.5 13a8.5 8.5 0 0 0 15 4.5L21 15M21 20v-5h-5"/>',
    scan: '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M4 12h16"/>',
    sun: '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6L19 19M19 5l-1.4 1.4M6.4 17.6L5 19"/>',
    moon: '<path d="M20.5 14A8.8 8.8 0 1 1 10 3.5 7 7 0 0 0 20.5 14z"/>',
    rows: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="14" width="18" height="7" rx="1.5"/>',
    grid: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.5"/>',
    list: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    dots: '<path d="M5 12h.01M12 12h.01M19 12h.01" stroke-width="3.5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    edit: '<path d="M4 20h4L20 8l-4-4L4 16z"/>',
    trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>',
    pc: '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M12 17v4M8 21h8"/>',
    sliders: '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>',
    chev: '<path d="M6 9l6 6 6-6"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    skip: '<path d="M5 6l8 6-8 6zM18 6v12"/>',
    info: '<circle cx="12" cy="12" r="9.5"/><path d="M12 11v5.5M12 7.5h.01"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8.5" cy="9.5" r="1.7"/><path d="M4 18l5.5-5 3.5 3 3-2.5 4.5 4"/>',
    pin: '<path d="M12 21.5s7-6.6 7-12a7 7 0 0 0-14 0c0 5.4 7 12 7 12z"/><circle cx="12" cy="9.5" r="2.6"/>',
    brush: '<path d="M20 4L10 14M8 13c-3 0-4 2-4 4s-1 3-2 3c2 1.5 9 1.5 9-3.5 0-2-1.5-3.5-3-3.5z"/>',
  };
  // key: label, icon, colour. The order is also the order of the filter chips.
  const STATUS = {
    blocked: ['Cần xử lý', 'alert', 'bad'], running: ['Đang chạy', 'activity', 'run'],
    waiting: ['Chờ lượt', 'clock', 'warn'], idle: ['Rảnh', 'check', 'ok'],
    offline: ['Offline', 'wifioff', 'off'], locked: ['Đã khóa', 'lock', 'off'],
  };
  const RESOURCES = [['food', 'Lương thực'], ['oil', 'Dầu'], ['steel', 'Thép'], ['mineral', 'Khoáng sản']];
  // Phone models: name, width/height, corner, frame top/side/bottom, screen corner, camera hole, buttons on the left.
  const PHONES = {
    note10: ['Galaxy Note10+', .467, 8, 1.5, 1.5, 2.5, 5, 'c', 1], s10p: ['Galaxy S10+', .47, 16, 1.5, 1.5, 3, 12, 'rr'],
    s8: ['Galaxy S8', .458, 17, 10, 1, 10, 5, ''], s9p: ['Galaxy S9+', .468, 15, 8.5, 1, 8, 5, ''],
    s21: ['Galaxy S21', .47, 17, 2, 2, 2.5, 13, 'c'], s22u: ['Galaxy S22 Ultra', .477, 4, 1.5, 1.5, 2, 2, 'c'],
    a12: ['Galaxy A12', .463, 14, 3, 3, 8, 9, 'v'], a52: ['Galaxy A52', .47, 16, 3.5, 3.5, 5, 11, 'c'],
    redmi: ['Redmi Note 10', .465, 15, 2.5, 2.5, 4.5, 11, 'c'], tab: ['Tab S6 Lite', .632, 9, 6.5, 6.5, 6.5, 2, ''],
  };
  const MODEL_CODES = [[/SM-N97[56]/, 'note10'], [/SM-G975/, 's10p'], [/SM-G95/, 's8'], [/SM-G96/, 's9p'], [/SM-G99/, 's21'],
    [/SM-S90/, 's22u'], [/SM-A12/, 'a12'], [/SM-A52/, 'a52'], [/REDMI|M2101K/, 'redmi'], [/SM-[PTX]\d/, 'tab']];
  const COLOURS = {
    glow: 'linear-gradient(145deg,#f3e9ff,#9fd4f2 35%,#f6b9d6 65%,#cfe9f7)', black: '#3a3f47',
    red: 'linear-gradient(145deg,#ef6a70,#a81f30)', blue: 'linear-gradient(145deg,#6fa8ee,#2c61b8)',
    white: 'linear-gradient(145deg,#fff,#d3d9e1)', green: 'linear-gradient(145deg,#a6ddc9,#3c8d78)',
    gold: 'linear-gradient(145deg,#f2d9b2,#bf935c)', violet: 'linear-gradient(145deg,#c9b4f2,#7a5cc0)',
  };
  const COLOUR_NAMES = { glow: 'ánh cầu vồng', black: 'đen', red: 'đỏ', blue: 'xanh dương', white: 'trắng', green: 'xanh lá', gold: 'vàng', violet: 'tím' };
  const HOLES = { c: 'width:6em;height:6em;left:47%;top:3em', rr: 'width:15em;height:6.5em;right:7em;top:4em', v: 'width:13em;height:9em;left:43.5%;top:-3em' };

  const SCENES = 18;                   // images/scenes: what a farm shows until the bot has a picture of it
  const STALE_MS = 6 * 3600 * 1000;    // resource numbers older than this get a warning

  const $ = (id) => document.getElementById(id);
  const e = (text) => app.escapeHtml(text);
  const ic = (name) => `<svg class="wic" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ''}</svg>`;
  const idOf = (x) => String(x?.id || x?.profile_id || x?.account_id || '');
  const accName = (a) => a?.name || a?.account_name || '';
  const level = (a) => { const n = Number(a?.city_level); return Number.isInteger(n) && n > 0 ? n : '–'; };
  const named = (a, before = '') => accName(a) + (level(a) === '–' ? '' : ` · ${before}${level(a)}`);
  const coordsOf = (a) => (a?.coord_x && a?.coord_y ? `${a.coord_x} : ${a.coord_y}` : '');
  const amount = (a, key) => { const x = snapshotOf(a); const n = Number(x[key]); return x[key] == null || x[key] === '' || x.field_status?.[key] === 'NOT_UNLOCKED' || Number.isNaN(n) ? null : n; };
  const snapshotOf = (a) => a?.resources || a?.resource_snapshot || {};
  const scannedAt = (a) => { const x = snapshotOf(a); return x.metadata?.scanned_at || x.timestamp || x.updated_at || x.at; };
  const ageMs = (at) => { const t = new Date(typeof at === 'number' ? at * 1000 : at).getTime(); return at && !Number.isNaN(t) ? Date.now() - t : null; };
  const isStale = (a) => ageMs(scannedAt(a)) > STALE_MS;
  const agoText = (ms) => { const hours = Math.floor(ms / 3600000); return hours < 48 ? `${hours} giờ trước` : `${Math.floor(hours / 24)} ngày trước`; };
  const real = (text) => (!text || text === '—' || text === 'Không có Task hiện tại' || text === 'Chưa có lịch tiếp theo') ? '' : text;
  const hhmm = (ms) => new Date(ms).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
  const readAt = (at) => {
    const date = new Date(typeof at === 'number' ? at * 1000 : at);
    if (Number.isNaN(date.getTime())) return '';
    const day = date.toDateString() === new Date().toDateString() ? 'lúc ' : `${String(date.getDate()).padStart(2, '0')}/${String(date.getMonth() + 1).padStart(2, '0')} lúc `;
    return day + hhmm(date.getTime());
  };
  const call = (name, ...args) => {
    const bridge = app.bridges.dashboard_bridge;
    if (bridge && typeof bridge[name] === 'function') { bridge[name](...args); return true; }
    return false;
  };

  app.wallTools = { $, e, ic };

  Object.assign(app, {
    wall: { theme: 'dark', layout: 'goc', looks: {}, version: {} },
    screens: {},                       // profile id -> newest small picture of its screen
    _screenNumber: 0,
    openDetailId: null,
    viewedAccounts: {},                // profile id -> { id, key }: account whose numbers the user wants to see
    _networks: {},                     // profile id -> { at, data }
    _farmSort: { by: 'steel', down: true },
    _touchedAt: 0,
    _cardOrder: [],

    // ---- Reading a dashboard row ---------------------------------------------------------------
    isRowOnline: function (p) {
      if (p.online !== undefined) return p.online === true || p.online === 1 || /^(online|true)$/i.test(String(p.online));
      return p.is_connected === true || String(p.connection_status || '').toUpperCase() === 'ONLINE';
    },

    statusGroup: function (p) {
      const state = String(p.state || p.bot_status || p.status || 'idle').toLowerCase();
      if (p.enabled === false) return 'locked';
      if (p.is_blocked || state === 'blocked') return 'blocked';
      if (!this.isRowOnline(p)) return 'offline';
      if (state === 'error' || state === 'stop_failed') return 'blocked';
      if (state === 'stopping') return 'running';
      return STATUS[state] ? state : 'idle';
    },

    isLd: (p) => String(p.type || p.device_type || '').toUpperCase() === 'LDPLAYER',

    // "Farm_Phone_03" -> "Phone 3". Any other name is shown as the user typed it.
    shortName: function (p) {
      const name = p.profile_name || p.name || p.device_name || idOf(p);
      const number = /^Farm_(Phone_)?0*(\d+)$/i.exec(name);
      return number && Boolean(number[1]) !== this.isLd(p) ? `${number[1] ? 'Phone' : 'LDPlayer'} ${number[2]}` : name;
    },

    lookOf: function (p) {
      const saved = this.wall.looks[idOf(p)] || {};
      const code = String(p.model || '').toUpperCase();
      const known = MODEL_CODES.find(([pattern]) => pattern.test(code));
      const number = Number(/(\d+)\D*$/.exec(p.profile_name || p.name || '')?.[1] || 1);
      const colours = Object.keys(COLOURS);
      return {
        dv: PHONES[saved.dv] ? saved.dv : known ? known[1] : 's10p',
        co: COLOURS[saved.co] ? saved.co : colours[(number - 1) % colours.length],
        sure: Boolean(PHONES[saved.dv] || known),
      };
    },

    modelName: function (p) {
      if (this.isLd(p)) return 'Máy ảo';
      const look = this.lookOf(p);
      return look.sure ? PHONES[look.dv][0] : (p.model || 'Điện thoại');
    },

    foldText: (text) => String(text || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase(),

    rowSearchText: function (p) {
      const task = this.getTaskDisplayName(p.current_task_name || p.task || '');
      return this.foldText([idOf(p), p.profile_name, p.name, p.device_name, this.shortName(p), this.modelName(p),
        p.account?.name, ...(p.accounts || []).map(accName), p.script, p.current_script_name, p.next_script_name,
        p.task, p.current_task_name, task, p.next_task_name, p.blocked_reason, STATUS[this.statusGroup(p)][0]].join(' '));
    },

    blockedText: function (p) {
      const reason = String(p.blocked_reason || '').replace(/^\[[A-Z0-9_]+\]\s*/, '');
      if (p.blocked_text || reason) return p.blocked_text || reason;
      return /Lỗi/.test(p.current_task_name || '') ? p.current_task_name : 'Chưa rõ lý do. Hãy xem màn hình máy.';
    },

    isUserOnCards: function () { return Date.now() - this._touchedAt < 30000; },

    // Phones first, by number. In the short layouts the ones that need the user come first.
    sortedForCards: function (rows, layout = this.wall.layout) {
      const byName = new Intl.Collator('vi', { numeric: true, sensitivity: 'base' }).compare;
      const rank = (p) => (layout !== 'goc' && this.statusGroup(p) === 'blocked' ? 0 : 1);
      const sorted = [...rows].sort((a, b) => rank(a) - rank(b) || this.isLd(a) - this.isLd(b)
        || byName(this.shortName(a), this.shortName(b)));
      if (this.isUserOnCards()) {       // do not move a card away from under the pointer
        const before = new Map(this._cardOrder.map((x, i) => [x, i]));
        const place = (p) => before.get(idOf(p)) ?? Infinity;
        sorted.sort((a, b) => (place(a) === place(b) ? 0 : place(a) - place(b)));
      }
      this._cardOrder = sorted.map(idOf);
      return sorted;
    },

    // ---- Accounts ------------------------------------------------------------------------------
    // Choosing an account shows its numbers and is what "Chạy ngay" starts; it does not log the phone in.
    _viewKey: function (p) { return this.statusGroup(p) === 'running' ? `running:${this.runningId(p)}` : 'rest'; },

    currentAccount: function (p) {
      const accounts = p.accounts || [];
      const id = idOf(p);
      const viewed = this.viewedAccounts[id];
      const group = this.statusGroup(p);
      const wanted = [viewed?.key === this._viewKey(p) && viewed.id,
        group !== 'running' && this.selectedDashboardAccounts[id],
        group === 'waiting' && p.next_account_id, p.account?.id, p.active_account_id];
      for (const x of wanted) {
        const found = x && accounts.find(a => idOf(a) === String(x));
        if (found) return found;
      }
      return accounts[0] || null;
    },

    pickAccount: function (profileId, accountId) {
      const p = this.rowOf(profileId);
      if (!p) return;
      this.viewedAccounts[profileId] = { id: accountId, key: this._viewKey(p) };
      if (this.statusGroup(p) !== 'running') this.onDashboardAccountSelect(profileId, accountId);
      this.renderV6Lanes();
    },

    rowOf: function (profileId) { return (this.dashboardData?.rows || []).find(r => idOf(r) === String(profileId)); },

    accountNote: function (p, a) {
      const id = idOf(a);
      const group = this.statusGroup(p);
      if (group === 'running' && id === this.runningId(p)) return 'Đang chạy';
      if (a.is_active === false) return 'Đang tắt';
      if (a.aside) return `Đang lỗi · thử lại ${hhmm(a.aside.at * 1000)}`;
      const next = a.next_run_at ? a.next_run_at * 1000 : 0;
      const first = id === String(p.next_account_id) && ['running', 'waiting'].includes(group);
      const when = next > Date.now() ? `${first ? 'Tiếp theo' : 'Lượt'} ${hhmm(next)}`
        : next ? (first || !a.turn ? 'Tiếp theo' : `Chờ lượt thứ ${a.turn}`) : '';
      if (group !== 'running' && id === String(p.last_known_account_id)) return when ? `Đang mở trong game · ${when}` : 'Đang mở trong game';
      const held = a.waits || [];
      return when || (held.length && held.length === this.scriptsOf(a).length ? held[0].reason : 'Chưa có lịch');
    },

    // The other scripts of the city wait for its level, and what its last turn left out: only when there is something to say.
    heldHtml: function (a) {
      const list = (items) => e(items.map(([what, why]) => `${what}: ${why}`).join(' · '));
      const waits = (a?.waits || []).map(w => [w.script, w.reason]);
      const left = (a?.skipped || []).map(x => [this.getTaskDisplayName(x.task_key) || x.name, x.reason]);
      return (waits.length ? `<div class="wmut wcut" data-tip="${list(waits)}">${list(waits)}</div>` : '')
        + (left.length ? `<div class="wmut wcut" data-tip="${list(left)}">${left.length > 1 ? `Bỏ qua ${left.length} việc: ` : 'Bỏ qua '}${list(left)}</div>` : '');
    },

    runningId: function (p) { return String(p.running_account_id || p.account?.id || p.active_account_id); },

    // Who runs now and who comes next, whatever account the user is looking at: [running, next, when]
    turnsOf: function (p) {
      const group = this.statusGroup(p);
      const nameOf = (id) => { const a = (p.accounts || []).find(x => idOf(x) === String(id)); return a ? accName(a) : ''; };
      const now = group === 'running' ? nameOf(this.runningId(p)) : '';
      const next = ['running', 'waiting'].includes(group) && p.next_account_id ? nameOf(p.next_account_id) : '';
      const at = p.next || (p.next_run_at ? p.next_run_at * 1000 : 0);
      return [now, next, next && (at > Date.now() ? `lúc ${hhmm(at)}` : now ? 'ngay sau lượt này' : 'đang đến lượt')];
    },

    // Leaves out what the card says already: the account in the picker, and its note in the wide layout.
    turnsHtml: function (p, noted = false) {
      const shown = this.currentAccount(p);
      if ((p.accounts || []).length < 2 || !shown) return '';
      let [now, next, when] = this.turnsOf(p);
      if (idOf(shown) === this.runningId(p)) now = '';
      if (noted && idOf(shown) === String(p.next_account_id)) next = '';
      const parts = [now && `<div class="wcut wnow">Đang chạy: <b>${e(now)}</b></div>`,
        next && `<div class="wmut wcut">Tiếp theo: <b>${e(next)}</b> ${when}</div>`];
      return parts.filter(Boolean).join('');
    },

    accountRow: function (p, a, chosen) {
      return `<button type="button" class="wpa ${chosen ? 'on' : ''}" data-act="account" data-id="${e(idOf(p))}" data-acc="${e(idOf(a))}">
        <span class="wlv">${level(a)}</span><b class="wgrow wcut">${e(accName(a))}</b><span class="wmut wcut">${e(this.accountNote(p, a))}</span></button>`;
    },

    // The accounts of a phone are behind one drop-down, in every layout.
    accountPick: function (p) {
      const all = p.accounts || [];
      const a = this.currentAccount(p);
      if (!a) return '<span class="wmut">Chưa có tài khoản</span>';
      const label = `${level(a) === '–' ? '' : `<span class="wlv">${level(a)}</span>`}<b class="wgrow wcut">${e(accName(a))}</b>`;
      if (all.length < 2) return `<span class="wpick">${label}</span>`;
      return `<button type="button" class="wpick" data-act="pick" data-id="${e(idOf(p))}" data-tip="${e(this.accountNote(p, a))}. Bấm để chọn tài khoản khác" aria-haspopup="listbox">${label}<span class="wof">${all.indexOf(a) + 1}/${all.length}</span>${ic('chev')}</button>`;
    },

    // ---- Small pieces --------------------------------------------------------------------------
    // Farms next to each other get different pictures; the bot's own picture of the farm replaces it.
    sceneOf: function (p, a) {
      const rows = this.dashboardData?.rows || [];
      const at = Math.max(0, rows.findIndex(r => idOf(r) === idOf(p)));
      const step = rows.length % SCENES || 5;
      return (at + Math.max(0, (p.accounts || []).findIndex(x => idOf(x) === idOf(a))) * step) % SCENES;
    },

    deviceHtml: function (p, width, forced) {
      const a = this.currentAccount(p);
      const id = `${e(a ? `${idOf(p)}/${idOf(a)}` : idOf(p))}" data-scene="${this.sceneOf(p, a)}`;
      const dead = !forced && ['offline', 'locked'].includes(this.statusGroup(p)) ? 'dead' : '';
      if (this.isLd(p)) return `<div class="wpc ${dead}" style="--w:${Math.round(width * 1.55)}px"><div class="mo"><div class="in"><i data-screen="${id}"></i><b data-screen="${id}"></b><u></u></div></div></div>`;
      const look = forced || this.lookOf(p);
      const [, ratio, corner, top, side, bottom, inner, hole, left] = PHONES[look.dv];
      return `<div class="wdv ${dead} ${left ? 'lf' : ''}" style="--w:${look.dv === 'tab' ? Math.round(width * 1.25) : width}px;--ar:${ratio};--r:${corner}em;--pt:${top}em;--px:${side}em;--pb:${bottom}em;--sr:${inner}em;--f:${COLOURS[look.co]}">`
        + `<div class="bz"><div class="sc" data-screen="${id}">${hole ? `<span class="ho" style="${HOLES[hole]}"></span>` : ''}</div></div></div>`;
    },

    paintScreens: function (box = document) {
      box.querySelectorAll('[data-screen]').forEach(node => {
        const url = this.screens[node.dataset.screen] || (node.dataset.scene && `images/scenes/${node.dataset.scene}.jpg`);
        if (url && node._url !== url) { node._url = url; node.style.backgroundImage = `url(${url})`; }
      });
    },

    loadScreens: function () {
      call('getScreenThumbs', this._screenNumber, (raw) => {
        const got = JSON.parse(raw);
        this._screenNumber = got.number;
        if (Object.keys(got.screens).length) { Object.assign(this.screens, got.screens); this.paintScreens(); }
      });
    },

    statusClock: function (p) {
      const group = this.statusGroup(p);
      if (group === 'waiting') {
        const value = this.getV6TimerData(p).value;
        if (value === '00:00:00') return 'đang đến lượt';
        return /^\d+:/.test(value) ? `dậy sau ${value}` : value.toLowerCase();
      }
      if (group === 'running') {
        return p.state === 'stopping' ? 'đang dừng' : '';
      }
      if (group === 'blocked') return this.isRowOnline(p) ? '' : 'mất kết nối';
      return group === 'idle' ? 'chờ kích hoạt' : '';
    },

    statusPill: function (p, withTime = true) {
      const group = this.statusGroup(p);
      return `<span class="wst s-${group}">${ic(STATUS[group][1])}<span class="wcut">${STATUS[group][0]}${withTime ? `<span data-card-clock="${e(idOf(p))}"></span>` : ''}</span></span>`;
    },

    // The big clock: [label, [hours, minutes, seconds] or nothing, line below]
    clockOf: function (p) {
      const group = this.statusGroup(p);
      const timer = this.getV6TimerData(p);
      const digits = /^(\d+):(\d\d):(\d\d)$/.exec(timer.value)?.slice(1);
      if (group === 'running' && digits) return ['Đã chạy được', digits, `Bắt đầu lúc ${hhmm(Date.now() - (digits[0] * 3600 + digits[1] * 60 + Number(digits[2])) * 1000)}`];
      if (group === 'running') return ['Lịch chạy', null, 'Đang dừng an toàn'];
      if (group === 'waiting' && timer.value === '00:00:00') return ['Lịch chạy', null, `${this.turnsOf(p)[1]} đang đến lượt`.trim()];
      if (group === 'waiting' && digits) {
        const a = (p.accounts || []).find(x => idOf(x) === String(p.next_account_id));
        const next = p.next || (p.next_run_at ? p.next_run_at * 1000 : 0);
        const when = next > Date.now() ? `lúc ${hhmm(next)}` : 'đang đến lượt';
        return ['Chạy tiếp sau', digits, `${a ? accName(a) + ' ' : ''}${when}`];
      }
      return ['Lịch chạy', null, { blocked: 'Đang chờ bạn xử lý', offline: 'Mất kết nối với máy', locked: 'Máy đang khóa', waiting: 'Chưa có lượt tiếp theo' }[group] || 'Bấm Chạy ngay để bắt đầu'];
    },
    clockHtml: function (p) {
      const part = (name) => `<span class="wdg"><b data-part></b><i>${name}</i></span>`;
      return `<div class="wclock" data-big-clock="${e(idOf(p))}"><h4 data-label></h4><div class="wdgs">${part('giờ')}<em>:</em>${part('phút')}<em>:</em>${part('giây')}</div><div class="wmut wcut" data-more></div></div>`;
    },

    // Same rules as the button of the older detailed row: [act, icon, label, short label, disabled]
    cardMainAction: function (p) {
      const group = this.statusGroup(p);
      if (Date.now() - (this._starting?.[idOf(p)] || 0) < 15000) return ['run', 'play', 'Đang gửi lệnh tới máy', 'Đang mở…', true];
      if (group === 'blocked') return ['unlock', 'refresh', 'Đã xử lý xong, mở lại máy này', 'Mở lại', false];
      if (group === 'locked') return ['run', 'play', 'Máy đang khóa. Mở khóa rồi mới chạy được', 'Chạy ngay', true];
      if (String(p.state).toLowerCase() === 'stopping') return ['stop', 'stop', 'Đang dừng...', 'Đang dừng', true];
      if (group === 'running' || (p.armed && group === 'waiting')) return ['stop', 'stop', 'Dừng máy này', 'Dừng', false];
      const off = (why) => ['run', 'play', why, 'Chạy ngay', true];
      if (group === 'offline') return off('Thiết bị đang offline');
      if (!(p.queue_count ?? (p.accounts || []).length)) return off('Chưa cấu hình tài khoản Farm');
      if (this.currentAccount(p)?.is_active === false) return off('Thành phố đang chọn đang tắt');
      const script = real(p.current_script_name || p.script);
      if (!(p.has_script !== undefined ? p.has_script : script)) return off('Chưa gán kịch bản thực thi');
      return ['run', 'play', 'Chạy ngay', 'Chạy ngay', false];
    },

    iconButton: function (act, icon, tip, p, disabled = false, tone = '') {
      return `<button type="button" class="wib ${tone}" data-act="${act}" data-id="${e(idOf(p))}" data-tip="${e(tip)}" aria-label="${e(tip)}: ${e(this.shortName(p))}" ${disabled ? 'disabled' : ''}>${ic(icon)}</button>`;
    },
    viewButton: function (p) { const on = this.isRowOnline(p); return this.iconButton('view', 'phone', on ? 'Xem màn hình' : 'Thiết bị đang offline', p, !on); },
    mainIcon: function (p) { const [act, icon, tip, , off] = this.cardMainAction(p); return this.iconButton(act, icon, tip, p, off, 'a-' + act); },
    mainButton: function (p) {
      const [act, icon, tip, label, off] = this.cardMainAction(p);
      const tone = { run: 'btn-primary', stop: 'btn-danger', unlock: 'btn-secondary' }[act];
      return `<button type="button" class="btn ${tone}" data-act="${act}" data-id="${e(idOf(p))}" data-tip="${e(tip)}" ${off ? 'disabled' : ''}>${ic(icon)}${label}</button>`;
    },

    // Why this city cannot be started now; empty when it can.
    cannotRun: function (p, a) {
      const group = this.statusGroup(p);
      const busy = { locked: 'Máy đang khóa', blocked: 'Máy đang cần xử lý', offline: 'Thiết bị đang offline' }[group];
      if (busy) return busy;
      if (String(p.state).toLowerCase() === 'stopping') return 'Máy đang dừng';
      if (group === 'running' && idOf(a) === this.runningId(p)) return 'Đang chạy';
      if (a.is_active === false) return 'Tài khoản đang tắt';
      return a.has_script === false ? 'Chưa gán kịch bản' : '';
    },

    // A card has one button, "Chạy ngay" or "Dừng". A phone waiting for its turn has "Dừng"; starting the chosen
    // city without waiting is in its menu: [label, why not]
    startNow: function (p) {
      const a = this.currentAccount(p);
      if (!a || this.statusGroup(p) !== 'waiting' || this.cardMainAction(p)[0] !== 'stop') return null;
      return [`Chạy ${accName(a)} ngay, không chờ đến lượt`, this.cannotRun(p, a)];
    },

    // Where the city is: a button to type it in.
    coordsHtml: function (p, a) {
      if (!a) return '';
      const at = coordsOf(a);
      const tip = !at ? 'Bot tự đọc khi ra bản đồ. Bấm để nhập tay' : a.coords_at ? `Bot đọc trong game ${readAt(a.coords_at)}. Bấm để sửa`
        : a.coord_seen_at ? `Tọa độ lấy từ bản đồ đã quét ${readAt(a.coord_seen_at)}. Bấm để sửa` : 'Tọa độ nhập tay. Bấm để sửa';
      return `<button type="button" class="wxy ${at ? '' : 'none'}" data-act="coords" data-id="${e(idOf(p))}" data-acc="${e(idOf(a))}" data-tip="${e(tip)}">${ic('pin')}${at || 'Chưa có tọa độ'}</button>`;
    },

    // Alliance read on the player page: null = not read yet, '' = in no alliance.
    // In no alliance: a button to join one, which then tells how far the bot is.
    allianceHtml: function (a, none = '', p = null) {
      if (!a) return none;
      const read = a.alliance_at ? ` · đọc ${readAt(a.alliance_at)}` : '';
      if (a.alliance) return `<span class="wally" data-tip="${e(`Liên minh ${a.alliance}${read}`)}">${e(a.alliance)}</span>`;
      const join = this.joinState(a);
      if (join?.joined) return `<span class="wally none" data-tip="${e(join.tip)}">${e(join.text)}</span>`;
      if (!join && a.alliance == null) return none;
      if (!p) return '<span class="wally none">Không liên minh</span>';
      const { text, tip, kind } = join || { text: 'Gia nhập', tip: `Chưa vào liên minh${read}. Bấm để cho bot gia nhập`, kind: '' };
      return `<button type="button" class="wally wjoin ${kind}" data-act="join" data-id="${e(idOf(p))}" data-acc="${e(idOf(a))}" data-tip="${e(tip)}">${e(text)}</button>`;
    },
    JOIN_LEVEL: 8,                     // ProfileService.ALLIANCE_JOIN_LEVEL
    joinState: function (a) {
      const join = a?.alliance_join;
      if (!join) return null;
      const where = join.tag || 'nhanh';
      const note = join.message ? ` ${join.message}.` : '';
      if (join.state === 'JOINED') return { joined: true, text: 'Đã vào', tip: 'Đã vào liên minh. Bot đọc tên ở lượt đăng nhập sau' };
      if (join.state === 'REQUESTED') return { text: `Chờ duyệt ${join.tag}`, tip: `Đã đăng ký vào ${join.tag}, chờ liên minh duyệt. Bấm để đổi`, kind: 'wait' };
      if (join.state === 'NOT_FOUND') return { text: `Không có ${join.tag}`, tip: `Không tìm thấy liên minh ${join.tag}. Bấm để nhập tên khác`, kind: 'bad' };
      if (join.state === 'FAILED') return { text: 'Chưa vào được', tip: `${note.trim()} Bot đã thử ${join.tries} lần. Bấm để đặt lại`, kind: 'bad' };
      if (!(Number(a.city_level) >= this.JOIN_LEVEL)) return { text: `Chờ cấp ${this.JOIN_LEVEL}: ${where}`, tip: `Bot gia nhập ở lượt đăng nhập đầu tiên sau khi thành phố đạt cấp ${this.JOIN_LEVEL}. Bấm để đổi hoặc hủy`, kind: 'wait' };
      return { text: `Sẽ vào ${where}`, tip: `Bot gia nhập ở lượt đăng nhập kế tiếp.${note} Bấm để đổi hoặc hủy`, kind: 'wait' };
    },
    placeHtml: function (p, a) { return a ? `<div class="wrow wplace">${this.allianceHtml(a, '', p)}${this.coordsHtml(p, a)}</div>` : ''; },

    // What the phone does: [title, detail, is an error]
    jobText: function (p) {
      const group = this.statusGroup(p);
      const task = (raw) => { const x = real(raw); return x ? (this.getTaskDisplayName(x) || x) : ''; };
      if (group === 'blocked') return [this.blockedText(p), '', true];
      if (group === 'running') return [real(p.current_script_name || p.script) || 'Đang chạy', task(p.current_task_name || p.task) || 'Đang chuyển tác vụ', false];
      if (group === 'waiting') {
        const next = task(p.next_task_name || p.task);
        return [real(p.next_script_name) || real(p.script) || 'Đang chờ', next ? `Tiếp theo: ${next}` : '', false];
      }
      const a = this.currentAccount(p);
      return [real(a?.script) || real(p.script) || 'Chưa gán kịch bản', group === 'offline' ? 'Mất kết nối với máy' : task(a?.task || p.task), false];
    },

    // One line of the small cards: the task first while the phone runs.
    shortJob: function (p) {
      const [title, detail] = this.jobText(p);
      return this.statusGroup(p) === 'running' ? `<b>${e(detail)}</b> · ${e(title)}` : e(title);
    },

    resourceHtml: function (a, cls = 'wr1') {
      const snapshot = snapshotOf(a);
      return RESOURCES.map(([key, name]) => {
        const closed = snapshot.field_status?.[key] === 'NOT_UNLOCKED';
        return `<div class="${cls}" data-tip="${name}${closed ? ' (chưa mở khóa)' : ''}"><span class="wri"><img src="images/res_${key}.png" alt="${name}"></span><b>${e(this.resourceFieldText(snapshot, key))}</b></div>`;
      }).join('');
    },

    // Four small numbers; dimmed when they are old, the time is in the tooltip.
    resourceStrip: function (p) {
      const a = this.currentAccount(p);
      if (!a) return '<div class="wrs"></div>';
      const [note, , old] = this.resourceNote(p, a);
      return `<div class="wrs ${old ? 'old' : ''}" data-act="resource-detail" data-id="${e(idOf(p))}" data-tip="${e(`Tài nguyên ${accName(a)} · ${note}`)}">${this.resourceHtml(a, 'wr3').replace(/ data-tip="[^"]*"/g, '')}</div>`;
    },

    // [text, is being read, is old]
    resourceNote: function (p, a) {
      const key = `${idOf(p)}:${idOf(a)}`;
      const at = scannedAt(a);
      if (this._resourceQueued?.has(key) && at && at !== this._resourceQueuedAt?.get(key)) {
        this._resourceQueued.delete(key);
        this._resourceQueuedAt.delete(key);
      }
      const busy = Boolean(this._resourceRefreshing?.has(key));
      if (busy) return ['Đang đọc tài nguyên…', true, false];
      if (this._resourceQueued?.has(key)) return ['Đã xếp hàng đọc tài nguyên', false, false];
      if (isStale(a)) return [`Dữ liệu cũ · ${agoText(ageMs(at))}`, false, true];
      return [at && readAt(at) ? `Đọc ${readAt(at)}` : 'Chưa đọc tài nguyên', false, false];
    },
    noteHtml: function (p, a) {
      const [text, , old] = this.resourceNote(p, a);
      return old ? `<span class="wold" data-tip="Tài nguyên đọc ${e(readAt(scannedAt(a)))}. Bấm nút làm mới để đọc lại">${ic('alert')}${e(text)}</span>` : `<span class="wmut">${e(text)}</span>`;
    },

    // ---- Dashboard cards -----------------------------------------------------------------------
    laneHtml: function (p) {
      const a = this.currentAccount(p);
      const id = e(idOf(p));
      const [title, detail, bad] = this.jobText(p);
      const step = /\d+\s*\/\s*\d+/.exec(String(p.step || ''));
      const online = this.isRowOnline(p);
      const count = (p.accounts || []).length;
      return `<article class="wc wlane s-${this.statusGroup(p)}" data-profile="${id}">${this.deviceHtml(p, 74)}<div class="wb">
        <div class="wrow wlh"><span class="wnm" title="${e(p.profile_name || '')}">${e(this.shortName(p))}</span><span class="wmut">${e(this.modelName(p))}</span>${this.statusPill(p, false)}
          <span class="wrow wend">${this.mainButton(p)}<button type="button" class="btn btn-secondary" data-act="view" data-id="${id}" ${online ? '' : 'disabled'}>${ic('phone')}Xem màn hình</button>${this.iconButton('more', 'dots', 'Thêm thao tác', p, false, 'q')}</span></div>
        <div class="wcells">
          <section><h4>Tài khoản</h4>${this.accountPick(p)}<div class="wmut wcut">${a ? e(this.accountNote(p, a)) : ''}${count > 1 ? ` · ${count} tài khoản` : ''}</div>${a?.stage ? `<div class="wmut wcut" data-tip="${e(a.stage)}">${e(a.stage)}</div>` : ''}${this.turnsHtml(p, true)}${this.placeHtml(p, a)}</section>
          <section><h4>${bad ? 'Lý do dừng' : 'Kịch bản và tác vụ'}</h4>${bad ? `<div class="wwhy werr" data-tip="${e(title)}">${e(title)}</div><button type="button" class="wtxt" data-act="journal-of" data-id="${id}">${ic('image')}Xem nhật ký và ảnh lỗi</button>`
            : `<b class="wjob wcut" title="${e(title)}">${e(title)}</b><div class="wsub wcut" title="${e(detail)}">${e(detail)}</div>${this.statusGroup(p) === 'running' && step ? `<div class="wmut">Bước ${e(step[0])}</div>` : ''}${this.heldHtml(a)}`}</section>
          <section class="wsk">${this.clockHtml(p)}</section>
          <section><h4 class="wrow">Tài nguyên<span class="wrow wend wtight">${a ? this.noteHtml(p, a) + this.iconButton('resources', 'refresh', 'Đọc lại tài nguyên', p, this.resourceNote(p, a)[1] || !online, 'q') : ''}</span></h4>
            ${a ? `<div class="wrl" data-act="resource-detail" data-id="${id}">${this.resourceHtml(a, 'wr2')}</div>` : ''}</section></div></div></article>`;
    },

    getCompactCardHtml: function (p) {
      const [title, detail, bad] = this.jobText(p);
      const open = this.openDetailId === idOf(p);
      return `<article class="wc wmini s-${this.statusGroup(p)} ${open ? 'open' : ''}" data-card="${e(idOf(p))}" tabindex="0" aria-expanded="${open}">${this.deviceHtml(p, this.isLd(p) ? 40 : 54)}<div class="wb">
        <div class="wrow"><span class="wnm wcut" title="${e(p.profile_name || '')}">${e(this.shortName(p))}</span><span class="wrow wend wtight">${this.mainIcon(p)}${this.viewButton(p)}</span></div>
        <div class="wrow">${this.statusPill(p)}</div>${this.accountPick(p)}${this.turnsHtml(p)}${this.placeHtml(p, this.currentAccount(p))}
        <div class="wcut wsub ${bad ? 'werr' : ''}" data-tip="${e([title, detail].filter(Boolean).join(' · '))}">${this.shortJob(p)}</div></div>
        ${this.resourceStrip(p)}</article>`;
    },

    lineHtml: function (p) {
      const [title, detail, bad] = this.jobText(p);
      const open = this.openDetailId === idOf(p);
      return `<article class="wc wline s-${this.statusGroup(p)} ${open ? 'open' : ''}" data-card="${e(idOf(p))}" tabindex="0" aria-expanded="${open}">${this.isLd(p) ? ic('pc') : this.deviceHtml(p, 18)}
        <b class="wcut" title="${e(p.profile_name || '')}">${e(this.shortName(p))}</b>${this.accountPick(p)}${this.coordsHtml(p, this.currentAccount(p)) || '<span></span>'}<span class="wrow">${this.statusPill(p)}</span>
        <span class="wcut ${bad ? 'werr' : ''}" data-tip="${e([title, detail].filter(Boolean).join(' · '))}">${this.shortJob(p)}</span>${this.resourceStrip(p)}
        <span class="wrow wtight">${this.mainIcon(p)}${this.viewButton(p)}</span></article>`;
    },

    // Replace only what changed, so focus, tooltips and scroll survive the refreshes.
    syncNodes: function (box, wanted) {
      const have = new Map([...box.children].filter(n => n._key).map(n => [n._key, n]));
      const focusable = (n) => [n, ...n.querySelectorAll('button, input, [tabindex]')];
      const focused = box.contains(document.activeElement) && document.activeElement !== box ? document.activeElement : null;
      const focusKey = focused && [...have.keys()].find(k => have.get(k).contains(focused));
      const focusIndex = focusKey ? focusable(have.get(focusKey)).indexOf(focused) : -1;
      const nodes = wanted.map(([key, html]) => {
        const old = have.get(key);
        if (old && old._html === html) return old;
        const holder = document.createElement('template');
        holder.innerHTML = html.trim();
        const node = holder.content.firstElementChild;
        node._key = key;
        node._html = html;
        if (old) old.replaceWith(node);
        return node;
      });
      const keep = new Set(nodes);
      [...box.childNodes].forEach(n => { if (!keep.has(n)) n.remove(); });
      nodes.forEach((n, i) => { if (box.childNodes[i] !== n) box.insertBefore(n, box.childNodes[i] || null); });
      if (focused && document.activeElement !== focused) {
        const root = nodes.find(n => n._key === focusKey);
        if (root) focusable(root)[focusIndex]?.focus({ preventScroll: true });
      }
      this.paintScreens(box);
      this.updateClocks(box);
    },

    updateClocks: function (box = document) {
      const rows = new Map((this.dashboardData?.rows || []).map(p => [idOf(p), p]));
      box.querySelectorAll('[data-card-clock]').forEach(node => {
        const p = rows.get(node.dataset.cardClock);
        const text = p ? this.statusClock(p) : '';
        const wanted = text ? ` · ${text}` : '';
        if (node.textContent !== wanted) node.textContent = wanted;
      });
      const put = (node, text) => { if (node && node.textContent !== text) node.textContent = text; };
      box.querySelectorAll('[data-big-clock]').forEach(node => {
        const p = rows.get(node.dataset.bigClock);
        if (!p) return;
        const [label, digits, more] = this.clockOf(p);
        put(node.querySelector('[data-label]'), label);
        put(node.querySelector('[data-more]'), more);
        node.querySelectorAll('[data-part]').forEach((part, i) => put(part, digits ? digits[i] : '––'));
        node.classList.toggle('none', !digits);
      });
    },

    renderV6Lanes: function () {
      const box = $('lanes');
      if (!box) return;
      const layout = this.wall.layout;
      box.className = 'wlist ' + layout;
      const f = this.dashboardFilters || {};
      const seen = new Set();
      const all = (this.dashboardData?.rows || []).filter(p => !seen.has(idOf(p)) && seen.add(idOf(p)));
      const search = this.foldText(f.searchText).trim();
      const matching = all.filter(p => (!f.deviceType || f.deviceType === 'ALL' || this.isLd(p) === (f.deviceType === 'LDPLAYER'))
        && (f.connection !== 'ONLINE' || this.isRowOnline(p)) && (f.connection !== 'OFFLINE' || !this.isRowOnline(p))
        && (!search || this.rowSearchText(p).includes(search)));
      this.renderStatusChips(matching, f.botStatus);
      const wantedState = String(f.botStatus || 'ALL').toLowerCase();
      const shown = matching.filter(p => wantedState === 'all' || (wantedState === 'error' ? this.hasError(p) : this.statusGroup(p) === wantedState));
      const count = $('filterCount');
      if (count) { count.textContent = `${shown.length} / ${all.length} máy`; count.hidden = shown.length === all.length; }
      if (!shown.length) {
        box.innerHTML = `<div class="wc wempty">${all.length ? 'Không có máy nào khớp với bộ lọc.' : 'Chưa có Profile điều khiển nào. Nhấn Quét thiết bị mới để bắt đầu.'}</div>`;
      } else {
        const wanted = [];
        this.sortedForCards(shown).forEach(p => {
          const id = idOf(p);
          if (layout === 'goc') { wanted.push(['lane:' + id, this.laneHtml(p)]); return; }
          wanted.push([`${layout}:${id}`, layout === 'gon' ? this.getCompactCardHtml(p) : this.lineHtml(p)]);
          if (this.openDetailId === id) wanted.push(['lane:' + id, this.laneHtml(p)]);
        });
        this.syncNodes(box, wanted);
      }
      this.renderWall();
    },

    // "Lỗi" of the statistics: what the user has to look at.
    hasError: function (p) { return ['blocked', 'offline'].includes(this.statusGroup(p)); },

    renderStatusChips: function (rows, chosen) {
      const box = $('status-chips');
      if (!box) return;
      const count = {};
      rows.forEach(p => { const g = this.statusGroup(p); count[g] = (count[g] || 0) + 1; });
      const html = Object.entries(STATUS).filter(([key]) => key !== 'locked' || count.locked || chosen === 'locked').map(([key, [label, icon, tone]]) =>
        `<button type="button" class="wchip" style="--c:var(--w-${tone})" aria-pressed="${chosen === key}" data-act="chip" data-status="${key}" data-tip="Chỉ xem máy: ${label}" aria-label="${label}: ${count[key] || 0}">${ic(icon)}${count[key] || 0}</button>`).join('');
      if (box._html !== html) { box._html = html; box.innerHTML = html; }
    },

    setStatusChip: function (status) {
      const again = this.dashboardFilters.botStatus === status;
      this._activeStatFilter = 'ALL';
      ['card-online-devices', 'card-running-devices', 'card-attention-devices'].forEach(id => $(id)?.classList.remove('active-stat-filter'));
      if ($('dash-filter-connection')) $('dash-filter-connection').value = 'ALL';
      if ($('dash-filter-bot-status')) $('dash-filter-bot-status').value = again ? 'ALL' : status;
      this._touchedAt = 0;
      this.applyDashboardFilters();
    },

    toggleDetail: function (profileId) {
      this.openDetailId = this.openDetailId === profileId ? null : profileId;
      this.renderV6Lanes();
      const lane = this.openDetailId && [...document.querySelectorAll('#lanes > .wlane')].find(x => x.dataset.profile === profileId);
      if (lane) lane.scrollIntoView({ block: 'nearest' });
    },

    // ---- Wall of phones ------------------------------------------------------------------------
    // Profile record + its dashboard row: the wall shows what both know.
    _wallRows: function () {
      const rows = new Map((this.dashboardData?.rows || []).map(r => [idOf(r), r]));
      return (this.profiles || []).map(p => {
        const row = rows.get(p.id);
        return row ? { ...row, enabled: p.enabled, name: p.name, profile_name: p.name, is_orphan: p.is_orphan }
          : { ...p, profile_name: p.name, online: p.is_connected, is_blocked: p.status === 'BLOCKED', state: String(p.status || 'idle').toLowerCase().replace('ready', 'idle') };
      });
    },

    renderProfilesList: function () { this.renderWall(); },

    // The few phones, one below the other. The work happens in the account table next to it.
    renderWall: function () {
      const box = $('profiles-master-list');
      if (!box || !box.clientWidth) return;            // hidden: drawn when its tab opens
      const search = this.foldText($('wall-search')?.value).trim();
      const hold = this._cardOrder;
      const rows = this.sortedForCards(this._wallRows().filter(p => !search || this.rowSearchText(p).includes(search)), 'goc');
      this._cardOrder = hold;
      const clones = Object.values(this.activeCloningTasks || {});
      const cloned = new Set(clones.map(t => t.sourceProfileId));
      if (!rows.length && !clones.length) {
        box.innerHTML = `<div class="wempty" id="profiles-master-empty">${search ? 'Không tìm thấy máy nào.' : "Chưa có Profile điều khiển nào. Bấm 'Quét thiết bị mới' để thêm."}</div>`;
        this.renderDetailLive();
        return;
      }
      const wanted = rows.map(p => ['p:' + idOf(p), this.phoneRowHtml(p, cloned.has(p.id))]);
      clones.forEach(t => wanted.push(['clone:' + t.newName, `<div class="wpi wclone"><div class="wgrow"><b class="wcut">${e(t.newName)}</b><div class="wbar2"><i style="width:${Number(t.percent) || 0}%"></i></div><span class="wmut">${e(t.statusText || 'Đang sao chép máy ảo...')} ${Number(t.percent) || 0}%</span></div></div>`]));
      this.syncNodes(box, wanted);
      this.renderDetailLive();
    },

    // Two lines below the name: address and port, proxy.
    networkHtml: function (p) {
      if (this.isLd(p)) return '';
      const net = this.networkOf(p);
      const wait = net.reading ? 'đang đọc…' : 'chưa rõ';
      const port = net.port ? `:${net.port}` : net.link === 'usb' ? ' · cáp USB' : '';
      return `<div class="wnet" data-tip="Địa chỉ IP và cổng ADB của máy"><span>IP</span><b class="wcut">${e(net.ip ? net.ip + port : wait)}</b></div>
          <div class="wnet" data-tip="Địa chỉ IP và cổng proxy của máy"><span>Proxy</span><b class="wcut">${e(net.proxy || (net.proxy === '' ? 'không dùng' : wait))}</b></div>`;
    },

    phoneRowHtml: function (p, isCloned = false) {
      const allowed = p.enabled !== false;
      const tip = allowed ? 'Đang mở: bot được chạy máy này. Bấm để khóa' : 'Đang khóa: bot bỏ qua máy này. Bấm để mở';
      const online = this.isRowOnline(p);
      const state = p.is_orphan ? 'Máy ảo đã bị xóa' : isCloned ? 'Đang được sao chép' : `${online ? 'Đang kết nối' : 'Mất kết nối'} · ${e(this.modelName(p).replace('Galaxy ', ''))}`;
      const chosen = idOf(p) === this.selectedProfileId;
      return `<article class="wpi ${allowed ? '' : 's-locked'} ${chosen ? 'on' : ''}" data-act="profile" data-id="${e(idOf(p))}" tabindex="0" aria-current="${chosen}">${this.deviceHtml(p, this.isLd(p) ? 22 : 36)}
        <div class="wgrow"><div class="wrow wtight"><b class="wnm wcut" title="${e(p.profile_name || '')}">${e(this.shortName(p))}</b><span class="wcount" data-tip="Số tài khoản Farm">${(p.accounts || []).length} acc</span></div>
          <div class="wcut wdots ${p.is_orphan ? 'werr' : ''}" style="--c:var(--w-${online ? 'ok' : 'off'})"><i class="wdot"></i>${state}</div>${this.networkHtml(p)}</div>
        <button type="button" class="wlock" data-act="lock" data-id="${e(idOf(p))}" aria-pressed="${allowed}" data-tip="${tip}" aria-label="${tip}">${ic(allowed ? 'unlock' : 'lock')}</button></article>`;
    },

    // ---- The chosen phone ----------------------------------------------------------------------
    renderDetailLive: function () {
      const p = this._wallRows().find(x => idOf(x) === this.selectedProfileId);
      const put = (id, html) => { const n = $(id); if (n && n._html !== html) { n._html = html; n.innerHTML = html; } };
      const show = (id, on) => { if ($(id)) $(id).hidden = !on; };
      put('detail-device', p ? this.deviceHtml(p, this.isLd(p) ? 44 : 46) : '');
      const online = p && this.isRowOnline(p);
      put('detail-profile-badge', p ? `<span class="wst ${online ? 's-idle' : ''}">${ic(online ? 'wifi' : 'wifioff')}${online ? 'Đang kết nối' : 'Mất kết nối'}</span>${p.enabled === false ? `<span class="wst">${ic('lock')}Đang khóa</span>` : ''}` : '');
      if ($('detail-profile-badge')) $('detail-profile-badge').className = 'wrow wtight';     // app.js styles it as its older badge
      const model = p ? `${this.modelName(p)} · ${(p.accounts || []).length} tài khoản Farm` : 'Quét thiết bị để tạo hồ sơ.';
      if ($('detail-profile-model')) $('detail-profile-model').textContent = model;
      const known = this.selectedProfile || {};
      const facts = [['Loại thiết bị', this.isLd(p || {}) ? 'Máy ảo LDPlayer' : 'Điện thoại'], ['Dòng máy', p && this.modelName(p)],
        ['Độ phân giải chuẩn', known.resolution], ['Mật độ điểm ảnh', known.dpi && `${known.dpi} DPI`]];
      put('detail-facts', p ? facts.map(([k, v]) => `<div><span class="wmut">${k}</span><b class="wcut">${e(v || '—')}</b></div>`).join('') : '');
      show('btn-device-look', p && !this.isLd(p));
      show('btn-clone-ld', p && this.isLd(p));
      show('btn-rename-profile', p);
      ['btn-tech-info', 'btn-delete-profile', 'btn-detail-more'].forEach(id => { if ($(id)) $(id).disabled = !p; });
      this.renderAccounts(p);
      const head = $('detail-device')?.closest('.wph');
      if (head) { this.paintScreens(head); this.updateClocks(head); }
    },

    // IP, port and proxy of the phone, read by Python in the background: ask again soon while it reads.
    networkOf: function (p) {
      const id = idOf(p);
      const known = this._networks[id] = this._networks[id] || { at: 0, data: { reading: true } };
      const bridge = this.bridges.profile_bridge;
      if (Date.now() - known.at > (known.data.reading ? 1200 : 30000) && bridge && typeof bridge.getPhoneNetwork === 'function') {
        known.at = Date.now();
        bridge.getPhoneNetwork(id, (raw) => {
          const before = JSON.stringify(known.data);
          known.data = JSON.parse(raw);
          clearTimeout(this._networkTimer);           // several phones answer together: draw the list once
          if (JSON.stringify(known.data) !== before || known.data.reading) this._networkTimer = setTimeout(() => this.renderWall(), known.data.reading ? 1300 : 60);
        });
      }
      return known.data;
    },

    renderProfileDetail: function (p) {
      this.selectedProfile = p;
      const name = $('detail-profile-name');
      if (name && !name.querySelector('input')) {
        name.textContent = this.shortName(p);
        name.ondblclick = () => this.renameCurrentProfile();
      }
      this.renderProfileDefaultScripts(p.profile_scripts || []);
      this.updateUIStateMatrix();
      this.renderDetailLive();
    },

    renderProfileEmptyDetail: function () {
      this.selectedProfile = null;
      if ($('detail-profile-name')) $('detail-profile-name').textContent = 'Chưa chọn máy';
      this.renderProfileDefaultScripts([]);
      this.updateUIStateMatrix();
      this.renderDetailLive();
    },

    renameCurrentProfile: function () {
      const name = $('detail-profile-name');
      if (this.selectedProfileId && name) this.startInlineRenameProfile(this.selectedProfileId, name);
      name?.querySelector('input')?.focus();
    },

    // ---- Table of the farm accounts of the chosen phone --------------------------------------------
    accountFilter: 'all',
    pickedAccounts: new Set(),
    _pickedFor: null,

    // Profile record (login, creation) + dashboard row (level, scripts).
    accountsOf: function (p) {
      const known = new Map((this.selectedProfile?.id === idOf(p) ? this.selectedProfile.accounts || [] : []).map(a => [idOf(a), a]));
      return (p?.accounts || []).map(a => ({ ...known.get(idOf(a)), ...a }));
    },

    scriptsOf: (a) => a.script_names || (real(a.script) ? [a.script] : []),

    ACCOUNT_FILTERS: [['all', 'Tất cả', () => true], ['on', 'Bật', a => a.is_active !== false], ['off', 'Tắt', a => a.is_active === false],
      ['noscript', 'Thiếu kịch bản', a => !app.scriptsOf(a).length]],

    accountRowHtml: function (p, a) {
      const id = e(idOf(a));
      const scripts = this.scriptsOf(a);
      const reason = Object.fromEntries((a.waits || []).map(w => [w.script, w.reason]));
      const about = [a.stage, scripts.map(s => (reason[s] ? `${s} (${reason[s]})` : s)).join(', ')].filter(Boolean).join('. ');
      const on = a.is_active !== false;
      const picked = this.pickedAccounts.has(idOf(a));
      const login = a.creation_state === 'PENDING' ? ['Chưa tạo trong game', 'warn'] : a.creation_state === 'OPENING' ? ['Đang mở đầu', 'warn']
        : a.credentialConfigured === false ? ['Thiếu mật khẩu', 'bad'] : ['Đã lưu', 'ok'];
      const button = (act, icon, label) => `<button type="button" class="btn btn-secondary btn-sm" data-act="${act}" data-acc="${id}" aria-label="${label} ${e(accName(a))}">${ic(icon)}<span>${label}</span></button>`;
      return `<tr class="${on ? '' : 'off'} ${picked ? 'picked' : ''}" data-acc-row="${id}">
        <td class="c-ck"><input type="checkbox" data-act="acc-pick" data-acc="${id}" aria-label="Chọn ${e(accName(a))}" ${picked ? 'checked' : ''}></td>
        <td class="c-nm"><div class="wrow wtight"><span class="wlv" data-tip="Cấp thành phố">${level(a)}</span><b class="wcut">${e(accName(a))}</b></div></td>
        <td class="c-us wcut" title="${e(a.username || '')}">${e(a.username || '—')}</td>
        <td class="c-lg"><span class="wtag" style="--c:var(--w-${login[1]});--cb:var(--w-${login[1]}bg)">${ic(login[1] === 'ok' ? 'check' : 'alert')}${login[0]}</span></td>
        <td class="c-sc wcut ${scripts.length ? '' : 'wwarn'}" data-tip="${e(about || 'Bấm Tùy biến để gán kịch bản')}">${e(scripts[0] || 'Chưa gán')}${scripts.length > 1 ? ` <i>+${scripts.length - 1}</i>` : ''}</td>
        <td class="c-on"><button type="button" class="wsw" role="switch" aria-checked="${on}" data-act="acc-switch" data-acc="${id}" data-tip="${on ? 'Đang bật. Bấm để tắt, bot bỏ qua thành phố này' : 'Đang tắt. Bấm để bật'}" aria-label="Cho phép chạy ${e(accName(a))}"></button></td>
        <td class="c-ac"><div class="wrow wtight">${button('acc-edit', 'edit', 'Chỉnh sửa')}${button('acc-script', 'sliders', 'Tùy biến')}<button type="button" class="wib q werr" data-act="acc-delete" data-acc="${id}" data-tip="Xóa tài khoản" aria-label="Xóa ${e(accName(a))}">${ic('trash')}</button></div></td></tr>`;
    },

    renderFarmAccountsTable: function () { this.renderAccounts(); },

    renderAccounts: function (p = this._wallRows().find(x => idOf(x) === this.selectedProfileId)) {
      const body = $('farm-accounts-tbody');
      if (!body) return;
      const all = this.accountsOf(p);
      if (this._pickedFor !== this.selectedProfileId) { this.pickedAccounts.clear(); this.accountFilter = 'all'; this._pickedFor = this.selectedProfileId; }
      [...this.pickedAccounts].forEach(id => { if (!all.some(a => idOf(a) === id)) this.pickedAccounts.delete(id); });
      const search = this.foldText($('acc-search')?.value).trim();
      const filter = this.ACCOUNT_FILTERS.find(([key]) => key === this.accountFilter);
      const shown = all.filter(a => filter[2](a) && (!search || this.foldText([accName(a), a.username, ...this.scriptsOf(a)].join(' ')).includes(search)));
      this.shownAccounts = shown.map(idOf);
      if ($('detail-account-title')) $('detail-account-title').textContent = `Danh sách tài khoản Farm · ${all.length}`;
      const chips = $('acc-filter');
      const html = this.ACCOUNT_FILTERS.map(([key, label, test]) => [key, label, all.filter(test).length])
        .filter(([key, , count]) => count || key === 'all' || key === this.accountFilter)
        .map(([key, label, count]) => `<button type="button" class="wchip" aria-pressed="${key === this.accountFilter}" data-act="acc-filter" data-value="${key}">${label} ${count}</button>`).join('');
      if (chips && chips._html !== html) { chips._html = html; chips.innerHTML = html; }
      if (!shown.length) {
        body.innerHTML = `<tr id="farm-accounts-empty-row"><td colspan="7" class="wempty">${all.length ? 'Không có tài khoản nào khớp.' : 'Chưa có tài khoản Farm nào. Bấm Thêm tài khoản để khai báo tài khoản đầu tiên.'}</td></tr>`;
      } else this.syncNodes(body, shown.map(a => ['a:' + idOf(a), this.accountRowHtml(p, a)]));
      const picked = this.pickedAccounts.size;
      const hidden = [...this.pickedAccounts].filter(id => !this.shownAccounts.includes(id)).length;
      if ($('acc-bulk-count')) {
        $('acc-bulk-count').hidden = !picked;
        $('acc-bulk-count').textContent = `Đã chọn ${picked}${hidden ? ` (${hidden} đang bị lọc ẩn)` : ''}`;
      }
      if ($('acc-bulk')) $('acc-bulk').hidden = !picked;
      if (chips) chips.hidden = Boolean(picked);
      const every = $('acc-all');
      if (every) {
        const inView = shown.filter(a => this.pickedAccounts.has(idOf(a))).length;
        every.checked = shown.length > 0 && inView === shown.length;
        every.indeterminate = inView > 0 && inView < shown.length;
        every.disabled = !shown.length;
      }
    },

    pickAllAccounts: function () {
      const all = this.shownAccounts.every(id => this.pickedAccounts.has(id));
      this.shownAccounts.forEach(id => (all ? this.pickedAccounts.delete(id) : this.pickedAccounts.add(id)));
      this.renderAccounts();
    },

    _bulkCall: function (name, ids, args, done) {
      const bridge = this.bridges.profile_bridge;
      if (!ids.length || !bridge || typeof bridge[name] !== 'function') return;
      bridge[name](JSON.stringify(ids), ...args, (raw) => {
        const answer = JSON.parse(raw);
        window.showToast?.(answer.success ? done(answer.result) : 'Không làm được: ' + answer.error);
        if (answer.success) this.loadProfiles(this.selectedProfileId);
      });
    },

    switchAccounts: function (ids, active) {
      const live = !active && this.liveAccountName(ids);
      this._bulkCall('setAccountsActive', ids, [active], count => `Đã ${active ? 'bật' : 'tắt'} ${count} tài khoản.${live ? ` ${live} đang chạy, sẽ dừng sau lượt này.` : ''}`);
    },

    liveAccountName: function (ids) {
      const p = this.rowOf(this.selectedProfileId);
      const live = p && this.statusGroup(p) === 'running' && this.runningId(p);
      return ids.includes(live) ? accName((p.accounts || []).find(a => idOf(a) === live)) : '';
    },

    openBulkScript: function () {
      const count = this.pickedAccounts.size;
      const scripts = this.selectedProfile?.profile_scripts || [];
      const first = Math.max(0, scripts.findIndex(s => s.enabled !== false));
      const body = scripts.length ? `<div class="wpickscr">${scripts.map((s, i) => `<label class="wpa"><input type="radio" name="bulk-script" value="${e(s.script_id)}" ${i === first ? 'checked' : ''}><span class="wgrow"><b>${e(s.name)}</b><span class="wmut">${e(s.enabled === false ? 'Đang tắt ở máy, sẽ bật riêng cho các tài khoản đã chọn' : this.scheduleText(s))}</span></span></label>`).join('')}</div>
        <label class="wpa"><input type="checkbox" id="bulk-only"><span class="wgrow"><b>Chỉ chạy kịch bản này</b><span class="wmut">Tắt các kịch bản khác của những tài khoản đã chọn</span></span></label>`
        : '<p>Máy này chưa có kịch bản nào. Hãy thêm ở mục Kịch bản mặc định của máy trước.</p>';
      this.openV6Dialog(`Gán kịch bản cho ${count} tài khoản`, body, `<button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>${scripts.length ? '<button class="btn primary" onclick="AOZApp.applyBulkScript()">Gán kịch bản</button>' : ''}`);
    },

    applyBulkScript: function () {
      const script = document.querySelector('input[name="bulk-script"]:checked')?.value;
      const only = Boolean($('bulk-only')?.checked);
      this.closeV6Dialog();
      if (script) this._bulkCall('assignScriptToAccounts', [...this.pickedAccounts], [script, only], got => `Đã gán "${got.name}" cho ${got.count} tài khoản.`);
    },

    askDeleteAccount: function (accountId) {
      const a = (this.selectedProfile?.accounts || []).find(x => x.id === accountId);
      if (!a) return;
      const text = document.querySelector('#modal-confirm-delete-account .modal-body p');
      if (text) text.textContent = `Xóa "${a.account_name}" (${a.username || 'chưa có email'}) khỏi ${this.shortName(this.selectedProfile)}? Kịch bản riêng và dữ liệu đã đọc của tài khoản này cũng mất. Thành phố trong game không bị ảnh hưởng.`;
      this.promptDeleteAccount(a.id, a.account_name);
    },

    askRemoveScript: function (scriptId) {
      const s = (this.selectedProfile?.profile_scripts || []).find(x => x.script_id === scriptId);
      if (s) this.removeScriptFromProfile(s.script_id, s.name);
    },

    scheduleText: function (s) {
      const config = s.schedule_config || {};
      if (s.auto_schedule_enabled === false) return 'Lịch đang tắt';
      const mode = String(s.schedule_mode || 'INTERVAL').toUpperCase();
      if (['GATHER', 'AUTO', 'AUTO_SCHEDULE'].includes(mode)) return 'Theo đoàn quân';
      if (mode === 'CRON' || config.ui_mode === 'CRON') return `Giờ: ${(config.cron_times || []).join(', ') || 'khung giờ'}`;
      return `Chu kỳ ${config.interval || (config.repeat_hours ? config.repeat_hours * 60 : 60)} phút`;
    },

    renderProfileDefaultScripts: function (scripts) {
      const box = $('profile-default-scripts-list');
      if (!box) return;
      const count = (this.selectedProfile?.accounts || []).length;
      box.innerHTML = scripts.map((s, i) => {
        const id = e(s.script_id);
        const on = s.enabled !== false;
        return `<div class="profile-script-item wtr ${on ? '' : 'script-disabled'}" data-script-id="${id}" draggable="true">
          <span class="drag-handle" data-tip="Kéo để đổi thứ tự ưu tiên">⋮⋮</span><span class="wlv prof-script-num">${i + 1}</span>
          <div class="wgrow"><b class="wcut" title="${e(s.name)}">${e(s.name)}</b><span class="wmut">${e(this.scheduleText(s))} · ${Number(s.task_count) || 0} việc${this.scriptLevelText(s) ? ` · ${this.scriptLevelText(s).toLowerCase()}` : ''}${s.is_custom_schedule ? ' · lịch riêng' : ''}${count ? ` · bật ở ${Number(s.on_accounts) || 0}/${count} tài khoản` : ''}</span></div>
          <label class="switch" data-tip="${on ? 'Đang bật cho máy này. Tắt thì lịch tự động cũng tắt' : 'Đang tắt cho máy này. Bật thì lịch tự động cũng bật'}"><input type="checkbox" ${on ? 'checked' : ''} aria-label="Bật kịch bản cho máy này" onchange="AOZApp.toggleProfileScript('${id}', this.checked)"><span class="slider"></span></label>
          <button type="button" class="btn btn-secondary btn-sm" onclick="AOZApp.openProfileScheduleModal('${id}')">${ic('clock')}Lập lịch</button>
          <button type="button" class="btn btn-sm wdel" onclick="AOZApp.askRemoveScript('${id}')">${ic('x')}Gỡ</button></div>`;
      }).join('') || '<div id="profile-default-scripts-empty" class="wmut">Chưa gán kịch bản mặc định nào cho Profile này.</div>';
      if (scripts.length) this.initProfileScriptsDragDrop();
    },

    showTechInfo: function () {
      const p = this.selectedProfile;
      if (!p) return;
      const row = this.rowOf(p.id);
      const lines = [['Tên đầy đủ', p.name], ['Loại thiết bị', this.isLd(p) ? 'LDPlayer 9' : 'Điện thoại'], ['Mã máy', row?.model || '—'],
        ['Mã kết nối (ADB)', p.device_id || '—'], ['Độ phân giải', p.resolution || '—'], ['Mật độ điểm ảnh', p.dpi ? `${p.dpi} DPI` : '—'], ['Mã Profile', p.id]];
      this.openV6Dialog('Thông tin kỹ thuật', `<dl class="wtech">${lines.map(([k, v]) => `<dt>${k}</dt><dd>${e(v)}</dd>`).join('')}</dl>`,
        '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đóng</button>');
    },

    showNews: function () {
      const v = this.wall.version || {};
      const news = (v.news || []).map(n => `<h4>${e(n.date)}</h4><ul>${(n.items || []).map(x => `<li>${e(x)}</li>`).join('')}</ul>`).join('');
      this.openV6Dialog('Có gì mới', `<div class="wnews"><p class="wmut">${e(this.versionText())}</p>${news || '<p>Chưa có ghi chú cho bản này.</p>'}</div>`,
        '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đóng</button>');
    },

    versionText: function () {
      const v = this.wall.version || {};
      return ['v2.0', v.build && `bản ${v.build}`, v.date && v.date.slice(0, 5)].filter(Boolean).join(' · ');
    },

    // ---- Theme and layout ----------------------------------------------------------------------
    chooseTheme: function (theme) {
      this.wall.theme = theme === 'light' ? 'light' : 'dark';
      call('chooseWallSetting', 'theme', this.wall.theme);
      this.applyWallSettings();
    },

    chooseLayout: function (layout) {
      this.wall.layout = layout;
      this.openDetailId = null;
      this._touchedAt = 0;
      call('chooseWallSetting', 'layout', layout);
      this.applyWallSettings();
      this.renderV6Lanes();
    },

    applyWallSettings: function () {
      document.documentElement.dataset.theme = this.wall.theme;
      const segment = (id, act, chosen, items) => {
        const box = $(id);
        if (box) box.innerHTML = items.map(([value, label, icon]) => `<button type="button" data-act="${act}" data-value="${value}" aria-pressed="${value === chosen}">${ic(icon)}${label}</button>`).join('');
      };
      segment('theme-switch', 'theme', this.wall.theme, [['light', 'Sáng', 'sun'], ['dark', 'Tối', 'moon']]);
      segment('layout-switch', 'layout', this.wall.layout, [['goc', 'Chi tiết', 'rows'], ['gon', 'Dạng ô', 'grid'], ['dong', 'Dạng dòng', 'list']]);
      const select = $('settings-theme-select');
      if (select && select.value !== this.wall.theme) {
        select.value = this.wall.theme;
        const label = select.closest('.aoz-select-container')?.querySelector('.aoz-select-trigger span');
        if (label) label.textContent = select.selectedOptions[0].textContent;
      }
      if ($('app-version')) $('app-version').textContent = this.versionText();
    },

    // The bridge connects a moment after the page has loaded.
    loadWallSettings: function (tries = 60) {
      const got = call('getWallSettings', (raw) => {
        const lamp = $('core-lamp');               // the Python side answered
        if (lamp) { lamp.classList.add('on'); lamp.querySelector('.status-dot').className = 'status-dot green'; lamp.querySelector('b').textContent = 'ONLINE'; }
        try { Object.assign(this.wall, JSON.parse(raw)); } catch (error) { console.error('[AOZApp] wall settings:', error); }
        this.applyWallSettings();
        this.renderV6Lanes();
      });
      if (!got && tries > 0) setTimeout(() => this.loadWallSettings(tries - 1), 250);
    },

    // ---- Floating picker -----------------------------------------------------------------------
    closePop: function () { if ($('detail-menu')) $('detail-menu').hidden = true; const pop = $('wpop'); if (pop) { pop.style.display = 'none'; this._popFor = null; } },

    placePop: function (rect, width) {
      const pop = $('wpop');
      pop.style.width = width + 'px';
      pop.style.display = 'block';
      const height = pop.offsetHeight;
      pop.style.left = Math.max(8, Math.min(window.innerWidth - width - 8, rect.left)) + 'px';
      pop.style.top = (rect.bottom + height + 12 > window.innerHeight ? Math.max(8, rect.top - height - 6) : rect.bottom + 6) + 'px';
      this._popRect = rect;
    },

    openAccountPicker: function (profileId, rect) {
      const p = this.rowOf(profileId);
      if (!p) return;
      const all = p.accounts || [];
      const current = this.currentAccount(p);
      const list = (text) => all.filter(a => this.foldText(accName(a)).includes(text)).map(a => this.accountRow(p, a, a === current)).join('') || '<div class="wempty">Không có tài khoản này.</div>';
      const pop = $('wpop');
      pop.innerHTML = `${all.length > 6 ? `<label class="wfind">${ic('search')}<input placeholder="Tìm trong ${all.length} tài khoản"></label>` : ''}<div class="wls">${list('')}</div>`;
      this.placePop(rect, 310);
      const input = pop.querySelector('input');
      if (input) { input.focus(); input.oninput = () => { pop.querySelector('.wls').innerHTML = list(this.foldText(input.value).trim()); }; }
    },

    // Every city of the farm, sorted by the column the user pressed. Opened from the two totals of the statistics.
    FARM_COLUMNS: [['name', 'Thành phố'], ['phone', 'Máy'], ['level', 'Cấp'], ['alliance', 'Liên minh'], ['coords', 'Tọa độ'], ...RESOURCES, ['at', 'Lúc đọc']],

    sortedFarms: function () {
      const { by, down } = this._farmSort;
      const compare = new Intl.Collator('vi', { numeric: true, sensitivity: 'base' }).compare;
      const total = (a) => { const all = RESOURCES.map(([key]) => amount(a, key)).filter(n => n !== null); return all.length ? all.reduce((x, y) => x + y, 0) : null; };
      const value = { name: (p, a) => accName(a), phone: (p) => this.shortName(p), level: (p, a) => (level(a) === '–' ? null : level(a)), total: (p, a) => total(a),
        coords: (p, a) => coordsOf(a) || null, alliance: (p, a) => a?.alliance ?? null, at: (p, a) => { const age = ageMs(scannedAt(a)); return age === null ? null : -age; } }[by] || ((p, a) => amount(a, by));
      return this.sortedForCards(this.dashboardData?.rows || [], 'goc').flatMap(p => (p.accounts || []).map(a => [p, a, value(p, a)]))
        .sort(([, , x], [, , y]) => {
          if (x === null || y === null) return (x === null) - (y === null);       // nothing known: last, both ways round
          return (typeof x === 'number' ? x - y : compare(x, y)) * (down ? -1 : 1);
        });
    },

    // The column is narrow: only how old the numbers are.
    farmAge: function (p, a) {
      const [text, , old] = this.resourceNote(p, a);
      const short = old ? agoText(ageMs(scannedAt(a))) : text.replace(/^Đọc /, '').replace('Chưa đọc tài nguyên', 'Chưa đọc');
      return `<span class="wcut" data-tip="${e(text)}">${old ? `<span class="wold">${ic('alert')}${short}</span>` : `<span class="wmut">${e(short)}</span>`}</span>`;
    },

    farmRowHtml: function (p, a) {
      const { by } = this._farmSort;
      const cell = ([key, name]) => { const n = amount(a, key); return `<span class="wn ${key === by ? 'by' : ''}" data-tip="${name}${n === null ? '' : `: ${n.toLocaleString('vi-VN')}`}">${n === null ? '—' : e(this.resourceFieldText(snapshotOf(a), key))}</span>`; };
      const ids = `data-id="${e(idOf(p))}" data-acc="${e(idOf(a))}"`;
      return `<div class="wpa wfarm" role="button" tabindex="0" data-act="farm" ${ids}><b class="wcut">${e(accName(a))}</b><span class="wmut wcut">${e(this.shortName(p))}</span><span class="wlv">${level(a)}</span>
        ${this.allianceHtml(a, '<span class="wmut">—</span>', p)}${this.coordsHtml(p, a).replace('Chưa có tọa độ', '—')}${RESOURCES.map(cell).join('')}${this.farmAge(p, a)}
        <button type="button" class="btn btn-secondary btn-sm" disabled data-tip="Sắp có: bot chuyển sang farm này trước và cho toàn bộ quân ra khỏi thành để thu hoạch">Di tản binh sĩ</button></div>`;
    },

    openFarmList: function (by, rect) {
      this._farmSort = { by, down: by !== 'phone' };
      const pop = $('wpop');
      pop.innerHTML = '<label class="wfind">' + ic('search') + '<input placeholder="Tìm thành phố hoặc máy. Bấm tên cột để xếp, bấm một dòng để tới máy của nó"></label><div class="wfarm wfh"></div><div class="wls wtall"></div>';
      this.drawFarmList();
      this.placePop(rect, Math.min(1150, window.innerWidth - 40));
      const input = pop.querySelector('input');
      input.focus();
      input.oninput = () => this.drawFarmList();
    },

    drawFarmList: function () {
      const pop = $('wpop');
      const { by, down } = this._farmSort;
      const text = this.foldText(pop.querySelector('input').value).trim();
      pop.querySelector('.wfh').innerHTML = this.FARM_COLUMNS.map(([key, label]) => {
        const picture = RESOURCES.some(([k]) => k === key) ? `<span class="wri"><img src="images/res_${key}.png" alt=""></span>` : '';
        return `<button type="button" data-act="farm-sort" data-by="${key}" class="${key === by ? 'by' : ''}" data-tip="Xếp theo ${label.toLowerCase()}">${picture}${label}${key === by ? `<i>${down ? '▼' : '▲'}</i>` : ''}</button>`;
      }).join('') + '<span></span>';
      pop.querySelector('.wls').innerHTML = this.sortedFarms().filter(([p, a]) => this.foldText(`${accName(a)} ${this.shortName(p)}`).includes(text))
        .map(([p, a]) => this.farmRowHtml(p, a)).join('') || '<div class="wempty">Không có thành phố này.</div>';
    },

    sortFarms: function (by) {
      const now = this._farmSort;
      this._farmSort = { by, down: by === now.by ? !now.down : !['name', 'phone', 'alliance', 'coords'].includes(by) };
      this.drawFarmList();
      $('wpop').querySelector(`[data-act="farm-sort"][data-by="${by}"]`)?.focus();
    },

    // Type in where a city is.
    openCoords: function (profileId, accountId, rect) {
      const a = (this.rowOf(profileId)?.accounts || []).find(x => idOf(x) === accountId);
      if (!a) return;
      const pop = $('wpop');
      pop.innerHTML = `<form class="wxyf"><b>Tọa độ ${e(accName(a))}</b><div class="wrow"><label>X<input inputmode="numeric" maxlength="4" value="${e(a.coord_x || '')}"></label><label>Y<input inputmode="numeric" maxlength="4" value="${e(a.coord_y || '')}"></label><button class="btn btn-primary btn-sm">Lưu</button></div><span class="wmut">Bot tự đọc mỗi khi ra bản đồ, chỉ cần nhập khi muốn có ngay.</span></form>`;
      this.placePop(rect, 270);
      const [x, y] = pop.querySelectorAll('input');
      x.focus();
      x.select();
      pop.querySelector('form').onsubmit = (event) => {
        event.preventDefault();
        call('setCityCoords', accountId, x.value, y.value, (raw) => {
          const answer = JSON.parse(raw);
          window.showToast?.(answer.success ? `Đã lưu tọa độ ${accName(a)}.` : answer.error);
          if (answer.success) { this.closePop(); this.refreshDashboard(false); }
        });
      };
    },

    // Which alliance the bot is to join: any (quick) or the one with this short name.
    openJoin: function (profileId, accountId, rect) {
      const a = (this.rowOf(profileId)?.accounts || []).find(x => idOf(x) === accountId);
      if (!a) return;
      const join = a.alliance_join;
      const open = join && ['PENDING', 'REQUESTED'].includes(join.state);
      const small = !(Number(a.city_level) >= this.JOIN_LEVEL);
      const never = a.is_active === false ? 'Tài khoản đang tắt, bot chưa đăng nhập nên chưa gia nhập được.' : a.has_script === false ? 'Tài khoản chưa gán kịch bản, bot chưa đăng nhập nên chưa gia nhập được.' : '';
      const pop = $('wpop');
      pop.innerHTML = `<form class="wxyf wjoinf"><b>Gia nhập liên minh · ${e(accName(a))}</b>
        <label><input type="radio" name="how" value="quick" ${join?.tag ? '' : 'checked'}>Gia nhập nhanh, game tự chọn liên minh</label>
        <div class="wrow"><label><input type="radio" name="how" value="tag" ${join?.tag ? 'checked' : ''}>Tên viết tắt</label><input class="wtag" maxlength="3" autocomplete="off" spellcheck="false" aria-label="Tên viết tắt của liên minh, 3 ký tự" placeholder="WF3" value="${e(join?.tag || '')}"></div>
        <span class="wmut">${small ? `Bot chỉ gia nhập khi thành phố đạt cấp ${this.JOIN_LEVEL}${a.city_level ? `, hiện là cấp ${e(a.city_level)}` : ''}.` : 'Bot gia nhập ở lượt đăng nhập kế tiếp.'} Liên minh cần duyệt thì bot đăng ký rồi chờ.</span>
        ${never ? `<span class="wold">${e(never)}</span>` : ''}
        <div class="wrow"><button class="btn btn-primary btn-sm">Lưu</button>${join ? `<button type="button" class="btn btn-secondary btn-sm" data-join-cancel>${open ? 'Hủy lệnh' : 'Xóa thông báo'}</button>` : ''}</div></form>`;
      this.placePop(rect, 330);
      const form = pop.querySelector('form');
      const tag = form.querySelector('.wtag');
      const done = (message) => (raw) => {
        const answer = JSON.parse(raw);
        window.showToast?.(answer.success ? message : answer.error);
        if (answer.success) { this.closePop(); this.refreshDashboard(false); }
      };
      tag.oninput = () => { tag.value = tag.value.replace(/[^A-Za-z0-9]/g, ''); form.how.value = 'tag'; };
      tag.onfocus = () => { form.how.value = 'tag'; };
      form.onsubmit = (event) => {
        event.preventDefault();
        const named = form.how.value === 'tag';
        if (named && tag.value.length !== 3) { window.showToast?.('Tên viết tắt của liên minh gồm đúng 3 ký tự.'); tag.focus(); return; }
        call('joinAlliance', accountId, named ? tag.value : '', done(`${accName(a)}: ${small ? `bot gia nhập khi đạt cấp ${this.JOIN_LEVEL}` : 'bot gia nhập ở lượt đăng nhập kế tiếp'}.`));
      };
      const cancel = form.querySelector('[data-join-cancel]');
      if (cancel) cancel.onclick = () => call('cancelJoinAlliance', accountId, done(open ? 'Đã hủy lệnh gia nhập liên minh.' : 'Đã xóa thông báo.'));
    },

    showFarm: function (profileId, accountId) {
      const a = (this.rowOf(profileId)?.accounts || []).find(x => idOf(x) === accountId);
      this.setStatFilter('ALL');
      if (a && $('dash-search-input')) $('dash-search-input').value = accName(a);
      this.applyDashboardFilters();
      this.pickAccount(profileId, accountId);
    },

    openMoreMenu: function (profileId, rect) {
      const p = this.rowOf(profileId);
      if (!p) return;
      const group = this.statusGroup(p);
      const item = (act, icon, label, why = '') => `<button type="button" class="wpa" data-act="${act}" data-id="${e(profileId)}" ${why ? `disabled data-tip="${e(why)}"` : ''}>${ic(icon)}<b class="wgrow">${label}</b></button>`;
      const now = this.startNow(p);
      $('wpop').innerHTML = [now ? item('run', 'play', e(now[0]), now[1]) : '',
        group === 'locked' ? item('unlock', 'unlock', 'Mở khóa máy này') : item('lock-now', 'lock', 'Khóa máy này, bot bỏ qua'),
        group === 'blocked' ? item('revalidate', 'refresh', 'Kiểm tra phục hồi tự động') : '',
        item('recover', 'activity', 'Khôi phục game / thiết bị'), item('journal-of', 'log', 'Nhật ký và ảnh lỗi của máy này'), item('open-profile', 'phone', 'Mở trong Hồ sơ & Thiết bị')].join('');
      this.placePop(rect, 310);
    },

    openLookPicker: function (rect) {
      const p = this.rowOf(this.selectedProfileId);
      if (!p || this.isLd(p)) return;
      const look = this.lookOf(p);
      $('wpop').innerHTML = `<div class="wdvs">${Object.keys(PHONES).map(dv => `<button type="button" class="${dv === look.dv ? 'on' : ''}" data-act="look" data-dv="${dv}">${this.deviceHtml(p, 34, { dv, co: look.co })}<span>${PHONES[dv][0].replace('Galaxy ', '')}</span></button>`).join('')}</div>
        <div class="wcols"><span class="wmut">Màu máy</span>${Object.keys(COLOURS).map(co => `<button type="button" class="${co === look.co ? 'on' : ''}" data-act="look" data-co="${co}" style="background:${COLOURS[co]}" data-tip="Màu ${COLOUR_NAMES[co]}" aria-label="Màu ${COLOUR_NAMES[co]}"></button>`).join('')}</div>`;
      this.placePop(rect, 404);
      this.paintScreens($('wpop'));
    },

    chooseLook: function (part) {
      const p = this.rowOf(this.selectedProfileId);
      if (!p) return;
      const { dv, co } = { ...this.lookOf(p), ...part };
      this.wall.looks[idOf(p)] = { dv, co };
      call('setDeviceLook', idOf(p), JSON.stringify({ dv, co }));
      this.renderV6Lanes();
      this.openLookPicker(this._popRect);
    },

    // ---- Clicks --------------------------------------------------------------------------------
    runWallAction: function (act, node) {
      const id = node.dataset.id;
      const rect = node.getBoundingClientRect();
      if (act === 'pick') { this.openAccountPicker(id, rect); return; }
      if (act === 'more') { this.openMoreMenu(id, rect); return; }
      if (act === 'look') { this.chooseLook(node.dataset.dv ? { dv: node.dataset.dv } : { co: node.dataset.co }); return; }
      const acc = node.dataset.acc;
      if (act === 'farm-sort') { this.sortFarms(node.dataset.by); return; }
      if (act === 'coords') { this.openCoords(id, node.dataset.acc, rect); return; }
      if (act === 'join') { this.openJoin(id, node.dataset.acc, rect); return; }
      if (act === 'farms') { this.openFarmList(node.dataset.by, rect); return; }
      if (act === 'look-menu') { const at = $('btn-detail-more').getBoundingClientRect(); this.closePop(); this.openLookPicker(at); return; }
      if (act === 'detail-more') { const open = $('detail-menu').hidden; this.closePop(); $('detail-menu').hidden = !open; return; }
      this.closePop();
      const p = id && this.rowOf(id);
      if (act === 'farm') this.showFarm(id, acc);
      else if (act === 'acc-pick') { if (!this.pickedAccounts.delete(acc)) this.pickedAccounts.add(acc); this.renderAccounts(); }
      else if (act === 'acc-all') this.pickAllAccounts();
      else if (act === 'acc-filter') { this.accountFilter = node.dataset.value; this.renderAccounts(); }
      else if (act === 'acc-switch') this.switchAccounts([acc], node.getAttribute('aria-checked') !== 'true');
      else if (act === 'acc-edit') this.openEditAccountModal(acc);
      else if (act === 'acc-script') this.openAccountOverrideModal(acc);
      else if (act === 'acc-delete') this.askDeleteAccount(acc);
      else if (act === 'bulk-script') this.openBulkScript();
      else if (act === 'bulk-on' || act === 'bulk-off') this.switchAccounts([...this.pickedAccounts], act === 'bulk-on');
      else if (act === 'bulk-clear') { this.pickedAccounts.clear(); this.renderAccounts(); }
      else if (act === 'account') this.pickAccount(id, node.dataset.acc);
      else if (act === 'run') {
        const a = p && this.currentAccount(p);       // start what the card shows
        if (a) this.selectedDashboardAccounts[id] = idOf(a);
        this.goRunNow(id);
      } else if (act === 'stop') this.stopProfile(id);
      else if (act === 'unlock') this.toggleProfileExecution(id, true);
      else if (act === 'lock-now') this.toggleProfileExecution(id, false);
      else if (act === 'lock') this.toggleProfileExecution(id, node.getAttribute('aria-pressed') !== 'true');
      else if (act === 'view') this.openDeviceMirror(id);
      else if (act === 'resources') this.refreshAccountResources(id, idOf(this.currentAccount(p)));
      else if (act === 'resource-detail') this.openResourceModal(id, idOf(this.currentAccount(p)));
      else if (act === 'recover') this.startRecoveryWizard(id);
      else if (act === 'revalidate') this.revalidateBlockedProfile(id);
      else if (act === 'open-profile') { window.switchTab('profiles'); this.selectProfile(id); }
      else if (act === 'profile') this.selectProfile(id);
      else if (act === 'chip') this.setStatusChip(node.dataset.status);
      else if (act === 'theme') this.chooseTheme(node.dataset.value);
      else if (act === 'layout') this.chooseLayout(node.dataset.value);
    },

    onWallClick: function (event) {
      const target = event.target;
      const disabled = target.closest('button:disabled');
      const node = target.closest('[data-act]');
      if (node && !disabled) { this.runWallAction(node.dataset.act, node); return; }
      if (target.closest('#wpop')) return;
      this.closePop();
      const card = target.closest('[data-card]');
      if (card && !disabled) this.toggleDetail(card.dataset.card);
    },

    startWall: function () {
      document.querySelectorAll('[data-ic]').forEach(node => { node.innerHTML = ic(node.dataset.ic); });
      this.applyWallSettings();
      this.loadWallSettings();
      document.addEventListener('click', (event) => this.onWallClick(event));
      document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') this.closePop();
        if (event.key === 'Enter' && event.target.matches?.('[data-card], .wpi, .wfarm')) event.target.click();
      });
      document.addEventListener('scroll', (event) => { if (!event.target.closest?.('#wpop')) this.closePop(); }, true);
      const lanes = $('lanes');
      ['pointermove', 'pointerdown', 'keydown', 'wheel'].forEach(name =>
        lanes?.addEventListener(name, () => { this._touchedAt = Date.now(); }, { passive: true }));
      lanes?.addEventListener('pointerleave', () => { this._touchedAt = 0; });
      let timer = null;
      window.addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(() => { this.closePop(); this.renderWall(); }, 120); });
      document.addEventListener('mouseover', (event) => this.showTip(event.target.closest?.('[data-tip]')));
      setInterval(() => this.loadScreens(), 10000);
    },

    showTip: function (node) {
      const tip = $('wtip');
      if (!tip) return;
      if (!node) { tip.style.opacity = 0; return; }
      tip.textContent = node.dataset.tip;
      const rect = node.getBoundingClientRect();
      tip.style.left = Math.max(6, Math.min(window.innerWidth - tip.offsetWidth - 6, rect.left + rect.width / 2 - tip.offsetWidth / 2)) + 'px';
      tip.style.top = (rect.bottom + tip.offsetHeight + 10 > window.innerHeight ? rect.top - tip.offsetHeight - 6 : rect.bottom + 6) + 'px';
      tip.style.opacity = 1;
    },
  });

  const { switchView, updateDashboardCountdowns, selectProfile, refreshDashboard, updateDashboardMetrics, setStatFilter } = app;
  app.updateDashboardMetrics = function (metrics) {
    updateDashboardMetrics.call(this, metrics);
    const errors = (this.dashboardData?.rows || []).filter(p => this.hasError(p)).length;
    if ($('dash-stat-error-devices')) $('dash-stat-error-devices').innerText = errors;
    $('card-attention-devices')?.classList.toggle('none', !errors);
  };
  // Pressing a number again takes its filter off; "Tổng máy" shows everything.
  app.setStatFilter = function (kind) {
    if (kind === 'ALL' && $('dash-search-input')) $('dash-search-input').value = '';
    this._touchedAt = 0;
    setStatFilter.call(this, kind);
    if (this._activeStatFilter !== 'ERROR') return;
    $('card-attention-devices')?.classList.add('active-stat-filter');
    if ($('dash-filter-bot-status')) $('dash-filter-bot-status').value = 'error';
    this.applyDashboardFilters();
  };
  app.switchView = function (view) {
    switchView.call(this, view);
    this.closePop();
    if ($('profile-tools')) $('profile-tools').hidden = view !== 'profiles';
    if (view === 'profiles') this.renderWall();
  };
  app.updateDashboardCountdowns = function () { updateDashboardCountdowns.call(this); this.updateClocks(); };
  app.selectProfile = function (profileId) { selectProfile.call(this, profileId); this.renderWall(); };
  // One change of the bot sends several signals at once: the first refreshes now, the others share one refresh.
  const REFRESH_GAP_MS = 400;
  app.refreshDashboard = function (manual) {
    const early = REFRESH_GAP_MS - (Date.now() - (this._refreshedAt || 0));
    if (!manual && early > 0) {
      this._refreshSoon = this._refreshSoon || setTimeout(() => { this._refreshSoon = null; this.refreshDashboard(false); }, early);
      return;
    }
    clearTimeout(this._refreshSoon);
    this._refreshSoon = null;
    this._refreshedAt = Date.now();
    refreshDashboard.call(this, manual);
    this.loadScreens();
  };

  window.addEventListener('DOMContentLoaded', () => app.startWall());
})();
