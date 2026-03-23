"""Chat and conversation endpoints."""

import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db_session
from app.schemas.conversation import (
    ChatResponse,
    ConversationMessageResponse,
    ConversationResponse,
)
from app.services.conversation_service import ConversationService
from app.services.llm_service import LLMService
from app.services.transcription_service import TranscriptionService

logger = logging.getLogger(__name__)
router = APIRouter()


def _conversation_to_schema(conversation) -> ConversationResponse:
    return ConversationResponse.model_validate(conversation)


def _message_to_schema(message) -> ConversationMessageResponse:
    return ConversationMessageResponse.model_validate(message)


@router.get("/sessions", response_model=list[ConversationResponse])
def list_sessions(
    db: Session = Depends(get_db_session),
    current_user=Depends(get_current_user),
):
    return ConversationService.list_conversations(db, current_user.id)


@router.post("/sessions", response_model=ConversationResponse)
def create_session(
    title: str | None = Form(default=None),
    db: Session = Depends(get_db_session),
    current_user=Depends(get_current_user),
):
    return ConversationService.create_conversation(db, current_user.id, title=title)


@router.get("/sessions/current", response_model=ConversationResponse)
def current_session(
    db: Session = Depends(get_db_session),
    current_user=Depends(get_current_user),
):
    return ConversationService.get_or_create_active_conversation(db, current_user.id)


@router.get("/sessions/{conversation_id}", response_model=ConversationResponse)
def get_session(
    conversation_id: int,
    db: Session = Depends(get_db_session),
    current_user=Depends(get_current_user),
):
    conversation = ConversationService.get_conversation(db, conversation_id, current_user.id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@router.post("/message", response_model=ChatResponse)
async def chat(
    text: str | None = Form(default=None),
    conversation_id: int | None = Form(default=None),
    audio: UploadFile | None = File(default=None),
    db: Session = Depends(get_db_session),
    current_user=Depends(get_current_user),
):
    conversation = None
    if conversation_id is not None:
        conversation = ConversationService.get_conversation(db, conversation_id, current_user.id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    if conversation is None:
        conversation = ConversationService.get_or_create_active_conversation(db, current_user.id)

    logger.info("chat | user_id=%s conversation_id=%s", current_user.id, conversation.id)

    transcript = None
    user_text = text or ""

    if audio is not None:
        suffix = Path(audio.filename or "audio.wav").suffix or ".wav"
        with NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(await audio.read())
            temp_path = temp_file.name
        try:
            transcript = TranscriptionService.transcribe(temp_path)
            user_text = transcript or user_text
            logger.info("chat | transcription_ok | length=%s", len(user_text or ""))
        except Exception as e:
            logger.exception("chat | transcription_failed: %s", e)
            raise
        finally:
            Path(temp_path).unlink(missing_ok=True)

    if not user_text.strip():
        raise HTTPException(status_code=400, detail="Please send text or audio")

    user_message = ConversationService.add_message(
        db,
        conversation,
        role="user",
        content=user_text,
        transcript=transcript,
    )
    try:
        history = ConversationService.get_recent_history(db, conversation.id, limit=16)
        llm_result = LLMService.respond(user_text, history=history)
        logger.info(
            "chat | llm_ok | tool_used=%s reply_len=%s",
            llm_result.get("tool_used"),
            len(llm_result.get("reply", "")),
        )
    except Exception as e:
        logger.exception("chat | llm_failed: %s", e)
        llm_result = {
            "reply": "I am having trouble reaching my tools right now.",
            "tool_used": None,
            "tool_payload": None,
            "tool_result": None,
        }
    assistant_text = llm_result["reply"]
    assistant_message = ConversationService.add_message(
        db,
        conversation,
        role="jarvis",
        content=assistant_text,
        tool_metadata={
            "tool_used": llm_result.get("tool_used"),
            "tool_payload": llm_result.get("tool_payload"),
            "tool_result": llm_result.get("tool_result"),
        },
    )

    db.refresh(conversation)
    conversation.messages  # load relationship

    return ChatResponse(
        conversation=_conversation_to_schema(conversation),
        user_message=_message_to_schema(user_message),
        assistant_message=_message_to_schema(assistant_message),
        transcript=transcript,
    )
