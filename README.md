# PrintFarm

Egen software til at styre 3D-printere. Den virker til én hobbyprinter derhjemme og kan vokse til en hel print farm med mange printere.

Alt kører lokalt på dit eget netværk. Der er ingen sky og ingen konto, og dine printere og filer forlader aldrig dit hus.

![Oversigt](docs/dashboard.png)

## Hvad den kan (version 0.1)

- **Oversigt over alle printere** i et gitter, grupperet efter reol eller gruppe, med live-status, tid tilbage og fremskridt.
- **"Har brug for dig"**: viser hvilke printere der skal have pladen ryddet, er fejlet, på pause eller har en fejl.
- **Styring**: pause, fortsæt og stop print, og start et nyt print ved at uploade en fil.
- **Ryd plade**: når et print er færdigt, står printeren som "Ryd plade", indtil du trykker "Ryddet". Så kan der ikke blive startet et nyt print oven i et gammelt.
- **Historik** over alle print med varighed og resultat.
- **Virker med**: Bambu Lab (LAN), Klipper (Moonraker / Mainsail / Fluidd) og OctoPrint. Der er også en simulator, så du kan prøve det hele uden printere.
- Virker på computer, tablet og telefon. Lyst og mørkt tema følger din enhed.

### Forretning (valgfrit)

Sælger du dine print, kan du slå forretningsmodulet til under **+ Forretning** i menuen. Det er slået fra som standard, så en hobbybruger ser en enkel app.

- **Produkter** med stk. pr. plade, printtid, filament, pris, kostpris og dækningsbidrag.
- **Produktionsserier** (fx 470 / 500 stk.) med forventet færdigtid og deadline. De tæller selv op, når et print med produktets filnavn bliver færdigt, eller når printkøen melder en plade færdig.
- **Lager** af færdige varer: på lager, reserveret til ordrer, på vej og minimum.
- **Ordrer** fra fx Etsy eller webshop. PrintFarm viser, om varerne er på lager, og kan starte produktion af det der mangler.
- **Pakning og forsendelse**: kasseberegning (hvilke og hvor mange kasser), pakkesedler og adresselabels (100 × 150 mm) med stregkode, og track & trace.

Næste trin er printkø med automatisk fordeling, filamentlager og business-funktioner (produkter, ordrer, lager og forsendelse). Se [ARCHITECTURE.md](ARCHITECTURE.md).

## Installation

Du skal bruge en computer, der står tændt på samme netværk som printerne. En Raspberry Pi 4/5, en gammel bærbar eller en Mac mini er fint.

```bash
git clone https://github.com/Nielsen2211/printfarm.git
cd printfarm
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Åbn derefter `http://<computerens-ip>:8080` i en browser på en hvilken som helst enhed på netværket. På samme computer er det `http://localhost:8080`.

Der kræves Python 3.11 eller nyere. Data gemmes i mappen `data/` (en SQLite-database), så tag backup af den.

### Start automatisk på en Raspberry Pi (systemd)

```ini
# /etc/systemd/system/printfarm.service
[Unit]
Description=PrintFarm
After=network-online.target

[Service]
User=pi
WorkingDirectory=/home/pi/printfarm
ExecStart=/home/pi/printfarm/.venv/bin/python run.py
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now printfarm
```

## Tilføj dine printere

Gå til **Printere → Tilføj printer** og vælg typen.

| Printer | Det skal du bruge |
|---|---|
| **Bambu Lab** (X1, P1, A1, H2 …) | IP-adresse, serienummer og adgangskode (Access Code). Slå **LAN Only Mode** og **Developer Mode** til på printeren under Indstillinger → Netværk. Nyere firmware tillader ellers ikke styring fra andre programmer. |
| **Klipper** (Voron, Creality K1/K2 med Klipper, Sovol …) | Adressen du bruger til Mainsail/Fluidd. API-nøgle kun hvis du har slået login til. |
| **OctoPrint** (Prusa, Ender og andre Marlin-printere via USB) | OctoPrints adresse og en API-nøgle (OctoPrint → Indstillinger → Application Keys). |

Giv gerne hver printer en fast IP-adresse i din router.

**Tip:** Åbn en printer direkte med `http://<server>:8080/#/p/<id>`. Det er praktisk som QR-kode på selve printeren.

## Udvikling

```bash
pip install pytest
python -m pytest -q
```

Se [ARCHITECTURE.md](ARCHITECTURE.md) for hvordan koden er bygget op, og hvordan nye funktioner skal kobles på.
