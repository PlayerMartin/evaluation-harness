import pytest

from evalharness.core.registry import UnknownBenchmarkError


def test_discovers_folder_plugins_and_reports_broken_ones(registry):
    assert registry.names() == ["fake", "fake-locked"]
    assert "broken" in registry.errors
    assert registry.get("fake").default_version == "1.0"


def test_unknown_benchmark(registry):
    with pytest.raises(UnknownBenchmarkError, match="Known: fake, fake-locked"):
        registry.get("nope")


def test_builtin_package_has_no_adapters_yet():
    from evalharness.core.registry import discover

    assert discover(use_entry_points=False).names() == []
