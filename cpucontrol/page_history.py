"""Página Historial: gráficas en vivo y memoria de las últimas muestras."""
from __future__ import annotations

import time
from collections import deque
from typing import TYPE_CHECKING, ClassVar

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .common import badge, fmt, lbl, page_box, page_header, panel, scrolled
from .i18n import tk, tr
from .widgets import ACCENT, BLUE, ORANGE, PINK, VIOLET, LineChart

if TYPE_CHECKING:
    from .app import MainWindow

SAMPLE_MS = 500
HISTORY_S = 30 * 60


class History:
    def __init__(self):
        self.maxlen = HISTORY_S * 1000 // SAMPLE_MS + 10
        self.s: dict[str, deque] = {}

    def add(self, k, t, v):
        if v is not None:
            self.s.setdefault(k, deque(maxlen=self.maxlen)).append((t, float(v)))

    def get(self, k):
        return list(self.s.get(k, ()))


class HistoryPage(Gtk.Box):
    SERIES: ClassVar = [("temp", tk("Temperatura"), ORANGE, "°C", 100), ("power", tk("Potencia"), PINK, "W", None),
              ("freq", tk("Reloj efectivo promedio"), ACCENT, "MHz", None), ("usage", tk(
                      "Uso total"), ACCENT, "%", 100),
              ("vcore", tk("Voltaje del núcleo"), VIOLET, "V", 1.6), ("curr", tk(
                      "Corriente del núcleo"), BLUE, "A", None)]
    # icono e insignia de cada serie (solo aspecto)
    LOOK: ClassVar = {"temp": ("cpuc-temp-symbolic", "orange"), "power": ("cpuc-power-symbolic", "pink"),
                      "freq": ("cpuc-speed-symbolic", "accent"), "usage": ("cpuc-usage-symbolic", "accent"),
                      "vcore": ("cpuc-volt-symbolic", "violet"), "curr": ("cpuc-current-symbolic", "blue")}

    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.window_s = 300
        root = page_box()
        self.append(scrolled(root))
        bar = Gtk.Box(spacing=10)
        bar.append(page_header(tr("Historial"), tr("Gráficas en vivo del procesador"), "cpuc-history-symbolic"))
        seg = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        first = None
        for text, secs in (("1 min", 60), ("5 min", 300), ("30 min", 1800)):
            b = Gtk.ToggleButton(label=text, group=first, active=secs == 300)
            b.connect("toggled", self._win, secs)
            first = first or b
            seg.append(b)
        bar.append(seg)
        self.rec = Gtk.ToggleButton(valign=Gtk.Align.CENTER)
        self.rec.set_child(Adw.ButtonContent(icon_name="cpuc-record-symbolic", label=tr("Grabar CSV")))
        self.rec.connect("toggled", lambda b: win.toggle_csv(b.get_active()))
        bar.append(self.rec)
        root.append(bar)
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        self.charts = {}
        for i, (k, title, color, unit, fixed) in enumerate(self.SERIES):
            card = panel(None, spacing=6)
            head = Gtk.Box(spacing=10)
            icon_name, kind = self.LOOK[k]
            head.append(badge(icon_name, kind, 14, ["small-badge"]))
            head.append(lbl(tr(title), ["section-title"], hexpand=True, valign=Gtk.Align.CENTER))
            val = lbl("—", ["mono"], valign=Gtk.Align.CENTER)
            head.append(val)
            card.append(head)
            ch = LineChart(color, unit, fixed, height=120)
            card.append(ch)
            grid.attach(card, i % 2, i // 2, 1, 1)
            self.charts[k] = (ch, val, unit)
        root.append(grid)

    def _win(self, b, secs):
        if b.get_active():
            self.window_s = secs
            self.update()

    def update(self, *_):
        h, now = self.win.history, time.monotonic()
        stock = self.win.status.get("stock", {})
        x = self.win.last_sample

        def cur(pair, fallback):
            return pair[1] if pair and pair[1] else fallback
        limits = {"temp": (cur(x and x.thm, stock.get("tctl")), tr("límite")),
                  "power": (cur(x and x.ppt, stock.get("ppt")), "PPT"),
                  "curr": (cur(x and x.tdc, stock.get("tdc")), "TDC")}
        for k, (ch, val, unit) in self.charts.items():
            pts = h.get(k)
            lim, ll = limits.get(k, (None, ""))
            ch.set_data(pts, now, self.window_s, lim, ll)
            d = 3 if k == "vcore" else (1 if k == "power" else 0)
            val.set_label(fmt(pts[-1][1], f" {unit}", d) if pts else tr("sin datos"))
