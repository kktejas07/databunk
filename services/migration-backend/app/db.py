from .config import settings


class _State:
    client = None
    db = None


state = _State()


def get_db():
    if state.db is None:
        raise RuntimeError("Database is not connected")
    return state.db


async def connect():
    from motor.motor_asyncio import AsyncIOMotorClient

    state.client = AsyncIOMotorClient(settings.mongo_url)
    state.db = state.client[settings.db_name]
    await ensure_indexes(state.db)


async def ensure_indexes(db):
    # MongoDB only expires documents by a real date field, so failure records carry one ("created") next to the number "at".
    await db.login_failures.create_index("created", expireAfterSeconds=86400)
    await db.login_failures.create_index([("email", 1), ("at", 1)])
    await db.login_failures.create_index([("ip", 1), ("at", 1)])
    await db.pair_failures.create_index("created", expireAfterSeconds=86400)
    await db.oauth_states.create_index("created", expireAfterSeconds=3600)
    await db.login_codes.create_index("created", expireAfterSeconds=3600)
    await db.upload_leases.create_index("expires", expireAfterSeconds=0)
    await db.users.create_index("email", unique=True)
    await db.invites.create_index("email", unique=True)
    await db.devices.create_index("org_id")
    await db.jobs.create_index([("org_id", 1), ("created_at", -1)])
    await db.files.create_index([("job_id", 1), ("decision", 1)])
    await db.files.create_index([("job_id", 1), ("sha256", 1)])
    await db.files.create_index([("job_id", 1), ("state", 1)])
    await db.audit_events.create_index([("org_id", 1), ("seq", 1)], unique=True)
    await db.audit_events.create_index([("org_id", 1), ("job_id", 1)])
    await db.report_shares.create_index("token_hash", unique=True)
    await db.report_shares.create_index([("org_id", 1), ("job_id", 1)])
    await db.remote_agents.create_index("token_hash", unique=True)
    await db.agent_calls.create_index([("user_id", 1), ("at", -1)])
