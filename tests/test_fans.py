"""Ventiladores simulados: detección, validación, curva y, sobre todo, que nunca se queden mal puestos.

Uso: python3 tests/test_fans.py   (chip simulado en una carpeta temporal; no toca el hardware)
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import fake

SYSROOT = tempfile.mkdtemp(prefix="cpuc-fans-")
os.environ["CPU_CONTROL_SYSROOT"] = SYSROOT
BOARD = "/sys/class/hwmon/hwmon3"
CPU = "/sys/class/hwmon/hwmon2/temp1_input"

from cpucontrol import fan_names, fans
from cpucontrol.profile import ValidationError

FAN2 = "nct6795@nct6775.2592:pwm2"


def fresh(config=None, temp=45):
    """Equipo recién arrancado (la BIOS manda) y servicio con esa configuración."""
    fake.build(SYSROOT, "5950x")
    cpu_temp(temp)
    for path in (fans.FANS_SESSION_FILE, fans.FANS_BOOT_FILE, fans.FANS_ORIGINAL_FILE):
        if os.path.exists(path):
            os.remove(path)
    if config is not None:
        save(config)
    return fans.FanManager(90, lambda _m: None)


def save(config, saved=1.0):
    fans.save_json(fans.FANS_SESSION_FILE, {"fans": config, "saved": saved})


def cpu_temp(c):
    fake.w(SYSROOT, CPU, round(c * 1000))


def rpm(n):
    fake.w(SYSROOT, f"{BOARD}/fan2_input", n)


def fan2():
    ch = fans.channels()[FAN2]
    return fans.read_int(f"{ch.path}_enable"), ch.percent


def curve(points=((40, 30), (80, 90)), hysteresis=0):
    return {FAN2: {"mode": "curve", "source": fans.cpu_source(fans.sources()).id, "curve": [list(p) for p in points],
                   "hysteresis": hysteresis}}


def fixed(pct):
    return {FAN2: {"mode": "fixed", "fixed": pct}}


def ticks(m, n=1):
    for _ in range(n):
        m.tick()


def test_detection():
    fresh()
    chans, srcs = fans.channels(), fans.sources()
    assert len(chans) == 6 and [c.index for c in chans.values() if c.rpm] == [2, 3, 5]
    assert next(iter(srcs.values())).cpu
    assert fans.bios_curve(chans[FAN2]) == [(44, 42), (49, 69), (60, 92), (66, 100), (100, 100)]
    assert fans.bios_source(chans[FAN2], srcs) == fans.cpu_source(srcs).id          # CPUTIN → la propia CPU
    assert fans.bios_source(chans[FAN2.replace("pwm2", "pwm5")], srcs).endswith("temp1")


def test_presets_are_valid():
    fresh()
    good = curve()[FAN2]
    for points in (*(p for _, p in fans.PRESETS), fans.noctua_curve(True), fans.noctua_curve(False),
                   *(fans.bios_curve(c) for c in fans.channels().values())):
        fans.validate({FAN2: good | {"curve": [list(p) for p in points]}})
    assert fans.noctua_curve(True)[0] == (20, 30) and fans.noctua_curve(True)[-1] == (90, 100)


def test_owner():
    fresh()
    chans = fans.channels()
    labels = fan_names.parse_labels({
        "nct6795-isa-0a20": {"Adapter": "ISA", "System Fan 1": {"fan3_input": 1.0, "fan3_min": 0.0},
                             "NVME Exhaust Fan": {"fan6_input": 0.0}, "fan5": {"fan5_input": 1.0},
                             "Turbina": {"fan1_input": 0.0}, "Motherboard Temp": {"temp1_input": 45.0}},
        "nvme-pci-0100": {"A": {"temp1_input": 1.0}}, "nvme-pci-0200": {"B": {"temp1_input": 1.0}}})
    assert ("nvme", "temp1") not in labels and ("nct6795", "fan5") not in labels

    def who(n, custom=None):
        w = fan_names.identify(chans[FAN2.replace("pwm2", f"pwm{n}")], labels, custom)
        return w.name, w.owner, w.why.split(",")[0]
    assert who(3) == ("System Fan 1", "Caja", "según sensors")
    assert who(6) == ("NVME Exhaust Fan", "Disco NVMe", "según sensors")
    assert who(2) == ("Ventilador 2", "Procesador", "probable")
    assert who(5) == ("Ventilador 5", "Caja", "probable")
    assert who(1) == ("Turbina", "Caja", "probable")
    assert who(5, "Bomba AIO") == ("Bomba AIO", "Bomba de agua", "por el nombre que le pusiste")
    board = next(s for s in fans.sources().values() if s.name.endswith("SYSTIN"))
    assert fan_names.source_name(board, labels) == "Motherboard Temp"
    for junk in ([], None, {"x": 1}, {"x-isa-0": {"a": 3}}):
        assert fan_names.parse_labels(junk) == {}


def test_untouched_without_config():
    m = fresh()
    ticks(m, 3)
    m.release_all()
    assert fan2() == (5, 77) and not os.path.exists(fans.FANS_ORIGINAL_FILE)


def test_curve_and_release():
    m = fresh(curve(), temp=60)
    ticks(m)
    assert fan2() == (1, 60), fan2()
    assert fans.read_int(f"{BOARD}/pwm3_enable") == 5   # los demás, con la BIOS
    cpu_temp(80)
    ticks(m, 4)
    assert fan2() == (1, 90)
    m.release_all()
    assert fan2()[0] == 5 and not m.original


def test_spike_is_smoothed_and_falls_slowly():
    m = fresh(curve(hysteresis=5), temp=50)
    ticks(m, 4)
    assert fan2()[1] == 45
    cpu_temp(66)
    ticks(m)
    assert 45 < fan2()[1] < 55, fan2()
    ticks(m, 4)
    high = fan2()[1]
    cpu_temp(63)
    ticks(m, 4)
    assert fan2()[1] == high                 # dentro de la histéresis
    cpu_temp(45)
    ticks(m)
    assert high - 4 <= fan2()[1] <= high


def test_hot_cpu_overrides_fixed():
    m = fresh(fixed(25), temp=60)
    ticks(m)
    assert fan2() == (1, 25)
    cpu_temp(88)
    ticks(m)
    assert fan2()[1] == 100 and m.report()["channels"][FAN2]["state"] == "hot"
    cpu_temp(84)
    ticks(m)
    assert fan2()[1] == 100                  # no oscila junto al límite
    cpu_temp(70)
    ticks(m)
    assert fan2()[1] == 25


def test_stalled_fan_goes_to_full():
    m = fresh(fixed(25))
    ticks(m)
    rpm(0)
    ticks(m, fans.STALL_TICKS)
    assert fan2()[1] == 100 and m.report()["channels"][FAN2]["state"] == "stalled"
    rpm(1200)
    ticks(m)
    assert fan2()[1] == 100                  # si volviera al 25 % se pararía otra vez


def test_lost_sensor_returns_to_bios():
    m = fresh(curve())
    ticks(m)
    fake.w(SYSROOT, CPU, -5000)
    ticks(m)
    assert fan2()[0] == 5
    cpu_temp(60)
    ticks(m)
    assert fan2()[0] == 1


def test_bios_takes_it_back_on_resume():
    m = fresh(fixed(40))
    ticks(m)
    fake.w(SYSROOT, f"{BOARD}/pwm2_enable", 5)
    fake.w(SYSROOT, f"{BOARD}/pwm2", 200)
    ticks(m)
    assert fan2() == (1, 40)
    m.release_all()
    assert fan2()[0] == 5


def test_killed_service_is_released_by_the_next_process():
    m = fresh(fixed(30))
    ticks(m)
    del m
    fans.FanManager(95, lambda _m: None).release_all()   # ExecStopPost
    assert fan2()[0] == 5


def test_config_changes_without_reload():
    m = fresh(fixed(30))
    ticks(m)
    time.sleep(0.01)
    save(fixed(60), saved=2.0)
    ticks(m)
    assert fan2() == (1, 60) and m.report()["saved"] == 2.0
    os.remove(fans.FANS_SESSION_FILE)
    ticks(m)
    assert fan2()[0] == 5 and m.report() == {"saved": None, "channels": {}}


def test_missing_channel_and_junk_files():
    m = fresh({"otro@x:pwm9": {"mode": "fixed", "fixed": 50}})
    ticks(m, 2)
    assert m.report()["channels"]["otro@x:pwm9"]["state"] == "missing"
    for junk in ([1], "x", 3, {"fans": []}, {"fans": {"a": 1}}):
        fans.save_json(fans.FANS_SESSION_FILE, junk)
        m.reload()
        ticks(m)
        assert m.report()["channels"] == {}


def test_validation():
    fresh()
    chans, srcs = fans.channels(), fans.sources()
    good = curve()[FAN2]
    assert fans.validate({FAN2: good | {"extra": 1}}, chans, srcs) == {FAN2: good}
    bad = [{"mode": "x"}, {"mode": "fixed", "fixed": 5}, {"mode": "fixed", "fixed": True}, {"mode": "fixed", "fixed": 50.5},
           good | {"source": "/etc/shadow"}, good | {"source": None}, good | {"hysteresis": 99}, good | {"curve": "ab"},
           good | {"curve": [[40, 50]]}, good | {"curve": [[40, 50], [40, 60]]}, good | {"curve": [[40, 60], [50, 50]]},
           good | {"curve": [[40, 0], [50, 50]]}, good | {"curve": [[40, 50], [500, 60]]}, good | {"curve": [1, 2]}, 7]
    for c in bad:
        try:
            fans.validate({FAN2: c}, chans, srcs)
        except ValidationError:
            continue
        raise AssertionError(f"aceptado: {c}")
    try:
        fans.validate({"../../x": good}, chans, srcs)
    except ValidationError:
        return
    raise AssertionError("ventilador inventado aceptado")


def test_helper_rejects_bad_input():
    code = ("import os, sys; sys.path.insert(0, sys.argv[1])\n"
            "from cpucontrol import helper\n"
            "os.geteuid = lambda: 0\n"
            "helper._ensure_running = lambda: sys.exit('no debía llegar al servicio')\n"
            "helper.main(['fans'])\n")
    for text in ("", "[]", '{"fans": 1}', '{"fans": {"x": {"mode": "fixed", "fixed": 50}}}', '{"fans": {}, "boot": 1}'):
        out = subprocess.run([sys.executable, "-c", code, os.path.dirname(HERE)], input=text, capture_output=True,
                             text=True, check=False)
        assert out.returncode == 1 and json.loads(out.stdout)["ok"] is False, (text, out)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("✓", name)
    print("OK")
