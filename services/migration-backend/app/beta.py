"""The invited beta, run by the owner on the server. Nothing here sends an email: each mail command writes finished drafts as a
CSV (email, subject, body) for you to read and then send yourself.

    python -m app.beta invite --limit 20 < waitlist.csv > drafts.csv     the next people on the waitlist who have no invitation yet
    python -m app.beta invite --again person@example.com > drafts.csv     a new link for one person (the old link stops working)
    python -m app.beta reconnect > drafts.csv      people whose Google Drive connection reaches Google's 7-day limit within 2 days
    python -m app.beta feedback > drafts.csv       people who finished a move between clouds and were not asked yet
    python -m app.beta reset person@example.com > drafts.csv    a link to set a new password. Only when they wrote to you FROM that address
    python -m app.beta forget person@example.com   shows what deleting this owner's workspace removes; add --yes to delete it

waitlist.csv needs a column called "email", in the order people should be invited. The drafts hold personal invitation links:
delete the file once the emails are sent.
"""
import argparse
import asyncio
import csv
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import db as dbmod
from . import background, invites, oauth, resets
from .config import settings
from .security import now

EMAILS = Path(__file__).parent / "emails"
# Stricter than the waitlist's own check: nothing a spreadsheet would run as a formula, no line breaks, no second address.
ADDRESS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+'-]*@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
GOOGLE_DAYS = 7


def app_url() -> str:
    url = next((u for u in settings.app_return_urls if u.startswith("http")), None)
    if not url:
        raise SystemExit("Set APP_RETURN_URLS to the web app's address first, so the emails can link to it.")
    return url


def usable(email: str) -> bool:
    if ADDRESS.fullmatch(email):
        return True
    print(f"Skipped, not a normal email address: {email!r}", file=sys.stderr)
    return False


def draft(template: str, email: str, **values) -> dict:
    subject, _, body = (EMAILS / f"{template}.txt").read_text().partition("\n\n")
    return {"email": email, "subject": subject.removeprefix("Subject: "), "body": body.format(**values)}


async def invite(db, emails: list[str], limit: int, again: bool = False):
    """Yields one draft at a time: each link is written out before the next is made, so a crash cannot lose more than one."""
    url, made, seen = app_url(), 0, set()
    for raw in emails:
        email = raw.strip().lower()
        if made >= limit:
            break
        if not usable(email):
            continue
        if email in seen:
            continue
        seen.add(email)
        if await db.users.find_one({"email": email}) or (not again and await db.invites.find_one({"email": email})):
            continue
        # After "#" so that the code never reaches a web server or its log.
        made += 1
        yield draft("invite", email, link=f"{url}#invite={await invites.create(db, email)}", days=invites.DAYS)


async def reconnect(db) -> list[dict]:
    url, due = app_url(), {}
    async for c in db.cloud_connections.find({"provider": "google_drive", "status": "connected"}):
        ends = datetime.fromisoformat(c.get("signed_in_at") or c["created_at"]) + timedelta(days=GOOGLE_DAYS)
        if now() < ends <= now() + timedelta(days=2):
            due.setdefault(c["user_id"], []).append((ends, c["account"] or "your Google Drive"))
    out = []
    for user_id, conns in due.items():              # one email per person, however many accounts they connected
        user = await db.users.find_one({"_id": user_id})
        if user and usable(user["email"]):
            lines = "\n".join(f"- {account}: ends on {ends:%d %B %Y}" for ends, account in sorted(conns))
            out.append(draft("reconnect", user["email"], name=user["name"], accounts=lines, app=url))
    return out


async def feedback(db) -> list[dict]:
    out = []
    async for run in db.bg_runs.find({"status": "done"}):
        user = await db.users.find_one_and_update({"_id": run["user_id"], "feedback_asked": {"$ne": True}}, {"$set": {"feedback_asked": True}})
        if user and usable(user["email"]):
            out.append(draft("feedback", user["email"], name=user["name"]))
    return out


async def reset(db, email: str) -> list[dict]:
    user = await db.users.find_one({"email": email.strip().lower()})
    if not user:
        raise SystemExit("Nobody signs in with this address.")
    return [draft("reset", user["email"], name=user["name"], link=f"{app_url()}#reset={await resets.create(db, user)}", hours=resets.HOURS)]


async def forget(db, email: str, yes: bool) -> dict:
    """Deletes a whole workspace: every record of the organisation, its people and its moves. Google access is taken back first."""
    email = email.strip().lower()
    owner = await db.users.find_one({"email": email})
    if owner and owner["role"] != "owner":
        raise SystemExit("This person belongs to someone else's workspace. The owner removes them under Team.")
    where: list[dict] = [{"email": email}]           # an unused invitation, failed sign-ins
    if owner:
        org = owner["org_id"]
        if await db.bg_runs.find_one({"org_id": org, "status": {"$in": [*background.ACTIVE, "cancelling"]}}):
            raise SystemExit("A move is still running in this workspace. Stop it first.")
        people = [u async for u in db.users.find({"org_id": org})]
        jobs = [j["_id"] async for j in db.jobs.find({"org_id": org}, {"_id": 1})]
        agents = [a["_id"] async for a in db.remote_agents.find({"org_id": org}, {"_id": 1})]
        where = [{"_id": org}, {"org_id": org}, {"job_id": {"$in": jobs}}, {"user_id": {"$in": [u["_id"] for u in people] + agents}},
                 {"email": {"$in": [u["email"] for u in people] + [email]}}]
        if yes:
            async for c in db.cloud_connections.find({"org_id": org}):
                if not await oauth.revoke(c):
                    print(f"{c['provider']} did not confirm ending the access of {c.get('account')}. Ask the person to remove Databunk "
                          "in that account's connected apps.", file=sys.stderr)
    found = {}
    for name in await db.list_collection_names():
        n = await db[name].count_documents({"$or": where})
        if n:
            found[name] = n
            if yes:
                await db[name].delete_many({"$or": where})
    return found


async def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser(prog="python -m app.beta", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("invite")
    i.add_argument("--limit", type=int, default=20)
    i.add_argument("--again", metavar="EMAIL")
    sub.add_parser("reconnect")
    sub.add_parser("feedback")
    sub.add_parser("reset").add_argument("email")
    f = sub.add_parser("forget")
    f.add_argument("email")
    f.add_argument("--yes", action="store_true")
    a = p.parse_args(argv)
    await dbmod.connect()
    db = dbmod.get_db()
    if a.cmd == "forget":
        found = await forget(db, a.email, a.yes)
        print("Deleted:" if a.yes else "Would delete (add --yes to do it):", found or "nothing found")
        return
    w = csv.DictWriter(sys.stdout, ["email", "subject", "body"])
    w.writeheader()
    n = 0
    if a.cmd == "invite":
        people = [a.again] if a.again else [r["email"] for r in csv.DictReader(sys.stdin)]
        async for d in invite(db, people, a.limit, bool(a.again)):
            w.writerow(d)
            sys.stdout.flush()
            n += 1
    else:
        drafts = await reset(db, a.email) if a.cmd == "reset" else await {"reconnect": reconnect, "feedback": feedback}[a.cmd](db)
        w.writerows(drafts)
        n = len(drafts)
    print(f"{n} drafts written. Nothing was sent.", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
