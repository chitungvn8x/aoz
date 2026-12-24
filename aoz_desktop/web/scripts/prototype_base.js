
    /* ── UNIFIED SCHEDULE EDITOR ENGINE (SECTIONS 5, 6, 7, 8, 9, 10, 11, 37) ── */
    function onUnifiedScheduleChange(prefix, mode) {
      const modes = ['interval', 'gather', 'cron'];
      modes.forEach(m => {
        const el = document.getElementById(`${prefix}-opt-${m}`);
        if (el) el.classList.toggle('active', m === mode.toLowerCase());
      });
      if (mode === 'INTERVAL') showToast('Chế độ: Chu kỳ');
      else if (mode === 'GATHER') showToast('Chế độ: Theo đoàn quân thu gom');
      else if (mode === 'CRON') showToast('Chế độ: Khung giờ cố định');
    }

    function onStudioScheduleModeSelect(mode) {
      onUnifiedScheduleChange('studio', mode);
    }

    function onProfScheduleSelect(mode) {
      onUnifiedScheduleChange('prof', mode);
    }

    function onAccScheduleRadioChange(mode) {
      onUnifiedScheduleChange('acc', mode);
    }

    function onDupScheduleChange(mode) {
      onUnifiedScheduleChange('dup', mode);
    }

    /* ── ACCOUNT TASK OVERRIDE FUNCTIONS (SECTIONS 12, 13, 14, 26, 39: NEVER READONLY DEAD-END) ── */
    function enableCustomTaskOverride() {
      if (window.AOZApp && typeof window.AOZApp.enableCustomTaskOverride === 'function') {
        return window.AOZApp.enableCustomTaskOverride();
      }
      document.getElementById('col3-task-inherited-summary').style.display = 'none';
      document.getElementById('col3-task-editor-container').style.display = 'flex';
      document.getElementById('col3-task-badge').className = 'badge badge-warning';
      document.getElementById('col3-task-badge').innerText = 'Riêng tài khoản';
      showToast('Đang tùy chỉnh tham số riêng cho tài khoản!');
    }

    function closeCustomTaskOverride() {
      if (window.AOZApp && typeof window.AOZApp.closeCustomTaskOverride === 'function') {
        return window.AOZApp.closeCustomTaskOverride();
      }
      document.getElementById('col3-task-editor-container').style.display = 'none';
      document.getElementById('col3-task-inherited-summary').style.display = 'flex';
    }

    function revertCustomTaskOverride() {
      if (window.AOZApp && typeof window.AOZApp.revertCustomTaskOverride === 'function') {
        return window.AOZApp.revertCustomTaskOverride();
      }
      document.getElementById('col3-task-editor-container').style.display = 'none';
      document.getElementById('col3-task-inherited-summary').style.display = 'flex';
      document.getElementById('col3-task-badge').className = 'badge badge-success';
      document.getElementById('col3-task-badge').innerText = 'Kế thừa Kịch bản';
      const armyLvl = document.getElementById('col3-army-level');
      if (armyLvl) armyLvl.value = '1';
      showToast('Đã khôi phục tham số mặc định từ Kịch bản gốc!');
    }

    function saveTaskSettingsCol3() {
      if (window.AOZApp && typeof window.AOZApp.saveTaskSettingsCol3 === 'function') {
        return window.AOZApp.saveTaskSettingsCol3();
      }
      document.getElementById('col3-task-editor-container').style.display = 'none';
      document.getElementById('col3-task-inherited-summary').style.display = 'flex';
      document.getElementById('col3-task-source-badge').innerText = 'Riêng tài khoản';
      document.getElementById('col3-task-source-badge').className = 'badge badge-warning';
      document.getElementById('col3-task-summary-text').innerText = 'Đã lưu tham số tùy chỉnh riêng';
      document.getElementById('col3-task-badge').className = 'badge badge-warning';
      document.getElementById('col3-task-badge').innerText = 'Riêng tài khoản';
      showToast('Đã lưu cấu hình riêng của tác vụ thành công!');
    }

    const titles = {
      dashboard: { title: "Tổng quan vận hành", desc: "Kiểm soát trạng thái thời gian thực và lịch trình hàng đợi tự động hóa" },
      overview: { title: "Tổng quan vận hành", desc: "Kiểm soát trạng thái thời gian thực và lịch trình hàng đợi tự động hóa" },
      profiles: { title: "Hồ sơ & Thiết bị", desc: "Quản lý liên kết máy ảo LDPlayer, điện thoại USB, xem màn hình và kịch bản mặc định" },
      scripts: { title: "Kịch bản Studio", desc: "Tạo và cấu hình quy trình công việc tuần tự, áp dụng cho Profile hoặc Tài khoản" },
      logs: { title: "Nhật ký hệ thống", desc: "Theo dõi dữ liệu thực thi chi tiết, cảnh báo và lỗi thời gian thực" },
      settings: { title: "Cài đặt ứng dụng", desc: "Tùy biến ngôn ngữ, giao diện, cảnh báo về điện thoại và kiểm tra kết nối" }
    };

    function switchTab(tabId) {
      document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
      document.querySelectorAll('.view-content').forEach(el => el.classList.remove('active'));

      if (window.event && window.event.currentTarget) {
        window.event.currentTarget.classList.add('active');
      } else {
        const navEl = document.querySelector(`.nav-item[onclick*="${tabId}"]`);
        if (navEl) navEl.classList.add('active');
      }
      let viewEl = document.getElementById('view-' + tabId);
      if (!viewEl && (tabId === 'overview' || tabId === 'dashboard')) {
        viewEl = document.getElementById('view-dashboard') || document.getElementById('view-overview');
      }
      if (viewEl) viewEl.classList.add('active');

      const titleKey = (tabId === 'overview' && !titles.overview) ? 'dashboard' : tabId;
      if (titles && titles[titleKey]) {
        const titleEl = document.getElementById('topbar-title');
        const descEl = document.getElementById('topbar-desc');
        if (titleEl) titleEl.innerText = titles[titleKey].title;
        if (descEl) descEl.innerText = titles[titleKey].desc;
      }

      // Scope global execution controls strictly to dashboard
      const isDash = (tabId === 'dashboard' || tabId === 'overview');
      const globalControls = document.getElementById('global-execution-controls') || document.querySelector('.topbar-actions');
      if (globalControls) {
        globalControls.style.display = isDash ? '' : 'none';
      }
      ['btn-run-all', 'btn-run-all-phone', 'btn-stop-all'].forEach(id => {
        const b = document.getElementById(id);
        if (b) b.style.display = isDash ? '' : 'none';
      });

      if (window.AOZApp && typeof window.AOZApp.switchView === 'function') {
        window.AOZApp.switchView(tabId);
      }
    }

    function openModal(modalId) {
      const modal = document.getElementById(modalId);
      if (modal) modal.classList.add('open');
      if (modalId === 'modal-create-script' && window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
        window.ScheduleEditor.updateAvailability('new_script', [], false);
      }
    }

    function closeModal(modalId) {
      document.getElementById(modalId).classList.remove('open');
    }

    function showToast(msg) {
      const toast = document.getElementById('toast');
      document.getElementById('toast-message').innerText = msg;
      toast.classList.add('show');
      setTimeout(() => {
        toast.classList.remove('show');
      }, 2600);
    }

    function toggleInputType(inputId) {
      const inp = document.getElementById(inputId);
      inp.type = inp.type === 'password' ? 'text' : 'password';
    }

    function selectProfile(name, type, serial, res, dpi) {
      const nameEl = document.getElementById('detail-profile-name');
      if (nameEl) nameEl.innerText = name;
      const serialEl = document.getElementById('detail-profile-serial');
      if (serialEl) serialEl.innerText = serial;
      const resEl = document.getElementById('detail-profile-res');
      if (resEl) resEl.innerText = res;
      const dpiEl = document.getElementById('detail-profile-dpi');
      if (dpiEl) dpiEl.innerText = dpi;
      const typeEl = document.getElementById('detail-profile-type');
      if (typeEl) typeEl.innerText = (type === 'LDPLAYER' ? 'LDPlayer 9' : 'Galaxy Note 10');
      const badgeEl = document.getElementById('detail-profile-type-badge');
      if (badgeEl) badgeEl.innerText = type;

      document.querySelectorAll('#profiles-list .profile-card-item').forEach(el => el.classList.remove('selected'));
      if (window.event && window.event.currentTarget && window.event.currentTarget.classList) {
        window.event.currentTarget.classList.add('selected');
      }

      const isLD = (type === 'LDPLAYER');
      const btnClone = document.getElementById('btn-clone-ld');
      if (btnClone) btnClone.style.display = isLD ? 'inline-flex' : 'none';

      // Both LDPLAYER and PHONE have viewer button!
      const btnViewer = document.getElementById('btn-view-screen');
      if (btnViewer) btnViewer.style.display = 'inline-flex';

      showToast(`Đã chọn Profile '${name}'`);
    }

    /* ── SCRIPT STUDIO FUNCTIONS (DELTA 6: FIELDS UNDER MODE & DELTA 8: INLINE TASK EXPAND) ── */
    function selectScript(title, mode, hasGather) {
      const titleEl = document.getElementById('studio-script-title');
      if (titleEl) titleEl.innerText = "Kịch bản: " + title;
      document.querySelectorAll('#view-scripts .profile-card-item').forEach(el => el.classList.remove('selected'));
      if (window.event && window.event.currentTarget && window.event.currentTarget.classList) {
        window.event.currentTarget.classList.add('selected');
      } else {
        document.querySelectorAll('#view-scripts .profile-card-item').forEach(el => {
          const t = el.querySelector('.profile-card-title');
          if (t && t.innerText.trim() === title.trim()) {
            el.classList.add('selected');
          }
        });
      }

      const radioGather = document.getElementById('radio-mode-gather');
      const labelGather = document.getElementById('label-mode-gather');
      const subtextGather = document.getElementById('gather-mode-subtext');

      if (hasGather) {
        radioGather.disabled = false;
        labelGather.style.opacity = '1';
        subtextGather.innerText = 'Đánh thức và chạy lại toàn bộ kịch bản khi lính về.';
      } else {
        radioGather.disabled = true;
        labelGather.style.opacity = '0.45';
        subtextGather.innerText = 'Chỉ khả dụng khi kịch bản có tác vụ thu gom';
      }

      if (mode === 'INTERVAL') {
        document.getElementById('radio-mode-interval').checked = true;
        onStudioScheduleModeSelect('INTERVAL');
      } else if (mode === 'GATHER' && hasGather) {
        document.getElementById('radio-mode-gather').checked = true;
        onStudioScheduleModeSelect('GATHER');
      } else if (mode === 'CRON') {
        document.getElementById('radio-mode-cron').checked = true;
        onStudioScheduleModeSelect('CRON');
      } else {
        document.getElementById('radio-mode-interval').checked = true;
        onStudioScheduleModeSelect('INTERVAL');
      }
    }

    /* Legacy onStudioScheduleModeSelect removed */
    function showInlineCronInput(prefix) {
      const btn = document.getElementById(`${prefix}-btn-show-add-cron`) || document.getElementById(`${prefix}-btn-show-add`);
      const box = document.getElementById(`${prefix}-cron-inline-box`) || document.getElementById(`${prefix}-cron-inline-add-row`);
      if (btn && box) {
        btn.style.display = 'none';
        box.style.display = 'flex';
      }
    }

    function hideInlineCronInput(prefix) {
      const btn = document.getElementById(`${prefix}-btn-show-add-cron`) || document.getElementById(`${prefix}-btn-show-add`);
      const box = document.getElementById(`${prefix}-cron-inline-box`) || document.getElementById(`${prefix}-cron-inline-add-row`);
      if (btn && box) {
        box.style.display = 'none';
        btn.style.display = 'inline-flex';
      }
    }

    function addInlineCronPill(prefix) {
      const input = document.getElementById(`${prefix}-cron-input-val`);
      const time = input ? input.value : '21:00';
      if (!time || !time.includes(':')) {
        showToast('Vui lòng chọn giờ hợp lệ!');
        return;
      }
      const list = document.getElementById(`${prefix}-cron-pill-list`);
      if (list) {
        const pill = document.createElement('span');
        pill.className = 'badge badge-neutral cron-pill';
        pill.innerHTML = `${time} <span class="cron-pill-del" onclick="this.parentElement.remove()">✕</span>`;
        list.appendChild(pill);
        showToast(`Đã thêm mốc giờ ${time}!`);
      }
      hideInlineCronInput(prefix);
    }

    /* ── SECTION 4: INLINE TASK PARAMETERS IN SCRIPT STUDIO (CHỈ 1 TASK EXPAND) ── */
    let currentOpenTaskInline = 'harvest'; // starts open on Task 1

    function toggleTaskInline(taskId, headerEl) {
      let row = headerEl ? headerEl.closest('.task-row') : null;
      if (!row) {
        row = document.querySelector(`.task-row[data-task-id="${taskId}"]`);
      }
      if (!row) return;

      const panel = row.querySelector('.task-inline-panel');
      const ind = row.querySelector('[id^="ind-"], .badge-neutral');
      if (!panel) return;

      const isOpen = (panel.style.display === 'block');

      // Accordion Rule: Close other open task rows
      document.querySelectorAll('#studio-sequence-list .task-row').forEach(otherRow => {
        if (otherRow !== row) {
          const otherPanel = otherRow.querySelector('.task-inline-panel');
          const otherInd = otherRow.querySelector('[id^="ind-"], .badge-neutral');
          if (otherPanel) otherPanel.style.display = 'none';
          otherRow.classList.remove('active');
          if (otherInd) otherInd.innerText = 'Cài đặt ▾';
        }
      });

      if (isOpen) {
        panel.style.display = 'none';
        row.classList.remove('active');
        if (ind) ind.innerText = 'Cài đặt ▾';
        currentOpenTaskInline = null;
      } else {
        panel.style.display = 'block';
        row.classList.add('active');
        if (ind) ind.innerText = 'Đang mở ▾';
        currentOpenTaskInline = taskId;
      }
    }

    function closeTaskInline(taskId, btnEl) {
      let row = btnEl ? btnEl.closest('.task-row') : null;
      if (!row) {
        row = document.querySelector(`.task-row[data-task-id="${taskId}"]`);
      }
      if (row) {
        const panel = row.querySelector('.task-inline-panel');
        const ind = row.querySelector('[id^="ind-"], .badge-neutral');
        if (panel) panel.style.display = 'none';
        row.classList.remove('active');
        if (ind) ind.innerText = 'Cài đặt ▾';
      }
      if (currentOpenTaskInline === taskId) currentOpenTaskInline = null;
    }

    function saveTaskInline(taskId, btnEl) {
      let row = btnEl ? btnEl.closest('.task-row') : null;
      if (!row) {
        row = document.querySelector(`.task-row[data-task-id="${taskId}"]`);
      }
      if (row) {
        row.querySelectorAll('input, select').forEach(inp => {
          if (inp.type === 'checkbox') {
            inp.setAttribute('data-saved-val', inp.checked ? 'true' : 'false');
          } else {
            inp.setAttribute('data-saved-val', inp.value);
          }
        });
      }
      closeTaskInline(taskId, btnEl);
      showToast('Đã lưu tham số tác vụ thành công!');
    }

    function resetTaskInline(taskId, btnEl) {
      let row = btnEl ? btnEl.closest('.task-row') : null;
      if (!row) {
        row = document.querySelector(`.task-row[data-task-id="${taskId}"]`);
      }
      if (row) {
        row.querySelectorAll('input, select').forEach(inp => {
          if (inp.hasAttribute('data-default-val')) {
            inp.value = inp.getAttribute('data-default-val');
            if (inp._aozSelect) {
              inp._aozSelect.setValue(inp.value, false);
            }
          }
        });
      }
      if (taskId === 'harvest') {
        const d = document.getElementById('harvest-p-delay');
        if (d) d.value = '2.0';
      } else if (taskId === 'army') {
        const l = document.getElementById('army-p-level');
        if (l) l.value = '1';
      }
      closeTaskInline(taskId, btnEl);
      showToast('Đã khôi phục tham số mặc định của tác vụ!');
    }

    function renumberStudioSequence() {
      const rows = document.querySelectorAll('#studio-sequence-list .task-row');
      rows.forEach((r, idx) => {
        const num = r.querySelector('.task-num');
        if (num) num.innerText = `${idx + 1}.`;
      });
    }

    // SECTION 11: Remove task immediately, NO confirmation modal!
    function removeTaskFromSequence(taskId, taskName, desc, btnEl) {
      let row = btnEl ? btnEl.closest('.task-row') : null;
      if (!row) {
        row = document.querySelector(`.task-row[data-task-id="${taskId}"]`);
      }
      if (row) row.remove();

      // Return to Available tasks grid
      const grid = document.getElementById('available-tasks-grid');
      if (grid && !grid.querySelector(`[data-task-id="${taskId}"]`)) {
        const card = document.createElement('div');
        card.className = 'card-elevated available-task-card';
        card.setAttribute('data-task-id', taskId);
        card.setAttribute('data-name', taskName);
        card.style.cssText = 'padding: 10px 12px; display: flex; justify-content: space-between; align-items: center;';
        card.innerHTML = `
          <div>
            <div style="font-weight: 600; font-size: 12.5px;">${taskName}</div>
            <div style="font-size: 11px; color: var(--text-muted);">${desc}</div>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="addTaskToSequence('${taskId}', '${taskName}', '${desc}')">+ Thêm</button>
        `;
        grid.appendChild(card);
      }

      renumberStudioSequence();
      checkGatherTaskPresence();
      showToast(`Đã xóa '${taskName}' khỏi kịch bản (không cần xác nhận)!`);
    }

    const DYNAMIC_TASK_SCHEMAS = {
      'monster': `
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Cấp độ quái vật mục tiêu (1 - 30):</label>
            <input type="number" class="input-field" value="15" min="1" max="30" data-default-val="15" style="width: 100%;">
          </div>
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Số lượt đánh tự động tối đa:</label>
            <input type="number" class="input-field" value="5" min="1" max="20" data-default-val="5" style="width: 100%;">
          </div>
        </div>
      `,
      'gather': `
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Loại tài nguyên ưu tiên:</label>
            <select class="select-field" style="width: 100%;" data-default-val="food">
              <option value="food">Lương thực</option>
              <option value="oil">Dầu mỏ</option>
              <option value="iron">Sắt thép</option>
              <option value="mineral">Khoáng sản</option>
            </select>
          </div>
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Cấp mỏ tài nguyên (1 - 7):</label>
            <input type="number" class="input-field" value="4" min="1" max="7" data-default-val="4" style="width: 100%;">
          </div>
        </div>
      `,
      'default': `
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Thời gian chờ thực thi (giây):</label>
            <input type="number" class="input-field" value="2.0" step="0.5" data-default-val="2.0" style="width: 100%;">
          </div>
          <div>
            <label style="font-size: 11.5px; font-weight: 500; display: block; margin-bottom: 3px;">Số lần thử lại tối đa:</label>
            <input type="number" class="input-field" value="3" min="1" max="5" data-default-val="3" style="width: 100%;">
          </div>
        </div>
      `
    };

    function addTaskToSequence(taskId, taskName, desc) {
      const list = document.getElementById('studio-sequence-list');
      const row = document.createElement('div');
      row.className = 'task-row';
      row.draggable = true;
      row.setAttribute('data-task-id', taskId);
      row.setAttribute('data-task-name', taskName);
      row.setAttribute('data-desc', desc);

      const fields = DYNAMIC_TASK_SCHEMAS[taskId] || DYNAMIC_TASK_SCHEMAS['default'];

      row.innerHTML = `
        <div class="task-header-row" onclick="toggleTaskInline('${taskId}', this)">
          <span class="drag-handle" title="Kéo để đổi thứ tự">☰</span>
          <span class="task-num">0.</span>
          <div style="flex: 1;">
            <div style="font-weight: 600; color: var(--text-main); font-size: 13px;">${taskName}</div>
            <div style="font-size: 11.5px; color: var(--text-muted);">${desc}</div>
          </div>
          <span class="badge badge-neutral" style="font-size: 10px;" id="ind-${taskId}">Cài đặt ▾</span>
          <button class="btn btn-danger btn-sm" style="padding: 0 8px;" onclick="event.stopPropagation(); removeTaskFromSequence('${taskId}', '${taskName}', '${desc}', this)">✕</button>
        </div>
        <div class="task-inline-panel" style="display: none; padding: 12px 14px; background: rgba(0,0,0,0.2); border-top: 1px solid var(--border-subtle);">
          ${fields}
          <div style="margin-top: 12px; display: flex; justify-content: flex-end; gap: 6px;">
            <button class="btn btn-secondary btn-sm" onclick="resetTaskInline('${taskId}', this)">Khôi phục</button>
            <button class="btn btn-secondary btn-sm" onclick="closeTaskInline('${taskId}', this)">Đóng</button>
            <button class="btn btn-primary btn-sm" onclick="saveTaskInline('${taskId}', this)">Lưu</button>
          </div>
        </div>
      `;

      list.appendChild(row);

      // Attach direct drag events to the newly added row
      row.addEventListener('dragstart', e => {
        row.classList.add('dragging');
        e.dataTransfer.effectAllowed = 'move';
      });
      row.addEventListener('dragend', () => {
        row.classList.remove('dragging');
        renumberStudioSequence();
      });

      // Remove from available tasks grid
      document.querySelectorAll('.available-task-card').forEach(c => {
        if (c.getAttribute('data-task-id') === taskId || c.getAttribute('data-name') === taskName) {
          c.remove();
        }
      });

      renumberStudioSequence();
      checkGatherTaskPresence();
      showToast(`Đã thêm '${taskName}' vào kịch bản!`);
    }

    function filterAvailableTasks(keyword) {
      document.querySelectorAll('.available-task-card').forEach(c => {
        const name = c.getAttribute('data-name') || '';
        c.style.display = name.toLowerCase().includes(keyword.toLowerCase()) ? 'flex' : 'none';
      });
    }

    function isGatherTask(task) {
      if (window.ScheduleEditor && typeof window.ScheduleEditor.isGatherTask === 'function') {
        return window.ScheduleEditor.isGatherTask(task);
      }
      if (!task || task.enabled === false) return false;
      if (task.is_gather_march === true) return true;
      const key = task.task_key || task.key || task.id || '';
      if (key === 'gather_task' || key === 'gather') return true;
      if (window.AOZApp && Array.isArray(window.AOZApp.availableTasks)) {
        const meta = window.AOZApp.availableTasks.find(m => m.key === key);
        if (meta && (meta.is_gather_march === true || meta.key === 'gather_task' || meta.key === 'gather')) return true;
      }
      return false;
    }

    function checkGatherTaskPresence() {
      if (window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
        let draft = null;
        if (window.AOZApp && window.AOZApp.selectedScript) {
          draft = window.AOZApp.selectedScript;
        } else {
          const rows = document.querySelectorAll('#studio-sequence-list .task-row');
          const tasks = [];
          rows.forEach(r => {
            const tid = r.getAttribute('data-task-id') || r.getAttribute('data-task-key') || '';
            const tname = r.getAttribute('data-task-name') || '';
            tasks.push({ task_key: tid, name: tname, enabled: true });
          });
          draft = { tasks: tasks };
        }
        return window.ScheduleEditor.updateAvailability('studio', draft, true);
      }

      const rows = document.querySelectorAll('#studio-sequence-list .task-row');
      let hasGather = false;
      rows.forEach(r => {
        const tid = r.getAttribute('data-task-id') || r.getAttribute('data-task-key') || '';
        if (isGatherTask({ task_key: tid, enabled: true })) {
          hasGather = true;
        }
      });

      const radioGather = document.getElementById('radio-mode-gather');
      const labelGather = document.getElementById('label-mode-gather');
      const subtextGather = document.getElementById('gather-mode-subtext');

      if (hasGather) {
        if (radioGather) radioGather.disabled = false;
        if (labelGather) labelGather.style.opacity = '1';
        if (subtextGather) subtextGather.innerText = 'Đánh thức và chạy lại toàn bộ kịch bản khi lính về.';
      } else {
        if (radioGather) radioGather.disabled = true;
        if (labelGather) labelGather.style.opacity = '0.45';
        if (subtextGather) subtextGather.innerText = 'Chỉ khả dụng khi kịch bản có tác vụ thu gom ngoài thành';
      }
    }

    /* ── PROFILE SCRIPTS NUMBERING & DRAG ── */
    function renumberProfileScripts() {
      const items = document.querySelectorAll('#profile-default-scripts-list .profile-script-item');
      items.forEach((item, idx) => {
        const num = item.querySelector('.prof-script-num');
        if (num) num.innerText = `${idx + 1}.`;
      });
    }

    function openProfileScheduleModal(scriptName) {
      document.getElementById('prof-modal-title').innerText = `Kịch bản: ${scriptName} · Profile: Farm_1`;
      openModal('modal-profile-schedule');
    }

    /* Legacy onProfScheduleSelect removed */
    /* ==========================================================================
       V4.4 SCHEDULE STATE & MULTI-VIEW SYNCHRONIZATION (REACTIVE)
       ========================================================================== */
    const AOZ_SCHEDULE_STATE = {
      profile: {
        isOverridden: true,
        interval: 60,
        jitter: 5
      },
      accounts: {
        'Farm_A01': {
          isOverridden: false,
          interval: 60,
          jitter: 5
        },
        'Farm_A02': {
          isOverridden: true,
          interval: 120,
          jitter: 5
        }
      },
      currentAccount: 'Farm_A01'
    };

    function syncAllScheduleDisplays() {
      // 1. Profile row
      const profSummary = document.getElementById('prof-script-sched-summary-1');
      const profBadge = document.getElementById('prof-script-badge-1');
      const profModalSrc = document.getElementById('prof-modal-source-text');
      if (AOZ_SCHEDULE_STATE.profile.isOverridden) {
        if (profSummary) profSummary.innerText = `Chu kỳ ${AOZ_SCHEDULE_STATE.profile.interval}m ±${AOZ_SCHEDULE_STATE.profile.jitter}m`;
        if (profBadge) {
          profBadge.className = 'badge badge-warning';
          profBadge.innerText = 'Tùy chỉnh Profile';
        }
        if (profModalSrc) profModalSrc.innerText = `Tùy chỉnh Profile (${AOZ_SCHEDULE_STATE.profile.interval}m ±5m)`;
      } else {
        if (profSummary) profSummary.innerText = `Chu kỳ 29m ±5m`;
        if (profBadge) {
          profBadge.className = 'badge badge-success';
          profBadge.innerText = 'Kế thừa Kịch bản';
        }
        if (profModalSrc) profModalSrc.innerText = `Kế thừa Kịch bản (29 phút ±5m)`;
      }

      // 2. Account modal & table
      const curAcc = AOZ_SCHEDULE_STATE.currentAccount;
      const accData = AOZ_SCHEDULE_STATE.accounts[curAcc] || { isOverridden: false, interval: 60 };
      const isAccOverridden = accData.isOverridden;

      const effInterval = isAccOverridden ? accData.interval : (AOZ_SCHEDULE_STATE.profile.isOverridden ? AOZ_SCHEDULE_STATE.profile.interval : 29);
      const effSource = isAccOverridden ? 'Riêng tài khoản' : (AOZ_SCHEDULE_STATE.profile.isOverridden ? 'Kế thừa Profile' : 'Kế thừa Kịch bản');
      const effBadgeClass = isAccOverridden ? 'badge badge-warning' : 'badge badge-success';

      // Column 1 cards
      const subA01 = document.querySelector('#acc-cfg-item-A01 div:nth-child(3)');
      if (subA01) {
        const a01 = AOZ_SCHEDULE_STATE.accounts['Farm_A01'];
        const a01Int = a01.isOverridden ? a01.interval : (AOZ_SCHEDULE_STATE.profile.isOverridden ? AOZ_SCHEDULE_STATE.profile.interval : 29);
        subA01.innerText = a01.isOverridden ? `Lịch riêng (${a01Int}m)` : `Kế thừa Profile (${a01Int}m)`;
        subA01.style.color = a01.isOverridden ? '#fbbf24' : 'var(--color-success)';
      }
      const subA02 = document.querySelector('#acc-cfg-item-A02 div:nth-child(3)');
      if (subA02) {
        const a02 = AOZ_SCHEDULE_STATE.accounts['Farm_A02'];
        const a02Int = a02.isOverridden ? a02.interval : (AOZ_SCHEDULE_STATE.profile.isOverridden ? AOZ_SCHEDULE_STATE.profile.interval : 29);
        subA02.innerText = a02.isOverridden ? `Lịch riêng (${a02Int}m)` : `Kế thừa Profile (${a02Int}m)`;
        subA02.style.color = a02.isOverridden ? '#fbbf24' : 'var(--color-success)';
      }

      // Column 2 script row
      const col2Badge = document.getElementById('badge-script-1-src');
      const col2Label = document.getElementById('label-script-1-sched');
      if (col2Badge) {
        col2Badge.className = effBadgeClass;
        col2Badge.innerText = effSource;
      }
      if (col2Label) {
        col2Label.innerText = ` · ${effInterval}m ±5m`;
      }

      // Column 3 script summary
      const col3Badge = document.getElementById('col3-sched-source-badge');
      const col3Text = document.getElementById('col3-sched-summary-text');
      const col3ScriptBadge = document.getElementById('col3-script-badge');
      if (col3Badge) {
        col3Badge.className = effBadgeClass;
        col3Badge.innerText = effSource;
      }
      if (col3Text) {
        col3Text.innerText = `Chu kỳ ${effInterval} phút (±5m)`;
      }
      if (col3ScriptBadge) {
        col3ScriptBadge.className = effBadgeClass;
        col3ScriptBadge.innerText = effSource;
      }

      // Outside Account table row
      const tableSummary = document.getElementById('row-acc-sched-summary');
      if (tableSummary) {
        tableSummary.innerText = `2 tác vụ · Chu kỳ ${effInterval}m (${isAccOverridden ? 'Tài khoản' : 'Profile'})`;
      }
    }

    function saveProfileScheduleOverride() {
      const interval = parseInt(document.getElementById('prof-override-interval-input')?.value || '60', 10);
      AOZ_SCHEDULE_STATE.profile.interval = interval;
      AOZ_SCHEDULE_STATE.profile.isOverridden = true;
      syncAllScheduleDisplays();
      closeModal('modal-profile-schedule');
      showToast(`Đã lưu lịch riêng cho Profile (${interval} phút)!`);
    }

    function restoreProfileScheduleToDefault() {
      AOZ_SCHEDULE_STATE.profile.isOverridden = false;
      AOZ_SCHEDULE_STATE.profile.interval = 29;
      syncAllScheduleDisplays();
      closeModal('modal-profile-schedule');
      showToast('Đã khôi phục lập lịch mặc định từ Kịch bản gốc (29 phút)!');
    }

    function addScriptToProfileDefault() {
      const sel = document.getElementById('select-profile-script');
      const scriptName = sel.value;
      const list = document.getElementById('profile-default-scripts-list');
      const item = document.createElement('div');
      item.className = 'card-elevated profile-script-item';
      item.draggable = true;
      item.setAttribute('data-script-name', scriptName);
      item.style.cssText = 'padding: 10px 14px; display: flex; justify-content: space-between; align-items: center;';
      item.innerHTML = `
        <div style="display: flex; align-items: center; gap: 10px;">
          <span class="drag-handle" title="Kéo để đổi thứ tự ưu tiên">⋮⋮</span>
          <span class="prof-script-num" style="font-weight: 700; color: var(--text-muted); font-size: 12px; min-width: 16px;">0.</span>
          <div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <span style="font-weight: 600; cursor: pointer;" onclick="openProfileScheduleModal('${scriptName}')">${scriptName}</span>
              <span class="badge badge-success">Kế thừa Kịch bản</span>
              <span class="badge badge-neutral">Chu kỳ 30m</span>
            </div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">Tự động có hiệu lực trên mọi Tài khoản thuộc Profile</div>
          </div>
        </div>
        <div style="display: flex; gap: 6px;">
          <button class="btn btn-secondary btn-sm" onclick="openProfileScheduleModal('${scriptName}')">Tùy chỉnh</button>
          <button class="btn btn-danger btn-sm" onclick="confirmRemoveProfileScript('${scriptName}', this.closest('.profile-script-item'))">✕ Gỡ</button>
        </div>
      `;
      list.appendChild(item);
      initDragDrop('profile-default-scripts-list', '.profile-script-item', renumberProfileScripts);
      renumberProfileScripts();
      closeModal('modal-add-profile-default-script');
      showToast(`Đã gán '${scriptName}' làm kịch bản mặc định cho Profile!`);
    }

    /* ── SECTION 1: STORED TASK STATES ON SCRIPT OFF/ON ── */
    const storedAccountTaskStates = {
      'Daily Farm': {
        'harvest': true,
        'army': false, // starts OFF in demo (Case C)
        'gather': true,
        'help': true
      },
      'Chu kỳ Đêm': {
        'bio': true,
        'heal': true
      },
      'Thu gom viễn chinh': {
        'gather': true
      }
    };

    function onAccountTaskToggle(scriptName, taskKey, isChecked) {
      if (!storedAccountTaskStates[scriptName]) storedAccountTaskStates[scriptName] = {};
      storedAccountTaskStates[scriptName][taskKey] = isChecked;
      showToast(`Đã ${isChecked ? 'BẬT' : 'TẮT'} tác vụ '${taskKey}' trong '${scriptName}'!`);
    }

    // SECTION 1 & 2: SCRIPT OFF AUTO COLLAPSE, PRESERVES TASK STATES
    function toggleScriptOnOff(checkbox, scriptName) {
      const isScriptOn = checkbox.checked;
      const scriptItem = checkbox.closest('.acc-script-item');
      if (!scriptItem) return;

      const tasksContainer = scriptItem.querySelector('.acc-script-tasks-container');

      if (!isScriptOn) {
        // Script turned OFF:
        scriptItem.classList.add('script-disabled');
        if (tasksContainer) tasksContainer.style.display = 'none'; // Auto collapse immediately
        showToast(`Đã TẮT Kịch bản '${scriptName}'! Tác vụ tạm ngưng runtime, nhưng trạng thái đã lưu được bảo toàn.`);
      } else {
        // Script turned ON:
        scriptItem.classList.remove('script-disabled');
        // Restore exact task checkbox states from storedAccountTaskStates
        if (tasksContainer && storedAccountTaskStates[scriptName]) {
          const rows = tasksContainer.querySelectorAll('.acc-task-row');
          rows.forEach(r => {
            const cb = r.querySelector('input[type="checkbox"]');
            // Find which task key this row belongs to
            const onclickAttr = r.getAttribute('onclick') || '';
            let key = null;
            if (onclickAttr.includes("'harvest'")) key = 'harvest';
            else if (onclickAttr.includes("'army'")) key = 'army';
            else if (onclickAttr.includes("'gather'")) key = 'gather';
            else if (onclickAttr.includes("'help'")) key = 'help';
            else if (onclickAttr.includes("'bio'")) key = 'bio';
            else if (onclickAttr.includes("'heal'")) key = 'heal';

            if (cb && key && storedAccountTaskStates[scriptName][key] !== undefined) {
              cb.checked = storedAccountTaskStates[scriptName][key];
            }
          });
        }
        // Expand the script (Accordion rule applies: close others)
        document.querySelectorAll('.acc-script-item').forEach(item => {
          if (item !== scriptItem) {
            item.classList.remove('selected');
            const tc = item.querySelector('.acc-script-tasks-container');
            if (tc) tc.style.display = 'none';
          }
        });
        scriptItem.classList.add('selected');
        if (tasksContainer) tasksContainer.style.display = 'flex';
        showToast(`Đã BẬT Kịch bản '${scriptName}'! Đã khôi phục chính xác trạng thái từng tác vụ trước đó.`);
      }
    }

    /* ── SECTION 2 & 3: ACCORDION RULE (CHỈ 1 SCRIPT EXPAND) & FOCUS RULE ── */
    function selectScriptInOverrideCol3(scriptName, badgeText, interval, headerEl) {
      const clickedItem = headerEl ? headerEl.closest('.acc-script-item') : null;
      if (!clickedItem) return;

      // Check if script is disabled
      const cb = clickedItem.querySelector('.acc-script-header input[type="checkbox"]');
      if (cb && !cb.checked) {
        showToast('Kịch bản đang Tắt. Bật kịch bản để cấu hình tác vụ.');
        return;
      }

      // SECTION 2: ACCORDION RULE - Collapse all other scripts, expand this script only
      document.querySelectorAll('.acc-script-item').forEach(item => {
        if (item === clickedItem) {
          item.classList.add('selected');
          const tc = item.querySelector('.acc-script-tasks-container');
          if (tc) tc.style.display = 'flex';
        } else {
          item.classList.remove('selected');
          const tc = item.querySelector('.acc-script-tasks-container');
          if (tc) tc.style.display = 'none';
        }
      });

      // SECTION 3: FOCUS SCRIPT IN COLUMN 3
      document.getElementById('col3-script-settings').style.display = 'flex';
      document.getElementById('col3-task-settings').style.display = 'none';

      document.getElementById('col3-script-name').innerText = scriptName;
      document.getElementById('col3-script-badge').innerText = badgeText;
      document.getElementById('col3-script-badge').className = badgeText.includes('riêng') || badgeText.includes('Account') ? 'badge badge-warning' : 'badge badge-success';
    }

    function selectTaskInOverrideCol3(taskKey, taskName, rowEl) {
      event.stopPropagation();

      // Ensure parent script remains expanded
      const parentScript = rowEl.closest('.acc-script-item');
      if (parentScript) {
        parentScript.classList.add('selected');
        const tc = parentScript.querySelector('.acc-script-tasks-container');
        if (tc) tc.style.display = 'flex';
      }

      // SECTION 3: Task Focus
      document.querySelectorAll('.acc-task-row').forEach(el => el.classList.remove('selected'));
      rowEl.classList.add('selected');

      // Show task settings panel in Col 3
      document.getElementById('col3-script-settings').style.display = 'none';
      document.getElementById('col3-task-settings').style.display = 'flex';

      document.getElementById('col3-task-name').innerText = taskName;

      // Show corresponding real audited schema form container
      const forms = ['army', 'harvest', 'gather', 'help'];
      forms.forEach(f => {
        const el = document.getElementById(`col3-form-${f}`);
        if (el) el.style.display = (f === taskKey) ? 'flex' : 'none';
      });
      const gen = document.getElementById('col3-form-generic');
      if (gen) gen.style.display = forms.includes(taskKey) ? 'none' : 'block';
    }

    /* ── SECTION 6: CUSTOM SCHEDULE MODE (HIDES INHERITED SUMMARY) ── */
    function enableCustomSchedule() {
      // Hide inherited summary, show schedule editor
      document.getElementById('col3-inherited-summary').style.display = 'none';
      document.getElementById('col3-custom-schedule-editor').style.display = 'flex';
    }

    function revertCustomSchedule() {
      const curAcc = AOZ_SCHEDULE_STATE.currentAccount;
      if (AOZ_SCHEDULE_STATE.accounts[curAcc]) {
        AOZ_SCHEDULE_STATE.accounts[curAcc].isOverridden = false;
      }
      document.getElementById('col3-custom-schedule-editor').style.display = 'none';
      document.getElementById('col3-inherited-summary').style.display = 'flex';
      syncAllScheduleDisplays();
      showToast('Đã khôi phục lập lịch kế thừa từ Profile!');
    }

    function closeCustomScheduleEditor() {
      document.getElementById('col3-custom-schedule-editor').style.display = 'none';
      document.getElementById('col3-inherited-summary').style.display = 'flex';
    }

    function saveCustomSchedule() {
      const interval = parseInt(document.getElementById('input-override-interval')?.value || '120', 10);
      const curAcc = AOZ_SCHEDULE_STATE.currentAccount;
      if (!AOZ_SCHEDULE_STATE.accounts[curAcc]) {
        AOZ_SCHEDULE_STATE.accounts[curAcc] = { isOverridden: true, interval: interval, jitter: 5 };
      } else {
        AOZ_SCHEDULE_STATE.accounts[curAcc].interval = interval;
        AOZ_SCHEDULE_STATE.accounts[curAcc].isOverridden = true;
      }
      document.getElementById('col3-custom-schedule-editor').style.display = 'none';
      document.getElementById('col3-inherited-summary').style.display = 'flex';
      syncAllScheduleDisplays();
      showToast(`Đã lưu lịch riêng tài khoản: Chu kỳ ${interval} phút!`);
    }

    function resetScriptToProfile() {
      revertCustomSchedule();
    }

    function resetScriptToDefault() {
      revertCustomSchedule();
      document.getElementById('col3-sched-summary-text').innerText = 'Chu kỳ 29 phút (±5m)';
      showToast('Đã khôi phục lập lịch mặc định từ Kịch bản gốc (29 phút)!');
    }

    // Task settings col3 save handled authoritatively by window.AOZApp.saveTaskSettingsCol3

    function closeTaskSettingsCol3() {
      document.getElementById('col3-task-settings').style.display = 'none';
      document.getElementById('col3-script-settings').style.display = 'flex';
    }

    function resetTaskToDefault() {
      const armyLvl = document.getElementById('col3-army-level');
      if (armyLvl) armyLvl.value = '1';
      showToast('Đã khôi phục tham số tác vụ về mặc định!');
    }

    function renumberAccountScripts() {
      const items = document.querySelectorAll('#account-effective-scripts-list .acc-script-item');
      items.forEach((item, idx) => {
        const num = item.querySelector('.acc-script-num');
        if (num) num.innerText = `${idx + 1}.`;
      });
    }

    function openOverrideModal(profileName, targetAccount) {
      document.getElementById('modal-profile-name').innerText = profileName;
      switchAccountInOverride(targetAccount || 'Farm_A01');
      openModal('modal-override');
    }

    function switchAccountInOverride(accName) {
      AOZ_SCHEDULE_STATE.currentAccount = accName;
      document.querySelectorAll('#modal-override .profile-card-item').forEach(el => el.classList.remove('selected'));
      
      const isA01 = (accName === 'Farm_A01');
      const itemEl = document.getElementById(isA01 ? 'acc-cfg-item-A01' : 'acc-cfg-item-A02');
      if (itemEl) itemEl.classList.add('selected');

      const accData = AOZ_SCHEDULE_STATE.accounts[accName] || { isOverridden: false, interval: 60 };
      if (accData.isOverridden) {
        enableCustomSchedule();
        const inp = document.getElementById('input-override-interval');
        if (inp) inp.value = accData.interval;
      } else {
        closeCustomScheduleEditor();
      }

      selectScriptInOverrideCol3('Daily Farm', accData.isOverridden ? 'Riêng tài khoản' : 'Kế thừa Profile', accData.interval, document.querySelector('#acc-script-1 .acc-script-header'));
      syncAllScheduleDisplays();
    }

    function confirmDeleteScript(scriptName, el) {
      targetDeleteScriptEl = el || event.currentTarget.closest('.profile-card-item');
      document.getElementById('del-script-target-name').innerText = scriptName;
      openModal('modal-confirm-delete-script');
    }

    function executeDeleteScript() {
      if (targetDeleteScriptEl) {
        targetDeleteScriptEl.remove();
        targetDeleteScriptEl = null;
      }
      closeModal('modal-confirm-delete-script');
      showToast('Đã xóa vĩnh viễn Kịch bản!');
    }

    let targetRemoveProfScriptId = null;
    let targetRemoveProfScriptEl = null;
    function confirmRemoveProfileScript(scriptName, itemEl, scriptId) {
      targetRemoveProfScriptEl = itemEl || (window.event && window.event.currentTarget ? window.event.currentTarget.closest('.profile-script-item') : null);
      targetRemoveProfScriptId = scriptId || (targetRemoveProfScriptEl ? targetRemoveProfScriptEl.getAttribute('data-script-id') : null);
      const nameEl = document.getElementById('remove-prof-script-target-name');
      if (nameEl) nameEl.innerText = scriptName || 'Kịch bản';
      openModal('modal-confirm-remove-profile-script');
    }

    function executeRemoveProfileScript() {
      const profileId = (window.AOZApp ? window.AOZApp.selectedProfileId : null);
      const scriptId = targetRemoveProfScriptId || (targetRemoveProfScriptEl ? targetRemoveProfScriptEl.getAttribute('data-script-id') : null);

      if (profileId && scriptId && window.AOZApp && window.AOZApp.bridges && window.AOZApp.bridges.profile_bridge && typeof window.AOZApp.bridges.profile_bridge.removeProfileScriptSafe === 'function') {
        window.AOZApp.bridges.profile_bridge.removeProfileScriptSafe(profileId, scriptId, (resJson) => {
          try {
            const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
            if (window.AOZApp && typeof window.AOZApp.handleDeleteResult === 'function') {
              window.AOZApp.handleDeleteResult(res, () => {
                if (window.AOZApp.selectedProfileId) {
                  window.AOZApp.selectProfile(window.AOZApp.selectedProfileId);
                }
              });
            }
          } catch (e) {
            console.error('[executeRemoveProfileScript] Error:', e);
          }
        });
      } else {
        if (targetRemoveProfScriptEl) {
          targetRemoveProfScriptEl.remove();
          renumberProfileScripts();
        }
        showToast('Đã gỡ kịch bản khỏi Profile!');
      }

      targetRemoveProfScriptEl = null;
      targetRemoveProfScriptId = null;
      closeModal('modal-confirm-remove-profile-script');
    }

    /* ── DRAG & DROP ENGINE ── */
    function initDragDrop(containerId, itemSelector, onReorder) {
      const container = document.getElementById(containerId);
      if (!container) return;

      container.querySelectorAll(itemSelector).forEach(item => {
        item.addEventListener('dragstart', e => {
          item.classList.add('dragging');
          e.dataTransfer.effectAllowed = 'move';
        });

        item.addEventListener('dragend', () => {
          item.classList.remove('dragging');
          if (onReorder) onReorder();
        });
      });

      container.addEventListener('dragover', e => {
        e.preventDefault();
        const afterElement = getDragAfterElement(container, itemSelector, e.clientY);
        const draggable = container.querySelector('.dragging');
        if (!draggable) return;
        if (afterElement == null) {
          container.appendChild(draggable);
        } else {
          container.insertBefore(draggable, afterElement);
        }
      });
    }

    function getDragAfterElement(container, itemSelector, y) {
      const draggableElements = [...container.querySelectorAll(`${itemSelector}:not(.dragging)`)];
      return draggableElements.reduce((closest, child) => {
        const box = child.getBoundingClientRect();
        const offset = y - box.top - box.height / 2;
        if (offset < 0 && offset > closest.offset) {
          return { offset: offset, element: child };
        } else {
          return closest;
        }
      }, { offset: Number.NEGATIVE_INFINITY }).element;
    }

    /* ── OTHER MODALS (V4 PRESERVED) ── */
    function openDuplicateScriptModal() { openModal('modal-duplicate-script'); }
    function openApplyScriptModal(scriptId) {
      if (window.AOZApp && typeof window.AOZApp.openApplyScriptModal === 'function') {
        window.AOZApp.openApplyScriptModal(scriptId);
      } else {
        openModal('modal-apply-script');
      }
    }

    function filterApplyHierarchy(val) {
      if (window.AOZApp && typeof window.AOZApp.filterApplyHierarchy === 'function') {
        window.AOZApp.filterApplyHierarchy(val);
      }
    }

    function filterApplyKind(kind) {
      if (window.AOZApp && typeof window.AOZApp.filterApplyKind === 'function') {
        window.AOZApp.filterApplyKind(kind);
      }
    }

    function selectAllApplyTargets(selectAll) {
      if (window.AOZApp && typeof window.AOZApp.selectAllApplyTargets === 'function') {
        window.AOZApp.selectAllApplyTargets(selectAll);
      }
    }

    function executeApplyScript() {
      if (window.AOZApp && typeof window.AOZApp.executeApplyScript === 'function') {
        window.AOZApp.executeApplyScript();
      } else {
        closeModal('modal-apply-script');
        showToast('Đã áp dụng kịch bản thành công!');
      }
    }
    function openCloneLDPlayerModal(name) {
      document.getElementById('clone-src-title').innerText = name;
      openModal('modal-clone-ldplayer');
    }
    function executeCloneLDPlayer() {
      closeModal('modal-clone-ldplayer');
      showToast('Đã yêu cầu LDConsole nhân bản instance LDPlayer thật trên Windows...');
    }
    function filterLogs(k) {
      document.querySelectorAll('#log-table-element tbody tr').forEach(r => {
        r.style.display = r.innerText.toLowerCase().includes(k.toLowerCase()) ? '' : 'none';
      });
    }
    function filterLogLevel(lvl) {
      document.querySelectorAll('#log-table-element tbody tr').forEach(r => {
        r.style.display = (lvl === 'ALL' || r.innerText.includes(lvl)) ? '' : 'none';
      });
    }
    function clearLogsTable() {
      document.querySelector('#log-table-element tbody').innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 20px;">Nhật ký trống</td></tr>';
      showToast('Đã xóa trắng nhật ký');
    }
    function triggerRunAll() {
      showToast('Đang phát lệnh khởi động các Profile sẵn sàng...');
    }
    function addScriptToAccountOnly() {
      closeModal('modal-add-account-only-script');
      showToast('Đã gán thêm kịch bản riêng cho tài khoản!');
    }

    // Startup bootstrap
    
    /* ════════════════════════════════════════════════════════════════════════ */
    /* V4.6 INTERACTION RECOVERY & FULL COMPONENT IMPLEMENTATION                */
    /* ════════════════════════════════════════════════════════════════════════ */

    /* ── 1. DEVICE SCREEN VIEWER (LDPLAYER & PHONE FARM) ── */
    function openDeviceScreenViewer(profileName) {
      const currentProfile = profileName || (document.getElementById('detail-profile-name') ? document.getElementById('detail-profile-name').innerText : 'Farm_1');
      const typeBadge = document.getElementById('detail-profile-type-badge');
      const isPhone = typeBadge && typeBadge.innerText.includes('PHONE');

      const titleEl = document.getElementById('viewer-profile-title');
      const fpsEl = document.getElementById('viewer-fps');
      const resEl = document.getElementById('viewer-render-res');
      const adbEl = document.getElementById('viewer-adb-status');
      const modeEl = document.getElementById('viewer-stream-mode');
      const badgeEl = document.getElementById('viewer-status-badge');

      if (isPhone) {
        if (titleEl) titleEl.innerText = `Thiết bị: ${currentProfile} · Phone Farm USB (ADB Serial: 988b19283a)`;
        if (fpsEl) fpsEl.innerText = 'FPS: 60';
        if (resEl) resEl.innerText = 'STREAM: 1080x2400';
        if (adbEl) adbEl.innerText = 'ADB: Port 5038';
        if (modeEl) modeEl.innerText = '● Đang truyền hình ảnh thời gian thực qua DeviceViewerService';
        if (badgeEl) badgeEl.innerHTML = '<span class="status-dot green"></span>Đang truyền hình ảnh';
      } else {
        if (titleEl) titleEl.innerText = `Profile: ${currentProfile} · LDPlayer 9 (400×652 px)`;
        if (fpsEl) fpsEl.innerText = 'FPS: 30';
        if (resEl) resEl.innerText = 'RENDER: 400x652';
        if (adbEl) adbEl.innerText = 'ADB: OK';
        if (modeEl) modeEl.innerText = '● Đang theo dõi thời gian thực qua RenderWindow';
        if (badgeEl) badgeEl.innerHTML = '<span class="status-dot green"></span>Đang hiển thị';
      }

      const activeBox = document.getElementById('viewer-active-container');
      const unavailBox = document.getElementById('viewer-unavailable-container');
      if (activeBox) activeBox.style.display = 'block';
      if (unavailBox) unavailBox.style.display = 'none';

      openModal('modal-device-screen-viewer');
    }

    function closeDeviceScreenViewer() {
      closeModal('modal-device-screen-viewer');
    }

    function toggleViewerAvailability() {
      const activeBox = document.getElementById('viewer-active-container');
      const unavailBox = document.getElementById('viewer-unavailable-container');
      const badgeEl = document.getElementById('viewer-status-badge');

      if (activeBox && activeBox.style.display !== 'none') {
        activeBox.style.display = 'none';
        if (unavailBox) unavailBox.style.display = 'block';
        if (badgeEl) {
          badgeEl.className = 'badge badge-danger';
          badgeEl.innerHTML = '<span class="status-dot red"></span>Không khả dụng';
        }
        showToast('Đã chuyển mô phỏng: Thiết bị không khả dụng / Mất kết nối');
      } else {
        if (activeBox) activeBox.style.display = 'block';
        if (unavailBox) unavailBox.style.display = 'none';
        if (badgeEl) {
          badgeEl.className = 'badge badge-success';
          badgeEl.innerHTML = '<span class="status-dot green"></span>Đang hiển thị';
        }
        showToast('Đã chuyển mô phỏng: Thiết bị sẵn sàng kết nối');
      }
    }

    /* ── 2. CONNECTION TEST (REPEATABLE, WITH FEEDBACK STATE) ── */
    let isTestingConnection = false;
    function runConnectionTest() {
      if (isTestingConnection) return;
      isTestingConnection = true;

      const btn = document.getElementById('btn-check-conn') || (window.event && window.event.currentTarget);
      const badge = document.getElementById('detail-profile-badge');
      const profName = document.getElementById('detail-profile-name') ? document.getElementById('detail-profile-name').innerText : 'Farm_1';

      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span>⏳ Đang kiểm tra...</span>';
      }
      if (badge) {
        badge.className = 'badge badge-warning';
        badge.innerHTML = '<span class="status-dot orange"></span>Đang kiểm tra...';
      }

      showToast(`Đang kiểm tra 5 điểm kết nối cho '${profName}'...`);

      setTimeout(() => {
        isTestingConnection = false;
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = `<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg><span>Kiểm tra kết nối</span>`;
        }
        if (badge) {
          badge.className = 'badge badge-success';
          badge.innerHTML = '<span class="status-dot green"></span>Sẵn sàng';
        }
        showToast(`Kiểm tra thành công: Profile '${profName}' Sẵn sàng · ADB & HWND OK (Vừa xong)`);
      }, 600);
    }

    /* ── 3. DUPLICATE SCRIPT MODAL & ACTIONS (V4.6 COMPACT ROWS, DRAFT EXCLUSION, SEARCH) ── */
    /* ── 3. DUPLICATE SCRIPT MODAL & ACTIONS (V4.6 COMPACT ROWS, DRAFT EXCLUSION, SEARCH) ── */
    const CANONICAL_AOZ_TASKS = [
      { key: 'city_harvest_task', alias: 'harvest', name: 'Thu hoạch tài nguyên thành phố', desc: 'Thu hoạch vàng, dầu, lương thực tự động trong thành phố thông qua cơ chế lắc màn hình.' },
      { key: 'alliance_help_task', alias: 'help', name: 'Trợ giúp liên minh', desc: 'Tự động bấm trợ giúp đồng đội trong liên minh khi có thông báo trợ giúp.' },
      { key: 'alliance_tech_task', alias: 'tech', name: 'Đóng góp khoa học liên minh', desc: 'Đóng góp tài nguyên vào công nghệ liên minh đang được đề xuất.' },
      { key: 'bio_exploration_task', alias: 'bio', name: 'Khám phá sinh hóa', desc: 'Tự động khám phá mỏ hóa sinh trong Trung tâm sinh hóa, quét và khai thác tài nguyên.' },
      { key: 'commander_skill_task', alias: 'skill', name: 'Kỹ năng chỉ huy', desc: 'Kích hoạt kỹ năng chỉ huy (thu hoạch nhanh hoặc kỹ năng chiến đấu) khi hồi chiêu.' },
      { key: 'daily_login_task', alias: 'daily', name: 'Phần thưởng đăng nhập', desc: 'Nhận phần thưởng đăng nhập mỗi ngày và an toàn đóng các popup sự kiện / quảng cáo.' },
      { key: 'officer_recruit_task', alias: 'officer', name: 'Chiêu mộ sĩ quan', desc: 'Chiêu mộ sĩ quan miễn phí (Thường và Cao cấp) theo thời gian hồi.' },
      { key: 'wounded_healing_task', alias: 'healing', name: 'Chữa trị thương binh', desc: 'Thu thập quân đã hồi phục và bắt đầu chữa trị thương binh trong bệnh viện.' },
      { key: 'army_task', alias: 'army', name: 'Huấn luyện quân đội', desc: 'Tự động thu hoạch và huấn luyện bộ binh, cơ giới, xạ thủ trong các trại lính.' },
      { key: 'gather_task', alias: 'gather', name: 'Thu thập tài nguyên', desc: 'Tìm kiếm và xuất quân thu thập quặng, dầu, lương thực trên bản đồ thế giới.' },
      { key: 'monster_task', alias: 'monster', name: 'Đánh quái dã ngoại', desc: 'Tìm kiếm quái vật dã ngoại theo cấp độ chỉ định và xuất quân tiêu diệt.' },
      { key: 'quest_task', alias: 'quest', name: 'Nhiệm vụ hàng ngày', desc: 'Nhận thưởng hoàn thành các nhiệm vụ cốt truyện, nhiệm vụ ngày và rương năng động.' },
      { key: 'read_email_task', alias: 'email', name: 'Đọc thư & nhận quà', desc: 'Mở hộp thư, đọc thư hệ thống và nhận nhanh các phần thưởng đính kèm.' }
    ];

    function resolveTaskMetadata(taskIdentifier) {
      if (!taskIdentifier) return { name: '', desc: '', key: '' };
      const raw = typeof taskIdentifier === 'string' ? taskIdentifier : (taskIdentifier.task_key || taskIdentifier.key || taskIdentifier.id || '');
      
      let normKey = raw;
      if (window.AOZApp && typeof window.AOZApp.normalizeTaskKey === 'function') {
        normKey = window.AOZApp.normalizeTaskKey(raw);
      }

      // Check window.AOZApp.availableTasks
      if (window.AOZApp && Array.isArray(window.AOZApp.availableTasks)) {
        const m = window.AOZApp.availableTasks.find(it => it.key === normKey || it.key === raw);
        if (m) {
          return {
            key: m.key,
            name: m.display_name || m.name_vi || m.name || m.title || raw,
            desc: m.description_vi || m.description_en || m.desc || ''
          };
        }
      }

      // Check CANONICAL_AOZ_TASKS
      const c = CANONICAL_AOZ_TASKS.find(t => t.key === normKey || t.key === raw || t.alias === raw || t.alias === normKey);
      if (c) {
        return {
          key: c.key,
          name: c.name,
          desc: c.desc || ''
        };
      }

      return { key: raw, name: raw, desc: '' };
    }

    function openDuplicateScriptModal() {
      const titleEl = document.getElementById('studio-script-title');
      const currentScriptName = titleEl ? titleEl.innerText.replace(/^Kịch bản:\s*/, '').trim() : 'Daily Farm';
      
      const nameInput = document.getElementById('dup-script-name');
      if (nameInput) nameInput.value = `${currentScriptName} - Bản sao`;

      const errorMsg = document.getElementById('dup-error-msg');
      if (errorMsg) {
        errorMsg.innerText = '';
        errorMsg.style.display = 'none';
      }

      const searchInput = document.getElementById('dup-search-task-input');
      if (searchInput) searchInput.value = '';

      // Copy current sequence tasks into dup modal container as compact rows
      const dupContainer = document.getElementById('dup-tasks-container');
      const studioTasks = document.querySelectorAll('#studio-sequence-list .task-row');
      if (dupContainer) {
        dupContainer.innerHTML = '';
        studioTasks.forEach(st => {
          const taskId = st.getAttribute('data-task-key') || st.getAttribute('data-task-id') || 'task';
          const resolved = resolveTaskMetadata(taskId);
          let taskTitle = resolved.name;
          let taskDesc = resolved.desc;

          // If resolved was just the raw ID, fallback to DOM content if available
          if (taskTitle === taskId) {
            const domTitle = st.querySelector('.task-header-row .task-icon-box + div > div:first-child') || st.querySelector('.task-header-row div > div:first-child');
            const domDesc = st.querySelector('.task-header-row .task-icon-box + div > div:last-child');
            if (domTitle && domTitle.innerText.trim()) {
              taskTitle = domTitle.innerText.trim();
            }
            if (domDesc && domDesc !== domTitle && domDesc.innerText.trim()) {
              taskDesc = domDesc.innerText.trim();
            }
          }

          const row = document.createElement('div');
          row.className = 'dup-task-row';
          row.draggable = true;
          row.setAttribute('data-task-key', taskId);
          row.innerHTML = `
            <input type="checkbox" checked onchange="onDupTaskToggle(this)">
            <span class="drag-handle" title="Kéo để đổi thứ tự">⋮⋮</span>
            <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center;">
              <span class="dup-task-title">${taskTitle}</span>
              ${taskDesc ? `<span class="dup-task-desc">${taskDesc}</span>` : ''}
            </div>
          `;
          dupContainer.appendChild(row);
        });

        initDragDrop('dup-tasks-container', '.dup-task-row', checkDupGatherPresence);
      }

      // Populate available tasks (excluding tasks already in draft)
      renderDupAvailableTasks();

      checkDupGatherPresence();
      openModal('modal-duplicate-script');
    }

    function onDupTaskToggle(cb) {
      const row = cb.closest('.dup-task-row');
      if (row) {
        if (cb.checked) {
          row.classList.remove('unchecked');
        } else {
          row.classList.add('unchecked');
        }
      }
      checkDupGatherPresence();
    }

    function renderDupAvailableTasks() {
      const select = document.getElementById('dup-add-task-select');
      const searchInput = document.getElementById('dup-search-task-input');
      const countEl = document.getElementById('dup-available-count');
      const addBtn = document.getElementById('btn-add-dup-task');
      if (!select) return;

      const query = searchInput ? searchInput.value.toLowerCase().trim() : '';

      // Get keys of tasks currently in the draft (both raw and canonical)
      const currentKeys = new Set();
      document.querySelectorAll('#dup-tasks-container .dup-task-row').forEach(row => {
        const k = row.getAttribute('data-task-key');
        if (k) {
          currentKeys.add(k);
          const r = resolveTaskMetadata(k);
          if (r.key) currentKeys.add(r.key);
        }
        const title = row.querySelector('.dup-task-title');
        if (title) {
          CANONICAL_AOZ_TASKS.forEach(t => {
            if (title.innerText.includes(t.name)) {
              currentKeys.add(t.key);
              if (t.alias) currentKeys.add(t.alias);
            }
          });
        }
      });

      // Filter available tasks from authoritative catalog if available, or CANONICAL_AOZ_TASKS
      const catalog = (window.AOZApp && Array.isArray(window.AOZApp.availableTasks) && window.AOZApp.availableTasks.length > 0)
        ? window.AOZApp.availableTasks.map(t => ({
            key: t.key,
            name: t.display_name || t.name_vi || t.name,
            desc: t.description_vi || t.description_en || t.desc || ''
          }))
        : CANONICAL_AOZ_TASKS;

      const available = catalog.filter(t => {
        const notInDraft = !currentKeys.has(t.key) && (!t.alias || !currentKeys.has(t.alias));
        const matchesSearch = !query || t.name.toLowerCase().includes(query) || t.key.toLowerCase().includes(query);
        return notInDraft && matchesSearch;
      });

      select.innerHTML = '';
      if (available.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.text = currentKeys.size >= catalog.length ? `-- Đã có đủ ${catalog.length} tác vụ trong bản sao --` : '-- Không tìm thấy tác vụ phù hợp --';
        select.appendChild(opt);
        if (addBtn) addBtn.disabled = true;
      } else {
        const defaultOpt = document.createElement('option');
        defaultOpt.value = '';
        defaultOpt.text = `-- Chọn tác vụ cần thêm (${available.length}) --`;
        select.appendChild(defaultOpt);
        available.forEach(t => {
          const opt = document.createElement('option');
          opt.value = t.key;
          opt.setAttribute('data-name', t.name);
          opt.text = t.name;
          select.appendChild(opt);
        });
        if (addBtn) addBtn.disabled = false;
      }

      if (countEl) {
        countEl.innerText = `Còn ${available.length} tác vụ khả dụng`;
      }
    }

    function filterDupAvailableTasks() {
      renderDupAvailableTasks();
    }

    function addDupTaskFromSelect() {
      const select = document.getElementById('dup-add-task-select');
      if (!select || !select.value) {
        showToast('Vui lòng chọn tác vụ cần thêm');
        return;
      }
      const selectedOption = select.options[select.selectedIndex];
      const taskId = select.value;
      const resolved = resolveTaskMetadata(taskId);
      let taskName = selectedOption.getAttribute('data-name') || selectedOption.text || resolved.name;
      let taskDesc = resolved.desc;

      const dupContainer = document.getElementById('dup-tasks-container');
      if (dupContainer) {
        const row = document.createElement('div');
        row.className = 'dup-task-row';
        row.draggable = true;
        row.setAttribute('data-task-key', taskId);
        row.innerHTML = `
          <input type="checkbox" checked onchange="onDupTaskToggle(this)">
          <span class="drag-handle" title="Kéo để đổi thứ tự">⋮⋮</span>
          <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center;">
            <span class="dup-task-title">${taskName}</span>
            ${taskDesc ? `<span class="dup-task-desc">${taskDesc}</span>` : ''}
          </div>
        `;

        row.addEventListener('dragstart', e => {
          row.classList.add('dragging');
          e.dataTransfer.effectAllowed = 'move';
        });
        row.addEventListener('dragend', () => {
          row.classList.remove('dragging');
          checkDupGatherPresence();
        });

        dupContainer.appendChild(row);
      }

      // Re-render available tasks dropdown so added task is removed
      renderDupAvailableTasks();
      checkDupGatherPresence();
      showToast(`Đã thêm '${taskName}' vào bản sao kịch bản`);
    }

    function checkDupGatherPresence() {
      const dupRows = document.querySelectorAll('#dup-tasks-container .dup-task-row');
      const checkedTasks = [];
      dupRows.forEach(r => {
        const cb = r.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) {
          const key = r.getAttribute('data-task-key') || '';
          checkedTasks.push({ task_key: key, enabled: true });
        }
      });

      if (window.ScheduleEditor && typeof window.ScheduleEditor.updateAvailability === 'function') {
        return window.ScheduleEditor.updateAvailability('dup', checkedTasks, false);
      }

      let hasGather = checkedTasks.some(t => isGatherTask(t));
      const radioGather = document.getElementById('dup-radio-gather');
      const optGather = document.getElementById('dup-opt-gather');
      const subtextGather = document.getElementById('dup-gather-subtext');

      if (hasGather) {
        if (radioGather) radioGather.disabled = false;
        if (optGather) optGather.style.opacity = '1';
        if (subtextGather) subtextGather.innerText = 'Đánh thức và chạy lại khi đoàn quân về thành';
      } else {
        if (radioGather) radioGather.disabled = true;
        if (optGather) optGather.style.opacity = '0.45';
        if (subtextGather) subtextGather.innerText = 'Chỉ khả dụng khi kịch bản có tác vụ thu gom ngoài thành';
        if (radioGather && radioGather.checked) {
          const radioInterval = document.getElementById('dup-radio-interval');
          if (radioInterval) radioInterval.checked = true;
          onUnifiedScheduleChange('dup', 'INTERVAL');
        }
      }
    }

    function executeCreateDuplicateScript() {
      const nameInput = document.getElementById('dup-script-name');
      const errorMsg = document.getElementById('dup-error-msg');
      const name = nameInput ? nameInput.value.trim() : '';

      // 1. Validate name
      if (!name) {
        if (errorMsg) {
          errorMsg.innerText = 'Vui lòng nhập tên kịch bản mới.';
          errorMsg.style.display = 'block';
        }
        if (nameInput) nameInput.focus();
        return;
      }

      // Check duplicate name against existing scripts
      const existingTitles = [];
      document.querySelectorAll('#view-scripts .profile-card-item .profile-card-title').forEach(el => {
        existingTitles.push(el.innerText.trim().toLowerCase());
      });
      if (existingTitles.includes(name.toLowerCase())) {
        if (errorMsg) {
          errorMsg.innerText = 'Tên kịch bản đã tồn tại. Vui lòng chọn tên khác.';
          errorMsg.style.display = 'block';
        }
        if (nameInput) nameInput.focus();
        return;
      }

      // 2. Validate tasks (ONLY CHECKED TASKS ARE INCLUDED!)
      const dupRows = document.querySelectorAll('#dup-tasks-container .dup-task-row');
      const selectedTasks = [];
      dupRows.forEach(r => {
        const cb = r.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) {
          const key = r.getAttribute('data-task-key') || 'task';
          const title = (r.querySelector('.dup-task-title') ? r.querySelector('.dup-task-title').innerText.trim() : '');
          selectedTasks.push({ key, title });
        }
      });

      if (selectedTasks.length === 0) {
        if (errorMsg) {
          errorMsg.innerText = 'Kịch bản phải có ít nhất 1 tác vụ được chọn.';
          errorMsg.style.display = 'block';
        }
        return;
      }

      // 3. Validate schedule
      let selectedMode = 'INTERVAL';
      const radioGather = document.getElementById('dup-radio-gather');
      const radioCron = document.getElementById('dup-radio-cron');
      if (radioGather && radioGather.checked) {
        selectedMode = 'GATHER';
      } else if (radioCron && radioCron.checked) {
        selectedMode = 'CRON';
      }

      const hasGather = selectedTasks.some(t => t.key === 'gather' || t.title.includes('Thu gom') || t.title.includes('Gather'));

      if (selectedMode === 'GATHER' && !hasGather) {
        if (errorMsg) {
          errorMsg.innerText = "Chế độ Thu gom yêu cầu kịch bản phải có tác vụ 'Thu gom tài nguyên'.";
          errorMsg.style.display = 'block';
        }
        return;
      }

      if (selectedMode === 'CRON') {
        const pills = document.querySelectorAll('#dup-cron-pill-list .cron-pill');
        if (pills.length === 0) {
          if (errorMsg) {
            errorMsg.innerText = 'Vui lòng thêm ít nhất một mốc giờ thực thi.';
            errorMsg.style.display = 'block';
          }
          return;
        }
      }

      if (errorMsg) errorMsg.style.display = 'none';

      // 4. Create new independent script card in Studio
      let badgeLabel = 'INTERVAL';
      let metaText = `30 phút · ${selectedTasks.length} tác vụ`;
      if (selectedMode === 'GATHER') {
        badgeLabel = 'GATHER';
        metaText = `Theo thu gom · ${selectedTasks.length} tác vụ`;
      } else if (selectedMode === 'CRON') {
        badgeLabel = 'CRON';
        metaText = `Khung giờ cố định · ${selectedTasks.length} tác vụ`;
      }

      const card = document.createElement('div');
      card.className = 'profile-card-item';
      card.onclick = function() {
        selectScript(name, selectedMode, hasGather);
      };
      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: flex-start;">
          <div class="profile-card-title">${name}</div>
          <span class="badge ${selectedMode === 'GATHER' ? 'badge-info' : 'badge-neutral'}" style="font-size: 9.5px;">${badgeLabel}</span>
        </div>
        <div class="profile-card-meta">${metaText}</div>
      `;

      const scriptListContainer = document.querySelector('#view-scripts div[style*="overflow-y: auto"]');
      if (scriptListContainer) {
        scriptListContainer.appendChild(card);
      }

      // 5. Select newly created script in Studio
      selectScript(name, selectedMode, hasGather);

      // 6. Populate tasks in Studio sequence list
      const studioList = document.getElementById('studio-sequence-list');
      if (studioList) {
        studioList.innerHTML = '';
        selectedTasks.forEach(st => {
          addTaskToSequence(st.key, st.title, 'Tác vụ kế thừa');
        });
      }
      renumberStudioSequence();
      checkGatherTaskPresence();

      // Close modal and notify
      closeModal('modal-duplicate-script');
      showToast(`Đã tạo kịch bản mới '${name}' hoàn toàn độc lập!`);
    }

    /* ── 3.5 DELETE SAVED SCRIPT (STUDIO DESTRUCTIVE ACTION & IMPACT AWARENESS) ── */
    let targetDeleteScriptName = '';

    function getScriptUsageStats(scriptName) {
      let profileCount = 0;
      let accountCount = 0;

      document.querySelectorAll('#profile-default-scripts-list .profile-script-item').forEach(item => {
        const n = item.getAttribute('data-script-name') || item.innerText;
        if (n.includes(scriptName)) {
          profileCount++;
        }
      });

      document.querySelectorAll('#account-effective-scripts-list .acc-script-item').forEach(item => {
        const n = item.getAttribute('data-script-name') || item.innerText;
        if (n.includes(scriptName)) {
          accountCount++;
        }
      });

      // Default baseline Daily Farm impact
      if (scriptName === 'Daily Farm' && profileCount === 0) {
        profileCount = 2;
        accountCount = 5;
      }

      return {
        isAssigned: profileCount > 0 || accountCount > 0,
        profileCount,
        accountCount
      };
    }

    function confirmDeleteCurrentScript() {
      const titleEl = document.getElementById('studio-script-title');
      const scriptName = titleEl ? titleEl.innerText.replace(/^Kịch bản:\s*/, '').trim() : 'Daily Farm';
      targetDeleteScriptName = scriptName;

      const targetNameEl = document.getElementById('del-script-target-name');
      if (targetNameEl) targetNameEl.innerText = scriptName;

      const stats = getScriptUsageStats(scriptName);
      const impactBox = document.getElementById('del-script-impact-box');
      const impactText = document.getElementById('del-script-impact-text');
      const unassignedText = document.getElementById('del-script-unassigned-text');

      if (stats.isAssigned) {
        if (impactBox) impactBox.style.display = 'block';
        if (unassignedText) unassignedText.style.display = 'none';
        if (impactText) {
          impactText.innerHTML = `Đang áp dụng cho: <b>${stats.profileCount} Hồ sơ</b> · <b>${stats.accountCount} Tài khoản</b>`;
        }
      } else {
        if (impactBox) impactBox.style.display = 'none';
        if (unassignedText) unassignedText.style.display = 'block';
      }

      openModal('modal-confirm-delete-script');
    }

    function executeDeleteScript() {
      if (window.AOZApp && typeof window.AOZApp.executeDeleteScript === 'function') {
        window.AOZApp.executeDeleteScript();
        return;
      }

      const titleEl = document.getElementById('studio-script-title');
      const scriptName = targetDeleteScriptName || (titleEl ? titleEl.innerText.replace(/^Kịch bản:\s*/, '').trim() : 'Daily Farm');

      // 1. Remove from Studio left list
      document.querySelectorAll('#view-scripts .profile-card-item').forEach(card => {
        const t = card.querySelector('.profile-card-title');
        if (t && t.innerText.trim() === scriptName.trim()) {
          card.remove();
        }
      });

      // 2. Remove from Profile Default Scripts
      document.querySelectorAll('#profile-default-scripts-list .profile-script-item').forEach(item => {
        const n = item.getAttribute('data-script-name') || item.innerText;
        if (n.includes(scriptName)) {
          item.remove();
        }
      });
      renumberProfileScripts();

      // 3. Remove from Account Effective Scripts
      document.querySelectorAll('#account-effective-scripts-list .acc-script-item').forEach(item => {
        const n = item.getAttribute('data-script-name') || item.innerText;
        if (n.includes(scriptName)) {
          item.remove();
        }
      });
      renumberAccountScripts();

      // 4. Select next available script in Studio, or show empty state
      const remainingCards = document.querySelectorAll('#view-scripts .profile-card-item');
      if (remainingCards.length > 0) {
        const nextCard = remainingCards[0];
        const nextTitle = nextCard.querySelector('.profile-card-title') ? nextCard.querySelector('.profile-card-title').innerText.trim() : 'Kịch bản';
        selectScript(nextTitle, 'INTERVAL', false, nextCard);
      } else {
        if (titleEl) titleEl.innerText = "Chưa có kịch bản nào";
        const seqList = document.getElementById('studio-sequence-list');
        if (seqList) seqList.innerHTML = '<div style="padding: 30px; text-align: center; color: var(--text-muted); font-size: 13px;">Chưa có kịch bản nào được chọn.<br>Bấm "+ Tạo Kịch bản" bên trái để tạo kịch bản mới.</div>';
      }

      closeModal('modal-confirm-delete-script');
      showToast(`Đã xóa vĩnh viễn Kịch bản '${scriptName}' và gỡ khỏi các nơi áp dụng!`);
    }

    /* ── 4. CREATE NEW SCRIPT ── */
    function executeCreateNewScript() {
      const nameInp = document.getElementById('new-script-name-input');
      const schedSel = document.getElementById('new-script-sched-select');
      const name = (nameInp && nameInp.value.trim()) ? nameInp.value.trim() : 'Kịch bản Mới';
      const mode = schedSel ? schedSel.value : 'INTERVAL';

      const card = document.createElement('div');
      card.className = 'profile-card-item';
      card.onclick = function() {
        selectScript(name, mode, mode === 'GATHER');
      };
      card.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: flex-start;">
          <div class="profile-card-title">${name}</div>
          <span class="badge ${mode === 'GATHER' ? 'badge-info' : 'badge-neutral'}" style="font-size: 9.5px;">${mode}</span>
        </div>
        <div class="profile-card-meta">Mới tạo · 0 tác vụ</div>
      `;

      const scriptListContainer = document.querySelector('#view-scripts div[style*="overflow-y: auto"]');
      if (scriptListContainer) {
        scriptListContainer.appendChild(card);
      }

      if (nameInp) nameInp.value = '';
      selectScript(name, mode, mode === 'GATHER');
      closeModal('modal-create-script');
      showToast(`Đã tạo kịch bản mới '${name}'!`);
    }

    /* ── 5. REMOVE ACCOUNT SCRIPT ── */
    let targetRemoveAccScriptId = null;
    let targetRemoveAccId = null;
    let targetRemoveAccScriptEl = null;
    function confirmRemoveAccountScript(scriptName, itemEl, accountId, scriptId) {
      targetRemoveAccScriptEl = itemEl || (window.event && window.event.currentTarget ? window.event.currentTarget.closest('.acc-script-item') : null);
      targetRemoveAccScriptId = scriptId || (targetRemoveAccScriptEl ? targetRemoveAccScriptEl.getAttribute('data-script-id') : null);
      targetRemoveAccId = accountId || (targetRemoveAccScriptEl ? targetRemoveAccScriptEl.getAttribute('data-account-id') : null);
      const targetLabel = document.getElementById('remove-acc-script-target-name');
      if (targetLabel) targetLabel.innerText = scriptName || 'Kịch bản';
      openModal('modal-confirm-remove-account-script');
    }

    function executeRemoveAccountScript() {
      const accountId = targetRemoveAccId || (targetRemoveAccScriptEl ? targetRemoveAccScriptEl.getAttribute('data-account-id') : null);
      const scriptId = targetRemoveAccScriptId || (targetRemoveAccScriptEl ? targetRemoveAccScriptEl.getAttribute('data-script-id') : null);

      if (accountId && scriptId && window.AOZApp && window.AOZApp.bridges && window.AOZApp.bridges.profile_bridge && typeof window.AOZApp.bridges.profile_bridge.removeAccountScriptSafe === 'function') {
        window.AOZApp.bridges.profile_bridge.removeAccountScriptSafe(accountId, scriptId, (resJson) => {
          try {
            const res = (typeof resJson === 'string') ? JSON.parse(resJson) : resJson;
            if (window.AOZApp && typeof window.AOZApp.handleDeleteResult === 'function') {
              window.AOZApp.handleDeleteResult(res, () => {
                if (window.AOZApp.selectedProfileId) {
                  window.AOZApp.selectProfile(window.AOZApp.selectedProfileId);
                }
              });
            }
          } catch (e) {
            console.error('[executeRemoveAccountScript] Error:', e);
          }
        });
      } else {
        if (targetRemoveAccScriptEl) {
          targetRemoveAccScriptEl.remove();
          renumberAccountScripts();
        }
        showToast('Đã gỡ kịch bản khỏi tài khoản!');
      }

      targetRemoveAccScriptEl = null;
      targetRemoveAccScriptId = null;
      targetRemoveAccId = null;
      closeModal('modal-confirm-remove-account-script');
    }

    /* ── 6. APPLY SCRIPT MODAL ACTIONS ── */
    function selectAllApplyTargets(checked) {
      document.querySelectorAll('#apply-targets-list input[type="checkbox"]').forEach(cb => {
        cb.checked = checked;
      });
      showToast(checked ? 'Đã chọn toàn bộ đối tượng áp dụng' : 'Đã bỏ chọn toàn bộ đối tượng');
    }

    function filterApplyHierarchy(query) {
      const q = (query || '').toLowerCase().trim();
      document.querySelectorAll('#apply-targets-list .apply-item-node').forEach(node => {
        const text = node.innerText.toLowerCase();
        node.style.display = text.includes(q) ? 'block' : 'none';
      });
    }

    function filterApplyKind(kind) {
      document.querySelectorAll('#apply-targets-list .apply-item-node').forEach(node => {
        if (kind === 'ALL') {
          node.style.display = 'block';
        } else if (kind === 'PROFILE') {
          node.style.display = 'block';
        } else if (kind === 'ACCOUNT') {
          node.style.display = 'block';
        } else if (kind === 'LDPLAYER') {
          node.style.display = node.innerText.includes('LDPlayer') ? 'block' : 'none';
        } else if (kind === 'PHONE') {
          node.style.display = (node.innerText.includes('Phone') || node.innerText.includes('Galaxy')) ? 'block' : 'none';
        }
      });
    }

    function onApplyProfileCheck(profileCb, profileName) {
      const checked = profileCb.checked;
      document.querySelectorAll(`#apply-targets-list input[data-parent="${profileName}"]`).forEach(childCb => {
        childCb.checked = checked;
      });
    }

    window.addEventListener('DOMContentLoaded', () => {
      initDragDrop('studio-sequence-list', '.task-row', renumberStudioSequence);
      initDragDrop('profile-default-scripts-list', '.profile-script-item', renumberProfileScripts);
      initDragDrop('account-effective-scripts-list', '.acc-script-item', renumberAccountScripts);
      renumberStudioSequence();
      renumberProfileScripts();
      renumberAccountScripts();
      checkGatherTaskPresence();
    });
  