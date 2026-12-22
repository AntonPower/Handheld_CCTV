# Handheld-CCTV

Eine tragbare Überwachungskamera zum Fotografieren und Filmen im Look der 90er: Eine analoge CCTV-Kamera hängt über einen USB-Grabber an einem Raspberry Pi 2. Bedient wird sie über ein 3,5"-Touchdisplay oder einen Taster im Griff.

![Kamera-Ansicht](docs/screenshots/01-kamera-foto.png)

## Funktionen

- Livebild mit Einblendungen wie bei einem alten Camcorder
- Fotos und Videos per Touch oder Taster
- Optional: Anschluss für eine Aufnahme-LED, die während der Aufnahme leuchtet (im Originalgerät nicht verbaut)
- Videos mit Ton über die rote Cinch-Buchse des Grabbers
- Galerie mit Vorschaubildern, Wiedergabe und Löschen direkt am Gerät (Wiedergabe dort ohne Ton)
- Webseite im Heimnetz zum Ansehen, Herunterladen (Videos als MP4, mehrere Dateien als ZIP) und Löschen
- Eigener WLAN-Hotspot, wenn unterwegs kein bekanntes WLAN da ist
- Speichern auf SD-Karte oder auf einem unter `/mnt/usb` eingehängten USB-Stick
- Startet automatisch beim Einschalten, Ausschalten mit Sicherheitsabfrage

## Bilder der Software

Statt des Kamerabilds ist hier ein Testbild zu sehen.

| Fotomodus | Videomodus | Aufnahme läuft |
|---|---|---|
| ![Fotomodus](docs/screenshots/01-kamera-foto.png) | ![Videomodus](docs/screenshots/02-kamera-video.png) | ![Aufnahme](docs/screenshots/03-aufnahme.png) |

| Galerie | Foto ansehen | Video ansehen |
|---|---|---|
| ![Galerie](docs/screenshots/04-galerie.png) | ![Foto](docs/screenshots/05-foto-ansicht.png) | ![Video](docs/screenshots/06-video-ansicht.png) |

| Wiedergabe | Ausschalten |
|---|---|
| ![Wiedergabe](docs/screenshots/07-wiedergabe.png) | ![Ausschalten](docs/screenshots/08-ausschalten.png) |

**Webseite**

![Webseite, Galerie](docs/screenshots/09-webseite-galerie.png)

![Webseite, WLAN-Einstellungen](docs/screenshots/10-webseite-wlan.png)

## Fotos der Kamera und Beispielaufnahmen

Folgt. Fotos des Geräts kommen nach [docs/fotos](docs/fotos), Beispielaufnahmen nach [docs/aufnahmen](docs/aufnahmen).

## Bauteile

| Bauteil | Verwendet | Hinweis |
|---|---|---|
| Rechner | Raspberry Pi 2 Model B Rev 1.1 | |
| Kamera | Sanyo VCC-2912 | analoges PAL-Signal, 12 V |
| USB-Grabber | EasyCAP mit Syntek STK1160 | USB-ID `05e1:0408`, Bild und Ton |
| Display | Waveshare 3.5inch RPi LCD (A) V3 | ILI9486, Touch XPT2046, 480×320, über SPI |
| WLAN | USB-Stick mit Realtek RTL8188CUS | USB-ID `0bda:8176`, kann Hotspot |
| Speicher | microSD, 32 GB | |
| Taster | einfacher Schließer | zwischen GPIO 21 und GND |
| Aufnahme-LED (optional) | nicht verbaut | nachrüstbar: LED mit 330-Ω-Widerstand an GPIO 20 |
| Strom | Powerbank 5 V / 3 A | versorgt Pi und Kamera, kurzes, dickes Kabel verwenden |
| Spannungswandler | XL6009 Step-Up-Modul | macht aus den 5 V der Powerbank 12 V für die Kamera |
| Mikrofon | Modul mit MAX9814 | Verstärker ist eingebaut, wird noch angeschlossen |
| Kondensator | Elko, 1 bis 10 µF | zwischen Mikrofonmodul und Grabber |
| Gehäuse | 3D-gedruckt | siehe unten |

## Verdrahtung

| Von | Nach |
|---|---|
| Taster, Seite 1 | Pin 40 (GPIO 21) |
| Taster, Seite 2 | Pin 39 (GND) |
| LED (optional), langes Bein (+) | über 330 Ω an Pin 38 (GPIO 20) |
| LED (optional), kurzes Bein (−) | Pin 34 (GND) |
| Display | auf die GPIO-Leiste gesteckt |
| Powerbank, 5 V und GND | Eingang des XL6009 (IN+ und IN−) |
| XL6009, Ausgang 12 V (OUT+ und OUT−) | Stromanschluss der Kamera |
| Kamera, Videoausgang | gelbe Cinch-Buchse des Grabbers |
| Mikrofonmodul, VDD | Pin 37 (GPIO 26, liefert ab dem Start 3,3 V) |
| Mikrofonmodul, GND | Pin 34 (GND) |
| Mikrofonmodul, OUT | Pluspol des Elkos |
| Elko, Minuspol | Mittelkontakt der roten Cinch-Buchse des Grabbers |
| Rote Cinch-Buchse, Schirm | GND |

Der Taster braucht keinen Widerstand, der Pi schaltet seinen internen Pull-up ein.

Die Aufnahme-LED ist im Originalgerät nicht verbaut. Das Programm unterstützt sie bereits, sie lässt sich also ohne Änderung am Code nachrüsten. Ohne LED funktioniert alles genauso.

Der Elko hält die Gleichspannung am Ausgang des Mikrofonmoduls (etwa 1,25 V) vom Grabber fern. Die Anschlüsse GAIN und AR des Moduls bleiben offen, die weiße Cinch-Buchse bleibt frei. An Pin 37 darf außer dem Modul nichts angeschlossen werden, denn ein GPIO-Pin liefert nur wenig Strom.

Den XL6009 vor dem Anschließen der Kamera mit einem Multimeter auf 12 V einstellen. Der Ausgang lässt sich am Modul verstellen und kann sonst zu hoch sein.

Der Wandler zieht aus der Powerbank etwa 2,5- bis 3-mal so viel Strom, wie die Kamera bei 12 V braucht. Er kann außerdem Störungen auf die 5-V-Leitung bringen. Meldet der Pi Unterspannung, hilft möglicherweise ein eigener Powerbank-Ausgang für den Wandler und ein Elko an dessen Eingang.

Der Grabber wird extern mit 5 V versorgt. Dafür ist nur die 5-V-Ader seines USB-Kabels zum Pi getrennt, GND und Datenleitungen bleiben verbunden.

## 3D-Druck

Die Druckdateien liegen in [3D-Daten](3D-Daten), Ansichten aus Fusion 360 in [Fusion360-Bilder](Fusion360-Bilder).

| Datei | Teil |
|---|---|
| [CCTV_Griffschale_TOP.stl](3D-Daten/CCTV_Griffschale_TOP.stl), [CCTV_Griffschale_BOT.stl](3D-Daten/CCTV_Griffschale_BOT.stl) | die beiden Hälften des Griffs |
| [CCTV_Griff_Bodenplatte.stl](3D-Daten/CCTV_Griff_Bodenplatte.stl) | Bodenplatte des Griffs |
| [CCTV_RPi-Halter_TOP.stl](3D-Daten/CCTV_RPi-Halter_TOP.stl), [CCTV_RPi-Halter_BOT.stl](3D-Daten/CCTV_RPi-Halter_BOT.stl) | Halter für den Raspberry Pi |
| [CCTV_Displayhalter_TOP.stl](3D-Daten/CCTV_Displayhalter_TOP.stl), [CCTV_Displayhalter_BOT.stl](3D-Daten/CCTV_Displayhalter_BOT.stl) | Halter für das Display |

| Display und Pi | Vorderseite | Griff |
|---|---|---|
| ![Halter von hinten](<Fusion360-Bilder/Bildschirmfoto 2026-12-22 um 15.10.56.png>) | ![Halter von vorne](<Fusion360-Bilder/Bildschirmfoto 2026-12-22 um 15.11.05.png>) | ![Griff](<Fusion360-Bilder/Bildschirmfoto 2026-12-22 um 15.11.12.png>) |

## Installation

Das Installationsskript fasst die Einrichtung des Originalgeräts zusammen. Auf einer frischen SD-Karte wurde es noch nicht getestet.

1. **Raspberry Pi OS Lite (32 Bit, trixie)** mit dem Raspberry Pi Imager auf die SD-Karte schreiben. Dabei einstellen:
   - Benutzername `admin` (muss so heißen, die Dienste verwenden ihn)
   - Gerätename `handheld-cctv`
   - eigenes WLAN mit richtigem WLAN-Land
   - SSH einschalten
2. Per SSH anmelden: `ssh admin@handheld-cctv.local`
3. Das Projekt holen:

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   git clone https://github.com/AntonPower/Handheld_CCTV.git
   cd Handheld_CCTV
   ```

4. Den Display-Treiber aus dem [Repository von Waveshare](https://github.com/waveshare/LCD-show) holen. Nur diese eine Datei wird gebraucht, nicht das Skript von dort:

   ```bash
   git clone --depth 1 https://github.com/waveshare/LCD-show.git /tmp/LCD-show
   sudo cp /tmp/LCD-show/waveshare35a-overlay.dtb /boot/firmware/overlays/waveshare35a.dtbo
   ```

5. Installieren und neu starten. Das Skript fragt nach einem eigenen Passwort für den Hotspot.

   ```bash
   sudo bash installation/install.sh
   sudo reboot
   ```

6. Beim ersten Start die drei Kreuze auf dem Display genau antippen. Damit ist der Touch kalibriert.

Auf dem Originalgerät stehen zusätzlich `arm_freq=700` und `dtparam=sd_overclock=25` in der `config.txt`. Das senkt den Stromverbrauch und den Takt der SD-Karte. Nötig ist es nicht.

## Bedienung

| Am Gerät | Wirkung |
|---|---|
| `PHOTO` / `VIDEO` | zwischen Foto und Video wechseln |
| `SHOT` oder `REC` / `STOP`, alternativ Taster kurz drücken | Foto machen, Aufnahme starten oder beenden |
| `PLAY` | Galerie öffnen, mit `CAM` oder dem Taster zurück |
| `DEL` zweimal | Aufnahme löschen |
| `PWR`, dann `YES` | ausschalten |
| Taster 3 Sekunden halten | Ausschalt-Abfrage öffnen, noch einmal 3 Sekunden halten schaltet aus |

Den Strom erst trennen, wenn die grüne LED am Pi aus ist.

**Webseite:** im Heimnetz unter `http://handheld-cctv.local:8080`. Ohne bekanntes WLAN öffnet die Kamera nach etwa 40 Sekunden den Hotspot `Handheld-CCTV`, dann gilt `http://10.42.0.1:8080`. Neue WLANs lassen sich auf der Webseite unter `WLAN SETUP` eintragen.

> Die Webseite hat keine Anmeldung. Wer im selben WLAN ist, kann Aufnahmen ansehen und löschen. Deshalb nur in vertrauenswürdigen Netzen benutzen und nicht ins Internet freigeben.

**Touch neu kalibrieren:**

```bash
sudo systemctl stop kamera
python3 ~/cctv/kamera.py --kalibrieren
```

Danach mit Strg+C beenden und mit `sudo systemctl start kamera` wieder starten.

## Aufbau der Dateien

| Pfad | Inhalt |
|---|---|
| [programm/kamera.py](programm/kamera.py) | Kamera-App auf dem Display |
| [programm/web.py](programm/web.py) | Webseite für Aufnahmen und WLAN |
| [programm/hotspot.sh](programm/hotspot.sh) | öffnet den Hotspot, wenn kein WLAN da ist |
| [installation](installation) | Installationsskript und Dienste für den Autostart |
| [3D-Daten](3D-Daten) | Druckdateien (STL) |
| [Fusion360-Bilder](Fusion360-Bilder) | Ansichten der Konstruktion |
| [docs](docs) | Bilder der Software, Fotos und Beispielaufnahmen |

## Technische Hinweise

- **Streifen im Bild:** In voller Auflösung (720×576) verliert der Pi 2 am USB-Anschluss Bilddaten, und Bildteile verrutschen. Die App holt deshalb 360×576 vom Grabber.
- **Treppen an Kanten:** Bei 720×288 und 360×288 lässt der Grabber ganze Zeilengruppen weg. Deshalb wird nur die Breite halbiert.
- **Kammstreifen bei Bewegung:** PAL-Kameras senden zwei Halbbilder nacheinander. Die App nutzt nur eines davon. Gespeichert wird mit 360×288 Bildpunkten bei 25 Bildern pro Sekunde.
- **Display:** Bei schnellen Bewegungen kann das Bild auf dem Display kurz versetzt aussehen, weil die Übertragung über SPI etwa 0,15 Sekunden pro Bild braucht. Die Aufnahme ist davon nicht betroffen.
- **Ton:** Der Eingang erwartet Line-Pegel, ein Mikrofon ohne Verstärker ist zu leise. Die App nimmt nur die rote Buchse auf, weil die offene weiße sonst Rauschen hineinbringt. Beim Abspielen ist der Ton auf beiden Seiten zu hören. Für die weiße Buchse in `kamera.py` den Wert `TON_KANAL` auf 0 setzen. Ohne Audiogerät nimmt die App stumm auf.
- **Stromversorgung:** Bei zu schwacher Powerbank oder dünnem Kabel meldet der Pi Unterspannung. Prüfen lässt sich das mit `vcgencmd get_throttled`.
