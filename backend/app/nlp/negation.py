"""Negation and uncertainty scope detection.

Algorithm
---------
A NegEx-style cue-and-scope method (Chapman et al., 2001), generalised so each
cue declares whether its scope runs forwards or backwards.

That generalisation is required by Hindi word order. Hindi is SOV and the
negation particle sits before the verb, therefore *after* the object it negates::

    पैरों  में   जलन     नहीं   है
    feet   in   burning  not   is
                ^finding       ^cue is to the RIGHT

A forward-only scan - which is what the original English NegEx does - would miss
every Hindi negation and record the finding as present. Inverting a clinical
finding is the worst error this system could make, so the direction is part of
the cue definition in ``knowledge/linguistics/negation.yaml``.

Scope is bounded three ways: a token window, clause-boundary terminators, and a
pseudo-negation list that suppresses cues inside phrases like "नहीं तो"
("otherwise") which contain a negation token but negate nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.nlp.normalizer import Token
from app.nlp.resources import NegationCue, NegationResource


@dataclass(frozen=True, slots=True)
class CueMatch:
    """A cue occurrence located in the token stream."""

    cue: NegationCue
    start_token: int
    end_token: int  # exclusive

    @property
    def surface(self) -> str:
        return self.cue.form


@dataclass(frozen=True, slots=True)
class ScopeSpan:
    """Token range affected by a cue."""

    start_token: int
    end_token: int  # exclusive
    cue_surface: str
    cue_scope: str

    def covers(self, token_index: int) -> bool:
        return self.start_token <= token_index < self.end_token


@dataclass(frozen=True, slots=True)
class NegationAnalysis:
    """All negation and uncertainty scopes found in one text."""

    negation_scopes: tuple[ScopeSpan, ...]
    uncertainty_scopes: tuple[ScopeSpan, ...]

    def negation_for(self, start_token: int, end_token: int) -> ScopeSpan | None:
        """The negation scope covering any token of ``[start_token, end_token)``."""
        for scope in self.negation_scopes:
            if any(scope.covers(index) for index in range(start_token, end_token)):
                return scope
        return None

    def uncertainty_for(self, start_token: int, end_token: int) -> ScopeSpan | None:
        for scope in self.uncertainty_scopes:
            if any(scope.covers(index) for index in range(start_token, end_token)):
                return scope
        return None


def _find_cue_matches(
    tokens: list[Token], cues: tuple[NegationCue, ...], blocked: set[int]
) -> list[CueMatch]:
    """Locate cue occurrences, longest cue first, skipping blocked positions."""
    lowered = [token.lower for token in tokens]
    matches: list[CueMatch] = []
    consumed: set[int] = set()

    for cue in cues:  # already sorted longest-first by the resource loader
        span = cue.length
        if span == 0:
            continue
        for start in range(len(lowered) - span + 1):
            if start in blocked or start in consumed:
                continue
            if tuple(lowered[start : start + span]) != cue.tokens:
                continue
            if any(index in consumed for index in range(start, start + span)):
                continue
            matches.append(CueMatch(cue=cue, start_token=start, end_token=start + span))
            consumed.update(range(start, start + span))
    matches.sort(key=lambda match: match.start_token)
    return matches


def _blocked_positions(tokens: list[Token], resource: NegationResource) -> set[int]:
    """Token indices inside a pseudo-negation phrase."""
    lowered = [token.lower for token in tokens]
    blocked: set[int] = set()
    for phrase in resource.pseudo_negations:
        span = len(phrase)
        if span == 0:
            continue
        for start in range(len(lowered) - span + 1):
            if tuple(lowered[start : start + span]) == phrase:
                blocked.update(range(start, start + span))
    return blocked


def _extend_scope(
    tokens: list[Token],
    match: CueMatch,
    direction: str,
    window: int,
    terminators: frozenset[str],
) -> ScopeSpan | None:
    """Walk ``window`` tokens in ``direction``, stopping at a clause boundary."""
    if direction == "following":
        start = match.end_token
        limit = min(len(tokens), start + window)
        end = start
        for index in range(start, limit):
            if tokens[index].lower in terminators:
                break
            end = index + 1
        if end <= start:
            return None
        return ScopeSpan(start, end, match.surface, direction)

    # preceding: walk left from the cue
    end = match.start_token
    start = end
    lower_bound = max(0, end - window)
    for index in range(end - 1, lower_bound - 1, -1):
        if tokens[index].lower in terminators:
            break
        start = index
    if start >= end:
        return None
    return ScopeSpan(start, end, match.surface, direction)


def analyse_negation(tokens: list[Token], resource: NegationResource) -> NegationAnalysis:
    """Compute negation and uncertainty scopes for a token sequence."""
    if not tokens:
        return NegationAnalysis(negation_scopes=(), uncertainty_scopes=())

    blocked = _blocked_positions(tokens, resource)
    terminators = resource.scope_terminators

    def scopes_for(cues: tuple[NegationCue, ...]) -> tuple[ScopeSpan, ...]:
        collected: list[ScopeSpan] = []
        for match in _find_cue_matches(tokens, cues, blocked):
            directions = (
                ("preceding", "following") if match.cue.scope == "both" else (match.cue.scope,)
            )
            for direction in directions:
                scope = _extend_scope(
                    tokens, match, direction, match.cue.window, terminators
                )
                if scope is not None:
                    collected.append(scope)
        return tuple(collected)

    return NegationAnalysis(
        negation_scopes=scopes_for(resource.negation_cues),
        uncertainty_scopes=scopes_for(resource.uncertainty_cues),
    )


__all__ = ["CueMatch", "NegationAnalysis", "ScopeSpan", "analyse_negation"]
