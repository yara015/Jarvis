# Jarvis — architecture and workflow

Single source of truth for how the Jarvis assistant is structured: frontend, backend, external services, chat pipeline, LLM routing, tools, data model, and configuration.

---

## 1. Product overview

- **Jarvis** is a voice/text assistant with **authenticated users**, **persisted chat sessions**, and **tool-backed answers** (weather, geopolitics/news).
- **Stack**
  - **Frontend**: React + Vite (`frontend/`)
  - **Backend**: FastAPI + SQLAlchemy + PostgreSQL (`backend/app/`)
  - **LLM**: Local **Ollama** (routing + natural-language rephrasing)
  - **Tools**: **OpenWeatherMap**, **NewsAPI**
  - **Server STT** (optional): OpenAI **Whisper** (`openai-whisper`) when the client uploads audio
- **Browser**: **Web Speech API** can fill the text box; **Speech Synthesis** reads assistant replies (`frontend/src/pages/Home.tsx`).

---

## 2. System context

```mermaid
flowchart LR
  subgraph client [Browser]
    UI[React Home]
    STT[Web Speech API]
    TTS[Speech Synthesis]
  end
  subgraph backend [FastAPI backend]
    API[API v1]
    LLM[LLMService]
    Conv[ConversationService]
  end
  subgraph external [External]
    PG[(PostgreSQL)]
    Ollama[Ollama LLM]
    OWM[OpenWeatherMap]
    News[NewsAPI]
    Whisper[Whisper local]
  end
  UI --> API
  STT --> UI
  UI --> TTS
  API --> Conv
  API --> LLM
  Conv --> PG
  LLM --> Ollama
  LLM --> OWM
  LLM --> News
  API --> Whisper
```

---

## 3. Repository layout

| Area | Path | Role |
|------|------|------|
| API entry | `backend/app/main.py` | FastAPI app, CORS (`localhost:5173`), HTTP request logging middleware, lifespan → `create_all` + `setup_logging()` |
| Routes | `backend/app/api/v1/__init__.py` | Mounts `/auth`, `/chat`, `/users` under `/api/v1` |
| Config | `backend/app/core/config.py` | Pydantic settings: DB, JWT, Ollama, weather, news, logging |
| LLM orchestration | `backend/app/services/llm_service.py` | Intent routing, tools, rephrase / fallback |
| Tools | `backend/app/tools/weather.py`, `backend/app/tools/geopolitics.py` | OpenWeatherMap, NewsAPI `/v2/everything` |
| Chat persistence | `backend/app/services/conversation_service.py` | Sessions + messages |
| Transcription | `backend/app/services/transcription_service.py` | Whisper `base` model |
| Logging | `backend/app/core/logging_config.py` | Central logging setup |
| Frontend API | `frontend/src/api/client.ts` | JWT in `localStorage`, `FormData` for chat |
| Main UI | `frontend/src/pages/Home.tsx` | Session load, send text, mic + TTS |

---

## 4. API surface (v1)

Base path: **`/api/v1`**. Unless noted, chat routes require **`Authorization: Bearer <access_token>`**.

### Auth

| Method | Path | Body | Response |
|--------|------|------|----------|
| `POST` | `/api/v1/auth/register` | JSON `UserCreate`: `username`, `email`, `employee_id`, `password` | `UserResponse`: `id`, `username`, `email`, `employee_id`, `created_at` |
| `POST` | `/api/v1/auth/signin` | JSON `SignInRequest`: `username`, `password` | `Token`: `access_token`, `token_type` (`bearer`) |

Schemas: `backend/app/schemas/user.py`, `backend/app/schemas/auth.py`.

The frontend stores `access_token` as `jarvis_token` in `localStorage` (`frontend/src/api/client.ts`). OAuth2 dependency uses `tokenUrl=/api/v1/auth/signin` (`backend/app/api/deps.py`).

### Chat

| Method | Path | Notes |
|--------|------|--------|
| `GET` | `/api/v1/chat/sessions` | List conversations for current user |
| `POST` | `/api/v1/chat/sessions` | Form: optional `title` — create session |
| `GET` | `/api/v1/chat/sessions/current` | Get-or-create most recently updated conversation |
| `GET` | `/api/v1/chat/sessions/{conversation_id}` | Single conversation (404 if not owned) |
| `POST` | `/api/v1/chat/message` | Multipart: optional `text`, optional `conversation_id`, optional `audio` file |

### `POST /api/v1/chat/message` — response shape

Returns **`ChatResponse`** (`backend/app/schemas/conversation.py`):

| Field | Type | Description |
|-------|------|-------------|
| `conversation` | `ConversationResponse` | Full session after this turn: `id`, `user_id`, `title`, `created_at`, `updated_at`, `messages[]` |
| `user_message` | `ConversationMessageResponse` | The saved user turn |
| `assistant_message` | `ConversationMessageResponse` | Jarvis turn (what to show / speak) |
| `transcript` | `string \| null` | Server-side Whisper output when `audio` was sent; else `null` |

**`ConversationMessageResponse`**: `id`, `role` (`user` \| `jarvis`), `content`, `transcript`, `audio_path`, `tool_metadata`, `created_at`.

Assistant messages may include **`tool_metadata`**: `tool_used`, `tool_payload`, `tool_result` (raw tool output for debugging or UI).

### Health (no auth)

| Method | Path | Response |
|--------|------|----------|
| `GET` | `/health` | `{"status": "ok"}` |

### Users

`backend/app/api/v1/endpoints/users.py` — user CRUD under `/api/v1/users` (see router for details).

---

## 5. End-to-end chat workflow

```mermaid
sequenceDiagram
  participant U as User
  participant FE as React Home
  participant API as POST chat/message
  participant TS as TranscriptionService
  participant CS as ConversationService
  participant LLM as LLMService
  participant DB as PostgreSQL

  U->>FE: text or audio
  FE->>API: FormData plus Bearer
  alt audio present
    API->>TS: temp file
    TS-->>API: transcript
  end
  API->>CS: add_message user
  CS->>DB: insert user message
  API->>LLM: respond(user_text)
  LLM-->>API: reply, tool_used, tool_result
  API->>CS: add_message jarvis plus tool_metadata
  CS->>DB: insert assistant message
  API-->>FE: ChatResponse plus full conversation
  FE->>U: TTS assistant content
```

**Implementation**: `backend/app/api/v1/endpoints/chat.py`.

### Important limitation

**`LLMService.respond(user_text)` is stateless** with respect to conversation history: it only receives the **current** user utterance. Earlier turns are stored in PostgreSQL but **not** passed into Ollama as context. Multi-turn “memory” for the model would require a future change (e.g. pass recent messages into the chat API).

---

## 6. LLM and tool architecture

```mermaid
flowchart TD
  A[user_text] --> B[_route_with_llm]
  B --> C{tool}
  C -->|weather_recommendation| W[weather_recommendation]
  W --> WR[_rephrase_weather]
  C -->|geopolitics_updates| G[geopolitics_insights NewsAPI]
  G --> BR[_geopolitics_brief_for_llm]
  BR --> RG[_rephrase_geopolitics]
  G -->|fail or empty| FB[_geopolitics_llm_fallback]
  C -->|none| GR[_general_reply]
  WR --> R[reply string]
  RG --> R
  FB --> R
  GR --> R
```

### Routing (`llm_service.py`)

1. **Ollama** `POST {ollama_base_url}/api/chat` with JSON-shaped intent: `tool`, `location`, `topic`, `region`, `needs_clarification`; **`temperature=0`** for routing; optional **`format: json`**.
2. On parse failure or refusal-like text, **`_route_from_keywords`** infers tool from keywords.
3. **`_merge_routes`** combines LLM output with keyword fallback (e.g. fill `location` for weather).

### Weather tool

- **`weather_recommendation(location)`** → OpenWeatherMap (`backend/app/tools/weather.py`).
- Summary string → **`_rephrase_weather`** for voice-friendly text.
- If location is missing, API returns a clarification string (“Which city…”) without calling the weather API.

### Geopolitics tool

- **`geopolitics_insights(topic, region)`** → NewsAPI `/v2/everything` (`backend/app/tools/geopolitics.py`).
- Query construction: `(topic) AND (region)` when both provided; defaults when omitted.
- **Post-routing fixes** (same file / service):
  - **`_heuristic_war_country_query`**: e.g. “Did India enter war?” → `topic=war`, `region=India`.
  - **`_normalize_geopolitics_route`**: corrects country-in-`topic` + continent-in-`region` when the user text implies war/conflict.
- On success: structured articles → **`_geopolitics_brief_for_llm`** (dedupe, light relevance) → **`_rephrase_geopolitics`** for natural TTS-friendly speech; fallback paths if the model echoes internal labels.
- On failure or empty articles: **`_geopolitics_llm_fallback`** (no live headlines; careful generic framing).

### General chat

- **`_general_reply`**: Ollama without tools when `tool` is `none`.

---

## 7. Data model

- **User** — created via registration; see models under `backend/app/models/` and Alembic `backend/alembic/versions/`.
- **`Conversation`** (`backend/app/models/conversation.py`): `id`, `user_id`, `title`, `created_at`, `updated_at`; one-to-many **messages**.
- **`ConversationMessage`**: `conversation_id`, `role` (`user` \| `jarvis`), `content`, optional `transcript`, optional `audio_path`, **`tool_metadata`** mapped to DB column **`metadata`** (JSONB).

---

## 8. Configuration and secrets

Loaded from **`.env`** via Pydantic (`backend/app/core/config.py`). Field names are case-insensitive.

| Concern | Settings (examples) | Notes |
|---------|---------------------|--------|
| Database | `db_name`, `db_user`, `db_password`, `db_host`, `db_port` | Builds `database_url` |
| JWT | `jwt_secret_key`, `jwt_algorithm`, `access_token_expire_minutes` | Change secret in production |
| Ollama | `ollama_base_url`, `ollama_model` | Default `http://localhost:11434`, e.g. `llama3.1:8b` |
| Weather | `weather_api_key`, `weather_api_base_url` | Key is **stripped** of whitespace |
| News | `news_api_key`, `news_api_base_url` | Key stripped; default base `https://newsapi.org/v2` |
| Logging | `log_level`, `log_file` | Empty `log_file` → console only |

**Security**: Do not commit real API keys or production JWT secrets.

---

## 9. Frontend behavior

**`frontend/src/pages/Home.tsx`**

- On mount: **`GET /api/v1/chat/sessions/current`** → sets `conversationId` and loads `messages`.
- Send: **`POST /api/v1/chat/message`** with `FormData` (`text`, optional `conversation_id`).
- **Web Speech API** (if available): fills the input field (browser STT); distinct from server Whisper on uploaded audio.
- **TTS**: `window.speechSynthesis.speak` on `assistant_message.content`.

**`frontend/vite.config.ts`**

- Dev server port **5173**.
- **`/api` → `http://localhost:8000`** proxy so the browser calls `/api/v1/...` on the same origin.

**CORS** on the backend allows `http://localhost:5173` and `http://127.0.0.1:5173` (`backend/app/main.py`).

---

## 10. Operations

- **Backend**: From `backend/`, run e.g. `python run.py` (or `uvicorn` as configured); ensure PostgreSQL matches `.env`.
- **Frontend**: From `frontend/`, `npm run dev` (Vite on 5173).
- **Ollama**: Run the daemon locally; pull the configured model.
- **Migrations**: `alembic` under `backend/alembic/` (see `alembic/README`).
- **Health check**: `GET /health`.

---

## 11. Known gaps and extension ideas

| Gap | Idea |
|-----|------|
| No chat history in `LLMService.respond` | Pass last *N* messages into Ollama for context-aware replies |
| Router fragility | Stricter JSON mode, tests, or a small dedicated classifier model |
| New capabilities | Add `app/tools/<name>.py`, extend router schema and branches in `llm_service.py` |
| Transcription | Whisper model size / GPU; or swap for cloud STT |

---

## Related files (quick index)

- `backend/app/main.py` — app factory, middleware, lifespan
- `backend/app/api/v1/endpoints/chat.py` — chat HTTP layer
- `backend/app/services/llm_service.py` — routing + tools + rephrase
- `backend/app/schemas/conversation.py` — `ChatResponse`, message schemas
- `frontend/src/api/client.ts` — HTTP client + token storage
