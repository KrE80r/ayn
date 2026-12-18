#!/usr/bin/env python3
"""Build offline Arabic frequency Trie (ayn/data/lexicon.marisa) and Franco slang table.

Combines:
- CAMeL Lab Dialectal Arabic frequency list (5.8B tokens of real social/chat Arabic)
- CAMeL Lab MSA frequency list
- Egyptian Arabic Wikipedia (arzwiki.freqlist) for Egyptian dialect weighting
- OpenSubtitles Arabic (ar_50k.txt) for conversational speech weighting

Run at build time only; caches downloaded corpora in /tmp/ayn-corpora.
"""

import json
import math
import re
import subprocess
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import marisa_trie

CACHE_DIR = Path("/tmp/ayn-corpora")
DATA_DIR = Path(__file__).resolve().parent.parent / "ayn" / "data"
LEXICON_PATH = DATA_DIR / "lexicon.marisa"
SLANG_PATH = DATA_DIR / "slang.json"

URLS = {
    "DA_freq_lists.tsv.zip": "https://github.com/CAMeL-Lab/Camel_Arabic_Frequency_Lists/releases/download/v1.0/DA_freq_lists.tsv.zip",
    "MSA_freq_lists.tsv.zip": "https://github.com/CAMeL-Lab/Camel_Arabic_Frequency_Lists/releases/download/v1.0/MSA_freq_lists.tsv.zip",
    "arzwiki.freqlist": "https://raw.githubusercontent.com/a3f/arabic-wordlists/master/arzwiki.freqlist",
    "ar_50k.txt": "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/ar/ar_50k.txt",
}

MAX_WORDS = 250_000
ARABIC_WORD_RE = re.compile(r"^[ء-ي]{1,18}$")
TASHKEEL_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
TRIPLE_REPEAT_RE = re.compile(r"(.)\1\1")

# Wikipedia template/meta noise that shouldn't get an Egyptian boost
WIKI_NOISE = {"تصنيف", "بوابة", "مقالة", "قالب", "ويكيبيديا", "ملف", "تحويل", "نقاش", "مصادر", "مراجع"}

# Classic 2000s internet Franco-Arabic & Egyptian street shortcuts.
# Only needed for non-phonetic abbreviations, multi-word expressions,
# or disambiguating iconic street expressions; the Trie phonetic beam search
# handles all regular spelling variations automatically.
SLANG: dict[str, list[str]] = {
    # Iconic 2000s internet / chat abbreviations
    "el7": ["الحمدلله", "الحمد لله"],
    "al7": ["الحمدلله", "الحمد لله"],
    "el7amdulillah": ["الحمدلله", "الحمد لله"],
    "el7amdolellah": ["الحمدلله", "الحمد لله"],
    "el7amdolilah": ["الحمدلله", "الحمد لله"],
    "elhamdulillah": ["الحمدلله", "الحمد لله"],
    "isa": ["ان شاء الله", "إن شاء الله", "انشاءالله"],
    "iA": ["ان شاء الله", "إن شاء الله"],
    "inshallah": ["ان شاء الله", "إن شاء الله", "انشاءالله"],
    "inshaallah": ["ان شاء الله", "إن شاء الله"],
    "msa": ["ما شاء الله", "مساء"],
    "ma": ["ما", "مع"],
    "mashallah": ["ما شاء الله", "ماشاءالله"],
    "b2a": ["بقى", "بقا"],
    "ba2a": ["بقى", "بقا"],
    "b2": ["بقى"],
    "bgd": ["بجد"],
    "gdn": ["جدا", "جداً"],
    "gedan": ["جدا", "جداً"],
    "geddan": ["جدا", "جداً"],
    "msh": ["مش"],
    "mesh": ["مش"],
    "mish": ["مش"],
    "bs": ["بس"],
    "bas": ["بس"],
    "bass": ["بس"],
    "bos": ["بص", "بوس"],
    "boss": ["بص", "بوس"],
    "bosy": ["بصي"],
    "bossy": ["بصي"],
    "tb": ["طب"],
    "tab": ["طب"],
    "tyb": ["طيب"],
    "tayeb": ["طيب"],
    "tayb": ["طيب"],
    "tmm": ["تمام"],
    "tmam": ["تمام"],
    "tamam": ["تمام"],
    "kda": ["كده", "كدا", "كدة"],
    "keda": ["كده", "كدا", "كدة"],
    "kida": ["كده", "كدا", "كدة"],
    "l2": ["لا", "لأ"],
    "l2a": ["لأ", "لا"],
    "la2": ["لأ", "لا"],
    "la2a": ["لأ", "لا"],
    "la": ["لا", "لأ"],
    "ah": ["اه", "آه", "أه"],
    "aywa": ["ايوه", "أيوة", "ايوة"],
    "aywah": ["ايوه", "أيوة"],
    "y3ny": ["يعني"],
    "ya3ny": ["يعني"],
    "ya3ni": ["يعني"],
    "3shan": ["عشان", "علشان"],
    "3ashan": ["عشان", "علشان"],
    "3alashan": ["علشان", "عشان"],
    "3lshan": ["علشان", "عشان"],
    "mmkn": ["ممكن"],
    "momken": ["ممكن"],
    "momkn": ["ممكن"],
    "ymkn": ["يمكن"],
    "yemken": ["يمكن"],
    "kwys": ["كويس"],
    "kwayes": ["كويس"],
    "kways": ["كويس"],
    "kwayesa": ["كويسة", "كويسه"],
    "wla": ["ولا", "والله"],
    "walla": ["ولا", "والله"],
    "wallahi": ["والله", "واللهي"],
    "wlhy": ["والله", "واللهي"],
    "wllh": ["والله"],
    "wlahy": ["والله", "واللهي"],
    "shokrn": ["شكرا", "شكراً"],
    "shokran": ["شكرا", "شكراً"],
    "shukran": ["شكرا", "شكراً"],
    "3fwn": ["عفوا", "عفواً"],
    "3afwan": ["عفوا", "عفواً"],
    "sba7": ["صباح"],
    "sb7": ["صباح"],
    "7drtk": ["حضرتك"],
    "7adretak": ["حضرتك"],
    "7adrtk": ["حضرتك"],
    "m3lsh": ["معلش"],
    "ma3lesh": ["معلش"],
    "ma3lsh": ["معلش"],
    "malesh": ["معلش"],
    "brdo": ["برضو", "برضه"],
    "bardo": ["برضو", "برضه"],
    "bardoh": ["برضه", "برضو"],
    "dlw2ty": ["دلوقتي", "دلوقت"],
    "delwa2ty": ["دلوقتي", "دلوقت"],
    "delwa2ti": ["دلوقتي", "دلوقت"],
    "dlwa2ty": ["دلوقتي", "دلوقت"],
    "delwaqty": ["دلوقتي"],
    "delwaqti": ["دلوقتي"],
    "msh8ol": ["مشغول"],
    "msh8ool": ["مشغول"],
    "msh'3ol": ["مشغول"],
    "msh'3ool": ["مشغول"],
    "mash'3ool": ["مشغول"],
    "mash3'ool": ["مشغول"],
    "sh8al": ["شغال"],
    "sh8ala": ["شغالة", "شغاله"],
    "sha'3al": ["شغال"],
    "sha3'al": ["شغال"],
    "sh'3al": ["شغال"],
    "sha'3ala": ["شغالة", "شغاله"],
    "sha3'ala": ["شغالة", "شغاله"],
    "sh'3ala": ["شغالة", "شغاله"],
    "e7na": ["احنا", "إحنا"],
    "i7na": ["احنا", "إحنا"],
    "ehna": ["احنا", "إحنا"],
    "a7na": ["احنا", "إحنا"],
    "2e7na": ["احنا", "إحنا"],
    "enta": ["انت", "إنت", "أنت"],
    "inta": ["انت", "إنت", "أنت"],
    "enti": ["انتي", "إنتي", "أنتي"],
    "enty": ["انتي", "إنتي", "أنتي"],
    "ento": ["انتو", "إنتو", "أنتم"],
    "entoo": ["انتو", "إنتو"],
    "homa": ["هما", "هم"],
    "homma": ["هما", "هم"],
    "howa": ["هو"],
    "howwa": ["هو"],
    "heya": ["هي", "هيا"],
    "heyya": ["هي", "هيا"],
    "da": ["ده", "دا"],
    "dah": ["ده", "دا"],
    "di": ["دي"],
    "dy": ["دي"],
    "dol": ["دول"],
    "dool": ["دول"],
    "eh": ["ايه", "إيه"],
    "eeh": ["ايه", "إيه"],
    "leh": ["ليه"],
    "leeh": ["ليه"],
    "fen": ["فين"],
    "feen": ["فين"],
    "emta": ["امتى", "إمتى", "امتي"],
    "imta": ["امتى", "إمتى"],
    "ezay": ["ازاي", "إزاي"],
    "ezzay": ["ازاي", "إزاي"],
    "ezayak": ["ازيك", "إزيك"],
    "ezayk": ["ازيك", "إزيك"],
    "ezayek": ["ازيك", "إزيك"],
    "2zayak": ["ازيك", "إزيك"],
    "ezayko": ["ازيكو", "ازيكم"],
    "ezaykom": ["ازيكم", "إزيكم"],
    "3amel": ["عامل"],
    "3aml": ["عامل"],
    "3amla": ["عاملة", "عامله"],
    "3amlen": ["عاملين"],
    "3amleen": ["عاملين"],
    "3ayz": ["عايز"],
    "3aiz": ["عايز"],
    "3ayez": ["عايز"],
    "3ayza": ["عايزة", "عايزه"],
    "3ayzen": ["عايزين"],
    "3ayzeen": ["عايزين"],
    "3ndy": ["عندي"],
    "3andy": ["عندي"],
    "3andi": ["عندي"],
    "3ndk": ["عندك"],
    "3andak": ["عندك"],
    "3ndo": ["عنده"],
    "3ando": ["عنده"],
    "3ndna": ["عندنا"],
    "3andena": ["عندنا"],
    "fe": ["في", "فيه"],
    "fi": ["في", "فيه"],
    "fih": ["فيه", "في"],
    "feh": ["فيه", "في"],
    "fiha": ["فيها"],
    "feha": ["فيها"],
    "mafish": ["مفيش", "مافيش"],
    "mafesh": ["مفيش", "مافيش"],
    "mfesh": ["مفيش", "مافيش"],
    "mfish": ["مفيش", "مافيش"],
    "b2olk": ["بقولك"],
    "ba2olak": ["بقولك"],
    "b2olak": ["بقولك"],
    "ba2olek": ["بقولك"],
    "ba2olko": ["بقولكو", "بقولكم"],
    "yasta": ["يا اسطى", "ياسطا", "ياسطى"],
    "yastaa": ["يا اسطى", "ياسطا"],
    "ya3am": ["يا عم", "ياعم"],
    "ya3m": ["يا عم", "ياعم"],
    "yabny": ["يا ابني", "يابني"],
    "yabni": ["يا ابني", "يابني"],
    "yabasha": ["يا باشا", "ياباشا"],
    "yagada3": ["يا جدع", "ياجدع"],
    "yaboy": ["يا بوي", "يابوي"],
    "yalla": ["يلا", "يللا"],
    "yala": ["يلا"],
    "khalas": ["خلاص"],
    "5alas": ["خلاص"],
    "5las": ["خلاص"],
    "mashy": ["ماشي"],
    "mashi": ["ماشي"],
    "mshy": ["ماشي"],
    "ashTa": ["قشطة", "قشطه"],
    "eshta": ["قشطة", "قشطه"],
    "2eshta": ["قشطة", "قشطه"],
    "2shta": ["قشطة", "قشطه"],
    "fash5": ["فشخ"],
    "fashkh": ["فشخ"],
    "gamed": ["جامد"],
    "gamd": ["جامد"],
    "gamda": ["جامدة", "جامده"],
    "gdn": ["جدا", "جداً"],
    "7elw": ["حلو"],
    "7lw": ["حلو"],
    "7elwa": ["حلوة", "حلوه"],
    "7aga": ["حاجة", "حاجه"],
    "7agat": ["حاجات"],
    "haga": ["حاجة", "حاجه"],
    "wa7ed": ["واحد"],
    "wa7da": ["واحدة", "واحده"],
    "shwaya": ["شوية", "شويه"],
    "shwayya": ["شوية", "شويه"],
    "shwya": ["شوية", "شويه"],
    "kteer": ["كتير", "كثير"],
    "ktir": ["كتير", "كثير"],
    "kter": ["كتير", "كثير"],
    "kaman": ["كمان"],
    "kman": ["كمان"],
    "lissa": ["لسه", "لسا", "لسة"],
    "lessa": ["لسه", "لسا", "لسة"],
    "lsa": ["لسه", "لسا"],
    "lssa": ["لسه", "لسا"],
    "bokra": ["بكرة", "بكره", "بكرا"],
    "bukra": ["بكرة", "بكره", "بكرا"],
    "embare7": ["امبارح", "إمبارح"],
    "embareh": ["امبارح", "إمبارح"],
    "mbare7": ["امبارح", "إمبارح"],
    "elnaharda": ["النهاردة", "النهارده", "النهاردا"],
    "elnharda": ["النهاردة", "النهارده"],
    "naharda": ["النهاردة", "نهاردة"],
    "tany": ["تاني", "ثاني"],
    "tani": ["تاني", "ثاني"],
    "aslan": ["اصلا", "أصلا"],
    "asln": ["اصلا", "أصلا"],
    "tab3an": ["طبعا", "طبعاً"],
    "tb3an": ["طبعا", "طبعاً"],
    "tb3n": ["طبعا", "طبعاً"],
    "fe3lan": ["فعلا", "فعلاً"],
    "f3ln": ["فعلا", "فعلاً"],
    "masalan": ["مثلا", "مثلاً"],
    "msln": ["مثلا", "مثلاً"],
    "belzabt": ["بالظبط", "بالضبط"],
    "blzbt": ["بالظبط", "بالضبط"],
    "bzbt": ["بالظبط", "بالضبط"],
    "mazboot": ["مظبوط", "مضبوط"],
    "mzboot": ["مظبوط", "مضبوط"],
    "mzbot": ["مظبوط", "مضبوط"],
    "sa7": ["صح"],
    "sa7by": ["صاحبي"],
    "sa7bi": ["صاحبي"],
    "8alat": ["غلط"],
    "8lt": ["غلط"],
    "'3alat": ["غلط"],
    "3'alat": ["غلط"],
    "'3lt": ["غلط"],
    "ghalat": ["غلط"],
    "3ady": ["عادي"],
    "3adi": ["عادي"],
    "3dy": ["عادي"],
    "zay": ["زي"],
    "zayk": ["زيك"],
    "zayak": ["زيك"],
    "zayma": ["زي ما"],
    "zayel": ["زي ال"],
    "m3": ["مع"],
    "ma3a": ["مع", "معا"],
    "m3aya": ["معايا"],
    "ma3aya": ["معايا"],
    "m3ak": ["معاك"],
    "ma3ak": ["معاك"],
    "m3ah": ["معاه"],
    "m3aho": ["معاه"],
    "m3ana": ["معانا"],
    "3ala": ["على", "علي"],
    "3la": ["على", "علي"],
    "3aleek": ["عليك"],
    "3alek": ["عليك"],
    "3alekom": ["عليكم"],
    "3alaya": ["عليا", "علي"],
    "mn": ["من"],
    "men": ["من", "مين"],
    "meen": ["مين"],
    "min": ["مين", "من"],
    "le": ["ل", "لي", "ليه"],
    "leya": ["ليا", "لي"],
    "leek": ["ليك"],
    "lek": ["ليك"],
    "elly": ["اللي", "اللى"],
    "elli": ["اللي", "اللى"],
    "ely": ["اللي", "اللى"],
    "eli": ["اللي", "اللى"],
    "lli": ["اللي"],
    "bta3": ["بتاع"],
    "beta3": ["بتاع"],
    "bta3t": ["بتاعة", "بتاعت"],
    "beta3et": ["بتاعة", "بتاعت"],
    "bta3y": ["بتاعي"],
    "bta3ak": ["بتاعك"],
    "bt3": ["بتاع"],
    "lazem": ["لازم"],
    "lzm": ["لازم"],
    "akid": ["اكيد", "أكيد"],
    "akeed": ["اكيد", "أكيد"],
    "aked": ["اكيد", "أكيد"],
    "wa2t": ["وقت"],
    "waqt": ["وقت"],
    "da2ee2a": ["دقيقة", "دقيقه"],
    "d2e2a": ["دقيقة", "دقيقه"],
    "el7a2ee2a": ["الحقيقة", "الحقيقه"],
    "7a2ee2a": ["حقيقة", "حقيقه"],
    "7a2e2a": ["حقيقة", "حقيقه"],
    "rabena": ["ربنا"],
    "rbna": ["ربنا"],
    "7abibi": ["حبيبي"],
    "7abiby": ["حبيبي"],
    "7bb": ["حبيبي"],
    "7bby": ["حبيبي"],
    "habibi": ["حبيبي"],
    "habiby": ["حبيبي"],
    "ya": ["يا"],
    "w": ["و"],
    "we": ["و"],
    "wa": ["و"],
    "aw": ["او", "أو"],
    "law": ["لو"],
    "lw": ["لو"],
    "bas": ["بس"],
    "laken": ["لكن"],
    "lkn": ["لكن"],
    "7atta": ["حتى"],
    "7ta": ["حتى"],
    "kolo": ["كله", "كلو"],
    "kollo": ["كله", "كلو"],
    "kol": ["كل"],
    "koll": ["كل"],
    "kolena": ["كلنا"],
    "kolna": ["كلنا"],
    "ba3d": ["بعد", "بعض"],
    "b3d": ["بعد", "بعض"],
    "abl": ["قبل"],
    "2abl": ["قبل"],
    "qabl": ["قبل"],
    "gowa": ["جوه", "جوا", "جوة"],
    "gowwa": ["جوه", "جوا"],
    "bara": ["بره", "برا", "برة"],
    "barra": ["بره", "برا"],
    "fo2": ["فوق"],
    "foq": ["فوق"],
    "ta7t": ["تحت"],
    "t7t": ["تحت"],
    "odam": ["قدام"],
    "2odam": ["قدام"],
    "2oddam": ["قدام"],
    "wara": ["ورا", "وراء"],
    "ganb": ["جنب"],
    "gamb": ["جنب"],
    "hena": ["هنا"],
    "hna": ["هنا"],
    "henak": ["هناك"],
    "hnak": ["هناك"],
    "2ol": ["قول"],
    "2ool": ["قول"],
    "2olt": ["قلت"],
    "2al": ["قال"],
    "2alo": ["قالوا", "قالو"],
    "2oly": ["قولي"],
    "2olly": ["قولي"],
    "2olty": ["قلتي"],
    "ra7": ["راح"],
    "ro7": ["روح"],
    "ro7t": ["رحت", "روحت"],
    "geet": ["جيت"],
    "get": ["جيت"],
    "gah": ["جه"],
    "geh": ["جه"],
    "gay": ["جاي"],
    "gaya": ["جاية", "جايه"],
    "shoft": ["شفت", "شوفت"],
    "shofto": ["شفته", "شوفته"],
    "shof": ["شوف"],
    "shoof": ["شوف"],
    "3aref": ["عارف"],
    "3arf": ["عارف"],
    "3arfa": ["عارفة", "عارفه"],
    "msh3aref": ["مش عارف"],
    "mesh3aref": ["مش عارف"],
    "fahem": ["فاهم"],
    "fahm": ["فاهم"],
    "fahma": ["فاهمة", "فاهمه"],
    "fhem": ["فهم"],
    "fhemt": ["فهمت"],
    "fehemt": ["فهمت"],
    "ba7ebak": ["بحبك"],
    "b7bk": ["بحبك"],
    "ba7bk": ["بحبك"],
    "ba7ebek": ["بحبك"],
    "wa7ashtny": ["وحشتني"],
    "w7shtny": ["وحشتني"],
    "wa7shtny": ["وحشتني"],
    "wa7ashteni": ["وحشتني"],
    "mabrook": ["مبروك"],
    "mbrook": ["مبروك"],
    "mbrok": ["مبروك"],
    "mabrok": ["مبروك"],
    "teslam": ["تسلم"],
    "tslm": ["تسلم"],
    "allah": ["الله"],
    "salam": ["سلام"],
    "slm": ["سلام"],
    "ahlan": ["اهلا", "أهلا", "أهلاً"],
    "ahln": ["اهلا", "أهلا"],
    "marhaba": ["مرحبا", "مرحباً"],
    "mar7aba": ["مرحبا", "مرحباً"],
    "7aram": ["حرام"],
    "7ram": ["حرام"],
    "7alal": ["حلال"],
    "3eeb": ["عيب"],
    "3eb": ["عيب"],
    "kefaya": ["كفاية", "كفايه"],
    "kfaya": ["كفاية", "كفايه"],
    "balash": ["بلاش"],
    "blash": ["بلاش"],
    "bGD": ["بجد"],
    "ma3aya": ["معايا"],
    "mab2ash": ["مبقاش", "مابقاش"],
    "mb2ash": ["مبقاش"],
    "matkhafsh": ["متخافش", "ماتخافش"],
    "mat5afsh": ["متخافش", "ماتخافش"],
    "mt5afsh": ["متخافش"],
    "mat2la2sh": ["متقلقش", "ماتقلقش"],
    "mt2l2sh": ["متقلقش"],
    "ma2darsh": ["مقدرش", "ماقدرش"],
    "m2drsh": ["مقدرش"],
    "ma3rafsh": ["معرفش", "ماعرفش"],
    "m3rfsh": ["معرفش"],
    "ma3rfsh": ["معرفش"],
    "m3rafsh": ["معرفش"],
    "mabrouk": ["مبروك"],
    "e3mel": ["اعمل", "إعمل"],
    "a3mel": ["اعمل", "أعمل"],
    "ha3mel": ["هعمل", "حعمل"],
    "7a3mel": ["حعمل", "هعمل"],
    "hat3mel": ["هتعمل", "حتعمل"],
    "bt3ml": ["بتعمل"],
    "bet3mel": ["بتعمل"],
    "ba3mel": ["بعمل"],
    "b3ml": ["بعمل"],
    "3amalt": ["عملت"],
    "3mlt": ["عملت"],
    "3amal": ["عمل"],
    "3ml": ["عمل"],
    "sho8l": ["شغل"],
    "sho'3l": ["شغل"],
    "sho3'l": ["شغل"],
    "sh'3l": ["شغل"],
    "shoghl": ["شغل"],
    "sh8l": ["شغل"],
    "felos": ["فلوس"],
    "feloos": ["فلوس"],
    "flos": ["فلوس"],
    "floos": ["فلوس"],
    "elbet": ["البيت"],
    "elbeet": ["البيت"],
    "elwad": ["الواد"],
    "elbet": ["البيت", "البت"],
    "ragel": ["راجل"],
    "rgl": ["راجل"],
    "gama3a": ["جماعة", "جماعه"],
    "gm3a": ["جماعة"],
    "shabab": ["شباب"],
    "shbab": ["شباب"],
    "donya": ["دنيا"],
    "eldonya": ["الدنيا"],
    "eddonya": ["الدنيا"],
    "nas": ["ناس"],
    "elnas": ["الناس"],
    "ennas": ["الناس"],
    "2ahwa": ["قهوة", "قهوه"],
    "ahwa": ["قهوة", "قهوه"],
    "shai": ["شاي"],
    "shay": ["شاي"],
    "akl": ["اكل", "أكل"],
    "akol": ["اكل", "آكل"],
    "mayya": ["مية", "ميه", "مياه"],
    "maya": ["مية", "ميه"],
    "moshkela": ["مشكلة", "مشكله"],
    "mshkla": ["مشكلة", "مشكله"],
    "mawdo3": ["موضوع"],
    "mwdo3": ["موضوع"],
    "mawdoo3": ["موضوع"],
    "7ekaya": ["حكاية", "حكايه"],
    "7kaya": ["حكاية", "حكايه"],
    "kalam": ["كلام"],
    "klam": ["كلام"],
    "kelma": ["كلمة", "كلمه"],
    "klma": ["كلمة", "كلمه"],
    "fekra": ["فكرة", "فكره"],
    "fkra": ["فكرة", "فكره"],
    "tare2a": ["طريقة", "طريقه"],
    "tr2a": ["طريقة"],
    "tare2": ["طريق"],
    "shari3": ["شارع"],
    "share3": ["شارع"],
    "3arabeya": ["عربية", "عربيه"],
    "3rbya": ["عربية"],
    "masr": ["مصر"],
    "msr": ["مصر"],
    "masry": ["مصري"],
    "masri": ["مصري"],
    "elqahera": ["القاهرة"],
    "eskendereya": ["اسكندرية", "إسكندرية"],
    "alex": ["اسكندرية", "إسكندرية"],
    "yom": ["يوم"],
    "yoom": ["يوم"],
    "sa3a": ["ساعة", "ساعه"],
    "sana": ["سنة", "سنه"],
    "shahr": ["شهر"],
    "osbo3": ["اسبوع", "أسبوع"],
    "esbo3": ["اسبوع", "أسبوع"],
    "esboo3": ["اسبوع", "أسبوع"],
    "so7ab": ["صحاب", "أصحاب"],
    "so7aby": ["صحابي"],
    "a7san": ["احسن", "أحسن"],
    "a7sn": ["احسن", "أحسن"],
    "akbar": ["اكبر", "أكبر"],
    "as8ar": ["اصغر", "أصغر"],
    "as'3ar": ["اصغر", "أصغر"],
    "as3'ar": ["اصغر", "أصغر"],
    "asghar": ["اصغر", "أصغر"],
    "agmal": ["اجمل", "أجمل"],
    "aktar": ["اكتر", "أكتر", "أكثر"],
    "aktr": ["اكتر", "أكتر", "أكثر"],
    "a2al": ["اقل", "أقل"],
    "a2l": ["اقل", "أقل"],
    "awwel": ["اول", "أول"],
    "awel": ["اول", "أول"],
    "awal": ["اول", "أول"],
    "a5er": ["اخر", "آخر"],
    "akher": ["اخر", "آخر"],
    "akhir": ["اخر", "آخر"],
    "gded": ["جديد"],
    "geded": ["جديد"],
    "gadeed": ["جديد"],
    "2adem": ["قديم"],
    "2adeem": ["قديم"],
    "kbeer": ["كبير"],
    "kber": ["كبير"],
    "so8ayar": ["صغير"],
    "so'3ayar": ["صغير"],
    "so3'ayar": ["صغير"],
    "s'3yr": ["صغير"],
    "s8yr": ["صغير"],
    "soghayar": ["صغير"],
    "ta3ban": ["تعبان"],
    "t3ban": ["تعبان"],
    "za3lan": ["زعلان"],
    "z3lan": ["زعلان"],
    "far7an": ["فرحان"],
    "fr7an": ["فرحان"],
    "ga3an": ["جعان", "جوعان"],
    "3atshan": ["عطشان"],
    "na3san": ["نعسان"],
    "fady": ["فاضي"],
    "fadi": ["فاضي"],
    "gahez": ["جاهز"],
    "gahz": ["جاهز"],
    "sahel": ["سهل"],
    "sahl": ["سهل"],
    "sa3b": ["صعب"],
    "s3b": ["صعب"],
    "8aly": ["غالي"],
    "8ali": ["غالي"],
    "'3aly": ["غالي"],
    "3'aly": ["غالي"],
    "'3ali": ["غالي"],
    "ghaly": ["غالي"],
    "ra5ees": ["رخيص"],
    "rakhees": ["رخيص"],
    "r5es": ["رخيص"],
    "be3ed": ["بعيد"],
    "ba3eed": ["بعيد"],
    "b3ed": ["بعيد"],
    "2orayeb": ["قريب"],
    "2oryb": ["قريب"],
    "2areeb": ["قريب"],
    "taweel": ["طويل"],
    "tawel": ["طويل"],
    "2osayar": ["قصير"],
    "2osayer": ["قصير"],
    "saree3": ["سريع"],
    "batee2": ["بطيء"],
    "bati2": ["بطيء"],
    "mohem": ["مهم"],
    "mohemm": ["مهم"],
    "mhm": ["مهم"],
    "tabee3y": ["طبيعي"],
    "tabe3y": ["طبيعي"],
    "8areeb": ["غريب"],
    "'3areeb": ["غريب"],
    "3'areeb": ["غريب"],
    "ghareeb": ["غريب"],
    "8areb": ["غريب"],
    "3ageeb": ["عجيب"],
    "3azeem": ["عظيم"],
    "3azem": ["عظيم"],
    "gamil": ["جميل"],
    "gameel": ["جميل"],
    "gmel": ["جميل"],
    "w7sh": ["وحش"],
    "we7esh": ["وحش"],
    "we7sh": ["وحش"],
    "we7sha": ["وحشة", "وحشه"],
    "kefak": ["كيفك"],
    "shokran": ["شكرا", "شكراً"],
    "2ad": ["قد"],
    "zay": ["زي"],
    "mosh": ["مش"],
    "2wy": ["قوي", "اوي", "أوي"],
    "2awi": ["قوي", "اوي", "أوي"],
    "awy": ["اوي", "أوي", "قوي"],
    "awi": ["اوي", "أوي", "قوي"],
    "2awy": ["قوي", "اوي", "أوي"],
    "5ales": ["خالص"],
    "khales": ["خالص"],
    "5als": ["خالص"],
    "fa3lan": ["فعلا", "فعلاً"],
    "f3lan": ["فعلا", "فعلاً"],
    "yareet": ["ياريت", "يا ريت"],
    "yaret": ["ياريت", "يا ريت"],
    "yart": ["ياريت"],
    "lo2": ["لأ", "لا"],
    "hahaha": ["ههههه", "هاهاها"],
    "hhh": ["ههه"],
    "hhhh": ["هههه"],
    "hhhhh": ["ههههه"],
    "hahah": ["هههه", "هاها"],
    "loool": ["لول"],
    "bro": ["برو"],
    "ok": ["اوكي", "أوكي"],
    "okay": ["اوكي", "أوكي"],
    "bye": ["باي"],
    "hello": ["الو", "هلو"],
    "alo": ["الو", "ألو"],
    "3alatool": ["على طول", "علطول"],
    "3latool": ["على طول", "علطول"],
    "3altool": ["علطول", "على طول"],
    "3la6ool": ["على طول", "علطول"],
    "yarab": ["يارب", "يا رب"],
    "saba7el5er": ["صباح الخير"],
    "sba7el5er": ["صباح الخير"],
    "mesa2el5er": ["مساء الخير"],
    "masa2el5er": ["مساء الخير"],
    "tesba73ala5er": ["تصبح على خير"],
    "lawsama7t": ["لو سمحت"],
    "menfadlak": ["من فضلك"],
    "ba3deznak": ["بعد اذنك"],
    "yagama3a": ["يا جماعة"],
    "7ader": ["حاضر"],
    "7adr": ["حاضر"],
    "estanna": ["استنى"],
    "estana": ["استنى"],
    "7na": ["احنا", "إحنا"],
    "nta": ["انت", "إنت"],
    "nty": ["انتي", "إنتي"],
    "nto": ["انتو", "إنتو"],
}


def ensure_file(name: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / name
    if path.exists() and path.stat().st_size > 1000:
        return path
    url = URLS[name]
    print(f"downloading {name}...", file=sys.stderr)
    r = subprocess.run(["curl", "-sSL", "-o", str(path), url], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"download failed for {url}: {r.stderr}")
    return path


def clean_word(w: str) -> str:
    w = TASHKEEL_RE.sub("", w.strip())
    if not ARABIC_WORD_RE.match(w):
        return ""
    if TRIPLE_REPEAT_RE.search(w):
        return ""
    return w


def read_camel_zip(path: Path, max_rows: int = 350_000) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    with zipfile.ZipFile(path) as zf:
        tsv_name = next(n for n in zf.namelist() if n.endswith(".tsv") and not n.startswith("__MACOSX"))
        with zf.open(tsv_name) as f:
            for i, raw in enumerate(f):
                if i >= max_rows:
                    break
                parts = raw.decode("utf-8", errors="ignore").rstrip("\r\n").split("\t")
                if len(parts) != 2:
                    continue
                w = clean_word(parts[0])
                if not w:
                    continue
                try:
                    c = int(parts[1])
                except ValueError:
                    continue
                if c > 0:
                    counts[w] += c
    return counts


def read_space_freq(path: Path, max_rows: int = 250_000) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for i, line in enumerate(f):
            if i >= max_rows:
                break
            parts = line.strip().split()
            if len(parts) != 2:
                continue
            w = clean_word(parts[0])
            if not w:
                continue
            try:
                c = int(parts[1])
            except ValueError:
                continue
            if c > 0:
                counts[w] += c
    return counts


def main():
    da_path = ensure_file("DA_freq_lists.tsv.zip")
    msa_path = ensure_file("MSA_freq_lists.tsv.zip")
    arz_path = ensure_file("arzwiki.freqlist")
    sub_path = ensure_file("ar_50k.txt")

    print("reading DA_freq_lists...", file=sys.stderr)
    da = read_camel_zip(da_path, max_rows=350_000)
    print(f"  DA unique: {len(da)}", file=sys.stderr)

    print("reading MSA_freq_lists...", file=sys.stderr)
    msa = read_camel_zip(msa_path, max_rows=250_000)
    print(f"  MSA unique: {len(msa)}", file=sys.stderr)

    print("reading arzwiki...", file=sys.stderr)
    arz = read_space_freq(arz_path, max_rows=150_000)
    print(f"  arzwiki unique: {len(arz)}", file=sys.stderr)

    print("reading OpenSubtitles ar_50k...", file=sys.stderr)
    sub = read_space_freq(sub_path, max_rows=60_000)
    print(f"  OpenSubtitles unique: {len(sub)}", file=sys.stderr)

    # Transfer Egyptian Wikipedia signal from dotless-final-ya (ى) to standard-ya (ي)
    # when the standard-ya spelling already exists in DA/sub (e.g. دلوقتى -> دلوقتي, ازاى -> ازاي)
    arz_boost: dict[str, int] = defaultdict(int)
    for w, c in arz.items():
        if w in WIKI_NOISE:
            continue
        arz_boost[w] += c
        if w.endswith("ى") and len(w) >= 2:
            alt = w[:-1] + "ي"
            if alt in da or alt in sub:
                arz_boost[alt] += c

    all_words = set(da) | set(msa) | set(sub) | {w for w, c in arz.items() if c >= 3 and w not in WIKI_NOISE}

    # Combine into a unified log-frequency score in roughly [0.0 .. 18.0]
    # Weights favor Dialectal/Egyptian & conversational speech while keeping MSA strong.
    da_total = sum(da.values()) or 1
    msa_total = sum(msa.values()) or 1
    arz_total = sum(arz_boost.values()) or 1
    sub_total = sum(sub.values()) or 1

    scored: list[tuple[str, float]] = []
    for w in all_words:
        # Relative probabilities scaled to 1e9 for clean positive logs
        p_da = (da.get(w, 0) / da_total) * 1e9
        p_msa = (msa.get(w, 0) / msa_total) * 1e9
        p_arz = (arz_boost.get(w, 0) / arz_total) * 1e9
        p_sub = (sub.get(w, 0) / sub_total) * 1e9

        # Weighted mixture: DA (0.45) + Egyptian arzwiki (0.25) + OpenSubtitles (0.20) + MSA (0.10)
        mix = 0.45 * p_da + 0.25 * p_arz + 0.20 * p_sub + 0.10 * p_msa
        if mix <= 0.0:
            continue
        score = math.log(mix + 1.0)
        # Small bonus for words attested in Egyptian/spoken corpora
        if w in arz_boost and w in da:
            score += 0.65
        if w in sub and w in da:
            score += 0.45
        # Slight penalty for single-char noise except real Arabic 1-char words (و، ب، ف، ل، ك، م)
        if len(w) == 1 and w not in {"و", "ف", "ب", "ل", "ك"}:
            score -= 4.0
        scored.append((w, score))

    # Ensure every single-word Arabic entry from SLANG is in the lexicon with high score
    slang_words: set[str] = set()
    for arabics in SLANG.values():
        for a in arabics:
            for tok in a.split():
                cw = clean_word(tok)
                if cw:
                    slang_words.add(cw)

    score_map = dict(scored)
    for sw in slang_words:
        if sw not in score_map:
            score_map[sw] = 9.0
        elif score_map[sw] < 8.0:
            score_map[sw] = 8.0

    top_items = sorted(score_map.items(), key=lambda kv: -kv[1])[:MAX_WORDS]

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    trie = marisa_trie.RecordTrie("<f", [(w, (float(s),)) for w, s in top_items])
    trie.save(str(LEXICON_PATH))

    # Normalize slang keys to lowercase (preserve insertion order, deduplicate)
    clean_slang: dict[str, list[str]] = {}
    for k, vals in SLANG.items():
        lk = k.lower()
        bucket = clean_slang.setdefault(lk, [])
        for v in vals:
            if v not in bucket:
                bucket.append(v)

    SLANG_PATH.write_text(json.dumps(clean_slang, ensure_ascii=False, indent=1), encoding="utf-8")

    mb = LEXICON_PATH.stat().st_size / (1024 * 1024)
    print(f"wrote {len(top_items):,} words to {LEXICON_PATH} ({mb:.2f} MB)", file=sys.stderr)
    print(f"wrote {len(clean_slang):,} slang entries to {SLANG_PATH}", file=sys.stderr)


if __name__ == "__main__":
    main()
