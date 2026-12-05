"""EvalHarness: runs the Pi coding agent on benchmarks via Harbor."""


class EvalHarnessError(Exception):
    """An expected failure; the CLI prints its message and exits 1."""
