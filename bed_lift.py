#!/usr/bin/env python3
"""
bed_lift.py - Bluetooth controller for a Sleeping Duck Indestruct Bed
Auto Sheet Refresh, which uses a LINAK BLE2LIN002 Bluetooth adapter.

Requires Python 3.9+ and a computer with Bluetooth:
    pip install bleak

Usage
    python bed_lift.py scan                 # find the adapter's address
    python bed_lift.py probe  [-a ADDR]     # find which motor channel is the lift
    python bed_lift.py up     [-a ADDR] [-c CH] [-t SECONDS]
    python bed_lift.py down   [-a ADDR] [-c CH] [-t SECONDS]
    python bed_lift.py stop   [-a ADDR]
    python bed_lift.py remote [-a ADDR] [-c CH]   # keyboard: hold U / D, Q quits

Safety
  * The motor only runs while this program keeps sending the command
    (LINAK's "dead-man" behaviour): stop the program and the bed stops.
  * Every movement is capped at MAX_RUN seconds and always ends with STOP.
  * Ctrl+C at any time sends STOP.
  * Keep people, pets and hands clear of the frame while it moves.

Protocol (LINAK Bed Control, as reverse-engineered by the Home Assistant
community: github.com/kristofferR/ha_smartbed docs/beds/linak.md)
  Service 99fa0001-..., write [opcode, 0x00] to characteristic 99fa0002-...
  Repeat the command every ~100 ms while moving, then send FF 00 to stop.
"""

import argparse
import asyncio
import sys
import time

from bleak import BleakClient, BleakScanner

SERVICE = "99fa0001-338a-1024-8a49-009c0215f78a"
CONTROL = "99fa0002-338a-1024-8a49-009c0215f78a"
LEGACY_NOTIFY = "99fa0003-338a-1024-8a49-009c0215f78a"

STOP = bytes([0xFF, 0x00])
WAKE = bytes([0xFE, 0x00])
REPEAT_S = 0.1     # resend interval while moving
MAX_RUN = 20.0     # hard cap for any single movement, seconds

# channel name -> (down opcode, up opcode)
CHANNELS = {
    "lift": (0x46, 0x47),   # desk-style command, as sent by the BP10BL remote
    "head": (0x02, 0x03),
    "feet": (0x04, 0x05),
    "base": (0x06, 0x07),
    "legs": (0x08, 0x09),
    "back": (0x0A, 0x0B),
    "all":  (0x00, 0x01),   # 0x00 = "flat / all down"
}
DEFAULT_CHANNEL = "lift"


def cmd(opcode):
    return bytes([opcode, 0x00])


# ---------------------------------------------------------------- discovery
async def scan(timeout=10):
    print(f"Scanning {timeout}s for LINAK adapters...")
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    hits = []
    for addr, (dev, adv) in found.items():
        name = dev.name or adv.local_name or ""
        uuids = [u.lower() for u in adv.service_uuids]
        linak = SERVICE in uuids or any(u.startswith("99fa") for u in uuids)
        if linak or any(k in name.lower() for k in ("bed", "linak", "ble2lin")):
            hits.append((addr, name, adv.rssi, linak))
    if not hits:
        print("No adapter found. Make sure the bed is powered, the original "
              "remote isn't mid-use, and no phone app is connected to it.\n"
              "If it still doesn't show, put the adapter in pairing mode "
              "(see its manual) and scan again.")
    for addr, name, rssi, linak in sorted(hits, key=lambda h: -h[2]):
        tag = "LINAK service" if linak else "name match"
        print(f"  {addr}  '{name}'  rssi={rssi}  ({tag})")
    return hits


async def resolve_address(addr):
    if addr:
        return addr
    hits = await scan(8)
    if len(hits) == 1:
        return hits[0][0]
    sys.exit("Pass the adapter's address with -a (see list above).")


# ---------------------------------------------------------------- the bed
class Bed:
    def __init__(self, address, pair=False):
        self.address = address
        self.pair = pair
        self.client = None

    async def __aenter__(self):
        print(f"Connecting to {self.address}...")
        self.client = BleakClient(self.address, timeout=20)
        await self.client.connect()
        if self.pair:
            try:
                await self.client.pair()
            except Exception as e:
                print(f"  (pair skipped: {e})")
        # Some adapter firmware only accepts commands once this is subscribed.
        try:
            await self.client.start_notify(LEGACY_NOTIFY, lambda *_: None)
        except Exception:
            pass
        await self._write(WAKE)
        print("Connected.")
        return self

    async def __aexit__(self, *exc):
        try:
            await self.stop()
        finally:
            await self.client.disconnect()

    async def _write(self, data):
        await self.client.write_gatt_char(CONTROL, data, response=True)

    async def stop(self):
        for _ in range(2):              # send twice, it's the safety command
            await self._write(STOP)
            await asyncio.sleep(0.05)

    async def move(self, opcode, seconds, should_continue=None):
        """Repeat opcode for up to `seconds` (capped), then STOP."""
        seconds = min(seconds, MAX_RUN)
        end = time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                if should_continue and not should_continue():
                    break
                await self._write(cmd(opcode))
                await asyncio.sleep(REPEAT_S)
        finally:
            await self.stop()


# ---------------------------------------------------------------- commands
async def do_probe(bed):
    print("\nProbe: each channel is pulsed UP for 1.5 s, then back DOWN.\n"
          "Watch the bed and note which one lifts the mattress.\n")
    for name, (down, up) in CHANNELS.items():
        if name == "all":
            continue
        input(f"Press Enter to test '{name}' (Ctrl+C to abort)...")
        await bed.move(up, 1.5)
        await asyncio.sleep(0.5)
        await bed.move(down, 1.5)
        ans = input(f"  Did '{name}' move the lift? [y/N] ").strip().lower()
        if ans == "y":
            print(f"\nUse:  -c {name}   (or set DEFAULT_CHANNEL = '{name}')")
            return
    print("\nNone of the single channels moved it. Try:  up -c all -t 2")


async def do_remote(bed, channel):
    """Hold-to-move keyboard remote: U = up, D = down, Q = quit."""
    down, up = CHANNELS[channel]
    print(f"\nRemote on channel '{channel}'. Hold U to raise, D to lower, "
          f"Q to quit. Movement stops ~0.3 s after you let go.")
    state = {"key": None, "t": 0.0}

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def on_key(k):
        k = k.lower()
        if k == "q":
            loop.call_soon_threadsafe(stop_event.set)
        elif k in ("u", "d"):
            state["key"], state["t"] = k, time.monotonic()

    reader = KeyReader(on_key)
    reader.start()
    try:
        started = None
        while not stop_event.is_set():
            held = state["key"] and time.monotonic() - state["t"] < 0.3
            if held:
                started = started or time.monotonic()
                if time.monotonic() - started > MAX_RUN:
                    print("\nMax run time reached, stopping.")
                    await bed.stop()
                    state["key"] = None
                    started = None
                    continue
                await bed._write(cmd(up if state["key"] == "u" else down))
            elif started:
                await bed.stop()
                started = None
            await asyncio.sleep(REPEAT_S)
    finally:
        reader.stop()


class KeyReader:
    """Reads single keypresses without Enter (Windows, macOS, Linux).
    Key auto-repeat from holding a key is what keeps the motor running."""

    def __init__(self, callback):
        import threading
        self.callback = callback
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.running = False

    def _run(self):
        if sys.platform == "win32":
            import msvcrt
            while self.running:
                if msvcrt.kbhit():
                    self.callback(msvcrt.getwch())
                else:
                    time.sleep(0.01)
        else:
            import select
            import termios
            import tty
            fd = sys.stdin.fileno()
            old = termios.tcgetattr(fd)
            try:
                tty.setcbreak(fd)
                while self.running:
                    r, _, _ = select.select([sys.stdin], [], [], 0.05)
                    if r:
                        self.callback(sys.stdin.read(1))
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)


# ---------------------------------------------------------------- main
async def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["scan", "probe", "up", "down", "stop", "remote"])
    p.add_argument("-a", "--address", help="adapter address (from `scan`)")
    p.add_argument("-c", "--channel", default=DEFAULT_CHANNEL, choices=CHANNELS)
    p.add_argument("-t", "--time", type=float, default=10.0,
                   help=f"seconds to move for up/down (max {MAX_RUN:g})")
    p.add_argument("--pair", action="store_true",
                   help="request OS-level pairing on connect")
    args = p.parse_args()

    if args.action == "scan":
        await scan()
        return

    address = await resolve_address(args.address)
    async with Bed(address, pair=args.pair) as bed:
        down, up = CHANNELS[args.channel]
        if args.action == "probe":
            await do_probe(bed)
        elif args.action == "up":
            print(f"Raising ({args.channel}) for {min(args.time, MAX_RUN):g}s, Ctrl+C stops")
            await bed.move(up, args.time)
        elif args.action == "down":
            print(f"Lowering ({args.channel}) for {min(args.time, MAX_RUN):g}s, Ctrl+C stops")
            await bed.move(down, args.time)
        elif args.action == "stop":
            await bed.stop()
        elif args.action == "remote":
            await do_remote(bed, args.channel)
    print("Done (bed stopped).")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        # The Bed context manager has already sent STOP while unwinding.
        print("\nInterrupted, bed stopped.")
