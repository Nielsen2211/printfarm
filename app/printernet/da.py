"""Danish texts for the printer network."""
from ..i18n import add_translations

add_translations("da", {
    "The printer network needs a small helper that is installed with PrintFarm on Linux. Run this once on the computer: {cmd}":
        "Printernetværket skal bruge et lille hjælpeprogram, som installeres sammen med PrintFarm på Linux. Kør dette én gang på computeren: {cmd}",
    "The printer network helper is not allowed to run. Run this once on the computer: {cmd}":
        "Printernetværkets hjælpeprogram må ikke køre. Kør dette én gang på computeren: {cmd}",
    "This computer does not use NetworkManager, which the printer network needs (Raspberry Pi OS Bookworm or newer has it).":
        "Denne computer bruger ikke NetworkManager, som printernetværket skal bruge (Raspberry Pi OS Bookworm eller nyere har det).",
    "The firewall program nftables is missing. Install it with: sudo apt install nftables":
        "Firewall-programmet nftables mangler. Installér det med: sudo apt install nftables",
    "This computer has no Wi-Fi.": "Denne computer har ikke wifi.",
    "Plug in a network cable first. Your colleagues and PrintFarm's updates use the cable once the Wi-Fi is for the printers.":
        "Sæt et netværkskabel i først. Dine kolleger og PrintFarms opdateringer bruger kablet, når wifi'en er til printerne.",
    "Could not find a free address range for the printer network.":
        "Kunne ikke finde et ledigt adresseområde til printernetværket.",
    "The network name can have letters, digits, spaces, dots, dashes and underscores (max 32).":
        "Netværksnavnet må have bogstaver (uden æøå), tal, mellemrum, punktum, bindestreg og understreg (højst 32).",
    "The password needs 8 to 63 characters (no backslash, no space at the start or end).":
        "Adgangskoden skal have 8 til 63 tegn (ingen backslash, intet mellemrum først eller sidst).",
    "Pick the country you are in.": "Vælg det land, du er i.",
    "Unknown Wi-Fi channel.": "Ukendt wifi-kanal.",
    "The Wi-Fi could not start the printer network. The Wi-Fi is back to how it was. Details: {detail}":
        "Wifi'en kunne ikke starte printernetværket. Wifi'en er tilbage, som den var. Detaljer: {detail}",
    "The printer network is off.": "Printernetværket er slukket.",
    "The computer took too long to answer. Try again.": "Computeren var for længe om at svare. Prøv igen.",
    "You are connected to PrintFarm over this computer's Wi-Fi. Open PrintFarm over the cable instead (e.g. {url}), or you would lose the connection.":
        "Du er forbundet til PrintFarm via computerens wifi. Åbn PrintFarm via kablet i stedet (fx {url}), ellers mister du forbindelsen.",
    "This computer reaches the internet over Wi-Fi right now. Plug in a network cable that has internet first.":
        "Computeren går på internettet via wifi lige nu. Sæt først et netværkskabel med internet i.",
    "We turned the printer network off again, because your browser could not reach PrintFarm afterwards. Nothing else changed.":
        "Vi slukkede printernetværket igen, fordi din browser ikke kunne nå PrintFarm bagefter. Intet andet er ændret.",
    "The printer network works on a Raspberry Pi or a Linux computer with Wi-Fi and a network cable.":
        "Printernetværket virker på en Raspberry Pi eller en Linux-computer med wifi og netværkskabel.",
    "The printer network is not available when PrintFarm runs in Docker. Use the Raspberry Pi image or the normal Linux install.":
        "Printernetværket findes ikke, når PrintFarm kører i Docker. Brug Raspberry Pi-billedet eller den almindelige Linux-installation.",
    "Something went wrong: {detail}": "Noget gik galt: {detail}",
    "The Pi's Wi-Fi is the printers' network right now. Turn that off first.":
        "Pi'ens wifi er printernes netværk lige nu. Slå det fra først.",
    "The printers use their own router on the network cable right now. Stop that first.":
        "Printerne bruger deres egen router på netværkskablet lige nu. Stop det først.",
    "Plug the network cable into a LAN port on the printers' router (not its internet/WAN port) and wait until the Pi gets an address.":
        "Sæt netværkskablet i en LAN-port på printernes router (ikke dens internet/WAN-port), og vent til Pi'en får en adresse.",
    "Connect the Pi's Wi-Fi to your normal network first (Settings, Wi-Fi).":
        "Forbind først Pi'ens wifi til jeres normale netværk (Indstillinger, Wifi).",
})
