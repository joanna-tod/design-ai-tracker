#!/usr/bin/env python3
"""Fetch RSS/Atom feeds from the tracker's sites and write news.json."""
import json, os, re, sys, time, html, urllib.request, urllib.parse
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
    'A List Apart': 'https://alistapart.com/main/feed/',
    'UX Planet': 'https://uxplanet.org/feed',
    'CSS-Tricks': 'https://css-tricks.com/feed/',
    'Lovable': 'https://lovable.dev/blog/rss.xml',
    'Fast Company': 'https://www.fastcompany.com/co-design/rss',
    'Designboom': 'https://www.designboom.com/feed/',
    'Medium UX': 'https://medium.com/feed/tag/ux-design',
    'Medium Figma': 'https://medium.com/feed/tag/figma',
    'Hacker News': 'https://hnrss.org/newest?q=figma+OR+%22design+system%22+OR+%22UX%22&points=30&count=30',
    # Sites without a public feed: follow them through news search
    'Adobe': 'gnews:Adobe Firefly OR Photoshop OR Illustrator AI',
    'Canva': 'gnews:Canva AI design',
    'Midjourney': 'gnews:Midjourney',
    'Framer': 'gnews:Framer AI website',
    'Google Design': 'gnews:"Google Stitch" OR "Material Design" AI',
    'Sketch': 'gnews:Sketch OR Penpot design tool AI',
}
DAYS = 90
MAX_ITEMS = 120
PER_SEARCH = 6
AI = re.compile(r'\b(AI|artificial intelligence|generative|agent|LLM|GPT|Claude|Gemini|Firefly|Midjourney|copilot|prompt)\b', re.I)
HIGH = re.compile(r'\b(Figma|agent|Claude|prototyp\w*|design system|launch\w*|release\w*)\b', re.I)
CONFIG = json.loads(Path(__file__).with_name('keywords.json').read_text())
KEYWORDS = CONFIG['keywords']
DESIGN_RE = [re.compile(r'(?<!\w)' + re.escape(t) + r'(?!\w)', re.I) for t in CONFIG['design_terms']]
OFF_TOPIC = re.compile(r'\b(stock|shares|lawsuit|sued|funding|raises \$|valuation|IPO|election|chips?|Nvidia|regulat\w+|antitrust|data center|layoffs?|billion)\b', re.I)
GENERAL_SOURCES = {'Fast Company', 'Designboom', 'Hacker News', 'The Verge', 'TechCrunch', 'Dezeen', 'Core77'}


def relevance(title, text):
    # Designer relevance: distinct design terms, title hits count extra, off-topic business news is penalised.
    score = sum((3 if r.search(title) else 0) + (1 if r.search(text) else 0) for r in DESIGN_RE)
    return score - 4 * bool(OFF_TOPIC.search(title))
KW_RE = {k: re.compile(r'(?<!\w)' + re.escape(k) + r'(?!\w)', re.I) for k in KEYWORDS}
AI_KEY = os.environ.get('AI_API_KEY', '')
AI_URL = os.environ.get('AI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
AI_MODEL = os.environ.get('AI_MODEL', 'gpt-4o-mini')
AI_MAX_CALLS = int(os.environ.get('AI_MAX_CALLS', '40'))
CACHE_FILE = Path(__file__).with_name('ai_cache.json')
ARTICLE_FILE = Path(__file__).with_name('article_cache.json')
PROMPT = '''You write for a UX/UI designer who wants to stay current on AI in design.
Using ONLY the article text given (never invent facts), reply with a JSON object:
{"relevant": true/false (is it genuinely useful for a UX/UI designer? false for general tech or business news),
 "importance": "high" or "medium" (high = changes how designers work, new feature/tool, or important research),
 "headline": a clear, factual headline for the article in plain language, max 75 characters, no clickbait,
 "summary": one or two complete sentences, max 200 characters, that add something beyond the headline,
 "points": 3 short key points for high importance, 2 otherwise,
 "why": one or two sentences on why it matters to a UX/UI designer,
 "tryIt": one concrete action to try this week,
 "long": 1-3 short paragraphs of extra detail a UX/UI designer can use (what changed, how it works, limits, what to check); [] if the article has nothing more of value}
Wrap the most important words or numbers in **double asterisks** in points, why, tryIt and long (2-4 per field). Plain language, no hype.'''
ACTION = re.compile(r'\b(you can|lets you|allows?|supports?|helps?|enables?|available|requires?|limit\w*|beta|rolling out|launch\w*|introduc\w*|test\w*|check|should|compare|export|import|integrat\w*)\b', re.I)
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


def fit(text, limit):
    # Shorten at a clause boundary so text never ends in a dangling fragment.
    if len(text) <= limit:
        return text
    cut = max(text.rfind(m, 0, limit) for m in (', ', ' – ', ' — ', '; ', ': '))
    out = text[:cut].rstrip(',;:–— ') + '.' if cut > limit * 0.5 else text[:limit].rsplit(' ', 1)[0].rstrip(',;:–— ') + '…'
    if out.count('(') > out.count(')'):
        out = out[:out.rfind('(')].rstrip(' ,;:–—') + '.'
    return out


def clean_title(t):
    t = re.sub(r'\s+[|–—-]\s+[^|–—-]{2,40}$', '', t) if re.search(r'\s[|–—]\s', t) else t
    return t.strip()


def smart_summary(sents, title, limit=200):
    # One or two complete sentences that add something beyond the headline.
    tt = tokens(title)
    good = []
    for x in sents:
        x = re.sub(r'^(Summary|TL;DR|Overview):\s*', '', x)
        xt = tokens(x)
        if len(x) < 35 or not x[0].isupper() or x.count('(') != x.count(')') or x.count('“') != x.count('”') or (xt and len(xt & tt) / len(xt | tt) > 0.6):
            continue
        good.append(x)
    if not good:
        return ''
    out = good[0]
    if len(out) > limit:
        return fit(out, limit)
    for x in good[1:2]:
        if len(out) + 1 + len(x) <= limit:
            out += ' ' + x
    return out


def sentences(t):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', t) if 25 < len(s.strip()) < 400 and not JUNK.search(s)]


def rank(sents, terms):
    scored = [(sum(bool(re.search(re.escape(k), s, re.I)) for k in terms) + 2 * bool(NUM.search(s)), -i, s) for i, s in enumerate(sents)]
    top = sorted(scored, reverse=True)
    return [s for _, _, s in top]


STOP = set('the a an and or of to in on for with is are was were how why what new your you its this that from by at as it be can will more now just into about'.split())


def tokens(title):
    return {w for w in re.findall(r'[a-z0-9]+', title.lower()) if len(w) > 2 and w not in STOP}


def group(items):
    # Merge stories about the same thing: keep the richest item and list the others as "also covered by".
    items = sorted(items, key=lambda i: (i['gnews'], -i['size'], -i['rel']))
    out, toks = [], []
    for it in items:
        t = tokens(it['title'])
        for k, o in enumerate(out):
            u = t | toks[k]
            if u and len(t & toks[k]) / len(u) >= (0.3 if it['source'] == o['source'] else 0.5):
                o.setdefault('also', []).append({'source': it.get('publisher') or it['source'], 'title': it['title'], 'url': it['url']})
                o['ts'] = max(o['ts'], it['ts'])
                o['rel'] += 1
                break
        else:
            out.append(it)
            toks.append(t)
    # News-search sources are noisy: keep only each query's best stories (most covered, then most relevant).
    best = {}
    for o in out:
        if o['gnews']:
            best.setdefault(o['source'], []).append(o)
    drop = {id(o) for lst in best.values() for o in sorted(lst, key=lambda o: (-len(o.get('also', [])), -o['rel'], -o['ts']))[PER_SEARCH:]}
    return [o for o in out if id(o) not in drop]


GUA={'User-Agent':'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36'}
def gdecode(url):
    try:
        return _gdecode(url)
    except Exception:
        return ''


def _gdecode(url):
    gid=urllib.parse.urlparse(url).path.rsplit('/',1)[-1]
    page=urllib.request.urlopen(urllib.request.Request(f'https://news.google.com/rss/articles/{gid}',headers=GUA),timeout=20).read().decode('utf8','ignore')
    sg=re.search(r'data-n-a-sg="([^"]+)"',page);ts=re.search(r'data-n-a-ts="([^"]+)"',page)
    if not(sg and ts):return ''
    inner=json.dumps(["garturlreq",[["X","X",["X","X"],None,None,1,1,"US:en",None,1,None,None,None,None,None,0,1],"X","X",1,[1,1,1],1,1,None,0,0,None,0],gid,ts.group(1),sg.group(1)])
    body=urllib.parse.urlencode({'f.req':json.dumps([[["Fbv4je",inner,None,"generic"]]])}).encode()
    r=urllib.request.Request('https://news.google.com/_/DotsSplashUi/data/batchexecute',data=body,headers={**GUA,'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'})
    t=urllib.request.urlopen(r,timeout=20).read().decode('utf8','ignore')
    m=re.search(r'garturlres\\",\\"(https?:[^"\\]+)',t)
    return m.group(1).replace('\\u0026','&') if m else ''


def meta_desc(url):
    # Fallback summary: the page's own description tag.
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 DesignAITracker/1.0'})
        page = urllib.request.urlopen(req, timeout=15).read(400000).decode('utf-8', 'ignore')
        for m in re.finditer(r'<meta\b[^>]*>', page, re.I):
            tag = m.group(0)
            if re.search(r'(?:name|property)=["\'](?:og:|twitter:)?description["\']', tag, re.I):
                c = re.search(r'content=(?:"([^"]*)"|\'([^\']*)\')', tag, re.I)
                d = clean(c.group(1) or c.group(2)) if c else ''
                if len(d) >= 40:
                    return fit(d, 200)
    except Exception:
        pass
    return ''


def fetch_article(url, cache):
    # Teaser-only feeds: read the article page itself and keep its paragraphs.
    if url in cache:
        return cache[url]
    text = ''
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 DesignAITracker/1.0'})
        page = urllib.request.urlopen(req, timeout=15).read(3000000).decode('utf-8', 'ignore')
        blocks = re.findall(r'<(?:article|main)\b.*?</(?:article|main)>', page, re.S | re.I) or [page]

        def paragraphs(b):
            ps = [clean(x) for x in re.findall(r'<p\b[^>]*>(.*?)</p>', b, re.S | re.I)]
            return [x if x[-1] in '.!?:' else x + '.' for x in ps if len(x) > 50 and not JUNK.search(x)]
        paras = max((paragraphs(b) for b in blocks), key=lambda ps: sum(map(len, ps)))
        text = ' '.join(paras)[:6000]
    except Exception as ex:
        print(f'article skipped {url}: {ex}', file=sys.stderr)
    cache[url] = text
    return text


def designer_long(sents, used, high):
    # Extra detail, in reading order, keeping only sentences a UX/UI designer can use.
    keep = []
    for x in sents:
        if x in used or len(x) < 50 or OFF_TOPIC.search(x) or x.count('(') != x.count(')'):
            continue
        score = sum(bool(r.search(x)) for r in DESIGN_RE) + bool(NUM.search(x)) + bool(ACTION.search(x))
        if score >= 1:
            keep.append(x)
    keep = keep[:9 if high else 6]
    return [' '.join(keep[i:i + 3]) for i in range(0, len(keep), 3)] if len(keep) >= 2 else []


def ai_enrich(it, cache, calls):
    # Replace the rule-based text with an AI-written version; results are cached per URL so each article is paid for once.
    if it['url'] in cache:
        return cache[it['url']]
    if not AI_KEY or calls[0] >= AI_MAX_CALLS or it['size'] < 300:
        return None
    calls[0] += 1
    body = json.dumps({'model': AI_MODEL, 'temperature': 0.3, 'response_format': {'type': 'json_object'},
                       'messages': [{'role': 'system', 'content': PROMPT},
                                    {'role': 'user', 'content': f"Title: {it['title']}\nSource: {it['source']}\n\n{it['_text']}"}]}).encode()
    req = urllib.request.Request(AI_URL + '/chat/completions', body, {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + AI_KEY})
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=60).read())
        res = json.loads(r['choices'][0]['message']['content'])
        assert isinstance(res.get('points'), list) and res.get('why') and res.get('tryIt')
    except Exception as ex:
        print(f"AI skipped for {it['url']}: {ex}", file=sys.stderr)
        return None
    cache[it['url']] = res
    return res


def apply_ai(items):
    cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
    calls, out = [0], []
    for it in items:
        res = ai_enrich(it, cache, calls)
        if res:
            if res.get('relevant') is False:
                continue
            high = res.get('importance') == 'high'
            it.update(priority='high' if high else 'medium', title=str(res.get('headline') or it['title'])[:90], summary=fit(str(res.get('summary') or it['summary']), 200),
                      points=[str(x) for x in res['points']][:4], why=('**Important:** ' if high else '') + str(res['why']),
                      tryIt=str(res['tryIt']), long=[str(x) for x in (res.get('long') or [])][:3], ai=True)
        out.append(it)
    live = {i['url'] for i in items}
    CACHE_FILE.write_text(json.dumps({u: v for u, v in cache.items() if u in live}, ensure_ascii=False, indent=1))
    print(f'AI wrote {calls[0]} new summaries' if AI_KEY else 'No AI_API_KEY: using rule-based text')
    return out


def main():
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    items, seen = [], set()
    art_cache = json.loads(ARTICLE_FILE.read_text()) if ARTICLE_FILE.exists() else {}
    for source, url in FEEDS.items():
        try:
            gnews = url.startswith('gnews:')
            if gnews:
                url = 'https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q=' + urllib.parse.quote(url[6:] + ' when:90d')
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 DesignAITracker/1.0'})
            for attempt in range(3):
                if gnews:
                    time.sleep(3 + 8 * attempt)
                try:
                    xml = urllib.request.urlopen(req, timeout=20).read()
                    break
                except urllib.error.HTTPError as ex:
                    if ex.code != 429 or attempt == 2:
                        raise
            for title, link, pub, desc in entries(xml):
                d = parse_date(pub or '')
                title, text = clean_title(clean(title)), clean(desc)
                publisher = ''
                if gnews:
                    title, _, publisher = title.rpartition(' - ')
                    text = ''
                    if not title:
                        continue
                if not d or d < cutoff or not link.startswith('https://') or link in seen:
                    continue
                blob = title + ' ' + text
                matched = [k for k, r in KW_RE.items() if r.search(blob)]
                rel = relevance(title, text)
                if not (AI.search(blob) and matched) or rel < (6 if source in GENERAL_SOURCES else 3):
                    continue
                resolved = not gnews
                if gnews:
                    time.sleep(1)
                    real = gdecode(link)
                    if real:
                        if real in seen:
                            continue
                        link, resolved = real, True
                seen.add(link)
                if resolved and len(text) < 1500:
                    text = fetch_article(link, art_cache) or text
                sents = sentences(text)
                score = sum(len(KW_RE[k].findall(blob)) > 2 or bool(KW_RE[k].search(title)) for k in matched) + 2 * bool(HIGH.search(title)) + len(matched)
                high = score >= 5 and rel >= 6
                ranked = rank(sents, matched)
                pts = ranked[:4 if high else 2] or [title]
                summary = smart_summary(sents, title)
                long_paras = designer_long(sents, set(pts) | {summary}, high)
                why, tryit = advice(blob)
                items.append({
                    'date': f'{d.day} {d.strftime("%b")}', 'ts': d.timestamp(), 'source': source,
                    'title': title, 'summary': summary, 'publisher': publisher, 'url': link,
                    'rel': rel, 'size': len(text), '_text': text[:6000], 'gnews': gnews,
                    'keywords': matched[:5], 'priority': 'high' if high else 'medium',
                    'points': [bold(fit(p, 220 if high else 170), matched) for p in pts],
                    'why': ('**Important:** ' if high else '') + bold(why, matched),
                    'tryIt': tryit,
                    'long': [bold(x, matched) for x in long_paras],
                })
        except Exception as ex:
            print(f'skip {source}: {ex}', file=sys.stderr)
    live = {i['url'] for i in items}
    ARTICLE_FILE.write_text(json.dumps({u: t for u, t in art_cache.items() if u in live}, ensure_ascii=False))
    items = group(items)
    items.sort(key=lambda i: -i['ts'])
    for i in items:
        if not i['summary']:
            i['summary'] = meta_desc(i['url'])
    items = [i for i in items if i['summary']]
    items = apply_ai(items[:MAX_ITEMS])
    for i in items:
        for k in ('ts', 'rel', 'size', 'gnews', '_text', 'publisher'):
            del i[k]
    out = {'updated': datetime.now().strftime('%-d %B %Y'), 'keywords': KEYWORDS, 'items': items[:MAX_ITEMS]}
    Path(__file__).with_name('news.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f'{len(out["items"])} items from {len(FEEDS)} feeds')


if __name__ == '__main__':
    main()
