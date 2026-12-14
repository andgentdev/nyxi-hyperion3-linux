#!/usr/bin/env python3
"""Sonda GATT per le meta' NYXI: elenca servizi/caratteristiche e ascolta le notifiche.

Uso: gatt_sonda.py MAC [secondi] [--scrivi UUID HEX]...
"""
import sys
import time
import dbus
import dbus.mainloop.glib
from gi.repository import GLib

BLUEZ = "org.bluez"


def main():
    mac = sys.argv[1]
    secondi = 8
    scritture = []
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--scrivi":
            scritture.append((args[i + 1].lower(), bytes.fromhex(args[i + 2])))
            i += 3
        else:
            secondi = float(args[i])
            i += 1

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    om = dbus.Interface(bus.get_object(BLUEZ, "/"), "org.freedesktop.DBus.ObjectManager")
    base = "/org/bluez/hci0/dev_" + mac.upper().replace(":", "_")
    oggetti = om.GetManagedObjects()
    car = {}
    for path, ifs in sorted(oggetti.items()):
        if not path.startswith(base):
            continue
        if "org.bluez.Device1" in ifs:
            d = ifs["org.bluez.Device1"]
            print("DEVICE", d.get("Name"), "connected", bool(d.get("Connected")),
                  "resolved", bool(d.get("ServicesResolved")))
        if "org.bluez.GattService1" in ifs:
            print("SERVIZIO", path[len(base):], ifs["org.bluez.GattService1"]["UUID"])
        if "org.bluez.GattCharacteristic1" in ifs:
            c = ifs["org.bluez.GattCharacteristic1"]
            flags = [str(f) for f in c["Flags"]]
            print("  CAR", path[len(base):], c["UUID"], flags)
            car[path] = (str(c["UUID"]), flags)

    t0 = time.time()
    conta = {}

    def notifica(uuid):
        def f(iface, cambiati, _inval):
            if "Value" in cambiati:
                v = bytes(cambiati["Value"])
                conta[uuid] = conta.get(uuid, 0) + 1
                if conta[uuid] <= 40 or conta[uuid] % 50 == 0:
                    print("%7.3f N %s [%d] %s" % (time.time() - t0, uuid[4:8], len(v), v.hex()))
        return f

    for path, (uuid, flags) in car.items():
        obj = bus.get_object(BLUEZ, path)
        ch = dbus.Interface(obj, "org.bluez.GattCharacteristic1")
        if "read" in flags:
            try:
                v = bytes(ch.ReadValue({}))
                print("LETTURA", uuid, v.hex(), repr(v))
            except dbus.DBusException as e:
                print("LETTURA", uuid, "ERRORE", e.get_dbus_message())
        if "notify" in flags or "indicate" in flags:
            bus.add_signal_receiver(notifica(uuid), "PropertiesChanged",
                                    "org.freedesktop.DBus.Properties", path=path)
            try:
                ch.StartNotify()
                print("NOTIFY attivo", uuid)
            except dbus.DBusException as e:
                print("NOTIFY", uuid, "ERRORE", e.get_dbus_message())

    def scrivi():
        for uuid, dati in scritture:
            for path, (u, flags) in car.items():
                if u.startswith(uuid) or u[4:8] == uuid:
                    ch = dbus.Interface(bus.get_object(BLUEZ, path), "org.bluez.GattCharacteristic1")
                    tipo = "command" if "write-without-response" in flags else "request"
                    try:
                        ch.WriteValue(dbus.Array(dati, signature="y"), {"type": tipo})
                        print("%7.3f W %s %s" % (time.time() - t0, u[4:8], dati.hex()))
                    except dbus.DBusException as e:
                        print("SCRITTURA", u, "ERRORE", e.get_dbus_message())
            time.sleep(0.15)
        return False

    GLib.timeout_add(500, scrivi)
    loop = GLib.MainLoop()
    GLib.timeout_add(int(secondi * 1000), loop.quit)
    loop.run()
    print("TOTALE notifiche", conta)


main()
