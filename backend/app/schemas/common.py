"""Shared response envelopes and base schema configuration.

Why explicit schemas at all
---------------------------
ORM objects are never returned directly from a route. Every response passes
through a Pydantic model declared here or in a sibling module, which gives three
guarantees:

* the API contract is explicit and versionable - adding a database column cannot
  accidentally leak into the public payload;
* OpenAPI documentation is generated from real types, so the frontend can be
  written against ``/api/docs``;
* sensitive or internal fields (embeddings, raw SQL ids where a UUID is public)
  are impossible to expose by omission.
"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

ItemT = TypeVar("ItemT")


class ApiModel(BaseModel):
    """Base for every API schema."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        # Reject unknown fields on *input* models: a typo in a client request
        # should be an error, not a silently ignored field.
        extra="forbid",
        protected_namespaces=(),
    )


class ErrorDetail(ApiModel):
    """Body of an error response."""

    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Safe message that may be shown to a user.")
    technical_message: str | None = Field(
        default=None, description="Present only when APP_DEBUG is enabled."
    )
    detail: dict[str, Any] | None = Field(
        default=None, description="Structured context; present only in debug mode."
    )


class ErrorResponse(ApiModel):
    """Uniform error envelope returned by every failing endpoint."""

    error: ErrorDetail


class Page(ApiModel, Generic[ItemT]):
    """Offset-paginated collection."""

    items: list[ItemT]
    total: int = Field(ge=0, description="Total rows matching the query.")
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)

    @property
    def has_more(self) -> bool:
        return self.offset + len(self.items) < self.total


class SourceRef(ApiModel):
    """Provenance of a knowledge item. Always populated - never fabricated."""

    organization: str
    title: str
    url: str
    type: str
    citation: str | None = None
    identifier: str | None = None
    publication_year: int | None = None
    retrieved_at: str | None = None
    license_note: str | None = None


__all__ = ["ApiModel", "ErrorDetail", "ErrorResponse", "Page", "SourceRef"]
