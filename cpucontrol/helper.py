"""Helper privilegiado: la interfaz lo ejecuta con `pkexec` (polkit pide la contraseña).

  cpu-control-helper apply  < {"profile": {...}, "boot": true|false}
  cpu-control-helper reset
  cpu-control-helper fans         < {"fans": {...}, "boot": true|false}
  cpu-control-helper fans-reset
  cpu-control-helper fans-test start|stop
  cpu-control-helper experimental on|off
  cpu-control-helper start

Valida contra los límites que el servicio midió en el hardware, guarda el perfil y pide
al servicio que lo aplique; espera el resultado y lo devuelve en JSON.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
from typing import NoReturn

from . import fans
from .i18n import es
from .paths import (BOOT_FILE, ETC_DIR, FANS_BOOT_FILE, FANS_SESSION_FILE, FANS_TEST_FILE, SESSION_FILE, SETTINGS_FILE,
                    STATUS_FILE, TELEMETRY_FILE, load_json)
from .profile import Profile, ValidationError, validate

SERVICE = "cpu-control.service"
MAX_INPUT = 64 * 1024


def _out(obj, code=0) -> NoReturn:
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(code)


def _die(msg) -> NoReturn:
    _out({"ok": False, "error": msg}, 1)


def _systemctl(*args) -> int:
    return subprocess.run(["/usr/bin/systemctl", *args], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False).returncode


def _status() -> dict:
    try:
        with open(STATUS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _ensure_running() -> dict:
    st = _status()
    if st and time.time() - st.get("time", 0) < 600 and _systemctl("is-active", "--quiet", SERVICE) == 0:
        return st
    _systemctl("start", SERVICE)
    for _ in range(50):
        time.sleep(0.2)
        st = _status()
        if st and _systemctl("is-active", "--quiet", SERVICE) == 0:
            return st
    _die(es("El servicio cpu-control no arrancó. Revisa: journalctl -u cpu-control"))


def _write(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _remove(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def _reload_and_wait(t0: float) -> dict:
    _systemctl("reload-or-restart", SERVICE)
    for _ in range(100):
        time.sleep(0.15)
        st = _status()
        if st.get("active", {}).get("time", 0) >= t0:
            return st
    _die(es("El servicio no respondió a tiempo. Revisa: journalctl -u cpu-control"))


def _read_input() -> bytes:
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        _die(es("Entrada demasiado grande"))
    return raw


def cmd_apply() -> None:
    raw = _read_input()
    try:
        req = json.loads(raw)
        prof = Profile.from_dict(req["profile"])
        boot = req.get("boot", False)
        if not isinstance(boot, bool):
            raise TypeError
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        _die(es("JSON inválido"))
    st = _ensure_running()
    try:
        prof = validate(prof, st.get("limits", {}))
    except ValidationError as e:
        _die(str(e))
    t0 = time.time()
    data = {"profile": prof.to_dict(), "saved": t0}
    if boot:
        _write(BOOT_FILE, data)
        _remove(SESSION_FILE)
    else:
        _write(SESSION_FILE, data)
        _remove(BOOT_FILE)
    st = _reload_and_wait(t0)
    _out({"ok": True, "results": st.get("active", {}).get("results", [])})


def cmd_reset() -> None:
    _ensure_running()
    t0 = time.time()
    _remove(SESSION_FILE)
    _remove(BOOT_FILE)
    st = _reload_and_wait(t0)
    _out({"ok": True, "results": st.get("active", {}).get("results", [])})


def _wait_fans(saved: float | None) -> dict:
    """El servicio vigila los archivos de ventiladores: aquí solo se espera a que cargue el nuevo."""
    for _ in range(60):
        time.sleep(0.15)
        report = load_json(TELEMETRY_FILE, {}).get("fans") or {}
        if "saved" in report and report["saved"] == saved:
            return report
    _die(es("El servicio no respondió a tiempo. Revisa: journalctl -u cpu-control"))


def cmd_fans() -> None:
    try:
        req = json.loads(_read_input())
        boot = req.get("boot", False)
        if not isinstance(boot, bool):
            raise TypeError
        config = fans.validate(req["fans"], fans.channels(), fans.sources())
    except ValidationError as e:
        _die(str(e))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        _die(es("JSON inválido"))
    if not config:
        cmd_fans_reset()
    _ensure_running()
    t0 = time.time()
    target, other = (FANS_BOOT_FILE, FANS_SESSION_FILE) if boot else (FANS_SESSION_FILE, FANS_BOOT_FILE)
    _write(target, {"fans": config, "saved": t0})
    _remove(other)
    report = _wait_fans(t0)
    bad = [c["msg"] for c in report["channels"].values() if c["state"] in ("error", "missing")]
    if bad:
        _die("; ".join(bad))
    _out({"ok": True})


def cmd_fans_reset() -> NoReturn:
    _ensure_running()
    _remove(FANS_SESSION_FILE)
    _remove(FANS_BOOT_FILE)
    _wait_fans(None)
    _out({"ok": True})


def cmd_fans_test(start: bool) -> None:
    """La prueba la hace el servicio y dura minutos: aquí solo se espera a que empiece o pare."""
    if start and not fans.channels():
        _die(es("No hay ventiladores controlables"))
    _ensure_running()
    t0 = time.time()
    _write(FANS_TEST_FILE, {"saved": t0} if start else {"stop": True})
    for _ in range(60):
        time.sleep(0.15)
        test = (load_json(TELEMETRY_FILE, {}).get("fans") or {}).get("test") or {}
        if (test.get("id") == t0) if start else test.get("done", True):
            _out({"ok": True})
    _die(es("Ya hay una detección en marcha o el servicio no respondió"))


def cmd_experimental(on: bool) -> None:
    try:
        with open(SETTINGS_FILE) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s["experimental"] = on
    os.makedirs(ETC_DIR, mode=0o755, exist_ok=True)
    _write(SETTINGS_FILE, s)
    # Reiniciar para recalcular las funciones disponibles
    _systemctl("restart", SERVICE)
    _out({"ok": True})


def cmd_start() -> None:
    _systemctl("enable", SERVICE)
    _ensure_running()
    _out({"ok": True})


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() != 0:
        _die(es("Debe ejecutarse como root (vía pkexec)"))
    os.umask(0o022)   # pkexec hereda la del usuario y la interfaz debe poder leer los archivos
    if not argv:
        _die(es("Falta el comando"))
    cmd = argv[0]
    if cmd == "apply":
        cmd_apply()
    elif cmd == "reset":
        cmd_reset()
    elif cmd == "fans":
        cmd_fans()
    elif cmd == "fans-reset":
        cmd_fans_reset()
    elif cmd == "fans-test" and len(argv) == 2 and argv[1] in ("start", "stop"):
        cmd_fans_test(argv[1] == "start")
    elif cmd == "experimental" and len(argv) == 2 and argv[1] in ("on", "off"):
        cmd_experimental(argv[1] == "on")
    elif cmd == "start":
        cmd_start()
    else:
        _die(es("Comando desconocido"))


if __name__ == "__main__":
    main()
