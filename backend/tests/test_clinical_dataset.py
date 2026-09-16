"""Tests for the real clinical dataset integration.

Two properties dominate here, and both are safety properties rather than
correctness properties in the ordinary sense:

1. **No subject-level data can escape.** The service reads an aggregate report, and
   refuses to load one that contains subject-level fields. No endpoint returns a
   record.
2. **Nothing is fabricated when the dataset is absent.** An unprepared dataset is a
   legitimate state. The endpoints must say so and return no figures, because a
   plausible-looking placeholder cohort statistic is worse than a gap - it reads as
   evidence.

The tests are written to pass whether or not the dataset happens to be present
locally, since it is gitignored and a fresh clone will not have it.
"""

from __future__ import annotations

import json

import pytest

from app.research.cohort import (
    CohortReference,
    get_cohort_reference,
    invalidate_cohort_reference,
)


@pytest.fixture(autouse=True)
def _clean_cohort_cache():
    """The reference is process-cached; clear it around each test."""
    invalidate_cohort_reference()
    yield
    invalidate_cohort_reference()


class TestCohortReferenceLoading:
    def test_absent_dataset_is_reported_not_faked(self, tmp_path, monkeypatch) -> None:
        """A missing dataset yields unavailable plus a command, never numbers."""
        from app.core.config import get_settings

        settings = get_settings()
        monkeypatch.setattr(settings, "evaluation_report_dir", tmp_path, raising=False)
        invalidate_cohort_reference()

        reference = get_cohort_reference()
        assert reference.available is False
        assert reference.reason
        # The reason must be actionable, not just "not found".
        assert "prepare_clinical_dataset" in reference.reason
        # And critically: no figures at all.
        assert reference.reference is None
        assert reference.symptom_percentile(3) is None
        assert reference.symptom_caveat() is None

    def test_subject_level_fields_are_refused(self, tmp_path, monkeypatch) -> None:
        """A reference file containing subject-level data must not load.

        The privacy boundary is enforced in code, not only by the convention that
        the pipeline writes aggregates. If a future change leaked a subject column
        into the report, this refuses to serve it.
        """
        from app.core.config import get_settings

        (tmp_path / "cohort_reference.json").write_text(
            json.dumps(
                {
                    "reference": {"subjects": 82, "groups": {}},
                    # The thing that must never be here.
                    "rows": [{"subject_id": 1, "nds_score": 4.5}],
                }
            ),
            encoding="utf-8",
        )
        settings = get_settings()
        monkeypatch.setattr(settings, "evaluation_report_dir", tmp_path, raising=False)
        invalidate_cohort_reference()

        reference = get_cohort_reference()
        assert reference.available is False
        assert "subject-level" in (reference.reason or "")

    def test_percentile_is_computed_from_the_histogram(self) -> None:
        """Percentile arithmetic, on a reference constructed in the test."""
        reference = CohortReference(
            available=True,
            reference={
                "subjects": 10,
                "symptom_score_histogram": {
                    "bins": [
                        {"score": 0.0, "count": 5},
                        {"score": 1.0, "count": 3},
                        {"score": 4.0, "count": 2},
                    ]
                },
            },
            association={
                "associations": [
                    {
                        "objective_measure": "ienfd_baseline",
                        "n": 10,
                        "spearman_rho": -0.2,
                        "p_value": 0.5,
                    }
                ],
                "asymptomatic_subjects": 5,
                "subjects_with_nss_recorded": 10,
                "interpretation": "weak",
            },
        )

        zero = reference.symptom_percentile(0)
        assert zero is not None
        assert zero.subjects_at_or_below == 5
        assert zero.percentile == pytest.approx(50.0)
        assert reference.symptom_percentile(1).percentile == pytest.approx(80.0)
        assert reference.symptom_percentile(4).percentile == pytest.approx(100.0)
        # Above the cohort maximum saturates rather than exceeding 100.
        assert reference.symptom_percentile(99).percentile == pytest.approx(100.0)

    def test_percentile_always_declares_itself_limited(self) -> None:
        """The percentile must never present as a precise risk figure.

        The cohort's own data shows symptom burden is not significantly associated
        with objective nerve damage, so a percentile is context and is flagged as
        such at the point of use.
        """
        reference = CohortReference(
            available=True,
            reference={
                "subjects": 4,
                "symptom_score_histogram": {"bins": [{"score": 0.0, "count": 4}]},
            },
        )
        placement = reference.symptom_percentile(0)
        assert placement is not None
        assert placement.interpretation_is_limited is True
        assert placement.note


class TestResearchEndpoints:
    def test_cohort_endpoint_never_returns_subject_records(self, client, api: str) -> None:
        response = client.get(f"{api}/research/cohort")
        assert response.status_code == 200
        body = response.text
        # Whatever the availability state, no subject-level field may appear.
        for forbidden in ("subject_id", "Subject ID"):
            assert forbidden not in body

    def test_cohort_endpoint_states_availability(self, client, api: str) -> None:
        payload = client.get(f"{api}/research/cohort").json()
        assert "available" in payload
        if payload["available"]:
            reference = payload["reference"]
            assert reference["subjects"] > 0
            assert reference["groups"]
            # Aggregate figures only: group entries carry counts, not rows.
            for group in reference["groups"].values():
                assert isinstance(group["n"], int)
            assert payload["privacy"]
            # Provenance is undocumented and must be declared as such.
            assert "not documented" in payload["provenance_caveat"].lower()
        else:
            # No figures may accompany an unavailable response.
            assert payload.get("reference") is None
            assert payload["reason"]

    def test_model_endpoint_denies_being_a_neuropathy_classifier(
        self, client, api: str
    ) -> None:
        """The single most misreadable fact, asserted directly."""
        payload = client.get(f"{api}/research/cohort/model").json()
        if not payload["available"]:
            pytest.skip("baselines not trained in this environment")
        assert payload["predicts_neuropathy"] is False
        assert payload["used_in_symptom_assessment"] is False
        assert payload["why_not_used_in_assessment"]
        assert payload["target"]["is_neuropathy_label"] is False

    def test_model_endpoint_reports_leakage_exclusions(self, client, api: str) -> None:
        payload = client.get(f"{api}/research/cohort/model").json()
        if not payload["available"]:
            pytest.skip("baselines not trained in this environment")
        excluded = payload["features_excluded"]
        # HbA1c exclusion is the load-bearing methodological decision: the groups
        # are defined by glucose tolerance, so it restates the label.
        assert "hba1c_mmol_mol" in excluded
        assert "leakage" in excluded["hba1c_mmol_mol"].lower()
        # And it must not have crept into the features.
        assert not any("hba1c" in feature for feature in payload["features_used"])

    def test_model_never_beats_a_baseline_it_was_not_compared_against(
        self, client, api: str
    ) -> None:
        """A majority-class baseline must be present for the metrics to mean anything."""
        payload = client.get(f"{api}/research/cohort/model").json()
        if not payload["available"]:
            pytest.skip("baselines not trained in this environment")
        models = {entry["model"] for entry in payload["evaluations"]}
        assert "majority_baseline" in models

    def test_preparation_endpoint_exposes_the_audit_trail(self, client, api: str) -> None:
        payload = client.get(f"{api}/research/cohort/preparation").json()
        if not payload["available"]:
            pytest.skip("dataset not prepared in this environment")
        # Checksums tie the analysis to an exact file version.
        for source in payload["sources"].values():
            assert len(source["sha256"]) == 64
        # Every cleaning decision must carry its reason and an affected count.
        assert payload["cleaning_operations"]
        for operation in payload["cleaning_operations"]:
            assert operation["reason"]
            assert isinstance(operation["records_affected"], int)


class TestAssessmentCohortContext:
    """The dataset's contribution to an assessment: context, never a prediction."""

    TEXT = "मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है।"

    def test_assessment_carries_cohort_context(self, client, api: str) -> None:
        response = client.post(f"{api}/assessment", json={"text": self.TEXT})
        assert response.status_code == 201
        context = response.json()["cohort_context"]
        assert context is not None
        assert "available" in context

        if not context["available"]:
            # Absent dataset: a reason, and no numbers.
            assert context["reason"]
            assert context["percentile"] is None
            return

        assert 0.0 <= context["percentile"] <= 100.0
        assert context["symptom_count"] >= 0
        # Must always declare its own limits.
        assert context["interpretation_is_limited"] is True
        assert context["percentile_note"]
        assert context["provenance_caveat"]

    def test_negated_symptoms_do_not_count_toward_burden(self, client, api: str) -> None:
        """A denied symptom is not symptom burden.

        Counting it would invert the clinical meaning, so the positive-only count is
        asserted against a description that denies one symptom and reports another.
        """
        both = client.post(
            f"{api}/assessment",
            json={"text": "मेरे पैरों में जलन और सुन्नपन है।"},
        ).json()
        one_denied = client.post(
            f"{api}/assessment",
            json={"text": "मेरे पैरों में जलन है लेकिन सुन्नपन नहीं है।"},
        ).json()

        if not (both["cohort_context"]["available"] and one_denied["cohort_context"]["available"]):
            pytest.skip("cohort reference not available in this environment")

        assert (
            one_denied["cohort_context"]["symptom_count"]
            < both["cohort_context"]["symptom_count"]
        )

    def test_context_carries_the_measured_caveat(self, client, api: str) -> None:
        """The symptom-vs-pathology finding must travel with the percentile.

        A percentile alone invites reading as a risk score. The cohort's own
        non-significant associations are what stop that.
        """
        payload = client.post(f"{api}/assessment", json={"text": self.TEXT}).json()
        context = payload["cohort_context"]
        if not context["available"]:
            pytest.skip("cohort reference not available in this environment")

        caveat = context["symptom_pathology_caveat"]
        assert caveat is not None
        assert caveat["asymptomatic_subjects"] > 0
        strongest = caveat["strongest_association"]
        assert "spearman_rho" in strongest
        assert "p_value" in strongest
        assert caveat["interpretation"]

    def test_context_is_not_a_diagnosis(self, client, api: str) -> None:
        """No cohort field may assert or imply a neuropathy diagnosis."""
        payload = client.post(f"{api}/assessment", json={"text": self.TEXT}).json()
        blob = json.dumps(payload["cohort_context"] or {}).lower()
        for phrase in (
            "you have",
            "diagnosis",
            "diagnosed",
            "confirmed neuropathy",
            "probability of neuropathy",
        ):
            assert phrase not in blob, f"cohort context implies a diagnosis: {phrase!r}"
