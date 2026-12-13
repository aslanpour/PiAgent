"""Load the agent with its hardware/startup boundaries isolated."""

import importlib.util
import logging
import os.path
from pathlib import Path
import socket
import struct
import sys
import tempfile
import types
from unittest.mock import patch


class StartupSocket:
    def connect(self, address):
        pass

    def getsockname(self):
        return ("127.0.0.1", 0)

    def close(self):
        pass


def load_agent():
    for dependency in ["flask", "waitress", "requests", "psutil", "numpy", "openpyxl"]:
        importlib.import_module(dependency)
    gpio = types.ModuleType("RPi.GPIO")
    rpi = types.ModuleType("RPi")
    rpi.GPIO = gpio
    pijuice = types.ModuleType("pijuice")
    pijuice.PiJuice = object
    bluetooth = types.ModuleType("bluetooth")
    bluetooth.struct = struct
    name = "_test_piagent"
    path = Path(__file__).resolve().parents[1] / "pi-agent-v1.10.7.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    exists = os.path.exists

    def startup_exists(path):
        return str(path).rstrip("/") == "/home/pi/storage" or exists(path)

    with (
        tempfile.TemporaryDirectory() as home,
        patch.dict(
            sys.modules,
            {
                name: module,
                "RPi": rpi,
                "RPi.GPIO": gpio,
                "pijuice": pijuice,
                "bluetooth": bluetooth,
            },
        ),
        patch.object(socket, "socket", return_value=StartupSocket()),
        patch.object(os.path, "expanduser", return_value=home),
        patch.object(os.path, "exists", side_effect=startup_exists),
    ):
        spec.loader.exec_module(module)
    module.logger = logging.getLogger(name)
    module.logger.addHandler(logging.NullHandler())
    return module
