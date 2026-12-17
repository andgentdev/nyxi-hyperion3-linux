#!/usr/bin/env python3
"""Driver userspace per NYXI Hyperion 3 (cloni Joy-Con 2) via Bluetooth LE.

Ogni meta' ha il suo filo: si collega con un socket ATT grezzo, apre la sessione "console",
decodifica i report e aggiorna i pad virtuali (uinput).

Modalita' (file ~/.config/nyxi/modo, riletto al volo):
  unito     un solo pad in stile Xbox con le due meta'
  separati  due pad, "NYXI Hyperion 3 (L)" e "NYXI Hyperion 3 (R)"
"""
import json
import socket
import os
import subprocess
import sys
import threading
import time

import att
import nyxi_ble as nb
import nyxi_report as nr
import uinput as ui

CONF = os.path.expanduser("~/.config/nyxi")
CACHE = os.path.expanduser("~/.cache/nyxi")
F_MODO = os.path.join(CONF, "modo")
F_META = os.path.join(CONF, "meta.json")
F_STATO = os.path.join(CACHE, "stato.json")
H_SESSIONE, H_INPUT, H_CMD, H_RISP, H_EXT = 0x0005, 0x000E, 0x0016, 0x001A, 0x001E
HCITOOL = "/usr/local/bin/nyxi-hcitool"

ASSE = (-32768, 32767, 16, 128, 0)
GRILLETTO = (0, 255, 0, 0, 0)
HAT = (-1, 1, 0, 0, 0)

# Pad unito: stessa disposizione evdev di un pad Xbox 360 (xpad), per posizione dei tasti.
TASTI_UNITO = {
    "b": ui.BTN_SOUTH, "a": ui.BTN_EAST, "y": ui.BTN_NORTH, "x": ui.BTN_WEST,
    "l": ui.BTN_TL, "r": ui.BTN_TR, "meno": ui.BTN_SELECT, "piu": ui.BTN_START, "home": ui.BTN_MODE,
    "ls": ui.BTN_THUMBL, "rs": ui.BTN_THUMBR,
    "cattura": ui.BTN_TRIGGER_HAPPY1, "c": ui.BTN_TRIGGER_HAPPY1 + 1,
    "sl_l": ui.BTN_TRIGGER_HAPPY1 + 2, "sr_l": ui.BTN_TRIGGER_HAPPY1 + 3,
    "sl_r": ui.BTN_TRIGGER_HAPPY1 + 4, "sr_r": ui.BTN_TRIGGER_HAPPY1 + 5,
}
TASTI_SEP_L = {
    "su": ui.BTN_DPAD_UP, "giu": ui.BTN_DPAD_DOWN, "sinistra": ui.BTN_DPAD_LEFT, "destra": ui.BTN_DPAD_RIGHT,
    "l": ui.BTN_TL, "zl": ui.BTN_TL2, "meno": ui.BTN_SELECT, "ls": ui.BTN_THUMBL, "cattura": ui.BTN_Z,
    "sl_l": ui.BTN_TRIGGER_HAPPY1, "sr_l": ui.BTN_TRIGGER_HAPPY1 + 1,
}
TASTI_SEP_R = {
    "b": ui.BTN_SOUTH, "a": ui.BTN_EAST, "y": ui.BTN_NORTH, "x": ui.BTN_WEST,
    "r": ui.BTN_TR, "zr": ui.BTN_TR2, "piu": ui.BTN_START, "home": ui.BTN_MODE, "rs": ui.BTN_THUMBR,
    "c": ui.BTN_C, "sl_r": ui.BTN_TRIGGER_HAPPY1, "sr_r": ui.BTN_TRIGGER_HAPPY1 + 1,
}

# Azioni col tasto C (facoltative): tieni C (meta' destra) e premi un altro tasto per lanciare un comando,
# per esempio un telecomando del televisore. Si attivano solo se esiste ~/.config/nyxi/azioni-c.json:
#   {"azioni": {"su": ["/percorso/tv.py", "vol+"], "meno": ["/percorso/tv.py", "power"]}, "ripeti": ["su", "giu"]}
# I nomi dei tasti sono quelli di nyxi_report (su, giu, sinistra, destra, meno, piu, ls, rs, a, b, x, y, ...).
def leggi_azioni_c():
    try:
        d = json.load(open(os.path.join(CONF, "azioni-c.json")))
        azioni = {k: [os.path.expanduser(str(x)) for x in v] for k, v in d.get("azioni", {}).items()
                  if isinstance(v, list) and v}
        return azioni, set(d.get("ripeti", []))
    except (OSError, ValueError, AttributeError):
        return {}, set()


TV_AZIONI, TV_RIPETI = leggi_azioni_c()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Uscita:
    """I pad virtuali, ricreati quando cambia la modalita' o le meta' collegate."""

    def __init__(self):
        self.blocco = threading.Lock()
        self.modo = None
        self.pad = {}
        self.stato = {"L": None, "R": None}   # ultimo report decodificato per lato
        self.ascoltatori = []                  # funzioni (lato, report) per il movimento
        self.tv = {"prima": set(), "tenuto": None, "prossimo": 0.0}   # azioni col tasto C

    def leggi_modo(self):
        try:
            m = open(F_MODO).read().strip()
        except OSError:
            m = "unito"
        return m if m in ("unito", "separati") else "unito"

    def _ricrea(self):
        modo = self.leggi_modo()
        voglio = set()
        if modo == "unito":
            if self.stato["L"] or self.stato["R"]:
                voglio.add("U")
        else:
            voglio |= {l for l in "LR" if self.stato[l]}
        if modo == self.modo and voglio == set(self.pad):
            return
        for k in list(self.pad):
            if k not in voglio or modo != self.modo:
                self.pad.pop(k).chiudi()
        self.modo = modo
        for k in voglio - set(self.pad):
            if k == "U":
                self.pad[k] = ui.Dispositivo(
                    "NYXI Hyperion 3", 0x045E, 0x028E, tasti=sorted(set(TASTI_UNITO.values())),
                    assi={ui.ABS_X: ASSE, ui.ABS_Y: ASSE, ui.ABS_Z: GRILLETTO, ui.ABS_RX: ASSE, ui.ABS_RY: ASSE,
                          ui.ABS_RZ: GRILLETTO, ui.ABS_HAT0X: HAT, ui.ABS_HAT0Y: HAT},
                    bus=0x03, versione=0x0114)
            else:
                tasti = TASTI_SEP_L if k == "L" else TASTI_SEP_R
                self.pad[k] = ui.Dispositivo(
                    "NYXI Hyperion 3 (%s)" % k, 0x4E59, 0x004C if k == "L" else 0x0052,
                    tasti=sorted(set(tasti.values())), assi={ui.ABS_X: ASSE, ui.ABS_Y: ASSE})
            log("creato pad virtuale", k, "(modo %s)" % modo)

    def aggiorna(self, lato, rep):
        with self.blocco:
            self.stato[lato] = rep
            self._ricrea()
            if self.modo == "unito":
                self._unito()
            elif lato in self.pad and rep:
                tasti = TASTI_SEP_L if lato == "L" else TASTI_SEP_R
                self.pad[lato].aggiorna(
                    tasti={cod: nome in rep["tasti"] for nome, cod in tasti.items()},
                    assi={ui.ABS_X: rep["sx"] * 32767, ui.ABS_Y: -rep["sy"] * 32767})
        if rep:
            for f in self.ascoltatori:
                f(lato, rep)

    def controlla_modo(self):
        with self.blocco:
            if self.leggi_modo() != self.modo:
                self._ricrea()

    def _unito(self):
        p = self.pad.get("U")
        if not p:
            return
        sin, des = self.stato["L"], self.stato["R"]
        premuti = (sin["tasti"] if sin else set()) | (des["tasti"] if des else set())
        if TV_AZIONI and ("c" in premuti or self.tv["prima"]) and self._telecomando_tv(premuti):
            # C tenuto: il pad resta fermo (nessun tasto, stick al centro) e lancia solo i comandi
            p.aggiorna(tasti={cod: False for cod in TASTI_UNITO.values()},
                       assi={a: 0 for a in (ui.ABS_X, ui.ABS_Y, ui.ABS_RX, ui.ABS_RY, ui.ABS_Z,
                                            ui.ABS_RZ, ui.ABS_HAT0X, ui.ABS_HAT0Y)})
            return
        assi = {
            ui.ABS_X: (sin["sx"] if sin else 0) * 32767, ui.ABS_Y: -(sin["sy"] if sin else 0) * 32767,
            ui.ABS_RX: (des["sx"] if des else 0) * 32767, ui.ABS_RY: -(des["sy"] if des else 0) * 32767,
            ui.ABS_Z: 255 if "zl" in premuti else 0, ui.ABS_RZ: 255 if "zr" in premuti else 0,
            ui.ABS_HAT0X: ("destra" in premuti) - ("sinistra" in premuti),
            ui.ABS_HAT0Y: ("giu" in premuti) - ("su" in premuti),
        }
        p.aggiorna(tasti={cod: nome in premuti for nome, cod in TASTI_UNITO.items()}, assi=assi)

    def _telecomando_tv(self, premuti):
        """Tasto C destro tenuto = i tasti lanciano i comandi di azioni-c.json (es. un telecomando TV).
        Ritorna True finche' il pad va tenuto muto: da quando C e' premuto a quando sono stati
        lasciati tutti i tasti, cosi' rilasciando C non arrivano al gioco tasti ancora tenuti."""
        t = self.tv
        if "c" not in premuti:
            t["tenuto"] = None
            t["prima"] = set(premuti)
            return bool(premuti)
        nuovi = premuti - t["prima"]
        t["prima"] = set(premuti)
        ora = time.time()
        azione = None
        for nome in nuovi:
            if nome in TV_AZIONI:
                azione = nome
                t["tenuto"], t["prossimo"] = (nome, ora + 0.5) if nome in TV_RIPETI else (None, 0.0)
        if azione is None and t["tenuto"] in premuti and ora >= t["prossimo"]:
            azione, t["prossimo"] = t["tenuto"], ora + 0.25
        if azione:
            try:
                subprocess.Popen(TV_AZIONI[azione],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log("azione C:", azione)
            except OSError as e:
                log("azione C:", e)
        return True


class Meta(threading.Thread):
    """Filo di una meta': collega, apre la sessione, legge i report finche' il collegamento regge."""

    def __init__(self, lato, mac, uscita):
        super().__init__(daemon=True, name="meta-" + lato)
        self.lato, self.mac, self.uscita = lato, mac, uscita
        self.collegata = False
        self.report = 0
        self.frequenza = 0.0
        self.batteria = None
        self.led = 0x01

    def run(self):
        pulisci = True
        falliti = 0
        while True:
            if pulisci:
                # Il kernel ricorda per ogni dispositivo l'ultimo intervallo chiesto dal controller
                # (anche 30-50 ms) e lo riusa alla riconnessione: togliere il dispositivo da BlueZ
                # lo azzera, e si riparte dall'intervallo veloce predefinito.
                try:
                    subprocess.run(["bluetoothctl", "remove", self.mac], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=5)
                except (OSError, subprocess.SubprocessError):
                    pass
                pulisci = False
            try:
                a = att.Att(self.mac, timeout=20)
            except socket.timeout:
                continue                   # 20 s senza annunci: la meta' e' spenta, si riprova
            except OSError as e:
                # Collegamento fallito appena creato (HCI 0x3e "Connection Failed to be
                # Established"): con alcune chiavette (es. ATS2851) capita spesso se l'altra meta'
                # e' gia' collegata o si sta collegando. La meta' continua ad annunciarsi per pochi
                # secondi dopo la pressione di un tasto: riprovare SUBITO, non dopo 1 s, da' molti
                # piu' tentativi in quella finestra (prima ne entravano 4-5 e spesso fallivano tutti).
                falliti += 1
                if falliti in (1, 10, 50) or falliti % 200 == 0:
                    log(self.lato, "tentativo fallito (%d): %s" % (falliti, e))
                time.sleep(0.05 if falliti < 40 else 1.0)   # adattatore spento: niente giro a vuoto
                continue
            if falliti:
                log(self.lato, "collegata dopo %d tentativi falliti" % falliti)
            falliti = 0
            pulisci = True
            try:
                self._sessione(a)
                self.collegata = True
                log(self.lato, "collegata", self.mac)
                self._leggi(a)
            except (ConnectionError, OSError) as e:
                log(self.lato, "scollegata:", e)
            finally:
                self.collegata = False
                a.chiudi()
                self.uscita.aggiorna(self.lato, None)
            time.sleep(0.2)

    def _invia(self, a, cmd, attesa=0.5):
        a.comando(H_CMD, nb.PREFISSO + cmd)
        fine = time.monotonic() + attesa
        while time.monotonic() < fine:
            for h, v in a.pompa(0.02):
                if h == H_INPUT:
                    continue
                for i in range(0, len(v) - 7):
                    if v[i] == cmd[0] and v[i + 1] == 0x01 and v[i + 3] == cmd[3]:
                        return v[i:]
        return None

    def _sessione(self, a):
        c = nb.comando
        a.scambia_mtu()
        a.scrivi(H_SESSIONE, b"\x01\x00")
        a.scrivi(H_RISP + 1, b"\x01\x00")
        a.scrivi(H_EXT + 1, b"\x01\x00")
        self._invia(a, c(0x07, 0x01))
        self._invia(a, nb.leggi_flash(0x40, 0x013000))
        self._invia(a, c(0x10, 0x01))
        self._invia(a, c(0x16, 0x01))
        self._invia(a, nb.led(self.led))
        self._invia(a, c(0x0C, 0x02, bytes([0x37, 0, 0, 0])))
        self._invia(a, c(0x11, 0x03))
        self._invia(a, c(0x0A, 0x08, bytes([0x01, 0x59, 0x09, 0, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0x35,
                                             0x00, 0x46, 0, 0, 0, 0, 0, 0, 0, 0])))
        self._invia(a, c(0x11, 0x01))
        self._invia(a, c(0x0C, 0x04, bytes([0x37, 0, 0, 0])))
        a.scrivi(H_INPUT + 2, b"\x85\x00")
        if not a.scrivi(H_INPUT + 1, b"\x01\x00"):
            raise ConnectionError("notifiche di input rifiutate")

    def _intervallo_veloce(self):
        """Chiede al controller Bluetooth un intervallo di 7,5-11,25 ms per questo collegamento.
        Serve l'aiutante /usr/local/bin/nyxi-hcitool (copia di hcitool con i permessi giusti)."""
        if not os.access(HCITOOL, os.X_OK):
            return
        try:
            elenco = subprocess.run([HCITOOL, "con"], capture_output=True, text=True, timeout=3).stdout
            for riga in elenco.splitlines():
                p = riga.split()
                if self.mac in p and "handle" in p:
                    h = p[p.index("handle") + 1]
                    r = subprocess.run([HCITOOL, "lecup", "--handle", h, "--min", "6", "--max", "9",
                                        "--latency", "0", "--timeout", "300"],
                                       capture_output=True, text=True, timeout=3)
                    log(self.lato, "chiesto intervallo veloce (%.0f Hz): %s" % (
                        self.frequenza, (r.stderr or r.stdout).strip() or "ok"))
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            log(self.lato, "intervallo veloce:", e)

    def _leggi(self, a):
        t_freq, n_freq = time.monotonic(), 0
        ultimo = time.monotonic()
        lenti, ultima_richiesta = 0, 0.0
        while True:
            notifiche = a.pompa(0.5)
            adesso = time.monotonic()
            for h, v in notifiche:
                if h != H_INPUT:
                    continue
                rep = nr.decodifica(v, self.lato)
                if not rep:
                    continue
                ultimo = adesso
                self.report += 1
                n_freq += 1
                self.batteria = rep["batteria"]
                self.uscita.aggiorna(self.lato, rep)
            if adesso - t_freq >= 2.0:
                self.frequenza = n_freq / (adesso - t_freq)
                t_freq, n_freq = adesso, 0
                # collegamento lento (parametri vecchi o richiesti dal controller): chiede quello veloce
                lenti = lenti + 1 if self.frequenza < 50 else 0
                if lenti >= 2 and adesso - ultima_richiesta > 600:
                    ultima_richiesta = adesso
                    lenti = 0
                    self._intervallo_veloce()
            if adesso - ultimo > 5.0:
                raise ConnectionError("nessun report da 5 s")


def carica_meta():
    try:
        return json.load(open(F_META))
    except (OSError, ValueError):
        return {}


def cerca_meta(mancano, secondi=12):
    """Scansione BlueZ per trovare l'indirizzo "da gioco" delle meta' non ancora note."""
    import dbus
    bus = nb.init_bus()
    adapter = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/hci0"), "org.bluez.Adapter1")
    trovate = {}
    try:
        adapter.SetDiscoveryFilter({"Transport": "le", "DuplicateData": True})
        adapter.StartDiscovery()

        def cerca():
            for path, (lato, host, rssi) in nb.trova_switch2(bus).items():
                if lato in mancano:
                    trovate[lato] = path[-17:].replace("_", ":")
            return set(trovate) >= set(mancano)

        nb.gira(secondi, cerca)
        adapter.StopDiscovery()
    except dbus.DBusException as e:
        log("scansione:", e.get_dbus_message())
    return trovate


def main():
    os.makedirs(CONF, exist_ok=True)
    os.makedirs(CACHE, exist_ok=True)
    uscita = Uscita()
    try:
        import nyxi_dsu
        dsu = nyxi_dsu.Server(log)
        uscita.ascoltatori.append(dsu.movimento)
        dsu.start()
    except ImportError:
        dsu = None
    meta = carica_meta()
    fili = {}
    log("avvio; meta' note:", meta or "nessuna", "modo:", uscita.leggi_modo())
    prossima_scansione = 0
    while True:
        for lato, mac in meta.items():
            if lato not in fili:
                fili[lato] = Meta(lato, mac, uscita)
                fili[lato].start()
        mancano = [l for l in "LR" if l not in meta]
        if mancano and time.monotonic() >= prossima_scansione:
            nuove = cerca_meta(mancano)
            if nuove:
                meta.update(nuove)
                json.dump(meta, open(F_META, "w"))
                log("trovate nuove meta':", nuove)
            prossima_scansione = time.monotonic() + 8
        uscita.controlla_modo()
        stato = {l: dict(mac=f.mac, collegata=f.collegata, report=f.report, hz=round(f.frequenza, 1),
                         batteria=f.batteria) for l, f in fili.items()}
        stato["modo"] = uscita.modo or uscita.leggi_modo()
        try:
            with open(F_STATO + ".tmp", "w") as f:
                json.dump(stato, f)
            os.replace(F_STATO + ".tmp", F_STATO)
        except OSError:
            pass
        time.sleep(1.0)


if __name__ == "__main__":
    sys.exit(main())
