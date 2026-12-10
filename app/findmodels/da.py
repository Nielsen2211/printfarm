"""Danish texts for Find models (English is the source)."""
from ..i18n import add_translations

DA = {
    "Add your {site} key to search it.": "Tilføj din nøgle til {site} for at søge der.",
    "Anycubic did not accept the e-mail and password.": "Anycubic godkendte ikke e-mail og adgangskode.",
    "Fill in the field first.": "Udfyld feltet først.",
    "Pick at least one file.": "Vælg mindst én fil.",
    "Sign in to {site} to download from it.": "Log ind på {site} for at hente derfra.",
    "Spoolmill cannot reach {site}. Check the internet connection.":
        "Spoolmill kan ikke nå {site}. Tjek internetforbindelsen.",
    "The download failed ({code}). Try again.": "Hentningen fejlede ({code}). Prøv igen.",
    "The download failed. Try again.": "Hentningen fejlede. Prøv igen.",
    "The file is larger than 500 MB, which is too big to fetch.": "Filen er større end 500 MB og for stor til at hente.",
    "The site gave a download address Spoolmill won't use.": "Siden gav en downloadadresse, som Spoolmill ikke vil bruge.",
    "Unknown model site.": "Ukendt modelside.",
    "{site} answered something Spoolmill doesn't understand. The site may have changed.":
        "{site} svarede noget, Spoolmill ikke forstår. Siden er måske blevet ændret.",
    "{site} answered with an error ({code}). Try again later.": "{site} svarede med en fejl ({code}). Prøv igen senere.",
    "{site} answered: {error}": "{site} svarede: {error}",
    "{site} asks us to slow down. Try again in a minute.": "{site} beder os sænke farten. Prøv igen om et minut.",
    "{site} can only be opened on its own site.": "{site} kan kun åbnes på deres egen side.",
    "{site} did not accept the code. Ask for a new one.": "{site} godkendte ikke koden. Bed om en ny.",
    "{site} did not accept the sign-in. Try again.": "{site} godkendte ikke login. Prøv igen.",
    "{site} doesn't sign in with a code.": "{site} logger ikke ind med en kode.",
    "{site} has no popular list Spoolmill can show.": "{site} har ingen populær-liste, Spoolmill kan vise.",
    "{site} gave no picture.": "{site} gav intet billede.",
    "{site} gave no download for {name}.": "{site} gav ingen download til {name}.",
    "{site} needs no account.": "{site} kræver ingen konto.",
    "{site} wants a picture check for this download. Download it on the site instead.":
        "{site} vil have et billedtjek for denne download. Hent den på siden i stedet.",
    "{site} wants one more sign-in step that Spoolmill can't do.":
        "{site} vil have et ekstra login-trin, som Spoolmill ikke kan klare.",
    "{site} wants you to sign in again.": "{site} vil have dig til at logge ind igen.",
    "{site} would not send a code. Check the e-mail address.": "{site} ville ikke sende en kode. Tjek e-mailadressen.",
}

add_translations("da", DA)
