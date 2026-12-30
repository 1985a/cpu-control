"""Página Ventiladores: quién controla cada ventilador de la placa y con qué curva."""
from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from . import changes, fan_names, fans
from .common import (badge, clear, confirm_changes, field_row, fmt, icon_button, lbl, named, page_box, page_header,
                     panel, scrolled, set_badge, stack_when_narrow)
from .i18n import tk, tr, tr_message
from .paths import load_json, save_json
from .profile import USER_DIR, ValidationError
from .widgets import FanCurveEditor

if TYPE_CHECKING:
    from .app import MainWindow

DETECT_FILE = os.path.join(USER_DIR, "fan-detect.json")   # lo averiguado por la detección automática
NAMES_FILE = os.path.join(USER_DIR, "fan-names.json")
MODES = (("bios", "BIOS", "cpuc-bios-symbolic"), ("curve", tk("Curva"), "cpuc-curve-symbolic"),
         ("fixed", tk("Fijo"), "cpuc-manual-symbolic"))
OWNER_ICONS = {"Procesador": "cpuc-chip-symbolic", "Placa": "cpuc-bios-symbolic", "Disco NVMe": "cpuc-memory-symbolic",
               "Fuente": "cpuc-power-symbolic"}
MODE_TEXT = {"bios": "BIOS", "curve": tk("curva"), "fixed": tk("fijo")}


class FanRow(Gtk.ListBoxRow):
    def __init__(self, ch: fans.Channel, spinning: bool):
        super().__init__()
        self.channel = ch
        row = Gtk.Box(spacing=10)
        self.badge = badge("cpuc-fan-symbolic", "accent" if spinning else "", 16)
        row.append(self.badge)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.name = lbl("", ["core-name"], ellipsize=Pango.EllipsizeMode.END)
        self.sub = lbl("", ["dim", "small"], ellipsize=Pango.EllipsizeMode.END)
        col.append(self.name)
        col.append(self.sub)
        row.append(col)
        self.rpm = lbl("—", ["mono"], xalign=1)
        row.append(self.rpm)
        self.set_child(row)

    def show(self, who: fan_names.Identity) -> None:
        self.who = who
        self.name.set_label(who.name)
        set_badge(self.badge, OWNER_ICONS.get(who.owner, "cpuc-fan-symbolic"))


class FansPage(Gtk.Box):
    def __init__(self, win: MainWindow):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.channels: dict[str, fans.Channel] = {}
        self.sources: dict[str, fans.Source] = {}
        self.drafts: dict[str, dict] = {}    # lo que se ve en pantalla, aplicado o no
        self.applied: dict[str, dict] = {}
        self.rows: dict[str, FanRow] = {}
        names = load_json(NAMES_FILE, {})
        self.names = {k: v for k, v in names.items() if isinstance(v, str)} if isinstance(names, dict) else {}
        self.detected = self._load_detected()
        self.labels = fan_names.sensors_labels()
        self.selected: str | None = None
        self._loading = False
        self._signature = None
        root = page_box()
        self.append(scrolled(root))
        root.append(page_header(tr("Ventiladores"), tr("Las curvas siguen activas aunque cierres esta ventana"),
                                "cpuc-fan-symbolic"))
        self.empty = Adw.StatusPage(icon_name="cpuc-fan-symbolic", title=tr(
                "No se encontraron ventiladores controlables"),
                                    description=tr("Falta el módulo del sensor de tu placa. En Diagnóstico está cómo "
                                                "averiguar cuál es."), vexpand=True)
        root.append(self.empty)
        self.cols = Gtk.Box(spacing=16)
        self.cols.append(self._build_list())
        self.cols.append(self._build_editor())
        root.append(self.cols)

    def set_layout(self, layout: str) -> None:
        stack_when_narrow(self.cols, layout)

    # --- construcción ---
    def _build_list(self) -> Gtk.Box:
        left = panel(tr("Ventiladores"), icon_name="cpuc-fan-symbolic")
        left.set_size_request(330, -1)
        self.list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.list.connect("row-selected", lambda _l, r: r and self._select(r.channel.id))
        left.append(self.list)
        left.append(self._build_detect())
        restart = icon_button(tr("Reiniciar curvas con las de la BIOS"), "cpuc-curve-symbolic")
        restart.set_tooltip_text(tr("Pone en todos los ventiladores la curva y el sensor que tiene la BIOS, para "
                                 "editarlos desde ahí. No se aplica hasta que pulses «Aplicar»."))
        restart.connect("clicked", lambda *_: self._restart_curves())
        left.append(restart)
        left.append(Gtk.Box(vexpand=True))
        self.boot = Gtk.Switch(valign=Gtk.Align.CENTER)
        left.append(field_row("cpuc-boot-symbolic", tr("Aplicar al iniciar el sistema"),
                              named(self.boot, tr("Aplicar las curvas al iniciar el sistema"))))
        self.status = lbl("", ["dim", "small"], wrap=True)
        left.append(self.status)
        buttons = Gtk.Box(spacing=8)
        reset = icon_button(tr("Todo a la BIOS"), "cpuc-reset-symbolic", ["big-button"], hexpand=True)
        reset.connect("clicked", lambda *_: self._reset())
        self.apply_btn = icon_button(tr("Aplicar"), "cpuc-ok-symbolic", ["big-button", "suggested-action"],
                                     hexpand=True)
        self.apply_btn.connect("clicked", lambda *_: self._apply())
        buttons.append(reset)
        buttons.append(self.apply_btn)
        left.append(buttons)
        return left

    def _build_detect(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.detect_btn = icon_button(tr("Detectar a qué pertenecen"), "cpuc-flask-symbolic")
        self.detect_btn.connect("clicked", lambda *_: self._ask_detect())
        box.append(self.detect_btn)
        self.detect_run = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
        self.detect_text = lbl("", ["dim", "small"], wrap=True)
        self.detect_run.append(self.detect_text)
        self.detect_bar = Gtk.ProgressBar(css_classes=["bar"])
        self.detect_run.append(self.detect_bar)
        stop = icon_button(tr("Detener"), "cpuc-stop-symbolic")
        stop.connect("clicked", lambda *_: self.win.run_helper(["fans-test", "stop"], None, tr("Detección detenida")))
        self.detect_run.append(stop)
        box.append(self.detect_run)
        return box

    def _build_editor(self) -> Gtk.Box:
        right = panel(None)
        right.set_hexpand(True)
        head = Gtk.Box(spacing=10)
        self.name = Gtk.Entry(hexpand=True, max_length=30, valign=Gtk.Align.CENTER,
                              tooltip_text=tr("Ponle nombre, p. ej. «Disipador» o «Frontal»"))
        self.name.connect("changed", self._renamed)
        head.append(named(self.name, tr("Nombre del ventilador")))
        seg = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        self.mode_btns: dict[str, Gtk.ToggleButton] = {}
        for key, text, icon_name in MODES:
            b = Gtk.ToggleButton(group=self.mode_btns.get("bios"))
            b.set_child(Adw.ButtonContent(icon_name=icon_name, label=tr(text)))
            b.connect("toggled", self._mode_changed, key)
            self.mode_btns[key] = b
            seg.append(b)
        head.append(seg)
        right.append(head)
        self.owner = lbl("", ["dim", "small"], wrap=True)
        right.append(self.owner)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        for key, page in (("bios", self._build_bios()), ("curve", self._build_curve()), ("fixed", self._build_fixed())):
            self.stack.add_named(page, key)
        right.append(self.stack)
        self.live = lbl("", ["dim", "small", "mono"], wrap=True)
        right.append(self.live)
        return right

    @staticmethod
    def _build_bios() -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER)
        box.append(badge("cpuc-bios-symbolic", "violet", 30, ["big"]))
        box.append(lbl(tr("La placa controla este ventilador con la curva de la BIOS."), ["dim"], xalign=0.5,
                       wrap=True))
        return box

    def _build_curve(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.source = Gtk.DropDown(model=Gtk.StringList())
        self.source.connect("notify::selected", self._edited)
        box.append(field_row("cpuc-temp-symbolic", tr("Sensor que sigue"), named(self.source, tr(
                "Sensor de temperatura"))))
        self.curve = FanCurveEditor(self._edited)
        box.append(self.curve)
        self.hyst = Gtk.SpinButton.new_with_range(0, 15, 1)
        self.hyst.connect("value-changed", self._edited)
        box.append(field_row("cpuc-idle-symbolic", tr("Histéresis al bajar"), named(self.hyst, tr(
                "Histéresis en grados")),
                             lbl("°C", ["dim"])))
        presets = Gtk.Box(spacing=8)
        self.bios_preset = Gtk.Button(label=tr("La de la BIOS"))
        self.bios_preset.set_tooltip_text(tr("Vuelve a la curva y al sensor que tiene la BIOS para este ventilador"))
        self.bios_preset.connect("clicked", lambda *_: self._bios_values(self.selected))
        presets.append(self.bios_preset)
        for text, points in fans.PRESETS:
            b = Gtk.Button(label=tr(text))
            b.connect("clicked", lambda _b, pts=points: self._preset(pts))
            presets.append(b)
        noctua = Gtk.Button(label="Noctua", tooltip_text=tr("Curva de ejemplo de Noctua para sus ventiladores PWM; "
                                                            "en el del procesador, un 10 % más rápida"))
        noctua.connect("clicked", lambda *_: self._noctua())
        presets.append(noctua)
        box.append(presets)
        box.append(lbl(tr("Arrastra los puntos · doble clic agrega uno · clic derecho lo quita"), ["dim", "small"],
                       wrap=True))
        return box

    def _build_fixed(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        adj = Gtk.Adjustment(lower=fans.FLOOR, upper=100, step_increment=1, page_increment=10)
        adj.connect("value-changed", self._edited)
        self.fixed = adj
        spin = Gtk.SpinButton(adjustment=adj, numeric=True)
        box.append(field_row("cpuc-manual-symbolic", tr("Velocidad fija"), named(spin, tr("Velocidad fija")),
                             lbl("%", ["dim"])))
        box.append(named(Gtk.Scale(adjustment=adj, draw_value=False, hexpand=True), tr("Velocidad fija")))
        box.append(lbl(tr("Si el procesador se acerca a su límite, sube al 100 % aunque la velocidad sea fija."),
                       ["dim", "small"], wrap=True))
        return box

    # --- datos ---
    def setup(self) -> None:
        """Lee el equipo y lo aplicado. Los cambios sin aplicar se conservan salvo que lo aplicado cambie."""
        self.channels, sources = fans.channels(), fans.sources()
        self.empty.set_visible(not self.channels)
        self.cols.set_visible(bool(self.channels))
        data, boot = fans.load_config()
        signature = (tuple(self.channels), tuple(sources), data.get("saved"), boot)
        if not self.channels or signature == self._signature:
            return
        self._signature = signature
        try:
            self.applied = fans.validate(data.get("fans", {}))
        except ValidationError:
            self.applied = {}
        used = {c.get("source") for c in self.applied.values()}
        # las placas publican entradas sin conectar: solo se ofrecen las que miden algo
        self.sources = {sid: src for sid, src in sources.items() if sid in used or src.read() is not None}
        self.boot.set_active(boot or not self.applied)
        self.drafts = {fid: self._draft(ch) for fid, ch in self.channels.items()}
        self._loading = True
        names = [fan_names.source_name(s, self.labels) for s in self.sources.values()]
        self.source.get_model().splice(0, self.source.get_model().get_n_items(), names)
        self._loading = False
        self._build_rows()

    def _draft(self, ch: fans.Channel) -> dict:
        d = {"mode": "bios", "source": fans.bios_source(ch, self.sources), "hysteresis": 3,
             "curve": fans.bios_curve(ch) or fans.DEFAULT_CURVE, "fixed": max(fans.FLOOR, ch.percent or 50)}
        return d | self.applied.get(ch.id, {})

    def _build_rows(self) -> None:
        keep = self.selected
        clear(self.list)
        # primero los que giran: las demás salidas suelen estar vacías
        order = sorted(self.channels.values(), key=lambda c: (not self._rpm(c), c.chip, c.index))
        self.rows = {c.id: FanRow(c, bool(self._rpm(c))) for c in order}
        for row in self.rows.values():
            row.show(self._who(row.channel))
            self.list.append(row)
        self.list.select_row(self.rows.get(keep) or next(iter(self.rows.values())))
        self.update()

    def _who(self, ch: fans.Channel) -> fan_names.Identity:
        return fan_names.identify(ch, self.labels, self.names.get(ch.id), self.detected["fans"].get(ch.id))

    def _rpm(self, ch: fans.Channel) -> int | None:
        return ch.rpm_of(self._tach(ch.id))

    def _tach(self, fid: str) -> int | None:
        return (self.detected["fans"].get(fid) or {}).get("tach")

    def _show_owner(self, who: fan_names.Identity) -> None:
        self.owner.set_label(tr("Pertenece a: {owner} ({why})", owner=tr(who.owner), why=who.why) if who.owner else
                             who.why[0].upper() + who.why[1:] + ".")

    def _select(self, fid: str) -> None:
        self.selected = fid
        d, ch = self.drafts[fid], self.channels[fid]
        self._loading = True
        self.name.set_text(self.rows[fid].who.name)
        self._show_owner(self.rows[fid].who)
        self.mode_btns[d["mode"]].set_active(True)
        self.stack.set_visible_child_name(d["mode"])
        ids = list(self.sources)
        self.source.set_selected(ids.index(d["source"]) if d["source"] in ids else Gtk.INVALID_LIST_POSITION)
        self.curve.set_points(d["curve"])
        self.hyst.set_value(d["hysteresis"])
        self.fixed.set_value(d["fixed"])
        self.bios_preset.set_sensitive(fans.bios_curve(ch) is not None)
        self._loading = False
        self.update()

    # --- edición ---
    def _mode_changed(self, btn: Gtk.ToggleButton, key: str) -> None:
        if not btn.get_active() or self._loading:
            return
        self.drafts[self.selected]["mode"] = key
        self.stack.set_visible_child_name(key)
        self.update()

    def _edited(self, *_) -> None:
        if self._loading or not self.selected:
            return
        d, i, ids = self.drafts[self.selected], self.source.get_selected(), list(self.sources)
        if i < len(ids):
            d["source"] = ids[i]
        d["curve"], d["hysteresis"] = self.curve.get_points(), self.hyst.get_value_as_int()
        d["fixed"] = round(self.fixed.get_value())
        self._show_pending()

    def _preset(self, points) -> None:
        if points:
            self.curve.set_points(points)
            self._edited()

    def _bios_values(self, fid: str) -> bool:
        """Curva, sensor e histéresis como de fábrica; el modo (BIOS, curva o fijo) no cambia."""
        ch = self.channels[fid]
        points = fans.bios_curve(ch)
        if points:
            self.drafts[fid] |= {"curve": points, "source": fans.bios_source(ch, self.sources), "hysteresis": 3}
            if fid == self.selected:
                self._select(fid)
        return bool(points)

    def _restart_curves(self) -> None:
        done = [self._bios_values(fid) for fid in self.channels]
        if not any(done):
            self.win.toast(tr("Tu placa no deja leer las curvas de la BIOS"))
            return
        pending = self._config() != self.applied
        self.win.toast(tr("Curvas reiniciadas con las de la BIOS") + (tr(": pulsa «Aplicar»") if pending else ""))

    def _noctua(self) -> None:
        cpu = fans.cpu_source(self.sources)
        if cpu:   # la curva está pensada para la temperatura del procesador
            self.drafts[self.selected]["source"] = cpu.id
        self.drafts[self.selected]["curve"] = fans.noctua_curve(self.rows[self.selected].who.owner == "Procesador")
        self._select(self.selected)

    def _renamed(self, entry: Gtk.Entry) -> None:
        if self._loading or not self.selected:
            return
        ch, text = self.channels[self.selected], entry.get_text().strip()
        if text and text != fan_names.identify(ch, self.labels, None, self.detected["fans"].get(ch.id)).name:
            self.names[ch.id] = text
        else:
            self.names.pop(ch.id, None)
        who = self._who(ch)
        self.rows[ch.id].show(who)
        self._show_owner(who)
        try:
            save_json(NAMES_FILE, self.names)
        except OSError as e:
            self.win.toast(tr("No se pudo guardar el nombre: {strerror}", strerror=e.strerror))

    # --- aplicar ---
    def _config(self) -> dict[str, dict]:
        keys = {"curve": ("mode", "source", "curve", "hysteresis"), "fixed": ("mode", "fixed")}
        config = {fid: {k: d[k] for k in keys[d["mode"]]} for fid, d in self.drafts.items() if d["mode"] != "bios"}
        for fid, c in config.items():
            if self._tach(fid):
                c["tach"] = self._tach(fid)   # el servicio vigila con él si el ventilador se para
        return json.loads(json.dumps(config))   # los puntos, como listas, igual que en el archivo

    def _show_pending(self) -> None:
        pending = self._config() != self.applied
        text = (tr("Hay cambios sin aplicar.") if pending else
                tr("{n} ventilador(es) con ajustes tuyos.", n=len(self.applied)) if self.applied else
                tr("Todos los ventiladores están con la BIOS."))
        if self.status.get_label() != text:
            self.status.set_label(text)

    def _apply(self) -> None:
        try:
            config = fans.validate(self._config(), self.channels, self.sources)
        except ValidationError as e:
            self.win.toast(str(e))
            return
        payload = json.dumps({"fans": config, "boot": self.boot.get_active()})

        def go():
            self.win.run_helper(["fans"], payload, tr("Ventiladores aplicados"))
        found = changes.fan_changes(
            config, self.applied, {fid: row.who.name for fid, row in self.rows.items()},
            {sid: fan_names.source_name(src, self.labels) for sid, src in self.sources.items()},
            boot=(fans.load_config()[1], self.boot.get_active()))
        if found:
            confirm_changes(self.win, found, go, self._discard)
        else:
            go()

    def _discard(self) -> None:
        self._signature = None   # vuelve a leer lo aplicado y olvida lo demás
        self.setup()
        self.win.toast(tr("Cambios descartados"))

    def copy_from(self, other: FansPage) -> None:
        """Lo que se veía en otra ventana (al cambiar de idioma), aplicado o no."""
        if not self.rows or self.channels.keys() != other.channels.keys():
            return
        self.drafts = other.drafts
        self.boot.set_active(other.boot.get_active())
        self.list.select_row(self.rows.get(other.selected))
        self._select(self.selected)

    def _reset(self) -> None:
        self.win.run_helper(["fans-reset"], None, tr("Los ventiladores vuelven a la BIOS"), self._after_reset)

    def _after_reset(self, ok: bool, _result: dict) -> None:
        if ok:
            self._signature = None   # descarta también lo que estaba sin aplicar
            self.setup()

    # --- detección automática ---
    @staticmethod
    def _load_detected() -> dict:
        data = load_json(DETECT_FILE, {})
        found = data.get("fans") if isinstance(data, dict) else None
        clean = {}
        for fid, r in (found if isinstance(found, dict) else {}).items():
            if isinstance(r, dict) and isinstance(r.get("delta"), (int, float, type(None))):
                tach = r.get("tach")
                clean[fid] = {"tach": tach if isinstance(tach, int) else None, "delta": r.get("delta"),
                              "cpu": r.get("cpu") if r.get("delta") is not None else None}
        return {"id": data.get("id") if isinstance(data, dict) else None, "fans": clean}

    def _ask_detect(self) -> None:
        dialog = Adw.AlertDialog(
            heading=tr("Detectar los ventiladores"),
            body=tr("Dura unos 7 minutos. Los ventiladores subirán y bajarán, y el procesador trabajará al máximo para "
                 "ver cuál lo enfría.\n\nCierra juegos y programas pesados, y no uses el equipo mientras tanto: "
                 "falsearían la medida. Si el procesador se calienta de más, se detiene sola. Al terminar todo "
                 "vuelve a como estaba."))
        dialog.add_response("cancel", tr("Cancelar"))
        dialog.add_response("start", tr("Detectar"))
        dialog.set_response_appearance("start", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", lambda _d, answer: answer == "start" and self.win.run_helper(
            ["fans-test", "start"], None, tr("Detección en marcha")))
        dialog.present(self.win)

    def _update_detect(self, test: dict) -> None:
        running = bool(test) and not test["done"]
        self.detect_run.set_visible(running)
        self.detect_btn.set_visible(not running)
        self.apply_btn.set_sensitive(not running)
        if running:
            left = test["left"]
            self.detect_text.set_label(tr("{phase}… quedan unos {minutes} min {seconds} s",
                                          phase=tr_message(test["phase"]), minutes=left // 60,
                                          seconds=f"{left % 60:02d}"))
            self.detect_bar.set_fraction(test["progress"])
        elif test and test["id"] != self.detected["id"]:
            self._detected(test)

    def _detected(self, test: dict) -> None:
        result, error = test["result"], test["error"]
        # una prueba detenida a medias no borra lo que ya se sabía
        self.detected = {"id": test["id"], "fans": self.detected["fans"] | result}
        try:
            save_json(DETECT_FILE, self.detected)
        except OSError as e:
            self.win.toast(tr("No se pudo guardar la detección: {strerror}", strerror=e.strerror))
        found = sum(bool(r["tach"]) for r in result.values())
        cpu = any(r["cpu"] for r in result.values())
        text = tr("{found} ventilador(es) conectados", found=found) + ("" if cpu else tr(
                "; ninguno destaca enfriando el procesador"))
        self.win.toast(tr("Detección incompleta: {error}", error=tr_message(error)) if error else text)
        self._build_rows()

    # --- en vivo ---
    def update(self) -> None:
        live = self.win.sampler.telemetry().get("fans") or {}
        self._update_detect(live.get("test") or {})
        reports = live.get("channels") or {}
        for fid, row in self.rows.items():
            rpm, mode = self._rpm(row.channel), self.applied.get(fid, {}).get("mode", "bios")
            row.rpm.set_label(f"{rpm} rpm" if rpm else "—")
            trouble = tr_message((reports.get(fid) or {}).get("msg") or "")
            text = trouble or f"{tr(MODE_TEXT[mode])} · {fmt(row.channel.percent, ' %')}" + ("" if rpm else tr(
                    " · sin giro"))
            row.sub.set_label(text if trouble or not row.who.owner else f"{tr(row.who.owner)} · {text}")
        self._show_pending()
        ch = self.channels.get(self.selected)
        if not ch:
            return
        d, pct = self.drafts[ch.id], ch.percent
        source = self.sources.get(d["source"])
        temp = source.read() if source else None
        self.curve.set_live(temp, pct)
        sensor = fan_names.source_name(source, self.labels) if source else tr("sin sensor")
        self.live.set_label(tr("Ahora: {sensor} {temp} · {pct} · {rpm}", sensor=sensor, temp=fmt(temp, ' °C'),
                               pct=fmt(pct, ' %'), rpm=fmt(self._rpm(ch), ' rpm')))
