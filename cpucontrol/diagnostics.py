"""Diagnóstico: qué falta instalar, qué no soporta la placa/BIOS y qué funciones quedan activas."""
from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field

from . import fans
from .i18n import tk, tr, tr_message
from .paths import glob, read
from .system import SystemInfo, chipset

OK, INFO, WARN, ERROR = "ok", "info", "warn", "error"


@dataclass
class Check:
    title: str
    level: str
    detail: str
    fix: str | None = None
    group: str = "Software"


@dataclass
class Capability:
    name: str
    available: bool
    reason: str
    partial: bool = False


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    caps: list[Capability] = field(default_factory=list)

    @property
    def worst(self) -> str:
        levels = [c.level for c in self.checks]
        for lv in (ERROR, WARN):
            if lv in levels:
                return lv
        return OK

    def cap(self, name: str) -> Capability | None:
        return next((c for c in self.caps if c.name == name), None)


BIOS_CPPC_PATH = (tk("En la BIOS: Settings › Advanced › AMD CBS › NBIO Common Options › SMU Common Options › "
                  "CPPC = Enabled y CPPC Preferred Cores = Enabled (la ruta exacta cambia según la marca)."))


@dataclass
class _Context:
    """Lo que miran las comprobaciones. Con el servicio detenido, `feats` y `smu` quedan vacíos."""

    si: SystemInfo
    status: dict
    running: bool
    gen: str
    feats: dict
    smu: dict


def build(si: SystemInfo, status: dict, service_running: bool) -> Report:
    ctx = _Context(si, status, service_running, si.platform.generation if si.platform else "?",
                   (status.get("limits") or {}).get("features", {}) if service_running else {},
                   status.get("smu", {}) if service_running else {})
    r = Report()
    for section in (_cpu, _board, _service, _sensors, _fans, _smu_module, _smu_tables, _assistant, _cpufreq):
        section(ctx, r.checks.append)
    _capabilities(ctx, r)
    return r


def _cpu(ctx: _Context, add: Callable[[Check], None]) -> None:
    si, plat = ctx.si, ctx.si.platform
    if not si.is_amd:
        add(Check(tr("Procesador no compatible"), ERROR, tr("{model_name} no es un procesador AMD. CPU Control solo "
                                                            "funciona con Ryzen / Threadripper.",
                                                            model_name=si.model_name), group=tr("Procesador")))
    elif not si.is_zen:
        add(Check(tr("Procesador AMD anterior a Ryzen"), ERROR, tr("Se necesita un Ryzen (Zen o posterior)."),
                  group=tr("Procesador")))
    elif plat is None:
        add(Check(tr("Generación no reconocida"), WARN, tr("Familia {family}, modelo {model}: solo se mostrará el "
                                                           "monitor básico.", family=f"{si.family:#x}",
                                                           model=f"{si.model:#x}"), group=tr("Procesador")))
    else:
        add(Check(f"{si.model_name}", OK, f"{plat.codename} · {plat.generation} · {plat.socket} · {plat.process}",
                  group=tr("Procesador")))
        if plat.kind in ("mobile", "hedt"):
            add(Check(tr("Plataforma no probada"), WARN, tr("Esta app está pensada para Ryzen de escritorio (AM4/AM5). "
                      "En portátiles y Threadripper el monitor funciona, pero los ajustes del SMU no están "
                      "validados."), group=tr("Procesador")))


def _board(ctx: _Context, add: Callable[[Check], None]) -> None:
    si, gen = ctx.si, ctx.gen
    cs = chipset(si.board_name)
    add(Check(f"{si.board_vendor} {si.board_name}", INFO,
              tr("BIOS {bios_version} ({bios_date}) · chipset {cs}", bios_version=si.bios_version,
                 bios_date=si.bios_date, cs=cs or tr('desconocido')), group=tr("Placa y BIOS")))
    if cs:
        if cs.startswith("A"):
            add(Check(tr("Chipset {cs}: overclock limitado", cs=cs), WARN,
                      tr("AMD no permite overclock en chipsets serie A. El OC manual y, en muchas BIOS, PBO y "
                      "Curve Optimizer quedan bloqueados. La app los intenta y te dice si el SMU los rechaza."),
                      group=tr("Placa y BIOS")))
        if cs[1] == "3" and cs[0] in "ABX" and gen in ("Zen 3",):
            add(Check(tr("Placa serie 300 con {gen}", gen=gen), INFO,
                      tr("Funciona gracias a la BIOS con soporte Zen 3 (AGESA ComboV2 1.2.0.x). PBO y Curve "
                      "Optimizer existen en el procesador, pero algunos fabricantes los ocultan o los bloquean "
                      "en estas placas. Si al aplicar el SMU responde «rechazado», actualiza a la última BIOS "
                      "de tu placa. El OC manual depende de los VRM: en B350 mantén voltajes y potencia "
                      "moderados."), group=tr("Placa y BIOS")))
        if cs in ("B350", "A320", "B450", "A520") and gen == "Zen 3":
            add(Check(tr("VRM de gama de entrada"), INFO,
                      tr("En estas placas conviene no subir mucho PPT/TDC/EDC: los VRM se calientan. Para un "
                      "Ryzen de 65 W, PBO moderado (≈ 100 W PPT) y un Curve Optimizer negativo dan mejor "
                      "resultado que subir el voltaje."), group=tr("Placa y BIOS")))


def _service(ctx: _Context, add: Callable[[Check], None]) -> None:
    si = ctx.si
    if ctx.running:
        add(Check(tr("Servicio cpu-control activo"), OK, tr("Publica telemetría y aplica los perfiles."), group=tr(
                "Servicio")))
    else:
        add(Check(tr("Servicio cpu-control detenido"), WARN,
                  tr("Sin el servicio no hay potencia RAPL, tabla PM, mapa de núcleos ni ajustes. "
                  "Puedes activarlo con el botón «Activar servicio» o con el comando:"),
                  "sudo systemctl enable --now cpu-control.service", group=tr("Servicio")))
    if si.polkit_agent:
        add(Check(tr("Agente de autenticación (polkit)"), OK, tr("Detectado: {agent}", agent=si.polkit_agent),
                  group=tr("Servicio")))
    else:
        add(Check(tr("Falta un agente de polkit"), WARN,
                  tr("Sin agente no aparece la ventana de contraseña y no podrás aplicar cambios. En Sway agrega "
                  "a tu config:"), "exec /usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1   "
                  "# paquete polkit-gnome", group=tr("Servicio")))


def _sensors(ctx: _Context, add: Callable[[Check], None]) -> None:
    si, zp = ctx.si, ctx.si.modules.get("zenpower")
    if "zenpower" in si.hwmon:
        add(Check(tr("zenpower3 activo"), OK, tr("Temperatura, voltaje, corriente y potencia SVI2."), group=tr(
                "Sensores")))
    elif ctx.gen.startswith(("Zen 4", "Zen 5")):
        if "k10temp" in si.hwmon:
            add(Check(tr("k10temp activo"), OK, tr("Temperatura Tctl/Tccd. (zenpower3 no soporta Zen 4/5; el voltaje "
                      "viene de la tabla PM del SMU)."), group=tr("Sensores")))
    elif zp and zp.installed and "k10temp" in si.hwmon:
        add(Check(tr("zenpower3 instalado pero no activo"), WARN,
                  tr("k10temp está usando el sensor y zenpower no puede cargarse. Bloquea k10temp:"),
                  "echo 'blacklist k10temp' | sudo tee /etc/modprobe.d/k10temp-blacklist.conf\n"
                  "sudo modprobe -r k10temp && sudo modprobe zenpower", group=tr("Sensores")))
    elif zp and zp.installed:
        add(Check(tr("zenpower3 instalado pero no cargado"), WARN, tr("Cárgalo y hazlo permanente:"),
                  "sudo modprobe zenpower\necho zenpower | sudo tee /etc/modules-load.d/zenpower.conf",
                  group=tr("Sensores")))
    else:
        add(Check(tr("zenpower3 no instalado (opcional)"), INFO,
                  tr("Con k10temp solo hay temperatura. zenpower3 agrega voltaje, corriente y potencia SVI2:"),
                  "yay -S zenpower3-dkms", group=tr("Sensores")))
    if "k10temp" not in si.hwmon and "zenpower" not in si.hwmon:
        add(Check(tr("Sin sensor de temperatura"), ERROR, tr("No hay k10temp ni zenpower. Carga el sensor del kernel:"),
                  "sudo modprobe k10temp", group=tr("Sensores")))
    if ctx.running:
        if ctx.feats.get("rapl"):
            add(Check(tr("RAPL (potencia del paquete)"), OK, tr("Medición de energía del procesador."),
                      group=tr("Sensores")))
        else:
            add(Check(tr("RAPL no disponible"), INFO, tr("El kernel no expone la energía del paquete; se usa la tabla "
                      "PM o zenpower para la potencia."), group=tr("Sensores")))


def _fans(_ctx: _Context, add: Callable[[Check], None]) -> None:
    found = fans.channels()
    running = {read(p) for p in glob("/proc/[0-9]*/comm")}
    rival = next((name for name in ("fancontrol", "coolercontrold") if name in running), None)
    if rival:
        add(Check(tr("{rival} también controla los ventiladores", rival=rival), WARN,
                  tr("Dos programas a la vez se pisan: usa solo uno."), f"sudo systemctl disable --now {rival}",
                  group=tr("Ventiladores")))
    if found:
        spinning = sum(bool(c.rpm) for c in found.values())
        add(Check(tr("Control de ventiladores"), OK, tr("{n} salidas, {spinning} con un ventilador girando.",
                                                        n=len(found), spinning=spinning),
                  group=tr("Ventiladores")))
    else:
        add(Check(tr("Sin control de ventiladores"), INFO,
                  tr("Ningún módulo publica las salidas de tu placa. Suele ser nct6775 (MSI, ASUS, ASRock) o it87 "
                  "(Gigabyte). Para averiguarlo:"), "sudo pacman -S --needed lm_sensors\nsudo sensors-detect",
                  group=tr("Ventiladores")))


def _smu_module(ctx: _Context, add: Callable[[Check], None]) -> None:
    si, smu = ctx.si, ctx.si.modules.get("ryzen_smu")
    if smu and smu.loaded:
        if ctx.running and not ctx.smu.get("test_ok"):
            add(Check(tr("ryzen_smu cargado pero el SMU no responde"), ERROR,
                      tr("La prueba de comunicación con el SMU falló. Puede ser una versión del módulo que no "
                      "soporta tu procesador o un bloqueo del kernel."), "sudo dmesg | grep -i smu", group="SMU"))
        elif ctx.running:
            add(Check(tr("ryzen_smu funcionando"), OK,
                      tr("SMU {version} · módulo {drv_version}", version=ctx.smu.get('version') or '?',
                         drv_version=ctx.smu.get('drv_version') or '?'),
                      group="SMU"))
        else:
            add(Check(tr("ryzen_smu cargado"), OK, tr("Activa el servicio para usarlo."), group="SMU"))
        if "ryzen_smu" not in si.autoload:
            add(Check(tr("ryzen_smu no se carga al iniciar"), WARN,
                      tr("Después de reiniciar el módulo no estará y los perfiles de arranque no se aplicarán:"),
                      "echo ryzen_smu | sudo tee /etc/modules-load.d/ryzen_smu.conf", group="SMU"))
    elif smu and smu.installed:
        add(Check(tr("ryzen_smu instalado pero no cargado"), WARN, tr("Sin él no hay PBO, Curve Optimizer, OC manual "
                  "ni tabla PM. Cárgalo y hazlo permanente:"),
                  "sudo modprobe ryzen_smu\necho ryzen_smu | sudo tee /etc/modules-load.d/ryzen_smu.conf",
                  group="SMU"))
    else:
        add(Check(tr("ryzen_smu no instalado"), WARN,
                  tr("Es el módulo del kernel que permite hablar con el SMU del procesador (lo mismo que hace "
                  "Ryzen Master en Windows). Sin él solo funcionan el monitor y los ajustes de cpufreq."),
                  "yay -S ryzen_smu-dkms-git\nsudo modprobe ryzen_smu\n"
                  "echo ryzen_smu | sudo tee /etc/modules-load.d/ryzen_smu.conf", group="SMU"))
    if si.lockdown and si.lockdown != "none":
        add(Check(tr("Kernel lockdown ({lockdown})", lockdown=si.lockdown), WARN,
                  tr("Con Secure Boot / lockdown el kernel puede negarse a cargar módulos sin firma como "
                  "ryzen_smu o zenpower, o bloquear su acceso al hardware."), group="SMU"))


def _smu_tables(ctx: _Context, add: Callable[[Check], None]) -> None:
    if not (ctx.running and ctx.smu.get("test_ok")):
        return
    if ctx.smu.get("pm_known"):
        add(Check(tr("Tabla PM reconocida"), OK, tr("Versión {pm_version}: PPT/TDC/EDC en vivo, relojes de memoria y "
                                                    "datos por núcleo.",
                                                    pm_version=f"{ctx.smu.get('pm_version', 0):#08x}"), group="SMU"))
    elif ctx.smu.get("pm_version"):
        add(Check(tr("Tabla PM no reconocida"), INFO, tr("Versión {pm_version} sin mapa conocido: sin PPT/TDC/EDC en "
                                                         "vivo ni valores de fábrica. Los ajustes siguen funcionando.",
                                                         pm_version=f"{ctx.smu['pm_version']:#08x}"),
                  group="SMU"))
    cm = ctx.status.get("coremap", {})
    if not cm.get("verified"):
        add(Check(tr("Mapa de núcleos aproximado"), WARN, tr("{note}. El Curve Optimizer por núcleo queda "
                                                             "desactivado (sí funciona el de todos los núcleos).",
                                                             note=tr_message(cm.get("note", ""))), group="SMU"))
    probe = ctx.status.get("co_probe")
    if probe not in (None, "ok", "n/a") and ctx.feats.get("co"):
        add(Check(tr("No se pudo leer el Curve Optimizer actual"), WARN,
                  tr("{probe}. Puede que tu BIOS no exponga Curve Optimizer; al aplicar verás si el SMU lo acepta.",
                     probe=tr_message(probe)), group="SMU"))
    if ctx.status.get("experimental"):
        add(Check(tr("Funciones experimentales activas"), WARN,
                  tr("Se usan comandos del SMU sin validación pública para tu procesador."), group="SMU"))


def _assistant(ctx: _Context, add: Callable[[Check], None]) -> None:
    if shutil.which("stress-ng"):
        add(Check(tr("stress-ng instalado"), OK, tr("Disponible para el Asistente OC."), group=tr("Asistente OC")))
    else:
        add(Check(tr("stress-ng no instalado (para el Asistente OC)"), INFO,
                  tr("El asistente lo usa para probar cada frecuencia verificando los cálculos:"),
                  "sudo pacman -S stress-ng", group=tr("Asistente OC")))


def _cpufreq(ctx: _Context, add: Callable[[Check], None]) -> None:
    si, gen = ctx.si, ctx.gen
    f = si.cpufreq
    if f.driver == "amd-pstate-epp":
        add(Check(tr("amd-pstate en modo activo (EPP)"), OK, tr("Control de preferencia de energía disponible."),
                  group=tr("Frecuencia")))
    elif f.driver == "amd-pstate":
        add(Check(tr("amd-pstate en modo {pstate_status}", pstate_status=f.pstate_status or tr('pasivo')), INFO,
                  tr("Para usar la preferencia de energía (EPP) cambia a modo activo:"),
                  "echo active | sudo tee /sys/devices/system/cpu/amd_pstate/status", group=tr("Frecuencia")))
    elif f.driver == "acpi-cpufreq":
        if gen in ("Zen", "Zen+"):
            add(Check("acpi-cpufreq", INFO, tr("{gen} no soporta amd-pstate; se usan gobernador y boost.", gen=gen),
                      group=tr("Frecuencia")))
        else:
            add(Check(tr("Se usa acpi-cpufreq en lugar de amd-pstate"), WARN,
                      tr("amd-pstate da mejor control de frecuencia y EPP. Necesita CPPC activado en la BIOS y, "
                      "en kernels viejos, el parámetro amd_pstate=active. ") + BIOS_CPPC_PATH,
                      "# /etc/default/grub → GRUB_CMDLINE_LINUX_DEFAULT=\"... amd_pstate=active\"\n"
                      "sudo grub-mkconfig -o /boot/grub/grub.cfg", group=tr("Frecuencia")))
    elif f.driver is None:
        add(Check(tr("Sin cpufreq"), WARN, tr("El kernel no expone control de frecuencia."), group=tr("Frecuencia")))
    if si.cores and not any(c.rank for c in si.cores) and gen not in ("Zen", "Zen+"):
        add(Check(tr("Sin ranking de núcleos preferidos"), INFO,
                  tr("No se puede marcar el mejor núcleo. ") + BIOS_CPPC_PATH, group=tr("Frecuencia")))


def _capabilities(ctx: _Context, r: Report) -> None:
    si, feats, f = ctx.si, ctx.feats, ctx.si.cpufreq

    def cap(name, ok, reason, partial=False):
        r.caps.append(Capability(name, bool(ok), reason, partial))

    temp = "zenpower" in si.hwmon or "k10temp" in si.hwmon
    cap(tr("Monitor (uso, frecuencia, temperatura)"), temp, "OK" if temp else tr("falta un sensor de temperatura"))
    cap(tr("Voltaje y corriente"), "zenpower" in si.hwmon or feats.get("pm"),
        "zenpower3" if "zenpower" in si.hwmon else (tr("tabla PM") if feats.get("pm") else
                                                     tr("necesita zenpower3 o ryzen_smu")))
    cap(tr("Potencia del procesador"), feats.get("rapl") or feats.get("pm") or "zenpower" in si.hwmon,
        "RAPL" if feats.get("rapl") else (tr("tabla PM") if feats.get("pm") else
                                          ("SVI2" if "zenpower" in si.hwmon else tr("necesita el servicio"))))
    cap(tr("Datos por núcleo (W, °C, V)"), feats.get("pm"), tr("tabla PM") if feats.get("pm") else
        tr("necesita ryzen_smu y una tabla PM conocida"))
    cap(tr("Límites PBO (PPT/TDC/EDC)"), feats.get("limits"),
        "SMU" if feats.get("limits") else _why_smu(ctx))
    cap("Curve Optimizer", feats.get("co"),
        (tr("por núcleo") if feats.get("co_per_core") else tr("solo todos los núcleos")) if feats.get("co")
        else _why_co(ctx),
        partial=feats.get("co") and not feats.get("co_per_core"))
    cap(tr("OC manual (frecuencia y voltaje fijos)"), feats.get("oc"),
        "SMU" if feats.get("oc") else _why_smu(ctx))
    cap("Boost on/off", bool(f.boost_path), "cpufreq" if f.boost_path else tr("el driver no lo permite"))
    cap(tr("Preferencia de energía (EPP)"), bool(f.epps), tr("amd-pstate activo") if f.epps else tr(
            "necesita amd-pstate activo"))
    found = fans.channels()
    cap(tr("Curvas de ventiladores"), found, tr("{n} salidas", n=len(found)) if found else tr(
            "falta el módulo del sensor de la placa"),
        partial=not found)
    cap(tr("Núcleos preferidos (estrella)"), any(c.rank for c in si.cores),
        "CPPC" if any(c.rank for c in si.cores) else tr("activa CPPC Preferred Cores en la BIOS"))


def _why_smu(ctx: _Context) -> str:
    smu = ctx.si.modules.get("ryzen_smu")
    if not smu or not smu.installed:
        return tr("falta ryzen_smu")
    if not smu.loaded:
        return tr("ryzen_smu no está cargado")
    if not ctx.running:
        return tr("el servicio está detenido")
    if not ctx.smu.get("test_ok"):
        return tr("el SMU no responde")
    if not ctx.smu.get("profile"):
        return tr("sin comandos conocidos para este procesador")
    return tr("experimental: actívalo en Diagnóstico") if not ctx.status.get("experimental") else tr("no soportado")


def _why_co(ctx: _Context) -> str:
    if ctx.gen in ("Zen", "Zen+", "Zen 2"):
        return tr("{gen} no tiene Curve Optimizer", gen=ctx.gen)
    return _why_smu(ctx)
