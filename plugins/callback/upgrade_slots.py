# -*- coding: utf-8 -*-
# Copyright the Kubespray contributors.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

DOCUMENTATION = """
name: upgrade_slots
type: notification
short_description: Free the upgrade slot of a node that became unreachable
description:
  - C(rescue:) and C(always:) do not run for an unreachable host. This
    callback records such a node as failed and releases its slot.
  - As a collection, enable it with
    C(callbacks_enabled = kubernetes_sigs.kubespray.upgrade_slots).
"""

import importlib.util
from pathlib import Path

from ansible.plugins.callback import CallbackBase


def _load_release():
    # plugins/action is not importable; load the sibling by path.
    path = Path(__file__).resolve().parents[1] / "action" / "release_upgrade_slot.py"
    spec = importlib.util.spec_from_file_location("kubespray_release_upgrade_slot", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "upgrade_slots"
    CALLBACK_NEEDS_ENABLED = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._release = _load_release()

    def v2_runner_on_unreachable(self, result):
        if result.task.ignore_unreachable:
            return
        # Only the default run_id is known here; a custom run_id falls back
        # to lease_ttl.
        lease_dir = self._release.lease_directory()
        hostname = result.host.get_name()
        if not (lease_dir / self._release.lease_filename(hostname)).exists():
            return
        self._release.release_slot(lease_dir, hostname, {
            "task": result.task.get_name(),
            "reason": self._release.summarise(
                "unreachable: %s" % result.result.get("msg", "")
            ),
        })
