"""Read only newly completed, public assistant messages from T3 Code's local store."""

import json
import os
import sqlite3
from collections import deque
from contextlib import closing
from pathlib import Path


def database():
    base = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    return base.expanduser().resolve() / "userdata" / "statev2.sqlite"


# Provider-agnostic: no provider columns, transcript files, tool items, or prompt text are read.
MESSAGES = """
SELECT m.rowid, m.message_id, m.run_id, m.role, m.streaming, r.status,
       CASE WHEN m.role = 'assistant' AND m.streaming = 0 THEN m.payload_json END,
       t.payload_json
FROM orchestration_v2_projection_messages m
JOIN orchestration_v2_projection_threads t ON t.thread_id = m.thread_id
JOIN orchestration_v2_projection_runs r ON r.run_id = m.run_id
WHERE m.rowid IN (
    SELECT rowid FROM orchestration_v2_projection_messages WHERE rowid > ?
    UNION ALL SELECT value FROM json_each(?)
)
  AND m.role IN ('user', 'assistant')
  AND t.archived_at IS NULL AND t.deleted_at IS NULL
ORDER BY m.rowid
"""
END = "SELECT coalesce(max(rowid), 0) FROM orchestration_v2_projection_messages"
CANCELLED = {"interrupted", "failed", "cancelled", "rolled_back"}


def public_thread(payload):
    thread = json.loads(payload)
    lineage = thread.get("lineage") or {}
    return not (
        lineage.get("relationshipToParent") == "subagent"
        or lineage.get("sideChat")
        or lineage.get("workflowStep")
        or thread.get("delegatedFrom")
        or (thread.get("handoff") or {}).get("state") == "departed"
    )


def assistant_text(payload):
    if not payload:
        return None
    message = json.loads(payload)
    if message.get("role") != "assistant" or message.get("streaming"):
        return None
    if message.get("createdBy") != "agent" or message.get("creationSource") != "provider":
        return None
    text = message.get("text")
    return text if isinstance(text, str) and text.strip() else None


class Feed:
    """One in-memory cursor. Newer messages can finish before older ones."""

    def __init__(self):
        self.cursor = None
        self.pending = set()
        self.seen = deque(maxlen=1024)
        self.speaking = None

    def read(self, path):
        resolved = Path(path).resolve()
        # Close the snapshot before starting audio. Never hold a WAL reader open.
        with closing(sqlite3.connect(resolved.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("BEGIN")
            end = db.execute(END).fetchone()[0]
            if self.cursor is None or end < self.cursor:
                # Check the schema, but never replay existing conversations.
                db.execute(MESSAGES, (end, "[]"))
                self.__init__()
                self.cursor = end
                return []
            rows = db.execute(MESSAGES, (self.cursor, json.dumps(list(self.pending)))).fetchall()
            cancelled = False
            if self.speaking:
                state = db.execute(
                    "SELECT status FROM orchestration_v2_projection_runs WHERE run_id = ?",
                    (self.speaking,),
                ).fetchone()
                cancelled = not state or state[0] in CANCELLED

        self.cursor = end
        self.pending.clear()
        actions = []
        if cancelled:
            actions.append(None)
            self.speaking = None
        for row, key, run, role, streaming, state, payload, thread in rows:
            if key in self.seen or state in CANCELLED:
                continue
            try:
                if not public_thread(thread):
                    continue
                if role == "user":
                    self.speaking = None
                    actions.append(None)
                elif streaming:
                    self.pending.add(row)
                    continue
                elif text := assistant_text(payload):
                    self.speaking = run
                    actions.append(text)
                self.seen.append(key)
            except (TypeError, ValueError, AttributeError):
                # Ignore a malformed record without suppressing later messages.
                continue
        return actions
