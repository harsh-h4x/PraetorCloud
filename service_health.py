"""Bounded public status summaries only; no account credentials or caller-selected URLs."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import time
import urllib.error
import urllib.request
from xml.etree import ElementTree as ET

SOURCES = {
    "azure": {"name":"Azure public RSS","url":"https://azure.status.microsoft/status/feed/","type":"rss","scope":"Public communication feed; item count is not active incident count or tenant health."},
    "github": {"name":"GitHub dependency status","url":"https://www.githubstatus.com/api/v2/status.json","type":"json","scope":"Provider-wide developer-platform indicator; not cloud account or repository health."},
}
MAX_BYTES=131072
TIMEOUT=5
REFRESH_SECONDS=120

class FeedError(Exception):
    """Sanitized fixed category suitable for persistence and display."""

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise FeedError("redirect_not_allowed")

def utc_timestamp(value, rss=False):
    if not isinstance(value,str) or len(value)>100:raise FeedError("invalid_timestamp")
    try:
        dt=parsedate_to_datetime(value) if rss else datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt is None or dt.tzinfo is None: raise ValueError()
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
    except (ValueError,TypeError,OverflowError):raise FeedError("invalid_timestamp") from None

def azure_summary(raw):
    # Reject DTD declarations/entities; raw data is never stored or rendered.
    if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():raise FeedError("invalid_format")
    try: root=ET.fromstring(raw)
    except ET.ParseError:raise FeedError("invalid_format") from None
    channel=root.find("channel")
    if root.tag!="rss" or channel is None or not channel.findtext("title"):raise FeedError("invalid_format")
    items=channel.findall("item")
    if len(items)>1000:raise FeedError("too_many_items")
    raw_date=channel.findtext("lastBuildDate")
    provider_time=utc_timestamp(raw_date,True) if raw_date else None
    dates=[]
    for item in items:
        value=item.findtext("pubDate")
        if value:dates.append(utc_timestamp(value,True))
    return {"reported_feed_items":len(items),"provider_updated_at":provider_time,"latest_item_published_at":max(dates) if dates else None}

def github_summary(raw):
    try:
        d=json.loads(raw.decode("utf-8"))
        indicator=d["status"]["indicator"]
        if indicator not in ("none","minor","major","critical","maintenance"):raise ValueError()
        timestamp=utc_timestamp(d["page"]["updated_at"])
    except (KeyError,TypeError,ValueError,UnicodeError,RecursionError):raise FeedError("invalid_format") from None
    labels={"none":"Operational","minor":"Minor disruption","major":"Major disruption","critical":"Critical disruption","maintenance":"Maintenance"}
    return {"indicator":indicator,"reported_status":labels[indicator],"provider_updated_at":timestamp}

def fetch_raw(spec):
    """Read one fixed, bounded source. Callers provide internal specifications only."""
    req=urllib.request.Request(spec["url"],headers={"Accept":"application/rss+xml, application/xml, text/xml" if spec["type"]=="rss" else "application/json","User-Agent":"PraetorCloud/1.0 (public data summary)","Accept-Encoding":"identity"},method="GET")
    opener=urllib.request.build_opener(NoRedirect())
    timeout=spec.get("timeout",TIMEOUT)
    start=time.monotonic()
    try:
        with opener.open(req,timeout=timeout) as response:
            if response.status!=200:raise FeedError("upstream_http_error")
            if response.headers.get("Content-Encoding","identity").lower()!="identity":raise FeedError("unsupported_encoding")
            if response.headers.get("Content-Length") and int(response.headers["Content-Length"])>MAX_BYTES:raise FeedError("too_large")
            expected=("application/rss+xml","application/xml","text/xml") if spec["type"]=="rss" else ("application/json",)
            if response.headers.get_content_type() not in expected:raise FeedError("unexpected_content_type")
            raw=bytearray()
            while True:
                chunk=response.read(8192)
                if time.monotonic()-start>timeout:raise FeedError("timeout")
                if not chunk:break
                raw.extend(chunk)
                if len(raw)>MAX_BYTES:raise FeedError("too_large")
    except FeedError:raise
    except urllib.error.HTTPError:raise FeedError("upstream_http_error") from None
    except (TimeoutError,urllib.error.URLError,OSError):raise FeedError("unavailable") from None
    except (ValueError,OverflowError):raise FeedError("invalid_response") from None
    return bytes(raw)

def fetch_summary(provider):
    spec=SOURCES.get(provider)
    if spec is None:raise FeedError("unknown_provider")
    raw=fetch_raw(spec)
    return azure_summary(raw) if spec["type"]=="rss" else github_summary(raw)
