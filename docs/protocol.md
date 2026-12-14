# Protocol notes

What was measured on a NYXI Hyperion 3 (left and right) with this driver, December 2026. For the
general Switch 2 controller protocol see the projects listed in the README; this file only records
what the driver relies on and what was new.

## Identities and connecting

| | App identity | Game identity |
|---|---|---|
| Name in the advertisement | `NYXI NJ22-L` / `NYXI NJ22-R` | none |
| Manufacturer data | company `0x6C42` | company `0x0553`, product `0x2067` (L) / `0x2066` (R) |
| Services | `ff12`, `d7f010e0-…` (firmware update) | the Joy-Con 2 GATT table |
| Address | one address | a different address, with a Nintendo OUI |

- The game identity advertises after any button press. Its manufacturer data keeps the paired
  console's address in the host field even in SYNC mode; a connection from another host is accepted
  anyway.
- On connection the controller sends an SMP Security Request (bonding, MITM, legacy). Answering
  with Pairing Failed / "pairing not supported" is fine. Answering with a Pairing Request makes it
  stop responding and the link times out.

## Session

All writes are plain ATT on fixed handles, same on both sides:

| Handle | Use |
|---|---|
| `0x0005` | session start: write `01 00` |
| `0x000E` | input report (notify); CCCD `0x000F`; report-rate descriptor `0x0010`: write `85 00` |
| `0x0016` | command (write without response): 17 zero bytes, then the 8-byte header and data |
| `0x001A` | command replies (notify); CCCD `0x001B` |
| `0x001E` | extended replies (notify); CCCD `0x001F` |

A command header is `id 91 01 sub 00 len 00 00`. A reply echoes `id 01 .. sub`. The driver sends
`07/01`, a flash read of `0x13000`, `10/01`, `16/01`, the player LED (`09/07`), feature mask
`0C/02 37`, `11/03`, `0A/08`, `11/01`, feature enable `0C/04 37`, then the report-rate descriptor and
the input CCCD. The whole thing takes about two seconds. The pairing command `0x15` is never sent.

The exchanged MTU is 247. The factory stick calibration read from flash is nominal (centre 2048,
range ±2047) and does not describe the real stick, whose travel is about ±1100 to ±1300 and
asymmetric; the driver uses a fixed travel of 1100.

## Input report

63 bytes. Offsets for the left half; the right half's motion block starts one byte later.

| Offset | Field |
|---|---|
| 0 | counter |
| 1 | power: bits 2..5 battery level 0–9 |
| 2..3 | buttons, little-endian |
| 5..7 | stick, two 12-bit values |
| `0x0E` | motion block length (30) |
| `0x0F` | motion block |

Buttons, by bit. Right: B, A, Y, X, R, ZR, +, stick, Home (8), C (12), SR (14), SL (15).
Left: Down, Right, Left, Up, L, ZL, −, stick, Capture (8), SR (14), SL (15).

### Motion block (30 bytes, type `0x0C`)

| Offset | Field |
|---|---|
| 0..2 | 12-bit sample counter (1.25 ms ticks), 12-bit delta |
| 3 | type, `0x0C` |
| 4..15 | packed orientation quaternion |
| `0x10`, `0x14`, `0x18` | accelerometer x, y, z: int16 in the high half of each 32-bit word, 4096 = 1 g |

**The quaternion.** Bits 0..1 of byte 4 are the index `i` of the component with the largest
magnitude, which is not transmitted. Three 25-bit unsigned fields follow:

```
a = (b5 >> 1) | b6 << 7 | b7 << 15 | (b8 & 3) << 23
b =  b9       | b10 << 8 | b11 << 16 | (b12 & 1) << 24
c = (b12 >> 7) | b13 << 1 | b14 << 9 | b15 << 17
```

Each maps to `[-1, 1]` as `v / 0x1FFFFFF * 2 - 1` and is the **ratio** of a component to the omitted
one, not the component itself. This is visible when the index changes: the fields reach ±1 there,
which a "smallest three" encoding (limited to ±0.707) could not. So: put 1 at position `i`, the three
values at positions `i+1`, `i+2`, `i+3` (mod 4), and normalise.

With the accelerometer taken as (x right, y towards the tail with the sign already flipped as in
joycon2android, z out of the button face), the body-to-world rotation is

```
w = comp[0]    vector = (-comp[1], +comp[2], -comp[3])
```

Checked against gravity: rotating the measured acceleration by this quaternion keeps it fixed over a
recording of rest poses and slow motions (variance 0.013 g², ten times lower than any other
arrangement of order, signs and conjugation).

**Angular rate.** `dq = conj(q_prev) * q_now`, angle `2·atan2(|v|, w)` about `v`, divided by the tick
difference. At rest this reads well under 1 °/s; the controller's estimate has a slow constant drift
(about 0.1–0.2 °/s), which the driver removes by taking the mean as zero whenever the rate stays
under 1.5 °/s for 150 samples.

## Motion frame towards DSU clients

The sensor frame above is left-handed. Dolphin's motion fusion works in a right-handed frame
(x left, y back, z up), so the conversion is a reflection, under which an angular rate picks up an
extra sign. The DSU packet is filled as:

```
accel  X, Y, Z   = -ax, -az, -ay
gyro   pitch     = -gx
       yaw       = +gz
       roll      = +gy
```

This was not derived by argument alone. `tools/simula_dolphin.py` replays Dolphin's
`EmulateIMUCursor` and `ComplementaryFilter` on a recording and, for each of the eight sign
combinations, measures how far the orientation integrated from the gyro alone drifts from the
measured gravity direction. One combination gives 2–3° of error, the others 7–40°. The absolute
direction (which end is the nose, which side is left) cannot be checked offline: a combination can
be perfectly consistent and still be mirrored, which shows up as a stable pointer with both axes
inverted. That last step was confirmed in a game.

To redo the calibration: `touch ~/.cache/nyxi/registra`, hold a few rest poses and make slow
single-axis motions, remove the file, then run `tools/analisi_giro.py` and `tools/simula_dolphin.py`
on `~/.cache/nyxi/movimento.tsv` with a file of step timestamps.
