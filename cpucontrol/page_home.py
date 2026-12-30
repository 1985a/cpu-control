"""Página Inicio: resumen del procesador, medidores y tarjeta de cada núcleo."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk, Pango

from . import APP_ID, system
from .common import (badge, clear, fmt, icon, icon_pill, lbl, page_box, panel, scrolled, section_title, set_badge,
                     temp_level)
from .i18n import tr
from .sensors import Sample
from .widgets import ACCENT, rgb

if TYPE_CHECKING:
    from .app import MainWindow


class Tile(Gtk.Box):
    def __init__(self, title: str, color_css: str, icon_name: str | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["tile"], hexpand=True)
        head = Gtk.Box(spacing=8)
        if icon_name:
            head.append(badge(icon_name, color_css or "accent", 13, ["small-badge"]))
        head.append(lbl(title, ["tile-title"], valign=Gtk.Align.CENTER, ellipsize=Pango.EllipsizeMode.END))
        self.append(head)
        self.value = lbl("—", ["tile-value"])
        self.append(self.value)
        self.bar = Gtk.ProgressBar(css_classes=["bar", color_css], margin_top=4)
        self.append(self.bar)
        self.sub = lbl("", ["tile-sub"], ellipsize=Pango.EllipsizeMode.END)
        self.append(self.sub)
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])

    def set(self, value: str, frac: float | None, sub: str = "", missing: str | None = None):
        self.value.set_label(value)
        self.bar.set_fraction(max(0.0, min(1.0, frac)) if frac is not None else 0)
        self.sub.set_label(missing or sub)
        self.sub.set_css_classes(["tile-missing"] if missing else ["tile-sub"])

    def set_level(self, level: str) -> None:
        """Tiñe la tarjeta: '' normal, 'warn' cerca del límite, 'fail' en el límite."""
        for k in ("warn", "fail"):
            if k == level:
                self.add_css_class(k)
            else:
                self.remove_css_class(k)


class ThreadBars(Gtk.DrawingArea):
    def __init__(self, n: int):
        super().__init__(content_height=40, hexpand=True)
        self.values = [0.0] * n
        self.set_draw_func(self._draw)

    def set(self, values):
        self.values = list(values)
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        n = max(1, len(self.values))
        gap = 6
        bw = (w - gap * (n - 1)) / n
        for i, v in enumerate(self.values):
            x = i * (bw + gap)
            cr.set_source_rgba(*rgb("#252b34"))
            self._rounded(cr, x, 0, bw, h)
            cr.fill()
            hh = h * max(0.0, min(100.0, v)) / 100
            if hh < 1:
                continue
            # degradado vertical: color pleno arriba; el hilo principal más intenso
            a = 1.0 if i == 0 else 0.7
            grad = cairo.LinearGradient(0, h - hh, 0, h)
            grad.add_color_stop_rgba(0, *rgb(ACCENT)[:3], a)
            grad.add_color_stop_rgba(1, *rgb(ACCENT)[:3], a * 0.45)
            cr.set_source(grad)
            self._rounded(cr, x, h - hh, bw, hh)
            cr.fill()

    @staticmethod
    def _rounded(cr, x, y, w, h, r=4):
        r = min(r, w / 2, h / 2)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()


class CoreCard(Gtk.Box):
    def __init__(self, core: system.Core, best: bool):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                         css_classes=["core-card"] + (["best"] if best else []))
        self.set_size_request(130, -1)
        top = Gtk.Box(spacing=6)
        top.append(icon("cpuc-chip-symbolic", 13, ["tone-accent" if best else "key-icon"]))
        top.append(lbl(tr("Núcleo {index}", index=core.index), ["core-name"], hexpand=True))
        if core.rank:
            if best:
                star = icon("cpuc-star-symbolic", 14, ["tone-accent"])
                star.set_tooltip_text(tr("Mejor núcleo según CPPC"))
                top.append(star)
            else:
                rk = lbl(f"#{core.rank}", ["dim", "small", "mono"])
                rk.set_tooltip_text(tr("Posición en el ranking de núcleos preferidos (CPPC)"))
                top.append(rk)
        self.append(top)
        self.freq = lbl("—", ["core-freq"])
        self.append(self.freq)
        self.bars = ThreadBars(len(core.threads))
        self.bars.update_property([Gtk.AccessibleProperty.LABEL], [tr("Uso de los hilos del núcleo {index}",
                                                                      index=core.index)])
        self.append(self.bars)
        row = Gtk.Box()
        self.threads = lbl(tr("Hilos ") + ", ".join(map(str, core.threads)), ["dim", "small", "mono"], hexpand=True)
        row.append(self.threads)
        self.power = lbl("", ["dim", "small", "mono"])
        row.append(self.power)
        self.append(row)
        self.extra = lbl("", ["small", "mono"])
        self.append(self.extra)

    def update(self, cs, co: int | None):
        self.freq.set_markup(f"{cs.freq_mhz / 1000:.2f}<span size='small' foreground='#9aa4b2'> GHz</span>"
                             if cs.freq_mhz else "—")
        self.bars.set(cs.usage)
        self.power.set_label(fmt(cs.power_w, " W", 1, ""))
        parts = []
        if cs.temp_c:
            parts.append(f"{cs.temp_c:.0f} °C")
        if cs.volt:
            parts.append(f"{cs.volt:.3f} V")
        if co is not None:
            parts.append(f"CO {co:+d}")
        self.extra.set_label(" · ".join(parts))


class HomePage(Gtk.Box):
    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.layout = "wide"
        self.core_grids: list[tuple[Gtk.FlowBox, int]] = []
        root = page_box()
        self.append(scrolled(root))

        root.append(self._build_hero())
        root.append(self._build_tiles())
        root.append(self._build_cores())
        bottom = Gtk.Box(spacing=16, homogeneous=True)
        self.info = panel(tr("Procesador"), spacing=2, icon_name="cpuc-chip-symbolic")
        self.info_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.info.append(self.info_rows)
        bottom.append(self.info)
        bottom.append(self._build_memory())
        root.append(bottom)
        self.cards: list[CoreCard] = []

    def _build_hero(self) -> Gtk.Box:
        hero = Gtk.Box(spacing=20, css_classes=["hero"])
        logo = Gtk.Overlay()
        glow = self.glow = Gtk.Box(css_classes=["hero-glow"])
        logo.set_child(glow)
        app_icon = self.app_icon = icon(APP_ID)
        app_icon.set_halign(Gtk.Align.CENTER)
        app_icon.set_valign(Gtk.Align.CENTER)
        logo.add_overlay(app_icon)
        hero.append(logo)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        self.kicker = lbl("", ["kicker"])
        self.title = lbl("", ["cpu-title"], ellipsize=Pango.EllipsizeMode.END)
        self.pills = Adw.WrapBox(child_spacing=6, line_spacing=4, margin_top=4)
        col.append(self.kicker)
        col.append(self.title)
        col.append(self.pills)
        hero.append(col)
        return hero

    def _build_tiles(self) -> Gtk.Grid:
        tiles = Gtk.Grid(column_spacing=12, column_homogeneous=True)
        self.t_temp = Tile(tr("Temperatura"), "orange", "cpuc-temp-symbolic")
        self.t_clock = Tile(tr("Reloj efectivo"), "", "cpuc-speed-symbolic")
        self.t_power = Tile(tr("Potencia"), "pink", "cpuc-power-symbolic")
        self.t_curr = Tile(tr("Corriente"), "blue", "cpuc-current-symbolic")
        self.t_volt = Tile(tr("Voltaje del núcleo"), "violet", "cpuc-volt-symbolic")
        for i, t in enumerate((self.t_temp, self.t_clock, self.t_power, self.t_curr, self.t_volt)):
            tiles.attach(t, i, 0, 1, 1)
        return tiles

    def _build_cores(self) -> Gtk.Box:
        cores = panel(None, spacing=10)
        head = Gtk.Box(spacing=10)
        title = section_title(tr("Núcleos"), "cpuc-cores-symbolic")
        title.set_hexpand(True)
        head.append(title)
        self.legend = lbl("", ["dim", "small"])
        head.append(self.legend)
        cores.append(head)
        self.cores_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        cores.append(self.cores_box)
        return cores

    def _build_memory(self) -> Gtk.Box:
        mem = panel(tr("Memoria y fabric"), spacing=2, icon_name="cpuc-memory-symbolic")
        self.mem_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        mem.append(self.mem_rows)
        mem.append(Gtk.Box(vexpand=True))
        lim_box = Gtk.Box(spacing=12, css_classes=["limiter"], margin_top=10)
        self.limiter_badge = badge("cpuc-idle-symbolic", "idle", 16, ["small-badge"])
        lim_box.append(self.limiter_badge)
        self.limiter = lbl("", wrap=True, hexpand=True, valign=Gtk.Align.CENTER)
        lim_box.append(self.limiter)
        self.limiter_box = lim_box
        mem.append(lim_box)
        return mem

    def _set_limiter(self, kind: str, icon_name: str, markup: str) -> None:
        # se llama cada muestra: solo se toca la interfaz si el estado cambió
        if getattr(self, "_limiter_state", None) == (kind, markup):
            return
        self._limiter_state = (kind, markup)
        set_badge(self.limiter_badge, icon_name, kind)
        self.limiter_box.set_css_classes(["limiter", kind])
        self.limiter.set_markup(markup)

    def _hero(self, si: system.SystemInfo) -> None:
        p, f = si.platform, si.cpufreq
        self.kicker.set_label(f"AMD · {p.generation.upper()}" if p else "AMD RYZEN")
        self.title.set_label(si.model_name)
        clear(self.pills)
        pills = [("cpuc-cores-symbolic", tr("{n} núcleos · {threads} hilos", n=len(si.cores), threads=si.threads), "")]
        if p:
            pills += [("cpuc-chip-symbolic", p.codename, ""), ("cpuc-link-symbolic", p.socket, "blue")]
        if f.driver:
            pills.append(("cpuc-speed-symbolic", f.driver + (f" ({f.pstate_status})" if f.pstate_status else ""),
                          "violet"))
        if si.bios_version and si.bios_version != "—":
            pills.append(("cpuc-bios-symbolic", f"BIOS {si.bios_version}", ""))
        for icon_name, text, kind in pills:
            self.pills.append(icon_pill(icon_name, text, kind))

    @staticmethod
    def _rows(box, rows):
        clear(box)
        vals = {}
        for k, v in rows:
            r = Gtk.Box(css_classes=["spec-row"])
            r.append(lbl(k, ["dim"], hexpand=True))
            val = lbl(v, ["mono"], xalign=1, selectable=True, wrap=True, justify=Gtk.Justification.RIGHT)
            r.append(val)
            box.append(r)
            vals[k] = val
        return vals

    def set_layout(self, layout: str) -> None:
        self.layout = layout
        side, image = (84, 64) if layout == "wide" else (60, 46)
        self.glow.set_size_request(side, side)
        self.app_icon.set_pixel_size(image)
        for grid, n in self.core_grids:
            self._set_columns(grid, n)

    def _set_columns(self, grid: Gtk.FlowBox, n: int) -> None:
        """Columnas fijas según el ancho, para que no quede un núcleo suelto en la última fila."""
        if n > 6:
            cols = 4
        elif n > 4 and self.layout in ("small", "narrow"):
            cols = 3
        else:
            cols = n
        grid.set_min_children_per_line(1)
        grid.set_max_children_per_line(cols)
        grid.set_min_children_per_line(cols)

    def setup(self, si: system.SystemInfo):
        self._hero(si)
        clear(self.cores_box)
        self.core_grids = []
        self.cards = [None] * len(si.cores)
        best = min((c.rank for c in si.cores if c.rank), default=None)
        for gi_, grp in enumerate(si.groups):
            if len(si.groups) > 1:
                self.cores_box.append(lbl(f"{si.group_label} {gi_}".upper(), ["group-title"]))
            fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=10,
                             row_spacing=10)
            self._set_columns(fb, len(grp))
            self.core_grids.append((fb, len(grp)))
            for idx in grp:
                c = si.cores[idx]
                card = CoreCard(c, best is not None and c.rank == best)
                fb.append(card)
                self.cards[idx] = card
            self.cores_box.append(fb)
        self.legend.set_label(tr("★ mejor núcleo (CPPC) · #n posición en el ranking") if best else
                              tr("Ranking de núcleos no disponible (activa CPPC en la BIOS)"))
        self._rows(self.info_rows, self._spec_rows(si))

    @staticmethod
    def _spec_rows(si: system.SystemInfo) -> list[tuple[str, str]]:
        p, f = si.platform, si.cpufreq
        return [(tr("Código"), f"{p.codename} · {p.generation}" if p else "—"),
                (tr("Socket · proceso"), f"{p.socket} · {p.process}" if p else "—"),
                (tr("Núcleos / hilos"), f"{len(si.cores)} / {si.threads}"),
                (tr("Caché L1 / L2 / L3"), f"{fmt(si.l1d_kb, ' KB')} · {fmt((si.l2_kb or 0) / 1024, ' MB', 1)} · "
                                       f"{fmt(si.l3_mb, ' MB')}"),
                (tr("Frecuencia mín. / máx."), f"{fmt((f.hw_min_khz or 0) // 1000, ' MHz')} / "
                                           f"{fmt((f.hw_max_khz or 0) // 1000, ' MHz')}" if f.hw_max_khz else "—"),
                (tr("Familia · modelo · stepping"), f"{si.family:#x} · {si.model:#x} · {si.stepping}"),
                (tr("Microcódigo"), si.microcode),
                (tr("Driver de frecuencia"), (f.driver or "—") + (f" ({f.pstate_status})" if f.pstate_status else ""))]

    def update(self, x: Sample):
        self._update_tiles(x, self.win.si, self.win.status.get("stock", {}))
        co = self.win.status.get("co_current") or []
        for i, (card, cs) in enumerate(zip(self.cards, x.cores, strict=False)):
            card.update(cs, co[i] if i < len(co) else None)
        self._update_memory(x)
        self._update_limiter(x)

    def _update_tiles(self, x: Sample, si: system.SystemInfo, stock: dict) -> None:
        tmax = (x.thm[1] if x.thm and x.thm[1] else None) or stock.get("tctl") or 95
        miss_temp = None if x.temp is not None else tr("Falta k10temp o zenpower")
        self.t_temp.set(fmt(x.temp, " °C"), (x.temp or 0) / tmax, tr("Límite {tmax} °C", tmax=f"{tmax:.0f}") +
                        (f" · CCD {', '.join(f'{t:.0f}' for t in x.tccd)}" if x.tccd else ""), miss_temp)
        self.t_temp.set_level(temp_level(x.temp, tmax))
        hwmax = (si.cpufreq.hw_max_khz or 0) / 1000 or None
        self.t_clock.set(f"{x.freq_avg / 1000:.2f} GHz" if x.freq_avg else "—",
                         (x.freq_avg or 0) / hwmax if hwmax else None,
                         tr("Pico {freq_max} GHz · {freq}", freq_max=f"{x.freq_max / 1000:.2f}",
                            freq=x.sources.get('freq')) if x.freq_max else "")
        pw = x.power
        ppt_lim = x.ppt[1] if x.ppt and x.ppt[1] else stock.get("ppt")
        self.t_power.set(fmt(pw, " W", 1), (pw or 0) / ppt_lim if ppt_lim else None,
                         (f"PPT {ppt_lim:.0f} W · " if ppt_lim else "") + (x.sources.get("power") or ""),
                         None if pw is not None else tr("Activa el servicio o instala zenpower3"))
        if x.tdc and x.tdc[0] is not None:
            edc = f" · EDC {x.edc[0]:.0f}/{x.edc[1]:.0f} A" if x.edc and x.edc[0] is not None else ""
            self.t_curr.set(f"{x.tdc[0]:.0f} A", x.tdc[0] / x.tdc[1] if x.tdc[1] else None,
                            f"TDC {x.tdc[1]:.0f} A{edc}")
        else:
            self.t_curr.set(fmt(x.icore, " A", 1), (x.icore or 0) / 100 if x.icore else None,
                            tr("SVI2 núcleo") + (f" · SoC {x.isoc:.1f} A" if x.isoc else ""),
                            None if x.icore is not None else tr("Necesita zenpower3 o ryzen_smu"))
        self.t_volt.set(fmt(x.vcore, " V", 3), (x.vcore or 0) / 1.5 if x.vcore else None,
                        f"SoC {x.vsoc:.3f} V" if x.vsoc else "", None if x.vcore else tr(
                                "Necesita zenpower3 o ryzen_smu"))

    def _update_memory(self, x: Sample) -> None:
        if x.mclk:
            ratio = "1:1" if x.fclk and abs(x.fclk - x.mclk) < 5 else (f"FCLK {x.fclk:.0f} ≠ MCLK" if x.fclk else "—")
            rows = [(tr("Memoria"), f"DDR · {x.mclk * 2:.0f} MT/s"), ("FCLK", fmt(x.fclk, " MHz")),
                    ("UCLK", fmt(x.uclk, " MHz")), ("MCLK", fmt(x.mclk, " MHz")), (tr("Relación"), ratio)]
        else:
            rows = [(tr("Relojes de memoria"), tr("necesitan ryzen_smu y una tabla PM conocida"))]
        self._rows(self.mem_rows, rows)

    def _update_limiter(self, x: Sample) -> None:
        lim_txt = x.limiter()
        if lim_txt:
            self._set_limiter("warn", "cpuc-warn-symbolic",
                              tr("Limitado por: <b>{limit}</b>", limit=GLib.markup_escape_text(tr(lim_txt))))
        elif x.ppt:
            self._set_limiter("ok", "cpuc-ok-symbolic", tr("Limitado por: <b>nada</b> — rinde dentro de sus límites"))
        else:
            self._set_limiter("idle", "cpuc-info-symbolic",
                              f"<span foreground='#9aa4b2'>{tr('Sin datos de límites (necesita tabla PM)')}</span>")
