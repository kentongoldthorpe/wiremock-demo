"""Record a real API through a mock server and turn the recording into stubs.

core      pure stages and the schema dialect; no I/O beyond reading contracts
ports     the interfaces the pipeline needs from the outside world
pipeline  the one use case, written against the ports
adapters  WireMock, the local machine, and the command line

The behaviour is specified in contracts/README.md.
"""
