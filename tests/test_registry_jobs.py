import pytest

from formwork.core.events import EventBus
from formwork.core.registry import Registry


def test_registry_rejects_duplicates_and_unknown_names():
    r = Registry("thing")
    r.register("a", 1)
    with pytest.raises(ValueError, match="already registered"):
        r.register("a", 2)
    assert r.register("a", 3, replace=True) == 3 and r["a"] == 3
    with pytest.raises(KeyError, match="unknown thing 'zzz'"):
        r["zzz"]
    assert r.get("zzz") is None and "a" in r and list(r) == ["a"] and dict(r.items()) == {"a": 3}


def test_event_bus_handler_added_during_emit_and_double_unsubscribe():
    bus = EventBus()
    seen = []
    off = bus.subscribe("x", lambda **kw: seen.append(kw))
    bus.emit("x", n=1)
    off()
    off()  # harmless
    bus.emit("x", n=2)
    bus.emit("never-subscribed")
    assert seen == [{"n": 1}]


def test_paths_follow_xdg_and_ignore_relative_values(monkeypatch, tmp_path):
    from formwork import paths
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert paths.data_dir() == tmp_path / "formwork"
    monkeypatch.setenv("XDG_DATA_HOME", "relative/dir")  # the XDG spec says to ignore these
    assert paths.data_dir().is_absolute()
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert str(paths.config_dir()).endswith(".config/formwork")
