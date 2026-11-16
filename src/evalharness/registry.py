"""Finds benchmark plugins.

Two sources:
1. Sub-packages of ``evalharness.benchmarks`` - each folder is one benchmark.
2. Entry points in the ``evalharness.benchmarks`` group (external packages).

A plugin that fails to import is reported, not fatal, so one broken benchmark
never blocks the others.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from types import ModuleType

from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark

ENTRY_POINT_GROUP = "evalharness.benchmarks"
BUILTIN_PACKAGE = "evalharness.benchmarks"


class UnknownBenchmarkError(EvalHarnessError):
    pass


@dataclass
class Registry:
    benchmarks: dict[str, type[Benchmark]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)

    def register(self, cls: type[Benchmark], origin: str) -> None:
        if cls.name in self.benchmarks and self.benchmarks[cls.name] is not cls:
            self.errors[origin] = f"duplicate benchmark name {cls.name!r}"
            return
        self.benchmarks[cls.name] = cls

    def get(self, name: str) -> Benchmark:
        cls = self.benchmarks.get(name)
        if cls is None:
            # Load errors are keyed by module/entry-point name, e.g. swebench_pro_v2 for swebench-pro-v2.
            error = self.errors.get(name) or self.errors.get(name.replace("-", "_"))
            hint = f" (failed to load: {error})" if error else ""
            known = ", ".join(sorted(self.benchmarks)) or "none"
            raise UnknownBenchmarkError(f"Unknown benchmark {name!r}{hint}. Known: {known}")
        return cls()

    def names(self) -> list[str]:
        return sorted(self.benchmarks)


def discover(package: str = BUILTIN_PACKAGE, use_entry_points: bool = True) -> Registry:
    registry = Registry()
    pkg = importlib.import_module(package)
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue
        origin = info.name
        try:
            module = _load_plugin_module(f"{package}.{info.name}", info.ispkg)
        except Exception as exc:  # noqa: BLE001 - report and continue
            registry.errors[origin] = f"{type(exc).__name__}: {exc}"
            continue
        found = _benchmark_classes(module)
        if not found:
            registry.errors[origin] = "no Benchmark subclass found"
        for cls in found:
            registry.register(cls, origin)

    if use_entry_points:
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                cls = ep.load()
            except Exception as exc:  # noqa: BLE001
                registry.errors[ep.name] = f"{type(exc).__name__}: {exc}"
                continue
            if not (inspect.isclass(cls) and issubclass(cls, Benchmark)):
                registry.errors[ep.name] = "entry point is not a Benchmark subclass"
                continue
            registry.register(cls, ep.name)
    return registry


def _load_plugin_module(module_name: str, is_package: bool) -> ModuleType:
    if is_package:
        try:
            return importlib.import_module(f"{module_name}.plugin")
        except ModuleNotFoundError as exc:
            if exc.name != f"{module_name}.plugin":
                raise
    return importlib.import_module(module_name)


def _benchmark_classes(module: ModuleType) -> list[type[Benchmark]]:
    return [
        obj
        for obj in vars(module).values()
        if inspect.isclass(obj)
        and issubclass(obj, Benchmark)
        and not inspect.isabstract(obj)
        and obj.__module__ == module.__name__
        and getattr(obj, "name", None)
    ]
