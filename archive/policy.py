"""Conservative, deterministic editorial rules for public article metadata."""

import datetime as dt
import hashlib
import html
import ipaddress
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SITE = "https://yoshiki412997.github.io/lbn-archive/"
REPO = "yoshiki412997/lbn-archive"
ISSUES = f"https://github.com/{REPO}/issues"
PENDING_TITLE = "LBN · Pending Review"
CATEGORIES = {
    "direccion-y-guion": ("Dirección y guion", "导演与编剧"),
    "reparto": ("Reparto", "演员"),
    "musica-y-cuerpo": ("Música y cuerpo", "音乐与身体"),
    "fotografia-y-arte": ("Fotografía y arte", "摄影与美术"),
    "produccion": ("Producción", "制作"),
}

PEOPLE = {
    "direccion-y-guion": ("Los Javis", "Javier Calvo", "Javier Ambrossi", "Alberto Conejero"),
    "reparto": ("Milo Quifes", "Carlos González", "Guitarricadelafuente",
                "Penélope Cruz", "Yenesi", "Miguel Bernardeau", "Carmen Machi"),
    "musica-y-cuerpo": ("Raül Refree", "Belén Martí Lluch", "María Terremoto"),
    "fotografia-y-arte": ("Gris Jordana", "Roger Bellés", "Ana López Cobos"),
    "produccion": ("Alberto Gutiérrez", "Eva Leira", "Yolanda Serrano"),
}
CRAFTS = {
    "direccion-y-guion": r"guion|escritura|adaptacion|screenplay|screenwriting|directing|narrativa|lorca",
    "reparto": r"actuacion|interpretacion|ensayos|preparacion del personaje|character preparation|rehearsals|performance|personaje|audicion|ensayo",
    "musica-y-cuerpo": r"coreografia|choreography|banda sonora|soundtrack|seguiriya|flamenco|danza",
    "fotografia-y-arte": r"fotografia|cinematography|vestuario|costume design|production design|direccion de arte|35 mm",
    "produccion": r"montaje|editing|casting|seleccion de reparto|produccion|production|rodaje|filming",
}
TOPIC = r"\bla bola negra\b"
INTERVIEW = r"\b(?:entrevista|interview|q\s+a|preguntas y respuestas|entretien|making of|behind the scenes|detras de camaras)\b"
NOISE = (
    r"\b(?:red carpet|alfombra roja|box office|taquilla|trailer|teaser|horarios|showtimes|"
    r"where to watch|donde ver|gossip|rumor|rumores|gana|ganadores|wins|winners|nominations|"
    r"nomination|nominaciones|nominad[ao]s?|premiados|critics choice awards|fecha de estreno|"
    r"cuando se podra ver|cuando podras ver|critica|review)\b"
)


def normalized(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def public_text(value, limit):
    value = html.unescape(value or "")
    value = "".join(
        char if char.isspace() or char.isprintable() else " " for char in value
    )
    return " ".join(value.split())[:limit].strip()


def markdown_text(value):
    return re.sub(r"([\\`*_{}\[\]<>()#+.!|~@])", r"\\\1", value)


def canonical_url(value):
    if not value or len(value) > 2048 or re.search(r"[\s\\<>\x00-\x1f\x7f]", value):
        return ""
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if parts.scheme not in {"https", "http"} or not host or parts.username or parts.password:
            return ""
        if parts.port not in {None, 80, 443} or "." not in host or not host.isascii():
            return ""
        try:
            ipaddress.ip_address(host)
            return ""
        except ValueError:
            pass
        if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host) or host.endswith(
            (".local", ".internal", ".localhost", ".test", ".invalid", ".example")
        ):
            return ""
        host = host.removeprefix("www.")
        path = re.sub(r"/(?:amp|print)/?$", "", parts.path, flags=re.I).rstrip("/") or "/"
        query = [
            (key, val) for key, val in parse_qsl(parts.query, max_num_fields=80)
            if not key.lower().startswith("utm_") and key.lower() not in {
                "fbclid", "gclid", "mc_cid", "mc_eid", "igshid", "ref", "output",
            }
        ]
        return urlunsplit(("https", host, path, urlencode(sorted(query)), ""))
    except ValueError:
        return ""


def article_url(raw_url):
    """Keep the publisher's URL spelling and remove tracking parameters."""
    identity = canonical_url(raw_url)
    if not identity:
        return ""
    parts = urlsplit(raw_url)
    if parts.scheme != "https" or parts.port not in {None, 443}:
        return ""
    return urlunsplit(("https", parts.hostname, parts.path or "/", urlsplit(identity).query, ""))


def key_for(url):
    return hashlib.sha256(canonical_url(url).encode()).hexdigest()[:32]


def title_key(title):
    title = normalized(title)
    return title if len(title.split()) >= 6 else ""


def classify(title, teaser, publisher_verified, published, now):
    headline, excerpt = normalized(title), normalized(teaser)
    combined = f"{headline} {excerpt}"
    if not re.search(TOPIC, combined):
        return None
    if published and (published > now + dt.timedelta(hours=24) or
                      published < now - dt.timedelta(days=180)):
        return None
    mentioned = []
    headline_roles = []
    people = []
    for category, names in PEOPLE.items():
        matches = [name for name in names if re.search(r"\b" + normalized(name) + r"\b", combined)]
        if matches:
            mentioned.append(category)
            people.extend(matches)
        if any(re.search(r"\b" + normalized(name) + r"\b", headline) for name in matches):
            headline_roles.append(category)
    craft = [category for category, pattern in CRAFTS.items() if re.search(r"\b(?:" + pattern + r")\b", combined)]
    aligned = [category for category in (headline_roles or mentioned) if category in craft]
    category = (aligned or headline_roles or mentioned or craft or ["produccion"])[0]
    interview = bool(re.search(INTERVIEW, headline))
    if re.search(NOISE, headline) and not interview:
        return "excluded", category, people, "Routine news, listings or publicity signals in the headline."
    if (publisher_verified and published and published <= now and interview and
            re.search(TOPIC, headline) and len(aligned) == 1 and not re.search(NOISE, headline)):
        return "published", category, people, "Publisher-verified interview or behind-the-scenes feature with a named contributor and a matching craft topic."
    return "pending", category, people, "Film relevance detected. Confirm the article’s research value and suggested category."
