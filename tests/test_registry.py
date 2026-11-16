import pytest

from evalharness.core.registry import Registry, UnknownBenchmarkError


def test_discovers_folder_plugins_and_reports_broken_ones(registry):
    assert registry.names() == ["fake", "fake-locked"]
    assert "broken" in registry.errors
    assert registry.get("fake").default_version == "1.0"


def test_unknown_benchmark(registry):
    with pytest.raises(UnknownBenchmarkError, match="Known: fake, fake-locked"):
        registry.get("nope")


def test_builtin_benchmarks_load_cleanly():
    from evalharness.core.registry import discover

    registry = discover(use_entry_points=False)
    assert registry.errors == {}
    assert "swebench-pro-v2" in registry.names()


def test_load_error_is_shown_for_hyphenated_names():
    reg = Registry(errors={"swebench_pro_v2": "ImportError: boom"})
    with pytest.raises(UnknownBenchmarkError, match="failed to load: ImportError: boom"):
        reg.get("swebench-pro-v2")
