"""Minimal stand-in for `plotly.graph_objects`, used only by the test suite.

THIS STUB DELIBERATELY REPRODUCES ONE REAL PLOTLY CRASH.

`add_vline(..., annotation_text=...)` on a date axis raises TypeError inside
Plotly's own annotation helper, which positions the label by averaging the
shape's endpoints:

    def _mean(x): return float(sum(x)) / len(x)

For a vertical line both endpoints are the same x value, so it computes
sum([timestamp, timestamp]). Python's sum() starts its total at the integer 0,
so the first addition is 0 + Timestamp, which has no meaning and raises. It has
nothing to do with this project's data — any annotated vline on a time axis hits
it, which is why every marker in app.py is drawn as add_shape() plus a separate
add_annotation().

That bug shipped once here, because an earlier version of this stub recorded the
call and did nothing. A stub that accepts what the real library rejects
manufactures false confidence, so the arithmetic is replicated below and the
regression cannot come back unnoticed.
"""


class _Trace:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        # Touch x and y. A typo'd column reference or a None series should fail
        # here, inside the test, rather than silently render an empty chart.
        for axis in ("x", "y"):
            value = kwargs.get(axis)
            if value is not None and not isinstance(value, (int, float, str)):
                len(value)


class Scatter(_Trace):
    pass


class Bar(_Trace):
    pass


class Heatmap(_Trace):
    pass


def _midpoint_like_plotly(a, b):
    """Exactly what plotly.shapeannotation does to place an annotation."""
    return float(sum([a, b])) / 2


class Figure:
    def __init__(self, data=None, layout=None):
        self.traces = []
        self.layout_calls = []
        self.shapes = []
        self.annotations = []
        if data is not None:
            for trace in (data if isinstance(data, (list, tuple)) else [data]):
                self.add_trace(trace)

    def add_trace(self, trace, **k):
        self.traces.append(trace)
        return self

    def update_layout(self, **kwargs):
        self.layout_calls.append(kwargs)
        return self

    def update_xaxes(self, **kwargs):
        return self

    def update_yaxes(self, **kwargs):
        return self

    def update_traces(self, **kwargs):
        return self

    def add_shape(self, **kwargs):
        self.shapes.append(kwargs)
        return self

    def add_annotation(self, **kwargs):
        self.annotations.append(kwargs)
        return self

    def _line(self, kind, value, kwargs):
        if any(key.startswith("annotation") for key in kwargs):
            # Replicate the real failure path rather than smoothing it over.
            _midpoint_like_plotly(value, value)
        self.shapes.append({kind: value, **kwargs})
        return self

    def add_vline(self, x=None, **kwargs):
        return self._line("vline", x, kwargs)

    def add_hline(self, y=None, **kwargs):
        return self._line("hline", y, kwargs)

    def to_html(self, *a, **k):
        return "<div></div>"
