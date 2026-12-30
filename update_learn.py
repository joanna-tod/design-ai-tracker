#!/usr/bin/env python3
"""Collect new UX/UI videos and courses into learn.json."""
import json, re, sys, time, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import update_news as un

YT = 'https://www.youtube.com/feeds/videos.xml?channel_id='
# Dedicated UX/UI channels: every video counts. Broad channels: only videos about design/UX.
UX_CHANNELS = ['UCQsVmhSa4X-G3lHlUtejzLA', 'UCVyRiMvfUNMA1UPlDPzG5Ow', 'UCZJkZy008cQjqkJeKpJu8tA', 'UCvBGFeXbBrq3W9_0oNLJREQ',
               'UC2oCugzU6W8-h95W7eBTUEg', 'UCw2R8kz3aotYtV9utqf0uaw', 'UCScRSwdX0t31gjk3MYXIuYQ', 'UC9eoGIHDcHY9eoG4r8nuXiA',
               'UCzAF54cHk1ZO82af-8E3qOQ', 'UC6UviZlijscv69oeuURTnZw', 'UCDs_0QFb2X9N_-ZMJPHs6_Q', 'UC9gLKB7_9OjPwbhuTpb7Zbw']
BROAD_CHANNELS = ['UCL0iAkpqV5YaIVG7xkDtS4Q', 'UCELSb-IYi_d5rYFOxWeOz5g', 'UCW5gUZ7lKGrAbLOkHv2xfbw', 'UCEDLeLo3HNQZiJOTR2svg2A',
                  'UCds72zs2EzQRmhqbLLCmD4A', 'UCJZv4d5rbIKd4QHMPkcABCw', 'UClKO7be7O9cUGL94PHnAeOA', 'UC-b3c7kxa5vU-bnmaROgvog']
COURSE_FEEDS = {
    'Coursera': 'https://blog.coursera.org/feed/',
    'UX Design Institute': 'https://www.uxdesigninstitute.com/blog/feed/',
    'Class Central': 'https://www.classcentral.com/report/feed/',
    'UX Beginner': 'https://www.uxbeginner.com/feed/',
    'UX Planet': 'https://uxplanet.org/feed',
    'NN/g': 'https://www.nngroup.com/feed/rss/',
    'Smashing': 'https://www.smashingmagazine.com/feed/',
    'Courses news': 'gnews:UX OR UI design new course OR certificate OR bootcamp',
    'Figma learning': 'gnews:Figma course OR tutorial OR workshop',
    'AI design courses': 'gnews:AI for UX designers course OR training',
}
LEARN = re.compile(r'\b(courses?|certificates?|certification|bootcamps?|tutorials?|training|classes|class|workshops?|masterclass|learn(?:ing)?|curriculum|syllabus|roadmap|guide)\b', re.I)
DESIGNY = re.compile(r'\b(UX|UI|user experience|user interface|product design\w*|interaction design|design systems?|Figma|usability|prototyp\w*|web design|visual design|accessibility)\b', re.I)
NOISE = re.compile(r'\b(awards?|giveaway|salary|salaries|how much can i make|hiring|job openings?|layoffs?|webinar replay)\b', re.I)
DAYS = 90
NS = {'a': 'http://www.w3.org/2005/Atom', 'media': 'http://search.yahoo.com/mrss/', 'yt': 'http://www.youtube.com/xml/schemas/2015'}


def get(url, tries=3):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 DesignAITracker/1.0'})
            return urllib.request.urlopen(req, timeout=20).read()
        except urllib.error.HTTPError as ex:
            if ex.code != 429 or n == tries - 1:
                raise
            time.sleep(10 * (n + 1))


def videos(cutoff):
    out = []
    for broad, ids in ((False, UX_CHANNELS), (True, BROAD_CHANNELS)):
        for cid in ids:
            try:
                root = ET.fromstring(get(YT + cid))
            except Exception as ex:
                print(f'skip channel {cid}: {ex}', file=sys.stderr)
                continue
            channel = un.clean(root.findtext('a:title', namespaces=NS))
            mine = []
            for e in root.findall('a:entry', NS):
                title = un.clean(e.findtext('a:title', namespaces=NS))
                link = e.find('a:link', NS).get('href')
                d = un.parse_date(e.findtext('a:published', namespaces=NS) or '')
                desc = un.clean(e.findtext('media:group/media:description', namespaces=NS) or '')
                thumb = e.find('media:group/media:thumbnail', NS)
                if not d or d < cutoff or NOISE.search(title) or re.search(r'#shorts|/shorts/', title + link, re.I):
                    continue
                if broad and un.relevance(title, desc[:600]) < 3:
                    continue
                summary = un.smart_summary(un.sentences(desc[:800]), title, 180)
                mine.append({'title': title, 'channel': channel, 'date': f'{d.day} {d.strftime("%b")}', 'ts': d.timestamp(), 'url': link,
                             'thumb': thumb.get('url') if thumb is not None else '', 'summary': summary})
            out += mine[:3]
    out.sort(key=lambda v: -v['ts'])
    return out[:30]


def courses(cutoff):
    out, seen, titles = [], set(), set()
    for source, url in COURSE_FEEDS.items():
        try:
            gnews = url.startswith('gnews:')
            if gnews:
                time.sleep(3)
                url = 'https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q=' + urllib.parse.quote(url[6:] + ' when:90d')
            for title, link, pub, desc in un.entries(get(url)):
                d = un.parse_date(pub or '')
                title, text, publisher = un.clean_title(un.clean(title)), un.clean(desc), ''
                if gnews:
                    title, _, publisher = title.rpartition(' - ')
                    text = ''
                if not title or not d or d < cutoff or not link.startswith('https://') or link in seen:
                    continue
                blob = title + ' ' + text[:800]
                if not (LEARN.search(title) and DESIGNY.search(blob)) or un.OFF_TOPIC.search(title) or NOISE.search(title) or title.lower() in titles:
                    continue
                seen.add(link)
                titles.add(title.lower())
                kind = 'Course' if re.search(r'\b(courses?|certificates?|bootcamps?|curriculum|masterclass|classes)\b', title, re.I) else 'Guide'
                out.append({'title': title, 'source': publisher or source, 'kind': kind, 'date': f'{d.day} {d.strftime("%b")}', 'ts': d.timestamp(),
                            'url': link, 'summary': un.smart_summary(un.sentences(text), title, 180)})
        except Exception as ex:
            print(f'skip {source}: {ex}', file=sys.stderr)
    out.sort(key=lambda c: -c['ts'])
    return out


def main():
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    v, c = videos(cutoff), courses(cutoff)
    for x in c:
        if not x['summary']:
            real = un.gdecode(x['url']) if 'news.google.com' in x['url'] else x['url']
            if real:
                x['url'] = real
                x['summary'] = un.meta_desc(real)
    v, c = [x for x in v if x['summary']], [x for x in c if x['summary']][:30]
    for x in v + c:
        del x['ts']
    Path(__file__).with_name('learn.json').write_text(json.dumps({'updated': datetime.now().strftime('%-d %B %Y'), 'videos': v, 'courses': c}, ensure_ascii=False, indent=1))
    print(f'{len(v)} videos, {len(c)} courses/guides')


if __name__ == '__main__':
    main()
