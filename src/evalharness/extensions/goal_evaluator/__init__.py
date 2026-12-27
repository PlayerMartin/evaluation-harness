"""Goal evaluator, the part outside the container (specs/features/goal-evaluator.md)."""

from evalharness.extension import Extension
from evalharness.extensions.goal_evaluator.metrics import write_evaluator_metrics

EXTENSION = Extension(name="goal_evaluator", after_attempt=write_evaluator_metrics)
