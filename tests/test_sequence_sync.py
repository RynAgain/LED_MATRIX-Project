"""load_config must self-heal the carousel sequence against the registry.

The updater preserves the device's local config.json across updates, so
new features can only reach the carousel through this merge. Five
features had silently drifted out before it existed.
"""

import json

import pytest

from src.main import load_config, _sync_sequence_with_registry
from src.feature_registry import FEATURE_MODULES


def _write(tmp_path, config):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(config))
    return str(p)


def test_missing_features_are_appended_and_persisted(tmp_path):
    config = {"sequence": [{"name": "snake", "type": "game", "enabled": False}]}
    path = _write(tmp_path, config)
    _sync_sequence_with_registry(config, path)

    names = [i["name"] for i in config["sequence"]]
    assert set(names) == set(FEATURE_MODULES) | {"snake"}
    # Existing entries keep their state; new ones default enabled.
    by_name = {i["name"]: i for i in config["sequence"]}
    assert by_name["snake"]["enabled"] is False
    assert by_name["dungeon"]["enabled"] is True
    assert by_name["missile_command"]["type"] == "game"
    assert by_name["rain_radar"]["type"] == "effect"
    # And the merge was written back for the toggle screen / web panel.
    on_disk = json.loads(open(path).read())
    assert {i["name"] for i in on_disk["sequence"]} == set(names)


def test_complete_sequence_is_untouched(tmp_path):
    config = {"sequence": [{"name": n, "type": "effect", "enabled": True}
                           for n in FEATURE_MODULES]}
    path = _write(tmp_path, config)
    before = json.dumps(config)
    _sync_sequence_with_registry(config, path)
    assert json.dumps(config) == before
    # No write-back needed either.
    assert json.loads(open(path).read()) != {}


def test_malformed_sequence_does_not_raise(tmp_path):
    for bad in ({}, {"sequence": "nope"}, {"sequence": [42]}):
        path = _write(tmp_path, dict(bad))
        _sync_sequence_with_registry(bad, path)   # must not raise


def test_unwritable_path_does_not_raise():
    config = {"sequence": []}
    _sync_sequence_with_registry(config, "Z:/nonexistent/nowhere.json")
    # Merge still happened in memory even though persisting failed.
    assert {i["name"] for i in config["sequence"]} == set(FEATURE_MODULES)


def test_committed_config_contains_every_registry_feature():
    """The shipped default config must not drift from the registry again."""
    cfg = json.load(open("config/config.json"))
    names = {i["name"] for i in cfg["sequence"]}
    missing = set(FEATURE_MODULES) - names
    assert not missing, f"features missing from config.json sequence: {missing}"


def _full(enabled=True):
    return [{"name": n, "type": "effect", "enabled": enabled} for n in sorted(FEATURE_MODULES)]


def test_retired_features_are_removed_and_persisted(tmp_path):
    sequence = _full()
    sequence.insert(3, {"name": "zelda_quest", "type": "effect", "enabled": True})
    sequence.append({"name": "retired_game", "type": "game", "enabled": False})
    sequence[0]["enabled"] = False
    config = {"display_duration": 45, "sequence": sequence}
    path = _write(tmp_path, config)
    _sync_sequence_with_registry(config, path)

    names = [i["name"] for i in config["sequence"]]
    assert names == sorted(FEATURE_MODULES)
    assert config["sequence"][0]["enabled"] is False
    on_disk = json.loads(open(path).read())
    assert on_disk == config and on_disk["display_duration"] == 45


def test_malformed_entries_are_left_alone(tmp_path):
    odd = [42, {"type": "effect"}, {"name": 7, "enabled": True}]
    config = {"sequence": _full() + odd}
    path = _write(tmp_path, config)
    _sync_sequence_with_registry(config, path)
    assert config["sequence"][-3:] == odd


def test_never_prunes_down_to_nothing_enabled(tmp_path):
    config = {"sequence": _full(enabled=False)
              + [{"name": "zelda_quest", "type": "effect", "enabled": True}]}
    path = _write(tmp_path, config)
    before = open(path).read()
    _sync_sequence_with_registry(config, path)
    assert config["sequence"][-1]["name"] == "zelda_quest"
    assert open(path).read() == before


def test_failed_write_keeps_the_original_file(tmp_path, monkeypatch):
    config = {"sequence": _full() + [{"name": "zelda_quest", "type": "effect", "enabled": True}]}
    path = _write(tmp_path, config)
    before = open(path).read()

    def broken_dump(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr("src.main.json.dump", broken_dump)
    _sync_sequence_with_registry(config, path)
    assert open(path).read() == before
    json.loads(before)


def test_device_config_from_before_removals_boots_clean(tmp_path, monkeypatch):
    """A real pre-removal config loads, prunes once, then validates with no unknown names."""
    import src.main as main
    from src.config_validator import validate_config

    old = json.load(open("config/config.json"))
    old["sequence"].append({"name": "zelda_quest", "type": "effect", "enabled": True})
    (tmp_path / "config").mkdir()
    path = tmp_path / "config" / "config.json"
    path.write_text(json.dumps(old, indent=2))
    monkeypatch.setattr(main, "PROJECT_ROOT", str(tmp_path))

    loaded = main.load_config()
    assert [i for i in loaded["sequence"] if i.get("enabled")]
    assert "zelda_quest" not in {i["name"] for i in loaded["sequence"]}
    errors = [e for e in validate_config(str(path)) if e.severity == "error"]
    assert not errors, [str(e) for e in errors]
    first = path.read_text()
    main.load_config()
    assert path.read_text() == first
    assert not list((tmp_path / "config").glob("*.tmp"))
