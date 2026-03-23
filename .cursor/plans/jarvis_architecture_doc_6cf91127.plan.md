---
name: Jarvis Architecture Doc
overview: "Add a single source-of-truth markdown document (recommended path: `docs/ARCHITECTURE.md`) that describes Jarvis’s two-tier app (React + FastAPI), external services, chat/LLM/tool pipeline, data model, and configuration—matching the current codebase."
todos:
  - id: add-arch-md
    content: "Create docs/ARCHITECTURE.md with sections: overview, diagrams, API, workflows, LLM/tools, data model, env, ops, limitations"
    status: completed
  - id: readme-link
    content: "Optional: add README link to docs/ARCHITECTURE.md"
    status: completed
isProject: false
---

# Jarvis — architecture and workflow documentation

## Deliverable

After you approve this plan, create `**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**` (repo root `jarvis/`) containing the sections below. Optionally add a one-line pointer in `**[README.md](README.md)**` if one exists.

---

## 1. Product overview

- **Jarvis**: voice/text assistant with authenticated users, persisted chat sessions, and tool-backed answers (weather, geopolitics/news).
- **Stack**: **React + Vite** frontend (`[frontend/](frontend/)`), **FastAPI + SQLAlchemy + PostgreSQL** backend (`[backend/app/](backend/app/)`), **local Ollama** for routing and rephrasing, **OpenWeatherMap** and **NewsAPI** for tools, optional **OpenAI Whisper** (`openai-whisper`) for server-side audio transcription.

---

## 2. System context (high level)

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


| Area              | Path                                                                                                                                   | Role                                                                                             |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| API entry         | `[backend/app/main.py](backend/app/main.py)`                                                                                           | FastAPI app, CORS (`localhost:5173`), request logging middleware, lifespan → DB tables + logging |
| Routes            | `[backend/app/api/v1/__init__.py](backend/app/api/v1/__init__.py)`                                                                     | Mounts `/auth`, `/chat`, `/users` under `/api/v1`                                                |
| Config            | `[backend/app/core/config.py](backend/app/core/config.py)`                                                                             | Pydantic settings: DB, JWT, Ollama, weather, news, logging                                       |
| LLM orchestration | `[backend/app/services/llm_service.py](backend/app/services/llm_service.py)`                                                           | Intent routing, tools, rephrase/fallback                                                         |
| Tools             | `[backend/app/tools/weather.py](backend/app/tools/weather.py)`, `[backend/app/tools/geopolitics.py](backend/app/tools/geopolitics.py)` | OpenWeatherMap, NewsAPI `/everything`                                                            |
| Chat persistence  | `[backend/app/services/conversation_service.py](backend/app/services/conversation_service.py)`                                         | Sessions + messages                                                                              |
| Transcription     | `[backend/app/services/transcription_service.py](backend/app/services/transcription_service.py)`                                       | Whisper `base` model                                                                             |
| Frontend API      | `[frontend/src/api/client.ts](frontend/src/api/client.ts)`                                                                             | JWT in `localStorage`, `FormData` chat                                                           |
| Main UI           | `[frontend/src/pages/Home.tsx](frontend/src/pages/Home.tsx)`                                                                           | Session load, text send, optional mic + TTS                                                      |


---

## 4. API surface (v1)

Document these for operators/integrators:

- `**POST /api/v1/auth/register**` — JSON body (see `[UserCreate](backend/app/schemas/user.py)`); returns user.
- `**POST /api/v1/auth/signin**` — OAuth2-style bearer token in response (`[Token](backend/app/schemas/auth.py)`); frontend stores as `jarvis_token`.
- `**GET /api/v1/chat/sessions/current**` — Bearer required; get-or-create latest conversation for user.
- `**POST /api/v1/chat/message**` — Bearer required; `multipart/form-data`: optional `text`, optional `conversation_id`, optional `audio` file → transcribe if present, then LLM pipeline.
- `**GET /health**` — No auth.

Auth dependency: `[get_current_user](backend/app/api/deps.py)` via `OAuth2PasswordBearer` (`tokenUrl=/api/v1/auth/signin`).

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
  FE->>API: FormData + Bearer
  alt audio present
    API->>TS: temp file
    TS-->>API: transcript
  end
  API->>CS: add_message user
  CS->>DB: insert user message
  API->>LLM: respond(user_text)
  LLM-->>API: reply, tool_used, tool_result
  API->>CS: add_message jarvis + tool_metadata
  CS->>DB: insert assistant message
  API-->>FE: ChatResponse + full conversation
  FE->>U: TTS assistant content
```



**Important nuance**: `[LLMService.respond](backend/app/services/llm_service.py)` is **stateless** with respect to conversation history—it receives only the **current** user utterance. Persistence is per-message; multi-turn “memory” for the model is not implemented in the service layer today (document as current limitation / future work).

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



**Routing** (`[llm_service.py](backend/app/services/llm_service.py)`):

1. **Ollama** `/api/chat` with JSON schema intent (`tool`, `location`, `topic`, `region`, `needs_clarification`); `temperature=0` for routing.
2. **Keyword fallback** if refusal/bad JSON (`[_route_from_keywords](backend/app/services/llm_service.py)`).
3. **Merge** LLM + keyword routes (`[_merge_routes](backend/app/services/llm_service.py)`).

**Geopolitics post-processing** (document explicitly):

- **Heuristic** `[_heuristic_war_country_query](backend/app/services/llm_service.py)`: e.g. “Did India enter war?” → `topic=war`, `region=India`.
- **Normalize** `[_normalize_geopolitics_route](backend/app/services/llm_service.py)`: fixes country-in-topic + continent-in-region when user text implies war/conflict.
- **NewsAPI query** built in `[geopolitics.py](backend/app/tools/geopolitics.py)`: `(topic) AND (region)` when both set; default broad query when empty.
- **Briefing → voice-friendly answer**: dedupe, relevance hints, rephrase prompt; fallback spoken summary if model echoes internal labels.

**Weather**: `[weather.py](backend/app/tools/weather.py)` uses OpenWeatherMap; result formatted and rephrased by Ollama.

---

## 7. Data model

- **Users** — registered via `UserService` / Alembic migrations (see `[backend/alembic/versions/](backend/alembic/versions/)`).
- **Conversation** — `[Conversation](backend/app/models/conversation.py)`: `user_id`, `title`, timestamps.
- **ConversationMessage** — `role` (`user` | `jarvis`), `content`, optional `transcript`, `tool_metadata` stored in JSONB column mapped as `metadata` in ORM (`[tool_metadata](backend/app/models/conversation.py)`).

---

## 8. Configuration and secrets

Document env vars from `[config.py](backend/app/core/config.py)`:

- **Database**: `DB_`* or equivalent env names (Pydantic reads `.env`).
- **JWT**: `JWT_SECRET_KEY`, expiry, algorithm.
- **Ollama**: `OLLAMA_BASE_URL`, `OLLAMA_MODEL`.
- **Weather**: `WEATHER_API_KEY` (stripped by validator).
- **News**: `NEWS_API_KEY`, optional `NEWS_API_BASE_URL`.
- **Logging**: `LOG_LEVEL`, optional `LOG_FILE`.

**Security note for the doc**: rotate defaults in production; never commit real keys.

---

## 9. Frontend behavior (`[Home.tsx](frontend/src/pages/Home.tsx)`)

- Loads `**/chat/sessions/current`** on mount; displays `messages`.
- Sends `**/chat/message`** with text; optional **Web Speech API** fills the input (browser STT is separate from server Whisper).
- **TTS**: `speechSynthesis` on assistant reply.
- **Proxy**: Vite typically proxies `/api` → backend (see `[frontend/vite.config.ts](frontend/vite.config.ts)` if present).

---

## 10. Operations

- **Run backend**: e.g. `python run.py` from `[backend/](backend/)` (as in your setup); requires PostgreSQL and (for full features) Ollama + API keys.
- **Migrations**: Alembic under `[backend/alembic/](backend/alembic/)`.
- **Health**: `GET /health`.

---

## 11. Known gaps / extension ideas (optional section in the doc)

- No conversation history passed into `LLMService.respond` (single-turn from model’s perspective).
- Router/tool extraction remains heuristic + LLM-dependent; more tools would extend the same pattern in `llm_service` + `app/tools/`.

---

## Implementation step (after approval)

1. Add `[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)` with the content above, expanded with exact endpoint request/response references to `[schemas/conversation.py](backend/app/schemas/conversation.py)` (`ChatResponse`, etc.).
2. (Optional) Link from root README.

