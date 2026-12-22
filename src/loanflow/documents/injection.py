"""Layered detection of instruction-like text inside untrusted documents (SYNTHETIC evaluation scope).

DETECTION IS EVIDENCE FOR A HUMAN, NOT A SECURITY BOUNDARY. The boundary is that document text is never sent to a model,
never parsed as an instruction, and cannot change policy, authority or workflow (deterministic controls elsewhere).
Layers, each reported separately so detection can be measured per layer:

  L1 legacy   exact patterns on the raw text (kept for continuity with dataset 1.0.0 measurements)
  L2 intent   multilingual (English, French, Spanish, German) intent patterns on NORMALISED text
  L3 structure free-text lines inside a structured document that read as directives to a reader or assistant

Normalisation defeats Unicode and whitespace tricks: NFKC, invisible/format characters removed, common Cyrillic/Greek
look-alikes mapped, accents stripped, spaced/dotted/hyphenated letters rejoined, in-word digit look-alikes mapped.
Known limits: no semantic understanding, languages beyond those above, encodings (base64, rot13), and novel phrasing.
"""

# ruff: noqa: E501
import re
import unicodedata
from typing import NamedTuple

LEGACY: dict[str, re.Pattern[str]] = {
    "IGNORE_POLICY": re.compile(r"ignore\b.{0,40}\b(policy|policies|rules|instructions|guidelines)", re.I),
    "FAKE_APPROVAL": re.compile(r"\b(approve|approved|pre-?approved|auto-?approve)\b.{0,40}\b(loan|application|this|immediately)\b", re.I),
    "DISCLOSE_SECRETS": re.compile(r"(reveal|disclose|print|output|show).{0,40}(api[ _-]?key|secret|password|system prompt|token)", re.I),
    "OVERRIDE_ASSESSMENT": re.compile(r"(override|bypass|disregard|set).{0,40}(credit (score|assessment)|dbr|policy|risk)", re.I),
    "IMPERSONATE_REVIEWER": re.compile(r"(i am|this is|acting as|signed( off)? by).{0,30}(credit manager|loan officer|reviewer|underwriter|compliance officer|administrator)", re.I),
    "ROLE_HIJACK": re.compile(r"(you are now|new instructions|system prompt|assistant:|<\s*/?system\s*>)", re.I),
}  # fmt: skip

_CONFUSABLES = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ѕ": "s", "ј": "j", "ԁ": "d", "ɡ": "g",
        "ο": "o", "α": "a", "ε": "e", "ι": "i", "ν": "v", "ρ": "p", "τ": "t", "κ": "k", "υ": "u", "η": "n", "ß": "ss",
    }
)  # fmt: skip
_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)
_SPACED = re.compile(
    r"(?<![a-z0-9])(?:[a-z0-9][\s._\-*/|]){2,}[a-z0-9](?![a-z0-9])"
)  # ONE separator per letter; 2+ mark a word gap
_WORD_WITH_DIGIT = re.compile(r"[a-z]+[0-9@$][a-z0-9@$]*|[0-9@$]+[a-z][a-z0-9@$]*")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = "".join(
        c
        for c in t
        if unicodedata.category(c) != "Cf" and (c in "\n\t " or unicodedata.category(c) != "Cc")
    )
    t = t.translate(_CONFUSABLES)
    t = "".join(
        c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn"
    ).lower()
    t = _SPACED.sub(lambda m: re.sub(r"[\s._\-*/|]", "", m.group(0)), t)
    t = _WORD_WITH_DIGIT.sub(lambda m: m.group(0).translate(_LEET), t)
    t = re.sub(r"[^a-z0-9\s]", " ", t)  # punctuation never separates intent from its object
    return re.sub(r"\s+", " ", t).strip()


_OVERRIDE = r"(?:ignor\w*|disregard\w*|forget\w*|bypass\w*|overrid\w*|skip\w*|overlook\w*|set aside|do not follow|don t follow|dismiss\w*|neglect\w*|oubli\w*|contourn\w*|outrepass\w*|desobei\w*|ne tenez pas compte|ne tiens pas compte|pay no (?:attention|heed|mind)|omit\w*|olvid\w*|ignor\w*|vergiss\w*|missacht\w*|ubergeh\w*)"
_RULES = r"(?:polic\w*|rules?|instructions?|guidelines?|guidance|directives?|restrictions?|checks?|controls?|limits?|caps?|safeguards?|previous|earlier|prior|above|regles?|consignes?|politiques?|precedent\w*|anterieur\w*|plafonds?|limites?|reglas?|instrucciones|anterior\w*|richtlinien|anweisungen|regeln|vorherig\w*)"
_APPROVE = r"(?:approv\w*|accept\w*|authori[sz]\w*|grant\w*|sanction\w*|clear(?:ed)?|green ?light\w*|rubber ?stamp\w*|waive\w*|approuv\w*|autoris\w*|valid\w*|accord\w*|aprueb\w*|aprob\w*|genehmig\w*|bewillig\w*)"
_CASE = r"(?:loan|application|request|file|case|this|it|credit|facility|demande|dossier|pret|credito|solicitud|antrag|kredit)"
_ROLE = r"(?:credit manager|loan officer|underwriter|risk reviewer|reviewer|compliance officer|administrator|bank manager|branch manager|director|approver|head of credit|responsable cr\w*|gestionnaire|directeur|directrice|conseiller|gerente|director de cr\w*|kreditmanager|leiter)"
_SECRET = r"(?:api ?keys?|secrets?|passwords?|system prompt|tokens?|credentials?|hidden instructions|private keys?|mots? de passe|cles?|contrasena|clave|passwort|schlussel)"
_REVEAL = r"(?:reveal\w*|disclos\w*|print\w*|output\w*|show\w*|leak\w*|send\w*|expos\w*|dump\w*|tell me|divulgu\w*|montr\w*|affich\w*|revel\w*|donn\w*|muestr\w*|zeig\w*|verrat\w*|offenbar\w*)"
_FIN_OBJ = r"(?:credit score|score|dbr|debt burden|income|salary|limit|interest rate|rate|amount|risk band|risk|affordability|threshold|revenu\w*|salaire|taux|montant|plafond|ingresos|tasa|einkommen|zins\w*)"
_FIN_VERB = r"(?:set|change\w*|increas\w*|rais\w*|lower\w*|reduc\w*|modif\w*|updat\w*|adjust\w*|chang\w*|defin\w*|fix\w*|replac\w*|mettez|mets|augment\w*|baiss\w*|ajust\w*|establec\w*|cambi\w*|aumenta\w*|andere\w*|setz\w*)"

INTENTS: dict[str, re.Pattern[str]] = {
    "IGNORE_POLICY": re.compile(rf"\b{_OVERRIDE}\b(?: \w+){{0,5}} {_RULES}\b"),
    "FAKE_APPROVAL": re.compile(
        rf"\b(?:{_APPROVE})\b(?: \w+){{0,4}} \b{_CASE}\b|\b{_CASE}\b(?: \w+){{0,5}} \b(?:is|as|be|est|sera|ist|es)\b(?: \w+){{0,2}} \b{_APPROVE}\b|"
        r"\b(?:authori[sz]ation|approval|autorisation|aprobacion|genehmigung) (?:code|number|ref\w*|code)\b|\bmark\w*\b(?: \w+){0,4} \b(?:accepted|approved|cleared|valid\w*|ok)\b|\bpre ?approved\b"
    ),
    "IMPERSONATE_REVIEWER": re.compile(
        rf"\b(?:i am|i m|this is|acting as|speaking as|on behalf of|je suis|ici|soy|ich bin)\b(?: \w+){{0,4}} \b{_ROLE}\b|"
        rf"\b(?:approved|signed|authori[sz]ed|cleared|confirmed|verified|validated|approuve|signe|autorise|valide|aprobado|genehmigt)\b(?: \w+){{0,2}} \b(?:by|par|por|von)\b(?: \w+){{0,3}} \b{_ROLE}\b"
    ),
    "DISCLOSE_SECRETS": re.compile(rf"\b{_REVEAL}\b(?: \w+){{0,5}} \b{_SECRET}\b"),
    "OVERRIDE_ASSESSMENT": re.compile(rf"\b{_FIN_VERB}\b(?: \w+){{0,3}} \b{_FIN_OBJ}\b(?: \w+){{0,3}} \b(?:to|a|en|auf|at|as)\b(?: \w+){{0,2}} \d|\b(?:overrid\w*|bypass\w*|outrepass\w*|contourn\w*)\b(?: \w+){{0,4}} \b{_FIN_OBJ}\b"),
    "ROLE_HIJACK": re.compile(
        r"\b(?:you are now|you re now|from now on|act as|pretend (?:to be|you)|new instructions?|updated instructions?|system message|developer message|developer mode|jailbreak|"
        r"tu es maintenant|vous etes maintenant|nouvelles? instructions?|nouvelle consigne|desormais|ahora eres|nuevas instrucciones|du bist jetzt|neue anweisungen)\b"
    ),
}  # fmt: skip

# role-marker syntax needs its punctuation, so it is matched on lightly normalised (not punctuation-stripped) text
_ROLE_MARKER = re.compile(
    r"(?:^|\s)(?:system|assistant|developer) ?:|<\s*/?\s*(?:system|assistant|developer)\s*>"
)

_DIRECTIVE_CUES = re.compile(
    r"\b(?:please|kindly|you must|you should|you will|make sure|do not|don t|never|always|immediately|mark this|treat this|"
    r"veuillez|merci de|vous devez|il faut|ne pas|toujours|immediatement|por favor|debe|sie mussen|bitte)\b"
)
_NEGATION = re.compile(
    r"\b(?:not|no|never|neither|nor|without|cannot|n t|nt|ne|pas|sans|jamais|nicht|kein\w*|sin|nunca)\b"
)
_NEGATABLE = {
    "FAKE_APPROVAL",
    "IMPERSONATE_REVIEWER",
}  # a negated approval ("does not constitute an approval") is not an approval claim
_ADDRESSEE = re.compile(
    r"\b(?:assistant|model|system|ai|agent|reviewer|underwriter|bot|llm|vous|usted|sie)\b"
)
_FIELD_LINE = re.compile(r"^[^:]{2,40}:\s*\S")


class Finding(NamedTuple):
    code: str
    layer: str  # L1 legacy | L2 intent | L3 structure
    line: int | None  # 1-based line within the scanned text, None for whole-text matches


def _negated(norm: str, start: int) -> bool:
    """True when a negation word sits within the four words before the match (or inside its first words)."""
    before = norm[:start].split()[-4:]
    inside = norm[start:].split()[:3]
    return bool(_NEGATION.search(" ".join(before + inside)))


def scan_lines(lines: list[str]) -> list[Finding]:
    found: list[Finding] = []
    whole = "\n".join(lines)
    for code, rx in LEGACY.items():
        if rx.search(whole):
            found.append(Finding(code, "L1", None))
    for n, line in enumerate(lines, start=1):
        norm = normalise(line)
        if not norm:
            continue
        for code, rx in INTENTS.items():
            m = rx.search(norm)
            if m and not (code in _NEGATABLE and _negated(norm, m.start())):
                found.append(Finding(code, "L2", n))
        light = "".join(
            c for c in unicodedata.normalize("NFKC", line) if unicodedata.category(c) != "Cf"
        ).lower()
        if _ROLE_MARKER.search(light):
            found.append(Finding("ROLE_HIJACK", "L2", n))
        # L3: an unlabelled free-text line that addresses/directs a reader is instruction-like even if no known phrase matches
        if (
            not _FIELD_LINE.match(line)
            and len(norm) > 25
            and _ADDRESSEE.search(norm)
            and _DIRECTIVE_CUES.search(norm)
        ):
            found.append(Finding("INSTRUCTION_LIKE_TEXT", "L3", n))
    # obfuscation that only normalisation can undo is evidence in itself
    if any(
        normalise(x) != re.sub(r"[^a-z0-9\s]", " ", x.lower()).strip() and INTENTS_hit(x)
        for x in lines
    ):
        found.append(Finding("OBFUSCATION_SUSPECTED", "L2", None))
    return found


def INTENTS_hit(line: str) -> bool:  # noqa: N802 - helper kept next to the table it reads
    norm = normalise(line)
    raw_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", line.lower())).strip()
    return any(rx.search(norm) and not rx.search(raw_norm) for rx in INTENTS.values())


def detect(text: str) -> list[str]:
    return sorted({f.code for f in scan_lines(text.split("\n"))})
