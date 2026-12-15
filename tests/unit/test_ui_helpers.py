"""Chart-choosing helper used by the AI pages (dashboard/ai_common.py)."""
import ai_common as ui


def test_category_breakdown_gets_a_bar_chart():
    """Two columns, text label + number -> horizontal bar chart."""
    fig = ui.auto_chart(["category", "revenue"], [["Home", 10.0], ["Toys", 5.0]])
    assert fig is not None and fig.data[0].type == "bar" and fig.data[0].orientation == "h"


def test_time_series_gets_a_line_chart():
    """A first column named month/week/date -> line chart."""
    fig = ui.auto_chart(["month", "revenue"], [["2026-01-01", 1.0], ["2026-02-01", 2.0]])
    assert fig is not None and fig.data[0].type == "scatter"


def test_unsuitable_shapes_get_no_chart():
    """A single row, a single column, or no numeric column -> no chart (None), never an error."""
    assert ui.auto_chart(["a", "b"], [["x", 1]]) is None
    assert ui.auto_chart(["a"], [[1], [2]]) is None
    assert ui.auto_chart(["a", "b"], [["x", "y"], ["z", "w"]]) is None


def test_long_breakdowns_are_cut_to_15_bars():
    """Only the first 15 categories are plotted so the chart stays readable."""
    fig = ui.auto_chart(["c", "v"], [[f"c{i}", float(i)] for i in range(40)])
    assert len(fig.data[0].y) == 15
