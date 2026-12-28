"""Detección automática en equipos simulados con física: cada uno con otro chip, otro orden y otro disipador.

Uso: python3 tests/test_fan_detect.py   (el tiempo es simulado: tarda segundos; no toca el hardware)
"""
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import fake

SYSROOT = tempfile.mkdtemp(prefix="cpuc-detect-")
os.environ["CPU_CONTROL_SYSROOT"] = SYSROOT

from cpucontrol import fan_names, fan_test, fans

BOARD = "/sys/class/hwmon/hwmon3"
loads = []
fan_test.FanTest._start_load = lambda self: loads.append(1)
fan_test.FanTest._stop_load = lambda self: loads.clear()


class Machine:
    """wiring: {pwm: (medidor de rpm, °C que añade al procesador si baja del 70 al 35 % con carga)}"""

    def __init__(self, chip, wiring, load_temp=68.0, lazy=()):
        fake.build(SYSROOT, "5950x")
        fake.w(SYSROOT, f"{BOARD}/name", chip)
        for path in (fans.FANS_SESSION_FILE, fans.FANS_BOOT_FILE, fans.FANS_ORIGINAL_FILE, fans.FANS_TEST_FILE):
            if os.path.exists(path):
                os.remove(path)
        self.wiring, self.load_temp = wiring, load_temp
        self.lazy, self.turning = lazy, dict.fromkeys(wiring, True) | dict.fromkeys(lazy, False)
        self.rnd = random.Random(7)  # noqa: S311
        self.speed = dict.fromkeys(wiring, 70.0)
        self.temp, self.drift = 45.0, 0.0
        loads.clear()
        self.m = fans.FanManager(90, lambda _m: None)
        self.second()

    def second(self):
        for n in range(1, 7):
            fake.w(SYSROOT, f"{BOARD}/fan{n}_input", 0)
        target = self.load_temp if loads else 42.0
        self.drift += 0.004
        for n, (tach, heat) in self.wiring.items():
            self.speed[n] += (fans.read_int(f"{BOARD}/pwm{n}") * 100 / 255 - self.speed[n]) * 0.45
            if n in self.lazy:   # arranca al 90 % y se para por debajo del 50 %
                self.turning[n] = self.speed[n] >= (50 if self.turning[n] else 90)
            rpm = 18 * self.speed[n] * self.rnd.uniform(0.97, 1.03) if self.turning[n] else 0
            fake.w(SYSROOT, f"{BOARD}/fan{tach}_input", round(rpm))
            target += heat * (70 - self.speed[n]) / 35 * (1 if loads else 0.15)
        self.temp += (target + self.drift - self.temp) * 0.12
        fake.w(SYSROOT, "/sys/class/hwmon/hwmon2/temp1_input", round((self.temp + self.rnd.uniform(-0.8, 0.8)) * 1000))

    def detect(self, limit=1000):
        fans.save_json(fans.FANS_TEST_FILE, {"saved": 5.0})
        for _ in range(limit):
            self.m.tick()
            self.second()
            if self.m.test.done:
                break
        report = self.m.report()["test"]
        assert report["done"] and not loads, report
        return {int(fid.rsplit("pwm", 1)[1]): r for fid, r in report["result"].items()}, report["error"]

    def owner(self, n):
        ch = next(c for c in fans.channels().values() if c.index == n)
        return fan_names.identify(ch, {}, None, self.m.report()["test"]["result"][ch.id])

    def enable(self, n):
        return fans.read_int(f"{BOARD}/pwm{n}_enable")


def test_usual_board():
    pc = Machine("nct6795", {2: (2, 11.0), 3: (3, 1.2), 5: (5, 0.7)})
    result, error = pc.detect()
    assert error is None
    assert {n: r["tach"] for n, r in result.items()} == {1: None, 2: 2, 3: 3, 4: None, 5: 5, 6: None}
    assert {n: r["cpu"] for n, r in result.items() if r["tach"]} == {2: True, 3: False, 5: False}
    assert all(pc.enable(n) == 5 for n in range(1, 7))   # todo vuelve a la BIOS


def test_crossed_wires_and_unusual_order():
    """La CPU en la salida 4 y los medidores cambiados: el orden del chip habría fallado."""
    pc = Machine("it8688", {1: (3, 1.0), 4: (1, 8.0)})
    result, _ = pc.detect()
    assert result[1]["tach"] == 3 and result[4]["tach"] == 1
    assert pc.owner(4).owner == "Procesador" and pc.owner(4).why.startswith("medido")
    assert pc.owner(1).owner == "Caja"
    assert pc.owner(2).owner is None and "no respondió" in pc.owner(2).why


def test_fan_that_needs_a_push():
    """Los pequeños pueden estar parados con la BIOS y arrancar solo cerca del máximo."""
    result, _ = Machine("nct6795", {2: (2, 9.0), 6: (6, 0.3)}, lazy=(6,)).detect()
    assert result[6]["tach"] == 6 and result[6]["cpu"] is False and result[2]["cpu"]


def test_heatsink_with_two_fans():
    result, _ = Machine("nct6799", {2: (2, 6.0), 4: (4, 5.0), 1: (1, 0.8)}).detect()
    assert result[2]["cpu"] and result[4]["cpu"] and result[1]["cpu"] is False


def test_nothing_stands_out():
    """Líquida o pasiva: no se inventa un dueño."""
    pc = Machine("nct6799", {1: (1, 0.6), 3: (3, 0.9)})
    result, _ = pc.detect()
    assert result[1]["cpu"] is None and result[3]["cpu"] is None
    assert "probable" in pc.owner(3).why


def test_cpu_that_runs_at_its_limit():
    """Un Zen 4 llega a su límite con carga: se para la carga y se conserva lo que ya se sabe."""
    pc = Machine("nct6799", {2: (2, 9.0), 3: (3, 1.0)}, load_temp=95.0)
    result, error = pc.detect()
    assert "calienta" in error and result[2]["tach"] == 2 and result[2]["cpu"] is None
    assert pc.enable(2) == 5


def test_stop_and_keep_curves():
    pc = Machine("nct6795", {2: (2, 9.0), 3: (3, 1.0)})
    fid = next(f for f in fans.channels() if f.endswith("pwm2"))
    fans.save_json(fans.FANS_SESSION_FILE, {"fans": {fid: {"mode": "fixed", "fixed": 55, "tach": 2}}, "saved": 1.0})
    pc.m.tick()
    fans.save_json(fans.FANS_TEST_FILE, {"saved": 6.0})
    for _ in range(12):
        pc.m.tick()
        pc.second()
    assert pc.enable(3) == 1 and fans.channels()[fid].percent == 100
    fans.save_json(fans.FANS_TEST_FILE, {"stop": True})
    pc.m.tick()
    assert pc.m.report()["test"]["error"] == "detenida"
    assert pc.enable(3) == 5 and pc.enable(2) == 1 and fans.channels()[fid].percent == 55
    pc.m.release_all()
    assert pc.enable(2) == 5


def test_service_dies_in_the_middle():
    pc = Machine("nct6795", {2: (2, 9.0)})
    fans.save_json(fans.FANS_TEST_FILE, {"saved": 6.0})
    pc.m.tick()
    assert pc.enable(2) == 1 and not os.path.exists(fans.FANS_TEST_FILE)
    fans.FanManager(95, lambda _m: None).release_all()
    assert all(pc.enable(n) == 5 for n in range(1, 7))


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("✓", name)
    print("OK")
