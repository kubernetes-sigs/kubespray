# -*- coding: utf-8 -*-
# Copyright the Kubespray contributors.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

DOCUMENTATION = """
name: acquire_upgrade_slot
short_description: Acquire a concurrency slot before upgrading a node
description:
  - Blocks until a concurrency slot is free, then claims it with a lease file
    on the Ansible controller. With M(release_upgrade_slot) this forms a
    sliding window.
  - Use only under the C(free) or C(host_pinned) strategy; under C(linear) the
    play deadlocks.
  - Pair it with M(release_upgrade_slot) in the C(always:) section of the
    surrounding block.
notes:
  - Runs on the controller only and never connects to the managed node.
  - A waiting host occupies a worker, so C(concurrency) is clamped to
    C(forks - 1).
  - The failure marker is only checked while waiting; a host that holds a slot
    finishes its upgrade.
options:
  concurrency:
    description:
      - Maximum number of hosts allowed to hold a slot simultaneously.
      - Integer or percentage string (C("20%")) of C(total_hosts), rounded
        down with a minimum of 1, as C(serial) does.
      - Clamped to C(forks - 1). Defaults to C(forks - 1) when omitted.
    type: raw
  per_group:
    description:
      - Per-group ceilings, group name to integer or percentage. A host starts
        only when every limit that applies to it has room. C(default) covers
        hosts in none of the listed groups.
      - A percentage counts the group's own hosts in this play.
    type: dict
    default: {}
  total_hosts:
    description:
      - Denominator for a percentage C(concurrency). Pass
        C({{ ansible_play_hosts_all | length }}); C(ansible_play_hosts) drops
        failed hosts and would narrow the window.
    type: int
  run_id:
    description:
      - Scopes the lease directory. Letters, digits, dot, dash and underscore
        only. Defaults to Ansible's per-run controller temp directory.
    type: str
  poll_interval:
    description:
      - Seconds between slot-availability checks while waiting.
    type: float
    default: 5.0
  lease_ttl:
    description:
      - Age in seconds after which a lease counts as abandoned. Must exceed a
        single node's upgrade time.
    type: int
    default: 3600
  timeout:
    description:
      - Maximum seconds to wait for a slot; C(0) waits indefinitely.
    type: int
    default: 0
  abort_on_failure:
    description:
      - Fail instead of waiting once another host has failed. Stands in for
        C(any_errors_fatal), which C(host_pinned) ignores.
    type: bool
    default: true
"""

EXAMPLES = """
- name: Acquire upgrade slot
  acquire_upgrade_slot:
    concurrency: "{{ upgrade_node_concurrency }}"
    per_group: "{{ upgrade_per_group_concurrency }}"
    total_hosts: "{{ ansible_play_hosts_all | length }}"
"""

RETURN = """
slot_acquired:
  description: Always C(true) - the task only returns once the slot is granted.
  type: bool
  returned: success
active_slots:
  description: Number of held leases at the moment this slot was granted.
  type: int
  returned: success
concurrency:
  description: The effective window size after percentage resolution and clamping.
  type: int
  returned: success
waited_seconds:
  description: How long this host waited for a slot.
  type: float
  returned: success
"""

import contextlib
import fcntl
import json
import os
import re
import time
from pathlib import Path

from ansible.errors import AnsibleActionFail
from ansible.module_utils.parsing.convert_bool import boolean as convert_bool
from ansible.plugins.action import ActionBase
from ansible.utils.display import Display

display = Display()

DEFAULT_BUCKET = "__default__"

FAILURE_MARKER = "UPGRADE_FAILED"

SAFE_RUN_ID = re.compile(r"[A-Za-z0-9._-]+")

VALID_ARGS = frozenset((
    "concurrency",
    "per_group",
    "total_hosts",
    "run_id",
    "poll_interval",
    "lease_ttl",
    "timeout",
    "abort_on_failure",
))


class ActionModule(ActionBase):
    """Block until an upgrade concurrency slot is available, then claim it."""

    TRANSFERS_FILES = False
    _requires_connection = False
    _supports_check_mode = True
    _supports_async = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        del tmp
        task_vars = task_vars or {}

        args = self._task.args
        unknown = set(args) - VALID_ARGS
        if unknown:
            raise AnsibleActionFail(
                "Unsupported parameters for acquire_upgrade_slot: %s. "
                "Supported: %s" % (", ".join(sorted(unknown)), ", ".join(sorted(VALID_ARGS)))
            )

        hostname = task_vars.get("inventory_hostname", "unknown")
        group_names = set(task_vars.get("group_names") or [])

        total_hosts = to_int(args.get("total_hosts"), "total_hosts", minimum=1)
        poll_interval = to_float(
            args.get("poll_interval"), "poll_interval", minimum=0.1, default=5.0,
        )
        lease_ttl = to_int(args.get("lease_ttl"), "lease_ttl", minimum=1, default=3600)
        timeout = to_int(args.get("timeout"), "timeout", minimum=0, default=0)
        abort_on_failure = to_bool(
            args.get("abort_on_failure"), "abort_on_failure", default=True,
        )

        per_group_arg = args.get("per_group") or {}
        if not isinstance(per_group_arg, dict):
            raise AnsibleActionFail(
                "acquire_upgrade_slot: 'per_group' must be a mapping of group name "
                "to a limit, got %r" % (per_group_arg,)
            )

        forks = current_forks()
        if forks < 2:
            raise AnsibleActionFail(
                "acquire_upgrade_slot needs at least 2 forks: a host waiting for a "
                "slot occupies a worker, so with forks=1 no host could ever make "
                "progress. Raise forks (ansible.cfg [defaults] forks, ANSIBLE_FORKS "
                "or -f) to at least 2."
            )
        # A waiting host holds a worker.
        ceiling = forks - 1

        lease_dir = lease_directory(args.get("run_id"))
        # warn_once() below needs the directory.
        if not self._task.check_mode:
            mkdir_private(lease_dir)

        def warn(key, message):
            warn_once(lease_dir, key, message)

        concurrency = resolve_concurrency(
            args.get("concurrency"), total_hosts, ceiling, "concurrency",
            default=ceiling, warn=warn,
            hint="total_hosts was not supplied. Pass "
                 "total_hosts: \"{{ ansible_play_hosts_all | length }}\".",
        )
        per_group = {
            name: resolve_concurrency(
                value,
                group_denominator(name, per_group_arg, task_vars),
                ceiling,
                "per_group[%s]" % name,
                warn=warn,
                hint="the group holds no hosts in this play, so there is nothing "
                     "to take a percentage of.",
            )
            for name, value in per_group_arg.items()
        }

        if self._task.check_mode:
            result.update({
                "changed": False,
                "slot_acquired": True,
                "active_slots": 0,
                "concurrency": concurrency,
                "waited_seconds": 0.0,
                "msg": "check mode: a slot would be acquired",
            })
            return result

        lock_path = lease_dir / ".lock"
        lease_path = lease_dir / lease_filename(hostname)

        display.vv(
            "acquire_upgrade_slot: %s waiting for a slot "
            "(window=%d, per_group=%s, leases=%s)"
            % (hostname, concurrency, per_group or "{}", lease_dir)
        )

        started = time.monotonic()
        attempt = 0
        active = 0
        # Queue position, compared across workers.
        ticket_path = lease_path.with_suffix(".wait")
        since = time.time()
        stale_after = 3 * poll_interval + 10
        # Re-parented after ansible-playbook dies: stop waiting.
        controller = os.getppid()
        with open(lock_path, "a") as lock_fh, remove_on_exit(ticket_path):
            while True:
                attempt += 1
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                try:
                    if abort_on_failure:
                        failure = read_failure_marker(lease_dir)
                        if failure:
                            raise AnsibleActionFail(
                                "Aborting upgrade of %s: node %s already failed%s. "
                                "No further nodes will be drained; see that node's "
                                "error above. Set upgrade_abort_on_failure=false to "
                                "keep going after a node failure."
                                % (hostname, failure.get("host", "?"),
                                   describe_failure(failure))
                            )

                    entries = reap_abandoned(
                        read_lease_entries(lease_dir), lease_ttl, lease_path,
                    )
                    active = len(entries)
                    holds_own_lease = any(path == lease_path for path, _ in entries)

                    # Our own lease means a retry or a killed run: reuse it.
                    if holds_own_lease:
                        display.warning(
                            "acquire_upgrade_slot: %s already held a lease - left "
                            "behind by a killed run sharing this run_id, or the task "
                            "was retried. Reusing that slot instead of waiting for "
                            "it to expire." % hostname
                        )

                    counts = count_per_group([data for _, data in entries], per_group)
                    write_json_atomic(ticket_path, {
                        "since": since, "seen": time.time(), "groups": sorted(group_names),
                    })
                    # Earlier waiters that could start go first.
                    ahead = waiters_ahead(
                        lease_dir, ticket_path, since, counts, per_group, stale_after,
                    )
                    if holds_own_lease or (active + ahead < concurrency and group_limits_ok(
                        group_names, counts, per_group,
                    )):
                        write_lease(lease_path, group_names)
                        waited = time.monotonic() - started
                        held = active if holds_own_lease else active + 1
                        display.vv(
                            "acquire_upgrade_slot: %s acquired a slot after %.1fs "
                            "(%d/%d in flight)"
                            % (hostname, waited, held, concurrency)
                        )
                        result.update({
                            "changed": False,
                            "slot_acquired": True,
                            "active_slots": held,
                            "concurrency": concurrency,
                            "waited_seconds": round(waited, 1),
                        })
                        return result
                finally:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

                if os.getppid() != controller:
                    raise AnsibleActionFail(
                        "acquire_upgrade_slot: %s stopped waiting, the Ansible "
                        "controller process exited." % hostname
                    )

                waited = time.monotonic() - started
                delay = poll_interval
                if timeout:
                    remaining = timeout - waited
                    if remaining <= 0:
                        raise AnsibleActionFail(
                            "acquire_upgrade_slot: %s waited %.0fs for a free slot "
                            "(limit %ds, %d/%d in flight). Either a node upgrade is "
                            "stuck or upgrade_slot_timeout is too low."
                            % (hostname, waited, timeout, active, concurrency)
                        )
                    delay = min(poll_interval, remaining)

                display.vvv(
                    "acquire_upgrade_slot: %s still waiting (attempt %d, %d/%d in flight)"
                    % (hostname, attempt, active, concurrency)
                )
                time.sleep(delay)


# Duplicated in release_upgrade_slot.py (plugins/action is not importable):
# to_bool, write_json_atomic, safe_run_id, lease_filename, lease_directory,
# ansible_home_tmp, ansible_local_tmp. The unit tests keep them in step.

def to_bool(value, label, default=None):
    """Coerce an Ansible-style boolean, rejecting anything ambiguous."""
    if value is None:
        return default
    try:
        return convert_bool(value)
    except TypeError as exc:
        raise AnsibleActionFail(
            "acquire_upgrade_slot: '%s' must be a boolean, got %r" % (label, value)
        ) from exc


def to_int(value, label, minimum=None, default=None):
    """Coerce an integer argument, reporting bad input as a task failure."""
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise AnsibleActionFail(
            "acquire_upgrade_slot: '%s' must be an integer, got %r" % (label, value)
        ) from exc
    if minimum is not None and number < minimum:
        raise AnsibleActionFail(
            "acquire_upgrade_slot: '%s' must be at least %d, got %r"
            % (label, minimum, value)
        )
    return number


def to_float(value, label, minimum=None, default=None):
    """Coerce a float argument, reporting bad input as a task failure."""
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AnsibleActionFail(
            "acquire_upgrade_slot: '%s' must be a number, got %r" % (label, value)
        ) from exc
    if minimum is not None and number < minimum:
        raise AnsibleActionFail(
            "acquire_upgrade_slot: '%s' must be at least %s, got %r"
            % (label, minimum, value)
        )
    return number


def current_forks():
    """Return the fork count in effect (CLIARGS, which also covers -f)."""
    try:
        from ansible import context

        forks = context.CLIARGS.get("forks")
        if forks:
            return int(forks)
    except Exception:  # noqa: BLE001 - CLIARGS is absent outside a CLI run
        pass

    try:
        from ansible import constants as C

        return int(C.DEFAULT_FORKS)
    except Exception:  # noqa: BLE001
        return 5


def resolve_concurrency(raw, denominator, ceiling, label, default=None,
                        warn=None, hint=None):
    """Resolve an integer or ``"N%"`` of *denominator* into ``[1, ceiling]``."""
    if raw is None or raw == "":
        if default is None:
            raise AnsibleActionFail("acquire_upgrade_slot: '%s' is required" % label)
        return default

    if isinstance(raw, str) and raw.strip().endswith("%"):
        if not denominator:
            raise AnsibleActionFail(
                "acquire_upgrade_slot: '%s' is the percentage %r but %s"
                % (label, raw,
                   hint or "there is no host count to resolve it against.")
            )
        try:
            fraction = float(raw.strip()[:-1]) / 100.0
        except ValueError as exc:
            raise AnsibleActionFail(
                "acquire_upgrade_slot: '%s' is not a valid percentage: %r" % (label, raw)
            ) from exc
        if fraction < 0:
            raise AnsibleActionFail(
                "acquire_upgrade_slot: '%s' must not be negative, got %r" % (label, raw)
            )
        # Same rounding as ansible-core's pct_to_int() for serial:.
        value = max(1, int(fraction * int(denominator)))
    else:
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise AnsibleActionFail(
                "acquire_upgrade_slot: '%s' must be an integer or a percentage "
                "string, got %r" % (label, raw)
            ) from exc
        if value < 1:
            raise AnsibleActionFail(
                "acquire_upgrade_slot: '%s' must be at least 1, got %r" % (label, raw)
            )

    if value > ceiling:
        message = (
            "acquire_upgrade_slot: %s resolved to %d but is capped at %d "
            "(forks - 1). A host waiting for a slot occupies a worker, so a "
            "window that large would stall the play. Raise forks to widen it."
            % (label, value, ceiling)
        )
        if warn:
            warn("clamp-%s" % label, message)
        else:
            display.warning(message)
        value = ceiling
    return value


def group_denominator(name, per_group, task_vars):
    """Count the play's hosts that a per-group percentage refers to."""
    play_hosts = set(task_vars.get("ansible_play_hosts_all") or [])
    groups = task_vars.get("groups") or {}

    def members(group_name):
        hosts = set(groups.get(group_name) or [])
        return hosts & play_hosts if play_hosts else hosts

    if name != "default":
        return len(members(name))

    listed = set()
    for other in per_group:
        if other != "default":
            listed |= members(other)
    return len(play_hosts - listed)


def warn_once(lease_dir, key, message):
    """Emit *message* once per run instead of once per host (O_EXCL marker)."""
    marker = lease_dir / (".warned-%s" % re.sub(r"[^A-Za-z0-9_.-]", "-", key))
    try:
        os.close(os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        return
    except OSError:
        pass
    display.warning(message)


def lease_directory(run_id=None):
    """Return this run's lease directory, by default in Ansible's per-run tmp."""
    if run_id:
        return ansible_home_tmp() / ("kubespray-upgrade-%s" % safe_run_id(run_id))

    local_tmp = ansible_local_tmp()
    if local_tmp:
        return local_tmp / "kubespray-upgrade"

    # Fallback if ansible-core stops exposing its local temp directory.
    return ansible_home_tmp() / ("kubespray-upgrade-%s" % os.getpgid(0))


def safe_run_id(run_id):
    """Reject a run_id that would not stay inside ``~/.ansible/tmp``."""
    text = str(run_id)
    if text in (".", "..") or not SAFE_RUN_ID.fullmatch(text):
        raise AnsibleActionFail(
            "acquire_upgrade_slot: 'run_id' becomes a directory name and may only "
            "contain letters, digits, '.', '-' and '_', got %r" % (run_id,)
        )
    return text


def lease_filename(hostname):
    """Return the lease file name for *hostname*, rejecting path separators."""
    text = str(hostname)
    if "/" in text or "\0" in text or text in (".", ".."):
        raise AnsibleActionFail(
            "acquire_upgrade_slot: inventory_hostname %r cannot be used as a lease "
            "file name. Rename the host in the inventory." % (hostname,)
        )
    return "%s.lease" % text


def ansible_home_tmp():
    """Return ``~/.ansible/tmp``, the parent of Ansible's per-run temp dirs."""
    return Path(os.path.expanduser("~/.ansible/tmp"))


def ansible_local_tmp():
    """Return Ansible's per-run controller temp directory, if it exists."""
    try:
        from ansible import constants as C

        path = Path(str(C.DEFAULT_LOCAL_TMP))
        return path if path.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def mkdir_private(path):
    """Create *path* and missing parents at mode 0700."""
    if path.is_dir():
        return
    mkdir_private(path.parent)
    path.mkdir(mode=0o700, exist_ok=True)


def write_json_atomic(path, data):
    """Write *data* as JSON atomically via a temp file and rename."""
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(data))
    os.rename(tmp_path, path)


def write_lease(lease_path, group_names):
    """Write a lease file."""
    write_json_atomic(lease_path, {
        "acquired_at": time.time(),
        "groups": sorted(group_names),
    })


def read_lease_entries(lease_dir):
    """Return ``(path, data)`` for every lease currently held."""
    entries = []
    for path in sorted(lease_dir.glob("*.lease")):
        try:
            entries.append((path, json.loads(path.read_text())))
        except (OSError, ValueError):
            continue
    return entries


def reap_abandoned(entries, ttl, keep_path):
    """Drop leases older than *ttl*, except the caller's own *keep_path*."""
    cutoff = time.time() - ttl
    alive = []
    for path, data in entries:
        if path != keep_path and data.get("acquired_at", 0) < cutoff:
            path.unlink(missing_ok=True)
            display.warning(
                "acquire_upgrade_slot: reclaimed the slot held by %s, its lease "
                "was older than upgrade_slot_lease_ttl (%ds). If that node is "
                "still upgrading, raise the TTL." % (path.stem, ttl)
            )
            continue
        alive.append((path, data))
    return alive


@contextlib.contextmanager
def remove_on_exit(path):
    """Delete *path* however the wait ends - granted, aborted or timed out."""
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def waiters_ahead(lease_dir, mine, since, counts, per_group, stale_after):
    """Count earlier waiters that could start now; drop stale tickets."""
    now = time.time()
    ahead = 0
    for path in lease_dir.glob("*.wait"):
        if path == mine:
            continue
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if data.get("seen", 0) < now - stale_after:
            path.unlink(missing_ok=True)
            continue
        if (data.get("since", 0), path.name) < (since, mine.name) and group_limits_ok(
            set(data.get("groups") or []), counts, per_group,
        ):
            ahead += 1
    return ahead


def read_failure_marker(lease_dir):
    """Return the recorded first failure, or ``None`` while the run is healthy."""
    try:
        return json.loads((lease_dir / FAILURE_MARKER).read_text())
    except (OSError, ValueError):
        return None


def describe_failure(failure):
    """Render a marker's ``task`` and ``reason`` as a clause for the abort message."""
    task = failure.get("task")
    reason = failure.get("reason")
    if task and reason:
        return " in task '%s': %s" % (task, reason)
    if task:
        return " in task '%s'" % task
    if reason:
        return ": %s" % reason
    return ""


def count_per_group(leases, per_group):
    """Count held leases per tracked group."""
    explicit = set(per_group) - {"default"}
    counts = {}
    for lease in leases:
        groups = set(lease.get("groups") or [])
        matched = False
        for name in explicit & groups:
            counts[name] = counts.get(name, 0) + 1
            matched = True
        if "default" in per_group and not matched:
            counts[DEFAULT_BUCKET] = counts.get(DEFAULT_BUCKET, 0) + 1
    return counts


def group_limits_ok(group_names, counts, per_group):
    """Return True when every group ceiling applying to this host has room."""
    if not per_group:
        return True

    explicit = set(per_group) - {"default"}
    for name in explicit & group_names:
        if counts.get(name, 0) >= per_group[name]:
            display.vvv(
                "acquire_upgrade_slot: deferred, group '%s' is at its limit of %d"
                % (name, per_group[name])
            )
            return False

    if "default" in per_group and not (group_names & explicit):
        if counts.get(DEFAULT_BUCKET, 0) >= per_group["default"]:
            display.vvv(
                "acquire_upgrade_slot: deferred, the default group limit of %d is reached"
                % per_group["default"]
            )
            return False

    return True
