"""Readable names for dictionary ids such as ro_RO, en_GB, de_DE_frami or sr-Latn."""

from __future__ import annotations

import re

LANGUAGES = {
    "af": "Afrikaans", "an": "Aragonese", "ar": "Arabic", "as": "Assamese", "be": "Belarusian", "bg": "Bulgarian",
    "bn": "Bengali", "bo": "Tibetan", "br": "Breton", "bs": "Bosnian", "ca": "Catalan", "ckb": "Kurdish (Sorani)",
    "cs": "Czech", "cy": "Welsh", "da": "Danish", "de": "German", "el": "Greek", "en": "English", "eo": "Esperanto",
    "es": "Spanish", "et": "Estonian", "eu": "Basque", "fa": "Persian", "fi": "Finnish", "fo": "Faroese", "fr": "French",
    "ga": "Irish", "gd": "Scottish Gaelic", "gl": "Galician", "gu": "Gujarati", "gug": "Guaraní", "he": "Hebrew",
    "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian", "hy": "Armenian", "id": "Indonesian", "is": "Icelandic",
    "it": "Italian", "ka": "Georgian", "kk": "Kazakh", "kmr": "Kurdish (Kurmanji)", "kn": "Kannada", "ko": "Korean",
    "lb": "Luxembourgish", "lij": "Ligurian", "lo": "Lao", "lt": "Lithuanian", "lv": "Latvian", "mk": "Macedonian",
    "ml": "Malayalam", "mn": "Mongolian", "mr": "Marathi", "ms": "Malay", "mt": "Maltese", "nb": "Norwegian Bokmål",
    "ne": "Nepali", "nl": "Dutch", "nn": "Norwegian Nynorsk", "no": "Norwegian", "oc": "Occitan", "or": "Odia",
    "pa": "Punjabi", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sa": "Sanskrit",
    "si": "Sinhala", "sk": "Slovak", "sl": "Slovenian", "sq": "Albanian", "sr": "Serbian", "sv": "Swedish",
    "sw": "Swahili", "ta": "Tamil", "te": "Telugu", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "uz": "Uzbek", "vi": "Vietnamese",
}
REGIONS = {
    "AL": "Albania", "AR": "Argentina", "AT": "Austria", "AU": "Australia", "BA": "Bosnia and Herzegovina",
    "BD": "Bangladesh", "BG": "Bulgaria", "BO": "Bolivia", "BR": "Brazil", "BY": "Belarus", "CA": "Canada",
    "CH": "Switzerland", "CL": "Chile", "CO": "Colombia", "CR": "Costa Rica", "CU": "Cuba", "CZ": "Czechia",
    "DE": "Germany", "DK": "Denmark", "DO": "Dominican Republic", "EC": "Ecuador", "EE": "Estonia", "ES": "Spain",
    "FI": "Finland", "FR": "France", "GB": "United Kingdom", "GQ": "Equatorial Guinea", "GR": "Greece",
    "GT": "Guatemala", "HN": "Honduras", "HR": "Croatia", "HU": "Hungary", "ID": "Indonesia", "IL": "Israel",
    "IN": "India", "IR": "Iran", "IT": "Italy", "KR": "South Korea", "LA": "Laos", "LK": "Sri Lanka", "LV": "Latvia",
    "MN": "Mongolia", "MX": "Mexico", "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal",
    "PA": "Panama", "PE": "Peru", "PH": "Philippines", "PL": "Poland", "PR": "Puerto Rico", "PT": "Portugal",
    "PY": "Paraguay", "RO": "Romania", "RU": "Russia", "SE": "Sweden", "SI": "Slovenia", "SK": "Slovakia",
    "SV": "El Salvador", "TR": "Turkey", "TZ": "Tanzania", "UA": "Ukraine", "US": "United States", "UY": "Uruguay",
    "VE": "Venezuela", "VN": "Vietnam", "ZA": "South Africa",
}
VARIANTS = {"frami": "", "valencia": "Valencian", "official": "official spelling", "Latn": "Latin script",
            "classique": "classic", "moderne": "modern", "reforme1990": "1990 reform"}

_ID = re.compile(r"^([A-Za-z]{2,3})(?:[_-]([A-Za-z]{2}|Latn))?(?:[_-](.+))?$")


def language_code(ident: str) -> str:
    m = _ID.match(ident)
    return m.group(1).lower() if m else ident.lower()


def display_name(ident: str) -> str:
    """"ro_RO" -> "Romanian (Romania)"; unknown codes are shown as they are."""
    m = _ID.match(ident)
    if not m:
        return ident
    lang = LANGUAGES.get(m.group(1).lower())
    if lang is None:
        return ident
    notes = []
    for part in (m.group(2), m.group(3)):
        if not part:
            continue
        up = part.upper()
        if up in REGIONS and len(part) == 2:
            notes.append(REGIONS[up])
        else:
            v = VARIANTS.get(part, part)
            if v:
                notes.append(v)
    return f"{lang} ({', '.join(notes)})" if notes else lang
