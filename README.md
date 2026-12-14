# Bed lift remote

Phone remote for the Sleeping Duck Indestruct Bed **Auto Sheet Refresh** lift, which uses a LINAK BLE2LIN002 Bluetooth adapter.

**Open it:** https://smidds88.github.io/bed-lift/

- **iPhone:** open the link in the free **Bluefy** browser (Safari can't use Bluetooth).
- **Android / computer:** Chrome or Edge.

## First use
1. Unplug the adapter from the control box and plug it back in. The blue LED flashes for 3 minutes (pairing mode).
2. Tap **Connect** and choose **BLE2LIN 2675** (the only device the picker shows).
3. Hold **Raise** / **Lower** to adjust, or tap **All the way up** / **All the way down** (tap **Stop** to halt).

The bed's hub is a desk-style LINAK controller (it pairs with a BP10BL remote), so the page moves it by writing a target height to the reference input `99fa0031` every 400 ms, the way LINAK desk controllers do. Raise/Lower move only while held; every movement stops after 20 seconds.

## Files
- `index.html`: the web remote (Web Bluetooth).
- `bed_lift.py`: command-line version for a laptop (`pip install bleak`).

Protocol: wake `FE 00` and stop `FF 00` on `99fa0002`; target height (uint16 LE) on `99fa0031`; height/speed from `99fa0021`.
