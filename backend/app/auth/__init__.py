"""Authentication: phone one-time codes and Google sign-in.

Why this package exists
-----------------------
The application ran without any notion of identity, and that was a deliberate
design choice recorded in ``docs/SECURITY.md``: no accounts meant no personal data
to protect. Sign-in was requested, so identity now exists - but it is scoped as
tightly as the requirement allows.

What that scoping means concretely
----------------------------------
* **Off unless switched on.** ``AUTH_ENABLED`` defaults to false. With it false the
  tables are inert, every other endpoint behaves exactly as before, and
  ``/auth/capabilities`` reports the feature as disabled rather than showing a login
  screen that cannot work.
* **No link to clinical data.** ``assessments`` gained no ``user_id`` column. Signing
  in decides who may use the application; it does not attach a person to their
  symptom description. This is the single most important property of the design, and
  a test asserts it.
* **No passwords.** There is nothing to store, leak, reuse or reset. Both supported
  methods delegate the proof of identity elsewhere: to control of a phone number, or
  to Google.
* **Nothing fabricated.** A method with missing configuration reports itself
  unavailable. There is no demo user, no bypass code and no "any code works in
  development" path.

Layout
------
``models.py``
    Value objects and the hashing primitives. No I/O.
``providers.py``
    The two outside worlds: an SMS transport and Google's token check. Both behind
    small interfaces so tests never touch the network.
``service.py``
    The state machine - issue a challenge, verify it, mint a session, resolve a
    bearer token, revoke. Owns the database work and the rate limits.
"""

from __future__ import annotations

__all__: list[str] = []
