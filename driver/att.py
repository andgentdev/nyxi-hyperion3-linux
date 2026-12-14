"""Client ATT minimo su socket L2CAP grezzo (canale fisso 4), senza passare da bluetoothd.

Serve perche' il clone chiude il collegamento dopo pochi secondi se la sessione non parte:
la scoperta dei servizi di BlueZ e' troppo lenta e non si puo' saltare.
"""
import select
import socket
import struct
import time

ATT_CID = 4
BDADDR_LE_PUBLIC = 1
SOL_BLUETOOTH = 274
BT_SECURITY = 4


class Att:
    def __init__(self, mac, timeout=10.0, log=None):
        self.log = log or (lambda *_: None)
        self.s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
        self.s.setsockopt(SOL_BLUETOOTH, BT_SECURITY, struct.pack("BB", 1, 0))  # livello basso: niente cifratura
        self.s.bind(("00:00:00:00:00:00", 0, ATT_CID, BDADDR_LE_PUBLIC))
        self.s.settimeout(timeout)
        self.s.connect((mac, 0, ATT_CID, BDADDR_LE_PUBLIC))
        self.s.settimeout(None)
        self.mtu = 23
        self.notifiche = []   # (handle, valore)
        self.chiuso = False

    def fileno(self):
        return self.s.fileno()

    def chiudi(self):
        self.chiuso = True
        try:
            self.s.close()
        except OSError:
            pass

    def _ricevi(self, timeout):
        """Legge un PDU; le notifiche vanno in coda, il resto viene ritornato."""
        r, _, _ = select.select([self.s], [], [], max(0.0, timeout))
        if not r:
            return None
        try:
            d = self.s.recv(1024)
        except OSError:
            d = b""
        if not d:
            self.chiuso = True
            raise ConnectionError("collegamento chiuso")
        if d[0] == 0x1B and len(d) >= 3:
            self.notifiche.append((d[1] | d[2] << 8, d[3:]))
            return b""
        if d[0] == 0x1D and len(d) >= 3:   # indication: conferma
            self.notifiche.append((d[1] | d[2] << 8, d[3:]))
            self.s.send(b"\x1e")
            return b""
        if d[0] == 0x02:   # richiesta MTU dal controller
            self.s.send(struct.pack("<BH", 0x03, 517))
            return b""
        if d[0] in (0x04, 0x06, 0x08, 0x0A, 0x0C, 0x10, 0x12):   # richieste del controller: non supportate
            self.s.send(struct.pack("<BBHB", 0x01, d[0], 0, 0x06))
            return b""
        return d

    def pompa(self, timeout=0.0):
        """Aspetta al massimo `timeout` secondi la prima notifica, poi svuota la coda senza attendere."""
        fine = time.monotonic() + timeout
        while True:
            d = self._ricevi(0.0 if self.notifiche else fine - time.monotonic())
            if d is None:
                break
        n, self.notifiche = self.notifiche, []
        return n

    def _richiesta(self, pdu, attesa=3.0):
        self.s.send(pdu)
        fine = time.monotonic() + attesa
        while time.monotonic() < fine:
            d = self._ricevi(fine - time.monotonic())
            if d:
                return d
        return None

    def scambia_mtu(self, mtu=247):
        d = self._richiesta(struct.pack("<BH", 0x02, mtu))
        if d and d[0] == 0x03:
            self.mtu = min(mtu, struct.unpack("<H", d[1:3])[0])
        return self.mtu

    def scrivi(self, handle, valore):
        d = self._richiesta(struct.pack("<BH", 0x12, handle) + bytes(valore))
        return bool(d) and d[0] == 0x13

    def comando(self, handle, valore):
        self.s.send(struct.pack("<BH", 0x52, handle) + bytes(valore))

    def leggi(self, handle):
        d = self._richiesta(struct.pack("<BH", 0x0A, handle))
        return d[1:] if d and d[0] == 0x0B else None

    def caratteristiche(self):
        """Ritorna {uuid: handle del valore} con Read By Type 0x2803."""
        trovate = {}
        inizio = 1
        while inizio <= 0xFFFF:
            d = self._richiesta(struct.pack("<BHHH", 0x08, inizio, 0xFFFF, 0x2803))
            if not d or d[0] != 0x09:
                break
            lung = d[1]
            ultimo = inizio
            for i in range(2, len(d) - lung + 1, lung):
                voce = d[i:i + lung]
                ultimo = voce[0] | voce[1] << 8
                valore = voce[3] | voce[4] << 8
                u = voce[5:]
                if len(u) == 16:
                    h = u[::-1].hex()
                    uuid = "%s-%s-%s-%s-%s" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])
                else:
                    uuid = "%04x" % (u[0] | u[1] << 8)
                trovate[uuid] = valore
            inizio = ultimo + 1
        return trovate
