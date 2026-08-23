"""Minimal stand-in for the `streamlit` package, used only by the test suite.

WHY A STUB AND NOT THE REAL LIBRARY
-----------------------------------
`app.py` is a Streamlit script: it has no functions to import and call, it runs
top to bottom and paints as it goes. That makes it the one file in the project
that is easy to leave untested, and it is also the file holding every guard
clause that decides what a judge sees when a data file is missing.

Substituting this module for the real one lets the test suite execute app.py's
real logic — every filter, every guard, every chart it decides to build — and
then assert on what it did. What this cannot test is rendering: whether Streamlit
actually draws the widget, or whether Plotly produces the right pixels. That
limitation is real and is stated in METHODOLOGY.md rather than papered over.

Widget return values are driven by environment variables so a test can force a
specific scenario (an empty basket, a narrowed date range) from the outside
without editing app.py.
"""
import os
import sys

# Every call is appended here, so a test can assert the script ran to completion
# rather than bailing out early at a guard clause it did not expect.
CALLS: list[str] = []


def _rec(name: str) -> None:
    CALLS.append(name)


class Stopped(Exception):
    """Raised by st.stop(), which really does halt a Streamlit script."""


def stop():
    _rec("stop")
    raise Stopped()


class _Ctx:
    """Stands in for a column, tab, sidebar, expander or container."""

    def __init__(self, label: str = ""):
        self.label = label

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    # Columns and tabs are used both as context managers and directly, as in
    # col1.metric(...), so unknown attributes have to resolve to something
    # callable rather than raising.
    def __getattr__(self, name):
        def call(*a, **k):
            _rec(f"ctx.{name}")
            if name == "columns":
                return columns(*a, **k)
            if name == "tabs":
                return tabs(*a, **k)
            if name in ("expander", "container"):
                return _Ctx()
            return None
        return call


def columns(spec, **k):
    _rec("columns")
    n = spec if isinstance(spec, int) else len(spec)
    return [_Ctx(f"col{i}") for i in range(n)]


def tabs(labels, **k):
    _rec("tabs")
    return [_Ctx(str(label)) for label in labels]


sidebar = _Ctx("sidebar")


def expander(*a, **k):
    _rec("expander")
    return _Ctx()


def container(*a, **k):
    _rec("container")
    return _Ctx()


def form(*a, **k):
    _rec("form")
    return _Ctx()


class _Cache:
    """@st.cache_data - a pass-through decorator, plus .clear()."""

    def __call__(self, func=None, **kwargs):
        if func is None:
            return lambda f: self(f)
        return func

    def clear(self):
        _rec("cache_data.clear")


cache_data = _Cache()
cache_resource = _Cache()


# --- widgets: environment-driven so tests can force a scenario ---------------

def multiselect(label, options, default=None, **k):
    _rec("multiselect")
    forced = os.environ.get("STUB_MULTISELECT")
    if forced is not None:
        if forced == "":          # deliberately empty, to test the guard clause
            return []
        wanted = forced.split(",")
        return [o for o in options if str(o) in wanted]
    return list(default) if default is not None else list(options)


def slider(label, min_value=None, max_value=None, value=None, **k):
    _rec("slider")
    # The real date slider hands back datetime.date objects, not ints, so the
    # date case gets its own variable rather than trying to guess from the text.
    forced_dates = os.environ.get("STUB_DATE_RANGE")
    if forced_dates is not None:
        import datetime
        low, high = forced_dates.split("|")
        return (datetime.date.fromisoformat(low),
                datetime.date.fromisoformat(high))
    forced = os.environ.get("STUB_SLIDER")
    if forced is not None:
        low, high = forced.split("|")
        return (int(low), int(high))
    if value is not None:
        return value
    return (min_value, max_value)


def button(label, **k):
    _rec("button")
    return os.environ.get("STUB_BUTTON", "") == label


def checkbox(label, value=False, **k):
    _rec("checkbox")
    forced = os.environ.get("STUB_CHECKBOX")
    return (forced == "1") if forced is not None else value


def selectbox(label, options, index=0, **k):
    _rec("selectbox")
    return options[index] if options else None


def radio(label, options, index=0, **k):
    _rec("radio")
    return options[index] if options else None


def date_input(label, value=None, **k):
    _rec("date_input")
    return value


def download_button(label, data=None, **k):
    _rec("download_button")
    # Touch the payload. app.py builds the CSV lazily inside the call, so a bad
    # column reference in it would otherwise never be evaluated.
    if data is not None:
        len(data)
    return False


# --- output calls -----------------------------------------------------------
# These record the call and touch their arguments hard enough to surface a bad
# reference. A stub that accepts anything silently would let a typo'd column
# name pass every test and fail only in front of a judge.

def _passthrough(name):
    def call(*a, **k):
        _rec(name)
        for arg in a:
            if hasattr(arg, "shape"):
                arg.shape           # a real attribute access on a DataFrame
            elif isinstance(arg, str):
                len(arg)
        return None
    return call


for _name in ("title", "subheader", "header", "caption", "markdown", "write",
              "text", "code", "latex", "error", "warning", "info", "success",
              "divider", "dataframe", "table", "json", "metric", "plotly_chart",
              "pyplot", "altair_chart", "set_page_config", "rerun", "toast",
              "progress", "image", "spinner", "empty", "balloons"):
    setattr(sys.modules[__name__], _name, _passthrough(_name))


def metric(label, value=None, delta=None, **k):
    _rec("metric")
    if isinstance(value, str):
        len(value)
    return None
