"""Built-in extensions, one folder each (AGENT-18); those with hooks are listed here (AGENT-19)."""

from evalharness.extensions import goal_evaluator, graphify

EXTENSIONS = (goal_evaluator.EXTENSION, graphify.EXTENSION)
