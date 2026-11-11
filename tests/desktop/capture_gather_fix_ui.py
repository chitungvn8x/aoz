"""Capture deterministic before/after evidence for the Gather account modal UI fixes."""

from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "scratch"
INDEX = ROOT / "aoz_desktop" / "web" / "index.html"


def prepare_modal(page):
    page.goto(INDEX.as_uri(), wait_until="domcontentloaded")
    page.evaluate(
        """
        () => {
          document.getElementById('modal-override').classList.add('open');
          document.getElementById('modal-profile-name').innerText = 'Phone 02 / Hermes';
          document.getElementById('acc-override-list').innerHTML = `
            <div style="padding:14px;background:#172033;color:#fff;border-left:3px solid #38bdf8">
              <b>Hermes</b><br><small>24c1eb9c021c7ece</small>
            </div>`;
          document.getElementById('account-effective-scripts-list').innerHTML = `
            <div class="card-elevated" style="padding:14px;color:#fff">
              <b>Thu thập tài nguyên</b>
              <div style="margin-top:12px;padding-left:12px;color:#cbd5e1">↳ Thu gom ngoài thành</div>
            </div>`;
          document.querySelector('#modal-override .modal-dialog').style.boxShadow = '0 0 0 2px #38bdf8';
        }
        """
    )


def show_script(page, before):
    page.evaluate(
        """
        ({before}) => {
          document.getElementById('col3-script-settings').style.display = 'flex';
          document.getElementById('col3-task-settings').style.display = 'none';
          document.getElementById('col3-script-name').innerText = 'Thu thập tài nguyên';
          const action = document.getElementById('account-script-reset-action');
          action.style.display = 'flex';
          action.style.outline = '2px solid #f59e0b';
          action.style.outlineOffset = '4px';
          if (before) {
            action.innerHTML = `
              <button class="btn btn-secondary btn-sm" style="flex:1">Khôi phục Profile</button>
              <button class="btn btn-secondary btn-sm" style="flex:1">Khôi phục Mặc định</button>`;
          }
        }
        """,
        {"before": before},
    )


def show_task(page, before):
    page.evaluate(
        """
        ({before}) => {
          document.getElementById('col3-script-settings').style.display = 'none';
          document.getElementById('col3-task-settings').style.display = 'flex';
          document.getElementById('col3-task-name').innerText = 'Thu gom ngoài thành';
          document.getElementById('col3-task-editor-container').style.display = 'none';
          const summary = document.getElementById('col3-task-summary-text');
          summary.parentElement.parentElement.style.outline = '2px solid #22c55e';
          summary.parentElement.parentElement.style.outlineOffset = '4px';
          if (before) {
            summary.innerText = 'Loại tài nguyên: Quặng thép · Cấp mỏ tối đa: 6 · Thời gian thu thập dự kiến: 01:30 · Hành quân tối đa: 2 · use_preset: false';
          } else {
            const schema = {properties: {
              resource_type: {type:'string', default:'food'},
              max_level: {type:'integer', default:6},
              estimated_gather_time: {type:'string', default:''},
              fleet_count: {type:'integer', default:2},
              use_preset: {type:'boolean', default:true}
            }};
            summary.innerText = window.TaskConfigRenderer.formatSummary(schema, {
              resource_type:'iron', max_level:6, estimated_gather_time:'01:30:15',
              fleet_count:2, use_preset:false
            });
          }
        }
        """,
        {"before": before},
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=1)

        prepare_modal(page)
        show_script(page, before=True)
        page.screenshot(path=OUT / "gather_ui_before_restore_buttons.png", full_page=True)

        prepare_modal(page)
        show_script(page, before=False)
        page.screenshot(path=OUT / "gather_ui_after_single_restore.png", full_page=True)

        prepare_modal(page)
        show_task(page, before=True)
        page.screenshot(path=OUT / "gather_ui_before_summary.png", full_page=True)

        prepare_modal(page)
        show_task(page, before=False)
        page.screenshot(path=OUT / "gather_ui_after_five_bullet_summary.png", full_page=True)

        browser.close()

    for path in sorted(OUT.glob("gather_ui_*.png")):
        print(f"{path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
