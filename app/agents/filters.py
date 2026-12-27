"""Tells employers apart from job boards, directories and "top 10 companies" articles."""
import re
from urllib.parse import urlsplit

from app.store import company_key

# Hosts that list other people's companies or vacancies. A page here is never "the company".
AGGREGATORS = ("indeed.", "naukri.com", "linkedin.com", "glassdoor.", "foundit.in", "monster.", "shine.com",
               "internshala.com", "instahyre.com", "hirist.", "cutshort.io", "apna.co", "simplyhired.",
               "ziprecruiter.", "jooble.", "talent.com", "wellfound.com", "clutch.co", "goodfirms.co",
               "designrush.com", "themanifest.com", "techbehemoths.com", "sortlist.", "crunchbase.com",
               "ambitionbox.com", "justdial.com", "medium.com", "reddit.com", "quora.com", "youtube.com",
               "wikipedia.org", "facebook.com", "instagram.com", "twitter.com", "x.com", "github.com",
               "tracxn.com", "zaubacorp.com", "builtin.com", "yourstory.com", "inc42.com")
BOARD_NAMES = {company_key(n) for n in (
    "Indeed", "Naukri", "LinkedIn", "Glassdoor", "Foundit", "Shine", "Internshala", "Instahyre", "Hirist",
    "Cutshort", "Apna", "SimplyHired", "ZipRecruiter", "Jooble", "Talent.com", "Wellfound", "Clutch",
    "GoodFirms", "Confidential", "Hiring Company")}
_LISTICLE = re.compile(r"(?i)\b(top|best|leading)\s+(\d+\s+)?[\w\s/&-]{0,30}(companies|startups|firms|agencies)\b"
                       r"|\b\d+\+?\s+(best|top)\b|\blist of\b|\b\d[\d,]*\+?\s+[\w\s/&-]{0,30}(jobs|vacancies)\b")


def is_aggregator(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == a.rstrip(".") or host.endswith("." + a) or (a.endswith(".") and (host.startswith(a)
               or f".{a}" in host)) for a in AGGREGATORS)


def is_board_name(company: str) -> bool:
    return company_key(company) in BOARD_NAMES


def is_listicle(title: str) -> bool:
    return bool(_LISTICLE.search(title))


def owns_domain(company: str, url: str) -> bool:
    """True when the address looks like the company's own site."""
    labels = [p for p in (urlsplit(url).hostname or "").lower().split(".")
              if p not in ("www", "com", "in", "co", "io", "ai", "net", "org", "tech", "careers", "blog", "app", "dev")]
    name = company_key(company)
    words = [w for w in re.findall(r"[a-z0-9]+", company.lower()) if len(w) >= 4 and company_key(w) == w]
    for label in (x.replace("-", "") for x in labels):
        if len(label) >= 4 and (label in name or name in label or any(w in label for w in words)):
            return True
        if label == name:
            return True
    return False
