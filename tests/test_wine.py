from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.wine import session


class WineProtocolTest(unittest.TestCase):
    def test_critique_reads_only_the_registered_protocol(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "run"
            ledger = session.prepare(run)
            for task_id in ("baseline", "candidate"):
                session.run_experiment(run, task_id, f"engineer-{task_id}")
            tampered = (session.HERE / "protocol.json").read_bytes() + b"\n"
            (root / "protocol.json").write_bytes(tampered)
            with patch.object(session, "HERE", root), self.assertRaisesRegex(ValueError, "protocol changed"):
                session.issue_critique(run)
            self.assertNotIn("judge", ledger.snapshot()["tasks"])
            self.assertEqual(session.issue_critique(run)["inputs"]["good_delta"], 0.03)
