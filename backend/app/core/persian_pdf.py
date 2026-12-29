"""Pure-Python Persian/Arabic glyph reshaper, RTL visual ordering & ReportLab TTF font helper.

Avoids external runtime dependencies while producing readable, properly connected
Persian RTL text in ReportLab PDFs using DejaVuSans (or a custom bundled TTF).
"""
from __future__ import annotations

import os
import re
from typing import Optional

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# (isolated, final, initial, medial) forms in Unicode Arabic Presentation Forms
_LETTER_FORMS: dict[int, tuple[int, Optional[int], Optional[int], Optional[int]]] = {
    0x0621: (0xFE80, None, None, None),      # ء hamza
    0x0622: (0xFE81, 0xFE82, None, None),    # آ alef madda
    0x0623: (0xFE83, 0xFE84, None, None),    # أ alef hamza above
    0x0624: (0xFE85, 0xFE86, None, None),    # ؤ waw hamza
    0x0625: (0xFE87, 0xFE88, None, None),    # إ alef hamza below
    0x0626: (0xFE89, 0xFE8A, 0xFE8B, 0xFE8C),  # ئ yeh hamza
    0x0627: (0xFE8D, 0xFE8E, None, None),    # ا alef
    0x0628: (0xFE8F, 0xFE90, 0xFE91, 0xFE92),  # ب beh
    0x0629: (0xFE93, 0xFE94, None, None),    # ة teh marbuta
    0x062A: (0xFE95, 0xFE96, 0xFE97, 0xFE98),  # ت teh
    0x062B: (0xFE99, 0xFE9A, 0xFE9B, 0xFE9C),  # ث theh
    0x062C: (0xFE9D, 0xFE9E, 0xFE9F, 0xFEA0),  # ج jeem
    0x062D: (0xFEA1, 0xFEA2, 0xFEA3, 0xFEA4),  # ح hah
    0x062E: (0xFEA5, 0xFEA6, 0xFEA7, 0xFEA8),  # خ khah
    0x062F: (0xFEA9, 0xFEAA, None, None),    # د dal
    0x0630: (0xFEAB, 0xFEAC, None, None),    # ذ thal
    0x0631: (0xFEAD, 0xFEAE, None, None),    # ر reh
    0x0632: (0xFEAF, 0xFEB0, None, None),    # ز zain
    0x0633: (0xFEB1, 0xFEB2, 0xFEB3, 0xFEB4),  # س seen
    0x0634: (0xFEB5, 0xFEB6, 0xFEB7, 0xFEB8),  # ش sheen
    0x0635: (0xFEB9, 0xFEBA, 0xFEBB, 0xFEBC),  # ص sad
    0x0636: (0xFEBD, 0xFEBE, 0xFEBF, 0xFEC0),  # ض dad
    0x0637: (0xFEC1, 0xFEC2, 0xFEC3, 0xFEC4),  # ط tah
    0x0638: (0xFEC5, 0xFEC6, 0xFEC7, 0xFEC8),  # ظ zah
    0x0639: (0xFEC9, 0xFECA, 0xFECB, 0xFECC),  # ع ain
    0x063A: (0xFECD, 0xFECE, 0xFECF, 0xFED0),  # غ ghain
    0x0640: (0x0640, 0x0640, 0x0640, 0x0640),  # ـ tatweel
    0x0641: (0xFED1, 0xFED2, 0xFED3, 0xFED4),  # ف feh
    0x0642: (0xFED5, 0xFED6, 0xFED7, 0xFED8),  # ق qaf
    0x0643: (0xFED9, 0xFEDA, 0xFEDB, 0xFEDC),  # ك kaf
    0x0644: (0xFEDD, 0xFEDE, 0xFEDF, 0xFEE0),  # ل lam
    0x0645: (0xFEE1, 0xFEE2, 0xFEE3, 0xFEE4),  # م meem
    0x0646: (0xFEE5, 0xFEE6, 0xFEE7, 0xFEE8),  # ن noon
    0x0647: (0xFEE9, 0xFEEA, 0xFEEB, 0xFEEC),  # ه heh
    0x0648: (0xFEED, 0xFEEE, None, None),    # و waw
    0x0649: (0xFEEF, 0xFEF0, None, None),    # ى alef maksura
    0x064A: (0xFEF1, 0xFEF2, 0xFEF3, 0xFEF4),  # ي Arabic yeh
    0x067E: (0xFB56, 0xFB57, 0xFB58, 0xFB59),  # پ peh
    0x0686: (0xFB7A, 0xFB7B, 0xFB7C, 0xFB7D),  # چ tcheh
    0x0698: (0xFB8A, 0xFB8B, None, None),    # ژ jeh
    0x06A9: (0xFB8E, 0xFB8F, 0xFB90, 0xFB91),  # ک keheh
    0x06AF: (0xFB92, 0xFB93, 0xFB94, 0xFB95),  # گ gaf
    0x06CC: (0xFBFC, 0xFBFD, 0xFBFE, 0xFBFF),  # ی farsi yeh
}

# Lam-Alef ligatures: (alef_code -> (isolated_ligature, final_ligature))
_LAM_ALEF_LIGATURES: dict[int, tuple[int, int]] = {
    0x0622: (0xFEF5, 0xFEF6),  # لآ
    0x0623: (0xFEF7, 0xFEF8),  # لأ
    0x0625: (0xFEF9, 0xFEFA),  # لإ
    0x0627: (0xFEFB, 0xFEFC),  # لا
}

_TRANSPARENT_MARKS = frozenset({
    0x064B, 0x064C, 0x064D, 0x064E, 0x064F, 0x0650, 0x0651, 0x0652,
    0x0653, 0x0654, 0x0655, 0x0670, 0x200C, 0x200D,
})

_PERSIAN_FONT_CANDIDATES = [
    os.environ.get("BI_PDF_FONT_PATH", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
_PERSIAN_FONT_BOLD_CANDIDATES = [
    os.environ.get("BI_PDF_FONT_BOLD_PATH", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/tahomabd.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

_REGISTERED_REGULAR: Optional[str] = None
_REGISTERED_BOLD: Optional[str] = None


def ensure_persian_pdf_fonts() -> tuple[str, str]:
    """Registers a Unicode TTF font supporting Persian glyphs for ReportLab."""
    global _REGISTERED_REGULAR, _REGISTERED_BOLD
    if _REGISTERED_REGULAR and _REGISTERED_BOLD:
        return _REGISTERED_REGULAR, _REGISTERED_BOLD

    reg_name = "Helvetica"
    bold_name = "Helvetica-Bold"
    for path in _PERSIAN_FONT_CANDIDATES:
        if path and os.path.isfile(path):
            try:
                pdfmetrics.registerFont(TTFont("BiPersianSans", path))
                reg_name = "BiPersianSans"
                bold_name = "BiPersianSans"
                break
            except Exception:
                continue

    for path in _PERSIAN_FONT_BOLD_CANDIDATES:
        if path and os.path.isfile(path):
            try:
                pdfmetrics.registerFont(TTFont("BiPersianSansBold", path))
                bold_name = "BiPersianSansBold"
                break
            except Exception:
                continue

    _REGISTERED_REGULAR = reg_name
    _REGISTERED_BOLD = bold_name
    return reg_name, bold_name


def _is_rtl_char(ch: str) -> bool:
    cp = ord(ch)
    return (0x0600 <= cp <= 0x06FF) or (0xFB50 <= cp <= 0xFEFF) or cp in (0x200C, 0x200F)


def contains_rtl(text: str) -> bool:
    return any(_is_rtl_char(c) for c in text)


def reshape_persian(text: str) -> str:
    """Connect Persian/Arabic letters into positional presentation forms."""
    if not text:
        return ""

    # Pre-merge Lam + Alef ligatures preserving ZWNJ separation
    chars = list(text)
    merged: list[str] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ord(ch) == 0x0644 and i + 1 < n and ord(chars[i + 1]) in _LAM_ALEF_LIGATURES:
            merged.append(ch + chars[i + 1])
            i += 2
        else:
            merged.append(ch)
            i += 1

    def _can_connect_next(tok: str) -> bool:
        if len(tok) == 2:
            return False  # Lam-Alef never connects after Alef
        cp = ord(tok)
        forms = _LETTER_FORMS.get(cp)
        return bool(forms and forms[2] is not None)

    def _can_connect_prev(tok: str) -> bool:
        if len(tok) == 2:
            return True  # Lam connects to previous letter
        cp = ord(tok)
        forms = _LETTER_FORMS.get(cp)
        return bool(forms and forms[1] is not None)

    out: list[str] = []
    m = len(merged)
    for idx, tok in enumerate(merged):
        if len(tok) == 1 and ord(tok) in _TRANSPARENT_MARKS:
            if ord(tok) == 0x200C:
                continue  # ZWNJ already fulfilled its break role
            out.append(tok)
            continue

        # Find nearest non-transparent previous / next tokens
        prev_tok = None
        for p in range(idx - 1, -1, -1):
            if len(merged[p]) == 1 and ord(merged[p]) == 0x200C:
                break
            if len(merged[p]) == 1 and ord(merged[p]) in _TRANSPARENT_MARKS:
                continue
            prev_tok = merged[p]
            break

        next_tok = None
        for q in range(idx + 1, m):
            if len(merged[q]) == 1 and ord(merged[q]) == 0x200C:
                break
            if len(merged[q]) == 1 and ord(merged[q]) in _TRANSPARENT_MARKS:
                continue
            next_tok = merged[q]
            break

        conn_prev = bool(prev_tok and _can_connect_next(prev_tok) and _can_connect_prev(tok))
        conn_next = bool(next_tok and _can_connect_next(tok) and _can_connect_prev(next_tok))

        if len(tok) == 2:
            alef_cp = ord(tok[1])
            iso_cp, fin_cp = _LAM_ALEF_LIGATURES[alef_cp]
            out.append(chr(fin_cp if conn_prev else iso_cp))
            continue

        cp = ord(tok)
        forms = _LETTER_FORMS.get(cp)
        if not forms:
            out.append(tok)
            continue

        iso_f, fin_f, ini_f, med_f = forms
        if conn_prev and conn_next and med_f is not None:
            out.append(chr(med_f))
        elif conn_prev and fin_f is not None:
            out.append(chr(fin_f))
        elif conn_next and ini_f is not None:
            out.append(chr(ini_f))
        else:
            out.append(chr(iso_f))
    return "".join(out)


_MIRROR_PAIRS = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "«": "»", "»": "«"}
_LTR_RUN_RE = re.compile(r"([A-Za-z0-9۰-۹٠-٩]+(?:[.,:/_%+\-][A-Za-z0-9۰-۹٠-٩]+)*)")


def format_rtl_visual(text: str) -> str:
    """Shapes Persian text and orders bidirectional runs visually for ReportLab LTR canvas."""
    if text is None:
        return ""
    s = str(text)
    if not s or not contains_rtl(s):
        return s

    reshaped = reshape_persian(s)
    # Split into RTL chunks and embedded LTR runs (numbers, Latin words, codes)
    tokens: list[tuple[bool, str]] = []
    pos = 0
    for m in _LTR_RUN_RE.finditer(reshaped):
        if m.start() > pos:
            tokens.append((True, reshaped[pos:m.start()]))
        tokens.append((False, m.group(0)))
        pos = m.end()
    if pos < len(reshaped):
        tokens.append((True, reshaped[pos:]))

    visual_parts: list[str] = []
    for is_rtl, chunk in reversed(tokens):
        if is_rtl:
            rev = "".join(_MIRROR_PAIRS.get(ch, ch) for ch in reversed(chunk))
            visual_parts.append(rev)
        else:
            visual_parts.append(chunk)
    return "".join(visual_parts)


def wrap_rtl_lines(text: str, max_chars: int = 90) -> list[str]:
    """Word-wraps logical text first, then formats each line visually for RTL rendering."""
    if not text:
        return [""]
    words = str(text).split(" ")
    lines: list[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars:
            cur = f"{cur} {w}"
        else:
            lines.append(format_rtl_visual(cur))
            cur = w
    if cur:
        lines.append(format_rtl_visual(cur))
    return lines
