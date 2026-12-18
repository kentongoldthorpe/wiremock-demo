"""The pipeline, driven through fake ports. No network, no processes."""
import unittest

from mockpipe import core, pipeline

SPEC = {
    "name": "shop",
    "baseUrl": "https://api.example.test",
    "baseUrlEnv": "SHOP_URL",
    "captureHeaders": ["Accept"],
    "secretEnv": ["SHOP_KEY"],
    "endpoints": [{"id": "item", "method": "GET", "pathTemplate": "/items/{id}", "expectStatus": 200}],
}
RECORDING = {"exchanges": [{
    "request": {"method": "GET", "path": "/items/7"},
    "response": {"status": 200, "body": {"json": {"link": "https://api.example.test/items/7"}}},
}]}


class Fake:
    """Recorder, StubSink and Runner in one, logging every call."""

    def __init__(self, recording=RECORDING, exit_status=0):
        self.url = "http://mock:1"
        self.recording, self.exit_status = recording, exit_status
        self.log, self.loaded = [], None

    def start(self, base_url, capture_headers):
        self.log.append(("start", base_url, list(capture_headers)))

    def stop(self):
        self.log.append(("stop",))
        return self.recording

    def run(self, command, env):
        self.log.append(("run", list(command), dict(env)))
        return self.exit_status

    def load(self, stubs):
        self.log.append(("load",))
        self.loaded = stubs


def run(fake, spec=SPEC, secrets=None):
    return pipeline.run(spec, ["client"], fake, fake, fake, secrets or {})


class PipelineTest(unittest.TestCase):
    def test_happy_path_calls_ports_in_order(self):
        fake = Fake()
        run(fake)
        self.assertEqual(fake.log, [
            ("start", "https://api.example.test", ["Accept"]),
            ("run", ["client"], {"SHOP_URL": "http://mock:1"}),
            ("stop",),
            ("load",),
        ])

    def test_loaded_stubs_meet_the_contract_and_point_at_the_sink(self):
        fake = Fake()
        run(fake)
        self.assertEqual(core.stubs_problems(fake.loaded), [])
        body = fake.loaded["stubs"][0]["respond"]["body"]["json"]
        self.assertEqual(body["link"], "http://mock:1/items/7")

    def assert_rejected(self, fake, code, **kwargs):
        with self.assertRaises(core.StageError) as caught:
            run(fake, **kwargs)
        self.assertEqual(caught.exception.problems[0]["code"], code)
        self.assertIsNone(fake.loaded)

    def test_failing_command_stops_the_recorder_and_loads_nothing(self):
        fake = Fake(exit_status=3)
        self.assert_rejected(fake, "command-failed")
        self.assertEqual(fake.log[-1], ("stop",))

    def test_invalid_recording_loads_nothing(self):
        self.assert_rejected(Fake(recording={"exchanges": []}), "empty-recording")

    def test_leaked_secret_loads_nothing(self):
        self.assert_rejected(Fake(), "secret-leaked", secrets={"SHOP_KEY": "items/7"})

    def test_bad_spec_is_refused_before_anything_starts(self):
        fake = Fake()
        self.assert_rejected(fake, "invalid-spec", spec={k: v for k, v in SPEC.items() if k != "baseUrlEnv"})
        self.assertEqual(fake.log, [])

    def test_recorder_is_stopped_even_if_the_runner_raises(self):
        fake = Fake()
        fake.run = lambda command, env: (_ for _ in ()).throw(OSError("no such command"))
        with self.assertRaises(OSError):
            run(fake)
        self.assertEqual(fake.log[-1], ("stop",))


if __name__ == "__main__":
    unittest.main()
