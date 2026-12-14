#!/usr/bin/env python3
"""Collegamento BLE a una meta' NYXI Hyperion 3 (clone Joy-Con 2) con il "protocollo console".

La sequenza ricalca quella che manda la Switch 2 (senza l'accoppiamento 0x15, che
scollegherebbe il controller dalla console): vedi JoeGeC/joycon2android#26 e
ndeadly/switch2_controller_research.
"""
import time
import dbus
import dbus.mainloop.glib
from gi.repository import GLib

BLUEZ = "org.bluez"
PROPS = "org.freedesktop.DBus.Properties"
DEV = "org.bluez.Device1"
CHR = "org.bluez.GattCharacteristic1"
DSC = "org.bluez.GattDescriptor1"

NINTENDO = 0x0553
PID_L, PID_R = 0x2067, 0x2066

SESSION_START = "00c5af5d-1964-4e30-8f51-1956f96bd282"
RESPONSE = "c765a961-d9d8-4d36-a20a-5315b111836a"
REPORT_RATE = "679d5510-5a24-4dee-9557-95df80486ecb"
UNIFIED_INPUT = "ab7de9be-89fe-49ad-828f-118f09df7fd2"
LATO = {
    "L": dict(cmd="ce49a830-dced-48ae-931e-c8cf88aadbea", inp="cc1bbbb5-7354-4d32-a716-a81cb241a32a",
              ext="63a3810f-aec7-474b-9010-3d52403cb996", vib="289326cb-a471-485d-a8f4-240c14f18241"),
    "R": dict(cmd="65a724b3-f1e7-4a61-8078-a342376b27ff", inp="d5a9e01e-2ffc-4cca-b20c-8b67142bf442",
              ext="640ca58e-0e88-410c-a7f3-426faf2b690b", vib="fa19b0fb-cd1f-46a7-84a1-bbb09e00c149"),
}
PREFISSO = bytes(17)


def comando(cid, sub, dati=b"", trasporto=0x01):
    return bytes([cid, 0x91, trasporto, sub, 0x00, len(dati), 0x00, 0x00]) + bytes(dati)


def leggi_flash(lung, indirizzo):
    return comando(0x02, 0x04, bytes([lung, 0x7E, 0, 0]) + indirizzo.to_bytes(4, "little"))


def led(maschera):
    return comando(0x09, 0x07, bytes([maschera]) + bytes(7))


def init_bus():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    return dbus.SystemBus()


_agente = []


def registra_agente(bus, log=print):
    """Agente di accoppiamento che accetta tutto: il clone manda una Security Request a ogni
    connessione e, se il server la rifiuta subito, chiude il collegamento dopo ~3 s."""
    import dbus.service

    class Agente(dbus.service.Object):
        @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
        def Release(self):
            pass

        @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
        def RequestAuthorization(self, device):
            log("agente: autorizzazione %s" % device[-17:])

        @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
        def RequestConfirmation(self, device, passkey):
            log("agente: conferma %s" % device[-17:])

        @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
        def AuthorizeService(self, device, uuid):
            pass

        @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
        def Cancel(self):
            log("agente: annullato")

    percorso = "/nyxi/agente"
    _agente.append(Agente(bus, percorso))
    am = dbus.Interface(bus.get_object(BLUEZ, "/org/bluez"), "org.bluez.AgentManager1")
    am.RegisterAgent(percorso, "NoInputNoOutput")
    am.RequestDefaultAgent(percorso)
    ad = dbus.Interface(bus.get_object(BLUEZ, "/org/bluez/hci0"), PROPS)
    ad.Set("org.bluez.Adapter1", "Pairable", dbus.Boolean(True))


def gira(secondi=0.0, finche=None):
    """Fa girare il ciclo GLib per `secondi`, o finche' `finche()` e' vero. Ritorna finche()."""
    ctx = GLib.MainContext.default()
    fine = time.monotonic() + secondi
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if finche is not None and finche():
            return True
        if time.monotonic() >= fine:
            return finche() if finche else False
        time.sleep(0.002)


def oggetti(bus):
    om = dbus.Interface(bus.get_object(BLUEZ, "/"), "org.freedesktop.DBus.ObjectManager")
    return om.GetManagedObjects()


def trova_switch2(bus):
    """Ritorna {path: (lato, host_mac, rssi)} per i dispositivi che si annunciano come Joy-Con 2."""
    trovati = {}
    for path, ifs in oggetti(bus).items():
        d = ifs.get(DEV)
        if not d or "ManufacturerData" not in d:
            continue
        for cid, dati in d["ManufacturerData"].items():
            dati = bytes(dati)
            if int(cid) != NINTENDO or len(dati) < 16:
                continue
            pid = dati[5] | dati[6] << 8
            lato = {PID_L: "L", PID_R: "R"}.get(pid)
            if lato:
                trovati[str(path)] = (lato, dati[10:16][::-1].hex(":"), int(d.get("RSSI", 0)))
    return trovati


class Meta:
    """Una meta' del controller collegata via BLE."""

    def __init__(self, bus, path, lato, log=print):
        self.bus, self.path, self.lato, self.log = bus, path, lato, log
        self.dev = dbus.Interface(bus.get_object(BLUEZ, path), DEV)
        self.props = dbus.Interface(bus.get_object(BLUEZ, path), PROPS)
        self.car = {}      # uuid -> path
        self.desc = {}     # (uuid car, uuid desc) -> path
        self.risposte = []
        self.su_report = None
        self.su_perso = None
        self.su_unificato = None
        self._ricevitori = []
        self.flash = {}
        self.t0 = time.monotonic()

    # --- collegamento -------------------------------------------------
    def collegato(self):
        try:
            return bool(self.props.Get(DEV, "Connected"))
        except dbus.DBusException:
            return False

    def collega(self, timeout=20):
        esito = {}
        self.dev.Connect(reply_handler=lambda: esito.setdefault("ok", True),
                         error_handler=lambda e: esito.setdefault("err", e), timeout=timeout)
        gira(timeout + 1, lambda: esito)
        if "err" in esito or not esito:
            raise RuntimeError("connessione fallita: %s" % esito.get("err", "timeout"))
        if not gira(15, lambda: bool(self.props.Get(DEV, "ServicesResolved"))):
            raise RuntimeError("servizi GATT non risolti")
        for p, ifs in oggetti(self.bus).items():
            if not p.startswith(self.path + "/"):
                continue
            if CHR in ifs:
                self.car[str(ifs[CHR]["UUID"])] = str(p)
            if DSC in ifs:
                padre = str(ifs[DSC]["Characteristic"])
                self.desc[(padre, str(ifs[DSC]["UUID"]))] = str(p)
        self._ricevitori.append(self.bus.add_signal_receiver(
            self._prop, "PropertiesChanged", PROPS, path_keyword="path"))

    def scollega(self):
        for r in self._ricevitori:
            r.remove()
        self._ricevitori = []
        try:
            self.dev.Disconnect()
        except dbus.DBusException:
            pass

    def _prop(self, iface, cambiati, _inv, path=None):
        if path == self.path and iface == DEV and "Connected" in cambiati and not cambiati["Connected"]:
            if self.su_perso:
                self.su_perso(self)
            return
        if iface != CHR or "Value" not in cambiati or not path.startswith(self.path + "/"):
            return
        v = bytes(cambiati["Value"])
        if path == self.car.get(LATO[self.lato]["inp"]):
            if self.su_report:
                self.su_report(self, v)
        elif path == self.car.get(UNIFIED_INPUT):
            if self.su_unificato:
                self.su_unificato(self, v)
        else:
            self.risposte.append((path, v))

    # --- GATT ----------------------------------------------------------
    def _c(self, uuid):
        return dbus.Interface(self.bus.get_object(BLUEZ, self.car[uuid]), CHR)

    def scrivi(self, uuid, dati, risposta=False):
        self._c(uuid).WriteValue(dbus.Array(bytes(dati), signature="y"),
                                 {"type": "request" if risposta else "command"})

    def notifiche(self, uuid):
        if uuid not in self.car:
            return False
        try:
            self._c(uuid).StartNotify()
            return True
        except dbus.DBusException as e:
            self.log("notify %s: %s" % (uuid[:8], e.get_dbus_message()))
            return False

    def scrivi_descrittore(self, uuid_car, uuid_desc, dati):
        p = self.desc.get((self.car.get(uuid_car), uuid_desc))
        if not p:
            return False
        try:
            dbus.Interface(self.bus.get_object(BLUEZ, p), DSC).WriteValue(
                dbus.Array(bytes(dati), signature="y"), {})
            return True
        except dbus.DBusException as e:
            self.log("descrittore: %s" % e.get_dbus_message())
            return False

    # --- protocollo console -----------------------------------------------
    def invia(self, cmd, attesa=0.7):
        """Manda un comando sul canale del lato e ritorna la risposta (dall'intestazione), o None."""
        self.risposte.clear()
        self.scrivi(LATO[self.lato]["cmd"], PREFISSO + cmd)
        trovato = []

        def cerca():
            while self.risposte:
                _, v = self.risposte.pop(0)
                for i in range(0, len(v) - 7):
                    if v[i] == cmd[0] and v[i + 1] == 0x01 and v[i + 3] == cmd[3]:
                        trovato.append(v[i:])
                        return True
            return False

        gira(attesa, cerca)
        r = trovato[0] if trovato else None
        self.log("%7.3f TX %s -> %s" % (time.monotonic() - self.t0, cmd.hex(), r.hex() if r else "nessuna risposta"))
        return r

    def leggi(self, lung, indirizzo):
        r = self.invia(leggi_flash(lung, indirizzo))
        if r and len(r) >= 16 + lung:
            self.flash[indirizzo] = r[16:16 + lung]
            return self.flash[indirizzo]
        return None

    def sessione(self, maschera_led=0x01, feature=0x37):
        lato = LATO[self.lato]
        if SESSION_START in self.car:
            try:
                self.scrivi(SESSION_START, b"\x01\x00", risposta=True)
            except dbus.DBusException as e:
                self.log("session start: %s" % e.get_dbus_message())
        self.notifiche(RESPONSE)
        self.notifiche(lato["ext"])
        self.invia(comando(0x07, 0x01))
        self.leggi(0x40, 0x013000)
        self.invia(comando(0x10, 0x01))
        self.invia(comando(0x16, 0x01))
        self.invia(comando(0x0A, 0x02, bytes([3, 0, 0, 0])))
        self.invia(led(maschera_led))
        self.invia(comando(0x0C, 0x02, bytes([feature, 0, 0, 0])))
        self.leggi(0x40, 0x013080)
        self.leggi(0x40, 0x1FC040)
        self.leggi(0x10, 0x013040)
        self.leggi(0x18, 0x013100)
        self.invia(comando(0x11, 0x03))
        self.leggi(0x20, 0x013060)
        self.invia(comando(0x0A, 0x08, bytes([0x01, 0x59, 0x09, 0, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0x35,
                                              0x00, 0x46, 0, 0, 0, 0, 0, 0, 0, 0])))
        self.invia(comando(0x11, 0x01))
        self.invia(comando(0x0C, 0x04, bytes([feature, 0, 0, 0])))
        self.scrivi_descrittore(lato["inp"], REPORT_RATE, b"\x85\x00")
        return self.notifiche(lato["inp"])
