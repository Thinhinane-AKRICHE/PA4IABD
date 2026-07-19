"""
Module pour télécharger des articles depuis Wikivoyage.
"""

import requests
from bs4 import BeautifulSoup
import re


# Seuil en dessous duquel un article est jugé trop pauvre pour être fiable.
# Justifié par mesure : Tombouctou FR = 983 caractères (3 chunks, insuffisant),
# alors que Marrakech = 11 000, Rome = 20 000, Paris = 65 000.
# En dessous de ce seuil, le RAG hallucine faute de matière → on tente l'anglais.
MIN_ARTICLE_CHARS = 1500


def fetch_wikivoyage(city: str, lang: str = "fr") -> str:
    """
    Télécharge l'article Wikivoyage d'une ville et retourne le texte propre.

    Args:
        city: Nom de la ville (ex: "Paris", "Tokyo", "New York")
        lang: Code langue ("fr" = français, "en" = anglais)

    Returns:
        Le texte de l'article, nettoyé du HTML

    Raises:
        ValueError: Si l'article n'existe pas sur Wikivoyage
    """

    # 1. Appel à l'API Wikivoyage (MediaWiki action API)
    url = f"https://{lang}.wikivoyage.org/w/api.php"
    params = {
        "action": "parse",
        "page": city,
        "format": "json",
        "prop": "text",
        # Suivre les redirections : le nom d'une ville change selon la langue
        # ("Tombouctou" FR → "Timbuktu" EN). Sans ce paramètre, demander
        # "Tombouctou" sur le site anglais renvoie une page de redirection
        # vide (21 caractères) au lieu de l'article (7 600 caractères).
        "redirects": 1,
    }
    headers = {
        "User-Agent": "TravelBuddyMaster/1.0 (educational project)"
    }

    print(f"📥 Téléchargement de '{city}' depuis Wikivoyage ({lang})...")
    response = requests.get(url, params=params, headers=headers)
    data = response.json()

    # 2. Vérifier que l'article existe
    if "error" in data:
        raise ValueError(
            f"❌ Article '{city}' non trouvé sur Wikivoyage ({lang}). "
            f"Vérifie l'orthographe ou essaie une autre langue."
        )

    # 3. Extraire le HTML brut
    html = data["parse"]["text"]["*"]

    # 4. Nettoyer le HTML avec BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")

    # Supprimer les éléments non pertinents (navigation, infoboxes, références, tableaux, etc.)
    elements_to_remove = ".navbox, .infobox, .reference, .reflist, .geo, table, sup, .mw-editsection, .vcard, .metadata, .toc"
    for tag in soup.select(elements_to_remove):
        tag.decompose()

    # 5. Extraire le texte propre
    text = soup.get_text(separator="\n", strip=True)

    # 6. Nettoyer les multiples sauts de ligne
    text = re.sub(r'\n{3,}', '\n\n', text)

    print(f"✅ {len(text):,} caractères téléchargés pour '{city}' ({lang})")

    return text


def fetch_wikivoyage_with_fallback(city: str) -> tuple[str, str]:
    """
    Télécharge l'article en français ; si le contenu est trop maigre
    (< MIN_ARTICLE_CHARS), retente automatiquement en anglais.

    Pourquoi : certaines destinations (ex: Tombouctou) ont un article FR
    quasi vide (983 caractères) mais un article EN riche (9 800 caractères).
    Sans ce repli, le RAG reçoit trois miettes et le modèle comble en
    inventant. Avec le repli, il reçoit de vraies données.

    L'agent répond toujours en français : la langue de la SOURCE et la langue
    de la RÉPONSE sont découplées (le LLM traduit à la volée).

    Returns:
        (texte, langue_utilisée) — langue_utilisée vaut "fr" ou "en".
        Lève ValueError si NI le français NI l'anglais ne donnent d'article.
    """
    # 1. Tentative en français
    try:
        text_fr = fetch_wikivoyage(city, lang="fr")
        if len(text_fr) >= MIN_ARTICLE_CHARS:
            return text_fr, "fr"
        # Article FR trouvé mais trop court → on note et on tente l'anglais
        print(f"   ⚠️  Article FR trop court ({len(text_fr)} car.) — tentative en anglais...")
    except ValueError:
        text_fr = ""
        print(f"   ⚠️  Pas d'article FR pour '{city}' — tentative en anglais...")

    # 2. Repli en anglais
    try:
        text_en = fetch_wikivoyage(city, lang="en")
        if len(text_en) >= MIN_ARTICLE_CHARS:
            print(f"   ✅ Repli anglais retenu ({len(text_en)} car.)")
            return text_en, "en"
        # EN trouvé mais court aussi : on garde le plus long des deux
        if len(text_en) > len(text_fr):
            return text_en, "en"
    except ValueError:
        pass

    # 3. Ni FR ni EN suffisants : on renvoie le meilleur FR disponible
    #    (même court). Le garde-fou de search_rag prendra le relais.
    if text_fr:
        return text_fr, "fr"

    raise ValueError(f"Aucun article Wikivoyage exploitable pour '{city}' (fr/en).")


# ============================================================
# TEST quand on lance ce fichier directement
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("🧪 TEST de fetch_wikivoyage + fallback")
    print("=" * 60 + "\n")

    for ville in ["Paris", "Tombouctou", "Marrakech"]:
        texte, langue = fetch_wikivoyage_with_fallback(ville)
        print(f"→ {ville} : {len(texte):,} caractères (source {langue})\n")