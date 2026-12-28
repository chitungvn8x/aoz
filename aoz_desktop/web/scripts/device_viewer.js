/**
 * Live device screen: one popup for "Tổng quan" and "Hồ sơ & Thiết bị".
 * Python captures and pushes the pictures. It also refuses every tap while locked:
 * the checks here only keep the page honest.
 */
window.DeviceViewer = {
  bridge: null,
  session: 0,
  asked: 0,            // counts open() calls, so a late answer for a closed popup is ignored
  unlocked: false,
  shotAt: 0,
  hasFrame: false,
  state: 'connecting',
  took: 0,
  press: null,
  timer: null,

  el: (id) => document.getElementById(id),
  parse: (json) => { try { return typeof json === 'string' ? JSON.parse(json) : (json || {}); } catch (e) { return {}; } },
  toast: (text) => { if (typeof showToast === 'function') showToast(text); },

  connect: function(bridge) {
    if (!bridge || !bridge.viewerFrame || this.bridge === bridge) return;
    this.bridge = bridge;
    bridge.viewerFrame.connect((json) => this.onFrame(this.parse(json)));
    bridge.viewerState.connect((json) => this.onState(this.parse(json)));
    this.bindPointer();
  },

  open: function(bridge, profileId) {
    this.connect(bridge);
    if (!this.bridge) {
      this.toast('Chưa kết nối được với chương trình. Hãy mở lại app.');
      return;
    }
    const ask = ++this.asked;
    this.reset();
    openModal('modal-device-screen-viewer');
    this.timer = setInterval(() => this.showAge(), 500);
    this.bridge.openViewer(profileId, (json) => {
      if (ask !== this.asked) return;
      const res = this.parse(json);
      if (!res.success) {
        this.state = 'error';
        this.showState(res.error || 'Không mở được màn hình thiết bị.');
        return;
      }
      this.session = res.session;
      this.el('viewer-title').textContent = 'Màn hình · ' + (res.name || 'thiết bị');
      this.botRunning = !!res.bot_running;
      this.showState('');
    });
  },

  close: function() {
    this.asked += 1;
    if (this.bridge) this.bridge.closeViewer(0);
    closeModal('modal-device-screen-viewer');
    this.reset();
  },

  reset: function() {
    clearInterval(this.timer);
    Object.assign(this, { session: 0, unlocked: false, shotAt: 0, hasFrame: false, state: 'connecting',
      took: 0, press: null, timer: null, botRunning: false });
    this.el('viewer-title').textContent = 'Màn hình thiết bị';
    this.el('viewer-img').hidden = true;
    this.el('viewer-img').removeAttribute('src');
    this.el('viewer-dot').hidden = true;
    this.el('viewer-ask').hidden = true;
    this.showState('');
  },

  onFrame: function(f) {
    if (!f.session || f.session !== this.session) return;
    const img = this.el('viewer-img');
    img.src = f.image;
    img.hidden = false;
    this.hasFrame = true;
    this.shotAt = f.shot_at || 0;
    this.took = f.took_ms || 0;
    this.fromBot = f.source === 'bot';
    this.showAge();
    if (this.state !== 'live') {
      this.state = 'live';
      this.showState('');
    }
  },

  onState: function(s) {
    if (!s.session || s.session !== this.session) return;
    this.state = s.state;
    this.unlocked = !!s.unlocked;
    this.botRunning = !!s.bot_running;
    if (s.notice) this.toast(s.notice);
    if (s.relocked) this.toast('Bot vừa bắt đầu chạy trên thiết bị này nên đã khóa điều khiển lại.');
    this.showState(s.message || '');
  },

  showState: function(message) {
    const failed = this.state === 'error';
    const badge = this.el('viewer-status-badge');
    badge.className = 'badge ' + (failed ? 'badge-danger' : this.state === 'live' ? 'badge-success' : 'badge-neutral');
    badge.textContent = failed ? 'Mất hình' : this.state === 'live' ? 'Trực tiếp' : 'Đang kết nối';

    const banner = this.el('viewer-banner');
    const text = failed ? `${message} Đang tự thử lại...`
      : (this.unlocked && this.botRunning) ? 'Bot vẫn đang chạy: bạn và bot đang cùng bấm trên thiết bị này.' : '';
    banner.textContent = failed && !this.session ? message : text;
    banner.classList.toggle('error', failed);
    banner.hidden = !banner.textContent;

    this.el('viewer-subtitle').textContent = (this.unlocked ? 'Đang điều khiển bằng tay' : 'Chỉ xem')
      + (this.botRunning ? ' · Bot đang chạy' : '');
    const empty = this.el('viewer-empty');
    empty.hidden = this.hasFrame;
    empty.textContent = failed ? 'Chưa có ảnh từ thiết bị.' : 'Đang lấy ảnh đầu tiên từ thiết bị...';

    const stage = this.el('viewer-stage');
    stage.classList.toggle('unlocked', this.unlocked);
    stage.classList.toggle('stale', failed);
    const lock = this.el('viewer-lock');
    lock.disabled = !this.session || (!this.unlocked && this.state !== 'live');
    lock.textContent = this.unlocked ? '🔒 Khóa điều khiển' : '🔓 Mở khóa điều khiển';
    lock.className = 'btn btn-sm ' + (this.unlocked ? 'btn-secondary' : 'btn-primary');
    this.el('viewer-back').disabled = !this.unlocked || this.state !== 'live';
    this.showAge();
  },

  showAge: function() {
    const el = this.el('viewer-age');
    if (!this.hasFrame) {
      el.textContent = '';
      return;
    }
    if (!this.shotAt) {
      el.textContent = 'Ảnh cũ của bot, chưa rõ lúc chụp';
      return;
    }
    const s = Math.max(0, (Date.now() - this.shotAt) / 1000);
    const age = s < 1.5 ? 'Ảnh vừa chụp' : s < 90 ? `Ảnh cách đây ${Math.round(s)} giây` : `Ảnh cách đây ${Math.round(s / 60)} phút`;
    el.textContent = age + (this.fromBot ? ' (ảnh của bot)' : this.took > 3000 ? ` (máy chụp mất ${Math.round(this.took / 1000)} giây)` : '');
  },

  toggleControl: function() {
    if (this.unlocked) this.setControl(false, false);
    else this.setControl(true, false);
  },

  answer: function(yes) {
    this.el('viewer-ask').hidden = true;
    if (yes) this.setControl(true, true);
  },

  setControl: function(unlock, confirmed) {
    const session = this.session;
    if (!session) return;
    if (!unlock) this.press = null;
    this.bridge.setViewerControl(session, unlock, confirmed, (json) => {
      if (session !== this.session) return;
      const res = this.parse(json);
      if (res.needs_confirm) {
        this.botRunning = true;
        this.el('viewer-ask').hidden = false;
      } else if (!res.success) {
        this.toast(res.error || 'Không đổi được chế độ điều khiển.');
      }
      this.unlocked = !!res.unlocked;
      this.showState('');
    });
  },

  back: function() {
    if (this.unlocked) this.bridge.viewerBack(this.session, (json) => this.sent(json));
  },

  sent: function(json) {
    const res = this.parse(json);
    if (!res.success) this.toast(res.error || 'Chưa gửi được thao tác.');
  },

  // Where the picture really is inside the <img> box (object-fit: contain leaves empty sides).
  share: function(e, clamp) {
    const img = this.el('viewer-img');
    const box = img.getBoundingClientRect();
    if (!img.naturalWidth || !box.width || !box.height) return null;
    const scale = Math.min(box.width / img.naturalWidth, box.height / img.naturalHeight);
    const w = img.naturalWidth * scale;
    const h = img.naturalHeight * scale;
    let x = (e.clientX - box.left - (box.width - w) / 2) / w;
    let y = (e.clientY - box.top - (box.height - h) / 2) / h;
    if (clamp) {
      x = Math.min(1, Math.max(0, x));
      y = Math.min(1, Math.max(0, y));
    }
    return x >= 0 && x <= 1 && y >= 0 && y <= 1 ? { x, y } : null;
  },

  bindPointer: function() {
    const img = this.el('viewer-img');
    img.addEventListener('pointerdown', (e) => {
      if (!this.unlocked || this.state !== 'live' || e.button !== 0) return;
      const at = this.share(e, false);
      if (!at) return;
      e.preventDefault();
      try { img.setPointerCapture(e.pointerId); } catch (err) { /* pointer already gone */ }
      this.press = { at, cx: e.clientX, cy: e.clientY, t: performance.now(), session: this.session };
    });
    img.addEventListener('pointercancel', () => { this.press = null; });
    img.addEventListener('pointerup', (e) => {
      const p = this.press;
      this.press = null;
      if (!p || !this.unlocked || p.session !== this.session) return;
      const ms = Math.round(performance.now() - p.t);
      const done = (json) => this.sent(json);
      this.showDot(e);
      if (Math.hypot(e.clientX - p.cx, e.clientY - p.cy) < 6) {
        this.bridge.viewerTap(p.session, p.at.x, p.at.y, ms >= 500 ? ms : 0, done);
        return;
      }
      const end = this.share(e, true);
      if (end) this.bridge.viewerSwipe(p.session, p.at.x, p.at.y, end.x, end.y, ms, done);
    });
  },

  showDot: function(e) {
    const dot = this.el('viewer-dot');
    const box = this.el('viewer-stage').getBoundingClientRect();
    dot.style.left = `${e.clientX - box.left}px`;
    dot.style.top = `${e.clientY - box.top}px`;
    dot.hidden = false;
    clearTimeout(this.dotTimer);
    this.dotTimer = setTimeout(() => { dot.hidden = true; }, 350);
  }
};
