"""Resumen de cambios antes de aplicar: qué estaba puesto, qué se pide y qué se movió sin querer.

Uso: python3 tests/test_changes.py   (solo lógica; no toca el hardware)
"""
import os
import sys
import unittest
from typing import ClassVar

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cpucontrol.changes import baseline, fan_changes, tuning_changes
from cpucontrol.profile import Profile

LIVE = {"governor": "powersave", "epp": "balance_performance", "min_mhz": 400, "max_mhz": 4200, "boost": True}
STATUS = {"stock": {"ppt": 88, "tdc": 60, "edc": 90, "tctl": 90, "co": [0, 0, 0], "cpufreq": LIVE},
          "limits": {"cores": 3}, "co_current": [0, 0, 0], "touched": {}}
OFF = (False, False)


def rows(new, applied=None, status=STATUS, live=LIVE, boot=OFF, loaded=None):
    return [(c.label, c.old, c.new) for c in tuning_changes(new, applied, status, live, boot=boot, loaded=loaded)]


class TuningTest(unittest.TestCase):
    def test_nothing_changed(self):
        p = Profile(mode="pbo", ppt=70, co_mode="per_core", co_cores=[-10, -5, -10], **LIVE)
        self.assertEqual(rows(p, p, STATUS | {"co_current": [-10, -5, -10]}), [])

    def test_one_value_moved(self):
        self.assertEqual(rows(Profile(mode="pbo", ppt=72), Profile(mode="pbo", ppt=70)), [("PPT", "70 W", "72 W")])

    def test_without_a_profile_it_compares_with_factory(self):
        self.assertEqual(rows(Profile(mode="pbo", ppt=70)), [("Modo", "Fábrica", "PBO"), ("PPT", "88 W", "70 W")])

    def test_unset_limit_goes_back_to_factory(self):
        self.assertEqual(rows(Profile(mode="pbo"), Profile(mode="pbo", ppt=70)), [("PPT", "70 W", "88 W")])
        unknown = STATUS | {"stock": {}}
        self.assertEqual(rows(Profile(mode="pbo"), Profile(mode="pbo", ppt=70), unknown),
                         [("PPT", "70 W", "de fábrica")])

    def test_cpufreq_compares_with_the_live_value(self):
        # otro programa cambió el gobernador después de aplicar el perfil
        p = Profile(mode="pbo", governor="powersave", boost=False)
        self.assertEqual(rows(p, p, live=LIVE | {"governor": "performance"}),
                         [("Precision Boost", "activado", "apagado"), ("Gobernador", "performance", "powersave")])

    def test_cpufreq_not_requested(self):
        live, p = LIVE | {"max_mhz": 3000}, Profile(mode="pbo")
        self.assertEqual(rows(p, p, live=live), [])   # la app no lo tocó: el servicio tampoco lo cambia
        self.assertEqual(rows(p, p, STATUS | {"touched": {"cf_max_mhz": True}}, live),
                         [("Frecuencia máxima", "3000 MHz", "4200 MHz")])

    def test_curve_optimizer(self):
        old = Profile(mode="pbo", co_mode="per_core", co_cores=[-10, -5, -10])
        status = STATUS | {"co_current": [-10, -5, -10], "touched": {"co": True}}
        new = Profile(mode="pbo", co_mode="per_core", co_cores=[-10, -6, -10])
        self.assertEqual(rows(new, old, status), [("Curve Optimizer núcleo 1", "-5", "-6")])
        self.assertEqual(rows(Profile(mode="pbo", co_mode="all", co_all=-15), Profile(mode="pbo")),
                         [("Curve Optimizer (todos los núcleos)", "+0", "-15")])
        self.assertEqual(len(rows(Profile(mode="pbo"), old, status)), 3)   # vuelve a lo de la BIOS
        self.assertEqual(rows(Profile(mode="pbo"), Profile(mode="pbo")), [])

    def test_curve_optimizer_without_reading_the_bios(self):
        status = STATUS | {"stock": {}, "co_current": None}
        self.assertEqual(rows(Profile(mode="pbo", co_mode="all", co_all=-15), Profile(mode="pbo"), status),
                         [("Curve Optimizer (todos los núcleos)", "BIOS", "-15")])

    def test_manual_oc(self):
        manual = Profile(mode="manual", oc_mhz=4150, oc_volts=1.3)
        self.assertEqual(rows(manual, Profile(mode="pbo", ppt=70)),
                         [("Modo", "PBO", "Manual"), ("Frecuencia de todos los núcleos", "automática", "4150 MHz"),
                          ("Voltaje del núcleo", "automático", "1.300 V")])
        self.assertIn(("Voltaje del núcleo", "1.300 V", "automático"), rows(Profile(mode="stock"), manual))

    def test_startup_switch(self):
        p = Profile(mode="pbo")
        self.assertEqual(rows(p, p, boot=(False, True)), [("Aplicar al iniciar el sistema", "apagado", "activado")])

    def test_warns_about_what_moved_after_loading_a_profile(self):
        source = Profile(mode="pbo", ppt=70, tdc=51, co_mode="per_core", co_cores=[-15, -10, -15])
        new = Profile(mode="pbo", ppt=72, tdc=51, co_mode="per_core", co_cores=[-15, -11, -15])
        found = tuning_changes(new, Profile(mode="pbo"), STATUS, LIVE, boot=OFF, loaded=("Eficiente", source))
        self.assertEqual({c.label: c.note for c in found},
                         {"PPT": "el perfil «Eficiente» trae 70 W", "TDC": "", "Curve Optimizer núcleo 0": "",
                          "Curve Optimizer núcleo 1": "el perfil «Eficiente» trae -10", "Curve Optimizer núcleo 2": ""})

    def test_discarding_leaves_nothing_to_apply(self):
        applied = Profile(mode="pbo", ppt=70, governor="powersave")
        live = LIVE | {"governor": "performance"}
        self.assertEqual(rows(baseline(applied, live), applied, live=live), [])
        self.assertEqual(rows(baseline(None, live), None, live=live), [])

    def test_no_status(self):
        self.assertEqual(rows(Profile(mode="stock"), None, {}, {}), [])


class FansTest(unittest.TestCase):
    CURVE: ClassVar = {"mode": "curve", "source": "cpu", "curve": [[40, 30], [70, 80]], "hysteresis": 3, "tach": 2}

    def rows(self, new, applied, boot=(True, True)):
        return [(c.label, c.old, c.new) for c in
                fan_changes(new, applied, {"a": "CPU Fan", "b": "Trasero"}, {"cpu": "Procesador", "vrm": "VRM"}, boot=boot)]

    def test_nothing_changed(self):
        self.assertEqual(self.rows({"a": self.CURVE}, {"a": self.CURVE | {"tach": 5}}), [])

    def test_only_the_point_that_moved(self):
        self.assertEqual(self.rows({"a": self.CURVE | {"curve": [[40, 30], [70, 85]]}}, {"a": self.CURVE}),
                         [("CPU Fan · Punto 2 de la curva", "70° 80%", "70° 85%")])

    def test_everything_else(self):
        new = self.CURVE | {"source": "vrm", "hysteresis": 4, "curve": [[40, 30], [60, 50], [70, 80]]}
        self.assertEqual(self.rows({"a": new}, {"a": self.CURVE}),
                         [("CPU Fan · Sensor que sigue", "Procesador", "VRM"),
                          ("CPU Fan · Curva", "40° 30% · 70° 80%", "40° 30% · 60° 50% · 70° 80%"),
                          ("CPU Fan · Histéresis al bajar", "3 °C", "4 °C")])

    def test_mode(self):
        fixed = {"mode": "fixed", "fixed": 50}
        self.assertEqual(self.rows({"b": fixed}, {"a": self.CURVE}, (False, True)),
                         [("CPU Fan · Control", "curva (40° 30% · 70° 80%)", "BIOS"), ("Trasero · Control", "BIOS", "fijo 50 %"),
                          ("Aplicar al iniciar el sistema", "apagado", "activado")])
        self.assertEqual(self.rows({"b": fixed | {"fixed": 55}}, {"b": fixed}),
                         [("Trasero · Control", "fijo 50 %", "fijo 55 %")])


if __name__ == "__main__":
    unittest.main()
