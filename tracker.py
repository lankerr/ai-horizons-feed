"""Use AI News Tracker's published issues for discovery, then read publisher evidence."""
import hashlib
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from collect import TZ, fetch, record, tidy

REPO = "aredwan-xyz/ai-news-tracker"
PUBLISHERS = {
    "Apple ML Research": {"machinelearning.apple.com"},
    "OpenAI News": {"openai.com"},
    "Google AI Blog": {"blog.google"},
    "Google DeepMind": {"deepmind.google"},
    "NVIDIA AI": {"blogs.nvidia.com"},
    "Microsoft AI": {"blogs.microsoft.com"},
    "Meta AI": {"ai.meta.com"},
    "Anthropic": {"www.anthropic.com", "anthropic.com"},
    "Hugging Face": {"huggingface.co"},
}
ENTRY = re.compile(r"^- \*\*\[(?P<title>.+?)\]\((?P<url>https?://.+?)\)\*\*(?:\s.*)?$")
WHEN = re.compile(r"<sub>[^0-9A-Za-z]*(.+?)</sub>")


def entries(markdown):
    rows = []
    group = ""
    for line in markdown.splitlines():
        if line.startswith("#"):
            group = line[4:].strip() if line.startswith("### ") else ""
            continue
        match = ENTRY.fullmatch(line.strip())
        if group and match:
            rows.append(dict(source=group, title=unescape(match["title"]), url=match["url"], date=""))
        elif rows and group and (stamp := WHEN.search(line)):
            raw = stamp[1].strip()
            try:
                dt = parsedate_to_datetime(raw)
            except (ValueError, TypeError):
                try:
                    dt = datetime.fromisoformat(raw)
                except ValueError:
                    continue
            if dt.tzinfo:
                rows[-1]["date"] = dt.astimezone(TZ).date().isoformat()
    tally = re.search(r"^_(\d+) stories\b", markdown, re.MULTILINE)
    if not tally or int(tally[1]) != len(rows):
        raise ValueError("日报格式或条目计数有变化，请核查上游归档")
    return rows


def route(row, since, until):
    source = row["source"]
    if source == "AWS Machine Learning":
        return "云服务专栏"
    if source not in PUBLISHERS:
        return "媒体或社区线索"
    url = urlsplit(row["url"])
    if url.scheme != "https" or url.netloc.lower() not in PUBLISHERS[source]:
        return "原文域名待核"
    if any(part in url.path.lower() for part in ("/business/customer-stories/", "/customer-stories/")):
        return "厂商客户案例"
    if source == "Hugging Face":
        parts = url.path.strip("/").split("/")
        if not (parts[0] == "blog" and (len(parts) == 2 or
                len(parts) == 3 and parts[1] in {"allenai", "ibm-research", "huggingface"})):
            return "社区作者身份待核"
    if not row["date"] or not str(since) <= row["date"] <= str(until):
        return "日期缺失或超窗"
    return ""


def read_primary(row, cache):
    page = BeautifulSoup(fetch(row["url"], cache, 86400), "html.parser")
    # Prefer the body containing the headline. Some sites use <article> only for related links.
    for tag in page.select("aside, nav, footer, script, style, form"):
        tag.decompose()
    title = page.find("h1")
    areas = [title.find_parent("article") if title else None,
             title.find_parent("main") if title else None, page.find("main"), page.find("article")]
    for area in areas:
        if area is None:
            continue
        paragraphs = (tidy(p.get_text(" ", strip=True)) for p in area.select("p"))
        excerpt = " ".join(dict.fromkeys(p for p in paragraphs if len(p) >= 45))
        if len(excerpt) >= 100:
            break
    else:
        raise ValueError("原文缺少足够的可核段落")
    item = record(row["source"], "项目技术动态", row["title"], date.fromisoformat(row["date"]),
                  row["url"], excerpt, row["source"])
    if row["source"] == "Hugging Face":
        values = {int(m[1]) for tag in page.select('[role="checkbox"]')
                  if (m := re.fullmatch(r"Upvote\s+(\d+)", tidy(tag.get_text(" ", strip=True))))}
        if len(values) == 1:
            path = cache / hashlib.sha256(row["url"].encode()).hexdigest()
            observed = datetime.fromtimestamp(path.stat().st_mtime, TZ).isoformat(timespec="seconds")
            item["signals"].append(dict(metric="HF 博文单篇累计赞", value=values.pop(), observed=observed,
                                        url=row["url"], subject=row["url"]))
    return item


def read_issue(day, since, cache, ref="main", file=None):
    path = f"news/{day}.md"
    archive = f"https://github.com/{REPO}/blob/{ref}/{path}"
    if file:
        raw = file.read_bytes()
        archive = None
    else:
        raw = fetch(f"https://raw.githubusercontent.com/{REPO}/{ref}/{path}", cache, 3600)
    if not re.search(rf"^# .*{day}\s*$", raw.decode("utf-8-sig").splitlines()[0] if raw else ""):
        raise ValueError("归档标题中的日期与所选日报不符")
    rows = entries(raw.decode("utf-8-sig"))
    counts = Counter()
    leads = []
    seen = set()
    for row in rows:
        reason = route(row, since, day)
        if not reason and row["url"] in seen:
            reason = "同一期原文重复"
        seen.add(row["url"])
        if reason:
            counts[reason] += 1
        else:
            leads.append(row)

    def verify(row):
        try:
            return read_primary(row, cache), ""
        except (requests.RequestException, ValueError) as exc:
            return None, f"{row['url']} {type(exc).__name__}"

    items, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as workers:
        for item, error in workers.map(verify, leads):
            if item:
                items.append(item)
            else:
                errors.append(error)
    counts["原文未取到可核段落"] += len(errors)
    counts["进入采编池"] += len(items)
    return items, dict(source="AI News Tracker", issue=str(day), archive=archive,
                       sha256=hashlib.sha256(raw).hexdigest(), upstream=len(rows),
                       by_source=dict(Counter(r["source"] for r in rows)), routing=dict(counts),
                       count=len(items), state="部分成功" if errors else "成功", errors=errors)


def latest_issue(today, since, cache):
    for offset in range(4):
        day = today - timedelta(days=offset)
        if day < since:
            break
        try:
            return read_issue(day, since, cache)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise
    return [], dict(source="AI News Tracker", count=0, state="暂无当期归档", errors=[])
