"""Regional checklist rarity by station-local calendar date for the offline atlas."""
from collections import defaultdict
from datetime import date


STATION_CHECKLIST = {"chicago": "chicago", "boston": "harbor"}


def seasonal_values(code, area, row):
    values = []
    if len(row["values"]) != len(area["seasons"]):
        raise ValueError(f"{code}: incorrect number of seasonal ratings for {row['region']}")
    for symbol in row["values"]:
        if symbol is None:
            symbol = row.get("generalRarity")
        elif symbol in ("-", "?"):
            symbol = None
        if symbol is not None and symbol not in area["levels"]:
            raise ValueError(f"{code}: unrecognized {row['region']} rarity code {symbol!r}")
        values.append(symbol)
    return values


def rarity_catalog(seasons, birds):
    """Return a JSON-ready snapshot. A null cell has no comparable local rating."""
    regions = {}
    for station, key in STATION_CHECKLIST.items():
        area = seasons["regions"][key]
        regions[station] = {
            "label": area["label"], "scope": area["scope"], "sourceTitle": area["sourceTitle"],
            "sourceURL": area["sourceURL"], "seasons": area["seasons"], "levels": area["rarityScale"],
        }

    species, revisions = {}, {}
    for code in birds:
        by_area = defaultdict(list)
        updated = {}
        for row in seasons["species"].get(code, []):
            key = row["region"]
            if "effectiveFrom" in row:
                if key in updated:
                    raise ValueError(f"{code}: multiple checklist revisions for {key}")
                updated[key] = row
            else:
                by_area[key].append(row)
        # A checklist can describe two older forms of a modern species, or just one
        # of those forms. Their frequencies do not establish the combined frequency.
        historical_parts = {row["sourceName"] for rows in by_area.values() if len(rows) > 1 for row in rows}
        station_values = {}
        for station, key in STATION_CHECKLIST.items():
            area = regions[station]
            rows = by_area[key]
            values = [None] * len(area["seasons"])
            if len(rows) == 1 and rows[0]["sourceName"] not in historical_parts:
                values = seasonal_values(code, area, rows[0])
            if key in updated:
                row = updated[key]
                revisions.setdefault(code, {})[station] = {
                    "effectiveFrom": date.fromisoformat(row["effectiveFrom"]).isoformat(),
                    "sourceTitle": row["sourceTitle"], "sourceURL": row["sourceURL"],
                    "previousValues": values,
                }
                values = seasonal_values(code, area, row)
            station_values[station] = values
        species[code] = station_values
    return {"regions": regions, "species": species, "revisions": revisions}


def season_index(region, local_date):
    """Index in the checklist's own printed order, including seasons spanning New Year."""
    day = date.fromisoformat(local_date) if isinstance(local_date, str) else local_date
    month_day = day.strftime("%m-%d")
    starts = [(season["start"], i) for i, season in enumerate(region["seasons"])]
    return max((entry for entry in starts if entry[0] <= month_day), default=max(starts))[1]


def rating_on(catalog, species_code, station, local_date):
    """Resolve a rating for one station and date. Higher ranks indicate scarcer birds."""
    region = catalog["regions"][station]
    index = season_index(region, local_date)
    values = catalog["species"].get(species_code, {}).get(station)
    revision = catalog.get("revisions", {}).get(species_code, {}).get(station)
    source = region
    if revision:
        if str(local_date) < revision["effectiveFrom"]:
            values = revision["previousValues"]
        else:
            source = revision
    if not values or values[index] is None:
        return None
    code = values[index]
    return {
        **region["levels"][code], "code": code, "region": region["label"],
        "season": region["seasons"][index]["label"], "sourceURL": source["sourceURL"],
    }
