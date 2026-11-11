/**
 * Dynamic Task Configuration Form Renderer
 * Automatically renders UI controls from TaskRegistry JSON Schema descriptors.
 */

const INTERNAL_CONFIG_KEYS = new Set([
  'screenshot_dir', 'pattern_dir', 'poll_interval', 'poll_interval_s',
  'transition_timeout', 'modal_timeout_s', 'timeout_s', 'march_timeout',
  'post_shake_delay_s', 'post_click_delay_s', 'mining_animation_delay_s',
  'verify_poll_interval_s', 'max_wait_drawer_s', 'max_wait_congrats_s',
  'floating_help_threshold', 'ready_threshold', 'title_threshold',
  'harvest_threshold', 'use_btn_threshold', 'congrats_threshold',
  'header_threshold', 'claim_threshold', 'close_x_threshold',
  'close_threshold', 'green_check_threshold', 'match_threshold',
  'threshold', 'tier_threshold', 'max_scan_passes', 'max_stabilize_attempts',
  'max_verify_attempts', 'max_click_retries', 'fail_closed_on_unresponsive',
  'max_dismiss_attempts', 'max_recovery_attempts', 'max_help_clicks',
  'max_swipes', 'recruit_advanced', 'enable_commander_skill',
  'enable_rewards_claim', 'enable_exploration', 'target_account',
  'scan_detail_level', 'override_preset', 'max_dispatches',
  'max_individual_donations', 'accept_quick_donate'
]);

window.TaskConfigRenderer = {
  normalizeArmyConfig: function(config = {}) {
    const level = Number(config.target_level || config.soldier_level || config.troop_level || 1);
    return { ...config, target_level: level, soldier_level: level, troop_level: level };
  },

  hasUserParameters: function(schema) {
    if (!schema) return false;
    const rawProps = (schema && schema.properties) ? schema.properties : schema;
    if (!rawProps || typeof rawProps !== 'object') return false;
    const userKeys = Object.keys(rawProps).filter(k => !INTERNAL_CONFIG_KEYS.has(k));
    return userKeys.length > 0;
  },

  /**
   * Render form fields into target container based on schema
   * @param {HTMLElement|string} target - Container element or ID
   * @param {Object} schema - JSON schema object from TaskRegistry
   * @param {Object} currentValues - Existing config values
   * @param {Function} onChange - Optional callback when any field changes
   */
  render: function(target, schema, currentValues = {}, onChange = null) {
    const container = typeof target === 'string' ? document.getElementById(target) : target;
    if (!container) return;
    container.innerHTML = '';

    const rawProps = (schema && schema.properties) ? schema.properties : (schema || {});
    const props = {};
    if (rawProps && typeof rawProps === 'object') {
      for (const [k, p] of Object.entries(rawProps)) {
        if (!INTERNAL_CONFIG_KEYS.has(k)) {
          props[k] = p;
        }
      }
    }

    if (!props || typeof props !== 'object' || Object.keys(props).length === 0) {
      container.innerHTML = '<div style="color: var(--text-muted); font-size: 12.5px; padding: 10px 0; font-style: italic;"><i class="fas fa-check-circle" style="color: #10b981; margin-right: 6px;"></i>Tác vụ chạy tự động theo thiết lập tối ưu.</div>';
      return;
    }

    if (props.target_level) currentValues = this.normalizeArmyConfig(currentValues);

    const formGrid = document.createElement('div');
    formGrid.className = 'task-config-form-grid';
    formGrid.style.display = 'grid';
    formGrid.style.gridTemplateColumns = 'repeat(auto-fit, minmax(220px, 1fr))';
    formGrid.style.gap = '12px';
    formGrid.style.marginTop = '8px';

    const gatherFieldTitles = {
      resource_type: 'Loại tài nguyên:',
      max_level: 'Cấp mỏ tối đa:',
      fleet_count: 'Số xe tối đa:',
    };
    const hasGatherTrio = Object.keys(gatherFieldTitles).every(
      (k) => Object.prototype.hasOwnProperty.call(props, k) && props[k] && typeof props[k] === 'object'
    );
    const gatherTrioRow = hasGatherTrio ? document.createElement('div') : null;
    if (gatherTrioRow) {
      gatherTrioRow.className = 'gather-trio-row';
      gatherTrioRow.style.display = 'grid';
      gatherTrioRow.style.gridTemplateColumns = '1fr 1fr 1fr';
      gatherTrioRow.style.gap = '10px';
      gatherTrioRow.style.width = '100%';
      gatherTrioRow.style.gridColumn = '1 / -1';
    }

    const armyFieldTitles = {
      target_level: 'Cấp độ quân huấn luyện:',
      troop_slot: 'Loại quân huấn luyện:',
    };
    const hasArmyPair = Object.keys(armyFieldTitles).every(
      (k) => Object.prototype.hasOwnProperty.call(props, k) && props[k] && typeof props[k] === 'object'
    );
    const armyPairRow = hasArmyPair ? document.createElement('div') : null;
    if (armyPairRow) {
      armyPairRow.className = 'army-pair-row';
      armyPairRow.style.display = 'grid';
      armyPairRow.style.gridTemplateColumns = '1fr 1fr';
      armyPairRow.style.gap = '10px';
      armyPairRow.style.width = '100%';
      armyPairRow.style.gridColumn = '1 / -1';
    }

    for (const [key, schemaProp] of Object.entries(props)) {
      if (!schemaProp || typeof schemaProp !== 'object') continue;
      const isGatherField = hasGatherTrio && Object.prototype.hasOwnProperty.call(gatherFieldTitles, key);
      const isArmyField = hasArmyPair && Object.prototype.hasOwnProperty.call(armyFieldTitles, key);
      let prop = isGatherField ? { ...schemaProp, title: gatherFieldTitles[key] } : schemaProp;
      if (key === 'target_level') prop = { ...prop, enum: [1, 2, 3, 4, 5, 6] };
      if (isArmyField) {
        prop = { ...schemaProp, title: armyFieldTitles[key] };
        if (key === 'target_level' && !prop.enum) prop.enum = [1, 2, 3, 4, 5, 6];
        if (key === 'troop_slot' && !prop.enum) prop.enum = [1, 2];
      }

      if (!prop.title) {
        console.warn(`[TaskConfigRenderer] Cảnh báo: Tham số '${key}' thiếu thuộc tính 'title' (tiêu đề tiếng Việt). Sử dụng description hoặc key làm nhãn.`);
      }

      const fieldWrapper = document.createElement('div');
      fieldWrapper.className = 'form-group';
      fieldWrapper.style.display = 'flex';
      fieldWrapper.style.flexDirection = 'column';
      fieldWrapper.style.gap = '4px';

      const label = document.createElement('label');
      label.style.fontSize = '12px';
      label.style.fontWeight = '500';
      label.style.color = 'var(--text-secondary)';
      label.innerText = prop.title || prop.description || key;
      if (prop.description) {
        label.title = prop.description;
      }
      fieldWrapper.appendChild(label);

      const val = (currentValues && currentValues[key] !== undefined)
        ? currentValues[key]
        : (prop.default !== undefined ? prop.default : '');

      let inputEl;
      if (key === 'estimated_gather_time' || prop.type === 'duration') {
        inputEl = this.renderDurationPicker(prop, val, onChange, key, fieldWrapper);
      } else if (prop.enum && Array.isArray(prop.enum)) {
        inputEl = this.renderSelect(prop, val, onChange, key, fieldWrapper);
      } else if (prop.type === 'boolean') {
        const checkWrap = document.createElement('label');
        checkWrap.style.display = 'flex';
        checkWrap.style.alignItems = 'center';
        checkWrap.style.gap = '8px';
        checkWrap.style.cursor = 'pointer';
        checkWrap.style.marginTop = '4px';

        inputEl = document.createElement('input');
        inputEl.type = 'checkbox';
        inputEl.checked = !!val;
        inputEl.style.width = '16px';
        inputEl.style.height = '16px';

        const isDisabled = !!prop.disabled || (typeof prop.title === 'string' && prop.title.includes('[Đang triển khai]'));
        if (isDisabled) {
          inputEl.disabled = true;
          checkWrap.style.cursor = 'not-allowed';
          checkWrap.style.opacity = '0.55';
          label.style.opacity = '0.6';
        }

        const spanText = document.createElement('span');
        spanText.style.fontSize = '12.5px';
        spanText.innerText = inputEl.checked ? 'Bật' : 'Tắt';

        inputEl.addEventListener('change', () => {
          spanText.innerText = inputEl.checked ? 'Bật' : 'Tắt';
        });

        ['click', 'input', 'change'].forEach(name => checkWrap.addEventListener(name, e => e.stopPropagation()));
        checkWrap.appendChild(inputEl);
        checkWrap.appendChild(spanText);
        fieldWrapper.appendChild(checkWrap);
      } else if (prop.type === 'integer' || prop.type === 'number') {
        inputEl = document.createElement('input');
        inputEl.type = 'number';
        inputEl.className = 'form-input';
        inputEl.style.height = '32px';
        inputEl.style.fontSize = '12.5px';
        inputEl.value = (val !== undefined && val !== null && val !== '') ? val : (prop.default !== undefined ? prop.default : 0);
        if (prop.minimum !== undefined && prop.minimum !== null) inputEl.min = prop.minimum;
        if (prop.maximum !== undefined && prop.maximum !== null) inputEl.max = prop.maximum;
        if (prop.type === 'number') {
          inputEl.step = prop.multipleOf || prop.step || 'any';
        } else {
          inputEl.step = '1';
        }
      } else {
        inputEl = document.createElement('input');
        inputEl.type = 'text';
        inputEl.className = 'form-input';
        inputEl.style.height = '32px';
        inputEl.style.fontSize = '12.5px';
        inputEl.value = (val !== undefined && val !== null) ? val : '';
      }

      if (inputEl) {
        inputEl.setAttribute('data-config-key', key);
        inputEl.setAttribute('data-config-type', prop.type || (key === 'estimated_gather_time' ? 'duration' : 'string'));
        if (!inputEl.hasAttribute('data-dirty')) {
          inputEl.setAttribute('data-dirty', 'false');
        }
        const markDirtyAndNotify = (ev) => {
          inputEl.setAttribute('data-dirty', 'true');
          if (typeof onChange === 'function') onChange(ev);
        };
        inputEl.addEventListener('input', markDirtyAndNotify);
        inputEl.addEventListener('change', markDirtyAndNotify);
        if (inputEl.type !== 'hidden' && prop.type !== 'boolean') {
          fieldWrapper.appendChild(inputEl);
        } else if (inputEl.type === 'hidden' && !fieldWrapper.contains(inputEl)) {
          fieldWrapper.appendChild(inputEl);
        }
        if (prop.enum && window.AozSelect && typeof window.AozSelect.replace === 'function') {
          window.AozSelect.replace(inputEl, markDirtyAndNotify);
        }
      }

      // Render hints unless suppressed for grouped fields or specific options.
      if (!isGatherField && !isArmyField && !['use_preset', 'estimated_gather_time', 'use_resources', 'target_level', 'troop_slot'].includes(key) && prop.description && prop.title && prop.description !== prop.title) {
        const hint = document.createElement('span');
        hint.style.fontSize = '11px';
        hint.style.color = 'var(--text-muted, #888)';
        hint.style.lineHeight = '1.2';
        hint.innerText = prop.description;
        fieldWrapper.appendChild(hint);
      }

      if (isGatherField) {
        if (!gatherTrioRow.parentNode) formGrid.appendChild(gatherTrioRow);
        gatherTrioRow.appendChild(fieldWrapper);
      } else if (isArmyField) {
        if (!armyPairRow.parentNode) formGrid.appendChild(armyPairRow);
        armyPairRow.appendChild(fieldWrapper);
      } else {
        formGrid.appendChild(fieldWrapper);
      }
    }

    if (props['estimated_gather_time']) {
      const noticeBox = document.createElement('div');
      noticeBox.className = 'gather-time-notice';
      noticeBox.style.gridColumn = '1 / -1';
      noticeBox.style.fontSize = '12px';
      noticeBox.style.borderRadius = '4px';
      noticeBox.style.padding = '8px 10px';
      noticeBox.style.marginTop = '4px';
      noticeBox.style.lineHeight = '1.4';

      const updateNotice = () => {
        const timeInput = formGrid.querySelector('[data-config-key="estimated_gather_time"]');
        const v = timeInput ? (timeInput.value || '').trim() : '';
        if (!v) {
          noticeBox.style.display = 'block';
          noticeBox.style.color = '#38bdf8';
          noticeBox.style.backgroundColor = 'rgba(56, 189, 248, 0.1)';
          noticeBox.style.border = '1px solid rgba(56, 189, 248, 0.25)';
          noticeBox.innerHTML = '<i class="fas fa-robot" style="margin-right: 6px;"></i><b>Chế độ Tự đọc:</b> Đang để trống thời gian — Tool sẽ tự động chờ xe đến mỏ và đọc thời gian khai thác thực tế hiển thị trong game.';
        } else {
          noticeBox.style.display = 'block';
          noticeBox.style.color = '#10b981';
          noticeBox.style.backgroundColor = 'rgba(16, 185, 129, 0.1)';
          noticeBox.style.border = '1px solid rgba(16, 185, 129, 0.25)';
          let sec = 0;
          const p = v.split(':');
          if (p.length === 3) {
            sec = (parseInt(p[0], 10) || 0) * 3600 + (parseInt(p[1], 10) || 0) * 60 + (parseInt(p[2], 10) || 0);
          } else if (p.length === 2) {
            sec = (parseInt(p[0], 10) || 0) * 60 + (parseInt(p[1], 10) || 0);
          } else {
            sec = parseInt(v, 10) || 0;
          }
          noticeBox.innerHTML = '<i class="fas fa-check-circle" style="margin-right: 6px;"></i><b>Đã cài đặt thời gian khai thác:</b> ' + v + ' (' + sec + ' giây) — Tool sẽ tự động lập lịch trở về ngay sau khi xuất quân.';
        }
      };

      formGrid.appendChild(noticeBox);
      updateNotice();
      const timeInput = formGrid.querySelector('[data-config-key="estimated_gather_time"]');
      if (timeInput) {
        timeInput.addEventListener('input', updateNotice);
        timeInput.addEventListener('change', updateNotice);
      }
    }

    container.appendChild(formGrid);
  },

  /**
   * Helper to render a select input for enum properties, integrated with AozSelect
   */
  renderSelect: function(prop, val, onChange, key, fieldWrapper) {
    const selectEl = document.createElement('select');
    selectEl.className = 'form-select select-field';
    selectEl.style.height = '32px';
    selectEl.style.fontSize = '12.5px';
    const friendlyEnumLabels = {
      food: 'Lương thực',
      oil: 'Dầu mỏ',
      iron: 'Quặng sắt',
      mineral: 'Khoáng sản'
    };
    (prop.enum || []).forEach(optVal => {
      const opt = document.createElement('option');
      opt.value = optVal;
      let optLabel = friendlyEnumLabels[optVal] || optVal;
      if (!friendlyEnumLabels[optVal]) {
        if (prop.enumTitles && prop.enumTitles[optVal]) {
          optLabel = prop.enumTitles[optVal];
        } else if (prop.enum_titles && prop.enum_titles[optVal]) {
          optLabel = prop.enum_titles[optVal];
        }
      }
      opt.innerText = optLabel;
      if (String(optVal) === String(val)) opt.selected = true;
      selectEl.appendChild(opt);
    });
    if (val !== undefined && val !== null) {
      selectEl.value = val;
    }
    return selectEl;
  },

  /**
   * Render a 3-unit Duration Picker (Hours, Minutes, Seconds) with an explicit auto-read/empty mode.
   */
  renderDurationPicker: function(prop, val, onChange, key, fieldWrapper) {
    let hh = 0, mm = 0, ss = 0;
    let isAuto = true;

    if (val !== undefined && val !== null && String(val).trim() !== '') {
      const strVal = String(val).trim();
      const parts = strVal.split(':');
      if (parts.length === 3) {
        hh = parseInt(parts[0], 10) || 0;
        mm = parseInt(parts[1], 10) || 0;
        ss = parseInt(parts[2], 10) || 0;
        isAuto = false;
      } else if (parts.length === 2) {
        hh = 0;
        mm = parseInt(parts[0], 10) || 0;
        ss = parseInt(parts[1], 10) || 0;
        isAuto = false;
      } else {
        const totalSec = parseInt(strVal, 10);
        if (!isNaN(totalSec) && totalSec > 0) {
          hh = Math.floor(totalSec / 3600);
          mm = Math.floor((totalSec % 3600) / 60);
          ss = totalSec % 60;
          isAuto = false;
        }
      }
    }

    const pad2 = (n) => String(Math.max(0, parseInt(n, 10) || 0)).padStart(2, '0');
    const initialHiddenVal = isAuto ? '' : `${pad2(hh)}:${pad2(mm)}:${pad2(ss)}`;

    const hiddenInput = document.createElement('input');
    hiddenInput.type = 'hidden';
    hiddenInput.value = initialHiddenVal;
    hiddenInput.setAttribute('data-config-key', key);
    hiddenInput.setAttribute('data-config-type', 'duration');
    hiddenInput.setAttribute('data-dirty', 'false');

    const pickerContainer = document.createElement('div');
    pickerContainer.className = 'duration-picker-widget';
    ['click', 'input', 'change'].forEach(name => pickerContainer.addEventListener(name, e => e.stopPropagation()));
    pickerContainer.style.display = 'flex';
    pickerContainer.style.flexDirection = 'column';
    pickerContainer.style.gap = '6px';
    pickerContainer.style.width = '100%';

    const selectorsRow = document.createElement('div');
    selectorsRow.style.display = 'flex';
    selectorsRow.style.alignItems = 'center';
    selectorsRow.style.gap = '8px';

    const createUnitBox = (unitLabel, min, max, initialVal) => {
      const box = document.createElement('div');
      box.style.display = 'flex';
      box.style.alignItems = 'center';
      box.style.gap = '4px';
      box.style.flex = '1';

      const spin = document.createElement('input');
      spin.type = 'number';
      spin.className = 'form-input duration-unit-spin';
      spin.min = min;
      spin.max = max;
      spin.step = '1';
      spin.value = initialVal;
      spin.disabled = isAuto;
      spin.style.height = '32px';
      spin.style.fontSize = '12.5px';
      spin.style.textAlign = 'center';
      spin.style.width = '100%';

      const lbl = document.createElement('span');
      lbl.style.fontSize = '12px';
      lbl.style.color = 'var(--text-muted, #94a3b8)';
      lbl.innerText = unitLabel;

      box.appendChild(spin);
      box.appendChild(lbl);
      return { box, spin };
    };

    const hBox = createUnitBox('giờ', 0, 23, hh);
    const mBox = createUnitBox('phút', 0, 59, mm);
    const sBox = createUnitBox('giây', 0, 59, ss);

    const colon1 = document.createElement('span');
    colon1.innerText = ':';
    colon1.style.fontWeight = 'bold';
    colon1.style.color = 'var(--text-muted, #94a3b8)';

    const colon2 = document.createElement('span');
    colon2.innerText = ':';
    colon2.style.fontWeight = 'bold';
    colon2.style.color = 'var(--text-muted, #94a3b8)';

    selectorsRow.appendChild(hBox.box);
    selectorsRow.appendChild(colon1);
    selectorsRow.appendChild(mBox.box);
    selectorsRow.appendChild(colon2);
    selectorsRow.appendChild(sBox.box);

    const bottomRow = document.createElement('div');
    bottomRow.style.display = 'flex';
    bottomRow.style.alignItems = 'center';
    bottomRow.style.justifyContent = 'space-between';
    bottomRow.style.marginTop = '2px';

    const checkLabel = document.createElement('label');
    checkLabel.style.display = 'flex';
    checkLabel.style.alignItems = 'center';
    checkLabel.style.gap = '6px';
    checkLabel.style.cursor = 'pointer';
    checkLabel.style.fontSize = '11.5px';
    checkLabel.style.color = 'var(--text-muted, #94a3b8)';

    const autoCheck = document.createElement('input');
    autoCheck.type = 'checkbox';
    autoCheck.checked = isAuto;
    autoCheck.style.width = '14px';
    autoCheck.style.height = '14px';

    const checkText = document.createElement('span');
    checkText.innerText = 'Tự động đọc thời gian tại mỏ (để trống)';

    checkLabel.appendChild(autoCheck);
    checkLabel.appendChild(checkText);

    const clearBtn = document.createElement('button');
    clearBtn.type = 'button';
    clearBtn.className = 'btn btn-secondary btn-xs';
    clearBtn.style.padding = '2px 8px';
    clearBtn.style.fontSize = '11px';
    clearBtn.innerText = 'Để trống';

    bottomRow.appendChild(checkLabel);
    bottomRow.appendChild(clearBtn);

    pickerContainer.appendChild(selectorsRow);
    pickerContainer.appendChild(bottomRow);

    const updateFromSpins = () => {
      autoCheck.checked = false;
      hBox.spin.disabled = false;
      mBox.spin.disabled = false;
      sBox.spin.disabled = false;

      let curH = Math.max(0, Math.min(23, parseInt(hBox.spin.value, 10) || 0));
      let curM = Math.max(0, Math.min(59, parseInt(mBox.spin.value, 10) || 0));
      let curS = Math.max(0, Math.min(59, parseInt(sBox.spin.value, 10) || 0));
      hBox.spin.value = curH;
      mBox.spin.value = curM;
      sBox.spin.value = curS;

      hiddenInput.value = `${pad2(curH)}:${pad2(curM)}:${pad2(curS)}`;
      hiddenInput.setAttribute('data-dirty', 'true');
      hiddenInput.dispatchEvent(new Event('input', { bubbles: true }));
      hiddenInput.dispatchEvent(new Event('change', { bubbles: true }));
    };

    const setToAutoMode = () => {
      autoCheck.checked = true;
      hBox.spin.disabled = true;
      mBox.spin.disabled = true;
      sBox.spin.disabled = true;
      hBox.spin.value = 0;
      mBox.spin.value = 0;
      sBox.spin.value = 0;

      hiddenInput.value = '';
      hiddenInput.setAttribute('data-dirty', 'true');
      hiddenInput.dispatchEvent(new Event('input', { bubbles: true }));
      hiddenInput.dispatchEvent(new Event('change', { bubbles: true }));
    };

    autoCheck.addEventListener('change', () => {
      if (autoCheck.checked) {
        setToAutoMode();
      } else {
        hBox.spin.disabled = false;
        mBox.spin.disabled = false;
        sBox.spin.disabled = false;
        updateFromSpins();
      }
    });

    clearBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      setToAutoMode();
    });

    [hBox.spin, mBox.spin, sBox.spin].forEach(spin => {
      spin.addEventListener('input', updateFromSpins);
      spin.addEventListener('change', updateFromSpins);
    });

    fieldWrapper.appendChild(pickerContainer);
    fieldWrapper.appendChild(hiddenInput);
    return hiddenInput;
  },

  /**
   * Extract current values from rendered form matching schema types
   */
  collectValues: function(target) {
    const container = typeof target === 'string' ? document.getElementById(target) : target;
    if (!container) return {};

    const values = {};
    const inputs = container.querySelectorAll('[data-config-key]');
    inputs.forEach(input => {
      const key = input.getAttribute('data-config-key');
      const type = input.getAttribute('data-config-type');

      let rawVal = input.value;
      if (input._aozSelect && typeof input._aozSelect.getValue === 'function') {
        rawVal = input._aozSelect.getValue();
      }

      if (type === 'boolean') {
        values[key] = input.checked;
      } else if (type === 'integer') {
        const parsed = parseInt(rawVal, 10);
        values[key] = isNaN(parsed) ? 0 : parsed;
      } else if (type === 'number') {
        const parsed = parseFloat(rawVal);
        values[key] = isNaN(parsed) ? 0.0 : parsed;
      } else if (type === 'duration') {
        values[key] = (rawVal !== undefined && rawVal !== null) ? String(rawVal).trim() : '';
      } else {
        values[key] = (rawVal !== undefined && rawVal !== null) ? rawVal : '';
      }
    });

    return Object.prototype.hasOwnProperty.call(values, 'target_level')
      ? this.normalizeArmyConfig(values) : values;
  },

  /**
   * Extract ONLY user-modified or explicitly overridden values so untouched
   * fields continue to inherit from Script Global / Profile configuration.
   */
  collectDirtyOrOverriddenValues: function(target, baseConfig = {}, existingOverrideConfig = {}) {
    const container = typeof target === 'string' ? document.getElementById(target) : target;
    if (!container) return {};

    const allValues = this.collectValues(container);
    const result = {};
    const inputs = container.querySelectorAll('[data-config-key]');
    inputs.forEach(input => {
      const key = input.getAttribute('data-config-key');
      const isDirty = input.getAttribute('data-dirty') === 'true';
      const val = allValues[key];
      const hasBase = baseConfig && Object.prototype.hasOwnProperty.call(baseConfig, key);
      const baseVal = hasBase ? baseConfig[key] : undefined;
      const wasOverridden = existingOverrideConfig && Object.prototype.hasOwnProperty.call(existingOverrideConfig, key);

      if (isDirty || wasOverridden || (hasBase && val !== baseVal)) {
        result[key] = val;
      }
    });

    // Defense-in-depth: preserve existing override keys that were not rendered as inputs in the DOM
    if (existingOverrideConfig && typeof existingOverrideConfig === 'object') {
      for (const [k, v] of Object.entries(existingOverrideConfig)) {
        if (!Object.prototype.hasOwnProperty.call(result, k) && !container.querySelector(`[data-config-key="${k}"]`)) {
          result[k] = v;
        }
      }
    }

    return result;
  },

  /**
   * Convert seconds or HH:MM:SS into a Vietnamese duration without dropping
   * second precision. Empty values mean the game should read the mine timer.
   */
  formatDurationLossless: function(value) {
    if (value === undefined || value === null || String(value).trim() === '') {
      return 'Tự động đọc tại mỏ';
    }

    const raw = String(value).trim();
    let totalSeconds = null;
    if (/^\d+$/.test(raw)) {
      totalSeconds = Number.parseInt(raw, 10);
    } else {
      const match = raw.match(/^(\d+):(\d{1,2}):(\d{1,2})$/);
      if (match && Number(match[2]) < 60 && Number(match[3]) < 60) {
        totalSeconds = (Number(match[1]) * 3600) + (Number(match[2]) * 60) + Number(match[3]);
      }
    }
    if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return raw;

    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const seconds = totalSeconds % 60;
    if (hours === 0 && minutes === 0) return `${seconds} giây`;

    const mm = String(minutes).padStart(2, '0');
    const ss = String(seconds).padStart(2, '0');
    if (hours > 0) {
      const hh = String(hours).padStart(2, '0');
      return seconds > 0 ? `${hh}h${mm}'${ss}"` : `${hh}h${mm}'`;
    }
    return seconds > 0 ? `${mm}'${ss}"` : `${mm}'`;
  },

  /**
   * Format human-readable summary of effective task parameters for display in inherited summary cards.
   */
  formatSummary: function(schema, values = {}) {
    const rawProps = (schema && schema.properties) ? schema.properties : (schema || {});
    if (!this.hasUserParameters(schema)) {
      return 'Tác vụ chạy tự động theo thiết lập tối ưu.';
    }
    const isGather = ['resource_type', 'max_level', 'fleet_count', 'use_preset'].every(
      (key) => Object.prototype.hasOwnProperty.call(rawProps || {}, key)
        || Object.prototype.hasOwnProperty.call(values || {}, key)
    );
    if (isGather) {
      const valueFor = (key, fallback) => {
        if (values && values[key] !== undefined && values[key] !== null) return values[key];
        const prop = rawProps && rawProps[key];
        return prop && prop.default !== undefined ? prop.default : fallback;
      };
      const resourceLabels = {
        food: 'Lương thực',
        farmstead: 'Lương thực',
        oil: 'Dầu mỏ',
        oil_field: 'Dầu mỏ',
        iron: 'Quặng thép',
        steel_mill: 'Quặng thép',
        mineral: 'Đất hiếm',
        mineral_mine: 'Đất hiếm'
      };
      const resource = valueFor('resource_type', 'food');
      const duration = valueFor(
        'estimated_gather_time',
        valueFor('estimated_harvest_time', '')
      );
      return [
        `• Loại tài nguyên: ${resourceLabels[resource] || resource}`,
        `• Cấp mỏ tối đa: ${valueFor('max_level', 6)}`,
        `• Thời gian thu thập dự kiến: ${this.formatDurationLossless(duration)}`,
        `• Hành quân tối đa: ${valueFor('fleet_count', 2)} xe`,
        `• Quân trên các xe bằng nhau: ${valueFor('use_preset', true) ? 'Bật' : 'Tắt'}`
      ].join('\n');
    }

    const parts = [];
    const friendlyEnumLabels = {
      food: 'Lương thực',
      oil: 'Dầu mỏ',
      iron: 'Quặng sắt',
      mineral: 'Khoáng sản'
    };
    if (rawProps && typeof rawProps === 'object') {
      for (const [key, prop] of Object.entries(rawProps)) {
        if (INTERNAL_CONFIG_KEYS.has(key) || !prop || typeof prop !== 'object') continue;
        const val = (values && values[key] !== undefined) ? values[key] : prop.default;
        if (val === undefined || val === null || val === '') continue;
        const label = prop.title || prop.description || key;
        let displayVal = val;
        if (prop.type === 'boolean') {
          displayVal = val ? 'Bật' : 'Tắt';
        } else if (prop.enum && friendlyEnumLabels[val]) {
          displayVal = friendlyEnumLabels[val];
        }
        parts.push(`${label}: ${displayVal}`);
      }
    }
    if (parts.length === 0 && values && typeof values === 'object') {
      for (const [k, v] of Object.entries(values)) {
        if (INTERNAL_CONFIG_KEYS.has(k) || v === undefined || v === null || v === '') continue;
        parts.push(`${k}: ${v}`);
      }
    }
    return parts.length > 0 ? parts.map(p => (p.startsWith('•') ? p : `• ${p}`)).join('\n') : 'Áp dụng tham số mặc định của Kịch bản';
  }
};

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { TaskConfigRenderer: window.TaskConfigRenderer };
}
