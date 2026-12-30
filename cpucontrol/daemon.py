"""Servicio de sistema (root): detecta el hardware, publica telemetría y aplica perfiles.

Archivos:
  /run/cpu-control/status.json     plataforma, funciones disponibles, límites, último resultado
  /run/cpu-control/telemetry.json  RAPL + tabla PM, cada segundo
  /run/cpu-control/stock.json      valores de fábrica capturados en el primer arranque de este boot
  /run/cpu-control/session.json    perfil aplicado solo hasta reiniciar
  /etc/cpu-control/active.json     perfil que se aplica en cada arranque
  /run|/etc/cpu-control/fans.json  curvas de los ventiladores (ver fans.py), hasta reiniciar o siempre
SIGHUP: vuelve a leer la configuración y aplica (lo usa el helper y el gancho de suspensión).
"""
from __future__ import annotations

import os
import signal
import socket
import sys
import time

from . import __version__, cpudb, cpufreq, pmtables, presets, system
from .fans import FanManager
from .i18n import es
from .paths import (BOOT_FILE, RUN_DIR, SESSION_FILE, SETTINGS_FILE, STATUS_FILE, STOCK_FILE, TELEMETRY_FILE,
                    TOUCHED_FILE, glob, load_json as _load, read, read_int, save_json as _save)
from .profile import Profile, validate
from .smu import Smu, SmuError, build_core_map, decode_pm

INTERVAL = 1.0
SMU_LIMITS = (("ppt", "PPT"), ("tdc", "TDC"), ("edc", "EDC"))
CPUFREQ_KEYS = ("boost", "epp", "governor", "min_mhz", "max_mhz")
SIGNALS = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)


def log(msg: str) -> None:
    print(msg, flush=True)


def notify_watchdog() -> None:
    """Avisa a systemd de que el bucle sigue vivo: si se cuelga, lo mata y suelta los ventiladores."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + address[1:] if address.startswith("@") else address)
            s.send(b"WATCHDOG=1")
    except OSError as e:
        log(f"watchdog: {e}")


class Rapl:
    def __init__(self):
        self.path = None
        for zone in glob("/sys/class/powercap/*rapl*:[0-9]"):
            if (read(f"{zone}/name") or "").startswith("package"):
                self.path = zone
                break
        self.max = read_int(f"{self.path}/max_energy_range_uj") if self.path else None
        self.prev = None

    def read_w(self) -> float | None:
        if not self.path:
            return None
        e = read_int(f"{self.path}/energy_uj")
        if e is None:
            return None
        now = time.monotonic()
        w = None
        if self.prev:
            de, dt = e - self.prev[0], now - self.prev[1]
            if de < 0 and self.max:
                de += self.max
            if dt > 0 and de >= 0:
                w = round(de / dt / 1e6, 2)
        self.prev = (e, now)
        return w


class Daemon:
    def __init__(self):
        self.reload_requested = False
        self.running = True
        self.si = system.detect()
        self.plat = self.si.platform
        self.prof = cpudb.SMU_PROFILES.get(self.plat.smu) if self.plat and self.plat.smu else None
        self.settings = _load(SETTINGS_FILE, {})
        try:
            self.smu = Smu()
            self.smu_ok = self.smu.test()
        except (SmuError, OSError) as e:
            log(f"SMU: {e}")
            self.smu, self.smu_ok = None, False
        self.cmap = build_core_map(self.smu if self.smu_ok else None, self.plat.fuses if self.plat else None,
                                   len(self.si.cores), self.si.groups)
        self.pm_version = None
        if self.smu_ok:
            self.pm_version, _ = self.smu.pm_table()
        self.apu = bool(self.prof and self.prof.style == "apu")
        self.rapl = Rapl()
        self.co_probe, self.co_current = self._probe_co()
        self.spec = presets.spec_for(self.si.model_name, self.plat.generation if self.plat else None,
                                     system.chipset(self.si.board_name))
        self.fans = FanManager(self.spec.tjmax or 95, log)
        self.stock = self._stock()
        self.touched = _load(TOUCHED_FILE, {})
        self.active = {"name": None, "source": None, "results": [], "time": 0}
        log(f"CPU: {self.si.model_name} · {self.plat.codename if self.plat else '?'} · SMU "
            f"{'OK' if self.smu_ok else 'no disponible'} · tabla PM "
            f"{hex(self.pm_version) if self.pm_version else '—'} · mapa de núcleos "
            f"{'verificado' if self.cmap.verified else 'aproximado'}")

    # --- capacidades -----------------------------------------------------
    @property
    def experimental(self) -> bool:
        return bool(self.settings.get("experimental"))

    def features(self) -> dict:
        p, ok, exp = self.prof, self.smu_ok, self.experimental
        limits = bool(ok and p and p.ppt and (not p.limits_experimental or exp))
        co = bool(ok and p and p.co_range and p.co_set_all and (not p.co_experimental or exp))
        oc = bool(ok and p and p.oc_enable and p.oc_vid and p.oc_freq_all and (not p.oc_experimental or exp))
        f = self.si.cpufreq
        return {
            "limits": limits, "scalar": bool(limits and p.scalar), "co": co,
            "co_per_core": bool(co and p.co_set and self.cmap.verified), "oc": oc,
            "boost": bool(cpufreq.boost_paths()), "epp": bool(f.epps), "governor": bool(f.governors),
            "freq": bool(f.hw_min_khz and f.hw_max_khz),
            "pm": self.pm_version is not None and self._pm_known(), "rapl": self.rapl.path is not None,
        }

    def _pm_known(self) -> bool:
        return self.pm_version in pmtables.TABLES

    def limits(self) -> dict:
        st = self.stock
        ppt, tdc, edc = st.get("ppt"), st.get("tdc"), st.get("edc")
        f = self.si.cpufreq
        hw = [f.hw_min_khz // 1000, f.hw_max_khz // 1000] if f.hw_min_khz and f.hw_max_khz else None
        co_r = self.prof.co_range if self.prof else 0
        cap = self.spec.cap
        if cap:
            # Tope según el modelo y la placa; nunca por debajo de lo que trae la BIOS
            ppt_r = [15, max(cap[0], round(ppt or 0))]
            tdc_r = [10, max(cap[1], round(tdc or 0))]
            edc_r = [10, max(cap[2], round(edc or 0))]
        else:
            ppt_r = [15, min(400, max(120, round((ppt or 150) * 1.5)))]
            tdc_r = [10, min(300, max(90, round((tdc or 100) * 1.5)))]
            edc_r = [10, min(400, max(140, round((edc or 150) * 1.5)))]
        return {
            "features": self.features(), "cores": len(self.si.cores),
            "ppt": ppt_r, "tdc": tdc_r, "edc": edc_r,
            "tctl": [60, self.spec.tjmax or 95],
            "co": [-co_r, co_r] if co_r else None,
            "oc_mhz": [2000, min(6000, (hw[1] if hw else 4500) + 300)],
            "oc_volts": [0.80, cpudb.max_manual_voltage(self.plat.generation if self.plat else None)],
            "epps": f.epps, "governors": f.governors, "freq_mhz": hw,
        }

    # --- captura de fábrica -----------------------------------------------
    def _probe_co(self):
        p = self.prof
        if not (self.smu_ok and p and p.co_range):
            return "n/a", None
        if not p.co_get_rsmu:
            return es("sin comando de lectura"), None
        values = []
        for logical in range(len(self.si.cores)):
            ccd, ccx, core = self.cmap.slots[logical]
            r = self.smu.send("rsmu", p.co_get_rsmu, cpudb.core_mask(self.si.family, ccd, ccx, core))
            if not r.ok:
                return es("el SMU respondió «{r}»", r=r.text), None
            values.append(cpudb.decode_co(r.args[0]))
            if not self.cmap.verified:
                break   # sin mapa fiable solo leemos el primero como prueba
        return "ok", values if self.cmap.verified else None

    def _stock(self) -> dict:
        st = _load(STOCK_FILE, None)
        if st and st.get("boot_id") == read("/proc/sys/kernel/random/boot_id"):
            return st
        st = {"boot_id": read("/proc/sys/kernel/random/boot_id"), "source": None,
              "cpufreq": cpufreq.capture(), "co": self.co_current}
        pm = self._pm()
        if pm:
            st["ppt"], st["tdc"], st["edc"], st["tctl"] = (pm["ppt"][1], pm["tdc"][1], pm["edc"][1], pm["thm"][1])
            if self.apu:
                st["ppt_slow"], st["stapm"] = pm.get("ppt_slow_limit"), pm.get("stapm_limit")
            st["source"] = es("tabla PM")
        elif self.spec.stock:
            st["ppt"], st["tdc"], st["edc"] = self.spec.stock
            st["tctl"] = self.spec.tjmax
            st["source"] = es("especificación AMD")
        _save(STOCK_FILE, st)
        return st

    def _pm(self) -> dict | None:
        if not (self.smu_ok and self.pm_version):
            return None
        ver, raw = self.smu.pm_table()
        return decode_pm(ver, raw, self.cmap, self.apu)

    # --- aplicar ------------------------------------------------------------
    def _limit(self, results, label, cmds, value, unit_scale=1000):
        r = self.smu.send_pair(cmds, self.prof.style, round(value * unit_scale))
        results.append({"item": label, "ok": r.ok, "msg": es("aplicado") if r.ok else es(
                "el SMU respondió «{r}»", r=r.text)})
        return r.ok

    def _co_all(self, value: int) -> tuple[bool, str]:
        p = self.prof
        for mb in ("mp1", "rsmu"):
            if p.co_set_all.get(mb):
                r = self.smu.send(mb, p.co_set_all[mb], value & 0xFFFF)
                if r.ok:
                    return True, es("aplicado")
        return False, es("el SMU respondió «{r}»", r=r.text)

    def _co_core(self, logical: int, value: int) -> tuple[bool, str]:
        p = self.prof
        ccd, ccx, core = self.cmap.slots[logical]
        arg = cpudb.co_arg(cpudb.core_mask(self.si.family, ccd, ccx, core), value)
        for mb in ("mp1", "rsmu"):
            if p.co_set.get(mb):
                r = self.smu.send(mb, p.co_set[mb], arg)
                if r.ok:
                    return True, es("aplicado")
        return False, es("el SMU respondió «{r}»", r=r.text)

    def apply(self, prof: Profile) -> list[dict]:
        if prof.mode == "stock":
            return self.restore()
        results = self._apply_cpufreq(prof)
        if self.smu_ok and self.prof:
            feats = self.features()
            results += self._apply_oc(prof, feats)
            if feats["limits"] and prof.mode != "manual":
                results += self._apply_limits(prof)
            if feats["co"] and prof.mode != "manual":
                results += self._apply_co(prof, feats)
        elif any(getattr(prof, k) is not None for k in ("ppt", "tdc", "edc", "tctl", "oc_mhz")):
            results.append({"item": es("Ajustes del SMU"), "ok": False,
                            "msg": es("ryzen_smu no está disponible: solo se aplicó cpufreq")})
        _save(TOUCHED_FILE, self.touched)
        if prof.co_mode != "off" or prof.mode == "manual":
            self.co_probe, self.co_current = self._probe_co()
        return results

    def _apply_cpufreq(self, prof: Profile) -> list[dict]:
        """Lo que el perfil no indica vuelve a fábrica si lo habíamos cambiado."""
        self._refresh_cpufreq_stock()
        stock, args = self.stock.get("cpufreq", {}), {}
        for k in CPUFREQ_KEYS:
            wanted = getattr(prof, k)
            v = stock.get(k) if wanted is None and self.touched.get(f"cf_{k}") else wanted
            if v is not None:
                args[k] = v
                self.touched[f"cf_{k}"] = wanted is not None
        return cpufreq.apply(**args)

    def _refresh_cpufreq_stock(self) -> None:
        """Otros servicios (power-profiles-daemon) cambian cpufreq después de arrancar este: mientras
        la app no haya tocado nada, lo que hay ahora es a lo que debe volver «Restablecer»."""
        if any(self.touched.get(f"cf_{k}") for k in CPUFREQ_KEYS):
            return
        current = cpufreq.capture()
        if current != self.stock.get("cpufreq"):
            self.stock["cpufreq"] = current
            _save(STOCK_FILE, self.stock)

    def _apply_oc(self, prof: Profile, feats: dict) -> list[dict]:
        p, t = self.prof, self.touched
        if prof.mode == "manual" and feats["oc"]:
            # Zen/Zen+ y Raven/Picasso usan el mismo comando con argumento 1 = activar
            r = self.smu.send_pair(p.oc_enable, p.style, 1 if p.key in ("zen1", "zenp", "apu0", "apu0p") else 0)
            if not r.ok:
                msg = es("el SMU rechazó el modo OC («{r}»): la placa o la BIOS lo bloquean", r=r.text)
                return [{"item": es("OC manual"), "ok": False, "msg": msg}]
            t["oc"] = True
            freq = self.smu.send_pair(p.oc_freq_all, p.style, int(prof.oc_mhz) & 0xFFFFF)
            vid = cpudb.voltage_to_vid(float(prof.oc_volts), p.svi)
            volt = self.smu.send_pair(p.oc_vid, p.style, vid)
            ok = freq.ok and volt.ok
            msg = (es("{mhz} MHz a {volts} V", mhz=prof.oc_mhz, volts=f"{cpudb.vid_to_voltage(vid, p.svi):.3f}") if ok
                   else es("frecuencia: {freq}; voltaje: {volt}", freq=freq.text, volt=volt.text))
            return [{"item": es("OC manual"), "ok": ok, "msg": msg}]
        if t.get("oc"):
            r = self.smu.send_pair(p.oc_disable, p.style, 0)
            t["oc"] = not r.ok
            return [{"item": es("Salir del OC manual"), "ok": r.ok,
                     "msg": es("boost automático restaurado") if r.ok else es("«{r}»; reinicia para salir", r=r.text)}]
        return []

    def _apply_limits(self, prof: Profile) -> list[dict]:
        p, st, t = self.prof, self.stock, self.touched
        results: list[dict] = []
        for key, label in SMU_LIMITS:
            wanted, cmds = getattr(prof, key), getattr(p, key)
            v = st.get(key) if wanted is None and t.get(key) else wanted
            if v is None or not cmds:
                continue
            if self._limit(results, label, cmds, v):
                t[key] = wanted is not None
            if key == "ppt" and self.apu:
                self._limit_apu(results, wanted)
        for key, label, cmds, stock, scale in (("tctl", es("Límite de temperatura"), p.tctl, st.get("tctl"), 1),
                                               ("scalar", es("Escalar PBO"), p.scalar, 1, 100)):
            wanted = getattr(prof, key)
            v = stock if wanted is None and t.get(key) else wanted
            if v is not None and cmds and self._limit(results, label, cmds, v, unit_scale=scale):
                t[key] = wanted is not None
        return results

    def _limit_apu(self, results: list[dict], ppt: float | None) -> None:
        """Las APU tienen dos límites de potencia más: siguen al PPT o vuelven a fábrica (None)."""
        for key, label, cmds in (("ppt_slow", es("PPT lento"), self.prof.ppt_slow),
                                 ("stapm", "STAPM", self.prof.ppt_stapm)):
            v = ppt if ppt is not None else self.stock.get(key)
            if v and cmds:
                self._limit(results, label, cmds, v)

    def _apply_co(self, prof: Profile, feats: dict) -> list[dict]:
        t = self.touched
        if prof.co_mode == "all":
            ok, msg = self._co_all(prof.co_all)
            t["co"] = t.get("co") or ok
            return [{"item": es("Curve Optimizer (todos {value})", value=f"{prof.co_all:+d}"), "ok": ok, "msg": msg}]
        if prof.co_mode == "per_core" and feats["co_per_core"]:
            replies = [self._co_core(i, v) for i, v in enumerate(prof.co_cores)]
            fails = [(i, msg) for i, (ok, msg) in enumerate(replies) if not ok]
            if not fails:
                msg = ", ".join(f"{v:+d}" for v in prof.co_cores)
            elif len(fails) == len(prof.co_cores):
                msg = (es("{msg} en todos los núcleos: tu BIOS o placa no permite cambiar el Curve Optimizer desde "
                          "el sistema", msg=fails[0][1]))
            else:
                msg = "; ".join(es("núcleo {i}: {m}", i=i, m=m) for i, m in fails)
            t["co"] = t.get("co") or len(fails) < len(prof.co_cores)
            return [{"item": es("Curve Optimizer por núcleo"), "ok": not fails, "msg": msg}]
        if t.get("co"):
            results = self._restore_co()
            t["co"] = not results[0]["ok"]
            return results
        return []

    def _restore_co(self) -> list[dict]:
        stock = self.stock.get("co")
        if stock and self.cmap.verified and self.prof.co_set:
            fails = [es("núcleo {i}: {m}", i=i, m=m)
                     for i, v in enumerate(stock) for ok, m in [self._co_core(i, v)] if not ok]
            return [{"item": es("Curve Optimizer de la BIOS"), "ok": not fails,
                     "msg": "; ".join(fails) or ", ".join(f"{v:+d}" for v in stock)}]
        ok, msg = self._co_all(0)
        return [{"item": es("Curve Optimizer a 0"), "ok": ok,
                 "msg": msg if ok else es("{msg} (reinicia para volver a lo de la BIOS)", msg=msg)}]

    def restore(self) -> list[dict]:
        results: list[dict] = []
        pending: dict[str, bool] = {}   # lo que no se pudo deshacer: se reintenta la próxima vez
        self._restore_cpufreq(results, pending)
        if self.smu_ok and self.prof:
            self._restore_smu(results, pending)
        if not results:
            results.append({"item": es("Valores de fábrica"), "ok": True, "msg": es("no había cambios que deshacer")})
        self.touched = {k: True for k, failed in pending.items() if failed}
        _save(TOUCHED_FILE, self.touched)
        return results

    def _restore_cpufreq(self, results: list[dict], pending: dict[str, bool]) -> None:
        stock = self.stock.get("cpufreq", {})
        args = {k: stock[k] for k in CPUFREQ_KEYS if self.touched.get(f"cf_{k}") and stock.get(k) is not None}
        undone = cpufreq.apply(**args)
        results += undone
        if not all(r["ok"] for r in undone):
            pending |= {f"cf_{k}": True for k in args}

    def _restore_smu(self, results: list[dict], pending: dict[str, bool]) -> None:
        p, t, st = self.prof, self.touched, self.stock
        if t.get("oc"):
            r = self.smu.send_pair(p.oc_disable, p.style, 0)
            results.append({"item": es("OC manual desactivado"), "ok": r.ok, "msg": r.text})
            pending["oc"] = not r.ok
        for key, label in SMU_LIMITS:
            if not t.get(key):
                continue
            if not st.get(key):
                pending[key] = True
                results.append({"item": label, "ok": False,
                                "msg": es("valor de fábrica desconocido: reinicia para restaurarlo")})
                continue
            pending[key] = not self._limit(results, label, getattr(p, key), st[key])
            if key == "ppt" and self.apu:
                self._limit_apu(results, None)
        if t.get("tctl") and st.get("tctl") and p.tctl:
            pending["tctl"] = not self._limit(results, es("Límite de temperatura"), p.tctl, st["tctl"], unit_scale=1)
        if t.get("scalar") and p.scalar:
            pending["scalar"] = not self._limit(results, es("Escalar PBO"), p.scalar, 1, unit_scale=100)
        if t.get("co"):
            undone = self._restore_co()
            results += undone
            pending["co"] = not undone[0]["ok"]

    def apply_configured(self, reason: str) -> None:
        self.settings = _load(SETTINGS_FILE, {})
        src, data = None, None
        if os.path.exists(SESSION_FILE):
            src, data = "session", _load(SESSION_FILE, None)
        elif os.path.exists(BOOT_FILE):
            src, data = "boot", _load(BOOT_FILE, None)
        if data is None:
            if self.touched:
                log(f"[{reason}] sin perfil: restaurando valores de fábrica")
                self.active = {"name": es("Fábrica"), "source": None, "results": self.restore(), "time": time.time()}
            else:
                self.active = {"name": None, "source": None, "results": [], "time": time.time()}
            return
        try:
            prof = validate(Profile.from_dict(data.get("profile", {})), self.limits())
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as e:
            log(f"[{reason}] perfil inválido: {e}")
            self.active = {"name": None, "source": src, "time": time.time(),
                           "results": [{"item": es("Perfil"), "ok": False, "msg": es("inválido: {e}", e=e)}]}
            return
        log(f"[{reason}] aplicando «{prof.name}» ({src})")
        results = self.apply(prof)
        for r in results:
            log(f"  {'✓' if r['ok'] else '✗'} {r['item']}: {r['msg']}")
        self.active = {"name": prof.name, "mode": prof.mode, "source": src, "results": results,
                       "time": time.time()}

    # --- estado y bucle -----------------------------------------------------
    def status(self) -> dict:
        return {
            "time": time.time(), "daemon_version": __version__, "pid": os.getpid(),
            "codename": self.plat.codename if self.plat else None,
            "smu": {"loaded": self.smu is not None, "test_ok": self.smu_ok,
                    "version": self.smu.version if self.smu else None,
                    "drv_version": self.smu.drv_version if self.smu else None,
                    "codename": self.smu.codename if self.smu else None,
                    "pm_version": self.pm_version, "pm_known": self._pm_known() if self.pm_version else False,
                    "profile": self.prof.key if self.prof else None},
            "coremap": {"verified": self.cmap.verified, "note": self.cmap.note, "slots": self.cmap.slots},
            "co_probe": self.co_probe, "co_current": self.co_current,
            "stock": {k: v for k, v in self.stock.items() if k != "boot_id"},
            "limits": self.limits(), "experimental": self.experimental, "active": self.active,
            "spec": self.spec.to_dict(),
            "touched": self.touched,
        }

    def telemetry(self) -> dict:
        return {"time": time.time(), "package_w": self.rapl.read_w(), "pm": self._pm(),
                "fans": self.fans.report()}

    def run(self) -> None:
        signal.signal(signal.SIGHUP, self._hup)
        signal.signal(signal.SIGTERM, self._term)
        signal.signal(signal.SIGINT, self._term)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
        os.makedirs(RUN_DIR, mode=0o755, exist_ok=True)
        try:
            self.apply_configured("inicio")
            _save(STATUS_FILE, self.status())
            while self.running:
                self._step()
                time.sleep(INTERVAL)
        finally:
            self.fans.release_all()

    def _step(self) -> None:
        if self.reload_requested:
            self.reload_requested = False
            self.fans.reload()
            self.apply_configured("recarga")
            _save(STATUS_FILE, self.status())
        self.fans.tick()
        try:
            _save(TELEMETRY_FILE, self.telemetry())
        except OSError as e:
            log(f"telemetría: {e}")
        notify_watchdog()

    def _hup(self, *_):
        self.reload_requested = True

    def _term(self, *_):
        self.running = False


def main() -> None:
    if os.geteuid() != 0:
        print(es("cpu-control-daemon debe ejecutarse como root (systemd)."), file=sys.stderr)
        sys.exit(1)
    if sys.argv[1:] == ["--release-fans"]:   # ExecStopPost: el servicio pudo morir sin soltarlos
        FanManager(95, log).release_all()
        return
    # Una recarga mientras se detecta el hardware mataría el proceso: run() la atiende después
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    Daemon().run()


if __name__ == "__main__":
    main()
