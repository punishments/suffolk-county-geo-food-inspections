"""Infer a cuisine / business-type label from the establishment name.
Rules run in order; the first match wins. Labels are inferred, not recorded in the source,
and carry source='name_rule'. Names that match no rule are left unresolved for lookup."""
import re
from pathlib import Path

import pandas as pd

RULES = [
    ("Institutional (not a restaurant)", r"SCHOOL|SCH\b|HOSPITAL|CHURCH|COLLEGE|UNIVERSITY|SYNAGOGUE|TEMPLE|LIBRARY|CAMP\b|DAY CARE|PRESCHOOL|NURSING|YACHT|MARINA|GOLF|COUNTRY CLUB|FIRE DEPT|FIREHOUSE|VFW|LEGION"),
    ("Pizza", r"PIZZA|PIZZERIA|SLICE"),
    ("Mexican / Latin", r"MEXICAN|TACO|TAQUER|BURRITO|CANTINA|TAMALE|LATIN|PUPUSA|EMPANADA|COLOMBIAN|PERUVIAN|DOMINICAN|CUBAN|PUERTO RICAN|SALVADOR|GUATEMAL|CHURRO"),
    ("Chinese", r"CHINESE|CHINA|PEKING|SZECHUAN|SICHUAN|HUNAN|CANTON|DIM SUM|WOK|DUMPLING|NOODLE HOUSE|GENERAL TSO"),
    ("Japanese / sushi", r"SUSHI|JAPANESE|JAPAN|RAMEN|TOKYO|HIBACHI|TEPPAN|UDON|TEMPURA|POKE"),
    ("Thai / Vietnamese / SE Asian", r"THAI|BANGKOK|VIETNAM|PHO\b|SAIGON|MALAY|INDONES|FILIPIN|SIAM"),
    ("Korean", r"KOREAN|KOREA|SEOUL|KIMCHI|BIBIMBAP"),
    ("Indian / South Asian", r"INDIAN|INDIA\b|TANDOOR|BOMBAY|CURRY|PAKISTAN|NEPAL|PUNJAB|DOSA|BIRYANI|MASALA|DELHI|TAJ\b"),
    ("Italian", r"ITALIAN|TRATTORIA|CUCINA|OSTERIA|RISTORANTE|PASTA|PASTICCERIA|BRICK OVEN|ENOTECA|TRATT"),
    ("Middle Eastern / Mediterranean", r"GREEK|GYRO|HELLENIC|MEDITERRAN|MEDITERANEAN|MIDDLE EAST|FALAFEL|KABOB|KEBAB|SHAWARMA|HUMMUS|TURKISH|LEBANESE|PERSIAN|ISRAEL|MOROCC|AFGHAN|ETHIOPIAN|ARAB|ZAATAR"),
    ("Seafood", r"SEAFOOD|FISH|CLAM|LOBSTER|OYSTER|CRAB|CLAMBAKE|PIER|DOCK|SHRIMP|CHOWDER|SUSHI"),
    ("Coffee / bakery / dessert", r"BAKERY|BAKE\b|CAFE|CAFFE|COFFEE|ESPRESSO|DONUT|DOUGHNUT|BAGEL|CROISSANT|PASTRY|ICE CREAM|FROZEN YOGURT|YOGURT|CREAMERY|SCOOP|GELATO|DESSERT|CAKE|SWEET|CUPCAKE|TEA\b|BOBA|JUICE|SMOOTHIE"),
    ("Sandwich / deli", r"DELI|SANDWICH|SUBS?\b|HOAGIE|WRAP|BAGEL|SUB SHOP|PANINI"),
    ("Burgers / chicken / fast food", r"BURGER|WING|CHICKEN|FRIED|HOT DOG|HOTDOG|FRIES|FRIED|TENDER|NUGGET|SANDWICH SHOP|FAST FOOD|PRETZEL|CHEESESTEAK|CHEESE STEAK|PHILLY"),
    ("Bar / tavern / pub", r"\bBAR\b|PUB\b|TAVERN|LOUNGE|BREWERY|BREW|WINE|ALE HOUSE|IRISH|SPORTS BAR|BEER|COCKTAIL|PUB\b|SALOON|CLUB\b|HOUSE OF"),
    ("Steakhouse / BBQ", r"STEAK|BBQ|BARBECUE|BAR-B|RIBS|SMOKEHOUSE|SMOKE HOUSE|BUTCHER"),
    ("Diner / American", r"DINER|AMERICAN|GRILL|KITCHEN|TABLE\b|BISTRO|EATERY|TAVERN GRILL|BREAKFAST|BRUNCH|CAFETERIA|LUNCH"),
    ("Caribbean / Soul / African", r"CARIBBEAN|JAMAICA|HAITI|SOUL|CREOLE|CAJUN|JERK|AFRICAN|NIGERIAN|GHANA"),
]
# Well-known chains whose cuisine is unambiguous from the brand name.
BRANDS = {
    "DUNKIN": "Coffee / bakery / dessert", "STARBUCKS": "Coffee / bakery / dessert", "DD ": "Coffee / bakery / dessert",
    "MCDONALD": "Burgers / chicken / fast food", "BURGER KING": "Burgers / chicken / fast food",
    "WENDY": "Burgers / chicken / fast food", "POPEYES": "Burgers / chicken / fast food",
    "KFC": "Burgers / chicken / fast food", "CHIPOTLE": "Mexican / Latin", "TACO BELL": "Mexican / Latin",
    "SUBWAY": "Sandwich / deli", "JERSEY MIKE": "Sandwich / deli", "JIMMY JOHN": "Sandwich / deli",
    "DOMINO": "Pizza", "PAPA JOHN": "Pizza", "PIZZA HUT": "Pizza", "CHUCK E": "Pizza", "SBARRO": "Pizza",
    "APPLEBEE": "Diner / American", "OLIVE GARDEN": "Italian", "RED LOBSTER": "Seafood", "IHOP": "Diner / American",
    "PANERA": "Sandwich / deli", "FIVE GUYS": "Burgers / chicken / fast food", "SHAKE SHACK": "Burgers / chicken / fast food",
    "TIM HORTON": "Coffee / bakery / dessert", "BASKIN": "Coffee / bakery / dessert", "CARVEL": "Coffee / bakery / dessert",
    "BURGER": "Burgers / chicken / fast food", "SONIC": "Burgers / chicken / fast food",
}
COMPILED = [(lab, re.compile(r"\b(?:" + pat + r")")) for lab, pat in RULES]


def classify_name(name) -> tuple[str | None, str]:
    if not isinstance(name, str) or not name.strip():
        return None, "unresolved"
    up = name.upper()
    for brand, lab in BRANDS.items():
        if brand in up:
            return lab, "brand_rule"
    for lab, rx in COMPILED:
        if rx.search(up):
            return lab, "name_rule"
    return None, "unresolved"


LOOKUP = Path(__file__).resolve().parents[1] / "data" / "reference" / "cuisine_lookup.csv"


def load_lookup() -> dict:
    """Manual / web-lookup labels keyed by establishment name. Overrides the keyword rules."""
    if not LOOKUP.exists():
        return {}
    df = pd.read_csv(LOOKUP, keep_default_na=False)
    out = {}
    for r in df.itertuples(index=False):
        if not r.cuisine:
            continue
        src = "name_judgement" if "name judgement" in r.source_note else "web_lookup"
        out[r.name.strip().upper()] = (r.cuisine, src, r.confidence)
    return out


def main():
    e = pd.read_parquet("data/analysis/establishments_analysis.parquet")
    lookup = load_lookup()
    labels, sources, confs = [], [], []
    for name in e["name"]:
        key = name.strip().upper() if isinstance(name, str) else ""
        if key in lookup:
            lab, src, conf = lookup[key]
        else:
            lab, src = classify_name(name)
            conf = "medium" if src == "name_rule" else ("high" if src == "brand_rule" else "none")
        labels.append(lab); sources.append(src); confs.append(conf)
    e["cuisine"] = labels
    e["cuisine_source"] = sources
    e["cuisine_confidence"] = confs
    return e


if __name__ == "__main__":
    e = main()
    print(e.cuisine_source.value_counts().to_string())
    print(e.cuisine.value_counts(dropna=False).to_string())
