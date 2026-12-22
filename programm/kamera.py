#!/usr/bin/env python3
"""Handheld-CCTV Touch-Kamera-App (V2)

Livebild auf dem 3,5"-Display (/dev/fb0), Foto/Video per Touch oder Taster
an GPIO 21, Galerie mit Fotos und Videos, Touch-Kalibrierung beim ersten Start.

Speicherort: USB-Stick, wenn unter /mnt/usb eingehängt, sonst ~/aufnahmen
  .../fotos   IMG_*.jpg
  .../videos  VID_*.mkv

Start:            python3 ~/cctv/kamera.py
Neu kalibrieren:  python3 ~/cctv/kamera.py --kalibrieren
"""
import os
import sys
import json
import time
import queue
import shutil
import signal
import threading
import subprocess
from datetime import datetime

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import numpy as np
import pygame
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst

# ---------------------------------------------------------------- Einstellungen
VIDEO_DEV = "/dev/video0"
FB_DEV = "/dev/fb0"
USB_MOUNT = "/mnt/usb"
SD_ORDNER = os.path.expanduser("~/aufnahmen")
KALIB_DATEI = os.path.expanduser("~/cctv/touch.json")
TASTER_GPIO = 21        # Pin 40, andere Seite an GND Pin 39
LED_GPIO = 20           # Pin 38 -> 330 Ohm -> LED -> GND Pin 34
BITRATE = 3000000
TON_KANAL = 1            # Tonbuchse am Grabber: 0 = weiß (links), 1 = rot (rechts)
VORSCHAU_FPS = 8

W, H = 480, 320          # Display (Querformat)
VW, VH = 426, 320        # Livebild 4:3
MASKS = (0xF800, 0x07E0, 0x001F, 0)

WEISS = (240, 240, 240)
SCHWARZ = (0, 0, 0)
ROT = (230, 40, 40)
GRAU = (70, 70, 70)
GRAU_HELL = (130, 130, 150)
GELB = (250, 220, 60)
BLAU = (16, 24, 160)          # Videorekorder-Blau
SCHRIFT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

# Kamera-Ansicht
BTN_AUS = pygame.Rect(6, 6, 60, 40)            # oben links
BTN_MODUS = pygame.Rect(398, 6, 78, 44)
BTN_AUSLOESER = pygame.Rect(398, 126, 78, 68)
BTN_GALERIE = pygame.Rect(398, 270, 78, 44)

# Galerie / Anzeige
BTN_ZURUECK = pygame.Rect(6, 4, 78, 38)
BTN_GALERIE_AUS = pygame.Rect(410, 4, 64, 38)  # Galerie: oben rechts
BTN_LOESCHEN = pygame.Rect(396, 4, 78, 38)
BTN_LINKS = pygame.Rect(6, 278, 78, 38)
BTN_RECHTS = pygame.Rect(396, 278, 78, 38)
BTN_A_LINKS = pygame.Rect(6, 136, 40, 48)
BTN_A_RECHTS = pygame.Rect(434, 136, 40, 48)
BTN_ABSPIELEN = pygame.Rect(200, 125, 80, 70)
# Ausschalt-Abfrage
DLG = pygame.Rect(60, 80, 360, 160)
DLG_NEIN = pygame.Rect(90, 170, 130, 48)
DLG_JA = pygame.Rect(260, 170, 130, 48)
TW, TH = 144, 108         # Vorschaubild
SPALTEN, ZEILEN = 3, 2
PRO_SEITE = SPALTEN * ZEILEN


# ---------------------------------------------------------------- Speicher
def speicherort():
    basis = os.path.join(USB_MOUNT, "aufnahmen") if os.path.ismount(USB_MOUNT) else SD_ORDNER
    for sub in ("fotos", "videos", ".vorschau"):
        os.makedirs(os.path.join(basis, sub), exist_ok=True)
    return basis


def vorschau_pfad(datei):
    basis = os.path.dirname(os.path.dirname(datei))
    return os.path.join(basis, ".vorschau", os.path.basename(datei) + ".jpg")


def dateien_auflisten():
    basis = speicherort()
    liste = []
    for sub, endung in (("fotos", ".jpg"), ("videos", ".mkv")):
        ordner = os.path.join(basis, sub)
        for n in os.listdir(ordner):
            if n.lower().endswith(endung) and not n.startswith("."):
                liste.append(os.path.join(ordner, n))
    # neueste zuerst (Name ohne IMG_/VID_ enthält Datum/Uhrzeit)
    liste.sort(key=lambda p: os.path.basename(p)[4:], reverse=True)
    return liste


def ist_video(p):
    return p.lower().endswith(".mkv")


# JPEG über Pillow laden/speichern (pygame von Debian kann oft kein JPEG)
def jpeg_laden(pfad, groesse):
    from PIL import Image
    im = Image.open(pfad)
    im.draft("RGB", groesse)                # schnelles Verkleinern beim Dekodieren
    im = im.convert("RGB").resize(groesse, Image.BILINEAR)
    lade = getattr(pygame.image, "frombytes", None) or pygame.image.fromstring
    return lade(im.tobytes(), im.size, "RGB")


def jpeg_speichern(surf, pfad, groesse=None):
    from PIL import Image
    rgb = pygame.Surface(surf.get_size(), 0, 24)
    rgb.blit(surf, (0, 0))
    hole = getattr(pygame.image, "tobytes", None) or pygame.image.tostring
    im = Image.frombytes("RGB", rgb.get_size(), hole(rgb, "RGB"))
    if groesse:
        im = im.resize(groesse, Image.BILINEAR)
    im.save(pfad, quality=85)


# ---------------------------------------------------------------- Framebuffer
class Framebuffer:
    def __init__(self, dev):
        # Display per Treibername suchen (kann fb0 oder fb1 heißen).
        # Beim Autostart ist der Treiber evtl. noch nicht fertig: bis 60 s warten
        for _ in range(120):
            gefunden = None
            for n in sorted(os.listdir("/sys/class/graphics")):
                try:
                    if "ili9486" in open(f"/sys/class/graphics/{n}/name").read():
                        gefunden = n
                except OSError:
                    pass
            if gefunden:
                dev = f"/dev/{gefunden}"
            base = f"/sys/class/graphics/{os.path.basename(dev)}"
            if gefunden and os.path.exists(dev) and os.path.exists(f"{base}/stride"):
                break
            time.sleep(0.5)
        self.bpp = int(open(f"{base}/bits_per_pixel").read())
        vw, vh = (int(v) for v in open(f"{base}/virtual_size").read().split(","))
        self.stride = int(open(f"{base}/stride").read())
        if self.bpp != 16:
            raise SystemExit(f"{dev}: {self.bpp} bpp, erwartet 16")
        self.drehen = (vw, vh) == (H, W)
        self.fd = os.open(dev, os.O_RDWR)

    def zeigen(self, surf):
        if self.drehen:
            surf = pygame.transform.rotate(surf, 90)
        pix = pygame.surfarray.pixels2d(surf)          # (w, h) uint16
        data = np.ascontiguousarray(pix.T).astype(np.uint16)
        del pix
        h, w = data.shape
        if self.stride == w * 2:
            os.pwrite(self.fd, data.tobytes(), 0)
        else:
            buf = np.zeros((h, self.stride // 2), np.uint16)
            buf[:, :w] = data
            os.pwrite(self.fd, buf.tobytes(), 0)


# ---------------------------------------------------------------- Touch
class Touch(threading.Thread):
    """Liest den ADS7846 und legt pro Antippen (x_roh, y_roh) in eine Queue."""

    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.dev = None
        try:
            import evdev
            for p in evdev.list_devices():
                d = evdev.InputDevice(p)
                if "ADS7846" in d.name or "Touch" in d.name:
                    self.dev = d
                    break
        except Exception as e:
            print("Touch nicht verfügbar:", e)

    def run(self):
        if not self.dev:
            return
        from evdev import ecodes as e
        x = y = 0
        gedrueckt = False
        proben = []
        for ev in self.dev.read_loop():
            if ev.type == e.EV_ABS:
                if ev.code == e.ABS_X:
                    x = ev.value
                elif ev.code == e.ABS_Y:
                    y = ev.value
            elif ev.type == e.EV_KEY and ev.code == e.BTN_TOUCH:
                if ev.value == 1:
                    gedrueckt = True
                    proben = []
                else:
                    gedrueckt = False
                    if proben:
                        xs = sorted(p[0] for p in proben)
                        ys = sorted(p[1] for p in proben)
                        self.q.put((xs[len(xs) // 2], ys[len(ys) // 2]))
            elif ev.type == e.EV_SYN and gedrueckt:
                proben.append((x, y))


class Kalibrierung:
    def __init__(self, d):
        self.d = d

    @staticmethod
    def laden():
        try:
            return Kalibrierung(json.load(open(KALIB_DATEI)))
        except Exception:
            return None

    @staticmethod
    def berechnen(punkte_screen, punkte_roh):
        (s1, s2, s3), (r1, r2, r3) = punkte_screen, punkte_roh
        dx = (r2[0] - r1[0], r2[1] - r1[1])     # Bildschirm-x geändert
        tausch = abs(dx[1]) > abs(dx[0])
        ix, iy = (1, 0) if tausch else (0, 1)
        d = {
            "tausch": tausch,
            "x0": r1[ix], "xs": (s2[0] - s1[0]) / ((r2[ix] - r1[ix]) or 1), "sx0": s1[0],
            "y0": r1[iy], "ys": (s3[1] - s1[1]) / ((r3[iy] - r1[iy]) or 1), "sy0": s1[1],
        }
        os.makedirs(os.path.dirname(KALIB_DATEI), exist_ok=True)
        json.dump(d, open(KALIB_DATEI, "w"), indent=1)
        return Kalibrierung(d)

    def umrechnen(self, roh):
        d = self.d
        rx, ry = (roh[1], roh[0]) if d["tausch"] else roh
        x = d["sx0"] + (rx - d["x0"]) * d["xs"]
        y = d["sy0"] + (ry - d["y0"]) * d["ys"]
        return int(min(max(x, 0), W - 1)), int(min(max(y, 0), H - 1))


# ---------------------------------------------------------------- GStreamer-Hilfen
def sample_zu_array(s, breite, hoehe):
    buf = s.get_buffer()
    ok, info = buf.map(Gst.MapFlags.READ)
    if not ok:
        return None
    try:
        stride = len(info.data) // hoehe
        a = np.frombuffer(info.data, np.uint16).reshape(hoehe, stride // 2)[:, :breite]
        return a.T.copy()
    finally:
        buf.unmap(info)


# ---------------------------------------------------------------- Kamera
QUELLE = (
    f"v4l2src device={VIDEO_DEV} norm=PAL ! "
    # Halbe Breite: bei 720x576 verliert der USB-Anschluss des Pi 2 Daten (Streifen).
    # Nicht 720x288 nehmen: der Grabber lässt dann ganze Zeilengruppen weg (Treppen an Kanten).
    # pixel-aspect-ratio 32/15 sorgt dafür, dass das Bild trotzdem 4:3 bleibt.
    "video/x-raw,format=UYVY,width=360,height=576 ! "
    'capssetter caps="video/x-raw,interlace-mode=progressive,pixel-aspect-ratio=32/15" ! '
    # Nur ein Halbbild verwenden (jede zweite Zeile), sonst Kammstreifen bei Bewegung
    "videoscale method=nearest-neighbour ! "
    "video/x-raw,width=360,height=288,pixel-aspect-ratio=16/15 ! tee name=t "
)
VORSCHAU = (
    "t. ! queue leaky=downstream max-size-buffers=1 ! "
    f"videorate drop-only=true max-rate={VORSCHAU_FPS} ! "
    f"videoscale method=nearest-neighbour ! video/x-raw,width={VW},height={VH} ! "
    "videoconvert ! video/x-raw,format=RGB16 ! "
    "appsink name=vorschau max-buffers=1 drop=true sync=false async=false wait-on-eos=false "
)
FOTO = (
    "t. ! queue leaky=downstream max-size-buffers=1 ! "
    "valve name=fotoventil drop=true drop-mode=forward-sticky-events ! "
    "videoscale ! video/x-raw,width=768,height=576 ! "
    "videoconvert ! jpegenc quality=92 ! "
    "appsink name=foto max-buffers=1 drop=true sync=false async=false wait-on-eos=false "
)


def ton_geraet():
    """ALSA-Gerät des Grabbers (stk1160, USB-ID 05e1:0408) oder None, wenn es keins gibt."""
    try:
        for karte in sorted(os.listdir("/proc/asound")):
            usbid = f"/proc/asound/{karte}/usbid"
            if karte.startswith("card") and os.path.exists(usbid):
                if open(usbid).read().strip().lower() == "05e1:0408":
                    name = open(f"/proc/asound/{karte}/id").read().strip()
                    return f"plughw:CARD={name},DEV=0"
    except OSError as e:
        print("Ton:", e)
    return None


def ton_zweig(geraet):
    # Nur die benutzte Buchse aufnehmen: die offene andere bringt sonst Rauschen hinein.
    # Eine Mono-Spur ist beim Abspielen auf beiden Seiten zu hören.
    # AAC, damit die MP4-Dateien der Webseite auch auf iPhone und Mac Ton haben (MP3 nicht).
    links, rechts = ("1.0", "0.0") if TON_KANAL == 0 else ("0.0", "1.0")
    return (
        f'alsasrc device="{geraet}" provide-clock=false ! audio/x-raw,rate=48000,channels=2 ! '
        "queue max-size-time=3000000000 max-size-buffers=0 max-size-bytes=0 ! "
        f'audioconvert mix-matrix="<<(float){links},(float){rechts}>>" ! '
        "audioresample ! audio/x-raw,rate=48000,channels=1 ! "
        "voaacenc bitrate=96000 ! aacparse ! queue ! mux. "
    )


def video_zweig(pfad):
    # Achtung: Caps hier NICHT in Anführungszeichen, sonst Syntaxfehler
    return (
        # UYVY direkt an den Hardware-Encoder: ohne videoconvert volle 25 fps
        "t. ! queue max-size-buffers=100 ! "
        f'v4l2h264enc extra-controls="controls,video_bitrate={BITRATE}" ! '
        "video/x-h264,level=(string)4 ! h264parse ! queue ! matroskamux name=mux ! "
        f'filesink location="{pfad}" '
    )


class Kamera:
    def __init__(self):
        self.pipe = None
        self.vorschau = self.foto = self.ventil = None
        self.video_pfad = None
        self.aktiv = True
        self.letzter_versuch = 0
        self.fehler = "Grabber einstecken"

    def farbe_setzen(self):
        for args in (["-s", "pal", "-i", "0"],
                     ["-c", "chroma_agc=0", "-c", "chroma_gain=80", "-c", "saturation=100"]):
            subprocess.run(["v4l2-ctl", "-d", VIDEO_DEV] + args,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def starten(self, video_pfad=None):
        """Bei Videos mit Ton; geht das nicht, lieber stumm aufnehmen als gar nicht."""
        geraet = ton_geraet() if video_pfad else None
        if geraet:
            if self._starten(video_pfad, ton_zweig(geraet)):
                return True
            print("Aufnahme mit Ton geht nicht, nehme ohne Ton auf")
        return self._starten(video_pfad)

    def _starten(self, video_pfad=None, ton=""):
        self.stoppen()
        if not os.path.exists(VIDEO_DEV):
            self.fehler = "Grabber einstecken"
            return False
        self.farbe_setzen()
        beschreibung = QUELLE + VORSCHAU + FOTO + (video_zweig(video_pfad) + ton if video_pfad else "")
        try:
            self.pipe = Gst.parse_launch(beschreibung)
        except Exception as e:
            self.fehler = f"Pipeline-Fehler: {e}"
            print(self.fehler)
            self.pipe = None
            return False
        self.vorschau = self.pipe.get_by_name("vorschau")
        self.foto = self.pipe.get_by_name("foto")
        self.ventil = self.pipe.get_by_name("fotoventil")
        self.video_pfad = video_pfad
        if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.fehler = "Kamera startet nicht"
            print(self.fehler)
            self.pipe.set_state(Gst.State.NULL)
            self.pipe = None
            self.video_pfad = None
            return False
        self.fehler = None
        return True

    def stoppen(self):
        if not self.pipe:
            return
        if self.video_pfad:
            # Datei sauber abschließen
            self.pipe.send_event(Gst.Event.new_eos())
            self.pipe.get_bus().timed_pop_filtered(
                5 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        self.pipe.set_state(Gst.State.NULL)
        self.pipe = None
        self.video_pfad = None

    def pruefen(self):
        """Busmeldungen abholen, bei Fehler neu starten."""
        if not self.aktiv:
            return
        if not self.pipe:
            if time.time() - self.letzter_versuch > 2:
                self.letzter_versuch = time.time()
                self.starten()
            return
        bus = self.pipe.get_bus()
        msg = bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
        if not msg:
            return
        if msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print("GStreamer-Fehler:", err.message, dbg)
            self.fehler = "Kein Signal"
        else:
            self.fehler = "Signal beendet"
        self.video_pfad = None
        self.pipe.set_state(Gst.State.NULL)
        self.pipe = None
        self.letzter_versuch = time.time()

    def bild(self):
        if not self.pipe:
            return None
        s = self.vorschau.emit("try-pull-sample", 0)
        return sample_zu_array(s, VW, VH) if s else None

    def foto_ausloesen(self, pfad):
        if not self.pipe:
            return None
        while self.foto.emit("try-pull-sample", 0):
            pass
        self.ventil.set_property("drop", False)
        s = self.foto.emit("try-pull-sample", 2 * Gst.SECOND)
        self.ventil.set_property("drop", True)
        if not s:
            return None
        buf = s.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        try:
            with open(pfad, "wb") as f:
                f.write(bytes(info.data))
            return pfad
        finally:
            buf.unmap(info)


# ---------------------------------------------------------------- Video-Abspieler
class Abspieler:
    def __init__(self):
        self.pipe = None
        self.sink = None
        self.pausiert = False
        self.ende = False

    def starten(self, pfad):
        self.stoppen()
        # Hardware-Decoder direkt angeben (decodebin wählt auf dem Pi einen unpassenden)
        beschreibung = (
            # nur die Bildspur abspielen (Tonspur bleibt unverbunden)
            f'filesrc location="{pfad}" ! matroskademux name=d d.video_0 ! h264parse ! v4l2h264dec ! '
            "videoconvert ! videoscale ! "
            f"video/x-raw,format=RGB16,width={VW},height={VH} ! "
            "appsink name=s max-buffers=2 drop=true sync=true wait-on-eos=false"
        )
        try:
            self.pipe = Gst.parse_launch(beschreibung)
        except Exception as e:
            print("Abspielen:", e)
            self.pipe = None
            return False
        self.sink = self.pipe.get_by_name("s")
        self.pausiert = False
        self.ende = False
        self.pipe.set_state(Gst.State.PLAYING)
        return True

    def umschalten(self):
        if not self.pipe:
            return
        self.pausiert = not self.pausiert
        self.pipe.set_state(Gst.State.PAUSED if self.pausiert else Gst.State.PLAYING)

    def stoppen(self):
        if self.pipe:
            self.pipe.set_state(Gst.State.NULL)
        self.pipe = None
        self.sink = None

    def bild(self):
        if not self.pipe:
            return None
        msg = self.pipe.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
        if msg:
            if msg.type == Gst.MessageType.ERROR:
                err, dbg = msg.parse_error()
                print("Abspielfehler:", err.message, dbg)
            self.ende = True
            self.stoppen()
            return None
        s = self.sink.emit("try-pull-sample", 0)
        return sample_zu_array(s, VW, VH) if s else None

    def fortschritt(self):
        if not self.pipe:
            return None
        ok1, pos = self.pipe.query_position(Gst.Format.TIME)
        ok2, dauer = self.pipe.query_duration(Gst.Format.TIME)
        if ok1 and ok2 and dauer > 0:
            return pos / Gst.SECOND, dauer / Gst.SECOND
        return None


# ---------------------------------------------------------------- App
class App:
    def __init__(self, kalibrieren=False):
        pygame.font.init()
        self.fb = Framebuffer(FB_DEV)
        self.screen = pygame.Surface((W, H), 0, 16, MASKS)
        self.vid = pygame.Surface((VW, VH), 0, 16, MASKS)
        schrift = SCHRIFT if os.path.exists(SCHRIFT) else None
        self.f_osd = pygame.font.Font(schrift, 14)
        self.f_gross = pygame.font.Font(schrift, 20)
        self.font_gross = self.f_gross
        self.font = self.font_klein = self.f_osd
        self.text_cache = {}
        self.frei_text = ""
        self.frei_zeit = 0
        self.touch = Touch()
        self.touch.start()
        self.kalib = None if kalibrieren else Kalibrierung.laden()
        self.kamera = Kamera()
        self.abspieler = Abspieler()
        self.ansicht = "kamera"          # kamera | galerie | anzeige
        self.modus = "FOTO"
        self.aufnahme_start = None
        self.meldung = None
        self.meldung_bis = 0
        self.blitz_bis = 0
        self.taster_q = queue.Queue()
        self.laeuft = True
        self.neu_zeichnen = True
        # Galerie
        self.dateien = []
        self.seite = 0
        self.index = 0
        self.vorschau_cache = {}
        self.anzeige_bild = None
        self.loeschen_bis = 0
        self.dialog_aus = False
        self.symbol_cache = {}
        self.faehrt_runter = False
        speicherort()
        self.taster_einrichten()

    def led(self, an):
        if self.aufnahme_led:
            try:
                self.aufnahme_led.value = an
            except Exception:
                pass

    def taster_einrichten(self):
        self.aufnahme_led = None
        try:
            from gpiozero import LED
            self.aufnahme_led = LED(LED_GPIO)
        except Exception as e:
            print("LED nicht verfügbar:", e)
        try:
            from gpiozero import Button
            # kurz drücken = auslösen, 3 s halten = ausschalten
            self.taster = Button(TASTER_GPIO, pull_up=True, bounce_time=0.05, hold_time=3)
            self.taster_gehalten = False

            def gehalten():
                self.taster_gehalten = True
                self.taster_q.put("aus")

            def losgelassen():
                if not self.taster_gehalten:
                    self.taster_q.put("kurz")
                self.taster_gehalten = False
            self.taster.when_held = gehalten
            self.taster.when_released = losgelassen
        except Exception as e:
            print("Taster nicht verfügbar:", e)

    # ---------- Zeichen-Hilfen (90er-CCTV/Videorekorder-Stil)
    def osd(self, t, pos, gross=False, farbe=WEISS, anker="topleft", rand=True):
        """Einblendungstext mit dünnem schwarzem Rand (gecacht)."""
        schluessel = (t, gross, farbe, rand)
        img = self.text_cache.get(schluessel)
        if img is None:
            f = self.f_gross if gross else self.f_osd
            vorn = f.render(t, True, farbe)
            if rand:
                img = pygame.Surface((vorn.get_width() + 2, vorn.get_height() + 2), pygame.SRCALPHA)
                schatten = f.render(t, True, SCHWARZ)
                for dx in (0, 1, 2):
                    for dy in (0, 1, 2):
                        if (dx, dy) != (1, 1):
                            img.blit(schatten, (dx, dy))
                img.blit(vorn, (1, 1))
            else:
                img = vorn
            if len(self.text_cache) > 300:
                self.text_cache.clear()
            self.text_cache[schluessel] = img
        r = img.get_rect(**{anker: pos})
        self.screen.blit(img, r)
        return r

    def text(self, t, pos, font=None, farbe=WEISS, mitte=False):
        self.osd(t, pos, font is self.font_gross, farbe, "center" if mitte else "topleft")

    def box(self, rect, label, farbe=WEISS, fuell=(0, 0, 0, 150), gross=True, rand=True, aktiv=True):
        if not aktiv:
            farbe = GRAU_HELL
        if fuell[3]:
            s = pygame.Surface(rect.size, pygame.SRCALPHA)
            s.fill(fuell)
            self.screen.blit(s, rect)
        if rand:
            pygame.draw.rect(self.screen, SCHWARZ, rect.inflate(2, 2), 1)
        pygame.draw.rect(self.screen, farbe, rect, 2)
        if label:
            self.osd(label, rect.center, gross, farbe, "center", rand)

    def dreieck(self, mitte, g, richtung=1, farbe=WEISS):
        x, y = mitte
        d = g * richtung
        pkt = [(x - d // 2, y - g), (x - d // 2, y + g), (x + d, y)]
        pygame.draw.polygon(self.screen, SCHWARZ, [(px + 1, py + 1) for px, py in pkt])
        pygame.draw.polygon(self.screen, farbe, pkt)

    def aus_tippen(self):
        self.dialog_aus = True
        self.neu_zeichnen = True

    def dialog_zeichnen(self):
        if not self.dialog_aus:
            return
        schleier = pygame.Surface((W, H), pygame.SRCALPHA)
        schleier.fill((0, 0, 30, 160))
        self.screen.blit(schleier, (0, 0))
        pygame.draw.rect(self.screen, BLAU, DLG)
        pygame.draw.rect(self.screen, WEISS, DLG, 3)
        pygame.draw.rect(self.screen, WEISS, DLG.inflate(-10, -10), 1)
        self.osd("SYSTEM SHUTDOWN ?", (W // 2, DLG.y + 45), True, anker="center", rand=False)
        self.box(DLG_NEIN, "NO", fuell=(0, 0, 0, 0), rand=False)
        self.box(DLG_JA, "YES", GELB, fuell=(0, 0, 0, 0), rand=False)

    def tippen_dialog(self, pos):
        self.dialog_aus = False
        self.neu_zeichnen = True
        if DLG_JA.inflate(8, 8).collidepoint(pos):
            self.ausschalten()

    def meldung_zeichnen(self):
        if self.meldung and time.time() < self.meldung_bis:
            mitte = VW // 2 if self.ansicht == "kamera" else W // 2
            y = 236 if self.ansicht == "kamera" else 250
            self.osd(self.meldung, (mitte, y), True, GELB, "center")

    def melden(self, t, dauer=2.0):
        print(t)
        self.meldung = t
        self.meldung_bis = time.time() + dauer
        self.neu_zeichnen = True

    def frame_setzen(self, frame):
        px = pygame.surfarray.pixels2d(self.vid)
        px[:] = frame
        del px

    def speicher_frei(self):
        if time.time() > self.frei_zeit:
            try:
                frei = shutil.disk_usage(speicherort()).free / 1e9
                ort = "USB" if os.path.ismount(USB_MOUNT) else "SD"
                self.frei_text = f"{ort} {frei:.1f}G"
            except Exception:
                self.frei_text = ""
            self.frei_zeit = time.time() + 10
        return self.frei_text

    # ---------- Kamera-Ansicht
    def zeichnen_kamera(self, frame):
        self.screen.fill(SCHWARZ)
        if frame is not None:
            self.frame_setzen(frame)
        if self.kamera.pipe:
            self.screen.blit(self.vid, (0, 0))
        else:
            # „Bluescreen“ wie beim Videorekorder ohne Signal
            self.screen.fill(BLAU, pygame.Rect(0, 0, VW, VH))
            self.osd("NO SIGNAL", (VW // 2, H // 2 - 14), True, anker="center", rand=False)
            if self.kamera.fehler:
                self.osd(self.kamera.fehler.upper()[:34], (VW // 2, H // 2 + 14), farbe=GELB,
                         anker="center", rand=False)

        self.box(BTN_AUS, "PWR")
        if self.aufnahme_start:
            sek = int(time.time() - self.aufnahme_start)
            if sek % 2 == 0:
                pygame.draw.circle(self.screen, SCHWARZ, (84, 25), 8)
                pygame.draw.circle(self.screen, ROT, (84, 25), 7)
            self.osd("REC", (96, 14), True, ROT)
            self.osd(f"{sek // 3600:02d}:{sek // 60 % 60:02d}:{sek % 60:02d}", (144, 14), True)
        else:
            self.osd("CAM-1", (76, 14), True)

        self.box(BTN_MODUS, "PHOTO" if self.modus == "FOTO" else "VIDEO")
        if self.modus == "FOTO":
            self.box(BTN_AUSLOESER, "SHOT")
        elif self.aufnahme_start:
            self.box(BTN_AUSLOESER, "STOP", ROT, (90, 0, 0, 190))
        else:
            self.box(BTN_AUSLOESER, "REC", ROT)
        self.box(BTN_GALERIE, "PLAY", aktiv=not self.aufnahme_start)

        self.osd(self.speicher_frei(), (8, 266))
        self.osd(datetime.now().strftime("%d-%m-%Y  %H:%M:%S"), (8, 289), True)

        if time.time() < self.blitz_bis:
            self.screen.fill(WEISS, pygame.Rect(0, 0, VW, VH))
        self.meldung_zeichnen()
        self.dialog_zeichnen()
        self.fb.zeigen(self.screen)

    def ausloesen(self):
        basis = speicherort()
        stempel = datetime.now().strftime("%Y%m%d_%H%M%S")
        if self.modus == "FOTO":
            pfad = self.kamera.foto_ausloesen(os.path.join(basis, "fotos", f"IMG_{stempel}.jpg"))
            if pfad:
                self.blitz_bis = time.time() + 0.15
                if self.aufnahme_led:
                    self.aufnahme_led.blink(on_time=0.2, off_time=0.1, n=1)
                self.melden("PHOTO SAVED")
            else:
                self.melden("PHOTO FAILED")
        elif not self.aufnahme_start:
            pfad = os.path.join(basis, "videos", f"VID_{stempel}.mkv")
            # Vorschaubild für die Galerie aus dem aktuellen Livebild
            try:
                jpeg_speichern(self.vid, vorschau_pfad(pfad), (TW, TH))
            except Exception as e:
                print("Vorschaubild:", e)
            self.melden("REC START ...", 1)
            self.zeichnen_kamera(None)
            if self.kamera.starten(pfad):
                self.aufnahme_start = time.time()
                self.led(True)
                self.meldung = None
            else:
                self.melden("REC FAILED", 5)
        else:
            self.aufnahme_beenden()

    def aufnahme_beenden(self):
        pfad = self.kamera.video_pfad
        dauer = time.time() - (self.aufnahme_start or time.time())
        self.melden("SAVING ...", 1)
        self.zeichnen_kamera(None)
        self.kamera.starten()
        self.aufnahme_start = None
        self.led(False)
        if pfad:   # Länge für die Galerie merken
            try:
                with open(vorschau_pfad(pfad)[:-4] + ".dauer", "w") as f:
                    f.write(str(int(dauer)))
            except Exception:
                pass
        self.melden("VIDEO SAVED")

    def tippen_kamera(self, pos):
        if BTN_AUSLOESER.inflate(10, 10).collidepoint(pos):
            self.ausloesen()
        elif BTN_AUS.inflate(10, 10).collidepoint(pos):
            self.aus_tippen()
        elif BTN_MODUS.inflate(10, 10).collidepoint(pos):
            if self.aufnahme_start:
                self.melden("STOP REC FIRST")
            else:
                self.modus = "VIDEO" if self.modus == "FOTO" else "FOTO"
        elif BTN_GALERIE.inflate(10, 10).collidepoint(pos):
            if self.aufnahme_start:
                self.melden("STOP REC FIRST")
            else:
                self.galerie_oeffnen()

    # ---------- Galerie
    def web_adresse(self):
        """Wie die Webseite gerade erreichbar ist (Heimnetz oder Hotspot)."""
        try:
            out = subprocess.run(["nmcli", "-t", "-e", "no", "-f", "NAME", "connection", "show",
                                  "--active"], capture_output=True, text=True, timeout=5).stdout
            if "Handheld-Hotspot" in out.splitlines():
                return "AP HANDHELD-CCTV  10.42.0.1:8080"
        except Exception:
            pass
        return "WEB HANDHELD-CCTV.LOCAL:8080"

    def galerie_oeffnen(self):
        self.adresse = self.web_adresse()
        self.kamera.aktiv = False
        self.kamera.stoppen()
        self.dateien = dateien_auflisten()
        self.seite = 0
        self.ansicht = "galerie"
        self.neu_zeichnen = True

    def galerie_schliessen(self):
        self.abspieler.stoppen()
        self.ansicht = "kamera"
        self.kamera.aktiv = True
        self.kamera.letzter_versuch = 0
        self.vorschau_cache.clear()
        self.neu_zeichnen = True

    def vorschau_laden(self, pfad):
        if pfad in self.vorschau_cache:
            return self.vorschau_cache[pfad]
        img = None
        vp = vorschau_pfad(pfad)
        try:
            if os.path.exists(vp):
                img = jpeg_laden(vp, (TW, TH))
            elif not ist_video(pfad):
                img = jpeg_laden(pfad, (TW, TH))
                jpeg_speichern(img, vp)
        except Exception as e:
            print("Vorschau:", pfad, e)
        self.vorschau_cache[pfad] = img
        return img

    def zellen(self):
        """Rechtecke der Vorschaubilder auf der aktuellen Seite."""
        start = self.seite * PRO_SEITE
        res = []
        for i in range(start, min(start + PRO_SEITE, len(self.dateien))):
            sx, sy = (i - start) % SPALTEN, (i - start) // SPALTEN
            r = pygame.Rect(12 + sx * (TW + 10), 46 + sy * (TH + 6), TW, TH)
            res.append((r, i))
        return res

    def seiten(self):
        return max(1, (len(self.dateien) + PRO_SEITE - 1) // PRO_SEITE)

    @staticmethod
    def dauer_text(pfad):
        try:
            sek = int(open(vorschau_pfad(pfad)[:-4] + ".dauer").read())
            return f"{sek // 60:02d}:{sek % 60:02d}"
        except Exception:
            return ""

    def zeichnen_galerie(self):
        self.screen.fill(BLAU)
        self.box(BTN_ZURUECK, "CAM", fuell=(0, 0, 0, 0), rand=False)
        self.osd("PLAYBACK", (W // 2, 22), True, anker="center", rand=False)
        self.box(BTN_GALERIE_AUS, "PWR", fuell=(0, 0, 0, 0), rand=False)
        if not self.dateien:
            self.osd("NO RECORDINGS", (W // 2, H // 2), True, GELB, "center", rand=False)
        for r, i in self.zellen():
            pfad = self.dateien[i]
            img = self.vorschau_laden(pfad)
            if img:
                self.screen.blit(img, r)
            else:
                pygame.draw.rect(self.screen, SCHWARZ, r)
            pygame.draw.rect(self.screen, WEISS, r.inflate(4, 4), 2)
            self.osd(f"{i + 1:03d}", (r.x + 4, r.y + 2))
            if ist_video(pfad):
                self.osd("VID", (r.right - 4, r.y + 2), farbe=ROT, anker="topright")
                self.dreieck(r.center, 13)
                d = self.dauer_text(pfad)
                if d:
                    self.osd(d, (r.right - 4, r.bottom - 2), anker="bottomright")
            else:
                self.osd("IMG", (r.right - 4, r.y + 2), anker="topright")
        self.box(BTN_LINKS, "<<", fuell=(0, 0, 0, 0), rand=False, aktiv=self.seite > 0)
        self.box(BTN_RECHTS, ">>", fuell=(0, 0, 0, 0), rand=False,
                 aktiv=self.seite < self.seiten() - 1)
        self.osd(f"PAGE {self.seite + 1}/{self.seiten()}", (W // 2, 287), anker="center", rand=False)
        self.osd(getattr(self, "adresse", ""), (W // 2, 305), farbe=GELB, anker="center", rand=False)
        self.meldung_zeichnen()
        self.dialog_zeichnen()
        self.fb.zeigen(self.screen)

    def tippen_galerie(self, pos):
        self.neu_zeichnen = True
        if BTN_ZURUECK.inflate(8, 8).collidepoint(pos):
            self.galerie_schliessen()
            return
        if BTN_GALERIE_AUS.inflate(8, 8).collidepoint(pos):
            self.aus_tippen()
            return
        if BTN_LINKS.inflate(8, 8).collidepoint(pos):
            if self.seite > 0:
                self.seite -= 1
            return
        if BTN_RECHTS.inflate(8, 8).collidepoint(pos):
            if self.seite < self.seiten() - 1:
                self.seite += 1
            return
        for r, i in self.zellen():
            if r.collidepoint(pos):
                self.anzeige_oeffnen(i)
                return

    # ---------- Einzelanzeige
    def anzeige_oeffnen(self, i):
        self.abspieler.stoppen()
        self.index = i
        self.ansicht = "anzeige"
        self.loeschen_bis = 0
        pfad = self.dateien[i]
        self.anzeige_bild = None
        try:
            if ist_video(pfad):
                vp = vorschau_pfad(pfad)
                if os.path.exists(vp):
                    self.anzeige_bild = jpeg_laden(vp, (VW, VH))
            else:
                self.anzeige_bild = jpeg_laden(pfad, (VW, VH))
        except Exception as e:
            print("Anzeige:", e)
        self.neu_zeichnen = True

    def zeichnen_anzeige(self, frame=None):
        self.screen.fill(SCHWARZ)
        pfad = self.dateien[self.index]
        x0 = (W - VW) // 2
        if frame is not None:
            self.frame_setzen(frame)
        if self.abspieler.pipe:
            self.screen.blit(self.vid, (x0, 0))
            if self.abspieler.pausiert:
                self.osd("PAUSE", (x0 + 8, 56), True)
            else:
                self.osd("PLAY", (x0 + 8, 56), True)
                self.dreieck((x0 + 82, 68), 8)
            fs = self.abspieler.fortschritt()
            if fs:
                pos, dauer = fs
                pygame.draw.rect(self.screen, SCHWARZ, (x0, H - 7, VW, 7))
                pygame.draw.rect(self.screen, WEISS, (x0 + 1, H - 6, int((VW - 2) * min(pos / dauer, 1)), 5))
                self.osd(f"{int(pos) // 60:02d}:{int(pos) % 60:02d} / "
                         f"{int(dauer) // 60:02d}:{int(dauer) % 60:02d}",
                         (x0 + 8, H - 12), True, anker="bottomleft")
        else:
            if self.anzeige_bild:
                self.screen.blit(self.anzeige_bild, (x0, 0))
            else:
                self.screen.fill(BLAU, pygame.Rect(x0, 0, VW, VH))
                self.osd("NO PREVIEW", (W // 2, H // 2), True, anker="center", rand=False)
            if ist_video(pfad):
                self.box(BTN_ABSPIELEN, "", fuell=(0, 0, 0, 120))
                self.dreieck(BTN_ABSPIELEN.center, 16)
            if self.index > 0:
                self.box(BTN_A_LINKS, "<")
            if self.index < len(self.dateien) - 1:
                self.box(BTN_A_RECHTS, ">")
            name = os.path.basename(pfad)
            typ = "VID" if ist_video(pfad) else "IMG"
            datum = f"{name[10:12]}-{name[8:10]}-{name[4:8]}  {name[13:15]}:{name[15:17]}:{name[17:19]}"
            self.osd(f"{self.index + 1:03d}/{len(self.dateien):03d} {typ}", (x0 + 8, H - 48))
            self.osd(datum, (x0 + 8, H - 26), True)

        self.box(BTN_ZURUECK, "BACK")
        if time.time() < self.loeschen_bis:
            self.box(BTN_LOESCHEN, "DEL ?", ROT, (90, 0, 0, 190))
        else:
            self.box(BTN_LOESCHEN, "DEL")
        self.meldung_zeichnen()
        self.dialog_zeichnen()
        self.fb.zeigen(self.screen)

    def tippen_anzeige(self, pos):
        pfad = self.dateien[self.index]
        self.neu_zeichnen = True
        if BTN_ZURUECK.inflate(8, 8).collidepoint(pos):
            self.abspieler.stoppen()
            self.ansicht = "galerie"
            self.seite = self.index // PRO_SEITE
            return
        if BTN_LOESCHEN.inflate(8, 8).collidepoint(pos):
            if time.time() < self.loeschen_bis:
                self.loeschen(pfad)
            else:
                self.loeschen_bis = time.time() + 3
            return
        if self.abspieler.pipe:
            self.abspieler.umschalten()
            return
        if BTN_A_LINKS.inflate(8, 8).collidepoint(pos) and self.index > 0:
            self.anzeige_oeffnen(self.index - 1)
        elif BTN_A_RECHTS.inflate(8, 8).collidepoint(pos) and self.index < len(self.dateien) - 1:
            self.anzeige_oeffnen(self.index + 1)
        elif ist_video(pfad):
            if not self.abspieler.starten(pfad):
                self.melden("PLAYBACK FAILED")

    def loeschen(self, pfad):
        self.abspieler.stoppen()
        vp = vorschau_pfad(pfad)
        for p in (pfad, vp, vp[:-4] + ".dauer"):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
            except Exception as e:
                print("Löschen:", e)
        self.vorschau_cache.pop(pfad, None)
        self.dateien = dateien_auflisten()
        self.melden("DELETED")
        if not self.dateien:
            self.ansicht = "galerie"
            self.seite = 0
        else:
            self.anzeige_oeffnen(min(self.index, len(self.dateien) - 1))

    # ---------- Ausschalten
    def ausschalten(self):
        if self.aufnahme_start:
            self.aufnahme_beenden()
        self.abspieler.stoppen()
        self.kamera.aktiv = False
        self.kamera.stoppen()
        self.screen.fill(BLAU)
        self.osd("SYSTEM SHUTDOWN", (W // 2, H // 2 - 30), True, anker="center", rand=False)
        self.osd("STROM ERST TRENNEN, WENN DIE", (W // 2, H // 2 + 14), farbe=GELB, anker="center", rand=False)
        self.osd("GRUENE LED AM PI AUS IST", (W // 2, H // 2 + 36), farbe=GELB, anker="center", rand=False)
        self.fb.zeigen(self.screen)
        self.faehrt_runter = True
        self.laeuft = False
        os.sync()
        if subprocess.run(["sudo", "-n", "/usr/sbin/poweroff"]).returncode != 0:
            subprocess.run(["systemctl", "poweroff"])

    # ---------- Kalibrierung
    def kalibrieren(self):
        ziele = [(40, 40), (440, 40), (40, 280)]
        roh = []
        while not self.touch.q.empty():
            self.touch.q.get()
        for z in ziele:
            self.screen.fill(BLAU)
            self.osd("TOUCH CALIBRATION", (W // 2, 130), True, anker="center", rand=False)
            self.osd("TIPPE GENAU AUF DAS KREUZ", (W // 2, 166), farbe=GELB, anker="center", rand=False)
            pygame.draw.line(self.screen, GELB, (z[0] - 15, z[1]), (z[0] + 15, z[1]), 3)
            pygame.draw.line(self.screen, GELB, (z[0], z[1] - 15), (z[0], z[1] + 15), 3)
            self.fb.zeigen(self.screen)
            while self.laeuft:
                try:
                    roh.append(self.touch.q.get(timeout=0.2))
                    break
                except queue.Empty:
                    pass
            if not self.laeuft:
                return
            time.sleep(0.3)
        self.kalib = Kalibrierung.berechnen(ziele, roh)
        print("Kalibrierung gespeichert:", self.kalib.d)

    # ---------- Hauptschleife
    def tippen(self, pos):
        if self.dialog_aus:
            self.tippen_dialog(pos)
        elif self.ansicht == "kamera":
            self.tippen_kamera(pos)
        elif self.ansicht == "galerie":
            self.tippen_galerie(pos)
        else:
            self.tippen_anzeige(pos)

    def run(self):
        if self.touch.dev and not self.kalib:
            self.kalibrieren()
        naechstes = 0
        while self.laeuft:
            while not self.touch.q.empty():
                roh = self.touch.q.get()
                if self.kalib:
                    self.tippen(self.kalib.umrechnen(roh))
            while not self.taster_q.empty():
                art = self.taster_q.get()
                if art == "aus":                # 3 s halten: Abfrage, nochmal halten: aus
                    if self.dialog_aus:
                        self.ausschalten()
                        break
                    self.aus_tippen()
                elif self.dialog_aus:           # kurz drücken: Abfrage abbrechen
                    self.dialog_aus = False
                    self.neu_zeichnen = True
                elif self.ansicht == "kamera":
                    self.ausloesen()
                else:
                    self.galerie_schliessen()   # Taster = zurück zur Kamera
            jetzt = time.time()
            # Meldungen / Löschbestätigung brauchen gelegentliches Neuzeichnen
            zeitgesteuert = jetzt >= naechstes and (
                jetzt < self.meldung_bis + 0.5 or jetzt < self.loeschen_bis + 0.5)

            if self.ansicht == "kamera":
                self.kamera.pruefen()
                if self.kamera.pipe is None and self.aufnahme_start:
                    self.aufnahme_start = None
                    self.led(False)
                    self.melden("Aufnahme abgebrochen (Signal weg)", 4)
                frame = self.kamera.bild()
                if frame is not None or jetzt >= naechstes or self.neu_zeichnen:
                    self.zeichnen_kamera(frame)
                    naechstes = jetzt + 0.25
                    self.neu_zeichnen = False
            elif self.ansicht == "galerie":
                if self.neu_zeichnen or zeitgesteuert:
                    self.zeichnen_galerie()
                    self.neu_zeichnen = False
                    naechstes = jetzt + 0.3
            else:
                frame = self.abspieler.bild()
                if self.abspieler.ende:
                    self.abspieler.ende = False
                    self.neu_zeichnen = True
                if (frame is not None or self.neu_zeichnen or zeitgesteuert
                        or (self.abspieler.pipe and jetzt >= naechstes)):
                    self.zeichnen_anzeige(frame)
                    self.neu_zeichnen = False
                    naechstes = jetzt + 0.3
            time.sleep(0.01)

        if self.aufnahme_start:
            self.aufnahme_beenden()
        self.abspieler.stoppen()
        self.kamera.stoppen()
        if not self.faehrt_runter:      # Ausschalt-Hinweis stehen lassen
            self.screen.fill(SCHWARZ)
            self.fb.zeigen(self.screen)


def main():
    Gst.init(None)
    try:
        with open("/sys/class/graphics/fbcon/cursor_blink", "w") as f:
            f.write("0")
    except OSError:
        pass
    app = App(kalibrieren="--kalibrieren" in sys.argv)

    def beenden(*_):
        app.laeuft = False
    signal.signal(signal.SIGTERM, beenden)
    signal.signal(signal.SIGINT, beenden)
    app.run()


if __name__ == "__main__":
    main()
