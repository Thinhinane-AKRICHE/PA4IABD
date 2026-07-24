"""
db_utils.py — Utilitaire réseau partagé pour les connexions PostgreSQL (Neon)
"""
import socket
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode


def force_ipv4_conninfo(database_url: str) -> str:
    """
    Force la connexion PostgreSQL à utiliser une adresse IPv4, en résolvant
    le hostname nous-mêmes (AF_INET uniquement) et en l'injectant via le
    paramètre 'hostaddr' de libpq. Le paramètre 'host' original est conservé
    pour la validation TLS/SNI (nécessaire avec sslmode=require côté Neon).

    'channel_binding' est assoupli de 'require' à 'prefer' : la connexion
    reste chiffrée (sslmode=require inchangé), mais l'exigence stricte de
    liaison de canal SCRAM — qui peut échouer quand on bypass la résolution
    DNS normale de Neon (endpoint pooler routé par SNI) — n'est plus
    bloquante si elle n'est pas disponible sur ce chemin réseau précis.
    """
    parsed = urlparse(database_url)
    hostname = parsed.hostname
    port = parsed.port or 5432

    infos = socket.getaddrinfo(hostname, port, socket.AF_INET, socket.SOCK_STREAM)
    ipv4_addr = infos[0][4][0]

    query = dict(parse_qsl(parsed.query))
    query["hostaddr"] = ipv4_addr
    if query.get("channel_binding") == "require":
        query["channel_binding"] = "prefer"

    new_query = urlencode(query)
    return urlunparse(parsed._replace(query=new_query))