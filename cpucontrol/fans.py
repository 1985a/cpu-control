"""Ventiladores de la placa (hwmon): detección, validación y control por curva o velocidad fija.

La interfaz solo lee. Quien escribe es el servicio (FanManager), y solo en los ventiladores que el
usuario configuró; los demás siguen con la BIOS. Los números de hwmon cambian entre arranques, así
que cada ventilador y sensor se identifica por chip, dispositivo y canal: «nct6795@nct6775.2592:pwm2».
"""
from __future__ import annotations

import os
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

from .fan_test import FanTest
from .i18n import es, tk, tr
from .paths import (FANS_BOOT_FILE, FANS_ORIGINAL_FILE, FANS_SESSION_FILE, FANS_TEST_FILE, P, exists, glob,
                    load_json, read, read_int, save_json, write)
from .profile import ValidationError

FLOOR = 20                    # %: por debajo muchos ventiladores (y bombas) se paran
T_MIN, T_MAX = 20, 100        # °C de la curva
MAX_POINTS = 12
DEFAULT_CURVE = [(35, 30), (50, 45), (65, 70), (75, 100)]
PRESETS = ((tk("Silenciosa"), [(40, 25), (60, 40), (72, 65), (82, 100)]),
           (tk("Equilibrada"), DEFAULT_CURVE),
           (tk("Rendimiento"), [(30, 45), (50, 65), (62, 85), (70, 100)]))
# Ejemplo de Noctua para ventiladores PWM de caja, según la temperatura del procesador; en el disipador
# recomienda sumar un 10 %
NOCTUA = [(20, 20), (40, 40), (55, 60), (70, 70), (90, 100)]
CPU_CHIPS = ("zenpower", "k10temp")
GPU_CHIPS = ("amdgpu", "radeon", "nouveau")   # los ventiladores de la gráfica no son de la placa
CPU_SENSOR_HINTS = ("CPU", "TSI", "SMBUSMASTER", "PECI")
MANUAL = 1                    # pwmN_enable
STALL_TICKS = 5
REFRESH_TICKS = 30


@dataclass(frozen=True)
class Channel:
    id: str
    chip: str
    index: int
    path: str      # .../hwmonX/pwmN

    @property
    def rpm(self) -> int | None:
        return self.rpm_of(None)

    def rpm_of(self, tach: int | None) -> int | None:
        """RPM del medidor indicado: en algunas placas pwm2 no mueve fan2 (lo averigua FanTest)."""
        return read_int(f"{os.path.dirname(self.path)}/fan{tach or self.index}_input")

    @property
    def percent(self) -> int | None:
        raw = read_int(self.path)
        return None if raw is None else round(raw * 100 / 255)


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    path: str      # .../tempN_input
    cpu: bool = False

    def read(self) -> float | None:
        raw = read_int(self.path)
        # sin conectar, los sensores de la placa dan 0, negativos o 127
        return raw / 1000 if raw is not None and 0 < raw < 120_000 else None


def _chips() -> list[tuple[str, str, str]]:
    """[(carpeta, nombre del chip, identificador que no cambia entre arranques)]"""
    out = []
    for path in glob("/sys/class/hwmon/hwmon*"):
        name = read(f"{path}/name")
        if name:
            device = os.path.basename(os.path.realpath(P(f"{path}/device"))) if exists(f"{path}/device") else ""
            out.append((path, name, f"{name}@{device}"))
    return out


def channels() -> dict[str, Channel]:
    out = {}
    for path, name, base in _chips():
        if name in GPU_CHIPS:
            continue
        for enable in glob(f"{path}/pwm[0-9]*_enable"):
            pwm = enable.removesuffix("_enable")
            if read_int(enable) is None or read_int(pwm) is None:
                continue
            channel = os.path.basename(pwm)
            out[f"{base}:{channel}"] = Channel(f"{base}:{channel}", name, int(channel[3:]), pwm)
    return out


def sources() -> dict[str, Source]:
    out = {}
    for path, name, base in _chips():
        inputs = glob(f"{path}/temp[0-9]*_input")
        labels = {p: read(p.replace("_input", "_label")) for p in inputs}
        if name in CPU_CHIPS:
            best = next((p for want in ("Tctl", "Tdie") for p in inputs if labels[p] == want), None)
            inputs = [best] if best else inputs[:1]
        for p in inputs:
            channel = os.path.basename(p).removesuffix("_input")
            sid = f"{base}:{channel}"
            if name in CPU_CHIPS:
                out[sid] = Source(sid, tk("Procesador"), p, cpu=True)
            else:
                out[sid] = Source(sid, f"{name} · {labels[p] or channel}", p)
    # el procesador primero: es la opción por defecto
    return dict(sorted(out.items(), key=lambda kv: not kv[1].cpu))


def noctua_curve(for_cpu: bool) -> list[tuple[int, int]]:
    return [(t, min(100, pct + 10)) for t, pct in NOCTUA] if for_cpu else NOCTUA


def cpu_source(srcs: dict[str, Source]) -> Source | None:
    return next((s for s in srcs.values() if s.cpu), None)


def bios_curve(ch: Channel) -> list[tuple[int, int]] | None:
    """Curva que la BIOS dejó en el chip, si el driver la publica (nct6775)."""
    points: list[tuple[int, int]] = []
    for temp_path in glob(f"{ch.path}_auto_point*_temp"):
        temp, raw = read_int(temp_path), read_int(temp_path.replace("_temp", "_pwm"))
        if temp is None or raw is None:
            return None
        t, pct = min(T_MAX, max(T_MIN, round(temp / 1000))), max(FLOOR, min(100, round(raw * 100 / 255)))
        if not points or t > points[-1][0]:
            points.append((t, max(pct, points[-1][1]) if points else pct))
    return points if len(points) >= 2 else None


def bios_source(ch: Channel, srcs: dict[str, Source]) -> str | None:
    """Sensor que sigue la BIOS en ese ventilador; si es el del procesador, se usa el de la propia CPU."""
    cpu = cpu_source(srcs)
    sel = read_int(f"{ch.path}_temp_sel")
    own = srcs.get(f"{ch.id.rsplit(':', 1)[0]}:temp{sel}") if sel else None
    if own and own.read() is not None and not any(h in own.name.upper() for h in CPU_SENSOR_HINTS):
        return own.id
    return cpu.id if cpu else (own.id if own else next(iter(srcs), None))


# --- configuración ----------------------------------------------------------
def _int(v, label: str, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValidationError(tr("{label} fuera de rango ({lo} a {hi})", label=label, lo=lo, hi=hi))
    return v


def _curve(points) -> list[list[int]]:
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
        raise ValidationError(tr("La curva necesita entre 2 y {n} puntos", n=MAX_POINTS))
    out: list[list[int]] = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise ValidationError(tr("Punto de curva inválido"))
        t, v = _int(point[0], tr("Temperatura de la curva"), T_MIN, T_MAX), _int(point[1], tr("Velocidad"), FLOOR, 100)
        if out and t <= out[-1][0]:
            raise ValidationError(tr("Las temperaturas de la curva deben ir en aumento"))
        if out and v < out[-1][1]:
            raise ValidationError(tr("La curva no puede bajar de velocidad cuando sube la temperatura"))
        out.append([t, v])
    return out


def validate(config, chans: dict | None = None, srcs: dict | None = None) -> dict[str, dict]:
    """Devuelve solo los campos conocidos. Con `chans` y `srcs` exige además que existan en el equipo."""
    if not isinstance(config, dict) or len(config) > 64:
        raise ValidationError(tr("Configuración de ventiladores inválida"))
    out = {}
    for fid, c in config.items():
        if not isinstance(c, dict) or (chans is not None and fid not in chans):
            raise ValidationError(tr("Ese ventilador no existe en este equipo"))
        if c.get("mode") == "fixed":
            out[fid] = {"mode": "fixed", "fixed": _int(c.get("fixed"), tr("Velocidad fija"), FLOOR, 100)}
        elif c.get("mode") == "curve":
            source = c.get("source")
            if not isinstance(source, str) or (srcs is not None and source not in srcs):
                raise ValidationError(tr("Ese sensor de temperatura no existe en este equipo"))
            out[fid] = {"mode": "curve", "source": source, "curve": _curve(c.get("curve")),
                        "hysteresis": _int(c.get("hysteresis", 3), tr("Histéresis"), 0, 15)}
        else:
            raise ValidationError(tr("Modo de ventilador inválido"))
        if c.get("tach") is not None:
            out[fid]["tach"] = _int(c["tach"], tr("Medidor de RPM"), 1, 32)
    return out


def load_config() -> tuple[dict, bool]:
    """(archivo aplicado, si es el de arranque). Manda el de la sesión."""
    for path, boot in ((FANS_SESSION_FILE, False), (FANS_BOOT_FILE, True)):
        if os.path.exists(path):
            data = load_json(path, None)
            return (data if isinstance(data, dict) else {}), boot
    return {}, False


# --- control ------------------------------------------------------------------
def curve_value(curve, temp: float) -> float:
    """Interpolación lineal; fuera de los extremos se mantiene el valor del extremo."""
    if temp <= curve[0][0]:
        return float(curve[0][1])
    for (t0, v0), (t1, v1) in pairwise(curve):
        if temp <= t1:
            return v0 + (v1 - v0) * (temp - t0) / (t1 - t0)
    return float(curve[-1][1])


class CurveFollower:
    """Promedia unos segundos (los Ryzen dan picos de 10-15 °C) y al bajar espera a que la temperatura
    caiga `hysteresis` grados, con un máximo de `STEP_DOWN` % por segundo."""

    STEP_DOWN = 3
    SAMPLES = 4

    def __init__(self, curve, hysteresis: int):
        self.curve, self.hyst = curve, hysteresis
        self.temps: deque[float] = deque(maxlen=self.SAMPLES)
        self.last: float | None = None

    def update(self, temp: float) -> int:
        self.temps.append(temp)
        smooth = sum(self.temps) / len(self.temps)
        target = curve_value(self.curve, smooth)
        if self.last is not None and target < self.last:
            relaxed = curve_value(self.curve, smooth + self.hyst)
            target = self.last if relaxed >= self.last else max(relaxed, self.last - self.STEP_DOWN)
        self.last = target
        return round(target)


class _Fan:
    """Estado del servicio para un ventilador configurado."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.follower = CurveFollower(cfg["curve"], cfg["hysteresis"]) if cfg["mode"] == "curve" else None
        self.written: int | None = None
        self.age = 0
        self.spun = False
        self.still = 0
        self.stalled = False
        self.report = {"state": "ok", "msg": "", "pct": None}

    def watch(self, rpm: int | None) -> None:
        if rpm:
            self.spun, self.still = True, 0
        elif self.spun and rpm == 0:
            self.still += 1
            self.stalled = self.stalled or self.still >= STALL_TICKS


class FanManager:
    def __init__(self, tjmax: float, log: Callable[[str], None]):
        self.critical = tjmax - 3
        self.log = log
        self.hot = False
        self.saved: float | None = None
        self.fans: dict[str, _Fan] = {}
        self.channels: dict[str, Channel] = {}
        self.sources: dict[str, Source] = {}
        # cómo estaba cada ventilador antes de tomarlo; en disco, por si el servicio muere
        self.original: dict[str, dict] = load_json(FANS_ORIGINAL_FILE, {})
        self._signature: tuple | None = None
        self.test: FanTest | None = None

    # --- configuración ---
    @staticmethod
    def _files() -> tuple:
        out = []
        for path in (FANS_SESSION_FILE, FANS_BOOT_FILE):
            try:
                out.append(os.stat(path).st_mtime_ns)
            except OSError:
                out.append(None)
        return tuple(out)

    def reload(self) -> None:
        """Obliga a leer otra vez la configuración (p. ej. al volver de una suspensión)."""
        self._signature = None

    def _load(self) -> None:
        signature = self._files()
        if signature == self._signature:
            return
        self._signature = signature
        data, _ = load_config()
        try:
            config = validate(data.get("fans", {}))
        except ValidationError as e:
            self.log(f"ventiladores: configuración inválida: {e}")
            config = {}
        saved = data.get("saved")
        self.saved = saved if config and isinstance(saved, (int, float)) else None
        self.fans = {fid: _Fan(cfg) for fid, cfg in config.items()}
        self._discover()
        for fid in [f for f in self.original if f not in self.fans]:
            self._release(fid)
        if self.fans:
            self.log("ventiladores: " + ", ".join(f"{fid} ({f.cfg['mode']})" for fid, f in self.fans.items()))

    def _discover(self) -> None:
        self.channels, self.sources = channels(), sources()

    # --- bucle ---
    def tick(self) -> None:
        self._load()
        self._check_test_request()
        if self.test and not self.test.done:
            self._run_test()
            return
        if not self.fans:
            return
        if any(fid not in self.channels or not exists(self.channels[fid].path) for fid in self.fans):
            self._discover()   # el módulo se cargó tarde o se recargó
        cpu = cpu_source(self.sources)
        temp = cpu.read() if cpu else None
        self.hot = temp is not None and temp >= self.critical - (5 if self.hot else 0)
        for fid, fan in self.fans.items():
            before = fan.report["state"]
            self._drive(fid, fan)
            if fan.report["state"] != before:
                self.log(f"ventilador {fid}: {fan.report['msg'] or 'control normal'}")

    # --- detección automática ---
    def _check_test_request(self) -> None:
        if not os.path.exists(FANS_TEST_FILE):
            return
        request = load_json(FANS_TEST_FILE, {})
        os.remove(FANS_TEST_FILE)   # una sola vez: si el servicio se reinicia, no se repite
        running = self.test and not self.test.done
        if isinstance(request, dict) and request.get("stop"):
            if running:
                self.test.finish("detenida")
                self._end_test()
        elif isinstance(request, dict) and isinstance(request.get("saved"), (int, float)) and not running:
            self._discover()
            self.test = FanTest(request["saved"], self.channels, self.critical, cpu_source(self.sources))
            self.log(f"ventiladores: detección automática de {len(self.channels)} salidas")

    def _run_test(self) -> None:
        for fid, pct in self.test.step().items():
            fan = self.test.outputs.setdefault(fid, _Fan({"mode": "fixed"}))
            try:
                self._set(self.channels[fid], fan, pct)
            except OSError as e:
                self.log(f"ventilador {fid}: {e.strerror or e}")
        if self.test.done:
            self._end_test()

    def _end_test(self) -> None:
        self.log(f"ventiladores: detección terminada {self.test.error or ''}: {self.test.result}")
        for fid in list(self.original):
            if fid not in self.fans:
                self._release(fid)
        for fan in self.fans.values():   # las curvas siguen donde estaban
            fan.written, fan.still = None, 0

    def _drive(self, fid: str, fan: _Fan) -> None:
        ch = self.channels.get(fid)
        if ch is None:
            fan.report = {"state": "missing", "msg": es("no se encuentra: ¿falta el módulo del sensor?"), "pct": None}
            return
        fan.watch(ch.rpm_of(fan.cfg.get("tach")))
        state, msg = "ok", ""
        pct: int | None = fan.cfg.get("fixed")
        if fan.follower:
            source = self.sources.get(fan.cfg["source"])
            temp = source.read() if source else None
            pct = fan.follower.update(temp) if temp is not None else None
        if self.hot:
            state, msg, pct = "hot", es("procesador muy caliente: al 100 %"), 100
        elif fan.stalled:
            state, msg, pct = "stalled", es("se paró: al 100 % hasta que apliques otra curva"), 100
        elif pct is None:
            self._release(fid)
            fan.written = None
            fan.report = {"state": "sensor", "msg": es("el sensor no responde: lo controla la BIOS"), "pct": None}
            return
        try:
            self._set(ch, fan, max(FLOOR, pct))
        except OSError as e:
            self._release(fid)
            fan.written = None
            fan.report = {"state": "error", "pct": None,
                          "msg": es("no se pudo controlar: {strerror}", strerror=e.strerror or e)}
            return
        fan.report = {"state": state, "msg": msg, "pct": max(FLOOR, pct)}

    def _set(self, ch: Channel, fan: _Fan, pct: int) -> None:
        enable = read_int(f"{ch.path}_enable")
        if ch.id not in self.original:
            self.original[ch.id] = {"enable": enable, "pwm": read_int(ch.path)}
            save_json(FANS_ORIGINAL_FILE, self.original)   # antes de tocar nada
        if enable != MANUAL:   # la primera vez, o la BIOS lo recuperó al suspender
            write(f"{ch.path}_enable", str(MANUAL))
            fan.written = None
        fan.age += 1
        if pct != fan.written or fan.age >= REFRESH_TICKS:
            write(ch.path, str(round(pct * 255 / 100)))
            fan.written, fan.age = pct, 0

    # --- soltar ---
    def _release(self, fid: str) -> None:
        """Devuelve el ventilador a como estaba. Si no se puede, lo deja al máximo."""
        was, ch = self.original.get(fid), self.channels.get(fid)
        if was is None or ch is None:
            return
        try:
            if was["enable"] == MANUAL:
                write(ch.path, str(was["pwm"]))
            write(f"{ch.path}_enable", str(was["enable"]))
        except OSError as e:
            self.log(f"ventilador {fid}: no se pudo devolver a la BIOS ({e.strerror or e}); al 100 %")
            try:
                write(ch.path, "255")
            except OSError as e2:
                self.log(f"ventilador {fid}: {e2.strerror or e2}")
            return
        del self.original[fid]
        try:
            save_json(FANS_ORIGINAL_FILE, self.original)
        except OSError as e:
            self.log(f"ventiladores: {e}")

    def release_all(self) -> None:
        if self.test and not self.test.done:
            self.test.finish(es("el servicio se detuvo"))
        if self.original:
            self._discover()
            for fid in list(self.original):
                self._release(fid)

    def report(self) -> dict:
        out = {"saved": self.saved, "channels": {fid: f.report for fid, f in self.fans.items()}}
        if self.test:
            out["test"] = self.test.report()
        return out
