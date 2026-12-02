"""Distribution of the currently passing stocks, never inferred from missing data."""
from collections import Counter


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
