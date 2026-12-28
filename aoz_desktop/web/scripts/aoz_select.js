/**
 * AOZ Custom Select Dropdown Component (QtWebEngine Fix)
 * Replaces native HTML <select> with a custom dark-themed dropdown,
 * resolving the white giant popup rendering defect in QtWebEngine on Windows.
 */

(function(root, factory) {
  if (typeof define === 'function' && define.amd) {
    define([], factory);
  } else if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.AozSelect = factory();
  }
}(typeof self !== 'undefined' ? self : this, function() {
  'use strict';

  let activeInstance = null;

  if (typeof document !== 'undefined') {
    document.addEventListener('click', function(e) {
      if (activeInstance && !activeInstance.element.contains(e.target)) {
        activeInstance.close();
      }
    });

    document.addEventListener('keydown', function(e) {
      if (activeInstance && (e.key === 'Escape' || e.key === 'Esc')) {
        activeInstance.close();
      }
    });
  }

  function optValue(opt) {
    return opt.value !== undefined ? opt.value : opt.text;
  }

  class AozSelect {
    constructor(config = {}) {
      this.options = config.options || [];
      this.selectedValue = config.selectedValue !== undefined ? config.selectedValue : (this.options[0]?.value ?? '');
      this.onChange = config.onChange || null;
      this.disabled = !!config.disabled;
      this.placeholder = config.placeholder || 'Chọn...';
      this.name = config.name || '';
      this.id = config.id || '';
      this.targetSelect = config.targetSelect || null;
      this.isOpen = false;

      this.element = this._buildDOM(config);
      this._updateDisplay();

      if (this.disabled) {
        this.setDisabled(true);
      }
    }

    _buildDOM(config) {
      const container = document.createElement('div');
      container.className = 'aoz-select-container ' + (config.className || '');
      if (config.style) {
        if (typeof config.style === 'string') {
          container.style.cssText = config.style;
        } else {
          Object.assign(container.style, config.style);
        }
      }
      if (this.id) container.setAttribute('data-select-id', this.id);

      const trigger = document.createElement('button');
      trigger.type = 'button';
      trigger.className = 'aoz-select-trigger';
      trigger.setAttribute('aria-haspopup', 'listbox');
      trigger.setAttribute('aria-expanded', 'false');

      const label = document.createElement('span');
      label.className = 'aoz-select-label';

      const arrow = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      arrow.setAttribute('class', 'aoz-select-arrow');
      arrow.setAttribute('viewBox', '0 0 24 24');
      arrow.setAttribute('width', '14');
      arrow.setAttribute('height', '14');
      arrow.innerHTML = '<polyline points="6 9 12 15 18 9"></polyline>';

      trigger.appendChild(label);
      trigger.appendChild(arrow);

      trigger.addEventListener('click', (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (this.disabled) return;
        this.toggle();
      });

      const dropdown = document.createElement('div');
      dropdown.className = 'aoz-select-dropdown';
      dropdown.style.display = 'none';

      container.appendChild(trigger);
      container.appendChild(dropdown);

      this.triggerEl = trigger;
      this.labelEl = label;
      this.arrowEl = arrow;
      this.dropdownEl = dropdown;

      this._renderOptions();

      return container;
    }

    _renderOptions() {
      this.dropdownEl.innerHTML = '';
      if (!this.options || this.options.length === 0) {
        const emptyItem = document.createElement('div');
        emptyItem.className = 'aoz-select-option empty';
        emptyItem.style.color = 'var(--text-muted, #888)';
        emptyItem.style.cursor = 'default';
        emptyItem.innerText = 'Không có tùy chọn';
        this.dropdownEl.appendChild(emptyItem);
        return;
      }

      this.options.forEach(opt => {
        const item = document.createElement('div');
        item.className = 'aoz-select-option';
        item.setAttribute('data-value', opt.value);
        item.innerText = opt.label !== undefined ? opt.label : opt.value;
        if (opt.note) {
          const note = document.createElement('span');
          note.className = 'aoz-select-note';
          note.textContent = opt.note;
          item.appendChild(note);
        }

        if (String(opt.value) === String(this.selectedValue)) {
          item.classList.add('selected');
        }

        item.addEventListener('click', (e) => {
          e.stopPropagation();
          this.setValue(opt.value, true);
          this.close();
        });

        this.dropdownEl.appendChild(item);
      });
    }

    _updateDisplay() {
      const selected = this.options.find(o => String(o.value) === String(this.selectedValue));
      if (selected) {
        this.labelEl.innerText = selected.label !== undefined ? selected.label : selected.value;
      } else if (this.options.length > 0) {
        this.labelEl.innerText = this.options[0].label !== undefined ? this.options[0].label : this.options[0].value;
        this.selectedValue = this.options[0].value;
      } else {
        this.labelEl.innerText = this.placeholder;
      }

      const items = this.dropdownEl.querySelectorAll('.aoz-select-option');
      items.forEach(it => {
        it.classList.toggle('selected', it.getAttribute('data-value') === String(this.selectedValue));
      });
    }

    toggle() {
      if (this.isOpen) {
        this.close();
      } else {
        this.open();
      }
    }

    open() {
      if (this.disabled) return;
      if (activeInstance && activeInstance !== this) {
        activeInstance.close();
      }
      this.isOpen = true;
      activeInstance = this;
      this.element._aozSelect = this;
      this.element.classList.add('open');
      const parentLane = this.element.closest('.lane, .card, .profile-card');
      if (parentLane) parentLane.classList.add('has-open-select');
      this.dropdownEl.style.display = 'flex';
      this.triggerEl.setAttribute('aria-expanded', 'true');

      try {
        const rect = this.triggerEl.getBoundingClientRect();
        const spaceBelow = window.innerHeight - rect.bottom;
        const dropdownHeight = Math.min(parseFloat(getComputedStyle(this.dropdownEl).maxHeight) || 260, Math.max(80, this.dropdownEl.scrollHeight || (this.options.length * 40 + 10)));
        if (spaceBelow < dropdownHeight && rect.top > dropdownHeight) {
          this.dropdownEl.style.top = 'auto';
          this.dropdownEl.style.bottom = 'calc(100% + 4px)';
        } else {
          this.dropdownEl.style.bottom = 'auto';
          this.dropdownEl.style.top = 'calc(100% + 4px)';
        }
      } catch (e) {
        this.dropdownEl.style.bottom = 'auto';
        this.dropdownEl.style.top = 'calc(100% + 4px)';
      }
    }

    close() {
      this.isOpen = false;
      if (activeInstance === this) activeInstance = null;
      this.element.classList.remove('open');
      const parentLane = this.element.closest('.lane, .card, .profile-card');
      if (parentLane) parentLane.classList.remove('has-open-select');
      this.dropdownEl.style.display = 'none';
      this.triggerEl.setAttribute('aria-expanded', 'false');
    }

    getValue() {
      return this.selectedValue;
    }

    setValue(newVal, triggerChange = false) {
      const prevVal = this.selectedValue;
      this.selectedValue = newVal;
      this._updateDisplay();

      if (this.targetSelect) {
        if (this.targetSelect.value !== String(newVal)) {
          this.targetSelect.value = newVal;
          this.targetSelect.dispatchEvent(new Event('change', { bubbles: true }));
          this.targetSelect.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }

      if (triggerChange && this.onChange && prevVal !== newVal) {
        this.onChange(newVal);
      }
    }

    setOptions(newOptions, selectedValue) {
      this.options = newOptions || [];
      if (selectedValue !== undefined) {
        this.selectedValue = selectedValue;
      } else if (!this.options.some(o => String(o.value) === String(this.selectedValue))) {
        this.selectedValue = this.options[0]?.value ?? '';
      }
      this._renderOptions();
      this._updateDisplay();
    }

    setDisabled(disabled) {
      this.disabled = !!disabled;
      this.element.classList.toggle('disabled', this.disabled);
      this.triggerEl.disabled = this.disabled;
      // Only on a change: the observer watches this attribute, so writing it every time never ends.
      if (this.targetSelect && this.targetSelect.disabled !== this.disabled) {
        this.targetSelect.disabled = this.disabled;
      }
      if (this.disabled && this.isOpen) {
        this.close();
      }
    }

    syncFromSelect() {
      if (!this.targetSelect) return;
      const opts = Array.from(this.targetSelect.options).map(o => ({
        value: optValue(o),
        label: o.text || o.innerText || o.value,
        note: o.dataset?.note
      }));
      this.setDisabled(this.targetSelect.disabled);
      this.setOptions(opts, this.targetSelect.value);
    }

    destroy() {
      if (this.isOpen) this.close();
      if (this._observer) {
        this._observer.disconnect();
      }
      if (this.element && this.element.parentNode) {
        this.element.parentNode.removeChild(this.element);
      }
      if (this.targetSelect) {
        this.targetSelect.style.display = '';
        delete this.targetSelect._aozSelect;
      }
    }

    static create(config) {
      return new AozSelect(config);
    }

    static replace(selectElement, onChange) {
      if (!selectElement) return null;
      if (typeof selectElement === 'string') {
        selectElement = document.querySelector(selectElement);
        if (!selectElement) return null;
      }

      if (selectElement._aozSelect) {
        selectElement._aozSelect.syncFromSelect();
        return selectElement._aozSelect;
      }

      if (selectElement.getAttribute('data-native') === 'true') {
        return null;
      }

      const options = Array.from(selectElement.options).map(opt => ({
        value: optValue(opt),
        label: opt.text || opt.innerText || opt.value,
        note: opt.dataset?.note
      }));

      const instance = new AozSelect({
        options: options,
        selectedValue: selectElement.value,
        onChange: (val) => {
          if (typeof onChange === 'function') onChange(val);
        },
        disabled: selectElement.disabled,
        className: Array.from(selectElement.classList)
          .filter((name) => name !== 'select-field' && name !== 'dash-account-select')
          .join(' '),
        style: selectElement.getAttribute('style') || '',
        id: selectElement.id,
        targetSelect: selectElement
      });

      selectElement.style.display = 'none';
      if (selectElement.parentNode) {
        selectElement.parentNode.insertBefore(instance.element, selectElement.nextSibling);
      }

      selectElement._aozSelect = instance;
      instance.element._aozSelect = instance;

      // Intercept .value property mutations on the underlying select element
      try {
        const valueDescriptor = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
        if (valueDescriptor && !selectElement._aozValueOverridden) {
          selectElement._aozValueOverridden = true;
          Object.defineProperty(selectElement, 'value', {
            get() {
              return valueDescriptor.get.call(this);
            },
            set(newVal) {
              valueDescriptor.set.call(this, newVal);
              if (this._aozSelect) {
                this._aozSelect.setValue(newVal, false);
              }
            },
            configurable: true
          });
        }
      } catch (err) {
        // Fallback gracefully if property override fails
      }

      if (typeof MutationObserver !== 'undefined') {
        const observer = new MutationObserver(() => {
          instance.syncFromSelect();
        });
        observer.observe(selectElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
        instance._observer = observer;
      }

      return instance;
    }

    static replaceAll(selector = 'select:not([data-native="true"])') {
      const selects = document.querySelectorAll(selector);
      const instances = [];
      selects.forEach(sel => {
        if (!sel._aozSelect && sel.getAttribute('data-native') !== 'true') {
          instances.push(AozSelect.replace(sel));
        }
      });
      return instances;
    }

    static observe(rootNode = document.body) {
      if (typeof MutationObserver === 'undefined' || !rootNode) return;
      if (rootNode._aozSelectObserver) return;

      const observer = new MutationObserver((mutations) => {
        mutations.forEach(mutation => {
          mutation.addedNodes.forEach(node => {
            if (node.nodeType === 1) { // Node.ELEMENT_NODE
              if (node.tagName === 'SELECT' && !node._aozSelect && node.getAttribute('data-native') !== 'true') {
                AozSelect.replace(node);
              } else if (node.querySelectorAll) {
                const selects = node.querySelectorAll('select:not([data-native="true"])');
                selects.forEach(sel => {
                  if (!sel._aozSelect) {
                    AozSelect.replace(sel);
                  }
                });
              }
            }
          });
        });
      });

      observer.observe(rootNode, { childList: true, subtree: true });
      rootNode._aozSelectObserver = observer;
    }
  }

  // Auto-observe document additions when DOM is loaded or available
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => {
        AozSelect.replaceAll();
        AozSelect.observe(document.body);
      });
    } else {
      AozSelect.replaceAll();
      if (document.body) {
        AozSelect.observe(document.body);
      }
    }
  }

  return AozSelect;
}));
