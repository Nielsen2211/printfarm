// Danish for the public link (publiclink.js).
import { addTranslations } from "../../i18n.js";

addTranslations("da", {
  "Finish setting up": "Gør det færdigt",
  "Open PrintFarm from anywhere": "Åbn PrintFarm hvor som helst",
  "Open PrintFarm from anywhere?": "Åbn PrintFarm hvor som helst?",
  "Get a link for your phone, also away from home. Pick one, or skip and do it later under Settings → Access.":
    "Få et link til din telefon, også når du ikke er hjemme. Vælg en af dem, eller spring over og gør det senere under Indstillinger → Adgang.",
  "A link that works on any phone or computer. Nothing to open on your router, and nothing to install for the people who use it. They log in with your password.":
    "Et link der virker på enhver telefon og computer. Intet skal åbnes i routeren, og dem der bruger det, skal ikke installere noget. De logger ind med din adgangskode.",
  "Recommended": "Anbefalet",
  "Free fixed link like printfarm.xxx.ts.net. Easiest, and best for most people.":
    "Gratis fast link som printfarm.xxx.ts.net. Nemmest og bedst for de fleste.",
  "Best if you have your own domain, e.g. print.company.com. Without a domain the free link changes when PrintFarm restarts.":
    "Bedst hvis du har dit eget domæne, fx print.firma.dk. Uden domæne skifter det gratis link, når PrintFarm genstarter.",
  "I have a domain on Cloudflare": "Jeg har et domæne hos Cloudflare",
  "You log in to Cloudflare once and pick the domain. PrintFarm does the rest.":
    "Du logger ind hos Cloudflare én gang og vælger domænet. PrintFarm klarer resten.",
  "Address for PrintFarm": "Adresse til PrintFarm",
  "Tunnel token": "Tunnel-token",
  "Saved. Paste a new one to change it.": "Gemt. Indsæt et nyt for at skifte.",
  "In Cloudflare: Zero Trust → Networks → Tunnels → Create a tunnel. Point the public hostname to {origin}.":
    "I Cloudflare: Zero Trust → Networks → Tunnels → Create a tunnel. Lad det offentlige hostname pege på {origin}.",
  "No domain: a free temporary link": "Intet domæne: et gratis midlertidigt link",
  "Works right away. The link changes when PrintFarm or the computer restarts.":
    "Virker med det samme. Linket skifter, når PrintFarm eller computeren genstarter.",
  "I already made a tunnel in Cloudflare": "Jeg har allerede lavet en tunnel i Cloudflare",
  "Paste its token.": "Indsæt dens token.",
  "Start": "Start",
  "Installing {name}…": "Installerer {name}…",
  "Starting {name}…": "Starter {name}…",
  "Log in to {name}": "Log ind hos {name}",
  "Choose the domain PrintFarm should use. Then come back here.": "Vælg det domæne, PrintFarm skal bruge. Kom så tilbage hertil.",
  "Use Google, Microsoft, Apple or GitHub. It's free. Then come back here.":
    "Brug Google, Microsoft, Apple eller GitHub. Det er gratis. Kom så tilbage hertil.",
  "This page updates by itself when you are done.": "Siden opdaterer selv, når du er færdig.",
  "Allow public links": "Tillad offentlige links",
  "Tailscale asks once if this computer may have a public link. Press Enable, then come back here.":
    "Tailscale spørger én gang, om computeren må have et offentligt link. Tryk Enable, og kom så tilbage hertil.",
  "Allow in Tailscale": "Tillad i Tailscale",
  "Details": "Detaljer",
  "Try again": "Prøv igen",
  "Turn off": "Slå fra",
  "PrintFarm is online. Open this link on any phone or computer and log in:":
    "PrintFarm er online. Åbn linket på en hvilken som helst telefon eller computer, og log ind:",
  "Open": "Åbn",
  "Connected. The address is the public hostname you set in Cloudflare.":
    "Forbundet. Adressen er det offentlige hostname, du har sat op i Cloudflare.",
  "This link changes when PrintFarm restarts.": "Linket skifter, når PrintFarm genstarter.",
  "Your phone notifications then send the new one.": "Dine telefonbeskeder sender så det nye.",
  "Turn off the link": "Slå linket fra",
  "Turn on login first. Anyone with the link could otherwise control your printers.":
    "Slå login til først. Ellers kan alle med linket styre dine printere.",
  "PrintFarm installs the programs by itself on Linux, e.g. a Raspberry Pi. On this computer, install Tailscale or cloudflared first.":
    "PrintFarm installerer selv programmerne på Linux, fx en Raspberry Pi. På denne computer skal du først installere Tailscale eller cloudflared.",
  "Want to use another account?": "Vil du bruge en anden konto?",
  "Log out of Tailscale and Cloudflare here": "Log ud af Tailscale og Cloudflare her",
  "Logged out": "Logget ud",
  "Choose another way": "Vælg en anden måde",
  "PrintFarm is no longer on the internet": "PrintFarm er ikke længere på internettet",
  "Your public link stopped: {why}": "Dit offentlige link stoppede: {why}",
  "Tailscale asks you to allow public links.": "Tailscale beder dig tillade offentlige links.",
  "Log in to {name} to finish your public link.": "Log ind hos {name} for at gøre dit offentlige link færdigt.",
  "New public link": "Nyt offentligt link",
  "When the temporary Cloudflare link changes after a restart.": "Når det midlertidige Cloudflare-link skifter efter en genstart.",
  // Settings → Access
  "Private instead: only your own devices": "Privat i stedet: kun dine egne enheder",
  "With the Tailscale app on your phone, PrintFarm is not on the internet at all. Only your own devices can reach it.":
    "Med Tailscale-appen på telefonen er PrintFarm slet ikke på internettet. Kun dine egne enheder kan nå den.",
  "A public link is turned off too.": "Et offentligt link bliver også slået fra.",
  "A link that works on any phone. Nothing to set up on your router.": "Et link, der virker på alle telefoner. Intet at sætte op på routeren.",
});
