import os

# No network scans while testing.
os.environ.setdefault("PRINTFARM_NO_DISCOVERY", "1")
os.environ.setdefault("PRINTFARM_NO_SYSTEM_LOOP", "1")
os.environ.setdefault("PRINTFARM_NO_PICTURE_DOWNLOADS", "1")
os.environ.setdefault("PRINTFARM_NO_MDNS", "1")
os.environ.setdefault("PRINTFARM_NO_OSUPDATE_LOOP", "1")
os.environ.setdefault("PRINTFARM_NO_FIRMWARE_DOWNLOADS", "1")
