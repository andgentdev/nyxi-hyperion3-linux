"""Decodifica dei report "console" delle meta' NYXI Hyperion 3 (report 0x07 sinistra, 0x08 destra)."""
import math

TASTI_L = {0: "giu", 1: "destra", 2: "sinistra", 3: "su", 4: "l", 5: "zl", 6: "meno", 7: "ls",
           8: "cattura", 14: "sr_l", 15: "sl_l"}
TASTI_R = {0: "b", 1: "a", 2: "y", 3: "x", 4: "r", 5: "zr", 6: "piu", 7: "rs",
           8: "home", 12: "c", 14: "sr_r", 15: "sl_r"}
_SWIZ = ((1, 2, 3, 0), (2, 3, 0, 1), (3, 0, 1, 2), (0, 1, 2, 3))
_PIENO = float(0x1FFFFFF)


def _i16(d, i):
    v = d[i] | d[i + 1] << 8
    return v - 0x10000 if v & 0x8000 else v


def decodifica(v, lato):
    """Ritorna dict: tasti (set), sx, sy (-1..1, su positivo), batteria, accel (g) o None,
    quat (w,x,y,z) o None, tick (1,25 ms) o None."""
    if len(v) < 8:
        return None
    grezzo = v[2] | v[3] << 8
    tabella = TASTI_L if lato == "L" else TASTI_R
    tasti = {nome for bit, nome in tabella.items() if grezzo >> bit & 1}
    s = v[5] | v[6] << 8 | v[7] << 16
    r = dict(tasti=tasti, sx=_asse(s & 0xFFF), sy=_asse(s >> 12), batteria=v[1] >> 2 & 0x0F,
             accel=None, quat=None, tick=None, delta=None)
    base = 0x0F if lato == "L" else 0x10
    if len(v) >= base + 0x1C and v[base - 1] >= 0x1C and v[base + 3] == 0x0C:
        md = v[base:base + 0x1E]
        if not (md[0x10] | md[0x11] | md[0x14] | md[0x15] | md[0x18] | md[0x19]):
            # 4096 = 1 g; y al contrario rispetto a un Joy-Con 2 vero
            r["accel"] = (_i16(md, 0x12) / 4096.0, -_i16(md, 0x16) / 4096.0, _i16(md, 0x1A) / 4096.0)
        r["tick"] = md[0] | (md[1] & 0x0F) << 8
        r["delta"] = md[1] >> 4 | md[2] << 4
        idx = md[4] & 3
        a = (md[5] >> 1) | md[6] << 7 | md[7] << 15 | (md[8] & 3) << 23
        b = md[9] | md[10] << 8 | md[11] << 16 | (md[12] & 1) << 24
        c = (md[12] >> 7) | md[13] << 1 | md[14] << 9 | md[15] << 17
        # Ogni valore e il rapporto fra una componente e la maggiore (omessa, posta a 1); le tre
        # seguono in ordine ciclico dopo quella omessa. Tarato il 14/12/2026 contro la gravita:
        # w = comp 0, vettore = (-comp 1, +comp 2, -comp 3) nel riferimento dell accelerometro.
        comp = [0.0] * 4
        comp[idx] = 1.0
        for k, x in enumerate((a, b, c)):
            comp[(idx + 1 + k) % 4] = x / _PIENO * 2 - 1
        n = math.sqrt(sum(x * x for x in comp))
        q = [comp[0] / n, -comp[1] / n, comp[2] / n, -comp[3] / n]
        r["quat"] = tuple(q)
        r["quat_grezzo"] = (idx, a, b, c)
    return r


def _asse(x, centro=2048, corsa=1100.0, zona_morta=0.08):
    v = (x - centro) / corsa
    v = max(-1.0, min(1.0, v))
    return 0.0 if abs(v) < zona_morta else v
