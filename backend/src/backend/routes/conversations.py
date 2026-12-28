"""REST endpoints for conversation management."""
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from backend import database

router = APIRouter(prefix="/conversations", tags=["Conversations"])

class CreateConversation(BaseModel):
    user_id: int = 1
    title: str = Field(default="New conversation", min_length=1, max_length=120)

class RenameConversation(BaseModel):
    user_id: int = 1
    title: str = Field(min_length=1, max_length=120)

@router.get("")
async def list_all(user_id: int = 1):
    return {"conversations": database.list_conversations(user_id)}

@router.post("")
async def create(payload: CreateConversation):
    now = datetime.now(timezone.utc).isoformat()
    return database.create_conversation(payload.user_id, payload.title, now)

@router.get("/{conversation_id}")
async def get_one(conversation_id: int, user_id: int = 1):
    item = database.get_conversation(conversation_id, user_id)
    if not item:
        raise HTTPException(404, "Conversation not found.")
    return {**item, "messages": database.list_messages(conversation_id, user_id)}

@router.patch("/{conversation_id}")
async def rename(conversation_id: int, payload: RenameConversation):
    now = datetime.now(timezone.utc).isoformat()
    if not database.rename_conversation(conversation_id, payload.user_id, payload.title, now):
        raise HTTPException(404, "Conversation not found.")
    return database.get_conversation(conversation_id, payload.user_id)

@router.delete("/{conversation_id}")
async def delete(conversation_id: int, user_id: int = 1):
    if not database.delete_conversation(conversation_id, user_id):
        raise HTTPException(404, "Conversation not found.")
    return {"status": "deleted", "conversation_id": conversation_id}
