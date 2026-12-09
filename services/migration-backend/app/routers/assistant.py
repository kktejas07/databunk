from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import agent
from ..db import get_db
from ..security import current_user

router = APIRouter(tags=["assistant"])
# Tests replace this with a fake model client. None means use the real Anthropic client.
client_factory = lambda: None  # noqa: E731


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@router.post("/assistant/ask")
async def ask(body: AskIn, user: dict = Depends(current_user)):
    try:
        return await agent.ask(get_db(), user, body.question, client=client_factory())
    except agent.RateLimited as e:
        raise HTTPException(429, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))
