"""Runs the real backend on localhost with an in-memory MongoDB stand-in (no real MongoDB is available here)."""
import sys
sys.path.insert(0, "/home/claude/migration-backend")
import uvicorn
import mongomock.collection as mc
from mongomock_motor import AsyncMongoMockClient
from app import db as dbmod


def _bulk_write(self, requests, ordered=True, **kw):
    for r in requests:
        self.update_one(r._filter, r._doc, upsert=bool(r._upsert))


mc.Collection.bulk_write = _bulk_write


async def connect():
    dbmod.state.db = AsyncMongoMockClient()["e2e"]
    await dbmod.ensure_indexes(dbmod.state.db)

dbmod.connect = connect
from app.main import app  # noqa: E402
uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
