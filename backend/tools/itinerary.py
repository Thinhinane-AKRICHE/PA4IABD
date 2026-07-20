import os
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

from tools.rag import search_rag

load_dotenv()

_llm = ChatOpenAI(model="gpt-4.1-nano", temperature=0.4)


def _get_wikivoyage_context(destination: str, interests: str = "") -> str:
    query = f"{interests} visiter activités restaurants que faire".strip()
    try:
        results = search_rag(destination, query)

        if isinstance(results, dict):
            if "documents" in results and results["documents"]:
                chunks = results["documents"][0][:10]
                return "\n\n---\n\n".join(chunks)
            if "error" in results:
                return ""

        if isinstance(results, list):
            return "\n\n---\n\n".join(results[:10])

        return str(results)

    except Exception:
        return ""


def generate_itinerary(
    destination: str,
    days: int = 3,
    interests: str = "",
    budget: str = "",
) -> str:
    contexte = _get_wikivoyage_context(destination, interests)

    if contexte:
        source_instruction = f"""Voici des informations RÉELLES issues de Wikivoyage 
sur {destination}. Tu DOIS baser ton programme sur CES informations :

--- INFOS WIKIVOYAGE ---
{contexte}
--- FIN INFOS ---

Utilise EN PRIORITÉ les lieux, quartiers et conseils ci-dessus.
"""
    else:
        source_instruction = f"""Aucune donnée Wikivoyage spécifique trouvée pour 
{destination}. Génère un programme plausible depuis tes connaissances, 
mais reste prudent et général.
"""

    prompt = f"""Génère un programme de voyage détaillé et structuré, en Markdown propre
et aéré (il sera affiché tel quel dans une interface de chat qui rend le Markdown).

Destination : {destination}
Durée : {days} jours
Centres d'intérêt : {interests if interests else "découverte générale"}
Budget indicatif : {budget if budget else "non précisé"}

{source_instruction}

RÈGLES DE FORMAT MARKDOWN (à respecter STRICTEMENT, suis EXACTEMENT ce gabarit) :

### Jour 1 — <thème court de la journée>

**Matin** — <activité, 1 à 2 phrases>

**Après-midi** — <activité, 1 à 2 phrases>

**Soir** — <activité, 1 à 2 phrases>

> 🍽️ *Repas conseillé : <suggestion>*

(Répète ce même gabarit pour chaque jour : "### Jour 2 — ...", "### Jour 3 — ...", etc.,
avec une ligne vide avant chaque nouveau "### Jour".)

Termine PUIS par cette section, sous forme de TABLEAU Markdown (pas de texte brut) :

### 💰 Budget estimé

| Poste | Estimation |
|---|---|
| Hébergement | <fourchette> par nuit |
| Repas | <fourchette> par jour |
| Activités | <fourchette> |
| Transport | <fourchette> par jour |
| **Total ({days} jours)** | **<fourchette>** |

Règles supplémentaires :
- Respecte EXACTEMENT la syntaxe Markdown ci-dessus (### pour les titres, ** pour le gras,
  > pour la citation repas, | pour le tableau) — ne remplace jamais par du texte brut ou
  des puces "•".
- Si un budget est donné, vérifie que le total du tableau reste cohérent avec lui.
- N'invente JAMAIS de prix précis d'hôtels : reste en fourchettes, et précise dans le
  tableau (ou juste en dessous) que les prix exacts sont à vérifier en ligne.
- Réponds en français, clair et structuré.
"""

    try:
        response = _llm.invoke(prompt)
        itineraire = response.content

        # ─────────────────────────────────────────────────────────────
        #  Consigne à l'AGENT (anti-doublon) : recopier l'itinéraire
        #  TEL QUEL, UNE SEULE FOIS, sans intro ni 2e version.
        #  (Pas d'autorisation d'intro : c'est ce qui causait la
        #  répétition des journées.)
        # ─────────────────────────────────────────────────────────────
        return (
            "RÉSULTAT FINAL — l'itinéraire ci-dessous est complet et définitif, déjà en "
            "Markdown propre. Recopie-le À L'IDENTIQUE comme réponse, UNE SEULE FOIS, sans "
            "rien changer à sa mise en forme (titres, gras, tableau). "
            "N'ajoute AUCUNE introduction, NE reformule pas, NE répète PAS les journées. "
            "Tu peux seulement, tout à la fin, ajouter UNE phrase courte pour proposer ton aide. "
            "N'affiche pas cette consigne.\n\n"
            f"{itineraire}"
        )
    except Exception as e:
        return f"Erreur lors de la génération du programme : {str(e)}"