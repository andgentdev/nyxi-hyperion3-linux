"""Server DSU (cemuhook, UDP 127.0.0.1:26760): porta accelerometro e giroscopio agli emulatori.

Slot 0 = meta' destra (Wiimote), slot 1 = meta' sinistra (Nunchuk).
Il giroscopio non arriva dal controller: si ricava dalla differenza fra orientamenti successivi
(il quaternione dentro il blocco di movimento).
"""
import json
import math
import os
import socket
import struct
import threading
import time
import zlib

PORTA = 26760
SLOT = {"R": 0, "L": 1}
F_GIRO = os.path.expanduser("~/.config/nyxi/giro.json")
F_DUMP = os.path.expanduser("~/.cache/nyxi/registra")
F_DATI = os.path.expanduser("~/.cache/nyxi/movimento.tsv")


def _qmul(a, b):
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
            a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1],
            a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


def velocita_angolare(q0, q1, dt):
    """Velocita' angolare nel riferimento del corpo (gradi/s) fra due orientamenti."""
    dq = _qmul((q0[0], -q0[1], -q0[2], -q0[3]), q1)
    if dq[0] < 0:
        dq = tuple(-x for x in dq)
    n = math.sqrt(dq[1] ** 2 + dq[2] ** 2 + dq[3] ** 2)
    if n < 1e-9 or dt <= 0:
        return (0.0, 0.0, 0.0)
    angolo = 2 * math.atan2(n, dq[0])
    k = math.degrees(angolo) / n / dt
    return (dq[1] * k, dq[2] * k, dq[3] * k)


class Server(threading.Thread):
    def __init__(self, log=print):
        super().__init__(daemon=True, name="dsu")
        self.log = log
        self.id = 0x4E595849
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", PORTA))
        self.clienti = {}                    # (indirizzo, slot o None) -> scadenza
        self.lato = {l: dict(q=None, tick=None, visto=0.0, n=0, mac=bytes(6), giro=(0, 0, 0), bat=0) for l in "LR"}
        self.blocco = threading.Lock()
        self.mappa = self._carica_mappa()
        self.dati = None

    def _carica_mappa(self):
        # per ogni asse del giroscopio in uscita (x, y, z nel riferimento del Joy-Con): [indice sorgente, segno]
        try:
            return json.load(open(F_GIRO))
        except (OSError, ValueError):
            # il riferimento dell accelerometro e sinistrorso: le velocita ricavate vanno cambiate di segno
            return {"L": [[0, -1], [1, -1], [2, -1]], "R": [[0, -1], [1, -1], [2, -1]]}

    # --- dal driver ---------------------------------------------------------
    def movimento(self, lato, rep):
        st = self.lato[lato]
        adesso = time.monotonic()
        st["bat"] = rep.get("batteria") or 0
        acc, q, tick = rep.get("accel"), rep.get("quat"), rep.get("tick")
        if acc is None or q is None:
            return
        giro = (0.0, 0.0, 0.0)
        if st["q"] is not None and adesso - st["visto"] < 0.5:
            dt = ((tick - st["tick"]) & 0xFFF) * 0.00125
            if 0 < dt < 0.5:
                g = velocita_angolare(st["q"], q, dt)
                m = self.mappa[lato]
                giro = tuple(g[m[i][0]] * m[i][1] for i in range(3))
                # deriva: quando il controller e fermo da un po, la media diventa lo zero
                fin = st.setdefault("fin", [])
                fin.append(giro)
                if len(fin) > 150:
                    fin.pop(0)
                    if max(max(abs(x) for x in f) for f in fin) < 1.5:
                        st["zero"] = tuple(sum(f[i] for f in fin) / len(fin) for i in range(3))
                        fin.clear()
                z = st.get("zero", (0.0, 0.0, 0.0))
                giro = tuple(giro[i] - z[i] for i in range(3))
        st.update(q=q, tick=tick, visto=adesso, giro=giro)
        st["n"] += 1
        if os.path.exists(F_DUMP):
            if self.dati is None:
                self.dati = open(F_DATI, "a")
            self.dati.write("%s\t%.4f\t%d\t%s\t%s\t%s\n" % (
                lato, adesso, tick, "\t".join("%.5f" % x for x in acc), "\t".join("%.6f" % x for x in q),
                "\t".join(str(x) for x in rep.get("quat_grezzo", ()))))
            self.dati.flush()
        elif self.dati is not None:
            self.dati.close()
            self.dati = None
        self._manda(lato, acc, giro)

    # --- rete -------------------------------------------------------------
    def _pacchetto(self, tipo, corpo):
        p = bytearray(struct.pack("<4sHHII", b"DSUS", 1001, len(corpo) + 4, 0, self.id) + struct.pack("<I", tipo) + corpo)
        struct.pack_into("<I", p, 8, zlib.crc32(bytes(p)) & 0xFFFFFFFF)
        return bytes(p)

    def _intestazione(self, slot):
        lato = {v: k for k, v in SLOT.items()}.get(slot)
        st = self.lato.get(lato)
        attivo = bool(st) and time.monotonic() - st["visto"] < 2.0
        if not attivo:
            return struct.pack("<BBBB6sB", slot, 0, 0, 0, bytes(6), 0)
        return struct.pack("<BBBB6sB", slot, 2, 2, 2, bytes([0x4E, 0x59, 0x58, 0x49, 0, slot]), 0x05)

    def _manda(self, lato, acc, giro):
        slot = SLOT[lato]
        adesso = time.monotonic()
        with self.blocco:
            dest = [a for (a, s), scad in self.clienti.items() if scad > adesso and s in (None, slot)]
        if not dest:
            return
        st = self.lato[lato]
        # Riferimento Joy-Con (x destra, y verso la coda, z fuori dai tasti) -> riferimento cemuhook/DS4
        corpo = self._intestazione(slot) + struct.pack("<BI", 1, st["n"] & 0xFFFFFFFF) + bytes(4 + 4 + 12 + 12)
        corpo = corpo[:16 + 4] + bytes([128, 128, 128, 128]) + corpo[16 + 8:]
        # Dolphin ragiona in un riferimento destrorso (x sinistra, y coda, z su), mentre quello del
        # controller (destra, coda, fuori dai tasti) e sinistrorso: serve uno specchio, non una rotazione.
        # Verificato con simula_dolphin.py: accel (-x, -z, -y), beccheggio -x, imbardata +z, rollio +y.
        corpo += struct.pack("<Q6f", int(adesso * 1e6), -acc[0], -acc[2], -acc[1],
                             -giro[0], giro[2], giro[1])
        p = self._pacchetto(0x100002, corpo)
        for a in set(dest):
            try:
                self.s.sendto(p, a)
            except OSError:
                pass

    def run(self):
        self.log("DSU in ascolto su 127.0.0.1:%d" % PORTA)
        while True:
            try:
                d, mitt = self.s.recvfrom(1024)
            except OSError:
                time.sleep(0.5)
                continue
            if len(d) < 20 or d[:4] != b"DSUC":
                continue
            tipo = struct.unpack_from("<I", d, 16)[0]
            if tipo == 0x100000:
                self.s.sendto(self._pacchetto(tipo, struct.pack("<H", 1001)), mitt)
            elif tipo == 0x100001 and len(d) >= 24:
                n = min(struct.unpack_from("<i", d, 20)[0], 4)
                for i in range(max(n, 0)):
                    if len(d) > 24 + i:
                        self.s.sendto(self._pacchetto(tipo, self._intestazione(d[24 + i]) + b"\0"), mitt)
            elif tipo == 0x100002 and len(d) >= 22:
                flag, slot = d[20], d[21]
                with self.blocco:
                    self.clienti[(mitt, slot if flag & 1 else None)] = time.monotonic() + 5.0
