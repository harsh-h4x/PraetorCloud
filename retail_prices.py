"""Fixed Azure public retail meters for planning estimates; not customer billing."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from urllib.parse import urlencode
from datetime import datetime, timezone
from service_health import FeedError, utc_timestamp
import service_health

ENDPOINT = "https://prices.azure.com/api/retail/prices"
REFRESH_SECONDS = 3600
HOURS = 730
SKU = "Standard_D2s_v5"
PRODUCT = "Virtual Machines Dsv5 Series"
METER = "D2s v5"
SCOPE = "USD retail hourly VM compute estimate; 730 hours/month, excludes storage, network, licensing, taxes, discounts and real account usage."
SOURCES = {
    region: {
        "region": region,
        "name": f"Azure {SKU} · {name}",
        "url": ENDPOINT + "?" + urlencode({"currencyCode": "'USD'", "$filter":
            f"serviceName eq 'Virtual Machines' and armSkuName eq '{SKU}' and armRegionName eq '{region}' and priceType eq 'Consumption'"}),
        "type": "json", "timeout": 12,
        "scope": SCOPE,
    } for region, name in (("centralindia", "Central India"), ("eastus", "East US"), ("westeurope", "West Europe"))
}


def summarize(raw, preset):
    if preset not in SOURCES:
        raise FeedError("unknown_preset")
    try:
        d = json.loads(raw.decode("utf-8"), parse_float=Decimal)
        # Exact bounded queries are expected to fit one page. Never silently truncate.
        if d.get("NextPageLink"):
            raise FeedError("incomplete_page")
        rows = d["Items"]
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError()
        matching = []
        for r in rows:
            if not isinstance(r, dict):
                raise ValueError()
            expected = {"armRegionName": preset, "armSkuName": SKU,
                        "productName": PRODUCT, "skuName": SKU, "meterName": METER,
                        "unitOfMeasure": "1 Hour", "currencyCode": "USD",
                        "serviceName": "Virtual Machines", "type": "Consumption"}
            if any(r.get(k) != v for k, v in expected.items()):
                continue
            if r.get("isPrimaryMeterRegion") is not True or r.get("tierMinimumUnits") != 0:
                continue
            if type(r.get("retailPrice")) not in (int, Decimal):
                raise ValueError()
            price = Decimal(r["retailPrice"])
            if not price.is_finite() or not 0 < price <= 10000:
                raise ValueError()
            stamp = utc_timestamp(r["effectiveStartDate"])
            if datetime.fromisoformat(stamp.replace("Z", "+00:00")) > datetime.now(timezone.utc):
                continue
            matching.append((stamp, price))
        if not matching:
            raise FeedError("meter_not_available")
        latest = max(s for s, _ in matching)
        candidates = {p for s, p in matching if s == latest}
        if len(candidates) != 1:
            raise FeedError("ambiguous_meter")
        price = candidates.pop()
        return {"region": preset, "sku": SKU, "product": PRODUCT, "meter": METER,
                "currency": "USD", "unit": "1 Hour", "effective_start_at": latest,
                "retail_hourly_usd": format(price, "f"), "assumed_monthly_hours": HOURS,
                "estimated_monthly_usd": format((price * HOURS).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")}
    except FeedError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, RecursionError, InvalidOperation, OverflowError):
        raise FeedError("invalid_format") from None


def fetch_summary(preset):
    spec = SOURCES.get(preset)
    if spec is None:
        raise FeedError("unknown_preset")
    return summarize(service_health.fetch_raw(spec), preset)
