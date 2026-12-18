"""Runs every case in contracts/fixtures against this implementation.

The fixtures are the contract. Another implementation is conformant when its
own runner, doing what run_case does here, passes the same files.
"""
import copy
import json
import unittest

from mockpipe import core

FIXTURES = core.CONTRACTS_DIR / "fixtures"


def run_case(stage, spec, case):
    """Run one case; return ("output", document) or ("problems", [..])."""
    value = copy.deepcopy(case["input"])
    try:
        if stage == "infer":
            return "output", core.infer(value)
        if stage == "check":
            return "problems", core.check_document(value, case["schema"])
        if stage == "validate":
            return "output", core.validate(spec, value)
        if stage == "guard":
            return "output", core.guard(spec, value, case["environment"])
        if stage == "rewrite":
            return "output", core.rewrite(spec, value, case["mockUrl"])
    except core.StageError as error:
        return "problems", error.problems
    raise ValueError(f"unknown stage {stage}")


def comparable(problems):
    """Problems without their free-form message, in a stable order."""
    stripped = [{k: v for k, v in p.items() if k != "message"} for p in problems]
    return sorted(stripped, key=lambda p: json.dumps(p, sort_keys=True))


class ConformanceTest(unittest.TestCase):
    def test_fixtures(self):
        files = sorted(FIXTURES.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            fixture = json.loads(path.read_text())
            for case in fixture["cases"]:
                with self.subTest(stage=fixture["stage"], case=case["name"]):
                    self.run_one(fixture, case)

    def run_one(self, fixture, case):
        stage, expect = fixture["stage"], case["expect"]
        spec = case.get("spec", fixture.get("spec"))
        kind, got = run_case(stage, spec, case)
        if "problems" in expect:
            self.assertEqual(kind, "problems", got)
            self.assertEqual(comparable(got), comparable(expect["problems"]))
            for found in got:
                self.assertIsInstance(found.get("message"), str)
            return
        self.assertEqual(kind, "output", got)
        wanted = case["input"] if expect.get("passes") else expect["output"]
        self.assertEqual(got, wanted)
        # every document a stage emits must itself meet its contract
        if stage in ("validate", "guard"):
            self.assertEqual(core.check(got, core.contract("recording")), [])
        if stage == "rewrite":
            self.assertEqual(core.stubs_problems(got), [])
        if stage == "infer":
            self.assertEqual(core.check_document(case["input"], got), [])


class ContractFilesTest(unittest.TestCase):
    def test_contract_schemas_use_only_the_dialect(self):
        for name in ("spec", "recording", "stubs"):
            self.assertEqual(core.schema_problems(core.contract(name)), [], name)

    def test_repository_specs_meet_the_contract(self):
        from mockpipe.adapters.local import load_spec
        specs = sorted((core.CONTRACTS_DIR.parent / "specs").glob("*.json"))
        self.assertTrue(specs)
        for path in specs:
            self.assertEqual(core.spec_problems(load_spec(path)), [], path.name)


if __name__ == "__main__":
    unittest.main()
