"""Aprendizado a partir de resultados verificados. Ajusta apenas DADOS (estatísticas/status), nunca o código."""
from __future__ import annotations

import logging
from collections import defaultdict, deque
from dataclasses import dataclass

from hmai.memory.database import Memory

log = logging.getLogger(__name__)


def hour_bucket(hour: int | None) -> int | None:
    """Faixas de 3 horas (0..7). None quando o horário é desconhecido."""
    return None if hour is None else int(hour) // 3


@dataclass
class Stats:
    successes: float
    failures: float

    @property
    def mean(self) -> float:
        return self.successes / (self.successes + self.failures)

    @property
    def n(self) -> float:
        return self.successes + self.failures


class Evaluator:
    def __init__(self, memory: Memory, prior_success: float = 1.0, prior_failure: float = 1.0,
                 cooldown_after_failures: int = 3, cooldown_cycles: int = 20,
                 rerecord_after_failures: int = 3, rerecord_window: int = 5):
        self.memory = memory
        self.ps, self.pf = prior_success, prior_failure
        self.cooldown_after = cooldown_after_failures
        self.cooldown_cycles = cooldown_cycles
        self.rerecord_after = rerecord_after_failures
        self.rerecord_window = rerecord_window
        self._counts: dict[tuple[str, int | None], list[float]] = defaultdict(lambda: [0.0, 0.0])
        self._durations: dict[str, list[float]] = defaultdict(list)
        self._rewards: dict[str, list[float]] = defaultdict(list)
        self._consecutive_fail: dict[str, int] = defaultdict(int)
        self._cooldown_until: dict[str, int] = {}
        self._routine_recent: dict[str, deque] = {}
        self._load()

    def _load(self) -> None:
        for row in reversed(self.memory.outcomes(limit=5000)):
            self._ingest(row["activity_id"], bool(row["success"]), row["duration_s"] or 0.0, row["reward"] or 0.0, row["hour_bucket"])

    def _ingest(self, activity: str, success: bool, duration: float, reward: float, bucket: int | None) -> None:
        idx = 0 if success else 1
        self._counts[(activity, bucket)][idx] += 1
        if bucket is not None:
            self._counts[(activity, None)][idx] += 1
        self._durations[activity].append(duration)
        self._rewards[activity].append(reward)
        self._consecutive_fail[activity] = 0 if success else self._consecutive_fail[activity] + 1

    # -------- consultas usadas pelo planejador --------
    def stats(self, activity: str, bucket: int | None = None) -> Stats:
        """Posterior Beta; usa a faixa horária se houver dados suficientes, senão o geral."""
        specific = self._counts.get((activity, bucket)) if bucket is not None else None
        if specific and sum(specific) >= 3:
            s, f = specific
        else:
            s, f = self._counts.get((activity, None), [0.0, 0.0])
        return Stats(s + self.ps, f + self.pf)

    def success_rate(self, activity: str, bucket: int | None = None) -> float:
        return self.stats(activity, bucket).mean

    def avg_duration(self, activity: str) -> float | None:
        d = self._durations.get(activity)
        return sum(d[-20:]) / len(d[-20:]) if d else None

    def efficiency(self, activity: str) -> float | None:
        """Recompensa média por minuto real (últimas 20 execuções)."""
        r, d = self._rewards.get(activity), self._durations.get(activity)
        if not r or not d:
            return None
        total_d = sum(d[-20:]) / 60.0
        return sum(r[-20:]) / total_d if total_d > 0 else None

    def in_cooldown(self, activity: str, cycle: int) -> bool:
        return self._cooldown_until.get(activity, -1) > cycle

    # -------- registro --------
    def record(self, cycle: int, activity: str, routine: str | None, success: bool, duration: float, reward: float,
               hour: int | None, season: str | None, details: dict | None = None) -> list[str]:
        """Registra resultado e retorna lições aprendidas (texto) para log/memória."""
        bucket = hour_bucket(hour)
        self.memory.record_outcome(activity, routine, success, duration, reward, bucket, season, details)
        self._ingest(activity, success, duration, reward, bucket)
        lessons: list[str] = []
        if not success and self._consecutive_fail[activity] >= self.cooldown_after:
            self._cooldown_until[activity] = cycle + self.cooldown_cycles
            lessons.append(f"Atividade '{activity}' em espera por {self.cooldown_cycles} ciclos após "
                           f"{self._consecutive_fail[activity]} falhas seguidas.")
        if not success and bucket is not None:
            st = self._counts.get((activity, bucket), [0, 0])
            if st[1] >= 3 and st[0] == 0:
                lessons.append(f"'{activity}' nunca funcionou na faixa {bucket * 3:02d}h-{bucket * 3 + 3:02d}h "
                               f"({int(st[1])} tentativas): evitar esse horário.")
        self._log_lessons(lessons, {"activity": activity, "routine": routine})
        return lessons

    def record_routine(self, routine: str, success: bool, reason: str | None = None) -> list[str]:
        """Resultado de uma rotina física (rota ou tarefa). Falhas repetidas → marcada para regravação."""
        self.memory.routine_result(routine, success, None if success else reason)
        dq = self._routine_recent.setdefault(routine, deque(maxlen=self.rerecord_window))
        dq.append(success)
        lessons: list[str] = []
        fails = list(dq).count(False)
        if not success and fails >= self.rerecord_after:
            self.memory.set_routine_status(routine, "needs_rerecord")
            lessons.append(f"Rotina '{routine}' falhou {fails}/{len(dq)} vezes recentes ({reason}): marcada para regravação.")
        self._log_lessons(lessons, {"routine": routine})
        return lessons

    def routine_success_rate(self, routine: str) -> float:
        st = self.memory.routine_statuses().get(routine)
        s, f = (st["successes"] or 0, st["failures"] or 0) if st else (0, 0)
        return (s + self.ps) / (s + f + self.ps + self.pf)

    def _log_lessons(self, lessons: list[str], context: dict) -> None:
        for lesson in lessons:
            log.info("Aprendizado: %s", lesson)
            self.memory.record_error("lesson", lesson, context, lesson)

    def routine_blocked(self, routine: str) -> bool:
        # 'needs_rerecord' só volta a 'ok' quando a rotina é regravada (tools/record_routine.py).
        return self.memory.routine_statuses().get(routine, {}).get("status") == "needs_rerecord"
