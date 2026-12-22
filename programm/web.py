#!/usr/bin/env python3
"""Handheld-CCTV Webseite: Aufnahmen ansehen/herunterladen/löschen, WLAN einstellen.

Läuft als Dienst kamera-web.service auf Port 8080.
  Heimnetz:  http://handheld-cctv.local:8080
  Hotspot:   WLAN "Handheld-CCTV", dann http://10.42.0.1:8080
"""
import os
import html
import json
import shutil
import zipfile
import threading
import subprocess
import urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = 8080
USB_MOUNT = "/mnt/usb"
SD_ORDNER = os.path.expanduser("~/aufnahmen")
HOTSPOT = "Handheld-Hotspot"
TW, TH = 144, 108


# ---------------------------------------------------------------- Dateien
def speicherort():
    basis = os.path.join(USB_MOUNT, "aufnahmen") if os.path.ismount(USB_MOUNT) else SD_ORDNER
    for sub in ("fotos", "videos", ".vorschau"):
        os.makedirs(os.path.join(basis, sub), exist_ok=True)
    return basis


def dateien():
    basis = speicherort()
    liste = []
    for sub, endung in (("fotos", ".jpg"), ("videos", ".mkv")):
        for n in os.listdir(os.path.join(basis, sub)):
            if n.lower().endswith(endung) and not n.startswith("."):
                liste.append((sub, n))
    liste.sort(key=lambda e: e[1][4:], reverse=True)
    return liste


def sicherer_pfad(sub, name):
    """Nur Dateien direkt in fotos/ oder videos/ zulassen."""
    if sub not in ("fotos", "videos") or "/" in name or name.startswith("."):
        return None
    p = os.path.join(speicherort(), sub, name)
    return p if os.path.isfile(p) else None


def vorschau(sub, name):
    basis = speicherort()
    vp = os.path.join(basis, ".vorschau", name + ".jpg")
    if not os.path.exists(vp) and sub == "fotos":
        try:
            from PIL import Image
            im = Image.open(os.path.join(basis, sub, name))
            im.draft("RGB", (TW, TH))
            im.convert("RGB").resize((TW, TH)).save(vp, quality=85)
        except Exception as e:
            print("Vorschau:", e)
    return vp if os.path.exists(vp) else None


def als_mp4(mkv):
    """MKV ohne Neukodieren in MP4 umpacken (läuft auf allen Handys)."""
    ziel = mkv[:-4] + ".tmp.mp4"
    with open(mkv, "rb") as f:                  # Tonspur steht im Kopf der Datei
        mit_ton = b"A_AAC" in f.read(65536)
    ton = ["d.audio_0", "!", "queue", "!", "aacparse", "!", "m."] if mit_ton else []
    r = subprocess.run(
        ["gst-launch-1.0", "-q", "filesrc", f"location={mkv}", "!", "matroskademux", "name=d",
         "d.video_0", "!", "queue", "!", "h264parse", "!", "mp4mux", "name=m", "faststart=true", "!",
         "filesink", f"location={ziel}"] + ton,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=600)
    if r.returncode != 0 or not os.path.exists(ziel):
        print("MP4:", r.stderr.decode(errors="replace"))
        return None
    return ziel


# ---------------------------------------------------------------- WLAN (nmcli)
def nmcli(*args, root=False):
    cmd = (["sudo", "-n", "nmcli"] if root else ["nmcli"]) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def hotspot_aktiv():
    _, out = nmcli("-t", "-e", "no", "-f", "NAME", "connection", "show", "--active")
    return HOTSPOT in out.splitlines()


def gespeicherte_wlans():
    _, out = nmcli("-t", "-e", "no", "-f", "NAME,TYPE", "connection", "show")
    res = []
    for z in out.splitlines():
        if ":" not in z:
            continue
        name, typ = z.rsplit(":", 1)
        if typ == "802-11-wireless" and name != HOTSPOT:
            res.append(name)
    return res


def wlans_in_der_naehe():
    _, out = nmcli("-t", "-e", "no", "-f", "SSID,SIGNAL", "device", "wifi", "list", "--rescan", "no")
    netze = {}
    for z in out.splitlines():
        if ":" not in z:
            continue
        ssid, signal = z.rsplit(":", 1)
        if ssid and ssid != "Handheld-CCTV":
            netze[ssid] = max(netze.get(ssid, 0), int(signal or 0))
    return sorted(netze.items(), key=lambda e: -e[1])


def wlan_speichern(ssid, passwort):
    nmcli("connection", "delete", "id", ssid, root=True)
    args = ["connection", "add", "type", "wifi", "con-name", ssid, "ssid", ssid,
            "connection.autoconnect", "yes", "802-11-wireless.powersave", "2"]
    if passwort:
        args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", passwort]
    return nmcli(*args, root=True)


def wechseln_spaeter(ssid):
    """Hotspot beenden und ins neue WLAN wechseln; klappt das nicht, Hotspot wieder an."""
    def ablauf():
        import time
        time.sleep(5)
        nmcli("connection", "down", HOTSPOT, root=True)
        code, out = nmcli("connection", "up", "id", ssid, root=True)
        if code != 0:
            print("WLAN-Wechsel fehlgeschlagen:", out)
            nmcli("connection", "up", HOTSPOT, root=True)
    threading.Thread(target=ablauf, daemon=True).start()


# ---------------------------------------------------------------- HTML
STIL = """
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 /* 90er-Videorekorder-Stil, passend zur App */
 body{font-family:"DejaVu Sans Mono",Menlo,Consolas,"Courier New",monospace;font-weight:bold;
      background:#1018a0;color:#f0f0f0;margin:0;padding:12px;text-transform:uppercase;letter-spacing:.03em}
 a{color:#fadc3c;text-decoration:none}
 .kopf{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #f0f0f0;
       padding-bottom:10px;margin-bottom:12px;gap:8px;flex-wrap:wrap}
 h1{font-size:1.25em;margin:0}
 .leiste{display:flex;gap:8px;flex-wrap:wrap}
 .knopf{background:transparent;color:#f0f0f0;border:2px solid #f0f0f0;padding:8px 12px;font:inherit;
        text-transform:uppercase;cursor:pointer;display:inline-block}
 .knopf:active{background:#f0f0f0;color:#1018a0}
 .gelb{border-color:#fadc3c;color:#fadc3c} .rot{border-color:#ff5050;color:#ff6060}
 .hinweis{font-size:.8em;color:#c8ccff;text-transform:none}
 .gitter{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
 .kachel{border:2px solid #f0f0f0;background:#000}
 .bild{position:relative;display:block}
 .bild img{width:100%;aspect-ratio:4/3;object-fit:cover;display:block;background:#333}
 .osd{position:absolute;color:#fff;font-size:.85em;
      text-shadow:-1px -1px 0 #000,1px -1px 0 #000,-1px 1px 0 #000,1px 1px 0 #000}
 .nr{top:4px;left:6px} .typ{top:4px;right:6px} .vid{color:#ff5050}
 .play{top:50%;left:50%;transform:translate(-50%,-50%);font-size:2em}
 .info{display:flex;justify-content:space-between;align-items:center;padding:6px;font-size:.75em;
       background:#1018a0;border-top:2px solid #f0f0f0;gap:4px}
 .info form{display:inline} .klein{padding:3px 7px;font-size:.95em}
 input{font:inherit;text-transform:none;padding:8px;border:2px solid #f0f0f0;background:#000a60;
       color:#f0f0f0;width:100%;box-sizing:border-box}
 .box{border:2px solid #f0f0f0;outline:1px solid #f0f0f0;outline-offset:-6px;padding:14px;margin-bottom:14px}
 h2{font-size:1.05em;margin:22px 0 10px;display:flex;justify-content:space-between;align-items:center;gap:8px}
 .wahl{position:absolute;bottom:6px;left:6px;width:26px;height:26px;accent-color:#fadc3c;margin:0}
 .kachel.an{border-color:#fadc3c;outline:2px solid #fadc3c}
 .auswahl{position:sticky;bottom:0;background:#1018a0;border-top:2px solid #f0f0f0;margin:16px -12px -12px;
          padding:10px 12px;display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap}
 ul{padding-left:0;list-style:none} li{margin:8px 0;display:flex;justify-content:space-between;align-items:center;gap:8px}
</style>
"""


def seite(titel, inhalt):
    return (f"<!DOCTYPE html><html lang='de'><head><meta charset='utf-8'><title>{titel}</title>"
            f"{STIL}</head><body>{inhalt}</body></html>")


def kachel_html(nr, sub, name):
    q = urllib.parse.quote(name)
    e = html.escape(name)
    video = sub == "videos"
    # Link und Name enden auf .mp4: manche Browser nehmen den Dateinamen aus dem Link
    ziel = e[:-4] + ".mp4" if video else e
    link = f"/mp4/{urllib.parse.quote(name[:-4])}.mp4" if video else f"/datei/fotos/{q}"
    datum = f"{e[10:12]}-{e[8:10]}-{e[6:8]} {e[13:15]}:{e[15:17]}"   # TT-MM-JJ HH:MM
    play = "<span class='osd play'>&#9654;</span>" if video else ""
    return (
        f"<div class='kachel'><div class='bild'><a href='{link}' download='{ziel}'>"
        f"<img loading='lazy' src='/vorschau/{sub}/{q}' alt=''>{play}</a>"
        f"<span class='osd nr'>{nr:03d}</span>"
        f"<span class='osd typ{' vid' if video else ''}'>{'VID' if video else 'IMG'}</span>"
        f"<input class='wahl' type='checkbox' name='f' value='{sub}/{e}'></div>"
        f"<div class='info'><span>{datum}</span></div></div>")


def galerie_html():
    liste = dateien()
    ort = "USB" if os.path.ismount(USB_MOUNT) else "SD"
    teile = []
    for sub, titel in (("fotos", "PHOTOS"), ("videos", "VIDEOS")):
        eintraege = [(i, n) for i, (s_, n) in enumerate(liste, 1) if s_ == sub]
        if not eintraege:
            continue
        kacheln = "".join(kachel_html(i, sub, n) for i, n in eintraege)
        teile.append(
            f"<h2>&#9632; {titel} ({len(eintraege)})"
            f"<button type='button' class='knopf klein' onclick=\"alle('{sub}')\">ALL</button></h2>"
            f"<div class='gitter' id='{sub}'>{kacheln}</div>")
    leer = "<p>NO RECORDINGS</p>" if not liste else ""
    inhalt = (
        f"<div class='kopf'><h1>&#9632; PLAYBACK &middot; {len(liste)} FILES &middot; {ort}</h1>"
        "<div class='leiste'><a class='knopf' href='/einstellungen'>WLAN SETUP</a></div></div>"
        "<p class='hinweis'>Bild antippen = einzeln herunterladen (Videos als MP4). "
        "Haken setzen = mehrere auswählen, dann unten als ZIP laden oder löschen.</p>"
        f"{leer}<form method='post' id='form'>{''.join(teile)}"
        "<div class='auswahl'><span id='zahl'>0 SELECTED</span><span class='leiste'>"
        "<button class='knopf gelb' formaction='/zip'>ZIP DOWNLOAD</button>"
        "<button class='knopf rot' formaction='/loeschen' onclick=\"return loeschen()\">DELETE</button>"
        "</span></div></form>"
        "<script>"
        "const form=document.getElementById('form');"
        "function zaehlen(){let n=0;form.querySelectorAll('.wahl').forEach(c=>{"
        " c.closest('.kachel').classList.toggle('an',c.checked);if(c.checked)n++;});"
        " document.getElementById('zahl').textContent=n+' SELECTED';return n;}"
        "function alle(id){const cs=[...document.querySelectorAll('#'+id+' .wahl')];"
        " const an=!cs.every(c=>c.checked);cs.forEach(c=>c.checked=an);zaehlen();}"
        "function loeschen(){const n=zaehlen();if(!n){alert('Nichts ausgewählt');return false;}"
        " return confirm(n+' Datei(en) wirklich löschen?');}"
        "form.addEventListener('change',zaehlen);"
        "form.addEventListener('submit',e=>{if(!zaehlen()){e.preventDefault();alert('Nichts ausgewählt');}"
        " else if(e.submitter&&e.submitter.formAction.endsWith('/zip'))setTimeout(()=>{"
        " form.querySelectorAll('.wahl').forEach(c=>c.checked=false);zaehlen();},500);});"
        "</script>")
    return seite("HANDHELD-CCTV", inhalt)


def einstellungen_html(meldung=""):
    hs = hotspot_aktiv()
    modus = ("Die Kamera ist gerade im <b>Hotspot-Modus</b> (WLAN „Handheld-CCTV“)." if hs
             else "Die Kamera ist mit einem WLAN verbunden.")
    gespeichert = "".join(
        f"<li>{html.escape(n)} <form method='post' action='/wlan/loeschen' style='display:inline'"
        f" onsubmit=\"return confirm('WLAN {html.escape(n)} entfernen?')\">"
        f"<input type='hidden' name='name' value='{html.escape(n)}'>"
        f"<button class='knopf klein rot'>DEL</button></form></li>"
        for n in gespeicherte_wlans()) or "<li>keine</li>"
    optionen = "".join(f"<option value='{html.escape(s)}'>" for s, _ in wlans_in_der_naehe())
    meld = f"<div class='box hinweis' style='border-color:#fadc3c'>{meldung}</div>" if meldung else ""
    inhalt = (
        "<div class='kopf'><h1>&#9632; WLAN SETUP</h1>"
        "<div class='leiste'><a class='knopf' href='/'>&lt;&lt; PLAYBACK</a></div></div>"
        f"{meld}<p class='hinweis'>{modus}</p>"
        "<div class='box'><b>WLAN hinzufügen</b>"
        "<form method='post' action='/wlan/neu'>"
        "<p>Netzwerkname (aus der Liste wählen oder eintippen)<br>"
        f"<input name='ssid' list='netze' required autocomplete='off'><datalist id='netze'>{optionen}</datalist></p>"
        "<p>Passwort<br><input name='pw' type='password' autocomplete='off'></p>"
        "<button class='knopf'>Speichern und verbinden</button></form></div>"
        f"<div class='box'><b>Gespeicherte WLANs</b><ul>{gespeichert}</ul></div>"
        "<div class='box'><b>Hotspot-Passwort ändern</b> (mind. 8 Zeichen)"
        "<form method='post' action='/hotspot/passwort'><p><input name='pw' type='password' minlength='8' required></p>"
        "<button class='knopf'>Ändern</button></form>"
        "<p style='font-size:.85em;color:#aaa'>Der Hotspot startet automatisch beim Einschalten, "
        "wenn kein gespeichertes WLAN in Reichweite ist.</p></div>")
    return seite("WLAN-Einstellungen", inhalt)


# ---------------------------------------------------------------- Server
class Handler(BaseHTTPRequestHandler):
    def antwort(self, code, body, typ="text/html; charset=utf-8"):
        daten = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        self.wfile.write(daten)

    def weiter(self, ziel="/"):
        self.send_response(303)
        self.send_header("Location", ziel)
        self.end_headers()

    def datei_senden(self, pfad, typ, name=None):
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(os.path.getsize(pfad)))
        if name:
            self.send_header("Content-Disposition",
                             f"attachment; filename=\"{urllib.parse.quote(name)}\"; "
                             f"filename*=UTF-8''{urllib.parse.quote(name)}")
        self.end_headers()
        with open(pfad, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def formular(self):
        """Formularfelder; Felder mit mehreren Werten (Auswahl 'f') als Liste."""
        laenge = int(self.headers.get("Content-Length", 0))
        daten = self.rfile.read(laenge).decode()
        roh = urllib.parse.parse_qs(daten)
        f = {k: v[0] for k, v in roh.items()}
        f["f"] = roh.get("f", [])
        return f

    @staticmethod
    def auswahl(f):
        """Ausgewählte Dateien als (sub, name, pfad), nur gültige."""
        res = []
        for eintrag in f.get("f", []):
            sub, _, name = eintrag.partition("/")
            p = sicherer_pfad(sub, name)
            if p:
                res.append((sub, name, p))
        return res

    def do_GET(self):
        pfad = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        teile = pfad.strip("/").split("/")
        try:
            if pfad == "/":
                return self.antwort(200, galerie_html())
            if pfad == "/einstellungen":
                return self.antwort(200, einstellungen_html())
            if teile[0] == "datei" and len(teile) == 3:
                p = sicherer_pfad(teile[1], teile[2])
                if p:
                    return self.datei_senden(p, "image/jpeg", teile[2])
            if teile[0] == "vorschau" and len(teile) == 3 and sicherer_pfad(teile[1], teile[2]):
                vp = vorschau(teile[1], teile[2])
                if vp:
                    return self.datei_senden(vp, "image/jpeg")
            if teile[0] == "mp4" and len(teile) == 2:
                name = os.path.splitext(teile[1])[0]
                p = sicherer_pfad("videos", name + ".mkv")
                if p:
                    mp4 = als_mp4(p)
                    if mp4:
                        try:
                            return self.datei_senden(mp4, "video/mp4", name + ".mp4")
                        finally:
                            os.remove(mp4)
            if pfad == "/zip":
                return self.zip_senden()
            self.antwort(404, seite("Nicht gefunden", "<p>Nicht gefunden. <a href='/'>Zurück</a></p>"))
        except (BrokenPipeError, ConnectionResetError):
            pass

    def zip_senden(self, nur=None):
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", "attachment; filename=handheld-cctv.zip")
        self.send_header("Connection", "close")
        self.end_headers()
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED) as z:
            liste = nur if nur is not None else [(s_, n, sicherer_pfad(s_, n)) for s_, n in dateien()]
            for sub, name, p in liste:
                if not p:
                    continue
                if sub == "videos":
                    mp4 = als_mp4(p)
                    if mp4:
                        z.write(mp4, f"videos/{name[:-4]}.mp4")
                        os.remove(mp4)
                else:
                    z.write(p, f"fotos/{name}")
        self.close_connection = True

    def do_POST(self):
        pfad = urllib.parse.urlparse(self.path).path
        f = self.formular()
        if pfad == "/zip":
            return self.zip_senden(self.auswahl(f))
        if pfad == "/loeschen":
            for sub, name, p in self.auswahl(f):
                os.remove(p)
                vp = os.path.join(speicherort(), ".vorschau", name + ".jpg")
                for x in (vp, vp[:-4] + ".dauer"):
                    if os.path.exists(x):
                        os.remove(x)
            return self.weiter("/")
        if pfad == "/wlan/neu":
            ssid = f.get("ssid", "").strip()
            pw = f.get("pw", "")
            if not ssid:
                return self.antwort(200, einstellungen_html("Bitte einen Netzwerknamen angeben."))
            if pw and len(pw) < 8:
                return self.antwort(200, einstellungen_html("WLAN-Passwörter haben mindestens 8 Zeichen."))
            code, out = wlan_speichern(ssid, pw)
            if code != 0:
                return self.antwort(200, einstellungen_html("Speichern fehlgeschlagen: " + html.escape(out)))
            e = html.escape(ssid)
            if hotspot_aktiv():
                wechseln_spaeter(ssid)
                return self.antwort(200, einstellungen_html(
                    f"Gespeichert. Die Kamera wechselt in 5 Sekunden ins WLAN <b>{e}</b>. Verbinde dein "
                    f"Gerät ebenfalls mit {e} und öffne dann <b>http://handheld-cctv.local:8080</b>. "
                    "Klappt die Verbindung nicht, startet der Hotspot nach etwa einer Minute wieder."))
            return self.antwort(200, einstellungen_html(f"WLAN <b>{e}</b> gespeichert."))
        if pfad == "/wlan/loeschen":
            name = f.get("name", "")
            if name and name != HOTSPOT:
                nmcli("connection", "delete", "id", name, root=True)
            return self.weiter("/einstellungen")
        if pfad == "/hotspot/passwort":
            pw = f.get("pw", "")
            if len(pw) < 8:
                return self.antwort(200, einstellungen_html("Mindestens 8 Zeichen."))
            nmcli("connection", "modify", HOTSPOT, "wifi-sec.psk", pw, root=True)
            return self.antwort(200, einstellungen_html(
                "Hotspot-Passwort geändert. Es gilt ab dem nächsten Start des Hotspots."))
        self.antwort(404, "Nicht gefunden")

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    print(f"Webseite auf Port {PORT}")
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
