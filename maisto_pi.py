#!/usr/bin/env python3
"""Drive a Maisto Tech Bluetooth car from a Raspberry Pi Zero W
with a PS5 controller or a keyboard, without a phone.

Install (once):    sudo python3 maisto_pi.py --install
Headlight test:    sudo python3 maisto_pi.py --test     (the car does not move)
Run manually:      sudo python3 maisto_pi.py
Disable at boot:   sudo systemctl disable --now maisto-pi

CONTROLLER                          KEYBOARD
  R2 = forward, L2 = reverse          up / down or W / S
  left stick or D-pad = steer         left / right or A / D
  Cross = headlights                  space = headlights
  OPTIONS = speed level (1-2-3)       1, 2, 3 = speed level

Key presses are only used to drive the car. They are never stored or sent elsewhere.
Bluetooth protocol: github.com/jiacheng-fu/maisto-ble-car (MIT, Brian Fu)
"""
import asyncio
import os
import shutil
import signal
import subprocess
import sys

WRITE = "0000ae03-0000-1000-8000-00805f9b34fb"
SERVICE = "0000ae30-0000-1000-8000-00805f9b34fb"
NEUTRAL, LIGHT, PERIOD = 0x80, 0x40, 0.04
SPEEDS = {1: 0x28, 2: 0x50, 3: 0x7F}   # maximum throttle, as an offset from neutral
START_SPEED = 1                        # start slow
DEADZONE = 0.08                        # trigger dead zone
STEER_AT = 0.4                         # stick travel needed before steering


def packet(steer=0, throttle=0, lights=False):
    s, t, f = NEUTRAL + 0x7F * steer, NEUTRAL + throttle, LIGHT if lights else 0
    return bytes([0x66, s, NEUTRAL, t, NEUTRAL, f, s ^ t ^ f, 0x99])


class Controls:
    """Combined state of all connected input devices."""

    def __init__(self):
        self.devices = {}      # path -> (device, axis ranges, state)
        self.lights = False
        self.speed = START_SPEED

    def add(self, path, dev, e):
        caps = dev.capabilities(absinfo=True)
        keys = set(caps.get(e.EV_KEY, []))
        axes = {c: (i.min, i.max) for c, i in caps.get(e.EV_ABS, [])}
        # The controller's motion sensor is a separate device without buttons: skip it.
        pad = e.BTN_SOUTH in keys and {e.ABS_X, e.ABS_Z, e.ABS_RZ} <= set(axes)
        keyboard = {e.KEY_UP, e.KEY_LEFT, e.KEY_SPACE} <= keys
        if not (pad or keyboard):
            return False
        self.devices[path] = (dev, axes if pad else {}, {})
        return True

    def remove(self, path):
        self.devices.pop(path, None)   # its state goes too, so the car stops

    def event(self, path, ev, e):
        if path not in self.devices:
            return
        state = self.devices[path][2]
        if ev.type == e.EV_ABS:
            state[("abs", ev.code)] = ev.value
        elif ev.type == e.EV_KEY and ev.value != 2:
            state[ev.code] = ev.value
            if ev.value == 1:
                if ev.code in (e.BTN_SOUTH, e.KEY_SPACE):
                    self.lights = not self.lights
                elif ev.code == e.BTN_START:
                    self.speed = self.speed % 3 + 1
                elif ev.code in (e.KEY_1, e.KEY_2, e.KEY_3):
                    self.speed = {e.KEY_1: 1, e.KEY_2: 2, e.KEY_3: 3}[ev.code]

    def command(self, e):
        """(steering -1/0/1, throttle -1.0..1.0)"""
        steer = gas = 0.0
        for _, axes, st in self.devices.values():
            def on(*codes):
                return any(st.get(c) for c in codes)

            def axis(code):    # 0..1
                lo, hi = axes[code]
                return (st[("abs", code)] - lo) / (hi - lo)

            steer += on(e.KEY_RIGHT, e.KEY_D) - on(e.KEY_LEFT, e.KEY_A)
            gas += on(e.KEY_UP, e.KEY_W) - on(e.KEY_DOWN, e.KEY_S)
            if axes:
                if ("abs", e.ABS_X) in st:
                    steer += axis(e.ABS_X) * 2 - 1
                steer += st.get(("abs", e.ABS_HAT0X), 0)
                for code, sign in ((e.ABS_RZ, 1), (e.ABS_Z, -1)):
                    if ("abs", code) in st:
                        v = axis(code)
                        gas += sign * (v if v > DEADZONE else 0)
        return (steer > STEER_AT) - (steer < -STEER_AT), max(-1.0, min(1.0, gas))

    def packet(self, e):
        steer, gas = self.command(e)
        return packet(steer, round(gas * SPEEDS[self.speed]), self.lights)


async def read_device(ctl, path, dev, e):
    try:
        async for ev in dev.async_read_loop():
            ctl.event(path, ev, e)
    except OSError:
        pass
    finally:
        ctl.remove(path)
        dev.close()
        print("Disconnected:", dev.name, flush=True)


async def watch_inputs(ctl, evdev):
    """Check for new controllers and keyboards every 2 seconds."""
    seen, tasks = set(), set()
    while True:
        now = set(evdev.list_devices())
        for path in sorted(now - seen):
            try:
                dev = evdev.InputDevice(path)
                known = ctl.add(path, dev, evdev.ecodes)
            except OSError:
                now.discard(path)
                continue
            if known:
                print("Connected:", dev.name, flush=True)
                t = asyncio.create_task(read_device(ctl, path, dev, evdev.ecodes))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
            else:
                dev.close()
        seen = now
        await asyncio.sleep(2)


def is_car(device, adv):
    name = adv.local_name or device.name or ""
    return name.startswith(("Maisto", "Macan")) or SERVICE in adv.service_uuids


async def drive(next_packet, stop, seconds=None):
    """Find the car, then send it a command every 40 ms."""
    from bleak import BleakClient, BleakScanner
    print("Looking for the car...", flush=True)
    car = await BleakScanner.find_device_by_filter(is_car, timeout=10)
    if car is None:
        return False
    client = BleakClient(car)
    await client.connect()
    try:
        print("Car connected:", car.name, flush=True)
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds if seconds else None
        try:
            while client.is_connected and not stop.is_set() and (end is None or loop.time() < end):
                await client.write_gatt_char(WRITE, next_packet(), response=False)
                await asyncio.sleep(PERIOD)
        finally:
            # The car keeps following its last command, so stop it explicitly.
            for _ in range(5):
                if client.is_connected:
                    await client.write_gatt_char(WRITE, packet(), response=False)
                    await asyncio.sleep(PERIOD)
    finally:
        try:
            await client.disconnect()
        except EOFError:
            pass    # bleak can raise this on disconnect; the stop command has already been sent
    return True


async def main(test=False):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    if test:
        ok = await drive(lambda: packet(lights=int(loop.time() * 2) % 2 == 0), stop, 5)
        print("Done: did the headlights flash?" if ok else
              "Car not found. Is it switched on? Is the phone app closed?")
        return
    import evdev
    ctl = Controls()
    watcher = asyncio.create_task(watch_inputs(ctl, evdev))
    while not stop.is_set():
        try:
            await drive(lambda: ctl.packet(evdev.ecodes), stop)
        except Exception as err:
            print("Connection lost:", type(err).__name__, err, flush=True)
        try:
            await asyncio.wait_for(stop.wait(), 3)
        except asyncio.TimeoutError:
            pass
    watcher.cancel()


UNIT = """[Unit]
Description=Drive a Maisto Tech Bluetooth car with a gamepad
After=bluetooth.service
Wants=bluetooth.service

[Service]
ExecStart=/usr/bin/python3 /opt/maisto-pi/maisto_pi.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def install():
    def run(*c):
        subprocess.run(c, check=True)
    run("apt-get", "update")
    run("apt-get", "install", "-y", "bluez", "python3-bleak", "python3-evdev")
    subprocess.run(["rfkill", "unblock", "bluetooth"])
    os.makedirs("/opt/maisto-pi", exist_ok=True)
    if os.path.abspath(__file__) != "/opt/maisto-pi/maisto_pi.py":
        shutil.copy(__file__, "/opt/maisto-pi/maisto_pi.py")
    with open("/etc/systemd/system/maisto-pi.service", "w") as f:
        f.write(UNIT)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "maisto-pi")
    print("\nInstalled. It will start automatically at every boot."
          "\nStart now:  sudo systemctl start maisto-pi"
          "\nLog:        journalctl -u maisto-pi -f")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] not in ("--install", "--test"):
        sys.exit(__doc__)
    if os.geteuid() != 0:
        sys.exit("Run with sudo:  sudo python3 maisto_pi.py " + " ".join(args))
    if "--install" in args:
        install()
    else:
        asyncio.run(main(test="--test" in args))
