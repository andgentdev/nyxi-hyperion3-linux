#!/usr/bin/env python3
"""Infrared commands to a TV through a SwitchBot Hub (SwitchBot Cloud API v1.1).

Usage:
  tv.py elenco              list the devices and infrared remotes of the account
  tv.py accendi | spegni | power     power (on many TVs the same button toggles)
  tv.py vol+ | vol- [N]     N presses (default 1)
  tv.py ch+ | ch- | canale N
  tv.py tasto "NAME"        a learned button of a remote, by its exact name (case matters)

Credentials: ~/.config/switchbot/credenziali, mode 600, written by set-credentials.sh:
  token=...
  secret=...
  tv=<deviceId>        optional: the TV remote, if the account has more than one
  tasti=<deviceId>     optional: the remote that holds the learned buttons

Preset buttons of a "TV" type remote other than power, volume and channel are not reachable through
the API. Learn them on a remote of type "Others" and send them with "tasto"."""
import base64, hashlib, hmac, json, os, sys, time, urllib.request, uuid

CRED = os.path.expanduser("~/.config/switchbot/credenziali")
API = "https://api.switch-bot.com/v1.1"
LOG = os.path.expanduser("~/.cache/tv-switchbot.log")


def leggi_cred():
    c = {}
    try:
        for r in open(CRED):
            if "=" in r:
                k, v = r.strip().split("=", 1)
                c[k.strip()] = (v.split() or [""])[-1]   # ignora testo incollato prima del valore
    except FileNotFoundError:
        sys.exit("Missing credentials: run set-credentials.sh")
    return c


def chiama(cred, metodo, percorso, corpo=None):
    t = str(int(time.time() * 1000))
    nonce = str(uuid.uuid4())
    firma = base64.b64encode(hmac.new(cred["secret"].encode(), (cred["token"] + t + nonce).encode(),
                                      hashlib.sha256).digest()).decode()
    req = urllib.request.Request(API + percorso, method=metodo,
                                 data=json.dumps(corpo).encode() if corpo is not None else None,
                                 headers={"Authorization": cred["token"], "sign": firma, "t": t,
                                          "nonce": nonce, "Content-Type": "application/json; charset=utf8"})
    with urllib.request.urlopen(req, timeout=8) as r:
        risp = json.load(r)
    if risp.get("statusCode") != 100:
        raise RuntimeError(f"SwitchBot: {risp.get('statusCode')} {risp.get('message')}")
    return risp.get("body")


def id_tv(cred):
    if cred.get("tv"):
        return cred["tv"]
    ir = chiama(cred, "GET", "/devices").get("infraredRemoteList", [])
    tv = [d for d in ir if d.get("remoteType", "").lower().startswith(("tv", "diy tv"))]
    if len(tv) != 1:
        sys.exit(f"Found {len(tv)} TV remotes: add tv=<deviceId> to {CRED} (see 'tv.py elenco')")
    return tv[0]["deviceId"]


CACHE = os.path.expanduser("~/.cache/tv-switchbot-id.json")


def id_tasti(cred):
    """Remote used for learned buttons: tasti=<deviceId> from the credentials file, otherwise the first
    remote of type "Others" (preset buttons of TV remotes, such as Input, are not reachable by the API)."""
    if cred.get("tasti"):
        return cred["tasti"]
    ir = chiama(cred, "GET", "/devices").get("infraredRemoteList", [])
    altri = [d for d in ir if d.get("remoteType", "").lower() == "others"]
    return altri[0]["deviceId"] if altri else id_tv(cred)


def dispositivo(cred, tipo):
    """deviceId da usare, ricordato in cache per non chiedere l'elenco a SwitchBot a ogni pressione."""
    chiave = "tasti" if tipo == "customize" else "tv"
    try:
        cache = json.load(open(CACHE))
    except (OSError, ValueError):
        cache = {}
    if chiave not in cache:
        cache[chiave] = id_tasti(cred) if chiave == "tasti" else id_tv(cred)
        with open(CACHE, "w") as f:
            json.dump(cache, f)
    return cache[chiave]


def invia(cred, comando, parametro="default", tipo="command"):
    corpo = {"command": comando, "parameter": parametro, "commandType": tipo}
    try:
        chiama(cred, "POST", f"/devices/{dispositivo(cred, tipo)}/commands", corpo)
    except RuntimeError:
        # telecomando cambiato nell'app? dimentica la cache e riprova una volta
        try:
            os.remove(CACHE)
        except OSError:
            pass
        chiama(cred, "POST", f"/devices/{dispositivo(cred, tipo)}/commands", corpo)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%F %T')} {comando} {parametro} {tipo}\n")


def main(a):
    if not a:
        sys.exit(__doc__)
    cred = leggi_cred()
    cmd, resto = a[0], a[1:]
    n = int(resto[0]) if resto and resto[0].isdigit() else 1
    if cmd == "elenco":
        b = chiama(cred, "GET", "/devices")
        for d in b.get("deviceList", []):
            print(f"dispositivo  {d['deviceId']}  {d.get('deviceType')}  {d.get('deviceName')}")
        for d in b.get("infraredRemoteList", []):
            print(f"telecomando  {d['deviceId']}  {d.get('remoteType')}  {d.get('deviceName')}")
    elif cmd in ("accendi", "spegni", "power"):
        invia(cred, "turnOn" if cmd == "accendi" else "turnOff")
    elif cmd in ("vol+", "vol-"):
        for i in range(n):
            invia(cred, "volumeAdd" if cmd == "vol+" else "volumeSub")
    elif cmd in ("ch+", "ch-"):
        invia(cred, "channelAdd" if cmd == "ch+" else "channelSub")
    elif cmd == "canale":
        invia(cred, "SetChannel", str(n))
    elif cmd == "tasto":
        invia(cred, " ".join(resto), "default", "customize")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
