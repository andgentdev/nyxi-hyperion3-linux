#!/usr/bin/env python3
"""Riproduce il filtro di Dolphin (EmulateIMUCursor) sulla registrazione di taratura, per ogni
combinazione di segni del giroscopio, e misura quanto l'orientamento integrato dal solo
giroscopio resta d'accordo con l'accelerometro. Stampa anche dove andrebbe il cursore.

Uso: simula_dolphin.py taratura-R.tsv taratura-passi.txt
"""
import itertools
import math
import sys

import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "driver"))
import nyxi_dsu
import nyxi_report  # noqa: F401

PIENO = float(0x1FFFFFF)


def quat(idx, tre):
    comp = [0.0] * 4
    comp[idx] = 1.0
    for k, x in enumerate(tre):
        comp[(idx + 1 + k) % 4] = x / PIENO * 2 - 1
    n = math.sqrt(sum(x * x for x in comp))
    return (comp[0] / n, -comp[1] / n, comp[2] / n, -comp[3] / n)


def qmul(a, b):
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3], a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1], a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


def qrot(q, v):
    w, x, y, z = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def qasse(angolo, asse):
    s = math.sin(angolo / 2)
    return (math.cos(angolo / 2), asse[0] * s, asse[1] * s, asse[2] * s)


passi = dict((r.split()[0], float(r.split()[1])) for r in open(sys.argv[2]))
camp = []
prec = None
for r in open(sys.argv[1]):
    c = r.rstrip("\n").split("\t")
    if c[0] != "R" or len(c) < 14:
        continue
    t, tick = float(c[1]), int(c[2])
    acc = tuple(float(x) for x in c[3:6])
    q = quat(int(c[10]), tuple(int(x) for x in c[11:14]))
    if prec:
        dt = ((tick - prec[0]) & 0xFFF) * 0.00125
        if 0 < dt < 0.2:
            w = nyxi_dsu.velocita_angolare(prec[1], q, dt)      # gradi/s, riferimento del driver
            camp.append((t, dt, acc, w))
    prec = (tick, q)


def simula(segni, t0, t1, peso):
    """Ritorna (errore medio in gradi fra R*(0,0,1) e accel, traccia di yaw e pitch)."""
    R = None
    err, n = 0.0, 0
    traccia = []
    for t, dt, acc, w in camp:
        if not (t0 <= t < t1):
            continue
        g = tuple(w[i] * segni[i] for i in range(3))
        # pacchetto DSU del driver
        ax, ay, az = -acc[0], -acc[2], -acc[1]
        pitch, yaw, roll = -g[0], g[2], g[1]
        # ingressi di Dolphin
        a_d = (ax, -az, -ay)
        w_d = tuple(math.radians(x) for x in (-pitch, -roll, -yaw))
        na = math.sqrt(sum(x * x for x in a_d))
        an = tuple(x / na for x in a_d)
        if R is None:
            # parte allineato all'accelerometro
            ang = math.acos(max(-1, min(1, an[2])))
            asse = (an[1] * 1 - an[2] * 0, an[2] * 0 - an[0] * 1, 0.0)   # an x (0,0,1)
            l = math.sqrt(sum(x * x for x in asse))
            R = qasse(-ang, tuple(x / l for x in asse)) if l > 1e-9 else (1.0, 0.0, 0.0, 0.0)
        l = math.sqrt(sum(x * x for x in w_d))
        if l > 0:
            R = qmul(qasse(-l * dt, tuple(x / l for x in w_d)), R)
        gv = qrot(R, (0.0, 0.0, 1.0))
        cosang = max(-1.0, min(1.0, sum(gv[i] * an[i] for i in range(3))))
        err += math.degrees(math.acos(cosang))
        n += 1
        if peso and 0 < abs(cosang) < 1:
            asse = (gv[1] * an[2] - gv[2] * an[1], gv[2] * an[0] - gv[0] * an[2], gv[0] * an[1] - gv[1] * an[0])
            la = math.sqrt(sum(x * x for x in asse))
            if la > 1e-9:
                R = qmul(qasse(math.acos(cosang) * peso, tuple(x / la for x in asse)), R)
        nn = math.sqrt(sum(x * x for x in R))
        R = tuple(x / nn for x in R)
        v = qrot(R, (0.0, 0.0, 1.0))
        pit = math.degrees(math.atan2(v[1], math.hypot(v[0], v[2])))
        Ri = (R[0], -R[1], -R[2], -R[3])
        u = qrot(Ri, (0.0, 1.0, 0.0))
        yw = math.degrees(math.atan2(u[0], u[1]))
        traccia.append((t - t0, yw, pit))
    return (err / max(n, 1), traccia)


t4, t5, t6 = passi["passo4"], passi["passo5"], passi["passo6"]
print("errore medio (gradi) fra orientamento integrato dal giroscopio e accelerometro, senza correzione:")
for segni in itertools.product((1, -1), repeat=3):
    e5, _ = simula(segni, t5 + 12, t6, 0.0)
    e6, _ = simula(segni, t6, t6 + 30, 0.0)
    e4, _ = simula(segni, t4 + 13, t5, 0.0)
    print("  segni %s  sx/dx %.1f  su/giu %.1f  chiave %.1f" % (segni, e4, e5, e6))
scelti = tuple(int(x) for x in sys.argv[3].split(",")) if len(sys.argv) > 3 else (1, 1, 1)
for nome, a, b in (("su/giu (prima SU)", t5 + 15, t5 + 32), ("sx/dx (prima SINISTRA)", t4 + 19, t4 + 52)):
    _, tr = simula(scelti, a, b, 0.02)
    print(nome, "segni", scelti, "-> yaw e pitch di Dolphin ogni ~1 s (pitch + = cursore su; yaw + = ?)")
    for i in range(0, len(tr), 66):
        print("   t+%4.1f yaw %+6.1f pitch %+6.1f" % tr[i])
