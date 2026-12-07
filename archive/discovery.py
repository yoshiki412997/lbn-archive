"""Read public publisher RSS and targeted Bing News RSS leads."""

import datetime as dt
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .policy import REPO, article_url, canonical_url, classify, key_for, public_text

PUBLISHER_FEEDS = {
    "https://nextbestpicture.com/feed/": "Next Best Picture",
    "https://www.academiadecine.com/feed/": "Academia de Cine",
}
TRUSTED_PUBLISHERS = {
    "academiadecine.com", "atresmedia.com", "cadenaser.com", "eldiario.es",
    "elpais.com", "esquire.com", "festival-cannes.com", "fotogramas.es", "infobae.com", "kinotico.es",
    "movistarplus.es", "netflix.com", "nextbestpicture.com", "publico.es",
    "rtve.es", "screendaily.com", "theplaylist.net", "variety.com",
}
QUERIES = (
    '"La bola negra" ("Los Javis" OR "Alberto Conejero") entrevista guion',
    '"La bola negra" ("Milo Quifes" OR "Penélope Cruz" OR "Carlos González") entrevista',
    '"La bola negra" ("Raül Refree" OR "Belén Martí Lluch" OR "María Terremoto")',
    '"La bola negra" ("Gris Jordana" OR "Roger Bellés" OR "Ana López Cobos")',
    '"La bola negra" (entrevista OR "behind the scenes" OR "making of" OR "Q&A")',
    '"La bola negra" (site:netflix.com OR site:festival-cannes.com OR site:movistarplus.es)',
)
NEWS = "https://www.bing.com/news/search?"
USER_AGENT = f"LBNArchive/2.0 (+https://github.com/{REPO})"


def domain(url):
    return urlsplit(canonical_url(url)).hostname


class PublisherRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not article_url(newurl) or domain(req.full_url) != domain(newurl):
            raise ValueError("redirect leaves the source publisher")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, accept):
    opener = build_opener(PublisherRedirects())
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with opener.open(request, timeout=12) as response:
        return response.read(limit), response.geturl()


def date_value(value):
    if not value:
        return None
    try:
        result = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            result = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return result.replace(tzinfo=result.tzinfo or dt.timezone.utc).astimezone(dt.timezone.utc)


def plain(value, limit):
    return public_text(re.sub(r"<[^>]*>", " ", value or ""), limit)


def rss_leads(payload, feed_name=None, feed_url=None):
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)", payload, re.I):
        raise ValueError("feed declarations are unsupported")
    root = ET.fromstring(payload)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("expected an RSS channel")
    for item in root.findall("./channel/item")[:80]:
        raw_url = item.findtext("link", "").strip()
        source = feed_name
        if feed_name is None:
            link = urlsplit(raw_url)
            if link.hostname in {"bing.com", "www.bing.com"} and link.path == "/news/apiclick.aspx":
                raw_url = parse_qs(link.query, max_num_fields=30).get("url", [""])[0]
            if domain(raw_url) in {"bing.com", "news.google.com"}:
                continue
            source = next((node.text for node in item if node.tag.split("}")[-1].lower() == "source"), "")
        url = article_url(raw_url)
        headline = plain(item.findtext("title"), 200)
        if url and headline and (not feed_url or domain(url) == domain(feed_url)):
            yield {
                "url": url, "title": headline, "source": plain(source, 80) or domain(url),
                "teaser": plain(item.findtext("description"), 600),
                "date": date_value(item.findtext("pubDate")),
                "verified": feed_name is not None,
            }


class ArticleHead(HTMLParser):
    def __init__(self):
        super().__init__()
        self.metadata = {}
        self.canonical = ""
        self.in_head = True

    def handle_starttag(self, tag, attrs):
        if not self.in_head or tag not in {"meta", "link"}:
            return
        attrs = dict(attrs)
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or ""
            if key and attrs.get("content"):
                self.metadata.setdefault(key.lower(), attrs["content"])
        elif attrs.get("rel", "").lower() == "canonical":
            self.canonical = attrs.get("href") or ""

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False


def verify(lead):
    if lead["verified"] or domain(lead["url"]) not in TRUSTED_PUBLISHERS:
        return lead
    try:
        payload, final_url = fetch(lead["url"], 384_000, "text/html")
        head = ArticleHead()
        head.feed(payload.decode("utf-8", errors="replace"))
        metadata = head.metadata
        title = plain(metadata.get("og:title") or metadata.get("twitter:title"), 200)
        published = next(
            (date for field in ("article:published_time", "datepublished", "pubdate")
             if (date := date_value(metadata.get(field)))),
            None,
        )
        canonical = urljoin(final_url, head.canonical)
        url = article_url(final_url) or lead["url"]
        if head.canonical and domain(canonical) == domain(final_url):
            url = article_url(canonical) or url
        if title and published:
            teaser = plain(metadata.get("og:description") or metadata.get("description"), 600)
            return dict(lead, url=url, title=title, date=published, teaser=teaser, verified=True)
    except (OSError, ValueError):
        pass
    return lead


def fetch_feed(job):
    url, name = job
    try:
        payload, _ = fetch(url, 2_000_000, "application/rss+xml, application/xml, text/xml")
        return list(rss_leads(payload, name, url if name else None))
    except (OSError, ET.ParseError, ValueError) as error:
        print(f"Discovery source unavailable ({name or urlsplit(url).netloc}): {type(error).__name__}")
        return None


def get_candidates(known_urls=(), now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    jobs = list(PUBLISHER_FEEDS.items())
    jobs.extend((NEWS + urlencode({"q": query, "format": "RSS", "mkt": "es-ES"}), None) for query in QUERIES)
    unique = {}
    known = set(known_urls)
    with ThreadPoolExecutor(max_workers=8) as workers:
        batches = list(workers.map(fetch_feed, jobs))
        if all(batch is None for batch in batches):
            print("::warning::All discovery sources were unavailable. Review and publication can still run.")
        for batch in batches:
            for lead in batch or []:
                key = key_for(lead["url"])
                if key in known or key in unique:
                    continue
                if classify(lead["title"], lead["teaser"], lead["verified"], lead["date"], now):
                    unique[key] = lead
        verified = list(workers.map(verify, unique.values()))
    for original_key, lead in zip(unique, verified):
        dated = lead["date"] if lead["verified"] else None
        result = classify(lead["title"], lead["teaser"], lead["verified"], dated, now)
        if not result:
            continue
        status, category, people, reason = result
        yield status, {
            "url": lead["url"], "aliases": [original_key], "title": lead["title"],
            "source": lead["source"], "category": category, "people": people,
            "published": dated.isoformat() if dated else None, "reason": reason,
        }
