"""Idioma de los textos. El código está en español; `i18n/en.json` guarda la traducción.

`tr("Consumo")` devuelve el texto en el idioma elegido; lo que falte sale en español. El helper y el servicio
no eligen idioma: escriben en español con `es` y la interfaz traduce lo que le llega con `tr_message`.
"""
from __future__ import annotations

import json
import locale
import os
import re

LANGUAGES = {"auto": "Automático (el del sistema)", "es": "Español", "en": "English"}
_state: dict = {"language": "es", "catalog": {}, "templates": []}


def load_catalog(language: str) -> dict[str, str]:
    if language == "es":
        return {}
    with open(os.path.join(os.path.dirname(__file__), "i18n", f"{language}.json"), encoding="utf-8") as f:
        return json.load(f)


def resolve(setting: str) -> str:
    """Idioma real: CPU_CONTROL_LANG, luego el ajuste, luego el del sistema (inglés si no es español)."""
    setting = os.environ.get("CPU_CONTROL_LANG", setting)
    if setting in ("es", "en"):
        return setting
    try:
        system = locale.setlocale(locale.LC_MESSAGES, "")
    except locale.Error:
        system = ""
    return "es" if system.lower().startswith("es") else "en"


def setup(setting: str) -> None:
    """Elige el idioma de todo el programa."""
    language = resolve(setting)
    catalog = load_catalog(language)
    _state.update(language=language, catalog=catalog, templates=_templates(catalog))


def tk(text: str) -> str:
    """Marca un texto que se traduce más tarde, al mostrarlo."""
    return text


def es(text: str, **values) -> str:
    """Compone en español un aviso que se guarda o viaja entre procesos; se muestra con `tr_message`."""
    return text.format(**values) if values else text


def tr(text: str, **values) -> str:
    """Traduce `text` y rellena sus huecos: tr("Límite {n} W", n=350)."""
    text = _state["catalog"].get(text, text)
    return text.format(**values) if values else text


def _templates(catalog: dict[str, str]) -> list[tuple[re.Pattern, str]]:
    """Textos con huecos como expresiones para reconocer un aviso ya compuesto; antes los más concretos."""
    found = []
    for text, translation in catalog.items():
        parts = re.split(r"{(\w+)}", text)
        letters = sum(c.isalpha() for c in "".join(parts[::2]))
        if len(parts) > 1 and letters >= 5 and len(set(parts[1::2])) == len(parts[1::2]):
            pattern = "".join(f"(?P<{p}>.+?)" if i % 2 else re.escape(p) for i, p in enumerate(parts))
            found.append((letters, re.compile(pattern, re.DOTALL), translation))
    found.sort(key=lambda t: -t[0])
    return [(pattern, translation) for _, pattern, translation in found]


def tr_message(text: str) -> str:
    """Traduce un aviso ya compuesto, como «el SMU respondió «rechazado (ocupado)»», con sus partes."""
    whole = tr(text)
    if whole != text or not _state["catalog"]:
        return whole
    # varios avisos juntos van separados por «; »: se parten antes que lo demás, salvo que el texto sea uno solo
    joined = "; " in text
    for pattern, translation in _state["templates"]:
        if (not joined or "; " in translation) and (m := pattern.fullmatch(text)):
            return translation.format(**{k: tr_message(v) for k, v in m.groupdict().items()})
    for mark in ("; ", ": "):
        head, found, tail = text.partition(mark)
        if found:
            return f"{tr_message(head)}{mark}{tr_message(tail)}"
    return text
