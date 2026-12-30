#!/usr/bin/env python3
"""Fetch RSS/Atom feeds from the tracker's sites and write news.json."""
import json, re, sys, html, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

FEEDS = {
    'Figma': 'https://www.figma.com/blog/feed/atom.xml',
    'Creative Bloq': 'https://www.creativebloq.com/feeds.xml',
    'Smashing': 'https://www.smashingmagazine.com/feed/',
    'UX Collective': 'https://uxdesign.cc/feed',
    'NN/g': 'https://www.nngroup.com/feed/rss/',
    'The Verge': 'https://www.theverge.com/rss/ai-artificial-intelligence/index.xml',
    'TechCrunch': 'https://techcrunch.com/category/artificial-intelligence/feed/',
    'Dezeen': 'https://www.dezeen.com/feed/',
    'Creative Boom': 'https://www.creativeboom.com/feed/',
    'Codrops': 'https://tympanus.net/codrops/feed/',
    'Core77': 'https://www.core77.com/blog/rss.xml',
    'Webflow': 'https://webflow.com/blog/rss.xml',
}
DAYS = 7
MAX_ITEMS = 12
AI = re.compile(r'\b(AI|artificial intelligence|generative|agent|LLM|GPT|Claude|Gemini|Firefly|Midjourney|copilot|prompt)\b', re.I)
HIGH = re.compile(r'\b(Figma|agent|Claude|prototyp\w*|design system|launch\w*|release\w*)\b', re.I)
KEYWORDS = json.loads(Path(__file__).with_name('keywords.json').read_text())['keywords']
KW_RE = {k: re.compile(r'(?<!\w)' + re.escape(k) + r'(?!\w)', re.I) for k in KEYWORDS}
NS = {'a': 'http://www.w3.org/2005/Atom', 'c': 'http://purl.org/rss/1.0/modules/content/'}


def clean(t, n=None):
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t or ''))
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:n].rsplit(' ', 1)[0] + '…' if n and len(t) > n else t


def parse_date(s):
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace('Z', '+00:00'))
        except Exception:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def entries(xml):
    root = ET.fromstring(xml)
    for e in root.iter('item'):
        link = e.findtext('link') or ''
        yield (e.findtext('title'), link, e.findtext('pubDate') or e.findtext('{http://purl.org/dc/elements/1.1/}date'),
               e.findtext('description') or e.findtext('c:encoded', namespaces=NS))
    for e in root.findall('a:entry', NS):
        l = e.find('a:link[@rel="alternate"]', NS)
        l = l if l is not None else e.find('a:link', NS)
        yield (e.findtext('a:title', namespaces=NS), l.get('href') if l is not None else '',
               e.findtext('a:published', namespaces=NS) or e.findtext('a:updated', namespaces=NS),
               e.findtext('a:summary', namespaces=NS) or e.findtext('a:content', namespaces=NS))


def sentences(t):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', t) if len(s.strip()) > 25]


def main():
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    items, seen = [], set()
    for source, url in FEEDS.items():
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'DesignAITracker/1.0'})
            xml = urllib.request.urlopen(req, timeout=20).read()
            for title, link, pub, desc in entries(xml):
                d = parse_date(pub or '')
                title, text = clean(title), clean(desc)
                if not d or d < cutoff or not link.startswith('https://') or link in seen:
                    continue
                blob = title + ' ' + text
                matched = [k for k, r in KW_RE.items() if r.search(blob)]
                if not (AI.search(blob) and matched):
                    continue
                seen.add(link)
                pts = sentences(text)[:2] or [title]
                high = bool(HIGH.search(title))
                items.append({
                    'date': f'{d.day} {d.strftime("%b")}', 'ts': d.timestamp(), 'source': source,
                    'title': title, 'summary': clean(text, 140) or title, 'url': link,
                    'keywords': matched[:5], 'priority': 'high' if high else 'medium',
                    'points': [clean(p, 160) for p in pts],
                    'why': 'Worth a look: it touches the AI tools or workflows designers use.' if high
                           else 'Good background on how AI is changing design work.',
                    'tryIt': 'Read the source and note one thing to test in your next project.',
                })
        except Exception as ex:
            print(f'skip {source}: {ex}', file=sys.stderr)
    items.sort(key=lambda i: -i['ts'])
    for i in items:
        del i['ts']
    out = {'updated': datetime.now().strftime('%-d %B %Y'), 'keywords': KEYWORDS, 'items': items[:MAX_ITEMS]}
    Path(__file__).with_name('news.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f'{len(out["items"])} items from {len(FEEDS)} feeds')


if __name__ == '__main__':
    main()
