from __future__ import annotations

import json
import os

import pytest

from teleprompter.core.settings import RehearsalRun, Settings
from teleprompter.storage.store import (
    MAX_SLOT_CHARS,
    MAX_SLOTS,
    SCHEMA_VERSION,
    AppData,
    LoadProblem,
    import_legacy,
    load,
    save,
)


@pytest.fixture
def state_path(tmp_path):
    return tmp_path / "state.json"


def test_loading_a_missing_file_returns_defaults(state_path):
    result = load(state_path)
    assert result.problem is LoadProblem.MISSING
    assert result.ok
    assert result.data.settings == Settings()


def test_save_then_load_round_trips(state_path):
    data = AppData(settings=Settings(speed=6.5, mirror_y=True), last_text="hello")
    data.save_slot("Opening", "Good evening.")
    save(data, state_path)

    loaded = load(state_path).data
    assert loaded.settings.speed == pytest.approx(6.5)
    assert loaded.settings.mirror_y is True
    assert loaded.last_text == "hello"
    assert loaded.slots["Opening"].text == "Good evening."


def test_save_writes_a_versioned_payload(state_path):
    save(AppData(), state_path)
    payload = json.loads(state_path.read_text(encoding="utf-8"))
    assert payload["version"] == SCHEMA_VERSION


def test_save_leaves_no_temporary_files_behind(state_path):
    save(AppData(last_text="x"), state_path)
    save(AppData(last_text="y"), state_path)
    assert not list(state_path.parent.glob("*.tmp"))


def test_the_previous_generation_is_kept_as_a_backup(state_path):
    save(AppData(last_text="first"), state_path)
    save(AppData(last_text="second"), state_path)
    backup = state_path.with_suffix(state_path.suffix + ".bak")
    assert json.loads(backup.read_text(encoding="utf-8"))["last_text"] == "first"


def test_a_truncated_file_recovers_from_the_backup(state_path):
    save(AppData(last_text="good"), state_path)
    save(AppData(last_text="newer"), state_path)
    state_path.write_text('{"version": 2, "last_te', encoding="utf-8")  # killed mid-write

    result = load(state_path)
    assert result.problem is LoadProblem.RECOVERED_FROM_BACKUP
    assert result.data.last_text == "good"


def test_both_copies_corrupt_reports_loudly_instead_of_losing_data_silently(state_path):
    backup = state_path.with_suffix(state_path.suffix + ".bak")
    state_path.write_text("{{{", encoding="utf-8")
    backup.write_text("}}}", encoding="utf-8")

    result = load(state_path)
    assert result.problem is LoadProblem.CORRUPT
    assert not result.ok
    assert result.detail


def test_legacy_v1_payload_migrates(tmp_path):
    legacy = tmp_path / ".teleprompter.json"
    legacy.write_text(
        json.dumps({"slots": {"Intro": "Hello there"}, "last_text": "draft"}),
        encoding="utf-8",
    )
    data = import_legacy(legacy)
    assert data is not None
    assert data.slots["Intro"].text == "Hello there"
    assert data.last_text == "draft"
    assert data.settings == Settings()


def test_legacy_import_returns_none_when_absent(tmp_path):
    assert import_legacy(tmp_path / "nothing.json") is None


def test_legacy_import_survives_a_corrupt_file(tmp_path):
    legacy = tmp_path / ".teleprompter.json"
    legacy.write_text("not json", encoding="utf-8")
    assert import_legacy(legacy) is None


def test_from_dict_tolerates_junk():
    assert AppData.from_dict("nonsense").last_text == ""
    assert AppData.from_dict({"slots": "nope"}).slots == {}
    assert AppData.from_dict({"recent_files": [1, "ok", None]}).recent_files == ["ok"]


def test_slot_names_are_trimmed_and_blank_names_rejected():
    data = AppData()
    assert data.save_slot("  Intro  ", "text") is True
    assert "Intro" in data.slots
    assert data.save_slot("   ", "text") is False


def test_oversized_slot_text_is_rejected():
    data = AppData()
    assert data.save_slot("huge", "x" * (MAX_SLOT_CHARS + 1)) is False


def test_slot_count_is_capped():
    data = AppData()
    for i in range(MAX_SLOTS):
        data.save_slot(f"slot{i}", "x")
    assert data.save_slot("one too many", "x") is False
    assert data.save_slot("slot0", "overwrite still works") is True


def test_deleting_a_slot():
    data = AppData()
    data.save_slot("gone", "text")
    assert data.delete_slot("gone") is True
    assert data.delete_slot("gone") is False


def test_recent_files_deduplicate_and_cap():
    data = AppData()
    for i in range(30):
        data.remember_file(f"/scripts/{i}.txt")
    data.remember_file("/scripts/0.txt")
    assert data.recent_files[0] == "/scripts/0.txt"
    assert len(data.recent_files) <= 12
    assert len(set(data.recent_files)) == len(data.recent_files)


def test_rehearsals_are_newest_first_and_capped():
    data = AppData()
    for i in range(40):
        data.add_rehearsal(RehearsalRun(finished_at=str(i), duration_seconds=60, word_count=100))
    assert data.rehearsals[0].finished_at == "39"
    assert len(data.rehearsals) <= 20


def test_rehearsal_average_wpm():
    run = RehearsalRun(finished_at="", duration_seconds=120, word_count=300)
    assert run.average_wpm == 150


def test_rehearsal_average_wpm_without_duration():
    assert RehearsalRun(finished_at="", duration_seconds=0, word_count=10).average_wpm == 0


def test_an_infinite_number_in_the_history_does_not_stop_the_app_loading(state_path):
    payload = AppData(last_text="still here").to_dict()
    payload["rehearsals"] = [{"finished_at": "x", "duration_seconds": 60, "word_count": 0}]
    text = json.dumps(payload).replace('"word_count": 0', '"word_count": 1e999')
    state_path.write_text(text, encoding="utf-8")

    result = load(state_path)
    assert result.ok
    assert result.data.last_text == "still here"
    assert result.data.rehearsals == []


@pytest.mark.parametrize(
    "content", ["[" * 200_000, "[]", "null", '"text"'], ids=["deep", "list", "null", "string"]
)
def test_valid_json_of_the_wrong_shape_counts_as_damage(state_path, content):
    state_path.write_text(content, encoding="utf-8")
    assert load(state_path).problem is LoadProblem.CORRUPT


def test_a_damaged_file_survives_the_saves_that_follow(state_path):
    damaged = '{"version": 2, "last_text": "the only copy'
    state_path.write_text(damaged, encoding="utf-8")

    data = load(state_path).data
    save(data, state_path)
    save(data, state_path)

    kept = state_path.with_suffix(state_path.suffix + ".damaged")
    assert kept.read_text(encoding="utf-8") == damaged


def _script(text: str) -> AppData:
    data = AppData()
    data.last_text = text
    return data


def _stored(path) -> str:
    return json.loads(path.read_text(encoding="utf-8"))["last_text"]


def test_a_damaged_file_never_replaces_the_good_backup(state_path):
    save(_script("first"), state_path)
    save(_script("second"), state_path)
    state_path.write_text("{broken", encoding="utf-8")

    recovered = load(state_path)
    assert recovered.problem is LoadProblem.RECOVERED_FROM_BACKUP
    save(recovered.data, state_path)

    assert state_path.with_suffix(".json.damaged").read_text(encoding="utf-8") == "{broken"
    assert _stored(state_path.with_suffix(".json.bak")) == "first"
    assert _stored(state_path) == "first"


def test_a_locked_file_is_reported_and_survives_the_next_save(state_path, monkeypatch):
    save(_script("precious"), state_path)

    def refuse(_path):
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr("teleprompter.storage.store._read_json", refuse)
        result = load(state_path)
    assert result.problem is LoadProblem.UNREADABLE

    save(result.data, state_path)
    save(result.data, state_path)
    assert _stored(state_path.with_suffix(".json.damaged")) == "precious"


def test_a_save_that_fails_at_the_last_step_leaves_the_old_file(state_path, monkeypatch):
    save(_script("old"), state_path)
    replace = os.replace

    def refuse_the_state_file(source, target):
        if os.fspath(target) == os.fspath(state_path):
            raise PermissionError("in use")
        replace(source, target)

    monkeypatch.setattr("teleprompter.storage.store.os.replace", refuse_the_state_file)
    with pytest.raises(PermissionError):
        save(_script("new"), state_path)
    assert _stored(state_path) == "old"
    assert [p.name for p in state_path.parent.glob("*.tmp")] == []


def test_half_a_surrogate_pair_can_be_saved(state_path):
    save(_script("ok \ud83d"), state_path)
    assert load(state_path).data.last_text == "ok \ud83d"


def test_rehearsals_with_impossible_durations_are_dropped():
    runs = [{"duration_seconds": value, "word_count": 5} for value in (float("nan"), 60.0)]
    assert len(AppData.from_dict({"rehearsals": runs}).rehearsals) == 1


def test_old_data_is_only_looked_for_next_to_the_real_state_file(state_path, monkeypatch):
    monkeypatch.setattr(
        "teleprompter.storage.store.import_legacy", lambda: pytest.fail("looked for it")
    )
    assert load(state_path).problem is LoadProblem.MISSING
