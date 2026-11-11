import contextlib
import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mac import sync_runner


class SyncRunnerTests(unittest.TestCase):
    def test_upload_uses_selected_database_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "test chat.db"
            state = root / "test checkpoint.json"
            with contextlib.closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("CREATE TABLE message (body TEXT)")
                connection.execute("INSERT INTO message VALUES ('synthetic message')")
            state.write_text(json.dumps({"last_id": 0}))

            def upload(command, **kwargs):
                for flag, expected in (("--db", db), ("--state", state)):
                    self.assertIn(flag, command)
                    actual = Path(command[command.index(flag) + 1])
                    self.assertTrue(actual.is_absolute())
                    self.assertEqual(actual.resolve(), expected.resolve())
                state.write_text(json.dumps({"last_id": 1}))
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            args = [
                "sync_runner.py", "--db", os.path.relpath(db),
                "--state", os.path.relpath(state),
                "--upload", "--acknowledge-cloud-storage",
            ]
            env = {
                "MESSAGEMIND_CLOUD_URL": "https://example.invalid",
                "MESSAGEMIND_SYNC_KEY": "x" * 32,
            }
            with (
                patch.object(sync_runner.sys, "argv", args),
                patch.dict(sync_runner.os.environ, env),
                patch.object(sync_runner.subprocess, "run", side_effect=upload) as run,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                sync_runner.main()
            run.assert_called_once()
            self.assertEqual(sync_runner.checkpoint(state), 1)
