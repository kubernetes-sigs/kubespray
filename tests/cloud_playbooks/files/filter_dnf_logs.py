"""Extract DNF timings and mirror hosts without publishing raw CI guest logs."""

import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


# Only pass known events through. Free-form messages can include credentials.
EVENT = re.compile(
    r"timer: (?:config|sack setup|depsolve|transaction|transaction test|verify transaction): \d+ ms"
    r"|repo: (?:downloading from remote|using cache for): [\w.-]+"
    r"|Metadata cache created\."
    r"|Running transaction(?: check| test)?"
    r"|RPM transaction (?:start|over)\."
    r"|(?:Installed|Upgraded|Removed|Erased): [\w.+:~-]+"
)


def diagnostic(message):
    if EVENT.fullmatch(message):
        return message
    if message.startswith("Downloading: "):
        try:
            url = urlsplit(message.removeprefix("Downloading: "))
            host = url.hostname
        except ValueError:
            return
        if not host or not re.fullmatch(r"[a-z0-9.:-]+", host):
            return
        name = Path(url.path).name
        if not re.fullmatch(r"[\w.+:~-]+\.rpm", name):
            name = "metadata" if "/repodata/" in url.path else "mirror selection"
        return f"Downloading: {host} {name}"
    if message.startswith("Error during transfer: "):
        code = re.search(r"(?:Curl error \(\d+\)|Status code: \d{3})", message)
        return code[0] if code else "Transfer error"


def collect(destination):
    # The container disk can include logs from when the image was built.
    boot = int(time.time() - time.clock_gettime(time.CLOCK_BOOTTIME))
    for name in ("dnf.log", "dnf.librepo.log", "dnf.rpm.log"):
        path = Path("/var/log") / name
        if not path.is_file():
            continue
        with path.open(errors="replace") as source, (destination / name).open("w") as out:
            for line in source:
                try:
                    stamp, _, message = line.rstrip().split(" ", 2)
                    when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")
                except ValueError:
                    continue
                if when.timestamp() >= boot:
                    event = diagnostic(message)
                    if event:
                        print(stamp, event, file=out)


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
