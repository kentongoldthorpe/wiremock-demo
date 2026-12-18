"""Command-line adapter.

    python3 -m mockpipe run <spec> -- <command...>   record, then run every stage
    python3 -m mockpipe start <spec>                 start the recorder
    python3 -m mockpipe stop                         stop it; recording to stdout
    python3 -m mockpipe validate <spec>              recording -> recording
    python3 -m mockpipe guard <spec>                 recording -> recording
    python3 -m mockpipe rewrite <spec>               recording -> stubs
    python3 -m mockpipe load                         stubs -> mock server
    python3 -m mockpipe schema                       sample JSON -> its schema

Stages read stdin and write stdout. MOCK_URL (default http://localhost:8080)
is the mock server; MOCK_MAPPINGS (default wiremock/mappings) is its stub dir.
"""
import json
import os
import sys

from . import core, pipeline
from .adapters.local import SubprocessRunner, load_spec
from .adapters.wiremock import WireMock

USAGE = __doc__.split("\n\n")[1]


def main(argv):
    if not argv:
        print(USAGE, file=sys.stderr)
        return 1
    stage, args = argv[0], argv[1:]
    mock = WireMock(
        os.environ.get("MOCK_URL", "http://localhost:8080"),
        os.environ.get("MOCK_MAPPINGS", "wiremock/mappings"),
    )

    def spec():
        if not args:
            raise core.StageError(stage, [core.problem("usage", f"{stage} needs a spec file")])
        return load_spec(args[0])

    def emit(document):
        json.dump(document, sys.stdout, indent=2)
        print()

    try:
        if stage == "run":
            if len(args) < 3 or args[1] != "--":
                raise core.StageError(stage, [core.problem(
                    "usage", "run <spec> -- <command...>")])
            stubs = pipeline.run(spec(), args[2:], mock, mock, SubprocessRunner(), os.environ)
            for stub in stubs["stubs"]:
                print(f"run: loaded {stub['name']}", file=sys.stderr)
        elif stage == "start":
            loaded = spec()
            mock.start(loaded["baseUrl"], loaded.get("captureHeaders", []))
        elif stage == "stop":
            emit(mock.stop())
        elif stage == "validate":
            emit(core.validate(spec(), json.load(sys.stdin)))
        elif stage == "guard":
            emit(core.guard(spec(), json.load(sys.stdin), os.environ))
        elif stage == "rewrite":
            emit(core.rewrite(spec(), json.load(sys.stdin), mock.url))
        elif stage == "load":
            stubs = json.load(sys.stdin)
            problems = core.stubs_problems(stubs)
            if problems:
                raise core.StageError(stage, problems)
            for target in mock.load(stubs):
                print(f"load: wrote {target}", file=sys.stderr)
        elif stage == "schema":
            emit(core.infer(json.load(sys.stdin)))
        else:
            print(USAGE, file=sys.stderr)
            return 1
    except core.StageError as error:
        print(f"mockpipe {error.stage}: rejected", file=sys.stderr)
        for found in error.problems:
            where = " ".join(str(found[key]) for key in ("call", "name", "at") if key in found)
            print(f"  {found['code']}{' ' + where if where else ''}: {found['message']}",
                  file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
