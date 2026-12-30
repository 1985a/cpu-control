"""Detección automática: qué ventilador mueve cada salida y cuál enfría el procesador.

No depende de nombres ni del modelo de placa. Primero baja las salidas una a una y mira qué medidor de
RPM responde. Después pone carga en el procesador y vuelve a bajar, de uno en uno, los que respondieron:
el del disipador hace subir la temperatura mucho más que los de la caja.
La ejecuta FanManager, que llama a step() una vez por segundo y escribe las velocidades que devuelve.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Generator
from statistics import mean
from typing import TYPE_CHECKING, Any

from .i18n import es

if TYPE_CHECKING:
    from .fans import Channel, Source

FULL, BASE, LOW = 100, 70, 35  # %; se buscan desde el 100: algunos no arrancan con menos
SETTLE, RECOVER = 9, 7        # s que tarda un ventilador en llegar a su velocidad
WARM_UP, SOAK = 60, 35        # s para que el disipador se estabilice
MIN_DROP, MIN_DROP_RPM = 0.12, 80
CPU_DELTA = 2.5               # °C: menos que esto no se distingue del ruido
CPU_SHARE = 0.6               # un disipador puede llevar dos ventiladores en salidas distintas
MARGIN = 5                    # °C por debajo del límite de seguridad: no se fuerza más
MAX_TACHS = 16
LOAD_CODE = "import hashlib\nb = bytes(1 << 20)\nwhile True: hashlib.sha512(b).digest()"

Step = Generator[dict[str, int], None, None]


class TooHotError(Exception):
    pass


class FanTest:
    def __init__(self, test_id: float, channels: dict[str, Channel], critical: float, cpu: Source | None):
        self.id, self.channels, self.cpu = test_id, channels, cpu
        self.critical = critical
        self.done = False
        self.error: str | None = None
        self.phase = es("Preparando")
        self.result: dict[str, dict] = {}
        self.outputs: dict[str, Any] = {}
        self._speeds = dict.fromkeys(channels, FULL)
        self._load: list[subprocess.Popen] = []
        self._elapsed = 0
        self._total = 2 * SETTLE + len(channels) * (SETTLE + RECOVER) + WARM_UP + 3 * 2 * SOAK
        self._steps = self._run()

    # --- lo que usa FanManager ---
    def step(self) -> dict[str, int]:
        """Avanza un segundo y devuelve la velocidad que toca en cada salida."""
        temp = self._temp()
        if temp is not None and temp >= self.critical:
            self.finish(es("el procesador se calentó demasiado"))
            return {}
        self._elapsed += 1
        try:
            return next(self._steps)
        except StopIteration:
            self.finish(self.error)
            return {}

    def finish(self, error: str | None = None) -> None:
        self.done, self.error = True, error
        self._stop_load()

    def report(self) -> dict:
        return {"id": self.id, "done": self.done, "error": self.error, "phase": self.phase, "result": self.result,
                "progress": 1.0 if self.done else min(0.99, self._elapsed / self._total),
                "left": max(0, self._total - self._elapsed)}

    # --- pasos ---
    def _run(self) -> Step:
        yield from self._find_tachs()
        found = [fid for fid, r in self.result.items() if r["tach"]]
        self._total = self._elapsed + WARM_UP + len(found) * 2 * SOAK
        if not found or self.cpu is None or self._temp() is None:
            return
        try:
            yield from self._find_cpu_fan(found)
        except TooHotError:
            self.error = es("el procesador se calienta demasiado para medir cuál es su ventilador")
        finally:
            self._stop_load()

    def _find_tachs(self) -> Step:
        self.phase = es("Arrancando todos los ventiladores")
        yield from self._hold(2 * SETTLE)
        for n, (fid, ch) in enumerate(self.channels.items(), 1):
            self.phase = es("Buscando el ventilador de la salida {n} de {n2}", n=n, n2=len(self.channels))
            before = self._tachs(ch)
            self._speeds[fid] = LOW
            yield from self._hold(SETTLE)
            after = self._tachs(ch)
            self._speeds[fid] = FULL
            drops = {t: 1 - after.get(t, 0) / rpm for t, rpm in before.items()
                     if rpm - after.get(t, 0) >= MIN_DROP_RPM}
            tach = max(drops, key=lambda t: drops[t], default=None)
            self.result[fid] = {"tach": tach if tach and drops[tach] >= MIN_DROP else None, "delta": None, "cpu": None}
            yield from self._hold(RECOVER)

    def _find_cpu_fan(self, found: list[str]) -> Step:
        self.phase = es("Calentando el procesador")
        self._speeds = dict.fromkeys(self.channels, BASE)
        self._start_load()
        before = yield from self._soak(WARM_UP)
        deltas = {}
        for n, fid in enumerate(found, 1):
            self.phase = es("Midiendo cuánto enfría el ventilador {n} de {n2}", n=n, n2=len(found))
            self._speeds[fid] = LOW
            low = yield from self._soak(SOAK)
            self._speeds[fid] = BASE
            after = yield from self._soak(SOAK)
            deltas[fid] = low - (before + after) / 2   # compensa que el equipo entero se vaya calentando
            before = after
        best = max(deltas.values())
        for fid, delta in deltas.items():
            cpu = best >= CPU_DELTA and delta >= max(CPU_DELTA, best * CPU_SHARE)
            # si ninguno destaca (refrigeración líquida, pasiva…) no se afirma nada
            self.result[fid] |= {"delta": round(delta, 1), "cpu": cpu if best >= CPU_DELTA else None}

    def _hold(self, seconds: int) -> Step:
        for _ in range(seconds):
            yield dict(self._speeds)

    def _soak(self, seconds: int) -> Generator[dict[str, int], None, float]:
        """Espera y devuelve la temperatura media de los últimos segundos."""
        temps = []
        for _ in range(seconds):
            yield dict(self._speeds)
            temp = self._temp()
            if temp is None or temp >= self.critical - MARGIN:
                raise TooHotError
            temps.append(temp)
        return mean(temps[-8:])

    # --- medidas y carga ---
    def _temp(self) -> float | None:
        return self.cpu.read() if self.cpu else None

    @staticmethod
    def _tachs(ch: Channel) -> dict[int, int]:
        return {n: rpm for n in range(1, MAX_TACHS + 1) if (rpm := ch.rpm_of(n))}

    def _start_load(self) -> None:
        for _ in range(os.cpu_count() or 1):
            self._load.append(subprocess.Popen([sys.executable, "-IBc", LOAD_CODE], stdin=subprocess.DEVNULL,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    def _stop_load(self) -> None:
        for proc in self._load:
            proc.kill()
        for proc in self._load:
            proc.wait()
        self._load = []
