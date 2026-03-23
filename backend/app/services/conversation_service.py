"""Conversation persistence and assistant response logic."""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.conversation import Conversation, ConversationMessage

logger = logging.getLogger(__name__)


class ConversationService:
    """Service layer for conversation sessions."""

    @staticmethod
    def get_conversation(db: Session, conversation_id: int, user_id: int) -> Conversation | None:
        return (
            db.query(Conversation)
            .filter(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .first()
        )

    @staticmethod
    def get_or_create_active_conversation(db: Session, user_id: int) -> Conversation:
        conversation = (
            db.query(Conversation)
            .filter(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
            .first()
        )
        if conversation:
            logger.debug("conversation_get_or_create | found conversation_id=%s", conversation.id)
            return conversation
        conversation = Conversation(user_id=user_id, title="Jarvis Session")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        logger.info("conversation_created | conversation_id=%s user_id=%s", conversation.id, user_id)
        return conversation

    @staticmethod
    def create_conversation(db: Session, user_id: int, title: str | None = None) -> Conversation:
        conversation = Conversation(user_id=user_id, title=title or "Jarvis Session")
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return conversation

    @staticmethod
    def list_conversations(db: Session, user_id: int) -> list[Conversation]:
        return (
            db.query(Conversation)
            .filter(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
            .all()
        )

    @staticmethod
    def get_recent_history(
        db: Session,
        conversation_id: int,
        limit: int = 16,
    ) -> list[dict[str, str]]:
        """
        Return compact recent history for prompt context.
        Oldest-to-newest order, with DB role mapping for LLM chat roles.
        """
        safe_limit = max(1, min(limit, 40))
        rows = (
            db.query(ConversationMessage)
            .filter(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.created_at.desc(), ConversationMessage.id.desc())
            .limit(safe_limit)
            .all()
        )
        rows = list(reversed(rows))
        history: list[dict[str, str]] = []
        for msg in rows:
            role = "assistant" if msg.role == "jarvis" else "user"
            content = (msg.content or "").strip()
            if not content:
                continue
            history.append({"role": role, "content": content})
        return history

    @staticmethod
    def _touch(conversation: Conversation) -> None:
        conversation.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

    @staticmethod
    def add_message(
        db: Session,
        conversation: Conversation,
        role: str,
        content: str,
        transcript: str | None = None,
        audio_path: str | None = None,
        tool_metadata: dict | None = None,
    ) -> ConversationMessage:
        message = ConversationMessage(
            conversation_id=conversation.id,
            role=role,
            content=content,
            transcript=transcript,
            audio_path=audio_path,
            tool_metadata=tool_metadata,
        )
        db.add(message)
        ConversationService._touch(conversation)
        db.commit()
        db.refresh(message)
        logger.debug(
            "message_added | conversation_id=%s role=%s content_len=%s",
            conversation.id,
            role,
            len(content),
        )
        return message

    @staticmethod
    def generate_reply(text: str) -> str:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return "I didn’t catch that. Please say or type something again."
        return f"{cleaned}"
