#!/usr/bin/env python3
"""Prova con ATT grezzo: sessione console subito dopo la connessione, con handle noti.

Uso: prova_att.py MAC L|R [secondi]
"""
import sys
import time
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "driver"))
import att
import nyxi_ble as nb

mac, lato = sys.argv[1], sys.argv[2]
ascolto = float(sys.argv[3]) if len(sys.argv) > 3 else 20
# Handle dalla tabella GATT di ndeadly (uguali per L e R)
H_SESSIONE, H_INPUT, H_CMD, H_RISP, H_EXT = 0x0005, 0x000E, 0x0016, 0x001A, 0x001E
t0 = time.monotonic()


def log(*a):
    print("%7.3f" % (time.monotonic() - t0), *a, flush=True)


a = att.Att(mac)
log("collegato")
try:
    log("MTU", a.scambia_mtu())
    log("session start:", a.scrivi(H_SESSIONE, b"\x01\x00"))
    log("cccd risposte:", a.scrivi(H_RISP + 1, b"\x01\x00"), a.scrivi(H_EXT + 1, b"\x01\x00"))

    def invia(cmd, attesa=0.7):
        a.comando(H_CMD, nb.PREFISSO + cmd)
        fine = time.monotonic() + attesa
        while time.monotonic() < fine:
            for h, v in a.pompa(0.02):
                if h == H_INPUT:
                    continue
                for i in range(0, len(v) - 7):
                    if v[i] == cmd[0] and v[i + 1] == 0x01 and v[i + 3] == cmd[3]:
                        log("TX", cmd.hex(), "->", "h%02x" % h, v[i:].hex())
                        return v[i:]
        log("TX", cmd.hex(), "-> nessuna risposta")
        return None

    c = nb.comando
    invia(c(0x07, 0x01))
    invia(nb.leggi_flash(0x40, 0x013000))
    invia(c(0x10, 0x01))
    invia(c(0x16, 0x01))
    invia(c(0x0A, 0x02, bytes([3, 0, 0, 0])))
    invia(nb.led(0x01))
    invia(c(0x0C, 0x02, bytes([0x37, 0, 0, 0])))
    for lung, ind in ((0x40, 0x013080), (0x40, 0x1FC040), (0x10, 0x013040), (0x18, 0x013100)):
        invia(nb.leggi_flash(lung, ind))
    invia(c(0x11, 0x03))
    invia(nb.leggi_flash(0x20, 0x013060))
    invia(c(0x0A, 0x08, bytes([0x01, 0x59, 0x09, 0, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0x35, 0x00, 0x46, 0, 0, 0, 0, 0, 0, 0, 0])))
    invia(c(0x11, 0x01))
    invia(c(0x0C, 0x04, bytes([0x37, 0, 0, 0])))
    log("report rate:", a.scrivi(H_INPUT + 2, b"\x85\x00"))
    log("cccd input:", a.scrivi(H_INPUT + 1, b"\x01\x00"))
    car = a.caratteristiche()
    for u, h in sorted(car.items(), key=lambda x: x[1]):
        log("  car %04x %s" % (h, u))
    n = 0
    ultimo = b""
    fine = time.monotonic() + ascolto
    while time.monotonic() < fine:
        for h, v in a.pompa(0.2):
            if h == H_INPUT:
                n += 1
                if n <= 5 or v[2:8] != ultimo[2:8] or n % 200 == 0:
                    log("R#%d [%d] %s" % (n, len(v), v.hex()))
                ultimo = v
            else:
                log("N h%02x %s" % (h, v.hex()))
    log("FINE: report", n)
except ConnectionError as e:
    log("PERSO:", e)
a.chiudi()
