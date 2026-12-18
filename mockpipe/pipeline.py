"""The one use case: record a client's calls and install them as stubs."""
from . import core


def run(spec, command, recorder, sink, runner, secrets):
    """Record what command does against the real API, then stage and load it."""
    problems = core.spec_problems(spec)
    if not problems and "baseUrlEnv" not in spec:
        problems = [core.problem("invalid-spec", "run needs a baseUrlEnv", at="$.baseUrlEnv")]
    if problems:
        raise core.StageError("run", problems)

    recorder.start(spec["baseUrl"], spec.get("captureHeaders", []))
    try:
        status = runner.run(command, {spec["baseUrlEnv"]: recorder.url})
    finally:
        recording = recorder.stop()
    if status != 0:
        raise core.StageError("run", [core.problem(
            "command-failed", f"the command exited with status {status}; nothing was loaded")])

    recording = core.validate(spec, recording)
    recording = core.guard(spec, recording, secrets)
    stubs = core.rewrite(spec, recording, sink.url)
    sink.load(stubs)
    return stubs
