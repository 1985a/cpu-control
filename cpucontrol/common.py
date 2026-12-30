"""Piezas de presentación que comparten las páginas (no guardan estado del procesador)."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from .i18n import tr

if TYPE_CHECKING:
    from .changes import Change

ICONS = {"ok": "cpuc-ok-symbolic", "warn": "cpuc-warn-symbolic", "error": "cpuc-fail-symbolic",
         "info": "cpuc-info-symbolic"}


def fmt(v, suffix="", digits=0, none="—"):
    if v is None:
        return none
    s = f"{v:.{digits}f}" if isinstance(v, float) or digits else str(v)
    if digits == 0 and abs(float(v)) >= 1000:
        s = f"{round(v):,}".replace(",", " ")
    return s + suffix


def lbl(text="", css=(), xalign=0.0, **kw) -> Gtk.Label:
    return Gtk.Label(label=text, xalign=xalign, css_classes=list(css), **kw)


def clear(box: Gtk.Widget):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def panel(title: str | None = None, spacing=12, icon_name: str | None = None) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, css_classes=["panel"])
    if title:
        b.append(section_title(title, icon_name))
    return b


def icon(name: str, size=16, css=()) -> Gtk.Image:
    im = Gtk.Image.new_from_icon_name(name)
    im.set_pixel_size(size)
    for c in css:
        im.add_css_class(c)
    return im


def section_title(title: str, icon_name: str | None = None) -> Gtk.Widget:
    if not icon_name:
        return lbl(title, ["section-title"])
    row = Gtk.Box(spacing=8)
    row.append(icon(icon_name, 16, ["section-icon"]))
    row.append(lbl(title, ["section-title"]))
    return row


BADGE_KINDS = ("accent", "orange", "blue", "pink", "violet", "ok", "warn", "fail", "error", "idle", "info")


def badge(icon_name: str, kind="", size=18, extra=()) -> Gtk.Box:
    """Icono centrado en un cuadro redondeado con el color de su tipo o estado."""
    b = Gtk.Box(css_classes=["badge"] + ([kind] if kind else []) + list(extra),
                valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
    side = 64 if "big" in extra else (26 if "small-badge" in extra else 36)
    b.img = icon(icon_name, size)
    b.img.set_size_request(side, side)
    b.append(b.img)
    return b


def set_badge(b: Gtk.Box, icon_name: str | None = None, kind: str | None = None) -> None:
    if icon_name:
        b.img.set_from_icon_name(icon_name)
    if kind is not None:
        for k in BADGE_KINDS:
            b.remove_css_class(k)
        if kind:
            b.add_css_class(kind)


def step_badge(n: int) -> Gtk.Box:
    """Número de paso dentro de una insignia (Asistente OC)."""
    b = Gtk.Box(css_classes=["badge", "accent", "small-badge"], valign=Gtk.Align.CENTER)
    t = lbl(str(n), ["step-num"], xalign=0.5)
    t.set_size_request(26, 26)
    b.append(t)
    return b


def numbered_title(n: int, title: str) -> Gtk.Box:
    row = Gtk.Box(spacing=10)
    row.append(step_badge(n))
    row.append(lbl(title, ["section-title"], valign=Gtk.Align.CENTER))
    return row


def page_header(title: str, subtitle: str, icon_name: str) -> Gtk.Box:
    row = Gtk.Box(spacing=14, hexpand=True)
    row.append(badge(icon_name, "accent", 20))
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
    col.append(lbl(title, ["page-title"]))
    col.append(lbl(subtitle, ["page-sub"], wrap=True))
    row.append(col)
    return row


def icon_pill(icon_name: str, text: str, kind="") -> Gtk.Box:
    b = Gtk.Box(spacing=5, css_classes=["pill"] + ([kind] if kind else []), valign=Gtk.Align.CENTER)
    b.append(icon(icon_name, 12))
    b.append(lbl(text))
    return b


def icon_button(text: str, icon_name: str, css=(), **kw) -> Gtk.Button:
    b = Gtk.Button(css_classes=list(css), **kw)
    b.set_child(Adw.ButtonContent(icon_name=icon_name, label=text))
    return b


def set_button_label(b: Gtk.Button, text: str) -> None:
    """Cambia el texto de un botón hecho con icon_button sin perder el icono."""
    b.get_child().set_label(text)


def result_icon(ok: bool) -> Gtk.Image:
    return icon("cpuc-ok-symbolic" if ok else "cpuc-fail-symbolic", 14, ["tone-green" if ok else "tone-red"])


def hb_chip(icon_name: str, text: str, kind="") -> Gtk.Box:
    """Insignia de la barra de título: icono en un punto de color + texto."""
    b = Gtk.Box(spacing=7, css_classes=["hb-chip"] + ([kind] if kind else []), valign=Gtk.Align.CENTER)
    dot = Gtk.Box(css_classes=["hb-dot"], valign=Gtk.Align.CENTER)
    b.img = icon(icon_name, 11)
    b.img.set_size_request(20, 20)
    dot.append(b.img)
    b.append(dot)
    b.txt = lbl(text, ["mono"], ellipsize=Pango.EllipsizeMode.END, max_width_chars=28)
    b.append(b.txt)
    return b


def set_hb_chip(b: Gtk.Box, icon_name: str | None = None, text: str | None = None, kind: str | None = None):
    if icon_name:
        b.img.set_from_icon_name(icon_name)
    if text is not None and b.txt.get_label() != text:
        b.txt.set_label(text)
    if kind is not None:
        classes = ["hb-chip"] + ([kind] if kind else [])
        if b.get_css_classes() != classes:  # se llama cada muestra: no re-estilizar sin cambios
            b.set_css_classes(classes)


def temp_level(temp, limit) -> str:
    """'' normal, 'warn' a 10 °C o menos del límite térmico, 'fail' al alcanzarlo."""
    if temp is None or not limit:
        return ""
    if temp >= limit:
        return "fail"
    return "warn" if temp >= limit - 10 else ""


def scrolled(child) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    sw.set_child(child)
    return sw


def page_box() -> Gtk.Box:
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, css_classes=["page"])


def stack_when_narrow(box: Gtk.Box, layout: str) -> None:
    """Pone en una sola columna las que van lado a lado cuando la ventana es estrecha."""
    box.set_orientation(Gtk.Orientation.VERTICAL if layout == "narrow" else Gtk.Orientation.HORIZONTAL)


def named(widget: Gtk.Widget, name: str) -> Gtk.Widget:
    """Pone el nombre que anuncian los lectores de pantalla."""
    widget.update_property([Gtk.AccessibleProperty.LABEL], [name])
    return widget


def field_row(icon_name: str, text: str, *widgets: Gtk.Widget) -> Gtk.Box:
    """Fila de formulario: icono, texto y los controles a la derecha."""
    row = Gtk.Box(spacing=10)
    row.append(icon(icon_name, 14, ["key-icon"]))
    row.append(lbl(text, hexpand=True))
    for w in widgets:
        row.append(w)
    return row


def _change_row(change: Change) -> Gtk.Box:
    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["change-row"])
    row.append(lbl(change.label, ["dim", "small"], wrap=True))
    values = Gtk.Box(spacing=8)
    values.append(lbl(change.old, ["mono"], wrap=True))
    values.append(lbl("→", ["dim"]))
    values.append(lbl(change.new, ["mono", "change-new"], wrap=True))
    row.append(values)
    if change.note:
        note = Gtk.Box(spacing=6)
        note.append(icon("cpuc-warn-symbolic", 12, ["tone-orange"]))
        note.append(lbl(change.note, ["small", "tone-orange"], wrap=True))
        row.append(note)
    return row


def confirm_changes(win: Gtk.Widget, changes: list[Change], on_apply: Callable[[], None],
                    on_discard: Callable[[], None], warnings: Sequence[str] = ()) -> Adw.AlertDialog:
    """Enseña cómo estaba y cómo quedará cada opción antes de aplicar."""
    intro = [tr("Esto es lo que va a cambiar. Si algo se movió sin querer, cancela y corrígelo, o descarta los "
                "cambios.")] if changes else []
    heading = (tr("¿Aplicar estos {n} cambios?", n=len(changes)) if len(changes) > 1 else
               tr("¿Aplicar este cambio?") if changes else tr("¿Aplicar estos ajustes?"))
    dialog = Adw.AlertDialog(heading=heading, prefer_wide_layout=True, body="\n\n".join([*intro, *warnings]))
    if changes:
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for change in changes:
            rows.append(_change_row(change))
        dialog.set_extra_child(Gtk.ScrolledWindow(child=rows, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                  propagate_natural_height=True, max_content_height=300))
        dialog.set_content_width(560)
    dialog.add_response("cancel", tr("Cancelar"))
    if changes:
        dialog.add_response("discard", tr("Descartar cambios"))
    dialog.add_response("apply", tr("Aplicar"))
    dialog.set_response_appearance("apply", Adw.ResponseAppearance.DESTRUCTIVE if warnings else
                                   Adw.ResponseAppearance.SUGGESTED)
    dialog.set_close_response("cancel")
    actions = {"apply": on_apply, "discard": on_discard}
    dialog.connect("response", lambda _d, answer: answer in actions and actions[answer]())
    dialog.present(win)
    return dialog
