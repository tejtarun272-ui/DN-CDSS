"""ORM models: the full persisted data model of the system.

Reading order
-------------
1. Reference / provenance tables that exist before any user interaction:
   :class:`ModelVersion`, :class:`KnowledgeDocument`, :class:`KnowledgeChunk`,
   :class:`TerminologyConcept`, :class:`TerminologyVariant`,
   :class:`DecisionRuleset`.
2. Per-request tables written by one assessment run: :class:`Assessment` and
   everything that hangs off it.

Design decisions worth knowing for the viva
-------------------------------------------
*Identity is optional and separate from clinical data.* The system originally had
no ``users`` table at all. It now has one, because sign-in was required, but the
original property is preserved where it matters: **``assessments`` has no
``user_id``**. Authentication controls who may use the application; it does not
attach a person to their symptom text. So an assessment is still pseudonymous,
and enabling sign-in does not convert the clinical corpus into identified health
data. The identity tables are inert unless ``AUTH_ENABLED`` is true. See
``docs/AUTHENTICATION.md`` and ``docs/SECURITY.md``.

*Embeddings are stored as raw ``float32`` bytes* in a ``LargeBinary`` column
alongside their dimension and the model that produced them, rather than in a
vendor-specific vector column. This keeps the schema portable (PostgreSQL for
real runs, SQLite for the test suite) and makes the embedding model an explicit
part of the provenance chain. ``pgvector`` is the documented scale-out path.

*Every assessment records ``config_fingerprint``* - a hash of the scientifically
relevant settings - plus its model version and ruleset version. That triple is
what makes a stored result reproducible.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import JSON as SAJSON
from sqlalchemy import Boolean, Date, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

# ===========================================================================
# Reference data
# ===========================================================================


class ModelVersion(Base, TimestampMixin):
    """A concrete transformer configuration that produced at least one output.

    One row per unique (role, model, revision, fingerprint). Assessments point
    at a row here, so months later you can still answer "which weights and
    which thresholds generated this result?".
    """

    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint(
            "role", "model_name", "revision", "config_fingerprint", name="model_versions_identity"
        ),
        Index("ix_model_versions_role_active", "role", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: ``clinical`` | ``retrieval`` | ``concept``
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)
    revision: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    #: ``feature-extraction`` | ``token-classification``
    task: Mapped[str] = mapped_column(String(64), nullable=False)
    architecture: Mapped[str | None] = mapped_column(String(128))
    num_parameters: Mapped[int | None] = mapped_column(Integer)
    embedding_dim: Mapped[int | None] = mapped_column(Integer)
    max_sequence_length: Mapped[int | None] = mapped_column(Integer)
    device: Mapped[str | None] = mapped_column(String(16))
    is_fine_tuned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Hash of the scientifically relevant settings (see Settings.resource_fingerprint)
    config_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ModelVersion {self.role}:{self.model_name}@{self.revision or 'default'}>"


class KnowledgeDocument(Base, TimestampMixin):
    """One traceable knowledge item from a named medical source.

    Content is *never* authored in code. Rows are ingested from the YAML corpus
    in ``knowledge/corpus`` by ``app.knowledge.loader``, so the knowledge base
    can be corrected or extended without touching application source.
    """

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        Index("ix_knowledge_documents_category_active", "category", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Stable human-readable key from the YAML file; used for idempotent upserts.
    doc_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    #: symptom | risk_factor | clinical_concept | assessment | red_flag |
    #: patient_education | evaluation  (validated against the corpus schema)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")

    # -- provenance (mandatory: no knowledge without a traceable source) ----
    source_organization: Mapped[str] = mapped_column(String(255), nullable=False)
    source_title: Mapped[str] = mapped_column(String(512), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_citation: Mapped[str | None] = mapped_column(Text)
    source_identifier: Mapped[str | None] = mapped_column(String(255))
    publication_year: Mapped[int | None] = mapped_column(Integer)
    retrieved_at: Mapped[dt.date | None] = mapped_column(Date)

    #: Corpus release this row came from, mirrored onto assessments.
    corpus_version: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)

    chunks: Mapped[list[KnowledgeChunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KnowledgeDocument {self.doc_key}>"


class KnowledgeChunk(Base, TimestampMixin):
    """An embedded, retrievable slice of a knowledge document.

    Retrieval operates on chunks (not whole documents) so the evidence shown to
    the user is the specific passage that matched, while ``document`` preserves
    the citation.
    """

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="knowledge_chunks_position"),
        Index("ix_knowledge_chunks_embedding_model", "embedding_model", "embedding_dim"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)

    #: float32 vector as raw bytes; ``embedding_dim`` describes the layout.
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None] = mapped_column(String(255))
    embedding_revision: Mapped[str | None] = mapped_column(String(128))
    embedding_dim: Mapped[int | None] = mapped_column(Integer)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KnowledgeChunk doc={self.document_id} #{self.chunk_index}>"


class TerminologyConcept(Base, TimestampMixin):
    """A clinical concept the pipeline can ground a mention to.

    This is the target vocabulary for normalisation: many Hindi / Hinglish /
    English surface forms collapse onto one concept key.
    """

    __tablename__ = "terminology_concepts"
    __table_args__ = (
        Index("ix_terminology_concepts_type_active", "entity_type", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    #: SYMPTOM | BODY_LOCATION | SEVERITY | FREQUENCY | TEMPORAL_PATTERN |
    #: RISK_FACTOR | MEDICAL_HISTORY | AGGRAVATING_FACTOR | RELIEVING_FACTOR |
    #: RED_FLAG
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    label_en: Mapped[str] = mapped_column(String(255), nullable=False)
    label_hi: Mapped[str | None] = mapped_column(String(255))
    #: Optional grouping used for reporting, e.g. ``sensory_positive``.
    semantic_group: Mapped[str | None] = mapped_column(String(64), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    #: Cross-reference to an external vocabulary when a stable code exists.
    external_code_system: Mapped[str | None] = mapped_column(String(64))
    external_code: Mapped[str | None] = mapped_column(String(64))
    terminology_version: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: False for reference-only concepts that exist purely to link knowledge
    #: documents. The grounding step never proposes them, so the system cannot
    #: claim to have "detected" e.g. peripheral artery disease from symptom text.
    is_matchable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)

    variants: Mapped[list[TerminologyVariant]] = relationship(
        back_populates="concept", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TerminologyConcept {self.concept_key}>"


class TerminologyVariant(Base, TimestampMixin):
    """One surface form of a concept, with its embedding.

    Grounding compares a candidate span against these rows, so adding a new
    dialect spelling is a data change (edit YAML, re-run the loader), never a
    code change.
    """

    __tablename__ = "terminology_variants"
    __table_args__ = (
        UniqueConstraint("concept_id", "surface_form", name="terminology_variants_surface"),
        Index("ix_terminology_variants_lookup", "normalized_form", "language"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("terminology_concepts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    surface_form: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Output of the same normaliser applied to user input, so comparison is fair.
    normalized_form: Mapped[str] = mapped_column(String(255), nullable=False)
    #: en | hi | te | kn | ml | ta | hinglish
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    #: devanagari | telugu | kannada | malayalam | tamil | latin
    script: Mapped[str] = mapped_column(String(16), nullable=False)
    #: canonical | synonym | transliteration | colloquial | spelling_variant
    variant_type: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Down-weights loose colloquialisms relative to canonical terms.
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    #: How this surface form was established, and by whom. Recorded per variant
    #: because the project must never present unattributed regional-language
    #: medical terminology as if it were validated. ``unverified`` variants are
    #: loaded but excluded from grounding unless explicitly enabled, so coverage
    #: gaps surface as honestly reported gaps rather than as silent guesses.
    verification: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    #: Free-text citation for ``verification``: instrument name, publication, or
    #: the person who validated it.
    verification_source: Mapped[str | None] = mapped_column(Text)

    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None] = mapped_column(String(255))
    embedding_dim: Mapped[int | None] = mapped_column(Integer)

    concept: Mapped[TerminologyConcept] = relationship(back_populates="variants")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TerminologyVariant {self.surface_form!r}>"


class DecisionRuleset(Base, TimestampMixin):
    """A versioned, declarative decision-support specification.

    ``definition`` holds the entire rule specification as ingested from
    ``knowledge/rules/decision_rules.yaml``. The engine in
    :mod:`app.decision.engine` is a generic evaluator over this structure: it
    contains no clinical thresholds of its own, so methodology changes are data
    changes and old assessments remain interpretable against the ruleset they
    actually used.
    """

    __tablename__ = "decision_rulesets"
    __table_args__ = (
        UniqueConstraint("ruleset_key", "version", name="decision_rulesets_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ruleset_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    methodology: Mapped[str | None] = mapped_column(Text)
    #: List of {organization, title, url, citation} describing the instruments
    #: and guidelines the ruleset is derived from.
    source_citations: Mapped[list[dict[str, Any]] | None] = mapped_column(SAJSON)
    definition: Mapped[dict[str, Any]] = mapped_column(SAJSON, nullable=False)
    content_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DecisionRuleset {self.ruleset_key}@{self.version}>"


# ===========================================================================
# Identity
# ===========================================================================
# Deliberately minimal, and deliberately not joined to anything clinical. Three
# tables: who exists, how they prove it, and which sessions are live. Nothing here
# records a symptom, a score or an assessment id.


class User(Base, TimestampMixin):
    """An authenticated account.

    Holds no clinical data and no profile beyond a display name, which is only ever
    populated from what an identity provider supplied. There is no address, no date
    of birth and no medical record number, because nothing in the application needs
    them.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    #: Whatever the provider gave us, if anything. Never required, never prompted for.
    display_name: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    identities: Mapped[list[UserIdentity]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<User {self.id}>"


class UserIdentity(Base, TimestampMixin):
    """One way a user can sign in.

    Separate from :class:`User` so one person can hold both a phone and a Google
    identity without duplicate accounts, and so revoking one method does not delete
    the account.

    ``subject`` is the provider's stable identifier: an E.164 phone number, or
    Google's ``sub`` claim. Note that Google's ``sub`` is an opaque id rather than an
    email address - the email is stored separately and only when the provider
    reported it verified, because an unverified email is not an identity.
    """

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="user_identities_provider_subject"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``phone`` | ``google``
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="identities")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<UserIdentity {self.provider}>"


class AuthSession(Base, TimestampMixin):
    """A live sign-in.

    The token itself is **never stored**. Only ``token_sha256`` is, so a database
    dump does not hand out sessions. A plain SHA-256 is sufficient here precisely
    because the token is 256 bits of randomness - there is nothing to brute-force,
    unlike the six-digit codes in :class:`OtpChallenge`, which need a slow hash.

    Sessions are rows rather than self-contained signed tokens so that logout and
    revocation actually take effect immediately. A stateless JWT cannot be revoked
    before it expires without a server-side blocklist, which is this table anyway.
    """

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user_expires", "user_id", "expires_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: Which method issued it, so a user can see "signed in with Google".
    issued_via: Mapped[str] = mapped_column(String(32), nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AuthSession {self.id}>"


class OtpChallenge(Base, TimestampMixin):
    """A pending phone verification.

    The code is stored as PBKDF2-HMAC-SHA256 over a per-row salt, not as a plain
    hash. A six-digit code has only a million possible values, so an unsalted fast
    digest of one is reversible on a laptop in under a second; the whole point of
    hashing it would be lost.

    ``attempts`` is enforced server-side and the row is consumed on success, so a
    code cannot be replayed.
    """

    __tablename__ = "otp_challenges"
    __table_args__ = (Index("ix_otp_challenges_phone_created", "phone_e164", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    #: E.164, e.g. ``+919876543210``. Normalised before storage so one number
    #: cannot hold several concurrent challenges under different spellings.
    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    code_salt: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Recorded so a stored challenge can still be verified after the cost factor
    #: is raised for new ones.
    iterations: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consumed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    #: Which transport was asked to deliver it, for operational diagnosis.
    transport: Mapped[str] = mapped_column(String(32), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OtpChallenge {self.id}>"


# ===========================================================================
# Per-assessment data
# ===========================================================================


class Assessment(Base, TimestampMixin):
    """One end-to-end run of the pipeline over one free-text input.

    The UUID primary key is exposed in URLs; sequential integers would leak how
    many assessments exist and allow trivial enumeration.
    """

    __tablename__ = "assessments"
    __table_args__ = (
        CheckConstraint("length(input_text) > 0", name="input_text_not_empty"),
        Index("ix_assessments_created_status", "created_at", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    # -- input ------------------------------------------------------------
    #: Retained because it is the primary research datum and is required to
    #: reproduce a result. No personal identifiers are collected alongside it;
    #: server-side logging of this field is disabled by default.
    input_text: Mapped[str] = mapped_column(Text, nullable=False)
    input_text_sha: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    input_char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    input_word_count: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_text: Mapped[str | None] = mapped_column(Text)

    # -- language identification ------------------------------------------
    #: hindi | hinglish | english | mixed | unknown
    detected_language: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    language_confidence: Mapped[float | None] = mapped_column(Float)
    #: Language the result was actually rendered in. Distinct from
    #: ``detected_language``: code-mixed input detects as ``mixed`` but renders in
    #: its dominant non-English component, and the caller may override it
    #: entirely. Indexed because the research dashboard reports per-language
    #: volumes and needs both facts.
    output_language: Mapped[str | None] = mapped_column(String(24), index=True)
    #: Set when the caller explicitly chose the output language, so an override
    #: can be distinguished from automatic detection during analysis.
    requested_language: Mapped[str | None] = mapped_column(String(24))
    #: "text" or "voice". Provenance only - a dictated transcript runs the
    #: identical pipeline - but indexed because the research dashboard compares
    #: typed and spoken input volumes and per-language behaviour.
    input_method: Mapped[str] = mapped_column(
        String(16), nullable=False, default="text", server_default="text", index=True
    )
    #: BCP-47 tag the browser speech engine was asked to use, e.g. "te-IN".
    #: NULL for typed input. Distinct from detected_language: this is the
    #: recognition language requested, not the language found in the transcript.
    speech_language: Mapped[str | None] = mapped_column(String(16))
    script_profile: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)

    # -- execution --------------------------------------------------------
    #: completed | failed
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    error_code: Mapped[str | None] = mapped_column(String(64))
    processing_ms: Mapped[float | None] = mapped_column(Float)
    #: Per-stage wall-clock timings, surfaced in the researcher dashboard.
    stage_timings_ms: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)
    request_id: Mapped[str | None] = mapped_column(String(64), index=True)

    # -- provenance -------------------------------------------------------
    model_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL"), index=True
    )
    ruleset_id: Mapped[int | None] = mapped_column(
        ForeignKey("decision_rulesets.id", ondelete="SET NULL"), index=True
    )
    extraction_backend: Mapped[str | None] = mapped_column(String(32))
    corpus_version: Mapped[str | None] = mapped_column(String(64))
    terminology_version: Mapped[str | None] = mapped_column(String(64))
    config_fingerprint: Mapped[str | None] = mapped_column(String(32), index=True)
    app_version: Mapped[str | None] = mapped_column(String(32))

    model_version: Mapped[ModelVersion | None] = relationship()
    ruleset: Mapped[DecisionRuleset | None] = relationship()
    entities: Mapped[list[AssessmentEntity]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True
    )
    symptoms: Mapped[list[AssessmentSymptom]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True
    )
    risk_factors: Mapped[list[AssessmentRiskFactor]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True
    )
    predictions: Mapped[list[ModelPrediction]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True
    )
    retrieval_results: Mapped[list[RetrievalResult]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True
    )
    decision: Mapped[AssessmentDecision | None] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True,
        uselist=False,
    )
    explanations: Mapped[list[AssessmentExplanation]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", passive_deletes=True,
        order_by="AssessmentExplanation.step_index",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Assessment {self.id} {self.status}>"


class AssessmentEntity(Base):
    """A single extracted mention, with its character offsets in the input.

    Offsets are kept so the UI can highlight the exact substring the model
    reacted to - the primary evidence that the system is reading the user's text
    rather than pattern-matching a canned example.
    """

    __tablename__ = "assessment_entities"
    __table_args__ = (
        Index("ix_assessment_entities_type", "assessment_id", "entity_type"),
        CheckConstraint("char_end >= char_start", name="entity_span_ordered"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    mention_text: Mapped[str] = mapped_column(String(512), nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)

    concept_id: Mapped[int | None] = mapped_column(
        ForeignKey("terminology_concepts.id", ondelete="SET NULL")
    )
    concept_key: Mapped[str | None] = mapped_column(String(128), index=True)
    #: Structured interpretation, e.g. {"duration_days": 90, "unit": "month"}.
    normalized_value: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)

    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    #: embedding_similarity | token_classification | pattern
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Score components, so a confidence can always be broken down in the UI.
    score_components: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)

    is_negated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    negation_cue: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="entities")
    concept: Mapped[TerminologyConcept | None] = relationship()

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AssessmentEntity {self.entity_type}:{self.mention_text!r}>"


class AssessmentSymptom(Base):
    """Deduplicated symptom-level view of the extracted entities.

    ``assessment_entities`` records every mention; this table records every
    distinct *symptom concept* with its aggregated attributes. The dashboard's
    symptom-frequency chart reads from here, which is why it exists separately.
    """

    __tablename__ = "assessment_symptoms"
    __table_args__ = (
        UniqueConstraint("assessment_id", "concept_key", name="assessment_symptoms_concept"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    concept_id: Mapped[int | None] = mapped_column(
        ForeignKey("terminology_concepts.id", ondelete="SET NULL")
    )
    concept_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    label_en: Mapped[str] = mapped_column(String(255), nullable=False)
    label_hi: Mapped[str | None] = mapped_column(String(255))
    semantic_group: Mapped[str | None] = mapped_column(String(64))
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    mention_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_negated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Concept keys of co-occurring BODY_LOCATION entities.
    body_locations: Mapped[list[str] | None] = mapped_column(SAJSON)
    severity_concept_key: Mapped[str | None] = mapped_column(String(128))
    duration_days: Mapped[float | None] = mapped_column(Float)
    temporal_pattern_keys: Mapped[list[str] | None] = mapped_column(SAJSON)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="symptoms")
    concept: Mapped[TerminologyConcept | None] = relationship()


class AssessmentRiskFactor(Base):
    """A detected risk factor or relevant medical history item."""

    __tablename__ = "assessment_risk_factors"
    __table_args__ = (
        UniqueConstraint("assessment_id", "concept_key", name="assessment_risk_factors_concept"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    concept_id: Mapped[int | None] = mapped_column(
        ForeignKey("terminology_concepts.id", ondelete="SET NULL")
    )
    concept_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    label_en: Mapped[str] = mapped_column(String(255), nullable=False)
    label_hi: Mapped[str | None] = mapped_column(String(255))
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    is_negated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_mention: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="risk_factors")
    concept: Mapped[TerminologyConcept | None] = relationship()


class ModelPrediction(Base):
    """Raw-ish transformer output for one pipeline stage.

    Persisting this separates *what the model said* from *what the decision
    engine concluded*, which is what allows the engine to be re-run offline on
    stored model outputs during evaluation.
    """

    __tablename__ = "model_predictions"
    __table_args__ = (Index("ix_model_predictions_stage", "assessment_id", "stage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL")
    )
    #: concept_grounding | token_classification | query_embedding
    stage: Mapped[str] = mapped_column(String(48), nullable=False)
    task: Mapped[str] = mapped_column(String(48), nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(SAJSON, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    input_token_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="predictions")
    model_version: Mapped[ModelVersion | None] = relationship()


class RetrievalResult(Base):
    """One retrieved knowledge chunk with its score and originating query."""

    __tablename__ = "retrieval_results"
    __table_args__ = (
        UniqueConstraint("assessment_id", "chunk_id", "query_key", name="retrieval_results_unique"),
        Index("ix_retrieval_results_rank", "assessment_id", "rank"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_chunks.id", ondelete="SET NULL"), index=True
    )
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="SET NULL")
    )
    #: Which sub-query produced this hit (a concept key, or ``__full_text__``).
    query_key: Mapped[str] = mapped_column(String(128), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    #: Score after multi-query fusion, used for the final ordering.
    fused_score: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="retrieval_results")
    chunk: Mapped[KnowledgeChunk | None] = relationship()
    document: Mapped[KnowledgeDocument | None] = relationship()


class AssessmentDecision(Base):
    """Output of the deterministic decision-support engine.

    Stores the score *and* its full component breakdown, so the explanation
    shown to the user is reconstructed from persisted numbers rather than
    recomputed with possibly different code.
    """

    __tablename__ = "assessment_decisions"
    __table_args__ = (
        UniqueConstraint("assessment_id", name="assessment_decisions_one_per_assessment"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ruleset_id: Mapped[int | None] = mapped_column(
        ForeignKey("decision_rulesets.id", ondelete="SET NULL")
    )

    #: Count of screening indicators the text supported.
    indicator_score: Mapped[float] = mapped_column(Float, nullable=False)
    #: Indicators that free text *could* speak to (the rest are unassessable).
    max_assessable_score: Mapped[float] = mapped_column(Float, nullable=False)
    assessed_item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unassessed_item_count: Mapped[int] = mapped_column(Integer, nullable=False)

    #: insufficient_information | limited | moderate | substantial
    evidence_strength: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    category_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category_label: Mapped[str] = mapped_column(String(255), nullable=False)
    category_label_hi: Mapped[str | None] = mapped_column(String(255))
    recommendation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    recommendation_text: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation_text_hi: Mapped[str | None] = mapped_column(Text)

    #: Per-indicator firing detail: which rule, which concepts, which mentions.
    components: Mapped[list[dict[str, Any]]] = mapped_column(SAJSON, nullable=False)
    #: Modifiers applied (e.g. risk-factor context) with their contributions.
    modifiers: Mapped[list[dict[str, Any]] | None] = mapped_column(SAJSON)
    #: Red flags requiring prompt review, as defined by the ruleset.
    red_flags: Mapped[list[dict[str, Any]] | None] = mapped_column(SAJSON)
    #: Which interpretive contexts the text established, and which it did not.
    #:
    #: Clinically the most important field here after the score. The instrument this
    #: ruleset derives from was developed for people with diabetes, so "four
    #: indicators with a stated diabetes history" and "four indicators with no
    #: diabetes mentioned" are different findings. Persisted rather than recomputed
    #: so a stored assessment keeps the distinction it was actually given.
    context_notes: Mapped[list[dict[str, Any]] | None] = mapped_column(SAJSON)
    limitations: Mapped[list[str] | None] = mapped_column(SAJSON)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="decision")
    ruleset: Mapped[DecisionRuleset | None] = relationship()


class AssessmentExplanation(Base):
    """One ordered step of the human-readable reasoning trace.

    These are *observable system facts* (what was detected, what was retrieved,
    which rule fired), not model chain-of-thought.
    """

    __tablename__ = "assessment_explanations"
    __table_args__ = (
        UniqueConstraint("assessment_id", "step_index", name="assessment_explanations_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    #: language_identification | normalization | tokenization | inference |
    #: extraction | normalization_concepts | retrieval | decision
    stage: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(SAJSON)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    assessment: Mapped[Assessment] = relationship(back_populates="explanations")


__all__ = [
    "Assessment",
    "AssessmentDecision",
    "AssessmentEntity",
    "AssessmentExplanation",
    "AssessmentRiskFactor",
    "AssessmentSymptom",
    "AuthSession",
    "DecisionRuleset",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "ModelPrediction",
    "ModelVersion",
    "OtpChallenge",
    "RetrievalResult",
    "TerminologyConcept",
    "TerminologyVariant",
    "User",
    "UserIdentity",
]
