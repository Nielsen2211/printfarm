"""Danish texts for the public link."""
from ..i18n import add_translations

add_translations("da", {
    "Turn on login first. Anyone with the link could otherwise control your printers.":
        "Slå login til først. Ellers kan alle med linket styre dine printere.",
    "{host} is not a web address. Type it like print.company.com.":
        "{host} er ikke en webadresse. Skriv den som print.firma.dk.",
    "Type the address you want, e.g. print.company.com.": "Skriv den adresse, du vil have, fx print.firma.dk.",
    "Paste the tunnel token from Cloudflare.": "Indsæt tunnel-tokenet fra Cloudflare.",
    "Unknown choice.": "Ukendt valg.",
    "Could not install the program: {why}": "Kunne ikke installere programmet: {why}",
    "Something went wrong: {why}": "Noget gik galt: {why}",
    "PrintFarm can install {name} by itself on Linux (e.g. a Raspberry Pi). Here, install it yourself first.":
        "PrintFarm kan selv installere {name} på Linux (fx en Raspberry Pi). Her skal du installere det selv først.",
    "Tailscale did not start.": "Tailscale startede ikke.",
    "Tailscale did not give a public address.": "Tailscale gav ikke en offentlig adresse.",
    "Nobody logged in to Tailscale in time. Press the button to try again.":
        "Der blev ikke logget ind på Tailscale i tide. Tryk på knappen for at prøve igen.",
    "Funnel was not allowed in time. Press the button to try again.":
        "Funnel blev ikke tilladt i tide. Tryk på knappen for at prøve igen.",
    "Funnel is not allowed on your Tailscale account. Open the Tailscale admin page, Access controls, and allow Funnel.":
        "Funnel er ikke tilladt på din Tailscale-konto. Åbn Tailscales admin-side, Access controls, og tillad Funnel.",
    "Tailscale could not open the public address.": "Tailscale kunne ikke åbne den offentlige adresse.",
    "Cloudflare did not connect. Check that this computer is online.":
        "Cloudflare fik ikke forbindelse. Tjek at computeren er på nettet.",
    "Cloudflare did not accept the tunnel. Check the token or log in again.":
        "Cloudflare godkendte ikke tunnelen. Tjek tokenet, eller log ind igen.",
    "Nobody logged in to Cloudflare in time. Press the button to try again.":
        "Der blev ikke logget ind på Cloudflare i tide. Tryk på knappen for at prøve igen.",
    "Cloudflare could not make the tunnel.": "Cloudflare kunne ikke oprette tunnelen.",
    "Cloudflare could not use {host}. It must be on the domain you chose when you logged in.":
        "Cloudflare kunne ikke bruge {host}. Den skal ligge på det domæne, du valgte, da du loggede ind.",
    "PrintFarm has a new link": "PrintFarm har fået et nyt link",
    "The temporary Cloudflare link changed. Open PrintFarm here: {url}":
        "Det midlertidige Cloudflare-link er skiftet. Åbn PrintFarm her: {url}",
})
