"""Read-only discovery probe. HTTP access and markup hints do not certify a feed."""
import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser


TARGETS = {
    "inactives_article": "https://www.nfl.com/news/2025-nfl-season-week-1-sunday-inactives",
    "inactives_index": "https://www.nfl.com/inactives/",
    "team_roster": "https://www.nfl.com/teams/kansas-city-chiefs/roster",
    "league_activations": "https://www.nfl.com/transactions/league/roster-activations/",
    "club_transactions": "https://www.chiefs.com/team/transactions/",
    "club_depth_chart": "https://www.chiefs.com/team/depth-chart",
    "injury_reports": "https://www.nfl.com/injuries/",
}


class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.published = set()
        self.time_elements = 0
        self.player_links = set()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "meta" and (attrs.get("property") == "article:published_time"
                              or attrs.get("itemprop") == "datePublished"):
            if attrs.get("content"):
                self.published.add(attrs["content"])
        if tag == "time" and attrs.get("datetime"):
            self.time_elements += 1
        href = attrs.get("href") or ""
        if tag == "a" and re.search(r"/(?:players|team/players-roster)/[^/?#]+", href):
            self.player_links.add(href)


def probe(target):
    label, url = target
    report = {"source": label, "url": url}
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "BIJAN-source-audit/0.3.6.4"})
        with urllib.request.urlopen(request, timeout=12) as response:
            markup = Markup()
            html = response.read(2_000_000).decode("utf-8", errors="replace")
            markup.feed(html)
            report.update(http=response.status, final_url=response.url,
                          published=sorted(markup.published), dated_elements=markup.time_elements,
                          player_links=len(markup.player_links),
                          gsis_format_tokens=len(set(re.findall(r"\b00-\d{7}\b", html))))
    except urllib.error.HTTPError as error:
        report.update(http=error.code)
    except (OSError, ValueError) as error:
        report.update(error=str(error))
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github-annotations", action="store_true")
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for report in pool.map(probe, TARGETS.items()):
            prefix = "::notice file=scripts/probe_official_sources.py,line=1::" if args.github_annotations else ""
            print(prefix + json.dumps(report))
