"""Idiomas: todo texto visible tiene traducción, y el ajuste se guarda y se lee sin romper nada."""
import ast
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cpucontrol import cpudb, i18n, presets, profile, stability, system

CATALOG = i18n.load_catalog("en")


def marked() -> set[str]:
    """Lo marcado con tr(), tk() y es()."""
    found = set(i18n.LANGUAGES.values())
    for path in (ROOT / "cpucontrol").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "tk", "es") and node.args
                    and isinstance(node.args[0], ast.Constant)):
                found.add(node.args[0].value)
    return found


class CatalogTest(unittest.TestCase):
    def test_every_text_is_translated(self):
        texts = marked()
        self.assertGreater(len(texts), 500)
        self.assertEqual(sorted(texts - set(CATALOG)), [])
        self.assertEqual(sorted(set(CATALOG) - texts), [])

    def test_no_spanish_text_without_a_mark(self):
        """Un texto con tildes, eñes o comillas españolas fuera de tr/tk/es se vería siempre en español."""
        loose = []
        for path in (ROOT / "cpucontrol").glob("*.py"):
            if path.name in ("i18n.py", "style.py", "cpudb.py"):   # las notas de cpudb no se muestran
                continue
            tree = ast.parse(path.read_text())
            skip = set()
            for node in ast.walk(tree):
                func = getattr(node, "func", None)
                if isinstance(node, ast.Call) and (getattr(func, "id", "") in ("tr", "tk", "es", "log", "print", "compile")
                                                   or getattr(func, "attr", "") in ("log", "compile")):
                    skip |= {id(n) for n in ast.walk(node)}
                elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                    skip.add(id(node.value))   # docstring
                elif isinstance(node, ast.Dict):
                    skip |= {id(k) for k in node.keys}
                elif isinstance(node, ast.Compare):
                    skip |= {id(n) for n in ast.walk(node)}
            loose += [f"{path.name}:{n.lineno} {n.value!r}" for n in ast.walk(tree)
                      if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip
                      and re.search(r"[áéíóúñ«¿]", n.value)]
        # palabras que se buscan en nombres de ventiladores y nombre guardado del perfil de fábrica
        self.assertEqual([t for t in loose if not re.search(r"'(GRÁFICA|Fábrica)'$", t)], [])

    def test_placeholders_match(self):
        def holes(text):
            return sorted(re.findall(r"{(\w+)}", text))
        self.assertEqual([k for k, v in CATALOG.items() if holes(k) != holes(v)], [])


class LanguageTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.setup, "es")
        env = {k: v for k, v in os.environ.items() if k != "CPU_CONTROL_LANG"}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_setting_wins_over_the_system(self):
        with mock.patch.object(i18n.locale, "setlocale", return_value="es_DO.UTF-8"):
            self.assertEqual([i18n.resolve(s) for s in ("auto", "es", "en")], ["es", "es", "en"])
        with mock.patch.object(i18n.locale, "setlocale", return_value="de_DE.UTF-8"):
            self.assertEqual(i18n.resolve("auto"), "en")
        with mock.patch.object(i18n.locale, "setlocale", side_effect=i18n.locale.Error):
            self.assertEqual(i18n.resolve("auto"), "en")

    def test_messages_from_the_service(self):
        i18n.setup("en")
        for text, expected in (
                ("el SMU respondió «rechazado (ocupado)»", "the SMU answered “rejected (busy)”"),
                ("núcleo 0: el SMU respondió «falló»; núcleo 3: el SMU respondió «código 0x12»",
                 "core 0: the SMU answered “failed”; core 3: the SMU answered “code 0x12”"),
                ("Curve Optimizer (todos -15)", "Curve Optimizer (all -15)"),
                ("4150 MHz a 1.300 V", "4150 MHz at 1.300 V"),
                ("gobernador: Permission denied", "governor: Permission denied"),
                ("inválido: Límite de temperatura fuera de rango (60 a 90)",
                 "invalid: Temperature limit out of range (60 to 90)"),
                ("Buscando el ventilador de la salida 2 de 6", "Looking for the fan on output 2 of 6"),
                ("Falló a 4200 MHz (temperatura 86 °C ≥ 85 °C). Último estable: 4175 MHz.",
                 "Failed at 4200 MHz (temperature 86 °C ≥ 85 °C). Last stable: 4175 MHz."),
                ("-15, -10, -20", "-15, -10, -20"), ("texto {raro}", "texto {raro}"), ("", "")):
            self.assertEqual(i18n.tr_message(text), expected)

    def test_messages_stay_the_same_in_spanish(self):
        i18n.setup("es")
        self.assertEqual(i18n.tr_message("gobernador: Permission denied"), "gobernador: Permission denied")

    def test_the_service_always_writes_spanish(self):
        i18n.setup("en")
        search = stability.Search(volts=1.2, start_mhz=4000, max_mhz=4100)
        with mock.patch.object(stability.Search, "save"):
            search.record(4000, False, "estable")
        self.assertTrue(search.reason.startswith("Falló a 4000 MHz"))

    def test_only_own_profile_names_are_translated(self):
        i18n.setup("en")
        names = ("Silencioso", "Fábrica", "Manual 1.30 V (guía r/ryzen)", "Temperatura", "Mi perfil: curva")
        self.assertEqual([profile.profile_label(n) for n in names],
                         ["Quiet", "Factory", "Manual 1.30 V (r/ryzen guide)", "Temperatura", "Mi perfil: curva"])

    def test_recommended_profiles_are_saved_in_spanish_and_shown_translated(self):
        i18n.setup("en")
        cores = [system.Core(i, [i], 0) for i in range(6)]
        feats = {"limits": True, "co": True, "co_per_core": True, "oc": True, "boost": True}
        for model, gen in (("AMD Ryzen 5 5500", "Zen 3"), ("AMD Ryzen 7 7800X3D", "Zen 4"), ("AMD Ryzen 9 9999", "Zen 5")):
            spec = presets.spec_for(model, gen, "X570")
            for p in presets.build(spec, {}, feats, cores, 30, ["power"], cpudb.max_manual_voltage(gen)):
                self.assertIn(p.risk, presets.RISKS)
                self.assertNotRegex(profile.profile_label(p.name) + p.summary + p.detail, r"[áéíóúñ«]|\b(de|con|sin)\b")


class SavedLanguageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "nuevo", "config.json")
        for name, value in (("USER_DIR", os.path.dirname(self.path)), ("USER_CONFIG", self.path)):
            patcher = mock.patch.object(profile, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_round_trip(self):
        self.assertEqual(profile.load_language(), "auto")
        profile.save_language("en")
        self.assertEqual(profile.load_language(), "en")

    def test_damaged_file(self):
        os.makedirs(os.path.dirname(self.path))
        for text in ("", "[]", "{", "null", json.dumps({"language": "../x"}), json.dumps({"language": ["en"]})):
            with open(self.path, "w") as f:
                f.write(text)
            self.assertEqual(profile.load_language(), "auto")


if __name__ == "__main__":
    unittest.main()
