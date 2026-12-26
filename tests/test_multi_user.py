import json, os, sys, tempfile, types, unittest
from pathlib import Path
sys.modules.setdefault("seleniumbase", types.SimpleNamespace(SB=object))
sys.modules.setdefault("requests", types.SimpleNamespace(post=lambda *a, **k: None))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.pop("ACCOUNTS", None)
import app

class ParseAccounts(unittest.TestCase):
    def test_lines_and_password_with_pipe(self):
        self.assertEqual(app.parse_accounts("a@x.com|p|1\nb@x.com|p:2"),
                         [("a@x.com", "p|1"), ("b@x.com", "p:2")])
    def test_json(self):
        raw = json.dumps([{"email": "a@x.com", "password": "p"}])
        self.assertEqual(app.parse_accounts(raw), [("a@x.com", "p")])
    def test_fallback_and_duplicates(self):
        self.assertEqual(app.parse_accounts("", "a@x.com", "p"), [("a@x.com", "p")])
        self.assertEqual(len(app.parse_accounts("a@x.com|1\nA@x.com|2")), 1)
    def test_bad_line(self):
        with self.assertRaises(ValueError):
            app.parse_accounts("no-separator")

class NodeAssignment(unittest.TestCase):
    def test_row_assignment(self):
        self.assertEqual([app.row_assignment(i, 3) for i in (1, 2, 3, 4)], [1, 2, 3, 1])
    def test_choose_avoids_used(self):
        self.assertEqual(app.choose_start_index(2, 3, 2, {2}), 3)
        self.assertEqual(app.choose_start_index(2, 3, 2, {1, 2, 3}), 2)
    def test_next_candidate_wraps_and_skips_tried(self):
        self.assertEqual(app.next_candidate(3, 3, {3}, set()), 1)
        self.assertEqual(app.next_candidate(1, 3, {1}, {2}), 3)
        self.assertEqual(app.next_candidate(1, 2, {1, 2}, set()), 0)
    def test_remembered_node_survives_reorder(self):
        state = {}
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.json")
            old = app.NODE_STATE_FILE
            app.NODE_STATE_FILE = path
            try:
                app.remember_node("a@x.com", 2, ["fp1", "fp2", "fp3"], state)
                loaded = app.load_node_state()
            finally:
                app.NODE_STATE_FILE = old
        # node list reordered tomorrow: same fingerprint is now first
        self.assertEqual(app.preferred_index_for("a@x.com", 1, ["fp2", "fp1"], loaded), 1)
        self.assertEqual(app.preferred_index_for("b@x.com", 2, ["fp2", "fp1"], loaded), 2)

if __name__ == "__main__":
    unittest.main()
