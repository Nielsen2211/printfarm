import os

# No network scans while testing.
os.environ.setdefault("PRINTFARM_NO_DISCOVERY", "1")
