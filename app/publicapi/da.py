"""Danish for the open API's server texts."""
from ..i18n import add_translations

add_translations("da", {
    "Give the key a name, e.g. Webshop": "Giv nøglen et navn, fx Webshop",
    "Unknown access level": "Ukendt adgangsniveau",
    "API key not found": "API-nøglen findes ikke",
    "A valid API key is needed. Send it as: Authorization: Bearer pf_...": "Der skal bruges en gyldig API-nøgle. Send den som: Authorization: Bearer pf_...",
    "This API key can only read. Make a key with \"Read and change\" to add jobs or control printers.":
        "Denne API-nøgle kan kun læse. Lav en nøgle med \"Læse og ændre\" for at tilføje job eller styre printere.",
    "The print queue is not available": "Printkøen er ikke tilgængelig",
    "The business module is off. Turn it on under Settings → Features.": "Forretningsmodulet er slået fra. Slå det til under Indstillinger → Funktioner.",
    "Order not found": "Ordren findes ikke",
    "No product has SKU {sku}": "Intet produkt har varenummeret {sku}",
    "No product is called {name}": "Intet produkt hedder {name}",
    "Each line needs a sku, product_id or name": "Hver linje skal have sku, product_id eller name",
})
