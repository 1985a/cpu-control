"""Perfiles de ajuste del procesador y su validación (la usan la interfaz, el helper y el servicio)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field

from .i18n import LANGUAGES, es, tk, tr, tr_message

MODES = ("eco", "stock", "pbo", "manual")
CO_MODES = ("off", "all", "per_core")
INT_FIELDS = ("tctl", "scalar", "co_all", "oc_mhz", "min_mhz", "max_mhz")
USER_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "cpu-control")
USER_PROFILES = os.path.join(USER_DIR, "profiles.json")
USER_CONFIG = os.path.join(USER_DIR, "config.json")


@dataclass
class Profile:
    name: str = tk("Personalizado")
    mode: str = "pbo"
    # Límites PBO (None = no tocar)
    ppt: float | None = None        # W
    tdc: float | None = None        # A
    edc: float | None = None        # A
    tctl: int | None = None         # °C
    scalar: int | None = None       # 1–10 ×
    # Curve Optimizer
    co_mode: str = "off"
    co_all: int = 0
    co_cores: list[int] = field(default_factory=list)
    # OC manual
    oc_mhz: int | None = None
    oc_volts: float | None = None
    # cpufreq (None = no tocar)
    boost: bool | None = None
    epp: str | None = None
    governor: str | None = None
    min_mhz: int | None = None
    max_mhz: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Profile:
        if not isinstance(d, dict):
            raise TypeError(es("el perfil no es un objeto"))
        p = cls()
        for k in asdict(p):
            if k in d:
                setattr(p, k, d[k])
        for k in INT_FIELDS:   # JSON admite 95.0; el SMU y cpufreq solo aceptan enteros
            v = getattr(p, k)
            if isinstance(v, float) and v.is_integer():
                setattr(p, k, int(v))
        p.co_cores = [int(x) for x in (p.co_cores or [])]
        return p


class ValidationError(ValueError):
    pass


def _num(v, label, lo, hi, integer=False):
    if v is None:
        return
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValidationError(tr("{label}: valor inválido", label=label))
    if not (lo <= v <= hi):   # también descarta NaN e infinitos, que int() no admite
        raise ValidationError(tr("{label} fuera de rango ({lo} a {hi})", label=label, lo=f"{lo:g}", hi=f"{hi:g}"))
    if integer and int(v) != v:
        raise ValidationError(tr("{label}: debe ser un número entero", label=label))


def validate(p: Profile, lim: dict) -> Profile:
    """`lim` viene de status.json (lo calcula el servicio con root a partir del hardware real)."""
    feats = lim.get("features", {})
    if not isinstance(p.name, str) or not (1 <= len(p.name) <= 40) or not p.name.isprintable():
        raise ValidationError(tr("Nombre de perfil inválido"))
    if p.mode not in MODES:
        raise ValidationError(tr("Modo inválido"))
    if p.mode == "stock":
        return Profile(name=p.name, mode="stock")   # lo demás no se usa ni se valida: no se guarda
    _check_limits(p, lim, feats)
    _check_co(p, lim, feats)
    _check_oc(p, lim, feats)
    _check_cpufreq(p, lim, feats)
    return p


def _check_limits(p: Profile, lim: dict, feats: dict) -> None:
    for key, label in (("ppt", "PPT"), ("tdc", "TDC"), ("edc", "EDC")):
        v = getattr(p, key)
        if v is not None:
            if not feats.get("limits"):
                raise ValidationError(tr("{label}: no disponible en este equipo", label=label))
            _num(v, label, *lim[key])
    if p.tctl is not None:
        if not feats.get("limits"):
            raise ValidationError(tr("Límite de temperatura no disponible"))
        _num(p.tctl, tr("Límite de temperatura"), *lim["tctl"], integer=True)
    if p.scalar is not None:
        if not feats.get("scalar"):
            raise ValidationError(tr("Escalar PBO no disponible"))
        _num(p.scalar, tr("Escalar PBO"), 1, 10, integer=True)


def _check_co(p: Profile, lim: dict, feats: dict) -> None:
    if p.co_mode not in CO_MODES:
        raise ValidationError(tr("Modo de Curve Optimizer inválido"))
    if p.co_mode == "off":
        return
    if p.mode == "manual":
        raise ValidationError(tr("Curve Optimizer no se usa en modo manual"))
    if not feats.get("co"):
        raise ValidationError(tr("Curve Optimizer no disponible en este equipo"))
    lo, hi = lim["co"]
    if p.co_mode == "all":
        _num(p.co_all, "Curve Optimizer", lo, hi, integer=True)
        return
    if not feats.get("co_per_core"):
        raise ValidationError(tr("Curve Optimizer por núcleo no disponible (mapa de núcleos sin verificar)"))
    if len(p.co_cores) != lim.get("cores", -1):
        raise ValidationError(tr("Curve Optimizer: número de núcleos incorrecto"))
    for i, v in enumerate(p.co_cores):
        _num(v, tr("Curve Optimizer núcleo {i}", i=i), lo, hi, integer=True)


def _check_oc(p: Profile, lim: dict, feats: dict) -> None:
    if p.mode != "manual":
        if p.oc_mhz is not None or p.oc_volts is not None:
            raise ValidationError(tr("Frecuencia/voltaje manual solo en modo Manual"))
        return
    if not feats.get("oc"):
        raise ValidationError(tr("OC manual no disponible en este equipo"))
    if p.oc_mhz is None or p.oc_volts is None:
        raise ValidationError(tr("OC manual: indica frecuencia y voltaje"))
    _num(p.oc_mhz, tr("Frecuencia manual"), *lim["oc_mhz"], integer=True)
    _num(p.oc_volts, tr("Voltaje manual"), *lim["oc_volts"])


def _check_cpufreq(p: Profile, lim: dict, feats: dict) -> None:
    if p.boost is not None and not isinstance(p.boost, bool):
        raise ValidationError(tr("Boost inválido"))
    if p.boost is not None and not feats.get("boost"):
        raise ValidationError(tr("Control de boost no disponible"))
    if p.epp is not None and p.epp not in lim.get("epps", []):
        raise ValidationError(tr("Preferencia de energía (EPP) no disponible"))
    if p.governor is not None and p.governor not in lim.get("governors", []):
        raise ValidationError(tr("Gobernador no disponible"))
    fr = lim.get("freq_mhz")
    for v, label in ((p.min_mhz, tr("Frecuencia mínima")), (p.max_mhz, tr("Frecuencia máxima"))):
        if v is not None:
            if not fr:
                raise ValidationError(tr("{label}: no disponible", label=label))
            _num(v, label, fr[0], fr[1], integer=True)
    if p.min_mhz is not None and p.max_mhz is not None and p.min_mhz > p.max_mhz:
        raise ValidationError(tr("La frecuencia mínima es mayor que la máxima"))


# --- Preajustes ------------------------------------------------------------
def preset(mode: str, lim: dict, stock: dict, cores: int) -> Profile:
    names = {"eco": "Eco", "stock": tk("Fábrica"), "pbo": "PBO", "manual": tk("Manual")}
    p = Profile(name=names[mode], mode=mode)
    feats = lim.get("features", {})
    if mode == "eco" and feats.get("limits") and stock.get("ppt"):
        # Parecido al modo Eco de AMD (105 W → 65 W TDP, 65 W → 45 W)
        p.ppt = round(max(lim["ppt"][0], stock["ppt"] * 0.65))
        if stock.get("tdc"):
            p.tdc = round(max(lim["tdc"][0], stock["tdc"] * 0.72))
        if stock.get("edc"):
            p.edc = round(max(lim["edc"][0], stock["edc"] * 0.72))
        if "balance_power" in lim.get("epps", []):
            p.epp = "balance_power"
    elif mode == "pbo" and feats.get("limits") and stock.get("ppt"):
        p.ppt = round(min(lim["ppt"][1], stock["ppt"] * 1.25))
        if stock.get("tdc"):
            p.tdc = round(min(lim["tdc"][1], stock["tdc"] * 1.2))
        if stock.get("edc"):
            p.edc = round(min(lim["edc"][1], stock["edc"] * 1.2))
        if feats.get("co"):
            p.co_mode = "per_core" if feats.get("co_per_core") else "all"
            p.co_cores = [0] * cores
    elif mode == "manual" and feats.get("oc"):
        hw = lim.get("freq_mhz") or (2000, 4000)
        p.oc_mhz = int(round(hw[1] * 0.95 / 25) * 25)
        p.oc_volts = 1.20
    return p


# --- Archivos del usuario ------------------------------------------------
def load_user_profiles() -> list[Profile]:
    try:
        with open(USER_PROFILES) as f:
            return [Profile.from_dict(d) for d in json.load(f)]
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def save_user_profiles(profiles: list[Profile]) -> None:
    os.makedirs(USER_DIR, exist_ok=True)
    tmp = USER_PROFILES + ".tmp"
    with open(tmp, "w") as f:
        json.dump([p.to_dict() for p in profiles], f, indent=2, ensure_ascii=False)
    os.replace(tmp, USER_PROFILES)


# Los nombres propios de la app se guardan en español y se ven en el idioma elegido
OWN_NAMES = {tk("Personalizado"), "Eco", tk("Fábrica"), "PBO", tk("Manual"), tk(
        "Asistente"), tk("OC manual (asistente)"),
             tk("Silencioso"), tk("Eficiente (recomendado)"), tk("Rendimiento"), tk("Máximo PBO"), tk("Solo undervolt"),
             "Undervolt X3D", tk("Ahorro sin SMU")}
GUIDE_NAME = re.compile(r"Manual \d\.\d\d V \(guía r/ryzen\)")


def profile_label(name: str) -> str:
    """Nombre para mostrar; los que puso el usuario no se tocan."""
    if name in OWN_NAMES:
        return tr(name)
    return tr_message(name) if GUIDE_NAME.fullmatch(name) else name


# --- Idioma de la interfaz -------------------------------------------------
def load_language() -> str:
    try:
        with open(USER_CONFIG, encoding="utf-8") as f:
            language = json.load(f)["language"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return "auto"
    return language if isinstance(language, str) and language in LANGUAGES else "auto"


def save_language(language: str) -> None:
    os.makedirs(USER_DIR, exist_ok=True)
    tmp = USER_CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"language": language}, f)
    os.replace(tmp, USER_CONFIG)
