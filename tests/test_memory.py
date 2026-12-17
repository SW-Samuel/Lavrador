from hmai.memory.database import Memory


def test_persistence_across_sessions(tmp_path):
    db = tmp_path / "m.sqlite3"
    m = Memory(db)
    m.change_item("milk", 2)
    m.save_calendar(1, "summer", 4, 0.9, "ocr")
    m.save_flags("Y1-summer-4", {"cow_cared"})
    m.record_talk("celia", "Y1-summer-4")
    m.record_outcome("care_cow", "care_cow", True, 12.0, 1.2, 2, "summer")
    first = m.session_id
    m.close()

    m2 = Memory(db)
    assert m2.session_id != first
    assert m2.inventory() == {"milk": 2}
    assert m2.load_calendar()["season"] == "summer"
    assert m2.load_flags("Y1-summer-4") == {"cow_cared"}
    assert m2.load_flags("Y1-summer-5") == set()
    assert m2.relationships()[0]["villager"] == "celia"
    assert m2.outcome_stats()[0]["n"] == 1
    m2.close()


def test_inventory_never_negative():
    m = Memory(":memory:")
    assert m.change_item("seeds", -3) == 0
    assert m.change_item("seeds", 2) == 2
    assert m.change_item("seeds", -1) == 1


def test_routine_status_and_crops():
    m = Memory(":memory:")
    m.routine_result("care_cow", True)
    m.routine_result("care_cow", False, "checkpoint 0")
    st = m.routine_statuses()["care_cow"]
    assert st["successes"] == 1 and st["failures"] == 1 and st["last_failure"] == "checkpoint 0"
    m.set_routine_status("care_cow", "needs_rerecord")
    assert m.routine_statuses()["care_cow"]["status"] == "needs_rerecord"
    m.add_crop("field", "unknown_seed", "Y1-spring-1")
    m.water_crops("Y1-spring-2")
    assert m.crops("growing")[0]["last_watered"] == "Y1-spring-2"
    s = m.summary()
    assert set(s) >= {"inventory", "animals", "crops", "relationships", "stats", "errors", "routines"}
