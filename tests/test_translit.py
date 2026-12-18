import time

import pytest

from ayn.core import Converter
from ayn.dictionary import Dictionary
from ayn.translit import rules, transliterate


def test_digraphs_and_basic_words():
    assert rules("shukran") == "شكرا"
    assert rules("momken") == "ممكن"
    assert rules("3'alat") == "غلط"
    assert rules("'3alat") == "غلط"
    assert rules("sha'3ala") == "شغالة"
    assert rules("sha3'ala") == "شغالة"
    assert rules("mash'3ool") == "مشغول"
    assert rules("sho'3l") == "شغل"
    assert rules("'3aly") == "غالي"
    assert rules("'7alas") == "خلاص"
    assert rules("7'alas") == "خلاص"
    assert rules("8alb") == "قلب"
    assert rules("lbet") == "البيت"
    assert rules("edonya") == "الدنيا"
    assert rules("match") == "ماتش"
    assert rules("zolm") == "ظلم"


def test_case_sensitive_emphatic():
    assert rules("T") == "ط"
    assert rules("t") == "ت"
    assert rules("S") == "ص"
    assert rules("D") == "ض"
    assert rules("maSr") == "مصر"
    # Caps lock and Title Case shouldn't break normal words
    assert rules("E7NA") == "احنا"
    assert rules("Salam") == "سلام"


def test_yamli_digits():
    assert rules("3ayz") == "عايز"
    assert rules("7") == "ح"
    assert rules("8aly") == "غالي"
    assert rules("8alat") == "غلط"
    assert rules("wa2t") == "وقت"
    assert rules("da2ee2a") == "دقيقة"


@pytest.mark.parametrize(
    ("latin", "expected"),
    [
        # Classic Egyptian & 2000s internet Franco
        ("e7na", "احنا"),
        ("i7na", "احنا"),
        ("ehna", "احنا"),
        ("2e7na", "احنا"),
        ("delwa2ty", "دلوقتي"),
        ("dlw2ty", "دلوقتي"),
        ("3ashan", "عشان"),
        ("3shan", "عشان"),
        ("kwayes", "كويس"),
        ("kwys", "كويس"),
        ("ma3lesh", "معلش"),
        ("m3lsh", "معلش"),
        ("bardo", "برضو"),
        ("ba2a", "بقى"),
        ("b2a", "بقى"),
        ("ba2olak", "بقولك"),
        ("b2olk", "بقولك"),
        ("ezay", "ازاي"),
        ("ezayak", "ازيك"),
        ("2zayak", "ازيك"),
        ("3amel", "عامل"),
        ("eh", "ايه"),
        ("leh", "ليه"),
        ("fen", "فين"),
        ("emta", "امتى"),
        ("keda", "كده"),
        ("kda", "كده"),
        ("msh", "مش"),
        ("bs", "بس"),
        ("bos", "بص"),
        ("gamed", "جامد"),
        ("fash5", "فشخ"),
        ("eshta", "قشطة"),
        ("shwayya", "شوية"),
        ("kteer", "كتير"),
        ("lissa", "لسه"),
        ("bokra", "بكرة"),
        ("embare7", "امبارح"),
        ("elnaharda", "النهاردة"),
        ("mafish", "مفيش"),
        ("kolo", "كله"),
        ("belzabt", "بالظبط"),
        ("mazboot", "مظبوط"),
        ("sa7by", "صاحبي"),
        ("sh8al", "شغال"),
        ("msh8ool", "مشغول"),
        ("2ahwa", "قهوة"),
        ("el7a2ee2a", "الحقيقة"),
        ("mab2ash", "مبقاش"),
        ("matkhafsh", "متخافش"),
        ("ma3rafsh", "معرفش"),
        ("ma2darsh", "مقدرش"),
        ("hat3mel", "هتعمل"),
        # 2000s chat abbreviations
        ("el7", "الحمدلله"),
        ("isa", "ان شاء الله"),
        ("gdn", "جدا"),
        ("tmm", "تمام"),
        ("y3ny", "يعني"),
        ("bgd", "بجد"),
        ("mmkn", "ممكن"),
        ("7drtk", "حضرتك"),
        ("yasta", "يا اسطى"),
        ("ya3am", "يا عم"),
        # Stretched chat words
        ("laaaaa", "لا"),
        ("yallaaa", "يلا"),
        ("7abibiiii", "حبيبي"),
        # Yamli dash grouping
        ("el-bet", "البيت"),
        ("wa-el-nas", "والناس"),
    ],
)
def test_egyptian_franco_street_language(tmp_path, latin, expected):
    c = Converter(Dictionary(dict_path=tmp_path / "d.json"))
    assert c.word(latin)[0] == expected


@pytest.mark.parametrize(
    ("latin", "expected"),
    [
        # Unseen / conjugated Egyptian words resolved purely by the 250K Trie beam search
        ("estannany", "استناني"),
        ("etkalemt", "اتكلمت"),
        ("mesta3gel", "مستعجل"),
        ("elmawdoo3", "الموضوع"),
        ("eddonya", "الدنيا"),
        ("ennas", "الناس"),
        ("eshams", "الشمس"),
        ("hatb2a", "هتبقى"),
        ("b2t", "بقت"),
        ("kolaha", "كلها"),
        ("7alan", "حالا"),
    ],
)
def test_unseen_conjugated_egyptian_from_trie(latin, expected):
    cands = transliterate(latin, limit=5)
    assert cands[0] == expected


def test_skip_and_unknown_passthrough(tmp_path):
    c = Converter(Dictionary(seed={}, dict_path=tmp_path / "d.json"))
    assert c.word("https://x.com") == ["https://x.com"]
    assert c.word("user@example.com") == ["user@example.com"]


def test_include_raw_option_for_ibus(tmp_path):
    c = Converter(Dictionary(dict_path=tmp_path / "d.json"))
    cands = c.word("e7na", include_raw=True)
    assert cands[0] == "احنا"
    assert cands[-1] == "e7na"


def test_seed_and_manual_priority(tmp_path):
    d = Dictionary(seed={"momken": ["ممكن"]}, dict_path=tmp_path / "d.json")
    c = Converter(d)
    assert c.word("momken")[0] == "ممكن"
    d.add_manual("momken", "مكن")
    assert c.word("momken")[0] == "مكن"


def test_learned_beats_seed_and_can_reset(tmp_path):
    d = Dictionary(seed={"momken": ["ممكن"]}, dict_path=tmp_path / "d.json")
    d.record("momken", "مكن")
    assert Converter(d).word("momken")[0] == "مكن"
    d.clear_learned()
    assert Converter(d).word("momken")[0] == "ممكن"


def test_text_keeps_punctuation_numbers_and_arabic(tmp_path):
    c = Converter(Dictionary(dict_path=tmp_path / "d.json"))
    assert c.text("مرحبا shukran!") == "مرحبا شكرا!"
    assert c.text("e7na 3ayzeen 2ahwa, momken?") == "احنا عايزين قهوة, ممكن?"
    assert c.text("3ayz 2026 https://x.com") == "عايز 2026 https://x.com"


def test_digits_passthrough(tmp_path):
    c = Converter(Dictionary(seed={}, dict_path=tmp_path / "d.json"))
    assert c.word("2026") == ["2026"]
    assert c.text("3ayz 2026") == "عايز 2026"


def test_live_reload(tmp_path):
    d = Dictionary(seed={"momken": ["ممكن"]}, dict_path=tmp_path / "d.json")
    c = Converter(d)
    assert c.word("momken")[0] == "ممكن"
    Dictionary(dict_path=tmp_path / "d.json").add_manual("momken", "مكن")
    cands = c.word("momken")
    assert cands[0] == "مكن"
    assert "ممكن" in cands


def test_transliteration_latency():
    words = ["e7na", "delwa2ty", "ba2olak", "estannany", "el7a2ee2a", "mesta3gel", "wa-el-nas"]
    transliterate("e7na")  # warm mmap
    t0 = time.perf_counter()
    for w in words:
        transliterate(w, limit=8)
    avg_ms = (time.perf_counter() - t0) * 1000 / len(words)
    assert avg_ms < 15.0


def test_smart_english_tech_skip(tmp_path):
    c = Converter(Dictionary(dict_path=tmp_path / "d.json"))
    for tech in ("git", "docker", "API", "JSON", "camelCase", "snake_case", "notes.md", "geany"):
        assert c.word(tech) == [tech]
    # Short Yamli emphatics & Franco words must NOT be false-skipped
    assert c.word("maSr")[0] == "مصر"
    assert c.word("e7na")[0] == "احنا"
    assert c.text("e7na 3ayzeen git docker API delwa2ty") == "احنا عايزين git docker API دلوقتي"
    # Manual override beats smart skip
    c.d.add_manual("git", "جيت")
    assert c.word("git")[0] == "جيت"


def test_settings_store_and_preedit_attrs(tmp_path):
    from ayn.ibus_engine import _styled_preedit
    from ayn.settings import SettingsStore, save_settings

    sp = tmp_path / "settings.json"
    store = SettingsStore(sp)
    assert store.get("preedit_style") == "teal_dark"
    save_settings({"preedit_style": "amber_dark", "arabic_punctuation": True}, sp)
    assert store.get("preedit_style") == "amber_dark"
    assert store.get("arabic_punctuation") is True

    # Ensure preedit text attaches explicit attributes (fixes black-on-gray in Geany)
    t_teal = _styled_preedit("e7na", "teal_dark")
    assert t_teal.get_text() == "e7na"
    assert t_teal.get_attributes().get(0) is not None
    assert t_teal.get_attributes().get(1) is not None
    assert t_teal.get_attributes().get(2) is not None

    t_under = _styled_preedit("e7na", "underline")
    assert t_under.get_attributes().get(0) is not None
    assert t_under.get_attributes().get(1) is None


def test_dictionary_skip_and_removal_helpers(tmp_path):
    d = Dictionary(seed={}, dict_path=tmp_path / "d.json")
    d.add_skip("customword")
    assert d.is_skip("CustomWord")
    d.remove_skip("customword")
    assert not d.is_skip("customword")

    d.add_manual("bos", "بص")
    d.remove_manual("bos", "بص")
    assert "bos" not in d.manual

    d.record("e7na", "احنا")
    d.remove_learned("e7na", "احنا")
    assert "e7na" not in d.learned
