"""Print recent DNF events from this boot, without raw URLs or error messages."""

import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

EVENT = re.compile(
    r"timer: (?:config|sack setup|depsolve|transaction|transaction test|verify transaction): \d+ ms"
    r"|repo: (?:downloading from remote|using cache for): [\w.-]+"
    r"|Metadata cache created\.|Running transaction(?: check| test)?|RPM transaction (?:start|over)\."
    r"|(?:Installed|Upgraded?|Erase|Obsoleted?|Downgraded?|Reinstall(?:ed)?): [\w.+:~-]+"
)


def diagnostic(message):
    if EVENT.fullmatch(message):
        return message
    if message.endswith(": All mirrors were tried"):
        return "All mirrors were tried"
    action, _, detail = message.partition(": ")
    if action not in ("Downloading", "Error during transfer"):
        return
    result = action
    if action == "Error during transfer":
        error, _, detail = detail.partition(" for ")
        code = re.match(r"Curl error \(\d+\)|Status code: \d{3}\b", error)
        result = code[0] if code else action
    try:
        url = urlsplit(detail.partition(" ")[0])
    except ValueError:
        return result
    if url.scheme not in ("http", "https", "ftp") or not re.fullmatch(r"[a-z0-9.:-]+", url.hostname or ""):
        return result
    if action == "Downloading":
        phase = "metadata" if "/repodata/" in url.path else "mirror selection"
        return f"Downloading: {url.hostname} {'package' if url.path.endswith('.rpm') else phase}"
    return f"{result} {url.hostname}"


def events(source, boot):
    for line in source:
        try:
            stamp, _, message = line.rstrip().split(" ", 2)
            when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            continue
        if when.timestamp() >= boot and (event := diagnostic(message)):
            yield f"{stamp} {event}"


boot = int(time.time() - time.clock_gettime(time.CLOCK_BOOTTIME))
for name in ("dnf.log", "dnf.librepo.log", "dnf.rpm.log"):
    recent = deque(maxlen=100)
    status = "missing"
    path = Path("/var/log") / name
    rotations = [p for p in path.parent.glob(f"{name}.*") if p.stem == name and p.suffix[1:].isdecimal()]
    for log in [*sorted(rotations, key=lambda p: -int(p.suffix[1:])), path]:
        try:
            with log.open(errors="replace") as source:
                status = "no matching events"
                recent.extend(events(source, boot))
        except FileNotFoundError:
            continue
        except OSError:
            print(name, "read error")
    print(name, "\n".join(recent) or status, sep="\n")
