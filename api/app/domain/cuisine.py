"""Cuisine groups for filtering, from OpenStreetMap ``cuisine`` tags (e.g. "sushi;japanese").

OSM tags are fine-grained and free-form; diners filter by broad groups. Each raw tag maps to one
group; unknown tags keep a title-cased label of their own rather than being dropped.
"""

from __future__ import annotations

GROUPS: dict[str, str] = {
    "chinese": "Chinese",
    "dim_sum": "Chinese",
    "cantonese": "Chinese",
    "sichuan": "Chinese",
    "szechuan": "Chinese",
    "hunan": "Chinese",
    "shanghai": "Chinese",
    "taiwanese": "Taiwanese",
    "japanese": "Japanese",
    "sushi": "Japanese",
    "ramen": "Japanese",
    "yakitori": "Japanese",
    "izakaya": "Japanese",
    "omakase": "Japanese",
    "udon": "Japanese",
    "korean": "Korean",
    "vietnamese": "Vietnamese",
    "pho": "Vietnamese",
    "thai": "Thai",
    "indian": "Indian",
    "nepalese": "Indian",
    "filipino": "Filipino",
    "burmese": "Burmese",
    "asian": "Asian",
    "hawaiian": "Hawaiian",
    "guamanian": "Pacific Islander",
    "mexican": "Mexican",
    "tacos": "Mexican",
    "latin_american": "Latin American",
    "peruvian": "Peruvian",
    "brazilian": "Brazilian",
    "italian": "Italian",
    "pizza": "Italian",
    "pasta": "Italian",
    "french": "French",
    "spanish": "Spanish",
    "tapas": "Spanish",
    "basque": "Spanish",
    "mediterranean": "Mediterranean",
    "greek": "Greek",
    "turkish": "Middle Eastern",
    "lebanese": "Middle Eastern",
    "middle_eastern": "Middle Eastern",
    "moroccan": "Middle Eastern",
    "persian": "Middle Eastern",
    "german": "German",
    "american": "American",
    "californian": "Californian",
    "burger": "American",
    "steak_house": "Steakhouse",
    "southern": "Southern",
    "creole": "Southern",
    "soul_food": "Southern",
    "comfort": "American",
    "bbq": "Barbecue",
    "barbecue": "Barbecue",
    "seafood": "Seafood",
    "oyster": "Seafood",
    "brunch": "Brunch",
    "breakfast": "Brunch",
    "vegan": "Vegetarian",
    "vegetarian": "Vegetarian",
}


def parse_tags(raw: str) -> list[str]:
    return [t.strip().lower() for t in raw.replace(",", ";").split(";") if t.strip()]


def groups_for(tags: list[str]) -> list[str]:
    """Distinct groups for a venue's tags, in tag order."""
    out: list[str] = []
    for t in tags:
        g = GROUPS.get(t) or t.replace("_", " ").title()
        if g not in out:
            out.append(g)
    return out


# Overture Places categories that name a cuisine but not in OSM's spelling.
_OVERTURE_ALIASES = {
    "southern_american": "southern",
    "breakfast_and_brunch": "brunch",
    "steakhouse": "steak_house",
}


def tags_from_overture(category: str) -> list[str]:
    """OSM-style cuisine tags for an Overture category such as ``sushi_restaurant``.

    Only categories that name a known cuisine count: ``cocktail_bar``, ``cafe`` or plain
    ``restaurant`` say nothing about the food, so they give no tags.
    """
    tag = category.strip().lower().removesuffix("_restaurant")
    tag = _OVERTURE_ALIASES.get(tag, tag)
    return [tag] if tag in GROUPS else []
