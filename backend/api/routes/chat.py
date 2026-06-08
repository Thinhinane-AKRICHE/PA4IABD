"""
Routes pour le chat avec l'agent IA
"""
import json
import asyncio
import threading
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from psycopg.types.json import Json

from models.chat import ChatRequest, ChatResponse, NewConversationResponse
from api.dependencies import get_agent, get_db_connection
from api.routes.auth import get_current_user

router = APIRouter(prefix="/chat", tags=["Chat"])


def _save_conversation_turn(user_id, thread_id, user_message, ai_response, tools_used):
    """
    Enregistre un échange (message utilisateur + réponse IA) dans la base,
    pour l'historique d'affichage. N'interrompt PAS le chat en cas d'échec.
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Crée la conversation si elle n'existe pas (titre = 1er message),
                # sinon met juste à jour la date de dernière activité.
                cur.execute(
                    """
                    INSERT INTO conversations (user_id, thread_id, titre)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (thread_id) DO UPDATE SET updated_at = NOW()
                    """,
                    (user_id, thread_id, user_message[:60]),
                )
                # Message utilisateur
                cur.execute(
                    """
                    INSERT INTO conversation_messages (thread_id, role, content, tools_used)
                    VALUES (%s, 'user', %s, NULL)
                    """,
                    (thread_id, user_message),
                )
                # Réponse de l'IA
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
    current_user: dict = Depends(get_current_user),  # 🔒 JWT validation
    agent=Depends(get_agent),
):
    """
    Endpoint principal pour discuter avec l'agent IA (réponse complète).
    Le profil utilisateur est chargé automatiquement par l'agent.
    """
    try:
        user_id = current_user["user_id"]

        result = agent.chat(
            message=request.message,
            user_id=user_id,
            thread_id=request.thread_id,
            provider=request.provider,  # ← choix du modèle (openai par défaut)
        )

        _save_conversation_turn(
            user_id=user_id,
            thread_id=result["thread_id"],
            user_message=request.message,
            ai_response=result["response"],
            tools_used=result.get("tools_used", []),
        )

        return ChatResponse(
            response=result["response"],
            thread_id=result["thread_id"],
            tools_used=result.get("tools_used", []),
            user_id=user_id,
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
    current_user: dict = Depends(get_current_user),  # 🔒 JWT validation
    agent=Depends(get_agent),
):
    """
    Endpoint STREAMING (SSE) : renvoie la réponse token par token, SANS buffering.

    L'agent (synchrone, avec PostgresSaver) tourne dans un thread séparé et "pousse"
    chaque événement dans une file asyncio. Le générateur ASYNC lit la file et émet
    immédiatement chaque morceau → le navigateur reçoit les tokens au fur et à mesure.

    Format des lignes SSE : `data: {json}\\n\\n`, avec un champ "type" :
      - "token" : {"type":"token","content":"..."}
      - "done"  : {"type":"done","thread_id":...,"tools_used":[...]}
      - "error" : {"type":"error","detail":"..."}
    """
    user_id = current_user["user_id"]
    user_message = request.message
    incoming_thread = request.thread_id
    incoming_provider = request.provider  # ← choix du modèle (openai par défaut)

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    state = {"full_text": "", "thread_id": incoming_thread, "tools_used": []}

    # ── Thread producteur : exécute l'agent synchrone et pousse les événements ──
    def producer():
        try:
            for ev in agent.chat_stream(
                message=user_message,
                user_id=user_id,
                thread_id=incoming_thread,
                provider=incoming_provider,  # ← on transmet le choix à l'agent
            ):
                etype = ev.get("type")
                if etype == "token":
                    state["full_text"] += ev.get("content", "")
                elif etype == "done":
                    state["thread_id"] = ev.get("thread_id", state["thread_id"])
                    state["tools_used"] = ev.get("tools_used", [])
                # Pousser l'événement vers la file (thread-safe via la boucle)
                loop.call_soon_threadsafe(queue.put_nowait, ev)
        except Exception as e:
            print(f"❌ Erreur producteur /chat/stream: {e}")
            loop.call_soon_threadsafe(
                queue.put_nowait, {"type": "error", "detail": str(e)}
            )
        finally:
            # Sentinelle de fin
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=producer, daemon=True).start()

    # ── Générateur ASYNC : lit la file et émet le SSE immédiatement ──
    async def event_generator():
        while True:
            ev = await queue.get()
            if ev is None:  # fin
                break

            etype = ev.get("type")
            if etype == "token":
                yield "data: " + json.dumps(
                    {"type": "token", "content": ev.get("content", "")},
                    ensure_ascii=False,
                ) + "\n\n"
            elif etype == "done":
                yield "data: " + json.dumps(
                    {"type": "done", "thread_id": ev.get("thread_id"),
                     "tools_used": ev.get("tools_used", [])},
                    ensure_ascii=False,
                ) + "\n\n"
            elif etype == "error":
                yield "data: " + json.dumps(
                    {"type": "error", "detail": ev.get("detail", "Erreur")},
                    ensure_ascii=False,
                ) + "\n\n"

        # Sauvegarde de l'historique APRÈS le streaming (dans un thread → ne bloque pas)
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
    """
    Crée une nouvelle conversation (génère un thread_id unique).
    La conversation n'apparaît dans l'historique qu'au premier message.
    """
    import uuid

    user_id = current_user["user_id"]
    thread_id = f"user-{user_id}-{uuid.uuid4().hex[:8]}"

    return NewConversationResponse(
        thread_id=thread_id,
        message="Nouvelle conversation créée",
    )


@router.get("/conversations")
async def list_conversations(current_user: dict = Depends(get_current_user)):
    """
    Liste les conversations de l'utilisateur connecté, de la plus récente à la plus ancienne.
    """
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
    """
    Récupère les messages d'une conversation.
    Vérifie que la conversation appartient bien à l'utilisateur connecté.
    """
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
    """
    Supprime une conversation et tous ses messages.
    Vérifie que la conversation appartient bien à l'utilisateur connecté.
    """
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