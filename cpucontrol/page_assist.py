"""Página Asistente OC: busca la frecuencia más alta estable con un tope de voltaje."""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from . import cpudb, presets, stability, system
from .common import (clear, field_row, fmt, icon_button, lbl, named, numbered_title, page_box, page_header, panel,
                     result_icon, scrolled, set_button_label, stack_when_narrow)
from .i18n import es, tk, tr, tr_message
from .profile import Profile, profile_label, save_user_profiles

if TYPE_CHECKING:
    from .app import MainWindow


class AssistPage(Gtk.Box):
    DURATIONS = ((tk("1 minuto (rápida)"), 60), (tk("3 minutos"), 180), (tk("10 minutos (recomendada al final)"), 600))

    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.search: stability.Search | None = stability.Search.load()
        self.proc = None
        self.watch = None
        self.t_start = 0.0
        self.max_temp = None
        self.cur_mhz = None
        self.stopping = False
        self.busy = False            # hay un paso en marcha (aplicando, probando o deshaciendo)
        self.on_idle = None          # se llama una vez al quedar libre (cierre de la ventana)
        self._fail_reason: str | None = None
        root = page_box()
        self.append(scrolled(root))
        root.append(self._build_intro())
        cols = self.cols = Gtk.Box(spacing=16)
        cols.append(self._build_bios())
        cols.append(self._build_config())
        root.append(cols)
        root.append(self._build_progress())
        root.append(self._build_result())
        self._render()

    def set_layout(self, layout: str) -> None:
        stack_when_narrow(self.cols, layout)

    def _build_intro(self) -> Gtk.Box:
        intro = panel(None, spacing=8)
        intro.append(page_header(tr("Asistente de OC manual"), tr("Con tope de voltaje: busca la frecuencia más alta "
                                 "estable de tu chip"), "cpuc-assist-symbolic"))
        intro.append(lbl(tr("Basado en la guía de michaelnager (r/ryzen): se fija un voltaje máximo seguro y se sube "
                            "la frecuencia de todos los núcleos de 25 en 25 MHz hasta encontrar la más alta estable. "
                            "El resultado suele dar más rendimiento multinúcleo y menos temperatura que el boost de "
                            "fábrica, a cambio de algo de rendimiento en un solo núcleo."), ["small"], wrap=True))
        intro.append(lbl(tr("Diferencias con la guía: cada paso se prueba con stress-ng verificando los resultados "
                         "(no solo Cinebench), se corta si la temperatura llega al tope, y si el equipo se cuelga "
                         "basta con reiniciar: nada se aplica al arranque y el asistente retoma desde la última "
                         "frecuencia estable."), ["dim", "small"], wrap=True))
        self.req = lbl("", ["unavailable"], wrap=True)
        intro.append(self.req)
        return intro

    def _build_bios(self) -> Gtk.Box:
        bios = panel(None, spacing=6)
        bios.append(numbered_title(1, tr("Antes, en la BIOS")))
        bios.set_size_request(420, -1)
        self.bios_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bios.append(self.bios_box)
        bios.append(lbl(tr("La app no puede cambiar la BIOS; marca cada paso cuando lo hayas hecho."),
                        ["dim", "small"], wrap=True))
        return bios

    def _build_config(self) -> Gtk.Box:
        cfg = panel(None, spacing=10)
        cfg.append(numbered_title(2, tr("Parámetros")))
        cfg.set_hexpand(True)
        self.volt_dd = named(Gtk.DropDown(model=Gtk.StringList()), tr("Voltaje máximo"))
        cfg.append(field_row("cpuc-volt-symbolic", tr("Voltaje máximo"), self.volt_dd))
        self.volt_note = lbl("", ["dim", "small"], wrap=True)
        cfg.append(self.volt_note)
        self.start = named(Gtk.SpinButton.new_with_range(2500, 6000, 25), tr("Frecuencia inicial"))
        cfg.append(field_row("cpuc-speed-symbolic", tr("Frecuencia inicial"), self.start, lbl("MHz", ["dim"])))
        self.dur_dd = named(Gtk.DropDown(model=Gtk.StringList.new([tr(d[0]) for d in self.DURATIONS])),
                            tr("Duración de cada prueba"))
        cfg.append(field_row("cpuc-clock-symbolic", tr("Duración de cada prueba"), self.dur_dd))
        self.temp = named(Gtk.SpinButton.new_with_range(60, 95, 1), tr("Temperatura máxima"))
        cfg.append(field_row("cpuc-temp-symbolic", tr("Cortar si la temperatura llega a"), self.temp,
                             lbl("°C", ["dim"])))
        self.margin = named(Gtk.Switch(active=True, valign=Gtk.Align.CENTER), tr("Margen de seguridad"))
        cfg.append(field_row("cpuc-diag-symbolic", tr("Dejar 25 MHz de margen en el resultado"), self.margin))
        btns = Gtk.Box(spacing=8)
        self.btn_start = icon_button(tr("Empezar"), "cpuc-play-symbolic", ["big-button", "suggested-action"],
                                     hexpand=True)
        self.btn_start.connect("clicked", lambda *_: self._start())
        self.btn_stop = icon_button(tr("Detener"), "cpuc-stop-symbolic", ["big-button"], hexpand=True, sensitive=False)
        self.btn_stop.connect("clicked", lambda *_: self._stop(tr("detenido por ti")))
        self.btn_reset = icon_button(tr("Borrar progreso"), "cpuc-trash-symbolic", ["big-button"])
        self.btn_reset.connect("clicked", lambda *_: self._clear())
        for b in (self.btn_start, self.btn_stop, self.btn_reset):
            btns.append(b)
        cfg.append(btns)
        return cfg

    def _build_progress(self) -> Gtk.Box:
        prog = panel(None, spacing=8)
        prog.append(numbered_title(3, tr("Progreso")))
        self.now = lbl(tr("Sin iniciar."), ["section-title"], wrap=True)
        prog.append(self.now)
        self.bar = Gtk.ProgressBar(css_classes=["bar"])
        prog.append(self.bar)
        self.live = lbl("", ["mono", "small", "dim"])
        prog.append(self.live)
        self.log = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        prog.append(self.log)
        return prog

    def _build_result(self) -> Gtk.Box:
        self.res = panel(tr("Resultado"), spacing=8, icon_name="cpuc-ok-symbolic")
        self.res_text = lbl("", ["small"], wrap=True)
        self.res.append(self.res_text)
        rb = Gtk.Box(spacing=8)
        self.btn_apply = icon_button(tr("Aplicar ahora (hasta reiniciar)"), "cpuc-play-symbolic",
                                     ["big-button", "suggested-action"])
        self.btn_apply.connect("clicked", lambda *_: self._apply_result())
        self.btn_save = icon_button(tr("Guardar como perfil"), "cpuc-save-symbolic", ["big-button"])
        self.btn_save.connect("clicked", lambda *_: self._save_result())
        rb.append(self.btn_apply)
        rb.append(self.btn_save)
        self.res.append(rb)
        self.res.append(lbl(tr("Antes de usarlo a diario, déjalo una hora con una prueba larga (10 min × varias) y "
                            "usa el equipo normal unos días con «Aplicar al iniciar» apagado."),
                            ["dim", "small"], wrap=True))
        self.res.set_visible(False)
        return self.res

    # --- configuración según hardware ---
    def setup(self):
        si = self.win.si
        self._lim = self.win.status.get("limits") or {}
        feats = self._lim.get("features", {})
        gen = si.platform.generation if si.platform else None
        self._setup_volts(gen)
        spec = presets.spec_for(si.model_name, gen, system.chipset(si.board_name))
        if not self.search:
            boost = int(spec.boost_ghz * 1000) if spec.boost_ghz else None
            self.start.set_value(stability.default_start(boost, (si.cpufreq.hw_max_khz or 0) // 1000 or None))
        tj = spec.tjmax or 90
        if self.temp.get_value() in (60, 0):
            self.temp.set_value(tj - 5)
        self.temp.set_range(60, tj)
        clear(self.bios_box)
        msi = "micro-star" in si.board_vendor.lower() or "msi" in si.board_vendor.lower()
        for title, detail in (stability.BIOS_STEPS_MSI if msi else stability.BIOS_STEPS_GENERIC):
            self.bios_box.append(Gtk.CheckButton(label=tr(title)))
            self.bios_box.append(lbl(tr(detail), ["dim", "small"], wrap=True, margin_start=28))
        problems = self._problems(si, feats)
        self.req.set_label(tr("No se puede empezar: ") + "; ".join(problems) + "." if problems else "")
        self.req.set_visible(bool(problems))
        self.btn_start.set_sensitive(not problems and not self.busy)
        self._render()

    def _setup_volts(self, gen: str | None) -> None:
        cap = cpudb.max_manual_voltage(gen)
        volts = [round(cap - 0.10, 2), round(cap - 0.05, 2), cap]
        sel = self.volt_dd.get_selected() if hasattr(self, "_volts") else 2
        self._volts = volts
        self.volt_dd.set_model(Gtk.StringList.new(
            [f"{v:.2f} V" + (tr(" (máximo de la guía)") if v == cap else tr(
                    " (más eficiente)") if v == volts[0] else "")
             for v in volts]))
        self.volt_dd.set_selected(min(sel, 2))
        self.volt_note.set_label(tr("Tope para {gen}: {cap} V. Con menos voltaje la frecuencia final es menor pero "
                                    "el consumo y la temperatura bajan.", gen=gen or tr('este procesador'),
                                    cap=f"{cap:.2f}"))

    def _problems(self, si: system.SystemInfo, feats: dict) -> list[str]:
        problems = []
        if not self.win.service_running:
            problems.append(tr("el servicio cpu-control está detenido"))
        if not feats.get("oc"):
            c = self.win.report.cap(tr("OC manual (frecuencia y voltaje fijos)")) if self.win.report else None
            problems.append(tr("OC manual no disponible ({reason})", reason=c.reason if c else tr('ver Diagnóstico')))
        if not stability.stress_command(1):
            problems.append(tr("falta stress-ng: sudo pacman -S stress-ng"))
        if not ({"zenpower", "k10temp"} & si.hwmon.keys() or feats.get("pm")):
            problems.append(tr("no hay sensor de temperatura para cortar la prueba a tiempo"))
        return problems

    def copy_from(self, other: AssistPage) -> None:
        """Los parámetros elegidos en otra ventana (al cambiar de idioma)."""
        self.volt_dd.set_selected(other.volt_dd.get_selected())
        self.dur_dd.set_selected(other.dur_dd.get_selected())
        self.start.set_value(other.start.get_value())
        self.temp.set_value(other.temp.get_value())
        self.margin.set_active(other.margin.get_active())
        self._render()

    # --- flujo ---
    def _start(self):
        if self.search and not self.search.done:
            self._next()
            return
        lim = self._lim
        hi = (lim.get("oc_mhz") or [2000, 5000])[1]
        v = self._volts[self.volt_dd.get_selected()]
        dur = self.DURATIONS[self.dur_dd.get_selected()][1]
        self.search = stability.Search(volts=v, start_mhz=int(self.start.get_value()), max_mhz=hi,
                                       duration_s=dur, temp_limit=int(self.temp.get_value()))
        self.search.save()
        dlg = Adw.AlertDialog(
            heading=tr("¿Empezar el asistente?"),
            body=tr("Se fijarán {volts} V y {mhz} MHz en todos los núcleos, y se subirá de 25 en 25 MHz probando "
                    "{minutes} min cada paso. El equipo puede colgarse o reiniciarse: es normal al llegar al límite. "
                    "Guarda tu trabajo y cierra programas pesados.", volts=f"{v:.2f}", mhz=self.search.start_mhz,
                    minutes=dur // 60))
        dlg.add_response("cancel", tr("Cancelar"))
        dlg.add_response("go", tr("Empezar"))
        dlg.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
        dlg.connect("response", lambda d, r: self._next() if r == "go" else None)
        dlg.present(self.win)

    def _next(self):
        s = self.search
        mhz = s.next_mhz()
        if mhz is None:
            self._end()
            return
        self.cur_mhz = mhz
        self.stopping = False
        self.busy = True
        s.begin(mhz)
        self.btn_start.set_sensitive(False)
        self.btn_stop.set_sensitive(True)
        self.now.set_label(tr("Aplicando {mhz} MHz a {volts} V…", mhz=mhz, volts=f"{s.volts:.2f}"))
        prof = Profile(name=tk("Asistente"), mode="manual", oc_mhz=mhz, oc_volts=s.volts)
        payload = json.dumps({"profile": prof.to_dict(), "boot": False})
        self.win.run_helper(["apply"], payload, tr("{mhz} MHz aplicado", mhz=mhz), on_done=self._applied, quiet=True)

    def _applied(self, ok, result):
        if not ok:
            msg = result.get("error") or "; ".join(f"{r['item']}: {r['msg']}" for r in result.get("results", [])
                                                   if not r.get("ok"))
            self.search.pending = None
            self.search.finish(es("No se pudo aplicar el OC manual: {msg}", msg=msg))
            if result.get("results") or self.search.steps:
                self._restore()   # pudo quedar a medias, o sigue puesto el paso anterior
            else:
                self._end()
            return
        if self.stopping:
            self._cancel_step()
            return
        GLib.timeout_add(1500, self._run_stress)

    def _cancel_step(self):
        self.search.pending = None   # lo detuvo el usuario: no es un cuelgue
        self.search.save()
        self._restore()

    def _run_stress(self):
        if self.stopping:
            self._cancel_step()
            return False
        s = self.search
        cmd = stability.stress_command(s.duration_s)
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
        launcher.setenv("CPU_CONTROL_TEST_MHZ", str(self.cur_mhz), True)
        try:
            self.proc = launcher.spawnv(cmd)
        except GLib.Error as e:
            self.search.pending = None
            self.search.finish(es("No se pudo ejecutar stress-ng: {message}", message=e.message))
            self._restore()
            return False
        self.t_start = time.monotonic()
        self.max_temp = None
        self.now.set_label(tr("Probando {mhz} MHz a {volts} V…", mhz=self.cur_mhz, volts=f"{s.volts:.2f}"))
        self.watch = GLib.timeout_add(1000, self._tick)
        self.proc.communicate_utf8_async(None, None, self._stress_done)
        return False

    def _tick(self):
        s = self.search
        x = self.win.last_sample
        t = x.temp if x else None
        if t is not None:
            self.max_temp = max(self.max_temp or 0, t)
        el = time.monotonic() - self.t_start
        self.bar.set_fraction(min(1.0, el / s.duration_s))
        self.live.set_label(tr("{el} / {duration_s} s · {t} (máx. {max_temp}) · {freq} · {power}", el=int(el),
                               duration_s=s.duration_s, t=fmt(t, ' °C'), max_temp=fmt(self.max_temp, ' °C'),
                               freq=fmt(x.freq_avg if x else None, ' MHz'),
                               power=fmt(x.power if x else None, ' W', 1)))
        if t is not None and t >= s.temp_limit and self.proc:
            self._fail_reason = es("temperatura {t} °C ≥ {temp_limit} °C", t=f"{t:.0f}", temp_limit=s.temp_limit)
            self.proc.force_exit()
        return True

    def _stress_done(self, proc, res):
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = None
        try:
            _, out, _ = proc.communicate_utf8_finish(res)
        except GLib.Error:
            out = ""
        self.proc = None
        secs = round(time.monotonic() - self.t_start)
        reason, self._fail_reason = self._fail_reason, None
        if self.stopping:
            self._cancel_step()
            return
        ok = reason is None and proc.get_if_exited() and proc.get_exit_status() == 0
        if not ok and reason is None:
            tail = [ln for ln in (out or "").splitlines() if "fail" in ln.lower() or "error" in ln.lower()]
            reason = (tail[-1].strip()[:120] if tail else es("stress-ng terminó con código {code}",
                                                             code=proc.get_exit_status()))
        self.search.record(self.cur_mhz, ok, es("estable") if ok else reason, self.max_temp, secs)
        self._render()
        if ok:
            self._next()
        else:
            self._restore()

    def _stop(self, why):
        self.stopping = True
        self.now.set_label(tr("Deteniendo ({why})…", why=why))
        if self.proc:   # si aún se está aplicando, _applied o _run_stress ven «stopping» y deshacen
            self.proc.force_exit()

    def stop_and_then(self, callback) -> None:
        """Detiene la prueba, vuelve a fábrica y llama a `callback` al terminar."""
        self.on_idle = callback
        self._stop(tr("se cierra la ventana"))

    def _restore(self):
        self.now.set_label(tr("Volviendo a los valores de fábrica…"))
        self.win.run_helper(["reset"], None, tr("Valores de fábrica restaurados"), on_done=lambda ok, r: self._end(),
                            quiet=True)

    def _end(self):
        self.busy = False
        self._idle_buttons()
        self.live.set_label("")
        self._render()
        if self.on_idle:
            callback, self.on_idle = self.on_idle, None
            callback()

    def _idle_buttons(self):
        self.btn_stop.set_sensitive(False)
        self.btn_start.set_sensitive(not self.req.get_visible())
        self.bar.set_fraction(0)

    def _clear(self):
        if self.busy:
            return
        stability.Search.clear()
        self.search = None
        self._render()

    # --- resultado ---
    def _render(self):
        clear(self.log)
        s = self.search
        if not s:
            self.now.set_label(tr("Sin iniciar."))
            self.res.set_visible(False)
            set_button_label(self.btn_start, tr("Empezar"))
            return
        for st in s.steps:
            row = Gtk.Box(spacing=8, css_classes=["log-row"])
            row.append(result_icon(bool(st["ok"])))
            row.append(lbl(f"{st['mhz']} MHz @ {s.volts:.2f} V", ["mono", "small"], width_chars=20))
            extra = tr(" · máx. {max_temp} °C", max_temp=f"{st['max_temp']:.0f}") if st.get("max_temp") else ""
            row.append(lbl(f"{tr_message(st['detail'])}{extra}", ["small", "dim"], wrap=True, hexpand=True))
            self.log.append(row)
        if s.done:
            self.now.set_label(tr_message(s.reason) or tr("Terminado."))
            rec = s.recommended(self.margin.get_active())
            self.res.set_visible(rec is not None)
            if rec:
                self.res_text.set_markup(tr("Frecuencia recomendada: <b>{rec} MHz a {volts} V</b> en todos los "
                                            "núcleos", rec=rec, volts=f"{s.volts:.2f}") + (tr(
                                                    " (con 25 MHz de margen).") if rec != s.last_good else "."))
            set_button_label(self.btn_start, tr("Empezar de nuevo"))
        else:
            if self.proc is None and s.steps:
                self.now.set_label(tr("En pausa. Último estable: {last_good} MHz.", last_good=s.last_good or '—'))
            set_button_label(self.btn_start, tr("Continuar") if s.steps else tr("Empezar"))
            self.res.set_visible(False)

    def _result_profile(self, name: str):
        s = self.search
        rec = s.recommended(self.margin.get_active())
        return Profile(name=name, mode="manual", oc_mhz=rec, oc_volts=s.volts)

    def _apply_result(self):
        p = self._result_profile(tk("OC manual (asistente)"))
        self.win.run_helper(["apply"], json.dumps({"profile": p.to_dict(), "boot": False}),
                            tr("{oc_mhz} MHz a {oc_volts} V aplicado", oc_mhz=p.oc_mhz, oc_volts=f"{p.oc_volts:.2f}"))

    def _save_result(self):
        p = self._result_profile(f"Manual {self.search.recommended(self.margin.get_active())} MHz "
                                 f"{self.search.volts:.2f} V")
        tune = self.win.tune
        idx = next((i for i, q in enumerate(tune.profiles) if q.name == p.name), None)
        if idx is None:
            tune.profiles.append(p)
        else:
            tune.profiles[idx] = p
        save_user_profiles(tune.profiles)
        tune._refresh_profiles()
        self.win.toast(tr("Perfil «{name}» guardado en Ajuste", name=profile_label(p.name)))

    def on_start_restore_banner(self):
        s = self.search
        if s and s.steps and not s.steps[-1]["ok"] and "colgó" in s.steps[-1]["detail"]:
            return (tr("La prueba a {mhz} MHz no terminó (el equipo se colgó o reinició). Último estable: "
                       "{last_good} MHz.", mhz=s.steps[-1]['mhz'], last_good=s.last_good or '—'))
        return None
