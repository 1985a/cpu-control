"""Qué va a cambiar al pulsar «Aplicar»: cada opción con el valor que tiene ahora y el que tendrá.

Se compara con lo que está puesto de verdad (perfil aplicado, valores de fábrica y cpufreq en vivo), no con lo
que se veía al abrir la página: así aparece también lo que se movió sin querer al desplazarse.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .i18n import tk, tr
from .profile import Profile

MODE_NAMES = {"eco": "Eco", "stock": tk("Fábrica"), "pbo": "PBO", "manual": tk("Manual")}
LIMITS = {"ppt": ("PPT", " W"), "tdc": ("TDC", " A"), "edc": ("EDC", " A"),
          "tctl": (tk("Límite de temperatura"), " °C"), "scalar": (tk("Escalar PBO"), "×")}
CPUFREQ = {"boost": "Precision Boost", "epp": tk("Preferencia de energía (EPP)"), "governor": tk("Gobernador"),
           "min_mhz": tk("Frecuencia mínima"), "max_mhz": tk("Frecuencia máxima")}
FAN_MODES = {"bios": "BIOS", "curve": tk("curva"), "fixed": tk("fijo")}
BOOT = tk("Aplicar al iniciar el sistema")


@dataclass(frozen=True)
class Change:
    label: str
    old: str
    new: str
    note: str = ""


def _on(value: bool) -> str:
    return tr("activado") if value else tr("apagado")


# --- procesador -------------------------------------------------------------
def baseline(applied: Profile | None, live: dict) -> Profile:
    """El perfil que deja los controles como está el equipo ahora."""
    known = {k: v for k, v in live.items() if k in CPUFREQ and v is not None}
    return replace(applied or Profile(name="Fábrica", mode="stock"), **known)


def _co(p: Profile, bios: list | None, cores: int) -> list | None:
    """Curve Optimizer de cada núcleo; None = el de la BIOS, que no se pudo leer."""
    if p.co_mode == "all":
        return [p.co_all] * cores
    return list(p.co_cores) if p.co_mode == "per_core" else bios


def _smu_values(p: Profile, status: dict) -> dict:
    """Límites y OC que deja puestos el perfil. None = valor de fábrica desconocido o frecuencia automática."""
    stock = {**status.get("stock", {}), "scalar": 1}
    values = {k: stock.get(k) if getattr(p, k) is None else getattr(p, k) for k in LIMITS}
    manual = p.mode == "manual"
    return values | {"oc_mhz": p.oc_mhz if manual else None, "oc_volts": p.oc_volts if manual else None}


def _cpufreq_values(p: Profile, status: dict, live: dict) -> dict:
    """Lo que el perfil no indica vuelve a fábrica solo si la app lo había cambiado, igual que hace el servicio."""
    touched, stock = status.get("touched", {}), status.get("stock", {}).get("cpufreq", {})
    out = {}
    for k in CPUFREQ:
        v = getattr(p, k) if p.mode != "stock" else None
        if v is None:
            v = stock.get(k) if touched.get(f"cf_{k}") else None
        out[k] = live.get(k) if v is None else v
    return out


def _text(key: str, value) -> str:
    if key in LIMITS:
        return tr("de fábrica") if value is None else f"{value:g}{LIMITS[key][1]}"
    if key == "oc_volts":
        return tr("automático") if value is None else f"{value:.3f} V"
    if key == "oc_mhz":
        return tr("automática") if value is None else f"{value} MHz"
    if key == "boost":
        return _on(value)
    return f"{value} MHz" if key in ("min_mhz", "max_mhz") else str(value)


def _co_changes(old: list | None, new: list | None, loaded: list | None, name: str) -> list[Change]:
    if old == new:
        return []

    def text(values, i=0) -> str:
        return "BIOS" if values is None else f"{values[i]:+d}" if i < len(values) else "—"

    def note(i=0) -> str:
        return _loaded_note(name, text(loaded, i)) if loaded and text(loaded, i) != text(new, i) else ""
    if all(v is None or len(set(v)) == 1 for v in (old, new, loaded)):
        return [Change(tr("Curve Optimizer (todos los núcleos)"), text(old), text(new), note())]
    return [Change(tr("Curve Optimizer núcleo {i}", i=i), text(old, i), text(new, i), note(i))
            for i in range(len(new or old)) if text(old, i) != text(new, i)]


def _loaded_note(name: str, value: str) -> str:
    return tr("el perfil «{name}» trae {value}", name=name, value=value)


def tuning_changes(new: Profile, applied: Profile | None, status: dict, live: dict, *, boot: tuple[bool, bool],
                   loaded: tuple[str, Profile] | None = None) -> list[Change]:
    """`live` es cpufreq.capture(); `boot`, el interruptor de arranque (antes, después); `loaded`, el perfil que
    se cargó en los controles: si algo ya no coincide con él, se avisa, porque pudo moverse sin querer."""
    current = applied or Profile(mode="stock")
    name, source = loaded or ("", None)
    out = []
    if new.mode != current.mode:
        out.append(Change(tr("Modo"), tr(MODE_NAMES.get(current.mode, current.mode)), tr(MODE_NAMES[new.mode])))
    was = _smu_values(current, status) | {k: live.get(k) for k in CPUFREQ}
    will = _smu_values(new, status) | _cpufreq_values(new, status, live)
    expected = _smu_values(source, status) | _cpufreq_values(source, status, live) if source else {}
    labels = {k: v[0] for k, v in LIMITS.items()} | {"oc_mhz": tk("Frecuencia de todos los núcleos"),
                                                    "oc_volts": tk("Voltaje del núcleo")} | CPUFREQ
    for key, label in labels.items():
        if new.mode == "manual" and key in LIMITS:
            continue   # en modo manual el servicio no toca los límites
        if was[key] == will[key]:
            continue
        note = _loaded_note(name, _text(key, expected[key])) if source and expected[key] != will[key] else ""
        old = "—" if key in CPUFREQ and was[key] is None else _text(key, was[key])
        out.append(Change(tr(label), old, _text(key, will[key]), note))
    if new.mode != "manual":
        out += _tuning_co(new, current, status, loaded)
    if boot[0] != boot[1]:
        out.append(Change(tr(BOOT), _on(boot[0]), _on(boot[1])))
    return out


def _tuning_co(new: Profile, current: Profile, status: dict, loaded: tuple[str, Profile] | None) -> list[Change]:
    cores = (status.get("limits") or {}).get("cores", 0)
    bios = status.get("stock", {}).get("co")
    old = status.get("co_current") or _co(current, bios, cores)
    if new.co_mode == "off" and not status.get("touched", {}).get("co"):
        return []   # nunca se tocó: sigue como está
    name, source = loaded or ("", None)
    return _co_changes(old, _co(new, bios, cores), _co(source, bios, cores) if source else None, name)


# --- ventiladores ----------------------------------------------------------
def _points(curve) -> str:
    return " · ".join(f"{t}° {pct}%" for t, pct in curve)


def _curve_changes(old: dict, new: dict, sources: dict[str, str]) -> list[Change]:
    out = []
    if old["source"] != new["source"]:
        out.append(Change(tr("Sensor que sigue"), *(sources.get(c["source"], c["source"]) for c in (old, new))))
    if len(old["curve"]) == len(new["curve"]):
        out += [Change(tr("Punto {n} de la curva", n=n), _points([a]), _points([b]))
                for n, (a, b) in enumerate(zip(old["curve"], new["curve"], strict=True), 1) if list(a) != list(b)]
    else:
        out.append(Change(tr("Curva"), _points(old["curve"]), _points(new["curve"])))
    if old["hysteresis"] != new["hysteresis"]:
        out.append(Change(tr("Histéresis al bajar"), f"{old['hysteresis']} °C", f"{new['hysteresis']} °C"))
    return out


def _fan_mode(cfg: dict) -> str:
    text = tr(FAN_MODES[cfg["mode"]])
    if cfg["mode"] == "fixed":
        return f"{text} {cfg['fixed']} %"
    return f"{text} ({_points(cfg['curve'])})" if cfg["mode"] == "curve" else text


def fan_changes(new: dict[str, dict], applied: dict[str, dict], names: dict[str, str], sources: dict[str, str], *,
                boot: tuple[bool, bool]) -> list[Change]:
    """`names` y `sources` dan el nombre visible de cada ventilador y sensor."""
    out = []
    for fid in dict.fromkeys([*names, *applied, *new]):
        old_cfg, new_cfg = applied.get(fid, {"mode": "bios"}), new.get(fid, {"mode": "bios"})
        if old_cfg["mode"] == new_cfg["mode"] == "curve":
            found = _curve_changes(old_cfg, new_cfg, sources)
        elif _fan_mode(old_cfg) != _fan_mode(new_cfg):
            found = [Change(tr("Control"), _fan_mode(old_cfg), _fan_mode(new_cfg))]
        else:
            found = []
        out += [replace(c, label=f"{names.get(fid, fid)} · {c.label}") for c in found]
    if boot[0] != boot[1]:
        out.append(Change(tr(BOOT), _on(boot[0]), _on(boot[1])))
    return out
