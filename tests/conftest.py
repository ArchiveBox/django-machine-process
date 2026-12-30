import os
import platform
import sys
from contextlib import chdir
from pathlib import Path

import pytest
from jobs.models import Binary, Machine, NetworkInterface, Process


@pytest.fixture(autouse=True)
def process_directory(tmp_path):
    # Registration creates stdout.log and stderr.log in the process working directory.
    with chdir(tmp_path):
        yield
    Machine._current = NetworkInterface._current = Process._current = None


@pytest.fixture
def machine():
    return Machine.current()


@pytest.fixture
def binary(machine):
    return Binary.from_json({"name": "python", "version": platform.python_version(), "abspath": sys.executable})


@pytest.fixture
def screenshots(request):
    if path := os.environ.get("SCREENSHOT_DIR"):
        folder = request.config.rootpath / Path(path)
        folder.mkdir(parents=True, exist_ok=True)
        return folder
