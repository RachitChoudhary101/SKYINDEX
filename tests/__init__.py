# Makes `tests` importable as a package, so `python -m unittest discover -s tests
# -t .` works as well as pytest. Intentionally empty — each test module puts the
# project root on sys.path itself, so no import order matters.
