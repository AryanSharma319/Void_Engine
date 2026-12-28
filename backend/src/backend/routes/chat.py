"""Chat orchestration: persistence, runtime forwarding and SSE streaming."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, Field

from backend import database
from backend.runtime import RuntimeNotRunningError, RuntimeProcessError

router = APIRouter(prefix="/chat", tags=["Chat"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatRequest(BaseModel):
    user_id: int = 1
    conv_id: int = Field(default=-1, validation_alias=AliasChoices("conv_id", "conversation_id"))
    content: str = Field(min_length=1, max_length=100_000, validation_alias=AliasChoices("content", "message"))
    model_id: str | None = None
    system_prompt: str | None = None
    max_tokens: int = Field(default=512, ge=1, le=32768)
    temperature: float = Field(default=0.7, ge=0, le=2)
    top_p: float = Field(default=0.9, gt=0, le=1)


class ChatResponse(BaseModel):
    response: str
    conversation_id: int | None = None


class RenameRequest(BaseModel):
    conv_id: int
    user_id: int = 1
    new_title: str = Field(min_length=1, max_length=120)


async def _prepare_messages(payload: ChatRequest) -> tuple[int, list[dict[str, str]]]:
    now = _now()
    conversation_id = payload.conv_id
    if conversation_id == -1:
        title = payload.content.strip().splitlines()[0][:60] or "New conversation"
        conversation_id = database.create_conversation(payload.user_id, title, now)["id"]
    elif not database.get_conversation(conversation_id, payload.user_id):
        raise HTTPException(404, "Conversation not found.")
    database.add_message(conversation_id, payload.user_id, "user", payload.content, now)
    history = database.list_messages(conversation_id, payload.user_id)
    messages = [{"role": row["role"], "content": row["content"]} for row in history]
    system_prompt = payload.system_prompt or database.get_settings().get("system_prompt")
    if system_prompt:
        messages.insert(0, {"role": "system", "content": system_prompt})
    return conversation_id, messages


def _fit_context(messages: list[dict[str, str]], context_size: int, max_tokens: int) -> list[dict[str, str]]:
    """Keep the newest conversation turns inside a conservative token budget.

    Character-based token counting is approximate; llama.cpp remains the final
    authority. A small safety margin reduces avoidable context-overflow errors.
    """
    available = context_size - max_tokens - 64
    if available <= 0:
        raise HTTPException(422, "max_tokens must leave room for the prompt inside the model context.")
    system = [message for message in messages if message["role"] == "system"]
    history = [message for message in messages if message["role"] != "system"]
    system_tokens = sum(max(1, (len(item["content"]) + 3) // 4) for item in system)
    budget = available - system_tokens
    if budget <= 0:
        raise HTTPException(413, "The system prompt is too long for the selected context.")
    if history and max(1, (len(history[-1]["content"]) + 3) // 4) > budget:
        raise HTTPException(413, "The latest message is too long for the selected context and generation limit.")
    kept = []
    used = 0
    for message in reversed(history):
        estimate = max(1, (len(message["content"]) + 3) // 4)
        if used + estimate > budget:
            break
        kept.append(message)
        used += estimate
    return system + list(reversed(kept))


@router.post("/stream")
async def chat_stream(payload: ChatRequest, request: Request):
    if payload.model_id and getattr(request.app.state, "active_model_id", None) != payload.model_id:
        raise HTTPException(409, "Start the requested model before sending a chat message.")
    conversation_id, messages = await _prepare_messages(payload)
    manager = request.app.state.runtime_manager
    saved_settings = database.get_settings()
    max_tokens = payload.max_tokens if "max_tokens" in payload.model_fields_set else saved_settings.get("max_tokens", payload.max_tokens)
    temperature = payload.temperature if "temperature" in payload.model_fields_set else saved_settings.get("temperature", payload.temperature)
    top_p = payload.top_p if "top_p" in payload.model_fields_set else saved_settings.get("top_p", payload.top_p)
    context_size = manager.adapter.config.context_size
    messages = _fit_context(messages, context_size, max_tokens)

    async def events():
        pieces: list[str] = []
        try:
            async for chunk in manager.chat_stream(messages, temperature=temperature,
                                                   top_p=top_p, max_tokens=max_tokens):
                if await request.is_disconnected():
                    break
                pieces.append(chunk)
                yield f"data: {json.dumps({'type': 'token', 'content': chunk})}\n\n"
            response = "".join(pieces)
            if response:
                database.add_message(conversation_id, payload.user_id, "assistant", response, _now())
            yield f"data: {json.dumps({'type': 'done', 'conversation_id': conversation_id, 'cancelled': not bool(response)})}\n\n"
        except asyncio.CancelledError:
            # Save any partial text when the user presses Stop. A disconnected
            # client simply won't receive the final SSE event.
            partial = "".join(pieces)
            if partial:
                database.add_message(conversation_id, payload.user_id, "assistant", partial, _now())
            raise
        except (RuntimeNotRunningError, RuntimeProcessError) as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/", response_model=ChatResponse)
async def chat(payload: ChatRequest, request: Request):
    if payload.model_id and getattr(request.app.state, "active_model_id", None) != payload.model_id:
        raise HTTPException(409, "Start the requested model before sending a chat message.")
    conversation_id, messages = await _prepare_messages(payload)
    manager = request.app.state.runtime_manager
    saved = database.get_settings()
    temperature = payload.temperature if "temperature" in payload.model_fields_set else saved.get("temperature", payload.temperature)
    top_p = payload.top_p if "top_p" in payload.model_fields_set else saved.get("top_p", payload.top_p)
    max_tokens = payload.max_tokens if "max_tokens" in payload.model_fields_set else saved.get("max_tokens", payload.max_tokens)
    messages = _fit_context(messages, manager.adapter.config.context_size, max_tokens)
    try:
        chunks = [chunk async for chunk in manager.chat_stream(messages, temperature=temperature,
                    top_p=top_p, max_tokens=max_tokens)]
    except RuntimeNotRunningError as exc:
        raise HTTPException(503, str(exc)) from exc
    except RuntimeProcessError as exc:
        raise HTTPException(502, str(exc)) from exc
    response = "".join(chunks)
    if not response:
        raise HTTPException(502, "The local model returned an empty response.")
    database.add_message(conversation_id, payload.user_id, "assistant", response, _now())
    return ChatResponse(response=response, conversation_id=conversation_id)


@router.post("/stop")
async def stop_generation(request: Request):
    cancelled = await request.app.state.runtime_manager.cancel_generation()
    return {"status": "cancellation_requested" if cancelled else "no_active_generation"}


@router.post("/rename")
async def rename_conversation(payload: RenameRequest):
    if not database.rename_conversation(payload.conv_id, payload.user_id, payload.new_title, _now()):
        raise HTTPException(404, "Conversation not found.")
    return {"conversation_id": payload.conv_id, "title": payload.new_title}


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: int, user_id: int = 1):
    if not database.delete_conversation(conversation_id, user_id):
        raise HTTPException(404, "Conversation not found.")
    return {"status": "deleted", "conversation_id": conversation_id}


@router.get("/conversations/{conversation_id}/messages")
async def get_messages(conversation_id: int, user_id: int = 1):
    if not database.get_conversation(conversation_id, user_id):
        raise HTTPException(404, "Conversation not found.")
    return {"messages": database.list_messages(conversation_id, user_id)}


@router.get("/users/{user_id}/conversations")
async def get_conversations(user_id: int):
    return {"conversations": database.list_conversations(user_id)}


@router.post("/delete_conv")
async def legacy_delete_conversation(user_ID: int, conv_ID: int):
    if not database.delete_conversation(conv_ID, user_ID):
        raise HTTPException(404, "Conversation not found.")
    return {"status": "deleted", "conversation_id": conv_ID}
