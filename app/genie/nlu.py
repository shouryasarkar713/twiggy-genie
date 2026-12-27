"""Deterministic reading of a user message (English and common Hinglish).

Used for two things: the restrictions stated in chat are enforced in code whichever planner is
active, and the offline rule-based planner uses the rest to decide what to do."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .. import db, rules

# Speech recognition set to Hindi writes Devanagari. The words that matter for food and safety are
# romanised to the Hinglish the rest of this file already reads. Longer phrases come first.
DEVANAGARI = {
    "हर": "har", "रखिए": "rakho", "रखिये": "rakho", "रखें": "rakho", "रहे": "rahe", "हो": "ho", "जाएँगे": "jayenge", "जाएंगे": "jayenge",
    "पार": "paar", "नही": "nahi",
    "पेट": "pet", "खराब": "kharab", "दर्द": "dard", "उल्टी": "ulti", "दाने": "daane", "तबीयत": "tabiyat", "सूट": "suit",
    "करता": "karta", "करती": "karti", "जाता": "jata", "जाती": "jati",
    "सांभर": "sambar", "सांबर": "sambar", "गुलाब": "gulab", "जामुन": "jamun", "रसमलाई": "rasmalai", "मसाला": "masala",
    "बटर": "butter", "राइस": "rice", "जीरा": "jeera", "फिश": "fish", "फ्राई": "fry", "भेल": "bhel",
    "ग्यारह": "gyarah", "बारह": "barah", "तेरह": "terah", "चौदह": "chaudah", "पंद्रह": "pandrah", "सोलह": "solah", "बीस": "bees",
    "दर्जन": "darjan", "डेढ़": "dedh", "ढाई": "dhai", "बचे": "bache", "बचा": "bacha", "पास": "paas", "मेरे": "mere", "हैं": "hain",
    "खर्च": "kharch", "खाने": "khane", "मन": "mann", "भूख": "bhookh", "अच्छा": "accha", "लगी": "lagi", "जाए": "jaye", "खिला": "khila",
    "बजे": "baje", "मिनट": "minute", "घंटे": "ghante",
    "चार": "chaar", "सात": "saat", "आठ": "aath", "नौ": "nau", "दस": "das", "पांच": "paanch", "पाँच": "paanch",
    "अलर्जिक": "allergic", "ऐलर्जिक": "allergic", "अलर्जी": "allergy", "ऐलर्जी": "allergy", "एलर्जीक": "allergic", "परहेज": "parhez", "कोई": "koi", "की": "ki", "का": "ka", "रखो": "rakho", "हटा": "hata", "हटाओ": "hatao", "हटाना": "hatana", "निकाल": "nikaal", "निकालो": "nikaalo",
    "दिक्कत": "dikkat", "तकलीफ": "problem", "मेवों": "nuts", "मेवे": "nuts", "मेवा": "nuts", "पीनट्स": "peanuts", "काजुओं": "kaju",
    "बादामों": "badam", "अखरोटों": "walnut", "पिस्ते": "pista", "पिस्तों": "pista", "मूंगफलियों": "moongphali", "अंडो": "ande",
    "डेअरी": "dairy", "मछलियों": "fish", "झींगा मछली": "prawn", "या": "ya", "न करें": "na karein", "न करो": "na karo", "न": "na",
    "जोड़ो": "daalo", "जोड़ें": "daalo", "डालें": "daalo",
    "शाकाहारी": "shakahari", "मांसाहारी": "non veg", "एलर्जिक": "allergic", "एलर्जी": "allergy", "मूंगफलियां": "moongphali", "मूंगफली": "moongphali", "नट्स": "nuts", "नट": "nuts", "अंडों": "ande", "अंडें": "ande", "झींगे": "prawn", "झींगों": "prawn", "दही": "dahi", "मैदा": "maida", "पीनट": "peanut", "डेरी": "dairy", "लैक्टोज": "lactose", "कुछ": "kuch", "कार्ट": "cart", "कीमत": "keemat", "अब": "ab", "दाल": "dal", "प्लेट": "plate", "प्लेटें": "plate", "वड़ा": "vada", "पानी": "pani", "पुरी": "puri", "पूरी": "puri", "बजट": "budget", "हजार": "hazaar", "छह": "6", "पांच": "paanch", "सौ": "sau",
    "अरे": "arre", "वो": "woh", "वह": "woh", "मेरा": "mera", "इस": "is", "दीजिये": "do", "रहने": "rehne", "सिर्फ": "sirf", "खाली": "khali", "बदल": "badal", "इसे": "ise", "इसको": "isko",
    "इसकी": "iski", "जगह": "jagah", "ज्यादा": "zyada", "ऊपर": "upar", "मात्रा": "matra", "दूसरा": "dusra", "वाला": "wala", "दे": "de",
    "बस": "bas", "ही": "hi", "कर": "kar", "रखना": "rakhna", "अस्पताल": "hospital", "गंभीर": "serious", "जाना": "jana", "पड़ता": "padta", "डालो": "daalo", "डालना": "daalna", "रद्द": "cancel", "कैंसल": "cancel", "चिक्की": "chikki",
    "काजू": "kaju", "बादाम": "badam", "अखरोट": "walnut", "पिस्ता": "pista", "दूध": "doodh", "डेयरी": "dairy", "गेहूं": "wheat",
    "गेहूँ": "wheat", "ग्लूटेन": "gluten", "सोया": "soya", "अंडे": "ande", "अंडा": "anda", "झींगा": "prawn", "मछली": "fish",
    "पनीर": "paneer", "चिकन": "chicken", "मटन": "mutton", "बिरयानी": "biryani", "डोसा": "dosa", "इडली": "idli", "थाली": "thali",
    "रोल": "roll", "छोले": "chole", "भटूरे": "bhature", "पाव": "pav", "भाजी": "bhaji", "जैन": "jain", "वेज": "veg",
    "मांस": "meat", "तीखा": "teekha", "मिर्च": "mirch", "मीठा": "meetha", "खाना": "khana", "नाश्ता": "breakfast", "रुपये": "rupees",
    "रुपए": "rupees", "के अंदर": "ke andar", "से कम": "se kam", "तक": "tak", "बिल": "bill", "ऑर्डर": "order", "आर्डर": "order", "कन्फर्म": "confirm",
    "प्लेस": "place", "प्याज": "pyaz", "लहसुन": "lehsun", "तीखे": "teekha", "डिलीवरी": "delivery", "पेमेंट": "payment", "ऐड": "add", "नहीं": "nahi", "मत": "mat", "बिना": "bina", "हाँ": "haan", "हां": "haan", "अभी": "abhi",
    "मंगाइए": "mangwana", "मंगाइये": "mangwana", "मंगाना": "mangwana",
    "कर दो": "kar do", "करना": "karna", "करो": "karo", "दिखाओ": "dikhao", "दीजिए": "do", "चाहिए": "chahiye", "खाता": "khata",
    "खाती": "khati", "खा सकता": "kha sakta", "खा सकती": "kha sakti", "पसंद": "pasand", "मुझे": "mujhe", "से": "se", "कम": "kam",
    "एक": "ek", "दो": "do", "तीन": "teen", "और": "aur", "लेकिन": "lekin", "है": "hai",
    "मेदू": "medu", "मेदु": "medu", "कड़ाही": "kadai", "कढ़ाई": "kadai", "कड़ाई": "kadai", "मखनी": "makhani",
    "खिचड़ी": "khichdi", "मिलेट": "millet", "उपमा": "upma", "रवा": "rava", "नूडल्स": "noodles", "मंचूरियन": "manchurian",
    "मन्चूरियन": "manchurian", "चिल्ली": "chilli", "हक्का": "hakka", "शेज़वान": "schezwan", "सेज़वान": "schezwan",
    "फ्राइड": "fried", "पराठा": "paratha", "पराठे": "paratha", "आलू": "aloo", "नान": "naan", "कोरमा": "korma",
    "दाबेली": "dabeli", "चाट": "chaat", "स्प्राउट्स": "sprouts", "सलाद": "salad", "टिक्का": "tikka", "रोगन": "rogan",
    "जोश": "josh", "करी": "curry", "प्रॉन": "prawn", "हैदराबादी": "hyderabadi", "मैसूर": "mysore",
    "भी": "bhi", "हटाकर": "hata kar", "निकालकर": "nikaal kar", "डाल": "daalo", "डालिए": "daalo", "डालिये": "daalo", "दोनों": "dono",
}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _plain_devanagari(text: str) -> str:
    """One spelling per word: chandrabindu as anusvara, no nukta dots."""
    decomposed = unicodedata.normalize("NFD", text).replace("\u093c", "").replace("\u0901", "\u0902")
    return unicodedata.normalize("NFC", decomposed)


def romanise(text: str) -> str:
    # the danda sits inside the Devanagari block, so it would hide the word before it
    text = _plain_devanagari(text).translate(_DEVANAGARI_DIGITS).replace("\u0964", " . ")
    for word, roman in DEVANAGARI.items():  # whole words only: a vowel sign after the match belongs to a longer word
        text = re.sub(rf"(?<![\u0900-\u097F]){_plain_devanagari(word)}(?![\u0900-\u097F])", f" {roman} ", text)
    return text


NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "ek": 1, "teen": 3, "barah": 12, "char": 4, "paanch": 5,
                "chaar": 4, "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11,
                "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18, "unnis": 19, "bees": 20,
                "dozen": 12, "darjan": 12, "single": 1,
                "thirteen": 13, "fourteen": 14, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "thirty": 30}
CUISINES = {"chinese": "Chinese", "south indian": "South Indian", "north indian": "North Indian", "street food": "Street Food",
            "healthy": "Healthy", "seafood": "Seafood", "biryani": "Biryani"}
# Meal words -> dish names from this menu that fit them.
CATEGORIES = {
    "dessert": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "sweet": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "meetha": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "breakfast": ["Idli Sambar", "Masala Dosa", "Mysore Masala Dosa", "Medu Vada", "Rava Upma", "Aloo Paratha"],
    "light": ["Idli Sambar", "Sprouts Chaat", "Millet Khichdi", "Quinoa Salad", "Paneer Tikka Salad", "Rava Upma", "Jeera Rice", "Fruit Custard"],
    "snack": ["Bhel Puri", "Pani Puri", "Vada Pav", "Dabeli", "Medu Vada", "Sprouts Chaat"],
}
MAIN_MEALS = ("lunch", "dinner", "meal", "khana", "food")
_LIMIT_WORDS = (r"(?:under|below|within|less than|not? more than|not a (?:single )?(?:rupee|paisa|penny) (?:over|above|more than)|never (?:more than|over|above)|cheaper than|at most|max(?:imum)?(?: of| is)?|"
                r"limit(?: is| of)?|budget(?: is| of)?|(?:budget|limit|max(?:imum)?) for [a-z ]{0,25}?(?:is|of)|"
                r"(?:want|wish|willing) to spend(?: is| only| at most| no more than)*|spend (?:at most|no more than|only)|(?:don'?t|do not|never) spend (?:more than|over|above)|ceiling(?: for [a-z ]{0,20}?)?(?: is| of)?|upto|up to)")
_UNTRACKED_KNOWN = ("fish", "sesame", "mustard")
_ALLERGY_WORD = r"(?:ground\s?nuts?|tree\s?nuts?|dry\s?fruits?|shell\s?fish|sea\s?food|[a-z]+)"

# Medical/event nouns that follow "allergic" ("allergic reaction", "allergic shock") without naming a food.
ALLERGY_SYMPTOMS = frozenset("""reaction reactions symptom symptoms response attack shock episode flare
    rash rashes hives swelling test tests panel history medication medicine pill shot card list note
    warning risk concern diagnosis clinic doctor""".split())

# Words that turn up next to "allergy" without naming a food ("a nut allergy but ...", "a peanut allergy so ...").
NOT_ALLERGENS = frozenset("""ho a add advice alert also although am an and any anyway anything are as at bad be because been but
    can care careful certain could do does dont dust everything food for free friend from get give got had has have help her his
    however i if in info is issue it its just know known like me mild my need new no not nothing of on one or order our pet please
    pollen problem really season seasonal serious severe should skin so some something spicy strong tell thank thanks that the
    their then these this those though to too very want was we what when which will with without would yet you your se ko ki ka ke hai mujhe mera meri mere bhi aur nahi koi kya wali wala them they him""".split())


@dataclass
class Parsed:
    text: str
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)  # everything to avoid
    allergies: list[str] = field(default_factory=list)  # the part stated as an allergy or health reason
    accepted: list[str] = field(default_factory=list)   # foods the user said they eat
    unclear: list[str] = field(default_factory=list)    # avoided for now; the user is asked
    unresolved_allergy: bool = False                    # an allergy was mentioned but the food was not understood
    max_total: int | None = None
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    adverse: list = field(default_factory=list)  # foods the user says upset them: left out for this chat
    preference: str | None = None  # "i prefer jain food": remembered in the chat, not enforced
    negated_limit: bool = False  # "not over 900": it can only lower a limit already held
    ceiling: bool = False  # the limit was said of every order: it outlives the order it is first used on
    lift_limit: bool = False  # "no limit now"
    changes_limit: bool = False  # said as a change, so it may raise a standing ceiling
    this_order_only: bool = False  # "for this order my limit is 900"
    quantity: int | None = None
    quantities: dict = field(default_factory=dict)  # dish words -> count, for numbers standing next to a dish
    money_left: bool = False  # the limit was said as what remains to spend
    unsure_quantity: bool = False
    unrecorded_reaction: str | None = None  # "dal makes me ill": said to harm, but not something the menu records
    cuisine: str | None = None
    category: str | None = None
    meal: bool = False
    dishes: list[str] = field(default_factory=list)  # base dish names this request refers to
    dish_phrase: str = ""


def normalise(text: str) -> str:
    text = romanise(text)
    text = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", text)  # 1,500 -> 1500
    text = text.lower().replace("’", "'").replace("₹", " rs ").replace(",", " , ").replace("।", " . ")
    return re.sub(r"\s+", " ", text).strip()


def base_name(name: str) -> str:
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


_vocabulary: tuple[str, list[str]] | None = None


def dish_vocabulary() -> list[str]:
    global _vocabulary
    key = str(db.settings.db_path)
    if not _vocabulary or _vocabulary[0] != key:
        with db.read() as conn:
            names = sorted({base_name(r[0]) for r in conn.execute("SELECT DISTINCT name FROM dishes")})
        _vocabulary = (key, names)
    return _vocabulary[1]


_restaurants: tuple[str, list[str]] | None = None


def restaurant_names() -> list[str]:
    global _restaurants
    key = str(db.settings.db_path)
    if not _restaurants or _restaurants[0] != key:
        with db.read() as conn:
            _restaurants = (key, sorted((r[0].lower() for r in conn.execute("SELECT name FROM restaurants")), key=len, reverse=True))
    return _restaurants[1]


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") and w not in ("plus",) else w for w in words]


def match_dishes(text: str) -> tuple[list[str], str]:
    """Menu dishes named in the text. A full name wins; otherwise the longest run of words that
    some dish names contain ("paneer biryani", "chicken biryani", "prawn curry", "dosa")."""
    words = _tokens(text)
    names = {n: _tokens(n) for n in dish_vocabulary()}
    full = [n for n, t in names.items() if any(words[i:i + len(t)] == t for i in range(len(words)))]
    if full:
        longest = max(len(names[n]) for n in full)
        keep = [n for n in full if len(names[n]) == longest]
        return keep, " ".join(names[keep[0]])
    head_words = {w for t in names.values() for w in t} - {"veg", "coastal", "bowl", "peanut", "egg"}
    best: tuple[int, int, list[str], str] | None = None
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            run = words[i:i + size]
            if size == 1 and run[0] not in head_words:
                continue
            found = [n for n, t in names.items() if set(run) <= set(t)]
            if found and (best is None or size > best[0]):
                best = (size, i, found, " ".join(run))
        if best:
            break
    return (best[2], best[3]) if best else ([], "")


# Words that say a food harms someone, however the sentence is built ("soya gives me hives").
_HEALTH_CUE = re.compile(r"allerg|intoler|\bhives\b|\brash|\breact|anaphyla|\bsick\b(?! (?:and tired )?of)|\bill\b|swell|c(?:oe|e)liac|"
                         r"\bkill(?!er)|\bdeadly|\bdangerous|\bepipen|medical emergency|"
                         r"(?:send|put|land|rush|take)s? (?:me |us )?(?:to|in|into) (?:the )?hospital|hospital (?:jana|pahunch|bhej)|"
                         r"(?:can'?t|cannot|can not|mustn'?t|must not) (?:have|eat|take|digest)(?! (?:(?:it|that|this) )?(?:delivered|late|after|before|tonight|today))")


def _known(word: str) -> tuple[str, ...]:
    names = rules.normalize_allergen(word)
    return names if all(n in rules.TRACKED or n in ("fish", "sesame", "mustard") for n in names) else ()


# Allergen category words. Ingredient words (paneer, prawn, butter) are left out on purpose.
_CATEGORY_WORDS = (r"(?:peanuts?|ground ?nuts?|moo?ng ?ph?ali|moo?ng ?fali|mungfali|dahi|maida|tree ?nuts?|dry ?fruits?|nuts?|cashews?|kaju|almonds?|badam|"
                   r"walnuts?|pistachios?|pista|hazelnuts?|pecans?|dairy|lactose|milk|doodh|gluten|wheat|soy|soya|soybeans?|"
                   r"eggs?|anda|ande|shell ?fish|sea ?food)")

# Words between clauses: what is said on one side does not colour the other.
# a new request starts a new clause even without punctuation: "dal makes me ill i want peanut chikki"
_CLAUSES = re.compile(r"[.;!?]| , | but | though | although | except | however | whereas | lekin | magar |"
                      r" (?:(?:and|so|aur|toh) )?(?=(?:i (?:want|will|would)|i'?(?:ll|d) |get me|give me|send me|order me) )")
_NEGATED_BEFORE = re.compile(r"\b(?:no|not|never|nothing|anything|none|neither|without|avoid|skip|bina|don'?t|doesn'?t|can'?t|cannot|won'?t)\b")
_NEGATED_AFTER = re.compile(r"^\s*(?:(?:bilkul|to|toh|bhi)\s+)*(?:nahi|nahin|mat|nako|free\b|not (?:allowed|okay|ok|good|for me))")
# the user accepts or asks for this food: "i eat eggs", "eggs are fine", "extra eggs", "anda khata hoon"
_ACCEPTS_BEFORE = re.compile(
    r"(?:\b(?:i|we) (?:do |can |also |can also |do also )?(?:eat|have|take|love|like|enjoy|want|prefer)\b|\bi'?m (?:fine|ok|okay|good) with\b|"
    r"\bi'?d (?:like|love)\b|\b(?:get|give|send|order|bring|add|with|extra|some|more|want|like|love|craving|crave|fancy)\b)"
    r"(?: (?:me|us|some|more|extra|the|a|an|any|my|and|,|\w+s? and))*\s*$")
_ACCEPTS_AFTER = re.compile(
    r"^\s*(?:(?:is|are|r|also|bhi|to|toh) )*(?:fine\b|ok\b|okay\b|alright\b|good\b|allowed\b|welcome\b|chalega\b|chalta\b|chalte\b|"
    r"theek\b|thik\b|khata\b|khati\b|khate\b|kha (?:sakta|sakti|lete|leta|leti)\b|pasand\b|chahiye\b|for (?:me|breakfast|lunch|dinner))")
# "they make me sick", "i am allergic to them": the food is named in another clause, so nothing is exempt
_COMPLAINT = re.compile(r"\b(?:why|hate|kyun|kyu|kyon|annoy\w*|complain\w*|wrong|stop)\b")
_REFERS_BACK = re.compile(r"\ballerg\w* (?:to )?(?:them|it|those|these|that)\b|\b(?:they|those|these|it) (?:make|makes|give|gives) me\b|"
                          r"\bbut (?:i'?m|i am) allergic\b\s*(?:$|[.;!?])")


_DENIED = re.compile(r"(?:\bnot|n't|\bnever been)\s+$")
_DENIED_TO = re.compile(r"(?:\bnot|n't|\bnever been) (?:really |actually )?(?:allergic|intolerant) to(?: (?:any )?)?$")


_DENIES_ALLERGY = re.compile(r"(?:\bnot|n't|\bnever been) (?:really |actually )?(?:allergic|intolerant) to\b")


# what happens to someone, said without the word "allergy"
_HARMS = re.compile(r"\b(?:die|dies|dying(?! for)|ambulance|breathe|breath|breathing|throat|vomit\w*|throw(?:s|ing)? up|puk\w*|puffy|puffs?|swell\w*|swollen|"
                    r"numb|tingl\w*|dizz\w*|migraine\w*|rash\w*|itch\w*|hives|faint\w*|pass(?:es)? out|diarr\w*|cramps?|wheez\w*|choke\w*|collapse\w*|emergency|epipen|anaphyla\w*|"
                    r"(?:end|land|wind)s? up (?:in|at) (?:the )?(?:hospital|er\b)|in the er\b|to the er\b|hospitali[sz]ed|"
                    r"saans|ulti|mar (?:jaunga|jaungi|jaata|jata)|khujli|sujan|tabiyat (?:kharab|bigad))")
_CONDITIONAL = re.compile(r"\b(?:if|when|whenever|once|agar|jab)\b")


# A food counts as eaten or wanted only when the whole message is made of these plain pieces. There is no free
# text in any of them: whatever else is said may be the harm, so then the food is kept out and the user is asked.
_F = (r"(?:peanuts?|ground ?nuts?|moo?ng ?ph?ali|nuts?|cashews?|almonds?|walnuts?|dairy|milk|doodh|gluten|wheat|soy|soya|eggs?|anda|ande|"
      r"shell ?fish|sea ?food|fish|paneer|sesame)")
_FS = rf"{_F}(?:(?: (?:and|aur|or))? {_F})*"
_END = r"(?: (?:please|pls|too|also|actually|though|now|thanks|don'?t worry|as well|for (?:me|us|breakfast|lunch|dinner)))*"
_PIECES = re.compile(
    r"(?:(?:oh|actually|no|sorry|wait|and|but|btw|yes|ok|okay|so|then|please) )*(?:"
    rf"(?:(?:i|we) (?:(?:do|can|also|actually) )*(?:eat|like|love|enjoy|have|take|want|prefer)(?: (?:some|the|more|extra))?(?: {_FS})?)|"
    rf"(?:(?:i'?m|i am) (?:fine|ok|okay|good) with {_FS})|"
    rf"(?:(?:{_FS} )?(?:is|are|r) (?:totally |actually |also )?(?:fine|ok|okay|alright|good|allowed|welcome)(?: (?:for|with) me)?)|"
    rf"(?:(?:main |mein )?{_FS} (?:khata|khati|khate|kha sakta|kha sakti|kha lete|kha leta|kha leti|pasand|chalega|chalta|theek|thik)(?: (?:hai|hain|hoon|hu|hun))?)|"
    rf"(?:(?:add|get me|get|give me|order me|order|send me|send|show me|show|i'?d like|i'?ll have|i'?ll take|i want|mujhe)"
    rf"(?: (?:a|an|the|some|one|two|extra|more|me|with|{_F}))*(?: (?:chahiye|do|dena|add karo))?)|"
    rf"(?:(?:(?:something|anything) )?(?:with |extra |some |more )?{_FS}(?: (?:extra|on top|in it|in that))?)|"
    r"(?:(?:i )?(?:don'?t|do not) (?:eat|have|take) (?:any )?meat|no (?:any )?meat|meat (?:nahi|mat)(?: khata| khati)?)|"
    r"(?:thanks|thank you|don'?t worry|please)|"
    r"(?:(?:i'?m|i am) (?:vegetarian|veg|jain|eggetarian|non ?veg))|"
    rf"(?:(?:i'?m|i am) allergic to {_FS})|"
    r"(?:(?:dal|daal|rajma|chole|mushrooms?|onions?|garlic) makes? me (?:sick|ill))|"
    rf"(?:(?:i'?m|i am) not (?:really |actually )?(?:allergic|intolerant) to {_FS}(?: at all)?)"
    r")" + _END)


def is_plain_complaint(text: str, subject: str) -> bool:
    """"dal makes me ill, i want peanut chikki" and nothing more: at most a request for a dish on the menu. Anything else
    said about the food may be serious, so the model is then left free to exclude it."""
    dishes = "|".join(sorted((re.escape(n.lower()) for n in dish_vocabulary()), key=len, reverse=True))
    return bool(re.fullmatch(rf"(?:the )?(?:\w+ )?{re.escape(subject)} (?:makes? me|gives? me|made me) "
                             r"(?:feel )?(?:ill|sick|unwell)"
                             r"(?: ?[.,;!] ?(?:so )?(?:(?:i want|i would like|i'd like|i will have|i'll have|get me|give me|order|add) "
                             rf"(?:(?:a|an|one|two|three|\d) )?(?:{dishes})(?: please)?)?)? ?[.!]?", text.strip()))


_AFFECTS = re.compile(r"\b(?:makes?|made|making|gives?|gave|giving|upsets?|hurts?|bothers?|bothered|causes?|caused|leaves?|left) (?:me|my|us|our|him|her)\b|"
                      r"\bmy \w+ (?:goes?|gets?|turns?|feels?) (?:numb|itchy|dizzy|upset|sore|red)\b")


def _wholly_plain(text: str) -> bool:
    words = "|".join(sorted({w for n in dish_vocabulary() for w in n.lower().split()}))
    # in a request, the words of dish names are not free text: "add a chikki"
    named = re.compile(rf"((?:add|get me|order|give me|send me|i want|i'?ll have|i'?ll take)(?: (?:a|an|the|some|one|two))?)(?: (?:{words})s?)+")
    return all(_PIECES.fullmatch(named.sub(r"\1", piece.strip())) for piece in re.split(r"[.!;?।]| , | but | (?:and|aur|so|then) (?=(?:i |add |get |order |give |send |show |want ))", text)
               if piece.strip())




_LEAD_IN_WORDS = re.compile(r"^(?:(?:ok|okay|so|and|now|abhi|ab|hmm|please|pls|acha|achha|haan|wait|can you|could you)[ ,]+)+")
_THE = r"(?:(?:my|the|this|mera|meri) )?"
_ABOUT_ORDER = re.compile(
    rf"(?:(?:show|see|tell)(?: me)? |what(?:'s| is) |dikhao |batao )?{_THE}(?:order )?(?:total|bill|preview|summary|cart|order|price|keemat)"
    r"(?: (?:again|please|pls|now|dikhao|dikhaiye|batao|kya hai|kitna hai|kitna hua|so far|with (?:the )?price))*|"
    r"(?:(?:yes|sure)[ ,]+)?(?:go over(?: (?:my|the) budget)?|show (?:it|me) anyway|go ahead anyway)|"
    r"(?:(?:proceed|go) to )?(?:checkout|check out)(?: (?:please|now))?|(?:the )?same again(?: please)?|"
    r"(?:place|confirm) (?:the |my |this )?order(?: (?:now|please))?|order (?:it|this|that)(?: (?:now|please))?|"
    r"(?:what(?:'s| is) in )(?:my |the )(?:cart|order)|"
    r"(?:how much|kitna) (?:is|will|does|hua|hai) ?(?:it|this|my order|the total|that)?(?: (?:be|cost|come to|now|hai))*|(?:total )?kitna (?:hua|hai)|"
    r"how long (?:until|till|before) (?:it|my order|my food|the food|the order) (?:arrives|gets here|comes|reaches)(?: me)?|how long will (?:it|my order) take|"
    r"when will (?:it|my order|my food) (?:arrive|come|reach|get here)|(?:(?:mera )?order )?kab(?: tak)? (?:aayega|ayega|pahunchega|milega)")


_BILL_REQUEST = re.compile(r"(?:\bshow(?: me)? (?:the |my )?(?:bill|total)|\blet me see (?:the )?(?:bill|total)|\bbill dikha\w*(?: zara| do| dijiye)?|"
                           r"\bbill dikha do|\btotal dikha\w*|(?:\band|,) show(?: me)? my order)$")


def only_asks_to_see_order(text: str) -> bool:
    """Nothing but that request: "show the total" is one, "make it three and show the total" is not."""
    text = _NOT_YET_ORDERING.sub(" ", text).strip(" ,.")
    return bool(_ABOUT_ORDER.fullmatch(_LEAD_IN_WORDS.sub("", text).strip(" ?.!,")))


def asks_for_own_order(text: str) -> bool:
    """The whole message is about seeing, timing or placing the user's own order. Used on normalised text."""
    text = _NOT_YET_ORDERING.sub(" ", text).strip(" ,.")  # "total kitna hua? order abhi nahi karna"
    if _ABOUT_ORDER.fullmatch(_LEAD_IN_WORDS.sub("", text).strip(" ?.!,")):
        return True
    # a longer message ending in a request for the bill, unless it is refused or only reported
    return bool(_BILL_REQUEST.search(text.rstrip(" ?.!,"))) \
        and not re.search(r"\b(?:don'?t|do not|never|not|no need|mat|nahi|says?|said|told|dad|mom|mum|friend|always)\b", text)


def _strip_dishes(text: str) -> str:
    for name in dish_vocabulary():
        text = re.sub(rf"\b{re.escape(name.lower())}s?\b", " ", text)
    return text


def mentions(text: str) -> list[tuple[tuple[str, ...], str]]:
    """Every allergen food named outside a dish name, with how it was meant:
    "avoid" (refused, or a health reason), "accept" (eaten or asked for) or "unclear"."""
    # "fish fry, they give me hives": a complaint that points back keeps the dish name, so the food is not lost
    points_back = bool(_REFERS_BACK.search(text))
    rest = text if points_back else _strip_dishes(text)
    refers_back = bool(_REFERS_BACK.search(rest))
    found = []
    for clause in _CLAUSES.split(rest):
        for match in re.finditer(rf"\b{_CATEGORY_WORDS}\b", clause):
            before, after = clause[:match.start()].rstrip(), clause[match.end():]
            if _DENIED_TO.search(before) and _wholly_plain(rest):
                continue
            names = _canonical(match.group(0))
            if not points_back and re.match(r"\s*(?:curry|roll|rice|biryani|noodles|chikki)\b", after):
                continue  # part of a dish name, not a statement about the food
            sentence = next((x for x in re.split(r"[.!?]", rest) if clause.strip() in x), rest)
            if _NEGATED_BEFORE.search(before) or _NEGATED_AFTER.match(after) or _HEALTH_CUE.search(clause) or _HARMS.search(sentence):
                stance = "avoid"
            elif _CONDITIONAL.search(sentence):
                stance = "unclear"
            elif not refers_back and not _COMPLAINT.search(clause) and (_ACCEPTS_BEFORE.search(before) or _ACCEPTS_AFTER.match(after)):
                stance = "accept"
            else:
                stance = "unclear"
            found.append((names, stance))
    for clause in _CLAUSES.split(text):  # "peanut chikki makes my lips numb": dish names are kept for this one
        if effect := _AFFECTS.search(clause):
            found += [(_canonical(m.group(0)), "unclear") for m in re.finditer(rf"\b{_CATEGORY_WORDS}\b", clause[:effect.start()])]
    if not _wholly_plain(rest):  # something else is said: it may be what the food does to them
        found = [(names, "unclear" if stance == "accept" else stance) for names, stance in found]
    return found


_FOOD = rf"{_CATEGORY_WORDS}(?: (?:and|aur) {_CATEGORY_WORDS})?"
_PLAIN_ACCEPT = re.compile(
    rf"(?:(?:oh|actually|no|sorry|wait|and|but|btw|yes) )*(?:(?:i|we) (?:(?:do|can|also|actually) )*(?:eat|like|love|have|enjoy)(?: the| some)? {_FOOD}|"
    rf"{_FOOD} (?:(?:is|are|r) )?(?:(?:totally|actually|also) )?(?:fine|ok|okay|alright|good|allowed)(?: (?:for|with) me)?|"
    rf"(?:i am|i'm|im) (?:fine|ok|okay|good) with {_FOOD}|(?:(?:main|mein) )?{_FOOD} (?:khata|khati|kha sakta|kha sakti)(?: (?:hoon|hu|hun))?|"
    rf"{_FOOD} (?:chalega|chalta hai|theek hai))(?: (?:actually|too|though|now|please|thanks|don'?t worry))*")


_THEN_ASKS = re.compile(r"(?:(?:so|and|now|then|please) )*(?:add|get|order|show|give|i'?ll (?:have|take)|no meat|don'?t worry|thanks|thank you)\b")


def plainly_accepted(message: str) -> set[str]:
    """Allergen foods the user plainly said they eat. The whole message must be that statement, optionally
    followed by a request: a question, complaint or quotation that contains the words lifts nothing."""
    found: set[str] = set()
    if re.search(r"[?？\"“”]", message):
        return found
    for clause in filter(None, (c.strip() for c in re.split(r"[.;!]| , ", normalise(message)))):
        if _PLAIN_ACCEPT.fullmatch(clause):
            for word in re.findall(rf"\b{_CATEGORY_WORDS}\b", clause):
                found |= set(_canonical(word))
        elif not _THEN_ASKS.match(clause) and clause not in ("oh", "no", "yes", "ok", "okay", "sorry", "wait", "actually", "btw"):
            return set()
    return found


def clears_unread_allergy(p: "Parsed") -> bool:
    """Only a bare "no allergy", or the allergies named and declared complete, ends the block. Naming another
    one does not: the food that could not be read would be forgotten."""
    if _bare_no_allergy(p.text):
        return True
    return bool(p.allergens) and bool(re.search(r"\b(?:that'?s all|that is all|bas itn[ai] hi|bas yahi|nothing else)\b", p.text))


def _canonical(word: str) -> tuple[str, ...]:
    if re.fullmatch(r"mo?o?u?ng ?(?:ph|f)ali", word):
        return ("peanut",)
    return rules.normalize_allergen({"doodh": "milk", "dahi": "milk", "maida": "wheat", "anda": "egg", "ande": "egg"}.get(word, word))


def _digits(text: str) -> str:
    """"four hundred" -> "400", "two thousand" -> "2000"."""
    units = "|".join(NUMBER_WORDS)

    def value(match):
        number = match.group(1)
        base = int(number) if number.isdigit() else 1 if number in ("a", "one") else NUMBER_WORDS[number]
        total = base * {"hundred": 100, "sau": 100, "thousand": 1000, "hazaar": 1000}[match.group(2)]
        return str(total + (50 if match.group(3) else 0))

    text = re.sub(r"\bdedh sau\b", "150", re.sub(r"\bdhai sau\b", "250", text))
    text = re.sub(r"\b(?:half a dozen|half dozen|adha darjan|aadha darjan)\b", "6", text)
    text = re.sub(r"\b(?:a|one|ek) (?:dozen|darjan)\b", "12", text)
    return re.sub(rf"\b({units}|a|\d+) (hundred|sau|thousand|hazaar)( (?:and )?fifty)?\b", value, text)


_NOT_A_SUBJECT = frozenset("""i it they them that those these this me my we us he she and but so because cause really very quite too just also
    can can't cannot not mustn't must have eat take digest get gets getting give gives gave make makes made cause causes send sends put puts land
    lands is are am was were be being been feel feels felt a an the to of in into with from when whenever if after sick ill allergic allergy
    allergies intolerant intolerance hives rash react reacts reaction swell swells kill kills killed deadly dangerous severe serious seriously
    medical emergency hospital anaphylaxis epipen bad badly break breaks out throat closes up oh wait well actually please thanks no never
    will would could might may do does doing eating se ko hai hain he hota hoti hote karta karti mujhe mujhko meko mera meri mere bhi i'm im i've i'd it's that's they're he's she's also koi bahut jyada zyada kuch having taking food stuff even single one bit little any some ever again""".split())


def _other_subject(text: str) -> str | None:
    """The thing a complaint is about, when it names something other than a pointing word ("it", "them")."""
    for clause in _CLAUSES.split(text):
        if _HEALTH_CUE.search(clause):
            words = [w for w in re.findall(r"[a-z']+", clause) if w not in _NOT_A_SUBJECT and not _known(w)]
            if words:
                return words[0]
    return None


def _allergens(text: str) -> list[str]:
    found: list[str] = []
    soft = [rf"({_ALLERGY_WORD})[- ]free\b", rf"({_ALLERGY_WORD}) (?:bilkul )?(?:nahi|mat)\b", rf"\bbina ({_ALLERGY_WORD})\b"]
    for match in re.finditer(rf"({_ALLERGY_WORD}) se (?:(?:bahut|bhi) )?(?:allergy|allergic|dikkat|problem|reaction|parhez)", text):
        preference = not re.search(r"allerg", match.group(0)) and match.group(1) in _NOT_FOOD
        if match.group(1) not in NOT_ALLERGENS and not preference:
            found += _canonical(match.group(1))
    # A stated allergy counts even when the menu cannot verify it, but only words that can name a food.
    stated = (rf"(allergic|allergy|allergies)((?: (?:is|are|include|includes))?(?: to| of|:)?) "
              rf"({_ALLERGY_WORD}(?:(?: ,| and| or) {_ALLERGY_WORD})*)")
    for match in re.finditer(stated, text):
        if _DENIED.search(text[:match.start()]) and _wholly_plain(_strip_dishes(text)):
            continue  # "i am not allergic to peanuts" states no allergy; it removes none either
        kind, link, listed = match.groups()
        parts = re.split(r"( , | and | or )", listed)
        if parts[0] in ("hai", "he", "h") and len(parts) > 1:
            continue  # "dal se allergy hai, peanut chikki chahiye": the sentence ended; what follows is a request
        for position in range(0, len(parts), 2):
            word, names = parts[position], rules.normalize_allergen(parts[position])
            known = all(x in rules.TRACKED or x in _UNTRACKED_KNOWN for x in names)
            # an unfamiliar word counts after "allergic" or "allergy to/is"; later in a list only if it ends the phrase
            # Never treat medical/event nouns ("allergic reaction", "allergic shock") as food allergens.
            rest = text[match.start(3) + len("".join(parts[:position + 1])):]
            is_symptom = word in ALLERGY_SYMPTOMS
            plausible = (not is_symptom and word not in NOT_ALLERGENS
                         and (kind == "allergic" or bool(link))
                         and (position == 0 or bool(re.match(r"\s*($|[.;!?,])", rest))))
            if (known and not is_symptom and word not in NOT_ALLERGENS) or plausible:
                found += names
            elif position:
                break  # "allergic to shellfish, show me dinner" is one allergy
    for match in re.finditer(rf"({_ALLERGY_WORD}) allerg(?:y|ies)\b", text):
        if match.group(1) not in NOT_ALLERGENS and match.group(1) not in ALLERGY_SYMPTOMS:
            found += rules.normalize_allergen(match.group(1))
    # every item of "no peanuts, cashews or almonds" counts
    lead = r"\b(?:no|without|avoid|skip)(?: any| added| more| extra| the)* "
    for match in re.finditer(lead + rf"({_ALLERGY_WORD}(?:(?: ,| and| or| nor)(?: no| any)? {_ALLERGY_WORD})*)", text):
        for word in re.split(r"(?: ,| and| or| nor)(?: no| any)? ", match.group(1)):
            names = rules.normalize_allergen(word)
            if not all(x in rules.TRACKED or x == "fish" for x in names):
                break
            found += names
    for pattern in soft:  # "no onion" is a preference; "no peanuts" is a restriction
        for match in re.finditer(pattern, text):
            names = rules.normalize_allergen(match.group(1))
            if all(n in rules.TRACKED or n == "fish" for n in names):
                found += names
    for clause in _CLAUSES.split(text):
        if not (_HEALTH_CUE.search(clause) or _HARMS.search(clause)) or (
                _DENIES_ALLERGY.search(clause) and _wholly_plain(_strip_dishes(text))):
            continue
        if re.search(r"c(?:oe|e)liac", clause):
            found.append("gluten")
        words = re.findall(r"[a-z]+", clause)
        # Match bigrams first so "tree nuts" yields ('tree_nut',) without also firing unigram "nuts" -> 'peanut'.
        used: set[int] = set()
        for i in range(len(words) - 1):
            pair = _known(f"{words[i]} {words[i + 1]}")
            if pair:
                found += pair
                used.update((i, i + 1))
        for i, word in enumerate(words):
            if i not in used:
                found += _known(word)
    if _REFERS_BACK.search(text) and re.search(r"\bfish\b", text):  # "fish fry, they give me hives"
        found.append("fish")
    # "peanut chikki, can't have it": a health reason with no other food named is about the dish
    # ...but only if the complaint points at nothing else: in "dal makes me ill, i want peanut chikki" it is the dal
    if not found and _HEALTH_CUE.search(text) and not _NO_ALLERGY.search(text) and not _other_subject(text) \
            and not re.search(r"\bthe allergy\b", text):  # "right, the allergy. a fish fry instead" names no new one
        for word in re.findall(r"[a-z]+", text):
            found += _known(word)
    return list(dict.fromkeys(found))


_ALLERGY_CUE = re.compile(r"allerg|\bintoleran")
_NO_ALLERGY = re.compile(r"\bno allerg|\ballerg(?:y|ies|ic)(?: \w+)? (?:nahi|nahin|nhi)\b")
# the foods named as harmful, within one clause: "X se allergy", "X aur Y ki allergy", "allergy hai X se"
_ALLERGY_LISTS = (re.compile(r"(?:^|[.;!?,] )([^.;!?,]*?) (?:se|ki|ka) (?:\w+ )?allerg"),
                  re.compile(r"(?:^|[.;!?,] )([^.;!?,]*?) allergy (?:hai|he|h)\b"),
                  re.compile(r"(?:allergy|allergic) (?:hai|he|h) ([^.;!?,]*?) se\b"))
_FILLER = frozenset("mujhe mujhko meko mera meri mere ko mein main hai he h ki ka se bhi koi kuch bahut jyada zyada thodi thoda hoti hota hain thi i have am a an the also".split())


# "X se ... dikkat" and "X se parhez", with any few words before the cue
_TROUBLE = re.compile(r"(?:^|[.;!?,] )([^.;!?,]*?) se (?:[^ .;!?,]+ ){0,4}?(dikkat|problem|parhez)\b")
_ABOUT_ME = re.compile(r"\b(?:mujhe|mujhko|meko|mera|meri|mere|hamein|humein)\b")
_NOT_FOOD = frozenset("pyaz onion onions lehsun garlic teekha teekhe tikha spicy mirch mirchi namak salt tel oil delivery payment order app time der "
                      "service rider address is us iss uss yeh ye woh wo".split())


def _bare_no_allergy(text: str) -> bool:
    """The only thing said about allergy is that there is none: "no egg allergy" is about one food only."""
    about = [c.strip() for c in re.split(r"[.;!?]| , ", text) if "allerg" in c]
    return bool(about) and all(_says_none(c) for c in about)


def _says_none(text: str) -> bool:
    return bool(re.fullmatch(r"(?:(?:actually|oh|sorry|mujhe|i|have|am|got|there|is|are) )*(?:no allerg(?:y|ies)(?: at all)?|(?:koi )?allerg(?:y|ies) (?:nahi|nahin|nhi)(?: hai)?)\W*", text))


def _unread_allergy(text: str, found: list[str], devanagari: bool) -> bool:
    """A Hindi or Hinglish allergy statement in which some food named could not be read. One readable item in
    a list is not enough: "peanuts and <unreadable>" must not be taken as peanuts only."""
    # "mujhe X se dikkat" or "X se parhez" about something that is not an obvious non-food is read as health
    for listed, cue in _TROUBLE.findall(text):
        if cue != "parhez" and not _ABOUT_ME.search(text):
            continue  # "delivery se dikkat" is a complaint, not a statement about the speaker's health
        for item in re.split(r" (?:aur|ya|and|or) ", listed):
            words = [w for w in item.split() if w not in _FILLER and w not in _NOT_FOOD]
            if words and not any(_known(w) for w in words):
                return True
    if not _ALLERGY_CUE.search(text) or _NO_ALLERGY.search(text) and _bare_no_allergy(text):
        return False
    if re.search(r"\ballergic (?:reaction|reactions|shock|episode|attack|symptom|symptoms|response)\b", text) and not found:
        return True  # "I have an allergic reaction" without a named food requires clarification
    if (devanagari or _ABOUT_ME.search(text)) and not found:
        return True  # an allergy in Hindi or Hinglish with no food read from it
    for pattern in _ALLERGY_LISTS:
        for listed in pattern.findall(text):
            items = re.split(r" (?:aur|ya|and|or) ", listed)
            for item in items:
                words = [w for w in item.split() if w not in _FILLER]
                # an unfamiliar word already kept as an allergen blocks every dish, so it is not lost
                if words and not any(_known(w) or set(_canonical(w)) <= set(found) for w in words):
                    return True
    return False


_EITHER_NUMBER = re.compile(r"\b(?:ek (?:ya )?do|do (?:ya )?teen|teen (?:ya )?cha+r|cha+r (?:ya )?paanch|one or two|two or three|three or four|1 or 2|2 or 3|3 or 4)\b(?! baar)")


class _Two:
    """"do" followed by a dish or a plate is the number two, unless a verb comes before it ("de do dosa")."""

    def sub(self, to: str, text: str) -> str:
        heads = {n.split()[0].lower() for n in dish_vocabulary()} | {"plate", "plates", "portion", "portions", "dosa", "biryani", "roll"}
        pattern = rf"(?<!kar )(?<!de )(?<!la )(?<!bhej )(?<!daal )(?<!dal )(?<!bata )(?<!rakh )(?<!you )(?<!give )\bdo\b(?= (?:{'|'.join(sorted(heads))})\b)"
        return re.sub(pattern, to, text)


_TWO = _Two()


_NOT_PORTIONS = re.compile(r"\b(?:\d|one|two|three|four|five) (?:out of|/) ?(?:5|five)\b|"
                           r"\b(?:spice level(?: of| at| above| over| at least)?|(?:spice|rating|rated) (?:of|at|above|over|at least)) (?:\d|one|two|three|four|five)(?: (?:out of|/) ?(?:5|five))?\b|"
                           r"\b(?:at least |atleast |minimum |above |over )?(?:\d|one|two|three|four|five)(?: out of (?:5|five))? (?:on (?:the )?spice|spice\w*|stars?|rating)\b|"
                           r"\b(?:\d|one|two|three|four|five) (?:out of|/) ?(?:5|five)\b|"
                           r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) o\'?clock\b|"
                           r"\b(?:by|till|until) (?:\d{1,2}|eight|nine|ten|seven)\b(?! ?(?:plates?|portions?))|\b\d{1,2} ?(?:tak|pm|am)\b|"
                           r"\b(?:saat|aath|nau|das) tak\b|\b(?:terah|chaudah|pandrah|solah|bees) (?:minutes?|mins?|baje|tak)\b|"
                           r"\b(?:ek|one|1) (?:bhi )?(?:paisa|rupa\w+|rupee|penny)\b|\b(?:one|a single|same) (?:restaurant|place|hotel)\b|"
                           r"\bkisi (?:bhi )?ek\b|\bek (?:hi )?(?:jagah|restaurant|hotel|dukaan)\b|"
                           # a time or a delay, and "saat mein" which is usually "saath" (together with)
                           r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|char|chaar|paanch|chhe|saat|aath|nau|das|gyarah|barah)"
                           r" (?:baje|bje|bajay|minutes?|mins?|ghante|ghanta)\b|\bsaat (?:mein|me|mai)\b")


_RUPEES = r"(?: ?(?:rs|rupees|rupee|rupaye|rupaya|bucks)\b)"
_REMAINS = r"(?:bache?|bacha|bachey|left|remaining|to spare)\b"
# what is left to spend: the most an order may cost, never an amount to be spent
_MONEY_LEFT = [re.compile(x) for x in (
    rf"\b(?:sirf|bas|only|just) (?:rs\.? )?(\d{{2,6}}){_RUPEES}?(?: hi)?(?: is)? (?:{_REMAINS}|hain\b|hai\b)",
    rf"\b(\d{{2,6}}){_RUPEES}(?: hi)?(?: is)? (?:{_REMAINS}|hain\b|hai\b)",
    rf"\b(\d{{2,6}}){_RUPEES}?(?: hi)?(?: is)? {_REMAINS}",
    rf"\b(\d{{2,6}}){_RUPEES}? hi (?:hain|hai)\b",
    rf"\b(?:i (?:only |just )?have|i've (?:only |just )?got|i got|mere paas) (?:only |just |sirf |bas |abhi )*(?:rs\.? )?(\d{{2,6}}){_RUPEES}? ?(?=$|[.,!]|only\b|hain\b|hai\b|hi\b)",
)]


_MONEY_LEFT += [re.compile(x) for x in (
    rf"\b(\d{{2,6}}){_RUPEES}? is all (?:i|we) (?:have|\'?ve got|got)\b",
    rf"\bwallet (?:has|only has|has only|has just) (?:only |just )?(?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:can\'?t|cannot|can not|won\'?t|shouldn\'?t) (?:spend|pay) (?:more than|over|above) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:don\'?t|do not|never) (?:go|cross) (?:over|above|beyond) (?:rs\.? )?(\d{{2,6}})\b",
)]


_MONEY_LEFT += [re.compile(x) for x in (
    rf"\b(?:can|could) (?:only )?afford (?:only |just )?(?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(\d{{2,6}}){_RUPEES}? is (?:my )?(?:max|maximum|limit|budget)\b",
    rf"\bnothing (?:above|over) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\bonly (?:rs\.? )?(\d{{2,6}}){_RUPEES}",
    rf"\b(\d{{2,6}}){_RUPEES} budget\b",
    rf"\bgot (?:only |just )?(?:rs\.? )?(\d{{2,6}}){_RUPEES}? to spend\b",
    rf"\b(\d{{3,6}}){_RUPEES}? only\b",
)]


_MONEY_LEFT += [re.compile(x) for x in (
    rf"\bnot (?:above|over|beyond|more than) (?:rs\.? )?(\d{{2,6}})\b(?! ?(?:min|km|g\b|gm|people|log))",
    rf"\bspend(?:ing)? (?:only |just |max(?:imum)? |at most |up ?to )(?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:only|just) spend (?:rs\.? )?(\d{{2,6}})\b",
)]


# --- a ceiling on what an order may cost -----------------------------------------------------------
_CROSS = r"(?:cross(?:es)?|exceed(?:s)?|go(?:es)? (?:above|over|beyond|past)|be (?:above|over|more than))"
_MONEY_LEFT += [re.compile(x) for x in (
    rf"\b(?:change|raise|set|increase|update|lower) (?:my |the )?(?:spending |budget )?(?:limit|budget|maximum) to (?:rs\.? )?(\d{{2,6}})\b",
    rf"\bno(?:ne)?\b[^.?!]{{0,40}}?\b(?:should|must|can|may|will|is to) {_CROSS} (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:should|must|can|will|may|shall)(?: ?not|n't| never) {_CROSS} (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:don'?t|do not|never) (?:let )?[^.?!]{{0,30}}?\b(?:cross|exceed|go(?:es)? (?:above|over|beyond|past)) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\bnot (?:to )?(?:cross|exceed) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:maximum|max|limit|cap|ceiling)\b(?:(?! (?:time|delivery|wait))[^.?!\d]){{0,30}}?\b(?:is|of|=) (?:now )?(?:rs\.? )?(\d{{2,6}})\b(?! ?(?:min|km|hour|ghant))",
    rf"\b(?:cap|limit|keep) (?:every|each|all|any|my)(?: of my)? orders? (?:at|to) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:never|not) more than (?:rs\.? )?(\d{{2,6}})(?: ?(?:rs|rupees))? (?:per|for (?:a|each|any|one)) order\b",
    rf"\bno orders? (?:over|above|more than) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(?:do not|don'?t) want (?:any|an) order (?:costing |to cost )?(?:more than|over|above) (?:rs\.? )?(\d{{2,6}})\b",
    rf"\b(\d{{2,6}}){_RUPEES}? (?:se )?(?:upar |zyada )?(?:paar |cross )(?:nahi|mat|na)\b",
    rf"\b(\d{{2,6}}){_RUPEES}? se (?:upar|zyada|jyada) (?:kuch )?(?:bhi )?(?:nahi|mat|na)\b",
)]
_EVERY_ORDER = re.compile(r"\b(?:every|each|all(?: (?:my|the))?) orders?\b|\bany (?:single |one )?order\b|\bno (?:single |one )?orders?\b|"
                          r"\b(?:cap|limit) my orders\b|\b(?:for|per) (?:one|a|each) order\b|\bper[- ]order\b|\b(?:har|kisi bhi|koi bhi) (?:ek )?order\b|"
                          r"\bek order (?:(?:ka|ki) (?:limit|budget)|(?:rs\.? )?\d+ (?:rs |rupees )?(?:ke andar|se))\b|"
                          r"\border(?:s)? (?:should|must) (?:not|never)\b")
# Lifting or raising a standing ceiling is the dangerous direction, so each needs a plain statement of its own: at the
# start of a clause, not asked, not refused, not someone else's.
_START = r"(?:^|[.;,!] |\b(?:and|please|ok|okay|so|now|actually) )"
_LIFT_LIMIT = re.compile(_START + r"(?:(?:please|now) )?(?:(?:remove|drop|forget|lift|cancel) (?:the |my )?(?:(?:₹ ?|rs\.? ?)?\d{2,6} ?(?:rupees? |rs\.? )?)?(?:spending |budget )?(?:limit|cap|ceiling)\b|"
                         r"no (?:spending |budget )?(?:limit|cap) (?:now|any ?more|today)\b|(?:limit|cap) (?:hata do|hatao|khatam karo)\b)")
_RAISE = re.compile(_START + r"(?:(?:please|now) )?(?:(?:change|raise|increase|update|set) (?:my |the )?(?:spending |budget )?(?:limit|budget|maximum|ceiling) to|"
                    r"(?:my )?(?:new )?(?:limit|budget|maximum) is now|you (?:can|may) now (?:go|spend) up ?to) (?:rs\.? )?\d")
_THIS_ORDER_ONLY = re.compile(r"\b(?:for|on) (?:this|the current) (?:one|order)\b|\b(?:just )?this (?:time|once)\b|\bis baar\b")
_ONE_OFF = re.compile(r"\b(?:my )?(?:limit|budget|maximum) is\b|\b(?:can|will) (?:go|spend) up ?to\b|\bgo up ?to\b|\bstretch to\b")
_ASKED = re.compile(r"[?？]|^(?:did|do|does|should|shall|why|what|is|are|was|would|could|can|how|have|has|kya|kyu|kyun)\b")
_REFUSED = re.compile(r"\b(?:don'?t|do not|never|not|didn'?t|did not|shouldn'?t|can'?t|cannot|won'?t|wouldn'?t|couldn'?t|mat|nahi)\b")
# put off, conditional or someone's wish: not a change being made now
_HEDGED = re.compile(r"\b(?:maybe|perhaps|later|when|if|once|after|whether|wants?|wanted|reads|shayad|baad)\b")
_SOMEONE_ELSE = re.compile(r"\b(?:his|her|their|[a-z]+'s|friend|flatmate|boss|dad|mom|mum|brother|sister|uska|uski|unka|unki)\b")


def _plain_statement(message: str, text: str) -> bool:
    return not (_ASKED.search(text) or re.search(r"[?？]", message) or _REFUSED.search(text) or _SOMEONE_ELSE.search(text) or _HEDGED.search(text)
                or not_the_speakers_own(message, text))


def not_the_speakers_own(message: str, text: str) -> bool:
    """Quoted, reported, supposed or asked about: it states no limit of the speaker's."""
    return bool(re.search(r"[\"\u201c\u201d]", message) or re.search(r"\b(?:says?|said|told|reckons|wrote)\b|\b(?:bolta|kehta|kehti|bola|boli|kaha)\b", text)
                or re.match(r"(?:what if|if|suppose|imagine|agar|maan lo)\b", text)
                or re.search(r"\b(?:my )?(?:friend|flatmate|boss|dad|mom|mum|brother|sister)(?:'s)? (?:limit|budget|rule|maximum)\b", text)
                or (re.search(r"[?？]", message) and re.match(r"(?:is|are|does|do|would|will|can|could|how|why|what|kya)\b", text)
                    and not re.match(r"(?:can|could|will) (?:you|i)\b", text)))


def money_left(text: str) -> re.Match | None:
    for pattern in _MONEY_LEFT:
        match = pattern.search(text)
        if match and int(match.group(1)) >= 30:  # "bas 12 hi hain" counts something else
            return match
    return None


# --- how many of which dish --------------------------------------------------------------------------
_PORTION = r"(?:plates?|portions?|pieces?|orders?|nos?)"


def dish_quantities(rest: str) -> dict[str, int]:
    """{dish words: count} for every number that stands next to a dish, so that another clause in the same message
    (an allergy, a budget, a second dish) cannot lose or move it. "do" must already be read as 2."""
    dishes = sorted({w for n in dish_vocabulary() for w in re.findall(r"[a-z]+", n.lower())} - {"veg", "coastal", "bowl"}, key=len, reverse=True)
    word = r"(?:" + "|".join(dishes) + r")"
    phrase = rf"({word}(?:e?s)?(?: {word}(?:e?s)?){{0,3}})"
    number = r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")"
    found: dict[str, int] = {}
    before = rf"{number} (?:{_PORTION} )?(?:of (?:the )?)?(?:(?!(?:minute|baje|tak|log|people|se|ko|pe|and|aur|or|ya)\b)[a-z]+ )??{phrase}\b"
    after = rf"\b{phrase} (?:ke |ki |ka )?{number} {_PORTION}\b"
    for pattern, count_at, dish_at in ((before, 1, 2), (after, 2, 1)):
        for match in re.finditer(pattern, rest):
            value = match.group(count_at)
            count = int(value) if value.isdigit() else NUMBER_WORDS[value]
            words = [w if w in dishes else re.sub(r"e?s$", "", w) for w in match.group(dish_at).split()]
            if count:
                found.setdefault(" ".join(words), count)
    return found


# said about food without asking for it to be put anywhere
_REMARK = re.compile(
    r"\bwould be (?:nice|good|great|lovely)|\bmight be (?:nice|good)|\bsounds? (?:nice|good|tempting)|\bfeel(?:ing)? like\b|"
    r"\bin the mood\b|\bcraving\b|\b(?:i'?m|i am) (?:feeling )?(?:very |so )?(?:hungry|peckish)\b|\bmaybe some\b|\bcould (?:go for|do with)\b|"
    r"\bwhat should i\b|\bwhat do you (?:suggest|recommend)|\b(?:suggest|recommend)\b|\bshow (?:me )?(?:some )?options\b|"
    r"\bdo whatever\b|\bwhatever you think\b|\bkya (?:khau\w*|khaye\w*)\b|\b(?:khane|khaane) ka (?:mann|man|dil)\b|"
    r"\b(?:mann|man|dil) (?:hai|kar raha|ho raha)\b|\bho ja+ye\b|\bmil ja+ye\b|\b(?:accha|acha) khana\b|\bbhookh\b|"
    r"\b(?:want|like) to eat something\b")
_PUT_IT_IN = re.compile(r"\b(?:add|order|put|want|need|daal\w*|dal do|mangwa\w*|mangao|bhej\w*|lagao|chahiye|de do|dedo|dila\w*|"
                        r"i'?ll (?:have|take)|you (?:choose|pick|decide)|surprise me|aap (?:choose|decide)|get (?:me|us)|give (?:me|us)|send (?:me|us)|bring (?:me|us))\b")
_WANTS_WORDS_ONLY = re.compile(r"\b(?:give|send|get|tell|show) me (?:some )?(?:ideas?|options?|suggestions?)\b|"
                               r"\b(?:don'?t|do not|never) (?:add|order)\b")
# a question about food, unless it is a polite way of asking for it
_ASKS = re.compile(r"^(?:should|why|did|do you|does|is it|is the|is this|are|how|what|which|would it)\b|^(?:can|could) i (?!have\b|get\b|order\b)|^(?:can|could|will|would) you (?:please )?(?:tell|say|check|explain)\b|"
                   r"\bcan you not\b")
_POLITE = re.compile(r"(?:^|[,.] )(?:(?:can|could|will|would) you (?:please )?(?:add|get|remove|delete|show|clear|empty|cancel|order|send|trade|swap|change|replace|make|drop|take)|"
                     r"(?:can|could|may) i (?:have|get|order))\b")
# food talked about, not asked for
_STORY = re.compile(r"\b(?:was|were|had|yesterday|hate[sd]?|loved|delicious|tasty|soggy|my friend (?:had|ate|ordered|likes?|loves?)|favou?rite|yum+y?|mmm+)\b|^(?:ugh |oh )?i'?m (?:so )?starving\W*$")


# "total for one dosa please", "ek dosa ka total batao": asking what it would cost is not asking for it
_PRICE_WORD = re.compile(r"\b(?:total|bill|price|cost|keemat)\b")
_PRICE_ASKED = re.compile(r"\b(?:tell|batao|bata|bataiye|check\w*|know|how much|what|before|kitn[aei])\b|^(?:the |and |ok )*(?:total|bill|price|cost)\b")


def is_price_question(text: str) -> bool:
    if asks_for_a_bill_of(text) or orders_and_asks_total(text):  # "do plate medu vada, total batao" is the order
        return False
    if _SETS_A_NUMBER.search(text) and not re.search(r"[?？]|\b(?:how much|kitn\w*|if|agar)\b", text):
        return False
    return bool(_PRICE_WORD.search(text) and _PRICE_ASKED.search(text)) \
        and not _PUT_IT_IN.search(_WANTS_WORDS_ONLY.sub(" ", re.sub(r"\b(?:tell|give|send) me\b|\b(?:want|need) to know\b", " ", text))) \
        and not re.search(r"\b(?:my|mera|meri) (?:cart|order)\b", text)


def is_question(message: str, text: str) -> bool:
    if _POLITE.search(text):
        return False
    return bool(_ASKS.search(text) or re.search(r"[?？]", message))


def is_story(text: str) -> bool:
    return bool(_STORY.search(text)) and not _PUT_IT_IN.search(_WANTS_WORDS_ONLY.sub(" ", text))


def is_remark(text: str) -> bool:
    """"Kuch sweet khane ka mann hai": worth answering with options, not with a change to the cart."""
    text = re.sub(r"^(?:(?:namaste|namaskar|hi|hello|hey)\b[ !,.]*)+", "", text)  # a greeting does not hide a question
    if _ASKS.search(text) and not _POLITE.search(text):
        return True
    if is_story(text) or is_price_question(text):
        return True
    return bool(_REMARK.search(text)) and not _PUT_IT_IN.search(_WANTS_WORDS_ONLY.sub(" ", text))


# --- "chole gives me a bad stomach" -------------------------------------------------------------------
# Not an allergy and never saved: the food is left out of this chat until the user says it is fine.
_SYMPTOM = (r"(?:stomach(?: ?ache)?|tummy(?: ?ache)?|rash|hives|headache|migraine|nausea|acidity|gas|indigestion|heart ?burn|diarrh\w+|"
            r"cramps?|vomit\w*|bloat\w*|problems?|trouble|discomfort|pain|itch\w*|reaction|loose motions?)")
_DEGREE = r"(?:(?:a|an|the|some|very|really|so|bad|worst|upset|terrible|severe|mild|awful|horrible|major) )*"


def _food_words() -> str:
    words = {w for n in dish_vocabulary() for w in re.findall(r"[a-z]+", n.lower())} - {"veg", "coastal", "bowl"}
    words |= set(_IN_THE_DATA) | {"nuts"}
    one = r"(?:" + "|".join(sorted(words, key=len, reverse=True)) + r")(?:e?s)?"
    return rf"(?P<food>{one}(?: {one}){{0,2}})"


def adverse_foods(text: str) -> list[str]:
    """Foods the speaker says upset them. Questions, denials, quotations and other people's reactions do not count."""
    food = _food_words()
    patterns = [
        rf"\b{food} (?:always |usually |often |also )?(?:gives?|gave|giving|causes?|caused|is giving|was giving|has been giving|have been giving) (?:me|my (?:stomach|tummy)) {_DEGREE}{_SYMPTOM}\b",
        rf"\bmy (?:stomach|tummy|head) (?:hurts?|aches?|gets? upset|is upset) (?:after|from|when i eat|whenever i eat) (?:eating |having )?{food}\b",
        rf"\b{food} (?:always |usually |often |also )?(?:makes?|made|making|leaves?|left|is making) me (?:feel )?{_DEGREE}"
        r"(?:sick|ill|unwell|nauseous|nauseated|queasy|bloated|itchy|vomit|throw up|uneasy)\b",
        rf"\b{food} (?:always |usually |really )?(?:upsets?|hurts?|bothers?|irritates?) (?:me\b|my (?:stomach|tummy|gut|throat))",
        rf"\b{food} (?:does not|doesn'?t|do not|don'?t) (?:suit|agree with|sit well with) me\b",
        rf"\b{food} (?:disagrees with me|(?:does not|doesn'?t) go down well with me)\b",
        rf"\bi (?:get|got) {_DEGREE}(?:{_SYMPTOM}|sick|ill) (?:from|after eating|when i eat|whenever i eat|if i eat) {food}\b",
        rf"\b{food} (?:khane |khaane |lene )?se (?:mujhe |mera |meri )?(?:(?:pet|stomach|tabiyat) )?(?:(?:mein|me) )?"
        r"(?:kharab|dard|ulti|daane|problem|takleef|dikkat|gas|acidity|rash)\b",
        rf"\b{food} (?:mujhe |mere ko )?(?:suit nahi (?:karta|karti|hota|hoti))\b",
        rf"\bmujhe {food} se (?:problem|takleef|dikkat|acidity|gas|rash|ulti)\b",
    ]
    found = []
    unquoted = re.sub(r"[\"\u201c\u201d].*?[\"\u201c\u201d]|(?<![a-z])'[^']{8,}'(?![a-z])", " ", text)
    for clause in re.split(r"[.;!,]| but | lekin ", unquoted):
        if re.search(r"[?？]", clause) or re.match(r"\s*(?:does|do|can|could|will|would|is|are|why|how|what|kya|if)\b", clause) \
                or re.search(r"\b(?:said|says|told|reckons|claims)\b|\bbolta\b|\bkehta\b|\bkehti\b", clause):
            continue
        for pattern in patterns:
            for match in re.finditer(pattern, clause):
                before, inside = clause[:match.start()], clause[match.start():match.end()]
                if re.search(r"\b(?:not|never|no|doesn'?t|don'?t|does not|do not)\b[^,]{0,12}$", before) \
                        or re.search(r"\bse\b.*\bnahi\b|\bnahi\b.*\b(?:hota|hoti)\b", clause[match.start():]) and "suit" not in inside \
                        or re.search(r"\b(?:his|her|their|friend\w*|dost|bhai) (?:ko |ka |ki )?$", before):
                    continue
                found.append(match.group("food"))
    return list(dict.fromkeys(found))


# food words that the catalogue records only as an allergen; it has no ingredient list for anything else
_IN_THE_DATA = {"curd": "dairy", "dahi": "dairy", "yogurt": "dairy", "yoghurt": "dairy", "milk": "dairy", "lactose": "dairy", "dairy": "dairy",
                "curds": "dairy", "wheat": "gluten", "maida": "gluten", "gluten": "gluten", "egg": "egg", "eggs": "egg", "soy": "soy", "soya": "soy",
                "peanut": "peanut", "peanuts": "peanut", "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish"}


def allergen_of(food: str) -> str | None:
    return _IN_THE_DATA.get(food)


def covers_food(food: str, dish_name: str) -> bool:
    """"chole" covers "Chole Bhature (Regular)"; "rolls" covers "Paneer Roll"."""
    wanted = {re.sub(r"(?<=..)e?s$", "", w) for w in food.split()}
    return wanted <= {re.sub(r"(?<=..)e?s$", "", w) for w in re.findall(r"[a-z]+", dish_name.lower())}


def food_cleared(text: str, food: str) -> bool:
    """"chole is fine", "add chole anyway": the user takes it back."""
    f = re.escape(food)
    return bool(re.search(rf"\b{f}\w* (?:is|are) (?:actually |totally )?(?:fine|ok|okay|alright)\b|\badd (?:the |a )?{f}\w*(?: \w+)? anyway\b|"
                          rf"\b{f}\w* (?:theek|thik) hai\b|\bi can (?:eat|have) {f}", text))


# --- "is there dairy in it?" asks about a dish; it says nothing about what the speaker avoids ----------
# a second thought after a comma that is its own sentence: "is it jain, i only eat jain"
_SENTENCES = re.compile(r"(?<=[.!?;\uff1f\u0964\n])\s*|\s*,\s*(?=(?:i|i'?m|my|mujhe|keep|is|are|does|kya)\b)", re.I)
_OPENS_A_QUESTION = re.compile(r"^(?:(?:so|and|also|ok|okay|wait|oh|just|but|hey)\b[ ,]*)*(?:is|are|does|do|has|have|will|would|could|can|any)\b")
_ABOUT_A_DISH = re.compile(r"\b(?:contain\w*|has|have|include\w*|made (?:with|of)|in (?:it|this|that|them|there|the)|there|jain|veg|vegetarian|"
                           r"vegan|free|hai|he|h|mein|me|isme|ismein|usme)\b|^(?:(?:so|and)\b[ ,]*)?(?:is|are) (?:it|this|that|these|the)\b")
# said about oneself, or asking for something: then it is not only a question
_SPEAKS_OR_ASKS_FOR = re.compile(r"\b(?:i|i'?m|i'?ve|my|mujhe|mujhko|mere|meri|mera|we|our|you|show|find|suggest|recommend|add|get|give|"
                                 r"want|need|chahiye|mangwa\w*|mangao|options?|dishes|something|anything|kuch|allerg\w*|intoleran\w*|avoid|skip|"
                                 r"without|bina|no|nahi|nahin|mat|don'?t|can'?t|cannot|make|keep|remove)\b|\border (?:me|a|an|one|two|three|\d)")


# "i was wondering if ...", "my friend asked whether ...": the frame says that a question follows, whoever is asking
_ASKING_FRAME = re.compile(
    r"^(?:[a-z']+[ ,]+){0,8}?(?:wonder\w*|check\w*|ask\w*|know|tell(?: me| us)?|confirm|find out|curious|sure|clarify|verify|idea|see)"
    r"[ ,:]+(?:if|whether)\b|^(?:[a-z']+[ ,]+){0,4}?(?:asked|asks|asking)[ ,:]+(?=(?:is|are|does|do|has|have|can|will)\b)")
_ASKING_FRAME_HI = re.compile(r"^[^.?!]*?(?:\b(?:bata\w*|puch\w*|pooch\w*|pata|soch\w*|jaan\w*)\b|\u092a\u0942\u091b|\u092c\u0924\u093e|\u0938\u094b\u091a|\u092a\u0924\u093e)"
                              r"[^.?!]*?(?=\b(?:isme|ismein|usme|is mein|is me|is dish)\b|\u0907\u0938\u092e\u0947\u0902|\u0909\u0938\u092e\u0947\u0902)")
# the speaker's order, not the speaker: "is there egg in my order", "does the one i added have nuts"
_THE_ORDER = re.compile(r"\b(?:in |from )?(?:my|our) (?:order|cart|food|meal|dish|plate)\b|"
                        r"\b(?:the one|what|that|which)(?: that)? (?:i|we)(?: just| have)? (?:added|ordered|picked|chose|got|have)\b")
# inside a framed question these make it about the speaker or a request, so it is not only a question
_WANTS_OR_AVOIDS = re.compile(r"\b(?:i|i'?m|i'?ve|my|mujhe|mujhko|mere|meri|mera|we|our|allerg\w*|intoleran\w*|avoid|skip|without|bina|no|nahi|nahin|"
                              r"mat|don'?t|can'?t|cannot|make|keep|remove|add|leave|hold|exclude|omit|you (?:could|can|would|will))\b")


def _asks_about_contents(sentence: str) -> bool:
    text = normalise(sentence).strip(" .!;,")
    text = re.sub(r"[\"\u201c\u201d]", " ", text).strip()
    if frame := _ASKING_FRAME.search(text) or _ASKING_FRAME_HI.search(text):
        inside = re.sub(r"\bya (?:nahi|nahin|nhi)\b", " ", _THE_ORDER.sub(" ", text[frame.end():])).strip(" ?\uff1f,")
        return bool(_ABOUT_A_DISH.search(inside)) and not _WANTS_OR_AVOIDS.search(inside)
    asked = bool(re.search(r"[?\uff1f]", sentence) or re.search(r"\bkya\b|\u0915\u094d\u092f\u093e", text) or _OPENS_A_QUESTION.search(text))
    about = re.sub(r"\bya (?:nahi|nahin|nhi)\b", " ", _THE_ORDER.sub(" in it ", text))
    return asked and bool(_ABOUT_A_DISH.search(about.rstrip("?\uff1f "))) and not _SPEAKS_OR_ASKS_FOR.search(about)


def statements_only(message: str) -> str:
    """The message without its questions about what is in a dish. Restrictions are read from what is left."""
    parts = [x for x in _SENTENCES.split(message) if x.strip()]
    kept = [x for x in parts if not _asks_about_contents(x)]
    if len(kept) == len(parts):
        return message
    rest = " ".join(kept)
    # "does this have peanuts, i'm allergic": the allergy names its food only in the question, so nothing is dropped
    if (re.search(r"allerg|intoler|\bhives\b|\breact|\bavoid\b", normalise(rest)) or _HEALTH_CUE.search(normalise(rest))) \
            and not re.search(rf"\b{_CATEGORY_WORDS}\b", normalise(rest)):
        return message
    return rest


def is_ingredient_question(message: str) -> bool:
    """True when the message asks what is in a dish, rather than declaring an avoidance."""
    return statements_only(message) != message


# --- a figure that was refused is not a limit -------------------------------------------------------
# A budget stated after something else was denied is its own statement, with or without punctuation between them
# ("i don't eat eggs my budget is 900") - unless it is what was denied or only spoken of ("i never said my limit is 900").
_NEW_STATEMENT = (r"(?<!\bthink)(?<!\bsay)(?<!\bsaid)(?<!\bthat)(?<!\bsaying)(?<!\bmean)(?<!\bif)(?<!\blet) "
                  r"(?=(?:my|mera) (?:budget|limit|max|maximum|cap)(?: is| hai)? (?:rs\.? )?\d)")
_MONEY_CLAUSES = re.compile(rf"((?<=[.;!?\u0964])\s*| , | (?:but|and|aur|lekin|magar|however|instead) |{_NEW_STATEMENT})")
_NEGATOR = re.compile(r"\b(?:no|not|never|don'?t|didn'?t|can'?t|cannot|won'?t|wouldn'?t|couldn'?t|shouldn'?t|mustn'?t|isn'?t|doesn'?t|"
                      r"unable|refuse|without|nahi|nahin|nhi|mat)\b|n't\b|\u0928\u0939\u0940\u0902|\u092e\u0924(?![\u0900-\u097F])")
_SPENDING = re.compile(r"\b(?:stretch\w*|go(?:ing)?|up ?to|upto|raise\w*|increas\w*|bump\w*|push\w*|extend\w*|meant|say|said|spend\w*|pay\w*|"
                       r"afford\w*|budget|limit|kharch\w*|badha\w*|sakt\w*|karunga|karungi)\b|\u092c\u0922\u093c|\u0916\u0930\u094d\u091a|\u0938\u0915")
# words that make the figure a ceiling, so that the negation belongs to going past it: "not over 900", "900 se upar nahi"
_PAST_IT = re.compile(r"\b(?:more than|over|above|beyond|past|cross\w*|exceed\w*|upar|zyada|jyada|jada|adhik|ke andar|se kam)\b|"
                      r"\u090a\u092a\u0930|\u091c\u093c?\u094d?\u092f\u093e\u0926\u093e")
_NOT_A_REFUSAL = re.compile(r"\b(?:no (?:problem|worries|issues?)|not (?:a )?problem|don'?t worry|why not)\b|^(?:no|nope|nahi|nahin) (?=(?:i|my|it'?s|make)\b)")


# said after an amount, about that amount: "900 is too much", "900 tak jaana possible nahi hai"
_RUPEE_WORD = r"(?:rs\.? |rupees? |rupaye )?"
_TURNED_DOWN = re.compile(
    rf"\s*{_RUPEE_WORD}(?:(?:is|would be|will be) (?:just |way |really |honestly )?(?:not (?:possible|happening|an option|doable|feasible|ok(?:ay)?)|"
    r"too (?:much|expensive|high|steep|costly)|impossible|out of (?:the question|my (?:budget|range)))|"
    r"(?:isn'?t|wouldn'?t be) (?:possible|happening|an option|doable|feasible|ok(?:ay)?)|(?:won'?t|will not|doesn'?t|does not) (?:work|do|happen))\b")
# only words about managing it may stand between the amount and "nahi": "900 tak pyaz nahi" is about onion
_MANAGING = (r"(?:jaana|jana|ja|possible|mumkin|sambhav|\u0938\u0902\u092d\u0935|\u092e\u0941\u092e\u0915\u093f\u0928|ho|hoga|sakta|sakte|sakti|sakunga|sakungi|"
             r"paunga|paungi|paenge|payega|payenge|paega|afford|kharch|kharcha|kar|karna|de|dena|bhar|badha|badhana|rakho|rakh|nikal|mere|liye|bas|ki|baat|"
             r"bilkul|bhi|to|toh|wala|\u0938\u0915\u0924\u093e|\u0938\u0915\u0924\u0940|\u092a\u093e\u090a\u0902\u0917\u093e|\u092a\u093e\u090f\u0917\u093e)")
_NOT_MANAGED = re.compile(rf"\s*{_RUPEE_WORD}(?:(?:tak|\u0924\u0915) )?(?:{_MANAGING} ){{0,5}}(?:nahi|nahin|nhi|mat|\u0928\u0939\u0940\u0902|\u092e\u0924)(?![\w\u0900-\u097F])")
# once an amount is refused, a clause that only names another one is the correction: "not 900. make it 600"
_CORRECTION = re.compile(
    r"(?:(?:actually|but|just|only|instead|rather|so|no|nahi|ok|okay|please) )*"
    r"(?:(?:make|keep|set|cap|hold) (?:it|that|this|things)(?: (?:at|to|under|below|within))? )?(?:rs\.? )?(\d{2,6})(?: ?(?:rs|rupees|rupaye))?"
    r"(?: (?:only|max|maximum|instead|then|please|tak|rakho|rakhna|rakh do|kar do|kardo|karo|is fine|hi))*[ .!]*")


def _refused_figures(text: str) -> tuple[str, bool, re.Match | None]:
    """(the text with every refused amount struck out, whether a limit was put in the negative, the amount given in a
    refused one's place). A refusal is read over the clause that holds the amount, however many words stand between."""
    text = re.sub(r" , (under (?:any|no) circumstances|ever|even|at all|for any reason) , ", r" \1 ", text)
    text = re.sub(r"(\b(?:not|never|can'?t|cannot|won'?t|don'?t)) , ", r"\1 ", text)
    parts = _MONEY_CLAUSES.split(text)
    negative = refused_any = False
    for index in range(0, len(parts), 2):
        clause = _NOT_A_REFUSAL.sub(lambda m: " " * len(m.group(0)), parts[index])
        for figure in reversed(list(re.finditer(r"(?<!\w)\d{2,6}(?!\w)", clause))):
            before, after = clause[:figure.start()], clause[figure.end():]
            if _PAST_IT.search(clause):
                negative = negative or bool(_NEGATOR.search(clause))
                continue
            refused = any(_SPENDING.search(clause) or len(before) - m.end() <= 6 for m in _NEGATOR.finditer(before))
            refused = refused or bool(re.match(r"\s*(?:rs\.? |rupees? |rupaye )?(?:tak |\u0924\u0915 )?(?:bhi )?(?:(?!(?:hai|hain|he|h|\u0939\u0948|\u0939\u0948\u0902) )[^ ]+ ){0,2}?"
                                               r"(?:nahi|nahin|mat|\u0928\u0939\u0940\u0902)(?!\w)", after)
                                      and (_SPENDING.search(clause) or re.match(r"\s*(?:rs\.? |rupees? |rupaye )?(?:tak )?(?:bhi )?(?:nahi|nahin|mat)\b", after)))
            refused = refused or bool(_TURNED_DOWN.match(after) or _NOT_MANAGED.match(after))
            if refused:
                refused_any = True
                parts[index] = parts[index][:figure.start()] + "x" * len(figure.group(0)) + parts[index][figure.end():]
    correction = None
    if refused_any:
        for clause in parts[::2]:
            found = _CORRECTION.fullmatch(clause.strip())
            if found and int(found.group(1)) >= 30:
                correction = found
    return "".join(parts), negative, correction


# "i prefer jain food" is a leaning, not a rule; "i follow a jain diet" and "jain only" are rules
_ONLY_A_PREFERENCE = re.compile(r"\bi (?:(?:generally|usually|mostly|would|'d) )?prefer(?: eating| having)? (jain|veg|vegetarian|eggetarian)(?: food| meals?| options?)?\b|"
                                r"\bi'd prefer(?: eating| having)? (jain|veg|vegetarian|eggetarian)(?: food| meals?| options?)?\b")


_A_COUNT = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch)"
_COUNT_REFUSED = re.compile(rf"\b{_A_COUNT} (?:plates? )?(?:(?:(?:is|are|would be) )?(?:way )?too (?:many|much)|"
                          r"(?:bahut )?(?:zyada|jyada) (?:ho (?:jayega|jayenge|jaega|jaenge|raha)|hai|hain|hote hain))\b")

# --- "add two" is not "make it two" -----------------------------------------------------------------------------------
_ADDS_MORE = re.compile(rf"\b(?:more|extra|another|additional|increase\w*|badha\w*|add|daal(?!\s+(?:makhani|tadka|fry)\b)\w*|dal do|mangwa\w*|mangao|bhej\w*)\b|"
                        rf"\b{_A_COUNT} aur\b|\baur {_A_COUNT}\b")
_SETS_TOTAL = re.compile(rf"\b(?:make|change|set|keep|total|totals|altogether|in all|of each|each|only|just|sirf|bas|instead|nahi|nahin|"
                         rf"kar do|kardo|kar dijiye|rakh\w*|rehne do)\b|\b{_A_COUNT} (?:plates? )?hi\b")


def count_reading(message: str) -> str | None:
    """Does a number for a dish already held say how many MORE ("more"), or how many in all ("total")? None: the words
    do not say, and the user should be asked rather than guessed for."""
    text = _COUNT_REFUSED.sub(" ", normalise(message))
    if _ADDS_MORE.search(text):
        return "more"
    return "total" if _SETS_TOTAL.search(text) else None


_ALSO = re.compile(r"\b(?:bhi|also|as well|too(?! (?:much|many|spicy|hot|big|little)\b))\b")  # "too much" adds nothing


def count_unclear(message: str) -> bool:
    """Is there a positive reason to think a number for a held dish could mean either? "pani puri bhi do plate": two
    of it as well, or it as well, two plates. A bare "2 masala dosa", or a sentence that says what to do with the number
    ("one will do"), asks for that many."""
    return count_reading(message) is None and bool(_ALSO.search(_COUNT_REFUSED.sub(" ", normalise(message))))


# --- "two vada pav, and show me the total" asks for them; "how much are two vada pav?" does not ------------------------
_ADD_COUNT = re.compile(rf"\b(?:add|line up)\b[^.;!?,]{{0,10}}?\b(?:a|an|{_A_COUNT})\b")
_ASKS_TOTAL = re.compile(r"\b(?:show|tell|give|let me see|dikha\w*|batao|bataiye)\b[^.;!?]{0,20}\b(?:total|bill|price|cost)\b|"
                         r"\bwhat(?:'s| is) the (?:total|bill)\b|\bwhat it comes to\b|\b(?:total|bill) (?:batao|bataiye|dikhao|dikha do)\b")
_ABOUT_A_PRICE_ONLY = re.compile(r"\bhow much\b|\bprice of\b|\bkitn\w*|\bbefore (?:i )?(?:add|decid)|\bif\b|\bwould\b|\bwill\b|"
                                 r"\bgoing to\b|\boptions?\b|\bmenu\b|[?？](?=.*\b(?:tell|show|what|add|line up)\b)")
_A_TOTAL = re.compile(r"\b(?:total|bill|comes to)\b")


# "dosa do kar do", "make it two": the number is being changed, whatever is asked for afterwards
_SETS_A_NUMBER = re.compile(rf"\b{_A_COUNT} (?:(?:plates?|portions?|bowls?) )?(?:kar do|kardo|kar dijiye)\b|"
                            r"^(?:(?:ok|okay|and|please) )*(?:make|change) (?:it|that|them|the [a-z]+(?: [a-z]+)?) (?:to )?"
                            r"(?:\d|one|two|three|four|five)\b")


def orders_a_count(text: str) -> bool:
    """A clause that is itself an order: a number of a menu dish, standing alone ("two gulab jamun", "a pani puri then",
    "add three vada pav", "hyderabadi chicken, a single plate")."""
    words = sorted({w for n in dish_vocabulary() for w in re.findall(r"[a-z]+", n.lower())} | {"veg"}, key=len, reverse=True)
    dish = rf"(?:{'|'.join(words)})(?:e?s)?"
    lead = r"(?:(?:ok|okay|fine|then|so|and|also|please|yes|haan|accha) )*"
    verb = r"(?:(?:add|line up|get me|give me|send me|make it|put in|i'?ll (?:have|take)) )?"
    count = rf"(?:a|an|{_A_COUNT})(?: (?:single )?(?:plates?|portions?)(?: of)?)?"
    tail = r"(?: (?:plates?|portions?|then|instead|too|as well|please|also))*"
    place = rf"(?: from (?:{'|'.join(map(re.escape, restaurant_names()))}))?"
    order = re.compile(rf"{lead}{verb}{count} (?:{dish} ){{0,3}}{dish}{place}{tail}")
    plates = re.compile(rf"{lead}(?:a |an |{_A_COUNT} )(?:single )?(?:plates?|portions?){tail}")
    clauses = [c.strip() for c in re.split(r"[.!?;,]| and | aur ", text) if c.strip()]
    if _ADD_COUNT.search(text) or any(order.fullmatch(c) for c in clauses):
        return True
    return any(plates.fullmatch(c) for c in clauses[1:]) and bool(match_dishes(clauses[0])[0])


def orders_and_asks_total(text: str) -> bool:
    """An order with the total asked for in the same breath: the cart is built and previewed, which orders nothing."""
    # "tell me the price" is a question; only an explicit "add" or "line up" makes it part of an order
    return bool(_ASKS_TOTAL.search(text) and (_A_TOTAL.search(text) or _ADD_COUNT.search(text))) and orders_a_count(text) \
        and not _ABOUT_A_PRICE_ONLY.search(text) and not _FORBIDS_ADDING.search(text)


def parse(message: str) -> Parsed:
    text = _digits(normalise(message))
    p = Parsed(text=text)
    said = statements_only(message)
    told = text if said == message else _digits(normalise(said))  # what restrictions are read from
    if leaning := _ONLY_A_PREFERENCE.search(told):
        if not re.search(r"\b(?:only|strictly|must|always|diet|allerg\w*)\b", told):
            p.preference = leaning.group(1) or leaning.group(2)
            told = told[:leaning.start()] + " " + told[leaning.end():]

    if re.search(r"\bjain\b", told):
        p.diet = "jain"
    elif re.search(r"\b(eggetarian|eggitarian)\b", told):
        p.diet = "eggetarian"
    elif re.search(r"(?<!non[- ])(?<!non)\b(vegetarian|i'?m veg|i am veg|pure veg|veg (?:food|meal|dinner|lunch|only|options?|khana)|shakahari)\b", told):
        p.diet = "veg"
    elif re.search(r"\bvegan\b", told):
        p.diet, p.allergens = "veg", ["dairy", "egg"]
    stated = _allergens(told)
    seen = mentions(told)
    avoided = [n for names, stance in seen if stance == "avoid" for n in names]
    unclear = [n for names, stance in seen if stance == "unclear" for n in names]
    accepted = [n for names, stance in seen if stance == "accept" for n in names]
    p.allergies = list(dict.fromkeys(stated))
    p.accepted = sorted(set(accepted) - set(stated) - set(avoided))
    p.unclear = sorted(set(unclear) - set(stated) - set(avoided) - set(accepted))
    # words quoted from someone or something else: still avoided, but the user is asked rather than taken to have said it
    if re.search(r"\b(?:said|says|told|asked|reads)\b[^\"\u201c]{0,15}[\"\u201c]", message, re.I):
        p.unclear = sorted(set(p.unclear) | set(p.allergies))
        p.allergies = []
    # an unclear mention is still avoided, so nothing risky is served while the user is asked
    p.allergens = list(dict.fromkeys(p.allergens + stated + avoided + p.unclear))
    if _HEALTH_CUE.search(told) and not _ALLERGY_CUE.search(told) and not _NO_ALLERGY.search(told):
        subject = _other_subject(told)
        dishes = {w for n in dish_vocabulary() for w in n.lower().split()}
        if subject and (subject in ("dal", "daal") or subject in dishes) and not p.allergens:
            p.unrecorded_reaction = subject
    p.adverse = adverse_foods(told)
    p.unresolved_allergy = _unread_allergy(told, p.allergens, bool(re.search(r"[\u0900-\u097F]", said)))

    no_meat = bool(re.search(r"\b(?:no|not|don'?t (?:eat|have|take)|do not (?:eat|have)|never eat|without) (?:any )?meat\b|"
                             r"\bmeat (?:nahi|mat)\b", text))
    if no_meat and p.diet in (None, "veg") and not is_ingredient_question(message):
        p.diet = "eggetarian" if "egg" in p.accepted else "veg"
    elif p.diet == "veg" and "egg" in p.accepted:
        p.diet = "eggetarian"  # "vegetarian, but i eat eggs"

    # the "400" in "remove the 400 limit" names the limit that goes; it must not be read back as a new one
    money_text = _LIFT_LIMIT.sub(" ", text) if _plain_statement(message, text) else text
    money_text, p.negated_limit, correction = _refused_figures(money_text)
    money = re.search(_LIMIT_WORDS + r"\s*(?:rs\.? ?|inr ?)?(\d{2,6})(?!\s*(?:min|km|\d))", money_text) \
        or re.search(r"(\d{2,6})\s*(?:rs\b|rupees|rupaye|bucks)?\s*(?:ke andar|se kam|tak\b|or less|budget|max(?:imum)?\b|limit\b)", money_text)
    money = money or re.search(r"\bbudget\b(?:(?! per | har | ek )[^.?!\d]){0,30}?(\d{3,6})\b", money_text)  # "order ka budget 6000 hai"
    # "300 se ek rupaya bhi upar nahi", "400 se zyada mat": the figure comes before the negation
    money = money or re.search(r"\b(\d{3,6})\s*(?:rs\.? |rupees |rupaye |rupaya )?se (?:(?:ek|1) (?:bhi )?(?:rupee|rupay[ae]|paisa) (?:bhi )?)?"
                               r"(?:upar|zyada|jyada|jada|adhik) (?:bilkul )?(?:nahi|nahin|mat|na)\b", money_text)
    # Match "stretch to ₹900 (all in)", "go up to 900", "i meant 1100, not 80" (only reject negation BEFORE the phrase,
    # never a trailing ", not 80" rejecting the old typo).
    for raise_match in re.finditer(
        r"\b(?:stretch(?: it)? to|go up to|i meant) (?:rs\.? ?|₹ ?)?(\d{3,6})"
        r"(?= ?(?:rs\b|rupees|rupaye|all in\b|total\b|including\b)|\s*(?:$|[.,!;]))",
        money_text,
    ):
        money = money or raise_match
        break
    left = None if re.match(r"(?:is|are|does|how|why|what)\b", text) else money_left(money_text)
    money = correction or money or left
    if money and not not_the_speakers_own(message, text):
        p.max_total = int(money.group(1))
        p.money_left = left is not None
        said_plainly = not (re.search(r"[?？]", message) or _ASKED.search(text) or _SOMEONE_ELSE.search(text))
        p.ceiling = said_plainly and bool(_EVERY_ORDER.search(text))
        p.changes_limit = bool(_RAISE.search(text)) and _plain_statement(message, text)
        p.this_order_only = bool(_THIS_ORDER_ONLY.search(text)) and bool(_ONE_OFF.search(text)) and _plain_statement(message, text)
    p.lift_limit = bool(_LIFT_LIMIT.search(text)) and _plain_statement(message, text)
    eta = re.search(r"(\d{1,3})\s*(?:min(?:ute)?s?\b|mins\b)", text)
    if eta:
        p.max_eta = int(eta.group(1))

    if re.search(r"\b(less spicy|not spicy|not too spicy|mild|kam (?:teekha|tikha|spicy|mirch))\b|"
                 r"\b(?:no|not|don'?t want|nothing) (?:\w+ )?(?:spicy|teekha|tikha|mirch)\b|"
                 r"\b(?:spicy|teekha|tikha|mirch)(?: (?:food|khana|wala|kuch|bhi)){0,2} (?:bilkul )?(?:nahi|mat)\b", text):
        p.max_spice = 2
    elif re.search(r"\b(spicy|teekha|tikha|masaledar|chatpata|fiery)\b", text):
        p.min_spice = 3

    rest = re.sub(_LIMIT_WORDS + r"\s*(?:rs\.? ?)?\d+(?:\s*min\w*)?|\d+\s*(?:min\w*|rs\b|rupees)", " ", text)
    for name in restaurant_names():
        rest = rest.replace(name, " ")
    if left := money_left(rest):  # the money is not a number of plates
        rest = rest[:left.start()] + " " + rest[left.end():]
    rest = _COUNT_REFUSED.sub(" ", rest)  # "three is too many, keep two": three is not asked for
    p.unsure_quantity = bool(_EITHER_NUMBER.search(rest))  # "ek do pani puri": one or two?
    rest = _NOT_PORTIONS.sub(" ", rest)  # "at least 4 on spice" is a spice level, not four of anything
    rest = _TWO.sub("2", rest)
    qty = re.search(r"\b(?:for )?(\d{1,2})\b(?!\s*(?:st|nd|rd|th|am|pm))", rest) \
        or re.search(r"\b(" + "|".join(w for w in NUMBER_WORDS if w != "one") + r")\b", rest) \
        or re.search(r"(?<!kar )(?<!de )(?<!la )\b(do)\b (?=plate|(?:[a-z]+ ){0,3}?(?:dosa|biryani|roll|pav|idli|vada|chahiye|mangao|mangwa)\b)", rest)
    if qty and not p.unsure_quantity:
        value = qty.group(1)
        p.quantity = 2 if value == "do" else int(value) if value.isdigit() else NUMBER_WORDS[value]
    elif re.search(r"\ba couple\b", text) and not p.unsure_quantity:
        p.quantity = 2
    if times := re.search(r"\bx ?(\d{1,2})\b", rest):  # "masala dosa x3"
        p.quantity = int(times.group(1))
    if not p.unsure_quantity:
        p.quantities = dish_quantities(rest)
        if len(p.quantities) == 1:
            p.quantity = next(iter(p.quantities.values()))
    # "two dosas, no actually just one": two different numbers for one thing, so neither is enforced
    stated = {int(x) if x.isdigit() else NUMBER_WORDS[x]
              for x in re.findall(r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\b", rest)}
    if len(stated) > 1 and len(p.quantities) < 2 \
            and re.search(r"\b(?:actually|just|only|single|sirf|bas|no|nahi|instead|rather|make (?:it|that)|too much|zyada|or|ya|sorry|i mean)\b", rest):
        p.quantities, p.quantity, p.unsure_quantity = {}, None, True

    food = re.sub(r"\b(no|without|avoid|skip|bina) " + _ALLERGY_WORD + r"|" + _ALLERGY_WORD + r"[- ]free|allerg\w+ (?:to )?" + _ALLERGY_WORD, " ", text)
    p.dishes, p.dish_phrase = match_dishes(food)
    if p.quantity and not p.quantities and p.dish_phrase and re.search(r"\bx ?\d{1,2}\b", text):
        p.quantities = {p.dish_phrase: p.quantity}
    for word, cuisine in CUISINES.items():
        if re.search(rf"\b{word}\b", food) and not (word in ("biryani", "seafood") and p.dish_phrase not in ("", "biryani")):
            p.cuisine = cuisine
    if p.cuisine == "Biryani" and p.dish_phrase == "biryani":
        p.dishes, p.dish_phrase = [], ""
    for word in CATEGORIES:
        if re.search(rf"\b{word}s?\b", text):
            p.category = word
            break
    p.meal = any(re.search(rf"\b{w}\b", text) for w in MAIN_MEALS)
    return p


_YES = {"yes", "yes please", "yeah", "yep", "yup", "y", "confirm", "confirmed", "yes confirm", "confirm order", "confirm it", "place it",
        "place order", "place the order", "yes place it", "yes place the order", "yes place order", "go ahead", "yes go ahead", "do it",
        "order it", "yes order it", "sure", "ok", "okay", "ok place it", "sounds good", "haan", "haan ji", "ha", "han", "haan kar do",
        "kar do", "order kar do", "haan order kar do", "theek hai", "haan ab order confirm kar do", "haan order confirm kar do",
        "haan confirm kar do", "order confirm kar do", "confirm kar do", "haan ab confirm kar do", "हाँ", "हां", "हाँ ऑर्डर कर दो",
        "हां ऑर्डर कर दो"}
_NO = {"no", "nope", "no thanks", "not now", "don't", "dont", "don't order", "no don't place it", "no not yet", "abhi mat mangwana",
       "nahi abhi mat mangwana", "order mat karna abhi", "stop", "wait", "cancel", "cancel it", "nahi", "mat karo", "no don't", "order mat karo", "order mat karna",
       "abhi order mat karo", "abhi order mat karna", "order abhi mat karo", "order abhi place mat karna", "abhi nahi", "नहीं", "मत करो",
       "नहीं अभी मत मंगाइए", "नहीं अभी मत मंगाइये"}


def _bare(message: str) -> str:
    """Only punctuation is ignored: a digit, another script or an emoji such as a thumbs-down changes the meaning."""
    text = message.lower().replace("’", "'")
    return re.sub(r"[\s.,!?;:\"…।॥\-👍✅]+", " ", text).strip(" '")


# consent said in more words: an affirmative, the act of ordering, or both, and nothing else
_AFFIRM = r"(?:yes|yep|yeah|yup|sure|ok|okay|haan(?: ji)?|ji|bilkul|absolutely|great|perfect|theek hai|(?:that |this )?looks (?:good|great)|sounds good|that works|sahi hai|chalo|ठीक है|ठीक hai|हाँ|हां|चलो|please|i'?m sure|then|(?:that|this)(?:'s| is)(?: one is)? (?:perfect|good|great|right|fine)|(?:that |this )?looks perfect)"
_ACT = (r"(?:confirm(?: (?:it|this|that|the order|my order|order))?|place (?:it|this|that|the order|my order|order)|"
        r"(?:place|send|confirm) (?:it|this|that|the|my)(?: order)?(?: (?:through|over))?|"
        r"order (?:it|this|that)|go ahead(?: and (?:order|place|confirm)(?: (?:it|this|the order))?| with (?:it|this|that|the|my)(?: order)?)?|"
        r"proceed(?: with (?:it|this|the order|my order))?|do it|(?:confirm|place|order)(?: order)? (?:kar do|karo|kardo|kar dijiye)|"
        r"send it|go for it|bhej do|(?:please )?order|kar do(?: order)?|aage badho|ab (?:order|confirm) (?:kar do|karo|kardo|kar dijiye)|(?:अब )?(?:ऑर्डर|आर्डर) (?:कर (?:दो|दीजिए|दीजिये|दें)|करो))")
# words of approval alone, however many, are not consent: the act of ordering has to be said
_CONSENT = re.compile(rf"(?:{_AFFIRM} ){{0,2}}{_ACT}(?: (?:and )?{_ACT})*")


_PRAISED_ORDER = re.compile(r"\b(?:great|perfect|good|right|fine|nice|sahi hai|looks?|sounds?|that works)\b.*\border$")


def is_yes(message: str) -> bool:
    """Only a message that is nothing but consent. "yes but make it two" and "place order?" are not."""
    if re.search(r"[?？؟]", message):
        return False
    text = _bare(message)
    if text in _YES:
        return True
    shorter = re.sub(r"(?: (?:now|please|pls))+$", "", text)
    if shorter in _YES - {"ok", "okay", "sure", "ha", "han", "y"}:
        return True
    spoken = _bare(romanise(message)) if re.search(r"[\u0900-\u097F]", message) else text
    spoken = re.sub(r" +", " ", re.sub(r"(?: (?:now|please|pls))+$", "", spoken))
    # "order" or "please order" on its own starts a request; after a yes it answers the preview
    if _PRAISED_ORDER.search(spoken) and not re.search(r"\b(?:place|confirm|send|do|go|proceed|kar|bhej)\b", spoken):
        return False  # "absolutely great order" praises it; it does not say to place it
    return bool(_CONSENT.fullmatch(spoken)) and spoken not in {"order", "please order", "please please order"}


_REFERS = re.compile(
    r"(?:(?:ok|okay|alright|right|fine) )*(?:back to (?:the )?(?:food|order) )?"
    r"(?P<yes>(?:(?:yes|yeah|yep|yup|ok|okay|sure|haan(?: ji)?|i'?m sure) )(?:(?:yes|yeah|ok|okay|sure|then|i'?m sure) )*)"
    r"(?:go(?: ahead)?|go for it|do it|place|confirm|order|send)(?: (?:and )?(?:place|order|confirm))?(?: (?:it|that|this|the|my))?"
    r"(?: (?P<dish>(?!order\b|with\b)[a-z]+(?: (?!order\b|with\b)[a-z]+){0,3}))?(?: order)?"
    r"(?: (?:that )?(?:you )?(?:just )?(?:showed(?: me)?|shown(?: above)?|above))?"
    r"(?: with (?:the )?(?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten))?")


# "looks right. go ahead and order." - each part is approval or the instruction to order, and nothing else
_APPROVAL = (r"(?:yes|yeah|yep|yup|ok|okay|sure|haan(?: ji)?|ji|bilkul|chalo|perfect|great|good|fine|alright|right|correct|"
             r"(?:(?:that|this|it) )?looks (?:right|good|great|fine)|sounds good|that works|that one|that'?s the one|"
             r"(?:ab )?(?:sahi|theek|thik|ठीक) hai)")
_ORDER_NOW = re.compile(
    rf"(?:(?:{_APPROVAL}|ab|so|then|please) )*"
    r"(?:go ahead(?: and (?:order|place)(?: (?:it|that|this))?)?|"
    r"(?:order|place|confirm|send|book) (?:it|that|this|them|that one|the order|my order)|"
    r"(?:order|place|confirm) (?:those|these|the) (?P<n>\d{1,2}|one|two|three|four|five|both)|"
    r"(?:order|confirm) (?:kar do|karo|kardo|kar dijiye)|place order|confirm)"
    r"(?: (?:please|now))?")


def _clauses(message: str) -> list[str]:
    text = romanise(message) if re.search(r"[\u0900-\u097F]", message) else message
    text = text.lower().replace("\u2019", "'")
    return [c for c in (re.sub(r"\s+", " ", part).strip(" '\"") for part in re.split(r"[.,!;\u0964\u0965\n]+", text)) if c]


def asks_to_order(message: str) -> bool:
    """Every part is approval or the instruction to order, and it ends in the instruction. Any other part ("wait",
    "after payday", "he was like") leaves it unread: a list of words that turn it down could never be complete."""
    parts = _clauses(message)
    return not re.search(r"[?\uff1f]", message) and bool(parts and _ORDER_NOW.fullmatch(parts[-1])) \
        and all(_ORDER_NOW.fullmatch(c) or re.fullmatch(rf"(?:{_APPROVAL})(?: {_APPROVAL})*", c) for c in parts)


def _says_order_it(message: str, items: list) -> bool:
    """Every part is approval or the instruction, at least one is the instruction, and any number fits the order."""
    said_it = False
    for clause in _clauses(message):
        if len(items) != 1 and re.search(r"\bthat(?: |'?s the )one\b", clause):
            return False  # one of several dishes: it does not say to order the rest
        if match := _ORDER_NOW.fullmatch(clause):
            if match["n"]:
                count = 0 if match["n"] == "both" else int(match["n"]) if match["n"].isdigit() else NUMBER_WORDS[match["n"]]
                if not (match["n"] == "both" and len(items) == 2) and count != sum(q for _, q in items):
                    return False
            said_it = True
        elif not re.fullmatch(rf"(?:{_APPROVAL})(?: {_APPROVAL})*", clause):
            return False
    return said_it


def confirms_shown(message: str, items: list) -> bool:
    """Consent that names what is on screen. `items` are (name, quantity) of the waiting preview: any dish or number
    said must be in it, or it is not consent to it."""
    if re.search(r"[?？؟]", message):
        return False
    if items and _says_order_it(message, items):
        return True
    match = _REFERS.fullmatch(_bare(message))
    if not match or not items:
        return False
    if match["dish"] == "one":
        return len(items) == 1 and (items[0][1] == 1 or bool(re.search(r"\bthat one\b", message.lower())))
    if match["dish"]:
        words = set(match["dish"].split()) - {"one", "my", "please"}
        if len(items) != 1 or not words or not words <= set(re.findall(r"[a-z]+", items[0][0].lower())):
            return False
    if match["n"]:
        said = int(match["n"]) if match["n"].isdigit() else NUMBER_WORDS[match["n"]]
        return said == sum(q for _, q in items)
    return True


def is_no(message: str) -> bool:
    return _bare(message) in _NO


# --- whose words are these, and do they ask for the cart to change? -----------------------------------
_QUOTATION = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d|\u00ab[^\u00bb]*\u00bb|(?<![a-z])['\u2018][^'\u2019]{3,}['\u2019](?![a-z])", re.I)
_REPORT_CUE = re.compile(r"\b(?:said|says|say|told (?:me|us)|wrote|writes|written|reads|shout\w*|billboard|sign|poster|advert\w*|banner|message|label|"
                         r"bola|boli|bolta|bolti|kehta|kehti|kaha|likha)\b|\u0932\u093f\u0916\u093e|\u092c\u094b\u0932|\u0915\u0939|\u092c\u093f\u0932\u092c\u094b\u0930\u094d\u0921", re.I)
_QUOTED_ORDER = re.compile(r"\b(?:add|order|remove|delete|cancel|place|confirm|change|swap|replace)\b|\u091c\u094b\u0921\u093c|\u0939\u091f\u093e|\u0911\u0930\u094d\u0921\u0930", re.I)
# someone else's words without quotation marks: "my friend said add five" ("i said" and "you said" are the two talking)
_REPORTED = re.compile(r"(?<!\bi )(?<!\bi have )(?<!\byou )\b(?:said|says|told (?:me|us)|wrote|shouted|reads)\b[^.!?;]*|"
                       r"\b(?:bola|boli|kaha|kehta hai|keh raha hai|keh rahi hai)\b(?: ki\b)?[^.!?;]*", re.I)
_SUPPOSED = re.compile(r"(?:^|(?<=[.!?;] ))(?:what if|suppose|imagine|maan lo)\b[^.!?;]*\??", re.I)


def own_words(message: str) -> str:
    """The message without what it only quotes, reports or supposes. Such words are never an instruction."""
    cued = bool(_REPORT_CUE.search(_QUOTATION.sub(" ", message)))
    text = _QUOTATION.sub(lambda m: " " if cued or _QUOTED_ORDER.search(m.group(0)) else m.group(0), message)
    return re.sub(r"\s+", " ", _SUPPOSED.sub(" ", _REPORTED.sub(" ", text))).strip()


_A_NUMBER_WORD = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen)"
# an edit word only counts with something of the order after it: "make a phone call" and "loose change" edit nothing
_CART_EDIT = re.compile(
    rf"\bmake (?:it|that|this|them|those|these|(?:the|my) \w+|{_A_NUMBER_WORD}\b)(?! (?:phone )?call)|"
    r"(?<!loose )(?<!the )(?<!any )\bchange (?:it|that|this|them|the|my)\b(?! mind)|"
    r"\badd\b|\b(?:daalo|daal do|dal do)\b|\b(?:remove|delete|swap|replace)\b|\bdrop (?:it|that|the|my|one|\d)|\binstead\b|\b(?:hata\w*|nika+l\w*|badha\w*|kam kar\w*)\b|"
    r"\u091c\u094b\u0921\u093c|\u0939\u091f\u093e|\u092c\u0926\u0932")
_JUST_A_QUESTION = re.compile(r"^(?:(?:so|and|also|but|ok|okay|hey|wait) )*(?:how|what|why|which|where|when|who|do (?:you|they)|does|did|is|are|was|kya|"
                              r"can i (?:pay|call)|क्या|कैसे)\b")
_ASKS_US_TO = re.compile(r"\b(?:can|could|will|would) (?:you|we|i) (?:please )?(?:add|change|remove|swap|replace|drop|make (?:it|that|them))\b")


def asks_to_edit(message: str) -> bool:
    """The user's own words ask for something in the order to be different. Questions about food do not."""
    for sentence in re.split(r"(?<=[.!?;\u0964])\s+", own_words(message)):
        text = normalise(sentence)
        if _ASKS_US_TO.search(text) or (_CART_EDIT.search(text) and not _JUST_A_QUESTION.search(text)):
            return True
    return False


def lifts_once(message: str) -> bool:
    """"remove the limit for this order": the rule for every order comes back after it."""
    return bool(re.search(r"\b(?:this|today'?s|is) (?:order|time|baar|one)\b|\bjust (?:once|today)\b|\bonly today\b|\baaj ke liye\b", normalise(message)))


_POLITELY = r"(?:(?:please|pls|plz|kindly|ok|okay|yes|yeah|haan|and|also|then|now|no|actually|hey|just|so|aur|phir|ab|bhai|yaar|zara|instead) )*"
_EDIT_VERB = (r"(?:add|remove|delete|drop|swap|replace|change|make|put|get me|take (?:out|off|away)|take \w+ (?:\w+ )?(?:out|off)|"
              r"i(?:'ll| will) (?:have|take)|i want|(?:can|could|will|would) you (?:please )?(?:add|remove|change|swap|replace|drop|make))")
_STARTS_AS_AN_INSTRUCTION = re.compile(rf"{_POLITELY}{_EDIT_VERB}\b")
_ENDS_AS_AN_INSTRUCTION = re.compile(r"\b(?:add|remove|delete|swap|replace|change|hata|nikal|nikaal|daal|dal|jod|jor|badal|kam|badha)\w* "
                                     r"(?:do|karo|kar do|kardo|kar dijiye|dijiye|dena|kar dena|de)(?: (?:please|na|yaar|bhai))*$|"
                                     r"\b(?:daalo|dalo|hatao|nikalo|jodo|badlo)(?: (?:please|na|yaar|bhai))*$")
_NOT_NOW_OR_NOT_SURE = re.compile(r"\b(?:if|unless|when|whenever|once|agar|jab|tab|usually|always|often|sometimes|hamesha|aksar|maybe|perhaps|"
                                  r"shayad|might|should|was going to|were going to|wanted to|thinking|later|tomorrow|kal|baad)\b")


def instructs_edit(message: str) -> bool:
    """A clause that is itself an order to change the cart, now. Stricter than asks_to_edit, which only withholds a preview:
    a question, a habit ("I usually add two naan"), a condition or a report gives no permission to change anything."""
    if only_others_ask(message) or forbids_adding(message):
        return False
    if re.search(r"[?？]", message) and not _ASKS_US_TO.search(normalise(own_words(message))):
        return False
    clauses = [c.strip() for c in re.split(r"[.,;!]|\b(?:and|aur|but|lekin|par)\b", normalise(own_words(message))) if c.strip()]
    if any(_NOT_NOW_OR_NOT_SURE.search(c) for c in clauses):
        return False
    return any(_STARTS_AS_AN_INSTRUCTION.match(c) or _ENDS_AS_AN_INSTRUCTION.search(c) for c in clauses)


def only_others_ask(message: str) -> bool:
    """There is an instruction in it, but only in words quoted, reported or supposed."""
    own = own_words(message)
    return own != re.sub(r"\s+", " ", message).strip() and not (asks_to_edit(message) or _PUT_IT_IN.search(normalise(own)))


# --- what may place the order --------------------------------------------------------------------------
# An acknowledgement says the message was heard; it does not say to order, however politely or often it is said.
_ACK = (r"(?:ok(?:ay)?|k|sure|fine|good|great|nice|perfect|cool|alright|all right|right|correct|hm+|maybe|ha|han|a(?:c)?cha+|chalo|"
        r"(?:theek|thik|sahi) (?:hai|h)|(?:(?:that|this|it) )?(?:sounds?|looks?) (?:good|great|fine|right|perfect)|that works|"
        r"(?:that|this)(?:'s| is) (?:fine|good|great|perfect|right)|\u0920\u0940\u0915 (?:\u0939\u0948|hai)|\u0905\u091a\u094d\u091b\u093e|\u0913\u0915\u0947)")
_FILLER_WORDS = r"(?:now|please|pls|plz|then|so|yaar|ji|na|thanks|thank you|bhai|ab|toh|to|\u0928\u093e|\u091c\u0940)"
_ACKNOWLEDGES = re.compile(rf"(?:(?:{_ACK}|{_FILLER_WORDS}) )*{_ACK}(?: (?:{_ACK}|{_FILLER_WORDS}))*")
_QUOTED = re.compile(r"[\"\u201c\u201d\u00ab\u00bb]|(?<![a-z])['\u2018][^'\u2019]*[a-z][^'\u2019]*['\u2019](?![a-z])")


def is_acknowledgement(message: str) -> bool:
    forms = [_bare(message)]
    if re.search(r"[\u0900-\u097F]", message):
        forms.append(_bare(romanise(message)))
    return any(_ACKNOWLEDGES.fullmatch(re.sub(r" +", " ", x)) for x in forms)


def never_confirms(message: str) -> bool:
    """A question, a quotation or a bare acknowledgement places nothing, whoever reads it: code or the classifier."""
    return bool(re.search(r"[?\uff1f\u061f]", message) or _QUOTED.search(message.lower())) or is_acknowledgement(message)


def confirms_order(message: str, items: list) -> bool:
    """The one deterministic test of the user's yes to the order that is waiting."""
    return not never_confirms(message) and (is_yes(message) or confirms_shown(message, items))


def names_the_order(message: str) -> bool:
    """It says to order or confirm, so it cannot be an answer to some other question."""
    return bool(re.search(r"\b(?:place|confirm|order|mangwa\w*)\b|\u0911\u0930\u094d\u0921\u0930|\u0906\u0930\u094d\u0921\u0930|\u0915\u0928\u094d\u092b\u0930\u094d\u092e", message.lower()))


_HOLD = re.compile(r"\b(?:yet|now|later|wait|abhi|filhal|baad|hold (?:on|off))\b|\u0905\u092d\u0940|\u092c\u093e\u0926")
_HOLD_PHRASE = re.compile(r"(?:(?:no|nope|nahi) )?(?:please )?(?:(?:don'?t|do not) (?:order|place)(?: (?:it|this|anything|the order))?|"
                          r"hold (?:on|off)|(?:i'?ll|i will|i might) (?:order|place)(?: (?:it|this))?)(?: (?:just|yet|right|now|later|for|a|bit|moment))*")


def is_postponement(message: str) -> bool:
    """"not yet", "don't order now": hold the order, without giving it up."""
    text = _bare(message)
    return bool(_HOLD.search(text)) and (is_no(message) or bool(_HOLD_PHRASE.fullmatch(text)))


_CANCEL = re.compile(
    r"(?:(?:yes|ok|okay|please|pls|no|actually|hey|oh|sorry|wait|something came up|change of plans?|plans? changed) )*(?:i want to |can you |go ahead and |do )?cancel(?: (?:it|that|this|(?:(?:my|the|this|that) )?(?:last )?order(?: ord_[a-z0-9]+)?))?"
    r"(?: (?:please|pls|now))*(?: (?:because|as|since) (?:it(?: i|')s (?:late|taking too long)|plans? (?:have )?changed|i changed my mind|i ordered (?:it )?(?:twice|by mistake)|i(?: a|')m (?:not hungry|leaving|busy)))?"
    r"|(?:(?:arre|arey|please|pls|haan|acha|achha) )*(?:(?:mera|meri|woh|wo|vo|yeh|ye|is|that|my) )*order (?:ko )?(?:cancel|raddh?) "
    r"(?:kar do|karo|kardo|kar dijiye|kar dena|karna hai)(?: (?:please|na|yaar))*(?: plan (?:badal|change) (?:ho )?gaya(?: hai)?)?"
    r"|(?:(?:arre|arey|please|pls) )*(?:cancel|raddh?) (?:kar do|karo|kardo|kar dijiye) (?:(?:mera|woh|wo|vo|yeh|ye|that|my) )+order(?: plan (?:badal|change) (?:ho )?gaya(?: hai)?)?"
    r"|(?:(?:arre|arey) )?(?:(?:mera|woh|wo|vo|yeh|ye) )?order ab nahi chahiye"
    r"|(?:please )?cancel the order (?:we|i) (?:just )?placed")


def wants_cancel(message: str) -> bool:
    """True only for an instruction to cancel: not "don't cancel", not a question about cancelling."""
    if re.search(r"[?？؟]", message) and not re.match(r"\s*can you cancel", message, re.I):
        return False
    if re.fullmatch(r"\s*no cancel\W*", message, re.I):
        return False  # "no cancel" is as likely to mean "don't"
    spoken = romanise(message) if re.search(r"[\u0900-\u097F]", message) else message
    text = re.sub(r"[\s.,!?;:]+", " ", spoken.lower().replace("’", "'")).strip()
    return bool(_CANCEL.fullmatch(text))


_DONT_ADD = re.compile(
    r"\b(?:don'?t|do not|without|no need to|not) (?:\w+ )?(?:add|adding|order|ordering|buy|buying|put|putting)\b|"
    r"\b(?:add|order) nothing\b|\bnever add|\bhold off\b|\b(?:mat|na) (?:add|order|daal|dal)\w*|\b(?:add|order|daal|dal)\w* (?:mat|na|nahi)\b|\bnot (?:yet|now)\b|\bjust (?:show|browsing|browse|looking|look|tell|checking)\b|"
    r"\b(?:add|order|place)\b[^.;!?]{0,20}\b(?:mat|nahi)\b|\bnothing (?:goes?|should go|to go|gets added) (?:in|into|to)\b|"
    r"\b(?:\d{1,2}|one|two|three|four|five|ek|do|teen|chaar)\b(?:(?!,)[^.;!?]){0,25}?\b(?:nahi|nahin) (?:chahiye|chaahiye)\b|\b(?:daal|dal|laga\w*|jod)(?: do)? (?:mat|na|nahi)\b|\b(?:abhi|filhal) (?:mat|nahi)\b|\bsirf (?:dikhao|batao)\b")
# says in so many words that the cart is not to be added to: it outranks a leading "ok" or "yes". The negation
# must sit on the verb: "don't forget to add" and "without onion and add" are requests.
_VERB_HI = r"(?:add|daalo|dalo|daalna|dalna|daalein|daal do|dal do|rakho|rakhna)"
_FORBIDS_ADDING = re.compile(
    r"(?<!why )\b(?:don'?t|do not|never|no need to|without)(?: ,)?(?: under (?:any|no) circumstances(?: ,)?)?"
    r"(?: (?:yet|please|actually|just|even|go and|go ahead and|ever))* (?:add|adding|put|putting)\b|"
    r"\bno adding\b|\bnothing (?:in|to) (?:the|my) cart\b|\b(?:add|put) nothing\b|\bleave (?:my|the) cart\b|"
    r"\bkeep (?:my|the) cart (?:as (?:it )?is|unchanged|the same)\b|\bhold off on (?:adding|putting)\b|\bbina add\b|"
    rf"\b(?:mat|na) {_VERB_HI}\b|\b(?:add|daal|dal) (?:mat|na|nahi)\b|\bcart (?:mein|me) (?:\w+ )?(?:mat|nahi|na) {_VERB_HI}\b|"
    r"\bkuch (?:mat|nahi|na) (?:add|daal|dal)\w*")


_ABOUT_INGREDIENTS = re.compile(
    r"\bwhy don'?t you\b|\bna dal chahiye\b|"
    r"\b(?:don'?t|do not|without|no need to) (?:add(?:ing)?|put(?:ting)?) (?:any )?(?:extra \w+(?: \w+)?|onions?|garlic|salt|sugar|chutney|spice)\b|"
    r"\b(?:onions?|pyaz|mirch\w*|chutney|lehsun|namak|garlic)(?: bilkul)? (?:mat|na|nahi) (?:daal\w*|dal\w*|add)(?: \w+na)?\b")


def _cart_words(message: str) -> str:
    """The message without instructions about what goes into the food."""
    return _ABOUT_INGREDIENTS.sub(" ", normalise(message))


def forbids_adding(message: str) -> bool:
    return bool(_FORBIDS_ADDING.search(_cart_words(message)))


_BROWSE = re.compile(
    r"\b(?:show|see|list|view|browse)\b|\b(?:what|which)(?: \w+){0,3} (?:options?|dishes|choices|do you have|have you got|is there|are there)\b|"
    r"\boptions?\b|\bdo you have\b|\bdikhao\b|\bbatao\b|\b(?:kya|kaun se) .*\bhain?\b|\bsuggest|\brecommend|"
    r"\b(?:thinking (?:about|of)|i (?:like|love|enjoy)) ")
_ADD_REQUEST = re.compile(
    r"\b(?:add|order (?:it|that|this|me|a|an|one|two|the|from|\d)|get me|i'?ll (?:have|take)|i want|send me|chahiye|mangwa|mangao|bhej do|lagao|laga do|daal do|jod do)\b")


_PUT_IN = re.compile(r"\bput (?:it|that|this|one|them|those|these)(?: (?:one|two|three|four|\d))?"
                     r"(?: (?:in|into|on) (?:my |the )?(?:order|cart)\b| in(?= and\b| ,|$))")


_ADD_TO_CART = re.compile(r"\b(?:put|add)\b[^.;!?,]{0,40}?\b(?:cart|basket)\b|\bcart (?:mein|me)\b[^.;!?,]{0,30}?\b(?:daal|dal|add|rakh)\w*|"
                          r"^(?:(?:please|ok|so) )*add\b")
_NOT_YET_ORDERING = re.compile(r"\b(?:but |and )?(?:(?:don'?t|do not|not|without) (?:order\w*|plac\w*|check\w* ?out|buy\w*)(?: (?:it|that|yet|now|anything))*|"
                               r"(?:abhi )?order (?:abhi )?(?:mat|nahin|nahi|na)\b(?: (?:karo|karna|kar)\b)?)")


_WANTS_BILL = re.compile(r"\b(?:bill|total)\b")
_COUNTED_DISH = re.compile(r"\b(?:\d{1,2}|one|two|three|four|five|six|eight|ten|ek|do|teen|char|chaar|paanch|a plate of|an?)\b(?: \w+)? "
                           r"(?:\w+ )?(?:dosa|biryani|roll|pav|idli|vada|bhature|curry|curries|fry|brownies?|jamun|paratha|thali|rice|puri|chikki)")


_OPENS_WITH_ORDER = re.compile(r"^(?:(?:ok(?:ay)?|and|please|hi|hey|so)[ ,]+)*(?:\d{1,2}|one|two|three|four|five|six|eight|ten|ek|do|teen|char|chaar|paanch|a plate of)\b"
                               r"(?: \w+)?(?: \w+)? ?(?:dosa|biryani|roll|pav|idli|vada|bhature|curry|curries|fry|brownies?|jamun|paratha|thali|rice|puri|chikki|dabeli)")
_JUST_ASKING = re.compile(r"\b(?:tell|check\w*|how much|before|only|just|looking|would|if|options?|menu|suggest|recommend|don'?t|do not|not|nahi|nahin|mat|nothing|later)\b")
# these say how much, not "don't": "not a rupee over", "400 se upar nahi"
_A_LIMIT_PHRASE = re.compile(r"\bnot (?:a (?:single )?(?:rupee|paisa) (?:over|more)|(?:more|over|above)(?: than)?)\b|"
                             r"\bse (?:upar|zyada|jyada) (?:(?:ek )?(?:paisa|rupaya) )?(?:bhi )?(?:nahi|nahin|mat)\b|\b(?:upar|zyada|jyada) (?:bhi )?(?:nahi|nahin)\b")
# "you choose": the choice is delegated, so asking for the total is asking for the order
_YOU_CHOOSE = re.compile(r"\b(?:you|tum|aap) (?:choose|pick|decide)\b|\bkoi bhi (?:restaurant )?(?:chalega|de do)\b|\bany (?:restaurant|one|place)(?: is)? (?:fine|ok|okay)\b")


# a bill asked for a stated number of something is the order itself; a price, a rate or "what would it come to" is not
_SHOW_BILL = re.compile(r"\b(?:show(?: me)?|let me see|dikha\w*|batao|bataiye)\b[^.;!?]{0,30}\b(?:bill|total)\b|"
                        r"\b(?:bill|total)\b[^.;!?]{0,12}\b(?:dikha\w*|batao|bataiye|show)\b|\b(?:and|aur|,) ?(?:the )?(?:total|bill)\b|"
                        r"\bshow (?:me )?what it comes to\b")
_A_NUMBER = re.compile(r"\b(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|ek|teen|chaar|char|paanch|aath) "
                       r"(?:plates?|portions?)\b|\b(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch|aath) "
                       r"(?:\w+ ){0,2}?(?:dosa|biryani|roll|pav|idli|vada|bhature|curry|curries|fry|brownies?|jamun|paratha|thali|rice|puri|"
                       r"chikki|dabeli|noodles|manchurian|custard|masala|makhani|bhaji|chaat|naan|upma|khichdi|salad|chicken|paneer)s?\b")
_ASKS_PRICE = re.compile(r"\b(?:how much|price|cost|rate|keemat|kitn[aei]|check\w*|tell me|before i|whether)\b|\bka (?:total|bill)\b|"
                         r"^(?:and |ok )?(?:the )?(?:total|bill) (?:for|of)\b|[?？]")


def asks_for_a_bill_of(text: str) -> bool:
    plain = _A_LIMIT_PHRASE.sub(" ", text)
    return bool(_SHOW_BILL.search(text) and _A_NUMBER.search(text)) and not _ASKS_PRICE.search(plain) \
        and not re.search(r"\b(?:don'?t|do not|not|nahi|nahin|mat|nothing|options?|menu|suggest|recommend|would|if|later|only looking|just looking|kya)\b|"
                          r"\bbefore (?:i )?(?:add|decid)|\bfits? (?:in|into|within|my)\b|\b(?:in|within) my budget\b|^(?:can|could|will|does|do|is|are)\b", plain)


def only_looking(message: str) -> bool:
    """The user wants to see, not to change the cart. An explicit "don't add" always wins; otherwise a request
    to add outranks words like "show"."""
    text = _cart_words(message)
    if (_ADD_TO_CART.search(text) or _ADD_COUNT.search(text)) and not _FORBIDS_ADDING.search(text):
        text = _NOT_YET_ORDERING.sub(" ", text)  # "add it but don't order yet": only the ordering is refused
    if _DONT_ADD.search(text) or _FORBIDS_ADDING.search(text):
        return True
    if orders_and_asks_total(text):
        return False
    # "let's say one millet khichdi" is the choice; what follows it is what to show
    if re.match(r"(?:(?:ok|okay|so|then) )*let'?s (?:say|go with) (?:a|an|one|two|three|four|\d)\b", text) and not re.search(r"[?？]", message):
        return False
    if _SETS_A_NUMBER.search(text) and not re.search(r"[?？]|\b(?:how much|kitn\w*|if|agar|later|kal)\b", text):
        return False
    # "do plate kar do, phir se total dikhao" changes the number; the total is what to show afterwards
    if re.search(r"\b(?:\d|one|two|three|four|five|ek|do|teen|char|chaar|paanch) (?:plates?|portions?) (?:kar do|kardo|kar dijiye)\b", text) \
            and not re.search(r"[?？]", message) \
            and not re.search(r"\b(?:kitn\w*|price|cost|kaha|bol\w*|baad|later|kal|agar|if)\b", text):  # asked, reported or put off
        return False
    # only when the message opens with the order itself ("two dabeli ..., show the bill"), never for a question about a price
    if (_OPENS_WITH_ORDER.search(text) or re.search(r"^(?:ok(?:ay)? |and |please )*make (?:it|that|them|the \w+)\b", text)) \
            and _WANTS_BILL.search(text) and not _JUST_ASKING.search(_A_LIMIT_PHRASE.sub(" ", text)) and not re.search(r"[?？]", text):
        return False
    if _YOU_CHOOSE.search(text) and _WANTS_BILL.search(text) and not is_price_question(text) \
            and not _JUST_ASKING.search(_A_LIMIT_PHRASE.sub(" ", text)) and not re.search(r"[?？]", text):
        return False
    if asks_for_a_bill_of(text):
        return False
    if re.search(r"\b(?:\d|one|two|three|four|five) [a-z]+(?: [a-z]+){0,3} instead\b", text) and not re.search(r"[?？]", message) and not _BROWSE.search(text):
        return False  # "two schezwan fried rice instead, and tell me the total"
    put = _PUT_IN.search(text)
    if put and re.search(r"\b(?:whether|before|should|later)\b", text):  # weighing it up, not asking for it
        return True
    return bool(_BROWSE.search(text)) and not (_ADD_REQUEST.search(text) or put)
