#!/usr/bin/env python3
"""Check what search engines and AI search see in site/, before it ships.

build.py runs it after writing; CI runs it on every push. It fails loudly on
the kind of slip that silently hides the site: a canonical on another domain,
a stray noindex, a page with no h1 or two, a robots.txt that blocks, a sitemap
that lists a page that is not there, or an internal link that leads nowhere.

    python src/check.py
"""
import os, re, sys
from urllib.parse import urlsplit

ORIGIN = "https://kadabracr.com"
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(os.path.dirname(HERE), "site")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def attr(tag, name):
    m = re.search(r'\s%s="([^"]*)"' % name, tag)
    return m.group(1) if m else None


def meta(page, key, value):
    """Content of every <meta key="value" content="...">, in order."""
    out = []
    for tag in re.findall(r"<meta\s[^>]*>", page):
        if attr(tag, key) == value:
            out.append(attr(tag, "content"))
    return out


def file_for(site, path):
    """The file a static host serves for an URL path, or None."""
    path = path.split("#")[0].split("?")[0]
    local = os.path.join(site, *[p for p in path.split("/") if p])
    if path.endswith("/"):
        local = os.path.join(local, "index.html")
    return local if os.path.isfile(local) else None


def check_page(site, origin, route, page, problems):
    def bad(msg):
        problems.append("%s: %s" % (route, msg))

    lang = re.search(r'<html[^>]*\slang="([^"]*)"', page)
    if not lang or not lang.group(1).startswith("es"):
        bad("<html lang> should be Spanish, found %r" % (lang and lang.group(1)))

    head = page.split("</head>")[0] if page.count("</head>") == 1 else ""
    if not head:
        bad("needs exactly one </head>")
    title = re.findall(r"<title>([^<]*)</title>", head)
    if len(title) != 1 or not title[0].strip():
        bad("needs exactly one non-empty <title>")
    desc = meta(head, "name", "description")
    if len(desc) != 1 or not (desc[0] or "").strip():
        bad("needs exactly one non-empty meta description")

    canon = [attr(t, "href") for t in re.findall(r"<link\s[^>]*>", head) if attr(t, "rel") == "canonical"]
    if canon != [origin + route]:
        bad("canonical should be %s, found %s" % (origin + route, canon))
    if meta(head, "property", "og:url") != [origin + route]:
        bad("og:url should be %s, found %s" % (origin + route, meta(head, "property", "og:url")))
    ogimg = meta(head, "property", "og:image")
    if len(ogimg) != 1 or not (ogimg[0] or "").startswith(origin + "/"):
        bad("og:image should be one URL on %s, found %s" % (origin, ogimg))
    elif not file_for(site, ogimg[0][len(origin):]):
        bad("og:image %s is not in site/" % ogimg[0])

    for robots in meta(page, "name", "robots") + meta(page, "name", "googlebot"):
        if re.search(r"noindex|none", robots or "", re.I):
            bad("meta robots says %r" % robots)

    if page.count("<h1") != 1:
        bad("needs exactly one <h1>, found %d" % page.count("<h1"))
    if len(re.findall(r"<main[\s>]", page)) != 1:
        bad("needs exactly one <main>")

    ids = set(re.findall(r'\sid="([^"]+)"', page))
    for kind, url in re.findall(r'\s(href|src)="([^"]*)"', page):
        if url.startswith("#"):
            if url[1:] not in ids:
                bad("%s=%s points to no id on the page" % (kind, url))
            continue
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.netloc.replace("www.", "") == urlsplit(origin).netloc:
            url = parts.path or "/"
        elif parts.scheme or url.startswith("//"):
            continue  # another site, mailto:, data: ...
        if not url.startswith("/"):
            bad("relative link %s: use a root path" % url)
        elif url.startswith("/_vercel/"):
            continue  # served by Vercel itself (Web Analytics), not a file in site/
        elif not file_for(site, url):
            bad("%s=%s leads to nothing in site/" % (kind, url))


def check_site(site=SITE, origin=ORIGIN):
    problems = []

    robots_path = os.path.join(site, "robots.txt")
    if not os.path.isfile(robots_path):
        problems.append("robots.txt is missing")
    else:
        robots = read(robots_path)
        if re.search(r"^\s*Disallow:\s*/\s*$", robots, re.M | re.I):
            problems.append("robots.txt blocks the whole site (Disallow: /)")
        if "Sitemap: %s/sitemap.xml" % origin not in robots:
            problems.append("robots.txt should point to %s/sitemap.xml" % origin)

    routes = []
    sitemap_path = os.path.join(site, "sitemap.xml")
    if not os.path.isfile(sitemap_path):
        problems.append("sitemap.xml is missing")
    else:
        for loc in re.findall(r"<loc>([^<]*)</loc>", read(sitemap_path)):
            if not loc.startswith(origin + "/"):
                problems.append("sitemap lists %s, outside %s" % (loc, origin))
            elif not file_for(site, loc[len(origin):]):
                problems.append("sitemap lists %s, which is not in site/" % loc)
            else:
                routes.append(loc[len(origin):])
        if not routes:
            problems.append("sitemap.xml lists no pages")

    # every page in site/ is in the sitemap, so none is left out by accident.
    for root, _, files in os.walk(site):
        for name in files:
            if name.endswith(".html"):
                rel = os.path.relpath(os.path.join(root, name), site).replace(os.sep, "/")
                route = "/" + (rel[: -len("index.html")] if rel.endswith("index.html") else rel)
                if route not in routes:
                    problems.append("%s is in site/ but not in sitemap.xml" % route)

    for route in routes:
        check_page(site, origin, route, read(file_for(site, route)), problems)

    return routes, list(dict.fromkeys(problems))  # one line per distinct problem


def main():
    routes, problems = check_site()
    if problems:
        print("check: %d problem(s)" % len(problems))
        for p in problems:
            print("  - " + p)
        sys.exit(1)
    print("check: ok (%d pages: canonical, noindex, h1, robots, sitemap, links)" % len(routes))


if __name__ == "__main__":
    main()
