// Danish for login, access and the phone app (auth.js, pages/access.js). English text -> Danish text.
import { addTranslations } from "../../i18n.js";

addTranslations("da", {
  // login screen
  "Enter your password to see and control your printers.": "Skriv din adgangskode for at se og styre dine printere.",
  "Password": "Adgangskode",
  "Show password": "Vis adgangskode",
  "Keep me logged in on this device": "Hold mig logget ind på denne enhed",
  "Log in": "Log ind",
  "Log out": "Log ud",
  "Forgot your password?": "Glemt adgangskoden?",
  "Run this on the computer Spoolmill runs on. It turns login off, so you can choose a new password under Settings → Access.":
    "Kør dette på computeren, Spoolmill kører på. Så slås login fra, og du kan vælge en ny adgangskode under Indstillinger → Adgang.",
  "You were logged out. Log in again to continue.": "Du er blevet logget ud. Log ind igen for at fortsætte.",

  // password fields and setup step
  "Current password": "Nuværende adgangskode",
  "New password": "Ny adgangskode",
  "Repeat password": "Gentag adgangskoden",
  "At least {n} characters. A short sentence is easy to remember and hard to guess.":
    "Mindst {n} tegn. En kort sætning er nem at huske og svær at gætte.",
  "The password must be at least {n} characters.": "Adgangskoden skal være mindst {n} tegn.",
  "The two passwords are not the same.": "De to adgangskoder er ikke ens.",
  "Protect Spoolmill with a password": "Beskyt Spoolmill med en adgangskode",
  "Then only you can start and stop prints, also from your phone when you are away from home. Without a password, anyone on your Wi-Fi can.":
    "Så er det kun dig, der kan starte og stoppe print, også fra telefonen når du er ude. Uden adgangskode kan alle på dit wifi.",
  "Login is on. Only people who know the password can use Spoolmill.": "Login er slået til. Kun dem, der kender adgangskoden, kan bruge Spoolmill.",
  "You can change the password or see logged-in devices under Settings → Access.": "Du kan skifte adgangskode og se loggede ind enheder under Indstillinger → Adgang.",
  "Choose a password, or press Skip to do it later.": "Vælg en adgangskode, eller tryk Spring over for at gøre det senere.",

  // dashboard nudge and settings card
  "Add a password": "Tilføj en adgangskode",
  "Right now anyone on your Wi-Fi can stop a print. It takes 20 seconds.": "Lige nu kan alle på dit wifi stoppe et print. Det tager 20 sekunder.",
  "Not now": "Ikke nu",
  "Protect Spoolmill": "Beskyt Spoolmill",
  "Open": "Åbn",
  "Login is on. Change the password, see logged-in devices, and use Spoolmill from your phone away from home.":
    "Login er slået til. Skift adgangskode, se loggede ind enheder, og brug Spoolmill fra telefonen uden for huset.",
  "Anyone on your Wi-Fi can control your printers. Add a password, and use Spoolmill from your phone away from home.":
    "Alle på dit wifi kan styre dine printere. Tilføj en adgangskode, og brug Spoolmill fra telefonen uden for huset.",

  // access page
  "Access": "Adgang",
  "Access and security": "Adgang og sikkerhed",
  "Who can use Spoolmill, and how you reach it from your phone.": "Hvem der kan bruge Spoolmill, og hvordan du når den fra telefonen.",
  "Settings": "Indstillinger",
  "Login is on": "Login er slået til",
  "Login is off": "Login er slået fra",
  "Only people who know the password can see and control your printers.": "Kun dem, der kender adgangskoden, kan se og styre dine printere.",
  "Change password": "Skift adgangskode",
  "Forgot it? Run {cmd} on the computer Spoolmill runs on.": "Glemt den? Kør {cmd} på computeren, Spoolmill kører på.",
  "Turn login off": "Slå login fra",
  "Turn login off?": "Slå login fra?",
  "Then anyone on your Wi-Fi, and anyone who reaches Spoolmill through Tailscale, can control your printers.":
    "Så kan alle på dit wifi, og alle der når Spoolmill gennem Tailscale, styre dine printere.",
  "Right now anyone on your Wi-Fi can open Spoolmill and stop a print. With a password, only you can, also from your phone when you are away.":
    "Lige nu kan alle på dit wifi åbne Spoolmill og stoppe et print. Med en adgangskode er det kun dig, også fra telefonen når du er ude.",
  "Turn on login": "Slå login til",
  "Login is on. This device stays logged in.": "Login er slået til. Denne enhed forbliver logget ind.",
  "Other devices are logged out and must log in with the new password.": "Andre enheder bliver logget ud og skal logge ind med den nye adgangskode.",
  "Cancel": "Annuller",
  "Save password": "Gem adgangskode",
  "Password changed": "Adgangskoden er skiftet",
  "Logged-in devices": "Loggede ind enheder",
  "Log out all other devices": "Log alle andre enheder ud",
  "Log out all other devices?": "Log alle andre enheder ud?",
  "They must log in again with the password.": "De skal logge ind igen med adgangskoden.",
  "Other devices are logged out": "Andre enheder er logget ud",
  "Device logged out": "Enheden er logget ud",
  "This device": "Denne enhed",
  "Active now": "Aktiv nu",
  "{n} min ago": "for {n} min. siden",
  "{n} hours ago": "for {n} timer siden",
  "Copy": "Kopiér",
  "Copied": "Kopieret",
  "Copy the address by hand: {url}": "Kopiér adressen selv: {url}",

  "Use Spoolmill away from home": "Brug Spoolmill uden for huset",
  "We recommend Tailscale. It is free for personal use and makes a private, encrypted connection between your phone and Spoolmill. Nothing is opened on your router, so strangers on the internet cannot even see Spoolmill.":
    "Vi anbefaler Tailscale. Det er gratis til privat brug og laver en privat, krypteret forbindelse mellem din telefon og Spoolmill. Der åbnes intet i din router, så fremmede på internettet kan slet ikke se Spoolmill.",
  "Turn on login first, so a lost phone cannot control your printers.": "Slå login til først, så en mistet telefon ikke kan styre dine printere.",
  "You are connected through Tailscale right now. It works!": "Du er forbundet gennem Tailscale lige nu. Det virker!",
  "Tailscale is running. Your phone can reach Spoolmill from anywhere.": "Tailscale kører. Din telefon kan nå Spoolmill hvor som helst.",
  "Open this address on your phone (with the Tailscale app on), or scan the code:": "Åbn denne adresse på telefonen (med Tailscale-appen slået til), eller scan koden:",
  "Tip: do step 3 below to get a secure https address, so the app can be installed.": "Tip: lav trin 3 herunder for at få en sikker https-adresse, så appen kan installeres.",
  "Use this address in phone notifications": "Brug adressen i beskeder på telefonen",
  "Notifications now link to this address": "Beskeder linker nu til denne adresse",
  "Tailscale is installed on this computer but not connected. Run {cmd} and log in.": "Tailscale er installeret på computeren, men ikke forbundet. Kør {cmd} og log ind.",
  "How it is set up": "Sådan er det sat op",
  "Set it up in 4 steps (about 5 minutes)": "Sæt det op i 4 trin (cirka 5 minutter)",
  "Install Tailscale on the computer that runs Spoolmill.": "Installér Tailscale på computeren, der kører Spoolmill.",
  "On a Raspberry Pi or other Linux computer, run:": "På en Raspberry Pi eller anden Linux-computer skriver du:",
  "It shows a link. Open it and log in (Google, Microsoft, Apple or GitHub). On Windows or Mac, get the app from {link}.":
    "Der kommer et link. Åbn det og log ind (Google, Microsoft, Apple eller GitHub). På Windows eller Mac henter du appen fra {link}.",
  "Install the Tailscale app on your phone": "Installér Tailscale-appen på din telefon",
  "From the App Store or Google Play. Log in with the same account. Now your phone can reach Spoolmill, also on 4G/5G.":
    "Fra App Store eller Google Play. Log ind med den samme konto. Nu kan telefonen nå Spoolmill, også på 4G/5G.",
  "Get a secure https address (recommended)": "Få en sikker https-adresse (anbefalet)",
  "Needed to install Spoolmill as an app on your phone. On the Spoolmill computer, run:": "Det skal til for at installere Spoolmill som app på telefonen. Skriv på Spoolmill-computeren:",
  "The first time, it asks you to turn on HTTPS in the Tailscale admin page. Just follow the link it prints.":
    "Første gang beder den dig slå HTTPS til på Tailscales admin-side. Følg bare linket, den viser.",
  "Open the address on your phone": "Åbn adressen på telefonen",
  "Come back to this page: we show the address and a QR code as soon as Tailscale is running. Then add it to your home screen (see below).":
    "Kom tilbage til denne side: vi viser adressen og en QR-kode, så snart Tailscale kører. Læg den derefter på hjemmeskærmen (se herunder).",
  "Do not open a port on your router (port forwarding). Then everyone on the internet can try to guess your password, and printers can be dangerous if they are started by mistake.":
    "Åbn ikke en port i din router (port forwarding). Så kan alle på internettet prøve at gætte din adgangskode, og printere kan være farlige, hvis de bliver startet ved en fejl.",

  "Put Spoolmill on your phone": "Få Spoolmill på telefonen",
  "Get an icon on your home screen that opens Spoolmill full screen, like a normal app.": "Få et ikon på hjemmeskærmen, der åbner Spoolmill i fuld skærm, som en almindelig app.",
  "You are using Spoolmill as an app. Nice!": "Du bruger Spoolmill som app. Fedt!",
  "Install Spoolmill as an app": "Installér Spoolmill som app",
  "iPhone and iPad": "iPhone og iPad",
  "Android": "Android",
  "Open the address in Safari, tap the Share button {i} and choose Add to Home Screen.": "Åbn adressen i Safari, tryk på Del-knappen {i}, og vælg Føj til hjemmeskærm.",
  "Open the address in Chrome, tap the menu ⋮ and choose Install app (or Add to home screen).": "Åbn adressen i Chrome, tryk på menuen ⋮, og vælg Installér app (eller Føj til startskærm).",
  "At home, on your Wi-Fi": "Hjemme, på dit wifi",
  "Scan the code with your phone's camera to open Spoolmill, or type the address:": "Scan koden med telefonens kamera for at åbne Spoolmill, eller skriv adressen:",
  "On a plain http address the phone adds a shortcut instead of a full app. With the secure https address from step 3 above you get the real app.":
    "På en almindelig http-adresse lægger telefonen en genvej i stedet for en rigtig app. Med den sikre https-adresse fra trin 3 ovenfor får du den rigtige app.",
  // first-run setup (simpler guide)
  "Add a username": "Tilføj et brugernavn",
  "Change username": "Skift brugernavn",
  "Choose a username and password, or press Skip to do it later.": "Vælg brugernavn og adgangskode, eller tryk Spring over for at gøre det senere.",
  "Choose a username.": "Vælg et brugernavn.",
  "Create your login": "Opret dit login",
  "Only people with the login can see and control your printers, also from your phone when you are away. Without it, anyone on your Wi-Fi can.": "Kun dem med login kan se og styre dine printere, også fra telefonen når du er væk. Uden login kan alle på dit Wi-Fi.",
  "E.g. your first name": "F.eks. dit fornavn",
  "From now on you log in with the username and the password.": "Fremover logger du ind med brugernavnet og adgangskoden.",
  "Hide password": "Skjul adgangskode",
  "Log in to see and control your printers.": "Log ind for at se og styre dine printere.",
  "Login is on. You log in as {name}.": "Login er slået til. Du logger ind som {name}.",
  "Right now anyone on your Wi-Fi can open Spoolmill and stop a print. With a login, only you can, also from your phone when you are away.": "Lige nu kan alle på dit Wi-Fi åbne Spoolmill og stoppe et print. Med et login kan kun du, også fra telefonen når du er væk.",
  "You can change the username or password, or see logged-in devices, under Settings → Access.": "Du kan skifte brugernavn eller adgangskode og se loggede ind enheder under Indstillinger → Adgang.",
  "You log in as {name}. Only people who know the login can see and control your printers.": "Du logger ind som {name}. Kun dem, der kender login, kan se og styre dine printere.",
  "You log in with this and the password.": "Du logger ind med dette og adgangskoden.",
});
