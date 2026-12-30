"""De quién es cada ventilador: nombres de `sensors` (lm_sensors), del driver o, si no hay, deducidos del chip.

El kernel solo conoce «fan2»; a qué conector va lo sabe /etc/sensors.d, que cada usuario o fabricante rellena.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass

from .fans import Channel, Source
from .i18n import tk, tr
from .paths import SYSROOT, read

# en orden: «CPU Pump» es una bomba y «NVME Exhaust» es del disco aunque diga «exhaust»
OWNERS = ((tk("Bomba de agua"), ("PUMP", "AIO", "BOMBA")),
          (tk("Disco NVMe"), ("NVME", "M.2", "SSD")),
          (tk("Tarjeta gráfica"), ("GPU", "VGA", "GRÁFICA")),
          (tk("Fuente"), ("PSU", "POWER SUPPLY", "FUENTE")),
          (tk("Placa"), ("CHIPSET", "PCH", "VRM", "MOTHERBOARD", "PLACA")),
          (tk("Procesador"), ("CPU", "PROCESADOR", "DISIPADOR")),
          (tk("Caja"), ("SYS", "CHASSIS", "CHA_", "CASE", "CAJA", "FRONT", "REAR", "TRASER", "EXHAUST", "INTAKE")))
# qué fanN suele llevar el procesador: Nuvoton llama a sus entradas SYSFAN, CPUFAN, AUXFAN…; ITE y
# Fintek empiezan por la de la CPU
CPU_FAN = (("nct67", 2), ("nct61", 2), ("it8", 1), ("f718", 1), ("f814", 1))


@dataclass(frozen=True)
class Identity:
    name: str
    owner: str | None
    why: str


def sensors_labels() -> dict[tuple[str, str], str]:
    """{(chip, «fan2»): nombre} con los nombres puestos en la configuración de lm_sensors."""
    override = os.environ.get("CPU_CONTROL_FAKE_SENSORS") if SYSROOT else None
    if SYSROOT and not override:
        return {}   # equipo simulado: `sensors` hablaría del real
    if not override and not shutil.which("sensors"):
        return {}
    try:
        text = override or subprocess.run(["sensors", "-j"], capture_output=True, text=True, timeout=3,
                                          check=False).stdout
        return parse_labels(json.loads(text))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def parse_labels(data) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    chips = [(name.split("-")[0], features) for name, features in data.items()] if isinstance(data, dict) else []
    names = [chip for chip, _ in chips]
    for chip, features in chips:
        if names.count(chip) > 1 or not isinstance(features, dict):
            continue   # dos chips iguales: no se sabe cuál es cuál
        for label, values in features.items():
            for key in values if isinstance(values, dict) else ():
                channel = key.removesuffix("_input")
                if key.endswith("_input") and label != channel:
                    out[chip, channel] = label
    return out


def owner_of(name: str) -> str | None:
    upper = name.upper()
    return next((owner for owner, words in OWNERS if any(w in upper for w in words)), None)


def identify(ch: Channel, labels: dict[tuple[str, str], str], custom: str | None = None,
             measured: dict | None = None) -> Identity:
    """`measured` es lo que averiguó la detección automática (fan_test.py) sobre ese ventilador."""
    label = labels.get((ch.chip, f"fan{ch.index}"))
    driver = read(ch.path.replace("/pwm", "/fan") + "_label")
    unnamed = tr("Ventilador {n}", n=ch.index)
    known = [(custom, tr("por el nombre que le pusiste")), (label, tr("según sensors")), (driver, tr(
            "según el driver"))]
    name = next((n for n, _ in known if n), unnamed)
    for text, why in known:
        if text and (owner := owner_of(text)):
            if measured and measured.get("cpu") is not None and measured["cpu"] != (owner == "Procesador"):
                note = (tr("; pero en la detección es el que más enfría el procesador") if measured["cpu"] else
                        tr("; en la detección no enfría el procesador"))
                return Identity(name, owner, why + note)
            return Identity(name, owner, why)
    if measured and measured.get("cpu") is not None:
        cpu = measured["cpu"]
        name = name if name != unnamed else f"{tr('Procesador') if cpu else tr('Caja')} ({ch.index})"
        return Identity(name, "Procesador" if cpu else "Caja",
                        tr("medido: el procesador sube {delta} °C cuando baja de velocidad",
                           delta=f"{max(0, measured['delta']):.1f}"))
    if measured and not measured.get("tach"):
        return Identity(name, None, tr("en la detección no respondió ningún ventilador"))
    usual = next((index for prefix, index in CPU_FAN if ch.chip.startswith(prefix)), None)
    if usual:
        return Identity(name, "Procesador" if ch.index == usual else "Caja",
                        tr("probable, por el orden habitual del chip"))
    return Identity(name, None, tr("no se sabe a qué pertenece: usa «Detectar a qué pertenecen» o ponle un nombre"))


def source_name(src: Source, labels: dict[tuple[str, str], str]) -> str:
    """Nombre del sensor de temperatura; el del procesador ya es claro."""
    label = labels.get((src.id.split("@")[0], src.id.rsplit(":", 1)[1]))
    if not label or src.cpu or src.name.endswith(f" · {label}"):   # el del driver: ya está, y con su chip
        return tr(src.name) if src.cpu else src.name
    return label
