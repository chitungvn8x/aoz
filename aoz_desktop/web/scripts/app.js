/**
 * AOZ Desktop WebEngine Client Application
 * Wires approved HTML/CSS/JS frontend to Python services via QWebChannel.
 * Implements real dynamic data binding for Profiles, Scripts, Tasks, Execution, and Logs.
 */

window.AOZApp = {
  channel: null,
  bridges: {},
  isBridgeConnected: false,

  // Local state caches
  profiles: [],
  scripts: [],
  availableTasks: [],
  taskSchemas: {},
  selectedProfileId: null,
  selectedProfile: null,
  selectedScriptId: null,
  selectedScript: null,
  schedulerQueue: [],
  overviewFilterText: '',
  pendingDeleteAccountId: null,
  activeCloningTasks: {},
  deviceInventory: [],
  applyScriptTargetId: null,
  applyFilterText: '',
  applyFilterKind: 'ALL',
  selectedApplyProfileIds: new Set(),
  selectedApplyAccountIds: new Set(),
  dashboardData: null,
  dashboardFilters: {
    deviceType: 'ALL',
    connection: 'ALL',
    botStatus: 'ALL',
    searchText: '',
  },
  expandedProfileIds: new Set(),
  selectedDashboardAccounts: {},
  _dashboardTickerTimer: null,
  _dashboardSyncTimer: null,
  _toastTimer: null,

  showToast: function(msg, type = 'info') {
    const toast = document.getElementById('toast');
    const toastMsg = document.getElementById('toast-message');
    if (toast && toastMsg) {
      toastMsg.innerText = String(msg || '');
      toast.className = 'show' + (type ? (' ' + type) : '');
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => {
        toast.className = '';
      }, 2600);
      return;
    }
    if (typeof window.showToast === 'function' && window.showToast !== this.showToast) {
      window.showToast(msg);
      return;
    }
    console.log(`[AOZApp Toast ${type}]:`, msg);
  },

  getTaskIconSvg: function(taskMeta) {
    if (!taskMeta) {
      return this._defaultTaskSvg();
    }
    const key = (typeof taskMeta === 'string' ? taskMeta : (taskMeta.key || '')).toLowerCase();
    const iconName = (typeof taskMeta === 'string' ? '' : (taskMeta.icon || '')).toLowerCase();

    if (key.includes('harvest') || iconName === 'wheat') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 22s5.5-1.5 8-6c2.5-4.5 2-10 2-10s-5.5 1.5-8 6c-2.5 4.5-2 10-2 10z"></path><path d="M14 6c1.5 2.5 4 4.5 8 5-2.5 2-4 4.5-5 8-2-1.5-3.5-3.5-4-6"></path><path d="M7 17l10-10"></path></svg>`;
    }
    if (key.includes('alliance_help') || key.includes('help') || iconName === 'hands-helping') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 17a4 4 0 0 1-8 0V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v12z"></path><path d="M13 7a4 4 0 0 1 8 0v12a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2V7z"></path><line x1="7" y1="9" x2="7.01" y2="9"></line><line x1="17" y1="13" x2="17.01" y2="13"></line></svg>`;
    }
    if (key.includes('alliance_tech') || key.includes('tech') || iconName === 'atom') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="2"></circle><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(45 12 12)"></ellipse><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(-45 12 12)"></ellipse></svg>`;
    }
    if (key.includes('bio') || iconName === 'dna') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 15c6.667-6 13.333 0 20-6"></path><path d="M9 22c1.798-1.998 2.518-3.995 2.807-5.993"></path><path d="M15 2c-1.798 1.998-2.518 3.995-2.807 5.993"></path><path d="M17 6l-2.5-2.5"></path><path d="M14 8l-1-1"></path><path d="M7 18l2.5 2.5"></path><path d="M3.5 14.5l.5.5"></path><path d="M20 9.5l.5.5"></path><path d="M6.5 12.5l1 1"></path><path d="M16.5 10.5l1 1"></path><path d="M10 16l-1-1"></path></svg>`;
    }
    if (key.includes('commander_skill') || key.includes('skill') || iconName.includes('shield')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path><path d="M12 2v20"></path></svg>`;
    }
    if (key.includes('daily_login') || key.includes('login') || iconName.includes('calendar')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line><polyline points="9 16 11 18 15 14"></polyline></svg>`;
    }
    if (key.includes('officer') || iconName.includes('user') || iconName.includes('astronaut')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>`;
    }
    if (key.includes('wounded') || key.includes('heal') || iconName.includes('heart') || iconName.includes('pulse')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"></path><path d="M3.22 12H9.5l.5-1 2 4.5 2-7 1.5 3.5h5.27"></path></svg>`;
    }
    if (key.includes('army') || iconName === 'crosshairs' || iconName === 'swords') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="22" y1="12" x2="18" y2="12"></line><line x1="6" y1="12" x2="2" y2="12"></line><line x1="12" y1="6" x2="12" y2="2"></line><line x1="12" y1="22" x2="12" y2="18"></line></svg>`;
    }
    if (key.includes('gather') || iconName === 'pickaxe') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2.5l7 7L19 12l-7-7 2.5-2.5z"></path><path d="M3 21l8.5-8.5"></path><path d="M14 3.5c1.5-1.5 4-1.5 5.5 0l1 1c1.5 1.5 1.5 4 0 5.5L18 12.5"></path></svg>`;
    }
    if (key.includes('monster') || iconName === 'dragon') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>`;
    }
    if (key.includes('quest') || iconName.includes('list') || iconName.includes('check')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 11 12 14 22 4"></polyline><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"></path></svg>`;
    }
    if (key.includes('email') || key.includes('mail') || iconName.includes('envelope')) {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.2 8.4c.5.38.8.97.8 1.6v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V10a2 2 0 0 1 .8-1.6l8-6a2 2 0 0 1 2.4 0l8 6Z"></path><path d="m22 10-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 10"></path></svg>`;
    }
    if (key.includes('account') || iconName === 'users') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>`;
    }
    if (key.includes('scan') || iconName === 'radar') {
      return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><path d="M12 2a10 10 0 0 1 10 10"></path><path d="m12 12 7-7"></path><circle cx="12" cy="12" r="2"></circle></svg>`;
    }
    return this._defaultTaskSvg();
  },

  _defaultTaskSvg: function() {
    return `<svg class="task-icon-svg" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>`;
  },

  handleDeleteResult: function(res, onCanonicalRefresh) {
    const status = res.status || (res.success ? 'DELETED' : 'ERROR');
    if (status === 'DELETED') {
      if (typeof showToast === 'function') showToast(res.message || 'Đã xóa thành công!');
      if (typeof onCanonicalRefresh === 'function') onCanonicalRefresh();
    } else if (status === 'ALREADY_ABSENT') {
      if (typeof showToast === 'function') showToast(res.message || 'Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật.');
      if (typeof onCanonicalRefresh === 'function') onCanonicalRefresh();
    } else if (status === 'BLOCKED') {
      if (typeof showToast === 'function') showToast('Không thể xóa: ' + (res.reason || res.error || 'Thao tác bị chặn'));
    } else {
      if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Thao tác thất bại'));
    }
  },

  currentView: 'dashboard',

  switchView: function(view) {
    this.currentView = view || 'dashboard';
    this.updateUIStateMatrix();
  },

  updateUIStateMatrix: function() {
    // 0. Global Execution Controls Visibility (strictly Dashboard view only)
    const isDashboard = (this.currentView === 'dashboard' || this.currentView === 'overview');
    const globalControls = document.getElementById('global-execution-controls') || document.querySelector('.topbar-actions');
    if (globalControls) {
      globalControls.style.display = isDashboard ? '' : 'none';
    }
    const btnRunAll = document.getElementById('btn-run-all');
    if (btnRunAll) {
      btnRunAll.style.display = isDashboard ? '' : 'none';
    }
    const btnRunAllPhone = document.getElementById('btn-run-all-phone');
    if (btnRunAllPhone) {
      btnRunAllPhone.style.display = isDashboard ? '' : 'none';
    }
    const btnStopAll = document.getElementById('btn-stop-all');
    if (btnStopAll) {
      btnStopAll.style.display = isDashboard ? '' : 'none';
    }

    // 1. Overview Run/Stop All Capability Matrix
    const readyProfiles = (this.profiles || []).filter(p => p.status === 'READY' || p.status === 'IDLE' || p.is_connected);
    const readyPhoneProfiles = (this.profiles || []).filter(p => (p.status === 'READY' || p.is_connected) && String(p.device_type || '').toUpperCase() === 'PHONE');
    const runningProfiles = (this.profiles || []).filter(p => p.status === 'RUNNING' || p.is_running);
    const rows = (this.dashboardData && Array.isArray(this.dashboardData.rows)) ? this.dashboardData.rows : [];
    const hasActiveRuns = runningProfiles.length > 0 || rows.some(r => r.state === 'running' || r.armed);

    if (btnRunAll) {
      btnRunAll.disabled = (readyProfiles.length === 0);
    }
    if (btnRunAllPhone) {
      btnRunAllPhone.disabled = (readyPhoneProfiles.length === 0);
    }
    if (btnStopAll) {
      btnStopAll.disabled = (!hasActiveRuns);
    }

    // 2. Profile Details & Capability Matrix
    const hasProfile = !!(this.selectedProfileId && (this.profiles || []).some(p => p.id === this.selectedProfileId));
    const profileBtnIds = [
      'btn-view-screen',
      'btn-clone-ld',
      'btn-check-conn',
      'btn-add-account',
      'btn-assign-script'
    ];
    profileBtnIds.forEach(id => {
      const btn = document.getElementById(id);
      if (btn) btn.disabled = !hasProfile;
    });

    if (!hasProfile) {
      const nameEl = document.getElementById('detail-profile-name');
      if (nameEl) nameEl.innerText = 'Chưa chọn Hồ sơ';
      const descEl = document.getElementById('detail-profile-id-desc');
      if (descEl) descEl.innerText = 'Quét thiết bị để tạo Hồ sơ.';
      const badgeEl = document.getElementById('detail-profile-badge');
      if (badgeEl) {
        badgeEl.className = 'badge badge-neutral';
        badgeEl.innerHTML = '<span class="status-dot"></span>Chưa kết nối';
      }
      const typeBadge = document.getElementById('detail-profile-type-badge');
      if (typeBadge) {
        typeBadge.className = 'badge badge-neutral';
        typeBadge.innerText = '—';
      }
      ['detail-profile-type', 'detail-profile-serial', 'detail-profile-res', 'detail-profile-dpi'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.innerText = '—';
      });
      const farmTbody = document.getElementById('farm-accounts-tbody');
      if (farmTbody) {
        farmTbody.innerHTML = `
          <tr id="farm-accounts-empty-row">
            <td colspan="5" style="text-align: center; color: var(--text-muted); padding: 24px 16px; font-size: 12px;">
              Chưa có tài khoản Farm nào. Bấm '+ Thêm tài khoản Farm' để cấu hình.
            </td>
          </tr>
        `;
      }
      const defaultScriptsList = document.getElementById('profile-default-scripts-list');
      if (defaultScriptsList) {
        defaultScriptsList.innerHTML = `
          <div id="profile-default-scripts-empty" style="padding: 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
            Chưa gán kịch bản mặc định nào cho Profile này.
          </div>
        `;
      }
    }

    // 3. Script Studio Selection Capability Matrix
    const hasScript = !!(this.selectedScriptId && (this.scripts || []).some(s => s.id === this.selectedScriptId));
    const scriptBtnIds = [
      'btn-apply-script',
      'btn-dup-script',
      'btn-save-script',
      'btn-delete-script'
    ];
    scriptBtnIds.forEach(id => {
      const btn = document.getElementById(id);
      if (btn) btn.disabled = !hasScript;
    });

    const addBtns = document.querySelectorAll('#available-tasks-grid button, #available-tasks-list button');
    addBtns.forEach(btn => {
      btn.disabled = !hasScript;
      if (!hasScript) {
        btn.setAttribute('title', 'Tạo hoặc chọn Kịch bản trước.');
      } else {
        btn.removeAttribute('title');
      }
    });

    const schedElements = document.querySelectorAll('#studio-schedule-accordion input, #studio-schedule-accordion button, .schedule-column button');
    schedElements.forEach(el => {
      el.disabled = !hasScript;
    });

    if (hasScript) {
      this.updateGatherModeAvailability(false);
    }

    let schedNotice = document.getElementById('studio-sched-empty-notice');
    const schedBox = document.getElementById('studio-schedule-accordion');
    if (!hasScript) {
      if (schedBox) schedBox.style.opacity = '0.45';
      if (!schedNotice && schedBox && schedBox.parentNode) {
        schedNotice = document.createElement('div');
        schedNotice.id = 'studio-sched-empty-notice';
        schedNotice.style.cssText = 'padding: 8px 12px; font-size: 11.5px; color: var(--text-muted); background: rgba(0,0,0,0.25); border-radius: 4px; text-align: center; margin-bottom: 8px; border: 1px dashed var(--border-subtle);';
        schedNotice.innerText = 'Chọn hoặc tạo Kịch bản để cấu hình lịch.';
        schedBox.parentNode.insertBefore(schedNotice, schedBox);
      } else if (schedNotice) {
        schedNotice.style.display = 'block';
      }

      const titleEl = document.getElementById('studio-script-title');
      if (titleEl) titleEl.innerText = 'Chưa có Kịch bản';
      const titleSub = document.querySelector('#studio-script-title + p');
      if (titleSub) titleSub.innerText = 'Bấm + Mới để tạo Kịch bản.';

      const seqList = document.getElementById('studio-sequence-list');
      if (seqList && (!this.selectedScript || !this.selectedScript.tasks || this.selectedScript.tasks.length === 0)) {
        seqList.innerHTML = `
          <div id="studio-sequence-empty" style="padding: 32px 16px; text-align: center; color: var(--text-muted); font-size: 12.5px;">
            Chưa có kịch bản nào được chọn.<br>Bấm '+ Mới' để tạo kịch bản mới.
          </div>
        `;
      }
    } else {
      if (schedBox) schedBox.style.opacity = '1';
      if (schedNotice) schedNotice.style.display = 'none';
      const titleSub = document.querySelector('#studio-script-title + p');
      if (titleSub) titleSub.innerText = 'Các tác vụ chạy lần lượt từ trên xuống. Kéo ⋮⋮ để đổi thứ tự, bấm vào tác vụ để chỉnh tham số.';
    }
  },

  init: function() {
    console.log('[AOZApp] Initializing WebEngine Client...');

    this.bindDOMEvents();
    this.exposeGlobalBridgeWrappers();
    this.updateUIStateMatrix();

    // Check if QWebChannel transport is injected by Qt WebEngine
    if (typeof qt !== 'undefined' && qt.webChannelTransport) {
      new QWebChannel(qt.webChannelTransport, (channel) => {
        this.channel = channel;
        this.bridges = channel.objects;
        this.isBridgeConnected = true;
        console.log('[AOZApp] QWebChannel connected. Bridges:', Object.keys(this.bridges));

        this.setupBridgeSignals();
        this.loadInitialData();
        this.updateUIStateMatrix();
        this.askSavedSchedule('');
      });
    } else {
      console.warn('[AOZApp] Running in standalone web preview (no Qt WebChannel). Fallback mode active.');
      this.updateUIStateMatrix();
    }
  },

  setupBridgeSignals: function() {
    window.DeviceViewer?.connect(this.bridges.device_bridge);
    if (this.bridges.profile_bridge && this.bridges.profile_bridge.profilesChanged) {
      this.bridges.profile_bridge.profilesChanged.connect(() => {
        console.log('[AOZApp] Signal: profilesChanged');
        this.loadProfiles();
        this.loadDeviceInventory();
        this.refreshDashboard(false);
        if (this.currentOverrideAccountId) {
          this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
        }
      });
    }

    if (this.bridges.profile_bridge && this.bridges.profile_bridge.devicesChanged) {
      this.bridges.profile_bridge.devicesChanged.connect(() => {
        console.log('[AOZApp] Signal: devicesChanged');
        this.loadDeviceInventory();
        this.loadProfiles();
        this.refreshDashboard(false);
      });
    }

    if (this.bridges.profile_bridge && this.bridges.profile_bridge.cloneProgress) {
      this.bridges.profile_bridge.cloneProgress.connect((percent, statusText) => {
        console.log('[AOZApp] Signal: cloneProgress', percent, statusText);
        this.updateCloneProgressUI(percent, statusText);
      });
    }

    if (this.bridges.profile_bridge && this.bridges.profile_bridge.wifiFinished) {
      this.bridges.profile_bridge.wifiFinished.connect((json) => this.onWifiFinished(json));
    }
    if (this.bridges.profile_bridge && this.bridges.profile_bridge.cloneFinished) {
      this.bridges.profile_bridge.cloneFinished.connect((resJson) => {
        console.log('[AOZApp] Signal: cloneFinished', resJson);
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          const finishedName = res.new_name || (res.metadata && res.metadata.new_name) || res.instance_name || Object.keys(this.activeCloningTasks || {})[0];
          if (finishedName && this.activeCloningTasks && this.activeCloningTasks[finishedName]) {
            delete this.activeCloningTasks[finishedName];
          } else {
            this.activeCloningTasks = {};
          }
          if (typeof this.stopClonePolling === 'function' && Object.keys(this.activeCloningTasks || {}).length === 0) {
            this.stopClonePolling();
          }

          if (res.success) {
            if (typeof showToast === 'function') showToast(`Đã nhân bản và tạo Profile '${finishedName || 'mới'}' thành công!`);
            const targetId = res.new_profile_id || null;
            this.loadProfiles(targetId);
            if (targetId) {
              this.selectProfile(targetId);
            }
          } else if (res.status === 'BACKEND_GAP') {
            if (typeof showToast === 'function') showToast(`[Ghi nhận]: ${res.message}`);
            this.renderProfilesList();
            this.renderOverviewTable();
          } else {
            if (typeof showToast === 'function') showToast(`Lỗi nhân bản: ${res.message || 'Thất bại'}`);
          }
        } catch (e) {
          console.error('[AOZApp] Error parsing cloneFinished signal:', e);
          this.activeCloningTasks = {};
          this.renderProfilesList();
          this.renderOverviewTable();
        }
      });
    }

    if (this.bridges.dashboard_bridge && this.bridges.dashboard_bridge.dashboardUpdated) {
      this.bridges.dashboard_bridge.dashboardUpdated.connect(() => {
        console.log('[AOZApp] Signal: dashboardUpdated');
        this.refreshDashboard(false);
      });
    }

    if (this.bridges.script_bridge && this.bridges.script_bridge.scriptsChanged) {
      this.bridges.script_bridge.scriptsChanged.connect(() => {
        console.log('[AOZApp] Signal: scriptsChanged');
        // QtWebChannel may deliver the save reply before its change signal.
        if (this._pendingQuietScriptSignals > 0) {
          this._pendingQuietScriptSignals--;
          return;
        }
        this.loadScripts();
        if (this.selectedProfileId) {
          this.selectProfile(this.selectedProfileId);
        }
        if (this.currentOverrideAccountId) {
          this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
        }
        this.refreshDashboard(false);
      });
    }

    if (this.bridges.alert_bridge) {
      this.bridges.alert_bridge.testFinished.connect((json) => {
        const res = JSON.parse(json);
        document.getElementById('phone-alert-test').disabled = false;
        this.setPhoneAlertStatus(res.success ? 'Đã gửi. Điện thoại sẽ báo sau vài giây.' : res.error, res.success ? 'ok' : 'error');
      });
      this.bridges.alert_bridge.getAlertSettings((json) => this.renderPhoneAlerts(JSON.parse(json)));
    }

    if (this.bridges.execution_bridge && this.bridges.execution_bridge.logEmitted) {
      this.bridges.execution_bridge.logEmitted.connect((level, message, timestamp) => {
        this.appendLogEntry(level, message, timestamp);
      });
    }

    if (this.bridges.execution_bridge && this.bridges.execution_bridge.statusChanged) {
      this.bridges.execution_bridge.statusChanged.connect((statusJson) => {
        try {
          const status = JSON.parse(statusJson);
          this.updateExecutionStatus(status);
          this.loadProfiles();
          this.refreshDashboard(false);
          this.refreshSchedulerQueue();
        } catch (e) {
          console.error('[AOZApp] Error parsing statusJson:', e);
        }
      });
    }
  },

  loadInitialData: function() {
    this.loadAvailableTasks();
    if (this.bridges.profile_bridge && this.bridges.profile_bridge.syncDiscoveredClones) {
      this.bridges.profile_bridge.syncDiscoveredClones(() => {
        this.loadProfiles();
        this.refreshDashboard(false);
      });
    } else {
      this.loadProfiles();
      this.refreshDashboard(false);
    }
    this.loadScripts();
    this.refreshSchedulerQueue();
    this.renderAvailableTasksWarehouse();

    // Start Real-Time Farm Monitoring Dashboard countdown ticker and sync timer
    this.startDashboardTicker();
    this.startDashboardSyncTimer();

    // Background connection check to update online/offline status without user interaction
    if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.refreshDeviceStatus === 'function') {
      this.bridges.profile_bridge.refreshDeviceStatus(() => {
        this.loadProfiles();
        this.refreshDashboard(false);
      });

      // Periodic background auto-sync every 30s when idle
      if (!this._deviceStatusTimer) {
        this._deviceStatusTimer = setInterval(() => {
          const hasRunning = (this.profiles || []).some(p => p.status === 'RUNNING' || p.status === 'BUSY');
          const hasCloning = this.activeCloningTasks && Object.keys(this.activeCloningTasks).length > 0;
          if (!hasRunning && !hasCloning) {
            this.bridges.profile_bridge.refreshDeviceStatus(() => {
              this.loadProfiles();
              this.refreshDashboard(false);
            });
          }
        }, 30000);
      }
    }
  },

  // ===========================================================================
  // 1. AVAILABLE TASKS & WAREHOUSE
  // ===========================================================================

  loadAvailableTasks: function() {
    if (!this.bridges.task_bridge) return;
    this.bridges.task_bridge.getAvailableTasks((tasksJson) => {
      try {
        this.availableTasks = JSON.parse(tasksJson);
        console.log('[AOZApp] Loaded available tasks:', this.availableTasks.length);
        this.renderAvailableTasksWarehouse();
      } catch (e) {
        console.error('[AOZApp] Error parsing available tasks:', e);
      }
    });
  },

  renderAvailableTasksWarehouse: function() {
    const grid = document.getElementById('available-tasks-grid');
    if (!grid) return;
    if (!this.availableTasks || this.availableTasks.length === 0) {
      grid.innerHTML = '<div style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">Đang tải kho tác vụ...</div>';
      return;
    }

    grid.innerHTML = '';
    const filter = (this.taskWarehouseFilterText || '').toLowerCase().trim();

    // Set of task keys already present in currently selected script
    const currentScriptTasks = new Set();
    const isScriptSelected = !!this.selectedScript;
    if (isScriptSelected && Array.isArray(this.selectedScript.tasks)) {
      this.selectedScript.tasks.forEach(t => {
        if (t.task_key) currentScriptTasks.add(t.task_key);
      });
    }

    this.availableTasks.forEach(task => {
      if (task.user_addable === false) {
        return;
      }
      // Auto-hide tasks already present in currently selected script (only when a script is selected)
      if (isScriptSelected && currentScriptTasks.has(task.key)) {
        return;
      }

      const nameVi = task.name_vi || task.key;
      const descVi = task.description_vi || '';
      if (filter && !nameVi.toLowerCase().includes(filter) && !descVi.toLowerCase().includes(filter) && !task.key.toLowerCase().includes(filter)) {
        return;
      }

      const row = document.createElement('div');
      row.className = 'card-elevated available-task-row';

      const isAvailable = task.is_available !== false;

      let addBtnHtml;
      if (!isAvailable) {
        addBtnHtml = `<button class="btn btn-secondary btn-sm" style="flex-shrink: 0; white-space: nowrap; opacity: 0.6; cursor: not-allowed; background: rgba(148, 163, 184, 0.1); border-color: rgba(148, 163, 184, 0.25); color: var(--text-muted);" disabled title="Tác vụ đang phát triển, chưa thể thêm vào kịch bản.">Đang phát triển</button>`;
      } else if (isScriptSelected) {
        addBtnHtml = `<button class="btn btn-secondary btn-sm" style="flex-shrink: 0; white-space: nowrap;" onclick="AOZApp.addTaskToCurrentScript('${task.key}')">＋ Thêm</button>`;
      } else {
        addBtnHtml = `<button class="btn btn-secondary btn-sm" style="flex-shrink: 0; white-space: nowrap; opacity: 0.55; cursor: not-allowed;" disabled title="Tạo hoặc chọn Kịch bản trước.">＋ Thêm</button>`;
      }

      const devBadge = !isAvailable ? `<span style="margin-left: 6px; font-size: 10px; font-weight: normal; color: #f59e0b; background: rgba(245, 158, 11, 0.1); padding: 1px 6px; border-radius: 4px; border: 1px solid rgba(245, 158, 11, 0.25);">Đang phát triển</span>` : '';

      row.innerHTML = `
        <div class="task-icon-box" style="width: 26px; height: 26px; flex-shrink: 0; display: flex; align-items: center; justify-content: center;">
          ${this.getTaskIconSvg(task)}
        </div>
        <div style="min-width: 0; flex: 1; overflow: hidden;">
          <div style="font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--text-main); margin-bottom: 2px;">${nameVi}${devBadge}</div>
          <div style="font-size: 11px; color: var(--text-muted); line-height: 1.35; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;">${descVi}</div>
        </div>
        ${addBtnHtml}
      `;
      grid.appendChild(row);
    });

    this.updateUIStateMatrix();
  },

  filterAvailableTasks: function(keyword) {
    this.taskWarehouseFilterText = keyword;
    this.renderAvailableTasksWarehouse();
  },

  // ===========================================================================
  // 2. PROFILES & OVERVIEW
  // ===========================================================================

  loadProfiles: function(preferredProfileId = null) {
    if (!this.bridges.profile_bridge) return;
    if (preferredProfileId) {
      this.selectedProfileId = preferredProfileId;
    }
    this.bridges.profile_bridge.getProfiles((profilesJson) => {
      try {
        this.profiles = JSON.parse(profilesJson);
        console.log('[AOZApp] Loaded profiles:', this.profiles.length);

        // Auto-purge completed or expired cloning tasks
        if (this.activeCloningTasks) {
          const now = Date.now();
          const profileNames = new Set(this.profiles.map(p => (p.name || '').toLowerCase()));
          Object.keys(this.activeCloningTasks).forEach(name => {
            const task = this.activeCloningTasks[name];
            const isPersisted = profileNames.has(name.toLowerCase());
            const isExpired = task.startTime && (now - task.startTime > 60000);
            if (isPersisted || isExpired) {
              console.log(`[AOZApp] Purging active cloning task '${name}' (persisted=${isPersisted}, expired=${isExpired})`);
              delete this.activeCloningTasks[name];
            }
          });
        }

        this.renderOverviewTable();
        this.renderProfilesList();
        this.updateLogFilterProfiles();

        // Select currently selected, preferred, or first profile
        if (this.profiles.length > 0) {
          const exists = this.profiles.some(p => p.id === this.selectedProfileId);
          const targetId = exists ? this.selectedProfileId : this.profiles[0].id;
          this.selectProfile(targetId);
        } else {
          this.selectedProfileId = null;
          this.renderProfileEmptyDetail();
          this.updateUIStateMatrix();
        }
        this.refreshDashboard(false);
        this.updateUIStateMatrix();
      } catch (e) {
        console.error('[AOZApp] Error parsing profiles:', e);
      }
    });
  },

  refreshAllDeviceStatus: function() {
    if (typeof showToast === 'function') {
      showToast('Đang làm mới trạng thái thiết bị...');
    }
    if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.refreshDeviceStatus === 'function') {
      this.bridges.profile_bridge.refreshDeviceStatus(() => {
        this.loadProfiles();
        this.loadDeviceInventory();
        if (typeof showToast === 'function') {
          showToast('Đã đồng bộ trạng thái thiết bị thành công');
        }
      });
    } else {
      this.loadProfiles();
      this.loadDeviceInventory();
    }
  },

  renderOverviewTable: function(filterText) {
    const tbody = document.getElementById('overview-profiles-tbody');
    if (!tbody) return;

    const filter = (filterText !== undefined ? filterText : this.overviewFilterText).toLowerCase().trim();
    const filtered = this.profiles.filter(p => {
      if (!filter) return true;
      return (p.name && p.name.toLowerCase().includes(filter)) ||
             (p.device_id && p.device_id.toLowerCase().includes(filter)) ||
             (p.device_type && p.device_type.toLowerCase().includes(filter));
    });

    const activeCloneKeys = Object.keys(this.activeCloningTasks || {});

    // Update KPI counters
    const totalEl = document.getElementById('stat-total-profiles');
    if (totalEl) totalEl.innerText = this.profiles.length + activeCloneKeys.length;
    const totalDesc = document.getElementById('stat-total-profiles-desc');
    if (totalDesc) totalDesc.innerText = (this.profiles.length + activeCloneKeys.length) > 0 ? `${this.profiles.length + activeCloneKeys.length} thiết bị cấu hình` : 'Chưa có thiết bị';

    const readyCount = this.profiles.filter(p => p.status === 'READY' || p.is_connected).length;
    const readyEl = document.getElementById('stat-ready-count');
    if (readyEl) readyEl.innerText = readyCount;

    const runningCount = this.profiles.filter(p => p.status === 'RUNNING').length;
    const runningEl = document.getElementById('stat-running-count');
    if (runningEl) runningEl.innerText = runningCount;
    const runningDesc = document.getElementById('stat-running-desc');
    if (runningDesc) runningDesc.innerText = runningCount > 0 ? `${runningCount} tác vụ đang thực thi` : 'Không có tác vụ đang chạy';

    if (filtered.length === 0 && activeCloneKeys.length === 0) {
      tbody.innerHTML = `
        <tr id="overview-empty-row">
          <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 32px 16px;">
            ${this.profiles.length === 0 ? 'Chưa có Profile điều khiển nào. Nhấn Quét thiết bị để thêm.' : 'Không tìm thấy Profile nào phù hợp với từ khóa.'}
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = '';
    const sourceIdsBeingCloned = new Set(
      Object.values(this.activeCloningTasks || {}).map(t => t.sourceProfileId)
    );

    filtered.forEach(p => {
      const row = document.createElement('tr');
      const isLD = (p.device_type === 'LDPLAYER');
      const isBeingCloned = sourceIdsBeingCloned.has(p.id);
      const typeBadge = isLD
        ? '<span class="badge badge-info" style="font-size: 9.5px;">LDPlayer 9</span>'
        : '<span class="badge badge-warning" style="font-size: 9.5px;">Phone USB</span>';

      let statusBadge = '<span class="badge badge-neutral"><span class="status-dot"></span>Chưa kết nối</span>';
      if (isBeingCloned) {
        statusBadge = '<span class="badge badge-warning" style="background: rgba(245, 158, 11, 0.12); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.3);"><span class="status-dot yellow" style="background-color: #f59e0b;"></span>Tab đang bị sao chép</span>';
      } else if (p.status === 'READY' || p.is_connected) {
        statusBadge = '<span class="badge badge-success"><span class="status-dot green"></span>Sẵn sàng</span>';
      } else if (p.status === 'RUNNING') {
        statusBadge = '<span class="badge badge-info"><span class="status-dot blue"></span>Đang chạy</span>';
      } else if (p.status === 'BLOCKED') {
        statusBadge = '<span class="badge badge-danger"><span class="status-dot red"></span>Bị chặn / Lỗi</span>';
      }

      row.innerHTML = `
        <td>
          <div style="font-weight: 600; font-size: 13px;">${p.name}</div>
          <div style="font-size: 11px; color: var(--text-muted);">${typeBadge}</div>
        </td>
        <td>
          <div style="font-family: var(--font-mono); font-size: 12px;">${p.device_id || '—'}</div>
          <div style="font-size: 11px; color: var(--text-muted);">${p.resolution || '540x960'} (${p.dpi || 240} DPI)</div>
        </td>
        <td>
          <div style="font-weight: 500; font-size: 12.5px;">${p.account_count || 0} tài khoản</div>
        </td>
        <td>${statusBadge}</td>
        <td>
          <span class="badge badge-neutral" style="font-size: 10px;">Kế thừa mặc định</span>
        </td>
        <td style="text-align: right;">
          <div style="display: flex; gap: 6px; justify-content: flex-end;">
            <button class="btn btn-secondary btn-sm" onclick="AOZApp.checkSpecificProfileConnection('${p.id}')" title="Kiểm tra kết nối">
              <svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
            </button>
            <button class="btn btn-secondary btn-sm" onclick="AOZApp.goToProfileDetail('${p.id}')">Chi tiết</button>
          </div>
        </td>
      `;
      tbody.appendChild(row);
    });

    // Render active inline cloning tasks in overview table
    Object.values(this.activeCloningTasks || {}).forEach(task => {
      const row = document.createElement('tr');
      row.className = 'cloning-row';
      row.setAttribute('data-clone-name', task.newName);
      row.style.background = 'rgba(99, 102, 241, 0.06)';
      row.innerHTML = `
        <td>
          <div style="font-weight: 600; font-size: 13px; color: var(--accent);">${task.newName}</div>
          <div style="font-size: 11px; color: var(--text-muted);"><span class="badge badge-info" style="font-size: 9.5px;">LDPlayer 9</span> (Đang sao chép)</div>
        </td>
        <td>
          <div style="font-family: var(--font-mono); font-size: 12px; color: var(--text-muted);">Đang cấp phát...</div>
          <div style="font-size: 11px; color: var(--text-muted);">Sao chép từ máy ảo nguồn</div>
        </td>
        <td>
          <div style="font-weight: 500; font-size: 12.5px; color: var(--text-muted);">0 tài khoản</div>
        </td>
        <td>
          <div style="display: flex; flex-direction: column; gap: 4px; min-width: 140px;">
            <div style="display: flex; justify-content: space-between; font-size: 11px;">
              <span class="clone-row-status" style="color: var(--accent); font-weight: 600;">${task.statusText || 'Đang sao chép...'}</span>
              <span class="clone-row-percent" style="color: var(--accent); font-weight: 700;">${task.percent}%</span>
            </div>
            <div style="width: 100%; height: 6px; background: rgba(255,255,255,0.08); border-radius: 999px; overflow: hidden; border: 1px solid var(--border-subtle, rgba(255,255,255,0.1));">
              <div class="clone-row-bar" style="width: ${task.percent}%; height: 100%; background: var(--accent); transition: width 0.3s ease;"></div>
            </div>
          </div>
        </td>
        <td>
          <span class="badge badge-neutral" style="font-size: 10px;">Chờ hoàn tất</span>
        </td>
        <td style="text-align: right;">
          <span class="badge badge-neutral" style="font-size: 11px; color: var(--text-muted);">Đang thực hiện</span>
        </td>
      `;
      tbody.appendChild(row);
    });
  },

  filterOverviewProfiles: function(val) {
    this.overviewFilterText = val || '';
    this.renderOverviewTable(this.overviewFilterText);
  },

  goToProfileDetail: function(profileId) {
    if (typeof switchTab === 'function') {
      switchTab('profiles');
    }
    this.selectProfile(profileId);
  },

  renderProfilesList: function() {
    const container = document.getElementById('profiles-master-list');
    const countLabel = document.getElementById('profiles-count-label');
    const activeCloneKeys = Object.keys(this.activeCloningTasks || {});
    const totalCount = this.profiles.length + activeCloneKeys.length;
    if (countLabel) {
      countLabel.innerText = `Danh sách Profile (${totalCount})`;
    }
    if (!container) return;

    if (this.profiles.length === 0 && activeCloneKeys.length === 0) {
      container.innerHTML = `
        <div id="profiles-master-empty" style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
          Chưa có Profile điều khiển nào. Bấm 'Quét thiết bị mới' để thêm.
        </div>
      `;
      return;
    }

    container.innerHTML = '';
    const sourceIdsBeingCloned = new Set(
      Object.values(this.activeCloningTasks || {}).map(t => t.sourceProfileId)
    );

    this.profiles.forEach(p => {
      const isSelected = (p.id === this.selectedProfileId);
      const isLD = (p.device_type === 'LDPLAYER');
      const isBeingCloned = sourceIdsBeingCloned.has(p.id);
      const isConnected = Boolean(p.is_connected);
      const execStatus = (p.status || 'IDLE').toUpperCase();
      const isBlocked = (execStatus === 'BLOCKED');
      const isRunning = (execStatus === 'RUNNING');
      const isWaiting = (execStatus === 'WAITING');
      const item = document.createElement('div');
      item.className = `profile-card-item ${isSelected ? 'selected' : ''}`;
      item.setAttribute('data-profile-id', p.id);
      item.onclick = () => this.selectProfile(p.id);

      let statusColor = 'var(--text-muted)';
      let statusText = 'Offline';

      if (isConnected) {
        if (isBlocked) {
          statusColor = 'var(--color-danger, #ef4444)';
          statusText = 'Online · Khóa';
        } else if (isRunning) {
          statusColor = 'var(--color-success)';
          statusText = 'Online · Đang chạy';
        } else if (isWaiting) {
          statusColor = 'var(--color-info, #3b82f6)';
          statusText = 'Online · Chờ lịch';
        } else {
          statusColor = 'var(--color-success)';
          statusText = 'Online';
        }
      }

      const clonedSubtext = isBeingCloned 
        ? `<div style="font-size: 10.5px; color: var(--color-warning, #f59e0b); margin-top: 2px;">⚡ Tab đang bị sao chép</div>` 
        : '';
      const orphanSubtext = p.is_orphan 
        ? `<div style="font-size: 10px; color: var(--color-danger, #ef4444); margin-top: 2px;">⚠️ Máy ảo đã bị xóa khỏi LDPlayer</div>` 
        : '';

      const isAllowed = (p.enabled !== false) && !isBlocked;

      item.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px;">
          <div style="flex: 1; min-width: 0;">
            <div class="profile-card-title" title="Nhấp đúp để đổi tên" style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: text;">${p.name}</div>
            <div style="font-size: 11px; color: var(--text-secondary); margin-top: 1px; font-family: var(--font-mono);">${p.device_type || 'Thiết bị'} · ${p.device_id || '—'}</div>
            ${clonedSubtext}
            ${orphanSubtext}
          </div>
          <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0;">
            <span class="badge ${isLD ? 'badge-info' : 'badge-warning'}" style="font-size: 9.5px;">${isLD ? 'LDPlayer' : 'Phone'}</span>
            <button class="btn-card-action btn-delete-profile-item" title="Xóa Profile" onclick="event.stopPropagation(); AOZApp.confirmDeleteProfile('${p.id}')">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <polyline points="3 6 5 6 21 6"></polyline>
                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
              </svg>
            </button>
          </div>
        </div>
        <div class="profile-card-meta" style="display: flex; justify-content: space-between; align-items: center; margin-top: 7px; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.06);">
          <label class="profile-toggle-container" style="display: inline-flex; align-items: center; gap: 6px; cursor: pointer; user-select: none; font-size: 11px;" title="${isAllowed ? 'Đang Cho phép chạy (Bấm để Tạm khóa)' : 'Đang Tạm khóa (Bấm để Mở khóa & Cho phép chạy)'}" onclick="event.stopPropagation();">
            <span style="color: ${isAllowed ? '#89d8ba' : '#ffba9e'}; font-weight: 600;">Cho phép chạy:</span>
            <input type="checkbox" class="profile-run-toggle" data-profile-id="${p.id}" ${isAllowed ? 'checked' : ''} onchange="AOZApp.handleProfileToggleChange('${p.id}', this)" style="accent-color: var(--accent, #6366f1); cursor: pointer; width: 14px; height: 14px; margin: 0;">
            <span class="toggle-state-badge" style="font-size: 10px; font-weight: 700; color: ${isAllowed ? '#10b981' : '#f59e0b'};">${isAllowed ? 'ON' : 'OFF'}</span>
          </label>
          <div style="display: flex; align-items: center; gap: 5px; font-size: 11px; color: ${statusColor};">
            <span class="status-dot" style="background-color: ${statusColor};"></span>
            <span>${statusText}</span>
          </div>
        </div>
      `;

      const titleEl = item.querySelector('.profile-card-title');
      if (titleEl) {
        titleEl.ondblclick = (e) => {
          e.stopPropagation();
          this.startInlineRenameProfile(p.id, titleEl);
        };
      }

      container.appendChild(item);
    });

    // Render active inline cloning tasks in profile list
    Object.values(this.activeCloningTasks || {}).forEach(task => {
      const cloneCard = document.createElement('div');
      cloneCard.className = 'profile-card-item cloning-in-progress';
      cloneCard.setAttribute('data-clone-name', task.newName);
      cloneCard.style.cssText = 'border-left: 3px solid var(--accent, #6366f1); background: rgba(99, 102, 241, 0.08); padding: 10px 12px; margin-bottom: 6px; cursor: default;';
      cloneCard.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
          <span style="font-weight: 600; font-size: 13px; color: var(--text-main);">${task.newName}</span>
          <span class="clone-card-percent" style="font-size: 11px; color: var(--accent, #6366f1); font-weight: 700;">${task.percent}%</span>
        </div>
        <div style="background: rgba(255,255,255,0.08); border-radius: 999px; height: 6px; overflow: hidden; margin-bottom: 6px; border: 1px solid var(--border-subtle, rgba(255,255,255,0.1));">
          <div class="clone-card-bar" style="background: var(--accent, #6366f1); height: 100%; width: ${task.percent}%; transition: width 0.3s ease;"></div>
        </div>
        <div style="font-size: 11px; color: var(--text-muted); display: flex; justify-content: space-between; align-items: center;">
          <span class="clone-card-status">${task.statusText || 'Đang sao chép máy ảo...'}</span>
          <span class="status-dot blue" style="background-color: var(--accent, #6366f1);"></span>
        </div>
      `;
      container.appendChild(cloneCard);
    });
  },

  selectProfile: function(profileId) {
    this.selectedProfileId = profileId;

    // Update active highlight in master list
    document.querySelectorAll('#profiles-master-list .profile-card-item').forEach(el => {
      el.classList.toggle('selected', el.getAttribute('data-profile-id') === profileId);
    });

    this.updateUIStateMatrix();

    if (!this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.getProfile(profileId, (detailJson) => {
      try {
        const p = JSON.parse(detailJson);
        if (p.error) {
          console.error('[AOZApp] Error getProfile:', p.error);
          return;
        }
        this.renderProfileDetail(p);
      } catch (e) {
        console.error('[AOZApp] Error parsing profile detail:', e);
      }
    });
  },

  renderProfileDetail: function(p) {
    this.selectedProfile = p;
    const isLD = (p.device_type === 'LDPLAYER');

    const nameEl = document.getElementById('detail-profile-name');
    if (nameEl) nameEl.innerText = p.name || '—';

    const descEl = document.getElementById('detail-profile-id-desc');
    if (descEl) descEl.innerText = `Mã Profile: ${p.id} · Cổng ADB: ${p.device_id || '—'}`;

    const typeBadge = document.getElementById('detail-profile-type-badge');
    if (typeBadge) {
      typeBadge.className = `badge ${isLD ? 'badge-info' : 'badge-warning'}`;
      typeBadge.innerText = p.device_type || '—';
    }

    const badgeEl = document.getElementById('detail-profile-badge');
    if (badgeEl) {
      if (p.is_orphan) {
        badgeEl.className = 'badge badge-danger';
        badgeEl.innerHTML = '<span class="status-dot red"></span>Máy ảo đã xóa';
      } else if (p.status === 'READY' || p.is_connected) {
        badgeEl.className = 'badge badge-success';
        badgeEl.innerHTML = '<span class="status-dot green"></span>Sẵn sàng';
      } else if (p.status === 'RUNNING') {
        badgeEl.className = 'badge badge-info';
        badgeEl.innerHTML = '<span class="status-dot blue"></span>Đang chạy';
      } else if (p.status === 'BLOCKED') {
        badgeEl.className = 'badge badge-danger';
        badgeEl.innerHTML = '<span class="status-dot red"></span>Bị chặn / Lỗi';
      } else {
        badgeEl.className = 'badge badge-neutral';
        badgeEl.innerHTML = '<span class="status-dot"></span>Chưa kết nối';
      }
    }

    const typeEl = document.getElementById('detail-profile-type');
    if (typeEl) typeEl.innerText = isLD ? 'LDPlayer 9' : (p.device_type || 'Phone USB');

    const serialEl = document.getElementById('detail-profile-serial');
    if (serialEl) serialEl.innerText = p.device_id || '—';

    const resEl = document.getElementById('detail-profile-res');
    if (resEl) resEl.innerText = p.resolution || '540x960';

    const dpiEl = document.getElementById('detail-profile-dpi');
    if (dpiEl) dpiEl.innerText = p.dpi ? `${p.dpi} DPI` : '240 DPI';

    const btnClone = document.getElementById('btn-clone-ld');
    if (btnClone) btnClone.style.display = isLD ? 'inline-flex' : 'none';

    // Render Farm Accounts & Profile Default Scripts
    this.renderFarmAccountsTable(p.accounts || []);
    this.renderProfileDefaultScripts(p.profile_scripts || []);
    this.updateUIStateMatrix();
  },

  renderProfileEmptyDetail: function() {
    const nameEl = document.getElementById('detail-profile-name');
    if (nameEl) nameEl.innerText = 'Chưa chọn Hồ sơ';
    const descEl = document.getElementById('detail-profile-id-desc');
    if (descEl) descEl.innerText = 'Quét thiết bị để tạo Hồ sơ.';
    const typeBadge = document.getElementById('detail-profile-type-badge');
    if (typeBadge) typeBadge.innerText = '—';
    const serialEl = document.getElementById('detail-profile-serial');
    if (serialEl) serialEl.innerText = '—';
    const resEl = document.getElementById('detail-profile-res');
    if (resEl) resEl.innerText = '—';
    const dpiEl = document.getElementById('detail-profile-dpi');
    if (dpiEl) dpiEl.innerText = '—';
    this.renderFarmAccountsTable([]);
    this.renderProfileDefaultScripts([]);
    this.updateUIStateMatrix();
  },

  renderFarmAccountsTable: function(accounts) {
    const tbody = document.getElementById('farm-accounts-tbody');
    if (!tbody) return;

    if (!accounts || accounts.length === 0) {
      tbody.innerHTML = `
        <tr id="farm-accounts-empty-row">
          <td colspan="5" style="text-align: center; color: var(--text-muted); padding: 24px 16px; font-size: 12px;">
            Chưa có tài khoản Farm nào. Bấm '+ Thêm tài khoản Farm' để cấu hình.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = '';
    accounts.forEach(acc => {
      const row = document.createElement('tr');
      const credBadge = acc.credentialConfigured
        ? '<span class="badge badge-success" style="font-size: 10px;">✓ Đã lưu mã hóa</span>'
        : '<span class="badge badge-neutral" style="font-size: 10px;">Chưa có mật khẩu</span>';

      const activeBadge = acc.is_active !== false
        ? '<span class="badge badge-success" style="font-size: 10px;">Kích hoạt</span>'
        : '<span class="badge badge-neutral" style="font-size: 10px;">Tạm dừng</span>';
      const creationLabel = { PENDING: 'Chưa tạo', OPENING: 'Đang mở đầu' }[acc.creation_state];
      const creationBadge = creationLabel ? ` <span class="badge badge-warning" style="font-size: 10px;">${creationLabel}</span>` : '';

      row.innerHTML = `
        <td onclick="AOZApp.openAccountOverrideModal('${acc.id}')" style="cursor: pointer;">
          <div style="font-weight: 600; font-size: 13px;">${acc.account_name}</div>
        </td>
        <td onclick="AOZApp.openAccountOverrideModal('${acc.id}')" style="cursor: pointer;">
          <div style="font-family: var(--font-mono); font-size: 12px;">${acc.username || '—'}</div>
        </td>
        <td>${credBadge}</td>
        <td>${activeBadge}${creationBadge}</td>
        <td style="text-align: right; display: flex; gap: 6px; justify-content: flex-end;">
          <button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); AOZApp.openEditAccountModal('${acc.id}')" title="Chỉnh sửa tài khoản">✏ Chỉnh sửa</button>
          <button class="btn btn-secondary btn-sm" onclick="AOZApp.openAccountOverrideModal('${acc.id}')" title="Cấu hình kịch bản và tham số cho tài khoản này">⚙ Tùy biến</button>
          <button class="btn btn-secondary btn-sm" style="color: var(--color-danger); border-color: rgba(239, 68, 68, 0.3);" onclick="AOZApp.promptDeleteAccount('${acc.id}', '${acc.account_name}')">
            Xóa
          </button>
        </td>
      `;
      tbody.appendChild(row);
    });
  },

  renderProfileDefaultScripts: function(scripts) {
    const list = document.getElementById('profile-default-scripts-list');
    if (!list) return;

    if (!scripts || scripts.length === 0) {
      list.innerHTML = `
        <div id="profile-default-scripts-empty" style="padding: 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
          Chưa gán kịch bản mặc định nào cho Profile này.
        </div>
      `;
      return;
    }

    list.innerHTML = '';
    scripts.forEach((s, idx) => {
      const item = document.createElement('div');
      const isEnabled = (s.enabled !== false);
      item.className = 'card-elevated profile-script-item' + (!isEnabled ? ' script-disabled' : '');
      item.setAttribute('data-script-id', s.script_id);
      item.draggable = true;
      item.style.cssText = 'padding: 10px 14px; display: flex; justify-content: space-between; align-items: center;' + (!isEnabled ? ' opacity: 0.6;' : '');

      const isCustom = !!s.is_custom_schedule;
      const sourceBadge = isCustom
        ? '<span class="badge badge-warning" style="font-size: 10px;">Tùy chỉnh Profile</span>'
        : '<span class="badge badge-success" style="font-size: 10px;">Kế thừa Kịch bản</span>';

      const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
      let schedDesc = '';
      if (rawMode === 'GATHER') {
        schedDesc = 'Theo đoàn quân';
      } else if (rawMode === 'CRON' || (s.schedule_config && s.schedule_config.ui_mode === 'CRON')) {
        const times = (s.schedule_config && s.schedule_config.cron_times) ? s.schedule_config.cron_times.join(', ') : 'Khung giờ';
        schedDesc = `Giờ: ${times}`;
      } else {
        const interval = s.schedule_config ? (s.schedule_config.interval || s.schedule_config.repeat_hours * 60 || 60) : 60;
        const jitter = s.schedule_config && s.schedule_config.jitter !== undefined ? ` ±${s.schedule_config.jitter}m` : '';
        schedDesc = `Chu kỳ ${interval}m${jitter}`;
      }

      const autoSchedBadge = (s.auto_schedule_enabled === false)
        ? `<span class="badge badge-warning" style="font-size: 9.5px; margin-left: 4px;">Lịch: Tắt</span>`
        : '';

      item.innerHTML = `
        <div style="display: flex; align-items: center; gap: 10px;">
          <span class="drag-handle" style="color: var(--text-muted); cursor: grab;" title="Kéo để đổi thứ tự ưu tiên">⋮⋮</span>
          <span class="prof-script-num" style="font-weight: 700; color: var(--text-muted); font-size: 12px; min-width: 16px;">#${idx + 1}.</span>
          <div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <span style="font-weight: 600; font-size: 13px; cursor: pointer;" onclick="AOZApp.openProfileScheduleModal('${s.script_id}')">${s.name}</span>
              ${sourceBadge}
              ${schedDesc && schedDesc !== 'USER' ? `<span class="badge badge-neutral" style="font-size: 10px;">${schedDesc}</span>` : ''}${autoSchedBadge}
            </div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">
              ${s.task_count || 0} tác vụ · Tự động có hiệu lực trên mọi Tài khoản thuộc Profile
            </div>
          </div>
        </div>
        <div style="display: flex; align-items: center; gap: 8px;">
          <label class="switch" title="Bật/Tắt Kịch bản cho Profile này" onclick="event.stopPropagation();">
            <input type="checkbox" ${isEnabled ? 'checked' : ''} onchange="AOZApp.toggleProfileScript('${s.script_id}', this.checked)">
            <span class="slider"></span>
          </label>
          <button class="btn btn-secondary btn-sm" onclick="AOZApp.openProfileScheduleModal('${s.script_id}')">⚙ Lập lịch</button>
          <button class="btn btn-secondary btn-sm" style="color: var(--color-danger); border-color: rgba(239, 68, 68, 0.3);" onclick="AOZApp.removeScriptFromProfile('${s.script_id}', '${s.name}')">✕ Gỡ</button>
        </div>
      `;
      list.appendChild(item);
    });

    this.initProfileScriptsDragDrop();
  },

  initProfileScriptsDragDrop: function() {
    const container = document.getElementById('profile-default-scripts-list');
    if (!container) return;
    const items = container.querySelectorAll('.profile-script-item');
    let draggedItem = null;

    items.forEach(item => {
      item.addEventListener('dragstart', (e) => {
        if (e.target.closest('.switch') || e.target.tagName === 'BUTTON') {
          e.preventDefault();
          return;
        }
        draggedItem = item;
        item.style.opacity = '0.4';
        e.dataTransfer.effectAllowed = 'move';
      });
      item.addEventListener('dragend', () => {
        if (draggedItem) draggedItem.style.opacity = '1';
        draggedItem = null;
        items.forEach(it => it.classList.remove('drag-over'));
      });
      item.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        item.classList.add('drag-over');
      });
      item.addEventListener('dragleave', () => {
        item.classList.remove('drag-over');
      });
      item.addEventListener('drop', (e) => {
        e.preventDefault();
        item.classList.remove('drag-over');
        if (draggedItem && draggedItem !== item) {
          const allItems = Array.from(container.querySelectorAll('.profile-script-item'));
          const fromIdx = allItems.indexOf(draggedItem);
          const toIdx = allItems.indexOf(item);
          if (fromIdx < toIdx) {
            item.after(draggedItem);
          } else {
            item.before(draggedItem);
          }
          const reorderedIds = Array.from(container.querySelectorAll('.profile-script-item')).map(el => el.getAttribute('data-script-id'));
          AOZApp.reorderProfileScripts(reorderedIds);
        }
      });
    });
  },

  toggleProfileScript: function(scriptId, enabled) {
    if (!this.selectedProfileId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.setProfileScriptToggle(this.selectedProfileId, scriptId, enabled, (resJson) => {
      try {
        const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
        if (res.success) {
          if (typeof showToast === 'function') showToast(`Đã ${enabled ? 'BẬT' : 'TẮT'} kịch bản và lịch tự động cho cả máy!`);
          this.selectProfile(this.selectedProfileId);
        } else {
          if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Thao tác thất bại'));
        }
      } catch (e) {
        console.error('[AOZApp] toggleProfileScript error:', e);
      }
    });
  },

  reorderProfileScripts: function(reorderedIds) {
    if (!this.selectedProfileId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.reorderProfileScripts(this.selectedProfileId, JSON.stringify(reorderedIds), (resJson) => {
      try {
        const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
        if (res.success) {
          if (typeof showToast === 'function') showToast('Đã cập nhật thứ tự kịch bản Profile!');
          this.selectProfile(this.selectedProfileId);
        }
      } catch (e) {
        console.error('[AOZApp] reorderProfileScripts error:', e);
      }
    });
  },

  openProfileScheduleModal: function(scriptId) {
    if (!this.selectedProfileId) return;
    this.currentProfileScheduleScriptId = scriptId;
    const profile = (this.profiles || []).find(p => p.id === this.selectedProfileId);
    const pName = profile ? profile.name : 'Profile';

    this.bridges.profile_bridge.getProfile(this.selectedProfileId, (profJson) => {
      try {
        const pData = typeof profJson === 'string' ? JSON.parse(profJson) : profJson;
        this.selectedProfile = pData;
        const s = (pData.profile_scripts || []).find(it => it.script_id === scriptId);
        const sName = s ? s.name : 'Kịch bản';

        const titleEl = document.getElementById('prof-modal-title');
        if (titleEl) titleEl.innerText = `${pName} · ${sName}`;

        const sourceEl = document.getElementById('prof-modal-source-text');
        if (sourceEl) {
          const isCustom = s && s.is_custom_schedule;
          sourceEl.innerHTML = isCustom
            ? `<span style="color: var(--color-warning); font-weight: 700;">Tùy chỉnh Profile</span>`
            : `<span style="color: var(--color-success); font-weight: 700;">Kế thừa Kịch bản</span>`;
        }

        let mode = (s && s.schedule_mode ? s.schedule_mode : 'INTERVAL').toUpperCase();
        if (mode === 'USER') {
          mode = (s && s.schedule_config && s.schedule_config.ui_mode) ? s.schedule_config.ui_mode.toUpperCase() : 'INTERVAL';
        }
        this.setUnifiedScheduleModeUI('prof', mode);

        const cfg = (s && s.schedule_config) ? s.schedule_config : {};
        const intervalInp = document.getElementById('prof-override-interval-input');
        if (intervalInp) intervalInp.value = cfg.interval || (cfg.repeat_hours ? cfg.repeat_hours * 60 : 60);

        const jitterInp = document.getElementById('prof-override-jitter-input');
        if (jitterInp) jitterInp.value = cfg.jitter !== undefined ? cfg.jitter : 5;

        const cronPills = document.getElementById('prof-cron-pill-list');
        if (cronPills) {
          cronPills.innerHTML = '';
          const times = cfg.cron_times || ['08:00', '20:00'];
          times.forEach(t => {
            const pill = document.createElement('span');
            pill.className = 'badge badge-neutral cron-pill';
            pill.innerHTML = `${t} <span class="cron-pill-del" onclick="this.parentElement.remove()">✕</span>`;
            cronPills.appendChild(pill);
          });
        }

        const isAutoSched = (s && s.auto_schedule_enabled !== undefined) ? !!s.auto_schedule_enabled : true;
        this.renderProfModalAutoScheduleToggle(isAutoSched);

        if (typeof openModal === 'function') openModal('modal-profile-schedule');
      } catch (e) {
        console.error('[AOZApp] openProfileScheduleModal error:', e);
      }
    });
  },

  renderProfModalAutoScheduleToggle: function(isAutoSched) {
    const row = document.getElementById('prof-modal-auto-sched-row');
    if (!row) return;
    const checked = isAutoSched !== false;
    row.innerHTML = `
      <div>
        <div style="display: flex; align-items: center; gap: 8px;">
          <span style="font-weight: 600; font-size: 12.5px;">Tự động chạy theo lịch</span>
          <span id="prof-modal-auto-sched-badge" class="badge ${checked ? 'badge-success' : 'badge-neutral'}" style="font-size: 10px;">${checked ? 'BẬT' : 'TẮT'}</span>
        </div>
        <div style="font-size: 11px; color: var(--text-muted);">Khi tắt: Scheduler không tự kích hoạt (giữ nguyên cấu hình lịch)</div>
      </div>
      <label class="switch" title="Bật/Tắt tự động chạy theo lịch" onclick="event.stopPropagation();">
        <input type="checkbox" id="prof-modal-auto-sched-toggle" ${checked ? 'checked' : ''} onchange="AOZApp.onProfModalAutoScheduleChange(this.checked)">
        <span class="slider"></span>
      </label>
    `;
  },

  renderAccountAutoScheduleToggle: function(isAutoSched) {
    const row = document.getElementById('col3-auto-sched-row');
    if (!row) return;
    const checked = isAutoSched !== false;
    row.innerHTML = `
      <div>
        <div style="display: flex; align-items: center; gap: 8px;">
          <span style="font-weight: 600; font-size: 12.5px;">Tự động chạy theo lịch</span>
          <span id="col3-auto-sched-badge" class="badge ${checked ? 'badge-success' : 'badge-neutral'}" style="font-size: 10px;">${checked ? 'BẬT' : 'TẮT'}</span>
        </div>
        <div style="font-size: 11px; color: var(--text-muted);">Khi tắt: Scheduler không tự kích hoạt (giữ nguyên cấu hình lịch)</div>
      </div>
      <label class="switch" title="Bật/Tắt tự động chạy theo lịch cho tài khoản này" onclick="event.stopPropagation();">
        <input type="checkbox" id="col3-auto-sched-toggle" ${checked ? 'checked' : ''} onchange="AOZApp.onAccountAutoScheduleChange(this.checked)">
        <span class="slider"></span>
      </label>
    `;
  },

  onProfModalAutoScheduleChange: function(checked) {
    if (!this.selectedProfileId || !this.currentProfileScheduleScriptId || !this.bridges.profile_bridge) return;

    const scriptId = this.currentProfileScheduleScriptId;
    const isChecked = !!checked;

    // 1. Instantly re-render toggle row with template to ensure slider moves immediately in QtWebEngine
    this.renderProfModalAutoScheduleToggle(isChecked);

    // 2. Optimistically update local cache
    if (this.selectedProfile && this.selectedProfile.profile_scripts) {
      const s = this.selectedProfile.profile_scripts.find(it => it.script_id === scriptId);
      if (s) s.auto_schedule_enabled = isChecked;
    }

    this.bridges.profile_bridge.setProfileAutoScheduleToggle(
      this.selectedProfileId,
      scriptId,
      isChecked,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') {
              showToast(isChecked ? 'Đã bật tự động chạy theo lịch cho Profile!' : 'Đã tắt tự động chạy theo lịch cho Profile!');
            }
            this.selectProfile(this.selectedProfileId);
          } else {
            // Revert toggle and badge on failure using template re-render
            this.renderProfModalAutoScheduleToggle(!isChecked);
            if (this.selectedProfile && this.selectedProfile.profile_scripts) {
              const s = this.selectedProfile.profile_scripts.find(it => it.script_id === scriptId);
              if (s) s.auto_schedule_enabled = !isChecked;
            }
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Cập nhật thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] onProfModalAutoScheduleChange error:', e);
        }
      }
    );
  },

  onAccountAutoScheduleChange: function(checked) {
    if (!this.currentOverrideAccountId || !this.currentEffectiveScriptId || !this.bridges.profile_bridge) return;

    const scriptId = this.currentEffectiveScriptId;
    const isChecked = !!checked;

    // 1. Instantly re-render toggle row with template for immediate visual update
    this.renderAccountAutoScheduleToggle(isChecked);

    // 2. Mutate s.auto_schedule_enabled locally in this.currentEffectiveScripts
    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === scriptId);
    if (s) {
      s.auto_schedule_enabled = isChecked;
    }

    // 3. Update the script row badge synchronously
    const container = document.getElementById('account-effective-scripts-list');
    const scriptEl = container ? container.querySelector(`.acc-script-item[data-script-id="${scriptId}"]`) : null;
    const updateRowBadge = (enabled) => {
      if (!scriptEl) return;
      let rowBadge = scriptEl.querySelector('.acc-auto-sched-badge');
      if (!enabled) {
        if (!rowBadge) {
          const metaDiv = scriptEl.querySelector('.acc-script-title')?.nextElementSibling;
          if (metaDiv) {
            const badgeSpan = document.createElement('span');
            badgeSpan.className = 'badge badge-warning acc-auto-sched-badge';
            badgeSpan.style.cssText = 'font-size: 9px; padding: 1px 4px; margin-left: 4px;';
            badgeSpan.innerText = 'Lịch: Tắt';
            metaDiv.appendChild(badgeSpan);
          }
        }
      } else {
        if (rowBadge) rowBadge.remove();
      }
    };
    updateRowBadge(isChecked);

    this.bridges.profile_bridge.setAccountAutoScheduleToggle(
      this.currentOverrideAccountId,
      scriptId,
      isChecked,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') {
              showToast(isChecked ? 'Đã bật tự động chạy theo lịch cho tài khoản!' : 'Đã tắt tự động chạy theo lịch cho tài khoản!');
            }
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          } else {
            // Revert on failure using template re-render
            this.renderAccountAutoScheduleToggle(!isChecked);
            if (s) s.auto_schedule_enabled = !isChecked;
            updateRowBadge(!isChecked);
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Cập nhật thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] onAccountAutoScheduleChange error:', e);
        }
      }
    );
  },

  runScriptNow: function(scriptId, accountId) {
    if (!this.selectedProfileId || !this.bridges.execution_bridge) return;
    const targetAccId = accountId
      || this.selectedAccountId
      || (this.selectedDashboardAccounts && this.selectedDashboardAccounts[this.selectedProfileId])
      || '';
    if (!targetAccId) {
      if (typeof showToast === 'function') showToast('Cảnh báo: Chưa chọn tài khoản để chạy kịch bản.');
      return;
    }
    if (typeof showToast === 'function') showToast('Đang phát lệnh Chạy ngay...');
    this.bridges.execution_bridge.runNow(
      this.selectedProfileId,
      scriptId,
      targetAccId,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã xếp hàng Chạy ngay!');
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không thể chạy ngay'));
          }
        } catch (e) {
          console.error('[AOZApp] runScriptNow error:', e);
        }
      }
    );
  },

  saveProfileScheduleOverride: function() {
    if (!this.selectedProfileId || !this.currentProfileScheduleScriptId || !this.bridges.profile_bridge) return;
    const mode = this.getUnifiedScheduleMode('prof');
    let cfg = { mode: mode };

    if (mode === 'INTERVAL') {
      const interval = parseInt(document.getElementById('prof-override-interval-input')?.value || '60', 10);
      const jitter = parseInt(document.getElementById('prof-override-jitter-input')?.value || '5', 10);
      cfg.interval = interval;
      cfg.jitter = jitter;
    } else if (mode === 'GATHER') {
      const fallbackInp = document.querySelector('#prof-opt-gather input[type="number"]');
      cfg.fallback_minutes = parseInt(fallbackInp?.value || '60', 10);
    } else if (mode === 'CRON') {
      const pills = document.querySelectorAll('#prof-cron-pill-list .cron-pill');
      const times = Array.from(pills).map(p => p.textContent.replace('✕', '').trim()).filter(Boolean);
      cfg.cron_times = times;
    }

    // Persist current auto_schedule_enabled state alongside the schedule override
    const autoSchedToggle = document.getElementById('prof-modal-auto-sched-toggle');
    const autoSchedVal = autoSchedToggle ? !!autoSchedToggle.checked : true;
    this.bridges.profile_bridge.setProfileAutoScheduleToggle(
      this.selectedProfileId,
      this.currentProfileScheduleScriptId,
      autoSchedVal,
      () => {}
    );

    this.bridges.profile_bridge.setProfileScheduleOverride(
      this.selectedProfileId,
      this.currentProfileScheduleScriptId,
      mode,
      JSON.stringify(cfg),
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof closeModal === 'function') closeModal('modal-profile-schedule');
            if (typeof showToast === 'function') showToast('Đã lưu cấu hình lịch cho Profile!');
            this.selectProfile(this.selectedProfileId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không thể lưu lịch'));
          }
        } catch (e) {
          console.error('[AOZApp] saveProfileScheduleOverride error:', e);
        }
      }
    );
  },

  restoreProfileScheduleToDefault: function() {
    if (!this.selectedProfileId || !this.currentProfileScheduleScriptId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.resetProfileScheduleOverride(
      this.selectedProfileId,
      this.currentProfileScheduleScriptId,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof closeModal === 'function') closeModal('modal-profile-schedule');
            if (typeof showToast === 'function') showToast('Đã khôi phục lập lịch mặc định từ Kịch bản gốc!');
            this.selectProfile(this.selectedProfileId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Khôi phục thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] restoreProfileScheduleToDefault error:', e);
        }
      }
    );
  },

  // --- Account Override Modal (3 Columns) ---

  openAccountOverrideModal: function(accountId) {
    if (accountId && Array.isArray(this.profiles)) {
      const ownerProfile = this.profiles.find(p => Array.isArray(p.accounts) && p.accounts.some(a => a.id === accountId));
      if (ownerProfile) {
        this.selectedProfileId = ownerProfile.id;
      }
    }
    if (!this.selectedProfileId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile trước!');
      return;
    }
    const profile = (this.profiles || []).find(p => p.id === this.selectedProfileId);
    const pName = profile ? profile.name : '—';
    const profNameEl = document.getElementById('modal-profile-name');
    if (profNameEl) profNameEl.innerText = pName;

    this.currentOverrideAccountId = accountId;

    this.renderAccountOverrideCol1(accountId);

    if (typeof openModal === 'function') openModal('modal-override');

    this.loadAccountEffectiveScripts(accountId);
  },

  renderAccountOverrideCol1: function(selectedAccountId) {
    const list = document.getElementById('acc-override-list');
    if (!list) return;
    const profile = (this.profiles || []).find(p => p.id === this.selectedProfileId);
    const accounts = (profile && profile.accounts) ? profile.accounts : [];

    if (accounts.length === 0) {
      list.innerHTML = '<div style="padding: 16px; text-align: center; color: var(--text-muted); font-size: 12px;">Chưa có tài khoản Farm nào.</div>';
      return;
    }

    list.innerHTML = '';
    accounts.forEach(acc => {
      const isSel = (acc.id === selectedAccountId);
      const item = document.createElement('div');
      item.className = 'profile-card-item' + (isSel ? ' selected' : '');
      item.style.cssText = 'padding: 10px 14px; cursor: pointer; border-bottom: 1px solid var(--border-subtle); display: flex; flex-direction: column; gap: 2px;' + (isSel ? ' background-color: rgba(56, 189, 248, 0.12); border-left: 3px solid var(--color-primary);' : '');
      item.innerHTML = `
        <div style="font-weight: 600; font-size: 12.5px; color: ${isSel ? 'var(--color-primary)' : 'var(--text-main)'};">👤 ${acc.account_name}</div>
        <div style="font-size: 11px; color: var(--text-muted);">${acc.username || '—'}</div>
      `;
      item.onclick = () => {
        this.currentOverrideAccountId = acc.id;
        this.renderAccountOverrideCol1(acc.id);
        this.loadAccountEffectiveScripts(acc.id);
      };
      list.appendChild(item);
    });
  },

  loadAccountEffectiveScripts: function(accountId) {
    if (!this.selectedProfileId || !accountId || !this.bridges.profile_bridge) return;

    this.bridges.profile_bridge.getAccountEffectiveScripts(this.selectedProfileId, accountId, (resJson) => {
      try {
        const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
        if (!res.success) {
          if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không tải được danh sách kịch bản'));
          return;
        }

        this.currentEffectiveScripts = res.scripts || [];
        this.renderAccountEffectiveScriptsList(this.currentEffectiveScripts);

        if (this.currentEffectiveScripts.length > 0) {
          const currentSid = this.currentEffectiveScriptId;
          const exists = this.currentEffectiveScripts.some(s => s.script_id === currentSid);
          const targetSid = exists ? currentSid : this.currentEffectiveScripts[0].script_id;
          this.selectScriptInOverrideCol3(targetSid);
        } else {
          this.currentEffectiveScriptId = null;
          this.currentEffectiveTaskKey = null;
          this.renderAccountOverrideCol3Empty();
        }
      } catch (e) {
        console.error('[AOZApp] loadAccountEffectiveScripts error:', e);
      }
    });
  },

  renderAccountEffectiveScriptsList: function(scripts) {
    const container = document.getElementById('account-effective-scripts-list');
    if (!container) return;

    if (!scripts || scripts.length === 0) {
      container.innerHTML = `
        <div style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
          Chưa có kịch bản nào được gán cho tài khoản này.<br>
          Bấm <b>+ Gán kịch bản riêng</b> để thêm.
        </div>
      `;
      return;
    }

    container.innerHTML = '';
    scripts.forEach((s, idx) => {
      const isSelected = (s.script_id === this.currentEffectiveScriptId);
      const isScriptEnabled = (s.enabled !== false);

      const scriptItem = document.createElement('div');
      scriptItem.className = 'acc-script-item' + (isSelected ? ' selected' : '') + (!isScriptEnabled ? ' script-disabled' : '');
      scriptItem.setAttribute('data-script-id', s.script_id);
      scriptItem.draggable = true;

      const originBadge = s.origin_badge === 'Riêng tài khoản'
        ? '<span class="badge badge-info" style="font-size: 9px; padding: 1px 6px;">Riêng tài khoản</span>'
        : '<span class="badge badge-success" style="font-size: 9px; padding: 1px 6px;">Kế thừa Profile</span>';

      const schedSummaryBadge = s.schedule_source_badge === 'Tùy chỉnh'
        ? `<span class="badge badge-warning" style="font-size: 9px; padding: 1px 6px;">Tùy chỉnh</span>`
        : `<span class="badge badge-neutral" style="font-size: 9px; padding: 1px 6px;">${s.schedule_source_badge || 'Kế thừa'}</span>`;

      const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
      let modeText = '';
      if (rawMode === 'GATHER') {
        modeText = 'Đoàn quân thu gom';
      } else if (rawMode === 'CRON' || (s.schedule_config && s.schedule_config.ui_mode === 'CRON')) {
        modeText = 'Khung giờ';
      } else {
        const interval = s.schedule_config ? (s.schedule_config.interval || s.schedule_config.repeat_hours * 60 || 60) : 60;
        modeText = `Chu kỳ: ${interval} phút`;
      }

      const autoSchedBadge = (s.auto_schedule_enabled === false)
        ? `<span class="badge badge-warning acc-auto-sched-badge" style="font-size: 9px; padding: 1px 4px; margin-left: 4px;">Lịch: Tắt</span>`
        : '';

      const hasAnyTaskEnabled = (Array.isArray(s.tasks) && s.tasks.some(t => t.enabled !== false));
      const allTasksOffBadge = (!hasAnyTaskEnabled && isScriptEnabled)
        ? `<span class="badge badge-danger acc-all-tasks-off-badge" style="font-size: 9px; padding: 1px 4px; margin-left: 4px;" title="Tất cả tác vụ đều tắt - Kịch bản không thể chạy">Tất cả tác vụ đều tắt</span>`
        : '';

      const legacyWarningBadge = (s.execution_status === 'BLOCKED_UNASSIGNED_PROFILE')
        ? `<span class="badge badge-danger acc-unrunnable-badge" style="font-size: 9px; padding: 1px 4px; margin-left: 4px;" title="${s.warning_message || 'Kịch bản chưa được gán trên Profile nên sẽ không được chạy ngầm theo lịch.'}">Không thực thi (Chưa gán Profile)</span>`
        : '';

      const header = document.createElement('div');
      header.className = 'acc-script-header';
      header.onclick = () => this.selectScriptInOverrideCol3(s.script_id);
      header.innerHTML = `
        <span class="drag-handle" title="Kéo để đổi thứ tự chạy Kịch bản">⋮⋮</span>
        <span class="acc-script-num" style="font-weight: 700; color: var(--text-muted); font-size: 12px; min-width: 16px;">${idx + 1}.</span>
        <div class="acc-script-info">
          <div class="acc-script-title" title="${s.name}">${s.name}</div>
          <div class="acc-script-meta">
            ${originBadge}
            ${schedSummaryBadge}
            ${modeText && modeText !== 'USER' ? `<span> · ${modeText}</span>` : ''}
            ${autoSchedBadge}
            ${allTasksOffBadge}
            ${legacyWarningBadge}
          </div>
          ${s.wait_reason ? `<div class="acc-wait" title="${this.escapeHtml(s.wait_reason)}">${this.escapeHtml(s.wait_reason)}</div>` : ''}
        </div>
        <div class="acc-script-actions">
          <label class="switch" onclick="event.stopPropagation();" title="Bật/Tắt Kịch bản cho tài khoản này">
            <input type="checkbox" ${isScriptEnabled ? 'checked' : ''} onchange="AOZApp.toggleAccountScript('${s.script_id}', this.checked)">
            <span class="slider"></span>
          </label>
        </div>
      `;
      scriptItem.appendChild(header);

      // Outside the task list: that one is hidden once the finished script is switched off.
      (s.tasks || []).filter(t => t.finished).forEach(t => {
        const row = document.createElement('div');
        row.className = 'acc-finished-task';
        row.style.cssText = 'display:flex; align-items:center; justify-content:space-between; gap:8px; padding:4px 12px; font-size:11px;';
        const label = document.createElement('span');
        label.textContent = `✓ ${this.getTaskDisplayName(t)}: đã xong`;
        const again = document.createElement('button');
        again.className = 'btn btn-secondary btn-sm';
        again.textContent = 'Chạy lại';
        again.title = 'Cho tác vụ này chạy lại trên tài khoản này và bật lại kịch bản';
        again.onclick = (e) => {
          e.stopPropagation();
          again.disabled = true;
          this.restartCityTask(s.script_id, t.task_key);
        };
        row.append(label, again);
        scriptItem.appendChild(row);
      });

      const tasksContainer = document.createElement('div');
      tasksContainer.className = 'acc-script-tasks-container';
      tasksContainer.id = `tasks-container-script-${s.script_id}`;
      tasksContainer.style.display = (isSelected && isScriptEnabled) ? 'flex' : 'none';

      (s.tasks || []).forEach((t, tIdx) => {
        const isTaskSelected = (isSelected && t.task_key === this.currentEffectiveTaskKey);
        const taskRow = document.createElement('div');
        taskRow.className = 'acc-task-row' + (isTaskSelected ? ' selected' : '');
        taskRow.setAttribute('data-task-key', t.task_key);
        taskRow.onclick = (e) => {
          e.stopPropagation();
          this.selectTaskInOverrideCol3(s.script_id, t.task_key);
        };

        const hasUserParams = this.taskHasUserParameters(t.task_key);
        const conditions = window.TaskConfigRenderer?.conditionSummary?.(t.config || {}) || '';
        const under = [conditions, t.skip_reason && `Lượt trước bỏ qua: ${t.skip_reason}`].filter(Boolean).join(' · ');
        const taskBadge = !hasUserParams && !t.has_config_override
          ? '<span class="badge badge-neutral" style="font-size: 9px; padding: 1px 4px;">Tự động</span>'
          : (t.has_config_override
            ? '<span class="badge badge-warning" style="font-size: 9px; padding: 1px 4px;">Tùy chỉnh</span>'
            : '<span class="badge badge-neutral" style="font-size: 9px; padding: 1px 4px;">Kế thừa</span>');

        const taskDisplayName = this.getTaskDisplayName(t);

        taskRow.innerHTML = `
          <div>
            <div class="acc-task-title" style="display: flex; align-items: center; gap: 6px;">
              <span class="acc-task-prefix">↳ ${idx + 1}.${tIdx + 1}</span>
              <span title="${t.task_key}">${taskDisplayName}</span>
              ${taskBadge}
            </div>
            <div style="font-size: 10.5px; color: var(--text-muted);" title="${this.escapeHtml(under)}">${this.escapeHtml(under) || 'Cấu hình tác vụ'}</div>
          </div>
          <label class="switch" onclick="event.stopPropagation();" title="Bật/Tắt tác vụ này">
            <input type="checkbox" ${t.enabled !== false ? 'checked' : ''} onchange="AOZApp.toggleAccountTask('${s.script_id}', '${t.task_key}', this.checked)">
            <span class="slider"></span>
          </label>
        `;
        tasksContainer.appendChild(taskRow);
      });

      scriptItem.appendChild(tasksContainer);
      container.appendChild(scriptItem);
    });

    this.initAccountScriptsDragDrop();
  },

  initAccountScriptsDragDrop: function() {
    const container = document.getElementById('account-effective-scripts-list');
    if (!container) return;
    const items = container.querySelectorAll('.acc-script-item');
    let draggedItem = null;

    items.forEach(item => {
      item.addEventListener('dragstart', (e) => {
        if (e.target.closest('.acc-task-row') || e.target.closest('.switch')) {
          e.preventDefault();
          return;
        }
        draggedItem = item;
        item.style.opacity = '0.4';
        e.dataTransfer.effectAllowed = 'move';
      });
      item.addEventListener('dragend', () => {
        if (draggedItem) draggedItem.style.opacity = '1';
        draggedItem = null;
        items.forEach(it => it.classList.remove('drag-over'));
      });
      item.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        item.classList.add('drag-over');
      });
      item.addEventListener('dragleave', () => {
        item.classList.remove('drag-over');
      });
      item.addEventListener('drop', (e) => {
        e.preventDefault();
        item.classList.remove('drag-over');
        if (draggedItem && draggedItem !== item) {
          const allItems = Array.from(container.querySelectorAll('.acc-script-item'));
          const fromIdx = allItems.indexOf(draggedItem);
          const toIdx = allItems.indexOf(item);
          if (fromIdx < toIdx) {
            item.after(draggedItem);
          } else {
            item.before(draggedItem);
          }
          const reorderedIds = Array.from(container.querySelectorAll('.acc-script-item')).map(el => el.getAttribute('data-script-id'));
          AOZApp.reorderAccountScripts(reorderedIds);
        }
      });
    });
  },

  restartCityTask: function(scriptId, taskKey) {
    const accountId = this.currentOverrideAccountId;
    if (!accountId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.restartCityTask(accountId, scriptId, taskKey, (resJson) => {
      const res = JSON.parse(resJson);
      if (typeof showToast === 'function') {
        showToast(res.success ? (res.scheduled ? 'Đã cho chạy lại ngay.' : 'Đã cho chạy lại. Tác vụ sẽ chạy ở lượt tới.')
          : 'Lỗi: ' + res.error);
      }
      this.loadAccountEffectiveScripts(accountId);
    });
  },

  toggleAccountScript: function(scriptId, enabled) {
    if (!this.selectedProfileId || !this.currentOverrideAccountId || !this.bridges.profile_bridge) return;

    const container = document.getElementById('account-effective-scripts-list');
    const scriptEl = container ? container.querySelector(`.acc-script-item[data-script-id="${scriptId}"]`) : null;
    if (scriptEl) {
      if (!enabled) {
        scriptEl.classList.add('script-disabled');
        const tc = scriptEl.querySelector('.acc-script-tasks-container');
        if (tc) tc.style.display = 'none';
      } else {
        scriptEl.classList.remove('script-disabled');
        container.querySelectorAll('.acc-script-item').forEach(it => {
          if (it === scriptEl) {
            it.classList.add('selected');
            const tc = it.querySelector('.acc-script-tasks-container');
            if (tc) tc.style.display = 'flex';
          } else {
            it.classList.remove('selected');
            const tc = it.querySelector('.acc-script-tasks-container');
            if (tc) tc.style.display = 'none';
          }
        });
      }
    }

    this.bridges.profile_bridge.setAccountScriptToggle(
      this.currentOverrideAccountId,
      scriptId,
      enabled,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') {
              showToast(enabled ? `Đã BẬT kịch bản và lịch tự động của nó cho tài khoản này.` : `Đã TẮT kịch bản và lịch tự động. Cài đặt tác vụ con vẫn được giữ.`);
            }
            const s = (this.currentEffectiveScripts || []).find(it => it.script_id === scriptId);
            if (s) s.enabled = enabled;
            if (this.currentOverrideAccountId) {
              this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
            }
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không thể lưu trạng thái'));
          }
        } catch (e) {
          console.error('[AOZApp] toggleAccountScript error:', e);
        }
      }
    );
  },

  toggleAccountTask: function(scriptId, taskKey, enabled) {
    if (!this.selectedProfileId || !this.currentOverrideAccountId || !this.bridges.profile_bridge) return;

    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === scriptId);
    const t = s ? (s.tasks || []).find(it => it.task_key === taskKey) : null;
    const currentCfg = (t && t.override_config) ? t.override_config : {};

    this.bridges.profile_bridge.setAccountTaskOverride(
      this.currentOverrideAccountId,
      scriptId,
      taskKey,
      enabled,
      JSON.stringify(currentCfg),
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (t) t.enabled = enabled;
            if (typeof showToast === 'function') showToast(`Đã ${enabled ? 'BẬT' : 'TẮT'} tác vụ '${taskKey}'!`);
            if (this.currentOverrideAccountId) {
              this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
            }
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không thể lưu trạng thái tác vụ'));
          }
        } catch (e) {
          console.error('[AOZApp] toggleAccountTask error:', e);
        }
      }
    );
  },

  reorderAccountScripts: function(reorderedIds) {
    if (!this.currentOverrideAccountId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.reorderAccountScripts(
      this.currentOverrideAccountId,
      JSON.stringify(reorderedIds),
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã cập nhật thứ tự kịch bản tài khoản!');
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          }
        } catch (e) {
          console.error('[AOZApp] reorderAccountScripts error:', e);
        }
      }
    );
  },

  selectScriptInOverrideCol3: function(scriptId) {
    this.currentEffectiveScriptId = scriptId;
    this.currentEffectiveTaskKey = null;

    const container = document.getElementById('account-effective-scripts-list');
    if (container) {
      container.querySelectorAll('.acc-script-item').forEach(it => {
        const sid = it.getAttribute('data-script-id');
        const tc = it.querySelector('.acc-script-tasks-container');
        const isOff = it.classList.contains('script-disabled');
        if (sid === scriptId) {
          it.classList.add('selected');
          if (tc) tc.style.display = isOff ? 'none' : 'flex';
        } else {
          it.classList.remove('selected');
          if (tc) tc.style.display = 'none';
        }
      });
      container.querySelectorAll('.acc-task-row').forEach(tr => tr.classList.remove('selected'));
    }

    const col3Script = document.getElementById('col3-script-settings');
    const col3Task = document.getElementById('col3-task-settings');
    const resetAction = document.getElementById('account-script-reset-action');
    if (col3Script) col3Script.style.display = 'flex';
    if (col3Task) col3Task.style.display = 'none';
    if (resetAction) resetAction.style.display = 'flex';

    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === scriptId);
    if (!s) return;

    const nameEl = document.getElementById('col3-script-name');
    if (nameEl) nameEl.innerText = s.name;

    const badgeEl = document.getElementById('col3-script-badge');
    if (badgeEl) {
      badgeEl.innerText = s.origin_badge || 'Kế thừa Profile';
      badgeEl.className = s.origin_badge === 'Riêng tài khoản' ? 'badge badge-info' : 'badge badge-success';
    }

    const srcBadge = document.getElementById('col3-sched-source-badge');
    if (srcBadge) {
      srcBadge.innerText = s.schedule_source_badge || 'Kế thừa Profile';
      srcBadge.style.color = s.schedule_source_badge === 'Tùy chỉnh' ? 'var(--color-warning)' : 'var(--color-success)';
    }

    const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
    let schedSummary = '';
    if (rawMode === 'GATHER') {
      schedSummary = 'Theo đoàn quân thu gom';
    } else if (rawMode === 'CRON' || (s.schedule_config && s.schedule_config.ui_mode === 'CRON')) {
      const times = (s.schedule_config && s.schedule_config.cron_times) ? s.schedule_config.cron_times.join(', ') : '09:00, 21:00';
      schedSummary = `Khung giờ cố định: ${times}`;
    } else {
      const interval = s.schedule_config ? (s.schedule_config.interval || s.schedule_config.repeat_hours * 60 || 60) : 60;
      const jitter = s.schedule_config && s.schedule_config.jitter !== undefined ? ` (±${s.schedule_config.jitter}m)` : '';
      schedSummary = `Chu kỳ ${interval} phút${jitter}`;
    }
    const summaryText = document.getElementById('col3-sched-summary-text');
    if (summaryText) summaryText.innerText = schedSummary;

    let uiMode = rawMode;
    if (uiMode === 'USER') {
      uiMode = (s.schedule_config && s.schedule_config.ui_mode) ? s.schedule_config.ui_mode.toUpperCase() : 'INTERVAL';
    }
    this.setUnifiedScheduleModeUI('acc', uiMode);
    const intervalInp = document.getElementById('input-override-interval');
    if (intervalInp) intervalInp.value = s.schedule_config?.interval || (s.schedule_config?.repeat_hours ? s.schedule_config.repeat_hours * 60 : 60);
    const jitterInp = document.getElementById('input-override-jitter');
    if (jitterInp) jitterInp.value = s.schedule_config?.jitter !== undefined ? s.schedule_config.jitter : 5;
    const isAutoSched = (s.auto_schedule_enabled !== undefined) ? !!s.auto_schedule_enabled : true;
    this.renderAccountAutoScheduleToggle(isAutoSched);

    if (window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
      window.ScheduleEditor.updateAvailability('acc', s, false);
    }

    if (s.has_schedule_override) {
      this.enableCustomSchedule();
    } else {
      this.closeCustomScheduleEditor();
    }
  },

  enableCustomSchedule: function() {
    const summary = document.getElementById('col3-inherited-summary');
    const editor = document.getElementById('col3-custom-schedule-editor');
    if (summary) summary.style.display = 'none';
    if (editor) editor.style.display = 'flex';
    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === this.currentEffectiveScriptId);
    if (s && window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
      window.ScheduleEditor.updateAvailability('acc', s, false);
    }
  },

  closeCustomScheduleEditor: function() {
    const summary = document.getElementById('col3-inherited-summary');
    const editor = document.getElementById('col3-custom-schedule-editor');
    if (summary) summary.style.display = 'flex';
    if (editor) editor.style.display = 'none';
  },

  saveCustomSchedule: function() {
    if (!this.currentOverrideAccountId || !this.currentEffectiveScriptId || !this.bridges.profile_bridge) return;
    const mode = this.getUnifiedScheduleMode('acc');
    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === this.currentEffectiveScriptId);
    if (mode === 'GATHER') {
      const hasGather = (s && Array.isArray(s.tasks)) ? s.tasks.some(t => this.isGatherTask(t)) : false;
      if (!hasGather) {
        if (typeof showToast === 'function') {
          showToast('Kịch bản không có tác vụ thu gom ngoài thành, không thể chọn chế độ Theo đoàn quân thu gom!', 'error');
        }
        return;
      }
    }
    let cfg = { mode: mode };

    if (mode === 'INTERVAL') {
      cfg.interval = parseInt(document.getElementById('input-override-interval')?.value || '120', 10);
      cfg.jitter = parseInt(document.getElementById('input-override-jitter')?.value || '5', 10);
    } else if (mode === 'GATHER') {
      cfg.fallback_minutes = parseInt(document.getElementById('input-acc-gather-fallback')?.value || '60', 10);
    } else if (mode === 'CRON') {
      const pills = document.querySelectorAll('#acc-cron-pill-list .cron-pill');
      cfg.cron_times = Array.from(pills).map(p => p.textContent.replace('✕', '').trim()).filter(Boolean);
    }

    // Persist current auto_schedule_enabled state alongside the account schedule override
    const autoSchedToggle = document.getElementById('col3-auto-sched-toggle');
    const autoSchedVal = autoSchedToggle ? !!autoSchedToggle.checked : true;
    this.bridges.profile_bridge.setAccountAutoScheduleToggle(
      this.currentOverrideAccountId,
      this.currentEffectiveScriptId,
      autoSchedVal,
      () => {}
    );

    this.bridges.profile_bridge.setAccountScheduleOverride(
      this.currentOverrideAccountId,
      this.currentEffectiveScriptId,
      mode,
      JSON.stringify(cfg),
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã lưu lịch riêng cho tài khoản!');
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Lưu thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] saveCustomSchedule error:', e);
        }
      }
    );
  },

  resetAccountScheduleOverride: function() {
    if (!this.currentOverrideAccountId || !this.currentEffectiveScriptId || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.resetAccountScheduleOverride(
      this.currentOverrideAccountId,
      this.currentEffectiveScriptId,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã khôi phục lập lịch kế thừa từ Profile/Kịch bản!');
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Khôi phục thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] resetAccountScheduleOverride error:', e);
        }
      }
    );
  },

  revertCustomSchedule: function() {
    this.resetAccountScheduleOverride();
  },

  selectTaskInOverrideCol3: function(scriptId, taskKey) {
    this.currentEffectiveScriptId = scriptId;
    this.currentEffectiveTaskKey = taskKey;

    const container = document.getElementById('account-effective-scripts-list');
    if (container) {
      container.querySelectorAll('.acc-task-row').forEach(tr => {
        const k = tr.getAttribute('data-task-key');
        const parentSid = tr.closest('.acc-script-item')?.getAttribute('data-script-id');
        if (parentSid === scriptId && k === taskKey) {
          tr.classList.add('selected');
        } else {
          tr.classList.remove('selected');
        }
      });
    }

    const col3Script = document.getElementById('col3-script-settings');
    const col3Task = document.getElementById('col3-task-settings');
    const resetAction = document.getElementById('account-script-reset-action');
    if (col3Script) col3Script.style.display = 'none';
    if (col3Task) col3Task.style.display = 'flex';
    if (resetAction) resetAction.style.display = 'none';

    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === scriptId);
    const t = s ? (s.tasks || []).find(it => it.task_key === taskKey) : null;
    if (!t) return;

    const nameEl = document.getElementById('col3-task-name');
    if (nameEl) nameEl.innerText = this.getTaskDisplayName(t || taskKey);

    const badgeEl = document.getElementById('col3-task-badge');
    const srcBadge = document.getElementById('col3-task-source-badge');
    const isCustom = t.has_config_override;
    const badgeText = t.badge_source || (isCustom ? 'Tùy chỉnh' : 'Kế thừa Kịch bản');

    const renderer = window.TaskConfigRenderer;
    const ownConditions = (config) => Object.keys(config || {}).some(k => k.startsWith('cond_'));
    const formExtra = {
      conditionSource: ownConditions(t.override_config) ? 'Tùy chỉnh' : (ownConditions(t.profile_override_config) ? 'Kế thừa Profile' : 'Kế thừa Kịch bản'),
      monsterNote: t.monster_note,
    };

    const applyParameterMode = (schema) => {
      const known = schema || (this.taskSchemas && this.taskSchemas[taskKey]);
      const hasUserParams = this.taskHasUserParameters(taskKey, schema) || !!renderer?.hasConditions?.(known);
      const summary = document.getElementById('col3-task-inherited-summary');
      const editor = document.getElementById('col3-task-editor-container');
      const automaticCard = document.getElementById('col3-task-automatic-card');

      if (!hasUserParams) {
        if (summary) summary.style.display = 'none';
        if (editor) editor.style.display = 'none';
        if (automaticCard) automaticCard.style.display = 'block';
        if (badgeEl) {
          badgeEl.innerText = 'Tự động';
          badgeEl.className = 'badge badge-info';
        }
        if (srcBadge) {
          srcBadge.innerText = 'Tự động';
          srcBadge.style.color = 'var(--color-primary)';
        }
        return false;
      }

      if (automaticCard) automaticCard.style.display = 'none';
      if (badgeEl) {
        badgeEl.innerText = badgeText;
        badgeEl.className = isCustom ? 'badge badge-warning' : 'badge badge-success';
      }
      if (srcBadge) {
        srcBadge.innerText = badgeText;
        srcBadge.style.color = isCustom ? 'var(--color-warning)' : 'var(--color-success)';
      }
      if (isCustom) this.enableCustomTaskOverride();
      else this.closeCustomTaskOverride();
      return true;
    };

    if (badgeEl) {
      badgeEl.innerText = badgeText;
      badgeEl.className = isCustom ? 'badge badge-warning' : 'badge badge-success';
    }
    if (srcBadge) {
      srcBadge.innerText = badgeText;
      srcBadge.style.color = isCustom ? 'var(--color-warning)' : 'var(--color-success)';
    }

    const updateTaskSummaryText = (schema) => {
      const summaryTextEl = document.getElementById('col3-task-summary-text');
      if (!summaryTextEl) return;
      if (window.TaskConfigRenderer && typeof window.TaskConfigRenderer.formatSummary === 'function') {
        summaryTextEl.innerText = window.TaskConfigRenderer.formatSummary(schema, t.config || {})
          + (t.monster_note && t.config?.auto_level ? `\n• ${t.monster_note}` : '');
      }
    };

    const renderDynamicForm = (schema) => {
      updateTaskSummaryText(schema);
      const hasUserParams = applyParameterMode(schema);
      const dynContainer = document.getElementById('col3-task-dynamic-form');
      if (!hasUserParams) {
        if (dynContainer) dynContainer.innerHTML = '';
      } else if (dynContainer && window.TaskConfigRenderer && typeof window.TaskConfigRenderer.render === 'function') {
        // Hide hardcoded form containers when dynamic schema is rendered
        ['army', 'harvest', 'gather', 'help', 'generic'].forEach(f => {
          const el = document.getElementById(`col3-form-${f}`);
          if (el) el.style.display = 'none';
        });
        window.TaskConfigRenderer.render(dynContainer, schema, t.config || {}, null, formExtra);
      } else {
        this.populateTaskFormValues(taskKey, t.config || {});
      }
    };

    if (this.taskSchemas && this.taskSchemas[taskKey]) {
      renderDynamicForm(this.taskSchemas[taskKey]);
    } else if (this.bridges.task_bridge && typeof this.bridges.task_bridge.getTaskSchema === 'function') {
      this.bridges.task_bridge.getTaskSchema(taskKey, (schemaJson) => {
        try {
          const schema = (typeof schemaJson === 'string') ? JSON.parse(schemaJson) : schemaJson;
          if (!this.taskSchemas) this.taskSchemas = {};
          this.taskSchemas[taskKey] = schema;
          renderDynamicForm(schema);
        } catch (e) {
          console.error('[AOZApp] Error loading schema in col3:', e);
          updateTaskSummaryText(null);
          if (applyParameterMode(undefined)) this.populateTaskFormValues(taskKey, t.config || {});
        }
      });
    } else {
      updateTaskSummaryText(null);
      if (applyParameterMode(undefined)) this.populateTaskFormValues(taskKey, t.config || {});
    }
    applyParameterMode(undefined);
  },

  populateTaskFormValues: function(taskKey, config) {
    const dynContainer = document.getElementById('col3-task-dynamic-form');
    if (dynContainer) dynContainer.innerHTML = '';

    const forms = ['army', 'harvest', 'gather', 'help'];
    let matched = false;
    forms.forEach(f => {
      const el = document.getElementById(`col3-form-${f}`);
      const isMatch = taskKey.toLowerCase().includes(f);
      if (el) el.style.display = isMatch ? 'flex' : 'none';
      if (isMatch) matched = true;
    });
    const gen = document.getElementById('col3-form-generic');
    if (gen) gen.style.display = matched ? 'none' : 'block';

    if (taskKey.toLowerCase().includes('army')) {
      const lvl = document.getElementById('col3-army-level');
      if (lvl) {
        const level = config.target_level ?? config.soldier_level ?? config.troop_level ?? 1;
        lvl.value = String(level);
        if (lvl._aozSelect) lvl._aozSelect.setValue(String(level), false);
      }
      const slot = document.getElementById('col3-army-slot');
      if (slot) {
        slot.value = String(config.troop_slot || config.training_slot || config.slot || 1);
        if (slot._aozSelect) slot._aozSelect.setValue(slot.value, false);
      }
      const res = document.getElementById('col3-army-res');
      if (res) res.checked = !!(config.use_resources || config.auto_use_resource);
    } else if (taskKey.toLowerCase().includes('harvest')) {
      const delay = document.getElementById('col3-harvest-delay');
      if (delay) delay.value = config.harvest_delay || 2.5;
    } else if (taskKey.toLowerCase().includes('gather')) {
      const res = document.getElementById('col3-gather-res');
      const targetRes = config.resource_type || config.priority_resource || 'food';
      if (res) {
        res.value = targetRes;
        if (res._aozSelect && typeof res._aozSelect.setValue === 'function') {
          res._aozSelect.setValue(targetRes, false);
        }
      }
      const lvl = document.getElementById('col3-gather-max-level');
      if (lvl) lvl.value = config.max_level !== undefined ? config.max_level : 6;
      const flt = document.getElementById('col3-gather-fleet-count');
      if (flt) flt.value = config.fleet_count !== undefined ? config.fleet_count : 2;
      const ovr = document.getElementById('col3-gather-override');
      if (ovr) ovr.checked = config.use_preset !== undefined ? config.use_preset : true;

      const rawDur = config.estimated_gather_time || '';
      let hh = 0, mm = 0, ss = 0, isAuto = true;
      if (rawDur) {
        const parts = String(rawDur).trim().split(':');
        if (parts.length === 3) {
          hh = parseInt(parts[0], 10) || 0;
          mm = parseInt(parts[1], 10) || 0;
          ss = parseInt(parts[2], 10) || 0;
          isAuto = false;
        } else if (parts.length === 2) {
          mm = parseInt(parts[0], 10) || 0;
          ss = parseInt(parts[1], 10) || 0;
          isAuto = false;
        } else {
          const s = parseInt(rawDur, 10);
          if (!isNaN(s) && s > 0) {
            hh = Math.floor(s / 3600);
            mm = Math.floor((s % 3600) / 60);
            ss = s % 60;
            isAuto = false;
          }
        }
      }
      const durHhEl = document.getElementById('col3-gather-dur-hh');
      const durMmEl = document.getElementById('col3-gather-dur-mm');
      const durSsEl = document.getElementById('col3-gather-dur-ss');
      const durAutoEl = document.getElementById('col3-gather-dur-auto');
      if (durHhEl) { durHhEl.value = hh; durHhEl.disabled = isAuto; }
      if (durMmEl) { durMmEl.value = mm; durMmEl.disabled = isAuto; }
      if (durSsEl) { durSsEl.value = ss; durSsEl.disabled = isAuto; }
      if (durAutoEl) durAutoEl.checked = isAuto;
    } else if (taskKey.toLowerCase().includes('help')) {
      const retries = document.getElementById('col3-help-retries');
      if (retries) retries.value = config.max_retries || 3;
    }
  },

  enableCustomTaskOverride: function() {
    const summary = document.getElementById('col3-task-inherited-summary');
    const editor = document.getElementById('col3-task-editor-container');
    if (summary) summary.style.display = 'none';
    if (editor) editor.style.display = 'flex';
  },

  closeCustomTaskOverride: function() {
    const summary = document.getElementById('col3-task-inherited-summary');
    const editor = document.getElementById('col3-task-editor-container');
    if (summary) summary.style.display = 'flex';
    if (editor) editor.style.display = 'none';
  },

  saveTaskSettingsCol3: function() {
    if (!this.currentOverrideAccountId || !this.currentEffectiveScriptId || !this.currentEffectiveTaskKey || !this.bridges.profile_bridge) return;

    const s = (this.currentEffectiveScripts || []).find(it => it.script_id === this.currentEffectiveScriptId);
    const t = s ? (s.tasks || []).find(it => it.task_key === this.currentEffectiveTaskKey) : null;
    const taskEnabled = t ? (t.enabled !== false) : true;
    const baseCfg = t ? (t.inherited_config || t.base_config || {}) : {};
    const existingOvrCfg = t ? (t.override_config || {}) : {};

    let cfg = {};
    const dynContainer = document.getElementById('col3-task-dynamic-form');
    if (dynContainer && dynContainer.children.length > 0 && window.TaskConfigRenderer) {
      const allFormVals = typeof window.TaskConfigRenderer.collectValues === 'function'
        ? window.TaskConfigRenderer.collectValues(dynContainer)
        : {};
      // Ensure all form values explicitly override existing config (avoiding stale override retention)
      cfg = Object.assign({}, existingOvrCfg, allFormVals);
      // A condition that says the same as the script or the phone keeps following them.
      Object.keys(cfg).filter(k => k.startsWith('cond_') && Number(cfg[k] || 0) === Number(baseCfg[k] || 0)).forEach(k => delete cfg[k]);
    } else {
      const taskKey = this.currentEffectiveTaskKey;
      const rawCfg = {};
      if (taskKey.toLowerCase().includes('army')) {
        rawCfg.target_level = parseInt(document.getElementById('col3-army-level')?.value || '1', 10);
        rawCfg.soldier_level = rawCfg.troop_level = rawCfg.target_level;
        rawCfg.troop_slot = rawCfg.training_slot = parseInt(document.getElementById('col3-army-slot')?.value || '1', 10);
        rawCfg.use_resources = !!document.getElementById('col3-army-res')?.checked;
      } else if (taskKey.toLowerCase().includes('harvest')) {
        rawCfg.harvest_delay = parseFloat(document.getElementById('col3-harvest-delay')?.value || '2.5');
      } else if (taskKey.toLowerCase().includes('gather')) {
        const gatherResEl = document.getElementById('col3-gather-res');
        rawCfg.resource_type = (gatherResEl && gatherResEl._aozSelect && typeof gatherResEl._aozSelect.getValue === 'function')
          ? gatherResEl._aozSelect.getValue()
          : (gatherResEl?.value || 'food');
        rawCfg.max_level = parseInt(document.getElementById('col3-gather-max-level')?.value || '6', 10);
        rawCfg.fleet_count = parseInt(document.getElementById('col3-gather-fleet-count')?.value || '2', 10);
        rawCfg.use_preset = !!document.getElementById('col3-gather-override')?.checked;
        const durH = parseInt(document.getElementById('col3-gather-dur-hh')?.value || '0', 10);
        const durM = parseInt(document.getElementById('col3-gather-dur-mm')?.value || '0', 10);
        const durS = parseInt(document.getElementById('col3-gather-dur-ss')?.value || '0', 10);
        const durAuto = !!document.getElementById('col3-gather-dur-auto')?.checked;
        if (durAuto || (!durH && !durM && !durS && !document.getElementById('col3-gather-dur-ss'))) {
          rawCfg.estimated_gather_time = '';
        } else {
          const pad = (n) => String(Math.max(0, n)).padStart(2, '0');
          rawCfg.estimated_gather_time = `${pad(durH)}:${pad(durM)}:${pad(durS)}`;
        }
      } else if (taskKey.toLowerCase().includes('help')) {
        rawCfg.max_retries = parseInt(document.getElementById('col3-help-retries')?.value || '3', 10);
      }
      cfg = Object.assign({}, existingOvrCfg, rawCfg);
    }

    this.bridges.profile_bridge.setAccountTaskOverride(
      this.currentOverrideAccountId,
      this.currentEffectiveScriptId,
      this.currentEffectiveTaskKey,
      taskEnabled,
      JSON.stringify(cfg),
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã lưu cấu hình riêng của tác vụ thành công!');
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Lưu tham số thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] saveTaskSettingsCol3 error:', e);
        }
      }
    );
  },

  finishModalOverride: function() {
    if (this.currentEffectiveTaskKey) {
      this.saveTaskSettingsCol3();
    }
    if (typeof closeModal === 'function') {
      closeModal('modal-override');
    }
  },

  revertCustomTaskOverride: function() {
    if (!this.currentOverrideAccountId || !this.currentEffectiveScriptId || !this.currentEffectiveTaskKey || !this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.resetAccountTaskOverride(
      this.currentOverrideAccountId,
      this.currentEffectiveScriptId,
      this.currentEffectiveTaskKey,
      (resJson) => {
        try {
          const res = typeof resJson === 'string' ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof showToast === 'function') showToast('Đã khôi phục tác vụ về kế thừa từ Kịch bản gốc!');
            this.loadAccountEffectiveScripts(this.currentOverrideAccountId);
          } else {
            if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Khôi phục thất bại'));
          }
        } catch (e) {
          console.error('[AOZApp] revertCustomTaskOverride error:', e);
        }
      }
    );
  },

  setUnifiedScheduleModeUI: function(prefix, mode, isUserAction = false) {
    const norm = (mode || 'INTERVAL').toUpperCase();
    if (prefix === 'acc' && norm === 'GATHER') {
      const s = (this.currentEffectiveScripts || []).find(it => it.script_id === this.currentEffectiveScriptId);
      const hasGather = (s && Array.isArray(s.tasks)) ? s.tasks.some(t => this.isGatherTask(t)) : false;
      if (!hasGather) {
        if (isUserAction && typeof showToast === 'function') {
          showToast('Kịch bản không có tác vụ thu gom ngoài thành!', 'warning');
        }
        if (isUserAction) return;
      }
    }
    const options = ['interval', 'gather', 'cron'];
    options.forEach(opt => {
      const el = document.getElementById(`${prefix}-opt-${opt}`);
      const isMatch = (opt.toUpperCase() === norm);
      if (el) {
        if (isMatch) el.classList.add('active');
        else el.classList.remove('active');
        const radio = el.querySelector('input[type="radio"]');
        if (radio) radio.checked = isMatch;
      }
    });
  },

  getUnifiedScheduleMode: function(prefix) {
    const radio = document.querySelector(`input[name="${prefix === 'prof' ? 'prof_sched_radio' : 'acc_sched_mode_radio'}"]:checked`);
    if (!radio) return 'INTERVAL';
    const optEl = radio.closest('.schedule-mode-option');
    if (!optEl) return 'INTERVAL';
    if (optEl.id.includes('gather')) return 'GATHER';
    if (optEl.id.includes('cron')) return 'CRON';
    return 'INTERVAL';
  },

  renderAccountOverrideCol3Empty: function() {
    const col3Script = document.getElementById('col3-script-settings');
    const col3Task = document.getElementById('col3-task-settings');
    if (col3Script) col3Script.style.display = 'none';
    if (col3Task) col3Task.style.display = 'none';
  },


  // ===========================================================================
  // 3. DEVICE & PROFILE ACTIONS
  // ===========================================================================

  openScanDevicesModal: function() {
    if (typeof openModal === 'function') openModal('modal-scan-devices');
    this.scanDevices();
  },

  // ---- Điện thoại qua wifi ----
  renderPhoneAlerts: function(state) {
    document.getElementById('phone-alert-enabled').checked = state.enabled;
    document.getElementById('phone-alert-cycle').checked = state.on_cycle;
    document.getElementById('phone-alert-setup').style.display = state.enabled ? '' : 'none';
    document.getElementById('phone-alert-topic').innerText = state.topic;
    const qr = document.getElementById('phone-alert-qr');
    qr.style.display = state.qr ? '' : 'none';
    if (state.qr) qr.src = state.qr;
  },

  savePhoneAlerts: function() {
    const bridge = this.bridges.alert_bridge;
    if (!bridge) return;
    this.setPhoneAlertStatus('', '');
    bridge.saveAlertSettings(
      document.getElementById('phone-alert-enabled').checked,
      document.getElementById('phone-alert-cycle').checked,
      (json) => {
        const res = JSON.parse(json);
        if (res.success) return this.renderPhoneAlerts(res);
        this.showToast('Không lưu được cài đặt cảnh báo: ' + res.error);
        bridge.getAlertSettings((current) => this.renderPhoneAlerts(JSON.parse(current)));
      });
  },

  testPhoneAlert: function() {
    const bridge = this.bridges.alert_bridge;
    if (!bridge) return;
    document.getElementById('phone-alert-test').disabled = true;
    this.setPhoneAlertStatus('Đang gửi...', '');
    bridge.sendTestAlert();
  },

  setPhoneAlertStatus: function(text, kind) {
    const el = document.getElementById('phone-alert-status');
    el.innerText = text;
    el.style.color = kind === 'error' ? 'var(--color-danger)' : (kind === 'ok' ? 'var(--color-success)' : 'var(--text-secondary)');
  },

  openWifiModal: function() {
    if (typeof openModal === 'function') openModal('modal-wifi');
    document.getElementById('wifi-found').innerHTML = '';
    this.wifiAction('list');
  },

  wifiAction: function(action, extra) {
    const bridge = this.bridges.profile_bridge;
    if (!bridge || typeof bridge.wifiAction !== 'function') return;
    const doing = { list: 'Đang xem các máy...', usb: 'Đang bật wifi trên điện thoại, đừng rút cáp...', connect: 'Đang kết nối...',
      pair: 'Đang ghép nối...', reconnect: 'Đang nối lại...', forget: 'Đang xóa địa chỉ...', find: 'Đang tìm trong mạng, khoảng 10 giây...' };
    this.setWifiStatus(doing[action] || '', '', true);
    bridge.wifiAction(JSON.stringify(Object.assign({ action }, extra || {})), (json) => {
      const res = JSON.parse(json);
      if (!res.started) this.setWifiStatus(res.error, 'error', false);
    });
  },

  setWifiStatus: function(text, kind, busy) {
    const el = document.getElementById('wifi-status');
    if (el) {
      el.innerText = text || '';
      el.style.color = kind === 'error' ? 'var(--color-danger, #ef4444)' : (kind === 'ok' ? 'var(--color-success, #22c55e)' : 'var(--text-secondary)');
    }
    document.querySelectorAll('#modal-wifi .wifi-btn').forEach(b => { b.disabled = busy; });
  },

  wifiConnectTyped: function() {
    this.wifiAction('connect', { address: document.getElementById('wifi-address').value });
  },

  wifiPair: function() {
    this.wifiAction('pair', { address: document.getElementById('wifi-pair-address').value,
      code: document.getElementById('wifi-pair-code').value });
  },

  wifiPhoneName: function(serial, fallback) {
    const p = (this.profiles || []).find(x => (x.device_id || '') === serial);
    return p ? p.name : (fallback || 'Chưa có Profile');
  },

  onWifiFinished: function(json) {
    const res = JSON.parse(json);
    const esc = (v) => this.escapeHtml(v || '');
    const row = (title, detail, buttons) => `<div class="card-elevated wifi-item"><div><strong>${title}</strong><div class="wifi-note">${detail}</div></div><div class="wifi-actions">${buttons}</div></div>`;
    const button = (label, action, data) => `<button class="btn btn-secondary btn-sm wifi-btn" data-wifi="${action}" data-serial="${esc(data.serial)}" data-address="${esc(data.address)}">${label}</button>`;
    const empty = (text) => `<div class="wifi-note">${text}</div>`;
    if (res.wifi) {
      document.getElementById('wifi-saved').innerHTML = res.wifi.map(d => row(
        `${esc(this.wifiPhoneName(d.serial, d.model))} ${d.online ? '<span class="badge badge-success">Đang nối wifi</span>' : '<span class="badge badge-neutral">Chưa nối</span>'}`,
        `${esc(d.address)} · ${esc(d.serial)}${d.on_usb ? ' · đang cắm cáp, app dùng cáp' : ''}`,
        (d.online ? '' : button('Nối lại', 'reconnect', d)) + button('Quên', 'forget', d))).join('') || empty('Chưa có máy nào nối qua wifi.');
    }
    if (res.usb) {
      const linked = new Set((res.wifi || []).filter(d => d.online).map(d => d.serial));
      document.getElementById('wifi-usb').innerHTML = res.usb.map(d => row(
        esc(this.wifiPhoneName(d.serial)), esc(d.serial) + (d.state === 'device' ? '' : ' · chưa cho phép gỡ lỗi trên điện thoại'),
        d.state !== 'device' ? '' : (linked.has(d.serial) ? '<span class="badge badge-success">Đã sẵn sàng, rút cáp được</span>' : button('Chuyển sang wifi', 'usb', d)))).join('') || empty('Không có điện thoại nào đang cắm cáp.');
    }
    if (res.found) {
      document.getElementById('wifi-found').innerHTML = res.found.map(d => row(
        esc(d.address), d.serial ? `${esc(this.wifiPhoneName(d.serial))} · ${esc(d.serial)}` : 'Có thể là điện thoại đã bật gỡ lỗi',
        button('Kết nối', 'connect', d))).join('') || empty('Không thấy máy nào. Hãy bật Gỡ lỗi không dây trên điện thoại, hoặc cắm cáp một lần.');
    }
    this.setWifiStatus(res.message, res.success ? 'ok' : 'error', false);
    document.querySelectorAll('#modal-wifi [data-wifi]').forEach(b => {
      b.onclick = () => this.wifiAction(b.dataset.wifi, { serial: b.dataset.serial, address: b.dataset.address });
    });
    if (res.success && res.action !== 'list' && res.action !== 'find' && res.action !== 'pair' && typeof this.refreshAllDeviceStatus === 'function') {
      this.refreshAllDeviceStatus();
    }
  },

  scanDevices: function() {
    if (this._isScanningDevices) return;
    this._isScanningDevices = true;

    const statusText = document.getElementById('scan-status-text');
    const container = document.getElementById('scanned-devices-list');
    const btnCreate = document.getElementById('btn-create-scanned-profiles');
    const chkSelectAll = document.getElementById('chk-scanned-select-all');
    const btnRescan = document.querySelector('#modal-scan-devices button[onclick="AOZApp.scanDevices()"]');

    if (btnCreate) btnCreate.disabled = true;
    if (btnRescan) btnRescan.disabled = true;
    if (chkSelectAll) chkSelectAll.checked = false;
    if (statusText) statusText.innerText = 'Đang quét ADB (port 5037, 5038) và máy ảo LDPlayer trên Windows...';
    if (container) {
      container.innerHTML = '<div style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">⏳ Đang dò tìm thiết bị chưa gán Profile (ADB Xiaowei & LDPlayer)...</div>';
    }

    const resetScanState = () => {
      this._isScanningDevices = false;
      if (btnRescan) btnRescan.disabled = false;
    };

    if (!this.bridges.profile_bridge) {
      resetScanState();
      return;
    }

    this.bridges.profile_bridge.scanDevices((devicesJson) => {
      try {
        const devices = (typeof devicesJson === 'string') ? JSON.parse(devicesJson) : (devicesJson || []);
        this.scannedDevicesCache = devices || [];
        this.renderScannedDevices(this.scannedDevicesCache);
      } catch (e) {
        console.error('[AOZApp] Error scanDevices:', e);
        if (statusText) statusText.innerText = 'Lỗi quét thiết bị: ' + (e.message || e);
        if (container) {
          container.innerHTML = `<div style="padding: 24px 16px; text-align: center; color: var(--color-danger, #ef4444); font-size: 12px;">Lỗi khi quét thiết bị: ${e.message || e}</div>`;
        }
      } finally {
        resetScanState();
      }
    });
  },

  renderScannedDevices: function(devices) {
    const statusText = document.getElementById('scan-status-text');
    const container = document.getElementById('scanned-devices-list');
    const chkSelectAll = document.getElementById('chk-scanned-select-all');
    if (chkSelectAll) chkSelectAll.checked = false;
    if (!container) return;

    if (!devices || devices.length === 0) {
      if (statusText) statusText.innerText = 'Không có thiết bị mới nào.';
      container.innerHTML = `
        <div style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px; line-height: 1.6;">
          <strong>Không tìm thấy thiết bị mới nào chưa có Profile.</strong><br>
          Tất cả thiết bị kết nối hiện tại đã được cấu hình Profile (hoặc điện thoại/máy ảo chưa cắm hoặc chưa bật).<br>
          <div style="margin-top: 10px; padding: 10px 14px; background: rgba(99, 102, 241, 0.08); border: 1px solid rgba(99, 102, 241, 0.2); border-radius: 6px; color: var(--text-main); font-size: 11.5px; text-align: left;">
            💡 <strong>Lưu ý:</strong> Bạn <strong>KHÔNG CẦN xóa Profile cũ</strong>. Thiết bị đã có Profile sẽ được ẩn khỏi danh sách này để tránh trùng lặp. Khi bạn cắm thêm điện thoại USB mới hoặc tạo máy ảo mới, chỉ cần mở popup này và bấm <strong>'↻ Quét lại'</strong>, thiết bị mới sẽ xuất hiện tại đây để tạo Profile.
          </div>
          <span style="color: var(--text-secondary); font-size: 11px; margin-top: 8px; display: inline-block;">
            (Nếu có thiết bị mới chưa nhận: Kiểm tra cáp USB, bật USB Debugging, hoặc đảm bảo Xiaowei ADB port 5037/5038 đang chạy)
          </span>
        </div>
      `;
      this.onScannedItemCheckChange();
      return;
    }

    const onlineDevices = devices.filter(d => (d.status === 'ONLINE' || d.is_running === true));
    if (statusText) {
      statusText.innerText = `Tìm thấy ${devices.length} thiết bị chưa cấu hình (${onlineDevices.length} đang Online):`;
    }
    container.innerHTML = '';

    const existingNames = new Set((this.profiles || []).map(p => (p.name || '').toLowerCase()));
    let phoneCounter = 0;

    devices.forEach((d, idx) => {
      const card = document.createElement('div');
      card.className = 'card-elevated';
      card.style.padding = '10px 14px';
      card.style.display = 'flex';
      card.style.alignItems = 'center';
      card.style.gap = '12px';

      const isLD = (d.device_kind === 'LDPLAYER' || d.device_type === 'LDPLAYER');
      const badge = isLD
        ? '<span class="badge badge-info" style="font-size: 9.5px;">LDPlayer 9</span>'
        : '<span class="badge badge-warning" style="font-size: 9.5px;">Phone USB</span>';

      const isOnline = (d.status === 'ONLINE' || d.is_running === true);
      const onlineBadge = isOnline
        ? '<span class="badge badge-success" style="font-size: 9.5px; margin-left: 6px;">🟢 Online</span>'
        : '<span class="badge badge-neutral" style="font-size: 9.5px; margin-left: 6px;">Đang tắt</span>';

      let defaultName = '';
      let cardTitle = '';
      if (isLD) {
        cardTitle = d.display_name || d.instance_name || d.device_id || `LDPlayer_${idx+1}`;
        defaultName = d.instance_name || d.display_name || `Farm_${d.serial || idx+1}`;
      } else {
        phoneCounter++;
        let candidateIdx = phoneCounter;
        let candidateName = `Farm_Phone_${String(candidateIdx).padStart(2, '0')}`;
        while (existingNames.has(candidateName.toLowerCase())) {
          candidateIdx++;
          candidateName = `Farm_Phone_${String(candidateIdx).padStart(2, '0')}`;
        }
        const phoneIdx = String(candidateIdx).padStart(2, '0');
        const phoneModel = d.model || d.display_name || 'SM-N975F';
        cardTitle = `Phone Farm ${phoneIdx} (${phoneModel})`;
        defaultName = candidateName;
      }
      const devId = d.device_id || d.serial;
      const defaultResolution = isLD ? (d.resolution || '400x652') : (d.resolution || '540x1110');
      const defaultDpi = isLD ? (d.dpi || 120) : (d.dpi || 160);

      card.innerHTML = `
        <input type="checkbox" class="chk-scanned-item" data-id="${devId}" ${isOnline ? 'checked' : ''} onchange="AOZApp.onScannedItemCheckChange()" style="width: 16px; height: 16px; cursor: pointer;">
        <div style="flex: 1; min-width: 0;">
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <div style="display: flex; align-items: center; gap: 4px;">
              <span style="font-weight: 600; font-size: 13px; color: var(--text-main);">${cardTitle}</span>
              ${onlineBadge}
            </div>
            ${badge}
          </div>
          <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">
            Serial: <span style="font-family: var(--font-mono);">${d.serial || devId}</span> · Phân giải: ${defaultResolution} (${defaultDpi} DPI)
          </div>
        </div>
        <div style="display: flex; flex-direction: column; align-items: flex-end; gap: 4px;">
          <span style="font-size: 10px; color: var(--text-muted); text-transform: uppercase;">Tên Profile:</span>
          <input type="text" class="form-control form-control-sm scanned-profile-name-inp" data-id="${devId}" value="${defaultName}" style="max-width: 170px; font-size: 12px; padding: 4px 8px;" placeholder="Tên Profile..." />
        </div>
      `;
      container.appendChild(card);
    });

    this.onScannedItemCheckChange();
  },

  toggleSelectAllScanned: function(checked) {
    const checkboxes = document.querySelectorAll('.chk-scanned-item');
    checkboxes.forEach(chk => { chk.checked = checked; });
    this.onScannedItemCheckChange();
  },

  onScannedItemCheckChange: function() {
    const checked = document.querySelectorAll('.chk-scanned-item:checked');
    const all = document.querySelectorAll('.chk-scanned-item');
    const btn = document.getElementById('btn-create-scanned-profiles');
    const label = document.getElementById('btn-create-scanned-label');
    const chkSelectAll = document.getElementById('chk-scanned-select-all');

    if (btn) {
      btn.disabled = (checked.length === 0);
      if (label) {
        label.innerText = `Tạo Profile đã chọn (${checked.length})`;
      }
    }
    if (chkSelectAll) {
      chkSelectAll.checked = (all.length > 0 && checked.length === all.length);
    }
  },

  createProfilesFromScanned: function() {
    if (!this.bridges.profile_bridge || typeof this.bridges.profile_bridge.batchCreateProfiles !== 'function') return;
    const checked = Array.from(document.querySelectorAll('.chk-scanned-item:checked'));
    if (checked.length === 0) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn ít nhất một thiết bị!');
      return;
    }

    const items = [];
    checked.forEach(chk => {
      const devId = chk.getAttribute('data-id');
      const dev = (this.scannedDevicesCache || []).find(d => (d.device_id === devId || d.serial === devId)) || {};
      const inp = document.querySelector(`.scanned-profile-name-inp[data-id="${devId}"]`);
      const customName = inp ? inp.value.trim() : (dev.display_name || dev.instance_name || devId);
      const isLD = (dev.device_type === 'LDPLAYER' || dev.device_kind === 'LDPLAYER');

      items.push({
        device_id: devId,
        name: customName || dev.display_name || dev.instance_name || devId,
        device_type: dev.device_type || dev.device_kind || (isLD ? 'LDPLAYER' : 'PHONE'),
        resolution: dev.resolution || (isLD ? '400x652' : '540x1110'),
        dpi: dev.dpi || (isLD ? 120 : 160)
      });
    });

    this.bridges.profile_bridge.batchCreateProfiles(JSON.stringify(items), (resJson) => {
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res.success && res.count > 0) {
          if (typeof closeModal === 'function') closeModal('modal-scan-devices');
          if (typeof showToast === 'function') showToast(`Đã tạo thành công ${res.count} Profile!`);
          const targetId = (res.created_ids && res.created_ids.length > 0) ? res.created_ids[0] : null;
          if (targetId) {
            this.selectedProfileId = targetId;
            this.loadProfiles(targetId);
          } else {
            this.loadProfiles();
          }
        } else if (res.success && res.count === 0) {
          if (typeof showToast === 'function') showToast('Không có Profile mới nào được tạo (thiết bị đã gán Profile trước đó).');
          this.loadProfiles();
        } else {
          if (typeof showToast === 'function') showToast('Lỗi tạo Profile: ' + (res.error || 'Thất bại'));
        }
      } catch (e) {
        console.error('[AOZApp] Error createProfilesFromScanned:', e);
      }
    });
  },

  createProfileFromSelectedDevice: function() {
    const checked = document.querySelector('input[name="selected_device_radio"]:checked') || document.querySelector('.chk-scanned-item:checked');
    if (!checked) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn một thiết bị từ danh sách!');
      return;
    }

    try {
      let dev = null;
      if (checked.value && checked.value.startsWith('%7B')) {
        dev = JSON.parse(decodeURIComponent(checked.value));
      } else {
        const devId = checked.getAttribute('data-id');
        dev = (this.scannedDevicesCache || []).find(d => (d.device_id === devId || d.serial === devId)) || { device_id: devId };
      }
      const payload = {
        name: dev.display_name || dev.instance_name || 'Profile Mới',
        device_type: dev.device_kind || dev.device_type || 'LDPLAYER',
        device_id: dev.serial || dev.device_id || '',
        resolution: dev.resolution || '540x960',
        dpi: dev.dpi || 240
      };

      if (!this.bridges.profile_bridge) return;
      this.bridges.profile_bridge.createProfile(JSON.stringify(payload), (resJson) => {
        try {
          const res = JSON.parse(resJson);
          if (res.success) {
            if (typeof closeModal === 'function') closeModal('modal-scan-devices');
            if (typeof showToast === 'function') showToast(`Đã tạo Profile '${payload.name}' thành công!`);
            this.selectedProfileId = res.id;
            this.loadProfiles(res.id);
          } else {
            if (typeof showToast === 'function') showToast(`Lỗi tạo Profile: ${res.error || 'Thất bại'}`);
          }
        } catch (err) {
          console.error('[AOZApp] Error createProfile response:', err);
        }
      });
    } catch (e) {
      console.error('[AOZApp] Error parsing selected device:', e);
    }
  },

  checkCurrentProfileConnection: function() {
    if (!this.selectedProfileId) return;
    this.checkSpecificProfileConnection(this.selectedProfileId);
  },

  checkSpecificProfileConnection: function(profileId) {
    const btn = document.getElementById('btn-check-conn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span>⏳ Đang kiểm tra...</span>';
    }

    if (!this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.checkConnection(profileId, (resJson) => {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = `<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg><span>Kiểm tra kết nối</span>`;
      }
      try {
        const res = JSON.parse(resJson);
        if (res.success) {
          if (typeof showToast === 'function') showToast(`Kiểm tra thành công: Thiết bị Sẵn sàng (ADB & HWND OK)`);
        } else {
          if (typeof showToast === 'function') showToast(`Kết nối thất bại: ${res.message || res.error || 'Thiết bị chưa sẵn sàng'}`);
        }
      } catch (e) {
        console.error('[AOZApp] Error checkConnection:', e);
      }
    });
  },

  openDeviceViewer: function() {
    if (!this.selectedProfileId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile để xem màn hình!');
      return;
    }
    window.DeviceViewer.open(this.bridges.device_bridge, this.selectedProfileId);
  },

  openCloneLdplayerModal: function() {
    if (!this.selectedProfileId) return;
    const p = this.profiles.find(x => x.id === this.selectedProfileId);
    if (!p) return;

    const titleEl = document.getElementById('clone-src-title');
    if (titleEl) titleEl.innerText = p.name;
    const devIdEl = document.getElementById('clone-src-device-id');
    if (devIdEl) devIdEl.innerText = p.device_id || '—';
    const resEl = document.getElementById('clone-src-res');
    if (resEl) resEl.innerText = p.resolution || '540x960';
    const dpiEl = document.getElementById('clone-src-dpi');
    if (dpiEl) dpiEl.innerText = `${p.dpi || 240} DPI`;

    const nameInp = document.getElementById('clone-target-name');
    if (nameInp) nameInp.value = `${p.name}_Clone`;

    if (typeof openModal === 'function') openModal('modal-clone-ldplayer');
  },

  executeCloneLdplayer: function() {
    if (!this.selectedProfileId) return;
    const sourceProfileId = this.selectedProfileId;
    const nameInp = document.getElementById('clone-target-name');
    const newName = (nameInp && nameInp.value.trim()) ? nameInp.value.trim() : 'LDPlayer_Clone';

    // 1. Immediately close modal - non-blocking UX
    if (typeof closeModal === 'function') closeModal('modal-clone-ldplayer');

    // 2. Register inline cloning task
    if (!this.activeCloningTasks) this.activeCloningTasks = {};
    this.activeCloningTasks[newName] = {
      sourceProfileId: sourceProfileId,
      newName: newName,
      percent: 15,
      statusText: 'Đang sao chép máy ảo...',
      startTime: Date.now(),
    };

    if (typeof showToast === 'function') showToast(`Bắt đầu nhân bản máy ảo '${newName}'...`);

    // 3. Re-render device list and overview table with inline progress bar
    this.renderProfilesList();
    this.renderOverviewTable();
    this.startClonePolling();

    // 4. Trigger asynchronous clone on bridge
    if (!this.bridges.profile_bridge) return;
    this.bridges.profile_bridge.cloneLdplayerInstance(sourceProfileId, newName, (resJson) => {
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res.status === 'CLONING') {
          // Asynchronous clone started, progress is tracked inline
        } else if (res.success) {
          // Handled via cloneFinished signal or callback
        } else if (res.status === 'BACKEND_GAP') {
          if (typeof showToast === 'function') showToast(`[Ghi nhận]: ${res.message}`);
          delete this.activeCloningTasks[newName];
          this.renderProfilesList();
          this.renderOverviewTable();
        } else {
          if (typeof showToast === 'function') showToast(`Lỗi nhân bản: ${res.message || 'Thất bại'}`);
          delete this.activeCloningTasks[newName];
          this.renderProfilesList();
          this.renderOverviewTable();
        }
      } catch (e) {
        console.error('[AOZApp] Error cloneLdplayerInstance:', e);
        delete this.activeCloningTasks[newName];
        this.renderProfilesList();
        this.renderOverviewTable();
      }
    });
  },

  updateCloneProgressUI: function(percent, statusText) {
    if (!this.activeCloningTasks) this.activeCloningTasks = {};
    const taskKeys = Object.keys(this.activeCloningTasks);
    if (taskKeys.length === 0) return;

    taskKeys.forEach(k => {
      if (percent < 0) {
        this.activeCloningTasks[k].statusText = statusText || 'Thất bại';
        setTimeout(() => {
          if (this.activeCloningTasks && this.activeCloningTasks[k]) {
            delete this.activeCloningTasks[k];
            this.renderProfilesList();
            this.renderOverviewTable();
          }
        }, 2000);
      } else {
        this.activeCloningTasks[k].percent = Math.min(Math.max(percent, 0), 100);
        if (statusText) this.activeCloningTasks[k].statusText = statusText;
        if (percent >= 100) {
          setTimeout(() => {
            if (this.activeCloningTasks && this.activeCloningTasks[k]) {
              delete this.activeCloningTasks[k];
              this.renderProfilesList();
              this.renderOverviewTable();
            }
          }, 800);
        }
      }
    });

    // Targeted DOM update for active cloning cards & rows to ensure buttery-smooth updates
    let updatedDirectly = false;
    taskKeys.forEach(k => {
      const task = this.activeCloningTasks[k];
      const cardEl = document.querySelector(`.profile-card-item.cloning-in-progress[data-clone-name="${k}"]`);
      if (cardEl) {
        const pctEl = cardEl.querySelector('.clone-card-percent');
        const barEl = cardEl.querySelector('.clone-card-bar');
        const statusEl = cardEl.querySelector('.clone-card-status');
        if (pctEl) pctEl.innerText = `${task.percent}%`;
        if (barEl) barEl.style.width = `${task.percent}%`;
        if (statusEl && task.statusText) statusEl.innerText = task.statusText;
        updatedDirectly = true;
      }

      const rowEl = document.querySelector(`tr.cloning-row[data-clone-name="${k}"]`);
      if (rowEl) {
        const pctEl = rowEl.querySelector('.clone-row-percent');
        const barEl = rowEl.querySelector('.clone-row-bar');
        const statusEl = rowEl.querySelector('.clone-row-status');
        if (pctEl) pctEl.innerText = `${task.percent}%`;
        if (barEl) barEl.style.width = `${task.percent}%`;
        if (statusEl && task.statusText) statusEl.innerText = task.statusText;
        updatedDirectly = true;
      }
    });

    if (!updatedDirectly) {
      this.renderProfilesList();
      this.renderOverviewTable();
    }
  },

  clonePollingInterval: null,

  startClonePolling: function() {
    if (this.clonePollingInterval) return;
    this.clonePollingInterval = setInterval(() => {
      this.pollCloneStatus();
    }, 1500);
  },

  stopClonePolling: function() {
    if (this.clonePollingInterval) {
      clearInterval(this.clonePollingInterval);
      this.clonePollingInterval = null;
    }
  },

  pollCloneStatus: function() {
    if (!this.bridges.profile_bridge || !this.bridges.profile_bridge.getActiveCloneTasks) return;
    const taskKeys = Object.keys(this.activeCloningTasks || {});
    if (taskKeys.length === 0) {
      this.stopClonePolling();
      return;
    }

    this.bridges.profile_bridge.getActiveCloneTasks((tasksJson) => {
      try {
        const backendTasks = (typeof tasksJson === 'string') ? JSON.parse(tasksJson) : tasksJson;
        if (!backendTasks) return;

        taskKeys.forEach(name => {
          const bTask = backendTasks[name];
          if (!bTask) return;

          const pct = typeof bTask.percent === 'number' ? bTask.percent : 15;
          const msg = bTask.message || '';
          this.updateCloneProgressUI(pct, msg);

          if (bTask.done) {
            if (bTask.success) {
              if (this.activeCloningTasks && this.activeCloningTasks[name]) {
                delete this.activeCloningTasks[name];
              }
              if (typeof showToast === 'function') showToast(`Đã nhân bản và tạo Profile '${name}' thành công!`);
              const targetId = bTask.new_profile_id || null;
              this.loadProfiles(targetId);
              if (targetId) this.selectProfile(targetId);
            } else {
              if (this.activeCloningTasks && this.activeCloningTasks[name]) {
                delete this.activeCloningTasks[name];
              }
              if (typeof showToast === 'function') showToast(`Lỗi nhân bản: ${bTask.message || 'Thất bại'}`);
              this.renderProfilesList();
              this.renderOverviewTable();
            }
          }
        });

        if (Object.keys(this.activeCloningTasks || {}).length === 0) {
          this.stopClonePolling();
        }
      } catch (err) {
        console.error('[AOZApp] Error in pollCloneStatus:', err);
      }
    });
  },

  clearStuckCloningTasks: function() {
    this.stopClonePolling();
    this.activeCloningTasks = {};
    if (this.bridges.profile_bridge && this.bridges.profile_bridge.syncDiscoveredClones) {
      this.bridges.profile_bridge.syncDiscoveredClones(() => {
        this.loadProfiles();
      });
    } else {
      this.renderProfilesList();
      this.renderOverviewTable();
    }
  },

  startInlineRenameProfile: function(profileId, titleEl) {
    if (!profileId || !titleEl) return;
    const prof = (this.profiles || []).find(p => p.id === profileId);
    if (!prof) return;

    if (titleEl.querySelector('input')) return;

    const originalName = prof.name || '';
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'profile-inline-rename-input';
    input.value = originalName;

    let isCompleted = false;

    const finishEdit = (restoredText) => {
      if (isCompleted) return;
      isCompleted = true;
      titleEl.innerText = restoredText;
      titleEl.style.cursor = 'text';
    };

    const cancelEdit = () => {
      finishEdit(originalName);
    };

    const saveEdit = () => {
      if (isCompleted) return;
      const newName = input.value.trim();
      if (!newName) {
        if (typeof showToast === 'function') showToast('Tên Profile không được để trống!', 'error');
        finishEdit(originalName);
        return;
      }
      if (newName === originalName) {
        finishEdit(originalName);
        return;
      }
      const isDuplicate = (this.profiles || []).some(
        p => p.id !== profileId && (p.name || '').trim().toLowerCase() === newName.toLowerCase()
      );
      if (isDuplicate) {
        if (typeof showToast === 'function') showToast(`Tên Profile '${newName}' đã tồn tại! Vui lòng chọn tên khác.`, 'warning');
        finishEdit(originalName);
        return;
      }

      isCompleted = true;
      titleEl.innerText = newName;
      titleEl.style.cursor = 'text';

      if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.renameProfile === 'function') {
        this.bridges.profile_bridge.renameProfile(profileId, newName, (resJson) => {
          try {
            const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
            if (res.success) {
              if (typeof showToast === 'function') showToast(`Đã đổi tên Profile thành '${newName}'!`);
              const pObj = (this.profiles || []).find(p => p.id === profileId);
              if (pObj) pObj.name = newName;
              if (this.selectedProfileId === profileId) {
                const detailNameEl = document.getElementById('detail-profile-name');
                if (detailNameEl) detailNameEl.innerText = newName;
              }
              this.loadProfiles(this.selectedProfileId);
              this.loadDeviceInventory();
            } else {
              if (typeof showToast === 'function') showToast('Không thể đổi tên Profile: ' + (res.error || 'Thất bại'), 'error');
              titleEl.innerText = originalName;
            }
          } catch (e) {
            console.error('[AOZApp] Error inline renameProfile:', e);
            titleEl.innerText = originalName;
          }
        });
      } else {
        titleEl.innerText = originalName;
      }
    };

    input.onclick = (e) => e.stopPropagation();
    input.ondblclick = (e) => e.stopPropagation();
    input.onkeydown = (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        saveEdit();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        cancelEdit();
      }
    };
    input.onblur = () => {
      cancelEdit();
    };

    titleEl.innerHTML = '';
    titleEl.appendChild(input);
    titleEl.style.cursor = 'default';
    setTimeout(() => {
      input.focus();
      input.select();
    }, 10);
  },

  openRenameProfileModal: function() {
    if (!this.selectedProfileId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile cần đổi tên!');
      return;
    }
    const titleEl = document.querySelector(`#profiles-master-list .profile-card-item[data-profile-id="${this.selectedProfileId}"] .profile-card-title`);
    if (titleEl) {
      this.startInlineRenameProfile(this.selectedProfileId, titleEl);
    }
  },

  executeRenameProfile: function() {
    // Deprecated in favor of inline editing; kept for backward compatibility
  },

  confirmDeleteProfile: function(profileId) {
    const prof = (this.profiles || []).find(p => p.id === profileId);
    if (!prof) {
      if (typeof showToast === 'function') showToast('Không tìm thấy Profile cần xóa!', 'warning');
      return;
    }

    const isRunning = (prof.status === 'RUNNING' || prof.status === 'BUSY' || prof.is_running === true);
    if (isRunning) {
      if (typeof showToast === 'function') showToast(`Không thể xóa Profile '${prof.name}' đang chạy hoặc đang bận!`, 'warning');
      return;
    }

    this.pendingDeleteProfileId = profileId;

    const msgEl = document.getElementById('delete-profile-confirm-msg');
    if (msgEl) {
      msgEl.innerHTML = `Bạn có chắc chắn muốn xóa Profile <strong>${prof.name}</strong>?<br><span style="font-size: 12px; color: var(--color-danger, #ef4444); margin-top: 4px; display: inline-block;">⚠️ Toàn bộ danh sách tài khoản liên quan sẽ bị xóa!</span>`;
    }

    const ldContainer = document.getElementById('delete-ldplayer-option-container');
    const chkLd = document.getElementById('chk-delete-ldplayer-instance');
    if (chkLd) chkLd.checked = false;
    if (ldContainer) {
      const isLd = (String(prof.device_type).toUpperCase() === 'LDPLAYER' || (prof.device_id && prof.device_id.startsWith('emulator-')));
      ldContainer.style.display = isLd ? 'block' : 'none';
    }

    if (typeof openModal === 'function') openModal('modal-confirm-delete-profile');
  },

  confirmDeleteCurrentProfile: function() {
    if (!this.selectedProfileId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile cần xóa!');
      return;
    }
    this.confirmDeleteProfile(this.selectedProfileId);
  },

  executeDeleteProfile: function() {
    const targetId = this.pendingDeleteProfileId || this.selectedProfileId;
    if (!targetId || !this.bridges.profile_bridge) return;

    const chkLd = document.getElementById('chk-delete-ldplayer-instance');
    const deleteLd = chkLd ? chkLd.checked : false;
    if (typeof closeModal === 'function') closeModal('modal-confirm-delete-profile');

    const wasSelected = (this.selectedProfileId === targetId);

    const onRefresh = () => {
      this.pendingDeleteProfileId = null;
      if (wasSelected) {
        this.selectedProfileId = null;
      }
      this.loadProfiles();
      this.loadDeviceInventory();
    };

    if (typeof this.bridges.profile_bridge.deleteProfileWithDeviceOption === 'function') {
      this.bridges.profile_bridge.deleteProfileWithDeviceOption(targetId, deleteLd, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          this.handleDeleteResult(res, onRefresh);
        } catch (e) {
          console.error('[AOZApp] Error deleteProfileWithDeviceOption:', e);
          this.handleDeleteResult({ success: false, status: 'ERROR', error: String(e) }, onRefresh);
        }
      });
    } else if (typeof this.bridges.profile_bridge.deleteProfileSafe === 'function') {
      this.bridges.profile_bridge.deleteProfileSafe(targetId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          this.handleDeleteResult(res, onRefresh);
        } catch (e) {
          console.error('[AOZApp] Error deleteProfileSafe:', e);
          this.handleDeleteResult({ success: false, status: 'ERROR', error: String(e) }, onRefresh);
        }
      });
    } else {
      this.bridges.profile_bridge.deleteProfile(targetId, (success) => {
        if (success) {
          this.handleDeleteResult({ success: true, status: 'DELETED', message: 'Đã xóa Profile thành công!' }, onRefresh);
        } else {
          this.handleDeleteResult({ success: false, status: 'ERROR', error: 'Không thể xóa Profile!' }, onRefresh);
        }
      });
    }
  },

  executeDeleteCurrentProfile: function() {
    return this.executeDeleteProfile();
  },

  loadDeviceInventory: function() {
    // Inventory is maintained at backend/bridge level; no UI table rendered.
  },

  scanNewDevicesUI: function() {
    this.openScanDevicesModal();
  },

  submitAddAccount: function() {
    if (!this.selectedProfileId || !this.bridges.profile_bridge) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile trước!');
      return;
    }

    const nameInp = document.getElementById('modal-add-account-name');
    const userInp = document.getElementById('modal-add-account-username');
    const passInp = document.getElementById('modal-pass-input');
    const serverInp = document.getElementById('modal-add-account-server');
    const coordXInp = document.getElementById('modal-add-account-coord-x');
    const coordYInp = document.getElementById('modal-add-account-coord-y');

    const accName = (nameInp && nameInp.value.trim()) ? nameInp.value.trim() : '';
    const username = (userInp && userInp.value.trim()) ? userInp.value.trim() : '';
    const pass = passInp ? passInp.value : '';
    const server = serverInp ? serverInp.value.trim() : '';
    const coordX = coordXInp ? coordXInp.value.trim() : '';
    const coordY = coordYInp ? coordYInp.value.trim() : '';

    if (!accName || !username) {
      if (typeof showToast === 'function') showToast('Vui lòng nhập Tên Farm và Username/Email!');
      return;
    }

    this.bridges.profile_bridge.addFarmAccount(this.selectedProfileId, accName, username, pass, server, coordX, coordY, (resJson) => {
      try {
        const res = JSON.parse(resJson);
        if (res.success) {
          const pendingInp = document.getElementById('modal-add-account-pending');
          if (pendingInp && pendingInp.checked) this.saveCreationPending(res.id, true);
          if (pendingInp) pendingInp.checked = false;
          if (typeof closeModal === 'function') closeModal('modal-add-account');
          if (nameInp) nameInp.value = '';
          if (userInp) userInp.value = '';
          if (passInp) passInp.value = '';
          if (serverInp) serverInp.value = '';
          if (coordXInp) coordXInp.value = '';
          if (coordYInp) coordYInp.value = '';
          if (typeof showToast === 'function') showToast(`Đã thêm tài khoản '${accName}' thành công!`);
          this.selectProfile(this.selectedProfileId);
          this.loadProfiles(this.selectedProfileId);
          this.refreshDashboard(false);
        } else {
          if (typeof showToast === 'function') showToast(`Lỗi: ${res.error || 'Thêm tài khoản thất bại'}`);
        }
      } catch (e) {
        console.error('[AOZApp] Error addFarmAccount:', e);
      }
    });
  },

  saveCreationPending: function(accountId, pending) {
    this.bridges.profile_bridge.setAccountCreationPending(accountId, pending, (resJson) => {
      const res = JSON.parse(resJson);
      if (!res.success && typeof showToast === 'function') showToast(`Lỗi: ${res.error}`);
      if (this.selectedProfileId) this.selectProfile(this.selectedProfileId);
    });
  },

  openEditAccountModal: function(accountId) {
    if (!accountId) return;
    let targetAcc = null;
    if (this.selectedProfile && Array.isArray(this.selectedProfile.accounts)) {
      targetAcc = this.selectedProfile.accounts.find(a => String(a.id) === String(accountId));
    }
    if (!targetAcc && Array.isArray(this.profiles)) {
      for (const p of this.profiles) {
        if (Array.isArray(p.accounts)) {
          const found = p.accounts.find(a => String(a.id) === String(accountId));
          if (found) {
            targetAcc = found;
            break;
          }
        }
      }
    }

    if (!targetAcc) {
      if (typeof showToast === 'function') showToast('Không tìm thấy thông tin tài khoản!');
      return;
    }

    const idInp = document.getElementById('modal-edit-account-id');
    const nameInp = document.getElementById('modal-edit-account-name');
    const userInp = document.getElementById('modal-edit-account-username');
    const passInp = document.getElementById('modal-edit-pass-input');
    const serverInp = document.getElementById('modal-edit-account-server');
    const coordXInp = document.getElementById('modal-edit-account-coord-x');
    const coordYInp = document.getElementById('modal-edit-account-coord-y');

    if (idInp) idInp.value = targetAcc.id || accountId;
    if (nameInp) nameInp.value = targetAcc.account_name || '';
    if (userInp) userInp.value = targetAcc.username || '';
    if (passInp) passInp.value = '';
    if (serverInp) serverInp.value = targetAcc.server || '';
    if (coordXInp) coordXInp.value = targetAcc.coord_x || targetAcc.x || '';
    if (coordYInp) coordYInp.value = targetAcc.coord_y || targetAcc.y || '';

    // "Chưa tạo" biến mất vĩnh viễn khi tài khoản đã có trong game.
    const pendingInp = document.getElementById('modal-edit-account-pending');
    const pendingRow = document.getElementById('modal-edit-account-pending-row');
    const state = targetAcc.creation_state || '';
    const canPend = state === 'PENDING' || (state === '' && targetAcc.creation_lockable === true);
    if (pendingRow) pendingRow.style.display = canPend ? 'flex' : 'none';
    if (pendingInp) {
      pendingInp.checked = state === 'PENDING';
      pendingInp.dataset.initial = canPend ? String(pendingInp.checked) : '';
    }

    if (typeof openModal === 'function') openModal('modal-edit-account');
  },

  submitEditAccount: function() {
    if (!this.bridges.profile_bridge) {
      if (typeof showToast === 'function') showToast('Không tìm thấy kết nối ProfileBridge!');
      return;
    }

    const idInp = document.getElementById('modal-edit-account-id');
    const nameInp = document.getElementById('modal-edit-account-name');
    const userInp = document.getElementById('modal-edit-account-username');
    const passInp = document.getElementById('modal-edit-pass-input');
    const serverInp = document.getElementById('modal-edit-account-server');
    const coordXInp = document.getElementById('modal-edit-account-coord-x');
    const coordYInp = document.getElementById('modal-edit-account-coord-y');

    const accountId = idInp ? idInp.value.trim() : '';
    const accName = (nameInp && nameInp.value.trim()) ? nameInp.value.trim() : '';
    const username = (userInp && userInp.value.trim()) ? userInp.value.trim() : '';
    const pass = passInp ? passInp.value : '';
    const server = serverInp ? serverInp.value.trim() : '';
    const coordX = coordXInp ? coordXInp.value.trim() : '';
    const coordY = coordYInp ? coordYInp.value.trim() : '';

    if (!accountId) {
      if (typeof showToast === 'function') showToast('Lỗi: Thiếu mã định danh tài khoản!');
      return;
    }

    if (!accName || !username) {
      if (typeof showToast === 'function') showToast('Vui lòng nhập Tên Farm và Username/Email!');
      return;
    }

    let handled = false;
    const handleResult = (resJson) => {
      if (handled) return;
      handled = true;
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res && res.success) {
          const pendingInp = document.getElementById('modal-edit-account-pending');
          if (pendingInp && pendingInp.dataset.initial && pendingInp.dataset.initial !== String(pendingInp.checked)) {
            this.saveCreationPending(accountId, pendingInp.checked);
          }
          if (typeof closeModal === 'function') closeModal('modal-edit-account');
          if (passInp) passInp.value = '';
          if (typeof showToast === 'function') showToast('Cập nhật tài khoản thành công!');
          if (this.selectedProfileId) {
            this.selectProfile(this.selectedProfileId);
            this.loadProfiles(this.selectedProfileId);
          } else {
            this.loadProfiles();
          }
          this.refreshDashboard(false);
        } else {
          const errMsg = (res && res.error) ? res.error : 'Cập nhật tài khoản thất bại';
          if (typeof showToast === 'function') showToast(`Lỗi: ${errMsg}`);
        }
      } catch (e) {
        console.error('[AOZApp] Error updateFarmAccount callback:', e);
        if (typeof showToast === 'function') showToast('Có lỗi xảy ra khi cập nhật tài khoản!');
      }
    };

    try {
      const maybeResult = this.bridges.profile_bridge.updateFarmAccount(accountId, accName, username, pass, server, coordX, coordY, handleResult);
      if (maybeResult !== undefined && typeof maybeResult !== 'function') {
        handleResult(maybeResult);
      }
    } catch (e) {
      console.error('[AOZApp] Error updateFarmAccount invocation:', e);
      if (typeof showToast === 'function') showToast('Có lỗi xảy ra khi cập nhật tài khoản!');
    }
  },

  promptDeleteAccount: function(accountId, accountName) {
    this.pendingDeleteAccountId = accountId;
    if (typeof openModal === 'function') openModal('modal-confirm-delete-account');
  },

  executeDeleteFarmAccount: function() {
    if (!this.pendingDeleteAccountId || !this.bridges.profile_bridge) return;
    const accId = this.pendingDeleteAccountId;
    if (typeof closeModal === 'function') closeModal('modal-confirm-delete-account');

    const onRefresh = () => {
      this.pendingDeleteAccountId = null;
      if (this.selectedProfileId) {
        this.selectProfile(this.selectedProfileId);
        this.loadProfiles(this.selectedProfileId);
      } else {
        this.loadProfiles();
      }
    };

    if (typeof this.bridges.profile_bridge.deleteFarmAccountSafe === 'function') {
      this.bridges.profile_bridge.deleteFarmAccountSafe(accId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          this.handleDeleteResult(res, onRefresh);
        } catch (e) {
          console.error('[AOZApp] Error deleteFarmAccountSafe:', e);
          this.handleDeleteResult({ success: false, status: 'ERROR', error: String(e) }, onRefresh);
        }
      });
    } else {
      this.bridges.profile_bridge.deleteFarmAccount(accId, (success) => {
        if (success) {
          this.handleDeleteResult({ success: true, status: 'DELETED', message: 'Đã xóa tài khoản Farm!' }, onRefresh);
        } else {
          this.handleDeleteResult({ success: false, status: 'ERROR', error: 'Không thể xóa tài khoản!' }, onRefresh);
        }
      });
    }
  },

  populateScriptSelectDropdowns: function() {
    const profileSelect = document.getElementById('select-profile-script');
    const accSelect = document.getElementById('select-acc-script');

    // Profile select: All scripts
    if (profileSelect) {
      profileSelect.innerHTML = '';
      if (!this.scripts || this.scripts.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.disabled = true;
        opt.selected = true;
        opt.innerText = 'Chưa có kịch bản nào (Tạo kịch bản ở tab Kịch bản)';
        profileSelect.appendChild(opt);
      } else {
        this.scripts.forEach((s, idx) => {
          const opt = document.createElement('option');
          opt.value = s.id;
          const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
          let modeLabel = '';
          if (rawMode === 'GATHER') {
            modeLabel = ' (Thu gom)';
          } else if (rawMode === 'CRON') {
            modeLabel = ' (Khung giờ)';
          } else if (rawMode !== 'USER') {
            modeLabel = ` (${rawMode})`;
          }
          opt.innerText = `${s.name}${modeLabel}`;
          if (idx === 0) opt.selected = true;
          profileSelect.appendChild(opt);
        });
      }
      if (window.AozSelect && typeof window.AozSelect.replace === 'function') {
        window.AozSelect.replace(profileSelect);
      } else if (profileSelect._aozSelect && typeof profileSelect._aozSelect.syncFromSelect === 'function') {
        profileSelect._aozSelect.syncFromSelect();
      }
    }

    // Account select: Filter/disable unassigned scripts under Option A
    if (accSelect) {
      accSelect.innerHTML = '';
      const assignedScriptIds = new Set(
        (this.selectedProfile && this.selectedProfile.profile_scripts)
          ? this.selectedProfile.profile_scripts.map(s => s.script_id)
          : []
      );

      if (!this.scripts || this.scripts.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.disabled = true;
        opt.selected = true;
        opt.innerText = 'Chưa có kịch bản nào';
        accSelect.appendChild(opt);
      } else {
        let firstValidSelected = false;
        this.scripts.forEach((s) => {
          const opt = document.createElement('option');
          opt.value = s.id;
          const isInProfile = assignedScriptIds.has(s.id);
          const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
          let modeLabel = '';
          if (rawMode === 'GATHER') {
            modeLabel = ' (Thu gom)';
          } else if (rawMode === 'CRON') {
            modeLabel = ' (Khung giờ)';
          } else if (rawMode !== 'USER') {
            modeLabel = ` (${rawMode})`;
          }

          if (isInProfile) {
            opt.innerText = `${s.name}${modeLabel}`;
            if (!firstValidSelected) {
              opt.selected = true;
              firstValidSelected = true;
            }
          } else {
            opt.disabled = true;
            opt.innerText = `${s.name}${modeLabel} (Chưa gán Profile - Không khả dụng)`;
            opt.title = 'Kịch bản chưa được gán trên Profile. Vui lòng gán vào Profile trước.';
          }
          accSelect.appendChild(opt);
        });

        if (!firstValidSelected) {
          const placeholderOpt = document.createElement('option');
          placeholderOpt.value = '';
          placeholderOpt.disabled = true;
          placeholderOpt.selected = true;
          placeholderOpt.innerText = '-- Profile chưa gán kịch bản nào --';
          accSelect.insertBefore(placeholderOpt, accSelect.firstChild);
        }
      }

      if (window.AozSelect && typeof window.AozSelect.replace === 'function') {
        window.AozSelect.replace(accSelect);
      } else if (accSelect._aozSelect && typeof accSelect._aozSelect.syncFromSelect === 'function') {
        accSelect._aozSelect.syncFromSelect();
      }
    }
  },

  openAddProfileScriptModal: function() {
    this.populateScriptSelectDropdowns();
    if (typeof openModal === 'function') openModal('modal-add-profile-default-script');
  },

  openAddAccountScriptModal: function(accountId) {
    this.targetAccountScriptId = accountId || this.currentOverrideAccountId || null;
    this.populateScriptSelectDropdowns();
    if (typeof openModal === 'function') openModal('modal-add-account-only-script');
  },

  addScriptToProfileDefault: function() {
    if (!this.selectedProfileId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Profile trước!');
      return;
    }
    const sel = document.getElementById('select-profile-script');
    const scriptId = sel ? sel.value : '';
    if (!scriptId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn một kịch bản hợp lệ!');
      return;
    }
    const script = (this.scripts || []).find(s => s.id === scriptId);
    const scriptName = script ? script.name : 'Kịch bản';

    if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.assignProfileScript === 'function') {
      this.bridges.profile_bridge.assignProfileScript(this.selectedProfileId, scriptId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof closeModal === 'function') closeModal('modal-add-profile-default-script');
            if (typeof showToast === 'function') showToast(`Đã thêm '${scriptName}', đang tắt. Bật ở đây cho cả máy, hoặc bật riêng từng tài khoản trong Tùy biến.`);
            this.selectProfile(this.selectedProfileId);
          } else {
            if (typeof showToast === 'function') showToast(`Lỗi: ${res.error || 'Gán kịch bản thất bại'}`);
          }
        } catch (e) {
          console.error('[AOZApp] Error assignProfileScript:', e);
        }
      });
    } else {
      if (typeof closeModal === 'function') closeModal('modal-add-profile-default-script');
      if (typeof showToast === 'function') showToast(`Đã gán '${scriptName}' vào Profile!`);
      this.selectProfile(this.selectedProfileId);
    }
  },

  addScriptToAccountOnly: function() {
    const accId = this.targetAccountScriptId || this.currentOverrideAccountId || this.pendingDeleteAccountId;
    const sel = document.getElementById('select-acc-script');
    const scriptId = sel ? sel.value : '';
    if (!scriptId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn một kịch bản hợp lệ!');
      return;
    }
    const script = (this.scripts || []).find(s => s.id === scriptId);
    const scriptName = script ? script.name : 'Kịch bản';

    // Option A Client Validation: Script must be assigned to active Profile
    const assignedScriptIds = new Set(
      (this.selectedProfile && this.selectedProfile.profile_scripts)
        ? this.selectedProfile.profile_scripts.map(s => s.script_id)
        : []
    );
    if (!assignedScriptIds.has(scriptId)) {
      if (typeof showToast === 'function') {
        showToast('Script này chưa được gán tại Profile. Vui lòng gán Script vào Profile trước khi tùy chỉnh cho tài khoản.');
      }
      return;
    }

    if (accId && this.bridges.profile_bridge && typeof this.bridges.profile_bridge.assignAccountScript === 'function') {
      this.bridges.profile_bridge.assignAccountScript(accId, scriptId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          if (res.success) {
            if (typeof closeModal === 'function') closeModal('modal-add-account-only-script');
            if (typeof showToast === 'function') showToast(`Đã gán tùy biến '${scriptName}' cho tài khoản!`);
            if (typeof this.loadAccountEffectiveScripts === 'function') {
              this.loadAccountEffectiveScripts(accId);
            }
            if (this.selectedProfileId) this.selectProfile(this.selectedProfileId);
          } else {
            if (typeof showToast === 'function') showToast(res.message || res.error || 'Gán kịch bản thất bại');
          }
        } catch (e) {
          console.error('[AOZApp] Error assignAccountScript:', e);
        }
      });
    } else {
      if (typeof closeModal === 'function') closeModal('modal-add-account-only-script');
      if (typeof showToast === 'function') showToast(`Đã gán tùy biến '${scriptName}' cho tài khoản!`);
      if (accId && typeof this.loadAccountEffectiveScripts === 'function') {
        this.loadAccountEffectiveScripts(accId);
      }
      if (this.selectedProfileId) this.selectProfile(this.selectedProfileId);
    }
  },

  removeScriptFromProfile: function(scriptId, scriptName) {
    if (!this.selectedProfileId || !this.bridges.profile_bridge) return;
    const profId = this.selectedProfileId;

    const fn = (typeof this.bridges.profile_bridge.removeProfileDefaultScript === 'function')
      ? this.bridges.profile_bridge.removeProfileDefaultScript
      : this.bridges.profile_bridge.removeProfileScriptSafe;

    fn.call(this.bridges.profile_bridge, profId, scriptId, (resJson) => {
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res.success) {
          if (typeof showToast === 'function') showToast(`Đã gỡ kịch bản '${scriptName}' khỏi Profile!`);
          this.selectProfile(profId);
        } else {
          if (typeof showToast === 'function') showToast(`Lỗi khi gỡ kịch bản: ${res.error || 'Thất bại'}`);
        }
      } catch (e) {
        console.error('[AOZApp] Error removeScriptFromProfile:', e);
      }
    });
  },

  // ===========================================================================
  // 4. SCRIPTS STUDIO & TASK SEQUENCE
  // ===========================================================================

  loadScripts: function(preferredScriptId = null) {
    if (!this.bridges.script_bridge) return;
    if (preferredScriptId) {
      this.selectedScriptId = preferredScriptId;
    }
    this.bridges.script_bridge.getScripts((scriptsJson) => {
      try {
        this.scripts = JSON.parse(scriptsJson);
        console.log('[AOZApp] Loaded scripts:', this.scripts.length);
        this.renderScriptsList();
        this.populateScriptSelectDropdowns();

        if (this.scripts.length > 0) {
          const exists = this.scripts.some(s => s.id === this.selectedScriptId);
          const targetId = exists ? this.selectedScriptId : this.scripts[0].id;
          this.selectScript(targetId);
        } else {
          this.selectedScriptId = null;
          this.selectedScript = null;
          this.renderScriptEmptyDetail();
          this.updateUIStateMatrix();
        }
        this.updateUIStateMatrix();
      } catch (e) {
        console.error('[AOZApp] Error parsing scripts:', e);
      }
    });
  },

  renderScriptsList: function() {
    const container = document.getElementById('studio-script-list');
    if (!container) return;

    if (this.scripts.length === 0) {
      container.innerHTML = `
        <div id="studio-scripts-empty" style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
          Chưa có kịch bản nào. Bấm '＋ Mới' để tạo.
        </div>
      `;
      return;
    }

    container.innerHTML = '';
    this.scripts.forEach(s => {
      const isSelected = (s.id === this.selectedScriptId);
      const card = document.createElement('div');
      card.className = `profile-card-item ${isSelected ? 'selected' : ''}`;
      card.setAttribute('data-script-id', s.id);
      card.onclick = () => this.selectScript(s.id);

      const rawMode = (s.schedule_mode || 'INTERVAL').toUpperCase();
      const uiMode = (s.schedule_config && s.schedule_config.ui_mode) ? s.schedule_config.ui_mode.toUpperCase() : (rawMode === 'USER' ? 'INTERVAL' : rawMode);

      let modeBadge = '';
      if (uiMode === 'GATHER' || rawMode === 'GATHER') {
        modeBadge = '<span class="badge badge-info" style="font-size: 10.5px;">Tự động</span>';
      } else if (uiMode === 'CRON' || rawMode === 'CRON') {
        modeBadge = '<span class="badge badge-warning" style="font-size: 10.5px;">Khung giờ</span>';
      } else if (uiMode === 'INTERVAL') {
        modeBadge = '<span class="badge badge-neutral" style="font-size: 10.5px;">Chu kỳ</span>';
      }

      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: flex-start;">
          <div class="profile-card-title">${s.name}</div>
          ${modeBadge}
        </div>
        <div class="profile-card-meta">${[`${s.task_count || 0} tác vụ`, this.scriptLevelText(s)].filter(Boolean).join(' · ')}</div>
      `;
      container.appendChild(card);
    });
  },

  scriptLevelText: function(s) {
    const [from, to] = [Number(s.level_from) || 0, Number(s.level_to) || 0];
    return from && to ? `Cấp ${from} đến ${to}` : from ? `Từ cấp ${from}` : to ? `Đến cấp ${to}` : '';
  },

  // City levels the whole script is for, and the place of the monster task. Older data has neither.
  renderScriptRules: function(s) {
    const box = document.getElementById('studio-script-rules');
    if (!box) return;
    box.hidden = !s;
    const put = (id, value) => { const n = document.getElementById(id); if (n && document.activeElement !== n) n.value = Number(value) || ''; };
    put('studio-level-from', s && s.level_from);
    put('studio-level-to', s && s.level_to);
    const first = document.getElementById('studio-monster-first');
    if (first) {
      first.checked = !s || s.monster_first !== false;
      first.closest('label').hidden = !(s && (s.tasks || []).some(t => this.normalizeTaskKey(t.task_key) === 'monster_task'));
    }
    const [from, to] = [Number(s && s.level_from) || 0, Number(s && s.level_to) || 0];
    const warn = document.getElementById('studio-level-warning');
    if (warn) warn.hidden = !(from && to && from > to);
  },

  onScriptRulesChange: function() {
    const s = this.selectedScript;
    if (!s) return;
    const level = (id) => Math.min(40, Math.max(0, parseInt(document.getElementById(id)?.value, 10) || 0));
    const wasFirst = s.monster_first !== false;
    s.level_from = level('studio-level-from');
    s.level_to = level('studio-level-to');
    s.monster_first = document.getElementById('studio-monster-first')?.checked !== false;
    const cached = (this.scripts || []).find(x => x.id === s.id);
    if (cached) Object.assign(cached, { level_from: s.level_from, level_to: s.level_to });
    this.renderScriptsList();
    if (wasFirst !== s.monster_first) this.renderScriptSequence();
    else this.renderScriptRules(s);
    this.saveCurrentScript(true, true);
  },

  selectScript: function(scriptId) {
    this.selectedScriptId = scriptId;

    document.querySelectorAll('#studio-script-list .profile-card-item').forEach(el => {
      el.classList.toggle('selected', el.getAttribute('data-script-id') === scriptId);
    });

    this.updateUIStateMatrix();

    if (!this.bridges.script_bridge) return;
    this.bridges.script_bridge.getScript(scriptId, (detailJson) => {
      try {
        const s = JSON.parse(detailJson);
        if (s.error) {
          console.error('[AOZApp] Error getScript:', s.error);
          return;
        }
        this.selectedScript = s;
        this.renderScriptDetail(s);
      } catch (e) {
        console.error('[AOZApp] Error parsing script detail:', e);
      }
    });
  },

  renderScriptDetail: function(s) {
    if (!s) {
      this.renderScriptEmptyDetail();
      return;
    }
    const titleEl = document.getElementById('studio-script-title');
    if (titleEl) titleEl.innerText = 'Kịch bản: ' + (s.name || 'Chưa chọn');

    // Apply schedule to ScheduleEditor component
    if (window.ScheduleEditor && typeof window.ScheduleEditor.setConfig === 'function') {
      window.ScheduleEditor.setConfig('studio', s.schedule_config || { mode: s.schedule_mode || 'INTERVAL' });
    }

    // Check if gather task is present to enable/disable gather mode radio
    this.updateGatherModeAvailability(false);

    // Render sequence list
    this.renderScriptSequence();
    this.renderAvailableTasksWarehouse();
    this.updateUIStateMatrix();
  },

  renderScriptEmptyDetail: function() {
    this.renderScriptRules(null);
    const titleEl = document.getElementById('studio-script-title');
    if (titleEl) titleEl.innerText = 'Chưa có Kịch bản';
    const titleSub = document.querySelector('#studio-script-title + p');
    if (titleSub) titleSub.innerText = 'Bấm + Mới để tạo Kịch bản.';
    const seqList = document.getElementById('studio-sequence-list');
    if (seqList) {
      seqList.innerHTML = `
        <div id="studio-sequence-empty" style="padding: 32px 16px; text-align: center; color: var(--text-muted); font-size: 12.5px;">
          Chưa có kịch bản nào được chọn.<br>Bấm '+ Mới' để tạo kịch bản mới.
        </div>
      `;
    }
    this.renderAvailableTasksWarehouse();
    this.updateUIStateMatrix();
  },

  normalizeTaskKey: function(taskKey) {
    if (!taskKey) return '';
    const aliases = {
      'GatherResources': 'gather_task',
      'DailyActivities': 'daily_login_task',
      'TrainTroops': 'army_task',
      'AttackMonster': 'monster_task',
      'OfficerRecruit': 'officer_recruit_task',
      'AllianceHelp': 'alliance_help_task',
      'AllianceTech': 'alliance_tech_task',
      'BioExploration': 'bio_exploration_task',
      'CommanderSkill': 'commander_skill_task',
      'HospitalHealing': 'wounded_healing_task',
      'CityHarvest': 'city_harvest_task',
      'Quest': 'quest_task',
      'ReadEmail': 'read_email_task',
      'SwitchAccount': 'switch_account',
      'MainCityScan': 'main_city_scan',
      'gather': 'gather_task',
      'army': 'army_task',
      'email': 'read_email_task',
      'read_email': 'read_email_task',
      'harvest': 'city_harvest_task',
      'city_harvest': 'city_harvest_task',
      'monster': 'monster_task',
      'quest': 'quest_task',
      'tech': 'alliance_tech_task',
      'alliance_tech': 'alliance_tech_task',
      'help': 'alliance_help_task',
      'alliance_help': 'alliance_help_task',
      'bio': 'bio_exploration_task',
      'bio_exploration': 'bio_exploration_task',
      'healing': 'wounded_healing_task',
      'heal': 'wounded_healing_task',
      'wounded_healing': 'wounded_healing_task',
      'officer': 'officer_recruit_task',
      'officer_recruit': 'officer_recruit_task',
      'daily': 'daily_login_task',
      'daily_login': 'daily_login_task',
      'skill': 'commander_skill_task',
      'commander_skill': 'commander_skill_task',
    };
    return aliases[taskKey] || taskKey;
  },

  getTaskMetadata: function(task) {
    if (!task) return null;
    const rawKey = typeof task === 'string' ? task : (task.task_key || task.key || task.id || '');
    const canonKey = this.normalizeTaskKey(rawKey);
    const tasks = this.availableTasks || [];
    return tasks.find(m => m.key === canonKey || m.key === rawKey) || null;
  },

  taskHasUserParameters: function(taskKey, schema) {
    if (schema !== undefined && window.TaskConfigRenderer && typeof window.TaskConfigRenderer.hasUserParameters === 'function') {
      return window.TaskConfigRenderer.hasUserParameters(schema);
    }
    const meta = this.getTaskMetadata(taskKey);
    if (meta && typeof meta.has_user_parameters === 'boolean') return meta.has_user_parameters;
    const canonKey = this.normalizeTaskKey(taskKey);
    if (this.taskSchemas && Object.prototype.hasOwnProperty.call(this.taskSchemas, canonKey)
        && window.TaskConfigRenderer && typeof window.TaskConfigRenderer.hasUserParameters === 'function') {
      return window.TaskConfigRenderer.hasUserParameters(this.taskSchemas[canonKey]);
    }
    return true;
  },

  getTaskDisplayName: function(task) {
    if (!task) return '';
    const rawKey = typeof task === 'string' ? task : (task.task_key || task.key || task.id || '');
    const meta = this.getTaskMetadata(task);
    if (meta) {
      return meta.display_name || meta.name_vi || meta.name || meta.title || rawKey;
    }
    if (typeof task === 'object' && (task.display_name || task.name_vi || task.task_name || task.name)) {
      return task.display_name || task.name_vi || task.task_name || task.name;
    }
    return rawKey;
  },

  getTaskDescription: function(task) {
    if (!task) return '';
    const meta = this.getTaskMetadata(task);
    if (meta) {
      return meta.description_vi || meta.description_en || meta.desc || '';
    }
    if (typeof task === 'object' && (task.description_vi || task.description_en || task.desc)) {
      return task.description_vi || task.description_en || task.desc || '';
    }
    return '';
  },

  isGatherTask: function(task) {
    if (window.ScheduleEditor && typeof window.ScheduleEditor.isGatherTask === 'function') {
      return window.ScheduleEditor.isGatherTask(task);
    }
    if (!task || task.enabled === false) return false;
    if (task.is_gather_march === true) return true;
    const key = task.task_key || task.key || task.id || '';
    if (key === 'gather_task' || key === 'gather') return true;
    if (Array.isArray(this.availableTasks)) {
      const meta = this.availableTasks.find(m => m.key === key);
      if (meta && (meta.is_gather_march === true || meta.key === 'gather_task' || meta.key === 'gather')) return true;
    }
    return false;
  },

  updateGatherModeAvailability: function(notify = true) {
    if (window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
      return window.ScheduleEditor.updateAvailability('studio', this.selectedScript, notify);
    }
    const tasks = (this.selectedScript && this.selectedScript.tasks) ? this.selectedScript.tasks : [];
    const hasGather = tasks.some(t => this.isGatherTask(t));

    const radioGather = document.getElementById('radio-mode-gather');
    const labelGather = document.getElementById('label-mode-gather');
    const subtextGather = document.getElementById('gather-mode-subtext');
    const optGather = document.getElementById('studio-opt-gather');
    let warnEl = document.getElementById('studio-gather-warning');

    if (hasGather) {
      if (radioGather) radioGather.disabled = false;
      if (optGather) {
        optGather.style.opacity = '1';
        optGather.classList.remove('disabled');
      }
      if (labelGather) labelGather.style.opacity = '1';
      if (subtextGather) {
        subtextGather.innerText = 'Đánh thức và chạy lại toàn bộ kịch bản khi lính về.';
        subtextGather.style.color = 'var(--text-muted)';
      }
      if (warnEl) warnEl.remove();
    } else {
      if (radioGather) radioGather.disabled = true;
      if (optGather) {
        optGather.style.opacity = '0.45';
        optGather.classList.add('disabled');
      }
      if (labelGather) labelGather.style.opacity = '0.45';
      if (subtextGather) {
        subtextGather.innerText = 'Chỉ khả dụng khi kịch bản có tác vụ thu gom ngoài thành';
        subtextGather.style.color = '#ef4444';
      }

      // NO SILENT MUTATION: Keep mode and checked state, show red warning
      const isGatherSelected = (radioGather && radioGather.checked) ||
        (optGather && optGather.classList.contains('active')) ||
        (this.selectedScript && (this.selectedScript.schedule_mode === 'GATHER' || (this.selectedScript.schedule_config && this.selectedScript.schedule_config.mode === 'GATHER')));

      if (isGatherSelected) {
        if (!warnEl && optGather) {
          warnEl = document.createElement('div');
          warnEl.id = 'studio-gather-warning';
          warnEl.className = 'gather-mode-warning-badge';
          warnEl.style.cssText = 'color: #ef4444; font-size: 11px; margin-top: 4px; font-weight: 600; padding: 4px 8px; background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 4px;';
          warnEl.innerText = '⚠️ Cảnh báo: Kịch bản đang chọn chế độ Theo đoàn quân thu gom nhưng không có tác vụ thu gom hợp lệ. Vui lòng thêm tác vụ hoặc đổi chế độ lịch trước khi lưu.';
          optGather.appendChild(warnEl);
        } else if (warnEl) {
          warnEl.style.display = 'block';
        }
      } else if (warnEl) {
        warnEl.remove();
      }
    }
  },

  // Script with both tasks: Monster is fixed first and Gather last (the
  // backend enforces the same order). Returns true when the order is locked.
  // "Quái chạy trước tiên" switched off: Monster stays where the user put it.
  pinMonsterAndGather: function(tasks) {
    const monster = this.selectedScript?.monster_first === false ? 1 : 0;
    const rank = t => ({ monster_task: monster, gather_task: 2 })[this.normalizeTaskKey(t.task_key)] ?? 1;
    const has = key => tasks.some(t => this.normalizeTaskKey(t.task_key) === key);
    const locked = has('monster_task') && has('gather_task');
    if (locked) tasks.sort((a, b) => rank(a) - rank(b));
    return locked;
  },

  isPinnedTask: function(tasks, idx) {
    const key = t => this.normalizeTaskKey(t.task_key);
    const fixed = this.selectedScript?.monster_first === false ? ['gather_task'] : ['monster_task', 'gather_task'];
    return fixed.includes(key(tasks[idx])) &&
      tasks.some(t => key(t) === 'monster_task') && tasks.some(t => key(t) === 'gather_task');
  },

  renderScriptSequence: function() {
    const container = document.getElementById('studio-sequence-list');
    if (!container) return;

    const tasks = (this.selectedScript && this.selectedScript.tasks) ? this.selectedScript.tasks : [];
    this.pinMonsterAndGather(tasks);
    this.renderScriptRules(this.selectedScript);

    if (tasks.length === 0) {
      container.innerHTML = `
        <div id="studio-sequence-empty" style="padding: 32px 16px; text-align: center; color: var(--text-muted); font-size: 12.5px;">
          Kịch bản chưa có tác vụ nào. Chọn tác vụ từ Kho bên dưới để thêm.
        </div>
      `;
      return;
    }

    container.innerHTML = '';
    tasks.forEach((t, idx) => {
      const taskMeta = this.availableTasks.find(m => m.key === t.task_key);
      const nameVi = taskMeta ? taskMeta.name_vi : t.task_key;
      const descVi = taskMeta ? taskMeta.description_vi : '';
      const iconSvg = this.getTaskIconSvg(taskMeta || { key: t.task_key });
      const hasUserParams = this.taskHasUserParameters(t.task_key);
      const conditions = window.TaskConfigRenderer?.conditionSummary?.(t.config || {}) || '';
      const pinned = this.isPinnedTask(tasks, idx);
      const cannotMove = step => pinned || !tasks[idx + step] || this.isPinnedTask(tasks, idx + step);
      const handle = pinned
        ? `<span style="cursor: default;" title="Cố định: ${this.selectedScript?.monster_first === false ? '' : 'Diệt quái luôn chạy đầu, '}Thu thập luôn chạy cuối">🔒</span>`
        : '<span class="drag-handle" style="cursor: grab; color: var(--text-muted);" title="Kéo để đổi thứ tự">⋮⋮</span>';

      const row = document.createElement('div');
      row.className = 'task-row';
      row.setAttribute('data-task-index', idx);
      row.setAttribute('data-task-key', t.task_key);
      row.setAttribute('data-has-user-parameters', hasUserParams ? 'true' : 'false');
      row.style.marginBottom = '8px';

      row.innerHTML = `
        <div class="task-header-row" onclick="AOZApp.toggleTaskInline(${idx})">
          <div style="display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1;">
            ${handle}
            <span class="badge badge-neutral" style="font-size: 11px; font-weight: 700; flex-shrink: 0;">#${idx + 1}</span>
            <span class="task-icon-box" style="width: 24px; height: 24px; flex-shrink: 0; display: flex; align-items: center; justify-content: center;">${iconSvg}</span>
            <div style="min-width: 0; flex: 1;">
              <div style="font-weight: 600; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${nameVi}</div>
              <div style="font-size: 11px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${descVi}</div>
              <div class="task-conditions" data-conditions>${conditions}</div>
            </div>
          </div>
          <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
            <span class="badge badge-neutral" id="ind-task-${idx}" data-has-user-parameters="${hasUserParams ? 'true' : 'false'}" style="font-size: 10px;">${hasUserParams ? 'Cấu hình ▾' : 'Tự động'}</span>
            <button type="button" class="btn btn-secondary btn-sm task-move-up" ${cannotMove(-1) ? 'disabled' : ''} onclick="event.stopPropagation(); AOZApp.moveTaskInSequence(${idx}, -1)" title="Di chuyển lên" aria-label="Di chuyển lên">↑</button>
            <button type="button" class="btn btn-secondary btn-sm task-move-down" ${cannotMove(1) ? 'disabled' : ''} onclick="event.stopPropagation(); AOZApp.moveTaskInSequence(${idx}, 1)" title="Di chuyển xuống" aria-label="Di chuyển xuống">↓</button>
            <button class="btn btn-secondary btn-sm" style="color: var(--color-danger); padding: 2px 8px;" onclick="event.stopPropagation(); AOZApp.removeTaskFromSequence(${idx})" title="Xóa tác vụ">✕</button>
          </div>
        </div>
        <div class="task-inline-panel" id="task-inline-panel-${idx}" style="display: none; padding: 14px; border-top: 1px solid var(--border-subtle); background: rgba(0,0,0,0.12);">
          <div style="font-size: 11.5px; font-weight: 600; color: var(--text-secondary); margin-bottom: 6px;">${hasUserParams ? 'Tham số tác vụ:' : 'Tác vụ chạy tự động'}</div>
          <div id="task-config-form-container-${idx}">
            <div style="font-size: 12px; color: var(--text-muted);">⏳ Đang tải biểu mẫu...</div>
          </div>
        </div>
      `;
      container.appendChild(row);
    });

    if (typeof initDragDrop === 'function') {
      initDragDrop('studio-sequence-list', '.task-row', () => this.handleSequenceReorder());
    }
  },

  moveTaskInSequence: function(idx, direction) {
    const tasks = this.selectedScript?.tasks;
    if (!Array.isArray(tasks) || !Number.isInteger(idx) || ![-1, 1].includes(direction)) return;
    const next = idx + direction;
    if (idx < 0 || idx >= tasks.length || next < 0 || next >= tasks.length) return;
    // Capture any open form before changing the indices used to collect it.
    document.querySelectorAll('#studio-sequence-list .task-row').forEach(row => {
      const i = Number(row.dataset.taskIndex);
      const form = document.getElementById(`task-config-form-container-${i}`);
      if (form && tasks[i] && window.TaskConfigRenderer) {
        Object.assign(tasks[i].config || (tasks[i].config = {}), window.TaskConfigRenderer.collectValues(form));
      }
    });
    [tasks[idx], tasks[next]] = [tasks[next], tasks[idx]];
    this.renderScriptSequence();
    this.saveCurrentScript(true, true);
  },

  handleSequenceReorder: function() {
    if (!this.selectedScript || !this.selectedScript.tasks) return;
    const newTasks = [];
    document.querySelectorAll('#studio-sequence-list .task-row').forEach(row => {
      const idx = parseInt(row.getAttribute('data-task-index'), 10);
      if (!isNaN(idx) && this.selectedScript.tasks[idx]) {
        newTasks.push(this.selectedScript.tasks[idx]);
      }
    });
    this.selectedScript.tasks = newTasks;
    this.renderScriptSequence();
    this.saveCurrentScript(true);
  },

  toggleTaskInline: function(idx) {
    const panel = document.getElementById(`task-inline-panel-${idx}`);
    const badge = document.getElementById(`ind-task-${idx}`);
    if (!panel) return;

    const isOpen = (panel.style.display === 'block');

    // Accordion: Close other panels
    document.querySelectorAll('#studio-sequence-list .task-inline-panel').forEach(p => p.style.display = 'none');
    document.querySelectorAll('#studio-sequence-list [id^="ind-task-"]').forEach(b => {
      b.innerText = b.dataset.hasUserParameters === 'false' ? 'Tự động' : 'Cấu hình ▾';
    });

    if (!isOpen) {
      panel.style.display = 'block';
      if (badge && badge.dataset.hasUserParameters !== 'false') badge.innerText = 'Đóng ▴';
      this.renderTaskConfigForm(idx);
    }
  },

  renderTaskConfigForm: function(idx) {
    const container = document.getElementById(`task-config-form-container-${idx}`);
    if (!container || !this.selectedScript || !this.selectedScript.tasks[idx]) return;

    const task = this.selectedScript.tasks[idx];
    const taskKey = task.task_key;

    const renderWithSchema = (schema) => {
      if (window.TaskConfigRenderer && typeof window.TaskConfigRenderer.render === 'function') {
        window.TaskConfigRenderer.render(container, schema, task.config || {}, () => {
          const vals = window.TaskConfigRenderer.collectValues(container);
          task.config = Object.assign({}, task.config || {}, vals);
          const line = container.closest('.task-row')?.querySelector('[data-conditions]');
          if (line) line.textContent = window.TaskConfigRenderer.conditionSummary(vals);
          // Sync with cached script list entry and auto-save Global Script
          if (Array.isArray(this.scripts)) {
            const cached = this.scripts.find(s => s.id === this.selectedScript.id);
            if (cached && Array.isArray(cached.tasks) && cached.tasks[idx]) {
              cached.tasks[idx].config = Object.assign({}, task.config);
            }
          }
          this.saveCurrentScript(true, true);
        });
      }
    };

    if (this.taskSchemas[taskKey]) {
      renderWithSchema(this.taskSchemas[taskKey]);
    } else if (this.bridges.task_bridge) {
      this.bridges.task_bridge.getTaskSchema(taskKey, (schemaJson) => {
        try {
          const schema = JSON.parse(schemaJson);
          this.taskSchemas[taskKey] = schema;
          renderWithSchema(schema);
        } catch (e) {
          console.error('[AOZApp] Error parsing task schema:', e);
        }
      });
    }
  },

  addTaskToCurrentScript: function(taskKey) {
    if (!this.selectedScriptId || !this.selectedScript) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn hoặc tạo kịch bản trước khi thêm tác vụ!');
      return;
    }

    const taskMeta = (this.availableTasks || []).find(t => t.key === taskKey);
    if (taskMeta && taskMeta.user_addable === false) {
      if (typeof showToast === 'function') showToast(`Tác vụ '${taskMeta.name_vi || taskKey}' chỉ được giữ để tương thích kịch bản cũ, không thể thêm mới!`);
      return;
    }
    if (taskMeta && taskMeta.is_available === false) {
      if (typeof showToast === 'function') showToast(`Tác vụ '${taskMeta.name_vi || taskKey}' đang phát triển, chưa thể thêm vào kịch bản!`);
      return;
    }

    const name = taskMeta ? taskMeta.name_vi : taskKey;

    const addWithConfig = (cfg) => {
      if (!this.selectedScript.tasks) this.selectedScript.tasks = [];
      this.selectedScript.tasks.push({
        task_key: taskKey,
        enabled: true,
        custom_schedule: null,
        config: cfg || {}
      });

      this.updateGatherModeAvailability(true);
      this.renderScriptSequence();
      this.renderAvailableTasksWarehouse();
      this.saveCurrentScript(true);
      if (typeof showToast === 'function') showToast(`Đã thêm tác vụ '${name}' vào kịch bản!`);
    };

    if (this.bridges.task_bridge) {
      this.bridges.task_bridge.getDefaultConfig(taskKey, (cfgJson) => {
        try {
          const cfg = JSON.parse(cfgJson);
          addWithConfig(cfg);
        } catch (e) {
          addWithConfig({});
        }
      });
    } else {
      addWithConfig({});
    }
  },

  validateScriptSchedule: function(scriptDraft) {
    const draft = scriptDraft || this.selectedScript;
    if (!draft) return { valid: false, error: 'Chưa có kịch bản được chọn.' };

    let mode = 'INTERVAL';
    if (draft.schedule_config && draft.schedule_config.mode) {
      mode = draft.schedule_config.mode;
    } else if (draft.schedule_mode) {
      mode = draft.schedule_mode;
    } else if (window.ScheduleEditor && typeof window.ScheduleEditor.getConfig === 'function') {
      const cfg = window.ScheduleEditor.getConfig('studio');
      if (cfg && cfg.mode) mode = cfg.mode;
    }

    if (mode === 'GATHER') {
      let isGatherDriven = false;
      if (window.ScheduleEditor && typeof window.ScheduleEditor.getScheduleCapabilities === 'function') {
        const caps = window.ScheduleEditor.getScheduleCapabilities(draft);
        isGatherDriven = caps.gatherDriven;
      } else {
        const tasks = (draft.tasks || []);
        isGatherDriven = tasks.some(t => this.isGatherTask(t));
      }

      if (!isGatherDriven) {
        return {
          valid: false,
          error: 'Chế độ lập lịch "Theo đoàn quân thu gom" yêu cầu kịch bản phải có ít nhất một tác vụ Thu gom tài nguyên hợp lệ. Vui lòng thêm tác vụ thu gom hoặc chọn chế độ lịch khác trước khi lưu.'
        };
      }
    }
    return { valid: true };
  },

  removeTaskFromSequence: function(idx) {
    if (!this.selectedScript || !this.selectedScript.tasks) return;
    this.selectedScript.tasks.splice(idx, 1);
    this.updateGatherModeAvailability(true);
    this.renderScriptSequence();
    this.renderAvailableTasksWarehouse();

    const val = this.validateScriptSchedule(this.selectedScript);
    if (val.valid) {
      this.saveCurrentScript(true);
      if (typeof showToast === 'function') showToast('Đã gỡ tác vụ khỏi kịch bản!');
    } else {
      if (typeof showToast === 'function') {
        showToast('Đã gỡ tác vụ. ' + val.error, 'warning');
      }
    }
  },

  saveCurrentScript: function(silent = false, skipReload = false) {
    if (!this.selectedScriptId || !this.selectedScript || !this.bridges.script_bridge) return;

    // Collect values from any currently open task form
    document.querySelectorAll('#studio-sequence-list .task-row').forEach(row => {
      const idx = parseInt(row.getAttribute('data-task-index'), 10);
      const container = document.getElementById(`task-config-form-container-${idx}`);
      if (container && window.TaskConfigRenderer && this.selectedScript.tasks[idx]) {
        const vals = window.TaskConfigRenderer.collectValues(container);
        if (vals && Object.keys(vals).length > 0) {
          this.selectedScript.tasks[idx].config = Object.assign({}, this.selectedScript.tasks[idx].config || {}, vals);
        }
      }
    });

    // Collect schedule config
    let schedConfig = { mode: 'INTERVAL', interval_minutes: 30 };
    if (window.ScheduleEditor && typeof window.ScheduleEditor.getConfig === 'function') {
      schedConfig = window.ScheduleEditor.getConfig('studio');
    }

    // Validation check: GATHER mode requires at least one valid gather task
    const validationResult = this.validateScriptSchedule({
      tasks: this.selectedScript.tasks,
      schedule_mode: schedConfig.mode,
      schedule_config: schedConfig
    });
    if (!validationResult.valid) {
      if (typeof showToast === 'function') {
        showToast(validationResult.error, 'error');
      }
      return false;
    }

    const payload = {
      id: this.selectedScript.id,
      name: this.selectedScript.name,
      schedule_mode: schedConfig.mode || 'INTERVAL',
      schedule_config: schedConfig,
      level_from: Number(this.selectedScript.level_from) || 0,
      level_to: Number(this.selectedScript.level_to) || 0,
      monster_first: this.selectedScript.monster_first !== false,
      tasks: (this.selectedScript.tasks || []).map(t => ({
        task_key: t.task_key,
        enabled: t.enabled !== false,
        custom_schedule: t.custom_schedule || null,
        config: t.config || {}
      }))
    };

    if (skipReload) {
      this._pendingQuietScriptSignals = (this._pendingQuietScriptSignals || 0) + 1;
    }

    this.bridges.script_bridge.saveScript(JSON.stringify(payload), (resJson) => {
      try {
        const res = JSON.parse(resJson);
        if (!res.success && skipReload) {
          this._pendingQuietScriptSignals = Math.max(0, (this._pendingQuietScriptSignals || 0) - 1);
        }
        if (res.success) {
          if (!silent && typeof showToast === 'function') {
            showToast(`Đã lưu kịch bản '${this.selectedScript ? this.selectedScript.name : ''}' thành công!`);
          }
          if (!skipReload) {
            this.loadScripts(this.selectedScriptId);
          }
        }
      } catch (e) {
        if (skipReload) this._pendingQuietScriptSignals = Math.max(0, (this._pendingQuietScriptSignals || 0) - 1);
        console.error('[AOZApp] Error saveScript:', e);
      }
    });
  },

  executeCreateNewScript: function() {
    const nameInp = document.getElementById('new-script-name-input');
    const name = (nameInp && nameInp.value.trim()) ? nameInp.value.trim() : 'Kịch bản Mới';
    const schedConfig = window.ScheduleEditor ? window.ScheduleEditor.getConfig('new_script') : { mode: 'INTERVAL' };
    const mode = (schedConfig && schedConfig.mode) ? schedConfig.mode : 'INTERVAL';

    if (!this.bridges.script_bridge) return;
    this.bridges.script_bridge.createScript(name, mode, JSON.stringify(schedConfig), (resJson) => {
      try {
        const res = JSON.parse(resJson);
        if (res.success) {
          if (typeof closeModal === 'function') closeModal('modal-create-script');
          if (nameInp) nameInp.value = '';
          if (typeof showToast === 'function') showToast(`Đã tạo kịch bản mới '${name}'!`);
          this.loadScripts(res.id);
        } else {
          if (typeof showToast === 'function') showToast(`Lỗi: ${res.error || 'Tạo kịch bản thất bại'}`);
        }
      } catch (e) {
        console.error('[AOZApp] Error createScript:', e);
      }
    });
  },

  openDuplicateScriptModal: function() {
    if (typeof openDuplicateScriptModal === 'function') {
      openDuplicateScriptModal();
    }
  },

  executeCreateDuplicateScript: function() {
    if (!this.selectedScriptId || !this.bridges.script_bridge) return;

    const nameInput = document.getElementById('dup-script-name');
    const errorMsg = document.getElementById('dup-error-msg');
    const name = nameInput ? nameInput.value.trim() : '';

    if (!name) {
      if (errorMsg) {
        errorMsg.innerText = 'Vui lòng nhập tên kịch bản mới.';
        errorMsg.style.display = 'block';
      }
      return;
    }

    const selectedTasks = [];
    document.querySelectorAll('#dup-tasks-container .dup-task-row').forEach(row => {
      const cb = row.querySelector('input[type="checkbox"]');
      if (cb && cb.checked) {
        const k = row.getAttribute('data-task-key');
        if (k) selectedTasks.push(k);
      }
    });

    if (selectedTasks.length === 0) {
      if (errorMsg) {
        errorMsg.innerText = 'Kịch bản phải có ít nhất 1 tác vụ được chọn.';
        errorMsg.style.display = 'block';
      }
      return;
    }

    this.bridges.script_bridge.duplicateScript(this.selectedScriptId, name, JSON.stringify(selectedTasks), (resJson) => {
      try {
        const res = JSON.parse(resJson);
        if (res.success) {
          if (typeof closeModal === 'function') closeModal('modal-duplicate-script');
          if (typeof showToast === 'function') showToast(`Đã nhân bản kịch bản mới '${name}'!`);
          this.loadScripts(res.id);
        } else {
          if (errorMsg) {
            errorMsg.innerText = res.error || 'Nhân bản kịch bản thất bại.';
            errorMsg.style.display = 'block';
          }
        }
      } catch (e) {
        console.error('[AOZApp] Error duplicateScript:', e);
      }
    });
  },

  confirmDeleteCurrentScript: function() {
    if (!this.selectedScriptId || !this.bridges.script_bridge) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn Kịch bản cần xóa!');
      return;
    }

    const scriptName = this.selectedScript ? this.selectedScript.name : 'Kịch bản';
    const targetNameEl = document.getElementById('del-script-target-name');
    if (targetNameEl) targetNameEl.innerText = scriptName;

    this.bridges.script_bridge.getScriptUsage(this.selectedScriptId, (usageJson) => {
      try {
        const usage = JSON.parse(usageJson);
        const impactBox = document.getElementById('del-script-impact-box');
        const impactText = document.getElementById('del-script-impact-text');
        const unassignedText = document.getElementById('del-script-unassigned-text');

        if (usage.in_use || (usage.profile_count > 0) || (usage.account_count > 0)) {
          if (impactBox) impactBox.style.display = 'block';
          if (unassignedText) unassignedText.style.display = 'none';
          if (impactText) {
            impactText.innerHTML = `Đang áp dụng cho: <b>${usage.profile_count || 0} Hồ sơ</b> · <b>${usage.account_count || 0} Tài khoản</b>`;
          }
        } else {
          if (impactBox) impactBox.style.display = 'none';
          if (unassignedText) unassignedText.style.display = 'block';
        }
      } catch (e) {
        console.error('[AOZApp] Error getScriptUsage:', e);
      }
      if (typeof openModal === 'function') openModal('modal-confirm-delete-script');
    });
  },

  executeDeleteScript: function() {
    if (!this.selectedScriptId || !this.bridges.script_bridge) return;
    const targetId = this.selectedScriptId;
    if (typeof closeModal === 'function') closeModal('modal-confirm-delete-script');

    const handleResult = (res) => {
      if (res.status === 'ALREADY_ABSENT') {
        if (typeof showToast === 'function') showToast(res.message || 'Kịch bản đã được xóa trước đó. Danh sách đã được cập nhật.');
        this.selectedScriptId = null;
        this.selectedScript = null;
        this.loadScripts();
      } else if (res.status === 'DELETED' || res.success) {
        if (typeof showToast === 'function') showToast(res.message || 'Đã xóa vĩnh viễn Kịch bản!');
        this.selectedScriptId = null;
        this.selectedScript = null;
        this.loadScripts();
      } else {
        if (typeof showToast === 'function') showToast('Lỗi: ' + (res.error || 'Không thể xóa Kịch bản!'));
      }
    };

    if (typeof this.bridges.script_bridge.deleteScriptSafe === 'function') {
      this.bridges.script_bridge.deleteScriptSafe(targetId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          handleResult(res);
        } catch (e) {
          console.error('[AOZApp] Error deleteScriptSafe:', e);
          handleResult({ success: false, status: 'ERROR', error: String(e) });
        }
      });
    } else {
      this.bridges.script_bridge.forceDeleteScript(targetId, (success) => {
        if (success) {
          handleResult({ success: true, status: 'DELETED', message: 'Đã xóa vĩnh viễn Kịch bản!' });
        } else {
          handleResult({ success: false, status: 'ERROR', error: 'Không thể xóa Kịch bản!' });
        }
      });
    }
  },

  // ===========================================================================
  // 5. EXECUTION CONTROLS & SCHEDULER QUEUE
  // ===========================================================================

  refreshSchedulerQueue: function() {
    if (!this.bridges.execution_bridge) return;
    this.bridges.execution_bridge.getSchedulerEntries((entriesJson) => {
      try {
        this.schedulerQueue = JSON.parse(entriesJson);
        this.renderSchedulerQueue();
      } catch (e) {
        console.error('[AOZApp] Error getSchedulerEntries:', e);
      }
    });
  },

  renderSchedulerQueue: function() {
    const tbody = document.getElementById('overview-scheduler-tbody');
    const badge = document.getElementById('overview-scheduler-badge');
    const statWaiting = document.getElementById('stat-waiting-count');

    if (badge) badge.innerText = `${this.schedulerQueue.length} Lượt Đang Chờ`;
    if (statWaiting) statWaiting.innerText = this.schedulerQueue.length;
    if (!tbody) return;

    if (this.schedulerQueue.length === 0) {
      tbody.innerHTML = `
        <tr id="scheduler-empty-row">
          <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 32px 16px;">
            Chưa có lịch trình thực thi nào trong hàng đợi.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = '';
    this.schedulerQueue.forEach(item => {
      const row = document.createElement('tr');
      row.innerHTML = `
        <td><span style="font-family: var(--font-mono); font-size: 12px;">${item.scheduled_time || '—'}</span></td>
        <td><span class="badge badge-info" style="font-size: 10px;">${item.countdown || 'Đang chờ'}</span></td>
        <td><b>${item.profile_name || 'Profile'}</b> / ${item.account_name || 'Tài khoản'}</td>
        <td>${item.script_name || 'Kịch bản'}</td>
        <td><span class="badge badge-neutral" style="font-size: 10px;">${item.mode || 'INTERVAL'}</span></td>
        <td style="text-align: right;">
          <span class="badge badge-neutral" style="font-size: 11px;">Điều khiển trên Dashboard</span>
        </td>
      `;
      tbody.appendChild(row);
    });
  },

  // Lịch còn lại từ lần mở app trước, hoặc từ các máy đã dừng: hỏi chạy tiếp lịch cũ hay lịch mới.
  // whenEmpty chỉ có khi người dùng bấm "Chạy tất cả": không còn lịch cũ thì chạy luôn như thường.
  askSavedSchedule: function(deviceType, whenEmpty) {
    const eb = this.bridges.execution_bridge;
    if (!eb || typeof eb.getSavedSchedule !== 'function') {
      if (whenEmpty) whenEmpty();
      return;
    }
    eb.getSavedSchedule(deviceType, (resJson) => {
      let rows = [];
      try { rows = JSON.parse(resJson) || []; } catch (e) { console.error('[AOZApp] getSavedSchedule', e); }
      if (!rows.length) {
        if (whenEmpty) whenEmpty();
        return;
      }
      const when = (r) => {
        const t = new Date(r.due * 1000);
        const two = (n) => String(n).padStart(2, '0');
        const text = `${two(t.getHours())}:${two(t.getMinutes())} ${two(t.getDate())}/${two(t.getMonth() + 1)}`;
        return r.overdue ? `${text} · đã đến giờ, chạy bù ngay` : text;
      };
      const who = (r) => `<b style="color: #e2e8f0;">${this.escapeHtml(r.account)}</b> <span style="color: #8da2bb;">${this.escapeHtml(r.profile)} · ${this.escapeHtml(r.script)}</span>`;
      const list = rows.filter(r => !r.unscheduled).map(r => `
        <div style="display: flex; justify-content: space-between; gap: 12px;">
          <span>${who(r)}</span>
          <span style="color: ${r.overdue ? '#fbbf24' : '#92baff'}; white-space: nowrap;">${when(r)}</span>
        </div>`).join('');
      // Lịch cũ không có các tài khoản này nên sẽ bỏ qua, trừ khi được tick. Mới thêm (chưa chạy lần nào) thì tick sẵn.
      const extra = rows.filter(r => r.unscheduled).sort((a, b) => b.never_ran - a.never_ran).map(r => `
        <label style="display: flex; justify-content: space-between; gap: 12px; cursor: pointer;">
          <span><input type="checkbox" class="schedule-extra" value="${this.escapeHtml(r.account_id)}" ${r.never_ran ? 'checked' : ''}> ${who(r)}</span>
          <span style="color: ${r.never_ran ? '#34d399' : '#8da2bb'}; white-space: nowrap;">${r.to_create ? 'chưa tạo, sẽ tạo mới' : (r.never_ran ? 'mới thêm' : 'đã từng chạy')}</span>
        </label>`).join('');
      const body = `
        <div class="modal-summary" style="max-height: 240px; overflow-y: auto;">${list}</div>
        ${extra ? `<p style="margin: 8px 0 4px; color: #fbbf24; font-size: 12px;"><b>Chưa có trong lịch cũ.</b> Tick tài khoản muốn chạy ngay cùng lịch cũ, không tick thì bị bỏ qua:</p>
        <div class="modal-summary" style="max-height: 180px; overflow-y: auto;">${extra}</div>` : ''}
        <p style="margin: 8px 0 0; color: #cbd5e1; font-size: 12px;"><b>Lịch cũ:</b> chạy tiếp đúng giờ đã hẹn, lượt nào lỡ thì chạy bù ngay. Máy chưa cắm vẫn được giữ lịch.</p>
        <p style="margin: 4px 0 0; color: #cbd5e1; font-size: 12px;"><b>Lịch mới:</b> bỏ các mốc trên, chạy mọi tài khoản từ đầu ngay bây giờ rồi hẹn giờ lại.</p>`;
      const scope = deviceType === 'PHONE' ? 'PHONE' : '';
      this.openV6Dialog('Chạy tiếp lịch cũ hay lịch mới?', body, `
        <button class="btn" onclick="AOZApp.closeV6Dialog()">Để sau</button>
        <button class="btn" onclick="AOZApp.startNewSchedule('${scope}')">Chạy lịch mới</button>
        <button class="btn primary" onclick="AOZApp.resumeSchedule('${scope}')">Tiếp tục lịch cũ</button>`);
    });
  },

  resumeSchedule: function(deviceType) {
    const extra = [...document.querySelectorAll('.schedule-extra:checked')].map(box => box.value);
    this.closeV6Dialog();
    this.bridges.execution_bridge.resumeSchedule(deviceType, JSON.stringify(extra), (resJson) => {
      const res = JSON.parse(resJson);
      const parts = [];
      if (res.error) parts.push(`Lỗi: ${res.error}`);
      if ((res.started || []).length) parts.push(`Chạy tiếp lịch cũ: ${res.started.join(', ')}`);
      if ((res.offline || []).length) parts.push(`Chưa kết nối, vẫn giữ lịch: ${res.offline.join(', ')}`);
      if ((res.blocked || []).length) parts.push(`Đang bị khóa, vẫn giữ lịch: ${res.blocked.join(', ')}`);
      if (typeof showToast === 'function') showToast(parts.join('. ') || 'Không còn lịch cũ để chạy tiếp.');
      this.refreshDashboard(false);
    });
  },

  startNewSchedule: function(deviceType) {
    this.closeV6Dialog();
    if (typeof showToast === 'function') showToast('Đang chạy lịch mới...');
    this.bridges.execution_bridge.startNewSchedule(deviceType);
    this.refreshDashboard(false);
  },

  triggerRunAll: function() {
    this.askSavedSchedule('', () => this.runAllNow());
  },

  triggerRunAllPhone: function() {
    this.askSavedSchedule('PHONE', () => this.runAllPhoneNow());
  },

  runAllNow: function() {
    if (typeof showToast === 'function') showToast('Đang phát lệnh khởi động toàn bộ hệ thống...');
    if (this.bridges.execution_bridge) {
      this.bridges.execution_bridge.startRunAll();
    }
  },

  runAllPhoneNow: function() {
    if (typeof showToast === 'function') showToast('Đang phát lệnh khởi động toàn bộ Phone sẵn sàng...');
    if (this.bridges.execution_bridge) {
      if (typeof this.bridges.execution_bridge.startRunAllPhone === 'function') {
        this.bridges.execution_bridge.startRunAllPhone();
      } else if (typeof this.bridges.execution_bridge.startRunAllScoped === 'function') {
        this.bridges.execution_bridge.startRunAllScoped('PHONE');
      }
    }
  },

  triggerStopAll: function() {
    if (typeof closeModal === 'function') closeModal('modal-confirm-stop-all');
    if (typeof showToast === 'function') showToast('Đang phát lệnh dừng toàn bộ chu trình...');
    this.updateExecutionStatus({ is_running: true, state: 'STOPPING' });
    const btn = document.getElementById('btn-stop-all');
    if (btn) btn.disabled = true;
    if (this.bridges.execution_bridge) {
      this.bridges.execution_bridge.stopAll();
    }
  },

  // ===========================================================================
  // 6. LOGS & TELEMETRY
  // ===========================================================================

  appendLogEntry: function(level, message, timestamp) {
    const tableBody = document.getElementById('log-table-tbody');
    if (!tableBody) return;

    const emptyRow = document.getElementById('log-empty-row');
    if (emptyRow) emptyRow.remove();

    const row = document.createElement('tr');
    const colorMap = {
      'INFO': 'var(--accent)',
      'WARNING': 'var(--color-warning)',
      'ERROR': 'var(--color-danger)',
      'DEBUG': 'var(--text-muted)'
    };
    const col = colorMap[level] || 'var(--text-main)';

    row.innerHTML = `
      <td style="font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted);">${timestamp || new Date().toLocaleTimeString()}</td>
      <td style="font-weight: 500; font-size: 12px;">Hệ thống</td>
      <td><span class="badge" style="background: rgba(255,255,255,0.06); color: ${col}; font-size: 10px;">${level}</span></td>
      <td style="font-size: 12px; color: var(--text-secondary);">ExecutionEngine</td>
      <td style="font-size: 12.5px;">${message}</td>
    `;
    tableBody.prepend(row);
  },

  updateLogFilterProfiles: function() {
    const select = document.getElementById('log-filter-profile');
    if (!select) return;
    const currentVal = select.value;
    select.innerHTML = '<option value="ALL">Tất cả Profile</option>';
    this.profiles.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p.id;
      opt.innerText = p.name;
      if (p.id === currentVal) opt.selected = true;
      select.appendChild(opt);
    });
    if (select._aozSelect && typeof select._aozSelect.syncFromSelect === 'function') {
      select._aozSelect.syncFromSelect();
    }
  },

  updateExecutionStatus: function(status) {
    console.log('[AOZApp] Status updated:', status);
    if (status.is_running !== undefined) {
      const runningEl = document.getElementById('stat-running-count');
      if (runningEl && !status.is_running) runningEl.innerText = '0';
    }
    this.updateUIStateMatrix();
  },

  bindDOMEvents: function() {
    // Hook Run All & Stop All buttons
    const runAllBtn = document.getElementById('btn-run-all') || document.querySelector('button[onclick*="triggerRunAll"]');
    if (runAllBtn) {
      runAllBtn.onclick = () => this.triggerRunAll();
    }
    const runAllPhoneBtn = document.getElementById('btn-run-all-phone') || document.querySelector('button[onclick*="triggerRunAllPhone"]');
    if (runAllPhoneBtn) {
      runAllPhoneBtn.onclick = () => this.triggerRunAllPhone();
    }
    const stopAllBtn = document.getElementById('btn-stop-all');
    if (stopAllBtn) {
      stopAllBtn.onclick = () => this.triggerStopAll();
    }
    // Hook window.switchTab to synchronize view state
    if (typeof window.switchTab === 'function') {
      const origSwitchTab = window.switchTab;
      window.switchTab = (tabId) => {
        origSwitchTab(tabId);
        this.switchView(tabId);
      };
    }

    // Replace native selects with AozSelect custom dropdowns
    if (window.AozSelect) {
      const logLevelSel = document.getElementById('filterLogLevel') || document.querySelector('select[onchange*="filterLogLevel"]');
      if (logLevelSel) {
        window.AozSelect.replace(logLevelSel, (val) => {
          if (typeof filterLogLevel === 'function') filterLogLevel(val);
        });
      }

      const logProfSel = document.getElementById('log-filter-profile');
      if (logProfSel) {
        window.AozSelect.replace(logProfSel, (val) => {
          if (typeof filterLogsByProfile === 'function') filterLogsByProfile(val);
        });
      }

      const langSel = document.getElementById('settings-language-select');
      if (langSel) window.AozSelect.replace(langSel);

      const themeSel = document.getElementById('settings-theme-select');
      if (themeSel) window.AozSelect.replace(themeSel);

      const profScriptSel = document.getElementById('select-profile-script');
      if (profScriptSel) window.AozSelect.replace(profScriptSel);

      const accScriptSel = document.getElementById('select-acc-script');
      if (accScriptSel) window.AozSelect.replace(accScriptSel);

      const dashDevTypeSel = document.getElementById('dash-filter-device-type');
      if (dashDevTypeSel) window.AozSelect.replace(dashDevTypeSel, () => this.applyDashboardFilters());

      const dashBotStatusSel = document.getElementById('dash-filter-bot-status');
      if (dashBotStatusSel) window.AozSelect.replace(dashBotStatusSel, () => this.applyDashboardFilters());

      window.AozSelect.replaceAll('select.select-field');
    }

    // Dismiss V6 lane dropdown menus when clicking outside
    document.addEventListener('click', (ev) => {
      if (!ev.target.closest('.more')) {
        document.querySelectorAll('.menubox').forEach(m => m.classList.remove('open'));
      }
    });
  },

  // ===========================================================================
  // APPLY SCRIPT MODAL (BUG-02)
  // ===========================================================================

  openApplyScriptModal: function(scriptId = null) {
    this.applyScriptTargetId = scriptId || this.selectedScriptId;
    if (!this.applyScriptTargetId) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn một kịch bản trước khi áp dụng!', 'warning');
      return;
    }

    if (this.selectedScript && this.selectedScript.id === this.applyScriptTargetId) {
      this.saveCurrentScript(true, true);
    }

    const script = (this.scripts || []).find(s => s.id === this.applyScriptTargetId) || this.selectedScript;
    const scriptName = script ? script.name : 'Chưa chọn';

    const titleEl = document.getElementById('apply-script-title');
    if (titleEl) {
      titleEl.innerText = `Kịch bản: ${scriptName}`;
    }

    // Reset selection sets and filters
    this.selectedApplyProfileIds = new Set();
    this.selectedApplyAccountIds = new Set();
    this.applyFilterText = '';
    this.applyFilterKind = 'ALL';

    const searchInput = document.querySelector('#modal-apply-script input[placeholder*="Tìm Profile"]');
    if (searchInput) searchInput.value = '';
    const kindSelect = document.querySelector('#modal-apply-script select');
    if (kindSelect) kindSelect.value = 'ALL';

    // Ensure profiles data is available
    if (!this.profiles || this.profiles.length === 0) {
      if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.getProfiles === 'function') {
        this.bridges.profile_bridge.getProfiles((jsonStr) => {
          try {
            this.profiles = JSON.parse(jsonStr);
          } catch (e) {
            console.error('[AOZApp] Error loading profiles for apply modal:', e);
          }
          this.renderApplyTargetsList();
        });
      } else {
        this.renderApplyTargetsList();
      }
    } else {
      this.renderApplyTargetsList();
    }

    if (typeof openModal === 'function') {
      openModal('modal-apply-script');
    }
  },

  renderApplyTargetsList: function() {
    const container = document.getElementById('apply-targets-list');
    if (!container) return;

    if (!this.profiles || this.profiles.length === 0) {
      container.innerHTML = `
        <div style="padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;">
          Chưa có Profile điều khiển nào để áp dụng kịch bản.
        </div>
      `;
      return;
    }

    container.innerHTML = '';
    this.profiles.forEach(p => {
      const isLD = (p.device_type === 'LDPLAYER');
      const isConnected = Boolean(p.is_connected);
      const execStatus = (p.status || 'IDLE').toUpperCase();
      const isBlocked = (execStatus === 'BLOCKED');
      const statusColor = isConnected ? (isBlocked ? 'var(--color-danger, #ef4444)' : 'var(--color-success, #22c55e)') : 'var(--text-muted)';
      const statusText = isConnected ? (isBlocked ? 'Online (Bị khóa)' : 'Online') : 'Offline';

      const card = document.createElement('div');
      card.className = 'apply-profile-card';
      card.setAttribute('data-profile-id', p.id);
      card.setAttribute('data-device-type', p.device_type || 'UNKNOWN');
      card.style.cssText = 'border: 1px solid var(--border-subtle); border-radius: var(--radius-md, 6px); background: var(--bg-surface-2, #182234); padding: 8px 12px; margin-bottom: 6px;';

      const accounts = Array.isArray(p.accounts) ? p.accounts : [];

      let accountsHtml = '';
      if (accounts.length === 0) {
        accountsHtml = `<div style="font-size: 11px; color: var(--text-muted); padding-left: 26px; padding-top: 4px;">Chưa có tài khoản nào</div>`;
      } else {
        accounts.forEach(acc => {
          accountsHtml += `
            <div class="apply-account-row" data-profile-id="${p.id}" data-account-id="${acc.id}" style="display: flex; align-items: center; justify-content: space-between; padding: 3px 0;">
              <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; margin: 0; font-size: 12px; flex: 1; min-width: 0;">
                <input type="checkbox" class="apply-target-cb apply-acc-cb" data-profile-id="${p.id}" data-account-id="${acc.id}" onchange="AOZApp.toggleApplyAccountTarget('${p.id}', '${acc.id}', this.checked)">
                <span style="color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${acc.account_name || 'Tài khoản'}</span>
                ${acc.username ? `<span style="font-size: 11px; color: var(--text-muted); font-family: var(--font-mono);">(@${acc.username})</span>` : ''}
              </label>
              <span class="badge ${acc.is_active !== false ? 'badge-success' : 'badge-neutral'}" style="font-size: 9px;">${acc.is_active !== false ? 'Active' : 'Inactive'}</span>
            </div>
          `;
        });
      }

      card.innerHTML = `
        <div class="apply-profile-header" style="display: flex; align-items: center; justify-content: space-between; gap: 8px;">
          <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; flex: 1; margin: 0; min-width: 0;">
            <input type="checkbox" class="apply-target-cb apply-prof-cb" data-profile-id="${p.id}" onchange="AOZApp.toggleApplyProfileTarget('${p.id}', this.checked)">
            <span style="font-weight: 600; font-size: 13px; color: var(--text-main); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${p.name}</span>
            <span class="badge ${isLD ? 'badge-info' : 'badge-warning'}" style="font-size: 9.5px;">${isLD ? 'LDPlayer' : 'PHONE'}</span>
          </label>
          <div style="display: flex; align-items: center; gap: 8px; font-size: 11px; flex-shrink: 0;">
            <span style="color: var(--text-muted); font-family: var(--font-mono);">${p.device_id || '—'}</span>
            <span style="color: ${statusColor};"><span class="status-dot" style="background-color: ${statusColor};"></span>${statusText}</span>
          </div>
        </div>
        <div class="apply-accounts-sublist" id="apply-acc-list-${p.id}" style="margin-top: 6px; padding-left: 18px; border-top: 1px solid rgba(255,255,255,0.05); padding-top: 6px; display: flex; flex-direction: column; gap: 2px;">
          ${accountsHtml}
        </div>
      `;

      container.appendChild(card);
    });

    this.applyHierarchyFilters();
  },

  toggleApplyProfileTarget: function(profId, checked) {
    if (checked) {
      this.selectedApplyProfileIds.add(profId);
    } else {
      this.selectedApplyProfileIds.delete(profId);
    }

    const card = document.querySelector(`.apply-profile-card[data-profile-id="${profId}"]`);
    if (card) {
      const profCb = card.querySelector('.apply-prof-cb');
      if (profCb) profCb.checked = checked;

      const accCbs = card.querySelectorAll('.apply-acc-cb');
      accCbs.forEach(cb => {
        cb.checked = checked;
        const accId = cb.getAttribute('data-account-id');
        if (checked) {
          this.selectedApplyAccountIds.add(accId);
        } else {
          this.selectedApplyAccountIds.delete(accId);
        }
      });
    }
  },

  toggleApplyAccountTarget: function(profId, accId, checked) {
    if (checked) {
      this.selectedApplyAccountIds.add(accId);
    } else {
      this.selectedApplyAccountIds.delete(accId);
    }

    const card = document.querySelector(`.apply-profile-card[data-profile-id="${profId}"]`);
    if (card) {
      const accCbs = Array.from(card.querySelectorAll('.apply-acc-cb'));
      const allChecked = accCbs.length > 0 && accCbs.every(cb => cb.checked);
      const profCb = card.querySelector('.apply-prof-cb');
      if (profCb) {
        profCb.checked = allChecked;
        if (allChecked) {
          this.selectedApplyProfileIds.add(profId);
        } else {
          this.selectedApplyProfileIds.delete(profId);
        }
      }
    }
  },

  filterApplyHierarchy: function(keyword) {
    this.applyFilterText = (keyword || '').toLowerCase().trim();
    this.applyHierarchyFilters();
  },

  filterApplyKind: function(kind) {
    this.applyFilterKind = (kind || 'ALL').toUpperCase();
    this.applyHierarchyFilters();
  },

  applyHierarchyFilters: function() {
    const text = (this.applyFilterText || '').toLowerCase().trim();
    const kind = (this.applyFilterKind || 'ALL').toUpperCase();
    const container = document.getElementById('apply-targets-list');
    if (!container) return;

    const cards = container.querySelectorAll('.apply-profile-card');
    let visibleCount = 0;

    cards.forEach(card => {
      const profId = card.getAttribute('data-profile-id');
      const prof = (this.profiles || []).find(p => p.id === profId);
      if (!prof) return;

      const deviceType = (prof.device_type || '').toUpperCase();
      const isLD = (deviceType === 'LDPLAYER');
      const isPhone = (deviceType === 'PHONE');

      let kindMatch = true;
      if (kind === 'LDPLAYER' && !isLD) kindMatch = false;
      if (kind === 'PHONE' && !isPhone) kindMatch = false;

      const profNameMatches = (prof.name || '').toLowerCase().includes(text);
      const profDeviceMatches = (prof.device_id || '').toLowerCase().includes(text);
      const profSelfMatches = !text || profNameMatches || profDeviceMatches;

      const accRows = card.querySelectorAll('.apply-account-row');
      let matchingAccountsCount = 0;

      accRows.forEach(row => {
        const accId = row.getAttribute('data-account-id');
        const acc = (prof.accounts || []).find(a => a.id === accId);
        let accMatch = false;
        if (acc) {
          const accNameMatches = (acc.account_name || '').toLowerCase().includes(text);
          const accUserMatches = (acc.username || '').toLowerCase().includes(text);
          accMatch = profSelfMatches || accNameMatches || accUserMatches;
        } else {
          accMatch = profSelfMatches;
        }

        if (kind === 'PROFILE') {
          row.style.display = 'none';
        } else if (kindMatch && accMatch) {
          row.style.display = 'flex';
          matchingAccountsCount++;
        } else {
          row.style.display = 'none';
        }
      });

      const sublist = card.querySelector('.apply-accounts-sublist');
      if (sublist) {
        sublist.style.display = (kind === 'PROFILE') ? 'none' : 'flex';
      }

      let showCard = false;
      if (kind === 'ACCOUNT') {
        showCard = (matchingAccountsCount > 0);
      } else if (kindMatch) {
        showCard = profSelfMatches || (matchingAccountsCount > 0);
      }

      card.style.display = showCard ? 'block' : 'none';
      if (showCard) visibleCount++;
    });

    let emptyEl = document.getElementById('apply-targets-empty-filter');
    if (visibleCount === 0 && cards.length > 0) {
      if (!emptyEl) {
        emptyEl = document.createElement('div');
        emptyEl.id = 'apply-targets-empty-filter';
        emptyEl.style.cssText = 'padding: 24px 16px; text-align: center; color: var(--text-muted); font-size: 12px;';
        emptyEl.innerText = 'Không tìm thấy Profile hoặc Tài khoản phù hợp.';
        container.appendChild(emptyEl);
      }
      emptyEl.style.display = 'block';
    } else if (emptyEl) {
      emptyEl.style.display = 'none';
    }
  },

  selectAllApplyTargets: function(selectAll) {
    const container = document.getElementById('apply-targets-list');
    if (!container) return;
    const visibleProfCards = Array.from(container.querySelectorAll('.apply-profile-card')).filter(el => el.style.display !== 'none');
    visibleProfCards.forEach(card => {
      const profId = card.getAttribute('data-profile-id');
      const profCb = card.querySelector('.apply-prof-cb');
      if (profCb) profCb.checked = selectAll;
      if (selectAll) {
        this.selectedApplyProfileIds.add(profId);
      } else {
        this.selectedApplyProfileIds.delete(profId);
      }
      const visibleAccRows = Array.from(card.querySelectorAll('.apply-account-row')).filter(el => el.style.display !== 'none');
      visibleAccRows.forEach(row => {
        const accId = row.getAttribute('data-account-id');
        const accCb = row.querySelector('.apply-acc-cb');
        if (accCb) accCb.checked = selectAll;
        if (selectAll) {
          this.selectedApplyAccountIds.add(accId);
        } else {
          this.selectedApplyAccountIds.delete(accId);
        }
      });
    });
  },

  executeApplyScript: function() {
    const scriptId = this.applyScriptTargetId || this.selectedScriptId;
    if (!scriptId) {
      if (typeof showToast === 'function') showToast('Chưa có kịch bản nào được chọn để áp dụng!', 'warning');
      return;
    }
    if (this.selectedScript && this.selectedScript.id === scriptId) {
      this.saveCurrentScript(true, true);
    }
    const script = (this.scripts || []).find(s => s.id === scriptId) || this.selectedScript;
    const scriptName = script ? script.name : 'Kịch bản';

    // 1. Validation check (BUG-01 synchronized)
    if (script) {
      const val = this.validateScriptSchedule(script);
      if (!val.valid) {
        if (typeof showToast === 'function') showToast(val.error, 'error');
        return;
      }
    }

    // 2. Collect selected targets
    const selectedProfIds = Array.from(this.selectedApplyProfileIds || []);
    const selectedAccIds = Array.from(this.selectedApplyAccountIds || []).filter(accId => {
      const parentProf = (this.profiles || []).find(p => (p.accounts || []).some(a => a.id === accId));
      return parentProf ? !selectedProfIds.includes(parentProf.id) : true;
    });

    if (selectedProfIds.length === 0 && selectedAccIds.length === 0) {
      if (typeof showToast === 'function') showToast('Vui lòng chọn ít nhất một Profile hoặc Tài khoản để áp dụng kịch bản!', 'warning');
      return;
    }

    // 3. Dispatch bridge assignments
    let profSuccess = 0;
    let accSuccess = 0;
    const totalOps = selectedProfIds.length + selectedAccIds.length;
    let completedOps = 0;

    const onOpComplete = () => {
      completedOps++;
      if (completedOps >= totalOps) {
        if (typeof closeModal === 'function') closeModal('modal-apply-script');
        const totalSuccess = profSuccess + accSuccess;
        if (totalSuccess > 0) {
          if (typeof showToast === 'function') {
            showToast(`Đã áp dụng kịch bản '${scriptName}' cho ${totalSuccess} đối tượng thành công!`);
          }
        } else {
          if (typeof showToast === 'function') {
            showToast('Áp dụng kịch bản thất bại cho tất cả đối tượng.', 'error');
          }
        }
        if (this.selectedProfileId) {
          this.loadProfiles(this.selectedProfileId);
          this.selectProfile(this.selectedProfileId);
        } else {
          this.loadProfiles();
        }
      }
    };

    if (this.bridges.profile_bridge) {
      const assignProfFn = (typeof this.bridges.profile_bridge.assignProfileDefaultScript === 'function')
        ? this.bridges.profile_bridge.assignProfileDefaultScript
        : this.bridges.profile_bridge.assignProfileScript;

      selectedProfIds.forEach(pId => {
        if (assignProfFn) {
          assignProfFn.call(this.bridges.profile_bridge, pId, scriptId, (resJson) => {
            try {
              const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
              if (res.success) profSuccess++;
            } catch (e) {}
            onOpComplete();
          });
        } else {
          profSuccess++;
          onOpComplete();
        }
      });

      selectedAccIds.forEach(aId => {
        if (typeof this.bridges.profile_bridge.assignAccountScript === 'function') {
          this.bridges.profile_bridge.assignAccountScript(aId, scriptId, (resJson) => {
            try {
              const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
              if (res.success) accSuccess++;
            } catch (e) {}
            onOpComplete();
          });
        } else {
          accSuccess++;
          onOpComplete();
        }
      });
    } else {
      if (typeof closeModal === 'function') closeModal('modal-apply-script');
      if (typeof showToast === 'function') showToast(`Đã áp dụng kịch bản '${scriptName}' thành công!`);
    }
  },

  // ===========================================================================
  // REAL-TIME FARM MONITORING DASHBOARD CONTROLLER
  // ===========================================================================

  startDashboardTicker: function() {
    if (this._dashboardTickerTimer) {
      clearInterval(this._dashboardTickerTimer);
    }
    this._dashboardTickerTimer = setInterval(() => {
      this.updateDashboardCountdowns();
    }, 1000);
  },

  startDashboardSyncTimer: function() {
    if (this._dashboardSyncTimer) {
      clearInterval(this._dashboardSyncTimer);
    }
    this._dashboardSyncTimer = setInterval(() => {
      this.refreshDashboard(false);
    }, 15000);
  },

  refreshDashboard: function(isManual = false) {
    const handleData = (dataJson) => {
      try {
        const data = (typeof dataJson === 'string') ? JSON.parse(dataJson) : dataJson;
        this.dashboardData = data;
        this.updateDashboardMetrics(data.metrics || {});
        this.renderDashboardTable();
        if (isManual && typeof showToast === 'function') {
          showToast('Đã làm mới dữ liệu Bảng Giám Sát.');
        }
      } catch (e) {
        console.error('[AOZApp] Error parsing dashboardData:', e);
      }
    };

    if (this.bridges.dashboard_bridge && typeof this.bridges.dashboard_bridge.getDashboardData === 'function') {
      this.bridges.dashboard_bridge.getDashboardData(handleData);
    } else if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.getDashboardData === 'function') {
      this.bridges.profile_bridge.getDashboardData(handleData);
    } else if (this.bridges.execution_bridge && typeof this.bridges.execution_bridge.getDashboardData === 'function') {
      this.bridges.execution_bridge.getDashboardData(handleData);
    } else {
      const fallback = this.buildClientFallbackDashboard();
      this.dashboardData = fallback;
      this.updateDashboardMetrics(fallback.metrics || {});
      this.renderDashboardTable();
    }
  },

  buildClientFallbackDashboard: function() {
    const profiles = this.profiles || [];
    let onlineCount = 0;
    let runningCount = 0;
    let attentionCount = 0;

    const rows = profiles.map(p => {
      const isOnline = (p.status || '').toUpperCase() !== 'OFFLINE';
      if (isOnline) onlineCount++;

      const isRunning = p.status === 'RUNNING' || p.status === 'BUSY';
      let botStatus = 'IDLE';
      if (isRunning) {
        botStatus = 'RUNNING';
        runningCount++;
      } else if (p.status === 'ERROR') {
        botStatus = 'ERROR';
        attentionCount++;
      } else if (!isOnline) {
        botStatus = 'IDLE';
        attentionCount++;
      }

      const activeAcc = (p.accounts || []).find(a => a.is_active) || (p.accounts || [])[0] || null;

      return {
        profile_id: p.id,
        profile_name: p.name,
        device_name: p.name,
        device_type: p.device_type || 'LDPLAYER',
        connection_status: isOnline ? 'ONLINE' : 'OFFLINE',
        active_account_id: activeAcc ? activeAcc.id : null,
        active_account_name: activeAcc ? activeAcc.name : '—',
        bot_status: botStatus,
        current_script_id: p.default_script_id || null,
        current_script_name: p.default_script_name || '—',
        current_task_key: null,
        current_task_name: isRunning ? 'Đang thực hiện' : '—',
        next_script_id: null,
        next_script_name: p.default_script_name || '—',
        next_run_at: p.next_run_at || null,
        is_auto_scheduled: p.is_auto_scheduled !== false,
        accounts: (p.accounts || []).map(a => ({
          account_id: a.id,
          account_name: a.name,
          game_user_id: a.game_user_id || '—',
          server_id: a.server_id || '—',
          is_active: !!a.is_active,
          script_name: a.custom_script_name || p.default_script_name || '—',
          resource_snapshot: a.resource_snapshot || null
        }))
      };
    });

    return {
      metrics: {
        total_devices: profiles.length,
        online_devices: onlineCount,
        running_devices: runningCount,
        attention_devices: attentionCount
      },
      rows: rows
    };
  },

  updateDashboardMetrics: function(metrics) {
    const elTotal = document.getElementById('dash-stat-total-devices');
    const elOnline = document.getElementById('dash-stat-online-devices');
    const elRunning = document.getElementById('dash-stat-running-devices');
    const elError = document.getElementById('dash-stat-error-devices');
    const elFarms = document.getElementById('dash-total-farms');
    const elFood = document.getElementById('dash-res-food');
    const elOil = document.getElementById('dash-res-oil');
    const elSteel = document.getElementById('dash-res-steel');
    const elMineral = document.getElementById('dash-res-mineral');

    if (elTotal) elTotal.innerText = metrics.total_profiles ?? metrics.total_devices ?? 0;
    if (elOnline) elOnline.innerText = metrics.online_devices ?? 0;
    if (elRunning) elRunning.innerText = metrics.running_devices ?? 0;
    if (elError) elError.innerText = metrics.offline_devices ?? metrics.attention_devices ?? 0;
    if (elFarms) elFarms.innerText = metrics.total_farms ?? 0;

    const res = metrics.total_resources || {};
    if (elFood) elFood.innerText = this.formatResourceNumber(res.food);
    if (elOil) elOil.innerText = this.formatResourceNumber(res.oil);
    if (elSteel) elSteel.innerText = this.formatResourceNumber(res.steel);
    if (elMineral) elMineral.innerText = this.formatResourceNumber(res.mineral);
  },

  setStatFilter: function(filterType) {
    if (this._activeStatFilter === filterType) {
      this._activeStatFilter = 'ALL';
    } else {
      this._activeStatFilter = filterType;
    }
    const connEl = document.getElementById('dash-filter-connection');
    const botStatusEl = document.getElementById('dash-filter-bot-status');
    if (this._activeStatFilter === 'ONLINE') {
      if (connEl) connEl.value = 'ONLINE';
      if (botStatusEl) botStatusEl.value = 'ALL';
    } else if (this._activeStatFilter === 'OFFLINE') {
      if (connEl) connEl.value = 'OFFLINE';
      if (botStatusEl) botStatusEl.value = 'ALL';
    } else if (this._activeStatFilter === 'RUNNING') {
      if (connEl) connEl.value = 'ALL';
      if (botStatusEl) botStatusEl.value = 'running';
    } else {
      if (connEl) connEl.value = 'ALL';
      if (botStatusEl) botStatusEl.value = 'ALL';
    }
    ['card-total-devices', 'card-online-devices', 'card-running-devices', 'card-attention-devices', 'dash-totalres-card'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.classList.remove('active-stat-filter');
    });
    if (this._activeStatFilter === 'ONLINE') document.getElementById('card-online-devices')?.classList.add('active-stat-filter');
    else if (this._activeStatFilter === 'OFFLINE') document.getElementById('card-attention-devices')?.classList.add('active-stat-filter');
    else if (this._activeStatFilter === 'RUNNING') document.getElementById('card-running-devices')?.classList.add('active-stat-filter');
    else if (this._activeStatFilter === 'ALL') {
      document.getElementById('card-total-devices')?.classList.add('active-stat-filter');
      document.getElementById('dash-totalres-card')?.classList.add('active-stat-filter');
    }
    this.applyDashboardFilters();
  },

  applyDashboardFilters: function() {
    const devTypeEl = document.getElementById('dash-filter-device-type');
    const connEl = document.getElementById('dash-filter-connection');
    const botStatusEl = document.getElementById('dash-filter-bot-status');
    const searchEl = document.getElementById('dash-search-input');

    if (devTypeEl) this.dashboardFilters.deviceType = devTypeEl.value;
    if (connEl) this.dashboardFilters.connection = connEl.value;
    if (botStatusEl) this.dashboardFilters.botStatus = botStatusEl.value;
    if (searchEl) this.dashboardFilters.searchText = (searchEl.value || '').trim().toLowerCase();

    this.renderDashboardTable();
  },

  renderDashboardTable: function() {
    this.renderV6Lanes();

    // Maintain backward-compatibility for headless tests / table selectors
    const tbody = document.getElementById('dashboard-tbody');
    if (!tbody) return;

    if (!this.dashboardData || !Array.isArray(this.dashboardData.rows) || this.dashboardData.rows.length === 0) {
      tbody.innerHTML = `
        <tr id="dashboard-empty-row">
          <td colspan="9" style="text-align: center; color: var(--text-muted); padding: 36px 16px;">
            Chưa có Profile điều khiển nào. Nhấn Quét thiết bị mới để bắt đầu.
          </td>
        </tr>`;
      return;
    }

    const f = this.dashboardFilters;
    const filteredRows = this.dashboardData.rows.filter(r => {
      const devType = (r.type || r.device_type || '').toUpperCase();
      if (f.deviceType !== 'ALL' && devType !== f.deviceType.toUpperCase()) return false;
      const conn = (r.online || r.connection_status === 'ONLINE') ? 'ONLINE' : 'OFFLINE';
      if (f.connection !== 'ALL' && conn !== f.connection) return false;
      const state = (r.state || r.bot_status || '').toLowerCase();
      if (f.botStatus !== 'ALL' && state !== f.botStatus.toLowerCase() && (r.bot_status || '').toUpperCase() !== f.botStatus.toUpperCase()) return false;
      if (f.searchText) {
        const hay = `${r.device_name || ''} ${r.profile_name || ''} ${r.active_account_name || ''} ${r.current_script_name || ''}`.toLowerCase();
        if (!hay.includes(f.searchText)) return false;
      }
      return true;
    });

    if (filteredRows.length === 0) {
      tbody.innerHTML = `
        <tr id="dashboard-empty-row">
          <td colspan="9" style="text-align: center; color: var(--text-muted); padding: 36px 16px;">
            Không tìm thấy thiết bị hoặc Profile nào phù hợp với bộ lọc hiện tại.
          </td>
        </tr>`;
      return;
    }

    let html = '';
    filteredRows.forEach(r => {
      const isExpanded = this.expandedProfileIds.has(r.profile_id);
      const isPhone = (r.type || r.device_type || '').toUpperCase() === 'PHONE';
      const devBadge = isPhone
        ? '<span class="badge badge-phone">PHONE</span>'
        : '<span class="badge badge-ldplayer">LDPlayer</span>';

      const isOnline = (r.online !== undefined) ? r.online : ((r.connection_status || '').toUpperCase() === 'ONLINE');
      const connIndicator = isOnline
        ? '<span class="status-indicator status-online"><span class="status-dot green"></span>Online</span>'
        : '<span class="status-indicator status-offline"><span class="status-dot gray"></span>Offline</span>';

      let botStatusBadge = '<span class="badge badge-idle">Chờ việc</span>';
      if (r.bot_status === 'RUNNING') {
        botStatusBadge = '<span class="badge badge-running">Đang chạy</span>';
      } else if (r.bot_status === 'WAITING') {
        botStatusBadge = '<span class="badge badge-waiting">Đang chờ lịch</span>';
      } else if (r.bot_status === 'ERROR') {
        botStatusBadge = '<span class="badge badge-error">Lỗi</span>';
      }

      const countdownHtml = this.getCountdownBadgeHtml(r.bot_status, r.is_auto_scheduled, r.next_run_at);

      html += `
        <tr class="dash-row ${isExpanded ? 'dash-row-expanded' : ''}" data-profile-id="${r.profile_id}" onclick="AOZApp.toggleDashboardRow('${r.profile_id}')" style="cursor: pointer;">
          <td>
            <div style="display: flex; align-items: center; gap: 8px;">
              <span class="dash-accordion-icon" style="font-size: 11px; color: var(--text-muted); width: 12px; display: inline-block;">${isExpanded ? '▼' : '▶'}</span>
              <span style="font-weight: 600; color: var(--text-main); font-size: 12.5px;">${this.escapeHtml(r.device_name || r.profile_name || '—')}</span>
              ${devBadge}
            </div>
          </td>
          <td>${connIndicator}</td>
          <td><span style="font-size: 12px; color: var(--text-main); font-weight: 500;">${this.escapeHtml(r.active_account_name || '—')}</span></td>
          <td>${botStatusBadge}</td>
          <td><span style="font-size: 12px; color: var(--text-secondary);">${this.escapeHtml(r.current_script_name || '—')}</span></td>
          <td><span style="font-size: 12px; color: var(--accent); font-weight: 500;">${this.escapeHtml(this.getTaskDisplayName(r.current_task_name || r.current_task_key) || '—')}</span></td>
          <td><span style="font-size: 12px; color: var(--text-secondary);">${this.escapeHtml(r.next_script_name || '—')}</span></td>
          <td>
            <div class="dash-countdown-cell" data-profile-id="${r.profile_id}" data-bot-status="${r.bot_status}" data-auto-sched="${r.is_auto_scheduled ? '1' : '0'}" data-next-run="${r.next_run_at || ''}">
              ${countdownHtml}
            </div>
          </td>
          <td style="text-align: center;">
            <button class="btn btn-secondary btn-xs" onclick="event.stopPropagation(); AOZApp.openResourceModal('${r.profile_id}', '${r.active_account_id || ''}')" title="Xem tài nguyên">Xem</button>
          </td>
        </tr>`;

      if (isExpanded) {
        html += this.renderDashboardAccordionRow(r);
      }
    });

    tbody.innerHTML = html;
  },

  renderV6Lanes: function() {
    const lanesContainer = document.getElementById('lanes');
    if (!lanesContainer) return;

    if (!this.dashboardData || !Array.isArray(this.dashboardData.rows) || this.dashboardData.rows.length === 0) {
      lanesContainer.innerHTML = '<div class="empty" id="lanes-empty">Chưa có Profile điều khiển nào. Nhấn Quét thiết bị mới để bắt đầu.</div>';
      const filterCountEl = document.getElementById('filterCount');
      if (filterCountEl) filterCountEl.textContent = '0 / 0 Profile';
      return;
    }

    const f = this.dashboardFilters || {};
    const all = this.dashboardData.rows;
    const filtered = all.filter(p => {
      const pType = (p.type || p.device_type || 'PHONE').toUpperCase();
      const pState = (p.state || (p.bot_status || 'IDLE').toLowerCase());

      if (f.deviceType && f.deviceType !== 'ALL' && pType !== f.deviceType.toUpperCase()) return false;
      if (f.botStatus && f.botStatus !== 'ALL') {
        const filterStatus = f.botStatus.toLowerCase();
        if (pState !== filterStatus && (p.bot_status || '').toLowerCase() !== filterStatus) return false;
      }
      if (f.connection && f.connection !== 'ALL') {
        const isOnline = (p.online !== undefined) ? p.online : ((p.connection_status || '').toUpperCase() === 'ONLINE');
        if (f.connection === 'ONLINE' && !isOnline) return false;
        if (f.connection === 'OFFLINE' && isOnline) return false;
      }
      if (f.searchText) {
        const hay = `${p.id || p.profile_id || ''} ${p.profile_name || p.device_name || ''} ${p.account?.name || p.active_account_name || ''} ${p.script || p.current_script_name || ''} ${p.task || p.current_task_name || ''}`.toLowerCase();
        if (!hay.includes(f.searchText)) return false;
      }
      return true;
    });

    const filterCountEl = document.getElementById('filterCount');
    if (filterCountEl) filterCountEl.textContent = `${filtered.length} / ${all.length} Profile`;

    const seenProfiles = new Set();
    const uniqueFiltered = [];
    for (const p of filtered) {
      const pid = String(p.id || p.profile_id || '').trim();
      if (!pid || !seenProfiles.has(pid)) {
        if (pid) seenProfiles.add(pid);
        uniqueFiltered.push(p);
      }
    }

    if (uniqueFiltered.length === 0) {
      lanesContainer.innerHTML = '<div class="empty">Không có Profile phù hợp với bộ lọc hiện tại.</div>';
      return;
    }

    lanesContainer.innerHTML = uniqueFiltered.map(p => this.getV6LaneHtml(p)).join('');
    if (window.AozSelect && typeof window.AozSelect.replaceAll === 'function') {
      window.AozSelect.replaceAll('#lanes select.select-field');
    }
  },

  onDashboardAccountSelect: function(profileId, accountId) {
    if (!profileId || !accountId) return;
    this.selectedDashboardAccounts[profileId] = accountId;

    if (this.dashboardData && Array.isArray(this.dashboardData.rows)) {
      const p = this.dashboardData.rows.find(x => (x.id || x.profile_id) === profileId);
      if (p) {
        const state = p.state || (p.bot_status ? p.bot_status.toLowerCase() : 'idle');
        if (state === 'running' || state === 'stopping') {
          return;
        }
        const accounts = Array.isArray(p.accounts) ? p.accounts : [];
        const matched = accounts.find(a => (a.id || a.account_id) === accountId);
        if (matched) {
          p.selected_account_id = accountId;
          p.active_account_id = accountId;
          p.active_account_name = matched.name || matched.account_name || '';
          p.account = {
            id: accountId,
            account_id: accountId,
            name: matched.name || matched.account_name || '',
            account_name: matched.account_name || matched.name || '',
            avatar_initial: matched.avatar_initial || (matched.name || matched.account_name || '?').charAt(0).toUpperCase(),
            server: matched.server || '',
            x: matched.x || matched.coord_x || '',
            y: matched.y || matched.coord_y || '',
            resources: matched.resources || matched.resource_snapshot || {},
            resource_snapshot: matched.resource_snapshot || matched.resources || {},
            script_id: matched.script_id || '',
            script: matched.script || matched.script_name || '—',
            has_script: matched.has_script !== undefined ? matched.has_script : Boolean(matched.script_id),
            is_inherited: matched.is_inherited !== undefined ? matched.is_inherited : (matched.script_source !== 'ACCOUNT'),
            script_source: matched.script_source || 'INHERITED',
            task_key: matched.task_key || '',
            task: matched.task || matched.current_task_name || 'Không có Task hiện tại',
            effective_config: matched.effective_config || {}
          };
          p.script_id = p.account.script_id;
          p.script = p.account.script;
          p.current_script_name = p.account.script;
          p.has_script = p.account.has_script;
          p.is_inherited = p.account.is_inherited;
          p.script_source = p.account.script_source;
          p.task_key = p.account.task_key;
          p.task = p.account.task;
          p.current_task_name = p.account.task;
          p.effective_config = p.account.effective_config;
          p.resource_snapshot = p.account.resource_snapshot;
          accounts.forEach(a => {
            a.is_selected = ((a.id || a.account_id) === accountId);
          });
        }
      }
    }

    if (this.bridges.dashboard_bridge && typeof this.bridges.dashboard_bridge.selectAccount === 'function') {
      try {
        this.bridges.dashboard_bridge.selectAccount(profileId, accountId, () => {});
      } catch (e) {
        console.warn('[AOZApp] selectAccount bridge error:', e);
      }
    } else if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.selectDashboardAccount === 'function') {
      try {
        this.bridges.profile_bridge.selectDashboardAccount(profileId, accountId, () => {});
      } catch (e) {
        console.warn('[AOZApp] selectDashboardAccount bridge error:', e);
      }
    }

    this.renderV6Lanes();
  },

  getV6TimerData: function(p) {
    const pad = (x) => String(x).padStart(2, '0');
    const fmtDuration = (ms) => {
      if (!Number.isFinite(ms) || ms < 0) return '00:00:00';
      let s = Math.max(0, Math.ceil(ms / 1000));
      return `${pad(Math.floor(s / 3600))}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
    };

    const state = p.state || (p.bot_status ? p.bot_status.toLowerCase() : 'idle');

    if (state === 'running') {
      const recStart = (this.runStartTimestamps && this.runStartTimestamps[p.id || p.profile_id]);
      // The bot's own start of this turn; the click on "Chạy ngay" only counts until the bot reports it.
      const startMs = (p.start && p.start > 0) ? p.start : recStart;
      const elapsed = startMs ? Math.max(0, Date.now() - startMs) : 0;
      return {
        label: 'THỜI GIAN ĐÃ CHẠY',
        value: fmtDuration(elapsed),
        more: 'Thời gian của lượt Script hiện tại'
      };
    }

    if (state === 'stopping') {
      return {
        label: 'TRẠNG THÁI',
        value: 'Đang dừng',
        more: 'Đang hoàn tất thao tác để dừng an toàn'
      };
    }

    if (state === 'stop_failed') {
      return {
        label: 'TRẠNG THÁI',
        value: 'Dừng thất bại',
        more: 'Tiến trình chưa phản hồi lệnh dừng'
      };
    }

    if (state === 'waiting') {
      let nextMs = p.next;
      if (!nextMs && p.next_run_at) {
        if (typeof p.next_run_at === 'number') {
          nextMs = p.next_run_at > 1e11 ? p.next_run_at : p.next_run_at * 1000;
        } else {
          nextMs = Date.parse(p.next_run_at);
        }
      }

      if (nextMs && Number.isFinite(nextMs) && nextMs > 0) {
        const diff = nextMs - Date.now();
        const dueTimeStr = new Date(nextMs).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        if (!p.armed) {
          const dueText = (diff <= 0) ? 'Đến hạn, chờ kích hoạt' : `Chờ kích hoạt (${dueTimeStr})`;
          return {
            label: 'ĐẾM NGƯỢC ĐẾN LƯỢT CHẠY',
            value: diff > 0 ? fmtDuration(diff) : 'Đến hạn',
            more: dueText
          };
        }
        const dueText = (diff > 0)
          ? 'Dự kiến: ' + dueTimeStr
          : 'Đến hạn, đang chờ điều phối';
        return {
          label: 'ĐẾM NGƯỢC ĐẾN LƯỢT CHẠY',
          value: diff > 0 ? fmtDuration(diff) : '00:00:00',
          more: dueText
        };
      }
      return {
        label: 'ĐẾM NGƯỢC ĐẾN LƯỢT CHẠY',
        value: 'Chưa có lịch tiếp theo',
        more: 'Không có mốc chạy hợp lệ trong hàng đợi'
      };
    }

    return {
      label: 'LỊCH CHẠY',
      value: (state === 'offline') ? 'Mất kết nối' : (p.armed ? 'Chưa có lịch tiếp theo' : 'Chờ kích hoạt'),
      more: (state === 'offline') ? 'Không xác định lịch khi offline' : (p.armed ? 'Không có mốc chạy hợp lệ trong hàng đợi' : 'Chưa kích hoạt chạy')
    };
  },

  getV6LaneHtml: function(p) {
    const profId = p.id || p.profile_id || 'profile';
    const profName = p.profile_name || p.device_name || profId;
    const devType = (p.type || p.device_type || 'PHONE').toUpperCase();
    const isOnline = Boolean(
      p.online === true ||
      p.online === 1 ||
      p.is_connected === true ||
      (typeof p.online === 'string' && (p.online.toUpperCase() === 'ONLINE' || p.online.toLowerCase() === 'true')) ||
      ((p.connection_status || '').toUpperCase() === 'ONLINE')
    );
    const execStatus = (p.state || p.bot_status || p.status || 'IDLE').toLowerCase();
    const isBlocked = (execStatus === 'blocked');
    const state = isBlocked ? 'blocked' : (isOnline ? execStatus : 'offline');

    const statusLabel = {
      running: 'Đang chạy',
      waiting: 'Chờ lượt',
      idle: 'Rảnh',
      blocked: 'Bị khóa',
      offline: 'Offline'
    }[state] || state;

    const accountsList = Array.isArray(p.accounts) ? p.accounts : [];
    const queueCount = p.queue_count ?? (Array.isArray(p.queue) ? p.queue.length : (accountsList.length || 0));
    const deviceIcon = (devType === 'PHONE') ? '▯' : '▣';

    const isSelectorLocked = (state === 'running' || state === 'stopping');
    const localSelAccId = (!isSelectorLocked && this.selectedDashboardAccounts[profId])
      ? this.selectedDashboardAccounts[profId]
      : (p.selected_account_id || (state === 'waiting' && p.next_account_id) || p.account?.id || p.active_account_id || (accountsList[0]?.id || accountsList[0]?.account_id || ''));

    if (!isSelectorLocked && localSelAccId && accountsList.length > 0) {
      const selEntry = accountsList.find(a => (a.id || a.account_id) === localSelAccId);
      if (selEntry) {
        p.selected_account_id = localSelAccId;
        p.active_account_id = localSelAccId;
        p.active_account_name = selEntry.name || selEntry.account_name || '';
        p.account = {
          id: localSelAccId,
          account_id: localSelAccId,
          name: selEntry.name || selEntry.account_name || '',
          account_name: selEntry.account_name || selEntry.name || '',
          avatar_initial: selEntry.avatar_initial || (selEntry.name || selEntry.account_name || '?').charAt(0).toUpperCase(),
          server: selEntry.server || '',
          x: selEntry.x || selEntry.coord_x || '',
          y: selEntry.y || selEntry.coord_y || '',
          resources: selEntry.resources || selEntry.resource_snapshot || {},
          resource_snapshot: selEntry.resource_snapshot || selEntry.resources || {},
          script_id: selEntry.script_id ?? p.script_id,
          script: selEntry.script || selEntry.script_name || p.script,
          has_script: selEntry.has_script !== undefined ? selEntry.has_script : p.has_script,
          is_inherited: selEntry.is_inherited !== undefined ? selEntry.is_inherited : p.is_inherited,
          script_source: selEntry.script_source || p.script_source,
          task_key: selEntry.task_key ?? p.task_key,
          task: selEntry.task || selEntry.current_task_name || p.task,
          effective_config: selEntry.effective_config || p.effective_config || {}
        };
        if (selEntry.script !== undefined || selEntry.script_name !== undefined) {
          p.script_id = p.account.script_id;
          p.script = p.account.script;
          p.current_script_name = p.account.script;
          p.has_script = p.account.has_script;
          p.is_inherited = p.account.is_inherited;
          p.script_source = p.account.script_source;
          p.task_key = p.account.task_key;
          p.task = p.account.task;
          p.current_task_name = p.account.task;
          p.effective_config = p.account.effective_config;
          p.resource_snapshot = p.account.resource_snapshot;
        }
      }
    }

    // Account block
    let ac = p.account;
    if (state === 'waiting' && p.next_account_name && p.next_account_name !== '—' && !this.selectedDashboardAccounts[profId]) {
      const matchedNext = accountsList.find(a => (a.name || a.account_name) === p.next_account_name || (a.id || a.account_id) === p.next_account_id);
      if (matchedNext) {
        ac = {
          id: matchedNext.id || matchedNext.account_id || '',
          name: matchedNext.account_name || matchedNext.name,
          server: matchedNext.server || '',
          x: matchedNext.coord_x || matchedNext.x || '',
          y: matchedNext.coord_y || matchedNext.y || '',
          resources: matchedNext.resource_snapshot || matchedNext.resources
        };
      }
    }
    if (!ac) {
      ac = (accountsList[0] ? {
        id: accountsList[0].id || accountsList[0].account_id || '',
        name: accountsList[0].account_name || accountsList[0].name,
        server: accountsList[0].server || '',
        x: accountsList[0].coord_x || accountsList[0].x || '',
        y: accountsList[0].coord_y || accountsList[0].y || '',
        resources: accountsList[0].resource_snapshot || accountsList[0].resources
      } : (p.active_account_name && p.active_account_name !== '—' ? {
        id: p.active_account_id || '',
        name: p.active_account_name,
        server: '',
        x: '',
        y: '',
        resources: p.resource_snapshot
      } : null));
    }

    const acLabel = (state === 'running')
      ? 'ACCOUNT ĐANG ĐĂNG NHẬP'
      : (state === 'waiting' ? 'ACCOUNT TIẾP THEO' : 'ACCOUNT');

    let accountHtml = '';
    if (ac && ac.name) {
      const initial = (ac.avatar_initial || ac.name.charAt(0)).toUpperCase();
      const serverText = ac.server ? this.escapeHtml(ac.server) : 'Chưa khai báo';
      const serverClass = ac.server ? '' : 'unset';
      const coordText = (ac.x && ac.y) ? `${this.escapeHtml(ac.x)}.${this.escapeHtml(ac.y)}` : 'Chưa có tọa độ';
      const coordClass = (ac.x && ac.y) ? '' : 'unset';
      const selectedAccId = ac.id || ac.account_id || localSelAccId || '';

      let accountSelectOrNameHtml = `<span class="accountname">${this.escapeHtml(ac.name)}</span>`;
      if (accountsList.length > 0) {
        const optionsHtml = accountsList.map(item => {
          const itemId = item.id || item.account_id || '';
          const itemName = item.name || item.account_name || itemId;
          const isSelected = (itemId === selectedAccId);
          return `<option value="${this.escapeHtml(itemId)}" data-note="${this.cityLevelText(item)}" ${isSelected ? 'selected' : ''}>${this.escapeHtml(itemName)}</option>`;
        }).join('');
        accountSelectOrNameHtml = `
          <select class="select-field dash-account-select" data-profile="${this.escapeHtml(profId)}" ${isSelectorLocked ? 'disabled' : ''} onchange="AOZApp.onDashboardAccountSelect('${this.escapeHtml(profId)}', this.value)">
            ${optionsHtml}
          </select>
          <span class="accountname" style="display:none">${this.escapeHtml(ac.name)}</span>
        `;
      }

      accountHtml = `
        <div class="accountline">
          <span class="avatar">${this.escapeHtml(initial)}</span>
          ${accountSelectOrNameHtml}
          ${this.cityLevelBadge(accountsList.find(a => (a.id || a.account_id) === selectedAccId) || ac)}
        </div>
        <div class="detail-line">
          <span>Server:</span><b class="${serverClass}">${serverText}</b>
        </div>
        <div class="detail-line">
          <span>Tọa độ:</span><b class="${coordClass}">${coordText}</b>
        </div>
      `;
    } else {
      accountHtml = `
        <div class="accountname" style="color:#849cb7">Chưa có Account thực thi</div>
        <div class="hint">${state === 'offline' ? 'Thiết bị đang mất kết nối' : 'Chưa xác định Account đến lượt'}</div>
      `;
    }

    // Script & Task block
    const scriptEyebrow = (state === 'running')
      ? 'SCRIPT & TASK ĐANG CHẠY'
      : (state === 'waiting' ? 'SCRIPT & TASK TIẾP THEO' : 'SCRIPT / TASK');

    const hasUserSel = !isSelectorLocked && Boolean(this.selectedDashboardAccounts[profId]);
    const scriptName = (state === 'waiting' && !hasUserSel)
      ? (p.next_script_name && p.next_script_name !== '—' ? p.next_script_name : p.script)
      : (p.current_script_name || p.script);

    const hasScript = (p.has_script !== undefined) ? (p.has_script && !!scriptName && scriptName !== '—') : (!!scriptName && scriptName !== '—');
    const isInherited = (p.is_inherited !== undefined) ? p.is_inherited : (p.script_source !== 'ACCOUNT');
    const inheritanceLabel = isInherited ? 'Kế thừa từ Profile' : 'Riêng cho Account';
    const rawTaskName = (state === 'waiting' && !hasUserSel)
      ? (p.next_task_name && p.next_task_name !== '—' ? p.next_task_name : (p.task || 'Không có Task hiện tại'))
      : (p.current_task_name || p.task || 'Không có Task hiện tại');
    const taskName = (rawTaskName === 'Không có Task hiện tại' || rawTaskName === '—')
      ? rawTaskName
      : (this.getTaskDisplayName(rawTaskName) || rawTaskName);
    const stepText = p.step ? p.step.replace(/^Task\s*/i, '') : null;
    const progressPct = p.progress || 0;

    // Dynamic execution control button for Dashboard V6 (Design A)
    let laneBtnHtml = '';
    if (state === 'running') {
      laneBtnHtml = `<button class="btn danger btn-danger" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.stopProfile('${this.escapeHtml(profId)}')" title="Dừng thực thi profile an toàn">⏹ Dừng</button>`;
    } else if (p.armed && state === 'waiting') {
      laneBtnHtml = `<button class="btn danger btn-danger" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.stopProfile('${this.escapeHtml(profId)}')" title="Hủy chờ và dừng điều phối">⏹ Dừng</button>`;
    } else if (state === 'stopping') {
      laneBtnHtml = `<button class="btn btn-secondary runnow" disabled title="Đang dừng tác vụ an toàn">Đang dừng...</button>`;
    } else if (isOnline && hasScript && queueCount > 0) {
      // DISARMED and READY
      laneBtnHtml = `<button class="btn primary runnow" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.goRunNow('${this.escapeHtml(profId)}')" title="Nhấn để xác nhận và chạy ngay">▶ Chạy ngay</button>`;
    } else {
      let reason = 'Không khả dụng';
      if (!isOnline) reason = 'Thiết bị đang offline';
      else if (queueCount === 0) reason = 'Chưa cấu hình tài khoản Farm';
      else if (!hasScript) reason = 'Chưa gán kịch bản thực thi';
      laneBtnHtml = `<button class="btn runnow" disabled title="${this.escapeHtml(reason)}">▶ Chạy ngay</button>`;
    }

    let scriptHtml = '';
    if (hasScript) {
      const waitingStepDesc = p.armed
        ? 'Sẽ thực hiện khi đến lượt hoặc khi bạn xác nhận Chạy ngay'
        : 'Đến hạn hoặc chờ kích hoạt Chạy ngay từ Dashboard';
      scriptHtml = `
        <div class="scriptbar">
          <div style="min-width:0">
            <div class="scriptname">${this.escapeHtml(scriptName)}</div>
            <div class="inherited">${this.escapeHtml(inheritanceLabel)}</div>
          </div>
          ${laneBtnHtml}
        </div>
        <div class="task">${this.escapeHtml(taskName)}${state === 'running' && stepText ? ` <span class="task-step">(${this.escapeHtml(stepText)})</span>` : ''}</div>
        ${state === 'running' ? `<div class="progress"><span style="width:${progressPct}%"></span></div>` : `<div class="step">${state === 'waiting' ? waitingStepDesc : (p.armed ? 'Đang chờ điều phối' : 'Sẵn sàng - Chờ kích hoạt Chạy ngay')}</div>`}
      `;
    } else {
      scriptHtml = `
        <div class="scriptbar">
          <div style="min-width:0">
            <div class="scriptname" style="color:#91aac6">Chưa có Script thực thi</div>
            <div class="inherited">Chưa gán kịch bản</div>
          </div>
          ${laneBtnHtml}
        </div>
        <div class="task">Không có Task hiện tại</div>
      `;
    }

    // Timer block
    const timer = this.getV6TimerData(p);

    // Four basic resources; Gold remains available in the stored snapshot.
    const resObj = ac ? (ac.resources || ac.resource_snapshot || {}) : {};
    const cityRes = resObj.city_resources || resObj;
    const lastRead = resObj.metadata?.scanned_at || resObj.timestamp || resObj.updated_at || resObj.at;
    const resLastText = this.resourceTime(lastRead);
    const resourceKey = `${profId}:${ac?.id || ''}`;
    const scanning = this._resourceRefreshing?.has(resourceKey);
    const scannedMs = typeof lastRead === 'number' ? lastRead * 1000 : Date.parse(lastRead);
    if (this._resourceQueued?.has(resourceKey) && lastRead && lastRead !== this._resourceQueuedAt?.get(resourceKey)) {
      this._resourceQueued.delete(resourceKey);
      this._resourceQueuedAt.delete(resourceKey);
    }
    const queued = this._resourceQueued?.has(resourceKey);
    if (this._resourceOfflineAt?.has(resourceKey) && lastRead && lastRead !== this._resourceOfflineAt.get(resourceKey)) {
      this._resourceOfflineAt.delete(resourceKey);
    }
    const resourceStatus = !isOnline || this._resourceOfflineAt?.has(resourceKey) ? 'STALE' : queued ? 'QUEUED' : scanning ? 'SCANNING' : (!scannedMs || Date.now() - scannedMs > 60000 ? 'STALE' : resObj.metadata?.status || 'FRESH');

    const rNames = ['Lương thực', 'Dầu', 'Thép', 'Khoáng sản'];
    const rColors = ['#eccc79', '#8dc7ff', '#c5ccd8', '#dfad7f'];
    const rKeys = ['food', 'oil', 'steel', 'mineral'];

    const resBoxesHtml = rNames.map((name, i) => {
      const key = rKeys[i];
      let val = cityRes[key];
      if (key === 'steel' && val === undefined) val = cityRes.iron;
      const isUnknown = (val === null || val === undefined);
      const valFormatted = this.resourceFieldText(resObj, key);
      const notUnlocked = resObj.field_status?.[key] === 'NOT_UNLOCKED';
      const title = notUnlocked ? `${name} (Chưa mở khóa)` : name;
      return `
        <div class="resbox ${notUnlocked ? 'not-unlocked' : isUnknown ? 'unknown' : ''}" title="${this.escapeHtml(title)}" onclick="AOZApp.openResourceModal('${this.escapeHtml(profId)}', '${this.escapeHtml(ac?.id || '')}')">
          <label><i class="mark" style="--c:${rColors[i]}"></i>${this.escapeHtml(name)}</label>
          <b>${this.escapeHtml(valFormatted)}</b>
        </div>
      `;
    }).join('');

    return `
      <article class="lane ${state}" data-profile="${this.escapeHtml(profId)}">
        <div class="lanehead">
          <div class="idarea">
            <span class="deviceicon" aria-hidden="true">${deviceIcon}</span>
            <span class="devname">${this.escapeHtml(profName)}</span>
            <button class="btn sm ghost mirror" data-id="${this.escapeHtml(profId)}" ${isOnline ? '' : 'disabled'} onclick="AOZApp.openDeviceMirror('${this.escapeHtml(profId)}')">Xem màn hình ↗</button>
            <span class="type ${devType === 'LDPLAYER' ? 'ld' : ''}">${this.escapeHtml(devType)}</span>
          </div>
          <div class="righthead">
            <span class="devmeta">${queueCount} Account đã cấu hình</span>
            <span class="connect ${isOnline ? '' : 'off'}"><i class="dot"></i>${isOnline ? 'Online' : 'Offline'}</span>
            <span class="status ${state}">${this.escapeHtml(statusLabel)}</span>
            <div class="more">
              <button class="btn sm icononly menutrigger" aria-label="Tiện ích Profile" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.toggleLaneMenu(this, '${this.escapeHtml(profId)}')" title="Tiện ích Profile">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <circle cx="5" cy="12" r="2.2" />
                  <circle cx="12" cy="12" r="2.2" />
                  <circle cx="19" cy="12" r="2.2" />
                </svg>
              </button>
              <div class="menubox">
                ${state === 'blocked' ? `
                  <button class="manual-unlock" style="color: #10b981; font-weight: 700;" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.toggleProfileExecution('${this.escapeHtml(profId)}', true)">🔓 Bật Cho phép chạy (Mở khóa)</button>
                  <button class="revalidate" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.revalidateBlockedProfile('${this.escapeHtml(profId)}')">Kiểm tra phục hồi tự động...</button>
                ` : `
                  <button class="manual-lock" style="color: #f59e0b;" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.toggleProfileExecution('${this.escapeHtml(profId)}', false)">🔒 Tạm khóa Profile (Chặn chạy)</button>
                `}
                <button class="restart" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.startRecoveryWizard('${this.escapeHtml(profId)}')">Khôi phục game / thiết bị...</button>
              </div>
            </div>
          </div>
        </div>

        <div class="lanebody">
          <div class="cell account-cell">
            <div class="eyebrow">${acLabel}</div>
            ${accountHtml}
          </div>

          <div class="cell">
            <div class="eyebrow">${scriptEyebrow}</div>
            ${scriptHtml}
          </div>

          <div class="cell timer-cell">
            <div class="eyebrow">${this.escapeHtml(timer.label)}</div>
            <div class="clock ${state}" data-timer="${this.escapeHtml(profId)}">${this.escapeHtml(timer.value)}</div>
            <div class="clockdesc" data-timer-note="${this.escapeHtml(profId)}">${this.escapeHtml(timer.more)}</div>
          </div>

          <div class="cell rescell">
            <div class="resourcehead">
              <span class="eyebrow">TÀI NGUYÊN ACCOUNT</span>
              <span class="lastread">${resLastText}</span>
              <span class="resource-status resbadge ${resourceStatus.toLowerCase()}">${resourceStatus === 'SCANNING' ? '<i class="resource-spinner"></i>' : ''}${this.escapeHtml(resourceStatus)}</span>
              <button class="btn-refresh-res" ${scanning || !ac?.id ? 'disabled' : ''} onclick="AOZApp.refreshAccountResources('${this.escapeHtml(profId)}', '${this.escapeHtml(ac?.id || '')}', this)">${scanning ? '<i class="resource-spinner"></i>' : ''}Làm mới tài nguyên</button>
            </div>
            <div class="resgrid">
              ${resBoxesHtml}
            </div>
            <div class="resnote">Số liệu từ Main City lần đọc gần nhất · Không gồm Uranium</div>
          </div>
        </div>
      </article>
    `;
  },

  renderDashboardAccordionRow: function(r) {
    const accounts = Array.isArray(r.accounts) ? r.accounts : [];
    let accRowsHtml = '';

    if (accounts.length === 0) {
      accRowsHtml = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 12px;">Không có tài khoản con nào được liên kết.</td></tr>`;
    } else {
      accounts.forEach((acc, idx) => {
        const activeMarker = acc.is_active
          ? '<span class="badge badge-success" style="font-size: 10px; padding: 1px 6px;">Đang chọn</span>'
          : '<span style="font-size: 11px; color: var(--text-muted);">-</span>';

        accRowsHtml += `
          <tr style="border-bottom: 1px solid rgba(255,255,255,0.03);">
            <td style="font-weight: 600; color: var(--text-main); font-size: 12px;">${this.escapeHtml(acc.account_name || 'Acc ' + (idx + 1))} ${this.cityLevelBadge(acc)}</td>
            <td style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);">${this.escapeHtml(acc.game_user_id || '—')}</td>
            <td style="font-size: 11.5px; color: var(--text-secondary);">${this.escapeHtml(acc.server || acc.server_id || '—')}</td>
            <td>${activeMarker}</td>
            <td style="font-size: 11.5px; color: var(--accent);">${this.escapeHtml(acc.script_name || r.current_script_name || '—')}</td>
            <td style="text-align: right;">
              <button class="btn btn-secondary btn-xs" onclick="event.stopPropagation(); AOZApp.openResourceModal('${r.profile_id}', '${acc.account_id || acc.id}')" title="Xem tài nguyên tài khoản">Xem</button>
            </td>
          </tr>`;
      });
    }

    return `
      <tr class="dash-accordion-row" data-parent-profile="${r.profile_id}">
        <td colspan="9" style="padding: 12px 16px; background: rgba(15, 23, 42, 0.45); border-left: 3px solid var(--accent);">
          <div style="display: flex; flex-direction: column; gap: 10px;">
            <div style="display: flex; justify-content: space-between; align-items: center;">
              <span style="font-size: 12px; font-weight: 700; color: var(--text-main); text-transform: uppercase; letter-spacing: 0.5px;">
                Danh sách Tài Khoản Con thuộc ${this.escapeHtml(r.profile_name || r.device_name)} (${accounts.length})
              </span>
              <span style="font-size: 11.5px; color: var(--text-muted);">
                Lịch trình tiếp theo: <b style="color: var(--accent);">${r.next_run_at || 'Chưa lên lịch'}</b>
              </span>
            </div>
            <table style="width: 100%; border-collapse: collapse; font-size: 12px;">
              <thead>
                <tr style="border-bottom: 1px solid var(--border-subtle); color: var(--text-muted); font-size: 11px; text-transform: uppercase;">
                  <th style="text-align: left; padding: 4px 0;">Tên tài khoản</th>
                  <th style="text-align: left; padding: 4px 0;">ID Người chơi</th>
                  <th style="text-align: left; padding: 4px 0;">Server / State</th>
                  <th style="text-align: left; padding: 4px 0;">Đang chọn</th>
                  <th style="text-align: left; padding: 4px 0;">Kịch bản áp dụng</th>
                  <th style="text-align: right; padding: 4px 0;">Tài nguyên</th>
                </tr>
              </thead>
              <tbody>
                ${accRowsHtml}
              </tbody>
            </table>
          </div>
        </td>
      </tr>`;
  },

  toggleDashboardRow: function(profileId) {
    if (this.expandedProfileIds.has(profileId)) {
      this.expandedProfileIds.delete(profileId);
    } else {
      this.expandedProfileIds.add(profileId);
    }
    this.renderDashboardTable();
  },

  getCountdownBadgeHtml: function(botStatus, isAutoScheduled, nextRunAt) {
    if (botStatus === 'RUNNING') {
      return '<span class="dash-countdown-badge running">Chờ hoàn tất</span>';
    }
    if (botStatus === 'IDLE') {
      return '<span class="dash-countdown-badge disabled">Chờ kích hoạt</span>';
    }
    if (isAutoScheduled === false || isAutoScheduled === '0') {
      return '<span class="dash-countdown-badge disabled">Đã tắt lịch</span>';
    }
    if (!nextRunAt) {
      return '<span class="dash-countdown-badge none">Chưa xác định</span>';
    }
    let targetMs = null;
    if (typeof nextRunAt === 'number') {
      targetMs = nextRunAt > 1e11 ? nextRunAt : nextRunAt * 1000;
    } else {
      targetMs = Date.parse(nextRunAt);
    }
    if (!targetMs || isNaN(targetMs)) {
      return '<span class="dash-countdown-badge none">Chưa xác định</span>';
    }
    const diff = targetMs - Date.now();
    if (diff <= 0) {
      return '<span class="dash-countdown-badge due">Đến hạn, đang chờ</span>';
    }

    const totalSec = Math.floor(diff / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return `<span class="dash-countdown-badge active">${pad(h)}:${pad(m)}:${pad(s)}</span>`;
  },

  updateDashboardCountdowns: function() {
    // 1. Update legacy countdown cells for compatibility
    const cells = document.querySelectorAll('.dash-countdown-cell');
    if (cells && cells.length > 0) {
      cells.forEach(cell => {
        const bStatus = cell.getAttribute('data-bot-status');
        const isAuto = cell.getAttribute('data-auto-sched') === '1';
        const nRun = cell.getAttribute('data-next-run');
        cell.innerHTML = this.getCountdownBadgeHtml(bStatus, isAuto, nRun);
      });
    }

    // 2. Update V6 Live Clock Ticker Nodes
    if (!this.dashboardData || !Array.isArray(this.dashboardData.rows)) return;
    const pmap = new Map(this.dashboardData.rows.map(p => [p.id || p.profile_id, p]));

    document.querySelectorAll('[data-timer]').forEach(node => {
      const p = pmap.get(node.dataset.timer);
      if (p) {
        const td = this.getV6TimerData(p);
        node.textContent = td.value;
      }
    });

    document.querySelectorAll('[data-timer-note]').forEach(node => {
      const p = pmap.get(node.dataset.timerNote);
      if (p) {
        const td = this.getV6TimerData(p);
        node.textContent = td.more;
      }
    });
  },

  openV6Dialog: function(title, bodyHtml, footerHtml) {
    const dialog = document.getElementById('dialog');
    const titleEl = document.getElementById('dialogTitle');
    const bodyEl = document.getElementById('dialogBody');
    const footerEl = document.getElementById('dialogFooter');
    if (!dialog) return;

    if (!dialog._v6Bound) {
      dialog._v6Bound = true;
      dialog.addEventListener('click', function(e) {
        if (e.target === dialog) {
          AOZApp.closeV6Dialog();
        }
      });
      document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' || e.keyCode === 27) {
          const d = document.getElementById('dialog');
          if (d && d.classList.contains('show')) {
            AOZApp.closeV6Dialog();
          }
        }
      });
    }

    if (titleEl) titleEl.textContent = title;
    if (bodyEl) bodyEl.innerHTML = bodyHtml;
    if (footerEl) footerEl.innerHTML = footerHtml || '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đóng</button>';
    dialog.classList.add('show');
  },

  closeV6Dialog: function() {
    this._runNowInFlight = false;
    const dialog = document.getElementById('dialog');
    if (dialog) dialog.classList.remove('show');
  },

  goRunNow: function(profileId) {
    this._runNowInFlight = false;
    if (!profileId || !this.dashboardData) return;
    const p = (this.dashboardData.rows || []).find(x => (x.id || x.profile_id) === profileId);
    if (!p) return;

    const accounts = Array.isArray(p.accounts) ? p.accounts : [];
    const targetAccountId = this.selectedDashboardAccounts[profileId]
      || p.selected_account_id
      || p.account?.id
      || p.active_account_id
      || '';
    if (!targetAccountId) {
      if (typeof showToast === 'function') showToast('Cảnh báo: Chưa chọn tài khoản để chạy ngay. Vui lòng chọn một tài khoản.');
      return;
    }
    const selectedAccEntry = accounts.find(a => (a.id || a.account_id) === targetAccountId);

    const profName = this.escapeHtml(p.profile_name || p.id);
    const accName = this.escapeHtml(selectedAccEntry?.name || selectedAccEntry?.account_name || p.account?.name || p.active_account_name || 'Tài khoản tiếp theo');
    const scriptName = this.escapeHtml(selectedAccEntry?.script || selectedAccEntry?.script_name || p.script || p.current_script_name || p.next_script_name || 'Mặc định');
    const rawModalTaskName = selectedAccEntry?.task || selectedAccEntry?.current_task_name || p.task || p.current_task_name || 'Không có Task hiện tại';
    const taskName = this.escapeHtml((rawModalTaskName === 'Không có Task hiện tại' || rawModalTaskName === '—')
      ? rawModalTaskName
      : (this.getTaskDisplayName(rawModalTaskName) || rawModalTaskName));

    // Contextual troop requirement determination
    let scriptUsesTroops = false;
    const isTroopTask = (taskItem) => {
      if (!taskItem) return false;
      const rawKey = typeof taskItem === 'string' ? taskItem : (taskItem.task_key || taskItem.key || taskItem.id || '');
      const canonKey = (typeof this.normalizeTaskKey === 'function') ? this.normalizeTaskKey(rawKey) : rawKey.toLowerCase();
      if (['gather_task', 'gather', 'monster_task', 'monster', 'expedition_task', 'rally_task'].includes(canonKey)) {
        return true;
      }
      if (typeof this.getTaskMetadata === 'function') {
        const meta = this.getTaskMetadata(rawKey);
        if (meta && (meta.is_gather_march || meta.category === 'EXPEDITION')) {
          return true;
        }
      }
      const rawStr = (typeof taskItem === 'string' ? taskItem : (taskItem.name_vi || taskItem.name || rawKey)).toLowerCase();
      return /gather|thu gom|thu th[aậ]p|qu[aá]i|monster|d[aã] ngo[aạ]i/i.test(rawStr);
    };

    if (Array.isArray(p.script_tasks) && p.script_tasks.length > 0) {
      scriptUsesTroops = p.script_tasks.some(isTroopTask);
    } else if (Array.isArray(p.tasks) && p.tasks.length > 0) {
      scriptUsesTroops = p.tasks.some(isTroopTask);
    } else {
      const scriptObj = (this.scripts || []).find(s =>
        s.id === p.script_id ||
        s.name === p.script ||
        s.id === p.script ||
        s.name === p.current_script_name ||
        s.name === p.next_script_name
      );
      if (scriptObj && Array.isArray(scriptObj.tasks) && scriptObj.tasks.length > 0) {
        scriptUsesTroops = scriptObj.tasks.filter(t => t.enabled !== false).some(isTroopTask);
      } else {
        if (isTroopTask(p.task || p.current_task_name || p.current_task)) {
          scriptUsesTroops = true;
        } else if (/gather|thu gom|thu th[aậ]p|qu[aá]i|monster/i.test(p.script || p.current_script_name || '')) {
          scriptUsesTroops = true;
        }
      }
    }

    // Determine troop state & contextual warning
    let warningHtml = '';
    if (scriptUsesTroops) {
      const troopsConfirmedReturned = Boolean(
        p.troops_outside === false ||
        p.troops_returned === true ||
        p.troops_status === 'returned'
      );

      const activeMarchesConfirmed = Boolean(
        p.gather_active === true ||
        p.troops_outside === true ||
        p.marches_active === true ||
        (typeof p.active_marches === 'number' && p.active_marches > 0) ||
        (p.state === 'waiting' && (p.dynamic_wake_reason === 'gather' || p.wake_reason === 'gather'))
      );

      if (troopsConfirmedReturned) {
        warningHtml = '';
      } else if (activeMarchesConfirmed) {
        warningHtml = `
          <div class="alert">
            <b>Cảnh báo:</b> Đoàn quân đang ở ngoài thành. Chạy trước lịch có thể gây thiếu quân hoặc thất bại tác vụ xuất quân.
          </div>
        `;
      } else {
        warningHtml = `
          <div class="alert">
            <b>Lưu ý:</b> Chưa xác minh trạng thái đoàn quân ngoài thành. Nếu còn đoàn quân chưa trở về thành hoặc quân thu gom chưa về, tác vụ xuất quân có thể bị ảnh hưởng.
          </div>
        `;
      }
    }

    const bodyHtml = `
      <div class="modal-summary">
        <div><span style="color: #8da2bb;">Thiết bị:</span> <b style="color: #e2e8f0;">${profName}</b></div>
        <div><span style="color: #8da2bb;">Tài khoản:</span> <b style="color: #e2e8f0;">${accName}</b></div>
        <div><span style="color: #8da2bb;">Kịch bản:</span> <b style="color: #e2e8f0;">${scriptName}</b></div>
        <div><span style="color: #8da2bb;">Task đang chờ:</span> <b style="color: #92baff;">${taskName}</b></div>
      </div>
      ${warningHtml}
      <p style="margin: 8px 0 0; color: #cbd5e1; font-size: 12px;">Bạn muốn bỏ qua thời gian đếm ngược và bắt đầu chuỗi Script của Account này?</p>
    `;

    const footerHtml = `
      <button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>
      <button class="btn primary" onclick="AOZApp.executeRunNow('${this.escapeHtml(profileId)}', '${this.escapeHtml(targetAccountId)}')">Tôi hiểu rủi ro, vẫn chạy</button>
    `;

    this.openV6Dialog('Xác nhận chạy ngay', bodyHtml, footerHtml);
  },

  executeRunNow: function(profileId, accountId = '') {
    if (this._runNowInFlight) return;
    this._runNowInFlight = true;
    this.closeV6Dialog();
    this._runNowInFlight = true;
    this._starting = { ...this._starting, [profileId]: Date.now() };      // its button waits for the answer
    const answered = (raw) => {
      this._runNowInFlight = false;
      delete this._starting[profileId];
      let res = null;
      try { res = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e) { res = null; }
      const refused = Boolean(res && res.success === false);
      if (refused && this.runStartTimestamps) delete this.runStartTimestamps[profileId];
      if (typeof showToast === 'function') {
        showToast(refused ? `Chưa chạy được. ${res.error || 'Hãy xem Nhật ký hệ thống để biết lý do.'}` : `Đã kích hoạt chạy ngay cho Profile '${profileId}'!`);
      }
      this.refreshDashboard(false);
    };
    const p = (this.dashboardData && Array.isArray(this.dashboardData.rows))
      ? this.dashboardData.rows.find(x => (x.id || x.profile_id) === profileId)
      : null;
    const accounts = (p && Array.isArray(p.accounts)) ? p.accounts : [];
    const targetAccountId = accountId
      || this.selectedDashboardAccounts[profileId]
      || p?.selected_account_id
      || p?.account?.id
      || p?.active_account_id
      || '';
    if (!targetAccountId) {
      this._runNowInFlight = false;
      if (typeof showToast === 'function') showToast('Lỗi: Chưa xác định được tài khoản để chạy ngay.');
      return;
    }
    const selectedAccEntry = accounts.find(a => (a.id || a.account_id) === targetAccountId);
    const targetScriptId = selectedAccEntry?.script_id || p?.account?.script_id || p?.script_id || '';

    if (this.bridges.execution_bridge && typeof this.bridges.execution_bridge.runNow === 'function') {
      this.bridges.execution_bridge.runNow(profileId, targetScriptId || '', targetAccountId || '', answered);
    } else if (this.bridges.execution_bridge && typeof this.bridges.execution_bridge.runProfile === 'function') {
      this.bridges.execution_bridge.runProfile(profileId, answered);
    } else {
      this._runNowInFlight = false;
      delete this._starting[profileId];
      if (typeof showToast === 'function') showToast(`Đã gửi lệnh chạy ngay cho Profile '${profileId}'!`);
    }

    // Optimistic UI state
    if (p) {
      if (selectedAccEntry) {
        p.selected_account_id = targetAccountId;
        p.active_account_id = targetAccountId;
        p.active_account_name = selectedAccEntry.name || selectedAccEntry.account_name || '';
        p.account = Object.assign({}, p.account || {}, {
          id: targetAccountId,
          account_id: targetAccountId,
          name: selectedAccEntry.name || selectedAccEntry.account_name || '',
          account_name: selectedAccEntry.account_name || selectedAccEntry.name || ''
        });
      }
      p.state = 'running';
      p.bot_status = 'RUNNING';
      p.armed = true;
      p.start = Date.now();
      this.runStartTimestamps = this.runStartTimestamps || {};
      this.runStartTimestamps[profileId] = Date.now();
      p.step = 'Task 1/…';
      this.renderDashboardTable();
    }
  },

  stopProfile: function(profileId) {
    if (!profileId) return;
    if (this.runStartTimestamps) delete this.runStartTimestamps[profileId];
    if (typeof showToast === 'function') showToast(`Đang dừng Profile '${profileId}'...`);
    // Optimistic UI state
    if (this.dashboardData && Array.isArray(this.dashboardData.rows)) {
      const p = this.dashboardData.rows.find(x => (x.id || x.profile_id) === profileId);
      if (p) {
        p.state = 'stopping';
        p.bot_status = 'STOPPING';
        p.armed = false;
        this.renderDashboardTable();
      }
    }
    if (this.bridges.execution_bridge && typeof this.bridges.execution_bridge.stopProfile === 'function') {
      this.bridges.execution_bridge.stopProfile(profileId, (resRaw) => {
        let res = null;
        try {
          res = typeof resRaw === 'string' ? JSON.parse(resRaw) : resRaw;
        } catch (e) {
          res = { success: true, status: 'STOPPED' };
        }
        if (res && res.status === 'STOPPING') {
          if (typeof showToast === 'function') showToast(`Profile '${profileId}' đang dừng an toàn...`);
        } else if (res && res.status === 'STOP_FAILED') {
          if (typeof showToast === 'function') showToast(`Dừng Profile '${profileId}' chưa hoàn tất!`, 'warning');
        } else {
          if (typeof showToast === 'function') showToast(`Đã dừng Profile '${profileId}' an toàn!`);
        }
        this.refreshDashboard(false);
      });
    } else {
      this.refreshDashboard(false);
    }
  },

  openDeviceMirror: function(profileId) {
    window.DeviceViewer.open(this.bridges.device_bridge, profileId);
  },

  // City level read from the game: the badge shows "—" until the bot has read it once.
  cityLevelText: function(acc) {
    const level = Number(acc?.city_level);
    return Number.isInteger(level) && level > 0 ? `Lv.${level}` : '—';
  },

  cityLevelBadge: function(acc) {
    const text = this.cityLevelText(acc);
    const at = Number(acc?.city_level_at);
    let title = 'Chưa đọc được cấp thành phố';
    if (text !== '—') {
      title = at > 0
        ? `Cấp thành phố, đọc lúc ${new Date(at * 1000).toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' })}`
        : 'Cấp thành phố, chưa rõ đọc lúc nào';
    }
    return `<span class="city-level${text === '—' ? ' unknown' : ''}" title="${this.escapeHtml(title)}">${text}</span>`;
  },

  revalidateBlockedProfile: function(profileId) {
    const bridge = this.bridges.profile_bridge || this.bridges.execution_bridge;
    if (!bridge || typeof bridge.revalidateProfile !== 'function') {
      this.showToast('Chức năng kiểm tra phục hồi chưa khả dụng trên bridge này', 'warning');
      return;
    }
    this.openV6Dialog(
      'Kiểm tra phục hồi · ' + this.escapeHtml(profileId),
      `<div class="stage">
        <b>Đang kiểm tra trạng thái màn hình và tính toàn vẹn của thiết bị...</b>
        <p style="margin-top:8px;">Hệ thống đang xác minh kết nối, ứng dụng và trạng thái ENTRY hợp lệ.</p>
      </div>`,
      '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đang xử lý...</button>'
    );
    bridge.revalidateProfile(profileId, (resJson) => {
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res.success) {
          this.openV6Dialog(
            'Phục hồi thành công',
            `<div class="stage">
              Thiết bị <b>${this.escapeHtml(profileId)}</b> đã được xác minh thành công và chuyển sang trạng thái <b>Sẵn sàng (READY)</b>.<br>
              Chi tiết: <span style="color:#89d8ba">${this.escapeHtml(res.message || 'Màn hình hợp lệ')}</span>
            </div>`,
            '<button class="btn primary" onclick="AOZApp.closeV6Dialog()">Đóng</button>'
          );
        } else {
          this.openV6Dialog(
            'Không thể tự động phục hồi',
            `<div class="stage">
              Thiết bị <b>${this.escapeHtml(profileId)}</b> vẫn ở trạng thái <b>Bị khóa (BLOCKED)</b>.<br>
              Lý do: <span style="color:#ffba9e">${this.escapeHtml(res.message || res.error || 'Màn hình chưa đạt yêu cầu an toàn')}</span><br>
              Bạn có thể sử dụng tính năng "Khôi phục game / thiết bị" hoặc kiểm tra lại màn hình game.
            </div>`,
            `<button class="btn btn-warning" style="background:#f59e0b; color:#000; font-weight:700; margin-right:8px;" onclick="AOZApp.toggleProfileExecution('${this.escapeHtml(profileId)}', true)">🔓 MỞ KHÓA NGAY (RESET)</button>` +
            '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đóng</button>'
          );
        }
        this.refreshDashboard(false);
      } catch (err) {
        this.openV6Dialog('Lỗi phản hồi', `<p>${this.escapeHtml(err.message)}</p>`, '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đóng</button>');
      }
    });
  },

  handleProfileToggleChange: function(profileId, el) {
    const isChecked = el ? el.checked : false;
    this.toggleProfileExecution(profileId, isChecked, el);
  },

  toggleProfileExecution: function(profileId, allowRun, el) {
    const bridge = this.bridges.profile_bridge || this.bridges.execution_bridge;
    if (!bridge) {
      this.showToast('Lỗi: Bridge chưa được kết nối', 'error');
      if (el) el.checked = !allowRun;
      return;
    }
    this.closeV6Dialog();
    const actionName = allowRun ? 'mở khóa và cho phép chạy' : 'tạm khóa';
    this.showToast(`Đang ${actionName} Profile '${profileId}'...`, 'info');

    const onComplete = (resJson) => {
      try {
        const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
        if (res && res.success) {
          this.showToast(res.message || `Đã ${actionName} thành công`, 'success');
          const cached = (this.profiles || []).find(x => x.id === profileId);
          if (cached) {
            cached.enabled = res.enabled !== undefined ? res.enabled : allowRun;
            cached.status = res.status || (allowRun ? 'IDLE' : 'BLOCKED');
          }
          this.refreshDashboard(true);
          if (typeof this.loadProfiles === 'function') {
            this.loadProfiles();
          }
        } else {
          if (el) el.checked = !allowRun;
          const errMsg = res ? (res.message || res.error || 'Lỗi không xác định') : 'Không có phản hồi';
          this.showToast(`Không thể ${actionName}: ${errMsg}`, 'error');
          this.refreshDashboard(true);
        }
      } catch (err) {
        if (el) el.checked = !allowRun;
        this.showToast(`Lỗi xử lý phản hồi: ${err.message}`, 'error');
        this.refreshDashboard(true);
      }
    };

    if (typeof bridge.toggleProfileExecution === 'function') {
      bridge.toggleProfileExecution(profileId, !!allowRun, onComplete);
    } else if (allowRun && typeof bridge.manualUnlockProfile === 'function') {
      bridge.manualUnlockProfile(profileId, onComplete);
    } else {
      this.showToast(`Chức năng ${actionName} chưa khả dụng trên bridge này`, 'warning');
      if (el) el.checked = !allowRun;
    }
  },

  manualUnlockProfile: function(profileId) {
    this.toggleProfileExecution(profileId, true);
  },

  startRecoveryWizard: function(profileId) {
    const p = (this.dashboardData?.rows || []).find(x => (x.id || x.profile_id) === profileId);
    const isOnline = p ? (p.online || p.connection_status === 'ONLINE') : true;
    if (!isOnline) {
      this.openV6Dialog('Thiết bị offline', '<p>Không thể bắt đầu luồng khôi phục khi kết nối thiết bị chưa sẵn sàng.</p>');
      return;
    }

    const isRunning = p && p.state === 'running';
    const bodyHtml = `
      <p>Đề xuất luồng khôi phục có thứ tự cho <b>${this.escapeHtml(profileId)}</b>:</p>
      <ol class="steps">
        <li>Khởi động lại <b>ứng dụng game</b> trên đúng thiết bị này.</li>
        <li>Kiểm tra game đã mở và vào trạng thái sẵn sàng.</li>
        <li><b>Chỉ khi thất bại:</b> khởi động lại chính thiết bị này, đợi kết nối trở lại rồi tự mở game.</li>
      </ol>
      <div class="alert">
        ${isRunning ? 'Thiết bị đang chạy Script. Thao tác khôi phục có thể gián đoạn Task hiện tại. ' : ''}Việc khởi động lại thiết bị có thể làm gián đoạn ứng dụng khác. Không sử dụng global ADB restart / taskkill.
      </div>
    `;

    const footerHtml = `
      <button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>
      <button class="btn warn" onclick="AOZApp.executeRecoveryStep1('${this.escapeHtml(profileId)}')">Xác nhận quy trình khôi phục</button>
    `;

    this.openV6Dialog('Khôi phục Game · ' + profileId, bodyHtml, footerHtml);
  },

  executeRecoveryStep1: function(profileId) {
    this.openV6Dialog(
      'Khôi phục · Bước 1/2',
      `<div class="stage">
        <b>1. Đang khởi động lại game trên thiết bị ${this.escapeHtml(profileId)}...</b>
        <p style="margin-top:8px;">Hệ thống đang gửi tín hiệu đóng và mở lại ứng dụng game. Vui lòng đợi trong giây lát.</p>
      </div>`,
      '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đang xử lý...</button>'
    );

    const onStep1Complete = (success) => {
      if (success) {
        this.openV6Dialog(
          'Khôi phục hoàn tất',
          `<div class="stage">
            Game đã mở lại thành công trên <b>${this.escapeHtml(profileId)}</b>.<br>
            <b>Không cần khởi động lại thiết bị.</b>
          </div>`,
          '<button class="btn primary" onclick="AOZApp.closeV6Dialog()">Đóng</button>'
        );
      } else {
        this.openV6Dialog(
          'Khôi phục · Bước 1 không thành công',
          `<div class="stage">
            <b>1.</b> Khởi động lại game: <span style="color:#ffba9e">thất bại hoặc không phản hồi</span><br>
            <b>2.</b> Bước tiếp theo: Khởi động lại đúng thiết bị <b>${this.escapeHtml(profileId)}</b> một cách an toàn.
          </div>
          <p style="margin-top:12px;">Bạn có muốn tiến hành Bước 2 (Khởi động lại thiết bị)?</p>`,
          `<button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>
           <button class="btn warn" onclick="AOZApp.executeRecoveryStep2('${this.escapeHtml(profileId)}')">Thực hiện Bước 2</button>`
        );
      }
    };

    if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.restartGame === 'function') {
      this.bridges.profile_bridge.restartGame(profileId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          onStep1Complete(!!res.success);
        } catch (e) {
          onStep1Complete(false);
        }
      });
    } else {
      setTimeout(() => onStep1Complete(true), 1200);
    }
  },

  executeRecoveryStep2: function(profileId) {
    this.openV6Dialog(
      'Khôi phục · Bước 2/2',
      `<div class="stage">
        <b>Đang khởi động lại thiết bị ${this.escapeHtml(profileId)}...</b>
        <p style="margin-top:8px;">Hệ thống áp dụng timeout và kiểm tra kết nối trở lại một cách an toàn.</p>
      </div>`,
      '<button class="btn" onclick="AOZApp.closeV6Dialog()">Đang xử lý...</button>'
    );

    const onStep2Complete = (success) => {
      this.openV6Dialog(
        'Kết quả khôi phục thiết bị',
        `<div class="stage">
          <b>1.</b> Khởi động lại game: <span style="color:#ffba9e">thất bại</span><br>
          <b>2.</b> Khởi động lại đúng thiết bị ${this.escapeHtml(profileId)}: <span style="color:#89d8ba">${success ? 'thành công' : 'kết thúc an toàn'}</span><br>
          <b>3.</b> Tự động kiểm tra kết nối thiết bị và khôi phục hoạt động.
        </div>`,
        '<button class="btn primary" onclick="AOZApp.closeV6Dialog()">Hoàn tất</button>'
      );
      this.refreshDashboard(false);
    };

    if (this.bridges.profile_bridge && typeof this.bridges.profile_bridge.restartDevice === 'function') {
      this.bridges.profile_bridge.restartDevice(profileId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          onStep2Complete(!!res.success);
        } catch (e) {
          onStep2Complete(false);
        }
      });
    } else {
      setTimeout(() => onStep2Complete(true), 1500);
    }
  },

  toggleLaneMenu: function(btn, profileId) {
    const parentMore = btn.closest('.more');
    const menuBox = parentMore ? parentMore.querySelector('.menubox') : null;
    document.querySelectorAll('.menubox').forEach(m => {
      if (m !== menuBox) m.classList.remove('open');
    });
    if (menuBox) {
      menuBox.classList.toggle('open');
    }
  },

  resourceFieldText: function(snapshot, key) {
    const status = snapshot?.field_status?.[key];
    if (status === 'NOT_UNLOCKED') return '—';
    if (status === 'UNKNOWN') return '—';
    const city = snapshot?.city_resources || snapshot || {};
    return this.formatResourceNumber(city[key] ?? (key === 'steel' ? city.iron : null));
  },

  resourceTime: function(timestamp) {
    if (!timestamp) return 'Chưa có dữ liệu';
    const date = new Date(typeof timestamp === 'number' ? timestamp * 1000 : timestamp);
    if (Number.isNaN(date.getTime())) return 'Chưa có dữ liệu';
    const minutes = Math.max(0, Math.floor((Date.now() - date.getTime()) / 60000));
    return minutes === 0 ? 'Vừa xong' : minutes < 60 ? `${minutes} phút trước` : date.toLocaleTimeString('vi-VN');
  },

  refreshAccountResources: function(profileId, accountId, button) {
    const bridge = this.bridges.dashboard_bridge || this.bridges.profile_bridge;
    if (!bridge?.refresh_account_resources || !accountId) return;
    this._resourceRefreshing ||= new Set();
    this._resourceQueued ||= new Set();
    this._resourceQueuedAt ||= new Map();
    this._resourceOfflineAt ||= new Map();
    const key = `${profileId}:${accountId}`;
    if (this._resourceRefreshing.has(key)) return;
    const row = (this.dashboardData?.rows || []).find(r => (r.id || r.profile_id) === profileId);
    const account = row?.accounts?.find(a => (a.id || a.account_id) === accountId) || row?.account;
    const snapshot = account?.resources || account?.resource_snapshot || {};
    const queuedAt = snapshot.metadata?.scanned_at || snapshot.timestamp || snapshot.updated_at || snapshot.at;
    this._resourceRefreshing.add(key);
    if (button) { button.disabled = true; button.innerHTML = '<i class="resource-spinner"></i> Đang làm mới'; }
    this.refreshDashboard(false);
    const finish = () => { this._resourceRefreshing.delete(key); this.refreshDashboard(false); };
    try {
      bridge.refresh_account_resources(profileId, accountId, raw => {
        try {
          const response = typeof raw === 'string' ? JSON.parse(raw) : raw;
          if (response.status === 'QUEUED') {
            this._resourceQueuedAt.set(key, queuedAt);
            this._resourceQueued.add(key);
          } else if (response.status === 'OFFLINE') {
            this._resourceOfflineAt.set(key, queuedAt);
          }
          const message = response.message || ({ FRESH: 'Đã làm mới tài nguyên thành công', PARTIAL: 'Đã cập nhật một phần tài nguyên' })[response.status] || response.status;
          if (message) {
            if (typeof showToast === 'function') showToast(message);
            else window.alert(message);
          }
        } catch (error) {
          window.alert('Không thể đọc kết quả làm mới tài nguyên');
        } finally { finish(); }
      });
    } catch (error) { window.alert('Không thể làm mới tài nguyên: ' + error.message); finish(); }
  },

  openResourceModal: function(profileId, accountId) {
    const modal = document.getElementById('modal-resource-viewer');
    if (!modal) return;

    const profile = (this.profiles || []).find(p => p.id === profileId)
      || (this.dashboardData?.rows || []).find(r => r.profile_id === profileId);

    let account = null;
    if (profile && Array.isArray(profile.accounts)) {
      if (accountId) {
        account = profile.accounts.find(a => (a.id === accountId || a.account_id === accountId));
      }
      if (!account && profile.accounts.length > 0) {
        account = profile.accounts.find(a => a.is_active) || profile.accounts[0];
      }
    }

    const ownerEl = document.getElementById('res-modal-owner');
    const badgeEl = document.getElementById('res-modal-acc-badge');
    const timeEl = document.getElementById('res-modal-timestamp');

    const profName = profile ? (profile.name || profile.profile_name || 'Profile') : 'Profile';
    const accName = account ? (account.name || account.account_name || 'Tài khoản') : 'Mặc định';

    if (ownerEl) ownerEl.innerText = `${profName} › ${accName}`;
    if (badgeEl) badgeEl.innerText = accName;

    // Fill snapshot helper
    const renderSnapshot = (snap) => {
      const citySec = document.getElementById('res-section-city');
      const yieldSec = document.getElementById('res-section-yield');
      const emptyNotice = document.getElementById('res-empty-notice');

      if (!snap || (!snap.city_resources && !snap.last_gather_yield && !snap.food && !snap.oil)) {
        if (citySec) citySec.style.display = 'none';
        if (yieldSec) yieldSec.style.display = 'none';
        if (emptyNotice) emptyNotice.style.display = 'block';
        if (timeEl) timeEl.innerText = 'Chưa có';
        return;
      }

      if (emptyNotice) emptyNotice.style.display = 'none';
      if (citySec) citySec.style.display = 'block';
      if (yieldSec) yieldSec.style.display = 'block';

      if (timeEl) timeEl.innerText = this.resourceTime(snap.metadata?.scanned_at || snap.timestamp);

      // 1. City resources (5 types)
      const city = snap.city_resources || snap;
      const setVal = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.innerText = this.formatResourceNumber(val);
      };

      setVal('res-val-food', city.food);
      setVal('res-val-oil', city.oil);
      setVal('res-val-steel', city.steel ?? city.iron);
      setVal('res-val-mineral', city.mineral);
      setVal('res-val-gold', city.gold);
      ['food', 'oil', 'steel', 'mineral', 'gold'].forEach(key => {
        const el = document.getElementById(`res-val-${key}`);
        if (el) el.innerText = this.resourceFieldText(snap, key);
      });

      // 2. Gather Yield (5 types)
      const gy = snap.last_gather_yield || {};
      const hasYield = Object.keys(gy).length > 0 && Object.values(gy).some(v => v !== null && v !== undefined);
      if (hasYield) {
        if (yieldSec) yieldSec.style.display = 'block';
        setVal('yield-val-food', gy.food);
        setVal('yield-val-oil', gy.oil);
        setVal('yield-val-steel', gy.steel ?? gy.iron);
        setVal('yield-val-mineral', gy.mineral);
        setVal('yield-val-gold', gy.gold);
      } else {
        setVal('yield-val-food', null);
        setVal('yield-val-oil', null);
        setVal('yield-val-steel', null);
        setVal('yield-val-mineral', null);
        setVal('yield-val-gold', null);
      }
    };

    // First render existing snapshot from local state if available
    renderSnapshot(account?.resource_snapshot);

    // If bridge provides getAccountResources, query latest from backend
    const effectiveAccId = account?.id || account?.account_id || accountId;
    if (effectiveAccId && this.bridges.profile_bridge && typeof this.bridges.profile_bridge.getAccountResources === 'function') {
      this.bridges.profile_bridge.getAccountResources(effectiveAccId, (resJson) => {
        try {
          const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
          if (res && res.success && res.resources) {
            renderSnapshot(res.resources);
            if (account) account.resource_snapshot = res.resources;
          }
        } catch (e) {
          console.error('[AOZApp] Error loading fresh account resources:', e);
        }
      });
    }

    if (typeof openModal === 'function') {
      openModal('modal-resource-viewer');
    } else {
      modal.classList.add('open');
    }
  },

  formatResourceNumber: function(val) {
    if (val === undefined || val === null || val === '') return '—';
    const num = Number(val);
    if (isNaN(num)) return String(val);
    if (num >= 1000000) {
      return (num / 1000000).toFixed(2).replace(/\.?0+$/, '') + 'M';
    }
    if (num >= 1000) {
      return (num / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
    }
    return num.toLocaleString('vi-VN');
  },

  escapeHtml: function(text) {
    if (text === null || text === undefined) return '';
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  },

  exposeGlobalBridgeWrappers: function() {
    // Ensure all inline HTML handlers route to real bridge operations
    window.refreshDashboard = (manual) => this.refreshDashboard(manual);
    window.applyDashboardFilters = () => this.applyDashboardFilters();
    window.toggleDashboardRow = (pId) => this.toggleDashboardRow(pId);
    window.onDashboardAccountSelect = (pId, aId) => this.onDashboardAccountSelect(pId, aId);
    window.openResourceModal = (pId, aId) => this.openResourceModal(pId, aId);
    window.triggerRunAll = () => this.triggerRunAll();
    window.triggerRunAllPhone = () => this.triggerRunAllPhone();
    window.openApplyScriptModal = (scriptId) => this.openApplyScriptModal(scriptId);
    window.filterApplyHierarchy = (val) => this.filterApplyHierarchy(val);
    window.filterApplyKind = (kind) => this.filterApplyKind(kind);
    window.selectAllApplyTargets = (selectAll) => this.selectAllApplyTargets(selectAll);
    window.executeApplyScript = () => this.executeApplyScript();
    window.triggerStopAll = () => this.triggerStopAll();
    window.openCloneLDPlayerModal = () => this.openCloneLdplayerModal();
    window.executeCloneLDPlayer = () => this.executeCloneLdplayer();
    window.executeCreateNewScript = () => this.executeCreateNewScript();
    window.executeCreateDuplicateScript = () => this.executeCreateDuplicateScript();
    window.confirmDeleteCurrentScript = () => this.confirmDeleteCurrentScript();
    window.executeDeleteScript = () => this.executeDeleteScript();
    window.executeDeleteProfile = () => this.executeDeleteCurrentProfile();
    window.executeDeleteAccount = () => this.executeDeleteFarmAccount();
    window.openAddProfileScriptModal = () => this.openAddProfileScriptModal();
    window.openAddAccountScriptModal = (accId) => this.openAddAccountScriptModal(accId);
    window.addScriptToProfileDefault = () => this.addScriptToProfileDefault();
    window.addScriptToAccountOnly = () => this.addScriptToAccountOnly();
    window.removeScriptFromProfile = (scriptId, scriptName) => this.removeScriptFromProfile(scriptId, scriptName);
    window.populateScriptSelectDropdowns = () => this.populateScriptSelectDropdowns();
    window.getTaskIconSvg = (meta) => this.getTaskIconSvg(meta);
    window.updateUIStateMatrix = () => this.updateUIStateMatrix();
    window.switchView = (view) => this.switchView(view);

    // Profile & Account Customization Modal Wrappers
    window.openProfileScheduleModal = (scriptId) => this.openProfileScheduleModal(scriptId);
    window.saveProfileScheduleOverride = () => this.saveProfileScheduleOverride();
    window.restoreProfileScheduleToDefault = () => this.restoreProfileScheduleToDefault();
    window.toggleProfileScript = (scriptId, enabled) => this.toggleProfileScript(scriptId, enabled);
    window.onProfScheduleSelect = (mode) => this.setUnifiedScheduleModeUI('prof', mode);

    window.openEditAccountModal = (accId) => this.openEditAccountModal(accId);
    window.submitEditAccount = () => this.submitEditAccount();
    window.openAccountOverrideModal = (accId) => this.openAccountOverrideModal(accId);
    window.openOverrideModal = (profName, accId) => {
      if (profName && Array.isArray(this.profiles)) {
        const p = this.profiles.find(x => x.name === profName || x.id === profName);
        if (p) this.selectedProfileId = p.id;
      }
      this.openAccountOverrideModal(accId);
    };
    window.selectScriptInOverrideCol3 = (sId) => this.selectScriptInOverrideCol3(sId);
    window.selectTaskInOverrideCol3 = (sId, tKey) => this.selectTaskInOverrideCol3(sId, tKey);
    window.toggleAccountScript = (sId, enabled) => this.toggleAccountScript(sId, enabled);
    window.toggleAccountTask = (sId, tKey, enabled) => this.toggleAccountTask(sId, tKey, enabled);
    window.toggleScriptOnOff = (cb, sName) => {
      const item = cb.closest('.acc-script-item');
      const sid = item?.getAttribute('data-script-id');
      if (sid) this.toggleAccountScript(sid, cb.checked);
    };
    window.onAccountTaskToggle = (sName, tKey, chk) => {
      let s = (this.currentEffectiveScripts || []).find(it => it.name === sName || it.script_id === sName);
      const sid = s ? s.script_id : sName;
      this.toggleAccountTask(sid, tKey, chk);
    };
    window.onAccScheduleRadioChange = (mode) => this.setUnifiedScheduleModeUI('acc', mode, true);
    window.enableCustomSchedule = () => this.enableCustomSchedule();
    window.closeCustomScheduleEditor = () => this.closeCustomScheduleEditor();
    window.saveCustomSchedule = () => this.saveCustomSchedule();
    window.revertCustomSchedule = () => this.revertCustomSchedule();
    window.resetAccountScheduleOverride = () => this.resetAccountScheduleOverride();
    window.runScriptNow = (sId, accId) => this.runScriptNow(sId, accId);
    window.stopProfile = (pId) => this.stopProfile(pId);
    window.onProfModalAutoScheduleChange = (chk) => this.onProfModalAutoScheduleChange(chk);
    window.onAccountAutoScheduleChange = (chk) => this.onAccountAutoScheduleChange(chk);
    window.renderProfModalAutoScheduleToggle = (isAutoSched) => this.renderProfModalAutoScheduleToggle(isAutoSched);
    window.renderAccountAutoScheduleToggle = (isAutoSched) => this.renderAccountAutoScheduleToggle(isAutoSched);
    window.enableCustomTaskOverride = () => this.enableCustomTaskOverride();
    window.closeCustomTaskOverride = () => this.closeCustomTaskOverride();
    window.saveTaskSettingsCol3 = () => this.saveTaskSettingsCol3();
    window.finishModalOverride = () => this.finishModalOverride();
    window.revertCustomTaskOverride = () => this.revertCustomTaskOverride();
  }
};

window.addEventListener('DOMContentLoaded', () => {
  AOZApp.init();
});

