"""Read this machine's grouping settings from the plugin's config directory.

Machine grouping is opt-in: it is on when ``machine.json`` exists in the
plugin's config directory (``herdr plugin config-dir <plugin id>``)::

    {"name": "workbox", "order": 2}

``name`` is the heading shown above this machine's workspaces; it defaults to
the short hostname. ``order`` places machines in the combined Agents panel,
lowest first; it defaults to 1000, and ties fall back to the name. Every
machine whose agents the client shows should run the plugin with its own file.
"""
from __future__ import annotations

import json
import os
import socket
from typing import Optional

from . import plan as planner

FILE_NAME = "machine.json"


class MachineConfigError(Exception):
    pass


def short_hostname() -> str:
    return socket.gethostname().split(".")[0] or "machine"


def load(config_dir: Optional[str]) -> Optional[planner.Machine]:
    """The Machine described by ``config_dir/machine.json``, or None when absent."""
    if not config_dir:
        return None
    path = os.path.join(config_dir, FILE_NAME)
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        raise MachineConfigError("could not read %s: %s" % (path, err))
    if not isinstance(data, dict):
        raise MachineConfigError("%s must hold a JSON object" % path)
    name = data.get("name")
    if name is None:
        name = short_hostname()
    if not isinstance(name, str) or not name.strip():
        raise MachineConfigError("%s: \"name\" must be a non-empty string" % path)
    order = data.get("order", 1000)
    if isinstance(order, bool) or not isinstance(order, int):
        raise MachineConfigError("%s: \"order\" must be an integer" % path)
    return planner.Machine(name.strip(), order)
