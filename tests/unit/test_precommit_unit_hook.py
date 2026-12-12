# -*- coding: utf-8 -*-
# Copyright the Kubespray contributors.
# SPDX-License-Identifier: Apache-2.0
"""The pre-commit hook must run the unit tests the way Kubespray ships."""
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def hook():
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    return next(h for repo in config["repos"] for h in repo["hooks"]
                if h["id"] == "plugin-unit-tests")


def test_hook_pins_the_supported_ansible_core_range():
    play = yaml.safe_load((REPO / "playbooks" / "ansible_version.yml").read_text())[0]
    supported = ">=%(minimal_ansible_version)s,<%(maximal_ansible_version)s" % play["vars"]
    pins = [d for d in hook()["additional_dependencies"] if d.startswith("ansible-core")]
    assert pins == ["ansible-core" + supported]


def test_hook_runs_when_a_file_the_tests_read_changes():
    files = re.compile(hook()["files"])
    for path in (
        "plugins/action/acquire_upgrade_slot.py",
        "plugins/callback/upgrade_slots.py",
        "playbooks/upgrade_cluster.yml",
        "playbooks/ansible_version.yml",
        "roles/kubespray_defaults/defaults/main/upgrade.yml",
        "ansible.cfg",
        "tests/unit/playbooks/test_upgrade_cluster_worker_plays.py",
    ):
        assert files.search(path), path
