/**
 * AOZ Unified Schedule Editor Component
 * Bridges UI inputs for Interval, Gather, and Cron modes to Python backend models.
 */

window.ScheduleEditor = {
  /**
   * Get schedule configuration object from UI for a given prefix (studio, prof, acc, dup)
   */
  getConfig: function(prefix) {
    let mode = 'INTERVAL';
    const optInterval = document.getElementById(`${prefix}-opt-interval`);
    const optGather = document.getElementById(`${prefix}-opt-gather`);
    const optCron = document.getElementById(`${prefix}-opt-cron`);
    const radioGather = document.getElementById(prefix === 'studio' ? 'radio-mode-gather' : `${prefix}-radio-gather`);
    const radioCron = document.getElementById(prefix === 'studio' ? 'radio-mode-cron' : `${prefix}-radio-cron`);

    if ((optGather && optGather.classList.contains('active')) || (radioGather && radioGather.checked)) {
      mode = 'GATHER';
    } else if ((optCron && optCron.classList.contains('active')) || (radioCron && radioCron.checked)) {
      mode = 'CRON';
    } else {
      mode = 'INTERVAL';
    }

    const config = {
      mode: mode,
      interval_minutes: 30,
      jitter_minutes: 5,
      cron_times: [],
      gather_buffer_seconds: 60,
      gather_max_wait_minutes: 180,
      enable_dynamic_wake: true
    };

    if (mode === 'INTERVAL') {
      const intervalInput = document.getElementById(`${prefix}-interval-input`);
      const jitterInput = document.getElementById(`${prefix}-jitter-input`);
      if (intervalInput) config.interval_minutes = parseInt(intervalInput.value, 10) || 30;
      if (jitterInput) {
        const jitter = parseInt(jitterInput.value, 10);
        config.jitter_minutes = Number.isNaN(jitter) ? 5 : jitter; // 0 is a valid choice
      }
    } else if (mode === 'GATHER') {
      const bufInput = document.getElementById(`${prefix}-gather-buffer-input`);
      const maxWaitInput = document.getElementById(`${prefix}-gather-maxwait-input`);
      if (bufInput) config.gather_buffer_seconds = parseInt(bufInput.value, 10) || 60;
      if (maxWaitInput) config.gather_max_wait_minutes = parseInt(maxWaitInput.value, 10) || 180;
    } else if (mode === 'CRON') {
      const pills = document.querySelectorAll(`#${prefix}-cron-pill-container .cron-pill, #${prefix}-cron-pills .cron-pill, #${prefix}-cron-pill-list .cron-pill`);
      const times = [];
      pills.forEach(p => {
        const text = p.innerText.replace('×', '').replace('✕', '').trim();
        if (text) times.push(text);
      });
      config.cron_times = times;
    }

    return config;
  },

  /**
   * Set UI elements according to a schedule configuration object from backend
   */
  setConfig: function(prefix, config) {
    if (!config) return;
    let mode = (config.mode || config.schedule_mode || 'INTERVAL').toUpperCase();
    if (mode === 'AUTO' || mode === 'AUTO_SCHEDULE') mode = 'GATHER';
    if (mode === 'USER') {
      mode = (config.ui_mode || (config.cron_times ? 'CRON' : 'INTERVAL')).toUpperCase();
    }

    if (typeof onUnifiedScheduleChange === 'function') {
      onUnifiedScheduleChange(prefix, mode);
    }

    const radioInterval = document.getElementById(prefix === 'studio' ? 'radio-mode-interval' : `${prefix}-radio-interval`);
    const radioGather = document.getElementById(prefix === 'studio' ? 'radio-mode-gather' : `${prefix}-radio-gather`);
    const radioCron = document.getElementById(prefix === 'studio' ? 'radio-mode-cron' : `${prefix}-radio-cron`);
    if (mode === 'GATHER' && radioGather) {
      radioGather.checked = true;
    } else if (mode === 'CRON' && radioCron) {
      radioCron.checked = true;
    } else if (radioInterval) {
      radioInterval.checked = true;
    }

    if (mode === 'INTERVAL') {
      const intervalInput = document.getElementById(`${prefix}-interval-input`);
      const jitterInput = document.getElementById(`${prefix}-jitter-input`);
      if (intervalInput && config.interval_minutes !== undefined) intervalInput.value = config.interval_minutes;
      if (jitterInput && config.jitter_minutes !== undefined) jitterInput.value = config.jitter_minutes;
    } else if (mode === 'GATHER') {
      const bufInput = document.getElementById(`${prefix}-gather-buffer-input`);
      const maxWaitInput = document.getElementById(`${prefix}-gather-maxwait-input`);
      if (bufInput && config.gather_buffer_seconds !== undefined) bufInput.value = config.gather_buffer_seconds;
      if (maxWaitInput && config.gather_max_wait_minutes !== undefined) maxWaitInput.value = config.gather_max_wait_minutes;
    } else if (mode === 'CRON') {
      const container = document.getElementById(`${prefix}-cron-pill-container`) || document.getElementById(`${prefix}-cron-pills`) || document.getElementById(`${prefix}-cron-pill-list`);
      if (container && Array.isArray(config.cron_times)) {
        container.innerHTML = '';
        config.cron_times.forEach(t => {
          const pill = document.createElement('span');
          pill.className = 'cron-pill';
          pill.innerHTML = `${t} <span onclick="this.parentElement.remove()" style="cursor: pointer; margin-left: 4px;">&times;</span>`;
          container.appendChild(pill);
        });
      }
    }
  },

  isGatherTask: function(task) {
    if (!task || task.enabled === false) return false;
    if (task.is_gather_march === true) {
      return true;
    }
    const key = task.task_key || task.key || task.id || '';
    if (key === 'gather_task' || key === 'gather') {
      return true;
    }
    if (window.AOZApp && Array.isArray(window.AOZApp.availableTasks)) {
      const meta = window.AOZApp.availableTasks.find(m => m.key === key);
      if (meta && (meta.is_gather_march === true || meta.key === 'gather_task' || meta.key === 'gather')) {
        return true;
      }
    }
    return false;
  },

  isAutoScheduleTask: function(task) {
    if (!task || task.enabled === false) return false;
    if (this.isGatherTask(task)) return true;
    const key = task.task_key || task.key || task.id || '';
    if (key === 'building_upgrade_task' || key === 'building_upgrade') return true;
    if (window.AOZApp && Array.isArray(window.AOZApp.availableTasks)) {
      const meta = window.AOZApp.availableTasks.find(m => m.key === key);
      return !!(meta && (meta.is_auto_schedule_task === true || meta.provides_dynamic_eta === true));
    }
    return false;
  },

  getScheduleCapabilities: function(scriptDraft) {
    let tasks = [];
    if (scriptDraft) {
      if (Array.isArray(scriptDraft.tasks)) {
        tasks = scriptDraft.tasks;
      } else if (Array.isArray(scriptDraft)) {
        tasks = scriptDraft;
      }
    }

    let autoCount = 0;
    tasks.forEach(t => {
      if (this.isAutoScheduleTask(t)) {
        autoCount++;
      }
    });

    return {
      interval: true,
      gatherDriven: autoCount > 0,
      fixedTime: true,
      gatherCount: autoCount,
      autoCount: autoCount
    };
  },

  updateAvailability: function(prefix, scriptDraft, notify = true) {
    const caps = this.getScheduleCapabilities(scriptDraft);
    const radioGather = document.getElementById(prefix === 'studio' ? 'radio-mode-gather' : `${prefix}-radio-gather`);
    const optGather = document.getElementById(prefix === 'studio' ? 'studio-opt-gather' : `${prefix}-opt-gather`);
    const labelGather = document.getElementById(prefix === 'studio' ? 'label-mode-gather' : `${prefix}-label-gather`) || (optGather ? optGather.querySelector('label') : null);
    const subtextGather = document.getElementById(prefix === 'studio' ? 'gather-mode-subtext' : `${prefix}-gather-subtext`);

    const warnId = prefix === 'studio' ? 'studio-gather-warning' : `${prefix}-gather-warning`;
    let warnEl = document.getElementById(warnId);

    if (caps.gatherDriven) {
      if (radioGather) radioGather.disabled = false;
      if (optGather) {
        optGather.style.opacity = '1';
        optGather.classList.remove('disabled');
      }
      if (labelGather) labelGather.style.opacity = '1';
      if (subtextGather) {
        subtextGather.innerText = 'Đánh thức và chạy lại toàn bộ kịch bản khi lính về hoặc công trình hoàn thành.';
        subtextGather.style.color = 'var(--text-muted)';
      }
      if (warnEl) {
        if (typeof warnEl.remove === 'function') warnEl.remove();
        else warnEl.style.display = 'none';
      }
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

      // NO SILENT MUTATION:
      // Do NOT change radioGather.checked to false, and do NOT force INTERVAL!
      // If currently gather mode is selected or configured, show clear red warning.
      const isGatherSelected = (radioGather && radioGather.checked) ||
        (optGather && optGather.classList.contains('active')) ||
        (scriptDraft && (
          ['GATHER', 'AUTO', 'AUTO_SCHEDULE'].includes(String(scriptDraft.schedule_mode || '').toUpperCase()) ||
          (scriptDraft.schedule_config && ['GATHER', 'AUTO', 'AUTO_SCHEDULE'].includes(String(scriptDraft.schedule_config.mode || '').toUpperCase()))
        ));

      if (isGatherSelected) {
        if (!warnEl && optGather && typeof document !== 'undefined' && typeof document.createElement === 'function') {
          warnEl = document.createElement('div');
          warnEl.id = warnId;
          warnEl.className = 'gather-mode-warning-badge';
          warnEl.style.cssText = 'color: #ef4444; font-size: 11px; margin-top: 4px; font-weight: 600; padding: 4px 8px; background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 4px;';
          warnEl.innerText = '⚠️ Cảnh báo: Kịch bản đang chọn chế độ Lập lịch tự động nhưng không có tác vụ thu gom hợp lệ. Vui lòng thêm tác vụ hoặc đổi chế độ lịch trước khi lưu.';
          if (typeof optGather.appendChild === 'function') {
            optGather.appendChild(warnEl);
          }
        } else if (warnEl) {
          warnEl.style.display = 'block';
        }
      } else if (warnEl) {
        if (typeof warnEl.remove === 'function') warnEl.remove();
        else warnEl.style.display = 'none';
      }
    }
    return caps;
  }
};
