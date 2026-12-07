import os

# No network scans while testing.
os.environ.setdefault("SPOOLMILL_NO_DISCOVERY", "1")
os.environ.setdefault("SPOOLMILL_NO_SYSTEM_LOOP", "1")
os.environ.setdefault("SPOOLMILL_NO_PICTURE_DOWNLOADS", "1")
os.environ.setdefault("SPOOLMILL_NO_MDNS", "1")
os.environ.setdefault("SPOOLMILL_NO_OSUPDATE_LOOP", "1")
os.environ.setdefault("SPOOLMILL_NO_FIRMWARE_DOWNLOADS", "1")
