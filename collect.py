"""Collect public first-party evidence. Popularity is joined separately by exact ID."""
import hashlib
import json
import os
import posixpath
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from uuid import uuid4
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=8))
CONFIG = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
DAY = re.compile(r"(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})")


def now():
    return datetime.now(TZ)


def tidy(value):
    return " ".join(str(value or "").split())


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + uuid4().hex)
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def fetch(url, cache, ttl=3600):
    key = hashlib.sha256(url.encode()).hexdigest()
    path = cache / key
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        return path.read_bytes()
    response = requests.get(url, timeout=(6, 20), headers={"User-Agent": "BIT-AI-Horizons-editorial/0.1"})
    response.raise_for_status()
    atomic(path, response.content)
    return response.content


def record(source, kind, title, day, url, excerpt, group, **extra):
    return dict(id=hashlib.sha256(url.encode()).hexdigest()[:16], source=source, kind=kind,
                title=tidy(title), date=day.isoformat(), url=url, excerpt=tidy(excerpt)[:2300],
                group=group, signals=[], **extra)


def site_articles(site, since, today, cache):
    soup = BeautifulSoup(fetch(site["url"], cache), "html.parser")
    links = {}
    for a in soup.select(site["links"]):
        u = urlsplit(urljoin(site["url"], a["href"]))
        if u.hostname != urlsplit(site["url"]).hostname or not re.search(site.get("path", r"\.s?html?$"), u.path):
            continue
        # A few CAS templates contain literal /../../ prefixes in absolute URLs.
        url = urlunsplit(("https", u.netloc, posixpath.normpath(u.path), "", ""))
        links.setdefault(url, None)
    if not links:
        raise ValueError("列表没有识别到文章链接")
    items, errors = [], []
    for url in list(links)[:28]:
        try:
            page = BeautifulSoup(fetch(url, cache, 86400), "html.parser")
            meta = {str(x.get("name", "")).lower(): x.get("content", "") for x in page.select("meta[name]")}
            day_text = meta.get("pubdate") or " ".join(x.get_text(" ", strip=True) for x in page.select("span.zuozhe, span.left, h4"))
            match = DAY.search(day_text)
            if not match:
                raise ValueError("缺少文章发布日期")
            day = date(*map(int, match.groups()))
            if not since <= day <= today:
                continue
            blocks = [p.get_text(" ", strip=True) for box in page.select(site["body"]) for p in box.select("p")]
            excerpt = " ".join(dict.fromkeys(x for x in blocks if x))
            if len(excerpt) < 35:
                raise ValueError("缺少可用正文")
            title = meta.get("articletitle") or re.split(r"----| - 上海人工智能实验室", page.title.get_text(strip=True))[0]
            items.append(record(site["name"], "机构原文", title, day, url, excerpt, site["name"]))
        except (requests.RequestException, ValueError, AttributeError) as exc:
            errors.append(f"{url} {type(exc).__name__}: {str(exc)[:90]}")
    return items, errors


def papers(category, since, today, cache):
    root = ElementTree.fromstring(fetch("https://arxiv.org/rss/" + category, cache))
    channel = root.find("channel")
    if channel is None:
        raise ValueError("未取得 RSS channel")
    items = []
    for item in channel.findall("item"):
        url = item.findtext("link", "").strip()
        if not re.fullmatch(r"https://arxiv.org/abs/\d{4}\.\d{4,5}(?:v\d+)?", url):
            continue
        day = parsedate_to_datetime(item.findtext("pubDate")).astimezone(TZ).date()
        if since <= day <= today:
            url = re.sub(r"v\d+$", "", url)
            desc = item.findtext("description", "").partition("Abstract:")[-1]
            items.append(record("arXiv · " + category, "论文公告", item.findtext("title"), day,
                                url, desc, category, arxiv=url.rsplit("/", 1)[1]))
    return items, []


def project_feed(project, since, today, cache):
    channel = ElementTree.fromstring(fetch(project["url"], cache)).find("channel")
    if channel is None:
        raise ValueError("项目 RSS 缺少 channel")
    items = []
    for post in channel.findall("item"):
        day = parsedate_to_datetime(post.findtext("pubDate")).astimezone(TZ).date()
        url = post.findtext("link", "")
        if not since <= day <= today or urlsplit(url).hostname != urlsplit(project["url"]).hostname:
            continue
        html = post.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or post.findtext("description", "")
        excerpt = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        if len(excerpt) > 30:
            items.append(record(project["name"], "项目技术动态", post.findtext("title"), day, url,
                                excerpt, project["name"]))
    return items, []


def package(name, since, today, cache):
    data = json.loads(fetch(f"https://pypi.org/pypi/{name}/json", cache))
    items = []
    for ver, files in data["releases"].items():
        if not re.fullmatch(r"\d+(?:\.\d+)+", ver):
            continue
        dates = [f["upload_time_iso_8601"] for f in files if not f.get("yanked")]
        if not dates:
            continue
        day = datetime.fromisoformat(min(dates)).astimezone(TZ).date()
        if not since <= day <= today:
            continue
        info = json.loads(fetch(f"https://pypi.org/pypi/{name}/{ver}/json", cache, 86400))["info"]
        title = name + " " + ver
        evidence = f"{title} was uploaded to PyPI on {day.isoformat()} (Asia/Shanghai). Package description: {info.get('summary') or name}."
        items.append(record("PyPI · " + name, "软件发布", title, day, f"https://pypi.org/project/{name}/{ver}/",
                            evidence, name, package=name))
    return items, []


def model_cards(owner, since, today, cache):
    api = "https://www.modelscope.cn/openapi/v1/models"
    params = urlencode({"owner":owner, "page_size":50, "sort":"last_modified"})
    payload = json.loads(fetch(api + "?" + params, cache))
    items, errors = [], []
    for brief in payload["data"]["models"]:
        ident = brief["id"]
        if not re.fullmatch(re.escape(owner) + r"/[\w.-]+", ident, re.I) or brief.get("private"):
            continue
        day = datetime.fromisoformat(brief["created_at"]).astimezone(TZ).date()
        if not since <= day <= today:
            continue
        detail = api + "/" + ident
        try:
            card = json.loads(fetch(detail, cache))["data"]
            if card.get("id") != ident:
                raise ValueError("模型仓库标识不匹配")
            readme = BeautifulSoup(card.get("readme") or "", "html.parser").get_text(" ", strip=True)
            readme = re.sub(r"!\[[^\]]*\]\([^)]*\)|https?://[^\s)]+", "", readme)
            excerpt = f"魔搭模型仓库 {ident}，建库日期 {day}，许可字段 {card.get('license') or '待核'}。"
            item = record("魔搭 · " + owner, "模型仓库", ident, day, "https://www.modelscope.cn/models/" + ident,
                          excerpt + tidy(readme), owner)
            observed = now().isoformat(timespec="seconds")
            for field, metric in [("downloads", "魔搭单仓累计下载"), ("likes", "魔搭单仓累计点赞")]:
                if type(card.get(field)) is int and card[field] >= 0:
                    item["signals"].append(dict(metric=metric, value=card[field], observed=observed, url=detail, subject=ident))
            items.append(item)
        except (ValueError, KeyError, requests.RequestException) as exc:
            errors.append(f"{detail} {type(exc).__name__}")
    return items, errors


def acquire(since, today, cache):
    jobs = [(x["name"], site_articles, x) for x in CONFIG["sites"]]
    jobs.extend((x["name"], project_feed, x) for x in CONFIG["project_feeds"])
    jobs.extend(("arXiv · " + x, papers, x) for x in CONFIG["paper_feeds"])
    jobs.extend(("PyPI · " + x, package, x) for x in CONFIG["packages"])
    jobs.extend(("魔搭 · " + x, model_cards, x) for x in CONFIG["model_publishers"])
    unique, logs = {}, []

    def run(job):
        name, fn, arg = job
        try:
            items, errors = fn(arg, since, today, cache)
            return items, dict(source=name, count=len(items), state="部分成功" if errors else "成功", errors=errors)
        except (ValueError, requests.RequestException, ElementTree.ParseError, KeyError) as exc:
            return [], dict(source=name, count=0, state="失败", errors=[str(exc)[:200]])

    with ThreadPoolExecutor(max_workers=7) as workers:
        for items, log in workers.map(run, jobs):
            logs.append(log)
            for item in items:
                if item["id"] in unique and item.get("arxiv"):
                    unique[item["id"]]["categories"].append(item["group"])
                else:
                    if item.get("arxiv"):
                        item["categories"] = [item["group"]]
                    unique[item["id"]] = item
    return list(unique.values()), logs


def measure(items, today, cache):
    logs = []
    lookup = {x["arxiv"]: x for x in items if x.get("arxiv")}
    measured = now().isoformat(timespec="seconds")
    # Daily cache paths make the recorded observation date unambiguous.
    cache = cache / today.isoformat()
    for age in range(3):
        day = today - timedelta(days=age)
        url = f"https://huggingface.co/api/daily_papers?date={day}"
        try:
            rows = json.loads(fetch(url, cache, 86400))
            if not isinstance(rows, list):
                raise ValueError("意外的热度数据格式")
            for row in rows:
                paper = row["paper"]
                target = lookup.get(paper["id"])
                votes = paper.get("upvotes")
                if target and type(votes) is int and votes >= 0 and not target["signals"]:
                    target["signals"].append(dict(metric="HF Papers 单篇累计赞", value=votes,
                        observed=measured, url=url, subject=paper["id"]))
        except (requests.RequestException, KeyError, ValueError) as exc:
            logs.append(f"{url} {type(exc).__name__}")
    for name in sorted({x["package"] for x in items if x.get("package")}):
        url = f"https://pypistats.org/api/packages/{name}/recent"
        try:
            stats = json.loads(fetch(url, cache, 86400))
            n = stats["data"]["last_week"]
            if stats["package"].lower() != name or type(n) is not int or n < 0:
                raise ValueError("下载量校验失败")
            for item in items:
                if item.get("package") == name:
                    item["signals"].append(dict(metric="PyPI 整包近7天下载", value=n, observed=measured,
                                                url=url, subject=name))
        except (requests.RequestException, KeyError, ValueError) as exc:
            logs.append(f"{url} {type(exc).__name__}")
    return logs
