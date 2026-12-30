"""Interfaz GTK4 + libadwaita (solo Wayland): ventana principal y arranque."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import shutil
import sys
import time

os.environ["GDK_BACKEND"] = "wayland"

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, __version__, diagnostics, system
from .common import fmt, hb_chip, icon, lbl, set_hb_chip, temp_level
from .i18n import LANGUAGES, es, resolve, setup, tk, tr, tr_message
from .page_assist import AssistPage
from .page_diag import DiagPage
from .page_fans import FansPage
from .page_history import SAMPLE_MS, History, HistoryPage
from .page_home import HomePage
from .page_tune import TuningPage
from .paths import STATUS_FILE, P
from .profile import load_language, profile_label, save_language
from .sensors import Sample, Sampler
from .style import CSS, CSS_ACCENT_OLD, CSS_ACCENT_VARS

HELPER = "/usr/lib/cpu-control/cpu-control-helper"
MOCK = bool(os.environ.get("CPU_CONTROL_SYSROOT"))


class MainWindow(Adw.ApplicationWindow):
    PAGES = (("home", tk("Inicio"), "cpuc-home-symbolic"), ("hist", tk("Historial"), "cpuc-history-symbolic"),
             ("tune", tk("Ajuste"), "cpuc-tune-symbolic"), ("fans", tk("Ventiladores"), "cpuc-fan-symbolic"),
             ("assist", tk("Asistente OC"), "cpuc-assist-symbolic"), ("diag", tk("Diagnóstico"), "cpuc-diag-symbolic"))

    def __init__(self, app):
        super().__init__(application=app, title="CPU Control", width_request=880, height_request=480)
        self.set_default_size(*self._initial_size())
        self.add_css_class("cpu")
        self.si = system.detect()
        self.sampler = Sampler(self.si)
        self.history = History()
        self.status: dict = {}
        self.last_sample = None
        self.service_running = False
        self.report = None
        self.csv = None
        self.helpers_running = 0
        self.t0 = time.monotonic()
        self._status_mtime = 0

        self._banner_target = "diag"
        self._crash_shown = False
        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        view.add_top_bar(self._build_headerbar())
        self.banner = Adw.Banner(button_label=tr("Ver diagnóstico"))
        self.banner.connect("button-clicked", lambda *_: self.go(self._banner_target))
        view.add_top_bar(self.banner)
        view.set_content(self._build_body())
        self.statusbar = Gtk.Box(spacing=8, css_classes=["statusbar"])
        self.statusbar.append(icon("cpuc-live-symbolic", 12))
        self.status_text = lbl("", ["mono"])
        self.statusbar.append(self.status_text)
        view.add_bottom_bar(self.statusbar)
        self.toasts.set_child(view)
        self.set_content(self.toasts)
        self._add_breakpoints()

        self.refresh_all(redetect=False)
        self.side.select_row(self.rows["home"])
        self._tick()
        self._timer = GLib.timeout_add(SAMPLE_MS, self._tick)
        self.connect("close-request", self._close)

    @staticmethod
    def _initial_size() -> tuple[int, int]:
        """1280 por 860, o lo que quepa en la pantalla más pequeña (no se sabe en cuál se abrirá)."""
        w, h = 1280, 860
        for monitor in Gdk.Display.get_default().get_monitors():
            area = monitor.get_geometry()
            w, h = min(w, area.width - 40), min(h, area.height - 80)
        return max(w, 880), max(h, 480)

    def _add_breakpoints(self) -> None:
        self._layouts = {}
        # si valen varios, manda el último añadido
        for layout, condition in (("compact", "max-width: 1600px or max-height: 900px"),
                                  ("small", "max-width: 1460px"),
                                  ("narrow", "max-width: 1260px")):
            bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(condition))
            self._layouts[bp] = layout
            self.add_breakpoint(bp)
        self.connect("notify::current-breakpoint", lambda *_: self._set_layout())
        self._set_layout()

    def _set_layout(self) -> None:
        layout = self._layouts.get(self.get_current_breakpoint(), "wide")
        narrow = layout == "narrow"
        for name, on in (("compact", layout != "wide"), ("narrow", narrow)):
            if on:
                self.add_css_class(name)
            else:
                self.remove_css_class(name)
        self.side_col.set_size_request(64 if narrow else 210, -1)
        for w in (self.side_title, self.side_card, *(r.text for r in self.rows.values())):
            w.set_visible(not narrow)
        for row in self.rows.values():
            row.icon.set_hexpand(narrow)  # sin texto, el icono va centrado
        # en la barra de título solo cabe lo que no se ve en otra parte (el modelo está en Inicio)
        self.cpu_lbl.set_visible(not narrow)
        self.rec_chip.txt.set_visible(not narrow)
        for page in (self.home, self.tune, self.fans, self.assist):
            page.set_layout(layout)

    def _build_headerbar(self) -> Adw.HeaderBar:
        hb = Adw.HeaderBar()
        tbox = Gtk.Box(spacing=10)
        tbox.append(icon(APP_ID, 26))
        brand = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        brand.append(lbl("CPU Control", ["brand"]))
        brand.append(lbl(tr("versión {version}", version=__version__), ["brand-sub"]))
        tbox.append(brand)
        hb.set_title_widget(tbox)
        self.cpu_lbl = hb_chip("cpuc-chip-symbolic", self.si.model_name, "plain")
        self.cpu_lbl.set_tooltip_text(tr("Procesador detectado"))
        hb.pack_start(self.cpu_lbl)
        self.svc_pill = hb_chip("cpuc-service-symbolic", "", "warn")
        self.svc_pill.set_tooltip_text(tr("Servicio cpu-control (telemetría del SMU y cambios)"))
        self.prof_pill = hb_chip("cpuc-profile-symbolic", "", "accent")
        self.prof_pill.set_tooltip_text(tr("Perfil aplicado ahora"))
        self.temp_chip = hb_chip("cpuc-temp-symbolic", "—", "ok")
        self.temp_chip.set_tooltip_text(tr("Temperatura del procesador"))
        self.rec_chip = hb_chip("cpuc-record-symbolic", tr("Grabando CSV"), "fail")
        self.rec_chip.set_tooltip_text(tr("Grabando CSV"))
        self.rec_chip.set_visible(False)
        hb.pack_end(self._language_button())
        for chip in (self.svc_pill, self.prof_pill, self.temp_chip, self.rec_chip):
            hb.pack_end(chip)
        return hb

    def _language_button(self) -> Gtk.MenuButton:
        """Botón «ES» o «EN» con los idiomas disponibles."""
        self.language = load_language()
        menu = Gio.Menu()
        for key, name in LANGUAGES.items():
            menu.append(tr(name), f"win.language::{key}")
        action = Gio.SimpleAction.new_stateful("language", GLib.VariantType.new("s"), GLib.Variant("s", self.language))
        # en idle: cambiar de idioma cierra esta ventana, y antes debe cerrarse el menú
        action.connect("activate", lambda _a, value: GLib.idle_add(self.switch_language, value.get_string()))
        self.add_action(action)
        button = Gtk.MenuButton(menu_model=menu, tooltip_text=tr("Idioma"), always_show_arrow=True)
        button.set_child(Adw.ButtonContent(icon_name="cpuc-globe-symbolic", label=resolve(self.language).upper()))
        button.update_property([Gtk.AccessibleProperty.LABEL], [tr("Idioma")])
        return button

    def switch_language(self, setting: str) -> None:
        """Guarda el idioma y vuelve a crear la ventana tal como estaba: página, historial y ajustes sin aplicar."""
        if setting == self.language:
            return
        if self.helpers_running or self.assist.busy:
            self.toast(tr("Espera: todavía se están aplicando los cambios anteriores"))
            return
        try:
            save_language(setting)
        except OSError as e:
            self.toast(tr("No se pudo guardar el idioma: {error}", error=e.strerror))
            return
        setup(setting)
        new = MainWindow(self.get_application())
        new.set_default_size(self.get_width(), self.get_height())
        new.history, new.t0 = self.history, self.t0
        new.tune.copy_from(self.tune)
        new.fans.copy_from(self.fans)
        new.assist.copy_from(self.assist)
        new.csv, self.csv = self.csv, None   # la grabación sigue en el mismo archivo
        new.hist.rec.set_active(new.csv is not None)
        new.go(self.stack.get_visible_child_name())
        if self.is_maximized():
            new.maximize()
        new.present()
        self.close()

    def _build_body(self) -> Gtk.Box:
        body = Gtk.Box()
        # hexpand explícito: si no, hereda el de sus etiquetas y se estira en pantallas anchas
        side_col = self.side_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["sidebar"], hexpand=False)
        self.side_title = lbl(tr("SECCIONES"), ["side-title"])
        side_col.append(self.side_title)
        self.side = Gtk.ListBox(css_classes=["navigation-sidebar"], vexpand=True)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hexpand=True)
        self.home, self.hist, self.tune, self.diag = HomePage(self), HistoryPage(self), TuningPage(self), DiagPage(self)
        self.assist, self.fans = AssistPage(self), FansPage(self)
        self.rows = {}
        pages = (self.home, self.hist, self.tune, self.fans, self.assist, self.diag)
        for (key, text, icon_name), page in zip(self.PAGES, pages, strict=True):
            self.stack.add_named(page, key)
            self.rows[key] = self._side_row(key, tr(text), icon_name)
            self.side.append(self.rows[key])
        self.side.connect("row-selected", lambda _list, r: r and self.stack.set_visible_child_name(r.key))
        side_col.append(self.side)
        self.side_card = self._build_side_card()
        side_col.append(self.side_card)
        body.append(side_col)
        body.append(self.stack)
        return body

    @staticmethod
    def _side_row(key: str, text: str, icon_name: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow(tooltip_text=text)
        box = Gtk.Box(spacing=10)
        row.icon = icon(icon_name, 16)
        box.append(row.icon)
        row.text = lbl(text, hexpand=True)
        box.append(row.text)
        count = lbl("", ["pill", "warn"])
        count.set_visible(False)
        box.append(count)
        row.set_child(box)
        row.key, row.badge = key, count
        return row

    def _build_side_card(self) -> Gtk.Box:
        """Resumen en vivo al pie de la barra lateral, visible en cualquier página."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["side-card"])
        self.side_stats = {}
        for key, name, icon_name, tone in (("temp", tr("Temp."), "cpuc-temp-symbolic", "tone-orange"),
                                           ("freq", tr("Reloj"), "cpuc-speed-symbolic", "tone-accent"),
                                           ("power", tr("Potencia"), "cpuc-power-symbolic", "tone-pink"),
                                           ("usage", tr("Uso"), "cpuc-usage-symbolic", "tone-blue")):
            row = Gtk.Box(spacing=8)
            row.append(icon(icon_name, 12, [tone]))
            row.append(lbl(name, ["side-stat-key"], hexpand=True))
            val = lbl("—", ["side-stat"], xalign=1)
            row.append(val)
            self.side_stats[key] = val
            card.append(row)
        return card

    def _update_chrome(self, x: Sample) -> None:
        """Barra de título y pie lateral: solo presentación de la última muestra."""
        freq = f"{x.freq_avg / 1000:.2f} GHz" if x.freq_avg else "—"
        for key, text in (("temp", fmt(x.temp, " °C")), ("freq", freq), ("power", fmt(x.power, " W", 1)),
                          ("usage", fmt(x.usage_total, " %"))):
            if self.side_stats[key].get_label() != text:
                self.side_stats[key].set_label(text)
        tmax = (x.thm[1] if x.thm and x.thm[1] else None) or self.status.get("stock", {}).get("tctl") or 95
        set_hb_chip(self.temp_chip, text=fmt(x.temp, " °C"), kind=temp_level(x.temp, tmax) or "ok")
        self.rec_chip.set_visible(self.csv is not None)
        if self.csv is not None:
            self.statusbar.add_css_class("recording")
        else:
            self.statusbar.remove_css_class("recording")

    def go(self, key):
        self.side.select_row(self.rows[key])
        if key == "assist" and self._banner_target == "assist":
            self.banner.set_revealed(False)
            self._banner_target = "diag"

    # --- estado ---
    def _read_status(self) -> bool:
        try:
            m = os.path.getmtime(P(STATUS_FILE))
        except OSError:
            m = 0
        if m == self._status_mtime:
            return False
        self._status_mtime = m
        try:
            with open(P(STATUS_FILE)) as f:
                self.status = json.load(f)
        except (OSError, ValueError):
            self.status = {}
        return True

    def refresh_all(self, redetect=False):
        if redetect:
            self.si = system.detect()
            self.sampler = Sampler(self.si)
        self._read_status()
        self.service_running = bool(self.sampler.telemetry())
        self.report = diagnostics.build(self.si, self.status if self.service_running else {}, self.service_running)
        self.home.setup(self.si)
        self.tune.setup()
        self.fans.setup()
        self.assist.setup()
        self.diag.build()
        n = sum(c.level in ("warn", "error") for c in self.report.checks)
        self.rows["diag"].badge.set_label(str(n))
        self.rows["diag"].badge.set_visible(n > 0)
        self._refresh_banner()
        if redetect:
            self.toast(tr("Comprobación actualizada"))

    def _refresh_banner(self) -> None:
        if self._crash_shown:
            return
        crash = self.assist.on_start_restore_banner()
        missing = [c.name for c in self.report.caps if not c.available]
        if crash:
            self._crash_shown = True
            self.banner.set_title(crash)
            self.banner.set_button_label(tr("Ver asistente"))
            self._banner_target = "assist"
            self.banner.set_revealed(True)
        elif self.report.worst == "error" or missing:
            self.banner.set_title(tr("{n} función(es) no disponibles en este equipo: ", n=len(missing))
                                  + ", ".join(m.split(" (")[0] for m in missing[:3])
                                  + ("…" if len(missing) > 3 else ""))
            self.banner.set_revealed(True)
        else:
            self.banner.set_revealed(False)

    def _tick(self):
        x = self.sampler.sample()
        self.last_sample = x
        running = bool(self.sampler.telemetry())
        if self._read_status() or running != self.service_running:
            self.refresh_all()
        h = self.history
        h.add("temp", x.t, x.temp)
        h.add("power", x.t, x.power)
        h.add("freq", x.t, x.freq_avg)
        h.add("usage", x.t, x.usage_total)
        h.add("vcore", x.t, x.vcore)
        h.add("curr", x.t, x.tdc[0] if x.tdc and x.tdc[0] is not None else x.icore)
        page = self.stack.get_visible_child_name()
        if page == "home":
            self.home.update(x)
        elif page == "hist":
            self.hist.update()
        elif page == "fans":
            self.fans.update()
        if self.csv:
            self._csv_row(x)
        act = (self.status.get("active") or {}).get("name") if self.service_running else None
        set_hb_chip(self.prof_pill, text=tr("Perfil: {name}", name=profile_label(act)) if act else tr("Perfil: BIOS"))
        set_hb_chip(self.svc_pill, text=tr("servicio activo") if self.service_running else tr("servicio detenido"),
                    kind="ok" if self.service_running else "warn")
        self._update_chrome(x)
        up = int(time.monotonic() - self.t0)
        sm = self.status.get("smu", {})
        self.status_text.set_label(
            tr("Wayland · kernel {kernel} · {driver} · SMU {version} · BIOS {bios}{csv}   ·   sesión {h}:{m}:{s}",
               kernel=self.si.kernel, driver=self.si.cpufreq.driver or tr("sin cpufreq"),
               version=sm.get('version') or '—', bios=self.si.bios_version,
               csv=tr(" · ● grabando CSV") if self.csv else '', h=f"{up // 3600:02d}", m=f"{up % 3600 // 60:02d}",
               s=f"{up % 60:02d}"))
        return True

    # --- CSV ---
    def toggle_csv(self, on):
        if on and not self.csv:
            folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or GLib.get_home_dir()
            path = os.path.join(folder, f"cpu-control-{dt.datetime.now():%Y%m%d-%H%M%S}.csv")
            try:
                # se queda abierto mientras se graba; se cierra al parar o al salir
                f = open(path, "w", newline="")  # noqa: SIM115
            except OSError as e:
                self.toast(tr("No se pudo crear el CSV: {strerror}", strerror=e.strerror))
                return
            w = csv.writer(f)
            n = len(self.si.cores)
            w.writerow([tr("fecha"), "temp_c", tr("potencia_w"), tr("reloj_prom_mhz"), tr(
                    "uso_pct"), "vcore_v", "ppt_w",
                        "tdc_a", "edc_a"] + [tr("nucleo{i}_mhz", i=i) for i in range(n)])
            self.csv = (f, w)
            self.toast(tr("Grabando en {path}", path=path))
        elif not on and self.csv:
            f, self.csv = self.csv[0], None
            try:
                f.close()
                self.toast(tr("CSV guardado: {name}", name=f.name))
            except OSError as e:
                self.toast(tr("El CSV puede estar incompleto: {strerror}", strerror=e.strerror))

    def _csv_row(self, x: Sample):
        def v(p):
            return p[0] if p else ""
        row = [dt.datetime.now().isoformat(timespec="milliseconds"), x.temp, x.power, x.freq_avg,
               x.usage_total, x.vcore, v(x.ppt), v(x.tdc), v(x.edc)]
        try:
            self.csv[1].writerow(row + [round(c.freq_mhz) if c.freq_mhz else "" for c in x.cores])
        except OSError:   # p. ej. disco lleno: se deja de grabar, pero el monitor sigue
            self.toggle_csv(False)
            self.hist.rec.set_active(False)

    # --- helper ---
    def run_helper(self, args, stdin_text, ok_msg, on_done=None, quiet=False):
        """Ejecuta el helper con pkexec. on_done(ok: bool, result: dict) se llama al terminar."""
        self.helpers_running += 1

        def finish(ok: bool, result: dict) -> None:
            self.helpers_running -= 1
            if on_done:
                on_done(ok, result)

        if MOCK:
            if not quiet:
                self.toast(tr("(simulado) {ok_msg}", ok_msg=ok_msg))
            GLib.timeout_add(300, lambda: (finish(True, {"ok": True, "results": []}), False)[1])
            return
        if not shutil.which("pkexec"):
            self.toast(tr("Falta pkexec (paquete polkit)"))
            finish(False, {"error": es("falta pkexec")})
            return
        if not os.path.exists(HELPER):
            self.toast(tr("El helper no está instalado; instala el paquete cpu-control"))
            finish(False, {"error": es("helper no instalado")})
            return
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
        if stdin_text is not None:
            flags |= Gio.SubprocessFlags.STDIN_PIPE
        try:
            proc = Gio.Subprocess.new(["pkexec", HELPER, *args], flags)
        except GLib.Error as e:
            self.toast(tr("No se pudo ejecutar pkexec: {message}", message=e.message))
            finish(False, {"error": e.message})
            return
        if not quiet:
            self.toast(tr("Aplicando…"))
        proc.communicate_utf8_async(stdin_text, None,
                                    lambda p, res: finish(*self._helper_result(p, res, ok_msg, quiet)))

    def _helper_result(self, proc, res, ok_msg: str, quiet: bool) -> tuple[bool, dict]:
        try:
            _, out, err = proc.communicate_utf8_finish(res)
        except GLib.Error as e:
            self.toast(tr("Error: {message}", message=e.message))
            return False, {"error": e.message}
        if proc.get_exit_status() in (126, 127):
            self.toast(tr("Autenticación cancelada"))
            return False, {"error": es("autenticación cancelada")}
        try:
            result = json.loads((out or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            result = {"ok": False, "error": (err or es("sin respuesta")).strip()}
        GLib.timeout_add(800, lambda: (self.refresh_all(), False)[1])
        if not result.get("ok"):
            self.toast(tr("No se aplicó: {error}", error=tr_message(str(result.get("error")))))
            return False, result
        results = result.get("results") or []
        bad = [r for r in results if not r.get("ok")]
        if not quiet:
            self.toast(ok_msg if not bad else tr("{ok_msg} con {n} aviso(s): revisa el resultado", ok_msg=ok_msg,
                                                 n=len(bad)))
        if "results" in result:   # los ventiladores no son un perfil del procesador
            self.tune.show_results(results)
        return not bad, result

    def copy(self, text):
        self.get_clipboard().set_content(Gdk.ContentProvider.new_for_bytes(
            "text/plain;charset=utf-8", GLib.Bytes.new(text.encode())))
        self.toast(tr("Copiado"))

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def _close(self, *_):
        if self.assist.busy and self.assist.on_idle is None:
            # Sin ventana nadie corta la prueba por temperatura: parar, deshacer y cerrar después.
            # Si se insiste en cerrar mientras tanto, se cierra ya.
            self.assist.stop_and_then(self.close)
            self.toast(tr("Deteniendo el asistente: la ventana se cerrará al terminar"))
            return True
        if self.assist.proc:
            self.assist.proc.force_exit()
        GLib.source_remove(self._timer)
        self.toggle_csv(False)
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        prov = Gtk.CssProvider()
        prov.load_from_string(CSS + (CSS_ACCENT_VARS if Gtk.get_minor_version() >= 16 else CSS_ACCENT_OLD))
        disp = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(disp, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # data/ tiene el logo y data/icons los iconos simbólicos propios (cpuc-*), en el
        # repositorio y en /usr/lib/cpu-control una vez instalado
        here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        theme = Gtk.IconTheme.get_for_display(disp)
        for d in (here, os.path.join(here, "icons")):
            if os.path.isdir(d):
                theme.add_search_path(d)

    def do_activate(self):
        win = self.props.active_window
        if not win:
            si = system.detect()
            if not si.is_zen:
                win = Adw.ApplicationWindow(application=self, title="CPU Control", default_width=640,
                                            default_height=400)
                tv = Adw.ToolbarView()
                tv.add_top_bar(Adw.HeaderBar())
                model = GLib.markup_escape_text(si.model_name)   # la descripción interpreta marcado
                tv.set_content(Adw.StatusPage(icon_name="cpuc-fail-symbolic", title=tr("Procesador no compatible"),
                                              description=tr("{model}\n\nCPU Control funciona con procesadores AMD "
                                                             "Ryzen (Zen o posterior).", model=model)))
                win.set_content(tv)
            else:
                win = MainWindow(self)
        win.present()


def main(argv=None) -> int:
    setup(load_language())
    if not os.environ.get("WAYLAND_DISPLAY"):
        print(tr("CPU Control requiere una sesión Wayland (WAYLAND_DISPLAY no está definido)."), file=sys.stderr)
        return 1
    return App().run(argv or sys.argv)
