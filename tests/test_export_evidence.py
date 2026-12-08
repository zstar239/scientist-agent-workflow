from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import export_project
from workflow import Ledger


class ExportEvidenceTest(unittest.TestCase):
    def test_export_uses_the_registered_bytes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "runs" / "topic"
            ledger = Ledger(run)
            name = "source.md"
            source = run / name
            source.write_bytes(b"original")
            ledger.issue("scope", "limitations")
            ledger.claim("scope", "researcher")
            ledger.submit("scope", "researcher", {
                "summary": "a checked source", "evidence": [], "artifacts": [name],
                "artifact_sha256": {name: sha256(b"original").hexdigest()},
            })
            with patch.object(export_project, "ROOT", root):
                files = dict(export_project.snapshot_files("topic", root / "first"))
                source.write_bytes(b"changed")
                self.assertEqual(files["runs/topic/source.md"].read_bytes(), b"original")
                with self.assertRaisesRegex(ValueError, "changed"):
                    dict(export_project.snapshot_files("topic", root / "second"))
