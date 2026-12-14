"""Replay known, dated notices against independent native search receipts.

A match measures reproducibility under a broad seed, not completion of a full
Boolean recipe, a site, or a date range. No search result is imported here.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from unicodedata import normalize
from urllib.parse import quote, urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .fetch import canonical_url
from .native_search import parse_epoint
from .paths import public_dir
from .pipeline import load
from .source_scan import in_scope

BEIJING = ZoneInfo("Asia/Shanghai")
CORE_SITES = {
    "ggzy-jiangxi": ("江西公共资源交易平台", ["www.jxsggzy.cn"]),
    "ggzy-shaanxi": ("陕西公共资源交易平台", ["www.sxggzyjy.cn"]),
    "ggzy-chongqing": ("重庆公共资源交易平台", ["www.cqggzy.com"]),
    "aggregator_jianyu360": ("剑鱼标讯", ["jianyu360.cn"]),
}
COUNT_KEYS = ("known", "found", "missed", "unresolved", "not_tested", "pages",
              "unverified_pages", "failed_pages", "outside_or_unknown", "unavailable_bodies",
              "unverified_links")
FIELDS = {"title", "fulltext", "title_or_fulltext"}


def local_day(stamp):
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return t.astimezone(BEIJING).date().isoformat() if t.tzinfo else None
    except ValueError:
        return None


def valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def key(text):
    return re.sub(r"\s+", "", normalize("NFKC", text or "")).casefold()


def registered_sites(root):
    """New Epoint adapters qualify on their first dated run, only for registered domains."""
    sites = CORE_SITES.copy()
    adapters = {s["source_id"] for s in load(root / "config/native_search.json", [])
                if s.get("adapter", "epoint") in {"epoint", "jiangsu"}}
    for site in load(root / "config/source_catalog.json", []):
        if (site["id"] in adapters or site["id"].startswith("ggzy-")) and site.get("domains"):
            sites[site["id"]] = site["name"], site["domains"]
    return sites


def own_url(value, domains):
    try:
        p = urlsplit(value or "")
        if in_scope(value or "", domains) and p.username is None and (p.path.strip("/") or p.query):
            return canonical_url(value)
    except ValueError:
        pass
    return ""


def verified_body(public, item, url):
    """Only a matching signed-off announcement body qualifies. Ignore files from other events."""
    for doc in item.get("fullTexts", []):
        if doc.get("kind") != "公告正文" or canonical_url(doc.get("url") or "") != url:
            continue
        path = doc.get("path") or ""
        if not re.fullmatch(r"bodies/[0-9a-f]{64}\.json", path):
            continue
        try:
            raw = (public / path).read_bytes()
            if sha256(raw).hexdigest() != Path(path).stem:
                continue
            blob = json.loads(raw)
            if (blob.get("kind") == "公告正文" and blob.get("sha256")
                    and blob["sha256"] == doc.get("sha256")
                    and canonical_url(blob.get("url") or "") == url and blob.get("text")):
                return blob["text"]
        except (ValueError, OSError):
            continue
    return ""


def raw_rows(root, domains, query, page):
    """Reconstruct native rows from actual saved pages. Fail closed on missing or reused evidence."""
    path = Path(page["evidence"])
    if path.parent != Path("data/native-search/evidence"):
        raise ValueError("invalid evidence path")
    raw = (root / path).read_bytes()
    if query["source_id"] == "ggzy-chongqing":
        if path.stem != "cq-" + sha256(raw).hexdigest():
            raise ValueError("corrupt HTML")
        soup = BeautifulSoup(raw.decode(), "html.parser")
        if not soup.find("input", value=query["keyword"]):
            raise ValueError("wrong keyword")
        rows = []
        for node in soup.select('li a[href*="/searchDetail/"]'):
            stamp = re.search(r"发布时间：\s*(\d{4}-\d{2}-\d{2})", node.find_parent("li").get_text())
            rows.append(dict(url=urljoin("https://www.cqggzy.com/", node["href"]),
                             title=node.get_text(), published_at=stamp[1] if stamp else None))
    else:
        # Old filenames were digests of the raw HTTP response alone. Check
        # the request below for both formats, and the full hash for new files.
        if path.stem.startswith("epoint-") and path.stem != "epoint-" + sha256(raw).hexdigest():
            raise ValueError("corrupt receipt")
        data = json.loads(raw)
        payload = data["payload"]
        if not (own_url(data["url"], domains) and local_day(data.get("read_at")) == query["end"]
                and payload["pn"] == page["offset"] and payload["fields"] == "title;content"
                and str(payload["noParticiple"]) == "1"):
            raise ValueError("wrong request or date")
        response = data["response"]
        if isinstance(response.get("content"), str):
            response = json.loads(response["content"])
        if response.get("result", {}).get("error"):
            raise ValueError("search returned an error")
        if query["source_id"] == "ggzy-jiangsu":
            # This portal alone uses encodeURIComponent and an infodatepx range.
            expected = dict(fieldName="infodatepx", startTime=query["start"] + " 00:00:00",
                            endTime=query["end"] + " 23:59:59")
            if not (payload["wd"] == quote(query["keyword"], safe="~!*'()")
                    and payload["time"] == [expected] and payload["sdt"] == payload["edt"] == ""):
                raise ValueError("wrong Jiangsu search scope")
            for item in response["result"]["records"]:
                item["webdate"] = local_day(item.get("infodatepx")) or item.get("infodatepx")
        elif not (payload["wd"] == query["keyword"] and payload["sdt"][:10] == query["start"]
                  and payload["edt"][:10] == query["end"]):
            raise ValueError("wrong search scope")
        parsed = parse_epoint(response, urljoin(data["url"], "/"))
        if parsed["total"] != page["total"]:
            raise ValueError("wrong total")
        rows = parsed["records"]
    if len(rows) != page["rows"]:
        raise ValueError("wrong row count")
    return rows


def current_query(q, day, start, digest):
    return (not q.get("superseded") and q.get("id")
            and q.get("recipe_sha256") == digest and local_day(q.get("checked_at")) == day
            and q.get("start") == start and q.get("end") == day and q.get("keyword")
            and q.get("field") in FIELDS and q.get("status") in {"ok", "partial_error"}
            and q.get("provider") in {"native_public_browser_json", "native_public_json",
                                      "native_public_browser"})


def inspect_query(root, domains, q, counts, hits):
    """A partial search can reproduce individual notices, but cannot prove absence."""
    rows = {}
    source = q["source_id"]
    # Some result cards launch a different page. Only accept ordinary list
    # links explicitly verified by the Jiangsu browser adapter.
    verified = {(own_url(r.get("url"), domains), key(r.get("title")), r.get("published_at"))
                for r in q.get("records", []) if r.get("link_verified") is True}
    expected_offset = 0
    invalid = False
    for page in q.get("pages", []):
        if page.get("status") != "ok":
            counts["failed_pages"] += 1
            invalid = True
            continue
        counts["pages"] += 1
        if source == "aggregator_jianyu360":
            # The public adapter does not verify title↔popup or publication date.
            continue
        # Non-contiguous and duplicate pages can still contain attributable
        # individual matches, but may not be used as negative evidence.
        if page.get("offset") != expected_offset or page.get("total") != q.get("reported_total"):
            invalid = True
        try:
            observed = raw_rows(root, domains, q, page)
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            counts["unverified_pages"] += 1
            invalid = True
            continue
        expected_offset += len(observed)
        for row in observed:
            url = own_url(row.get("url"), domains)
            stamp = row.get("published_at")
            if not (url and valid_date(stamp) and q["start"] <= stamp <= q["end"]):
                counts["outside_or_unknown"] += 1
                invalid = True
                continue
            if source == "ggzy-jiangsu" and (url, key(row.get("title")), stamp) not in verified:
                counts["unverified_links"] += 1
                invalid = True
                continue
            if url in rows:
                invalid = True
            rows[url] = row
            hits[url].append((q, row, page.get("offset")))
    return (source != "aggregator_jianyu360" and not invalid and q.get("status") == "ok"
            and q.get("pagination_complete") and q.get("stop_reason") == "exhausted"
            and q.get("field_verified") and q.get("date_verified")
            and bool(q.get("pages")) and len(rows) == q.get("reported_total"))


def where(keyword, field, title, body, snippet=""):
    term = key(keyword)
    if not term:
        return None
    if field != "fulltext" and term in key(title):
        return "title"
    if field != "title" and term in key(body):
        return "body"
    if field != "title" and term in key(snippet):
        return "snippet"
    return None


def check_item(item, titles, body, matches, queries, source):
    conflicts = set()
    for q, row, offset in matches:
        if row["published_at"] != (local_day(item["publishedAt"]) or item["publishedAt"]):
            conflicts.add("date_mismatch")
        elif not key(row["title"]) or key(row["title"]) not in titles:
            conflicts.add("title_mismatch")
        else:
            field = where(q["keyword"], q["field"], row["title"], body, row.get("snippet"))
            if field:
                return dict(status="found", query_id=q["id"], keyword=q["keyword"],
                            field=field, offset=offset, listing_title=row["title"])
            conflicts.add("keyword_unverified")
    if conflicts:
        return dict(status="unresolved", reason=",".join(sorted(conflicts)))
    if source == "aggregator_jianyu360" and queries:
        return dict(status="not_tested", reason="title_only_no_verified_url_date")
    attempted = []
    for q, complete in queries:
        if where(q["keyword"], q["field"], item["title"], body):
            if complete:
                return dict(status="missed", reason="not_returned_by_checked_seed",
                            query_id=q["id"], keyword=q["keyword"])
            attempted.append(q["id"])
    if attempted:
        return dict(status="unresolved", reason="incomplete_or_unverified_search", queries=attempted)
    return dict(status="not_tested", reason="no_matching_seed" if queries else "no_current_receipt")


def audit(root, day, digest, previous, receipts):
    start = (date.fromisoformat(day) - timedelta(days=364)).isoformat()
    baseline = local_day(previous.get("builtAt"))
    if not baseline or not start <= baseline < day or not previous.get("archiveProjects") or not digest:
        raise ValueError("Require an earlier dated source snapshot and current vocabulary SHA")
    registry = registered_sites(root)
    prior_titles = defaultdict(set)
    current = defaultdict(dict)
    for q in receipts:
        source = q.get("source_id")
        if source not in registry:
            continue
        if current_query(q, day, start, digest):
            current[source][q["id"]] = q
        elif (local_day(q.get("checked_at")) == baseline and q.get("end") == baseline
              and not q.get("superseded") and q.get("provider", "").startswith("native_public")):
            # Some sites expose an official listing title distinct from the body project name.
            for r in q.get("records", []):
                if r.get("link_verified") is not False and r.get("title"):
                    prior_url = own_url(r.get("url"), registry[source][1])
                    prior_titles[source, prior_url, r.get("published_at")].add(key(r["title"]))
    sites, details = [], []
    for source, (name, domains) in registry.items():
        if source not in CORE_SITES and source not in current:
            continue
        counts, hits, seen = Counter(), defaultdict(list), set()
        queries = [(q, inspect_query(root, domains, q, counts, hits)) for q in current[source].values()]
        for item in previous["archiveProjects"]:
            url = own_url(item.get("sourceUrl"), domains)
            if (not url or url in seen or item.get("sharedSource") or item.get("intelligenceType") != "心理采购"
                    or item.get("sourceQuality") != "正文已取得"):
                continue
            stamp = local_day(item.get("publishedAt")) or item.get("publishedAt")
            if not valid_date(stamp) or not start <= stamp <= baseline:
                continue
            body = verified_body(public_dir(root), item, url)
            if not body:
                counts["unavailable_bodies"] += 1
                continue
            seen.add(url)
            prior = prior_titles[source, url, stamp]
            titles = prior | {key(item.get("title"))}
            outcome = check_item(item, titles, body, hits[url], queries, source)
            counts["known"] += 1
            counts[outcome["status"]] += 1
            details.append(dict(source_id=source, url=url, title=item.get("title"), in_prior_listing=bool(prior),
                                published_at=stamp, **outcome))
        notes = []
        if not queries:
            notes.append("缺少同日同版检索回执")
        if source == "aggregator_jianyu360" and queries:
            notes.append("公开列表未核实标题与原文链接、日期的对应关系")
        if counts["unresolved"]:
            notes.append("未复现或字段、分页仍待核对")
        if counts["unverified_pages"]:
            notes.append(f'{counts["unverified_pages"]} 页原始证据不完整')
        if counts["unverified_links"]:
            notes.append(f'{counts["unverified_links"]} 条列表链接待核')
        if counts["failed_pages"]:
            notes.append(f'{counts["failed_pages"]} 次取页失败')
        if counts["unavailable_bodies"]:
            notes.append(f'{counts["unavailable_bodies"]} 条旧正文未通过文件复核，已排除')
        if not notes:
            notes.append("仅复核历史样本")
        sites.append(dict(source_id=source, name=name, note="。".join(notes),
                          **{k: counts[k] for k in COUNT_KEYS}))
    totals = {k: sum(s[k] for s in sites) for k in COUNT_KEYS}
    summary = dict(date=day, baseline=baseline, window=dict(start=start, end=day),
                   total=totals, sites=sites)
    return dict(summary=summary, recipe_sha256=digest, baseline_built_at=previous["builtAt"],
                details=details)
