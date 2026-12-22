"""One house with known geometry, drawn in the styles real plans come in (see benchmarks/)."""
import pytest

from benchmarks.run import ALL, run_style


@pytest.mark.parametrize("style", ALL)
def test_house_is_read_correctly_in_every_drawing_style(style):
    _, got = run_style(style)
    assert got["walls"] >= 0.98
    assert got["rooms"] == 1.0
    assert got["doors"] >= 0.9 and got["windows"] >= 0.9
    assert got["scale_error"] <= 0.01
    assert got["door_width_error"] <= 0.08 and got["window_width_error"] <= 0.08
