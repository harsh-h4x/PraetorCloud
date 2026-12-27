import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
from io import BytesIO
from email.message import Message
import retail_prices as prices

def row(**kw):
    record={"armRegionName":"centralindia","armSkuName":"Standard_D2s_v5",
            "productName":"Virtual Machines Dsv5 Series","skuName":"Standard_D2s_v5",
            "meterName":"D2s v5","unitOfMeasure":"1 Hour","currencyCode":"USD",
            "serviceName":"Virtual Machines","type":"Consumption","isPrimaryMeterRegion":True,
            "tierMinimumUnits":0,"retailPrice":0.101,"effectiveStartDate":"2021-11-01T00:00:00Z"}
    return dict(record,**kw)

def raw(rows,next_page=None):
    return json.dumps({"Items":rows,"NextPageLink":next_page}).encode()

class Tests(unittest.TestCase):
    def test_exact_meter_and_cost(self):
        records=[row(productName="Virtual Machines Dsv5 Series Windows",retailPrice=0.9),
                 row(skuName="Standard_D2s_v5 Spot",retailPrice=0.01),
                 row(currencyCode="EUR"),row(isPrimaryMeterRegion=False),row(tierMinimumUnits=10),
                 row(effectiveStartDate="2020-01-01T00:00:00Z",retailPrice=.099),row()]
        result=prices.summarize(raw(records),"centralindia")
        self.assertEqual(result["retail_hourly_usd"],"0.101")
        self.assertEqual(result["estimated_monthly_usd"],"73.73")
        self.assertEqual(result["assumed_monthly_hours"],730)
    def test_missing_ambiguous_page_and_invalid_values(self):
        for body in (raw([]),raw([row(),row(retailPrice=.111)]),raw([row()], "https://example.invalid"),
                     raw([row(retailPrice=-1)]),raw([row(retailPrice=True)]),raw([row(retailPrice=float('nan'))]),
                     raw([row(retailPrice="0.101")]),raw([row(effectiveStartDate="invalid")]),b'not-json'):
            with self.assertRaises(prices.FeedError):
                prices.summarize(body,"centralindia")
    def test_fixed_transport(self):
        class Response(BytesIO):
            status=200
            def __init__(self,b):
                super().__init__(b)
                self.headers=Message()
                self.headers["Content-Type"]="application/json"
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value=Response(raw([row()]))
            self.assertEqual(prices.fetch_summary("centralindia")["estimated_monthly_usd"],"73.73")
            request=opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url,prices.SOURCES["centralindia"]["url"])
            self.assertEqual(urlsplit(request.full_url).hostname,"prices.azure.com")
            self.assertEqual(parse_qs(urlsplit(request.full_url).query)["currencyCode"],["'USD'"])
            self.assertIsNone(request.get_header("Authorization"))
            with self.assertRaises(prices.FeedError):prices.fetch_summary("https://example.invalid")
            opener.return_value.open.assert_called_once()
