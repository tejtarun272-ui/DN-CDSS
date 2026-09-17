# Decision support

## 1. What the output actually claims

The system reports, for one free-text description:

- an **indicator count** — how many items of a published screening questionnaire the
  text positively supported, out of that questionnaire's full maximum;
- how many items the text **did not address**, stated separately;
- an **evidence strength band** describing the amount of information found;
- a **recommended next step**, chosen by documented rules;
- the **evidence** retrieved, with citations;
- the **limitations** that apply.

It does not claim a diagnosis, a probability of disease, or a severity. The wording
used throughout is *symptom indicator*, *evidence*, *possible pattern*, *recommended
clinical evaluation*.

## 2. The clinical basis

The methodology is an adaptation of the **Michigan Neuropathy Screening Instrument
(MNSI)** questionnaire.

The MNSI is a real, published, widely used two-part screening tool
(Feldman et al., *Diabetes Care* 1994): a 15-item self-administered yes/no
questionnaire about sensation in the legs and feet, plus a lower-extremity
examination covering inspection, vibration sense and ankle reflexes.

From the University of Michigan scoring instructions:

- most items award **1 point** for the answer indicating abnormality;
- items 4 (muscle cramps) and 10 (generalised weakness) award **0 points** for either
  answer — they are recorded but carry no screening weight;
- items 7 (cannot tell hot from cold water) and 13 (cannot sense feet when walking)
  are **reverse scored** — the point is awarded for the *inability*;
- the questionnaire maximum is **13**.

Published cut-points: **≥ 7** originally (Feldman 1994), and **≥ 4** reported as
improving performance in the DCCT/EDIC type 1 cohort (Herman et al., *Diabet Med*
2012).

Only the **questionnaire** component can be informed by what a person writes. The
examination component cannot be, and the instrument's published screening performance
depends on it. That boundary defines the whole scope of this system.

## 3. Why this is not the MNSI

Stated prominently in the UI, in the API response and here, because it is the central
methodological caveat.

A validated questionnaire yields a definite yes or no for **every** item, and its
cut-points were derived on that basis. Spontaneous free text behaves differently: a
person mentions two or three things and says nothing about the rest. **Silence is not
a negative answer.**

So a score computed from free text is not the instrument's score and must not be
compared against its cut-points as though it were. The honest reporting form, which
this system uses, is:

> `3 / 13 indicators supported` — `3 items addressed` — `10 items not addressed`

with "these are **not** counted as no" rendered directly beside the number.

The band boundaries still reference the published cut-points (4 and 7), but only to
*order* evidence strength, never to assert that a screening threshold was met.

## 4. How the engine works

`backend/app/decision/engine.py` — a **pure function** `evaluate(entities, ruleset)`.
No randomness, no model call, no clock, no database read. Identical input always
gives identical output.

It contains **no clinical content**. Search it for "burning": nothing. It knows how
to sum points, test a small predicate vocabulary, and pick the highest-priority
matching rule. Everything clinical comes from
`knowledge/rules/decision_rules.yaml`.

### Step 1 — Build the clinical picture

Extracted entities are folded into three deliberately separate buckets:

| Bucket | Meaning |
|---|---|
| `present` | usable positive evidence (above `min_entity_confidence`, not negated) |
| `negated` | the user explicitly denied it — counts as **assessed**, scores nothing |
| `below_threshold` | detected but too weak to score — retained so the UI can explain why a visible mention did not affect the result |

### Step 2 — Fire indicators

Each indicator declares the concepts that constitute positive evidence for it:

```yaml
- key: burning_pain_legs_feet
  instrument_item: 2
  points: 1
  polarity: positive
  location_required: true
  concepts: [symptom.burning]
```

An indicator fires when at least one of its concepts is present, un-negated, above
the confidence floor, and — where `location_required` — a qualifying body location
(`foot`, `leg`, `toe`) was found anywhere in the text.

Two guards are worth calling out:

**`location_required`.** "जलन है" with no body part does not score a limb-specific
item. The indicator is marked `blocked` with a reason, which the UI displays, rather
than silently ignored.

**`requires_any_symptom`.** Applies to items whose concept set includes a
*qualifier* rather than a finding. "worse at night" is meaningless with no symptom to
qualify; "chalta hoon" ("I walk") is not a report of pain on walking. This guard was
added after evaluation showed `nange pair chalta hoon` firing
`legs_hurt_when_walking`.

**No double counting.** Several concepts may map to one item — `symptom.tingling` and
`symptom.pins_and_needles` both map to instrument item 5 — and the item fires once.

### Step 3 — Score with a visible denominator

```
indicator_score       = sum of points over fired indicators
max_assessable_score  = sum of points over all scored indicators (= 13)
assessed_item_count   = items with positive OR explicit negative evidence
unassessed_item_count = scored items − assessed_item_count
```

`max_assessable_score` is the full instrument maximum, not "items we happened to
assess". Using the latter would inflate the apparent score of a short description.

### Step 4 — Band

| Band | Score | Basis |
|---|---|---|
| `insufficient_information` | 0 | no scored indicator supported |
| `limited` | 1 | |
| `moderate` | 2–3 | below the revised cut-point |
| `substantial` | 4–6 | reaches the revised MNSI-Q cut-point (Herman 2012) |
| `extensive` | ≥ 7 | reaches the original threshold (Feldman 1994) |

### Step 5 — Recommendation

Rules are evaluated in descending priority; the first whose predicates all hold wins.

| Priority | Key | Condition |
|---|---|---|
| 100 | `urgent_foot_assessment` | any red flag present |
| 82 | `clinical_evaluation_indicated` | score ≥ 4 **and** diabetes context |
| 81 | `clinical_evaluation_indicated_cause_unknown` | score ≥ 4 **and** no diabetes context |
| 72 | `discuss_at_next_review_escalated` | score ≥ 2, escalating modifier, diabetes context |
| 71 | `discuss_sooner_cause_unknown` | score ≥ 2, escalating modifier, no diabetes context |
| 62 | `discuss_at_next_review` | score ≥ 1 **and** diabetes context |
| 61 | `discuss_with_doctor_cause_unknown` | score ≥ 1 **and** no diabetes context |
| 10 | `no_indicators_identified` | always (fallback) |

Red flags outrank every score-based rule: an active foot wound needs attention
regardless of how many sensory indicators were reported, and regardless of whether
the cause is known.

**Why the score-based rules come in pairs.** Wording that is right for one reader is
wrong for the other. "Raise these symptoms at the next diabetes review" presumes
diabetes care that someone who never mentioned diabetes may not have, and following
it would send them somewhere that cannot help them. The paired rule asks for the same
clinical thing — a foot and neurological examination — while naming a place they can
actually go, and states that these symptoms have causes other than diabetes. The
score is identical either way: diabetes history is context, not an indicator, and
does not inflate the count. Asserted by
`test_identical_symptoms_score_the_same_either_way`.

The predicate vocabulary is fixed and small: `red_flags_present`,
`min_indicator_score`, `max_indicator_score`, `min_assessed_items`, `escalated`,
`requires_context`, `excludes_context`, `always`. The two context predicates take a
key from `context_requirements` and are generic over it — the engine has no notion of
what `diabetes_context` means, which is what keeps the clinical judgement in
versioned data. A test parses `engine.py`, strips comments and docstrings, and fails
if the remaining code contains "diabetes", "diabetic", "b12" or "thyroid".

**An unknown predicate raises** rather than evaluating false — a typo in the ruleset
must not silently change clinical behaviour. Asserted by
`test_unknown_predicate_raises_rather_than_evaluating_false`.

A ruleset with no unconditional fallback also raises, so there is no path where the
engine returns nothing.

### Step 6 — Modifiers and context

Modifiers annotate the result and may raise recommendation urgency. They **never
change the score**, so the number shown maps one-to-one onto instrument items.
Asserted by `test_modifiers_never_change_the_score`.

| Modifier | Condition | Escalates? |
|---|---|---|
| `chronic_duration` | duration ≥ 90 days | no |
| `bilateral_distribution` | bilateral pattern detected | no |
| `progressive_course` | described as worsening | **yes** |
| `severe_intensity` | severity concept present | no |
| `additional_risk_factors` | ≥ 1 vascular/metabolic risk factor | no |
| `barefoot_exposure` | barefoot walking mentioned | no |

### Context: what the description established

`context_requirements` record whether the text established the conditions under which
this instrument means anything. There are two: `diabetes_context` and
`body_location_context`.

`diabetes_context` is the clinically important one, and it now does three things
rather than one:

1. It selects the recommendation wording, through `requires_context` /
   `excludes_context` above.
2. When unsatisfied it adds a limitation, as before.
3. It produces a `context_notes` entry that is **persisted and shown**. When no
   diabetes history was stated, that note says what was actually found — a symptom
   pattern compatible with neuropathic features — and states plainly that this is not
   evidence of diabetes-associated neuropathy. It names the other common causes of
   the same symptoms: vitamin B12 deficiency, thyroid disease, alcohol use,
   medication effects, nerve compression and inherited neuropathies.

The distinction that matters: `satisfied: false` means **the text did not say**, never
**the person does not have**. A test asserts no note contains "you do not have
diabetes", "is not diabetic" or similar hardening of an absence into a finding.

Until ruleset v1.1.0 these notes were computed on every assessment and then
discarded: `assessment_decisions` had no column for them and the response mapper set
the field to an empty list. So the system worked out whether a diabetes-specific
instrument applied to each description and never told anyone the answer. They are now
stored per assessment, which also means a historical result keeps the judgement it was
actually given rather than being reinterpreted by a later ruleset.

## 5. Red flags

Detected independently of the score, sourced from NICE NG19 and NIDDK:

| Key | Trigger |
|---|---|
| `active_foot_wound` | wound, ulcer, non-healing sore |
| `possible_foot_infection` | discharge, spreading redness, foul smell, fever |
| `tissue_necrosis` | blackened skin or tissue |
| `injury_not_felt` | an injury noticed only afterwards |

Each carries its source URL, shown in the UI.

## 6. Safety wording

The ruleset declares `prohibited_output_phrases` and the disclaimer text, in English
and Hindi. The disclaimer is read from the **stored ruleset** for each assessment, so
a historical result always displays the safety wording that applied when it was
generated.

`standing_limitations` are attached to every assessment:

1. research prototype; does not diagnose; not a validated instrument;
2. the count comes from free text where most items are unaddressed;
3. the MNSI examination component cannot be assessed from text at all;
4. these symptoms also occur in vitamin B12 deficiency, thyroid disease, kidney
   disease and peripheral artery disease;
5. up to about half of people with diabetic neuropathy report **no** symptoms, so a
   low count cannot exclude the condition.

Point 5 is why `no_indicators_identified` explicitly says *"This is not evidence that
neuropathy is absent"*, asserted by a test.

The frontend reinforces this in presentation: evidence-strength badges use a
single-hue progression rather than a red/amber/green traffic light, because the score
is an indicator count and not a danger rating. Red is reserved for genuine red flags.
Asserted by `evidenceStrengthClasses` tests.

## 7. Measured correctness

`python ml/scripts/evaluate_decision.py --split test --mode both`

Two modes, measuring different things:

**`gold`** — engine run on gold annotated entities. Isolates the engine: does it
implement the documented item mapping? Errors here are engine bugs, never extraction
errors.

**`pipeline`** — end-to-end from raw text. Compounds extraction error with engine
behaviour.

| | test | dev | train |
|---|---|---|---|
| gold indicator F1 | **1.000** | **1.000** | 0.973 |
| gold band accuracy | **1.000** | **1.000** | 0.933 |
| gold determinism check | PASS | PASS | PASS |
| pipeline indicator F1 | 0.941 | 0.889 | 0.899 |
| pipeline band accuracy | 1.000 | 0.923 | 0.822 |

Perfect gold-mode scores on test and dev mean the engine faithfully implements the
mapping. Expected indicators were written from the instrument specification
*independently of engine output*, so this is not circular. The three train-split gold
disagreements are annotation-versus-specification judgement calls, discussed in
[`EVALUATION.md`](EVALUATION.md).

The determinism check runs the engine twice per example on identical input and
requires byte-identical output.

## 8. Changing the methodology

1. Edit `knowledge/rules/decision_rules.yaml`.
2. Bump `version`.
3. `python scripts/init_knowledge.py`.

The new version is inserted and marked active; the previous row is retained and
deactivated. Assessments keep a foreign key to the ruleset they used, so old results
remain interpretable against the methodology that produced them.

Validate before committing:

```bash
python scripts/init_knowledge.py --check                # parses and validates, no writes
python ml/scripts/build_dataset.py                      # checks expected_indicators exist
cd backend && pytest tests/test_decision_engine.py -q   # 30+ engine assertions
```

---

# Update: language independence of the decision layer

The decision engine is unchanged by the multilingual upgrade, and that is the
intended result rather than an omission.

## It never sees language

`app/decision/engine.py` is a generic evaluator over the declarative ruleset in
`knowledge/rules/decision_rules.yaml`. Its inputs are canonical concept keys, a
negation boolean per concept, and numeric values from the temporal parser. It
receives no language field, no script information and no locale.

Verified two ways:

1. **Empirically.** All eight acceptance inputs — six languages, Hinglish and
   code-mixed — produce an identical indicator score of 2/13 with the same fired
   indicators, from the same clinical meaning expressed differently.
2. **Structurally.** `grep -rn "language" backend/app/decision/` returns nothing
   relevant. The hardcoding audit in `docs/TESTING.md` covers this.

## Language selection cannot change a finding

`test_language_choice_changes_presentation_not_findings` submits English text, forces
the output language to Tamil, and asserts the extracted concept set is identical to
the un-forced run, while `localized_output.language` becomes `tamil` and
`language.language` still reports `english`.

This is why the language boundary is placed at the concept key rather than later: a
language-detection error can only change the wording of the answer, never the
clinical content of it.

## What *is* localised, and what is not

| Element | Localised? | Source |
|---|---|---|
| Indicator score, threshold, fired indicators | no | ruleset, numeric |
| Category **key** (e.g. `several_indicators`) | no | ruleset |
| Category **label** | yes | `category_<key>` in the locale bundle |
| Evidence strength | no | ruleset |
| Detailed recommendation text | **English and Hindi only** | ruleset |
| Disclaimer | yes, all six | locale bundle |
| Symptom and body-part names | yes, where a validated term exists | terminology |

The recommendation text is a deliberate exception. It is authored clinical guidance,
available in the ruleset in English and Hindi. Machine-translating it into four more
languages unreviewed would put unverified clinical instructions in front of a user,
so it is passed through with `recommendation_language` declared and the UI marks it.
Short, safety-critical text — the disclaimer — is translated, and each unreviewed
translation ships the English wording alongside.

## MNSI provenance is unaffected

The instrument, version, scored items, methodology and cut-point are unchanged; see
the sections above and `knowledge/corpus/_sources.yaml`. The ruleset remains
labelled a **research-derived decision-support ruleset** (`mnsi_derived_free_text`
v1.0.0) rather than the MNSI questionnaire itself, because it infers items from free
text instead of administering the validated instrument. Adding languages does not
alter that distinction, and no scoring value was changed to make any multilingual
example produce a desirable result.
