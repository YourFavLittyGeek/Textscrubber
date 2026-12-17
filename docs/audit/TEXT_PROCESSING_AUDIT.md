# Text-processing audit

> **Historical document.** Written for an earlier version (see the title); its findings are kept as they were. For the current state see `docs/audit/AUDIT_REBUILD_1.8.md` and `docs/audit/SECOND_PASS_1.8.1.md`.

## Principle
Accio reads text and never rewrites it. The integrity requirement is therefore stricter than for a text
cleaner: **the report shown, highlighted and exported must be byte-for-byte the report that was read,
and every highlight offset must point at the matched words.** v1.4 checks this with a property test: 400
random strings mixing ASCII, zero-width characters, soft hyphens, NBSP, en dashes, BOM, accents and emoji
(`test_property_random_text_offsets`). For each string it asserts that `result.text == input`, that
`text[h.start:h.end] == h.term` for every hit, and that repeat runs give identical scores.

## Pipeline (v1.4)
1. **Decode** (`ingest.decode_bytes`): BOM → UTF-8/16/32, BOM-less UTF-16 heuristic, strict UTF-8, cp1252 with visible replacement characters. No more silent latin-1 mojibake (B11).
2. **Extract**: DOCX from `word/document.xml` (paragraphs, tabs, breaks, entities); PDF via pypdf; RTF by a tokeniser (B12); CSV via a real stream reader (B13); XLSX with openpyxl in read-only mode.
3. **Matching view** (`engine.matching_view`):
   * Same-length mapping: CR/LS/PS/NEL → `\n`; NBSP/thin/ideographic spaces and tab → space; Unicode hyphens, dashes and minus → `-`; curly apostrophes → `'`; full-width `：？，`.
   * Removal of invisibles: soft hyphen, ZWSP/ZWNJ/ZWJ, word joiner, BOM, bidi marks and embeddings/isolates. An index array maps the view back to the original. When nothing needs removing (the normal case), no index is built.
   * Note: removing ZWJ inside an emoji sequence only affects the view; the original is untouched.
4. **Sections** (header lines, with or without a colon), **sentences** (`. ! ? \n`; decimals and `?CAA` shorthand do not split).
5. **Concepts**: one combined regex per concept, longest synonym first, with each synonym's own case rule (short ALL-CAPS acronyms are case-sensitive). Optional typo tolerance (Damerau–Levenshtein ≤1, ≤2 for 11+ letters, words of 7+ letters).
6. **Context**: negation before and after, pseudo-negation, uncertain/probable, historical, family member, clinical-history section, impression bonus, temporal change annotation.
7. **Score**: each concept counted once (its strongest mention); required combinations need confident mentions.

## Edge-case matrix (all executed; see TEST_REPORT)
| Input | Result |
|---|---|
| Empty, `None`, whitespace only | Unlikely, 0 hits, no error |
| LF / CRLF / CR | Identical scores (B01) |
| NBSP, tabs, multiple spaces inside a term | Matched (`[\s\-]+`) |
| Zero-width space / soft hyphen / word joiner inside a term | Matched, original preserved (B03) |
| En dash, non-breaking hyphen, minus sign | Matched (B04) |
| BOM at start, full-width colon | Header recognised (B02) |
| Accents (`oedema`, `Ödem`), Arabic and CJK mixed with English, emoji incl. ZWJ families | No crash; English terms found; offsets exact |
| `?` in URL, earlier question, `?CAA-ri` shorthand, `edema?` | Affirmed, affirmed, uncertain, uncertain (B05) |
| Negated lists `No A, B or C` | All negated |
| `No A and there is B` / `… and there is no B` | B affirmed / B negated (B06) |
| Decimal `2.5 cm` | Not a sentence break |
| 1 MB single report, 1 MB without punctuation, 100k hyphens/spaces, 200k-letter word | 1.2 s, 1.7 s, 0.1 s, 0.1 s, 0.2 s: linear, no catastrophic backtracking |
| Control characters `\x0b \x01` | Analysed; exported as spaces (B09) |
| Report > 32,767 chars | Analysed in full; Excel cell truncated with a visible marker (B10) |
| Text starting with `=` | Stored as text, never as a formula |

## Determinism and idempotence
Analysis is a pure function of (text, profile): no randomness, no global state except a per-profile
typo-lookup cache, which only memoises. The review-sample draw is seeded (2026).

## Regex denial of service
All patterns are built from escaped literals and character classes with no nested quantifiers. The cue
patterns are bounded (`{0,3}`), and the context windows are sliced to 40–80 characters before searching.
The adversarial inputs above run in linear time. Profile terms come from the user; a `*` wildcard expands to
`[\w\-]*`, which is linear.

## Equivalence check for the speed-up
The matching-loop rewrite was checked against v1.3 on 8,006 texts: 4,000 random cue/term mixtures
plus the samples, with both profiles. There were **0 differences in classification or score**.
