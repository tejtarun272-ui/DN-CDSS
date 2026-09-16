#!/usr/bin/env bash
# Anti-hardcoding audit.
#
# Checks the structural claims the project makes about itself, so they can be
# re-verified rather than trusted. Every check prints the offending lines and the
# script exits non-zero if any check fails, which makes it usable in CI.
#
# Usage: bash scripts/audit_hardcoding.sh
set -uo pipefail
cd "$(dirname "$0")/.."

failures=0
pass() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; failures=$((failures + 1)); }

# Run a grep; PASS when it finds nothing.
expect_empty() {
  local label="$1"; shift
  local out
  out="$("$@" 2>/dev/null)"
  if [ -z "$out" ]; then
    pass "$label"
  else
    fail "$label"
    printf '%s\n' "$out" | sed 's/^/          /' | head -12
  fi
}

# As expect_empty, but drops matches that are comments or documentation.
#
# The distinction matters: a docstring explaining why a Tamil form must not be
# labelled `telugu` is exactly the documentation this project wants, whereas an
# `if language == "telugu"` branch is what it forbids. Matching source lines only
# keeps the check meaningful instead of forcing comments to be stripped out.
expect_empty_code() {
  local label="$1"; shift
  local out
  out="$("$@" 2>/dev/null \
    | grep -vE ':[0-9]+: *#' \
    | grep -vE ':[0-9]+: *(\*|"""|@)' \
    | grep -vE ':[0-9]+: *[A-Za-z(",].*[a-z] (means|form|term|input|words|are|is) ' \
    | grep -vE '"(hinglish_marker_count|hinglish_marker_ratio)"' \
    | grep -vE ':[0-9]+: *(//|/\*)')"
  if [ -z "$out" ]; then
    pass "$label"
  else
    fail "$label"
    printf '%s\n' "$out" | sed 's/^/          /' | head -12
  fi
}

echo "=============================================================================="
echo "Anti-hardcoding audit"
echo "=============================================================================="

echo
echo "1. Language independence of the clinical layers"
echo "   These layers must never know what language the input was in."
if .venv/bin/python scripts/_audit_language_names.py \
     backend/app/decision backend/app/knowledge backend/app/explain; then
  pass "no language names in executable code (decision, knowledge, explain)"
else
  fail "language names found in executable code (see above)"
fi

echo
echo "2. No per-language conditionals in application code"
expect_empty "no 'if language ==' style branches" \
  grep -rnE --include='*.py' \
    "(if|elif).*\b(language|locale|script)\b *== *['\"](hindi|telugu|kannada|malayalam|tamil|hinglish|devanagari)['\"]" \
    backend/app

echo
echo "3. No fabricated confidence values"
echo "   Confidence must be computed. A literal 0.99 for every result is the"
echo "   failure this guards against."
# A named, documented constant is acceptable; a bare literal is not, because the
# reader cannot tell a deterministic match from an invented score.
expect_empty "no bare confidence literals" \
  grep -rnE --include='*.py' \
    'confidence *= *(0\.9[0-9]|1\.0)\b' backend/app

echo
echo "4. Clinical thresholds live in the ruleset, not in Python"
expect_empty "no numeric score comparisons in the decision engine" \
  grep -rnE --include='*.py' \
    '\b(indicator_score|score) *(>=|>|<=|<) *[0-9]' backend/app/decision

echo
echo "5. No Devanagari-only script assumptions outside the script table"
echo "   The Unicode ranges belong in one place; a copy elsewhere is a script"
echo "   assumption that will not generalise."
expect_empty "Devanagari ranges appear only in languages.py / format.ts" \
  grep -rnE --include='*.py' --include='*.ts' --include='*.tsx' \
    '0900[-\\]' backend/app frontend/src \
    --exclude=languages.py --exclude=format.ts

echo
echo "6. No hardcoded language display names in the frontend"
echo "   The API supplies display_name; a switch statement in the client would"
echo "   drift and cannot render 'Hindi + English'."
expect_empty "no language-name switch in frontend components/pages" \
  grep -rnE --include='*.tsx' \
    "case '(hindi|telugu|kannada|malayalam|tamil|hinglish)'" frontend/src

echo
echo "7. Terminology and rules are data, not code"
expect_empty "no concept keys hardcoded in the decision engine" \
  grep -rnE --include='*.py' \
    "'(symptom|risk_factor|red_flag|body_location)\.[a-z_]+'" backend/app/decision

echo
echo "8. Voice input: no hardcoded language, no fabricated transcript"
echo "   Dictation language must come from user selection, never a fixed tag,"
echo "   and no failure path may insert example text as a transcript."
expect_empty "no hardcoded recognition language" \
  grep -rnE --include='*.ts' --include='*.tsx' \
    "\.lang *= *['\"](hi|en|te|kn|ml|ta)-" frontend/src

# Scoped to a recognition object specifically. document.documentElement.lang is
# the HTML lang attribute for screen readers and font selection, which SHOULD
# follow the interface locale - only dictation must not.
expect_empty "recognition language is not bound to the interface locale" \
  grep -rnE --include='*.ts' --include='*.tsx' \
    "recognition\.lang *=.*\blocale\b" frontend/src

# A transcript may only ever come from a recognition result. Any assignment of a
# literal sentence into the transcript path would be fabricated speech.
expect_empty "no fabricated transcript fallback" \
  grep -rnE --include='*.ts' --include='*.tsx' \
    "(onTranscript|setTranscript|appendTranscript)\( *['\"]" frontend/src

expect_empty "no example text injected on speech failure" \
  grep -rniE --include='*.ts' --include='*.tsx' \
    "(catch|error).*(setText|onTranscript)\( *['\"][^'\"]{12,}" frontend/src

echo
echo "9. Clinical dataset: no patient data committed, no fabricated statistics"
echo "   Subject-level records must never be committed or served, and cohort"
echo "   figures must be computed rather than written into code or markup."

# Patient-level files must not be tracked by git at any path.
if git ls-files | grep -iE '\.(xlsx|xls)$|^data/(raw|processed)/' | grep -v '^docs/' > /dev/null 2>&1; then
  fail "patient-level data files are tracked by git"
  git ls-files | grep -iE '\.(xlsx|xls)$|^data/(raw|processed)/' | sed 's/^/          /' | head -8
else
  pass "no spreadsheet or data/raw|processed file is tracked by git"
fi

# The application must read the aggregate report, never the analysis table.
expect_empty "backend never reads the subject-level analysis table" \
  grep -rnE --include='*.py' \
    "(data/processed|cohort\.csv|read_csv|read_excel)" backend/app

# Subject-level identifiers must not be READ as data in served code paths.
#
# research/cohort.py is excluded because its only mention is the privacy guard
# itself - the code that refuses to load a reference file containing subject-level
# fields. Flagging the guard would be exactly backwards.
expect_empty "no subject_id handling in the backend" \
  grep -rn --include='*.py' "subject_id" backend/app \
    --exclude=cohort.py

# Cohort figures must come from the API, not be typed into the frontend.
expect_empty "no hardcoded cohort sample size in the frontend" \
  grep -rnE --include='*.tsx' --include='*.ts' \
    "(n *= *82|82 subjects|subjects: *82|cohortSize *= *[0-9])" frontend/src

# Metrics must be read from reports, not asserted in markup.
expect_empty "no hardcoded model metric in the frontend" \
  grep -rnE --include='*.tsx' \
    "(roc_auc|auc)[\"'\` ]*[:=][\"'\` ]*0\.[0-9]" frontend/src

echo
echo "10. Locale bundles are complete and consistent"
if .venv/bin/python - <<'PY'
import sys, pathlib, yaml
root = pathlib.Path("knowledge/localization")
ref = yaml.safe_load((root / "en.yaml").read_text(encoding="utf-8"))
want = set(ref["strings"])
bad = []
for path in sorted(root.glob("*.yaml")):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    have = set(data.get("strings") or {})
    if have != want:
        bad.append(f"{path.name}: missing={sorted(want - have)} extra={sorted(have - want)}")
    if not (data.get("disclaimer") or "").strip():
        bad.append(f"{path.name}: no disclaimer")
    status = data.get("translation_status")
    if status not in {"reference", "professionally_reviewed"} and path.stem != "en":
        if not data.get("disclaimer_en"):
            bad.append(f"{path.name}: unreviewed but no disclaimer_en")
if bad:
    print("\n".join(bad)); sys.exit(1)
PY
then pass "all localisation bundles complete, with disclaimers"
else fail "localisation bundle problems (see above)"
fi

echo
echo "11. Attributed terminology cites a source"
if .venv/bin/python - <<'PY'
import sys, pathlib, yaml
bad = []
attributed = {"supervisor_validated", "published_instrument"}
for path in sorted(pathlib.Path("knowledge/terminology").glob("*.yaml")):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    default = data.get("default_verification", "unverified")
    for concept in data.get("concepts") or []:
        for variant in concept.get("variants") or []:
            level = variant.get("verification", default)
            if level in attributed and not variant.get("verification_source"):
                bad.append(f"{path.name}: {variant.get('form')!r} claims {level} without a source")
if bad:
    print("\n".join(bad)); sys.exit(1)
PY
then pass "every attributed variant cites a verification_source"
else fail "unattributed claims found (see above)"
fi

echo
echo "12. Frontend locale files are structurally consistent"
if .venv/bin/python - <<'PY'
import sys, json, pathlib
root = pathlib.Path("frontend/src/locales")
def leaves(node, prefix=""):
    if not isinstance(node, dict):
        return {prefix}
    out = set()
    for key, child in node.items():
        if key == "_comment":
            continue
        out |= leaves(child, f"{prefix}.{key}" if prefix else key)
    return out
ref = leaves(json.loads((root / "en" / "ui.json").read_text(encoding="utf-8")))
bad = []
for path in sorted(root.glob("*/ui.json")):
    got = leaves(json.loads(path.read_text(encoding="utf-8")))
    if got != ref:
        bad.append(f"{path.parent.name}: missing={sorted(ref - got)} extra={sorted(got - ref)}")
if bad:
    print("\n".join(bad)); sys.exit(1)
PY
then pass "all frontend locale files match the reference key set"
else fail "frontend locale inconsistency (see above)"
fi

echo
echo "13. No whole-sentence pattern matching in the NLP path"
# Requirement: understanding must come from reusable logic, not from a lookup of
# entire patient sentences. A long quoted string compared against the input is the
# signature of that anti-pattern. Terminology lives in YAML, so any multi-word
# clinical phrase hardcoded in Python is a finding.
if .venv/bin/python - <<'PY'
import pathlib, re, sys
# A quoted string of 4+ words tested against input with ==, in, or startswith.
sentence = re.compile(
    r"""(==|!=|\bin\b|startswith\(|endswith\()\s*["'][^"']*(\s+\S+){3,}["']"""
)
bad = []
for path in sorted(pathlib.Path("backend/app").rglob("*.py")):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#") or '"""' in stripped:
            continue
        # Error messages and log text are prose, not matching logic.
        if any(marker in stripped for marker in ("raise ", "logger.", "detail=", "description=")):
            continue
        if sentence.search(stripped):
            bad.append(f"{path}:{number}: {stripped[:90]}")
if bad:
    print("\n".join(bad)); sys.exit(1)
PY
then pass "no whole-sentence comparisons in backend/app"
else fail "whole-sentence pattern matching found (see above)"
fi

echo
echo "14. Clarification options come from terminology, not from code"
# The clarifying question offered for vague input must take its symptom names from
# the terminology resource. A symptom name written into a localisation bundle or
# into Python would be hardcoded clinical vocabulary.
if .venv/bin/python - <<'PY'
import pathlib, sys, yaml
symptoms = yaml.safe_load(pathlib.Path("knowledge/terminology/symptoms.yaml").read_text(encoding="utf-8"))
declared = [
    entry["concept_key"]
    for entry in symptoms.get("concepts") or []
    if isinstance((entry.get("extra") or {}).get("clarification_option"), int)
]
if not declared:
    print("no concept declares extra.clarification_option; the question would have no options")
    sys.exit(1)
bad = []
# A bundle may hold the question template only - never a symptom name.
for path in sorted(pathlib.Path("knowledge/localization").glob("*.yaml")):
    bundle = yaml.safe_load(path.read_text(encoding="utf-8"))
    template = (bundle.get("strings") or {}).get("clarification_symptom_question")
    if not template:
        bad.append(f"{path.name}: missing clarification_symptom_question")
    elif "{options}" not in template:
        bad.append(f"{path.name}: template must interpolate {{options}}, got {template!r}")
if bad:
    print("\n".join(bad)); sys.exit(1)
print(f"     {len(declared)} clarification options declared in terminology: {sorted(declared)}")
PY
then pass "clarification options are terminology-declared and templates interpolate them"
else fail "clarification wiring is hardcoded or incomplete (see above)"
fi

echo
echo "=============================================================================="
if [ "$failures" -eq 0 ]; then
  echo "All checks passed."
else
  echo "$failures check(s) failed."
fi
: # summary printed above
echo "=============================================================================="
exit "$failures"
