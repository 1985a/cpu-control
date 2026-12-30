"""Página Diagnóstico: qué funciona, qué falta instalar y funciones experimentales."""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from .common import ICONS, badge, clear, icon, icon_button, lbl, named, page_box, panel, scrolled
from .diagnostics import Check, Report
from .i18n import tr

if TYPE_CHECKING:
    from .app import MainWindow


class DiagPage(Gtk.Box):
    GROUP_ICONS: ClassVar = {"Procesador": "cpuc-cores-symbolic", "SMU": "cpuc-chip-symbolic",
                             "Sensores": "cpuc-temp-symbolic", "Frecuencia": "cpuc-speed-symbolic",
                             "Placa y BIOS": "cpuc-bios-symbolic", "Servicio": "cpuc-service-symbolic",
                             "Asistente OC": "cpuc-assist-symbolic", "Software": "cpuc-terminal-symbolic"}

    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.root = page_box()
        self.append(scrolled(self.root))

    def build(self):
        clear(self.root)
        rep = self.win.report
        self.root.append(self._header(rep))
        self.root.append(self._capabilities(rep))
        icons = {tr(group): icon_name for group, icon_name in self.GROUP_ICONS.items()}
        groups: dict[str, list] = {}
        for c in rep.checks:
            groups.setdefault(c.group, []).append(c)
        for name, checks in groups.items():
            p = panel(name, spacing=0, icon_name=icons.get(name, "cpuc-info-symbolic"))
            for c in checks:
                p.append(self._check_row(c))
            self.root.append(p)
        self.root.append(self._experimental())

    def _header(self, rep: Report) -> Gtk.Box:
        head = Gtk.Box(spacing=14, css_classes=["hero"])
        worst = rep.worst
        level = "ok" if worst == "ok" else worst
        head.append(badge(ICONS[level], level, 26, ["big"]))
        n_warn = sum(c.level in ("warn", "error") for c in rep.checks)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        col.append(lbl(tr("DIAGNÓSTICO"), ["kicker"]))
        col.append(lbl(tr("Todo listo") if not n_warn else tr("1 aviso por revisar") if n_warn == 1 else
                       tr("{n} avisos por revisar", n=n_warn),
                       ["page-title"]))
        col.append(lbl(tr("Revisa qué falta instalar y qué permite tu placa. Las funciones que no estén disponibles "
                       "aparecen desactivadas en Ajuste."), ["dim", "small"], wrap=True))
        head.append(col)
        if not self.win.service_running:
            start = icon_button(tr("Activar servicio"), "cpuc-service-symbolic", ["big-button", "suggested-action"],
                                valign=Gtk.Align.CENTER)
            start.connect("clicked", lambda *_: self.win.run_helper(["start"], None, tr("Servicio activado")))
            head.append(start)
        again = icon_button(tr("Volver a comprobar"), "cpuc-refresh-symbolic", ["big-button"], valign=Gtk.Align.CENTER)
        again.connect("clicked", lambda *_: self.win.refresh_all(redetect=True))
        head.append(again)
        return head

    @staticmethod
    def _capabilities(rep: Report) -> Gtk.Box:
        caps = panel(tr("Qué funciona en tu equipo"), spacing=6, icon_name="cpuc-diag-symbolic")
        grid = Gtk.Grid(column_spacing=24, row_spacing=6, column_homogeneous=True)
        for i, c in enumerate(rep.caps):
            row = Gtk.Box(spacing=10, css_classes=["check-row"])
            lv = "ok" if c.available and not c.partial else ("warn" if c.available else "error")
            row.append(badge(ICONS[lv], lv, 13, ["small-badge"]))
            row.append(lbl(c.name, hexpand=True, valign=Gtk.Align.CENTER, wrap=True))
            row.append(lbl(c.reason, ["dim", "small"], xalign=1, wrap=True, max_width_chars=34))
            grid.attach(row, i % 2, i // 2, 1, 1)
        caps.append(grid)
        return caps

    def _check_row(self, c: Check) -> Gtk.Box:
        row = Gtk.Box(spacing=12, css_classes=["check-row"])
        ic = badge(ICONS[c.level], c.level, 13, ["small-badge"])
        ic.set_valign(Gtk.Align.START)
        row.append(ic)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        col.append(lbl(c.title, wrap=True, selectable=True))
        col.append(lbl(c.detail, ["dim", "small"], wrap=True, selectable=True))
        if c.fix:
            fx = Gtk.Box(spacing=8, css_classes=["fix-box"])
            fx.append(icon("cpuc-terminal-symbolic", 14))
            fx.append(lbl(c.fix, ["fix"], hexpand=True, selectable=True, wrap=True))
            cp = named(Gtk.Button(icon_name="cpuc-copy-symbolic", tooltip_text=tr("Copiar"), valign=Gtk.Align.CENTER,
                                  css_classes=["flat"]), tr("Copiar comando"))
            cp.connect("clicked", lambda *_: self.win.copy(c.fix))
            fx.append(cp)
            col.append(fx)
        row.append(col)
        return row

    def _experimental(self) -> Gtk.Box:
        exp = panel(tr("Funciones experimentales"), spacing=8, icon_name="cpuc-flask-symbolic")
        r = Gtk.Box(spacing=10)
        r.append(lbl(tr("Usar comandos del SMU sin validación pública para este procesador (Zen/Zen+, Raven, "
                     "Picasso, Rembrandt, OC en Zen 4/5)."), ["small"], wrap=True, hexpand=True))
        sw = named(Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(self.win.status.get("experimental"))),
                   tr("Funciones experimentales"))
        sw.set_sensitive(self.win.service_running)
        sw.connect("state-set", self._exp)
        r.append(sw)
        exp.append(r)
        return exp

    def _exp(self, sw, state):
        self.win.run_helper(["experimental", "on" if state else "off"], None,
                            tr("Funciones experimentales activadas") if state else
                            tr("Funciones experimentales desactivadas"))
        return False
