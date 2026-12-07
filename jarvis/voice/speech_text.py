"""Text für die Sprachausgabe aufbereiten.

`SentenceChunker` zerlegt den gestreamten Antworttext in sprechbare Sätze, sobald sie vollständig
sind – so kann die Sprachausgabe beginnen, während das Modell noch schreibt. Codeblöcke werden
nicht vorgelesen (sie stehen im HUD/Terminal). `clean_for_speech` entfernt Markdown, Links und
Symbole und schreibt Abkürzungen und Einheiten aus, die die Sprachsynthese sonst buchstabiert.
"""

from __future__ import annotations

import re
import unicodedata

# Wörter vor einem Punkt, nach denen kein Satzende ist (kleingeschrieben, ohne Punkt).
ABBREVIATIONS = {
    "bzw", "ca", "dr", "nr", "usw", "evtl", "ggf", "inkl", "exkl", "max", "min", "mio", "mrd", "st", "str",
    "vgl", "etc", "zb", "dh", "ua", "uvm", "sog", "bspw", "jh", "jhd", "prof", "hr", "fr", "abs", "abb",
    "kap", "tel", "mr", "mrs", "ms", "vs", "eg", "ie", "approx", "no", "fig", "ff",
}
MONTHS = {"januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober",
          "november", "dezember", "jan", "feb", "mär", "apr", "jun", "jul", "aug", "sep", "sept", "okt",
          "nov", "dez"}

_BOUNDARY = re.compile(r"[.!?…]+[\"'“”»«)\]]*(?=\s)|\n")
_CLAUSE = re.compile(r"(?:[,;:]|\s[–—-])\s")


def _is_sentence_end(text: str, pos: int, end: int, final: bool = True) -> bool | None:
    """Prüft, ob der Treffer text[pos:end] wirklich ein Satzende ist (Abkürzungen, Ordnungszahlen).
    None = noch nicht entscheidbar, weil das folgende Wort erst teilweise da ist."""
    if text[pos] == "\n" or text[pos] in "!?…":
        return True
    # Wort direkt vor dem Punkt
    m = re.search(r"([\wÄÖÜäöüß.]+)$", text[:pos])
    word = (m.group(1) if m else "").lower()
    bare = word.replace(".", "")
    if not bare:
        return True
    if bare in ABBREVIATIONS or (len(bare) == 1 and bare.isalpha()):
        return False  # „z. B.“, „d. h.“, „Dr.“, Initialen
    if "." in word.strip("."):
        return False  # „z.B.“, „u.a.“, Versions-/Zahlenangaben wie „3.5.“
    if bare.isdigit() and len(bare) <= 2:
        # „am 6. Dezember“ / „der 3. Versuch“ sind Ordnungszahlen; „… kostet 6. Danach …“ nicht.
        nxt = re.match(r"\s+([\wÄÖÜäöüß]+)", text[end:])
        if not final and (nxt is None or end + nxt.end() >= len(text)):
            return None
        if nxt and (nxt.group(1).lower() in MONTHS or nxt.group(1)[0].islower() or nxt.group(1)[0].isdigit()):
            return False
    return True


class SentenceChunker:
    """Sammelt Text-Deltas und gibt vollständige, sprechbare Abschnitte zurück."""

    def __init__(self, first_min: int = 80, max_len: int = 240):
        self.first_min = first_min  # erster Abschnitt darf schon an einem Komma enden, wenn er so lang ist
        self.max_len = max_len
        self.buf = ""
        self.in_code = False
        self.emitted = 0

    def feed(self, delta: str) -> list[str]:
        self.buf += delta
        return self._drain(final=False)

    def flush(self) -> list[str]:
        out = self._drain(final=True)
        rest = "" if self.in_code else self.buf
        self.buf = ""
        self.in_code = False
        return out + self._emit(rest)

    # ------------------------------------------------------------------ intern
    def _emit(self, text: str) -> list[str]:
        text = text.strip()
        if not text or not re.search(r"\w", text):
            return []
        self.emitted += 1
        return [text]

    def _drain(self, final: bool) -> list[str]:
        out: list[str] = []
        while True:
            if self.in_code:
                i = self.buf.find("```")
                if i < 0:
                    # Codeblock-Inhalt verwerfen, aber ein angeschnittenes Ende-Zeichen behalten.
                    self.buf = "" if final else self.buf[-2:]
                    return out
                self.buf = self.buf[i + 3:]
                self.in_code = False
                continue
            fence = self.buf.find("```")
            text = self.buf if fence < 0 else self.buf[:fence]
            if fence < 0 and not final:
                # Möglicherweise angeschnittener Zaun am Ende zurückhalten.
                keep = len(text) - len(text.rstrip("`"))
                text = text[:len(text) - keep]
            consumed = self._split(text, out, final or fence >= 0)
            if fence >= 0:
                out.extend(self._emit(text[consumed:]))
                self.buf = self.buf[fence + 3:]
                self.in_code = True
                continue
            self.buf = self.buf[consumed:]
            return out

    def _split(self, text: str, out: list[str], final: bool) -> int:
        """Gibt vollständige Sätze aus `text` aus und liefert, wie viele Zeichen verbraucht wurden."""
        start = 0
        for m in _BOUNDARY.finditer(text):
            if m.end() <= start:
                continue
            verdict = _is_sentence_end(text, m.start(), m.end(), final)
            if verdict is None:
                return start  # auf das nächste Wort warten
            if not verdict:
                continue
            out.extend(self._long(text[start:m.end()]))
            start = m.end()
        rest = text[start:]
        # Kein Satzende in Sicht: lange Passagen an Teilsatzgrenzen teilen, damit die Ausgabe früh beginnt.
        limit = self.first_min if self.emitted == 0 and not out else self.max_len
        if not final and len(rest) > limit:
            cut = self._clause_cut(rest, limit)
            if cut:
                out.extend(self._emit(rest[:cut]))
                start += cut
        return start

    def _long(self, sentence: str) -> list[str]:
        parts = []
        while len(sentence) > self.max_len:
            cut = self._clause_cut(sentence, self.max_len) or sentence.rfind(" ", 0, self.max_len)
            if cut <= 0:
                break
            parts.extend(self._emit(sentence[:cut]))
            sentence = sentence[cut:]
        return parts + self._emit(sentence)

    @staticmethod
    def _clause_cut(text: str, limit: int) -> int:
        cut = 0
        for m in _CLAUSE.finditer(text):
            if m.end() > limit and cut:
                break
            cut = m.end()
        return cut if cut >= 20 else 0


# ---------------------------------------------------------------------- Bereinigung
_REPLACE_DE = [
    (r"\bz\.\s?B\.", "zum Beispiel"), (r"\bd\.\s?h\.", "das heißt"), (r"\bu\.\s?a\.", "unter anderem"),
    (r"\bbzw\.", "beziehungsweise"), (r"\bca\.", "circa"), (r"\busw\.", "und so weiter"),
    (r"\binkl\.", "inklusive"), (r"\bggf\.", "gegebenenfalls"), (r"\bevtl\.", "eventuell"),
    (r"\bvgl\.", "vergleiche"), (r"\bNr\.", "Nummer"), (r"\bmax\.", "maximal"), (r"\bmin\.", "mindestens"),
    (r"(?<=\d)\s?°C\b", " Grad Celsius"), (r"(?<=\d)\s?°", " Grad"), (r"(?<=\d)\s?%", " Prozent"),
    (r"(?<=\d)\s?TB\b", " Terabyte"), (r"(?<=\d)\s?GB\b", " Gigabyte"), (r"(?<=\d)\s?MB\b", " Megabyte"),
    (r"(?<=\d)\s?GHz\b", " Gigahertz"), (r"(?<=\d)\s?MHz\b", " Megahertz"), (r"(?<=\d)\s?ms\b", " Millisekunden"),
    (r"(?<=\d)\s?km/h\b", " Kilometer pro Stunde"), (r"(?<=\d)\s?W\b", " Watt"), (r"(?<=\d)\s?GB/s\b", " Gigabyte pro Sekunde"),
    (r"/s\b", " pro Sekunde"), (r"\s&\s", " und "), (r"\bca\b", "circa"),
]
_REPLACE_EN = [
    (r"\be\.\s?g\.", "for example"), (r"\bi\.\s?e\.", "that is"), (r"\betc\.", "et cetera"),
    (r"(?<=\d)\s?°C\b", " degrees Celsius"), (r"(?<=\d)\s?%", " percent"), (r"(?<=\d)\s?GB\b", " gigabytes"),
    (r"(?<=\d)\s?MB\b", " megabytes"), (r"(?<=\d)\s?TB\b", " terabytes"), (r"(?<=\d)\s?GHz\b", " gigahertz"),
    (r"(?<=\d)\s?ms\b", " milliseconds"), (r"/s\b", " per second"), (r"\s&\s", " and "),
]


def clean_for_speech(text: str, lang: str = "de") -> str:
    """Entfernt Markdown/Links/Symbole und schreibt Abkürzungen aus."""
    t = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)                 # Codeblöcke
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)                      # Bilder
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                       # Links → Linktext
    t = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*", r"\1", t)            # nackte URLs → Domain
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)                  # Überschriften
    t = re.sub(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+", "", t, flags=re.M)      # Listenpunkte
    t = re.sub(r"^\s*\|?[-:| ]{3,}\|?\s*$", "", t, flags=re.M)           # Tabellen-Trennzeilen
    t = t.replace("|", ", ")
    t = re.sub(r"\s*[→⇒➜]\s*", ", ", t)
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t)                            # fett
    t = re.sub(r"(?<![\w*])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w*])", r"\1", t)  # kursiv
    t = re.sub(r"`([^`]*)`", r"\1", t)                                  # Inline-Code
    for pat, rep in (_REPLACE_EN if lang == "en" else _REPLACE_DE):
        t = re.sub(pat, rep, t)
    t = "".join(ch for ch in t if unicodedata.category(ch) not in {"So", "Sk", "Cs", "Co"})  # Emojis, Symbole
    t = re.sub(r"\s*\n\s*", " ", t)
    t = re.sub(r"\s{2,}", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r"^[\s,;:]+", "", t)
    return t.strip()


# --- Zahlen und Buchstaben ausschreiben -----------------------------------------------------------------
# Pocket TTS liest keine Ziffern (aus „96 Prozent“ wurde „mehr Prozent“). Zahlen, Uhrzeiten, Datumsangaben und
# einzelne Großbuchstaben („Laufwerk C“) werden deshalb vorher in Wörter umgewandelt.
_DE_ONES = ["null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf",
            "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
_DE_TENS = ["", "", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]
_DE_MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
              "November", "Dezember"]
_DE_LETTERS = {"A": "A", "B": "Be", "C": "Ze", "D": "De", "E": "E", "F": "Ef", "G": "Ge", "H": "Ha", "I": "I",
               "J": "Jott", "K": "Ka", "L": "El", "M": "Em", "N": "En", "O": "O", "P": "Pe", "Q": "Ku", "R": "Er",
               "S": "Es", "T": "Te", "U": "U", "V": "Fau", "W": "We", "X": "Ix", "Y": "Üpsilon", "Z": "Zett"}
_DE_FEMININE = {"minute", "sekunde", "stunde", "woche", "datei", "nachricht", "frage", "aufgabe", "million",
                "milliarde", "sache", "meldung", "warnung"}
_EN_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
            "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_de(n: int, final: bool = True) -> str:
    """Ganze Zahl als deutsches Zahlwort. final=False: „ein“ statt „eins“ (einhundertein-tausend)."""
    if n < 0:
        return "minus " + number_de(-n)
    if n < 20:
        return ("eins" if final else "ein") if n == 1 else _DE_ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _DE_TENS[tens] if not ones else ("ein" if ones == 1 else _DE_ONES[ones]) + "und" + _DE_TENS[tens]
    if n < 1000:
        h, r = divmod(n, 100)
        return ("ein" if h == 1 else _DE_ONES[h]) + "hundert" + (number_de(r, final) if r else "")
    if n < 10 ** 6:
        k, r = divmod(n, 1000)
        return number_de(k, False) + "tausend" + (number_de(r, final) if r else "")
    for size, one, many in ((10 ** 9, "eine Milliarde", "Milliarden"), (10 ** 6, "eine Million", "Millionen")):
        if size <= n < size * 1000:
            m, r = divmod(n, size)
            head = one if m == 1 else f"{number_de(m, False)} {many}"
            return head + (f" {number_de(r, final)}" if r else "")
    return " ".join(_DE_ONES[int(d)] for d in str(n))


def ordinal_de(n: int, ending: str = "te") -> str:
    """7 → „siebte“ (ending „ten“ → „siebten“)."""
    special = {1: "ers", 3: "drit", 7: "sieb", 8: "ach"}
    if n < 20:
        return special.get(n, number_de(n)) + ending
    return number_de(n) + "s" + ending


def year_de(y: int) -> str:
    return number_de(y // 100) + "hundert" + (number_de(y % 100) if y % 100 else "") if 1100 <= y < 2000 \
        else number_de(y)


def number_en(n: int) -> str:
    if n < 0:
        return "minus " + number_en(-n)
    if n < 20:
        return _EN_ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _EN_TENS[tens] + (f"-{_EN_ONES[ones]}" if ones else "")
    if n < 1000:
        h, r = divmod(n, 100)
        return f"{_EN_ONES[h]} hundred" + (f" and {number_en(r)}" if r else "")
    for size, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if size <= n < size * 1000:
            m, r = divmod(n, size)
            return f"{number_en(m)} {word}" + ((" and " if r < 100 else " ") + number_en(r) if r else "")
    return " ".join(_EN_ONES[int(d)] for d in str(n))


def _date_ending(before: str) -> tuple[str, str]:
    """Artikel/Endung je nach vorigem Wort: „am siebten“, „der siebte“, sonst „siebter“."""
    w = before.strip().split()[-1].lower() if before.strip() else ""
    if w in {"am", "vom", "zum", "beim", "den", "dem", "seit", "bis", "ab"}:
        return "", "ten"
    if w in {"der", "die", "das"}:
        return "", "te"
    return "", "ter"


def spell_out(text: str, lang: str = "de") -> str:
    """Schreibt Zahlen, Uhrzeiten, Datumsangaben und einzelne Buchstaben als Wörter aus."""
    if lang == "en":
        t = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f"{number_en(int(m[1]))} " + (
            "o'clock" if m[2] == "00" else (f"oh {number_en(int(m[2]))}" if m[2][0] == "0" else number_en(int(m[2])))),
            text)
        t = re.sub(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\w])", lambda m: number_en(
            int(m[1].replace(",", ""))) + (" point " + " ".join(_EN_ONES[int(d)] for d in m[2]) if m[2] else ""), t)
        return t

    def version(m: re.Match) -> str:
        parts = m[1].split(".")
        if len(parts) == 3 and len(parts[2]) == 4 and 1 <= int(parts[0]) <= 31 and 1 <= int(parts[1]) <= 12:
            return m[0]  # Datum, wird unten behandelt
        if len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:]):
            return m[0]  # Tausenderpunkte (1.234.567)
        return " Punkt ".join(number_de(int(p)) for p in parts)

    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: f"{m[3]}.{m[2]}.{m[1]}", text)       # ISO-Datum
    t = re.sub(r"(?<![\w.])v?(\d+(?:\.\d+){2,})(?![\w]|\.\d)", version, t)                  # Version 0.1.0
    t = re.sub(r"(?<=\d)\s*[–-]\s*(?=\d)", " bis ", t)                                       # 10–15
    t = re.sub(r"(?<![\w])[-−](?=\d)", "minus ", t)                                         # −5 Grad
    src = t

    def date(m: re.Match) -> str:
        _, ending = _date_ending(src[:m.start()])
        day, month = int(m[1]), int(m[2])
        if not (1 <= day <= 31 and 1 <= month <= 12):
            return m[0]
        out = f"{ordinal_de(day, ending)} {_DE_MONTHS[month - 1]}"
        return out + (f" {year_de(int(m[3]))}" if m[3] else "")

    t = re.sub(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})?(?![\d])", date, src)
    t = re.sub(r"(?<![\d.])(\d{1,2})\.\s+(?=(?:" + "|".join(_DE_MONTHS) + r")\b)",
               lambda m: ordinal_de(int(m[1]), _date_ending(t[:m.start()])[1]) + " ", t)

    def clock(m: re.Match) -> str:
        h, mi = int(m[1]), int(m[2])
        if h > 24 or mi > 59:
            return m[0]
        return f"{number_de(h, False)} Uhr" + (f" {number_de(mi)}" if mi else "")

    t = re.sub(r"\b(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*Uhr\b)?", clock, t)
    # Jahreszahlen nach Monat oder „Jahr“: „neunzehnhundertneunundneunzig“ statt „eintausendneunhundert…“
    t = re.sub(r"\b((?:" + "|".join(_DE_MONTHS) + r"|Jahr|Jahre|Jahres)\s+)(\d{4})\b",
               lambda m: m[1] + year_de(int(m[2])), t)

    def num(m: re.Match) -> str:
        whole = m[1].replace(".", "").replace("\u202f", "").replace(" ", "")
        frac = m[2] or m[3]
        if frac is not None:
            return f"{number_de(int(whole))} Komma " + " ".join(_DE_ONES[int(d)] for d in frac)
        n = int(whole)
        following = t[m.end():].lstrip()
        nxt = re.match(r"[A-Za-zÄÖÜäöüß]+", following)
        if n == 1 and nxt:  # „ein Gigabyte“, „eine Minute“
            return "eine" if nxt[0].lower() in _DE_FEMININE else "ein"
        return number_de(n)

    t = re.sub(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+)|\.(\d{1,2}))?(?![\w]|[.,]\d)", num, t)
    t = re.sub(r"(?<![\w.\\])([A-Z]):\\?(?=\s|[,.;!?]|$)", lambda m: _DE_LETTERS[m[1]], t)   # Laufwerk C:\
    t = re.sub(r"(?<![\w.:\\-])([B-HJ-NP-TV-Z])(?![\w:\\-])", lambda m: _DE_LETTERS[m[1]], t)  # einzelner Buchstabe
    return t


# --- Gesprächsende erkennen ---------------------------------------------------------------------------
# Eine Äußerung beendet das Gespräch nur, wenn sie AUSSCHLIESSLICH aus solchen Wörtern besteht
# („Nein, nix mehr.“, „Danke, das war's.“, „Ciao!“). Sobald ein anderes Wort vorkommt („Nein, ich meinte das
# andere Laufwerk“) oder es eine Frage ist („Ist das alles?“), ist es eine normale Anfrage.
_FAREWELL_CORE = {"ciao", "tschüss", "tschüs", "tschau", "tschö", "bye", "goodbye", "nacht", "night",
                  "wiedersehen", "später", "later", "morgen"}
_DISMISS_CORE = {"nein", "nee", "nö", "no", "nope", "danke", "dankeschön", "dank", "thanks", "thank",
                 "nichts", "nix", "nothing", "wars", "alles", "all", "passt", "stopp", "stop", "ende", "schluss",
                 "beenden", "beende", "standby", "bereitschaft", "abbrechen", "cancel", "vergiss", "egal",
                 "nevermind", "mind"}
_CLOSING_FILLER = {"jarvis", "sir", "ja", "ok", "okay", "gut", "alright", "schon", "mehr", "more", "das", "war",
                   "es", "ist", "wäre", "that", "thats", "it", "is", "erstmal", "erst", "mal", "nicht", "fürs",
                   "erste", "vielen", "schön", "you", "very", "much", "gute", "good", "bis", "dann", "bald",
                   "auf", "see", "never", "gespräch", "in", "die", "geh", "gehe", "wieder", "und", "for", "now"}


def closing_kind(text: str) -> str | None:
    """'farewell' (Verabschiedung: kurz antworten, dann Bereitschaft), 'dismiss' (sofort Bereitschaft, keine
    Antwort) oder None (normale Anfrage)."""
    t = text.strip().lower()
    if not t or t.endswith("?"):
        return None
    words = re.findall(r"[a-zäöüß]+", t.replace("'", "").replace("’", ""))
    if not words or len(words) > 8:
        return None
    if any(w not in _FAREWELL_CORE | _DISMISS_CORE | _CLOSING_FILLER for w in words):
        return None
    if any(w in _FAREWELL_CORE for w in words):
        return "farewell"
    if any(w in _DISMISS_CORE for w in words):
        return "dismiss"
    return None
