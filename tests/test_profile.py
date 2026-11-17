import json

import pytest

from evalharness.profile import ProfileError, load_profile


def test_extensions_parse_short_and_long_form(profile_dir):
    profile = load_profile(profile_dir / "profile.yaml")
    assert [e.resolved_name for e in profile.extensions] == ["plan-first", "multi", "budget"]
    assert profile.merged_env() == {"BUDGET_USD": "2.00"}


def _entries(tmp_path, ext_dir):
    (tmp_path / "p.yaml").write_text(f"name: p\nmodel: openai/x\nextensions: [./{ext_dir}]\n")
    return load_profile(tmp_path / "p.yaml").extensions[0].entry_points()


def test_entry_points_from_manifest(tmp_path):
    ext = tmp_path / "manifest" / "ext"
    ext.mkdir(parents=True)
    (ext / "a.ts").write_text("")
    (ext / "b.ts").write_text("")
    (ext / "notes.md").write_text("")
    (ext.parent / "package.json").write_text(json.dumps({"pi": {"extensions": ["./ext"]}}))
    assert _entries(tmp_path, "manifest") == ["ext/a.ts", "ext/b.ts"]


def test_entry_points_from_main_and_index(tmp_path):
    main = tmp_path / "main" / "dist"
    main.mkdir(parents=True)
    (main / "main.js").write_text("")
    (main.parent / "package.json").write_text(json.dumps({"main": "dist/main.js"}))
    assert _entries(tmp_path, "main") == ["dist/main.js"]

    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "index.ts").write_text("")
    (tmp_path / "plain" / "other.ts").write_text("")
    assert _entries(tmp_path, "plain") == ["index.ts"]


def test_empty_extension_dir_fails(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ProfileError, match="No extension files"):
        _entries(tmp_path, "empty")


def test_entry_outside_extension_fails(tmp_path):
    (tmp_path / "outside.ts").write_text("")
    (tmp_path / "escape").mkdir()
    (tmp_path / "escape" / "package.json").write_text(json.dumps({"main": "../outside.ts"}))
    with pytest.raises(ProfileError, match="outside"):
        _entries(tmp_path, "escape")


def test_missing_local_extension_fails(tmp_path):
    (tmp_path / "p.yaml").write_text("name: p\nmodel: openai/x\nextensions: [./nope.ts]\n")
    with pytest.raises(ProfileError, match="not found"):
        load_profile(tmp_path / "p.yaml")


def test_single_file_extension_rejected(tmp_path):
    (tmp_path / "hello.ts").write_text("")
    (tmp_path / "p.yaml").write_text("name: p\nmodel: openai/x\nextensions: [./hello.ts]\n")
    with pytest.raises(ProfileError, match="extensions must be folders"):
        load_profile(tmp_path / "p.yaml")


def test_duplicate_names_fail(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.ts").write_text("")
    (tmp_path / "p.yaml").write_text("name: p\nmodel: openai/x\nextensions: [./a, ./a]\n")
    with pytest.raises(ProfileError, match="resolve to the name"):
        load_profile(tmp_path / "p.yaml")


def test_env_conflict_fails(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.ts").write_text("")
    (tmp_path / "p.yaml").write_text(
        "name: p\nmodel: openai/x\nenv: {X: '1'}\nextensions: [{source: ./a, env: {X: '2'}}]\n"
    )
    with pytest.raises(ProfileError, match="different values"):
        load_profile(tmp_path / "p.yaml")


def test_unknown_keys_rejected(tmp_path):
    (tmp_path / "p.yaml").write_text("name: p\nmodel: openai/x\nthinkin: high\n")
    with pytest.raises(ValueError):
        load_profile(tmp_path / "p.yaml")


def test_hash_tracks_extension_file_content(profile_dir):
    before = load_profile(profile_dir / "profile.yaml").content_hash()
    (profile_dir / "extensions" / "plan-first" / "plan-first.ts").write_text("// changed\n")
    after = load_profile(profile_dir / "profile.yaml").content_hash()
    assert before != after


def test_extension_dependencies_must_be_installed(tmp_path):
    ext = tmp_path / "deps"
    ext.mkdir()
    (ext / "index.ts").write_text("")
    (ext / "package.json").write_text(json.dumps({"dependencies": {"left-pad": "1.3.0", "@acme/x": "1.0.0"}}))
    with pytest.raises(ProfileError, match="missing dependencies @acme/x, left-pad"):
        _entries(tmp_path, "deps")

    for dep in ("left-pad", "@acme/x"):
        (ext / "node_modules" / dep).mkdir(parents=True)
        (ext / "node_modules" / dep / "package.json").write_text("{}")
    assert _entries(tmp_path, "deps") == ["index.ts"]


def test_unquoted_thinking_off(tmp_path):
    (tmp_path / "p.yaml").write_text("name: a\nmodel: p/m\nthinking: off\n")
    assert load_profile(tmp_path / "p.yaml").thinking == "off"


@pytest.mark.parametrize("thinking", ["", "thinking: off\n"])
def test_thinking_budget_needs_a_thinking_level(tmp_path, thinking):
    (tmp_path / "p.yaml").write_text(f"name: a\nmodel: p/m\nthinking_budget: true\n{thinking}")
    with pytest.raises(ValueError, match="thinking_budget needs a thinking level"):
        load_profile(tmp_path / "p.yaml")


@pytest.mark.parametrize("version", ["latest", "../x", "1.5/2"])
def test_pi_version_must_be_exact(tmp_path, version):
    (tmp_path / "p.yaml").write_text(f"name: a\nmodel: p/m\npi_version: '{version}'\n")
    with pytest.raises(ValueError, match="exact version"):
        load_profile(tmp_path / "p.yaml")


def test_hash_ignores_location_and_junk_but_not_installed_deps(tmp_path):
    hashes = []
    for d in ("one", "two"):
        root = tmp_path / d
        (root / "ext").mkdir(parents=True)
        (root / "ext" / "index.ts").write_text("x")
        (root / "t.md").write_text("hi")
        (root / "a.yaml").write_text("name: a\nmodel: p/m\nprompt_template: t.md\nextensions: [./ext]\n")
        hashes.append(load_profile(root / "a.yaml").content_hash())
    assert hashes[0] == hashes[1]

    ext = tmp_path / "one" / "ext"
    (ext / ".index.ts.swp").write_text("junk")
    (ext / "__pycache__").mkdir()
    (ext / "__pycache__" / "x.pyc").write_text("1")
    assert load_profile(tmp_path / "one" / "a.yaml").content_hash() == hashes[0]

    (ext / "node_modules").mkdir()
    (ext / "node_modules" / ".package-lock.json").write_text('{"lockfileVersion": 3}')
    assert load_profile(tmp_path / "one" / "a.yaml").content_hash() != hashes[0]


def test_bad_extension_package_json_is_a_profile_error(tmp_path):
    (tmp_path / "ext").mkdir()
    (tmp_path / "ext" / "index.ts").write_text("x")
    (tmp_path / "ext" / "package.json").write_text("{bad")
    (tmp_path / "a.yaml").write_text("name: a\nmodel: p/m\nextensions: [./ext]\n")
    with pytest.raises(ProfileError, match="Invalid"):
        load_profile(tmp_path / "a.yaml")
