"""Local speech-to-text helper."""

import logging
from pathlib import Path


logger = logging.getLogger(__name__)


class TranscriptionService:
    """Best-effort local transcription using Whisper."""

    _model = None

    @classmethod
    def _load_model(cls):
        if cls._model is not None:
            return cls._model
        try:
            import whisper  # type: ignore
        except ImportError as exc:  # pragma: no cover - runtime dependency
            logger.exception("whisper_import_failed")
            raise RuntimeError(
                "Whisper is not installed. Add the transcription dependency and reinstall."
            ) from exc
        logger.info("whisper_loading_model | model=base")
        cls._model = whisper.load_model("base")
        return cls._model

    @classmethod
    def transcribe(cls, audio_path: str) -> str:
        path = Path(audio_path)
        if not path.exists():
            logger.error("transcribe_file_not_found | path=%s", audio_path)
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        model = cls._load_model()
        logger.debug("transcribe_start | path=%s", audio_path)
        result = model.transcribe(str(path))
        text = (result.get("text") or "").strip()
        logger.info("transcribe_ok | path=%s text_len=%s", audio_path, len(text))
        return text
