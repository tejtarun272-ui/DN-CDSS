"""Transformer lifecycle and embedding inference.

Why this file exists
--------------------
This is the only place in the codebase that touches PyTorch or Hugging Face. It
owns four concerns that are easy to get wrong:

**Load once, reuse forever.** Loading a 118M-parameter encoder takes seconds and
hundreds of megabytes. :class:`ModelRegistry` keeps one instance per *role* in a
process-wide singleton guarded by a lock, so concurrent first requests cannot
race into two copies. Roles are loaded lazily: if the default extraction backend
never needs the clinical encoder, its ~1GB of weights are never downloaded.

**No gradients, ever.** All forward passes run under ``torch.inference_mode()``,
which disables autograd bookkeeping and version counters. Forgetting this roughly
doubles memory use and slows inference for no benefit.

**Device selection.** ``MODEL_DEVICE=auto`` prefers Apple Silicon ``mps``, then
CUDA, then CPU, and verifies the accelerator actually works before committing to
it - an ``mps`` build that raises on first use should fall back rather than fail
every request.

**Failure is a first-class outcome.** A missing download, a bad revision or an
offline machine raises :class:`~app.core.errors.ModelUnavailableError`, which the
API turns into HTTP 503 with an actionable message, instead of a 500.

Empirical note that shaped the design
-------------------------------------
Raw mean-pooled embeddings from a masked-language-model encoder such as MuRIL are
strongly anisotropic: during model selection, unrelated Hindi terms
(``जलन`` vs ``सिरदर्द``) scored ~0.998 cosine similarity, which makes them
useless for zero-shot concept matching. A contrastively trained sentence encoder
put the same pair at ~0.35 while keeping true synonyms high. Zero-shot grounding
therefore uses the sentence encoder; MuRIL is reserved for the supervised
token-classification head, where its Devanagari-and-romanised tokenizer is the
advantage. See ``docs/TRANSFORMER.md``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.core.config import Settings, get_settings
from app.core.errors import ModelUnavailableError
from app.core.logging import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    import numpy as np
    import torch

logger = get_logger(__name__)


class ModelRole(StrEnum):
    """What a loaded model is used for.

    ``RETRIEVAL`` and ``CONCEPT`` may resolve to the same checkpoint (the default
    configuration reuses one encoder), in which case the registry returns the
    same instance rather than loading twice.
    """

    RETRIEVAL = "retrieval"
    CONCEPT = "concept"
    CLINICAL = "clinical"


@dataclass(slots=True)
class ModelInfo:
    """Provenance and runtime facts about one loaded model."""

    role: str
    provider: str
    name: str
    revision: str | None
    task: str
    architecture: str | None
    num_parameters: int | None
    embedding_dim: int | None
    max_sequence_length: int
    pooling: str | None
    device: str
    is_fine_tuned: bool
    load_seconds: float
    tokenizer_vocab_size: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "provider": self.provider,
            "name": self.name,
            "revision": self.revision,
            "task": self.task,
            "architecture": self.architecture,
            "num_parameters": self.num_parameters,
            "embedding_dim": self.embedding_dim,
            "max_sequence_length": self.max_sequence_length,
            "pooling": self.pooling,
            "device": self.device,
            "is_fine_tuned": self.is_fine_tuned,
            "load_seconds": round(self.load_seconds, 3),
            "tokenizer_vocab_size": self.tokenizer_vocab_size,
        }


@dataclass(slots=True)
class EncodeResult:
    """Embeddings plus the inference telemetry we persist for reproducibility."""

    embeddings: np.ndarray
    latency_ms: float
    token_count: int
    model_name: str
    model_revision: str | None
    embedding_dim: int


def _resolve_device(requested: str) -> str:
    """Pick a torch device string, verifying accelerators really work."""
    import torch

    if requested != "auto":
        if requested == "cuda" and not torch.cuda.is_available():
            logger.warning("cuda requested but unavailable; falling back to cpu")
            return "cpu"
        if requested == "mps" and not torch.backends.mps.is_available():
            logger.warning("mps requested but unavailable; falling back to cpu")
            return "cpu"
        return requested

    if torch.backends.mps.is_available():
        # Verify with a real allocation: some builds report availability then
        # raise on first use, which would break every request.
        try:
            torch.zeros(1, device="mps")
        except Exception as exc:  # noqa: BLE001 - probing an accelerator
            logger.warning("mps reported available but failed a probe", extra={"cause": str(exc)})
        else:
            return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


class TextEncoder:
    """A loaded sentence encoder that turns text into normalised vectors.

    Instances are created only by :class:`ModelRegistry`. ``encode`` is safe to
    call from multiple threads: PyTorch inference on a shared module is
    thread-safe for read-only forward passes, and we hold no mutable state.
    """

    def __init__(
        self,
        *,
        role: ModelRole,
        settings: Settings,
        model_name: str,
        revision: str | None,
        max_length: int,
        pooling: str,
    ) -> None:
        import torch
        from transformers import AutoModel, AutoTokenizer

        self._torch = torch
        self.role = role
        self.model_name = model_name
        self.revision = revision
        self.max_length = max_length
        self.pooling = pooling
        self._settings = settings

        load_kwargs: dict[str, Any] = {}
        if revision:
            load_kwargs["revision"] = revision
        if settings.model_cache_dir is not None:
            load_kwargs["cache_dir"] = str(settings.model_cache_dir)
        if settings.model_offline:
            load_kwargs["local_files_only"] = True

        started = time.perf_counter()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(model_name, **load_kwargs)
            self.model = AutoModel.from_pretrained(model_name, **load_kwargs)
        except Exception as exc:  # noqa: BLE001 - any load failure is the same outcome
            raise ModelUnavailableError(
                f"Could not load model {model_name!r} for role {role}",
                detail={
                    "model": model_name,
                    "revision": revision,
                    "role": str(role),
                    "cause": f"{type(exc).__name__}: {exc}",
                    "hint": (
                        "Run scripts/download_models.py, check network access, or set "
                        "MODEL_OFFLINE=false if the weights are not cached yet."
                    ),
                },
            ) from exc

        self.device = _resolve_device(settings.model_device)
        self.model.eval()
        self.model.to(self.device)
        load_seconds = time.perf_counter() - started

        config = self.model.config
        self.embedding_dim = int(getattr(config, "hidden_size", 0)) or None
        self.info = ModelInfo(
            role=str(role),
            provider=settings.clinical_model_provider,
            name=model_name,
            revision=revision,
            task="feature-extraction",
            architecture=type(self.model).__name__,
            num_parameters=sum(param.numel() for param in self.model.parameters()),
            embedding_dim=self.embedding_dim,
            max_sequence_length=max_length,
            pooling=pooling,
            device=self.device,
            is_fine_tuned=False,
            load_seconds=load_seconds,
            tokenizer_vocab_size=getattr(self.tokenizer, "vocab_size", None),
        )
        logger.info(
            "model loaded",
            extra={
                "role": str(role),
                "model": model_name,
                "device": self.device,
                "params_m": round((self.info.num_parameters or 0) / 1e6, 1),
                "load_seconds": round(load_seconds, 2),
            },
        )

    # ------------------------------------------------------------------
    def _pool(self, last_hidden_state: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        """Reduce per-token vectors to one vector per text.

        ``mean`` pooling averages over real (non-padding) tokens only - masking
        matters, otherwise padding drags short texts toward a common vector.
        ``cls`` takes the first position, which is correct for encoders trained
        with a pooled CLS objective.
        """
        if self.pooling == "cls":
            return last_hidden_state[:, 0]
        mask = attention_mask.unsqueeze(-1).to(last_hidden_state.dtype)
        summed = (last_hidden_state * mask).sum(dim=1)
        counts = mask.sum(dim=1).clamp(min=1e-9)
        return summed / counts

    def encode(self, texts: list[str], *, batch_size: int | None = None) -> EncodeResult:
        """Embed texts and L2-normalise, so cosine similarity is a dot product.

        Returns a float32 array of shape ``(len(texts), embedding_dim)``.
        """
        import numpy as np

        torch = self._torch
        if not texts:
            return EncodeResult(
                embeddings=np.zeros((0, self.embedding_dim or 0), dtype=np.float32),
                latency_ms=0.0,
                token_count=0,
                model_name=self.model_name,
                model_revision=self.revision,
                embedding_dim=self.embedding_dim or 0,
            )

        batch_size = batch_size or self._settings.model_batch_size
        started = time.perf_counter()
        chunks: list[np.ndarray] = []
        total_tokens = 0

        try:
            # inference_mode is stronger than no_grad: it also skips version
            # counter bookkeeping, which measurably reduces overhead.
            with torch.inference_mode():
                for offset in range(0, len(texts), batch_size):
                    batch = texts[offset : offset + batch_size]
                    encoded = self.tokenizer(
                        batch,
                        padding=True,
                        truncation=True,
                        max_length=self.max_length,
                        return_tensors="pt",
                    )
                    total_tokens += int(encoded["attention_mask"].sum().item())
                    encoded = {key: value.to(self.device) for key, value in encoded.items()}
                    output = self.model(**encoded)
                    pooled = self._pool(output.last_hidden_state, encoded["attention_mask"])
                    pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
                    chunks.append(pooled.to("cpu", dtype=torch.float32).numpy())
        except Exception as exc:  # noqa: BLE001 - surface as a 503, not a 500
            raise ModelUnavailableError(
                f"Inference failed for model {self.model_name!r}",
                detail={"model": self.model_name, "cause": f"{type(exc).__name__}: {exc}"},
            ) from exc

        embeddings = np.vstack(chunks).astype("float32", copy=False)
        return EncodeResult(
            embeddings=embeddings,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            token_count=total_tokens,
            model_name=self.model_name,
            model_revision=self.revision,
            embedding_dim=int(embeddings.shape[1]),
        )

    def tokenize_preview(self, text: str, limit: int = 64) -> list[str]:
        """Subword tokens for the given text.

        Surfaced in the UI so a user can see the actual transformer tokenisation
        of their Hindi/Hinglish input - concrete evidence that a real tokenizer
        processed their text rather than a keyword matcher.
        """
        try:
            tokens = self.tokenizer.tokenize(text)
        except Exception:  # noqa: BLE001 - preview is best-effort
            return []
        return list(tokens[:limit])


class ModelRegistry:
    """Process-wide, lazily populated, thread-safe store of loaded models."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._encoders: dict[str, TextEncoder] = {}
        self._load_errors: dict[str, str] = {}

    # -- keys ---------------------------------------------------------------
    @staticmethod
    def _spec(role: ModelRole, settings: Settings) -> tuple[str, str | None, int, str]:
        """(model name, revision, max length, pooling) for a role."""
        if role is ModelRole.RETRIEVAL:
            return (
                settings.retrieval_model_name,
                settings.retrieval_model_revision,
                settings.retrieval_model_max_length,
                settings.retrieval_model_pooling,
            )
        if role is ModelRole.CONCEPT:
            return (
                settings.effective_concept_model_name,
                settings.retrieval_model_revision
                if settings.concept_model_name is None
                else None,
                settings.retrieval_model_max_length,
                settings.retrieval_model_pooling,
            )
        return (
            settings.clinical_model_name,
            settings.clinical_model_revision,
            settings.clinical_model_max_length,
            "mean",
        )

    def get_encoder(self, role: ModelRole, settings: Settings | None = None) -> TextEncoder:
        """Return (loading if needed) the encoder for ``role``.

        Deduplicates by checkpoint identity, so when ``CONCEPT_MODEL_NAME`` is
        unset the concept and retrieval roles share one loaded model.
        """
        settings = settings or get_settings()
        name, revision, max_length, pooling = self._spec(role, settings)
        key = f"{name}@{revision or 'default'}|{max_length}|{pooling}"

        encoder = self._encoders.get(key)
        if encoder is not None:
            return encoder

        with self._lock:
            # Re-check inside the lock: another thread may have loaded it while
            # we waited.
            encoder = self._encoders.get(key)
            if encoder is not None:
                return encoder
            try:
                encoder = TextEncoder(
                    role=role,
                    settings=settings,
                    model_name=name,
                    revision=revision,
                    max_length=max_length,
                    pooling=pooling,
                )
            except ModelUnavailableError as exc:
                self._load_errors[key] = exc.technical_message
                raise
            self._encoders[key] = encoder
            return encoder

    def loaded_models(self) -> list[dict[str, Any]]:
        """Info for every model currently resident, for ``/api/model/info``."""
        return [encoder.info.to_dict() for encoder in self._encoders.values()]

    def load_errors(self) -> dict[str, str]:
        return dict(self._load_errors)

    def is_loaded(self, role: ModelRole, settings: Settings | None = None) -> bool:
        settings = settings or get_settings()
        name, revision, max_length, pooling = self._spec(role, settings)
        return f"{name}@{revision or 'default'}|{max_length}|{pooling}" in self._encoders

    def warmup(self, roles: list[ModelRole], settings: Settings | None = None) -> None:
        """Eagerly load roles and run one tiny forward pass.

        Called from the FastAPI lifespan when ``MODEL_LOAD_ON_STARTUP=true``.
        The dummy pass matters on Apple Silicon, where the first ``mps`` kernel
        compilation costs noticeably more than later calls.
        """
        for role in roles:
            try:
                encoder = self.get_encoder(role, settings)
                encoder.encode(["warmup"])
            except ModelUnavailableError as exc:
                logger.warning(
                    "warmup failed; the API will report the model as unavailable",
                    extra={"role": str(role), "cause": exc.technical_message},
                )

    def clear(self) -> None:
        """Drop all loaded models. Used by tests."""
        with self._lock:
            self._encoders.clear()
            self._load_errors.clear()


_registry: ModelRegistry | None = None
_registry_lock = threading.Lock()


def get_model_registry() -> ModelRegistry:
    """Return the process-wide model registry."""
    global _registry  # noqa: PLW0603 - deliberate singleton
    if _registry is None:
        with _registry_lock:
            if _registry is None:
                _registry = ModelRegistry()
    return _registry


__all__ = [
    "EncodeResult",
    "ModelInfo",
    "ModelRegistry",
    "ModelRole",
    "TextEncoder",
    "get_model_registry",
]
