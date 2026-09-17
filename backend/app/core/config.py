"""Centralised, validated application configuration.

Why this file exists
--------------------
Everything that could differ between machines, environments or research runs
(hosts, ports, credentials, model names, thresholds, resource directories)
is declared here exactly once and read from the process environment / ``.env``.
Application code imports :func:`get_settings` and never re-declares a literal.

That is what makes the system reproducible: a research run is fully described
by its model revisions plus this settings object, both of which are recorded in
the reproducibility manifest (see :mod:`app.core.versioning`).

Design notes
------------
* ``pydantic-settings`` gives us *validated* configuration: a bad
  ``EXTRACTION_MIN_SIMILARITY`` fails at boot with a clear message instead of
  silently corrupting results at inference time.
* ``lru_cache`` makes the settings object a process-wide singleton so the
  ``.env`` file is parsed once.
* Relative paths in the environment are resolved against the repository root so
  the same ``.env`` works from any working directory and inside Docker.
"""

from __future__ import annotations

import functools
import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, PostgresDsn, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Path anchors
# ---------------------------------------------------------------------------
# config.py -> core -> app -> backend -> <repository root>
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
REPO_ROOT: Path = BACKEND_DIR.parent


class AppEnv(StrEnum):
    """Deployment environment. Controls docs exposure and error verbosity."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class ExtractionBackend(StrEnum):
    """Which clinical entity extraction strategy the pipeline should use.

    ``EMBEDDING_SIMILARITY``
        Zero-shot: transformer sentence embeddings of candidate spans are
        compared against embedded terminology variants. Works with no training
        data, which is why it is the default.
    ``TOKEN_CLASSIFICATION``
        Supervised: a fine-tuned BIO token-classification head. Requires an
        artefact produced by ``ml/scripts/train_ner.py``.
    ``HYBRID``
        Union of both, with per-entity provenance retained.
    """

    EMBEDDING_SIMILARITY = "embedding_similarity"
    TOKEN_CLASSIFICATION = "token_classification"
    HYBRID = "hybrid"


class CareSearchProvider(StrEnum):
    """Where nearby-care results come from.

    ``OPENSTREETMAP`` queries the Overpass API, which needs no key and no account.
    Coverage is community-contributed, so a facility may lack a phone number or
    opening hours - those fields are then omitted rather than guessed.

    ``GOOGLE_PLACES`` requires ``CARE_GOOGLE_PLACES_API_KEY`` and returns ratings
    and opening hours, at the cost of a billed account.
    """

    OPENSTREETMAP = "openstreetmap"
    GOOGLE_PLACES = "google_places"


class OtpTransport(StrEnum):
    """How a one-time code reaches the user.

    ``LOG`` writes the code to the server log. The code is genuinely random and
    genuinely verified - only the delivery channel is local - which makes the phone
    flow testable without a paid SMS account. It refuses to run when ``APP_ENV`` is
    ``production``, because a code in a log file is not a delivered code.

    ``TWILIO`` sends a real SMS through Twilio's REST API using ``httpx``, which is
    already a runtime dependency. It needs an account SID, an auth token and a
    sending number.
    """

    LOG = "log"
    TWILIO = "twilio"


class VectorStoreBackend(StrEnum):
    """Vector index implementation.

    ``NUMPY`` performs exact cosine search with a single matrix product. For a
    knowledge base of this size (order 10^2-10^3 chunks) it is faster than
    building an approximate index and returns exact neighbours.
    ``FAISS`` is provided for scale-out and for benchmarking in the
    dissertation; it is only importable when the optional extra is installed.
    """

    NUMPY = "numpy"
    FAISS = "faiss"


class Settings(BaseSettings):
    """Validated runtime configuration, loaded once per process."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # `model_` is a protected namespace in pydantic v2; our settings
        # legitimately start with MODEL_, so disable the guard.
        protected_namespaces=(),
    )

    # -- identity ----------------------------------------------------------
    app_name: str = "Diabetic Neuropathy Clinical Decision Support (Hindi)"
    app_short_name: str = "DN-CDSS"
    app_version: str = "0.0.0"
    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_debug: bool = False

    # -- HTTP --------------------------------------------------------------
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_prefix: str = "/api"
    # Fallback only; the real value comes from CORS_ALLOW_ORIGINS in .env.
    cors_allow_origins: str = "http://localhost:5180"
    request_timeout_seconds: float = Field(default=120.0, gt=0)

    # -- logging -----------------------------------------------------------
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "console"] = "console"
    log_include_user_text: bool = False

    # -- database ----------------------------------------------------------
    database_url: str = Field(
        default="postgresql+psycopg://dncdss:dncdss@localhost:5432/dncdss",
        validation_alias=AliasChoices("DATABASE_URL", "database_url"),
    )
    database_echo: bool = False
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=5, ge=0)
    database_connect_timeout: int = Field(default=5, ge=1)

    # -- models ------------------------------------------------------------
    # ``None`` => use the shared Hugging Face cache instead of a project-local
    # copy, so weights already on the machine are reused.
    model_cache_dir: Path | None = None
    model_device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    model_load_on_startup: bool = False
    model_batch_size: int = Field(default=16, ge=1, le=256)
    model_offline: bool = False

    clinical_model_provider: Literal["huggingface"] = "huggingface"
    clinical_model_name: str = "google/muril-base-cased"
    clinical_model_revision: str | None = None
    clinical_model_max_length: int = Field(default=256, ge=16, le=512)
    clinical_model_local_path: Path | None = None

    # LaBSE, selected on measured cross-lingual behaviour rather than on its
    # model card. The previous default, paraphrase-multilingual-MiniLM-L12-v2,
    # tokenises all six scripts without a single <unk> yet its embeddings are
    # unaligned for Telugu, Kannada, Malayalam and Tamil, because those
    # languages were absent from its distillation corpus. Measured separation
    # margins (ml/reports/encoder_comparison.json):
    #
    #   language   MiniLM    LaBSE
    #   hindi      +0.3241   +0.2677
    #   telugu     -0.0486   +0.2584
    #   kannada    -0.1380   +0.2692
    #   malayalam  -0.1654   +0.2705
    #   tamil      +0.0662   +0.2381
    #
    # A negative margin means unrelated terms score *higher* than synonyms, so
    # no threshold could separate them. LaBSE is trained with a translation
    # objective over 109 languages, which is exactly the canonical-concept
    # alignment task, and its margins are uniform enough for one shared
    # threshold. Cost: 471M parameters and 768 dimensions against 118M and 384.
    retrieval_model_name: str = "sentence-transformers/LaBSE"
    # Pinned so an upstream re-upload cannot silently change embeddings under
    # stored vectors. Refresh deliberately, then re-embed.
    retrieval_model_revision: str | None = "836121a0533e5664b21c7aacc5d22951f2b8b25b"
    retrieval_model_max_length: int = Field(default=256, ge=16, le=512)
    retrieval_model_pooling: Literal["mean", "cls"] = "mean"
    concept_model_name: str | None = None

    # -- extraction --------------------------------------------------------
    extraction_backend: ExtractionBackend = ExtractionBackend.EMBEDDING_SIMILARITY
    # Re-derived for LaBSE by ml/scripts/calibrate_threshold.py on the pooled
    # train+dev splits (60 examples, test held out). LaBSE places cosines higher
    # than the previous MiniLM encoder, so the old 0.62 was too permissive.
    #
    # Strict F1 rises to a clear maximum of 0.9270 at 0.84 - false positives fall
    # from 17 to 9 while false negatives hold at 11 - then recall degrades sharply
    # (fn 11 -> 16 -> 17 -> 18 at 0.86/0.88/0.90). 0.84 is that inflection point.
    #
    # Selecting on dev alone (13 examples) was misleading: strict F1 was flat
    # across the whole range there, which is why selection pools train and dev.
    extraction_min_similarity: float = Field(default=0.84, ge=0.0, le=1.0)
    extraction_weight_embedding: float = Field(default=0.75, ge=0.0, le=1.0)
    extraction_weight_orthographic: float = Field(default=0.25, ge=0.0, le=1.0)
    extraction_max_ngram: int = Field(default=6, ge=1, le=8)
    extraction_top_concepts_per_span: int = Field(default=3, ge=1, le=10)
    #: Exponent on the content-token length ratio between a span and a variant.
    #: 0 disables the penalty; 1 applies it linearly. Guards against a one-word
    #: span matching a three-word variant purely because they share a token.
    extraction_length_penalty_alpha: float = Field(default=0.5, ge=0.0, le=2.0)
    #: A span denotes one concept. Competing concepts for the same span are
    #: dropped unless within this margin of the best score (winner-take-all).
    extraction_span_margin: float = Field(default=0.05, ge=0.0, le=0.5)
    #: Minimum character-trigram overlap required when a span and a terminology
    #: variant are written in the *same script*. Within one script, zero
    #: orthographic overlap means the embedding channel is matching on nothing
    #: lexical, which is where short romanised tokens produce false positives.
    extraction_min_same_script_orthographic: float = Field(default=0.15, ge=0.0, le=1.0)
    #: Weight of the vowel-blind (consonant-skeleton) route through the
    #: orthographic channel - see ``app.nlp.terminology.skeleton_form``.
    #: Romanised Indic spelling varies in its vowels, so "jaln" and "jlan" must
    #: still reach "jalan"; their literal trigram overlap is only 0.62, which the
    #: 0.84 threshold rejects. Set below 1.0 so a vowel-blind match ranks under a
    #: literal one and cannot fully substitute for character agreement; 0 disables
    #: the route. Calibrated with ml/scripts/calibrate_threshold.py on train+dev.
    extraction_skeleton_weight: float = Field(default=0.9, ge=0.0, le=1.0)
    #: Per-word skeletons shorter than this are discarded as non-discriminative:
    #: a two-consonant skeleton such as "pn" collapses "pain" and "panja" (foot).
    extraction_skeleton_min_chars: int = Field(default=3, ge=1, le=8)
    #: Whether a span may be grounded to a variant written in a *different*
    #: script. Disabled by default on empirical grounds: for short spans the
    #: encoder's cross-script cosine is not discriminative. Measured during
    #: evaluation, unrelated pairs reached 0.93 ("walk" vs "चलने से") and 0.84
    #: ("रहती" vs "raat mein") while a genuine synonym pair reached only 0.82
    #: ("numbness" vs "सुन्नपन") - the distributions overlap completely, so no
    #: threshold separates them. Because the terminology carries Devanagari,
    #: romanised and English variants for every concept, cross-script matching is
    #: not needed for coverage, and it was the dominant source of false
    #: positives. See docs/EVALUATION.md and docs/LIMITATIONS.md.
    extraction_allow_cross_script_match: bool = False
    #: Cosine required for a cross-script match when the above is enabled.
    extraction_min_cross_script_similarity: float = Field(default=0.90, ge=0.0, le=1.0)
    extraction_min_token_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    negation_window_tokens: int = Field(default=5, ge=0, le=30)

    # -- knowledge & retrieval --------------------------------------------
    knowledge_corpus_dir: Path = Path("./knowledge/corpus")
    terminology_dir: Path = Path("./knowledge/terminology")
    linguistic_resource_dir: Path = Path("./knowledge/linguistics")
    # Presentation strings per output language. Data, not code, so a seventh
    # language needs no Python change.
    localization_dir: Path = Path("./knowledge/localization")
    decision_rules_path: Path = Path("./knowledge/rules/decision_rules.yaml")

    knowledge_chunk_max_chars: int = Field(default=700, ge=120, le=4000)
    knowledge_chunk_overlap_chars: int = Field(default=100, ge=0, le=1000)

    vector_store_backend: VectorStoreBackend = VectorStoreBackend.NUMPY
    vector_store_dir: Path = Path("./var/vector_store")
    retrieval_top_k: int = Field(default=6, ge=1, le=50)
    retrieval_min_score: float = Field(default=0.25, ge=0.0, le=1.0)
    retrieval_per_query_k: int = Field(default=4, ge=1, le=50)

    # -- input validation --------------------------------------------------
    input_min_chars: int = Field(default=3, ge=1)
    input_max_chars: int = Field(default=2000, ge=10, le=20000)

    # -- evaluation --------------------------------------------------------
    evaluation_report_dir: Path = Path("./ml/reports")
    dataset_dir: Path = Path("./ml/data")

    # -- care navigation ---------------------------------------------------
    # Finding real diabetes care near a user needs a places provider. Two are
    # supported and the default deliberately needs no key: OpenStreetMap serves
    # genuine facility data anonymously, so the feature works on a fresh clone
    # instead of degrading to a "not configured" placeholder. Google Places is
    # richer (ratings, opening hours) and is used when a key is supplied.
    care_search_provider: CareSearchProvider = CareSearchProvider.OPENSTREETMAP
    #: Overpass endpoint. Configurable because the public instances rate-limit and
    #: a project running many queries should point at its own mirror.
    care_overpass_url: str = "https://overpass-api.de/api/interpreter"
    #: Only read when the provider is `google_places`. Never sent to the browser -
    #: the search is proxied by the backend precisely so the key stays server-side.
    care_google_places_api_key: str | None = None
    care_search_radius_default_m: int = Field(default=10_000, ge=500, le=50_000)
    care_search_radius_max_m: int = Field(default=25_000, ge=500, le=50_000)
    care_search_max_results: int = Field(default=20, ge=1, le=60)
    care_search_timeout_seconds: float = Field(default=12.0, ge=1.0, le=60.0)
    #: Master switch. Turning this off makes the endpoint report the feature as
    #: disabled rather than silently returning nothing.
    care_search_enabled: bool = True

    # -- authentication ----------------------------------------------------
    # Off by default, and that default is the safe one for a research prototype:
    # the system collects no identifiers unless an operator deliberately turns
    # identity on. With this false, every endpoint behaves exactly as it did before
    # authentication existed, and /auth/capabilities reports the feature as
    # disabled rather than pretending a login screen will work.
    #
    # Enabling this introduces the project's first personal data - a phone number or
    # a Google account - so docs/AUTHENTICATION.md records what is stored and why
    # assessments are still not linked to a user.
    auth_enabled: bool = False
    #: How long an issued session stays valid. Sessions are revocable server-side.
    auth_session_ttl_hours: int = Field(default=336, ge=1, le=8760)
    #: OAuth client id for "Continue with Google". Public by design - it is sent to
    #: the browser - unlike a client secret, which this flow never needs.
    auth_google_client_id: str | None = None
    auth_otp_transport: OtpTransport = OtpTransport.LOG
    auth_otp_length: int = Field(default=6, ge=4, le=10)
    auth_otp_ttl_seconds: int = Field(default=300, ge=30, le=1800)
    #: Wrong guesses allowed before a challenge is burned. Low on purpose: a
    #: six-digit code with unlimited attempts is not a secret.
    auth_otp_max_attempts: int = Field(default=5, ge=1, le=20)
    #: Codes one number may request per hour, so this cannot be used to bill an
    #: operator's SMS account or to harass a phone.
    auth_otp_max_per_hour: int = Field(default=5, ge=1, le=60)
    auth_otp_resend_seconds: int = Field(default=30, ge=0, le=600)
    #: Dialling code applied to a local number typed without one, e.g. ``+91``.
    #: Unset means a number must be given in full international form; nothing is
    #: assumed about where a user is.
    auth_default_country_code: str | None = None
    auth_twilio_account_sid: str | None = None
    auth_twilio_auth_token: str | None = None
    #: Sending number or messaging-service SID that Twilio should send from.
    auth_twilio_from_number: str | None = None

    # ------------------------------------------------------------------
    # validators
    # ------------------------------------------------------------------
    @field_validator(
        "model_cache_dir",
        "knowledge_corpus_dir",
        "terminology_dir",
        "linguistic_resource_dir",
        "localization_dir",
        "decision_rules_path",
        "vector_store_dir",
        "evaluation_report_dir",
        "dataset_dir",
        "clinical_model_local_path",
        mode="after",
    )
    @classmethod
    def _resolve_against_repo_root(cls, value: Path | None) -> Path | None:
        """Make every configured path absolute and working-directory agnostic."""
        if value is None:
            return None
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @field_validator(
        "clinical_model_revision",
        "retrieval_model_revision",
        "concept_model_name",
        "auth_google_client_id",
        "auth_default_country_code",
        "auth_twilio_account_sid",
        "auth_twilio_auth_token",
        "auth_twilio_from_number",
        mode="before",
    )
    @classmethod
    def _empty_string_is_none(cls, value: object) -> object:
        """Treat ``KEY=`` in a .env file as "unset" rather than empty string.

        This matters more for the auth settings than the model ones: a commented-out
        credential left as ``AUTH_GOOGLE_CLIENT_ID=`` must read as "not configured",
        so the capabilities endpoint reports Google as unavailable instead of
        offering a button that fails on click.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("auth_default_country_code", mode="after")
    @classmethod
    def _validate_country_code(cls, value: str | None) -> str | None:
        """A dialling code must look like one, or startup should say so."""
        if value is None:
            return None
        candidate = value.strip()
        if not candidate.startswith("+"):
            candidate = f"+{candidate}"
        digits = candidate[1:]
        if not digits.isdigit() or not 1 <= len(digits) <= 4:
            msg = (
                "AUTH_DEFAULT_COUNTRY_CODE must be a dialling code such as '+91' "
                f"(got {value!r})."
            )
            raise ValueError(msg)
        return candidate

    @field_validator("clinical_model_local_path", "model_cache_dir", mode="before")
    @classmethod
    def _empty_path_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("api_prefix", mode="after")
    @classmethod
    def _normalise_prefix(cls, value: str) -> str:
        prefix = "/" + value.strip().strip("/")
        return "" if prefix == "/" else prefix

    @model_validator(mode="after")
    def _check_grounding_weights(self) -> Settings:
        total = self.extraction_weight_embedding + self.extraction_weight_orthographic
        if abs(total - 1.0) > 1e-6:
            msg = (
                "EXTRACTION_WEIGHT_EMBEDDING + EXTRACTION_WEIGHT_ORTHOGRAPHIC must "
                f"sum to 1.0 so that grounding scores stay comparable to "
                f"EXTRACTION_MIN_SIMILARITY (got {total})."
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_chunking(self) -> Settings:
        if self.knowledge_chunk_overlap_chars >= self.knowledge_chunk_max_chars:
            msg = (
                "KNOWLEDGE_CHUNK_OVERLAP_CHARS must be smaller than "
                "KNOWLEDGE_CHUNK_MAX_CHARS, otherwise chunking cannot advance."
            )
            raise ValueError(msg)
        if self.input_min_chars >= self.input_max_chars:
            msg = "INPUT_MIN_CHARS must be smaller than INPUT_MAX_CHARS."
            raise ValueError(msg)
        return self

    # ------------------------------------------------------------------
    # derived helpers
    # ------------------------------------------------------------------
    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list. ``*`` is honoured but discouraged."""
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def docs_url(self) -> str | None:
        """Interactive docs are disabled in production."""
        return None if self.is_production else f"{self.api_prefix}/docs"

    @property
    def openapi_url(self) -> str | None:
        return None if self.is_production else f"{self.api_prefix}/openapi.json"

    @property
    def effective_concept_model_name(self) -> str:
        """Concept grounding falls back to the retrieval encoder when unset.

        Sharing one encoder keeps memory down and guarantees that spans and
        knowledge chunks live in the same vector space.
        """
        return self.concept_model_name or self.retrieval_model_name

    @property
    def database_dialect(self) -> str:
        """``postgresql`` / ``sqlite`` / ... derived from the configured URL."""
        return self.database_url.split(":", 1)[0].split("+", 1)[0]

    @property
    def is_sqlite(self) -> bool:
        return self.database_dialect == "sqlite"

    def redacted_database_url(self) -> str:
        """Database URL with the password removed, safe for logs and API output."""
        url = self.database_url
        if "@" not in url or "//" not in url:
            return url
        scheme, rest = url.split("//", 1)
        credentials, _, host = rest.partition("@")
        if ":" in credentials:
            user = credentials.split(":", 1)[0]
            credentials = f"{user}:***"
        return f"{scheme}//{credentials}@{host}"

    def resource_fingerprint(self) -> str:
        """Stable hash of the settings that can change scientific results.

        Recorded with every stored assessment so a result can always be traced
        back to the exact configuration that produced it. Secrets are excluded.
        """
        material = {
            "clinical_model": self.clinical_model_name,
            "clinical_revision": self.clinical_model_revision,
            "clinical_local_path": str(self.clinical_model_local_path or ""),
            "retrieval_model": self.retrieval_model_name,
            "retrieval_revision": self.retrieval_model_revision,
            "retrieval_pooling": self.retrieval_model_pooling,
            "concept_model": self.effective_concept_model_name,
            "extraction_backend": str(self.extraction_backend),
            "extraction_min_similarity": self.extraction_min_similarity,
            "extraction_weight_embedding": self.extraction_weight_embedding,
            "extraction_weight_orthographic": self.extraction_weight_orthographic,
            "extraction_max_ngram": self.extraction_max_ngram,
            "extraction_length_penalty_alpha": self.extraction_length_penalty_alpha,
            "extraction_span_margin": self.extraction_span_margin,
            "extraction_min_same_script_orthographic": self.extraction_min_same_script_orthographic,
            "extraction_allow_cross_script_match": self.extraction_allow_cross_script_match,
            "extraction_min_cross_script_similarity": self.extraction_min_cross_script_similarity,
            "extraction_min_token_confidence": self.extraction_min_token_confidence,
            "negation_window_tokens": self.negation_window_tokens,
            "chunk_max_chars": self.knowledge_chunk_max_chars,
            "chunk_overlap_chars": self.knowledge_chunk_overlap_chars,
            "vector_store_backend": str(self.vector_store_backend),
            "retrieval_top_k": self.retrieval_top_k,
            "retrieval_min_score": self.retrieval_min_score,
            "retrieval_per_query_k": self.retrieval_per_query_k,
        }
        payload = json.dumps(material, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def public_config(self) -> dict[str, object]:
        """Non-sensitive configuration echoed by ``/api/model/info``.

        Deliberately excludes credentials. Used by the researcher UI so the
        displayed configuration is always the *running* configuration.
        """
        return {
            "app_env": str(self.app_env),
            "clinical_model": {
                "provider": self.clinical_model_provider,
                "name": self.clinical_model_name,
                "revision": self.clinical_model_revision,
                "max_length": self.clinical_model_max_length,
                "fine_tuned_path_configured": self.clinical_model_local_path is not None,
            },
            "retrieval_model": {
                "name": self.retrieval_model_name,
                "revision": self.retrieval_model_revision,
                "max_length": self.retrieval_model_max_length,
                "pooling": self.retrieval_model_pooling,
            },
            "concept_model": {"name": self.effective_concept_model_name},
            "extraction": {
                "backend": str(self.extraction_backend),
                "min_similarity": self.extraction_min_similarity,
                "weight_embedding": self.extraction_weight_embedding,
                "weight_orthographic": self.extraction_weight_orthographic,
                "max_ngram": self.extraction_max_ngram,
                "length_penalty_alpha": self.extraction_length_penalty_alpha,
                "span_margin": self.extraction_span_margin,
                "min_same_script_orthographic": self.extraction_min_same_script_orthographic,
                "allow_cross_script_match": self.extraction_allow_cross_script_match,
                "min_cross_script_similarity": self.extraction_min_cross_script_similarity,
                "top_concepts_per_span": self.extraction_top_concepts_per_span,
                "min_token_confidence": self.extraction_min_token_confidence,
                "negation_window_tokens": self.negation_window_tokens,
            },
            "retrieval": {
                "vector_store_backend": str(self.vector_store_backend),
                "top_k": self.retrieval_top_k,
                "min_score": self.retrieval_min_score,
                "per_query_k": self.retrieval_per_query_k,
                "chunk_max_chars": self.knowledge_chunk_max_chars,
                "chunk_overlap_chars": self.knowledge_chunk_overlap_chars,
            },
            "input_limits": {
                "min_chars": self.input_min_chars,
                "max_chars": self.input_max_chars,
            },
            "device": self.model_device,
            "resource_fingerprint": self.resource_fingerprint(),
        }


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton.

    Cached so that the ``.env`` file is read exactly once. Tests call
    ``get_settings.cache_clear()`` after patching the environment.
    """
    return Settings()


SettingsDep = Annotated[Settings, "injected FastAPI dependency"]

__all__ = [
    "AppEnv",
    "BACKEND_DIR",
    "ExtractionBackend",
    "REPO_ROOT",
    "Settings",
    "SettingsDep",
    "VectorStoreBackend",
    "get_settings",
]
