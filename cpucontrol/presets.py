"""Especificaciones por modelo de Ryzen y perfiles recomendados.

Los perfiles solo usan valores que ese procesador maneja:
  * Fábrica y Eco: límites oficiales de AMD para su TDP (PPT/TDC/EDC del socket).
  * El resto se calcula a partir de los límites de fábrica de ESE chip y nunca pasa
    del «tope seguro», que depende del modelo (los X3D no se suben) y de la placa
    (A320/A520/B350/A620 tienen VRM de entrada).
  * El Curve Optimizer de los perfiles es moderado y deja a los mejores núcleos (CPPC)
    5 puntos menos agresivos, porque suelen tolerar menos undervolt. Cada chip es distinto:
    hay que probar la estabilidad.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .i18n import es, tk, tr

# Límites de socket de AMD por TDP: (PPT W, TDC A, EDC A)
SOCKET_LIMITS = {
    ("AM4", 65): (88, 60, 90),
    ("AM4", 105): (142, 95, 140),
    ("AM5", 65): (88, 75, 150),
    ("AM5", 105): (142, 110, 170),
    ("AM5", 120): (162, 120, 180),
    ("AM5", 170): (230, 160, 225),
}
# Modo Eco oficial de AMD: TDP origen → TDP destino
ECO = {("AM4", 65): 45, ("AM4", 105): 65, ("AM5", 105): 65, ("AM5", 170): 105}
ECO_LIMITS = {("AM4", 45): (60, 45, 65)}

# modelo → (TDP W, Tjmax °C, boost máx. GHz, núcleos)
MODELS = {
    # Zen 2
    "3100": (65, 95, 3.9, 4), "3300X": (65, 95, 4.3, 4), "3500X": (65, 95, 4.1, 6), "3600": (65, 95, 4.2, 6),
    "3700X": (65, 95, 4.4, 8), "3800X": (105, 95, 4.5, 8), "3800XT": (105, 95, 4.7, 8), "3900X": (105, 95, 4.6, 12),
    "3900XT": (105, 95, 4.7, 12), "3950X": (105, 95, 4.7, 16), "4600G": (65, 95, 4.2, 6), "4700G": (65, 95, 4.4, 8),
    # Zen 3
    "5500": (65, 90, 4.2, 6), "5600": (65, 90, 4.4, 6), "5600X": (65, 95, 4.6, 6), "5600G": (65, 95, 4.4, 6),
    "5600GT": (65, 95, 4.6, 6), "5600T": (65, 90, 4.5, 6), "5600XT": (65, 90, 4.7, 6), "5700": (65, 90, 4.6, 8),
    "5700X": (65, 90, 4.6, 8), "5700G": (65, 95, 4.6, 8), "5800": (65, 90, 4.6, 8), "5800X": (105, 90, 4.7, 8),
    "5900X": (105, 90, 4.8, 12), "5900XT": (105, 90, 4.8, 16), "5950X": (105, 90, 4.9, 16),
    "5600X3D": (105, 89, 4.4, 6), "5700X3D": (105, 90, 4.1, 8), "5800X3D": (105, 90, 4.5, 8),
    # Zen 4
    "7600": (65, 95, 5.1, 6), "7600X": (105, 95, 5.3, 6), "7700": (65, 95, 5.3, 8), "7700X": (105, 95, 5.4, 8),
    "7900": (65, 95, 5.4, 12), "7900X": (170, 95, 5.6, 12), "7950X": (170, 95, 5.7, 16),
    "7800X3D": (120, 89, 5.0, 8), "7900X3D": (120, 89, 5.6, 12), "7950X3D": (120, 89, 5.7, 16),
    "8500G": (65, 95, 5.0, 6), "8600G": (65, 95, 5.0, 6), "8700G": (65, 95, 5.1, 8),
    # Zen 5
    "9600": (65, 95, 5.2, 6), "9600X": (65, 95, 5.4, 6), "9700X": (65, 95, 5.5, 8), "9900X": (120, 95, 5.6, 12),
    "9950X": (170, 95, 5.7, 16), "9800X3D": (120, 95, 5.2, 8), "9900X3D": (120, 95, 5.5, 12),
    "9950X3D": (170, 95, 5.7, 16),
}

LOW_VRM_CHIPSETS = {"A320", "A520", "B350", "A620"}


@dataclass
class Spec:
    model: str | None            # "5500"
    known: bool
    socket: str | None
    tdp: int | None
    tjmax: int | None
    boost_ghz: float | None
    x3d: bool = False
    stock: tuple | None = None   # (PPT, TDC, EDC) de AMD
    cap: tuple | None = None     # tope seguro (PPT, TDC, EDC) para sliders y perfiles
    cap_reason: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("model", "known", "socket", "tdp", "tjmax", "boost_ghz", "x3d",
                                              "stock", "cap", "cap_reason", "notes")}


def parse_model(model_name: str) -> str | None:
    m = re.search(r"Ryzen\s+\d+\s+(?:PRO\s+)?(\d{4}[A-Z0-9]*)", model_name, re.I)
    if not m:
        return None
    return m.group(1).upper()


def spec_for(model_name: str, generation: str | None, chipset: str | None) -> Spec:
    model = parse_model(model_name)
    data = MODELS.get(model) if model else None
    socket = None
    if generation:
        socket = "AM5" if generation.startswith(("Zen 4", "Zen 5")) else "AM4"
    if not data:
        return Spec(model, False, socket, None, None, None,
                    notes=[tr("Modelo sin datos en la tabla: solo se ofrecen perfiles relativos a los límites que "
                           "lee el servicio.")])
    tdp, tjmax, boost, _cores = data
    x3d = "X3D" in model
    s = Spec(model, True, socket, tdp, tjmax, boost, x3d, SOCKET_LIMITS.get((socket, tdp)))
    if s.stock:
        if x3d:
            factor, s.cap_reason = 1.0, tr("los X3D son sensibles al voltaje: no se suben sus límites")
        elif chipset in LOW_VRM_CHIPSETS:
            factor, s.cap_reason = 1.2, tr("placa {chipset} con VRM de entrada: tope al 120 % de fábrica",
                                           chipset=chipset)
        elif chipset == "B450":
            factor, s.cap_reason = 1.3, tr("placa B450: tope al 130 % de fábrica")
        else:
            factor, s.cap_reason = 1.4, tr("tope al 140 % de fábrica")
        s.cap = tuple(round(v * factor) for v in s.stock)
    if model == "5800X3D":
        s.notes.append(tr("El 5800X3D tiene PBO y overclock bloqueados por AMD; solo admite Curve Optimizer negativo."))
    return s


RISKS = (tk("bajo"), tk("medio"))


@dataclass
class Preset:
    id: str
    name: str
    summary: str
    risk: str                    # "bajo" | "medio"
    values: dict                 # campos de Profile
    needs: list[str] = field(default_factory=list)   # funciones necesarias
    detail: str = ""


def _co(base: int, cores: list, rng: int, per_core: bool) -> dict:
    base = max(-rng, min(rng, base))
    if not per_core:
        return {"co_mode": "all", "co_all": base}
    ranks = sorted((c for c in cores if c.rank), key=lambda c: c.rank)
    best = {c.index for c in ranks[:2]}
    return {"co_mode": "per_core",
            "co_cores": [min(0, base + 5) if c.index in best else base for c in cores]}


class _Builder:
    """Calcula los perfiles de un procesador concreto a partir de sus límites de fábrica."""

    def __init__(self, spec: Spec, stock: dict, feats: dict, cores: list, co_range: int, epps: list[str]):
        self.spec, self.cores, self.co_range, self.epps = spec, cores, co_range, epps
        amd = spec.stock or (None, None, None)
        self.ppt, self.tdc, self.edc = (stock.get(k) or v for k, v in zip(("ppt", "tdc", "edc"), amd, strict=True))
        self.known_limits = bool(self.ppt and self.tdc and self.edc)
        self.cap = spec.cap
        if not self.cap and self.known_limits:
            self.cap = (round(self.ppt * 1.3), round(self.tdc * 1.3), round(self.edc * 1.3))
        self.per_core = bool(feats.get("co_per_core"))
        self.has_co = bool(feats.get("co")) and co_range > 0
        self.zen4 = co_range >= 50

    def limits(self, ppt: float, tdc: float, edc: float) -> dict:
        values = (ppt, tdc, edc)
        if self.cap:
            values = [min(v, top) for v, top in zip(values, self.cap, strict=True)]
        return dict(zip(("ppt", "tdc", "edc"), map(round, values), strict=True))

    def epp(self, name: str) -> dict:
        return {"epp": name} if name in self.epps else {}

    def co(self, zen4: int, older: int) -> dict:
        if not self.has_co:
            return {}
        return _co(zen4 if self.zen4 else older, self.cores, self.co_range, self.per_core)

    def saving(self) -> list[Preset]:
        spec = self.spec
        quiet = self.limits(self.ppt * 0.55, self.tdc * 0.6, self.edc * 0.7)
        tctl = min(80, (spec.tjmax or 90) - 10)
        out = [Preset("silencioso", tk("Silencioso"), tr("PPT {ppt} W · tope {tctl} °C", ppt=quiet['ppt'], tctl=tctl)
                      + (tr(" · CO moderado") if self.has_co else ""), "bajo",
                      {"mode": "pbo", **quiet, "tctl": tctl, **self.epp("balance_power"), **self.co(-20, -10)},
                      ["limits"],
                      tr("Mínimo consumo y ruido. Pierde rendimiento multinúcleo bajo carga pesada; en uso "
                      "normal y juegos ligeros casi no se nota."))]
        eco_tdp = ECO.get((spec.socket, spec.tdp)) if spec.known else None
        eco_vals = ECO_LIMITS.get((spec.socket, eco_tdp)) or SOCKET_LIMITS.get((spec.socket, eco_tdp))
        if eco_vals:
            e = dict(zip(("ppt", "tdc", "edc"), eco_vals, strict=True))
            out.append(Preset("eco", f"Eco {eco_tdp} W (AMD)", f"PPT {e['ppt']} · TDC {e['tdc']} · EDC {e['edc']}",
                              "bajo", {"mode": "eco", **e, **self.epp("balance_power")}, ["limits"],
                              tr("El modo Eco oficial de AMD para un procesador de {tdp} W: mismos límites que un "
                                 "modelo de {eco_tdp} W.", tdp=spec.tdp, eco_tdp=eco_tdp)))
        return out

    def balanced(self) -> list[Preset]:
        eff = self.limits(self.ppt * 0.8, self.tdc * 0.85, self.edc * 0.9)
        return [
            Preset("eficiente", tk("Eficiente (recomendado)"), f"PPT {eff['ppt']} W"
                   + (f" · CO {'−25' if self.zen4 else '−15'}" if self.has_co else ""), "bajo",
                   {"mode": "pbo", **eff, **self.epp("balance_performance"), **self.co(-25, -15)}, ["limits"],
                   tr("Menos consumo y temperatura con un rendimiento muy cercano al de fábrica: el "
                   "Curve Optimizer recupera frecuencia al bajar el voltaje. Prueba la estabilidad.")),
            Preset("fabrica", tk("Fábrica"), f"PPT {round(self.ppt)} · TDC {round(self.tdc)} · EDC {round(self.edc)}",
                   "bajo", {"mode": "stock"}, [], tr("Lo que trae la BIOS, sin cambios.")),
        ]

    def performance(self) -> list[Preset]:
        if self.spec.x3d or not self.cap or self.cap[0] <= self.ppt:
            return []
        perf = self.limits(self.ppt * 1.15, self.tdc * 1.15, self.edc * 1.15)
        out = [Preset("rendimiento", tk("Rendimiento"), f"PPT {perf['ppt']} · TDC {perf['tdc']} · EDC {perf['edc']}",
                      "medio", {"mode": "pbo", **perf, **self.epp("balance_performance"), **self.co(-15, -10)},
                      ["limits"],
                      tr("Un poco más de potencia que de fábrica para sostener el boost en cargas largas. "
                      "Necesita buena refrigeración."))]
        if self.cap[0] >= self.ppt * 1.3:
            top = self.limits(*self.cap)
            out.append(Preset("maximo", tk("Máximo PBO"), f"PPT {top['ppt']} · TDC {top['tdc']} · EDC {top['edc']}",
                              "medio", {"mode": "pbo", **top, **self.epp("performance"), **self.co(-10, -10)},
                              ["limits"],
                              tr("El tope seguro para este procesador en esta placa. Más calor y consumo por "
                              "una ganancia pequeña; solo con disipador de torre o líquida.")))
        return out

    def undervolt(self) -> list[Preset]:
        if not self.known_limits and self.has_co:
            return [Preset("co", tk("Solo undervolt"), f"CO {'−25' if self.zen4 else '−15'}", "bajo",
                           {"mode": "pbo", **self.co(-25, -15)}, ["co"],
                           tr("Baja el voltaje sin cambiar los límites de potencia."))]
        if self.spec.x3d and self.has_co:
            return [Preset("co", "Undervolt X3D", "CO −20", "bajo", {"mode": "pbo", **self.co(-20, -20)}, ["co"],
                           tr("Los X3D ganan mucho con un Curve Optimizer negativo: menos temperatura y más "
                           "frecuencia sostenida."))]
        return []

    def manual(self, oc_cap: float | None) -> list[Preset]:
        """Guía de michaelnager (r/ryzen): OC manual con tope de voltaje; la frecuencia la busca el asistente."""
        if not oc_cap or self.spec.x3d:
            return []
        start = int(max(2500, (self.spec.boost_ghz or 4.0) * 1000 - 200) // 25 * 25)
        return [Preset("guia", es("Manual {volts} V (guía r/ryzen)", volts=f"{oc_cap:.2f}"), tr(
                "{start} MHz · {oc_cap} V máx.", start=start, oc_cap=f"{oc_cap:.2f}"),
                       "medio", {"mode": "manual", "oc_mhz": start, "oc_volts": oc_cap}, ["oc"],
                       tr("Voltaje fijo con tope seguro y la frecuencia más alta estable en todos los núcleos. "
                       "Carga un punto de partida; usa el Asistente OC para encontrar la de tu chip."))]


def build(spec: Spec, stock: dict, feats: dict, cores: list, co_range: int, epps: list[str],
          oc_cap: float | None = None) -> list[Preset]:
    """Perfiles para ESTE procesador. `stock` = valores leídos por el servicio (tabla PM) si los hay."""
    b = _Builder(spec, stock, feats, cores, co_range, epps)
    out = b.saving() + b.balanced() + b.performance() if b.known_limits else []
    out += b.undervolt() + b.manual(oc_cap)
    # Sin ryzen_smu: perfil de solo cpufreq que siempre funciona
    out.append(Preset("ahorro", tk("Ahorro sin SMU"), tr("Sin boost · EPP power"), "bajo",
                      {"mode": "eco", "boost": False, **b.epp("power")}, ["boost"],
                      tr("Apaga el Precision Boost: baja mucho el consumo y la temperatura, a costa de rendimiento. "
                      "Funciona sin ryzen_smu.")))
    return out
