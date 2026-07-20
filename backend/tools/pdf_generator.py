# tools/pdf_generator.py

import os
import uuid
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

PDF_DIR = "generated_files/pdfs"
os.makedirs(PDF_DIR, exist_ok=True)

# URL publique du backend, utilisée pour construire un lien de téléchargement
# ABSOLU. Le frontend tourne sur une autre origine (localhost:3000) : si on
# renvoie juste le chemin disque relatif ("generated_files/pdfs/xxx.pdf"),
# le lien est résolu par le navigateur contre localhost:3000 → 404.
# En prod/staging, définir PUBLIC_BASE_URL dans le .env du backend.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")


def generate_pdf(title: str, content: str) -> str:
    file_id = uuid.uuid4().hex[:8]
    filename = f"{file_id}.pdf"
    filepath = os.path.join(PDF_DIR, filename)

    doc = SimpleDocTemplate(filepath, pagesize=A4)
    styles = getSampleStyleSheet()

    story = [
        Paragraph(title, styles["Title"]),
        Spacer(1, 20),
    ]

    for line in content.split("\n"):
        if line.strip():
            story.append(Paragraph(line.strip(), styles["BodyText"]))
            story.append(Spacer(1, 10))

    doc.build(story)

    # On renvoie une URL absolue et publique (servie via le StaticFiles mount
    # de main.py), pas le chemin disque local, pour que le lien affiché dans
    # le chat soit directement cliquable/téléchargeable depuis le frontend.
    return f"{PUBLIC_BASE_URL}/{PDF_DIR}/{filename}"