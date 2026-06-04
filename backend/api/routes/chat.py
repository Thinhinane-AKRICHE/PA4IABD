"""
Routes pour le chat avec l'agent IA
"""
from fastapi import APIRouter, HTTPException, Depends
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
    Endpoint principal pour discuter avec l'agent IA.
    Le profil utilisateur est chargé automatiquement par l'agent.
    """
    try:
        user_id = current_user["user_id"]

        result = agent.chat(
            message=request.message,
            user_id=user_id,
            thread_id=request.thread_id,
        )

        # Sauvegarde de l'échange pour l'historique (ne bloque pas la réponse)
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

    # Sécurité : le thread doit appartenir à cet utilisateur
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