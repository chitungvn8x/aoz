"""The trial tool: --look must never spend anything, --marches must stop in time."""
import os
import sys

import pytest

pytest.importorskip("winrt.windows.media.ocr")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))

import live_daily_job as tool  # noqa: E402
import tests.desktop.test_black_market as market  # noqa: E402
import tests.desktop.test_ruins_exploration as ruins  # noqa: E402


def run_ruins(tmp_path, **kw):
    game = ruins.FakeGame()
    job = tool.ruins_job(game, clock=game.clock, sleep_fn=game.clock.sleep, screenshot_dir=str(tmp_path), **kw)
    return game, job.run()


def test_looking_at_the_ruins_sends_nobody(tmp_path, capsys):
    game, result = run_ruins(tmp_path, look=True)
    assert game.sent == [] and result.marches == 0 and not game.exit_dialog
    out = capsys.readouterr().out
    assert all(f"XEM {zone}" in out for zone in ("cu_dan", "khoa_hoc", "thi_chinh"))


@pytest.mark.parametrize("marches", [1, 2])
def test_marches_are_limited(tmp_path, marches):
    game, result = run_ruins(tmp_path, marches=marches)
    assert len(game.sent) == result.marches == marches and not game.exit_dialog


def test_looking_at_the_market_changes_nothing(tmp_path):
    game = market.FakeGame(vouchers=850, swap="swap_heal", swap_row=0)
    result = tool.market_job(game, look=True, sleep_fn=lambda s: None, screenshot_dir=str(tmp_path)).run()
    assert not game.errors and not game.exit_dialog and game.page == "city"
    assert (game.sold, game.swapped, game.bought, game.vouchers) == ([], 0, [], 850)
    assert (result.sold, result.swapped, result.bought) == (0, 0, 0)
