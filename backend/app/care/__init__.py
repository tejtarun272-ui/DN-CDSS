"""Care navigation: finding real diabetes care near a location.

Why this is a backend module and not a browser call
--------------------------------------------------
A places API key placed in frontend code is a published key. Proxying the search
server-side keeps the credential in the server environment, lets one place own
rate limiting and error translation, and means switching provider is a config
change rather than a frontend rewrite.

What this module refuses to do
------------------------------
* It never invents a facility, a distance, a rating, a phone number or an opening
  time. A field the provider did not return is ``None`` and the UI omits it.
* It never persists the coordinates it is given. They are a function argument that
  reaches the provider and is then discarded; nothing here touches the database.
* It never claims a "best" hospital. Results carry the factual reasons they were
  returned - matched facility type, measured distance - and nothing more.

Data flow
---------
    browser geolocation (with consent)
        -> POST /api/care/nearby {latitude, longitude, radius_m, specialty}
        -> CareSearchService.search()
        -> provider (Overpass | Google Places) over HTTPS
        -> normalised CareFacility list, sorted by distance
        -> response

What can fail, and what happens then
------------------------------------
* provider unreachable / times out -> ``CareSearchUnavailable``, surfaced as a
  503 with a stable error code so the UI can offer a retry;
* provider configured but keyless -> ``CareSearchNotConfigured`` at construction;
* zero facilities in radius -> an empty list, which is a *successful* result and
  must be presented as "none found", not as an error.
"""

from app.care.models import CareFacility, CareSearchOutcome, CareSpecialty
from app.care.service import (
    CareSearchNotConfigured,
    CareSearchService,
    CareSearchUnavailable,
    get_care_search_service,
)

__all__ = [
    "CareFacility",
    "CareSearchNotConfigured",
    "CareSearchOutcome",
    "CareSearchService",
    "CareSearchUnavailable",
    "CareSpecialty",
    "get_care_search_service",
]
