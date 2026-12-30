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
DAYS = 90
MAX_ITEMS = 80
AI = re.compile(r'\b(AI|artificial intelligence|generative|agent|LLM|GPT|Claude|Gemini|Firefly|Midjourney|copilot|prompt)\b', re.I)
HIGH = re.compile(r'\b(Figma|agent|Claude|prototyp\w*|design system|launch\w*|release\w*)\b', re.I)
CONFIG = json.loads(Path(__file__).with_name('keywords.json').read_text())
KEYWORDS = CONFIG['keywords']
DESIGN_RE = [re.compile(r'(?<!\w)' + re.escape(t) + r'(?!\w)', re.I) for t in CONFIG['design_terms']]
OFF_TOPIC = re.compile(r'\b(stock|shares|lawsuit|sued|funding|raises \$|valuation|IPO|election|chips?|Nvidia|regulat\w+|antitrust|data center|layoffs?|billion)\b', re.I)
GENERAL_SOURCES = {'The Verge', 'TechCrunch', 'Dezeen', 'Core77'}


def relevance(title, text):
    # Designer relevance: distinct design terms, title hits count extra, off-topic business news is penalised.
    score = sum((3 if r.search(title) else 0) + (1 if r.search(text) else 0) for r in DESIGN_RE)
    return score - 4 * bool(OFF_TOPIC.search(title))
KW_RE = {k: re.compile(r'(?<!\w)' + re.escape(k) + r'(?!\w)', re.I) for k in KEYWORDS}
NS = {'a': 'http://www.w3.org/2005/Atom', 'c': 'http://purl.org/rss/1.0/modules/content/'}


def clean(t, n=None):
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t or ''))
    t = re.sub(r'\s+', ' ', t).strip()
    t = re.sub(r'\|?\s*Image:\s*\w+(?: \w+)?\s*/\s*\w+(?: \w+)?(?=\s+[A-Z])', '', t)
    t = re.sub(r'\s*(?:…|\.\.\.)?\s*Read the full story.*$', '', t).strip()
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
               e.findtext('c:encoded', namespaces=NS) or e.findtext('description'))
    for e in root.findall('a:entry', NS):
        l = e.find('a:link[@rel="alternate"]', NS)
        l = l if l is not None else e.find('a:link', NS)
        yield (e.findtext('a:title', namespaces=NS), l.get('href') if l is not None else '',
               e.findtext('a:published', namespaces=NS) or e.findtext('a:updated', namespaces=NS),
               e.findtext('a:content', namespaces=NS) or e.findtext('a:summary', namespaces=NS))


JUNK = re.compile(r'appeared first on|read more|subscribe|newsletter|sign up|cookie', re.I)
NUM = re.compile(r'(\b(?:v|version )?\d+(?:\.\d+)+\b|\b\d+(?:%| percent|x)\b|\b(?:19|20)\d\d\b)', re.I)

ADVICE = [
    ('Figma', 'Figma is where most of your files live, so changes here can alter your daily workflow.', 'Try it on a **copy of a real file** before using it on shared work.'),
    ('Adobe|Firefly|Photoshop', 'Adobe tools often sit in production workflows, so check what is stable and what is beta.', 'Test the new feature on **one asset** and compare it with your usual process.'),
    ('Claude|ChatGPT|Gemini|Copilot', 'AI assistants are quickly becoming part of design research and prototyping.', 'Run **one real task** (a flow, a copy edit, a prototype) and note what you had to fix.'),
    ('agent', 'Agents act on your files for you, so agree what they may change and who reviews it.', 'Give an agent **one small, reversible task** and review every change.'),
    ('prototype|Framer|Webflow', 'Faster prototyping changes how early you can test ideas with users.', 'Rebuild **one existing screen** with it and time how long it takes.'),
    ('design system', 'AI output only stays consistent if it follows your design system.', 'Check whether the tool can use **your tokens and components**.'),
    ('accessibility', 'Accessibility problems multiply when AI output is shipped without review.', 'Run the result through a **contrast and keyboard check**.'),
    ('prompt', 'Better prompts are cheap to learn and improve results straight away.', 'Save a **prompt that works** and reuse it on a second task.'),
]


def advice(blob):
    for pat, why, tryit in ADVICE:
        if re.search(pat, blob, re.I):
            return why, tryit
    return ('It shows how AI is changing design work.', 'Read the source and pick **one idea** to test in your next project.')


def bold(text, terms):
    for t in sorted(terms, key=len, reverse=True):
        text = re.sub(r'(?<![\w*])(' + re.escape(t) + r')(?![\w*])', r'**\1**', text, count=1, flags=re.I)
    return NUM.sub(lambda m: m.group(0) if '*' in text[max(0, m.start() - 2):m.start()] else '**' + m.group(0) + '**', text, count=1)


def sentences(t):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', t) if 25 < len(s.strip()) < 400 and not JUNK.search(s)]


def rank(sents, terms):
    scored = [(sum(bool(re.search(re.escape(k), s, re.I)) for k in terms) + 2 * bool(NUM.search(s)), -i, s) for i, s in enumerate(sents)]
    top = sorted(scored, reverse=True)
    return [s for _, _, s in top]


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
                rel = relevance(title, text)
                if not (AI.search(blob) and matched) or rel < (6 if source in GENERAL_SOURCES else 3):
                    continue
                seen.add(link)
                sents = sentences(text)
                score = sum(len(KW_RE[k].findall(blob)) > 2 or bool(KW_RE[k].search(title)) for k in matched) + 2 * bool(HIGH.search(title)) + len(matched)
                high = score >= 5 and rel >= 6
                ranked = rank(sents, matched)
                pts = ranked[:4 if high else 2] or [title]
                longer = [s for s in sents if s not in pts][:6] if high else []
                why, tryit = advice(blob)
                items.append({
                    'date': f'{d.day} {d.strftime("%b")}', 'ts': d.timestamp(), 'source': source,
                    'title': title, 'summary': clean(text, 140) or title, 'url': link,
                    'keywords': matched[:5], 'priority': 'high' if high else 'medium',
                    'points': [bold(clean(p, 220 if high else 160), matched) for p in pts],
                    'why': ('**Important:** ' if high else '') + bold(why, matched),
                    'tryIt': tryit,
                    'long': [bold(' '.join(longer[i:i + 3]), matched) for i in range(0, len(longer), 3)],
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
