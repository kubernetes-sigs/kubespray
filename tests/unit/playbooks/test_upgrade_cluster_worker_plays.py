# -*- coding: utf-8 -*-
# Copyright the Kubespray contributors.
# SPDX-License-Identifier: Apache-2.0
"""Run the real worker plays of upgrade_cluster.yml against local fake hosts.

Node-touching roles are replaced by tasks that record play, batch and timing.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
PLAYBOOK = REPO / "playbooks" / "upgrade_cluster.yml"
FIRST = "Validate the worker upgrade settings"
AFTER_LAST = "Point kube-proxy at the right API server endpoint"
WORKERS = ["w%d" % i for i in range(1, 6)]

# Stands in for kubespray_defaults, which is not loaded.
DEFAULTS = {
    **yaml.safe_load(
        (REPO / "roles/kubespray_defaults/defaults/main/upgrade.yml").read_text()
    ),
    # Keeps the window turning over in tenths of a second, not seconds.
    "upgrade_slot_poll_interval": 0.2,
    "system_upgrade": False,
    "system_upgrade_reboot": "on-upgrade",
    "skip_downloads": False,
    "download_run_once": False,
    "download_localhost": False,
    "download_force_cache": False,
}


RECORD = {
    "name": "Record the play and the batch",
    "shell": "echo '{{ inventory_hostname }} {{ ansible_play_batch | length }} "
             "{{ ansible_play_name }}' >> {{ record }}",
}

# Simulated upgrade time, only for tests passing timeline=.
HOLD = {
    "name": "Hold the node for its simulated upgrade time",
    "shell": "echo {{ inventory_hostname }} start $(date +%s.%N) >> {{ timeline }}; "
             "sleep {{ delays[inventory_hostname] | default(0) }}; "
             "echo {{ inventory_hostname }} end $(date +%s.%N) >> {{ timeline }}",
    "when": "timeline is defined",
}


def replace_worker_role(tasks):
    """Swap the node-touching upgrade/worker role for RECORD, keep the rest."""
    out = []
    for task in tasks:
        if task.get("import_role", {}).get("name") == "upgrade/worker":
            out.extend([RECORD, HOLD])
            continue
        for section in ("block", "rescue", "always"):
            if section in task:
                task[section] = replace_worker_role(task[section])
        out.append(task)
    return out


def worker_plays():
    plays = yaml.safe_load(PLAYBOOK.read_text())
    names = [play.get("name") for play in plays]
    selected = plays[names.index(FIRST):names.index(AFTER_LAST)]
    for play in selected:
        roles = [r.get("role") if isinstance(r, dict) else r for r in play.pop("roles", [])]
        play.pop("environment", None)
        if "upgrade/worker" in roles:
            play["tasks"] = [RECORD, HOLD] + (play.get("tasks") or [])
        elif play["name"] != FIRST:
            play["tasks"] = replace_worker_role(play["tasks"])
    return selected


def run(tmp_path, group_vars, extra_args=(), hosts=None):
    (tmp_path / "group_vars" / "all").mkdir(parents=True)
    (tmp_path / "group_vars" / "all" / "vars.yml").write_text(
        yaml.safe_dump({**DEFAULTS, **group_vars})
    )
    (tmp_path / "hosts.ini").write_text(
        "[kube_control_plane]\ncp1\n[kube_node]\n%s\n[calico_rr]\n[all:vars]\n"
        "ansible_connection=local\nansible_python_interpreter=%s\n"
        % ("\n".join((hosts or {}).get(w, w) for w in WORKERS), sys.executable)
    )
    (tmp_path / "pb.yml").write_text(yaml.safe_dump(worker_plays(), sort_keys=False))
    record = tmp_path / "record"
    # The repository's own ansible.cfg, so the plugin wiring is under test too.
    env = dict(os.environ, ANSIBLE_CONFIG=str(REPO / "ansible.cfg"),
               ANSIBLE_FORKS="10", ANSIBLE_NOCOLOR="1")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "ansible.cli.playbook", "-i", str(tmp_path / "hosts.ini"),
             str(tmp_path / "pb.yml"), "-e", "record=%s" % record, *extra_args],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout.decode() if isinstance(exc.stdout, bytes) else exc.stdout
        pytest.fail("the upgrade plays were still running after %ss:\n%s"
                    % (exc.timeout, output or ""))
    rows = [line.split(" ", 2) for line in record.read_text().splitlines()] if record.exists() else []
    return proc, {host: (int(batch), play) for host, batch, play in rows}


@pytest.mark.parametrize("source", ["group_vars", "extra_vars"])
def test_graceful_rolling_runs_all_workers_in_one_batch(tmp_path, source):
    if source == "group_vars":
        proc, seen = run(tmp_path, {"upgrade_strategy": "graceful_rolling"})
    else:
        proc, seen = run(tmp_path, {}, ["-e", "upgrade_strategy=graceful_rolling"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(seen) == WORKERS
    batches = {host: batch for host, (batch, _) in seen.items()}
    assert set(batches.values()) == {len(WORKERS)}, (
        "graceful_rolling from %s must put every worker into one host_pinned "
        "batch, got batch sizes %s" % (source, batches)
    )


def test_linear_keeps_serial_batches(tmp_path):
    proc, seen = run(tmp_path, {})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(seen) == WORKERS
    # serial: 20% of five workers is one host per batch.
    assert {batch for batch, _ in seen.values()} == {1}


@pytest.mark.parametrize("setting", ["download_run_once", "download_localhost", "download_force_cache"])
def test_graceful_rolling_rejects_a_shared_download_cache(tmp_path, setting):
    # Each of these would make run_once tasks write one cache from every node.
    proc, seen = run(tmp_path, {
        "upgrade_strategy": "graceful_rolling",
        "system_upgrade": True,
        setting: True,
    })
    assert proc.returncode != 0, "%s=true was accepted under graceful_rolling" % setting
    assert "Check that the download role stays node-local" in proc.stdout
    assert seen == {}


def test_an_unreachable_node_does_not_hold_its_slot_until_the_lease_expires(tmp_path):
    # w1 gets a slot, then becomes unreachable; rescue/always never run.
    # A fake ssh exiting 255 makes it unreachable even without an ssh client.
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\necho 'ssh: connect to host w1 port 22: Connection refused' >&2\nexit 255\n")
    ssh.chmod(0o755)
    proc, seen = run(
        tmp_path,
        {"upgrade_strategy": "graceful_rolling", "upgrade_node_concurrency": 1},
        hosts={"w1": "w1 ansible_connection=ssh ansible_ssh_executable=%s" % ssh},
    )
    assert "UNREACHABLE" in proc.stdout
    assert proc.returncode != 0
    assert "w1" not in seen
    # Nodes not yet started must abort, like any_errors_fatal.
    for host in set(WORKERS) - {"w1"} - set(seen):
        assert "Aborting upgrade of %s: node w1" % host in proc.stdout


def timeline(tmp_path, group_vars, delays, extra_args=()):
    """Run the plays with per-node upgrade times, return {host: (start, end)}."""
    path = tmp_path / "timeline"
    proc, _ = run(tmp_path, group_vars, ["-e", "timeline=%s" % path,
                                         "-e", json.dumps({"delays": delays}), *extra_args])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    spans = {}
    for host, event, stamp in (line.split() for line in path.read_text().splitlines()):
        spans.setdefault(host, {})[event] = float(stamp)
    return {host: (s["start"], s["end"]) for host, s in spans.items()}


def peak_overlap(spans):
    events = sorted([(s, 1) for s, _ in spans.values()] + [(e, -1) for _, e in spans.values()])
    running = peak = 0
    for _, step in events:
        running += step
        peak = max(peak, running)
    return peak


# Scenario from kubernetes-sigs/kubespray#12929: window 2, w2 is slow.
SLOW = {"w1": 1, "w2": 6, "w3": 1, "w4": 1, "w5": 1}


def test_a_slow_node_does_not_hold_back_its_peers(tmp_path):
    spans = timeline(tmp_path, {"upgrade_strategy": "graceful_rolling",
                                "upgrade_node_concurrency": 2}, SLOW)
    assert sorted(spans) == WORKERS
    assert peak_overlap(spans) <= 2, spans
    for host in ("w3", "w4", "w5"):
        assert spans[host][0] < spans["w2"][1], (host, spans)


def test_linear_waits_for_the_slowest_node_of_a_batch(tmp_path):
    # Baseline: linear waits for the slow node.
    spans = timeline(tmp_path, {}, SLOW, ["-e", "serial=2"])
    assert spans["w3"][0] > spans["w2"][1], spans


def test_a_group_ceiling_narrows_the_window(tmp_path):
    spans = timeline(tmp_path, {"upgrade_strategy": "graceful_rolling",
                                "upgrade_node_concurrency": 3,
                                "upgrade_per_group_concurrency": {"kube_node": 1}},
                     {w: 1 for w in WORKERS})
    assert sorted(spans) == WORKERS
    assert peak_overlap(spans) == 1, spans
