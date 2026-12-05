# PrintFarm

Egen software til at styre 3D-printere. Den virker til én hobbyprinter derhjemme og kan vokse til en hel print farm med mange printere.

Alt kører lokalt på dit eget netværk. Der er ingen sky og ingen konto, og dine printere og filer forlader aldrig dit hus.

![Oversigt](docs/dashboard.png)

## Hvad den kan (version 0.2)

- **Opsætningsguide** første gang du åbner appen: vælg hobby, lille forretning eller print farm, hvor mange printere du har og hvilke funktioner du vil bruge. Appen tilpasser sig derefter.
- **Find printere automatisk** på netværket og **test forbindelsen**, før de gemmes, med konkrete tips hvis noget driller.
- **Frie navne og placeringer**: kald printeren "Bambu i stuen" og placér den i "Værksted". Ingen R1-01-koder.

- **Oversigt** med store kort (få printere) eller kompakt gitter (mange printere), live-status, tid tilbage og hvornår printet er færdigt.
- **"Venter på dig"**: en to-do-liste over printere, der skal have pladen tømt, er fejlet eller på pause, med knappen lige ved siden af.
- **Styring**: pause, fortsæt og stop print, og start et nyt print ved at uploade en fil.
- **Tøm pladen**: når et print er færdigt, står printeren som "Tøm pladen", indtil du trykker "Tømt". Så kan der ikke blive startet et nyt print oven i et gammelt.
- **Historik** over alle print med varighed og resultat.
- **Bibliotek** med dine printfiler (.gcode og .3mf fra Bambu Studio, OrcaSlicer, PrusaSlicer og Cura). PrintFarm læser selv printtid, filament, farver og billede, også for 3MF-filer med flere plader.
- **Printkø**: læg filer i kø med antal og prioritet. Når en printer er klar og pladen er tømt, starter næste print af sig selv på en printer, der passer (rigtig model, filament i AMS). Fejlede print lægges tilbage i køen.
- **Plan efter din dag**: fortæl hvornår du står op og går i seng, eller hvornår du går en runde. PrintFarm vælger print, så de er færdige når du kommer forbi, fx et langt print om aftenen. Planen viser hvornår du skal forbi, hvilke plader der skal tømmes, og hvornår køen er færdig.
- **Filament**: lager pr. farve (forseglet, åben, tørret, i printer), tørring med nedtælling, hvilke ruller du skal hente til printerne, og en indkøbsliste ud fra hvor mange ruller du altid vil have på lager.
- **Pris pr. print**: forbruget læses fra den slicede fil (Bambu Studio, OrcaSlicer, PrusaSlicer, Cura) eller fra Bambu AMS og trækkes fra rullen. Prisen er filament plus strøm.
- **Statistik**: hvor mange print der lykkes, printtid, forbrug, pris pr. emne og hvorfor print fejler.
- **Beskeder på telefonen** når et print er færdigt eller fejler, via ntfy (gratis), Telegram, Pushover, Discord eller webhook, med stille timer om natten.
- **Virker med**: Bambu Lab (LAN), Prusa (PrusaLink), Klipper (Moonraker / Mainsail / Fluidd) og OctoPrint. Der er også en simulator, så du kan prøve det hele uden printere.
- **Login og sikker adgang**: beskyt PrintFarm med en adgangskode (i opsætningsguiden eller under Indstillinger → Adgang), se hvilke enheder der er logget ind, og log dem ud. Brug PrintFarm fra telefonen uden for huset gennem Tailscale (gratis, ingen åbne porte i routeren). Appen finder selv din Tailscale-adresse og viser en QR-kode.
- **App på telefonen**: læg PrintFarm på hjemmeskærmen, så den åbner i fuld skærm som en almindelig app.
- **Backup og opdatering med ét klik**: automatisk backup hver nat, gendannelse og opdatering fra appen. Se [Backup og opdatering](#backup-og-opdatering).
- Virker på computer, tablet og telefon. Lyst og mørkt tema følger din enhed.

### Forretning (valgfrit)

Sælger du dine print, kan du slå **Forretning** til under Indstillinger → Funktioner (eller vælge profilen Lille forretning / Print farm i opsætningsguiden). For en hobbybruger er det slået fra, så appen forbliver enkel.

- **Produkter** med stk. pr. plade, printtid, filament, pris, kostpris og dækningsbidrag.
- **Produktionsserier** (fx 470 / 500 stk.) med forventet færdigtid og deadline. De tæller selv op, når et print med produktets filnavn bliver færdigt, eller når printkøen melder en plade færdig.
- **Lager** af færdige varer: på lager, reserveret til ordrer, på vej og minimum.
- **Ordrer** fra fx Etsy eller webshop. PrintFarm viser, om varerne er på lager, og kan starte produktion af det der mangler.
- **Pakning og forsendelse**: kasseberegning (hvilke og hvor mange kasser), pakkesedler og adresselabels (100 × 150 mm) med stregkode, og track & trace.

Næste trin er printkø med automatisk fordeling, filamentlager og business-funktioner (produkter, ordrer, lager og forsendelse). Se [ARCHITECTURE.md](ARCHITECTURE.md).

## Installation

Du skal bruge en computer, der står tændt på samme netværk som printerne. En Raspberry Pi 4/5, en gammel bærbar eller en Mac mini er fint.

### Raspberry Pi eller Linux (anbefalet)

```bash
git clone https://github.com/Nielsen2211/printfarm.git
cd printfarm
./install.sh
```

Scriptet installerer det hele, starter PrintFarm automatisk når computeren tænder, og skriver adressen, du skal åbne, fx `http://192.168.1.20:8080`. Ligger koden i et privat repo, beder det én gang om dit GitHub-login (brugernavn og et token som adgangskode), så opdateringer fra appen virker bagefter. Valg: `./install.sh --port 8081` eller `--no-service`.

Det kræver Python 3.11 eller nyere (Raspberry Pi OS Bookworm eller nyere har det).

### Docker

```bash
git clone https://github.com/Nielsen2211/printfarm.git
cd printfarm
docker compose up -d
```

Dine data ligger i mappen `data/` ved siden af. Opdater med `./update.sh`.

### Windows, Mac eller manuelt

```bash
git clone https://github.com/Nielsen2211/printfarm.git
cd printfarm
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Åbn derefter `http://<computerens-ip>:8080` i en browser på en hvilken som helst enhed på netværket. På samme computer er det `http://localhost:8080`.

Glemt adgangskoden? Kør `python run.py --reset-password` på computeren. Så slås login fra, og du kan vælge en ny.

## Backup og opdatering

Under **Backup og opdatering** i menuen:

- **Automatisk backup hver nat** (kl. 03:30 som standard). De nyeste 14 gemmes. Du kan også få en kopi lagt på en USB-nøgle eller et netværksdrev, så et ødelagt SD-kort ikke tager backupperne med sig.
- **Tag backup nu** og **hent** den som én zip-fil. Den indeholder alt: printere, kø, bibliotek med printfiler, filament, historik, beskeder og forretningsdata.
- **Gendan** en backup fra listen eller fra en fil. Det du har nu, gemmes først som en backup, så du altid kan fortryde. Sådan flytter du også PrintFarm til en ny computer.
- **Opdater med ét klik**: appen viser, når der er en ny version, og hvad der er nyt. Når du trykker **Opdater nu**, tager den en backup, henter den nye version, tjekker at den kan starte og genstarter. Kan den nye version ikke starte, bliver den på den gamle. Virker noget ikke bagefter, kan du trykke **Gå tilbage**. Printerne printer videre imens.

Backupperne ligger i `data/backups/`.

## Tilføj dine printere

Guiden hjælper dig første gang. Senere: **Printere → Tilføj printer**. Appen leder selv efter printere på dit netværk og viser dem med navn og model. Du skal højst skrive én kode:

| Printer | Det skal du gøre |
|---|---|
| **Bambu Lab** (X1, P1, A1, H2 …) | Skriv printerens **Access Code** (8 tegn). Slå **LAN Only Mode** og **Developer Mode** til på printeren under Indstillinger → Netværk; nyere firmware tillader ellers ikke styring fra andre programmer. IP og serienummer finder appen selv. |
| **Prusa** (MK4/MK4S, CORE One, XL, MINI med PrusaLink) | Skriv PrusaLink-adgangskoden fra printerens skærm (Indstillinger → Netværk → PrusaLink). |
| **Klipper** (Voron, Creality K1/K2 med Klipper, Sovol …) | Tryk **Tilføj**. Intet at skrive. Flere på én gang: **Tilføj alle uden kode**. |
| **OctoPrint** (Ender og andre Marlin-printere via USB) | Tryk **Godkend i OctoPrint** og tryk *Allow* i OctoPrint-vinduet. Ingen nøgle at kopiere. |

Finder appen ikke printeren, kan du skrive dens IP-adresse, så finder appen selv ud af hvilken type det er. Ellers kan du vælge typen selv. Når en ny printer dukker op på netværket senere, viser oversigten en besked om det.

Giv gerne hver printer en fast IP-adresse i din router.

**Tip:** Åbn en printer direkte med `http://<server>:8080/#/p/<id>`. Det er praktisk som QR-kode på selve printeren.

## Udvikling

```bash
pip install pytest
python -m pytest -q
```

Se [ARCHITECTURE.md](ARCHITECTURE.md) for hvordan koden er bygget op, og [DESIGN.md](DESIGN.md) for designsystemet.
