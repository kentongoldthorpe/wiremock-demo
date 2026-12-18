"""Adapters for the local machine: spec files and running a command."""
import json
import os
import subprocess
from pathlib import Path


def load_spec(path):
    """Read a spec file and resolve each responseSchema path to its schema."""
    path = Path(path)
    spec = json.loads(path.read_text())
    for endpoint in spec.get("endpoints", []):
        if isinstance(endpoint, dict) and isinstance(endpoint.get("responseSchema"), str):
            schema_file = path.parent / endpoint["responseSchema"]
            endpoint["responseSchema"] = json.loads(schema_file.read_text())
    return spec


class SubprocessRunner:
    """Runner port: runs the command as a child process, discarding its stdout."""

    def run(self, command, env):
        result = subprocess.run(
            list(command), env={**os.environ, **env}, stdout=subprocess.DEVNULL)
        return result.returncode
