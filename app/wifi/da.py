"""Danish texts for the Wi-Fi settings."""
from ..i18n import add_translations

add_translations("da", {
    "Wi-Fi settings need a small helper that is installed with PrintFarm on Linux. Run this once on the computer: {cmd}":
        "Wifi-indstillingerne skal bruge et lille hjælpeprogram, som installeres sammen med PrintFarm på Linux. Kør dette én gang på computeren: {cmd}",
    "The Wi-Fi helper is not allowed to run. Run this once on the computer: {cmd}":
        "Wifi-hjælpeprogrammet må ikke køre. Kør dette én gang på computeren: {cmd}",
    "This computer does not use NetworkManager, which the Wi-Fi settings need (Raspberry Pi OS Bookworm or newer has it).":
        "Denne computer bruger ikke NetworkManager, som wifi-indstillingerne skal bruge (Raspberry Pi OS Bookworm eller nyere har det).",
    "This computer has no Wi-Fi.": "Denne computer har ikke wifi.",
    "Wi-Fi settings work on a Raspberry Pi or a Linux computer with Wi-Fi.":
        "Wifi-indstillinger virker på en Raspberry Pi eller en Linux-computer med wifi.",
    "Wi-Fi settings are not available when PrintFarm runs in Docker.":
        "Wifi-indstillinger findes ikke, når PrintFarm kører i Docker.",
    "Type the network name (up to 32 characters).": "Skriv netværkets navn (højst 32 tegn).",
    "The Wi-Fi password has 8 to 63 characters.": "Wifi-adgangskoden har 8 til 63 tegn.",
    "Pick the country you are in.": "Vælg det land, du er i.",
    "Could not join {ssid}: the password looks wrong.": "Kunne ikke komme på {ssid}: adgangskoden ser forkert ud.",
    "Could not find {ssid}. Is it nearby and switched on?": "Kunne ikke finde {ssid}. Er det i nærheden og tændt?",
    "{ssid} did not answer in time. Try again closer to the router.": "{ssid} svarede ikke i tide. Prøv igen tættere på routeren.",
    "Could not join {ssid}.": "Kunne ikke komme på {ssid}.",
    "{ssid} uses a company login (802.1X) or old WEP security, which this page can't set up. Use a normal home or guest Wi-Fi with a password.":
        "{ssid} bruger firma-login (802.1X) eller gammel WEP-sikkerhed, som denne side ikke kan sætte op. Brug et almindeligt hjemme- eller gæstenetværk med adgangskode.",
    "The Wi-Fi is the printers' own network right now. Turn the printer network off first.":
        "Wifi'en er printernes eget netværk lige nu. Slå printernetværket fra først.",
    "Something went wrong: {detail}": "Noget gik galt: {detail}",
    "Already joining {ssid}. Wait a moment.": "Er allerede ved at komme på {ssid}. Vent et øjeblik.",
})
