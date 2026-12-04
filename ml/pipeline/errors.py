"""Expected, user-facing failures.

The CLI catches PipelineError and prints its message without a traceback.
Anything else is a bug and keeps its traceback.
"""


class PipelineError(Exception):
    """An expected failure with a clear message (bad AOI, too cloudy, auth missing, ...)."""
