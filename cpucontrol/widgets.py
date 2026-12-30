"""Widgets dibujados con cairo: gráfica en vivo y editor de curva."""
from __future__ import annotations

import math

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, Pango, PangoCairo

from .fans import FLOOR, T_MAX, T_MIN
from .i18n import tr


def rgb(hexstr: str, a: float = 1.0) -> tuple[float, float, float, float]:
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


ACCENT = "#ff7a45"
ORANGE = "#ffb454"
BLUE = "#6aa8ff"
PINK = "#f472b6"
VIOLET = "#a78bfa"
RED = "#f87171"
GRID = rgb("#252b34")
MUTED = rgb("#8b95a3")


def draw_text(cr, x, y, text, size=8.5, color=MUTED, align="left", valign="center", bold=False):
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string(f"JetBrains Mono,DejaVu Sans Mono,monospace {size}")
    if bold:
        fd.set_weight(Pango.Weight.SEMIBOLD)
    layout.set_font_description(fd)
    layout.set_text(text, -1)
    w, h = layout.get_pixel_size()
    if align == "right":
        x -= w
    elif align == "center":
        x -= w / 2
    if valign == "center":
        y -= h / 2
    elif valign == "bottom":
        y -= h
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)


class LineChart(Gtk.DrawingArea):
    """Gráfica de una serie en una ventana de tiempo, con línea de límite opcional."""

    def __init__(self, color: str, unit: str, fixed_max: float | None = None, height: int = 130):
        super().__init__(content_height=height, hexpand=True)
        self.color = rgb(color)
        self.unit = unit
        self.fixed_max = fixed_max
        self.points: list[tuple[float, float]] = []
        self.now = 0.0
        self.window = 300.0
        self.limit: float | None = None
        self.limit_label = ""
        self.set_draw_func(self._draw)

    def set_data(self, points, now: float, window: float, limit: float | None = None,
                 limit_label: str = "") -> None:
        self.points, self.now, self.window = points, now, window
        self.limit, self.limit_label = limit, limit_label
        self.queue_draw()

    @staticmethod
    def _nice_ceil(v: float) -> float:
        if v <= 0:
            return 1
        exp = 10 ** math.floor(math.log10(v))
        for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
            if v <= m * exp:
                return m * exp
        return 10 * exp

    def _draw(self, area, cr, w, h):
        left, right, top, bottom = 44, 8, 8, 8
        pw, ph = w - left - right, h - top - bottom
        values = [v for t, v in self.points if t >= self.now - self.window]
        ymax = self.fixed_max or self._nice_ceil(max([*values, self.limit or 0, 1]) * 1.1)

        cr.set_line_width(1)
        for i in range(5):
            y = top + ph * i / 4
            cr.set_source_rgba(*GRID)
            cr.move_to(left, y + 0.5)
            cr.line_to(w - right, y + 0.5)
            cr.stroke()
            val = ymax * (1 - i / 4)
            draw_text(cr, left - 6, y, f"{val:.2f}" if ymax <= 5 else f"{val:.0f}", align="right")

        def xy(t, v):
            return (left + (t - (self.now - self.window)) / self.window * pw,
                    top + ph * (1 - min(v, ymax) / ymax))

        if self.limit:
            _, ly = xy(self.now, self.limit)
            cr.set_source_rgba(*rgb(RED, 0.75))
            cr.set_dash([6, 5])
            cr.move_to(left, ly)
            cr.line_to(w - right, ly)
            cr.stroke()
            cr.set_dash([])
            if self.limit_label:
                draw_text(cr, w - right - 4, ly - 8, self.limit_label, color=rgb(RED, 0.9), align="right")

        pts = [xy(t, v) for t, v in self.points if t >= self.now - self.window - 2]
        if len(pts) < 2:
            draw_text(cr, left + pw / 2, top + ph / 2, tr("Recolectando datos…"), align="center")
            return
        cr.save()
        cr.rectangle(left, top, pw, ph)
        cr.clip()
        cr.move_to(pts[0][0], top + ph)
        for x, y in pts:
            cr.line_to(x, y)
        cr.line_to(pts[-1][0], top + ph)
        cr.close_path()
        fill = cairo.LinearGradient(0, top, 0, top + ph)
        fill.add_color_stop_rgba(0, *self.color[:3], 0.28)
        fill.add_color_stop_rgba(1, *self.color[:3], 0.0)
        cr.set_source(fill)
        cr.fill()
        cr.set_line_width(2)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.move_to(*pts[0])
        for p in pts[1:]:
            cr.line_to(*p)
        cr.set_source_rgba(*self.color)
        cr.stroke()
        cr.restore()
        # punto en el valor actual, con halo
        x, y = pts[-1]
        cr.arc(x, y, 6, 0, 2 * math.pi)
        cr.set_source_rgba(*self.color[:3], 0.2)
        cr.fill()
        cr.arc(x, y, 3, 0, 2 * math.pi)
        cr.set_source_rgba(*self.color)
        cr.fill()


class FanCurveEditor(Gtk.DrawingArea):
    """Editor de curva: arrastra puntos, doble clic agrega, clic derecho elimina."""

    T_MIN, T_MAX = T_MIN, T_MAX
    MARGIN = (40, 14, 14, 26)  # izquierda, derecha, arriba, abajo

    def __init__(self, on_change=None):
        super().__init__(content_height=240, hexpand=True, vexpand=True, focusable=True)
        self.points: list[list[int]] = []
        self.drag_index: int | None = None
        self.hover_index: int | None = None
        self.current_temp: float | None = None
        self.current_fan: float | None = None
        self.fan_min = FLOOR
        self.on_change = on_change
        self.set_draw_func(self._draw)
        self.set_tooltip_text(tr("Arrastra los puntos · doble clic agrega uno · clic derecho lo quita"))
        self.update_property([Gtk.AccessibleProperty.LABEL], [tr("Editor de curva del ventilador")])

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)

        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._clicked)
        self.add_controller(click)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        self.add_controller(motion)
        self._drag_start = (0.0, 0.0)

    # --- geometría ---
    def _plot(self):
        w, h = self.get_width(), self.get_height()
        left, right, top, bottom = self.MARGIN
        return left, top, w - left - right, h - top - bottom

    def to_xy(self, temp, pct):
        left, top, pw, ph = self._plot()
        return (left + (temp - self.T_MIN) / (self.T_MAX - self.T_MIN) * pw, top + ph * (1 - pct / 100))

    def to_tp(self, x, y):
        left, top, pw, ph = self._plot()
        temp = self.T_MIN + (x - left) / pw * (self.T_MAX - self.T_MIN)
        pct = (1 - (y - top) / ph) * 100
        return temp, pct

    def _clamp(self, pct, before: int, after: int) -> int:
        """La curva nunca baja al subir la temperatura: cada punto queda entre sus vecinos."""
        lo = self.points[before][1] if before >= 0 else self.fan_min
        hi = self.points[after][1] if after < len(self.points) else 100
        return round(max(lo, min(hi, pct)))

    def _changed(self) -> None:
        self.queue_draw()
        if self.on_change:
            self.on_change()

    def _nearest(self, x, y, radius=14):
        best, best_d = None, radius
        for i, (tp, pp) in enumerate(self.points):
            px, py = self.to_xy(tp, pp)
            d = math.hypot(px - x, py - y)
            if d <= best_d:
                best, best_d = i, d
        return best

    def set_points(self, pts) -> None:
        self.points = [[int(t), int(p)] for t, p in pts]
        self.queue_draw()

    def get_points(self) -> list[tuple[int, int]]:
        return [(t, p) for t, p in self.points]

    def set_live(self, temp, fan) -> None:
        self.current_temp, self.current_fan = temp, fan
        self.queue_draw()

    # --- eventos ---
    def _motion(self, ctrl, x, y):
        i = self._nearest(x, y)
        if i != self.hover_index:
            self.hover_index = i
            self.set_cursor(Gdk.Cursor.new_from_name("grab" if i is not None else "crosshair"))
            self.queue_draw()

    def _drag_begin(self, gesture, x, y):
        self.drag_index = self._nearest(x, y)
        self._drag_start = (x, y)
        if self.drag_index is not None:
            self.set_cursor(Gdk.Cursor.new_from_name("grabbing"))

    def _drag_update(self, gesture, dx, dy):
        i = self.drag_index
        if i is None:
            return
        temp, pct = self.to_tp(self._drag_start[0] + dx, self._drag_start[1] + dy)
        lo = self.points[i - 1][0] + 1 if i > 0 else self.T_MIN
        hi = self.points[i + 1][0] - 1 if i < len(self.points) - 1 else self.T_MAX
        self.points[i] = [round(max(lo, min(hi, temp))), self._clamp(pct, i - 1, i + 1)]
        self._changed()

    def _drag_end(self, gesture, dx, dy):
        self.drag_index = None
        self.set_cursor(Gdk.Cursor.new_from_name("grab" if self.hover_index is not None else "crosshair"))

    def _clicked(self, gesture, n_press, x, y):
        button = gesture.get_current_button()
        i = self._nearest(x, y)
        if button == Gdk.BUTTON_SECONDARY and i is not None and len(self.points) > 2:
            del self.points[i]
            self.hover_index = None
            self._changed()
        elif button == Gdk.BUTTON_PRIMARY and n_press == 2 and i is None and len(self.points) < 12:
            temp, pct = self.to_tp(x, y)
            temp = round(max(self.T_MIN, min(self.T_MAX, temp)))
            if any(p[0] == temp for p in self.points):
                return
            at = sum(p[0] < temp for p in self.points)
            self.points.insert(at, [temp, self._clamp(pct, at - 1, at)])
            self._changed()

    # --- dibujo ---
    def _draw(self, area, cr, w, h):
        self._draw_grid(cr, w, h)
        if self.fan_min:
            self._draw_fan_min(cr)
        if self.current_temp is not None:
            self._draw_current_temp(cr)
        if not self.points:
            return
        self._draw_curve(cr)
        if self.current_temp is not None and self.current_fan is not None:
            x, y = self.to_xy(max(self.T_MIN, min(self.T_MAX, self.current_temp)), self.current_fan)
            cr.arc(x, y, 4, 0, 2 * math.pi)
            cr.set_source_rgba(*rgb(ORANGE))
            cr.fill()

    def _draw_grid(self, cr, w, h):
        left, top, pw, ph = self._plot()
        cr.set_source_rgba(*rgb("#12151a"))
        cr.rectangle(0, 0, w, h)
        cr.fill()
        cr.set_line_width(1)
        for temp in range(self.T_MIN, self.T_MAX + 1, 10):
            x, _ = self.to_xy(temp, 0)
            cr.set_source_rgba(*GRID)
            cr.move_to(x + 0.5, top)
            cr.line_to(x + 0.5, top + ph)
            cr.stroke()
            draw_text(cr, x, top + ph + 13, f"{temp}°", align="center")
        for pct in range(0, 101, 20):
            _, y = self.to_xy(self.T_MIN, pct)
            cr.set_source_rgba(*GRID)
            cr.move_to(left, y + 0.5)
            cr.line_to(left + pw, y + 0.5)
            cr.stroke()
            draw_text(cr, left - 6, y, f"{pct}%", align="right")

    def _draw_fan_min(self, cr):
        left, top, pw, ph = self._plot()
        _, y = self.to_xy(self.T_MIN, self.fan_min)
        cr.set_source_rgba(*rgb(VIOLET, 0.08))
        cr.rectangle(left, y, pw, top + ph - y)
        cr.fill()
        draw_text(cr, left + pw - 4, y - 8, tr("mínimo seguro {fan_min}%", fan_min=self.fan_min), align="right",
                  color=rgb(VIOLET, 0.8))

    def _draw_current_temp(self, cr):
        _, top, _, ph = self._plot()
        x, _ = self.to_xy(max(self.T_MIN, min(self.T_MAX, self.current_temp)), 0)
        cr.set_source_rgba(*rgb(ORANGE, 0.9))
        cr.set_dash([3, 3])
        cr.move_to(x, top)
        cr.line_to(x, top + ph)
        cr.stroke()
        cr.set_dash([])
        draw_text(cr, x + 4, top + 8, f"{self.current_temp:.0f} °C", color=rgb(ORANGE))

    def _draw_curve(self, cr):
        accent = rgb(ACCENT)
        cr.set_line_width(2.5)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        x0, y0 = self.to_xy(self.T_MIN, self.points[0][1])
        cr.move_to(x0, y0)
        for tp, pp in self.points:
            cr.line_to(*self.to_xy(tp, pp))
        cr.line_to(*self.to_xy(self.T_MAX, self.points[-1][1]))
        cr.set_source_rgba(*accent)
        cr.stroke()

        for i, (tp, pp) in enumerate(self.points):
            x, y = self.to_xy(tp, pp)
            active = i in (self.drag_index, self.hover_index)
            cr.arc(x, y, 7 if active else 5.5, 0, 2 * math.pi)
            cr.set_source_rgba(*rgb("#0e1014"))
            cr.fill_preserve()
            cr.set_source_rgba(*accent)
            cr.set_line_width(2)
            cr.stroke()
            if active:
                draw_text(cr, x, y - 16, f"{tp}° · {pp}%", color=rgb("#e8ecf1"), align="center", bold=True)
