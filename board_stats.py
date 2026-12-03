"""Distribution of the currently passing stocks, never inferred from missing data."""
from collections import Counter
from itertools import combinations


def module_concepts(rows, concept_lookup):
    """Count full concepts for unique stocks in the currently displayed module."""
    stocks, counts, missing, empty = {}, Counter(), 0, 0
    for row in rows:
        ticker = row.get("ticker")
        if not ticker or ticker in stocks:
            continue
        raw = concept_lookup(ticker).get("tags")
        tags = None if raw is None else frozenset(tag.strip() for tag in raw if isinstance(tag, str) and tag.strip())
        stocks[ticker] = {"ticker": ticker, "name": row.get("name") or ticker, "tags": tags}
        if tags is None:
            missing += 1
        elif not tags:
            empty += 1
        else:
            counts.update(tags)
    return {"stocks": stocks, "counts": counts, "missing": missing, "empty": empty}


def rank_concept_stocks(snapshot, selected):
    selected = tuple(dict.fromkeys(selected))
    ranked = []
    for stock in snapshot["stocks"].values():
        tags = stock["tags"]
        if tags is None:
            continue
        hits = sum(concept in tags for concept in selected)
        if hits:
            ranked.append({**stock, "hits": hits})
    return sorted(ranked, key=lambda stock: (-stock["hits"], stock["ticker"]))


def market_concept_intersections(stocks, concepts):
    """Count each unique stock once; absent metadata is not an empty concept list."""
    pairs = {}
    missing = empty = 0
    for ticker in stocks:
        tags = concepts.get(ticker)
        if tags is None:
            missing += 1
            continue
        tags = sorted({tag.strip() for tag in tags if isinstance(tag, str) and tag.strip()})
        if not tags:
            empty += 1
        for pair in combinations(tags, 2):
            pairs.setdefault(pair, []).append(ticker)
    top = sorted(pairs.items(), key=lambda item: (-len(item[1]), item[0]))[:100]
    return {"total": len(stocks), "missing": missing, "empty": empty, "pairs": pairs, "top": top}


def distributions(rows, concept_lookup):
    unique = {}
    for row in rows:
        ticker = row.get("ticker")
        if ticker:
            unique.setdefault(ticker, row)
    industries = Counter()
    concepts = Counter()
    missing_industry = missing_concept = no_concept = 0
    for ticker, row in unique.items():
        industry = row.get("level3")
        if isinstance(industry, str) and industry.strip():
            industries[industry.strip()] += 1
        else:
            missing_industry += 1
        tags = concept_lookup(ticker).get("tags")
        if tags is None:
            missing_concept += 1
        elif not tags:
            no_concept += 1
        else:
            concepts.update(set(tags[:2]))
    return {"total": len(unique), "industries": industries, "concepts": concepts,
            "missing_industry": missing_industry, "missing_concept": missing_concept,
            "no_concept": no_concept}
