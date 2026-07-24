FROM python:3.11-slim

WORKDIR /app

# Installer les dépendances système
RUN apt-get update && apt-get install -y \
    gcc \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Préférer IPv4 pour toute résolution DNS dans le conteneur : Neon (Postgres)
# retourne des adresses IPv6 en plus d'IPv4, mais le réseau ECS/Fargate n'a
# pas de route IPv6 sortante ("Network is unreachable"). Cette ligne trie les
# résultats DNS pour privilégier IPv4, sans casser le SNI/routing normal de
# Neon (contrairement à un hostaddr forcé côté code, qui peut échouer selon
# le proxy Neon atteint).
RUN echo "precedence ::ffff:0:0/96  100" >> /etc/gai.conf

# Copier les fichiers de dépendances
COPY requirements.txt .

# Installer les dépendances Python
RUN pip install --no-cache-dir -r requirements.txt

# Copier le reste du code
COPY . .

# Exposer le port
EXPOSE 8000

# Commande de démarrage
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]