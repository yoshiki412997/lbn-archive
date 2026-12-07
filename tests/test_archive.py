import datetime as dt
import io
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError

from archive.__main__ import identities, ingest
from archive.discovery import rss_leads
from archive.policy import CATEGORIES, ISSUES, REPO, SITE, canonical_url, classify, key_for
from archive.review import BOT_ID, QUEUE_LABEL, close_finished, issue_decision, marker, reconcile, sync_issues
from archive.site import ATOM, PUBLIC_FILES, render, stage

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-12-05T15:00:00+00:00"
NOW = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)
OWNER = REPO.split("/")[0]
URL = "https://www.rtve.es/cine/lbn-entrevista-refree/"


def article(url=URL, title='Entrevista: Raül Refree y la banda sonora de La bola negra'):
    return {
        "url": url, "title": title, "source": "Public publisher",
        "people": ["Raül Refree"], "reason": "Confirm the article’s research value.",
        "published": DATE, "category": "musica-y-cuerpo", "aliases": [key_for(url)],
    }


def label_event(number, name, actor, event="labeled", actor_type="User"):
    return {"id": number, "event": event, "label": {"name": name},
            "actor": {"type": actor_type, "login": actor}}


def review_issue(*labels, body=""):
    return {"number": 12, "created_at": DATE, "state": "open", "body": body,
            "user": {"id": BOT_ID, "type": "Bot"},
            "labels": [{"name": name} for name in labels]}


class FakeGitHub:
    def __init__(self):
        self.issue = None
        self.events = []
        self.created = 0
        self.label_runs = 0

    def ensure_labels(self):
        self.label_runs += 1

    def list(self, path, **query):
        if path == "/issues":
            return [] if self.issue is None else [self.issue]
        if path == "/issues/12/events":
            return self.events
        raise AssertionError(path)

    def call(self, path, method="GET", data=None):
        if path == "/issues" and method == "POST":
            self.created += 1
            self.issue = review_issue(*data["labels"], body=data["body"])
        elif path == "/issues/12":
            if self.issue is None:
                raise HTTPError(path, 404, "missing", {}, io.BytesIO())
            if method == "PATCH":
                self.issue["state"] = data["state"]
        elif path.startswith("/issues/12/labels/") and method == "DELETE":
            self.issue["labels"] = [
                label for label in self.issue["labels"] if label["name"] != QUEUE_LABEL
            ]
        else:
            raise AssertionError(path)
        return self.issue


class EditorialFixtures(unittest.TestCase):
    def classify(self, headline, teaser="", verified=True, age=2):
        return classify(headline, teaser, verified, NOW - dt.timedelta(days=age), NOW)

    def test_editorial_decisions(self):
        interview = article()["title"]
        result = self.classify(interview)
        self.assertEqual((result[0], result[1], result[2]), ("published", "musica-y-cuerpo", ["Raül Refree"]))
        self.assertEqual(self.classify(interview, verified=False)[0], "pending")
        self.assertEqual(self.classify("Entrevista sobre La bola negra", "Raül Refree habla del rodaje")[0], "pending")
        self.assertEqual(self.classify("La bola negra gana el premio de la crítica")[0], "excluded")
        self.assertIsNone(self.classify("Una entrevista a Raül Refree sobre flamenco"))
        self.assertIsNone(self.classify(interview, age=181))
        self.assertIsNone(self.classify(interview, age=-3))
        self.assertEqual(classify(interview, "", True, None, NOW)[0], "pending")

    def test_normalization_and_feed_security(self):
        self.assertEqual(canonical_url("http://www.rtve.es/item/amp/?i=123&utm_source=x#here"),
                         "https://rtve.es/item?i=123")
        self.assertNotEqual(key_for("https://podcasts.apple.com/show?i=1"), key_for("https://podcasts.apple.com/show?i=2"))
        self.assertEqual(canonical_url("https://private.local/abc"), "")
        self.assertEqual(canonical_url("https://127.0.0.1/"), "")
        self.assertEqual(canonical_url("https://su@evil.org/my-article"), "")
        payload = b"""<rss xmlns:n="urn:news"><channel><item>
          <title>La bola negra &amp; creative process</title>
          <link>http://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fwww.rtve.es%2Fitem%2F</link>
          <description>&lt;b&gt;short public excerpt&lt;/b&gt;</description>
          <n:Source>RTVE</n:Source><pubDate>Sat, 05 Dec 2026 15:00:00 GMT</pubDate>
        </item></channel></rss>"""
        lead, = rss_leads(payload)
        self.assertEqual(lead["url"], "https://www.rtve.es/item/")
        self.assertEqual(lead["teaser"], "short public excerpt")
        self.assertEqual(lead["source"], "RTVE")
        self.assertFalse(lead["verified"])
        with self.assertRaises(ValueError):
            list(rss_leads(b'<!DOCTYPE rss [<!ENTITY e SYSTEM "file:///etc/passwd">]><rss />'))

    def test_idempotent_ingest_and_rejections(self):
        records = {}
        urls, titles = identities(ROOT, records)
        base = article()
        same_url = article(URL.replace("www.", "") + "?utm_medium=rss")
        syndicated = article("https://example.com/other")
        self.assertEqual(ingest(records, [("pending", base), ("pending", same_url),
                                         ("pending", syndicated)], urls, titles), 1)
        key = key_for(URL)
        self.assertEqual(records[key_for(syndicated["url"])]["status"], "duplicate")
        records[key]["status"] = "rejected"
        urls, titles = identities(ROOT, records)
        self.assertEqual(ingest(records, [("published", same_url)], urls, titles), 0)
        self.assertEqual(records[key]["status"], "rejected")
        legacy_url = next(ET.parse(ROOT / "direccion-y-guion.xml").iterfind(".//item/link")).text
        self.assertEqual(ingest(records, [("pending", article(legacy_url + "?utm_medium=rss"))], urls, titles), 0)


class ReviewFixtures(unittest.TestCase):
    def test_authoritative_label_event(self):
        allowed = {OWNER, "maintainer"}
        issue = review_issue("approved")
        self.assertIsNone(issue_decision(issue, [label_event(1, "approved", "outsider")], allowed))
        self.assertIsNone(issue_decision(issue, [label_event(1, "approved", OWNER, actor_type="Bot")], allowed))
        self.assertEqual(issue_decision(issue, [label_event(1, "approved", OWNER)], allowed),
                         ("published", None, OWNER))
        self.assertIsNone(issue_decision(issue, [label_event(1, "approved", OWNER),
                                                label_event(2, "approved", OWNER, "unlabeled"),
                                                label_event(3, "approved", "outsider")], allowed))
        self.assertIsNone(issue_decision(review_issue("approved", "rejected"),
                                         [label_event(1, "approved", OWNER)], allowed))
        issue["user"]["id"] = 17
        self.assertIsNone(issue_decision(issue, [label_event(1, "approved", OWNER)], allowed))
        selected = "category: fotografia-y-arte"
        issue = review_issue("approved", selected)
        self.assertIsNone(issue_decision(issue, [label_event(1, selected, "outsider"),
                                                label_event(2, "approved", OWNER)], allowed))
        self.assertEqual(issue_decision(issue, [label_event(1, selected, "maintainer"),
                                               label_event(2, "approved", OWNER)], allowed),
                         ("published", "fotografia-y-arte", OWNER))

    def test_recover_issue_after_interrupted_sync_and_close_once(self):
        for decision, status in (("approved", "published"), ("rejected", "rejected"), ("duplicate", "duplicate")):
            with self.subTest(decision=decision):
                api = FakeGitHub()
                key = key_for(URL)
                records = {key: {"status": "pending", "article": article()}}
                sync_issues(api, records)
                self.assertEqual(api.created, 1)
                self.assertIn(marker(key), api.issue["body"])
                self.assertIn(URL, api.issue["body"])
                records[key].pop("issue")
                records[key].pop("queued")
                sync_issues(api, records)
                self.assertEqual(api.created, 1)
                api.issue["labels"].append({"name": decision})
                api.events = [label_event(1, decision, "outsider")]
                reconcile(api, records, {OWNER})
                self.assertEqual(records[key]["status"], "pending")
                api.events.append(label_event(2, decision, OWNER))
                reconcile(api, records, {OWNER})
                self.assertEqual(records[key]["status"], status)
                close_finished(api, records)
                self.assertEqual(api.issue["state"], "closed")
                self.assertNotIn({"name": QUEUE_LABEL}, api.issue["labels"])
                reconcile(api, records, {OWNER})
                close_finished(api, records)
                self.assertEqual(records[key]["status"], status)


class FeedFixtures(unittest.TestCase):
    def test_preserve_historical_xml_and_publish_exactly_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for filename in PUBLIC_FILES:
                shutil.copyfile(ROOT / filename, root / filename)
            original = {slug: (root / f"{slug}.xml").read_bytes() for slug in CATEGORIES}
            for slug, payload in original.items():
                self.assertGreater(len(ET.fromstring(payload).findall("./channel/item")), 0)
                channel = ET.fromstring(payload).find("channel")
                self.assertEqual(channel.find(f"{{{ATOM}}}link").get("href"), SITE + f"{slug}.xml")
            a = article(URL, "Entrevista & <script> creative process")
            key = key_for(a["url"])
            records = {key: {"status": "pending", "article": a, "issue": 12, "queued": DATE}}
            render(root, records)
            self.assertEqual(original, {slug: (root / f"{slug}.xml").read_bytes() for slug in CATEGORIES})
            channel = ET.parse(root / "pending-review.xml").find("channel")
            self.assertEqual(channel.findtext("title"), "LBN · Pending Review")
            pending, = channel.findall("item")
            self.assertEqual(pending.findtext("link"), ISSUES + "/12")
            self.assertIn(a["url"], pending.findtext("description"))
            self.assertEqual(pending.find("guid").get("isPermaLink"), "false")
            records[key]["status"] = "published"
            render(root, records)
            rss = root / "musica-y-cuerpo.xml"
            new = rss.read_bytes()
            before_channel = ET.fromstring(original["musica-y-cuerpo"]).find("channel")
            after_channel = ET.fromstring(new).find("channel")
            self.assertEqual([ET.tostring(node) for node in list(before_channel)],
                             [ET.tostring(node) for node in after_channel if node.findtext("guid") != URL])
            self.assertEqual(sum(item.findtext("guid") == URL for item in after_channel.findall("item")), 1)
            self.assertFalse(ET.parse(root / "pending-review.xml").findall(".//item"))
            self.assertIn("&lt;script&gt;", (root / "index.html").read_text())
            index = (root / "index.html").read_bytes()
            render(root, records)
            self.assertEqual(new, rss.read_bytes())
            self.assertEqual(index, (root / "index.html").read_bytes())
            stage(root, root / "_site")
            self.assertEqual({path.name for path in (root / "_site").iterdir()}, set(PUBLIC_FILES))
            opml = ET.parse(root / "lbn-subscriptions.opml")
            urls = {node.get("xmlUrl") for node in opml.findall(".//outline[@type='rss']")}
            self.assertEqual(urls, {SITE + f"{name}.xml" for name in (*CATEGORIES, "pending-review")})


if __name__ == "__main__":
    unittest.main()
