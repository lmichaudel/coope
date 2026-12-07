"""
Sales statistics: how many of each product were sold, over a period, bucketed by hour / day / week / month.

Direct sales come from :class:`~gestion.models.ConsumptionHistory`. Products sold inside a menu only exist as a
:class:`~gestion.models.MenuHistory`, so they are expanded with the menu's *current* articles (the composition of a
menu is not historised).
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import Trunc
from django.utils import timezone

from .models import ConsumptionHistory, Menu, MenuHistory, Product

GRANULARITIES = ("hour", "day", "week", "month")
MAX_BUCKETS = 750

MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
WEEKDAYS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


class StatsError(Exception):
    """Invalid combination of filters (message shown to the user)."""


def auto_granularity(begin, end):
    """Pick a granularity giving a readable number of buckets for the period [begin, end] (dates, inclusive)."""
    days = (end - begin).days + 1
    if days <= 2:
        return "hour"
    if days <= 62:
        return "day"
    if days <= 366:
        return "week"
    return "month"


def bucket_start(dt, granularity):
    """Truncate a naive local datetime to the start of its bucket (same rule as the database ``Trunc``)."""
    if granularity == "hour":
        return dt.replace(minute=0, second=0, microsecond=0)
    dt = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == "week":
        return dt - timedelta(days=dt.weekday())
    if granularity == "month":
        return dt.replace(day=1)
    return dt


def next_bucket(dt, granularity):
    if granularity == "hour":
        return dt + timedelta(hours=1)
    if granularity == "day":
        return dt + timedelta(days=1)
    if granularity == "week":
        return dt + timedelta(days=7)
    return dt.replace(year=dt.year + 1, month=1) if dt.month == 12 else dt.replace(month=dt.month + 1)


def bucket_label(dt, granularity, multi_day):
    if granularity == "hour":
        return "{:02d}/{:02d} {}h".format(dt.day, dt.month, dt.hour) if multi_day else "{}h".format(dt.hour)
    if granularity == "day":
        return "{} {:02d}/{:02d}".format(WEEKDAYS[dt.weekday()], dt.day, dt.month)
    if granularity == "week":
        return "sem. du {:02d}/{:02d}".format(dt.day, dt.month)
    return "{} {}".format(MONTHS[dt.month - 1], dt.year)


def _local_key(value, tz):
    """``Trunc`` returns an aware datetime in ``tz``: turn it into the naive local datetime used as bucket key."""
    if timezone.is_aware(value):
        value = timezone.localtime(value, tz)
    return value.replace(tzinfo=None)


def compute_sales_stats(begin, end, granularity="auto", products=None, category=None, payment_method=None, include_menus=True):
    """
    Count the products sold between the dates ``begin`` and ``end`` (both included, local time).

    Returns a dict with:

    * ``granularity``: the granularity actually used,
    * ``buckets``: list of ``(start, label)`` (``start`` is a naive local datetime), empty buckets included,
    * ``rows``: one dict per product sold, sorted by total quantity: ``product``, ``direct`` (quantity sold
      alone), ``in_menus`` (quantity sold in menus), ``total``, ``amount`` (turnover of direct sales),
      ``series`` (total quantity per bucket, aligned with ``buckets``),
    * ``totals``: ``direct``, ``in_menus``, ``total``, ``amount``, ``series``.
    """
    if granularity == "auto":
        granularity = auto_granularity(begin, end)
    if granularity not in GRANULARITIES:
        raise StatsError("Regroupement inconnu.")

    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.combine(begin, time.min), tz)
    end_dt = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz)

    buckets = []
    current = bucket_start(datetime.combine(begin, time.min), granularity)
    last = datetime.combine(end + timedelta(days=1), time.min)
    while current < last:
        buckets.append(current)
        current = next_bucket(current, granularity)
        if len(buckets) > MAX_BUCKETS:
            raise StatsError("Trop de points pour cette période : choisissez un regroupement plus large.")
    index = {b: i for i, b in enumerate(buckets)}

    product_ids = [p.pk for p in products] if products else None

    def empty_row():
        return {"direct": 0, "in_menus": 0, "amount": Decimal("0"), "series": [0] * len(buckets)}

    data = defaultdict(empty_row)

    # quantity 0 lines were written by the old (2019) order view: they are not sales
    consumptions = ConsumptionHistory.objects.filter(date__gte=start_dt, date__lt=end_dt, quantity__gt=0)
    if product_ids is not None:
        consumptions = consumptions.filter(product__in=product_ids)
    if category is not None:
        consumptions = consumptions.filter(product__category=category)
    if payment_method is not None:
        consumptions = consumptions.filter(paymentMethod=payment_method)
    consumptions = (consumptions.annotate(bucket=Trunc("date", granularity, tzinfo=tz))
                    .values("bucket", "product").annotate(quantity=Sum("quantity"), amount=Sum("amount")))
    for entry in consumptions:
        row = data[entry["product"]]
        row["direct"] += entry["quantity"]
        row["amount"] += entry["amount"] or 0
        row["series"][index[_local_key(entry["bucket"], tz)]] += entry["quantity"]

    if include_menus:
        articles = defaultdict(list)
        through = Menu.articles.through.objects.all()
        if product_ids is not None:
            through = through.filter(product__in=product_ids)
        if category is not None:
            through = through.filter(product__category=category)
        for menu_id, product_id in through.values_list("menu_id", "product_id"):
            articles[menu_id].append(product_id)
        if articles:
            menus = MenuHistory.objects.filter(date__gte=start_dt, date__lt=end_dt, quantity__gt=0, menu__in=list(articles))
            if payment_method is not None:
                menus = menus.filter(paymentMethod=payment_method)
            menus = (menus.annotate(bucket=Trunc("date", granularity, tzinfo=tz))
                     .values("bucket", "menu").annotate(quantity=Sum("quantity")))
            for entry in menus:
                i = index[_local_key(entry["bucket"], tz)]
                for product_id in articles[entry["menu"]]:
                    row = data[product_id]
                    row["in_menus"] += entry["quantity"]
                    row["series"][i] += entry["quantity"]

    names = Product.objects.in_bulk(list(data))
    rows = []
    for product_id, row in data.items():
        row["product"] = names[product_id]
        row["total"] = row["direct"] + row["in_menus"]
        rows.append(row)
    rows.sort(key=lambda r: (-r["total"], r["product"].name))

    totals = {
        "direct": sum(r["direct"] for r in rows),
        "in_menus": sum(r["in_menus"] for r in rows),
        "total": sum(r["total"] for r in rows),
        "amount": sum((r["amount"] for r in rows), Decimal("0")),
        "series": [sum(r["series"][i] for r in rows) for i in range(len(buckets))],
    }
    multi_day = granularity == "hour" and begin != end
    return {
        "granularity": granularity,
        "buckets": [(b, bucket_label(b, granularity, multi_day)) for b in buckets],
        "rows": rows,
        "totals": totals,
    }
