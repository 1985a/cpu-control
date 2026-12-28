"""Datos malintencionados o dañados y fallos del hardware: el helper los rechaza y el servicio no se cae.

Uso: python3 tests/test_robustness.py   (equipo simulado en una carpeta temporal; no toca el hardware)
"""
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import fake

KEY = "5950x"
SYSROOT = tempfile.mkdtemp(prefix="cpuc-robust-")
os.environ["CPU_CONTROL_SYSROOT"] = SYSROOT
fake.build(SYSROOT, KEY, smu=True)

from cpucontrol import daemon as dmod, smu as smumod, stability
from cpucontrol.profile import Profile, validate

fs = fake.FakeSmu(KEY)
dmod.Smu = lambda: fs


def apply_saved(d, profile) -> list[dict]:
    """Lo que hace el servicio al arrancar o recargar con ese perfil guardado."""
    dmod._save(dmod.SESSION_FILE, {"profile": profile})
    d.apply_configured("prueba")
    return d.active["results"]


def rejected(profile: dict, lim: dict) -> bool:
    try:
        validate(Profile.from_dict(profile), lim)
    except (ValueError, TypeError, OverflowError):
        return True
    return False


def test_bad_profiles():
    d = dmod.Daemon()
    lim = d.limits()
    base = {"name": "x", "mode": "pbo"}
    bad = [{"tctl": math.nan}, {"tctl": math.inf}, {"ppt": math.nan}, {"ppt": 10 ** 400}, {"ppt": "120"}, {"ppt": True},
           {"epp": ["power"]}, {"epp": "power\n"}, {"governor": "../x"}, {"co_mode": "all", "co_all": -5.5},
           {"co_mode": "per_core", "co_cores": [math.inf] * 16}, {"mode": ["pbo"]}, {"boost": 1},
           {"name": "x\nJan 1 root: falso"}, {"name": "\x1b[2J"}, {"name": 7}]
    for extra in bad:
        assert rejected(base | extra, lim), f"aceptado: {extra}"
        results = apply_saved(d, base | extra)
        assert results and not results[0]["ok"], (extra, results)
    for junk in ([1], "x", None, 3):
        assert not apply_saved(d, junk)[0]["ok"], junk


def test_whole_floats_are_integers():
    d = dmod.Daemon()
    results = apply_saved(d, {"name": "x", "mode": "pbo", "co_mode": "all", "co_all": -5.0, "tctl": 85.0})
    assert all(r["ok"] for r in results), results
    assert fs.co == [-5] * 16


def test_stock_profile_drops_unchecked_fields():
    p = validate(Profile.from_dict({"name": "x", "mode": "stock", "ppt": {"a": [1]}}), {})
    assert p.to_dict() == Profile(name="x", mode="stock").to_dict()


def test_failed_restore_is_retried():
    d = dmod.Daemon()
    d.restore()
    d.apply(Profile(name="x", mode="pbo", ppt=120, tctl=80))
    real, fs.send = fs.send, lambda *_: smumod.Result(0xFC, (0,) * 6)
    try:
        assert not d.restore()[0]["ok"]
    finally:
        fs.send = real
    assert set(d.touched) == {"ppt", "tctl"}, d.touched
    assert all(r["ok"] for r in d.restore())
    assert fs.limits["ppt"] == fake.PRESETS[KEY]["stock"]["ppt"] and d.touched == {}


def test_reset_returns_to_what_the_system_had():
    """Otro servicio (power-profiles-daemon) cambia el gobernador después de arrancar el nuestro."""
    d = dmod.Daemon()
    d.restore()
    gov = f"{dmod.cpufreq.policies()[0]}/scaling_governor"
    original = dmod.read(gov)
    other = "performance" if original != "performance" else "powersave"
    try:
        dmod.cpufreq.apply(governor=other)
        d.apply(Profile(name="x", mode="pbo", governor=original))
        d.apply(Profile(name="y", mode="pbo", governor=original, epp="power"))   # el segundo perfil no lo olvida
        dmod.Daemon().restore()                                                  # ni reiniciar el servicio
        assert dmod.read(gov) == other, dmod.read(gov)
    finally:
        dmod.cpufreq.apply(governor=original)


def test_module_error_is_a_result():
    os.makedirs(SYSROOT + smumod.SMU_DIR + "/rsmu_cmd")   # abrirlo para escribir da OSError
    r = smumod.Smu().send("rsmu", 1)
    assert not r.ok and r.text == "error de acceso a ryzen_smu", r


def test_reload_while_starting():
    """Una recarga (SIGHUP) mientras el servicio detecta el hardware no debe matarlo."""
    code = ("import os, sys, time; sys.path[:0] = sys.argv[1:3]\n"
            "import fake\n"
            "from cpucontrol import daemon, system\n"
            "daemon.Smu = lambda: fake.FakeSmu('5950x'); os.geteuid = lambda: 0\n"
            "real = system.detect\n"
            "def slow():\n    print('detectando', flush=True); time.sleep(0.5); return real()\n"
            "system.detect = slow\n"
            "daemon.main()\n")
    proc = subprocess.Popen([sys.executable, "-c", code, os.path.dirname(HERE), HERE], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "detectando"
        proc.send_signal(signal.SIGHUP)
        time.sleep(1.5)
        assert proc.poll() is None, f"el servicio murió con {proc.returncode}"
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(5) == 0
    finally:
        proc.kill()
        proc.stdout.close()


def test_helper_rejects_bad_input():
    code = ("import os, sys; sys.path.insert(0, sys.argv[1])\n"
            "from cpucontrol import helper\n"
            "os.geteuid = lambda: 0\n"
            "helper._ensure_running = lambda: sys.exit('no debía llegar al servicio')\n"
            "helper.main(['apply'])\n")
    for text in ("", "[]", "{", "[" * 60000, '{"profile": 1}', '{"profile": {"co_cores": [Infinity]}}',
                 '{"profile": {}, "boot": "si"}', " " * 70000):
        out = subprocess.run([sys.executable, "-c", code, os.path.dirname(HERE)], input=text, capture_output=True,
                             text=True, check=False)
        assert out.returncode == 1 and json.loads(out.stdout)["ok"] is False, (text[:40], out)


def test_stress_dies_with_the_window():
    os.environ.pop("CPU_CONTROL_FAKE_STRESS", None)
    real = stability.shutil.which
    stability.shutil.which = lambda name: f"/usr/bin/{name}"
    try:
        cmd = stability.stress_command(60)
    finally:
        stability.shutil.which = real
    assert cmd[:5] == ["/usr/bin/setpriv", "--pdeathsig", "TERM", "--", "/usr/bin/stress-ng"], cmd


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("✓", name)
    print("OK")
