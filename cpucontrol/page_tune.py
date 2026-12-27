"""Página Ajuste: modos, perfiles, límites PBO, cpufreq, Curve Optimizer y OC manual."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, ClassVar

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from . import cpudb, presets, system
from .common import (badge, clear, field_row, icon, icon_button, icon_pill, lbl, named, page_box, panel, result_icon,
                     scrolled, section_title, set_button_label, stack_when_narrow)
from .paths import BOOT_FILE, SESSION_FILE, P
from .profile import Profile, ValidationError, load_user_profiles, preset, save_user_profiles, validate

if TYPE_CHECKING:
    from .app import MainWindow


class LimitRow(Gtk.Box):
    """Fila con interruptor «personalizar», valor y deslizador."""

    def __init__(self, title, unit, lo, hi, step=1, digits=0):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=8)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Personalizar este valor")
        named(self.switch, f"Personalizar {title}")
        top.append(self.switch)
        top.append(lbl(title, hexpand=True, wrap=True))
        self.stock = lbl("", ["dim", "small", "mono"])
        top.append(self.stock)
        self.adj = Gtk.Adjustment(lower=lo, upper=hi, step_increment=step, page_increment=step * 10)
        self.spin = Gtk.SpinButton(adjustment=self.adj, digits=digits, numeric=True, width_chars=6)
        named(self.spin, title)
        top.append(self.spin)
        top.append(lbl(unit, ["dim"]))
        self.append(top)
        self.scale = Gtk.Scale(adjustment=self.adj, draw_value=False, hexpand=True, digits=digits)
        named(self.scale, title)
        self.append(self.scale)
        self.switch.connect("notify::active", lambda *_: self._sync())
        self._sync()

    def _sync(self):
        on = self.switch.get_active()
        self.spin.set_sensitive(on)
        self.scale.set_sensitive(on)

    def set_range(self, lo, hi, stock=None, unit=""):
        self.adj.set_lower(lo)
        self.adj.set_upper(hi)
        self.scale.clear_marks()
        if stock:
            self.scale.add_mark(stock, Gtk.PositionType.BOTTOM, None)
            self.stock.set_label(f"fábrica {stock:g}{unit}")
        else:
            self.stock.set_label("fábrica desconocida")

    def get(self):
        return self.adj.get_value() if self.switch.get_active() else None

    def put(self, v, fallback=None):
        self.switch.set_active(v is not None)
        if v is not None:
            self.adj.set_value(v)
        elif fallback is not None:
            self.adj.set_value(fallback)


class TuningPage(Gtk.Box):
    MODES = (("eco", "Eco"), ("stock", "Fábrica"), ("pbo", "PBO"), ("manual", "Manual"))
    MODE_ICONS: ClassVar = {"eco": "cpuc-eco-symbolic", "stock": "cpuc-stock-symbolic", "pbo": "cpuc-pbo-symbolic",
                            "manual": "cpuc-manual-symbolic"}
    # icono de cada perfil recomendado (por id de presets)
    PRESET_ICONS: ClassVar = {"silencioso": "cpuc-idle-symbolic", "eco": "cpuc-eco-symbolic",
                              "eficiente": "cpuc-star-symbolic", "fabrica": "cpuc-stock-symbolic",
                              "rendimiento": "cpuc-speed-symbolic", "maximo": "cpuc-pbo-symbolic",
                              "co": "cpuc-curve-symbolic", "guia": "cpuc-assist-symbolic",
                              "ahorro": "cpuc-boot-symbolic"}
    HINTS: ClassVar = {"eco": "Baja PPT/TDC/EDC parecido al modo Eco de AMD: menos calor y consumo.",
             "stock": "Deshace todo lo que cambió esta app y vuelve a los valores de la BIOS.",
             "pbo": "Ajusta límites de potencia y Curve Optimizer; el boost sigue siendo automático.",
             "manual": "Frecuencia y voltaje fijos para todos los núcleos (desactiva el boost)."}

    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.profiles = load_user_profiles()
        self._loading = False
        self.co_rows: list[Gtk.Adjustment] = []
        root = page_box()
        self.append(scrolled(root))
        root.append(self._build_mode_bar())
        root.append(self._build_preset_panel())
        cols = self.cols = Gtk.Box(spacing=16)
        root.append(cols)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        left.set_size_request(420, -1)
        left.append(self._build_limits())
        left.append(self._build_freq())
        cols.append(left)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, hexpand=True)
        right.append(self._build_co())
        right.append(self._build_oc())
        right.append(self._build_actions())
        cols.append(right)

    def set_layout(self, layout: str) -> None:
        stack_when_narrow(self.cols, layout)
        stack_when_narrow(self.mode_bar, layout)

    @staticmethod
    def _segmented(options, on_toggled, **kw) -> tuple[Gtk.Box, dict[str, Gtk.ToggleButton]]:
        """Botones unidos de los que solo uno queda pulsado. options = (clave, texto, icono)."""
        seg = Gtk.Box(css_classes=["linked"], **kw)
        buttons: dict[str, Gtk.ToggleButton] = {}
        first = None
        for key, text, icon_name in options:
            b = Gtk.ToggleButton(group=first, css_classes=["mode-btn"])
            b.set_child(Adw.ButtonContent(icon_name=icon_name, label=text))
            b.connect("toggled", on_toggled, key)
            first = first or b
            buttons[key] = b
            seg.append(b)
        return seg, buttons

    def _build_mode_bar(self) -> Gtk.Box:
        bar = self.mode_bar = Gtk.Box(spacing=10, css_classes=["panel"])
        top = Gtk.Box(spacing=10, hexpand=True)
        bar.append(top)
        top.append(badge("cpuc-tune-symbolic", "accent", 18))
        top.append(lbl("Modo", ["section-title"], valign=Gtk.Align.CENTER))
        seg, self.mode_btns = self._segmented([(k, text, self.MODE_ICONS[k]) for k, text in self.MODES],
                                              self._mode_toggled, valign=Gtk.Align.CENTER)
        top.append(seg)
        self.hint = lbl("", ["dim", "small"], wrap=True, hexpand=True, valign=Gtk.Align.CENTER)
        top.append(self.hint)
        top = Gtk.Box(spacing=10)
        bar.append(top)
        top.append(icon("cpuc-profile-symbolic", 16, ["key-icon"]))
        self.prof_model = Gtk.StringList()
        self.prof_dd = named(Gtk.DropDown(model=self.prof_model, valign=Gtk.Align.CENTER), "Perfil guardado")
        self.prof_dd.connect("notify::selected", self._profile_selected)
        top.append(self.prof_dd)
        save = icon_button("Guardar…", "cpuc-save-symbolic", valign=Gtk.Align.CENTER)
        save.connect("clicked", self._save_as)
        top.append(save)
        dele = named(Gtk.Button(icon_name="cpuc-trash-symbolic", tooltip_text="Eliminar perfil",
                                valign=Gtk.Align.CENTER), "Eliminar perfil")
        dele.connect("clicked", self._delete)
        top.append(dele)
        return bar

    def _build_preset_panel(self) -> Gtk.Box:
        box = panel(None, spacing=10)
        head = Gtk.Box(spacing=8)
        head.append(icon("cpuc-star-symbolic", 16, ["section-icon"]))
        self.pre_title = lbl("", ["section-title"])
        head.append(self.pre_title)
        box.append(head)
        self.pre_sub = lbl("", ["dim", "small"], wrap=True)
        box.append(self.pre_sub)
        self.pre_box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                                   max_children_per_line=4, column_spacing=10, row_spacing=10)
        box.append(self.pre_box)
        box.append(lbl("Cargar un perfil solo llena los controles; revisa y pulsa «Aplicar». Con Curve "
                       "Optimizer, deja «Aplicar al iniciar» apagado hasta comprobar que es estable.",
                       ["dim", "small"], wrap=True))
        return box

    def _build_limits(self) -> Gtk.Box:
        self.lim_panel = panel("Límites PBO", icon_name="cpuc-power-symbolic")
        self.lim_note = lbl("", ["unavailable"], wrap=True)
        self.lim_panel.append(self.lim_note)
        self.r_ppt = LimitRow("PPT — potencia del paquete", "W", 15, 300)
        self.r_tdc = LimitRow("TDC — corriente sostenida", "A", 10, 200)
        self.r_edc = LimitRow("EDC — corriente pico", "A", 10, 300)
        self.r_tctl = LimitRow("Límite de temperatura", "°C", 60, 95)
        self.r_scalar = LimitRow("Escalar PBO", "×", 1, 10)
        self.lim_rows = (self.r_ppt, self.r_tdc, self.r_edc, self.r_tctl, self.r_scalar)
        for r in self.lim_rows:
            self.lim_panel.append(r)
        self.lim_panel.append(lbl("Apagado = no se toca ese valor. Lo que dejes de personalizar vuelve al "
                                  "valor de fábrica al aplicar.", ["dim", "small"], wrap=True))
        return self.lim_panel

    def _build_freq(self) -> Gtk.Box:
        self.freq_panel = panel("Frecuencia (cpufreq / amd-pstate)", icon_name="cpuc-speed-symbolic")
        self.boost = named(Gtk.Switch(valign=Gtk.Align.CENTER), "Precision Boost")
        self.freq_panel.append(field_row("cpuc-pbo-symbolic", "Precision Boost", self.boost))
        self.epp = named(Gtk.DropDown(model=Gtk.StringList()), "Preferencia de energía")
        self.freq_panel.append(field_row("cpuc-eco-symbolic", "Preferencia de energía (EPP)", self.epp))
        self.gov = named(Gtk.DropDown(model=Gtk.StringList()), "Gobernador")
        self.freq_panel.append(field_row("cpuc-tune-symbolic", "Gobernador", self.gov))
        self.fmin = named(Gtk.SpinButton.new_with_range(400, 6000, 25), "Frecuencia mínima")
        self.fmax = named(Gtk.SpinButton.new_with_range(400, 6000, 25), "Frecuencia máxima")
        row = Gtk.Box(spacing=10)
        for w in (icon("cpuc-clock-symbolic", 14, ["key-icon"]), lbl("Mín.", ["dim"]), self.fmin,
                  lbl("Máx.", ["dim"]), self.fmax, lbl("MHz", ["dim"])):
            row.append(w)
        self.freq_panel.append(row)
        self.freq_note = lbl("", ["unavailable"], wrap=True)
        self.freq_panel.append(self.freq_note)
        return self.freq_panel

    def _build_co(self) -> Gtk.Box:
        self.co_panel = panel(None)
        head = Gtk.Box(spacing=10)
        title = section_title("Curve Optimizer", "cpuc-curve-symbolic")
        title.set_hexpand(True)
        head.append(title)
        seg, self.co_btns = self._segmented((("off", "Sin cambios", "cpuc-stock-symbolic"),
                                             ("all", "Todos", "cpuc-cores-symbolic"),
                                             ("per_core", "Por núcleo", "cpuc-chip-symbolic")), self._co_toggled)
        head.append(seg)
        self.co_panel.append(head)
        self.co_panel.append(lbl("Valores negativos bajan el voltaje en toda la curva: menos calor y más boost "
                                 "sostenido. Si te pasas, el equipo se cuelga o se reinicia; baja de 5 en 5 y "
                                 "prueba con carga y en reposo.", ["dim", "small"], wrap=True))
        self.co_note = lbl("", ["unavailable"], wrap=True)
        self.co_panel.append(self.co_note)
        self.co_stack = Gtk.Stack()
        self.co_stack.add_named(lbl("El Curve Optimizer queda como lo dejó la BIOS.", ["dim"]), "off")
        self.co_all_adj = Gtk.Adjustment(lower=-30, upper=30, step_increment=1, page_increment=5)
        every = Gtk.Box(spacing=10, css_classes=["co-row"])
        every.append(icon("cpuc-cores-symbolic", 14, ["key-icon"]))
        every.append(lbl("Todos los núcleos", hexpand=False))
        every.append(named(Gtk.Scale(adjustment=self.co_all_adj, draw_value=False, hexpand=True, digits=0),
                           "Curve Optimizer todos los núcleos"))
        every.append(named(Gtk.SpinButton(adjustment=self.co_all_adj, numeric=True, width_chars=4),
                           "Curve Optimizer todos los núcleos"))
        self.co_stack.add_named(every, "all")
        self.co_cores_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.co_stack.add_named(self.co_cores_box, "per_core")
        self.co_panel.append(self.co_stack)
        return self.co_panel

    def _build_oc(self) -> Gtk.Box:
        self.oc_panel = panel("OC manual", icon_name="cpuc-manual-symbolic")
        self.oc_panel.append(lbl("Fija la misma frecuencia y voltaje para todos los núcleos y desactiva el boost "
                                 "automático. Útil para pruebas; para uso diario suele rendir mejor PBO con "
                                 "Curve Optimizer.", ["dim", "small"], wrap=True))
        self.oc_note = lbl("", ["unavailable"], wrap=True)
        self.oc_panel.append(self.oc_note)
        self.r_ocf = LimitRow("Frecuencia de todos los núcleos", "MHz", 2000, 5000, step=25)
        self.r_ocv = LimitRow("Voltaje del núcleo", "V", 0.8, 1.4, step=0.00625, digits=4)
        for r in (self.r_ocf, self.r_ocv):
            r.switch.set_active(True)
            r.switch.set_visible(False)
            self.oc_panel.append(r)
        warnbox = Gtk.Box(spacing=10, css_classes=["warnbox"])
        warnbox.append(icon("cpuc-warn-symbolic", 16, ["tone-orange"]))
        warnbox.append(lbl("Tope de voltaje: 1.30 V en Zen 2/3 y 1.20 V en Zen 4/5. Con OC manual no hay "
                           "límites PPT/TDC/EDC: en placas B350/A320 vigila los VRM. Usa el Asistente para "
                           "encontrar la frecuencia estable de tu chip.", ["small"], wrap=True, hexpand=True))
        self.oc_panel.append(warnbox)
        return self.oc_panel

    def _build_actions(self) -> Gtk.Box:
        act = panel(None, spacing=10)
        bootrow = Gtk.Box(spacing=10)
        bootrow.append(badge("cpuc-boot-symbolic", "accent", 14, ["small-badge"]))
        bootrow.append(lbl("Aplicar al iniciar el sistema", hexpand=True, valign=Gtk.Align.CENTER))
        self.boot = named(Gtk.Switch(valign=Gtk.Align.CENTER), "Aplicar al iniciar el sistema")
        bootrow.append(self.boot)
        act.append(bootrow)
        act.append(lbl("Apagado: el perfil dura hasta reiniciar. Recomendado mientras pruebas la estabilidad.",
                       ["dim", "small"], wrap=True))
        self.results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        act.append(self.results)
        btns = Gtk.Box(spacing=8)
        rst = icon_button("Restablecer de fábrica", "cpuc-reset-symbolic", ["big-button"], hexpand=True)
        rst.connect("clicked", lambda *_: self._reset())
        self.apply_btn = icon_button("Aplicar", "cpuc-ok-symbolic", ["big-button", "suggested-action"], hexpand=True)
        self.apply_btn.connect("clicked", lambda *_: self._apply())
        btns.append(rst)
        btns.append(self.apply_btn)
        act.append(btns)
        return act

    # --- configuración según hardware ---
    def setup(self):
        si, st = self.win.si, self.win.status
        lim = st.get("limits") or {}
        feats = lim.get("features", {})
        stock = st.get("stock", {})
        self._setup_limits(lim, feats, stock)
        self._setup_cpufreq(si.cpufreq)
        self._setup_co(si, st, lim, feats)
        self._setup_oc(si.cpufreq, lim, feats)
        for k in ("eco", "pbo"):
            self.mode_btns[k].set_sensitive(feats.get("limits", False) or bool(si.cpufreq.epps)
                                            or bool(si.cpufreq.boost_path))
        self._build_presets(si, lim, feats, stock)
        self._refresh_profiles()
        active = st.get("active") or {}
        if not any(b.get_active() for b in self.mode_btns.values()):
            self._load_applied(active)
        self.show_results(active.get("results") or [], active.get("name"))

    def _unavailable(self, name: str) -> str:
        c = self.win.report.cap(name)
        return f"No disponible: {c.reason if c else ''}."

    def _setup_limits(self, lim: dict, feats: dict, stock: dict) -> None:
        on = feats.get("limits", False)
        for r in self.lim_rows:
            r.set_sensitive(on)
        self.r_scalar.set_sensitive(feats.get("scalar", False))
        self.lim_note.set_visible(not on)
        self.lim_note.set_label(self._unavailable("Límites PBO (PPT/TDC/EDC)"))
        if lim:
            self.r_ppt.set_range(*lim["ppt"], stock.get("ppt"), " W")
            self.r_tdc.set_range(*lim["tdc"], stock.get("tdc"), " A")
            self.r_edc.set_range(*lim["edc"], stock.get("edc"), " A")
            self.r_tctl.set_range(*lim["tctl"], stock.get("tctl"), " °C")
            self.r_scalar.set_range(1, 10, 1, "×")

    def _setup_cpufreq(self, f: system.CpuFreq) -> None:
        self.boost.set_sensitive(bool(f.boost_path))
        self.boost.set_active(bool(f.boost))
        for dd, options, current in ((self.epp, f.epps, f.epp), (self.gov, f.governors, f.governor)):
            dd.set_model(Gtk.StringList.new(options or ["—"]))
            dd.set_sensitive(bool(options))
            if current in options:
                dd.set_selected(options.index(current))
        if f.hw_min_khz and f.hw_max_khz:
            for s in (self.fmin, self.fmax):
                s.set_range(f.hw_min_khz // 1000, f.hw_max_khz // 1000)
            self.fmin.set_value((f.min_khz or f.hw_min_khz) // 1000)
            self.fmax.set_value((f.max_khz or f.hw_max_khz) // 1000)
        notes = []
        if not f.epps:
            notes.append("EPP necesita amd-pstate en modo activo")
        if not self.win.service_running:
            notes.append("los cambios necesitan el servicio activo")
        self.freq_note.set_label(" · ".join(notes).capitalize())
        self.freq_note.set_visible(bool(notes))

    def _setup_co(self, si: system.SystemInfo, st: dict, lim: dict, feats: dict) -> None:
        available, per_core = feats.get("co", False), feats.get("co_per_core", False)
        rng = lim.get("co") or [-30, 30]
        self.co_all_adj.set_lower(rng[0])
        self.co_all_adj.set_upper(rng[1])
        self.co_btns["all"].set_sensitive(available)
        self.co_btns["per_core"].set_sensitive(per_core)
        note = ""
        if not available:
            note = self._unavailable("Curve Optimizer")
        elif not per_core:
            note = "Por núcleo no disponible: el mapa de núcleos no se pudo verificar."
        self.co_note.set_label(note)
        self.co_note.set_visible(bool(note))

        clear(self.co_cores_box)
        self.co_rows = []
        bios = st.get("stock", {}).get("co") or []
        current = st.get("co_current") or bios
        best = min((c.rank for c in si.cores if c.rank), default=None)
        two_cols = len(si.cores) > 8
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=12, row_spacing=6,
                           max_children_per_line=2 if two_cols else 1)
        for i, c in enumerate(si.cores):
            adj = Gtk.Adjustment(lower=rng[0], upper=rng[1], step_increment=1, page_increment=5,
                                 value=current[i] if i < len(current) else 0)
            row = self._co_row(i, adj, bool(best and c.rank == best), bios[i] if i < len(bios) else None, two_cols)
            grid.append(row)
            self.co_rows.append(adj)
        self.co_cores_box.append(grid)

    @staticmethod
    def _co_row(i: int, adj: Gtk.Adjustment, best: bool, bios: int | None, narrow: bool) -> Gtk.Box:
        row = Gtk.Box(spacing=10, css_classes=["co-row"])
        row.append(icon("cpuc-star-symbolic" if best else "cpuc-chip-symbolic", 13,
                        ["tone-accent" if best else "key-icon"]))
        row.append(lbl(f"Núcleo {i}", ["mono"], width_chars=9 if narrow else 10))
        scale = named(Gtk.Scale(adjustment=adj, draw_value=False, hexpand=True, digits=0),
                      f"Curve Optimizer núcleo {i}")
        scale.set_size_request(110 if narrow else 160, -1)
        row.append(scale)
        row.append(named(Gtk.SpinButton(adjustment=adj, numeric=True, width_chars=3), f"Curve Optimizer núcleo {i}"))
        if bios is not None:
            note = lbl(f"{bios:+d}" if narrow else f"BIOS {bios:+d}", ["dim", "small", "mono"])
            note.set_tooltip_text(f"Valor de la BIOS: {bios:+d}")
            row.append(note)
        return row

    def _setup_oc(self, f: system.CpuFreq, lim: dict, feats: dict) -> None:
        available = feats.get("oc", False)
        if lim.get("oc_mhz"):
            boost = (f.hw_max_khz or 0) // 1000
            self.r_ocf.set_range(*lim["oc_mhz"], boost or None, " MHz")
            self.r_ocf.stock.set_label(f"boost máx. {boost} MHz")
            self.r_ocv.set_range(*lim["oc_volts"])
            self.r_ocv.stock.set_label(f"máx. permitido {lim['oc_volts'][1]:.2f} V")
        self.oc_note.set_label(self._unavailable("OC manual (frecuencia y voltaje fijos)"))
        self.oc_note.set_visible(not available)
        for r in (self.r_ocf, self.r_ocv):
            r.set_sensitive(available)
        self.mode_btns["manual"].set_sensitive(available)

    def _load_applied(self, active: dict) -> None:
        """Carga en los controles el perfil aplicado (sesión o arranque)."""
        for path in (SESSION_FILE, BOOT_FILE):
            try:
                with open(P(path)) as fh:
                    applied = Profile.from_dict(json.load(fh).get("profile", {}))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            self.boot.set_active(path == BOOT_FILE)
            self.load(applied)
            return
        self.mode_btns.get(active.get("mode") or "pbo", self.mode_btns["pbo"]).set_active(True)

    # --- perfiles recomendados ---
    NEED_TEXT: ClassVar = {"limits": "Necesita ryzen_smu", "co": "Necesita ryzen_smu", "boost": "Sin control de boost"}

    def _build_presets(self, si: system.SystemInfo, lim: dict, feats: dict, stock: dict) -> None:
        """Con el servicio detenido (`feats` vacío) se muestran los de este modelo, como referencia."""
        clear(self.pre_box)
        gen = si.platform.generation if si.platform else None
        spec = presets.spec_for(si.model_name, gen, system.chipset(si.board_name))
        co_range = (lim.get("co") or [0, 0])[1]
        if not co_range:
            co_range = 30 if gen in ("Zen 3", "Zen 3+") else 50 if (gen or "").startswith(("Zen 4", "Zen 5")) else 0
        self._presets = presets.build(spec, stock if feats else {}, feats, si.cores, co_range, si.cpufreq.epps,
                                      oc_cap=cpudb.max_manual_voltage(gen))
        self.pre_title.set_label(f"Perfiles para tu {f'Ryzen {spec.model}' if spec.model else si.model_name}")
        self.pre_sub.set_label(self._preset_summary(spec, stock.get("source") if feats else None))
        for pr in self._presets:
            self.pre_box.append(self._preset_card(pr, feats))

    @staticmethod
    def _preset_summary(spec: presets.Spec, source: str | None) -> str:
        if not (spec.known and spec.stock):
            return " ".join(spec.notes) or "Perfiles calculados a partir de los valores del procesador."
        base = (f"Límites de fábrica leídos del procesador ({source})" if source == "tabla PM" else
                f"Límites oficiales de AMD para {spec.tdp} W")
        return (f"{base}: PPT {spec.stock[0]} W · TDC {spec.stock[1]} A · EDC {spec.stock[2]} A · "
                f"Tjmax {spec.tjmax} °C · boost {spec.boost_ghz} GHz. Tope de los perfiles: "
                f"PPT {spec.cap[0]} W ({spec.cap_reason}). " + " ".join(spec.notes))

    def _preset_card(self, pr: presets.Preset, feats: dict) -> Gtk.Box:
        recommended, low = pr.id == "eficiente", pr.risk == "bajo"
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                       css_classes=["preset"] + (["rec"] if recommended else []))
        top = Gtk.Box(spacing=10)
        top.append(badge(self.PRESET_ICONS.get(pr.id, "cpuc-profile-symbolic"), "accent" if recommended else "", 15,
                         ["small-badge"]))
        top.append(lbl(pr.name, ["preset-name"], hexpand=True, wrap=True, max_width_chars=13, valign=Gtk.Align.CENTER))
        top.append(icon_pill("cpuc-ok-symbolic" if low else "cpuc-warn-symbolic", f"riesgo {pr.risk}",
                             "ok" if low else "warn"))
        card.append(top)
        # max_width_chars baja el ancho natural: así caben 3 o 4 tarjetas por fila
        card.append(lbl(pr.summary, ["mono", "small"], wrap=True, max_width_chars=28))
        card.append(lbl(pr.detail, ["dim", "small"], wrap=True, max_width_chars=30, vexpand=True, yalign=0))
        missing = next((n for n in pr.needs if not feats.get(n)), None)
        btn = icon_button(self.NEED_TEXT.get(missing, "No disponible") if missing else "Cargar",
                          "cpuc-info-symbolic" if missing else "cpuc-play-symbolic")
        btn.set_sensitive(not missing)
        btn.connect("clicked", lambda *_: self._load_preset(pr))
        card.append(btn)
        return card

    def _load_preset(self, pr):
        if pr.values.get("mode") == "stock":
            self.mode_btns["stock"].set_active(True)
            self.win.toast("Perfil «Fábrica» listo: pulsa «Restablecer y aplicar»")
            return
        prof = Profile.from_dict({"name": pr.name, **pr.values})
        if prof.co_mode == "per_core" and len(prof.co_cores) != len(self.co_rows):
            prof.co_mode = "off"
        self.load(prof)
        self.win.toast(f"Perfil «{pr.name}» cargado: revisa los valores y pulsa «Aplicar»")

    # --- modos y perfiles ---
    def _mode(self) -> str:
        return next((k for k, b in self.mode_btns.items() if b.get_active()), "pbo")

    def _mode_toggled(self, btn, key):
        if not btn.get_active():
            return
        self.hint.set_label(self.HINTS[key])
        self.lim_panel.set_visible(key in ("eco", "pbo"))
        self.co_panel.set_visible(key == "pbo")
        self.oc_panel.set_visible(key == "manual")
        self.freq_panel.set_visible(key != "stock")
        if self._loading:
            return
        st = self.win.status
        lim, stock = st.get("limits") or {}, st.get("stock", {})
        feats = lim.get("features", {}) if lim else {}
        wanted = {"eco": ("eco", "silencioso", "ahorro"), "pbo": ("eficiente", "co")}.get(key, ())
        match = next((pr for w in wanted for pr in getattr(self, "_presets", [])
                      if pr.id == w and all(feats.get(n) for n in pr.needs)), None)
        if match:
            p = Profile.from_dict({"name": match.name, **match.values})
            p.mode = key
            if p.co_mode == "per_core" and len(p.co_cores) != len(self.co_rows):
                p.co_mode = "off"
            self.load(p, keep_mode=True)
        elif lim and key != "stock":
            p = preset(key, lim, stock, len(self.win.si.cores))
            current = st.get("co_current") or stock.get("co")
            if p.co_mode == "per_core" and current and len(current) == len(p.co_cores):
                p.co_cores = list(current)   # partir de lo que hay ahora, no de cero
            self.load(p, keep_mode=True)
        set_button_label(self.apply_btn, "Restablecer y aplicar" if key == "stock" else "Aplicar")

    def _co_toggled(self, btn, key):
        if btn.get_active():
            self.co_stack.set_visible_child_name(key)

    def load(self, p: Profile, keep_mode=False):
        self._loading = True
        stock = self.win.status.get("stock", {})
        if not keep_mode:
            self.mode_btns.get(p.mode, self.mode_btns["pbo"]).set_active(True)
        self.r_ppt.put(p.ppt, stock.get("ppt"))
        self.r_tdc.put(p.tdc, stock.get("tdc"))
        self.r_edc.put(p.edc, stock.get("edc"))
        self.r_tctl.put(p.tctl, stock.get("tctl"))
        self.r_scalar.put(p.scalar, 1)
        self.co_btns.get(p.co_mode, self.co_btns["off"]).set_active(True)
        self.co_all_adj.set_value(p.co_all)
        for adj, v in zip(self.co_rows, p.co_cores or [], strict=False):
            adj.set_value(v)
        if p.oc_mhz:
            self.r_ocf.adj.set_value(p.oc_mhz)
        if p.oc_volts:
            self.r_ocv.adj.set_value(p.oc_volts)
        f = self.win.si.cpufreq
        if p.boost is not None:
            self.boost.set_active(p.boost)
        if p.epp and p.epp in f.epps:
            self.epp.set_selected(f.epps.index(p.epp))
        if p.governor and p.governor in f.governors:
            self.gov.set_selected(f.governors.index(p.governor))
        if p.min_mhz:
            self.fmin.set_value(p.min_mhz)
        if p.max_mhz:
            self.fmax.set_value(p.max_mhz)
        self._loading = False

    def current(self, name=None) -> Profile:
        mode = self._mode()
        si = self.win.si
        f = si.cpufreq
        sel = self.prof_dd.get_selected() - 1
        p = Profile(name=name or (self.profiles[sel].name if 0 <= sel < len(self.profiles) else
                                  dict(self.MODES)[mode]), mode=mode)
        feats = (self.win.status.get("limits") or {}).get("features", {})
        if mode in ("eco", "pbo") and feats.get("limits"):
            p.ppt = self.r_ppt.get()
            p.tdc = self.r_tdc.get()
            p.edc = self.r_edc.get()
            t = self.r_tctl.get()
            p.tctl = int(t) if t is not None else None
            s = self.r_scalar.get() if feats.get("scalar") else None
            p.scalar = int(s) if s is not None else None
            p.ppt, p.tdc, p.edc = [round(v) if v is not None else None for v in (p.ppt, p.tdc, p.edc)]
        if mode == "pbo":
            p.co_mode = next((k for k, b in self.co_btns.items() if b.get_active()), "off")
            p.co_all = int(self.co_all_adj.get_value())
            p.co_cores = [int(a.get_value()) for a in self.co_rows]
        if mode == "manual":
            p.oc_mhz = int(self.r_ocf.adj.get_value())
            p.oc_volts = round(self.r_ocv.adj.get_value(), 4)
        if mode != "stock":
            if f.boost_path:
                p.boost = self.boost.get_active()
            if f.epps:
                p.epp = f.epps[self.epp.get_selected()]
            if f.governors:
                p.governor = f.governors[self.gov.get_selected()]
            if f.hw_max_khz:
                p.min_mhz, p.max_mhz = int(self.fmin.get_value()), int(self.fmax.get_value())
                if p.min_mhz == f.hw_min_khz // 1000 and p.max_mhz == f.hw_max_khz // 1000:
                    p.min_mhz = p.max_mhz = None
        return p

    def _refresh_profiles(self, select=None):
        self._loading = True
        self.prof_model.splice(0, self.prof_model.get_n_items(),
                               ["Perfil sin guardar"] + [p.name for p in self.profiles])
        self.prof_dd.set_selected(select + 1 if select is not None else 0)
        self._loading = False

    def _profile_selected(self, dd, _):
        if self._loading:
            return
        i = dd.get_selected() - 1
        if 0 <= i < len(self.profiles):
            self.load(self.profiles[i])

    def _save_as(self, *_):
        dlg = Adw.AlertDialog(heading="Guardar perfil", body="Nombre del perfil:")
        entry = Gtk.Entry(text=self.current().name, activates_default=True)
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("save", "Guardar")
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("save")

        def done(d, resp):
            name = entry.get_text().strip()[:40]
            if resp != "save" or not name:
                return
            prof = self.current(name)
            idx = next((i for i, p in enumerate(self.profiles) if p.name == name), None)
            if idx is None:
                self.profiles.append(prof)
                idx = len(self.profiles) - 1
            else:
                self.profiles[idx] = prof
            save_user_profiles(self.profiles)
            self._refresh_profiles(idx)
            self.win.toast(f"Perfil «{name}» guardado")
        dlg.connect("response", done)
        dlg.present(self.win)

    def _delete(self, *_):
        i = self.prof_dd.get_selected() - 1
        if not (0 <= i < len(self.profiles)):
            self.win.toast("Elige un perfil guardado para eliminarlo")
            return
        name = self.profiles.pop(i).name
        save_user_profiles(self.profiles)
        self._refresh_profiles()
        self.win.toast(f"Perfil «{name}» eliminado")

    # --- aplicar ---
    def _reset(self):
        self.win.run_helper(["reset"], None, "Valores de fábrica restaurados")

    def _apply(self):
        p = self.current()
        if p.mode == "stock":
            self._reset()
            return
        lim = self.win.status.get("limits") or {}
        if not lim:
            self.win.toast("Activa el servicio cpu-control para aplicar cambios (ver Diagnóstico)")
            return
        try:
            validate(p, lim)
        except ValidationError as e:
            self.win.toast(str(e))
            return
        payload = json.dumps({"profile": p.to_dict(), "boot": self.boot.get_active()})

        def go():
            self.win.run_helper(["apply"], payload, f"Perfil «{p.name}» aplicado")
        warnings = self._risks(p)
        if warnings:
            self._confirm(warnings, go)
        else:
            go()

    @staticmethod
    def _risks(p: Profile) -> list[str]:
        out = []
        if p.mode == "manual":
            out.append(f"OC manual a {p.oc_mhz} MHz y {p.oc_volts:.3f} V: el boost automático se desactiva.")
        if (p.co_mode == "per_core" and min(p.co_cores or [0]) < -20) or (p.co_mode == "all" and p.co_all < -20):
            out.append("Un Curve Optimizer por debajo de −20 suele ser inestable.")
        return out

    def _confirm(self, warnings: list[str], go) -> None:
        dlg = Adw.AlertDialog(heading="¿Aplicar estos ajustes?", body="\n".join(warnings) +
                              ("\n\n«Aplicar al iniciar» está activado: si el equipo se cuelga, al reiniciar "
                               "se volverá a aplicar." if self.boot.get_active() else
                               "\n\nSi el equipo se cuelga, reinicia: los cambios no son permanentes."))
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("ok", "Aplicar")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, r: go() if r == "ok" else None)
        dlg.present(self.win)

    def show_results(self, results, name=None):
        clear(self.results)
        if not results:
            return
        self.results.append(lbl(f"Último resultado{f' — {name}' if name else ''}:", ["dim", "small"]))
        for r in results:
            row = Gtk.Box(spacing=8, css_classes=["log-row"])
            row.append(result_icon(bool(r.get("ok"))))
            row.append(lbl(f"{r.get('item')}: {r.get('msg')}", ["small"], wrap=True, hexpand=True,
                           selectable=True))
            self.results.append(row)
