"""
Routes pour le chat avec l'agent IA
"""
import re
import json
import asyncio
import threading
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from psycopg.types.json import Json

from models.chat import ChatRequest, ChatResponse, NewConversationResponse
from api.dependencies import get_agent, get_db_connection
from api.routes.auth import get_current_user
from tools.hotels import reverse_geocode_label
from tools.geo_context import set_user_location

router = APIRouter(prefix="/chat", tags=["Chat"])


# Formulations de proximité (avec ET sans accents) remplacées par le lieu réel
# quand une position est partagée. On inclut les variantes sans accent car les
# utilisateurs tapent souvent « a proximite », « pres de moi ».
LOCATION_PATTERNS = re.compile(
    r"(près de moi|pres de moi|autour de moi|à proximité|a proximite|à proximite|"
    r"près d'ici|pres d'ici|ma position|near me|nearby|around me|close to me|"
    r"dans le coin|par ici)",
    re.IGNORECASE,
)


def _apply_user_location(message: str, location) -> str:
    """
    Si une position GPS est fournie ET que le message contient une formulation
    de proximité ('près de moi', 'a proximité'...), on reverse-géocode la position
    en libellé ('Nation, Paris 12') et on REMPLACE la formulation par 'à <lieu>'.

    Si le message ne contient PAS de formulation de proximité (ex: 'un resto à Rome'),
    on ne touche à rien : l'utilisateur a nommé un lieu explicite, on ne l'écrase pas
    avec sa position.

    IMPORTANT : ce texte reverse-géocodé sert uniquement à donner un lieu lisible
    au LLM quand l'utilisateur n'en a mentionné aucun. Il ne sert PLUS de source de
    vérité pour le biais de recherche géographique — celui-ci vient directement des
    coordonnées GPS via le contextvar (voir set_user_location ci-dessous), pour ne
    pas dépendre de ce que le LLM choisit de recopier comme paramètre `location`
    quand le message contient plusieurs mentions de lieu (ex: un lieu tapé par
    l'utilisateur + 'à proximité' substitué juste après).
    """
    if location is None:
        return message

    # Pas de formulation de proximité → on laisse le message tel quel
    if not LOCATION_PATTERNS.search(message):
        return message

    label = reverse_geocode_label(location.lat, location.lon)
    print(f"[GEO] location=({location.lat},{location.lon}) label={label!r}")

    if not label:
        return message

    return LOCATION_PATTERNS.sub(f"à {label}", message)


def _save_conversation_turn(user_id, thread_id, user_message, ai_response, tools_used):
    """
    Enregistre un échange (message utilisateur + réponse IA) dans la base,
    pour l'historique d'affichage. N'interrompt PAS le chat en cas d'échec.
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO conversations (user_id, thread_id, titre)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (thread_id) DO UPDATE SET updated_at = NOW()
                    """,
                    (user_id, thread_id, user_message[:60]),
                )
                cur.execute(
                    """
                    INSERT INTO conversation_messages (thread_id, role, content, tools_used)
                    VALUES (%s, 'user', %s, NULL)
                    """,
                    (thread_id, user_message),
                )
                cur.execute(
                    """
                    INSERT INTO conversation_messages (thread_id, role, content, tools_used)
                    VALUES (%s, 'ai', %s, %s)
                    """,
                    (thread_id, ai_response, Json(tools_used) if tools_used else None),
                )
    except Exception as e:
        print(f"⚠️ Échec sauvegarde historique (chat continue normalement): {e}")


@router.post("/", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: dict = Depends(get_current_user),
    agent=Depends(get_agent),
):
    """
    Endpoint principal pour discuter avec l'agent IA (réponse complète).
    Le profil utilisateur est chargé automatiquement par l'agent.
    """
    try:
        user_id = current_user["user_id"]

        user_message = _apply_user_location(request.message, request.location)

        # Position GPS réelle disponible aux tools (restaurants, hôtels...) via
        # contextvar, indépendamment de ce que le LLM choisit de mettre dans le
        # paramètre `location` du tool. Endpoint non-streamé = coroutine simple,
        # le set() ici est visible dans tout le reste du traitement de CETTE requête.
        if request.location:
            set_user_location(request.location.lat, request.location.lon)
        else:
            set_user_location(None, None)

        result = agent.chat(
            message=user_message,
            user_id=user_id,
            thread_id=request.thread_id,
            provider=request.provider,
        )

        _save_conversation_turn(
            user_id=user_id,
            thread_id=result["thread_id"],
            user_message=user_message,
            ai_response=result["response"],
            tools_used=result.get("tools_used", []),
        )

        return ChatResponse(
            response=result["response"],
            thread_id=result["thread_id"],
            tools_used=result.get("tools_used", []),
            user_id=user_id,
            ask_type=result.get("ask_type"),
        )

    except Exception as e:
        print(f"❌ Erreur dans /chat/: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Erreur lors du traitement du message: {str(e)}",
        )


@router.post("/stream")
async def chat_stream(
    request: ChatRequest,
    current_user: dict = Depends(get_current_user),
    agent=Depends(get_agent),
):
    """
    Endpoint STREAMING (SSE) : renvoie la réponse token par token, SANS buffering.
    """
    user_id = current_user["user_id"]
    user_message = _apply_user_location(request.message, request.location)
    incoming_thread = request.thread_id
    incoming_provider = request.provider
    incoming_location = request.location

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    state = {"full_text": "", "thread_id": incoming_thread, "tools_used": []}

    def producer():
        # IMPORTANT : ce code tourne dans un thread Python "classique" (threading.Thread),
        # pas dans une Task asyncio — il ne hérite donc PAS automatiquement du contexte
        # (contextvars) de la coroutine appelante. On doit fixer la position GPS ICI,
        # dans ce thread, sinon get_user_location() renverrait toujours None côté agent.
        if incoming_location:
            set_user_location(incoming_location.lat, incoming_location.lon)
        else:
            set_user_location(None, None)

        try:
            for ev in agent.chat_stream(
                message=user_message,
                user_id=user_id,
                thread_id=incoming_thread,
                provider=incoming_provider,
            ):
                etype = ev.get("type")
                if etype == "token":
                    state["full_text"] += ev.get("content", "")
                elif etype == "done":
                    state["thread_id"] = ev.get("thread_id", state["thread_id"])
                    state["tools_used"] = ev.get("tools_used", [])
                loop.call_soon_threadsafe(queue.put_nowait, ev)
        except Exception as e:
            print(f"❌ Erreur producteur /chat/stream: {e}")
            loop.call_soon_threadsafe(
                queue.put_nowait, {"type": "error", "detail": str(e)}
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=producer, daemon=True).start()

    async def event_generator():
        while True:
            ev = await queue.get()
            if ev is None:
                break

            etype = ev.get("type")
            if etype == "token":
                yield "data: " + json.dumps(
                    {"type": "token", "content": ev.get("content", "")},
                    ensure_ascii=False,
                ) + "\n\n"
            elif etype == "done":
                yield "data: " + json.dumps(
                    {
                        "type": "done",
                        "thread_id": ev.get("thread_id"),
                        "tools_used": ev.get("tools_used", []),
                        "ask_type": ev.get("ask_type"),
                    },
                    ensure_ascii=False,
                ) + "\n\n"
            elif etype == "error":
                yield "data: " + json.dumps(
                    {"type": "error", "detail": ev.get("detail", "Erreur")},
                    ensure_ascii=False,
                ) + "\n\n"

        if state["thread_id"] and state["full_text"]:
            try:
                await asyncio.to_thread(
                    _save_conversation_turn,
                    user_id,
                    state["thread_id"],
                    user_message,
                    state["full_text"],
                    state["tools_used"],
                )
            except Exception as e:
                print(f"⚠️ Échec sauvegarde historique (stream): {e}")

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/new", response_model=NewConversationResponse)
async def new_conversation(current_user: dict = Depends(get_current_user)):
    import uuid
    user_id = current_user["user_id"]
    thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"
    return NewConversationResponse(
        thread_id=thread_id,
        message="Nouvelle conversation créée",
    )


@router.get("/conversations")
async def list_conversations(current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT thread_id, titre, updated_at
                    FROM conversations
                    WHERE user_id = %s
                    ORDER BY updated_at DESC
                    """,
                    (user_id,),
                )
                rows = cur.fetchall()

        return {
            "conversations": [
                {
                    "thread_id": r[0],
                    "titre": r[1] or "Nouvelle conversation",
                    "updated_at": r[2].isoformat() if r[2] else None,
                }
                for r in rows
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur liste conversations: {str(e)}")


@router.get("/history/{thread_id}")
async def get_conversation_history(
    thread_id: str,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    if not thread_id.startswith(f"user-{user_id}-"):
        raise HTTPException(
            status_code=403,
            detail="Accès refusé : cette conversation ne vous appartient pas",
        )

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT role, content, tools_used, created_at
                    FROM conversation_messages
                    WHERE thread_id = %s
                    ORDER BY created_at ASC, id ASC
                    """,
                    (thread_id,),
                )
                rows = cur.fetchall()

        return {
            "thread_id": thread_id,
            "user_id": user_id,
            "messages": [
                {
                    "role": r[0],
                    "content": r[1],
                    "tools_used": r[2] or [],
                    "timestamp": r[3].isoformat() if r[3] else None,
                }
                for r in rows
            ],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur récupération historique: {str(e)}")


@router.delete("/conversations/{thread_id}")
async def delete_conversation(
    thread_id: str,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    if not thread_id.startswith(f"user-{user_id}-"):
        raise HTTPException(
            status_code=403,
            detail="Accès refusé : cette conversation ne vous appartient pas",
        )

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM conversation_messages WHERE thread_id = %s", (thread_id,))
                cur.execute("DELETE FROM conversations WHERE thread_id = %s AND user_id = %s", (thread_id, user_id))
        return {"deleted": True, "thread_id": thread_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur suppression: {str(e)}")