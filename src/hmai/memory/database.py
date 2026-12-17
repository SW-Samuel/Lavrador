"""Memória persistente em SQLite. Thread-safe (uma conexão + lock), WAL para leitura concorrente do dashboard."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, started_at REAL, ended_at REAL, notes TEXT);
CREATE TABLE IF NOT EXISTS progress (
    id INTEGER PRIMARY KEY, ts REAL, session_id INTEGER, year INTEGER, season TEXT, day INTEGER,
    time_minutes INTEGER, money INTEGER, scene TEXT, confidence REAL);
CREATE TABLE IF NOT EXISTS calendar (id INTEGER PRIMARY KEY CHECK (id = 1), year INTEGER, season TEXT, day INTEGER,
    confidence REAL, source TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS animals (name TEXT PRIMARY KEY, species TEXT, acquired TEXT, last_cared TEXT,
    care_count INTEGER DEFAULT 0, notes TEXT);
CREATE TABLE IF NOT EXISTS crops (id INTEGER PRIMARY KEY, plot TEXT, crop TEXT, planted TEXT, last_watered TEXT,
    status TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS inventory (item TEXT PRIMARY KEY, qty INTEGER, updated_at REAL);
CREATE TABLE IF NOT EXISTS relationships (villager TEXT PRIMARY KEY, talks INTEGER DEFAULT 0, gifts INTEGER DEFAULT 0,
    last_talk TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS locations (label TEXT PRIMARY KEY, first_seen REAL, last_seen REAL, visits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, activity_id TEXT, status TEXT, created_at REAL,
    finished_at REAL, notes TEXT);
CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY, ts REAL, session_id INTEGER, cycle INTEGER, kind TEXT,
    activity_id TEXT, reason TEXT, confidence REAL, alternatives TEXT, advisor TEXT);
CREATE TABLE IF NOT EXISTS outcomes (id INTEGER PRIMARY KEY, ts REAL, session_id INTEGER, activity_id TEXT,
    routine TEXT, success INTEGER, duration_s REAL, reward REAL, hour_bucket INTEGER, season TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS errors (id INTEGER PRIMARY KEY, ts REAL, session_id INTEGER, category TEXT, message TEXT,
    context TEXT, lesson TEXT);
CREATE TABLE IF NOT EXISTS routine_status (routine TEXT PRIMARY KEY, status TEXT, successes INTEGER DEFAULT 0,
    failures INTEGER DEFAULT 0, last_failure TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS daily_flags (flag TEXT PRIMARY KEY, day_key TEXT);
CREATE TABLE IF NOT EXISTS places (label TEXT PRIMARY KEY, created_at REAL, visits INTEGER DEFAULT 0,
    name TEXT, name_confidence REAL, name_source TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS place_edges (from_place TEXT, entry_from TEXT, to_place TEXT, actions TEXT, duration REAL,
    successes INTEGER DEFAULT 0, failures INTEGER DEFAULT 0, discovered_at REAL,
    PRIMARY KEY (from_place, entry_from, to_place, actions));
CREATE TABLE IF NOT EXISTS explore_nodes (place TEXT, entry_from TEXT, seq TEXT, tries INTEGER DEFAULT 0,
    moved INTEGER DEFAULT 0, stuck INTEGER DEFAULT 0, transitions INTEGER DEFAULT 0, dialogs INTEGER DEFAULT 0,
    novelty_sum REAL DEFAULT 0, updated_at REAL, PRIMARY KEY (place, entry_from, seq));
CREATE TABLE IF NOT EXISTS button_effects (button TEXT, context TEXT, n INTEGER DEFAULT 0, changed INTEGER DEFAULT 0,
    change_sum REAL DEFAULT 0, dialog_advanced INTEGER DEFAULT 0, reverted INTEGER DEFAULT 0, PRIMARY KEY (button, context));
CREATE TABLE IF NOT EXISTS movement_effects (button TEXT PRIMARY KEY, n INTEGER DEFAULT 0, dx_sum REAL DEFAULT 0,
    dy_sum REAL DEFAULT 0, change_sum REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS interactions (place TEXT, entry_from TEXT, seq TEXT, effect TEXT, count INTEGER DEFAULT 0,
    last_seen REAL, PRIMARY KEY (place, entry_from, seq, effect));
CREATE INDEX IF NOT EXISTS idx_outcomes_activity ON outcomes(activity_id, ts);
CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
"""


class Memory:
    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        if str(db_path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            if str(db_path) != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            self.conn.commit()
        self.session_id = self._start_session()

    # -------- infra --------
    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def _start_session(self) -> int:
        return int(self._exec("INSERT INTO sessions(started_at) VALUES (?)", (time.time(),)).lastrowid)

    def close(self) -> None:
        with self._lock:
            self.conn.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), self.session_id))
            self.conn.commit()
            self.conn.close()

    # -------- meta --------
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        rows = self._query("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_meta(self, key: str, value: str) -> None:
        self._exec("INSERT INTO meta(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # -------- progresso / calendário --------
    def record_progress(self, year, season, day, time_minutes, money, scene, confidence) -> None:
        self._exec("INSERT INTO progress(ts,session_id,year,season,day,time_minutes,money,scene,confidence) VALUES (?,?,?,?,?,?,?,?,?)",
                   (time.time(), self.session_id, year, season, day, time_minutes, money, scene, confidence))

    def save_calendar(self, year: int, season: str, day: int, confidence: float, source: str) -> None:
        self._exec("INSERT INTO calendar(id,year,season,day,confidence,source,updated_at) VALUES (1,?,?,?,?,?,?) "
                   "ON CONFLICT(id) DO UPDATE SET year=excluded.year, season=excluded.season, day=excluded.day, "
                   "confidence=excluded.confidence, source=excluded.source, updated_at=excluded.updated_at",
                   (year, season, day, confidence, source, time.time()))

    def load_calendar(self) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM calendar WHERE id=1")
        return rows[0] if rows else None

    def last_money(self) -> int | None:
        rows = self._query("SELECT money FROM progress WHERE money IS NOT NULL ORDER BY ts DESC LIMIT 1")
        return rows[0]["money"] if rows else None

    # -------- flags diárias --------
    def save_flags(self, day_key: str, flags: set[str]) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM daily_flags")
            self.conn.executemany("INSERT INTO daily_flags(flag, day_key) VALUES (?,?)", [(f, day_key) for f in flags])
            self.conn.commit()

    def load_flags(self, day_key: str) -> set[str]:
        return {r["flag"] for r in self._query("SELECT flag FROM daily_flags WHERE day_key=?", (day_key,))}

    # -------- inventário --------
    def inventory(self) -> dict[str, int]:
        return {r["item"]: r["qty"] for r in self._query("SELECT item, qty FROM inventory WHERE qty > 0")}

    def change_item(self, item: str, delta: int) -> int:
        with self._lock:
            row = self.conn.execute("SELECT qty FROM inventory WHERE item=?", (item,)).fetchone()
            qty = max(0, (row["qty"] if row else 0) + delta)
            self.conn.execute("INSERT INTO inventory(item,qty,updated_at) VALUES (?,?,?) ON CONFLICT(item) DO UPDATE SET qty=excluded.qty, updated_at=excluded.updated_at",
                              (item, qty, time.time()))
            self.conn.commit()
            return qty

    # -------- animais / plantações / relações / locais --------
    def upsert_animal(self, name: str, species: str, acquired: str | None = None) -> None:
        self._exec("INSERT INTO animals(name,species,acquired) VALUES (?,?,?) ON CONFLICT(name) DO NOTHING", (name, species, acquired))

    def mark_animal_cared(self, name: str, day_key: str) -> None:
        self._exec("UPDATE animals SET last_cared=?, care_count=care_count+1 WHERE name=?", (day_key, name))

    def animals(self) -> list[dict]:
        return self._query("SELECT * FROM animals ORDER BY name")

    def add_crop(self, plot: str, crop: str, planted: str) -> int:
        return int(self._exec("INSERT INTO crops(plot,crop,planted,status) VALUES (?,?,?, 'growing')", (plot, crop, planted)).lastrowid)

    def water_crops(self, day_key: str, plot: str | None = None) -> None:
        if plot:
            self._exec("UPDATE crops SET last_watered=? WHERE status='growing' AND plot=?", (day_key, plot))
        else:
            self._exec("UPDATE crops SET last_watered=? WHERE status='growing'", (day_key,))

    def set_crop_status(self, plot: str, status: str) -> None:
        self._exec("UPDATE crops SET status=? WHERE plot=? AND status='growing'", (status, plot))

    def crops(self, status: str | None = None) -> list[dict]:
        if status:
            return self._query("SELECT * FROM crops WHERE status=? ORDER BY id", (status,))
        return self._query("SELECT * FROM crops ORDER BY id")

    def record_talk(self, villager: str, day_key: str, gift: bool = False) -> None:
        self._exec("INSERT INTO relationships(villager,talks,gifts,last_talk) VALUES (?,1,?,?) ON CONFLICT(villager) DO UPDATE SET "
                   "talks=talks+1, gifts=gifts+excluded.gifts, last_talk=excluded.last_talk", (villager, int(gift), day_key))

    def relationships(self) -> list[dict]:
        return self._query("SELECT * FROM relationships ORDER BY talks DESC")

    def visit_location(self, label: str) -> None:
        now = time.time()
        self._exec("INSERT INTO locations(label,first_seen,last_seen,visits) VALUES (?,?,?,1) ON CONFLICT(label) DO UPDATE SET "
                   "last_seen=excluded.last_seen, visits=visits+1", (label, now, now))

    def locations(self) -> list[dict]:
        return self._query("SELECT * FROM locations ORDER BY visits DESC")

    # -------- tarefas / decisões / resultados / erros --------
    def add_task(self, activity_id: str, notes: str = "") -> int:
        return int(self._exec("INSERT INTO tasks(activity_id,status,created_at,notes) VALUES (?, 'running', ?, ?)",
                              (activity_id, time.time(), notes)).lastrowid)

    def finish_task(self, task_id: int, status: str, notes: str = "") -> None:
        self._exec("UPDATE tasks SET status=?, finished_at=?, notes=? WHERE id=?", (status, time.time(), notes, task_id))

    def record_decision(self, cycle: int, kind: str, activity_id: str | None, reason: str, confidence: float,
                        alternatives: list | None = None, advisor: str | None = None) -> None:
        self._exec("INSERT INTO decisions(ts,session_id,cycle,kind,activity_id,reason,confidence,alternatives,advisor) VALUES (?,?,?,?,?,?,?,?,?)",
                   (time.time(), self.session_id, cycle, kind, activity_id, reason, confidence,
                    json.dumps(alternatives or [], ensure_ascii=False), advisor))

    def recent_decisions(self, limit: int = 50) -> list[dict]:
        return self._query("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))

    def record_outcome(self, activity_id: str, routine: str | None, success: bool, duration_s: float, reward: float,
                       hour_bucket: int | None, season: str | None, details: dict | None = None) -> None:
        self._exec("INSERT INTO outcomes(ts,session_id,activity_id,routine,success,duration_s,reward,hour_bucket,season,details) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (time.time(), self.session_id, activity_id, routine, int(success), duration_s, reward, hour_bucket, season,
                    json.dumps(details or {}, ensure_ascii=False)))

    def outcomes(self, activity_id: str | None = None, limit: int = 500) -> list[dict]:
        if activity_id:
            return self._query("SELECT * FROM outcomes WHERE activity_id=? ORDER BY id DESC LIMIT ?", (activity_id, limit))
        return self._query("SELECT * FROM outcomes ORDER BY id DESC LIMIT ?", (limit,))

    def outcome_stats(self) -> list[dict]:
        return self._query("SELECT activity_id, COUNT(*) n, SUM(success) ok, AVG(duration_s) avg_s, AVG(reward) avg_reward "
                           "FROM outcomes GROUP BY activity_id ORDER BY n DESC")

    def record_error(self, category: str, message: str, context: dict | None = None, lesson: str | None = None) -> None:
        self._exec("INSERT INTO errors(ts,session_id,category,message,context,lesson) VALUES (?,?,?,?,?,?)",
                   (time.time(), self.session_id, category, message, json.dumps(context or {}, ensure_ascii=False), lesson))

    def recent_errors(self, limit: int = 30) -> list[dict]:
        return self._query("SELECT * FROM errors ORDER BY id DESC LIMIT ?", (limit,))

    # -------- status de rotinas (aprendizado) --------
    def routine_result(self, routine: str, success: bool, failure_reason: str | None = None) -> None:
        col = "successes" if success else "failures"
        self._exec(f"INSERT INTO routine_status(routine,status,{col},last_failure,updated_at) VALUES (?, 'ok', 1, ?, ?) "
                   f"ON CONFLICT(routine) DO UPDATE SET {col}={col}+1, last_failure=COALESCE(excluded.last_failure, last_failure), "
                   f"updated_at=excluded.updated_at", (routine, failure_reason, time.time()))

    def set_routine_status(self, routine: str, status: str) -> None:
        self._exec("INSERT INTO routine_status(routine,status,updated_at) VALUES (?,?,?) ON CONFLICT(routine) DO UPDATE SET "
                   "status=excluded.status, updated_at=excluded.updated_at", (routine, status, time.time()))

    def routine_statuses(self) -> dict[str, dict]:
        return {r["routine"]: r for r in self._query("SELECT * FROM routine_status")}

    def recent_routine_results(self, routine: str, limit: int) -> list[bool]:
        return [bool(r["success"]) for r in self._query("SELECT success FROM outcomes WHERE routine=? ORDER BY id DESC LIMIT ?", (routine, limit))]

    # -------- mundo aprendido (descoberta autônoma) --------
    def add_place(self, label: str) -> None:
        self._exec("INSERT OR IGNORE INTO places(label, created_at, visits) VALUES (?,?,0)", (label, time.time()))

    def visit_place(self, label: str) -> None:
        self.add_place(label)
        self._exec("UPDATE places SET visits=visits+1 WHERE label=?", (label,))

    def name_place(self, label: str, name: str, confidence: float, source: str) -> None:
        self._exec("UPDATE places SET name=?, name_confidence=?, name_source=? WHERE label=?", (name, confidence, source, label))

    def places(self) -> list[dict]:
        return self._query("SELECT * FROM places ORDER BY created_at")

    def place_count(self) -> int:
        return int(self._query("SELECT COUNT(*) n FROM places")[0]["n"])

    def record_edge(self, from_place: str, entry_from: str | None, to_place: str, actions: list, duration: float,
                    success: bool = True) -> bool:
        """Retorna True se a conexão é nova."""
        key = json.dumps(actions)
        entry = entry_from or ""
        with self._lock:
            row = self.conn.execute("SELECT 1 FROM place_edges WHERE from_place=? AND entry_from=? AND to_place=? AND actions=?",
                                    (from_place, entry, to_place, key)).fetchone()
            col = "successes" if success else "failures"
            self.conn.execute(f"INSERT INTO place_edges(from_place,entry_from,to_place,actions,duration,{col},discovered_at) "
                              f"VALUES (?,?,?,?,?,1,?) ON CONFLICT(from_place,entry_from,to_place,actions) DO UPDATE SET "
                              f"{col}={col}+1, duration=excluded.duration", (from_place, entry, to_place, key, duration, time.time()))
            self.conn.commit()
            return row is None

    def edges(self) -> list[dict]:
        rows = self._query("SELECT * FROM place_edges ORDER BY discovered_at")
        for r in rows:
            r["actions"] = json.loads(r["actions"])
            r["entry_from"] = r["entry_from"] or None
        return rows

    def explore_stat(self, place: str, entry_from: str | None, seq: list) -> dict | None:
        rows = self._query("SELECT * FROM explore_nodes WHERE place=? AND entry_from=? AND seq=?",
                           (place, entry_from or "", json.dumps(seq)))
        return rows[0] if rows else None

    def explore_children(self, place: str, entry_from: str | None) -> dict[str, dict]:
        return {r["seq"]: r for r in self._query("SELECT * FROM explore_nodes WHERE place=? AND entry_from=?",
                                                 (place, entry_from or ""))}

    def record_explore(self, place: str, entry_from: str | None, seq: list, outcome: str, novelty: float) -> None:
        if outcome not in ("moved", "stuck", "transition", "dialog"):
            raise ValueError(outcome)
        col = {"moved": "moved", "stuck": "stuck", "transition": "transitions", "dialog": "dialogs"}[outcome]
        self._exec(f"INSERT INTO explore_nodes(place,entry_from,seq,tries,{col},novelty_sum,updated_at) VALUES (?,?,?,1,1,?,?) "
                   f"ON CONFLICT(place,entry_from,seq) DO UPDATE SET tries=tries+1, {col}={col}+1, "
                   f"novelty_sum=novelty_sum+excluded.novelty_sum, updated_at=excluded.updated_at",
                   (place, entry_from or "", json.dumps(seq), novelty, time.time()))

    def record_button_effect(self, button: str, context: str, changed: bool, change: float, dialog_advanced: bool,
                             reverted: bool = False) -> None:
        self._exec("INSERT INTO button_effects(button,context,n,changed,change_sum,dialog_advanced,reverted) VALUES (?,?,1,?,?,?,?) "
                   "ON CONFLICT(button,context) DO UPDATE SET n=n+1, changed=changed+excluded.changed, "
                   "change_sum=change_sum+excluded.change_sum, dialog_advanced=dialog_advanced+excluded.dialog_advanced, "
                   "reverted=reverted+excluded.reverted",
                   (button, context, int(changed), change, int(dialog_advanced), int(reverted)))

    def button_effects(self) -> dict[tuple[str, str], dict]:
        return {(r["button"], r["context"]): r for r in self._query("SELECT * FROM button_effects")}

    def record_movement(self, button: str, dx: float, dy: float, change: float) -> None:
        self._exec("INSERT INTO movement_effects(button,n,dx_sum,dy_sum,change_sum) VALUES (?,1,?,?,?) ON CONFLICT(button) "
                   "DO UPDATE SET n=n+1, dx_sum=dx_sum+excluded.dx_sum, dy_sum=dy_sum+excluded.dy_sum, "
                   "change_sum=change_sum+excluded.change_sum", (button, dx, dy, change))

    def movement_effects(self) -> dict[str, dict]:
        return {r["button"]: r for r in self._query("SELECT * FROM movement_effects")}

    def record_interaction(self, place: str, entry_from: str | None, seq: list, effect: str) -> None:
        self._exec("INSERT INTO interactions(place,entry_from,seq,effect,count,last_seen) VALUES (?,?,?,?,1,?) "
                   "ON CONFLICT(place,entry_from,seq,effect) DO UPDATE SET count=count+1, last_seen=excluded.last_seen",
                   (place, entry_from or "", json.dumps(seq), effect, time.time()))

    def interactions(self) -> list[dict]:
        return self._query("SELECT * FROM interactions ORDER BY count DESC")

    def world_summary(self) -> dict[str, Any]:
        return {"places": self.places(), "edges": self.edges(), "interactions": self.interactions(),
                "buttons": [dict(v) for v in self.button_effects().values()],
                "movement": list(self.movement_effects().values()),
                "explored_nodes": int(self._query("SELECT COUNT(*) n FROM explore_nodes")[0]["n"])}

    # -------- resumo para dashboard --------
    def summary(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "calendar": self.load_calendar(),
            "inventory": self.inventory(),
            "animals": self.animals(),
            "crops": self.crops("growing"),
            "relationships": self.relationships(),
            "locations": self.locations(),
            "stats": self.outcome_stats(),
            "errors": self.recent_errors(15),
            "routines": list(self.routine_statuses().values()),
        }
