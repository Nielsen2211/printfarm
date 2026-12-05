"""Danish texts for the camera module (server side). The browser has its own copy in static/lang/da/camera.js."""
from ..i18n import add_translations

DA = {
    # errors from the camera itself
    "The camera needs a login. Put the user name and password in the address (http://user:password@…).":
        "Kameraet kræver login. Skriv brugernavn og kode i adressen (http://bruger:kode@…).",
    "No camera at that address (404).": "Kameraet blev ikke fundet på den adresse (404).",
    "The camera answered with error {code}.": "Kameraet svarede med fejl {code}.",
    "The camera does not answer (timed out).": "Kameraet svarer ikke (tidsgrænse).",
    "Cannot connect to the camera. Check the address and that the camera is on.":
        "Kan ikke forbinde til kameraet. Tjek adressen, og at kameraet er tændt.",
    "Camera error: {error}": "Kamerafejl: {error}",
    "The camera stopped the stream.": "Kameraet stoppede strømmen.",
    "That address is not a camera picture. Use the address of the stream itself or of a still image.":
        "Adressen er ikke et kamerabillede. Brug adressen til selve strømmen eller et stillbillede.",
    "Cannot connect to the printer's camera. Is the printer on and on the network?":
        "Kan ikke forbinde til printerens kamera. Er printeren tændt og på netværket?",
    "The printer refused the camera. Check the Access Code.": "Printeren afviste kameraet. Tjek Access Code.",
    "The printer's camera sends no pictures.": "Printerens kamera sender ingen billeder.",
    "Unexpected data from the printer's camera.": "Uventede data fra printerens kamera.",
    "The connection to the printer's camera was lost.": "Forbindelsen til printerens kamera blev afbrudt.",
    "This camera needs the program ffmpeg. Install it (e.g. sudo apt install ffmpeg) and try again.":
        "Dette kamera kræver programmet ffmpeg. Installer det (fx sudo apt install ffmpeg) og prøv igen.",
    "The camera sends no pictures.": "Kameraet sender ingen billeder.",
    "The camera refused the login. Check the Access Code or password.": "Kameraet afviste login. Tjek Access Code eller kode.",
    "Cannot open the camera stream. ({detail})": "Kan ikke åbne kamerastrømmen. ({detail})",
    "Cannot open the camera stream.": "Kan ikke åbne kamerastrømmen.",
    "The camera stream stopped.": "Kamerastrømmen stoppede.",
    "The camera does not answer.": "Kameraet svarer ikke.",
    "The camera did not send a picture in time.": "Kameraet sendte ikke et billede i tide.",
    "The camera was restarted.": "Kameraet blev genstartet.",
    # why there is no picture
    "The address must start with http://, https://, rtsp:// or rtsps://":
        "Adressen skal starte med http://, https://, rtsp:// eller rtsps://",
    "The printer has no IP address or Access Code.": "Printeren mangler IP-adresse eller Access Code.",
    "This printer sends video, which needs the program ffmpeg on this computer. Install it (e.g. sudo apt install ffmpeg) and try again.":
        "Denne printer sender video, som kræver programmet ffmpeg på computeren. Installer det (fx sudo apt install ffmpeg) og prøv igen.",
    "The printer is not connected yet. Try again in a moment.": "Printeren er ikke forbundet endnu. Prøv igen om lidt.",
    "Turn on <b>LAN Mode Liveview</b> on the printer's screen (Settings → Network) to see the camera here.":
        "Slå <b>LAN Mode Liveview</b> til på printerens skærm (Indstillinger → Netværk), så kan kameraet ses her.",
    "The camera is turned off for this printer.": "Kameraet er slået fra for denne printer.",
    "Type the camera's address in the camera settings.": "Skriv kameraets adresse under kameraindstillinger.",
    "The printer is turned off.": "Printeren er slået fra.",
    "This demo printer has no camera.": "Demo-printeren har intet kamera.",
    "Klipper has no webcam set up. Add one in Mainsail/Fluidd under Settings → Webcams, or type the camera's address here.":
        "Klipper har intet webcam sat op. Tilføj et i Mainsail/Fluidd under Indstillinger → Webcams, eller skriv kameraets adresse her.",
    "This kind of camera is not supported. Type the address of an MJPEG stream or still image here.":
        "Kameraets type understøttes ikke. Skriv adressen til en MJPEG-strøm eller et stillbillede her.",
    "OctoPrint has no webcam turned on. Turn it on in OctoPrint, or type the camera's address here.":
        "OctoPrint har intet webcam slået til. Slå det til i OctoPrint, eller skriv kameraets adresse her.",
    "Could not find the camera: {error}": "Kunne ikke finde kameraet: {error}",
    # API
    "The camera works.": "Kameraet virker.",
    "Rotation must be 0, 90, 180 or 270 degrees": "Drejning skal være 0, 90, 180 eller 270 grader",
}

add_translations("da", DA)
