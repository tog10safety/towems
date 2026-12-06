# MRM Environment field — weather forecast narrative

## What changed

The Environment field of the MRM assessment editor no longer offers only a
one-line "dominant condition". **Generate weather forecast** asks the forecast
provider about every pinned location and itinerary stop along the mission route,
over the mission's own start and end, and writes a briefing narrative into the
field:

* general conditions and temperature/humidity;
* wind direction (compass and degrees), sustained speed range and gusts;
* visibility (lowest and mean over the route);
* cloud cover, low-level cloud, and an explicit statement when the source does
  not report a cloud ceiling;
* precipitation total, hourly peak and probability;
* thunderstorm potential (forecast hours, or elevated CAPE);
* the forecast validity period (PST);
* the data source, named as numerical model guidance (Open-Meteo by default),
  never presented as an official PAGASA, METAR or TAF observation;
* a Low / Moderate / High / Severe weather risk with its reasons;
* weather-related operational concerns and recommended safety precautions.

The narrative is written into the ordinary Environment textarea. It is a draft:
the planner reviews and edits it before saving, and only users who can already
edit a draft MRM (`mrm_editor.can_edit`: creator, MRM team, unit safety officer,
Administrator) can change it. Saving uses the existing `PATCH
/api/risk-register/{id}/details/` path, so the narrative is stored in
`mrm_forms.environment` exactly as edited.

If no forecast can be produced — no mission route and no unit map marker, the
mission is beyond the provider's horizon, the provider is disabled or
unreachable, or it returns no hourly data — the endpoint returns
`available: false` with the reason, the editor shows that reason, and the
Environment field is left untouched. No assumed forecast is ever generated.
Measurements a provider omits are printed as "not reported by the forecast
source" rather than estimated.

## Safety assessment

| Concern | Assessment |
| --- | --- |
| Invented or stale weather | No fallback weather is synthesized. Failures leave the field unchanged and show the reason. Missing measurements are named, not guessed. |
| Source misrepresentation | The narrative states the provider and that it is numerical model guidance, not an official PAGASA/METAR/TAF observation. Official products remain the authority for flight dispatch. |
| Forecast horizon | Requests beyond 15 days are refused with a readable message; the window is clamped to 72 hours and 4 points so a long route cannot fan out. |
| Privacy of operational locations | Coordinates go only to the configured provider (`TOMS_WEATHER_BASE_URL`), with no key or account. An internal endpoint can be substituted. |
| Human control | The narrative is editable and is saved only by an authorized editor; the workflow still requires hazards, I'M SAFE checks, review and approval. |
| Risk inflation/deflation | Risk bands are deterministic and tested. A gust under light sustained wind escalates only one band (e.g. 17 km/h sustained gusting 45 km/h is Moderate, not High), while thunderstorms alone raise the assessment to High. |
| Outbound dependency | A provider outage degrades to the existing manual Environment entry; it does not block the MRM. |

## Functional assessment

* `apps/ops/weather.py` aggregates the hourly samples and builds the narrative;
  `collect_metrics`, `assess_risk`, `operational_concerns`,
  `safety_precautions` and `build_narrative` are pure and unit-tested.
* `GET /api/risk-register/{id}/forecast/` returns `narrative`, `risk`,
  `concerns`, `precautions`, `metrics`, `source_detail` and `window` alongside
  the previous `weather`/`summary` fields, so older clients keep working.
* A live request to the default provider for Camp Aguinaldo returned every
  measurement, a full narrative and a risk level; the endpoint and the
  narrative path were exercised against recorded payloads in `pytest`.
* Existing behaviour — mission itinerary/vehicle copying, manual-MRM unit marker
  fallback, the six legacy weather choices and `environment_sentence` — is
  unchanged; the pre-existing forecast tests still pass.
* Limits: the browser UI was built but not clicked through in this release;
  verification used the backend tests, the built bundle and the deployed
  endpoint.
