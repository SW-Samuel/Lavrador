"""Grafo de locais (cenas) com arestas = rotas. Caminho mínimo ponderado por duração e sucesso aprendido.

Rotas descobertas sozinhas carregam `entry_from` (a porta por onde o agente entrou no lugar de origem):
a sequência só é reproduzível a partir dessa mesma entrada. Por isso o estado da busca é (lugar, entrada).
Rotas sem `entry_from` (gravadas manualmente) valem para qualquer entrada.
"""
from __future__ import annotations

import heapq
from typing import Callable

from hmai.navigation.routines import Routine

ANY = object()      # entrada irrelevante (sem modo descoberta)
MOVED = object()    # o agente já se afastou do ponto de chegada: só rotas manuais (sem entry_from) servem


def route_entry(r: Routine):
    return r.meta["entry_from"] if "entry_from" in r.meta else ANY


class Topology:
    def __init__(self, routes: list[Routine], success_rate: Callable[[str], float] | None = None,
                 blocked: Callable[[str], bool] | None = None):
        self.success_rate = success_rate or (lambda name: 0.8)
        self.blocked = blocked or (lambda name: False)
        self.edges: dict[str, list[Routine]] = {}
        for r in routes:
            if r.end_scene:
                self.edges.setdefault(r.start_scene, []).append(r)

    def cost(self, r: Routine) -> float:
        return max(r.duration, 0.5) / max(self.success_rate(r.name), 0.05)

    def nodes(self) -> set[str]:
        out = set(self.edges)
        for rs in self.edges.values():
            out |= {r.end_scene for r in rs if r.end_scene}
        return out

    def usable(self, r: Routine, entry) -> bool:
        need = route_entry(r)
        if need is ANY or entry is ANY:
            return True
        return entry is not MOVED and need == entry

    def routes_from(self, node: str, entry=ANY) -> list[Routine]:
        return [r for r in self.edges.get(node, []) if self.usable(r, entry) and not self.blocked(r.name)]

    def path(self, start: str, goal: str, entry=ANY) -> tuple[list[Routine], float] | None:
        """Dijkstra sobre (lugar, entrada). Retorna (rotas, custo) ou None se inalcançável."""
        if start == goal:
            return [], 0.0
        heap: list = [(0.0, 0, start, entry, [])]
        best: dict = {}
        counter = 1
        while heap:
            cost, _, node, ent, route = heapq.heappop(heap)
            if node == goal:
                return route, cost
            key = (node, id(ent) if ent in (ANY, MOVED) else ent)
            if key in best and best[key] <= cost:
                continue
            best[key] = cost
            for r in self.routes_from(node, ent):
                nxt = r.end_scene or node
                heapq.heappush(heap, (cost + self.cost(r), counter, nxt, node, route + [r]))
                counter += 1
        return None
