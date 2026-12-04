"""Helpers to build the data of the pie charts (``templates/pie_chart.html``)."""

# Validated categorical palette (fixed order, colorblind-safe); the "others" slice is grey.
PIE_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
PIE_OTHERS_COLOR = "#9e9e9e"


def pie_chart(items):
    """
    Build the data of a pie chart from ``items``, an iterable of ``(key, label, value)``.

    The biggest slices are kept (as many as there are colors), the others are merged into one "Autres" slice.
    A slice's color depends on its ``key`` (e.g. the product pk), not on its rank, so that a product keeps
    its color whatever the filters. Returns ``None`` if there is nothing to show.
    """
    items = sorted((i for i in items if i[2] > 0), key=lambda i: -i[2])
    if not items:
        return None
    total = sum(i[2] for i in items)
    shown, others = items[:len(PIE_COLORS)], items[len(PIE_COLORS):]
    used = set()
    slices = []
    for key, label, value in sorted(shown, key=lambda i: i[0]):
        slot = key % len(PIE_COLORS)
        while slot in used:
            slot = (slot + 1) % len(PIE_COLORS)
        used.add(slot)
        slices.append({"label": label, "value": value, "color": PIE_COLORS[slot]})
    slices.sort(key=lambda s: -s["value"])
    if others:
        slices.append({
            "label": "Autres ({} produits)".format(len(others)),
            "value": sum(i[2] for i in others),
            "color": PIE_OTHERS_COLOR,
        })
    for s in slices:
        s["percent"] = round(100 * s["value"] / total)
    return {"slices": slices, "total": total}
