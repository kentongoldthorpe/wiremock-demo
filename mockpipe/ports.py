"""Ports: what the pipeline needs from the outside world.

An adapter satisfies a port by having these members; no inheritance needed.
The data that crosses each port is defined in contracts/.
"""
from typing import Mapping, Protocol, Sequence


class Recorder(Protocol):
    """Sits between a client and the real API and remembers the exchanges."""

    url: str  # where the client must send its requests while recording

    def start(self, base_url: str, capture_headers: Sequence[str]) -> None:
        """Begin forwarding to base_url and recording."""

    def stop(self) -> dict:
        """End recording, leave nothing behind, and return a recording document."""


class StubSink(Protocol):
    """Where finished stubs are installed."""

    url: str  # where the stubs will be served from

    def load(self, stubs: dict) -> None:
        """Install a stubs document, replacing stubs of the same name."""


class Runner(Protocol):
    """Runs the client whose calls are being recorded."""

    def run(self, command: Sequence[str], env: Mapping[str, str]) -> int:
        """Run command with env added to its environment; return its exit status."""


# The fourth port is the secret source: any Mapping[str, str] from variable
# name to value, such as os.environ.
