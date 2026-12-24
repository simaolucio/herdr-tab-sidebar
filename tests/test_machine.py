"""Machine grouping: machine > workspace > tab across a multi-machine client."""
import json
import os
import tempfile
import unittest
from unittest import mock

from tab_sidebar import machine_config, plan as planner
from tab_sidebar.plan import PAD, Machine

from tests.helpers import apply_view, entries, snapshot
from tests.test_cli import Fixture

API = ("w1", "api-server", [
    ("t1", "fix-login", [("p1", "idle")]),
    ("t2", "rate-limit", [("p2", "working"), "p3"]),
])
WEB = ("w2", "web-app", [("t1", "update-deps", [("p1", "working")])])
DOCS = ("w3", "docs", [("t1", "shell", ["p1"])])


def settled(snap, machine):
    plan = planner.build_plan(snap, machine)
    for group in ("panes", "agents"):
        for entry in snap[group]:
            tokens = {k: v for k, v in plan["desired"][entry["pane_id"]].items() if v is not None}
            entry.pop("tokens", None)
            if tokens:
                entry["tokens"] = tokens
    return snap


def shown(*machines):
    """(machine heading, group, label, pane) for each machine's settled snapshot."""
    rows = []
    for scope, (snap, machine) in enumerate(machines):
        snap = settled(snap, machine) if machine else snap
        rows += entries(snap, scope=scope)
    view = planner.view_request("plugin:test")
    return [
        (e["tokens"].get(planner.TOKEN_HOST_HEAD), e["tokens"].get(planner.TOKEN_GROUP),
         e["tokens"].get(planner.TOKEN_LABEL), e["pane_id"])
        for e in apply_view(view, rows)
    ]


class GroupedPlanTest(unittest.TestCase):
    def test_three_levels_are_indented_by_their_first_line(self):
        plan = planner.build_plan(snapshot(API, WEB, DOCS), Machine("personalbox", 1))
        self.assertEqual(
            [(r["machine_heading"], r["heading"], r["label"]) for r in plan["rows"]],
            [("personalbox", "api-server", "fix-login"), (None, None, "rate-limit"),
             (None, "web-app", "update-deps")],
        )
        want = plan["desired"]
        # First row: machine on line 1, workspace on line 2, tab on line 3.
        self.assertEqual(want["w1:p1"][planner.TOKEN_HOST_HEAD], "personalbox")
        self.assertEqual(want["w1:p1"][planner.TOKEN_GROUP], "api-server")
        self.assertEqual(want["w1:p1"][planner.TOKEN_LABEL], PAD + "fix-login")
        # A tab row alone: line 1, padded to the tab column.
        self.assertEqual(want["w1:p2"][planner.TOKEN_LABEL], PAD + PAD + "rate-limit")
        self.assertIsNone(want["w1:p2"][planner.TOKEN_GROUP])
        # A later workspace: heading padded to the workspace column.
        self.assertEqual(want["w2:p1"][planner.TOKEN_GROUP], PAD + "web-app")
        self.assertEqual(want["w2:p1"][planner.TOKEN_LABEL], PAD + "update-deps")
        self.assertIsNone(want["w2:p1"][planner.TOKEN_HOST_HEAD])
        for pane in ("w1:p1", "w1:p2", "w2:p1"):
            self.assertEqual(want[pane][planner.TOKEN_HOST], "000001-personalbox")
        # Non-representative and shell panes carry no machine tokens.
        self.assertIsNone(want["w1:p3"][planner.TOKEN_HOST])

    def test_machines_form_contiguous_groups_in_their_configured_order(self):
        # Both machines number their workspaces from w1, so workspace order
        # alone would interleave them.
        local = snapshot(API, WEB)
        remote = snapshot(("w1", "infra", [("t1", "deploy", [("p1", "idle")])]),
                          ("w2", "notes", [("t1", "todo", [("p1", "blocked")])]))
        rows = shown((local, Machine("personalbox", 2)), (remote, Machine("workbox", 1)))
        self.assertEqual(
            [(head, group, pane) for head, group, _label, pane in rows],
            [("workbox", "infra", "w1:p1"), (None, PAD + "notes", "w2:p1"),
             ("personalbox", "api-server", "w1:p1"), (None, None, "w1:p2"),
             (None, PAD + "web-app", "w2:p1")],
        )

    def test_a_machine_without_the_plugin_comes_last(self):
        local = snapshot(API)
        bare = snapshot(("w1", "x", [("t1", "y", [("p1", "idle")])]))
        rows = shown((bare, None), (local, Machine("personalbox")))
        self.assertEqual([r[0] for r in rows], ["personalbox", None, None])
        self.assertEqual(rows[-1], (None, None, None, "w1:p1"))

    def test_order_ties_fall_back_to_the_name(self):
        self.assertLess(Machine("alpha").sort_key, Machine("beta").sort_key)
        self.assertLess(Machine("zeta", 1).sort_key, Machine("alpha", 2).sort_key)

    def test_grouped_plan_settles(self):
        machine = Machine("m")
        snap = settled(snapshot(API, WEB), machine)
        self.assertEqual(planner.diff(planner.build_plan(snap, machine)), {})

    def test_turning_grouping_off_clears_the_machine_tokens(self):
        snap = settled(snapshot(API), Machine("m"))
        patches = planner.diff(planner.build_plan(snap))
        self.assertEqual(patches["w1:p1"][planner.TOKEN_HOST], None)
        self.assertEqual(patches["w1:p1"][planner.TOKEN_HOST_HEAD], None)
        self.assertEqual(patches["w1:p1"][planner.TOKEN_LABEL], "fix-login")

    def test_preview_indents_under_the_machine(self):
        text = planner.render_preview(planner.build_plan(snapshot(API), Machine("m")))
        self.assertEqual(text.splitlines()[:3], ["m", "  api-server", "    fix-login · [idle]"])


class MachineConfigTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, data):
        with open(os.path.join(self.dir.name, "machine.json"), "w") as stream:
            stream.write(data if isinstance(data, str) else json.dumps(data))

    def test_absent_file_turns_grouping_off(self):
        self.assertIsNone(machine_config.load(self.dir.name))
        self.assertIsNone(machine_config.load(None))

    def test_name_and_order_are_read(self):
        self.write({"name": " workbox ", "order": 2})
        self.assertEqual(machine_config.load(self.dir.name), Machine("workbox", 2))

    def test_name_defaults_to_the_short_hostname(self):
        self.write({})
        with mock.patch("socket.gethostname", return_value="box.local"):
            self.assertEqual(machine_config.load(self.dir.name), Machine("box", 1000))

    def test_bad_files_are_reported(self):
        for bad in ("{", "[]", {"name": ""}, {"order": "1"}, {"order": True}):
            self.write(bad)
            with self.assertRaises(machine_config.MachineConfigError):
                machine_config.load(self.dir.name)


class GroupedCliTest(Fixture):
    def test_apply_writes_machine_tokens_from_the_config_dir(self):
        with open(os.path.join(self.config_dir, "machine.json"), "w") as stream:
            json.dump({"name": "workbox", "order": 2}, stream)
        code, out, err = self.run_main("apply")
        self.assertEqual(code, 0, err)
        tokens = self.herdr.snap["agents"][0]["tokens"]
        self.assertEqual(tokens[planner.TOKEN_HOST_HEAD], "workbox")
        self.assertEqual(tokens[planner.TOKEN_HOST], "000002-workbox")
        with open(self.config) as stream:
            self.assertIn('"$ts_hhead"', stream.read())

    def test_a_broken_machine_file_fails_loudly(self):
        with open(os.path.join(self.config_dir, "machine.json"), "w") as stream:
            stream.write("{")
        code, out, err = self.run_main("resync")
        self.assertEqual(code, 1)
        self.assertIn("machine.json", err)
