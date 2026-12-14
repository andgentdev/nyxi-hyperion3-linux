#!/usr/bin/env python3
"""Taratura: (1) interpretazione del quaternione che tiene ferma la gravita' nel mondo;
(2) mappa (permutazione con segni) della velocita' angolare ricavata verso il riferimento
dell'accelerometro, usando da/dt = a x w; (3) asse dominante per ogni passo della registrazione.

Uso: analisi_giro.py movimento.tsv passi.txt [L|R]
"""
import itertools
import math
import sys

PIENO = float(0x1FFFFFF)
lato = sys.argv[3] if len(sys.argv) > 3 else "R"
dati = []
for r in open(sys.argv[1]):
    c = r.rstrip("\n").split("\t")
    if c[0] != lato or len(c) < 14:
        continue
    dati.append((float(c[1]), int(c[2]), tuple(float(x) for x in c[3:6]), int(c[10]), tuple(int(x) for x in c[11:14])))
passi = {}
for r in open(sys.argv[2]):
    n, t = r.split()
    passi[n] = float(t)
print("campioni", len(dati))


def quat(idx, tre, scala, modo, ordine, segni, con):
    # ogni valore e il rapporto fra una componente e quella maggiore (omessa, posta a 1)
    t = [x / PIENO * 2 - 1 for x in tre]
    comp = [None] * 4
    comp[idx] = 1.0
    for k in range(3):
        comp[(idx + 1 + k) % 4] = t[k]
    nn = math.sqrt(sum(x * x for x in comp))
    x, y, z, w = [c / nn for c in comp]
    if modo == "xyz":
        w, x, y, z = x, y, z, w
    v = [x, y, z]
    v = [v[ordine[i]] * segni[i] * con for i in range(3)]
    return (w, v[0], v[1], v[2])


def ruota(q, v):
    w, x, y, z = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def qmul(a, b):
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3], a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1], a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


# (1) interpretazione del quaternione
fermi = [d for d in dati if abs(math.sqrt(sum(x * x for x in d[2])) - 1) < 0.03][::7]
esiti = []
for scala in (1.0,):
    for modo in ("xyz", "ciclico"):
        for ordine in itertools.permutations(range(3)):
            for segni in itertools.product((1, -1), repeat=3):
                for con in (1, -1):
                    s = [0.0] * 3
                    s2 = 0.0
                    for _, _, acc, idx, tre in fermi:
                        g = ruota(quat(idx, tre, scala, modo, ordine, segni, con), acc)
                        for i in range(3):
                            s[i] += g[i]
                        s2 += sum(x * x for x in g)
                    n = len(fermi)
                    m = [x / n for x in s]
                    esiti.append((s2 / n - sum(x * x for x in m), scala, modo, ordine, segni, con, [round(x, 2) for x in m]))
esiti.sort(key=lambda e: e[0])
for e in esiti[:6]:
    print("var %.5f scala %.3f %s ordine %s segni %s con %d gravita %s" % e)
_, scala, modo, ordine, segni, con, _ = esiti[0]

# (2) velocita' angolare e mappa verso il riferimento dell'accelerometro
serie = []
prec = None
for t, tick, acc, idx, tre in dati:
    q = quat(idx, tre, scala, modo, ordine, segni, con)
    if prec:
        dt = ((tick - prec[1]) & 0xFFF) * 0.00125
        if 0 < dt < 0.2:
            dq = qmul((prec[3][0], -prec[3][1], -prec[3][2], -prec[3][3]), q)
            if dq[0] < 0:
                dq = tuple(-x for x in dq)
            n = math.sqrt(dq[1] ** 2 + dq[2] ** 2 + dq[3] ** 2)
            w = (0.0, 0.0, 0.0) if n < 1e-12 else tuple(x / n * 2 * math.atan2(n, dq[0]) / dt for x in dq[1:])
            da = tuple((acc[i] - prec[2][i]) / dt for i in range(3))
            serie.append((t, acc, da, w))
    prec = (t, tick, acc, q)
# medie su finestre da 8 campioni per ridurre il rumore dell'accelerometro
fin = []
for i in range(0, len(serie) - 8, 8):
    b = serie[i:i + 8]
    fin.append((b[0][0], tuple(sum(x[1][k] for x in b) / 8 for k in range(3)),
                tuple((b[-1][1][k] - b[0][1][k]) / (b[-1][0] - b[0][0] + 1e-9) for k in range(3)),
                tuple(sum(x[3][k] for x in b) / 8 for k in range(3))))
ris = []
for perm in itertools.permutations(range(3)):
    for sg in itertools.product((1, -1), repeat=3):
        err = 0.0
        for t, a, da, w in fin:
            if sum(x * x for x in w) < 0.04:
                continue
            m = tuple(w[perm[i]] * sg[i] for i in range(3))
            pr = (a[1] * m[2] - a[2] * m[1], a[2] * m[0] - a[0] * m[2], a[0] * m[1] - a[1] * m[0])
            err += sum((da[i] - pr[i]) ** 2 for i in range(3))
        ris.append((err, perm, sg))
ris.sort()
for r in ris[:4]:
    print("errore %.2f mappa %s segni %s" % r)
print("errore peggiore %.2f" % ris[-1][0])
err, perm, sg = ris[0]

# (3) asse dominante per passo, nel riferimento dell'accelerometro (x destra, y coda, z fuori dai tasti)
ordine_passi = sorted(passi.items(), key=lambda x: x[1])
for i, (nome, t0) in enumerate(ordine_passi):
    t1 = ordine_passi[i + 1][1] if i + 1 < len(ordine_passi) else 1e18
    tratto = [tuple(w[perm[k]] * sg[k] for k in range(3)) for t, a, da, w in serie if t0 <= t < t1]
    if not tratto:
        continue
    en = [math.sqrt(sum(x[k] ** 2 for x in tratto) / len(tratto)) for k in range(3)]
    # segno del primo movimento deciso (> 0.5 rad/s per piu' campioni)
    primo = ""
    k = en.index(max(en))
    acc = 0.0
    for x in tratto:
        acc = acc * 0.9 + x[k] * 0.1
        if abs(acc) > 0.4:
            primo = "primo movimento %s" % ("+" if acc > 0 else "-")
            break
    media = [sum(x[k] for x in tratto) / len(tratto) for k in range(3)]
    print("%-9s n=%5d rms(rad/s) x=%.2f y=%.2f z=%.2f  media(gradi/s) %.2f %.2f %.2f  %s" % (
        nome, len(tratto), en[0], en[1], en[2], *[math.degrees(m) for m in media], primo))
print("RISULTATO", repr(dict(scala=scala, modo=modo, ordine=ordine, segni=segni, con=con, perm=perm, sg=sg)))
