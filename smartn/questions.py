"""Curated question bank and deck definitions for SmartN.

Supports question types:
- true_false: 10 items where each item is factually True or False for the given prompt.
- order: 10 items to arrange in chronological, hierarchical, or spatial sequence (1 to 10).
- number: 10 items with numerical or year answers.
- match: 10 items matching to 3-4 categorized groups.
"""

from typing import Any

from smartn.deck_i18n import localize_deck
from smartn.decks.digitized_historia import QUESTIONS as DIGITIZED_HISTORIA_DECK
from smartn.decks.digitized_internetkulture import QUESTIONS as DIGITIZED_INTERNETKULTURE_DECK
from smartn.decks.digitized_kysymykset import QUESTIONS as DIGITIZED_KYSYMYKSET_DECK
from smartn.decks.digitized_luonto import QUESTIONS as DIGITIZED_LUONTO_DECK
from smartn.decks.digitized_sciencefi import QUESTIONS as DIGITIZED_SCIENCEFI_DECK
from smartn.decks.food import QUESTIONS as FOOD_DECK
from smartn.decks.geo import QUESTIONS as GEO_DECK
from smartn.decks.history import QUESTIONS as HISTORY_DECK
from smartn.decks.media import QUESTIONS as MEDIA_DECK
from smartn.decks.science import QUESTIONS as SCIENCE_DECK
from smartn.decks.sports import QUESTIONS as SPORTS_DECK

SEED_QUESTIONS: list[dict[str, Any]] = [
    # --- GEOGRAPHY ---
    {
        "id": "sn_geo_001",
        "pack": "geo",
        "prompt": "Which of these countries border Germany?",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "France",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["france", "franca", "francia"],
                "explanation": "Shares a 451 km western border with Germany.",
            },
            {
                "slot": 2,
                "label": "Italy",
                "value": "No",
                "is_correct": False,
                "aliases": ["italy", "italia"],
                "explanation": "Separated from Germany by Switzerland and Austria.",
            },
            {
                "slot": 3,
                "label": "Poland",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["poland", "polonia"],
                "explanation": "Shares a 467 km eastern border along the Oder-Neisse line.",
            },
            {
                "slot": 4,
                "label": "Spain",
                "value": "No",
                "is_correct": False,
                "aliases": ["spain", "espanha", "espana"],
                "explanation": "Located in southwestern Europe, separated by France.",
            },
            {
                "slot": 5,
                "label": "Denmark",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["denmark", "dinamarca"],
                "explanation": "Shares Germany's only northern land border (68 km).",
            },
            {
                "slot": 6,
                "label": "Austria",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["austria"],
                "explanation": "Shares an 815 km southern border along the Alps.",
            },
            {
                "slot": 7,
                "label": "Slovakia",
                "value": "No",
                "is_correct": False,
                "aliases": ["slovakia", "eslovaquia"],
                "explanation": "Separated from Germany by Czechia and Austria.",
            },
            {
                "slot": 8,
                "label": "Netherlands",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["netherlands", "holland", "holanda", "paises baixos"],
                "explanation": "Shares a 575 km northwestern border.",
            },
            {
                "slot": 9,
                "label": "Switzerland",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["switzerland", "suica", "suiza"],
                "explanation": "Shares a 316 km southern border including Lake Constance.",
            },
            {
                "slot": 10,
                "label": "Hungary",
                "value": "No",
                "is_correct": False,
                "aliases": ["hungary", "hungria"],
                "explanation": "Separated from Germany by Austria.",
            },
        ],
    },
    {
        "id": "sn_geo_002",
        "pack": "geo",
        "prompt": "Capital cities starting with the letter 'B'",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Berlin (Germany)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["berlin", "berlim"],
                "explanation": "Capital and largest city of Germany.",
            },
            {
                "slot": 2,
                "label": "Barcelona (Spain)",
                "value": "No",
                "is_correct": False,
                "aliases": ["barcelona"],
                "explanation": "Capital of Catalonia, but Madrid is Spain's national capital.",
            },
            {
                "slot": 3,
                "label": "Bangkok (Thailand)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["bangkok", "banguecoque"],
                "explanation": "Capital of Thailand.",
            },
            {
                "slot": 4,
                "label": "Belfast (Northern Ireland)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["belfast"],
                "explanation": "Capital city of Northern Ireland.",
            },
            {
                "slot": 5,
                "label": "Bogotá (Colombia)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["bogota"],
                "explanation": "Capital of Colombia.",
            },
            {
                "slot": 6,
                "label": "Bordeaux (France)",
                "value": "No",
                "is_correct": False,
                "aliases": ["bordeaux", "bordéus"],
                "explanation": "Major French wine hub, but Paris is France's capital.",
            },
            {
                "slot": 7,
                "label": "Brussels (Belgium)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["brussels", "bruxelas", "bruselas"],
                "explanation": "Capital of Belgium and seat of the European Union.",
            },
            {
                "slot": 8,
                "label": "Budapest (Hungary)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["budapest", "budapeste"],
                "explanation": "Capital of Hungary along the Danube River.",
            },
            {
                "slot": 9,
                "label": "Brisbane (Australia)",
                "value": "No",
                "is_correct": False,
                "aliases": ["brisbane"],
                "explanation": "Capital of Queensland, but Canberra is Australia's national capital.",
            },
            {
                "slot": 10,
                "label": "Bern (Switzerland)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["bern", "berna"],
                "explanation": "De facto federal capital of Switzerland.",
            },
        ],
    },
    {
        "id": "sn_geo_003",
        "pack": "geo",
        "prompt": "Countries located entirely in the Southern Hemisphere",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Australia",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["australia"],
                "explanation": "Completely south of the Equator.",
            },
            {
                "slot": 2,
                "label": "Brazil",
                "value": "No",
                "is_correct": False,
                "aliases": ["brazil", "brasil"],
                "explanation": "The Equator runs across northern Brazil (Macapá).",
            },
            {
                "slot": 3,
                "label": "New Zealand",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["new zealand", "nova zelandia"],
                "explanation": "Entirely situated in the south Pacific.",
            },
            {
                "slot": 4,
                "label": "Argentina",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["argentina"],
                "explanation": "Entirely in the Southern Hemisphere.",
            },
            {
                "slot": 5,
                "label": "Kenya",
                "value": "No",
                "is_correct": False,
                "aliases": ["kenya", "quenia"],
                "explanation": "The Equator passes directly through Kenya.",
            },
            {
                "slot": 6,
                "label": "South Africa",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["south africa", "africa do sul"],
                "explanation": "Located at the southern tip of the African continent.",
            },
            {
                "slot": 7,
                "label": "Ecuador",
                "value": "No",
                "is_correct": False,
                "aliases": ["ecuador", "quador"],
                "explanation": "Named after the Equator, straddles both hemispheres.",
            },
            {
                "slot": 8,
                "label": "Madagascar",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["madagascar"],
                "explanation": "Island off southeastern Africa, fully south.",
            },
            {
                "slot": 9,
                "label": "Colombia",
                "value": "No",
                "is_correct": False,
                "aliases": ["colombia"],
                "explanation": "Straddles the Equator; the majority is in the Northern Hemisphere.",
            },
            {
                "slot": 10,
                "label": "Chile",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["chile"],
                "explanation": "Long ribbon of land entirely in the Southern Hemisphere.",
            },
        ],
    },
    {
        "id": "sn_geo_004",
        "pack": "geo",
        "prompt": "World's longest rivers: Order by length (1 = Longest)",
        "type": "order",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Nile River",
                "value": "1",
                "is_correct": True,
                "aliases": ["nile", "nilo", "1"],
                "explanation": "#1: ~6,650 km across northeastern Africa.",
            },
            {
                "slot": 2,
                "label": "Amazon River",
                "value": "2",
                "is_correct": True,
                "aliases": ["amazon", "amazonas", "2"],
                "explanation": "#2: ~6,400 km (or longer by some measurements) in South America.",
            },
            {
                "slot": 3,
                "label": "Yangtze River",
                "value": "3",
                "is_correct": True,
                "aliases": ["yangtze", "ianquice", "3"],
                "explanation": "#3: ~6,300 km in China, longest in Asia.",
            },
            {
                "slot": 4,
                "label": "Mississippi-Missouri",
                "value": "4",
                "is_correct": True,
                "aliases": ["mississippi", "mississipi", "4"],
                "explanation": "#4: ~6,275 km in North America.",
            },
            {
                "slot": 5,
                "label": "Yenisei River",
                "value": "5",
                "is_correct": True,
                "aliases": ["yenisei", "ienissei", "5"],
                "explanation": "#5: ~5,539 km in Russia/Mongolia.",
            },
            {
                "slot": 6,
                "label": "Yellow River (Huang He)",
                "value": "6",
                "is_correct": True,
                "aliases": ["yellow", "amarelo", "huang he", "6"],
                "explanation": "#6: ~5,464 km in China.",
            },
            {
                "slot": 7,
                "label": "Ob-Irtysh River",
                "value": "7",
                "is_correct": True,
                "aliases": ["ob", "irtysh", "7"],
                "explanation": "#7: ~5,410 km in Russia/Kazakhstan.",
            },
            {
                "slot": 8,
                "label": "Paraná River",
                "value": "8",
                "is_correct": True,
                "aliases": ["parana", "8"],
                "explanation": "#8: ~4,880 km in South America.",
            },
            {
                "slot": 9,
                "label": "Congo River",
                "value": "9",
                "is_correct": True,
                "aliases": ["congo", "9"],
                "explanation": "#9: ~4,700 km in Central Africa, deepest river on Earth.",
            },
            {
                "slot": 10,
                "label": "Amur River",
                "value": "10",
                "is_correct": True,
                "aliases": ["amur", "10"],
                "explanation": "#10: ~4,444 km along Russia-China border.",
            },
        ],
    },
    # --- CINEMA & POP CULTURE ---
    {
        "id": "sn_media_001",
        "pack": "media",
        "prompt": "Films directed by Christopher Nolan",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Inception (2010)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["inception", "a origem"],
                "explanation": "Directed and written by Christopher Nolan.",
            },
            {
                "slot": 2,
                "label": "Shutter Island (2010)",
                "value": "No",
                "is_correct": False,
                "aliases": ["shutter island", "ilha do medo"],
                "explanation": "Directed by Martin Scorsese.",
            },
            {
                "slot": 3,
                "label": "Interstellar (2014)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["interstellar", "interestelar"],
                "explanation": "Directed by Christopher Nolan.",
            },
            {
                "slot": 4,
                "label": "The Prestige (2006)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["the prestige", "o grande truque"],
                "explanation": "Directed by Christopher Nolan, starring Christian Bale & Hugh Jackman.",
            },
            {
                "slot": 5,
                "label": "Fight Club (1999)",
                "value": "No",
                "is_correct": False,
                "aliases": ["fight club", "clube da luta"],
                "explanation": "Directed by David Fincher.",
            },
            {
                "slot": 6,
                "label": "Oppenheimer (2023)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["oppenheimer"],
                "explanation": "Won Nolan the Best Director Oscar in 2024.",
            },
            {
                "slot": 7,
                "label": "Memento (2000)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["memento", "amnesia"],
                "explanation": "Nolan's breakthrough reverse-chronology thriller.",
            },
            {
                "slot": 8,
                "label": "The Matrix (1999)",
                "value": "No",
                "is_correct": False,
                "aliases": ["matrix", "the matrix"],
                "explanation": "Directed by the Wachowskis.",
            },
            {
                "slot": 9,
                "label": "Dunkirk (2017)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["dunkirk", "dunquerque"],
                "explanation": "Directed by Christopher Nolan.",
            },
            {
                "slot": 10,
                "label": "Blade Runner 2049 (2017)",
                "value": "No",
                "is_correct": False,
                "aliases": ["blade runner", "blade runner 2049"],
                "explanation": "Directed by Denis Villeneuve.",
            },
        ],
    },
    {
        "id": "sn_media_002",
        "pack": "media",
        "prompt": "Animated Disney & Pixar films: Release decade",
        "type": "match",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Toy Story",
                "value": "1990s",
                "is_correct": True,
                "aliases": ["toy story", "1995", "90s"],
                "explanation": "Released in 1995.",
            },
            {
                "slot": 2,
                "label": "The Lion King",
                "value": "1990s",
                "is_correct": True,
                "aliases": ["lion king", "rei leao", "1994", "90s"],
                "explanation": "Released in 1994.",
            },
            {
                "slot": 3,
                "label": "Finding Nemo",
                "value": "2000s",
                "is_correct": True,
                "aliases": ["finding nemo", "procurando nemo", "2003", "00s"],
                "explanation": "Released in 2003.",
            },
            {
                "slot": 4,
                "label": "Frozen",
                "value": "2010s",
                "is_correct": True,
                "aliases": ["frozen", "2013", "10s"],
                "explanation": "Released in 2013.",
            },
            {
                "slot": 5,
                "label": "Aladdin",
                "value": "1990s",
                "is_correct": True,
                "aliases": ["aladdin", "1992", "90s"],
                "explanation": "Released in 1992.",
            },
            {
                "slot": 6,
                "label": "Ratatouille",
                "value": "2000s",
                "is_correct": True,
                "aliases": ["ratatouille", "2007", "00s"],
                "explanation": "Released in 2007.",
            },
            {
                "slot": 7,
                "label": "Encanto",
                "value": "2020s",
                "is_correct": True,
                "aliases": ["encanto", "2021", "20s"],
                "explanation": "Released in 2021.",
            },
            {
                "slot": 8,
                "label": "WALL-E",
                "value": "2000s",
                "is_correct": True,
                "aliases": ["walle", "wall-e", "2008", "00s"],
                "explanation": "Released in 2008.",
            },
            {
                "slot": 9,
                "label": "Moana",
                "value": "2010s",
                "is_correct": True,
                "aliases": ["moana", "vaiana", "2016", "10s"],
                "explanation": "Released in 2016.",
            },
            {
                "slot": 10,
                "label": "Coco",
                "value": "2010s",
                "is_correct": True,
                "aliases": ["coco", "viva", "2017", "10s"],
                "explanation": "Released in 2017.",
            },
        ],
    },
    {
        "id": "sn_media_003",
        "pack": "media",
        "prompt": "Actors who officially portrayed James Bond in Eon Productions films",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Sean Connery",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["sean connery", "connery"],
                "explanation": "First official Bond (Dr. No, 1962).",
            },
            {
                "slot": 2,
                "label": "Pierce Brosnan",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["pierce brosnan", "brosnan"],
                "explanation": "Bond from GoldenEye (1995) to Die Another Day (2002).",
            },
            {
                "slot": 3,
                "label": "Clint Eastwood",
                "value": "No",
                "is_correct": False,
                "aliases": ["clint eastwood", "eastwood"],
                "explanation": "Turned down the role after Sean Connery left.",
            },
            {
                "slot": 4,
                "label": "Daniel Craig",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["daniel craig", "craig"],
                "explanation": "Bond from Casino Royale (2006) to No Time to Die (2021).",
            },
            {
                "slot": 5,
                "label": "Roger Moore",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["roger moore", "moore"],
                "explanation": "Starred as Bond in 7 films (1973–1985).",
            },
            {
                "slot": 6,
                "label": "George Clooney",
                "value": "No",
                "is_correct": False,
                "aliases": ["george clooney", "clooney"],
                "explanation": "Never played 007.",
            },
            {
                "slot": 7,
                "label": "Timothy Dalton",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["timothy dalton", "dalton"],
                "explanation": "Starred in The Living Daylights and Licence to Kill.",
            },
            {
                "slot": 8,
                "label": "George Lazenby",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["george lazenby", "lazenby"],
                "explanation": "Starred in On Her Majesty's Secret Service (1969).",
            },
            {
                "slot": 9,
                "label": "Liam Neeson",
                "value": "No",
                "is_correct": False,
                "aliases": ["liam neeson", "neeson"],
                "explanation": "Considered for GoldenEye but never took the role.",
            },
            {
                "slot": 10,
                "label": "Michael Caine",
                "value": "No",
                "is_correct": False,
                "aliases": ["michael caine", "caine"],
                "explanation": "Played spy Harry Palmer, but never James Bond.",
            },
        ],
    },
    # --- SCIENCE & NATURE ---
    {
        "id": "sn_sci_001",
        "pack": "science",
        "prompt": "Planets in our Solar System: Order from closest to Sun (1 = Closest)",
        "type": "order",
        "n": 8,
        "items": [
            {
                "slot": 1,
                "label": "Mercury",
                "value": "1",
                "is_correct": True,
                "aliases": ["mercury", "mercurio", "1"],
                "explanation": "#1: Closest planet to the Sun.",
            },
            {
                "slot": 2,
                "label": "Venus",
                "value": "2",
                "is_correct": True,
                "aliases": ["venus", "2"],
                "explanation": "#2: Second planet, hottest surface.",
            },
            {
                "slot": 3,
                "label": "Earth",
                "value": "3",
                "is_correct": True,
                "aliases": ["earth", "terra", "3"],
                "explanation": "#3: Third planet, our home.",
            },
            {
                "slot": 4,
                "label": "Mars",
                "value": "4",
                "is_correct": True,
                "aliases": ["mars", "marte", "4"],
                "explanation": "#4: Fourth planet, the Red Planet.",
            },
            {
                "slot": 5,
                "label": "Jupiter",
                "value": "5",
                "is_correct": True,
                "aliases": ["jupiter", "5"],
                "explanation": "#5: Fifth planet, largest gas giant.",
            },
            {
                "slot": 6,
                "label": "Saturn",
                "value": "6",
                "is_correct": True,
                "aliases": ["saturn", "saturno", "6"],
                "explanation": "#6: Sixth planet, famous rings.",
            },
            {
                "slot": 7,
                "label": "Uranus",
                "value": "7",
                "is_correct": True,
                "aliases": ["uranus", "urano", "7"],
                "explanation": "#7: Seventh planet, ice giant rotating on its side.",
            },
            {
                "slot": 8,
                "label": "Neptune",
                "value": "8",
                "is_correct": True,
                "aliases": ["neptune", "netuno", "8"],
                "explanation": "#8: Eighth planet, farthest known major planet.",
            },
        ],
    },
    {
        "id": "sn_sci_002",
        "pack": "science",
        "prompt": "Mammals that lay eggs (Monotremes) vs give live birth",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Platypus",
                "value": "Yes (Lays Eggs)",
                "is_correct": True,
                "aliases": ["platypus", "ornitorrinco"],
                "explanation": "Monotreme endemic to eastern Australia.",
            },
            {
                "slot": 2,
                "label": "Kangaroo",
                "value": "No (Live Birth)",
                "is_correct": False,
                "aliases": ["kangaroo", "canguru"],
                "explanation": "Marsupial; gives live birth to tiny joeys.",
            },
            {
                "slot": 3,
                "label": "Short-beaked Echidna",
                "value": "Yes (Lays Eggs)",
                "is_correct": True,
                "aliases": ["echidna", "equidna"],
                "explanation": "One of only 5 living monotreme species.",
            },
            {
                "slot": 4,
                "label": "Koala",
                "value": "No (Live Birth)",
                "is_correct": False,
                "aliases": ["koala"],
                "explanation": "Marsupial; gives live birth.",
            },
            {
                "slot": 5,
                "label": "Western Long-beaked Echidna",
                "value": "Yes (Lays Eggs)",
                "is_correct": True,
                "aliases": ["long-beaked echidna", "equidna de bico longo"],
                "explanation": "Monotreme found in New Guinea.",
            },
            {
                "slot": 6,
                "label": "Bat",
                "value": "No (Live Birth)",
                "is_correct": False,
                "aliases": ["bat", "morcego"],
                "explanation": "Placental mammal; gives live birth.",
            },
            {
                "slot": 7,
                "label": "Eastern Long-beaked Echidna",
                "value": "Yes (Lays Eggs)",
                "is_correct": True,
                "aliases": ["eastern echidna"],
                "explanation": "Monotreme found in New Guinea.",
            },
            {
                "slot": 8,
                "label": "Opossum",
                "value": "No (Live Birth)",
                "is_correct": False,
                "aliases": ["opossum", "gambá"],
                "explanation": "Marsupial; gives live birth.",
            },
            {
                "slot": 9,
                "label": "Sir David's Long-beaked Echidna",
                "value": "Yes (Lays Eggs)",
                "is_correct": True,
                "aliases": ["attenborough echidna"],
                "explanation": "Critically endangered monotreme of the Cyclops Mountains.",
            },
            {
                "slot": 10,
                "label": "Dolphin",
                "value": "No (Live Birth)",
                "is_correct": False,
                "aliases": ["dolphin", "golfinho"],
                "explanation": "Aquatic placental mammal; gives live birth tail-first.",
            },
        ],
    },
    {
        "id": "sn_sci_003",
        "pack": "science",
        "prompt": "Chemical elements named after famous scientists",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Einsteinium (Es)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["einsteinium", "einstenio"],
                "explanation": "Named after Albert Einstein.",
            },
            {
                "slot": 2,
                "label": "Curium (Cm)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["curium", "curio"],
                "explanation": "Named after Marie and Pierre Curie.",
            },
            {
                "slot": 3,
                "label": "Titanium (Ti)",
                "value": "No",
                "is_correct": False,
                "aliases": ["titanium", "titanio"],
                "explanation": "Named after the Titans of Greek mythology.",
            },
            {
                "slot": 4,
                "label": "Nobelium (No)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["nobelium", "nobelio"],
                "explanation": "Named after Alfred Nobel.",
            },
            {
                "slot": 5,
                "label": "Plutonium (Pu)",
                "value": "No",
                "is_correct": False,
                "aliases": ["plutonium", "plutonio"],
                "explanation": "Named after the dwarf planet Pluto.",
            },
            {
                "slot": 6,
                "label": "Mendelevium (Md)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["mendelevium", "mendelevio"],
                "explanation": "Named after Dmitri Mendeleev, father of the Periodic Table.",
            },
            {
                "slot": 7,
                "label": "Bohrium (Bh)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["bohrium", "bohrio"],
                "explanation": "Named after Danish physicist Niels Bohr.",
            },
            {
                "slot": 8,
                "label": "Helium (He)",
                "value": "No",
                "is_correct": False,
                "aliases": ["helium", "helio"],
                "explanation": "Named after Helios, the Greek god of the Sun.",
            },
            {
                "slot": 9,
                "label": "Fermium (Fm)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["fermium", "fermio"],
                "explanation": "Named after Italian-American physicist Enrico Fermi.",
            },
            {
                "slot": 10,
                "label": "Rutherfordium (Rf)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["rutherfordium", "rutherfordio"],
                "explanation": "Named after Ernest Rutherford, father of nuclear physics.",
            },
        ],
    },
    # --- HISTORY ---
    {
        "id": "sn_hist_001",
        "pack": "history",
        "prompt": "Major historical events: Century in which they occurred",
        "type": "match",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Columbus reaches the Americas",
                "value": "15th Century",
                "is_correct": True,
                "aliases": ["1492", "15th", "15"],
                "explanation": "1492 (15th century).",
            },
            {
                "slot": 2,
                "label": "French Revolution begins",
                "value": "18th Century",
                "is_correct": True,
                "aliases": ["1789", "18th", "18"],
                "explanation": "1789 (18th century).",
            },
            {
                "slot": 3,
                "label": "Fall of Constantinople",
                "value": "15th Century",
                "is_correct": True,
                "aliases": ["1453", "15th", "15"],
                "explanation": "1453 (15th century).",
            },
            {
                "slot": 4,
                "label": "Apollo 11 Moon Landing",
                "value": "20th Century",
                "is_correct": True,
                "aliases": ["1969", "20th", "20"],
                "explanation": "1969 (20th century).",
            },
            {
                "slot": 5,
                "label": "Battle of Waterloo",
                "value": "19th Century",
                "is_correct": True,
                "aliases": ["1815", "19th", "19"],
                "explanation": "1815 (19th century).",
            },
            {
                "slot": 6,
                "label": "American Declaration of Independence",
                "value": "18th Century",
                "is_correct": True,
                "aliases": ["1776", "18th", "18"],
                "explanation": "1776 (18th century).",
            },
            {
                "slot": 7,
                "label": "Gutenberg prints the 42-line Bible",
                "value": "15th Century",
                "is_correct": True,
                "aliases": ["1455", "15th", "15"],
                "explanation": "circa 1455 (15th century).",
            },
            {
                "slot": 8,
                "label": "First World War starts",
                "value": "20th Century",
                "is_correct": True,
                "aliases": ["1914", "20th", "20"],
                "explanation": "1914 (20th century).",
            },
            {
                "slot": 9,
                "label": "Sinking of the Titanic",
                "value": "20th Century",
                "is_correct": True,
                "aliases": ["1912", "20th", "20"],
                "explanation": "1912 (20th century).",
            },
            {
                "slot": 10,
                "label": "Publication of Darwin's Origin of Species",
                "value": "19th Century",
                "is_correct": True,
                "aliases": ["1859", "19th", "19"],
                "explanation": "1859 (19th century).",
            },
        ],
    },
    {
        "id": "sn_hist_002",
        "pack": "history",
        "prompt": "Wonders of the Ancient World: Did they really have a documented location?",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Great Pyramid of Giza (Egypt)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["giza", "pyramid", "piramide"],
                "explanation": "Only ancient wonder still standing.",
            },
            {
                "slot": 2,
                "label": "Hanging Gardens of Babylon",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["babylon", "jardins suspensos"],
                "explanation": "Traditional ancient wonder (reputed location near Hillah, Iraq).",
            },
            {
                "slot": 3,
                "label": "Colossus of Rhodes (Greece)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["rhodes", "colosso de rodes"],
                "explanation": "Stood at the harbor of Rhodes.",
            },
            {
                "slot": 4,
                "label": "Tower of Babel",
                "value": "No",
                "is_correct": False,
                "aliases": ["babel", "torre de babel"],
                "explanation": "Biblical/mythological structure, not on the classic Seven Wonders list.",
            },
            {
                "slot": 5,
                "label": "Lighthouse of Alexandria (Egypt)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["alexandria", "farol de alexandria"],
                "explanation": "Pharos of Alexandria stood until medieval earthquakes.",
            },
            {
                "slot": 6,
                "label": "Statue of Zeus at Olympia (Greece)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["zeus", "estatua de zeus"],
                "explanation": "Chryselephantine statue carved by Phidias.",
            },
            {
                "slot": 7,
                "label": "Colosseum of Rome (Italy)",
                "value": "No",
                "is_correct": False,
                "aliases": ["colosseum", "coliseu"],
                "explanation": "Roman marvel, but not on the Hellenistic Seven Ancient Wonders list.",
            },
            {
                "slot": 8,
                "label": "Temple of Artemis at Ephesus (Turkey)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["artemis", "ephesus", "efeso"],
                "explanation": "Greek temple rebuilt three times in Ephesus.",
            },
            {
                "slot": 9,
                "label": "Mausoleum at Halicarnassus (Turkey)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["mausoleum", "halicarnassus"],
                "explanation": "Tomb built for Mausolus in Bodrum, Turkey.",
            },
            {
                "slot": 10,
                "label": "Great Wall of China",
                "value": "No",
                "is_correct": False,
                "aliases": ["great wall", "muralha da china"],
                "explanation": "Medieval/ancient marvel of Asia, not on the Greek Seven Wonders list.",
            },
        ],
    },
    # --- FOOD & CULINARY ---
    {
        "id": "sn_food_001",
        "pack": "food",
        "prompt": "Ingredients in traditional Italian Carbonara",
        "type": "true_false",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Guanciale (or Pancetta)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["guanciale", "pancetta"],
                "explanation": "Essential cured pork jowl.",
            },
            {
                "slot": 2,
                "label": "Heavy Cream / Double Cream",
                "value": "No",
                "is_correct": False,
                "aliases": ["cream", "creme de leite", "natas"],
                "explanation": "Traditional Roman carbonara NEVER uses cream.",
            },
            {
                "slot": 3,
                "label": "Eggs (Yolks and/or Whole)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["egg", "eggs", "ovos"],
                "explanation": "Emulsified with hot pasta water to form the silky sauce.",
            },
            {
                "slot": 4,
                "label": "Pecorino Romano Cheese",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["pecorino", "queijo pecorino"],
                "explanation": "Sharp sheep's milk cheese authentic to Rome.",
            },
            {
                "slot": 5,
                "label": "Garlic",
                "value": "No",
                "is_correct": False,
                "aliases": ["garlic", "alho"],
                "explanation": "Not included in classic Roman carbonara recipes.",
            },
            {
                "slot": 6,
                "label": "Black Pepper",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["black pepper", "pimenta preta"],
                "explanation": "Freshly cracked black pepper is fundamental.",
            },
            {
                "slot": 7,
                "label": "Mushrooms",
                "value": "No",
                "is_correct": False,
                "aliases": ["mushrooms", "cogumelos"],
                "explanation": "Never part of authentic carbonara.",
            },
            {
                "slot": 8,
                "label": "Pasta (Spaghetti or Rigatoni)",
                "value": "Yes",
                "is_correct": True,
                "aliases": ["pasta", "spaghetti", "rigatoni"],
                "explanation": "Standard vehicle for the sauce.",
            },
            {
                "slot": 9,
                "label": "Green Peas",
                "value": "No",
                "is_correct": False,
                "aliases": ["peas", "ervilhas"],
                "explanation": "Americanized variation, strictly excluded in Italy.",
            },
            {
                "slot": 10,
                "label": "White Wine",
                "value": "No",
                "is_correct": False,
                "aliases": ["wine", "vinho"],
                "explanation": "Excluded from authentic Roman carbonara.",
            },
        ],
    },
    # --- SPORTS ---
    {
        "id": "sn_sports_001",
        "pack": "sports",
        "prompt": "Number of players on the field / court per team during active play",
        "type": "match",
        "n": 10,
        "items": [
            {
                "slot": 1,
                "label": "Association Football (Soccer)",
                "value": "11",
                "is_correct": True,
                "aliases": ["soccer", "futebol", "11"],
                "explanation": "11 players (including goalkeeper).",
            },
            {
                "slot": 2,
                "label": "Basketball",
                "value": "5",
                "is_correct": True,
                "aliases": ["basketball", "basquete", "5"],
                "explanation": "5 active players per team on court.",
            },
            {
                "slot": 3,
                "label": "Ice Hockey",
                "value": "6",
                "is_correct": True,
                "aliases": ["hockey", "hoquei", "6"],
                "explanation": "6 skaters (5 outfield + 1 goalie) at even strength.",
            },
            {
                "slot": 4,
                "label": "Volleyball (Indoor)",
                "value": "6",
                "is_correct": True,
                "aliases": ["volleyball", "volei", "6"],
                "explanation": "6 players per side on court.",
            },
            {
                "slot": 5,
                "label": "Baseball (Defensive Fielders)",
                "value": "9",
                "is_correct": True,
                "aliases": ["baseball", "beisebol", "9"],
                "explanation": "9 defensive positions on the field.",
            },
            {
                "slot": 6,
                "label": "Rugby Union",
                "value": "15",
                "is_correct": True,
                "aliases": ["rugby", "rugbi", "15"],
                "explanation": "15 players per team in Rugby Union.",
            },
            {
                "slot": 7,
                "label": "Rugby League",
                "value": "13",
                "is_correct": True,
                "aliases": ["rugby league", "13"],
                "explanation": "13 players per team in Rugby League.",
            },
            {
                "slot": 8,
                "label": "Water Polo",
                "value": "7",
                "is_correct": True,
                "aliases": ["water polo", "polo aquatico", "7"],
                "explanation": "7 players (6 fielders + 1 goalie).",
            },
            {
                "slot": 9,
                "label": "Handball",
                "value": "7",
                "is_correct": True,
                "aliases": ["handball", "handebol", "7"],
                "explanation": "7 players (6 court players + 1 goalie).",
            },
            {
                "slot": 10,
                "label": "Curling",
                "value": "4",
                "is_correct": True,
                "aliases": ["curling", "4"],
                "explanation": "4 players per team (Lead, Second, Third/Vice, Skip).",
            },
        ],
    },
]

SMARTN_QUESTIONS: list[dict[str, Any]] = [
    *SEED_QUESTIONS,
    *GEO_DECK,
    *SCIENCE_DECK,
    *MEDIA_DECK,
    *FOOD_DECK,
    *SPORTS_DECK,
    *HISTORY_DECK,
    # Digitized Smart10 photo batch (card_processor pipeline, reviewed
    # 2026-12): the five physical packs mirrored 1:1 as site packs, mapped
    # from operator-provided ground-truth labels (card_processor
    # scripts/pack_ground_truth.yaml).
    *DIGITIZED_HISTORIA_DECK,
    *DIGITIZED_INTERNETKULTURE_DECK,
    *DIGITIZED_LUONTO_DECK,
    *DIGITIZED_SCIENCEFI_DECK,
    *DIGITIZED_KYSYMYKSET_DECK,
]


def _fixed_cards_from_db() -> list[dict[str, Any]]:
    """Operator-corrected cards from the database, in deck-card format.

    Returns ``[]`` when the database is unavailable (offline tooling): the
    static decks always remain playable on their own. See ``smartn/models.py``.
    """
    try:
        from smartn.models import SmartNCard

        return [
            c.to_deck_card()
            for c in SmartNCard.objects.filter(status=SmartNCard.Status.FIXED).prefetch_related("items")
        ]
    except Exception:  # noqa: BLE001 - dealing cards must never depend on DB reachability
        return []


def _base_deck() -> list[dict[str, Any]]:
    """Static deck with database-fixed cards overlaid.

    A fixed card replaces the static card with the same id (operator
    corrections win) or is appended when its id is new.
    """
    deck = SMARTN_QUESTIONS.copy()
    fixed = _fixed_cards_from_db()
    if not fixed:
        return deck
    fixed_by_id = {c["id"]: c for c in fixed}
    merged = [fixed_by_id.pop(q["id"], q) for q in deck]
    merged.extend(fixed_by_id.values())
    return merged


def get_deck(
    pack_filter: str = "mix",
    count_filter: str = "all",
    type_filter: str = "all",
    lang: str | None = None,
) -> list[dict[str, Any]]:
    """Return filtered questions matching the desired pack, answer count, and question type.

    The static decks are overlaid with operator-fixed database cards (see
    ``smartn/models.py`` and ``_base_deck``). When *lang* is a locale with a
    deck catalog (see ``smartn/deck_i18n.py``), prompts and item fields are
    localized with per-field English fallback.
    """
    base = _base_deck()
    deck = base
    if pack_filter and pack_filter != "mix":
        deck = [q for q in deck if q.get("pack") == pack_filter]
        if not deck:
            deck = base

    if count_filter == "exactly_10":
        deck = [q for q in deck if q.get("n", 10) == 10]
        if not deck:
            deck = base

    if type_filter and type_filter != "all":
        type_deck = [q for q in deck if q.get("type") == type_filter]
        if type_deck:
            deck = type_deck
        else:
            type_deck_all = [q for q in base if q.get("type") == type_filter]
            if type_deck_all:
                deck = type_deck_all

    return localize_deck(deck, lang)
