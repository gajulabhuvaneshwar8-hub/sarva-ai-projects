"""Strict agricultural source relevance, claim-level citation verification, and irrigation guards."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

IST_TZ = ZoneInfo("Asia/Kolkata")
_MAX_VERIFIED_CLAIMS = 40
_MAX_CLAIM_SCAN_CHARS = 24000

from app.services.research.providers import SearchResultItem
from app.services.research.source_quality import extract_domain

# Priority official Indian & international agricultural institutions.
AGRI_OFFICIAL_DOMAINS: tuple[str, ...] = (
    "agri.telangana.gov.in",
    "kisan.telangana.gov.in",
    "rythubandhu.telangana.gov.in",
    "telangana.gov.in",
    "pjtsau.edu.in",
    "skltshu.ac.in",
    "icar.org.in",
    "iari.res.in",
    "iirr.icar.org.in",
    "kvk.icar.gov.in",
    "kvk2.icar.gov.in",
    "tnau.ac.in",
    "agritech.tnau.ac.in",
    "angrau.ac.in",
    "apagrisnet.gov.in",
    "uasbangalore.edu.in",
    "uasd.edu",
    "pau.edu",
    "crida.in",
    "nbsslup.in",
    "ppqs.gov.in",
    "farmer.gov.in",
    "agricoop.gov.in",
    "agricoop.nic.in",
    "agmarknet.gov.in",
    "mkisan.gov.in",
    "enam.gov.in",
    "mausam.imd.gov.in",
    "imdagrimet.gov.in",
    "imd.gov.in",
    "irri.org",
    "knowledgebank.irri.org",
    "fao.org",
)

# Domains passed to Tavily include_domains for targeted authoritative retrieval.
AGRI_SEARCH_INCLUDE_DOMAINS: list[str] = [
    "agri.telangana.gov.in",
    "telangana.gov.in",
    "pjtsau.edu.in",
    "skltshu.ac.in",
    "icar.org.in",
    "kvk.icar.gov.in",
    "farmer.gov.in",
    "agricoop.gov.in",
    "imd.gov.in",
    "mausam.imd.gov.in",
    "imdagrimet.gov.in",
    "angrau.ac.in",
    "tnau.ac.in",
    "agritech.tnau.ac.in",
    "irri.org",
    "knowledgebank.irri.org",
    "fao.org",
    "gov.in",
    "edu.in",
    "ac.in",
]

_TELANGANA_OFFICIAL_DOMAINS = (
    "agri.telangana.gov.in",
    "kisan.telangana.gov.in",
    "rythubandhu.telangana.gov.in",
    "tsagri.gov.in",
    "telangana.gov.in",
)

_TELANGANA_UNI_KVK_DOMAINS = (
    "pjtsau.edu.in",
    "pjtjau.edu.in",
    "skltshu.ac.in",
    "pvtfsu.edu.in",
)

_AP_DOMAINS = (
    "angrau.ac.in",
    "apagrisnet.gov.in",
    "ap.gov.in",
)

_OTHER_STATE_DOMAIN_MAP: tuple[tuple[str, str], ...] = (
    ("tnau.ac.in", "Tamil Nadu"),
    ("agritech.tnau.ac.in", "Tamil Nadu"),
    ("tn.gov.in", "Tamil Nadu"),
    ("uasbangalore.edu.in", "Karnataka"),
    ("uasd.edu", "Karnataka"),
    ("karnataka.gov.in", "Karnataka"),
    ("pau.edu", "Punjab"),
    ("punjab.gov.in", "Punjab"),
    ("maharashtra.gov.in", "Maharashtra"),
    ("mpkv.ac.in", "Maharashtra"),
    ("mp.gov.in", "Madhya Pradesh"),
    ("gujarat.gov.in", "Gujarat"),
    ("odisha.gov.in", "Odisha"),
    ("kerala.gov.in", "Kerala"),
    ("kau.in", "Kerala"),
    ("rajasthan.gov.in", "Rajasthan"),
    ("up.gov.in", "Uttar Pradesh"),
    ("westbengal.gov.in", "West Bengal"),
)

_NATIONAL_INDIA_DOMAINS = (
    "icar.org.in",
    "iari.res.in",
    "iirr.icar.org.in",
    "kvk.icar.gov.in",
    "kvk2.icar.gov.in",
    "crida.in",
    "nbsslup.in",
    "ppqs.gov.in",
    "farmer.gov.in",
    "agricoop.gov.in",
    "agricoop.nic.in",
    "agmarknet.gov.in",
    "mkisan.gov.in",
    "enam.gov.in",
    "mausam.imd.gov.in",
    "imdagrimet.gov.in",
    "imd.gov.in",
)

_INTERNATIONAL_RESEARCH_DOMAINS = (
    "irri.org",
    "knowledgebank.irri.org",
    "fao.org",
    "cgiar.org",
    "icrisat.org",
    "cimmyt.org",
)

_TELANGANA_DISTRICTS: frozenset[str] = frozenset({
    "telangana", "hyderabad", "warangal", "hanamkonda", "karimnagar", "khammam",
    "nizamabad", "nalgonda", "adilabad", "suryapet", "siddipet", "mahabubnagar",
    "medak", "sangareddy", "jagtial", "peddapalli", "mancherial", "kamareddy",
    "bhadradri", "kothagudem", "mahbubabad", "wanaparthy", "vikarabad",
    "jogulamba", "gadwal", "nagarkurnool", "narayanpet", "mulugu", "jayashankar",
    "komaram bheem", "nirmal", "rajanna", "sircilla", "jangaon", "rangareddy",
    "medchal", "palem", "wyra", "kampasagar", "rajendranagar",
})

_AP_DISTRICTS: frozenset[str] = frozenset({
    "andhra pradesh", "andhra", "guntur", "vijayawada", "visakhapatnam",
    "tirupati", "kurnool", "anantapur", "nellore", "kakinada", "rajahmundry",
    "ongole", "eluru", "kadapa", "chittoor", "srikakulam", "vizianagaram",
    "amaravati", "krishna", "prakasam", "east godavari", "west godavari",
    "lam", "maruteru", "bapatla",
})

_OTHER_STATE_NAMES: tuple[str, ...] = (
    "tamil nadu", "chennai", "coimbatore", "madurai",
    "karnataka", "bengaluru", "bangalore", "dakshina kannada", "mysuru", "dharwad",
    "maharashtra", "pune", "nagpur", "nashik",
    "punjab", "ludhiana",
    "kerala", "gujarat", "odisha", "rajasthan", "uttar pradesh",
    "madhya pradesh", "west bengal", "bihar", "haryana", "assam",
)

_AGRI_INDEPENDENT_RESEARCH = {
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "nature.com",
    "mdpi.com",
    "frontiersin.org",
    "ncbi.nlm.nih.gov",
    "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "semanticscholar.org",
    "arxiv.org",
    "doi.org",
    "cgiar.org",
    "icrisat.org",
    "cimmyt.org",
    "researchgate.net",
}

_AGRI_SECONDARY_EDU = {
    "vikaspedia.in",
    "krishijagran.com",
    "thehindu.com",
    "indianexpress.com",
    "livemint.com",
    "economictimes.indiatimes.com",
    "en.wikipedia.org",
    "wikipedia.org",
    "britannica.com",
    "extension.org",
}

_LOW_TRUST_DOMAINS = {
    "quora.com",
    "reddit.com",
    "old.reddit.com",
    "medium.com",
    "substack.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "pinterest.com",
    "tumblr.com",
    "answers.com",
    "yahoo.com",
}

_LOW_SUFFIXES = (
    ".blogspot.com",
    ".wordpress.com",
    ".wixsite.com",
    ".weebly.com",
)

_OFFICIAL_GOV_UNI_SUFFIXES = (".gov.in", ".nic.in", ".edu.in", ".ac.in", ".res.in", ".gov", ".edu")

_NON_ADVISORY_PATH_RE = re.compile(
    r"\b(tender|vacancy|vacancies|recruitment|job|jobs|career|careers|admission|syllabus|"
    r"notice-board|rti|annual-report|annualreport|procurement|auction|login|signin|contact-us|"
    r"about-us|gallery|events|newsletter)\b",
    re.IGNORECASE,
)

# District/macro planning documents discussing crop choices or water budgets are NOT
# operational field-stage irrigation or agronomic advisories.
_DISTRICT_PLAN_DOC_RE = re.compile(
    r"\b(?:district\s+irrigation\s+plan|water\s+budget|crop\s+diversification|"
    r"cropping\s+pattern|crop\s+choice|crop\s+choices|suggested\s+crops?\s+for|"
    r"recommended\s+alternative\s+crops?|shift(?:ing)?\s+from\s+\w+\s+to|"
    r"area\s+under\s+cultivation|comprehensive\s+district\s+agriculture\s+plan|c-?dap)\b",
    re.IGNORECASE,
)

# Canonical crop aliases for exact matching and unrelated-crop detection.
_CROP_ALIASES: dict[str, tuple[str, ...]] = {
    "paddy": ("paddy", "rice", "oryza", "వరి"),
    "cotton": ("cotton", "gossypium", "పత్తి"),
    "maize": ("maize", "corn", "zea mays", "మొక్కజొన్న"),
    "wheat": ("wheat", "triticum", "గోధుమ"),
    "chilli": ("chilli", "chili", "pepper", "capsicum", "మిర్చి"),
    "groundnut": ("groundnut", "peanut", "arachis", "వేరుశనగ"),
    "sugarcane": ("sugarcane", "saccharum", "చెరకు"),
    "soybean": ("soybean", "soya", "సోయాబీన్"),
    "turmeric": ("turmeric", "curcuma", "పసుపు"),
    "redgram": ("redgram", "red gram", "pigeonpea", "pigeon pea", "arhar", "tur", "కంది"),
    "greengram": ("greengram", "green gram", "moong", "mungbean", "mung bean", "పెసలు", "పెసర"),
    "blackgram": ("blackgram", "black gram", "urad", "మినుములు", "మినుము"),
    "chickpea": ("chickpea", "bengal gram", "bengalgram", "gram", "chana", "శనగ", "శనగలు"),
    "sunflower": ("sunflower", "helianthus", "పొద్దుతిరుగుడు"),
    "sorghum": ("sorghum", "jowar", "జొన్న"),
    "bajra": ("bajra", "pearl millet", "సజ్జలు", "సజ్జ"),
    "ragi": ("ragi", "finger millet", "రాగులు", "రాగి"),
    "sesame": ("sesame", "gingelly", "til", "నువ్వులు"),
    "mustard": ("mustard", "rapeseed", "ఆవాలు"),
    "castor": ("castor", "ricinus", "ఆముదం"),
    "safflower": ("safflower", "కుసుమ"),
    "tomato": ("tomato", "solanum lycopersicum", "టమాటా"),
    "onion": ("onion", "allium cepa", "ఉల్లి"),
    "brinjal": ("brinjal", "eggplant", "aubergine", "వంకాయ"),
    "okra": ("okra", "bhindi", "ladyfinger", "బెండకాయ", "బెండ"),
    "potato": ("potato", "బంగాళదుంప"),
    "cabbage": ("cabbage", "క్యాబేజీ"),
    "cauliflower": ("cauliflower", "కాలీఫ్లవర్"),
    "banana": ("banana", "musa", "అరటి"),
    "mango": ("mango", "mangifera", "మామిడి"),
    "citrus": ("citrus", "sweet orange", "acid lime", "lemon", "బత్తాయి", "నిమ్మ"),
    "coconut": ("coconut", "కొబ్బరి"),
    "grape": ("grape", "grapes", "ద్రాక్ష"),
    "pomegranate": ("pomegranate", "దానిమ్మ"),
    "ginger": ("ginger", "అల్లం"),
    "coriander": ("coriander", "ధనియాలు", "కొత్తిమీర"),
    "cumin": ("cumin", "జీలకర్ర"),
    "tobacco": ("tobacco", "పొగాకు"),
    "jute": ("jute", "జనపనార"),
    "barley": ("barley", "బార్లీ"),
    "pulses": ("pulses", "పప్పుధాన్యాలు"),
    "oilseeds": ("oilseeds", "నూనెగింజలు"),
    "millets": ("millets", "చిరుధాన్యాలు"),
}

_STAGE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "flowering": ("flowering", "flower", "bloom", "anthesis", "heading", "panicle", "reproductive", "tasseling", "silking", "పూత"),
    "vegetative": ("vegetative", "tillering", "branching", "canopy", "active growth", "పెరుగుదల"),
    "nursery": ("nursery", "seedling", "germination", "seedbed", "నారుమడి"),
    "transplanting": ("transplanting", "transplant", "establishment", "నాట్లు"),
    "harvest": ("harvest", "harvesting", "maturity", "ripening", "కోత"),
    "fruiting": ("fruiting", "boll", "pod", "grain filling", "milking", "dough", "గింజ"),
}

_IRRIGATION_RE = re.compile(
    r"\b(irrigat\w*|water(?:ing|\s+level|\s+schedule|\s+management)?|soil moisture|"
    r"standing water|flood(?:ing)?|drip|sprinkler|awd|alternate wetting|drain(?:age)?|"
    r"నీటి\s*పారుదల|నీరు|తడి|తేమ)\b",
    re.IGNORECASE,
)

_TELUGU_DIGITS = str.maketrans("౦౧౨౩౪౫౬౭౮౯", "0123456789")

# Strict agricultural quantity + unit regex with explicit trailing boundary
# to prevent substring collisions (e.g. 'm' matching 'moisture'/'mm', 'g' matching 'growth').
_QUANTITY_UNIT_RE = re.compile(
    r"(?<![a-zA-Z0-9])"
    r"(\d+(?:\.\d+)?(?:\s*(?:[-–]|to)\s*\d+(?:\.\d+)?)?)\s*"
    r"("
    r"quintals?\s*/\s*(?:ha|hectare)|"
    r"q\s*/\s*(?:ha|hectare)|"
    r"t\s*/\s*(?:ha|hectare)|"
    r"tonnes?\s*/\s*(?:ha|hectare)|"
    r"kg\.?\s*/\s*(?:acre|ha|hectare)|"
    r"g\.?\s*/\s*(?:acre|ha|hectare|litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"mg\.?\s*/\s*(?:litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"ml\.?\s*/\s*(?:acre|ha|hectare|litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"(?:lit(?:er|re)s?|ltrs?\.?|lit\.?)\s*/\s*(?:acre|ha|hectare)|"
    r"l\.?\s*/\s*(?:acre|ha|hectare)|"
    r"kg\.?\s+per\s+(?:acre|ha|hectare)|"
    r"g(?:rams?)?\.?\s+per\s+(?:acre|ha|hectare|litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"mg\.?\s+per\s+(?:litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"ml\.?\s+per\s+(?:acre|ha|hectare|litres?|liters?|litre|liter|ltrs?\.?|lit\.?|l)|"
    r"(?:lit(?:er|re)s?|ltrs?\.?|lit\.?)\s+per\s+(?:acre|ha|hectare)|"
    r"quintals?\s+per\s+(?:ha|hectare)|"
    r"tonnes?\s+per\s+(?:ha|hectare)|"
    r"(?:(?:sticky|pheromone|light|yellow)\s+)?traps?\s*/\s*(?:acre|ha|hectare)|"
    r"(?:(?:sticky|pheromone|light|yellow)\s+)?traps?\s+per\s+(?:acre|ha|hectare)|"
    r"percent(?:age)?|%|"
    r"ds\s*/\s*m|"
    r"°\s*c|°\s*f|"
    r"cm|mm|ppm|ph|"
    r"kg|ml|mg|"
    r"lit(?:er|re)s?|ltrs?|"
    r"days?|hours?|hrs?|weeks?|"
    r"g|l|m"
    r")"
    r"(?![a-zA-Z0-9/])",
    re.IGNORECASE,
)

# Canonical unit aliases -> (canonical_unit, dimension, multiplier_to_base_or_None)
_UNIT_CANONICAL_MAP: dict[str, tuple[str, str, float | None]] = {
    "%": ("%", "percent", 1.0),
    "percent": ("%", "percent", 1.0),
    "percentage": ("%", "percent", 1.0),
    "mm": ("mm", "length", 0.1),       # base: cm
    "cm": ("cm", "length", 1.0),
    "m": ("m", "length", 100.0),
    "mg": ("mg", "mass", 0.001),        # base: g
    "g": ("g", "mass", 1.0),
    "kg": ("kg", "mass", 1000.0),
    "ml": ("ml", "volume", 1.0),        # base: ml
    "l": ("l", "volume", 1000.0),
    "liter": ("l", "volume", 1000.0),
    "litre": ("l", "volume", 1000.0),
    "lit": ("l", "volume", 1000.0),
    "ltr": ("l", "volume", 1000.0),
    "ltrs": ("l", "volume", 1000.0),
    "kg/acre": ("kg/acre", "mass_per_area", 2471.05381),  # base: g/ha (1 ha = 2.47105381 acres)
    "g/acre": ("g/acre", "mass_per_area", 2.47105381),
    "kg/ha": ("kg/ha", "mass_per_area", 1000.0),          # base: g/ha
    "g/ha": ("g/ha", "mass_per_area", 1.0),
    "quintal/ha": ("quintal/ha", "mass_per_area", 100000.0),
    "q/ha": ("quintal/ha", "mass_per_area", 100000.0),
    "t/ha": ("t/ha", "mass_per_area", 1000000.0),
    "tonne/ha": ("t/ha", "mass_per_area", 1000000.0),
    "ml/acre": ("ml/acre", "vol_per_acre", 1.0),       # base: ml/acre
    "l/acre": ("l/acre", "vol_per_acre", 1000.0),
    "ml/ha": ("ml/ha", "vol_per_ha", 1.0),             # base: ml/ha
    "l/ha": ("l/ha", "vol_per_ha", 1000.0),
    "ml/l": ("ml/l", "vol_concentration", 1.0),        # base: ml/l
    "g/l": ("g/l", "mass_concentration", 1.0),         # base: g/l
    "mg/l": ("mg/l", "mass_concentration", 0.001),
    "traps/acre": ("traps/acre", "traps_per_area", 2.47105381),  # base: traps/ha
    "traps/ha": ("traps/ha", "traps_per_area", 1.0),
    "ppm": ("ppm", "ppm", 1.0),
    "ph": ("ph", "ph", 1.0),
    "ds/m": ("ds/m", "ec", 1.0),
    "day": ("day", "time", 1.0),                       # base: day
    "hour": ("hour", "time", 1.0 / 24.0),
    "hr": ("hour", "time", 1.0 / 24.0),
    "week": ("week", "time", 7.0),
    "°c": ("°c", "temp_c", 1.0),
    "°f": ("°f", "temp_f", 1.0),
}

_DOSAGE_UNITS: frozenset[str] = frozenset({
    "kg/acre", "g/acre", "kg/ha", "g/ha", "quintal/ha", "t/ha",
    "ml/acre", "l/acre", "ml/ha", "l/ha", "ml/l", "g/l", "mg/l", "ppm",
})

# Sentence/clause splitter used inside a single paragraph block (blank lines are split separately).
_PASSAGE_SPLIT_RE = re.compile(
    r"(?:\r?\n+|(?<=[.!?])\s+|;\s+(?=[A-Z][a-z]+\s*:))"
)

_PARAGRAPH_SPLIT_RE = re.compile(r"\r?\n[ \t]*\r?\n+")

_APPLICATION_METHOD_PATTERNS: dict[str, re.Pattern[str]] = {
    "foliar_spray": re.compile(
        r"\b(?:foliar\s+(?:spray|application|feed(?:ing)?)|foliar|leaf\s+spray|spray(?:ing)?)\b",
        re.IGNORECASE,
    ),
    "soil_application": re.compile(
        r"\b(?:soil\s+application|apply\s+(?:to|in(?:to)?)\s+(?:the\s+)?soil|soil\s+incorporat\w*|"
        r"broadcast(?:ing)?|side[\s-]+dress(?:ing)?|band\s+placement|furrow\s+application)\b",
        re.IGNORECASE,
    ),
    "basal_application": re.compile(
        r"\b(?:basal\s+(?:application|dose|dressing)|basal|at\s+sowing|at\s+transplanting)\b",
        re.IGNORECASE,
    ),
    "top_dressing": re.compile(
        r"\b(?:top[\s-]+dress(?:ing)?|split\s+(?:dose|application))\b",
        re.IGNORECASE,
    ),
    "seed_treatment": re.compile(
        r"\b(?:seed\s+(?:treatment|dressing|soaking)|treat\s+(?:the\s+)?seeds?)\b",
        re.IGNORECASE,
    ),
    "drenching": re.compile(
        r"\b(?:soil\s+drench(?:ing)?|root\s+drench(?:ing)?|drench(?:ing)?)\b",
        re.IGNORECASE,
    ),
}


def detect_application_methods(text: str) -> frozenset[str]:
    """Return canonical application methods mentioned in text."""
    if not text:
        return frozenset()
    found: set[str] = set()
    for method, pattern in _APPLICATION_METHOD_PATTERNS.items():
        if pattern.search(text):
            found.add(method)
    # 'soil drenching' / 'drench' should not also be misread as foliar spray.
    if "drenching" in found and not re.search(r"\bfoliar\b", text, re.IGNORECASE):
        found.discard("foliar_spray")
    return frozenset(found)


def _is_heading_line(chunk: str) -> bool:
    """Detect colon, Markdown, numbered, parenthetical, or dash section headings."""
    stripped = chunk.strip()
    if not stripped:
        return False
    if re.match(r"^#{1,6}\s+\S", stripped):
        return True
    if re.match(r"^\d+[.)]\s+[A-Za-z0-9\s()/'&-]{2,60}:?\s*$", stripped):
        return True
    if re.match(r"^[A-Za-z0-9\s()/'&-]{2,60}:\s*$", stripped):
        return True
    if re.match(r"^[A-Za-z0-9\s()/'&-]{2,60}:\s+", stripped):
        return True
    if re.match(r"^[A-Za-z0-9\s()/'&-]{2,50}\s+[-–—]\s*$", stripped):
        return True
    return False

_CITATION_RE = re.compile(r"\[(\d+)\]")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "what", "when", "where", "who", "why", "how", "should",
    "could", "would", "during", "stage", "about", "into", "over", "under", "more",
    "most", "some", "your", "their", "they", "will", "can", "also", "been", "very",
    "high", "low", "good", "best", "crop", "farm", "field", "plant", "plants",
    "agriculture", "extension", "monitor", "manage", "management",
}

_CLAIM_ACTION_RE = re.compile(
    r"(?:^(?:maintain|irrigate|drain|apply|spray|avoid|ensure|monitor|keep|reduce|"
    r"increase|decrease|withhold|harvest|sow|transplant|use|follow|check|limit|stop|"
    r"prevent|control|treat|do\s+not|never)\b|"
    r"\b(?:should|must|recommend\w*|advised|required|essential|necessary|mandatory|"
    r"do\s+not|don't|never|avoid\s+\w+|withhold\s+\w+|standing\s+water|interval|every\s+\d+)\b)",
    re.IGNORECASE,
)

# Deterministic polarity/contradiction detection patterns (NOT full semantic understanding).
_INCIDENTAL_TG_RE = re.compile(
    r"\b(?:including|such\s+as|e\.g\.?|for\s+example|like|mentioning|parts\s+of|"
    r"states?\s+like|also\s+in|notably|among\s+others)\b[^.;]{0,60}\btelangana\b",
    re.IGNORECASE,
)
_EXPLICIT_TG_SCOPE_SNIPPET_RE = re.compile(
    r"\b(?:for|across|in)\s+telangana(?:\s+(?:state|farmers?|districts?|region|conditions?))?\b|"
    r"\btelangana\s+(?:state|district|regional|farmers?|agri(?:cultural)?)\s+"
    r"(?:advisory|bulletin|guide|recommendations?|department|university|kvk)\b",
    re.IGNORECASE,
)
_KVK_TITLE_TG_RE = re.compile(
    r"\b(?:kvk|krishi\s+vigyan\s+kendra)[\s,:\-()]+(?P<place>[a-z][a-z\s]{2,28})\b",
    re.IGNORECASE,
)

_NEG_ACTION_TARGET_RE = re.compile(
    r"\b(?:do\s+not\s+recommend|not\s+recommended(?:\s+to)?|advise[sd]?\s+against|"
    r"discourage[sd]?|avoid|never|refrain\s+from|stop|withhold|should\s+not|"
    r"must\s+not|do\s+not|don't|skip|halt|suspend)\s+"
    r"(?:(?:any|the|to|using|applying|spraying|providing|giving)\s+){0,2}"
    r"(?P<target>[a-z]{3,})\b",
    re.IGNORECASE,
)
_AFFIRM_RECOMMEND_TARGET_RE = re.compile(
    r"\b(?P<verb>recommend(?:ed|s|ing)?|should|advised(?:\s+to)?|encourage[sd]?|"
    r"beneficial\s+to|must|apply|irrigate|provide|use|spray|maintain|keep|follow|"
    r"continue|ensure)\s+"
    r"(?:(?:\d+(?:\.\d+)?(?:\s*[-–]\s*\d+(?:\.\d+)?)?\s*(?:cm|mm|kg/ha|kg/acre|g/l|ml/l|kg|g|ml|l|%|days?|weeks?)?|"
    r"the|to|frequent|regular|supplemental|light|shallow|proper)\s+){0,3}"
    r"(?P<target>[a-z]{3,})\b",
    re.IGNORECASE,
)
_NEG_IRRIGATION_RE = re.compile(
    r"\b(?:avoid|withhold|stop|halt|skip|suspend|refrain\s+from|do\s+not|don't|never|"
    r"not\s+recommended(?:\s+to)?|no\s+need\s+(?:for|to)|no)\s+"
    r"(?:(?:the|any|further|supplemental|to|applying|giving|providing)\s+){0,2}"
    r"(?:irrigat\w*|watering|flood(?:ing)?|standing\s+water)\b",
    re.IGNORECASE,
)
_AFFIRM_IRRIGATION_RE = re.compile(
    r"\b(?:recommend(?:ed|s)?|provide|apply|schedule|continue|maintain|ensure|should|"
    r"must|give|regular|frequent)?\s*(?:irrigat\w*|watering|flood(?:ing)?|standing\s+water)\b",
    re.IGNORECASE,
)
_NEG_APPLY_RE = re.compile(
    r"\b(?:do\s+not|don't|never|avoid|refrain\s+from|stop|skip|withhold|no\s+need\s+to|"
    r"should\s+not|must\s+not|not\s+recommended(?:\s+to)?|no)\s+"
    r"(?:(?:the|any|further|to)\s+){0,2}"
    r"(?:apply|applying|application|spray|spraying|use|using|top[\s-]?dress(?:ing)?|"
    r"broadcast(?:ing)?|drench(?:ing)?)\b",
    re.IGNORECASE,
)
_AFFIRM_APPLY_RE = re.compile(
    r"\b(?:apply|applying|spray|spraying|use|using|top[\s-]?dress(?:ing)?|"
    r"broadcast(?:ing)?|drench(?:ing)?)\b",
    re.IGNORECASE,
)
_NEG_REQUIRED_RE = re.compile(
    r"\b(?:not\s+required|unnecessary|not\s+necessary|not\s+needed|no\s+need(?:\s+(?:for|to))?|"
    r"optional|not\s+essential|not\s+mandatory|dispensable)\b",
    re.IGNORECASE,
)
_AFFIRM_REQUIRED_RE = re.compile(
    r"\b(?:required|necessary|essential|mandatory|needed|indispensable)\b",
    re.IGNORECASE,
)
_ABSENCE_RE = re.compile(
    r"\b(?:absent|not\s+present|not\s+found|not\s+detected|not\s+observed|"
    r"free\s+(?:of|from)|no\s+signs?\s+of|no\s+incidence\s+of|no\s+evidence\s+of|"
    r"without\s+(?:any\s+)?(?:sign|symptom|infection|pest|disease|presence)|not\s+occurring)\b",
    re.IGNORECASE,
)
_PRESENCE_RE = re.compile(
    r"\b(?:present|found|detected|observed|occurs?|occurring|prevalent|confirmed)\b",
    re.IGNORECASE,
)
_INCREASE_RE = re.compile(
    r"\b(?:increase|increases|increasing|raise|raises|raising|boost|boosts|higher|more|"
    r"extend|lengthen|maximize)\b(?:\s+(?:the\s+)?(?P<obj>[a-z]{3,}(?:\s+[a-z]{3,})?))?",
    re.IGNORECASE,
)
_DECREASE_RE = re.compile(
    r"\b(?:decrease|decreases|decreasing|reduce|reduces|reducing|lower|lowers|lowering|"
    r"less|cut|cuts|cutting|minimize|minimizes|restrict|limit|shorten)\b"
    r"(?:\s+(?:the\s+)?(?P<obj>[a-z]{3,}(?:\s+[a-z]{3,})?))?",
    re.IGNORECASE,
)
_PREVENT_RE = re.compile(
    r"\b(?:prevent|prevents|preventing|prevention|protect|protects|protecting|"
    r"controls?|suppress(?:es|ing)?|reduces?\s+(?:the\s+)?risk(?:\s+of)?|"
    r"guards?\s+against)\b",
    re.IGNORECASE,
)
_CAUSE_RE = re.compile(
    r"\b(?:cause|causes|causing|induce|induces|inducing|trigger|triggers|triggering|"
    r"worsen|worsens|worsening|aggravate|aggravates|increases?\s+(?:the\s+)?risk(?:\s+of)?|"
    r"leads?\s+to|results?\s+in)\b",
    re.IGNORECASE,
)
_NEGATIVE_OUTCOME_RE = re.compile(
    r"\b(?:disease|diseases|fungal|bacterial|viral|blight|blast|rot|wilt|rust|infection|"
    r"pest|pests|insect|stress|sterility|damage|loss|losses|toxicity|deficiency|burn|"
    r"drop|lodging|outbreak|spread|risk|symptom|symptoms|harm)\b",
    re.IGNORECASE,
)
_ACTION_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "into", "over", "under", "during", "when",
    "your", "their", "this", "that", "more", "less", "any", "all", "can", "may",
    "should", "must", "will", "not", "very", "also", "excess", "excessive", "heavy",
    "field", "fields", "crop", "crops", "plant", "plants", "stage", "stages",
})


@dataclass(frozen=True)
class AgriSourceAssessment:
    source: SearchResultItem
    domain: str
    source_tier: str
    quality_level: str  # "High" | "Medium" | "Low"
    accepted: bool
    rejection_reason: str | None
    relevance_score: float
    crop_matched: bool
    stage_matched: bool
    soil_matched: bool
    region_matched: bool
    relevance_factors: list[str] = field(default_factory=list)
    tier_score: int = 1  # 4=official, 3=independent research, 2=secondary edu, 1=low
    # Regional relevance recorded SEPARATELY from source authority (P1.1)
    region_level: str = "low_unverified"
    region_label: str = "Unverified / Unknown Region"
    region_group: str = "unverified"  # "telangana"|"andhra_pradesh"|"other_state"|"national"|"international"|"secondary"|"unverified"
    region_rank: int = 1  # 8=TG official .. 1=low/unverified
    is_telangana_specific: bool = False
    region_note: str | None = None


@dataclass(frozen=True)
class ClaimVerification:
    claim: str
    status: str  # "Supported" | "Partially Supported" | "Unsupported" | "Conflicting"
    cited_indices: list[int]
    reason: str
    quantities_checked: list[str] = field(default_factory=list)
    # Exact verbatim supporting passage & traceability metadata (P1.1)
    supporting_source_title: str | None = None
    supporting_source_url: str | None = None
    supporting_passage: str | None = None
    crop: str | None = None
    growth_stage: str | None = None
    region_label: str | None = None
    region_group: str | None = None


def is_irrigation_query(question: str) -> bool:
    return bool(_IRRIGATION_RE.search(question or ""))


def _matches_domain(host: str, domain_set: tuple[str, ...] | set[str]) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in domain_set)


def _canonical_crop(crop: str | None, question: str) -> str | None:
    if crop and crop.strip():
        low = crop.strip().lower()
        for canon, aliases in _CROP_ALIASES.items():
            if any(a in low for a in aliases):
                return canon
        return low
    q_low = (question or "").lower()
    for canon, aliases in _CROP_ALIASES.items():
        if any(a in q_low for a in aliases):
            return canon
    return None


def _canonical_stage(growth_stage: str | None, question: str) -> str | None:
    combined = f"{growth_stage or ''} {question or ''}".lower()
    for stage, synonyms in _STAGE_SYNONYMS.items():
        if any(s in combined for s in synonyms):
            return stage
    return None


def _crop_terms(canon_crop: str) -> tuple[str, ...]:
    return _CROP_ALIASES.get(canon_crop, (canon_crop,))


def _text_mentions_crop(text: str, canon_crop: str) -> bool:
    """Word-boundary match for ASCII crop aliases and literal match for Telugu crop names."""
    if not text:
        return False
    low = text.lower()
    for term in _crop_terms(canon_crop):
        if term.isascii():
            if re.search(rf"\b{re.escape(term)}\b", low):
                return True
        elif term in low:
            return True
    return False


def _crops_mentioned_in_text(text: str) -> set[str]:
    """Return canonical crop names mentioned with word boundaries in text."""
    found: set[str] = set()
    for canon in _CROP_ALIASES:
        if _text_mentions_crop(text, canon):
            found.add(canon)
    return found


@dataclass(frozen=True)
class CropScopedPassage:
    text: str
    ownership: str  # "target" | "other" | "ambiguous" | "neutral"
    crops_found: frozenset[str]


def extract_crop_scoped_passages(
    text: str,
    target_crop: str | None,
) -> list[CropScopedPassage]:
    """Split a source excerpt into crop-scoped passages so neighboring crops cannot bleed evidence.

    - Preserves heading-to-paragraph inheritance for single-crop headings (including Markdown,
      numbered, parenthetical, and colon headings).
    - Resets heading inheritance at unrelated blank-line paragraph breaks.
    - Tracks non-target crop headings explicitly as 'other'.
    - Marks multi-crop and ambiguous passages as 'ambiguous' (never 'target').
    """
    if not text or not text.strip():
        return []

    paragraphs = [p.strip() for p in _PARAGRAPH_SPLIT_RE.split(text.strip()) if p and p.strip()]
    if not target_crop:
        out: list[CropScopedPassage] = []
        for para in paragraphs:
            for c in _PASSAGE_SPLIT_RE.split(para):
                clean = c.strip()
                if clean:
                    out.append(
                        CropScopedPassage(
                            text=clean,
                            ownership="neutral",
                            crops_found=frozenset(_crops_mentioned_in_text(clean)),
                        )
                    )
        return out

    doc_crops = _crops_mentioned_in_text(text)
    is_multi_crop_doc = len(doc_crops - {target_crop}) > 0

    passages: list[CropScopedPassage] = []
    # Track heading state as "target" | "other" | "ambiguous" | None
    active_owner: str | None = None
    heading_awaiting_body = False

    for para_idx, para in enumerate(paragraphs):
        # Reset heading inheritance across paragraph breaks unless the previous paragraph
        # was strictly a bare heading awaiting its body paragraph (e.g. "Paddy:\n\nBody...").
        if para_idx > 0 and not heading_awaiting_body:
            active_owner = None

        raw_chunks = [c.strip() for c in _PASSAGE_SPLIT_RE.split(para) if c and c.strip()]
        para_was_bare_heading = len(raw_chunks) == 1 and _is_heading_line(raw_chunks[0]) and raw_chunks[0].endswith((":", "-", "–", "—"))
        if len(raw_chunks) == 1 and re.match(r"^#{1,6}\s+\S", raw_chunks[0]):
            para_was_bare_heading = True
        heading_awaiting_body = para_was_bare_heading

        for chunk in raw_chunks:
            crops_here = _crops_mentioned_in_text(chunk)
            has_target = target_crop in crops_here
            has_other = bool(crops_here - {target_crop})
            is_heading = _is_heading_line(chunk)

            if has_target and has_other:
                ownership = "ambiguous"
                active_owner = "ambiguous"
            elif has_target:
                ownership = "target"
                active_owner = "target"
            elif has_other:
                ownership = "other"
                active_owner = "other"
            elif is_heading:
                # Unrecognized heading (e.g., "## Sunflower", "Sesame (Rabi):", "General Notes:")
                # MUST break previous crop inheritance!
                ownership = "ambiguous" if (is_multi_crop_doc or active_owner is not None) else "neutral"
                active_owner = "ambiguous" if is_multi_crop_doc else None
            else:
                if active_owner == "target":
                    ownership = "target"
                elif active_owner == "other":
                    ownership = "other"
                elif active_owner == "ambiguous":
                    ownership = "ambiguous"
                elif is_multi_crop_doc:
                    ownership = "ambiguous"
                else:
                    ownership = "neutral"

            passages.append(
                CropScopedPassage(
                    text=chunk,
                    ownership=ownership,
                    crops_found=frozenset(crops_here),
                )
            )
    return passages


def _classify_tier(domain: str) -> tuple[str, str, int]:
    """Return (source_tier, quality_level, tier_score)."""
    if not domain or _matches_domain(domain, _LOW_TRUST_DOMAINS) or any(
        domain.endswith(s) for s in _LOW_SUFFIXES
    ):
        return "Low-Quality / Unverified", "Low", 1
    if _matches_domain(domain, AGRI_OFFICIAL_DOMAINS) or any(
        domain.endswith(s) for s in _OFFICIAL_GOV_UNI_SUFFIXES
    ):
        return "Official Government / University / Research", "High", 4
    if _matches_domain(domain, _AGRI_INDEPENDENT_RESEARCH):
        return "Independent Agricultural Research", "High", 3
    if _matches_domain(domain, _AGRI_SECONDARY_EDU):
        return "Secondary Educational", "Medium", 2
    return "Low-Quality / Unverified", "Low", 1


def is_telangana_location(location: str | None) -> bool:
    """Return True when the user-supplied location is Telangana or a known Telangana district."""
    if not location or not location.strip():
        return False
    low = location.strip().lower()
    return any(re.search(rf"\b{re.escape(d)}\b", low) for d in _TELANGANA_DISTRICTS)


def is_andhra_pradesh_location(location: str | None) -> bool:
    if not location or not location.strip():
        return False
    low = location.strip().lower()
    return any(re.search(rf"\b{re.escape(d)}\b", low) for d in _AP_DISTRICTS)


def _detect_other_state_from_text(text: str) -> str | None:
    low = text.lower()
    for token in _OTHER_STATE_NAMES:
        if re.search(rf"\b{re.escape(token)}\b", low):
            if token in {"chennai", "coimbatore", "madurai", "tamil nadu"}:
                return "Tamil Nadu"
            if token in {"bengaluru", "bangalore", "dakshina kannada", "mysuru", "dharwad", "karnataka"}:
                return "Karnataka"
            if token in {"pune", "nagpur", "nashik", "maharashtra"}:
                return "Maharashtra"
            if token in {"ludhiana", "punjab"}:
                return "Punjab"
            return token.title()
    return None


def _has_explicit_ap_scope(url_query: str, title: str) -> bool:
    combined = f"{url_query} {title}".lower()
    return (
        "state=andhra" in combined
        or bool(re.search(r"\bandhra(?:\s+pradesh)?\b", combined))
    )


def _has_explicit_telangana_scope(
    *,
    domain: str,
    query_str: str,
    title: str,
    snippet: str,
) -> tuple[bool, bool]:
    """Check for EXPLICIT Telangana advisory scope — never promote from bare district names.

    Returns (is_explicit_tg, is_kvk_like).
    """
    title_low = (title or "").lower()
    snippet_low = (snippet or "").lower()

    # Reject if another state or AP is named explicitly in query or title
    if _has_explicit_ap_scope(query_str, title) or _detect_other_state_from_text(f"{query_str} {title}"):
        return False, False

    # 1. Explicit state=telangana URL query parameter
    if re.search(r"\bstate\s*=\s*telangana\b", query_str):
        return True, ("kvk" in domain or "imdagrimet" in domain)

    # 2. Genuine Telangana KVK district identity (e.g., "KVK Warangal" / "Krishi Vigyan Kendra, Khammam")
    is_kvk_source = "kvk" in domain or bool(re.search(r"\b(?:kvk|krishi\s+vigyan\s+kendra)\b", title_low))
    if is_kvk_source:
        for m in _KVK_TITLE_TG_RE.finditer(title_low):
            place = m.group("place").strip()
            if any(re.search(rf"\b{re.escape(d)}\b", place) for d in _TELANGANA_DISTRICTS):
                return True, True
        if re.search(r"\btelangana\b", title_low) and not _INCIDENTAL_TG_RE.search(title_low):
            return True, True

    # 3. Explicit Telangana state scope in title (never incidental list mentions like "including Telangana")
    if re.search(r"\btelangana\b", title_low) and not _INCIDENTAL_TG_RE.search(title_low):
        return True, False

    # 4. Explicit Telangana advisory scope in snippet (must name "Telangana" itself — NEVER bare district!)
    if _EXPLICIT_TG_SCOPE_SNIPPET_RE.search(snippet_low) and not _INCIDENTAL_TG_RE.search(snippet_low):
        # Do not promote if snippet also names another state prominently
        if not _detect_other_state_from_text(snippet_low) and not re.search(r"\bandhra\s+pradesh\b", snippet_low):
            return True, False

    return False, False


def classify_source_region(
    url: str,
    *,
    title: str = "",
    snippet: str = "",
    tier_score: int = 1,
) -> tuple[str, str, str, int, bool, str | None]:
    """Classify regional relevance SEPARATELY from institutional authority.

    Returns (region_level, region_label, region_group, region_rank, is_telangana_specific, region_note).
    Ranking:
      8 = Telangana-specific official agricultural dept/portal
      7 = Telangana agricultural university / KVK
      6 = Andhra Pradesh source (neighboring state)
      5 = Other Indian state source
      4 = National Indian agricultural authority (e.g., ICAR, IMD)
      3 = International agricultural research (e.g., IRRI, FAO, peer-reviewed)
      2 = Secondary educational source
      1 = Low-quality / unverified
    """
    if tier_score == 1:
        return ("low_unverified", "Unverified / Unknown Region", "unverified", 1, False, None)
    if tier_score == 2:
        return ("secondary_educational", "Secondary Educational (General)", "secondary", 2, False, "Secondary educational source; verify regional applicability.")

    parsed = urlparse(url)
    domain = extract_domain(url)
    query_str = (parsed.query or "").lower()

    # 1. Telangana-specific official agricultural department/portals
    if _matches_domain(domain, _TELANGANA_OFFICIAL_DOMAINS):
        return (
            "telangana_official",
            "Telangana-Specific (Official Dept)",
            "telangana",
            8,
            True,
            "Official Telangana state agricultural portal.",
        )

    # 2. Telangana agricultural universities & KVKs
    if _matches_domain(domain, _TELANGANA_UNI_KVK_DOMAINS):
        return (
            "telangana_university_kvk",
            "Telangana-Specific (University / KVK)",
            "telangana",
            7,
            True,
            "Telangana agricultural university or KVK source.",
        )

    # 3. Other Indian state-specific domains (STRICTLY before any Telangana text fallback!)
    for st_dom, st_name in _OTHER_STATE_DOMAIN_MAP:
        if domain == st_dom or domain.endswith(f".{st_dom}"):
            return (
                "other_indian_state",
                f"Other State ({st_name})",
                "other_state",
                5,
                False,
                f"Advisory from {st_name}; verify suitability for your local district.",
            )

    # 4. Andhra Pradesh domains (STRICTLY before any Telangana text fallback!)
    if _matches_domain(domain, _AP_DOMAINS):
        return (
            "andhra_pradesh",
            "Neighboring State (Andhra Pradesh)",
            "andhra_pradesh",
            6,
            False,
            "Andhra Pradesh source — verify applicability if farming in Telangana.",
        )

    # Check explicit AP / other-state scoping in URL query or title BEFORE Telangana checks
    if _has_explicit_ap_scope(query_str, title):
        return (
            "andhra_pradesh",
            "Neighboring State (Andhra Pradesh)",
            "andhra_pradesh",
            6,
            False,
            "Andhra Pradesh source — not Telangana-specific.",
        )
    other_in_query_or_title = _detect_other_state_from_text(f"{query_str} {title}")
    if other_in_query_or_title:
        return (
            "other_indian_state",
            f"Other State ({other_in_query_or_title})",
            "other_state",
            5,
            False,
            f"Source focused on {other_in_query_or_title} — not Telangana-specific.",
        )

    # Explicit Telangana advisory / KVK / state=telangana scope ONLY (never bare district names!)
    is_explicit_tg, is_kvk_tg = _has_explicit_telangana_scope(
        domain=domain,
        query_str=query_str,
        title=title,
        snippet=snippet,
    )
    if is_explicit_tg:
        if is_kvk_tg:
            return (
                "telangana_university_kvk",
                "Telangana-Specific (KVK / District Bulletin)",
                "telangana",
                7,
                True,
                "Bulletin or KVK advisory explicitly scoped to Telangana.",
            )
        if _matches_domain(domain, _NATIONAL_INDIA_DOMAINS) or any(
            domain.endswith(s) for s in (".gov.in", ".nic.in", ".res.in")
        ):
            return (
                "telangana_official",
                "Telangana-Specific (Official Notice)",
                "telangana",
                8,
                True,
                "Official Indian agricultural advisory explicitly scoped to Telangana.",
            )
        if domain.endswith((".edu.in", ".ac.in")):
            return (
                "telangana_university_kvk",
                "Telangana-Specific (University / KVK)",
                "telangana",
                7,
                True,
                "Telangana-affiliated university advisory.",
            )

    # 5. National Indian agricultural authorities (ICAR, IARI, IMD, farmer.gov.in, etc.)
    if _matches_domain(domain, _NATIONAL_INDIA_DOMAINS) or any(
        domain.endswith(s) for s in (".gov.in", ".nic.in", ".res.in")
    ):
        return (
            "national_india",
            "National (India)",
            "national",
            4,
            False,
            "National Indian agricultural authority — useful general guidance; verify locally.",
        )

    # 6. International agricultural research / peer-reviewed journals
    if _matches_domain(domain, _INTERNATIONAL_RESEARCH_DOMAINS) or tier_score == 3:
        return (
            "international_research",
            "International Research",
            "international",
            3,
            False,
            "International agricultural research; verify local soil and climate fit.",
        )

    # Remaining Indian university domains (.edu.in / .ac.in)
    if domain.endswith((".edu.in", ".ac.in")):
        other_state = _detect_other_state_from_text(f"{title} {snippet}")
        if other_state:
            return (
                "other_indian_state",
                f"Other State ({other_state})",
                "other_state",
                5,
                False,
                f"University source focused on {other_state}; not Telangana-specific.",
            )
        return (
            "national_india",
            "National / Indian Academic",
            "national",
            4,
            False,
            "Indian academic source — verify applicability to your state/district.",
        )

    return (
        "international_research",
        "International Research",
        "international",
        3,
        False,
        "Non-Indian academic/official source; verify local applicability.",
    )


def assess_agri_source(
    source: SearchResultItem,
    *,
    question: str,
    crop: str | None = None,
    growth_stage: str | None = None,
    soil_type: str | None = None,
    location: str | None = None,
) -> AgriSourceAssessment:
    """Strictly evaluate whether an agricultural search result is genuinely relevant & usable."""
    domain = extract_domain(source.url)
    path = (urlparse(source.url).path or "").lower()
    tier, quality, tier_score = _classify_tier(domain)
    corpus = f"{source.title} {source.snippet} {path}".lower()
    factors: list[str] = []
    reg_level, reg_label, reg_group, reg_rank, is_tg, reg_note = classify_source_region(
        source.url,
        title=source.title,
        snippet=source.snippet,
        tier_score=tier_score,
    )

    if tier_score == 1:
        factors.append("Unverified, social, forum, or generic blog domain")
        return AgriSourceAssessment(
            source=source,
            domain=domain or "unknown",
            source_tier=tier,
            quality_level=quality,
            accepted=False,
            rejection_reason="Low-quality, social, forum, or unverified domain excluded from evidence.",
            relevance_score=0.0,
            crop_matched=False,
            stage_matched=False,
            soil_matched=False,
            region_matched=False,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=False,
            region_note=reg_note,
        )

    # Reject non-advisory official pages (tenders, vacancies, login, annual admin reports)
    if _NON_ADVISORY_PATH_RE.search(path) or _NON_ADVISORY_PATH_RE.search(source.title.lower()):
        factors.append("Non-advisory administrative page (tender/job/notice/report)")
        return AgriSourceAssessment(
            source=source,
            domain=domain,
            source_tier=tier,
            quality_level="Medium" if quality == "High" else quality,
            accepted=False,
            rejection_reason="Official domain, but page appears to be an administrative/non-advisory document.",
            relevance_score=0.0,
            crop_matched=False,
            stage_matched=False,
            soil_matched=False,
            region_matched=False,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=is_tg,
            region_note=reg_note,
        )

    # Reject district irrigation plans / macro crop-choice documents for operational field advice!
    if _DISTRICT_PLAN_DOC_RE.search(source.title.lower()) or (
        _DISTRICT_PLAN_DOC_RE.search(source.snippet.lower())
        and not _canonical_stage(growth_stage, source.snippet)
    ):
        factors.append("Macro/district planning or crop-choice document (not crop-stage field advisory)")
        return AgriSourceAssessment(
            source=source,
            domain=domain,
            source_tier=tier,
            quality_level="Medium" if quality == "High" else quality,
            accepted=False,
            rejection_reason=(
                "Document appears to be a district irrigation plan or crop-choice/water-budget "
                "report rather than a crop-stage field management advisory."
            ),
            relevance_score=0.0,
            crop_matched=False,
            stage_matched=False,
            soil_matched=False,
            region_matched=False,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=is_tg,
            region_note=reg_note,
        )

    canon_crop = _canonical_crop(crop, question)
    crop_matched = False
    other_crops_found: list[str] = []
    if canon_crop:
        crop_matched = _text_mentions_crop(corpus, canon_crop)
        if crop_matched:
            factors.append(f"Crop match: {canon_crop}")
        else:
            other_crops_found = sorted(_crops_mentioned_in_text(corpus) - {canon_crop})
            factors.append(f"Crop '{canon_crop}' not mentioned in excerpt")

    canon_stage = _canonical_stage(growth_stage, question)
    stage_matched = False
    if canon_stage:
        stage_terms = _STAGE_SYNONYMS.get(canon_stage, (canon_stage,))
        stage_matched = any(
            (bool(re.search(rf"\b{re.escape(st)}\b", corpus)) if st.isascii() else (st in corpus))
            for st in stage_terms
        )
        factors.append(f"Growth stage '{canon_stage}': {'matched' if stage_matched else 'not specified'}")

    soil_matched = False
    if soil_type and soil_type.strip():
        s_term = soil_type.strip().lower()
        soil_matched = s_term in corpus
        if soil_matched:
            factors.append(f"Soil type '{s_term}' matched")

    # Strict regional match — NEVER treat generic 'india' or unrelated states as Telangana match!
    region_matched = False
    if location and location.strip():
        loc_term = location.strip().lower()
        if is_telangana_location(location):
            region_matched = is_tg
            if region_matched:
                factors.append(f"Telangana region matched ({loc_term})")
            else:
                factors.append(f"Region mismatch: {reg_label} (requested {loc_term}, Telangana)")
        elif is_andhra_pradesh_location(location):
            region_matched = reg_group == "andhra_pradesh"
            if region_matched:
                factors.append(f"Andhra Pradesh region matched ({loc_term})")
            else:
                factors.append(f"Region: {reg_label} (requested {loc_term}, Andhra Pradesh)")
        else:
            region_matched = bool(re.search(rf"\b{re.escape(loc_term)}\b", corpus))
            if region_matched:
                factors.append(f"Region/location signal matched ({loc_term})")
            else:
                factors.append(f"Region: {reg_label}")
    else:
        factors.append(f"Region: {reg_label}")

    # Keyword overlap with question
    q_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", question.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }
    kw_overlap = (
        round(sum(1 for t in q_tokens if t in corpus) / len(q_tokens), 2) if q_tokens else 0.5
    )
    factors.append(f"Question keyword overlap: {int(kw_overlap * 100)}%")

    # Weighted relevance score
    rel = kw_overlap * 0.4
    if canon_crop:
        rel += 0.35 if crop_matched else 0.0
    else:
        rel += 0.25
    if canon_stage and stage_matched:
        rel += 0.15
    if soil_matched:
        rel += 0.05
    if region_matched:
        rel += 0.05
    rel = round(min(1.0, rel), 2)

    # Reject unrelated crop advisories (even from official domains!)
    if canon_crop and not crop_matched and other_crops_found:
        return AgriSourceAssessment(
            source=source,
            domain=domain,
            source_tier=tier,
            quality_level="Medium" if quality == "High" else quality,
            accepted=False,
            rejection_reason=(
                f"Official/educational domain, but covers unrelated crop(s) "
                f"({', '.join(other_crops_found[:3])}) instead of '{canon_crop}'."
            ),
            relevance_score=rel,
            crop_matched=False,
            stage_matched=stage_matched,
            soil_matched=soil_matched,
            region_matched=region_matched,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=is_tg,
            region_note=reg_note,
        )

    # Reject official/educational pages with insufficient relevance to question & crop
    if (canon_crop and not crop_matched and kw_overlap < 0.35) or (
        not canon_crop and kw_overlap < 0.25
    ):
        return AgriSourceAssessment(
            source=source,
            domain=domain,
            source_tier=tier,
            quality_level="Medium" if quality == "High" else quality,
            accepted=False,
            rejection_reason=(
                "Official/educational domain, but excerpt lacks direct relevance to the requested crop and question."
            ),
            relevance_score=rel,
            crop_matched=crop_matched,
            stage_matched=stage_matched,
            soil_matched=soil_matched,
            region_matched=region_matched,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=is_tg,
            region_note=reg_note,
        )

    # Sparse snippet cannot support claims
    if len(source.snippet.strip()) < 30:
        return AgriSourceAssessment(
            source=source,
            domain=domain,
            source_tier=tier,
            quality_level="Low",
            accepted=False,
            rejection_reason="Excerpt text is too short to verify any agricultural claim.",
            relevance_score=rel,
            crop_matched=crop_matched,
            stage_matched=stage_matched,
            soil_matched=soil_matched,
            region_matched=region_matched,
            relevance_factors=factors,
            tier_score=tier_score,
            region_level=reg_level,
            region_label=reg_label,
            region_group=reg_group,
            region_rank=reg_rank,
            is_telangana_specific=is_tg,
            region_note=reg_note,
        )

    return AgriSourceAssessment(
        source=source,
        domain=domain,
        source_tier=tier,
        quality_level=quality,
        accepted=True,
        rejection_reason=None,
        relevance_score=rel,
        crop_matched=crop_matched,
        stage_matched=stage_matched,
        soil_matched=soil_matched,
        region_matched=region_matched,
        relevance_factors=factors,
        tier_score=tier_score,
        region_level=reg_level,
        region_label=reg_label,
        region_group=reg_group,
        region_rank=reg_rank,
        is_telangana_specific=is_tg,
        region_note=reg_note,
    )


_STATE_SEARCH_INSTITUTIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    # --- 28 Indian States ---
    "Andhra Pradesh": (
        "Andhra Pradesh ANGRAU KVK ICAR",
        ("andhra pradesh", "andhra", "guntur", "vijayawada", "visakhapatnam",
         "tirupati", "kurnool", "anantapur", "nellore", "kakinada", "rajahmundry",
         "ongole", "eluru", "kadapa", "chittoor", "srikakulam", "vizianagaram",
         "amaravati", "prakasam", "bapatla", "maruteru"),
    ),
    "Arunachal Pradesh": (
        "Arunachal Pradesh CAU KVK ICAR",
        ("arunachal pradesh", "arunachal", "itanagar", "pasighat", "tawang", "ziro", "naharlagun"),
    ),
    "Assam": (
        "Assam AAU Jorhat KVK ICAR",
        ("assam", "guwahati", "jorhat", "silchar", "dibrugarh", "tezpur", "nagaon"),
    ),
    "Bihar": (
        "Bihar BAU Sabour RPCAU KVK ICAR",
        ("bihar", "patna", "gaya", "bhagalpur", "muzaffarpur", "darbhanga", "purnia", "samastipur"),
    ),
    "Chhattisgarh": (
        "Chhattisgarh IGKV Raipur KVK ICAR",
        ("chhattisgarh", "raipur", "bilaspur", "durg", "bhilai", "jagdalpur", "korba", "ambikapur"),
    ),
    "Goa": (
        "Goa ICAR CCARI Ela KVK agriculture department",
        ("goa", "panaji", "margao", "vasco", "mapusa", "ponda"),
    ),
    "Gujarat": (
        "Gujarat AAU JAU NAU SDAU KVK ICAR",
        ("gujarat", "ahmedabad", "anand", "vadodara", "surat", "rajkot", "junagadh",
         "navsari", "bhavnagar", "jamnagar", "gandhinagar", "mehsana"),
    ),
    "Haryana": (
        "Haryana CCSHAU HAU KVK ICAR",
        ("haryana", "hisar", "karnal", "rohtak", "gurugram", "ambala", "panipat", "sirsa", "kurukshetra"),
    ),
    "Himachal Pradesh": (
        "Himachal Pradesh CSKHPKV YSPUHF KVK ICAR",
        ("himachal pradesh", "himachal", "shimla", "palampur", "solan", "mandi", "kangra", "dharamshala", "kullu"),
    ),
    "Jharkhand": (
        "Jharkhand BAU Ranchi KVK ICAR",
        ("jharkhand", "ranchi", "jamshedpur", "dhanbad", "bokaro", "hazaribagh", "deoghar", "dumka"),
    ),
    "Karnataka": (
        "Karnataka UAS Bangalore UAS Dharwad KVK ICAR",
        ("karnataka", "bengaluru", "bangalore", "mysuru", "mysore", "dharwad",
         "hubballi", "hubli", "belagavi", "belgaum", "mangaluru", "dakshina kannada",
         "kalaburagi", "raichur", "ballari", "bellary", "shivamogga", "tumakuru",
         "hassan", "mandya", "davangere"),
    ),
    "Kerala": (
        "Kerala KAU KVK ICAR",
        ("kerala", "thiruvananthapuram", "kochi", "thrissur", "kozhikode", "palakkad",
         "kottayam", "alappuzha", "kollam", "kannur", "malappuram", "wayanad"),
    ),
    "Madhya Pradesh": (
        "Madhya Pradesh JNKVV RVSKVV KVK ICAR",
        ("madhya pradesh", "bhopal", "indore", "jabalpur", "gwalior", "ujjain", "sagar", "rewa", "satna"),
    ),
    "Maharashtra": (
        "Maharashtra MPKV PDKV VNMKV KVK ICAR",
        ("maharashtra", "pune", "nagpur", "nashik", "aurangabad", "chhatrapati sambhajinagar",
         "solapur", "kolhapur", "amravati", "akola", "rahuri", "jalgaon", "latur", "satara", "sangli"),
    ),
    "Manipur": (
        "Manipur CAU Imphal KVK ICAR",
        ("manipur", "imphal", "churachandpur", "thoubal", "bishnupur"),
    ),
    "Meghalaya": (
        "Meghalaya CAU CPGSAS Umiam KVK ICAR",
        ("meghalaya", "shillong", "tura", "umiam", "jowai"),
    ),
    "Mizoram": (
        "Mizoram CAU KVK ICAR agriculture department",
        ("mizoram", "aizawl", "lunglei", "champhai", "kolasib"),
    ),
    "Nagaland": (
        "Nagaland SASRD Medziphema KVK ICAR",
        ("nagaland", "kohima", "dimapur", "mokokchung", "medziphema"),
    ),
    "Odisha": (
        "Odisha OUAT KVK ICAR",
        ("odisha", "orissa", "bhubaneswar", "cuttack", "sambalpur", "berhampur",
         "puri", "balasore", "koraput", "rourkela"),
    ),
    "Punjab": (
        "Punjab PAU KVK ICAR",
        ("punjab", "ludhiana", "amritsar", "jalandhar", "patiala", "bathinda",
         "hoshiarpur", "moga", "sangrur", "ferozepur", "gurdaspur", "mohali"),
    ),
    "Rajasthan": (
        "Rajasthan SKRAU MPUAT KVK ICAR",
        ("rajasthan", "jaipur", "jodhpur", "udaipur", "kota", "bikaner", "ajmer", "alwar", "sikar"),
    ),
    "Sikkim": (
        "Sikkim CAU KVK ICAR agriculture department",
        ("sikkim", "gangtok", "namchi", "mangan", "gyalshing"),
    ),
    "Tamil Nadu": (
        "Tamil Nadu TNAU KVK ICAR",
        ("tamil nadu", "chennai", "coimbatore", "madurai", "tiruchirappalli", "trichy",
         "salem", "tirunelveli", "erode", "vellore", "thanjavur", "dindigul",
         "thoothukudi", "cuddalore", "villupuram", "karur"),
    ),
    "Telangana": (
        "Telangana PJTSAU KVK ICAR",
        ("telangana", "hyderabad", "warangal", "hanamkonda", "karimnagar", "khammam",
         "nizamabad", "nalgonda", "adilabad", "suryapet", "siddipet", "mahabubnagar",
         "medak", "sangareddy", "jagtial", "peddapalli", "mancherial", "kamareddy",
         "bhadradri", "kothagudem", "mahbubabad", "wanaparthy", "vikarabad",
         "jogulamba", "gadwal", "nagarkurnool", "narayanpet", "mulugu", "jayashankar",
         "nirmal", "sircilla", "jangaon", "rangareddy", "medchal"),
    ),
    "Tripura": (
        "Tripura CAU Lembucherra KVK ICAR",
        ("tripura", "agartala", "udaipur tripura", "dharmanagar", "kailashahar"),
    ),
    "Uttar Pradesh": (
        "Uttar Pradesh CSAUA&T NDUAT SVPUAT KVK ICAR",
        ("uttar pradesh", "lucknow", "kanpur", "varanasi", "agra", "meerut", "prayagraj",
         "allahabad", "gorakhpur", "bareilly", "jhansi", "ayodhya", "faizabad", "aligarh"),
    ),
    "Uttarakhand": (
        "Uttarakhand GBPUAT Pantnagar VCSG UUHF KVK ICAR",
        ("uttarakhand", "dehradun", "pantnagar", "haridwar", "haldwani", "nainital", "almora", "roorkee"),
    ),
    "West Bengal": (
        "West Bengal BCKV UBKV KVK ICAR",
        ("west bengal", "kolkata", "siliguri", "durgapur", "asansol", "bardhaman", "kalyani", "cooch behar"),
    ),
    # --- 8 Union Territories (national ICAR / local KVK fallback when no dedicated SAU exists) ---
    "Andaman and Nicobar Islands": (
        "Andaman and Nicobar ICAR CIARI KVK agriculture department",
        ("andaman and nicobar", "andaman", "nicobar", "port blair", "sri vijaya puram"),
    ),
    "Chandigarh": (
        "Chandigarh ICAR KVK agriculture department",
        ("chandigarh",),
    ),
    "Dadra and Nagar Haveli and Daman and Diu": (
        "Dadra and Nagar Haveli Daman and Diu ICAR KVK agriculture department",
        ("dadra and nagar haveli", "daman and diu", "daman", "diu", "silvassa"),
    ),
    "Delhi": (
        "Delhi ICAR IARI KVK agriculture department",
        ("delhi", "new delhi", "nct of delhi"),
    ),
    "Jammu and Kashmir": (
        "Jammu and Kashmir SKUAST Kashmir SKUAST Jammu KVK ICAR",
        ("jammu and kashmir", "jammu", "srinagar", "kashmir", "anantnag", "baramulla", "udhampur"),
    ),
    "Ladakh": (
        "Ladakh SKUAST KVK ICAR agriculture department",
        ("ladakh", "leh", "kargil"),
    ),
    "Lakshadweep": (
        "Lakshadweep ICAR CPCRI KVK agriculture department",
        ("lakshadweep", "kavaratti", "minicoy", "agatti"),
    ),
    "Puducherry": (
        "Puducherry PAJANCOA Karaikal KVK ICAR",
        ("puducherry", "pondicherry", "karaikal", "mahe", "yanam"),
    ),
}


def resolve_requested_indian_state(location: str | None) -> str | None:
    """Explicitly resolve one Indian state or Union Territory from a location string.

    Returns None when absent, ambiguous (2+ states/UTs matched), or unknown.
    """
    if not location or not location.strip():
        return None
    low = location.strip().lower()
    # Exact state/UT name check first (if multiple names appear, treat as ambiguous -> None!).
    exact_matches = [
        state_name
        for state_name in _STATE_SEARCH_INSTITUTIONS
        if re.search(rf"\b{re.escape(state_name.lower())}\b", low)
    ]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        return None

    matched_states: list[str] = []
    for state_name, (_, keywords) in _STATE_SEARCH_INSTITUTIONS.items():
        if any(re.search(rf"\b{re.escape(kw)}\b", low) for kw in keywords):
            matched_states.append(state_name)
    if len(matched_states) == 1:
        return matched_states[0]
    return None


def build_agri_search_queries(
    *,
    question: str,
    crop: str | None = None,
    growth_stage: str | None = None,
    soil_type: str | None = None,
    location: str | None = None,
) -> tuple[str, str]:
    """Construct state-appropriate official-institution and national fallback queries.

    Never injects unrelated state universities (e.g., PJTSAU/TNAU) into another state's query.
    """
    parts = [p.strip() for p in [crop, growth_stage, soil_type, question, location] if p and p.strip()]
    core = " ".join(parts)[:220]
    resolved_state = resolve_requested_indian_state(location)

    if resolved_state and resolved_state in _STATE_SEARCH_INSTITUTIONS:
        inst_terms, _ = _STATE_SEARCH_INSTITUTIONS[resolved_state]
        official_query = f"{core} {inst_terms} extension advisory"[:300]
        broad_query = f"{core} {resolved_state} state agricultural university ICAR research"[:300]
    else:
        # Unknown or uncertain region: query ONLY national Indian authorities (no unrelated states!)
        official_query = f"{core} India ICAR IMD KVK extension advisory"[:300]
        broad_query = f"{core} India agricultural research extension"[:300]

    return official_query, broad_query


def _canonicalize_unit(raw_unit: str) -> str:
    """Normalize whitespace, pluralization, and wording variants to a canonical unit key."""
    u = re.sub(r"\s+", "", raw_unit.lower())
    u = u.replace("per", "/")
    u = u.replace("./", "/")
    u = u.rstrip(".")
    u = u.replace("hectare", "ha").replace("litres", "l").replace("liters", "l")
    u = u.replace("litre", "l").replace("liter", "l")
    u = re.sub(r"(?:ltrs?\.?|lit\.?)(?=/|$)", "l", u)
    u = u.replace("grams", "g").replace("gram", "g")
    u = u.replace("quintals", "quintal").replace("tonnes", "t").replace("tonne", "t")
    u = u.replace("days", "day").replace("hours", "hour").replace("hrs", "hour").replace("hr", "hour")
    u = u.replace("weeks", "week")
    for prefix in ("sticky", "pheromone", "light", "yellow"):
        u = u.replace(f"{prefix}traps", "traps").replace(f"{prefix}trap", "traps")
    u = re.sub(r"\btrap(?=/|$)", "traps", u)
    if u in {"percent", "percentage"}:
        return "%"
    if u == "q/ha":
        return "quintal/ha"
    return u


def _extract_unit_values(text: str) -> list[tuple[str, str]]:
    """Return normalized (number_str, canonical_unit) pairs found in text."""
    if not text:
        return []
    normalized_text = text.translate(_TELUGU_DIGITS)
    results: list[tuple[str, str]] = []
    for match in _QUANTITY_UNIT_RE.finditer(normalized_text):
        num = re.sub(r"\s+", "", match.group(1).lower().replace("–", "-").replace("to", "-"))
        unit = _canonicalize_unit(match.group(2))
        results.append((num, unit))
    return results


def _normalize_qty_key(num: str, unit: str) -> str:
    return f"{num} {unit}".strip()


def _parse_numeric_range(num_str: str) -> tuple[float, float] | None:
    """Parse a single float or 'a-b' range."""
    if "-" in num_str:
        parts = num_str.split("-", 1)
        try:
            return float(parts[0]), float(parts[1])
        except ValueError:
            return None
    try:
        val = float(num_str)
        return val, val
    except ValueError:
        return None


def quantity_matches_with_unit(
    claim_qty: tuple[str, str],
    source_qtys: list[tuple[str, str]],
) -> bool:
    """Strict (number, unit) support check with dimensionally valid conversions only.

    Bare numbers NEVER satisfy a mismatched unit (e.g., '2 days' != '2 kg/ha', '2%' != '2 ml/l').
    """
    c_num, c_unit_raw = claim_qty
    c_unit = _canonicalize_unit(c_unit_raw)
    c_key = _normalize_qty_key(c_num, c_unit)
    c_meta = _UNIT_CANONICAL_MAP.get(c_unit)
    c_range = _parse_numeric_range(c_num)

    for s_num, s_unit_raw in source_qtys:
        s_unit = _canonicalize_unit(s_unit_raw)
        if _normalize_qty_key(s_num, s_unit) == c_key:
            return True
        if c_meta is None or c_range is None:
            continue
        s_meta = _UNIT_CANONICAL_MAP.get(s_unit)
        s_range = _parse_numeric_range(s_num)
        if s_meta is None or s_range is None:
            continue
        # Only convert within the EXACT same physical dimension!
        _, c_dim, c_mult = c_meta
        _, s_dim, s_mult = s_meta
        if c_dim != s_dim or c_mult is None or s_mult is None:
            continue
        c_lo, c_hi = c_range[0] * c_mult, c_range[1] * c_mult
        s_lo, s_hi = s_range[0] * s_mult, s_range[1] * s_mult
        tol_lo = max(1e-6, abs(s_lo) * 1e-3)
        tol_hi = max(1e-6, abs(s_hi) * 1e-3)
        if abs(c_lo - s_lo) <= tol_lo and abs(c_hi - s_hi) <= tol_hi:
            return True
    return False


def is_dosage_unit(unit: str) -> bool:
    return unit in _DOSAGE_UNITS


def extract_dosage_quantities(text: str) -> list[tuple[str, str]]:
    """Extract only application/concentration dosage quantities (e.g., kg/ha, ml/l, g/l)."""
    return [(n, u) for n, u in _extract_unit_values(text) if is_dosage_unit(u)]


_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s+(?:and|plus|followed\s+by|as\s+well\s+as)\s+|;\s+|,(?!\d)\s+)",
    re.IGNORECASE,
)

# Measurement subjects & chemical terms used to scope conflict detection so unrelated metrics
# sharing a unit (e.g., '50 kg/ha urea' vs '25 kg/ha zinc' or '2 cm water' vs '5 cm panicle')
# do NOT produce false conflicts.
_METRIC_SUBJECT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("standing_water", re.compile(r"\b(?:standing\s+water|water\s+depth|ponding|flood\w*|submergence)\b", re.I)),
    ("panicle_length", re.compile(r"\bpanicle\s+length\b", re.I)),
    ("plant_height", re.compile(r"\bplant\s+height\b", re.I)),
    ("row_spacing", re.compile(r"\b(?:row|plant)\s+spacing\b|\bspacing\b", re.I)),
    ("root_depth", re.compile(r"\broot(?:ing)?\s+depth\b", re.I)),
    ("rainfall", re.compile(r"\b(?:rain|rainfall|precipitation)\b", re.I)),
    ("humidity", re.compile(r"\b(?:humidity|rh)\b", re.I)),
    ("temperature", re.compile(r"\b(?:temperature|temp)\b", re.I)),
    ("urea", re.compile(r"\burea\b", re.I)),
    ("dap", re.compile(r"\bdap\b", re.I)),
    ("mop", re.compile(r"\bmop\b", re.I)),
    ("npk", re.compile(r"\bnpk\b", re.I)),
    ("potash", re.compile(r"\bpotash\b", re.I)),
    ("zinc", re.compile(r"\bzinc(?:\s+sulph?ate)?\b", re.I)),
    ("boron", re.compile(r"\bboron|borax\b", re.I)),
    ("sulphur", re.compile(r"\bsulph?ur\b", re.I)),
    ("chlorpyrifos", re.compile(r"\bchlorpyrifos\b", re.I)),
    ("imidacloprid", re.compile(r"\bimidacloprid|imida\b", re.I)),
    ("carbendazim", re.compile(r"\bcarbendazim\b", re.I)),
    ("mancozeb", re.compile(r"\bmancozeb\b", re.I)),
    ("tricyclazole", re.compile(r"\btricyclazole\b", re.I)),
    ("propiconazole", re.compile(r"\bpropiconazole\b", re.I)),
    ("fipronil", re.compile(r"\bfipronil\b", re.I)),
    ("emamectin", re.compile(r"\bemamectin\b", re.I)),
    ("spinosad", re.compile(r"\bspinosad\b", re.I)),
    ("thiamethoxam", re.compile(r"\bthiamethoxam\b", re.I)),
    ("atrazine", re.compile(r"\batrazine\b", re.I)),
    ("pendimethalin", re.compile(r"\bpendimethalin\b", re.I)),
    ("glyphosate", re.compile(r"\bglyphosate\b", re.I)),
    ("butachlor", re.compile(r"\bbutachlor\b", re.I)),
    ("pretilachlor", re.compile(r"\bpretilachlor\b", re.I)),
    ("bispyribac", re.compile(r"\bbispyribac\b", re.I)),
    ("thiophanate", re.compile(r"\bthiophanate(?:-methyl)?\b", re.I)),
    ("copper_hydroxide", re.compile(r"\bcopper\s+hydroxide\b", re.I)),
    ("copper_oxychloride", re.compile(r"\bcopper\s+oxychloride\b", re.I)),
    ("neem_oil", re.compile(r"\bneem\s+oil\b", re.I)),
)


def _qty_to_base(num_str: str, unit: str) -> tuple[str, tuple[float, float]] | None:
    """Convert (num_str, canonical_unit) to (dimension, (base_lo, base_hi)) when dimensionally known."""
    meta = _UNIT_CANONICAL_MAP.get(unit)
    rng = _parse_numeric_range(num_str)
    if meta is None or rng is None:
        return None
    _, dim, mult = meta
    if mult is None:
        return None
    return dim, (rng[0] * mult, rng[1] * mult)


def _detect_subject(clause: str) -> str:
    for name, pat in _METRIC_SUBJECT_PATTERNS:
        if pat.search(clause):
            return name
    return "unattributed"


def find_dimension_conflicts(
    accepted: list[AgriSourceAssessment],
    *,
    target_crop: str | None = None,
) -> dict[tuple[str, str], list[tuple[int, str, tuple[float, float]]]]:
    """Detect dimensionally equivalent cross-unit conflicts scoped by (subject, dimension).

    - Flags conflicts such as '50 kg/ha urea' vs '0.1 t/ha urea', or '2 cm standing water' vs '50 mm standing water'.
    - Does NOT raise false conflicts for unrelated metrics sharing a unit (e.g., '50 kg/ha urea' vs '25 kg/ha zinc').
    - Returns {(subject, dimension): [(source_idx, raw_label, (base_lo, base_hi)), ...]}.
    """
    bucket: dict[tuple[str, str], list[tuple[int, str, tuple[float, float]]]] = {}
    for idx, item in enumerate(accepted, start=1):
        if target_crop:
            passages = extract_crop_scoped_passages(item.source.snippet, target_crop)
            scoped_texts = [p.text for p in passages if p.ownership == "target"]
        else:
            scoped_texts = [item.source.snippet]

        seen_for_src: set[tuple[str, str, float, float]] = set()
        for p_text in scoped_texts:
            for clause in _CLAUSE_SPLIT_RE.split(p_text):
                clean = clause.strip()
                if not clean:
                    continue
                subj = _detect_subject(clean)
                for num, unit in _extract_unit_values(clean):
                    base_info = _qty_to_base(num, unit)
                    if base_info is None:
                        continue
                    dim, base_rng = base_info
                    dedup_key = (subj, dim, round(base_rng[0], 4), round(base_rng[1], 4))
                    if dedup_key in seen_for_src:
                        continue
                    seen_for_src.add(dedup_key)
                    raw_label = f"{num} {unit}"
                    bucket.setdefault((subj, dim), []).append((idx, raw_label, base_rng))

    conflicts: dict[tuple[str, str], list[tuple[int, str, tuple[float, float]]]] = {}
    for key, entries in bucket.items():
        # Detect contradictory values BOTH across different sources AND across separate
        # passages within the SAME source (identical normalized values are deduplicated per source).
        if len(entries) < 2:
            continue
        # Compare normalized base values with tolerance (so 2 cm == 20 mm and 50 kg/acre == 123.55 kg/ha).
        distinct_vals: list[tuple[float, float]] = []
        for _, _, (lo, hi) in entries:
            if not any(
                abs(lo - dlo) <= max(1e-6, abs(dlo) * 1e-3)
                and abs(hi - dhi) <= max(1e-6, abs(dhi) * 1e-3)
                for dlo, dhi in distinct_vals
            ):
                distinct_vals.append((lo, hi))
        if len(distinct_vals) >= 2:
            conflicts[key] = entries
    return conflicts


def _detect_conflicting_units(
    accepted: list[AgriSourceAssessment],
    *,
    target_crop: str | None = None,
) -> dict[str, list[tuple[int, str]]]:
    """Backwards-compatible conflict summary keyed by dimension/unit from find_dimension_conflicts()."""
    dim_conflicts = find_dimension_conflicts(accepted, target_crop=target_crop)
    summary: dict[str, list[tuple[int, str]]] = {}
    for (subj, dim), entries in dim_conflicts.items():
        label_key = f"{subj}:{dim}" if subj != "unattributed" else dim
        summary[label_key] = [(idx, raw) for idx, raw, _ in entries]
    return summary


@dataclass(frozen=True)
class ClaimVerificationBatch:
    verifications: list[ClaimVerification]
    total_claims_detected: int
    verified_claims_count: int
    unverified_claims_count: int
    verification_incomplete: bool = False
    incomplete_reason: str | None = None
    unverified_reason_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class WeatherFreshnessResult:
    status: str  # "fresh" | "stale" | "uncertain"
    is_stale: bool
    observation_utc: str | None
    observation_ist: str | None
    timezone_name: str | None
    age_minutes: float | None
    reason: str | None = None


@dataclass(frozen=True)
class BilingualConsistencyResult:
    warnings: list[str] = field(default_factory=list)
    invalid_citations: list[str] = field(default_factory=list)
    unverified_notice: str | None = None
    consistent: bool = True


_PRIORITY_CHEMICAL_CLAIM_RE = re.compile(
    r"\b(?:urea|dap|mop|npk|potash|zinc|boron|sulphur|sulfur|fertiliz\w*|pesticide\w*|"
    r"insecticide\w*|fungicide\w*|herbicide\w*|weedicide\w*|spray\w*|dosage|dose|"
    r"chemical\w*|chlorpyrifos|imidacloprid|carbendazim|mancozeb|tricyclazole|"
    r"propiconazole|fipronil|atrazine|glyphosate|pendimethalin|butachlor|neem\s+oil)\b",
    re.IGNORECASE,
)
_PRIORITY_HIGH_STAKES_RE = re.compile(
    r"\b(?:irrigat\w*|standing\s+water|drain\w*|water\s+depth|soil\s+moisture|"
    r"disease\w*|blast|blight|rot|wilt|rust|infection|pest\w*|treatment\w*|"
    r"safety|toxic\w*|poison\w*|kvk|warning|avoid|withhold|do\s+not)\b",
    re.IGNORECASE,
)
_HEADING_ONLY_RE = re.compile(
    r"^(?:#{1,6}\s+.+|[A-Za-z0-9\s()/'&,\-]{2,70}:\s*|\*{1,2}[^*]{2,70}\*{1,2}:?\s*|"
    r"(?:section|step|part)\s+\d+[\s:.\-].*)$",
    re.IGNORECASE,
)
_TELUGU_UNIT_EXTRACT_RE = re.compile(
    r"(?:"
    r"(\d+(?:\.\d+)?(?:\s*(?:[-–]|to)\s*\d+(?:\.\d+)?)?)\s*"
    r"(కి\.?\s*గ్రా\.?\s*/\s*(?:ఎకరం|ఎకరానికి|హెక్టార్|హెక్టారుకు)|"
    r"మి\.?\s*లీ\.?\s*/\s*(?:లీటర్|లీటరుకు|ఎకరం|హెక్టార్|litres?|liters?|ltrs?\.?|lit\.?|l)|"
    r"గ్రా\.?\s*/\s*(?:లీటర్|లీటరుకు|ఎకరం|హెక్టార్|litres?|liters?|ltrs?\.?|lit\.?|l)|"
    r"(?:జిగురు\s*|ఫెరోమోన్\s*|లైట్\s*)?(?:ట్రాప్స్?|ఎరలు|ఉచ్చులు)\s*/\s*(?:ఎకరం|ఎకరానికి|హెక్టార్|హెక్టారుకు)|"
    r"సెం\.?\s*మీ\.?|సెంటీమీటర్(?:ల[ుో]?)?|"
    r"మి\.?\s*మీ\.?|మిల్లీమీటర్(?:ల[ుో]?)?|"
    r"కి\.?\s*గ్రా\.?|కిలోగ్రామ?ు?ల?[ుో]?|కిలోల[ుో]?|కేజీ(?:ల[ుో]?)?|"
    r"మి\.?\s*లీ\.?|మిల్లీలీటర్(?:ల[ుో]?)?|"
    r"గ్రాముల[ుో]?|గ్రా\.?|"
    r"లీటర్(?:ల[ుో]?)?|లీటరు|"
    r"రోజు(?:ల[ుో]?)?|గంట(?:ల[ుో]?)?|వార(?:ం|ాల[ుో]?)|"
    r"శాతం|%)"
    r"|"
    r"(ఎకరానికి|హెక్టారుకు|లీటరుకు|లీటరుకి)\s*"
    r"(\d+(?:\.\d+)?(?:\s*(?:[-–]|to)\s*\d+(?:\.\d+)?)?)\s*"
    r"(కి\.?\s*గ్రా\.?|కిలోల[ుో]?|కేజీ(?:ల[ుో]?)?|గ్రాముల[ుో]?|గ్రా\.?|"
    r"మి\.?\s*లీ\.?|మిల్లీలీటర్(?:ల[ుో]?)?|లీటర్(?:ల[ుో]?)?|లీటరు|"
    r"(?:జిగురు\s*|ఫెరోమోన్\s*|లైట్\s*)?(?:ట్రాప్స్?|ఎరలు|ఉచ్చులు)|"
    r"kg|g|ml|l)?"
    r")",
    re.IGNORECASE,
)
_TELUGU_CHEM_DOSAGE_HINT_RE = re.compile(
    r"(?:పురుగుమందు|శిలీంధ్రనాశని|కలుపు\s*మందు|ఎరువు|యూరియా|డీఏపీ|ఎంఓపీ|ఎన్పీకే|"
    r"పొటాష్|జింక్|బోరాన్|మోతాదు|వేప\s*నూనె|మందు|రసాయన)",
    re.IGNORECASE,
)
_EN_CHEM_HINT_RE = re.compile(
    r"\b(?:pesticide|insecticide|fungicide|herbicide|fertilizer|fertiliser|"
    r"urea|dap|mop|npk|potash|zinc|boron|dose|dosage|neem\s+oil|chemical)\b",
    re.IGNORECASE,
)


def _canonicalize_te_unit(raw_unit: str, postposition: str = "") -> str:
    u = re.sub(r"\s+", "", (raw_unit or "").lower())
    pp = re.sub(r"\s+", "", (postposition or "").lower())
    base = ""
    if any(k in u for k in ("సెం.మీ", "సెంమీ", "సెంటీమీటర్")):
        base = "cm"
    elif any(k in u for k in ("మి.మీ", "మిమీ", "మిల్లీమీటర్")):
        base = "mm"
    elif any(k in u for k in ("కి.గ్రా", "కిగ్రా", "కిలో", "కేజీ")) or u == "kg":
        base = "kg"
    elif any(k in u for k in ("మి.లీ", "మిలీ", "మిల్లీలీటర్")) or u == "ml":
        base = "ml"
    elif any(k in u for k in ("గ్రా",)) or u == "g":
        base = "g"
    elif any(k in u for k in ("లీటర్", "లీటరు")) or u == "l":
        base = "l"
    elif "రోజు" in u:
        base = "day"
    elif "గంట" in u:
        base = "hour"
    elif "వార" in u:
        base = "week"
    elif "శాతం" in u or u == "%":
        base = "%"
    elif any(k in u for k in ("ట్రాప్", "ఎరలు", "ఉచ్చులు")):
        base = "traps"

    if "/" in u:
        if any(k in u for k in ("ఎకర",)):
            return f"{base}/acre" if base else u
        if any(k in u for k in ("హెక్ట",)):
            return f"{base}/ha" if base else u
        if any(k in u for k in ("లీట",)) or re.search(r"/(?:litres?|liters?|ltrs?\.?|lit\.?|l)$", u):
            return f"{base}/l" if base else u
    if pp:
        if "ఎకరానికి" in pp and base in {"kg", "g", "ml", "l", "traps"}:
            return f"{base}/acre"
        if "హెక్టారుకు" in pp and base in {"kg", "g", "ml", "l", "traps"}:
            return f"{base}/ha"
        if ("లీటరుకు" in pp or "లీటరుకి" in pp) and base in {"ml", "g", "mg"}:
            return f"{base}/l"
    return base or u


def _extract_bilingual_quantities(text: str) -> list[tuple[str, str]]:
    """Extract normalized (number, canonical_unit) pairs from English or Telugu text."""
    if not text:
        return []
    normalized = text.translate(_TELUGU_DIGITS)
    found: list[tuple[str, str]] = _extract_unit_values(normalized)
    seen = {(_normalize_qty_key(n, u)) for n, u in found}
    for m in _TELUGU_UNIT_EXTRACT_RE.finditer(normalized):
        if m.group(1) and m.group(2):
            num = re.sub(r"\s+", "", m.group(1).lower().replace("–", "-").replace("to", "-"))
            unit = _canonicalize_te_unit(m.group(2))
        elif m.group(3) and m.group(4):
            num = re.sub(r"\s+", "", m.group(4).lower().replace("–", "-").replace("to", "-"))
            raw_u = m.group(5) or ""
            unit = _canonicalize_te_unit(raw_u, postposition=m.group(3))
            if not raw_u:
                continue
        else:
            continue
        key = _normalize_qty_key(num, unit)
        if unit and key not in seen:
            seen.add(key)
            found.append((num, unit))
    return found


def _extract_bare_numbers_excluding_citations(text: str) -> set[str]:
    """Return numeric tokens excluding [n] citation markers."""
    if not text:
        return set()
    without_cites = _CITATION_RE.sub(" ", text.translate(_TELUGU_DIGITS))
    return set(re.findall(r"(?<![a-zA-Z0-9])\d+(?:\.\d+)?(?![a-zA-Z0-9])", without_cites))


def _extract_and_prioritize_claims(
    english_text: str,
    *,
    max_claims: int = _MAX_VERIFIED_CLAIMS,
    max_scan_chars: int = _MAX_CLAIM_SCAN_CHARS,
) -> tuple[list[str], int, bool, str | None]:
    """Extract all actionable claims (excluding headings), prioritizing safety/numeric/chemical claims.

    Returns (selected_claims, total_detected, verification_incomplete, incomplete_reason).
    """
    if not english_text or not english_text.strip():
        return [], 0, False, None

    truncated_input = len(english_text) > max_scan_chars
    scan_text = english_text[:max_scan_chars] if truncated_input else english_text

    # Split on newlines first so heading lines stay isolated from following sentences.
    scored_claims: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    order_idx = 0
    oversized_unverified = 0
    for block in re.split(r"\r?\n+", scan_text):
        stripped_block = block.strip()
        if not stripped_block:
            continue
        # Skip Markdown headings, colon-only headings, section labels, and bold title-only lines
        if _HEADING_ONLY_RE.match(stripped_block):
            continue
        if stripped_block.lower().startswith(("section ", "note:", "advisory only", "disclaimer")):
            continue

        for raw_sent in re.split(r"(?<=[.!?])\s+", stripped_block):
            # Strip list bullet/number marker WITHOUT chewing into opening Markdown **bold**.
            clean = re.sub(r"^(?:\s*[-*•]\s+|\s*\d+[.)]\s+)", "", raw_sent).strip()
            clean = re.sub(r"^[\s.]+", "", clean).strip()
            # Unwrap balanced **bold** spans and remove any orphan ** markers so claims never show broken Markdown.
            clean = re.sub(r"\*\*([^*]+?)\*\*", r"\1", clean)
            if "**" in clean:
                clean = clean.replace("**", "")
            clean = re.sub(r"\s{2,}", " ", clean).strip()
            if len(clean) < 6:
                continue
            if _HEADING_ONLY_RE.match(clean):
                continue
            if clean.lower().startswith(("section ", "note:", "advisory only", "disclaimer")):
                continue

            has_action = bool(_CLAIM_ACTION_RE.search(clean))
            has_qty = bool(_QUANTITY_UNIT_RE.search(clean))
            has_cite = bool(_CITATION_RE.search(clean))
            has_chem = bool(_PRIORITY_CHEMICAL_CLAIM_RE.search(clean))
            has_high_stakes = bool(_PRIORITY_HIGH_STAKES_RE.search(clean))
            if not (has_action or has_qty or has_cite):
                continue

            if len(clean) > 400:
                oversized_unverified += 1
                continue

            sig = clean.lower()[:90]
            if sig in seen:
                continue
            seen.add(sig)

            # Higher priority = smaller tier value (0=chemical/dosage/numeric, 1=irrigation/disease/safety, 2=other)
            if has_chem or has_qty:
                tier = 0
            elif has_high_stakes:
                tier = 1
            else:
                tier = 2
            scored_claims.append((tier, order_idx, clean))
            order_idx += 1

    total_detected = len(scored_claims) + oversized_unverified
    reasons: list[str] = []
    if truncated_input:
        reasons.append(
            f"Response exceeded {max_scan_chars:,} characters; text beyond the scan limit was not verified."
        )
    if oversized_unverified:
        reasons.append(
            f"{oversized_unverified} actionable statement(s) exceeded 400 characters and could not be verified reliably."
        )

    if len(scored_claims) > max_claims:
        # Prioritize highest-stakes claims, then restore original reading order among selected items.
        selected = sorted(
            sorted(scored_claims, key=lambda t: (t[0], t[1]))[:max_claims],
            key=lambda t: t[1],
        )
        reasons.append(
            f"{len(scored_claims) - max_claims} of {total_detected} actionable claim(s) exceeded the "
            f"processing cap ({max_claims}) and were left unverified."
        )
    else:
        selected = scored_claims

    incomplete = bool(reasons)
    return [c for _, _, c in selected], total_detected, incomplete, (" ".join(reasons) if reasons else None)


def _split_claims(english_text: str) -> list[str]:
    """Extract actionable candidate sentences from English advisory output (excluding headings)."""
    claims, _, _, _ = _extract_and_prioritize_claims(english_text)
    return claims


def _stem_target(word: str) -> str:
    w = word.lower().strip()
    for suf in ("ing", "tion", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


_TE_NEG_IRR_RE = re.compile(
    r"(?:నీరు\s*(?:పెట్టవద్దు|పెట్టకండి|వద్దు|ఆపండి|నిలిపివేయండి)|"
    r"నీటి\s*పారుదల\s*(?:వద్దు|కూడదు|నివారించండి|ఆపండి|అవసరం\s*లేదు))"
)
_TE_AFFIRM_IRR_RE = re.compile(
    r"(?:నీరు\s*(?:పెట్టండి|అందించండి|ఇవ్వండి)|"
    r"నీటి\s*పారుదల\s*(?:అవసరం|సిఫార్సు|చేయండి))"
)
_TE_NEG_APPLY_RE = re.compile(
    r"(?:వేయవద్దు|వేయకండి|వాడవద్దు|వాడకండి|పిచికారీ\s*(?:చేయవద్దు|చేయకండి|వద్దు|కూడదు))"
)
_TE_AFFIRM_APPLY_RE = re.compile(
    r"(?:వేయండి|వాడండి|పిచికారీ\s*చేయండి|చల్లండి)"
)
_TE_NEG_REQ_RE = re.compile(r"(?:అవసరం\s*లేదు|అక్కర్లేదు|అనవసరం)")
_TE_AFFIRM_REQ_RE = re.compile(r"(?:అవసరం|తప్పనిసరి|అత్యవసరం)")
_TE_INCREASE_RE = re.compile(r"(?:పెంచండి|పెంచుతుంది|ఎక్కువ\s*చేయండి)")
_TE_DECREASE_RE = re.compile(r"(?:తగ్గించండి|తగ్గిస్తుంది|తక్కువ\s*చేయండి)")
_TE_ABSENCE_RE = re.compile(r"(?:కనిపించడం\s*లేదు|రహితం|లేవు|లేదు)")
_TE_PRESENCE_RE = re.compile(r"(?:కనిపిస్తున్నాయి|కనిపించింది|ఉన్నాయి|ఉంది)")
_TE_PREVENT_RE = re.compile(r"(?:నివారిస్తుంది|నియంత్రిస్తుంది|రక్షిస్తుంది|నివారించండి)")
_TE_CAUSE_RE = re.compile(r"(?:కలిగిస్తుంది|కారణమవుతుంది|పెరుగుతుంది)")
_TE_NEG_OUTCOME_RE = re.compile(r"(?:తెగులు|అగ్గితెగులు|కుళ్ళు|పురుగు|నష్టం|వాడిపోవడం)")


def detect_claim_contradiction(claim: str, passage: str) -> str | None:
    """Deterministic English, Telugu, and mixed-language polarity/contradiction check.

    NOTE: Regex-based checks catch explicit opposite-action/polarity mismatches but do NOT
    constitute full semantic understanding. Returns a short human-readable reason when a
    contradiction is detected, or None otherwise.
    """
    if not claim or not passage:
        return None
    c = _CITATION_RE.sub("", claim).strip().lower()
    p = passage.strip().lower()

    # 1. Opposite irrigation actions (English + Telugu + mixed; strip negated spans first!)
    c_neg_irr = bool(_NEG_IRRIGATION_RE.search(c) or _TE_NEG_IRR_RE.search(c))
    p_neg_irr = bool(_NEG_IRRIGATION_RE.search(p) or _TE_NEG_IRR_RE.search(p))
    c_no_neg_irr = _TE_NEG_IRR_RE.sub(" ", _NEG_IRRIGATION_RE.sub(" ", c))
    p_no_neg_irr = _TE_NEG_IRR_RE.sub(" ", _NEG_IRRIGATION_RE.sub(" ", p))
    c_aff_irr = bool(_AFFIRM_IRRIGATION_RE.search(c_no_neg_irr) or _TE_AFFIRM_IRR_RE.search(c_no_neg_irr))
    p_aff_irr = bool(_AFFIRM_IRRIGATION_RE.search(p_no_neg_irr) or _TE_AFFIRM_IRR_RE.search(p_no_neg_irr))
    if (c_neg_irr and p_aff_irr and not p_neg_irr) or (p_neg_irr and c_aff_irr and not c_neg_irr):
        return "Opposite irrigation polarity detected (avoid/withhold/stop irrigation vs recommend/apply irrigation)."

    # 2. Apply / spray / use vs do not apply / avoid applying (English + Telugu + mixed)
    c_neg_app = bool(_NEG_APPLY_RE.search(c) or _TE_NEG_APPLY_RE.search(c))
    p_neg_app = bool(_NEG_APPLY_RE.search(p) or _TE_NEG_APPLY_RE.search(p))
    c_no_neg_app = _TE_NEG_APPLY_RE.sub(" ", _NEG_APPLY_RE.sub(" ", c))
    p_no_neg_app = _TE_NEG_APPLY_RE.sub(" ", _NEG_APPLY_RE.sub(" ", p))
    c_aff_app = bool(_AFFIRM_APPLY_RE.search(c_no_neg_app) or _TE_AFFIRM_APPLY_RE.search(c_no_neg_app))
    p_aff_app = bool(_AFFIRM_APPLY_RE.search(p_no_neg_app) or _TE_AFFIRM_APPLY_RE.search(p_no_neg_app))
    if (c_neg_app and p_aff_app and not p_neg_app) or (p_neg_app and c_aff_app and not c_neg_app):
        return "Opposite application polarity detected (apply/spray/use vs do not apply/avoid applying)."

    # 3. Required vs not required / unnecessary (English + Telugu + mixed)
    c_neg_req = bool(_NEG_REQUIRED_RE.search(c) or _TE_NEG_REQ_RE.search(c))
    p_neg_req = bool(_NEG_REQUIRED_RE.search(p) or _TE_NEG_REQ_RE.search(p))
    c_no_neg_req = _TE_NEG_REQ_RE.sub(" ", _NEG_REQUIRED_RE.sub(" ", c))
    p_no_neg_req = _TE_NEG_REQ_RE.sub(" ", _NEG_REQUIRED_RE.sub(" ", p))
    c_aff_req = bool(_AFFIRM_REQUIRED_RE.search(c_no_neg_req) or _TE_AFFIRM_REQ_RE.search(c_no_neg_req))
    p_aff_req = bool(_AFFIRM_REQUIRED_RE.search(p_no_neg_req) or _TE_AFFIRM_REQ_RE.search(p_no_neg_req))
    if (c_neg_req and p_aff_req and not p_neg_req) or (p_neg_req and c_aff_req and not c_neg_req):
        return "Opposite requirement polarity detected (required/essential vs not required/unnecessary)."

    # 4. Presence vs absence (English + Telugu + mixed; strip absence phrases first!)
    c_abs = bool(_ABSENCE_RE.search(c) or _TE_ABSENCE_RE.search(c))
    p_abs = bool(_ABSENCE_RE.search(p) or _TE_ABSENCE_RE.search(p))
    c_no_abs = _TE_ABSENCE_RE.sub(" ", _ABSENCE_RE.sub(" ", c))
    p_no_abs = _TE_ABSENCE_RE.sub(" ", _ABSENCE_RE.sub(" ", p))
    c_pres = bool(_PRESENCE_RE.search(c_no_abs) or _TE_PRESENCE_RE.search(c_no_abs))
    p_pres = bool(_PRESENCE_RE.search(p_no_abs) or _TE_PRESENCE_RE.search(p_no_abs))
    if (c_abs and p_pres and not p_abs) or (p_abs and c_pres and not c_abs):
        return "Opposite presence/absence polarity detected (present/detected vs absent/not found)."

    # 5. Increase vs decrease (English + Telugu + mixed)
    c_te_inc = bool(_TE_INCREASE_RE.search(c))
    c_te_dec = bool(_TE_DECREASE_RE.search(c))
    p_te_inc = bool(_TE_INCREASE_RE.search(p))
    p_te_dec = bool(_TE_DECREASE_RE.search(p))
    if (c_te_inc and p_te_dec and not c_te_dec and not p_te_inc) or (
        c_te_dec and p_te_inc and not c_te_inc and not p_te_dec
    ):
        return "Opposite directional recommendation detected in Telugu (increase vs decrease)."

    c_inc_matches = list(_INCREASE_RE.finditer(c))
    c_dec_matches = list(_DECREASE_RE.finditer(c))
    p_inc_matches = list(_INCREASE_RE.finditer(p))
    p_dec_matches = list(_DECREASE_RE.finditer(p))
    c_only_inc = (bool(c_inc_matches) or c_te_inc) and not (c_dec_matches or c_te_dec)
    c_only_dec = (bool(c_dec_matches) or c_te_dec) and not (c_inc_matches or c_te_inc)
    p_only_inc = (bool(p_inc_matches) or p_te_inc) and not (p_dec_matches or p_te_dec)
    p_only_dec = (bool(p_dec_matches) or p_te_dec) and not (p_inc_matches or p_te_inc)
    if (c_only_inc and p_only_dec) or (c_only_dec and p_only_inc):
        c_objs = {
            _stem_target(tok)
            for m in (c_inc_matches + c_dec_matches)
            for tok in (m.group("obj") or "").split()
            if len(tok) >= 3 and tok not in _ACTION_STOPWORDS
        }
        p_objs = {
            _stem_target(tok)
            for m in (p_inc_matches + p_dec_matches)
            for tok in (m.group("obj") or "").split()
            if len(tok) >= 3 and tok not in _ACTION_STOPWORDS
        }
        if (c_objs & p_objs) or not (c_objs and p_objs):
            return "Opposite directional recommendation detected (increase/raise vs decrease/reduce)."

    # 6. Prevent / protect / control vs cause / induce / trigger / worsen (negative outcomes; EN + TE + mixed)
    c_prev = bool(_PREVENT_RE.search(c) or _TE_PREVENT_RE.search(c))
    p_prev = bool(_PREVENT_RE.search(p) or _TE_PREVENT_RE.search(p))
    c_no_prev = _TE_PREVENT_RE.sub(" ", _PREVENT_RE.sub(" ", c))
    p_no_prev = _TE_PREVENT_RE.sub(" ", _PREVENT_RE.sub(" ", p))
    c_cause = bool(_CAUSE_RE.search(c_no_prev) or _TE_CAUSE_RE.search(c_no_prev))
    p_cause = bool(_CAUSE_RE.search(p_no_prev) or _TE_CAUSE_RE.search(p_no_prev))
    has_neg_outcome = bool(
        _NEGATIVE_OUTCOME_RE.search(c)
        or _NEGATIVE_OUTCOME_RE.search(p)
        or _TE_NEG_OUTCOME_RE.search(c)
        or _TE_NEG_OUTCOME_RE.search(p)
    )
    if has_neg_outcome and ((c_prev and p_cause and not p_prev) or (p_prev and c_cause and not c_prev)):
        return "Opposite outcome polarity detected (prevents/protects against vs causes/worsens)."

    # 7. General negation mismatch: avoid/not recommended/do not <target> vs recommend/should <same target>
    c_neg_targets = {
        _stem_target(m.group("target"))
        for m in _NEG_ACTION_TARGET_RE.finditer(c)
        if m.group("target") not in _ACTION_STOPWORDS
    }
    p_neg_targets = {
        _stem_target(m.group("target"))
        for m in _NEG_ACTION_TARGET_RE.finditer(p)
        if m.group("target") not in _ACTION_STOPWORDS
    }
    c_aff_matches = list(_AFFIRM_RECOMMEND_TARGET_RE.finditer(_NEG_ACTION_TARGET_RE.sub(" ", c)))
    p_aff_matches = list(_AFFIRM_RECOMMEND_TARGET_RE.finditer(_NEG_ACTION_TARGET_RE.sub(" ", p)))
    c_aff_targets = {
        tok
        for m in c_aff_matches
        for tok in (_stem_target(m.group("target")), _stem_target(m.group("verb")))
        if tok not in _ACTION_STOPWORDS
    }
    p_aff_targets = {
        tok
        for m in p_aff_matches
        for tok in (_stem_target(m.group("target")), _stem_target(m.group("verb")))
        if tok not in _ACTION_STOPWORDS
    }
    overlap_targets = (c_neg_targets & p_aff_targets) | (p_neg_targets & c_aff_targets)
    if overlap_targets:
        return (
            "Negation mismatch detected on action/target "
            f"({', '.join(sorted(overlap_targets)[:3])}): avoid/do not vs recommend/apply."
        )

    return None


_SOURCE_UNCERTAINTY_RE = re.compile(
    r"\b(?:under\s+investigation|still\s+being\s+(?:studied|investigated)|"
    r"being\s+carried\s+out\s+under\s+controlled\s+conditions|"
    r"under\s+controlled\s+conditions\s+to\s+establish|"
    r"relationship\s+is\s+being\s+studied\s+to\s+establish\s+transmission|"
    r"field\s+transmission\s+(?:is\s+)?not\s+(?:yet\s+)?established|"
    r"transmission\s+relationship\s+remains\s+under\s+investigation|"
    r"not\s+yet\s+confirmed|unconfirmed|suspected|preliminary|hypothesiz\w*|"
    r"may\s+be\s+associated|possible\s+vector|potential\s+vector|"
    r"remains?\s+unclear|inconclusive|further\s+(?:study|research)\s+(?:is\s+)?needed|"
    r"evidence\s+is\s+(?:limited|insufficient)|yet\s+to\s+be\s+established)\b|"
    r"(?:పరిశోధనలో\s+ఉంది|ఇంకా\s+నిర్ధారించబడలేదు|ధృవీకరించబడలేదు|సందేహాస్పద|ప్రాథమిక)",
    re.IGNORECASE,
)

_CLAIM_OVERSTATES_CERTAINTY_RE = re.compile(
    r"\b(?:confirmed\s+(?:virus\s+)?vector|known\s+(?:virus\s+)?vector|"
    r"proven\s+(?:to\s+)?(?:transmit|vector|cause)|established\s+(?:virus\s+)?vector|"
    r"definitely\s+(?:transmits?|causes?|spreads?)|"
    r"is\s+an?\s+(?:insect\s+|virus\s+)?vector|"
    r"acts?\s+as\s+an?\s+(?:insect\s+|virus\s+)?vector|"
    r"serves?\s+as\s+an?\s+(?:insect\s+|virus\s+)?vector|"
    r"transmits?\s+(?:the\s+)?[a-z\s]{0,20}virus|"
    r"spreads?\s+(?:the\s+)?[a-z\s]{0,20}virus|"
    r"vector\s+of\s+[a-z\s]{0,25}(?:virus|disease))\b|"
    r"(?:నిర్ధారించబడిన\s+వాహకం|వైరస్\s+వ్యాప్తి\s+చేస్తుంది|ఖచ్చితంగా\s+కలిగిస్తుంది)",
    re.IGNORECASE,
)


def detect_research_uncertainty_mismatch(claim: str, passage: str) -> str | None:
    """Block definitive vector/causal claims when source reports preliminary/uncertain research.

    A definitive vector assertion (e.g., 'is an insect vector', 'transmits the virus',
    'confirmed vector') is rejected even if a caveat like 'under controlled conditions'
    or 'not yet confirmed' is appended in another clause.
    """
    if not claim or not passage:
        return None
    if _SOURCE_UNCERTAINTY_RE.search(passage):
        if _CLAIM_OVERSTATES_CERTAINTY_RE.search(claim):
            return (
                "Source reports this relationship as preliminary/under investigation, "
                "but the claim includes a definitive vector or transmission assertion."
            )
    return None


def _select_best_supporting_passage(
    claim_tokens: set[str],
    claim_quantities: list[tuple[str, str]],
    candidate_entries: list[tuple[AgriSourceAssessment, str]],
) -> tuple[AgriSourceAssessment | None, str | None, float]:
    """Select the single verbatim passage that best supports the claim (never inventing text)."""
    if not candidate_entries:
        return None, None, 0.0

    best_item: AgriSourceAssessment | None = None
    best_passage: str | None = None
    best_overlap = 0.0
    best_score = -1.0

    for item, p_text in candidate_entries:
        p_low = p_text.lower()
        overlap = (
            sum(1 for t in claim_tokens if t in p_low) / len(claim_tokens)
            if claim_tokens
            else 0.0
        )
        p_qtys = _extract_unit_values(p_text)
        qty_hits = sum(1 for q in claim_quantities if quantity_matches_with_unit(q, p_qtys))
        # Strongly prefer a single passage containing BOTH exact quantities AND high claim overlap
        score = overlap + (qty_hits * 0.5)
        if score > best_score:
            best_score = score
            best_overlap = overlap
            best_item = item
            best_passage = p_text.strip()

    return best_item, best_passage, best_overlap


def verify_agriculture_claims_with_meta(
    english_text: str,
    accepted: list[AgriSourceAssessment],
    *,
    crop: str | None = None,
    growth_stage: str | None = None,
    max_claims: int = _MAX_VERIFIED_CLAIMS,
    max_scan_chars: int = _MAX_CLAIM_SCAN_CHARS,
) -> ClaimVerificationBatch:
    """Verify actionable claims with explicit completeness, counts, and invalid-citation detection."""
    claims, total_detected, incomplete, incomplete_reason = _extract_and_prioritize_claims(
        english_text,
        max_claims=max_claims,
        max_scan_chars=max_scan_chars,
    )
    if not claims:
        return ClaimVerificationBatch(
            verifications=[],
            total_claims_detected=total_detected,
            verified_claims_count=0,
            unverified_claims_count=total_detected,
            verification_incomplete=incomplete,
            incomplete_reason=incomplete_reason,
        )

    canon_crop = _canonical_crop(crop, english_text) if crop else None
    dim_conflicts = find_dimension_conflicts(accepted, target_crop=canon_crop)
    verifications: list[ClaimVerification] = []

    for claim in claims:
        raw_cited = sorted({int(n) for n in _CITATION_RE.findall(claim)})
        invalid_cited = [n for n in raw_cited if n < 1 or n > len(accepted)]
        cited = [n for n in raw_cited if 1 <= n <= len(accepted)]
        quantities = _extract_unit_values(claim)
        qty_labels = [_normalize_qty_key(n, u) for n, u in quantities]

        # Never silently ignore or remap out-of-range citation indices!
        if invalid_cited:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=(
                        f"Invalid citation index(es) {invalid_cited} do not exist in the "
                        f"{len(accepted)} accepted source(s)."
                    ),
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
            continue

        # If no accepted sources exist at all, nothing can be Supported!
        if not accepted:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=[],
                    reason="No relevant accepted agricultural sources were retrieved to support this claim.",
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
            continue

        # Check cited sources (or indicate missing citation)
        if not cited:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=[],
                    reason="No source citation attached to this claim.",
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
            continue

        cited_items = [accepted[i - 1] for i in cited]

        # Build strictly crop-scoped passage pools WITH owning source metadata.
        target_entries: list[tuple[AgriSourceAssessment, str]] = []
        ambiguous_entries: list[tuple[AgriSourceAssessment, str]] = []
        other_entries: list[tuple[AgriSourceAssessment, str]] = []
        neutral_entries: list[tuple[AgriSourceAssessment, str]] = []

        for item in cited_items:
            # Strictly evaluate snippet passages only — titles never establish crop ownership.
            snippet_text = item.source.snippet or ""
            if canon_crop:
                scoped = extract_crop_scoped_passages(snippet_text, canon_crop)
                for p in scoped:
                    if p.ownership == "target":
                        target_entries.append((item, p.text))
                    elif p.ownership == "ambiguous":
                        ambiguous_entries.append((item, p.text))
                    elif p.ownership == "other":
                        other_entries.append((item, p.text))
                    else:
                        neutral_entries.append((item, p.text))
            else:
                for p in extract_crop_scoped_passages(snippet_text, None):
                    neutral_entries.append((item, p.text))

        primary_entries = target_entries if canon_crop else neutral_entries
        ambiguous_corpus = " ".join(p for _, p in ambiguous_entries).lower()
        other_corpus = " ".join(p for _, p in other_entries).lower()

        c_tokens = {
            t for t in re.findall(r"[a-z0-9]+", claim.lower()) if len(t) >= 4 and t not in _STOPWORDS
        }

        # Select the SINGLE best verbatim passage — keywords scattered across unrelated passages
        # must NEVER combine to mark a claim as Supported!
        best_item, best_passage, overlap = _select_best_supporting_passage(
            c_tokens, quantities, primary_entries
        )
        best_passage_low = (best_passage or "").lower()
        best_passage_qtys = _extract_unit_values(best_passage or "")
        ambiguous_qtys = _extract_unit_values(ambiguous_corpus) if ambiguous_corpus else []
        other_qtys = _extract_unit_values(other_corpus) if other_corpus else []

        # Check dimensionally normalized, subject-scoped conflicts across accepted target-crop passages
        claim_subj = _detect_subject(claim)
        matched_conflicts: list[str] = []
        for num, unit in quantities:
            base_info = _qty_to_base(num, unit)
            if base_info is None:
                continue
            dim, _ = base_info
            for key in ((claim_subj, dim), ("unattributed", dim)):
                if key in dim_conflicts:
                    entries_str = ", ".join(f"[{idx}]={raw}" for idx, raw, _ in dim_conflicts[key][:4])
                    matched_conflicts.append(f"{key[0]} ({dim}): {entries_str}")
        if matched_conflicts:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Conflicting",
                    cited_indices=cited,
                    reason=(
                        "Accepted sources report differing values "
                        f"({'; '.join(dict.fromkeys(matched_conflicts))}). Verify locally before acting."
                    ),
                    quantities_checked=qty_labels,
                    supporting_source_title=best_item.source.title if best_item else None,
                    supporting_source_url=best_item.source.url if best_item else None,
                    supporting_passage=best_passage,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=best_item.region_label if best_item else None,
                    region_group=best_item.region_group if best_item else None,
                )
            )
            continue

        # STRICT (number, unit) verification against the SINGLE best supporting passage!
        missing_qtys: list[str] = []
        cross_crop_qtys: list[str] = []
        ambiguous_qtys_hit: list[str] = []
        for qty in quantities:
            label = _normalize_qty_key(qty[0], qty[1])
            if quantity_matches_with_unit(qty, best_passage_qtys):
                continue
            if canon_crop and quantity_matches_with_unit(qty, other_qtys):
                cross_crop_qtys.append(label)
            elif canon_crop and quantity_matches_with_unit(qty, ambiguous_qtys):
                ambiguous_qtys_hit.append(label)
            missing_qtys.append(label)

        # Check crop/growth stage match on the single supporting passage / source
        crop_ok = True
        if canon_crop:
            crop_ok = bool(best_item and best_passage) and any(a.crop_matched for a in cited_items)
        stage_ok = True
        if growth_stage and growth_stage.strip():
            stage_norm = _canonical_stage(growth_stage, growth_stage) or growth_stage.strip().lower()
            stage_terms = _STAGE_SYNONYMS.get(stage_norm, (stage_norm,))
            stage_ok = any(
                (bool(re.search(rf"\b{re.escape(st)}\b", best_passage_low)) if st.isascii() else (st in best_passage_low))
                for st in stage_terms
            )

        only_ambiguous = bool(canon_crop and not target_entries and ambiguous_entries)

        # Deterministic contradiction / polarity check AND preliminary-research overstatement check
        # BEFORE Supported or Partially Supported!
        contradiction_reason = (
            detect_claim_contradiction(claim, best_passage)
            if (best_item and best_passage and overlap >= 0.15)
            else None
        )
        uncertainty_mismatch_reason = (
            detect_research_uncertainty_mismatch(claim, best_passage)
            if (best_item and best_passage and overlap >= 0.15)
            else None
        )

        if cross_crop_qtys:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=(
                        f"Quantity ({', '.join(cross_crop_qtys)}) belongs to another crop section in cited "
                        f"source(s) {cited}, not '{canon_crop}'."
                    ),
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
        elif ambiguous_qtys_hit:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=(
                        f"Quantity ({', '.join(ambiguous_qtys_hit)}) appears only in an ambiguous multi-crop "
                        f"passage without clear '{canon_crop}' ownership."
                    ),
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
        elif uncertainty_mismatch_reason and best_item and best_passage:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=uncertainty_mismatch_reason,
                    quantities_checked=qty_labels,
                    supporting_source_title=best_item.source.title,
                    supporting_source_url=best_item.source.url,
                    supporting_passage=best_passage,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=best_item.region_label,
                    region_group=best_item.region_group,
                )
            )
        elif contradiction_reason and best_item and best_passage:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Conflicting",
                    cited_indices=cited,
                    reason=contradiction_reason,
                    quantities_checked=qty_labels,
                    supporting_source_title=best_item.source.title,
                    supporting_source_url=best_item.source.url,
                    supporting_passage=best_passage,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=best_item.region_label,
                    region_group=best_item.region_group,
                )
            )
        elif missing_qtys:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=(
                        f"Exact quantity and unit ({', '.join(missing_qtys)}) not supported in the exact "
                        f"supporting target-crop passage of cited source(s) {cited}."
                    ),
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )
        elif only_ambiguous:
            amb_item, amb_text = ambiguous_entries[0]
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Partially Supported",
                    cited_indices=cited,
                    reason=(
                        f"Cited source(s) mention multiple crops with ambiguous ownership for '{canon_crop}'; "
                        "cannot mark claim as Supported."
                    ),
                    quantities_checked=qty_labels,
                    supporting_source_title=amb_item.source.title,
                    supporting_source_url=amb_item.source.url,
                    supporting_passage=amb_text,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=amb_item.region_label,
                    region_group=amb_item.region_group,
                )
            )
        elif overlap >= 0.30 and crop_ok and stage_ok and best_item and best_passage:
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Supported",
                    cited_indices=cited,
                    reason=(
                        "Exact supporting target-crop passage matches the topic, crop, and growth stage"
                        + (" and includes the exact normalized quantities and units." if quantities else ".")
                    ),
                    quantities_checked=qty_labels,
                    supporting_source_title=best_item.source.title,
                    supporting_source_url=best_item.source.url,
                    supporting_passage=best_passage,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=best_item.region_label,
                    region_group=best_item.region_group,
                )
            )
        elif overlap >= 0.15 and crop_ok and best_item and best_passage:
            detail_note = (
                "growth stage not explicitly confirmed in the supporting passage"
                if not stage_ok
                else "only partial topical overlap in the supporting passage"
            )
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Partially Supported",
                    cited_indices=cited,
                    reason=f"Topic aligns with cited source(s), but {detail_note}.",
                    quantities_checked=qty_labels,
                    supporting_source_title=best_item.source.title,
                    supporting_source_url=best_item.source.url,
                    supporting_passage=best_passage,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                    region_label=best_item.region_label,
                    region_group=best_item.region_group,
                )
            )
        else:
            if not crop_ok:
                diag_reason = (
                    f"No target-crop ('{canon_crop}') passage found in cited source(s) {cited} "
                    "to support this claim."
                )
            elif not best_item or not best_passage:
                diag_reason = f"No usable supporting passage found in cited source(s) {cited}."
            else:
                diag_reason = (
                    f"Best target-crop passage overlap ({int(overlap * 100)}%) is below the "
                    "required threshold (30% Supported / 15% Partially Supported)."
                )
            verifications.append(
                ClaimVerification(
                    claim=claim,
                    status="Unsupported",
                    cited_indices=cited,
                    reason=diag_reason,
                    quantities_checked=qty_labels,
                    crop=canon_crop,
                    growth_stage=growth_stage,
                )
            )

    reason_counts: dict[str, int] = {}
    for v in verifications:
        if v.status == "Supported":
            continue
        r_low = v.reason.lower()
        if "invalid citation" in r_low:
            key = "invalid_citation"
        elif "no source citation" in r_low:
            key = "missing_citation"
        elif "no relevant accepted" in r_low:
            key = "no_accepted_sources"
        elif "another crop section" in r_low:
            key = "cross_crop_quantity"
        elif "ambiguous multi-crop" in r_low:
            key = "ambiguous_multi_crop"
        elif "preliminary/under investigation" in r_low or "confirmed vector" in r_low:
            key = "overstated_research_uncertainty"
        elif "polarity" in r_low or "negation mismatch" in r_low:
            key = "conflicting_polarity"
        elif "differing values" in r_low:
            key = "conflicting_source"
        elif "exact quantity and unit" in r_low:
            key = "numeric_unit_mismatch"
        elif "growth stage not explicitly confirmed" in r_low:
            key = "missing_growth_stage"
        elif "no target-crop" in r_low:
            key = "missing_target_crop_passage"
        elif "below the required threshold" in r_low or "partial topical overlap" in r_low:
            key = "low_passage_overlap"
        else:
            key = "other_unverified"
        reason_counts[key] = reason_counts.get(key, 0) + 1

    verified_count = sum(1 for v in verifications if v.status == "Supported")
    unverified_count = max(0, total_detected - verified_count)
    dropped_or_oversized = max(0, total_detected - len(verifications))
    if dropped_or_oversized:
        reason_counts["processing_cap_or_oversized"] = dropped_or_oversized

    return ClaimVerificationBatch(
        verifications=verifications,
        total_claims_detected=total_detected,
        verified_claims_count=verified_count,
        unverified_claims_count=unverified_count,
        verification_incomplete=incomplete,
        incomplete_reason=incomplete_reason,
        unverified_reason_counts=reason_counts,
    )


def verify_agriculture_claims(
    english_text: str,
    accepted: list[AgriSourceAssessment],
    *,
    crop: str | None = None,
    growth_stage: str | None = None,
) -> list[ClaimVerification]:
    """Verify each factual/numeric claim against an exact verbatim crop-scoped supporting passage."""
    return verify_agriculture_claims_with_meta(
        english_text,
        accepted,
        crop=crop,
        growth_stage=growth_stage,
    ).verifications


def check_bilingual_and_citation_consistency(
    english_text: str,
    telugu_text: str,
    *,
    accepted_count: int | None = None,
    additional_text: str = "",
) -> BilingualConsistencyResult:
    """Validate citation indices, (number, unit) consistency, and chemical hints independently.

    - Never silently remaps invalid citation indices.
    - Never marks Telugu claims Supported based on English verification.
    - Validates citation indices in additional_text without including it in English-Telugu parity.
    - Allows dimensionally valid conversions (e.g. 2 cm == 20 mm, 50 kg/acre == 123.55 kg/ha).
    - Rejects invalid conversions (e.g. 2 days != 2 kg/ha, 2% != 2 ml/l).
    """
    warnings: list[str] = []
    invalid_citations: list[str] = []

    en_cites = sorted({int(n) for n in _CITATION_RE.findall(english_text or "")})
    te_cites = sorted({int(n) for n in _CITATION_RE.findall(telugu_text or "")})
    add_cites = sorted({int(n) for n in _CITATION_RE.findall(additional_text or "")})

    # 1. Validate citation indices independently against accepted source count.
    if accepted_count is not None:
        bad_en = [n for n in en_cites if n < 1 or n > accepted_count]
        bad_te = [n for n in te_cites if n < 1 or n > accepted_count]
        bad_add = [n for n in add_cites if n < 1 or n > accepted_count]
        if bad_en:
            msg = (
                f"English section references invalid citation index(es) {bad_en} "
                f"(accepted sources available: {accepted_count})."
            )
            invalid_citations.append(msg)
            warnings.append(msg)
        if bad_te:
            msg = (
                f"Telugu section references invalid citation index(es) {bad_te} "
                f"(accepted sources available: {accepted_count})."
            )
            invalid_citations.append(msg)
            warnings.append(msg)
        if bad_add:
            msg = (
                f"Additional section references invalid citation index(es) {bad_add} "
                f"(accepted sources available: {accepted_count})."
            )
            invalid_citations.append(msg)
            warnings.append(msg)

    if not english_text or not telugu_text:
        te_only_notice = (
            "Telugu-only response: citation indices and dosage/trap safety checks were applied, "
            "but sentence-level factual claim verification currently runs on English prose only."
            if telugu_text and not english_text
            else None
        )
        return BilingualConsistencyResult(
            warnings=warnings,
            invalid_citations=invalid_citations,
            unverified_notice=te_only_notice,
            consistent=(not warnings and not invalid_citations),
        )

    # 2. Check citation-set mismatch between English and Telugu.
    if en_cites != te_cites:
        warnings.append(
            f"Citation mismatch between English ({[f'[{i}]' for i in en_cites] or 'none'}) "
            f"and Telugu ({[f'[{i}]' for i in te_cites] or 'none'}). "
            "Do not assume Telugu claims share English verification status."
        )

    # 3. Quantity + unit comparison with dimensionally valid conversion support ONLY.
    en_qtys = _extract_bilingual_quantities(english_text)
    te_qtys = _extract_bilingual_quantities(telugu_text)

    unmatched_en = [
        _normalize_qty_key(n, u) for n, u in en_qtys if not quantity_matches_with_unit((n, u), te_qtys)
    ]
    unmatched_te = [
        _normalize_qty_key(n, u) for n, u in te_qtys if not quantity_matches_with_unit((n, u), en_qtys)
    ]

    if unmatched_en:
        warnings.append(
            f"English quantity/unit(s) missing or mismatched in Telugu ({', '.join(dict.fromkeys(unmatched_en[:5]))})."
        )
    if unmatched_te:
        warnings.append(
            f"Telugu quantity/unit(s) missing or mismatched in English ({', '.join(dict.fromkeys(unmatched_te[:5]))})."
        )

    # 4. Catch bare numeric mismatches when values have no unit attached (excluding citation markers).
    en_qty_nums = {n for n, _ in en_qtys}
    te_qty_nums = {n for n, _ in te_qtys}
    en_bare = _extract_bare_numbers_excluding_citations(english_text) - en_qty_nums
    te_bare = _extract_bare_numbers_excluding_citations(telugu_text) - te_qty_nums
    # Also ignore bare numbers that already matched via a valid cross-unit conversion
    matched_en_bare = {n for n in en_bare if n in te_bare}
    extra_bare_te = sorted(te_bare - matched_en_bare - en_qty_nums)
    missing_bare_te = sorted(en_bare - matched_en_bare - te_qty_nums)
    if extra_bare_te:
        warnings.append(
            f"Telugu section includes numeric figure(s) not present in English ({', '.join(extra_bare_te[:5])}). Verify carefully."
        )
    if missing_bare_te:
        warnings.append(
            f"English figure(s) missing from Telugu section ({', '.join(missing_bare_te[:5])}). Ensure quantities match in both languages."
        )

    # 5. Flag chemical/dosage terms appearing in Telugu without corresponding English mention.
    if _TELUGU_CHEM_DOSAGE_HINT_RE.search(telugu_text) and not _EN_CHEM_HINT_RE.search(english_text):
        warnings.append(
            "Telugu section mentions chemical/fertilizer/dosage term(s) absent from the English section. Verify before acting."
        )

    # 6. Check cross-language polarity contradiction between English and Telugu outputs.
    bilingual_contra = detect_claim_contradiction(english_text, telugu_text)
    if bilingual_contra:
        warnings.append(f"Bilingual polarity contradiction detected: {bilingual_contra}")

    unverified_notice = (
        "Telugu output is checked for citation validity, quantity/unit consistency, and dosage safety, "
        "but Telugu claims do NOT inherit 'Supported' status from English verification."
    )
    return BilingualConsistencyResult(
        warnings=list(dict.fromkeys(warnings)),
        invalid_citations=invalid_citations,
        unverified_notice=unverified_notice,
        consistent=(not warnings and not invalid_citations),
    )


def check_bilingual_consistency(
    english_text: str,
    telugu_text: str,
    *,
    accepted_count: int | None = None,
) -> list[str]:
    """Backwards-compatible wrapper returning bilingual & citation consistency warning strings."""
    return check_bilingual_and_citation_consistency(
        english_text,
        telugu_text,
        accepted_count=accepted_count,
    ).warnings


def parse_weather_timestamp(
    observation_timestamp: str | None,
    *,
    source_timezone: str | None = None,
    utc_offset_seconds: int | None = None,
) -> tuple[datetime | None, str | None, str | None]:
    """Parse a weather observation timestamp into a timezone-aware UTC datetime.

    - Never assumes a timezone-naive string is UTC.
    - Returns (aware_utc_dt, resolved_tz_name, error_reason).
    """
    if not observation_timestamp or not str(observation_timestamp).strip():
        return None, None, "Weather observation timestamp is missing."

    text = str(observation_timestamp).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None, None, "Weather observation timestamp format could not be parsed."

    if dt.tzinfo is not None:
        tz_name = source_timezone or str(dt.tzinfo)
        return dt.astimezone(timezone.utc), tz_name, None

    # Naive timestamp: ONLY interpret when explicit timezone or offset is provided by the source!
    if source_timezone and source_timezone.strip():
        try:
            tz = ZoneInfo(source_timezone.strip())
            return dt.replace(tzinfo=tz).astimezone(timezone.utc), source_timezone.strip(), None
        except ZoneInfoNotFoundError:
            pass
    if utc_offset_seconds is not None:
        tz = timezone(timedelta(seconds=int(utc_offset_seconds)))
        return dt.replace(tzinfo=tz).astimezone(timezone.utc), f"UTC{utc_offset_seconds:+d}s", None

    return (
        None,
        None,
        "Weather timestamp lacks timezone information; freshness cannot be determined reliably.",
    )


def evaluate_weather_freshness(
    observation_timestamp: str | None,
    *,
    max_age_minutes: int = 180,
    source_timezone: str | None = None,
    utc_offset_seconds: int | None = None,
    now: datetime | None = None,
) -> WeatherFreshnessResult:
    """Evaluate weather observation freshness with strict timezone normalization."""
    obs_utc, tz_name, err = parse_weather_timestamp(
        observation_timestamp,
        source_timezone=source_timezone,
        utc_offset_seconds=utc_offset_seconds,
    )
    if obs_utc is None:
        return WeatherFreshnessResult(
            status="uncertain",
            is_stale=False,
            observation_utc=None,
            observation_ist=None,
            timezone_name=None,
            age_minutes=None,
            reason=err,
        )

    if now is None:
        now_utc = datetime.now(timezone.utc)
    else:
        if now.tzinfo is None:
            return WeatherFreshnessResult(
                status="uncertain",
                is_stale=False,
                observation_utc=obs_utc.isoformat(),
                observation_ist=obs_utc.astimezone(IST_TZ).isoformat(),
                timezone_name=tz_name,
                age_minutes=None,
                reason="Reference current time lacks timezone information.",
            )
        now_utc = now.astimezone(timezone.utc)

    age_minutes = round((now_utc - obs_utc).total_seconds() / 60.0, 2)
    obs_ist = obs_utc.astimezone(IST_TZ).isoformat()

    if age_minutes < -5.0:
        return WeatherFreshnessResult(
            status="uncertain",
            is_stale=False,
            observation_utc=obs_utc.isoformat(),
            observation_ist=obs_ist,
            timezone_name=tz_name,
            age_minutes=age_minutes,
            reason="Observation timestamp is unexpectedly in the future; timezone or clock may be skewed.",
        )

    stale = age_minutes > max_age_minutes
    return WeatherFreshnessResult(
        status="stale" if stale else "fresh",
        is_stale=stale,
        observation_utc=obs_utc.isoformat(),
        observation_ist=obs_ist,
        timezone_name=tz_name,
        age_minutes=max(0.0, age_minutes),
        reason=(
            f"Observation is {int(age_minutes)} minutes old (threshold: {max_age_minutes} min)."
            if stale
            else None
        ),
    )


def check_weather_staleness(
    observation_timestamp: str | None,
    *,
    max_age_minutes: int = 180,
    source_timezone: str | None = None,
    utc_offset_seconds: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Return True ONLY when observation timestamp is timezone-verified and older than max_age_minutes."""
    return evaluate_weather_freshness(
        observation_timestamp,
        max_age_minutes=max_age_minutes,
        source_timezone=source_timezone,
        utc_offset_seconds=utc_offset_seconds,
        now=now,
    ).is_stale
