#!/usr/bin/env python3
"""Cerca annunci BLE di controller Switch 2 (produttore 0x0553) e NYXI in modalita' app (0x6c42).

Uso: scan.py [secondi]
"""
import sys
import time
import dbus
import dbus.mainloop.glib
from gi.repository import GLib

secondi = float(sys.argv[1]) if len(sys.argv) > 1 else 15
dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()
adapter = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/hci0"), "org.bluez.Adapter1")
t0 = time.time()
visti = {}


def mostra(path, props):
    md = props.get("ManufacturerData")
    if md is None:
        return
    for cid, dati in md.items():
        if int(cid) not in (0x0553, 0x6C42):
            continue
        dati = bytes(dati)
        chiave = (path, int(cid), dati)
        if chiave in visti:
            continue
        visti[chiave] = 1
        print("%6.2f %s cid=%04x %s" % (time.time() - t0, path[-17:].replace("_", ":"), int(cid), dati.hex()),
              flush=True)


def aggiunto(path, ifs):
    if "org.bluez.Device1" in ifs:
        mostra(path, ifs["org.bluez.Device1"])


def cambiato(iface, cambiati, _inv, path=None):
    if iface == "org.bluez.Device1":
        mostra(path, cambiati)


bus.add_signal_receiver(aggiunto, "InterfacesAdded", "org.freedesktop.DBus.ObjectManager")
bus.add_signal_receiver(cambiato, "PropertiesChanged", "org.freedesktop.DBus.Properties", path_keyword="path")
om = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
for p, ifs in om.GetManagedObjects().items():
    aggiunto(p, ifs)
adapter.SetDiscoveryFilter({"Transport": "le", "DuplicateData": True})
adapter.StartDiscovery()
loop = GLib.MainLoop()
GLib.timeout_add(int(secondi * 1000), loop.quit)
loop.run()
try:
    adapter.StopDiscovery()
except dbus.DBusException:
    pass
