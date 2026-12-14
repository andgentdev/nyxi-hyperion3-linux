"""Dispositivi di input virtuali via /dev/uinput, senza dipendenze esterne."""
import fcntl
import os
import struct

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_REPORT = 0
BUS_BLUETOOTH = 0x05
INPUT_PROP_ACCELEROMETER = 0x06

ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ = 0, 1, 2, 3, 4, 5
ABS_HAT0X, ABS_HAT0Y = 0x10, 0x11
BTN_SOUTH, BTN_EAST, BTN_C, BTN_NORTH, BTN_WEST, BTN_Z = 0x130, 0x131, 0x132, 0x133, 0x134, 0x135
BTN_TL, BTN_TR, BTN_TL2, BTN_TR2 = 0x136, 0x137, 0x138, 0x139
BTN_SELECT, BTN_START, BTN_MODE, BTN_THUMBL, BTN_THUMBR = 0x13A, 0x13B, 0x13C, 0x13D, 0x13E
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 0x220, 0x221, 0x222, 0x223
BTN_TRIGGER_HAPPY1 = 0x2C0

_UI_DEV_CREATE = 0x5501
_UI_DEV_DESTROY = 0x5502
_UI_DEV_SETUP = 0x405C5503
_UI_ABS_SETUP = 0x401C5504
_UI_SET_EVBIT = 0x40045564
_UI_SET_KEYBIT = 0x40045565
_UI_SET_ABSBIT = 0x40045567
_UI_SET_PHYS = 0x4008556C
_UI_SET_PROPBIT = 0x4004556E


class Dispositivo:
    def __init__(self, nome, vendor, product, tasti=(), assi=None, prop=None, phys=None, versione=1, bus=BUS_BLUETOOTH):
        """assi: {codice: (min, max, fuzz, flat, risoluzione)}"""
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        self.stato = {}
        if tasti:
            fcntl.ioctl(self.fd, _UI_SET_EVBIT, EV_KEY)
            for t in tasti:
                fcntl.ioctl(self.fd, _UI_SET_KEYBIT, t)
        if assi:
            fcntl.ioctl(self.fd, _UI_SET_EVBIT, EV_ABS)
            for codice, (mn, mx, fuzz, flat, ris) in assi.items():
                fcntl.ioctl(self.fd, _UI_SET_ABSBIT, codice)
                fcntl.ioctl(self.fd, _UI_ABS_SETUP,
                            struct.pack("HHiiiiii", codice, 0, 0, mn, mx, fuzz, flat, ris))
        if prop is not None:
            fcntl.ioctl(self.fd, _UI_SET_PROPBIT, prop)
        if phys:
            fcntl.ioctl(self.fd, _UI_SET_PHYS, phys.encode() + b"\0")
        fcntl.ioctl(self.fd, _UI_DEV_SETUP,
                    struct.pack("HHHH80sI", bus, vendor, product, versione, nome.encode(), 0))
        fcntl.ioctl(self.fd, _UI_DEV_CREATE)

    def _scrivi(self, tipo, codice, valore):
        os.write(self.fd, struct.pack("llHHi", 0, 0, tipo, codice, valore))

    def aggiorna(self, tasti=None, assi=None, sempre=False):
        """Manda solo cio' che e' cambiato (o tutto, se sempre=True: serve ai sensori)."""
        cambi = False
        for tipo, valori in ((EV_KEY, tasti), (EV_ABS, assi)):
            for codice, v in (valori or {}).items():
                v = int(v)
                if sempre or self.stato.get((tipo, codice)) != v:
                    self.stato[(tipo, codice)] = v
                    self._scrivi(tipo, codice, v)
                    cambi = True
        if cambi:
            self._scrivi(EV_SYN, SYN_REPORT, 0)

    def chiudi(self):
        try:
            fcntl.ioctl(self.fd, _UI_DEV_DESTROY)
        finally:
            os.close(self.fd)
