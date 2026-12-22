import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "aperture"))
import feed
import listener
import playback

SCHEMA = """
CREATE TABLE orchestration_v2_projection_threads (
    thread_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL DEFAULT 'proj-1',
    title TEXT NOT NULL DEFAULT 'Thread',
    default_provider TEXT NOT NULL,
    archived_at TEXT,
    deleted_at TEXT,
    payload_json TEXT NOT NULL
);
CREATE TABLE orchestration_v2_projection_runs (
    run_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL DEFAULT 1,
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE orchestration_v2_projection_messages (
    message_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    run_id TEXT,
    role TEXT NOT NULL,
    streaming INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL
);
"""


def make_db(path: Path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def add_thread(conn, thread_id, provider="codex", archived_at=None, deleted_at=None, **extra):
    payload = {
        "lineage": {"parentThreadId": None, "relationshipToParent": None, "rootThreadId": thread_id},
        **extra,
    }
    conn.execute(
        "INSERT INTO orchestration_v2_projection_threads "
        "(thread_id, default_provider, archived_at, deleted_at, payload_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (thread_id, provider, archived_at, deleted_at, json.dumps(payload)),
    )


def add_run(conn, run_id, thread_id, provider="codex", status="running"):
    conn.execute(
        "INSERT INTO orchestration_v2_projection_runs (run_id, thread_id, provider, status) "
        "VALUES (?, ?, ?, ?)",
        (run_id, thread_id, provider, status),
    )


def add_message(
    conn,
    msg_id,
    thread_id,
    run_id,
    role="assistant",
    text="Hello.",
    streaming=0,
    created_by="agent",
    creation_source="provider",
):
    payload = {
        "role": role,
        "text": text,
        "streaming": bool(streaming),
        "createdBy": created_by,
        "creationSource": creation_source,
    }
    conn.execute(
        "INSERT INTO orchestration_v2_projection_messages "
        "(message_id, thread_id, run_id, role, streaming, payload_json) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (msg_id, thread_id, run_id, role, int(streaming), json.dumps(payload)),
    )


class ProviderAgnosticFeedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.db_path = self.dir / "statev2.sqlite"
        self.conn = make_db(self.db_path)
        self.addCleanup(lambda: self.conn.close())

    def test_no_provider_names_in_source_code(self):
        """Ensure core runtime modules never branch on AI provider names."""
        forbidden = ("codex", "claude", "anthropic", "openai", "copilot", "antigravity", "gemini")
        for module in ("feed.py", "listener.py", "playback.py", "speech.py", "voices.py", "cli.py", "controls.py", "linux_tray.py", "launch.py"):
            source = (ROOT / "src" / "aperture" / module).read_text(encoding="utf-8").lower()
            for token in forbidden:
                self.assertNotIn(token, source, f"Provider token {token!r} found in {module}")

    def test_all_providers_and_unknown_future_provider_work_identically(self):
        providers = ["codex", "claudeAgent", "copilot", "antigravity", "future-local-llm-v9"]
        reader = feed.Feed()
        # Historical message before listener starts must never be replayed.
        add_thread(self.conn, "t-old", provider="codex")
        add_run(self.conn, "r-old", "t-old", provider="codex", status="completed")
        add_message(self.conn, "m-old", "t-old", "r-old", text="Old history.")
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), [])

        for index, provider in enumerate(providers):
            tid = f"t-{index}"
            rid = f"r-{index}"
            add_thread(self.conn, tid, provider=provider)
            add_run(self.conn, rid, tid, provider=provider, status="running")
            add_message(self.conn, f"m-prog-{index}", tid, rid, text=f"Working on {provider}.")
            add_message(self.conn, f"m-final-{index}", tid, rid, text=f"Finished with {provider}.")
            self.conn.execute(
                "UPDATE orchestration_v2_projection_runs SET status = 'completed' WHERE run_id = ?",
                (rid,),
            )
            self.conn.commit()
            self.assertEqual(
                reader.read(self.db_path),
                [f"Working on {provider}.", f"Finished with {provider}."],
            )
            # Reading again yields nothing (deduplicated).
            self.assertEqual(reader.read(self.db_path), [])

    def test_streaming_to_completed_and_out_of_order_finish(self):
        add_thread(self.conn, "t1", provider="claudeAgent")
        add_run(self.conn, "r1", "t1", provider="claudeAgent", status="running")
        self.conn.commit()

        reader = feed.Feed()
        self.assertEqual(reader.read(self.db_path), [])

        # First message still streaming, second finishes first.
        add_message(self.conn, "m1", "t1", "r1", text="Partial", streaming=1)
        add_message(self.conn, "m2", "t1", "r1", text="Quick update.", streaming=0)
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), ["Quick update."])

        # Now m1 finishes streaming and becomes speakable without re-speaking m2.
        payload = json.dumps(
            {
                "role": "assistant",
                "text": "Earlier streaming message finished.",
                "streaming": False,
                "createdBy": "agent",
                "creationSource": "provider",
            }
        )
        self.conn.execute(
            "UPDATE orchestration_v2_projection_messages SET streaming = 0, payload_json = ? WHERE message_id = 'm1'",
            (payload,),
        )
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), ["Earlier streaming message finished."])
        self.assertEqual(reader.read(self.db_path), [])

    def test_filters_non_public_threads_and_non_provider_messages(self):
        reader = feed.Feed()
        self.assertEqual(reader.read(self.db_path), [])

        cases = [
            ("t-sub", {"lineage": {"relationshipToParent": "subagent"}}, None, None),
            ("t-side", {"lineage": {"sideChat": True}}, None, None),
            ("t-wf", {"lineage": {"workflowStep": "step-1"}}, None, None),
            ("t-del", {"delegatedFrom": "parent-1"}, None, None),
            ("t-hand", {"handoff": {"state": "departed"}}, None, None),
            ("t-arch", {}, "2026-01-01T00:00:00Z", None),
            ("t-rm", {}, None, "2026-01-01T00:00:00Z"),
        ]
        for tid, extra, arch, deleted in cases:
            add_thread(self.conn, tid, provider="antigravity", archived_at=arch, deleted_at=deleted, **extra)
            add_run(self.conn, f"r-{tid}", tid, provider="antigravity", status="completed")
            add_message(self.conn, f"m-{tid}", tid, f"r-{tid}", text="Should stay silent.")

        add_thread(self.conn, "t-pub", provider="copilot")
        add_run(self.conn, "r-pub", "t-pub", provider="copilot", status="completed")
        add_message(self.conn, "m-sys", "t-pub", "r-pub", text="System note.", created_by="server", creation_source="server")
        add_message(self.conn, "m-blank", "t-pub", "r-pub", text="   ")
        add_message(self.conn, "m-ok", "t-pub", "r-pub", text="Public reply.")
        self.conn.commit()

        self.assertEqual(reader.read(self.db_path), ["Public reply."])

    def test_user_prompt_and_cancelled_run_stop_speech(self):
        add_thread(self.conn, "t1", provider="codex")
        add_run(self.conn, "r1", "t1", provider="codex", status="running")
        self.conn.commit()

        reader = feed.Feed()
        self.assertEqual(reader.read(self.db_path), [])

        add_message(self.conn, "m1", "t1", "r1", text="Working on it.")
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), ["Working on it."])

        # Interrupting the active run stops speech.
        self.conn.execute("UPDATE orchestration_v2_projection_runs SET status = 'interrupted' WHERE run_id = 'r1'")
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), [None])

        # New run + new user prompt also emits stop (None).
        add_run(self.conn, "r2", "t1", provider="claudeAgent", status="running")
        add_message(self.conn, "u2", "t1", "r2", role="user", text="Stop that", created_by="user", creation_source="web")
        self.conn.commit()
        self.assertEqual(reader.read(self.db_path), [None])

    def test_database_reset_does_not_replay_history(self):
        add_thread(self.conn, "t1", provider="codex")
        add_run(self.conn, "r1", "t1", provider="codex", status="completed")
        add_message(self.conn, "m1", "t1", "r1", text="One.")
        add_message(self.conn, "m2", "t1", "r1", text="Two.")
        self.conn.commit()

        reader = feed.Feed()
        self.assertEqual(reader.read(self.db_path), [])

        # Recreate DB with fewer rows (lower max rowid).
        self.conn.close()
        self.db_path.unlink()
        for suffix in ("-wal", "-shm"):
            Path(str(self.db_path) + suffix).unlink(missing_ok=True)
        self.conn = make_db(self.db_path)
        add_thread(self.conn, "t-new", provider="antigravity")
        add_run(self.conn, "r-new", "t-new", provider="antigravity", status="completed")
        add_message(self.conn, "m-new", "t-new", "r-new", text="Existing in new DB.")
        self.conn.commit()

        self.assertEqual(reader.read(self.db_path), [])


class ListenerIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        self.db_path = Path(temp.name) / "t3" / "statev2.sqlite"
        self.db_path.parent.mkdir()
        self.conn = make_db(self.db_path)
        self.addCleanup(lambda: self.conn.close())

    def test_dispatch_actions_collapses_and_respects_mute(self):
        with patch.object(listener, "queue") as q, patch.object(listener, "stop") as s:
            listener.dispatch_actions(self.home, ["First.", "Second."])
            q.assert_called_once_with(self.home, "Second.")
            s.assert_not_called()

        with patch.object(listener, "queue") as q, patch.object(listener, "stop") as s:
            listener.dispatch_actions(self.home, ["Reply.", None])
            q.assert_not_called()
            s.assert_called_once_with(self.home)

        playback.automatic_playback(self.home, "off")
        with patch.object(listener, "queue") as q, patch.object(listener, "stop") as s:
            listener.dispatch_actions(self.home, ["Muted reply."])
            q.assert_not_called()
            s.assert_not_called()

    def test_listener_reacts_to_live_sqlite_writes_and_shuts_down(self):
        spoken = []
        spoke_event = threading.Event()

        def fake_queue(home, text):
            spoken.append(text)
            spoke_event.set()

        add_thread(self.conn, "t1", provider="antigravity")
        add_run(self.conn, "r1", "t1", provider="antigravity", status="running")
        self.conn.commit()

        with patch.object(listener, "queue", side_effect=fake_queue):
            thread = threading.Thread(
                target=listener.listen,
                args=(self.home, self.db_path),
                kwargs={"tray": False},
                daemon=True,
            )
            thread.start()
            # Wait until listener acquires lock and writes "Listening".
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = self.home / "listener.status"
                if status.is_file() and status.read_text(encoding="utf-8") == "Listening":
                    break
                time.sleep(0.05)
            self.assertTrue(listener.running(self.home))

            add_message(self.conn, "m1", "t1", "r1", text="Live update from Antigravity.")
            self.conn.commit()
            self.assertTrue(spoke_event.wait(5), "Listener did not detect SQLite write")
            self.assertEqual(spoken, ["Live update from Antigravity."])

            listener.shutdown(self.home)
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertFalse(listener.running(self.home))


if __name__ == "__main__":
    unittest.main()
