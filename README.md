# Bed lift remote

Phone remote for the Sleeping Duck Indestruct Bed **Auto Sheet Refresh** lift, which uses a LINAK BLE2LIN002 Bluetooth adapter.

**Open it:** https://smidds88.github.io/bed-lift/

- **iPhone:** open the link in the free **Bluefy** browser (Safari can't use Bluetooth).
- **Android / computer:** Chrome or Edge.

## First use
1. Unplug the adapter from the control box and plug it back in. The blue LED flashes for 3 minutes (pairing mode).
2. Tap **Connect** and choose **BLE2LIN ####**.
3. Find the lift's motor channel: pick a channel and give **Raise** a short hold until the mattress lifts. The page remembers it.

The bed only moves while a button is held, and every movement stops after 20 seconds.

## Files
- `index.html`: the web remote (Web Bluetooth).
- `bed_lift.py`: command-line version for a laptop (`pip install bleak`).

Protocol: LINAK Bed Control. Write `[opcode, 0x00]` to characteristic `99fa0002-338a-1024-8a49-009c0215f78a`, repeat every 100 ms while moving, and send `FF 00` to stop.
