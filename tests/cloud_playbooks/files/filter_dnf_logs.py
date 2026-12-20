"""Extract DNF timings and mirror hosts without publishing raw CI guest logs."""

import re
import sys
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


# Only publish known events. Free-form messages and URL paths can contain secrets.
EVENT = re.compile(
    r"timer: (?:config|sack setup|depsolve|transaction|transaction test|verify transaction): \d+ ms"
    r"|repo: (?:downloading from remote|using cache for): [\w.-]+"
    r"|Metadata cache created\."
    r"|Running transaction(?: check| test)?"
    r"|RPM transaction (?:start|over)\."
    r"|(?:Installed|Upgrade|Upgraded|Erase|Erased|Removed): [\w.+:~-]+"
)


def mirror_url(value):
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError:
        return
    if url.scheme in ("http", "https", "ftp") and host and re.fullmatch(r"[a-z0-9.:-]+", host):
        return url


def diagnostic(message):
    if EVENT.fullmatch(message):
        return message
    action, _, detail = message.partition(": ")
    if action == "Downloading":
        url = mirror_url(detail)
        if not url:
            return
        phase = "metadata" if "/repodata/" in url.path else "mirror selection"
        if url.path.endswith(".rpm"):
            phase = "package"
        return f"Downloading: {url.hostname} {phase}"
    if action == "Error during transfer":
        error, _, target = detail.partition(" for ")
        code = re.match(r"Curl error \(\d+\)|Status code: \d{3}\b", error)
        if not code:
            return "Transfer error"
        url = mirror_url(target.partition(" ")[0])
        return f"{code[0]} {url.hostname}" if url else code[0]


def events(source, boot):
    for line in source:
        try:
            stamp, _, message = line.rstrip().split(" ", 2)
            when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            continue
        if when.timestamp() < boot:
            continue
        event = diagnostic(message)
        if event:
            yield f"{stamp} {event}\n"


def log_files(name):
    # DNF numbers rotations from newest to oldest.
    path = Path("/var/log") / name
    rotations = (p for p in path.parent.glob(f"{name}.*") if p.stem == name and p.suffix[1:].isdecimal())
    yield from sorted(rotations, key=lambda p: int(p.suffix[1:]), reverse=True)
    yield path


if __name__ == "__main__":
    # Exclude logs left over from building the VM image.
    boot = int(time.time() - time.clock_gettime(time.CLOCK_BOOTTIME))
    destination = Path(sys.argv[1])
    for name in sys.argv[2:]:
        for log in log_files(name):
            with suppress(FileNotFoundError), log.open(errors="replace") as source:
                with (destination / name).open("a") as out:
                    out.writelines(events(source, boot))
