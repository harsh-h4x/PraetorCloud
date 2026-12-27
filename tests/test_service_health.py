import unittest
from unittest.mock import patch
from io import BytesIO
from email.message import Message
import service_health as h

RSS=b'<rss version="2.0"><channel><title>Azure</title><lastBuildDate>Sun, 27 Dec 2026 00:00:00 GMT</lastBuildDate><item><title>Ignored item</title><pubDate>Sat, 26 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>'
JSON=b'{"page":{"updated_at":"2026-12-27T00:00:00Z"},"status":{"indicator":"none","description":"ignored"}}'
class Response(BytesIO):
    status=200
    def __init__(self,b,content_type):
        super().__init__(b);self.headers=Message();self.headers["Content-Type"]=content_type
class Tests(unittest.TestCase):
    def test_azure_count_not_active(self):
        r=h.azure_summary(RSS)
        self.assertEqual(r,{"reported_feed_items":1,"provider_updated_at":"2026-12-27T00:00:00Z","latest_item_published_at":"2026-12-26T00:00:00Z"})
    def test_azure_empty(self):
        self.assertEqual(h.azure_summary(b'<rss><channel><title>Azure</title></channel></rss>')["reported_feed_items"],0)
    def test_xml_invalid(self):
        for r in (b'<!DOCTYPE rss><rss/>',b'<html/>',b'<rss><channel/></rss>',b'\x00<rss/>'):
            with self.assertRaises(h.FeedError):h.azure_summary(r)
    def test_github_aggregate(self):
        self.assertEqual(h.github_summary(JSON)["reported_status"],"Operational")
        with self.assertRaises(h.FeedError):h.github_summary(b'{"page":{},"status":{"indicator":"invalid"}}')
    def test_fixed_transport(self):
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value=Response(RSS,"text/xml")
            result=h.fetch_summary("azure")
            self.assertEqual(result["reported_feed_items"],1)
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,h.SOURCES["azure"]["url"])
            self.assertEqual(req.get_method(),"GET")
            self.assertIsNone(req.get_header("Authorization"))
            with self.assertRaises(h.FeedError):h.fetch_summary("https://example.invalid")
    def test_size_and_mime(self):
        for raw,ctype in ((b"x"*(h.MAX_BYTES+1),"text/xml"),(RSS,"text/html")):
            with patch("urllib.request.build_opener") as opener:
                opener.return_value.open.return_value=Response(raw,ctype)
                with self.assertRaises(h.FeedError):h.fetch_summary("azure")
