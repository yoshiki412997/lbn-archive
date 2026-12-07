"""Append public research items and render the Pending Review feed."""

import html
import re
import shutil
import xml.etree.ElementTree as ET
from email.utils import format_datetime
from pathlib import Path

from .discovery import date_value
from .policy import CATEGORIES, ISSUES, PENDING_TITLE, SITE

ATOM = "http://www.w3.org/2005/Atom"
PENDING_FILE = "pending-review.xml"
PUBLIC_FILES = ("index.html", "lbn-subscriptions.opml", PENDING_FILE, *(f"{slug}.xml" for slug in CATEGORIES))
INDEX_START = "<!-- lbn-dynamic:start -->"
INDEX_END = "<!-- lbn-dynamic:end -->"


def write_text(path, content):
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def known_items(root):
    for category in CATEGORIES:
        for item in ET.parse(root / f"{category}.xml").findall("./channel/item"):
            yield item.findtext("link", ""), item.findtext("title", "")


def rss_item(article, guid, link, description, published, permalink):
    item = ET.Element("item")
    ET.SubElement(item, "title").text = article["title"]
    ET.SubElement(item, "link").text = link
    ET.SubElement(item, "description").text = description
    ET.SubElement(item, "category").text = CATEGORIES[article["category"]][0]
    ET.SubElement(item, "guid", isPermaLink="true" if permalink else "false").text = guid
    if published:
        ET.SubElement(item, "pubDate").text = format_datetime(date_value(published), usegmt=True)
    return item


def append_rss(path, records):
    xml = path.read_text(encoding="utf-8")
    existing = {item.findtext("guid") for item in ET.fromstring(xml).findall("./channel/item")}
    additions = []
    for article in records:
        url = article["url"]
        if url in existing:
            continue
        item = rss_item(
            article, url, url, html.escape(article["source"]),
            article["published"], permalink=True,
        )
        ET.indent(item, space="  ", level=2)
        additions.append("    " + ET.tostring(item, encoding="unicode") + "\n")
        existing.add(url)
    if additions:
        first = xml.index("    <item>") if "    <item>" in xml else xml.index("  </channel>")
        result = xml[:first] + "".join(additions) + xml[first:]
        ET.fromstring(result)
        write_text(path, result)
    return len(existing)


def published_sort(record):
    article = record["article"]
    return article["published"] or "", article["url"]


def index_entries(articles):
    rows = []
    for article in articles:
        title = html.escape(article["title"])
        url = html.escape(article["url"], quote=True)
        source = html.escape(article["source"])
        date = (article["published"] or "")[:10]
        timestamp = f' <time datetime="{date}">{date}</time>' if date else ""
        rows.append(f'<li><a href="{url}">{title}</a>{timestamp}<p>{source}</p></li>')
    return "".join(rows)


def render_index(path, groups, counts):
    page = path.read_text(encoding="utf-8")
    for slug, articles in groups.items():
        if not articles:
            continue
        label = CATEGORIES[slug][1]
        count = counts[slug]
        page = re.sub(
            rf'(<a href="#{slug}">{label} <span>)\d+(</span>)',
            lambda match: f"{match[1]}{count}{match[2]}", page, count=1,
        )
        start = page.index(f'<section id="{slug}"')
        end = page.index("</section>", start)
        section = page[start:end]
        section = re.sub(rf"(<p>{label} · )\d+( 条</p>)",
                         lambda match: f"{match[1]}{count}{match[2]}", section, count=1)
        section = re.sub(re.escape(INDEX_START) + r".*?" + re.escape(INDEX_END), "", section, flags=re.S)
        section = section.replace('<ul class="entries">', '<ul class="entries">' + INDEX_START
                                  + index_entries(articles) + INDEX_END, 1)
        page = page[:start] + section + page[end:]
    page = re.sub(r"<p>\d+ 条精选访谈、幕后报道与官方资料</p>",
                  f"<p>{sum(counts.values())} 条精选访谈、幕后报道与官方资料</p>", page, count=1)
    write_text(path, page)


def render_pending(path, records):
    ET.register_namespace("atom", ATOM)
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = PENDING_TITLE
    ET.SubElement(channel, "link").text = ISSUES + "?q=is%3Aissue+is%3Aopen+label%3A%22lbn+pending+review%22"
    ET.SubElement(channel, "description").text = "《La bola negra》待审核的公开文章。每条附 GitHub 审核入口及原文。"
    ET.SubElement(channel, "language").text = "zh-CN"
    ET.SubElement(channel, f"{{{ATOM}}}link", href=SITE + PENDING_FILE, rel="self", type="application/rss+xml")
    entries = sorted(
        ((key, record) for key, record in records.items() if record["status"] == "pending" and record.get("issue")),
        key=lambda pair: (pair[1]["queued"], pair[1]["issue"]), reverse=True,
    )
    for key, record in entries:
        article = record["article"]
        issue_url = f"{ISSUES}/{record['issue']}"
        link = html.escape(article["url"], quote=True)
        description = (
            f'<p>{html.escape(article["source"])} · {html.escape(CATEGORIES[article["category"]][0])}</p>'
            f'<p><a href="{issue_url}">Review on GitHub</a> · <a href="{link}">Original article</a></p>'
        )
        channel.append(rss_item(article, f"urn:lbn:review:{key}", issue_url,
                                description, record["queued"], permalink=False))
    ET.indent(rss, space="  ")
    write_text(path, ET.tostring(rss, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n")


def render(root, records):
    groups = {category: [] for category in CATEGORIES}
    published = (record for record in records.values() if record["status"] == "published")
    for record in sorted(published, key=published_sort, reverse=True):
        article = record["article"]
        groups[article["category"]].append(article)
    counts = {slug: append_rss(root / f"{slug}.xml", articles) for slug, articles in groups.items()}
    render_index(root / "index.html", groups, counts)
    render_pending(root / PENDING_FILE, records)


def stage(root, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for filename in PUBLIC_FILES:
        shutil.copyfile(root / filename, destination / filename)
