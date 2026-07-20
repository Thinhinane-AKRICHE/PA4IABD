import json

import httpx

OVERPASS_MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]

HEADERS = {
    "User-Agent": "TravelBuddy/1.0 (projet etudiant; contact@example.com)",
    "Accept": "application/json",
}


def fetch_restaurants(city: str, timeout: float = 120.0) -> list[dict]:
    query = f"""
    [out:json][timeout:90];
    area["name"="{city}"]["boundary"="administrative"]->.a;
    (
      node["amenity"="restaurant"](area.a);
      way["amenity"="restaurant"](area.a);
    );
    out center tags;
    """

    last_error = None
    for url in OVERPASS_MIRRORS:
        try:
            resp = httpx.post(url, data={"data": query}, headers=HEADERS, timeout=timeout)
            resp.raise_for_status()
            elements = resp.json().get("elements", [])
            print(f"Miroir utilise : {url}")
            return [normalize(e) for e in elements if e.get("tags", {}).get("name")]
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            print(f"Echec sur {url} : {exc}")
            last_error = exc
            continue

    raise RuntimeError(f"Tous les miroirs Overpass ont echoue. Derniere erreur : {last_error}")


def normalize(element: dict) -> dict:
    tags = element.get("tags", {})
    lat = element.get("lat") or element.get("center", {}).get("lat")
    lon = element.get("lon") or element.get("center", {}).get("lon")

    return {
        "id": f"{element.get('type')}/{element.get('id')}",
        "name": tags.get("name"),
        "cuisine": tags.get("cuisine"),
        "vegetarian": tags.get("diet:vegetarian"),
        "vegan": tags.get("diet:vegan"),
        "halal": tags.get("diet:halal"),
        "street": " ".join(p for p in [tags.get("addr:housenumber"), tags.get("addr:street")] if p),
        "postal_code": tags.get("addr:postcode"),
        "city": tags.get("addr:city"),
        "opening_hours": tags.get("opening_hours"),
        "phone": tags.get("phone") or tags.get("contact:phone"),
        "website": tags.get("website") or tags.get("contact:website"),
        "latitude": lat,
        "longitude": lon,
    }


def to_rag_text(resto: dict) -> str:
    parts = [
        resto.get("name"),
        f"Cuisine : {resto['cuisine']}" if resto.get("cuisine") else None,
        " ".join(p for p in [resto.get("street"), resto.get("postal_code"), resto.get("city")] if p),
        f"Horaires : {resto['opening_hours']}" if resto.get("opening_hours") else None,
    ]
    return "\n".join(p for p in parts if p)


if __name__ == "__main__":
    data = fetch_restaurants("Paris")
    print(f"{len(data)} restaurants trouves")
    print(json.dumps(data[:3], ensure_ascii=False, indent=2))