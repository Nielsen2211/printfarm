"""Danish texts for the off-site backup (English is the source)."""
from ..i18n import add_translations

DA = {
    "A copy is already on its way. Wait a moment.": "Der er allerede en kopi på vej. Vent et øjeblik.",
    "Choose where the copy should go.": "Vælg, hvor kopien skal hen.",
    "Network folders need the smbprotocol package. Update Spoolmill, or run 'pip install smbprotocol' in its folder.":
        "Netværksmapper kræver pakken smbprotocol. Opdater Spoolmill, eller kør 'pip install smbprotocol' i dens mappe.",
    "Spoolmill cannot reach {place}. Check the address and the internet connection.":
        "Spoolmill kan ikke nå {place}. Tjek adressen og internetforbindelsen.",
    "The backup is larger than 5 GB, which is too big for one upload. Turn off 'Include print files' in the backup settings.":
        "Backuppen fylder mere end 5 GB, og det er for meget til én upload. Slå 'Medtag printfiler' fra i backup-indstillingerne.",
    "The bucket {bucket} does not exist. Check the name, or make it first.":
        "Bucket'en {bucket} findes ikke. Tjek navnet, eller opret den først.",
    "The connection to {place} failed: {error}": "Forbindelsen til {place} fejlede: {error}",
    "The copy away from this computer failed: {error}": "Kopien væk fra maskinen fejlede: {error}",
    "The folder was not found on {place}. Check the address.": "Mappen blev ikke fundet på {place}. Tjek adressen.",
    "The folder {folder} does not exist on the server. Plug in the USB stick or connect the network folder, or check the path.":
        "Mappen {folder} findes ikke på serveren. Sæt USB-nøglen i eller forbind netværksmappen, eller tjek stien.",
    "The network folder {folder} answered: {error}": "Netværksmappen {folder} svarede: {error}",
    "The storage answered with an error: {error}": "Lageret svarede med en fejl: {error}",
    "The storage answered with something that is not S3. Check the address.":
        "Lageret svarede med noget, der ikke er S3. Tjek adressen.",
    "The storage did not accept the keys ({code}). Check the access key, the secret key, and that the key may write to the bucket.":
        "Lageret tog ikke imod nøglerne ({code}). Tjek adgangsnøglen, den hemmelige nøgle, og at nøglen må skrive i bucket'en.",
    "The storage wants another region. Type it under More (for example eu-central-1).":
        "Lageret vil have en anden region. Skriv den under Flere (fx eu-central-1).",
    "The test file was written but could not be found again.": "Testfilen blev skrevet, men kunne ikke findes igen.",
    "There is no backup yet. Press Back up now first.": "Der er ingen backup endnu. Tryk på Tag backup nu først.",
    "Type the WebDAV address of the folder, for example https://cloud.example.com/remote.php/dav/files/you/Spoolmill.":
        "Skriv mappens WebDAV-adresse, fx https://cloud.example.com/remote.php/dav/files/dig/Spoolmill.",
    "Type the access key and the secret key.": "Skriv adgangsnøglen og den hemmelige nøgle.",
    "Type the address of the storage (endpoint), for example https://s3.eu-central-003.backblazeb2.com.":
        "Skriv lagerets adresse (endpoint), fx https://s3.eu-central-003.backblazeb2.com.",
    "Type the folder.": "Skriv mappen.",
    "Type the name of the bucket.": "Skriv navnet på bucket'en.",
    "Write the address of the shared folder like \\\\nas\\backup (the computer, then the shared folder).":
        "Skriv adressen på den delte mappe som \\\\nas\\backup (computeren og så den delte mappe).",
    "{place} answered with an error: {error}": "{place} svarede med en fejl: {error}",
    "{place} answered with something that is not WebDAV. Check the address.":
        "{place} svarede med noget, der ikke er WebDAV. Tjek adressen.",
    "{place} did not accept the user name and password.": "{place} tog ikke imod brugernavn og adgangskode.",
    "{place} did not answer in time.": "{place} svarede ikke i tide.",
    "{place} does not let this user write in the folder.": "{place} lader ikke denne bruger skrive i mappen.",
    "{place} is full.": "{place} er fuld.",
    "{place} has no shared folder called {share}.": "{place} har ingen delt mappe, der hedder {share}.",
}

add_translations("da", DA)
