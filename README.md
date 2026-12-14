# nyxi-hyperion3-linux

An experimental userspace Linux driver for the **NYXI Hyperion 3** (model NJ22), a third-party
Joy-Con 2 for the Nintendo Switch 2, over **Bluetooth LE**.

Out of the box these controllers are found by Linux but send no input: they do not speak HID, and
they ignore the channel that genuine Joy-Con 2s use with a PC. This driver talks to them the way the
console does and exposes:

- **one Xbox-360-style gamepad** made of both halves (or two separate pads, one per half), through
  `uinput`, so it works in anything that understands a standard pad;
- **motion for each half**, through a built-in DSU (cemuhook) server on `127.0.0.1:26760`, with a
  **gyroscope reconstructed from the controller's own orientation estimate** (see below);
- a ready-made **Dolphin profile**: right half = Wii Remote with gyro pointer, left half = Nunchuk;
- optional **commands on the C button**: hold C and press another button to run a program, for example
  a TV remote (volume, power, input, mute) through a SwitchBot hub.

Pressing any button on a half is enough to connect it. No SYNC, no pairing.

> **Status: experimental.** Written and tested in one evening on one pair of controllers, one
> machine (Ubuntu 26.04, kernel 7.0, BlueZ 5.85, a cheap USB Bluetooth 5.3 dongle). It works there:
> menus, PS3 and Wii games, Wii pointer. The install scripts in this repository are a cleaned-up
> version of what was run there and have not been run again from a fresh clone. See
> [Not verified yet](#not-verified-yet).

Code comments and identifiers are mostly in Italian.

## What you need

- A Debian or Ubuntu system with BlueZ, Python 3.14 (the only version tested; the driver needs L2CAP socket addresses with a channel id and address type) and `python3-dbus`, `python3-gi`.
- Write access to `/dev/uinput` (usually: be in the `input` group).
- Docker or Podman, once, to rebuild `bluetoothd` with a one-line patch (explained below).

No pip packages, no kernel module.

## Install

```bash
git clone https://github.com/andgentdev/nyxi-hyperion3-linux
cd nyxi-hyperion3-linux

# 1. Patched Bluetooth daemon (needed, see "Why bluetoothd has to be patched")
bluez/build.sh          # builds in a container, installs nothing
bluez/install.sh        # sudo: installs it next to the original and restarts bluetooth

# 2. Optional but recommended: faster link (about 67 reports/s per half instead of 20)
bluez/fast-interval.sh  # sudo: edits [LE] in /etc/bluetooth/main.conf, keeps a backup

# 3. The driver, for your user
./install.sh
```

Then press a button on each half. The first time, the driver scans for up to half a minute to learn
the two addresses; after that it reconnects in about a second.

```bash
nyxi-modo                       # state: connected halves, report rate, battery level
journalctl --user -u nyxi-driver -f
```

To undo everything: `./uninstall.sh` and `bluez/uninstall.sh`.

### Dolphin (Wii)

With Dolphin closed:

```bash
nyxi-dolphin nyxi               # Wii Remote 1 = NYXI, with motion from the DSU server
nyxi-dolphin standard "Name of your usual pad"   # put the previous mapping back
```

| Wii | NYXI |
|---|---|
| A | A |
| B | ZR, or B |
| 1 / 2 | X / Y |
| + / − / Home | + / − / Home |
| D-pad | the four arrows on the left half |
| Pointer | move the right half; right stick click recentres it |
| Shake | shake the right half, or press R |
| Nunchuk stick, C, Z | left stick, L, ZL |
| Nunchuk motion | move the left half |

Point with the edge that carries R/ZR towards the screen.

### Commands on the C button (optional)

The C button of the right half has no use on a PC, so the driver can turn it into a modifier: while C
is held the gamepad sends nothing to the game, and the buttons you list run a command instead. The pad
stays silent until every button has been released, so nothing leaks into the game when you let go.
This works in the combined ("unito") mode.

It is off unless `~/.config/nyxi/azioni-c.json` exists:

```json
{
  "azioni": {
    "su":   ["~/.local/share/nyxi-hyperion3/tv.py", "vol+"],
    "giu":  ["~/.local/share/nyxi-hyperion3/tv.py", "vol-"],
    "meno": ["~/.local/share/nyxi-hyperion3/tv.py", "power"],
    "ls":   ["~/.local/share/nyxi-hyperion3/tv.py", "tasto", "Mute"]
  },
  "ripeti": ["su", "giu"]
}
```

Keys are the driver's button names (`su`, `giu`, `sinistra`, `destra`, `meno`, `piu`, `ls`, `rs`,
`a`, `b`, `x`, `y`, `l`, `zl`, `r`, `zr`, `home`, `cattura`); values are the command and its
arguments. Buttons listed in `ripeti` repeat while held. Restart the service after editing the file.

`extras/switchbot-tv/tv.py` is a small infrared remote for a TV behind a SwitchBot hub, using the
SwitchBot Cloud API: run `extras/switchbot-tv/set-credentials.sh` once to store your token and secret
(in `~/.config/switchbot/credenziali`, mode 600; never in this repository), then
`tv.py elenco` to check. Power, volume and channel go to the remote of type TV. Any other button has
to be learned on a remote of type "Others" and is sent by its exact name with `tv.py tasto "Name"`:
preset buttons of TV remotes are not reachable through the API. A full example is in
`extras/switchbot-tv/azioni-c.example.json`.

## How it works

- **Two Bluetooth identities.** A half advertises as `NYXI NJ22-L/R` (vendor app and firmware
  updates only, never any input) and, after a button press, as a Joy-Con 2 (Nintendo's company id
  `0x0553`) on a different address. The driver uses the second.
- **The console channel.** The clone copies the Joy-Con 2 GATT table but only answers on the
  per-side command and input characteristics a Switch 2 uses. The driver replays the console's start
  sequence on those. It never sends the pairing command (`0x15`), so the controller stays paired
  with its owner's console.
- **Raw ATT.** BlueZ's GATT discovery is slower than the controller's patience, so the driver opens
  an L2CAP socket on the ATT channel itself and writes to the known handles.
- **Gyro from orientation.** These controllers do not send angular rates on this channel. They do
  send an orientation quaternion, packed in a way that was not documented for this hardware; the
  driver decodes it and differentiates it. Details and the calibration method are in
  [docs/protocol.md](docs/protocol.md).

### Why bluetoothd has to be patched

On every connection the controller sends an SMP Security Request. Starting a real pairing makes it
drop the link, so the kernel's reply "pairing not supported" is the right one, and the controller is
happy with it. But `bluetoothd` reacts to the resulting *authentication failed* event by
disconnecting the device two seconds later, whether or not anyone asked to pair.

[The patch](bluez/0001-device-keep-unpaired-link-on-auth-failure.patch) is one condition: disconnect
only if a pairing was requested from our side or the device was already paired. Devices you have
paired, and pairings you start, behave exactly as before. `bluez/build.sh` rebuilds your
distribution's own bluez source with that change; the result is installed beside the original and
selected by a systemd drop-in, so the packaged binary is never overwritten. After a bluez package
update, run `bluez/build.sh` and `bluez/install.sh` again.

## Files

| Path | What |
|---|---|
| `driver/nyxi_driver.py` | the service: one thread per half, virtual pads, state file |
| `driver/att.py` | minimal ATT client over a raw L2CAP socket |
| `driver/nyxi_report.py` | input report decoding (buttons, stick, accelerometer, quaternion) |
| `driver/nyxi_dsu.py` | DSU server, gyro reconstruction, rest-drift removal |
| `driver/uinput.py` | virtual input devices through `/dev/uinput` ioctls |
| `driver/nyxi_ble.py` | command framing and BlueZ scanning helpers |
| `dolphin/nyxi-dolphin` | writes or restores the Wii Remote 1 profile in Dolphin |
| `extras/switchbot-tv/` | optional TV remote for the C-button actions, with an example configuration |
| `bluez/` | the patch, the container build, install and uninstall |
| `tools/` | scan, GATT dump, a one-shot session test, and the gyro calibration tools |

Settings live in `~/.config/nyxi/` (`modo`, `meta.json` with the two addresses, optional
`giro.json` and `azioni-c.json`), state in `~/.cache/nyxi/stato.json`.

If a half reports below 50 Hz, the driver asks the adapter for a faster connection interval through
`/usr/local/bin/nyxi-hcitool` (a copy of `hcitool` with `cap_net_admin,cap_net_raw`), when that file
exists. It is optional, and some adapters refuse the request.

## Not verified yet

- Motion of the **left** half (assumed to share the right half's frame).
- Long sessions and battery life.
- Any controller other than the base Hyperion 3. The Hyperion 3 Ultra is reported to differ.
- Genuine Joy-Con 2s. They have a different, simpler path on a PC and are not the target here.
- Rumble, the C button's console functions, the mouse sensor, NFC: not implemented.
- The C-button actions were used with a SwitchBot Hub 2 and one TV; the generic configuration file in
  this repository is a cleaned-up version of that setup and has not been run again as published.
- The report rate is 15 ms per half; the link could probably go to 7.5 ms.

## Credits

This driver stands on other people's reverse engineering:

- [JoeGeC/joycon2android](https://github.com/JoeGeC/joycon2android) and its pull request #26, which
  found and tested the console-channel sequence on a Hyperion 3 and documented the report layout,
  the accelerometer and the DSU frame. The session sequence here follows it.
- [ndeadly/switch2_controller_research](https://github.com/ndeadly/switch2_controller_research) for
  the GATT table, commands, feature flags and memory layout.
- [SDL](https://github.com/libsdl-org/SDL)'s Switch 2 driver, whose wired code shows the packed
  quaternion in the motion block, and [hifihedgehog/SDL#38](https://github.com/hifihedgehog/SDL/issues/38)
  for the write-up on these clones.
- [Dolphin](https://github.com/dolphin-emu/dolphin), whose motion fusion code was replayed offline
  to settle the axis signs.
- [BlueZ](https://github.com/bluez/bluez).

Not affiliated with NYXI or Nintendo.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). The file under `bluez/` that patches BlueZ is a change to
GPL-2.0-or-later code and is offered under the same terms as BlueZ.
