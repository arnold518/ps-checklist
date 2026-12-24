"""Find corpus sections that look complete but do not hold usable content."""
import re

# Judges can publish only the title, limits and samples when the task itself is
# in a PDF. Real statements in the corpus have at least 90 letters.
MIN_STATEMENT_LETTERS = 60
SAMPLE = re.compile(
    r'(?ims)^#+ *(?:(?:sample|example)s? *)?(?:input|output)[^\n]*\n\s*(`{3,}|~{3,})[^\n]*\n.*?^\1[ \t]*$')
HIDDEN = re.compile(r'(?is)<(style|script)\b.*?</\1\s*>')
MARKUP = re.compile(r'!?\[[^\]]*\]\([^)]*\)|</?[a-z][^>]*>', re.I)
LIMITS = re.compile(
    r'(?im)^[* ]*(?:time|memory) limit per test[* ]*$|^[* ]*(?:input|output)[* ]*$'
    r'|^(?:standard (?:input|output)|[\d.]+ (?:seconds?|megabytes|s|MB))\s*$')
REFERENCE = re.compile(
    r'\W*(?:solution notes\W*)?see the (?:analysis|notes|solution) (?:for|of|from)\b[^.\n]{1,80}\.?\W*', re.I)
GARBLED = re.compile('[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc'
                     '\u2013\u2014\u2018-\u201a\u201c-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{1,3}')

NO_STATEMENT = 'The saved page has only a title, limits or samples; the statement text is missing.'
ONLY_REFERENCE = 'The saved page only refers to another analysis.'
WRONG_ENCODING = 'The text contains UTF-8 characters that were read with the wrong encoding.'


def prose(markdown):
    text = HIDDEN.sub('', SAMPLE.sub('', markdown))
    text = re.sub(r'(?m)^#+ .*$', '', text)
    return LIMITS.sub('', MARKUP.sub('', text))


def garbled(markdown):
    """Return the first sequence that is valid UTF-8 read as windows-1252."""
    for match in GARBLED.finditer(markdown):
        for size in range(len(match[0]), 1, -1):
            try:
                decoded = match[0][:size].encode('cp1252').decode('utf-8')
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
            if len(decoded) == 1:
                return match[0][:size]
    return None


def content_issues(role, markdown):
    """Return reasons why this section must not be ready."""
    issues = []
    text = prose(markdown)
    if role == 'statement':
        if len(re.findall(r'[^\W\d_]', text)) < MIN_STATEMENT_LETTERS:
            issues.append(NO_STATEMENT)
    elif REFERENCE.fullmatch(text.strip()) or not (
            re.search(r'\w', text) or re.search(r'!\[|<(?:img|svg|pre)\b|^ {0,3}(?:```|~~~)', markdown, re.I | re.M)):
        issues.append(ONLY_REFERENCE)
    if garbled(markdown):
        issues.append(WRONG_ENCODING)
    return issues
