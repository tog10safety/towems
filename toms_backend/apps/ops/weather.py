"""Forecast weather for a planned mission (assumptions section of the MRM).

The assessment asks what the weather will be like over the hours and places the
mission actually covers, so this module asks a forecast provider for that window
instead of making the planner guess. It then turns the hourly samples into the
narrative the Environment field carries: general conditions, wind, visibility,
cloud, precipitation, thunderstorm potential, the validity period, the source,
a weather risk level, operational concerns and safety precautions.

Configuration
-------------
``TOMS_WEATHER_BASE_URL``
    Open-Meteo-compatible forecast endpoint. Defaults to the public Open-Meteo
    API, which needs no account or key and covers the whole world. Point it at
    an internal or commercial service (AccuWeather, Windy, ...) if operational
    locations must not leave your network.
``TOMS_WEATHER_ENABLED``
    Set to ``0`` to disable the lookup. The MRM then keeps the manual weather
    choice, and the editor says why no forecast was offered.

Nothing here invents a forecast: when the request fails or the window is beyond
the provider's horizon, :class:`WeatherError` is raised with a readable reason
and the planner simply writes the conditions by hand. Measurements the provider
does not return (a cloud ceiling, for example) are named as not reported rather
than estimated.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://api.open-meteo.com/v1/forecast"
REQUEST_TIMEOUT = 8
#: Open-Meteo publishes a 16-day forecast; beyond this it has nothing useful.
MAX_FORECAST_DAYS = 15
#: One forecast request per place, capped so a long route cannot fan out.
MAX_POINTS = 4
#: Hours sampled per place when the window is long.
MAX_HOURS_PER_POINT = 72

#: The hourly measurements the narrative needs. A provider that does not know a
#: field simply leaves it out; the narrative then says "not reported".
HOURLY_FIELDS = (
    "weather_code",
    "precipitation",
    "precipitation_probability",
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "visibility",
    "cloud_cover",
    "cloud_cover_low",
    "cape",
)

#: The MRM's own weather choices, in the legacy wording.
CLEAR = "Clear skies"
CLOUDY = "Overcast / Cloudy"
RAINY = "Rainy / Wet"
WINDY = "Windy"
HOT = "Hot / Humid"
COLD_FOGGY = "Cold / Foggy"

#: WMO weather codes, as the forecast provider reports them.
WMO_DESCRIPTIONS = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "slight rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "slight snow",
    73: "moderate snow",
    75: "heavy snow",
    77: "snow grains",
    80: "slight rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "slight snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}

#: Risk ladder, lowest to highest.
RISK_LEVELS = ("Low", "Moderate", "High", "Severe")

#: Compass points for a wind direction in degrees.
COMPASS = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)


class WeatherError(Exception):
    """The forecast could not be produced; the message is user-facing."""


def enabled() -> bool:
    return os.environ.get("TOMS_WEATHER_ENABLED", "1") not in {"0", "false", "False"}


def base_url() -> str:
    return (os.environ.get("TOMS_WEATHER_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def provider_name() -> str:
    host = urllib.parse.urlsplit(base_url()).netloc or base_url()
    if "open-meteo" in host:
        return "Open-Meteo"
    return host


def source_statement() -> str:
    """Name the source and what kind of source it is - never overstate it."""
    return (
        f"{provider_name()} numerical forecast model guidance; "
        "not an official PAGASA, METAR or TAF observation"
    )


def _http_get_json(url: str, timeout: int = REQUEST_TIMEOUT) -> dict:
    """Kept separate so tests can replace it without network access."""
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "TOWEMS/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise WeatherError(
            f"The forecast service rejected the request (HTTP {exc.code})."
        ) from exc
    except urllib.error.URLError as exc:
        raise WeatherError(
            f"The forecast service could not be reached. ({exc.reason})"
        ) from exc
    except TimeoutError as exc:
        raise WeatherError("The forecast service did not answer in time.") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        raise WeatherError("The forecast service returned an unreadable answer.") from exc


def classify(weather_code, precipitation, temperature, wind_speed) -> str:
    """Map one hourly sample onto the MRM's own weather choices.

    Order matters: a thunderstorm is "Rainy / Wet" even when it is also windy,
    and fog counts before a mild breeze.
    """
    code = int(weather_code) if weather_code is not None else 0
    rain = precipitation is not None and float(precipitation) > 0.1
    if 51 <= code <= 67 or 80 <= code <= 82 or 95 <= code <= 99 or rain:
        return RAINY
    if code in {45, 48}:
        return COLD_FOGGY
    if temperature is not None and float(temperature) <= 18:
        return COLD_FOGGY
    if wind_speed is not None and float(wind_speed) >= 30:
        return WINDY
    if temperature is not None and float(temperature) >= 33:
        return HOT
    if code in {2, 3}:
        return CLOUDY
    return CLEAR


#: When the samples disagree, the assessment cares about the worst of them.
SEVERITY_ORDER = {RAINY: 5, COLD_FOGGY: 4, WINDY: 3, HOT: 2, CLOUDY: 1, CLEAR: 0}


def _window(start_at, end_at):
    """The hours the mission covers, kept inside what a forecast can answer."""
    now = dt.datetime.now()
    start = start_at or now
    end = end_at or (start + dt.timedelta(hours=6))
    if end < start:
        end = start
    if start < now:
        start = now
    # Clamping the start to "now" can leave the end behind it (a mission whose
    # window has already passed). Ask for a fresh window instead of sending the
    # provider an inverted start/end date, which it rejects with HTTP 400.
    if end <= start:
        end = start + dt.timedelta(hours=6)
    horizon = now + dt.timedelta(days=MAX_FORECAST_DAYS)
    if start > horizon:
        raise WeatherError(
            "That mission is more than "
            f"{MAX_FORECAST_DAYS} days away; forecasts do not reach it yet. "
            "Choose the expected weather by hand for now."
        )
    if end > horizon:
        end = horizon
    if end - start > dt.timedelta(hours=MAX_HOURS_PER_POINT):
        end = start + dt.timedelta(hours=MAX_HOURS_PER_POINT)
    return start, end


def _samples_for_point(point, start, end):
    params = {
        "latitude": f"{float(point['latitude']):.5f}",
        "longitude": f"{float(point['longitude']):.5f}",
        "hourly": ",".join(HOURLY_FIELDS),
        "timezone": "Asia/Manila",
        "start_date": start.date().isoformat(),
        "end_date": end.date().isoformat(),
    }
    payload = _http_get_json(f"{base_url()}?{urllib.parse.urlencode(params)}")
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []

    def series(key):
        return hourly.get(key) or []

    columns = {key: series(key) for key in HOURLY_FIELDS}

    samples = []
    for index, stamp in enumerate(times):
        try:
            moment = dt.datetime.fromisoformat(str(stamp))
        except ValueError:
            continue
        if moment < start - dt.timedelta(hours=1) or moment > end + dt.timedelta(hours=1):
            continue

        def value(key):
            values = columns.get(key) or []
            raw = values[index] if index < len(values) else None
            if raw is None or raw == "":
                return None
            try:
                return float(raw)
            except (TypeError, ValueError):
                return None

        code = value("weather_code")
        category = classify(
            code if code is not None else 0,
            value("precipitation"),
            value("temperature_2m"),
            value("wind_speed_10m"),
        )
        samples.append(
            {
                "moment": moment,
                "category": category,
                "weather_code": int(code) if code is not None else None,
                "precipitation": value("precipitation"),
                "precipitation_probability": value("precipitation_probability"),
                "temperature": value("temperature_2m"),
                "humidity": value("relative_humidity_2m"),
                "wind_speed": value("wind_speed_10m"),
                "wind_direction": value("wind_direction_10m"),
                "wind_gust": value("wind_gusts_10m"),
                "visibility": value("visibility"),
                "cloud_cover": value("cloud_cover"),
                "cloud_cover_low": value("cloud_cover_low"),
                "cape": value("cape"),
            }
        )
    return samples


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _values(samples, key):
    return [sample[key] for sample in samples if sample.get(key) is not None]


def _mean(values):
    return sum(values) / len(values) if values else None


def _round(value, digits=0):
    if value is None:
        return None
    return round(float(value), digits) if digits else int(round(float(value)))


def compass_point(degrees):
    if degrees is None:
        return None
    return COMPASS[int((float(degrees) % 360) / 22.5 + 0.5) % 16]


def _mean_direction(directions):
    """Circular mean, so 350° and 10° average to north rather than to 180°."""
    if not directions:
        return None
    radians = [math.radians(float(value)) for value in directions]
    east = sum(math.cos(value) for value in radians)
    north = sum(math.sin(value) for value in radians)
    if east == 0 and north == 0:
        return None
    return (math.degrees(math.atan2(east, north)) + 360) % 360


def _describe_codes(samples):
    counts = {}
    for sample in samples:
        code = sample.get("weather_code")
        if code is not None:
            counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    code = max(counts, key=lambda key: (counts[key], key))
    return WMO_DESCRIPTIONS.get(code, f"weather code {code}")


def collect_metrics(samples) -> dict:
    """Everything the narrative reports, aggregated over the sampled hours."""
    temperatures = _values(samples, "temperature")
    wind_speeds = _values(samples, "wind_speed")
    gusts = _values(samples, "wind_gust")
    directions = _values(samples, "wind_direction")
    visibility = [value / 1000 for value in _values(samples, "visibility")]
    cloud = _values(samples, "cloud_cover")
    low_cloud = _values(samples, "cloud_cover_low")
    rain = _values(samples, "precipitation")
    probability = _values(samples, "precipitation_probability")
    humidity = _values(samples, "humidity")
    cape = _values(samples, "cape")
    codes = [sample.get("weather_code") for sample in samples]

    thunderstorm_hours = sum(
        1 for code in codes if code is not None and 95 <= int(code) <= 99
    )
    fog_hours = sum(1 for code in codes if code in (45, 48))
    mean_direction = _mean_direction(directions)

    return {
        "hours": len(samples),
        "description": _describe_codes(samples),
        "temperature_min": _round(min(temperatures)) if temperatures else None,
        "temperature_max": _round(max(temperatures)) if temperatures else None,
        "humidity": _round(_mean(humidity)) if humidity else None,
        "wind_direction_degrees": (_round(mean_direction) % 360)
        if mean_direction is not None
        else None,
        "wind_direction": compass_point(mean_direction),
        "wind_speed_min": _round(min(wind_speeds)) if wind_speeds else None,
        "wind_speed_max": _round(max(wind_speeds)) if wind_speeds else None,
        "wind_gust_max": _round(max(gusts)) if gusts else None,
        "visibility_min_km": _round(min(visibility), 1) if visibility else None,
        "visibility_mean_km": _round(_mean(visibility), 1) if visibility else None,
        "cloud_cover": _round(_mean(cloud)) if cloud else None,
        "cloud_cover_low": _round(_mean(low_cloud)) if low_cloud else None,
        "precipitation_total_mm": _round(sum(rain), 1) if rain else None,
        "precipitation_max_hourly_mm": _round(max(rain), 1) if rain else None,
        "precipitation_probability": _round(max(probability)) if probability else None,
        "cape_max": _round(max(cape)) if cape else None,
        "thunderstorm_hours": thunderstorm_hours,
        "fog_hours": fog_hours,
        "measured": {
            "wind": bool(wind_speeds),
            "visibility": bool(visibility),
            "cloud": bool(cloud),
            "precipitation": bool(rain),
            "temperature": bool(temperatures),
        },
    }


def assess_risk(metrics: dict) -> dict:
    """Derive Low/Moderate/High/Severe from what the forecast actually says."""
    level = 0
    reasons = []

    def raise_to(index, reason):
        nonlocal level
        if index > level:
            level = index
        if reason not in reasons:
            reasons.append(reason)

    # A gust is a shorter exposure than a sustained wind, so it escalates one
    # band later: sustained 40 km/h and gusting 65 km/h are both High, while a
    # 45 km/h gust under a 17 km/h wind is Moderate rather than High.
    wind = metrics.get("wind_speed_max") or 0
    gust = metrics.get("wind_gust_max") or 0
    visibility = metrics.get("visibility_min_km")
    rain = metrics.get("precipitation_max_hourly_mm") or 0
    total_rain = metrics.get("precipitation_total_mm") or 0
    probability = metrics.get("precipitation_probability") or 0
    thunder = metrics.get("thunderstorm_hours") or 0
    low_cloud = metrics.get("cloud_cover_low") or 0
    temperature_max = metrics.get("temperature_max")
    temperature_min = metrics.get("temperature_min")
    fog = metrics.get("fog_hours") or 0

    if thunder:
        raise_to(2, "thunderstorms are forecast in the mission window")
    if wind >= 60 or gust >= 90:
        raise_to(3, f"winds reach {max(wind, gust)} km/h")
    elif wind >= 40 or gust >= 65:
        raise_to(2, f"winds reach {max(wind, gust)} km/h")
    elif wind >= 25 or gust >= 45:
        raise_to(1, f"winds reach {max(wind, gust)} km/h")

    if visibility is not None:
        if visibility < 1:
            raise_to(3, f"visibility falls to {visibility:g} km")
        elif visibility < 3:
            raise_to(2, f"visibility falls to {visibility:g} km")
        elif visibility < 8:
            raise_to(1, f"visibility falls to {visibility:g} km")

    if rain >= 30 or total_rain >= 60:
        raise_to(3, f"heavy rain ({total_rain:g} mm over the window)")
    elif rain >= 10 or total_rain >= 25:
        raise_to(2, f"significant rain ({total_rain:g} mm over the window)")
    elif rain > 0.5 or probability >= 60:
        raise_to(1, "rain is likely during the mission")

    if fog:
        raise_to(1, "fog is forecast")
    if low_cloud >= 80:
        raise_to(1, "extensive low cloud")
    if temperature_max is not None and temperature_max >= 35:
        raise_to(1, f"heat reaches {temperature_max}°C")
    if temperature_min is not None and temperature_min <= 15:
        raise_to(1, f"temperatures fall to {temperature_min}°C")

    if not reasons:
        reasons.append("no significant weather hazard is forecast")
    return {"level": RISK_LEVELS[level], "reasons": reasons}


def operational_concerns(metrics: dict, risk: dict) -> list:
    concerns = []
    wind = metrics.get("wind_speed_max") or 0
    gust = metrics.get("wind_gust_max") or 0
    visibility = metrics.get("visibility_min_km")
    rain = metrics.get("precipitation_total_mm") or 0
    temperature_max = metrics.get("temperature_max")
    temperature_min = metrics.get("temperature_min")

    if metrics.get("thunderstorm_hours"):
        concerns.append("Lightning exposure to personnel and equipment on open ground")
    if rain > 0:
        concerns.append("Slippery roads and trails; reduced traction and braking")
    if visibility is not None and visibility < 8:
        concerns.append("Reduced visibility for drivers and aircrew")
    if wind >= 25 or gust >= 45:
        concerns.append("Crosswinds for high-profile vehicles and loose equipment")
    if (metrics.get("cloud_cover_low") or 0) >= 80:
        concerns.append("Low cloud may affect visual flight rules and ridge crossings")
    if temperature_max is not None and temperature_max >= 33:
        concerns.append("Heat stress during prolonged exposure and movement")
    if temperature_min is not None and temperature_min <= 18:
        concerns.append("Cold and wet exposure, especially at night or at elevation")
    if not concerns:
        concerns.append("No weather-specific operational concern identified")
    return concerns


def safety_precautions(metrics: dict, risk: dict) -> list:
    precautions = []
    wind = metrics.get("wind_speed_max") or 0
    gust = metrics.get("wind_gust_max") or 0
    visibility = metrics.get("visibility_min_km")
    rain = metrics.get("precipitation_total_mm") or 0
    temperature_max = metrics.get("temperature_max")

    if metrics.get("thunderstorm_hours"):
        precautions.append(
            "Suspend exposed activity when thunder is heard; move to a hardened shelter"
        )
    if rain > 0:
        precautions.append("Reduce speed on wet surfaces and check traction before descents")
    if visibility is not None and visibility < 8:
        precautions.append("Use headlights, maintain convoy spacing and brief alternate routes")
    if wind >= 25 or gust >= 45:
        precautions.append("Secure loose equipment and brief drivers on crosswind limits")
    if (metrics.get("cloud_cover_low") or 0) >= 80:
        precautions.append("Confirm ceiling and alternate airfields before flight")
    if temperature_max is not None and temperature_max >= 33:
        precautions.append("Enforce water intake and work-rest cycles")
    precautions.append("Re-check the forecast before departure and report changes to the commander")
    return precautions


# ---------------------------------------------------------------------------
# Narrative
# ---------------------------------------------------------------------------


def _validity(start, end) -> str:
    return f"{start:%d %b %Y %H%M}H to {end:%d %b %Y %H%M}H (PST)"


def _wind_sentence(metrics) -> str:
    if not metrics["measured"]["wind"]:
        return "Wind: not reported by the forecast source."
    direction = metrics.get("wind_direction")
    degrees = metrics.get("wind_direction_degrees")
    low = metrics.get("wind_speed_min")
    high = metrics.get("wind_speed_max")
    gust = metrics.get("wind_gust_max")
    heading = f"from the {direction} ({degrees}°)" if direction else "direction not reported"
    speed = (
        f"{low}–{high} km/h"
        if low is not None and high is not None and low != high
        else f"{high if high is not None else low} km/h"
    )
    gusting = f", gusting to {gust} km/h" if gust is not None else ""
    return f"Wind: {heading}, {speed}{gusting}."


def _visibility_sentence(metrics) -> str:
    if not metrics["measured"]["visibility"]:
        return "Visibility: not reported by the forecast source."
    low = metrics.get("visibility_min_km")
    mean = metrics.get("visibility_mean_km")
    if low is not None and mean is not None and low != mean:
        return f"Visibility: {low:g}–{mean:g} km, lowest over the route."
    value = low if low is not None else mean
    return f"Visibility: {value:g} km."


def _cloud_sentence(metrics) -> str:
    if not metrics["measured"]["cloud"]:
        return "Cloud: not reported by the forecast source; cloud ceiling not reported."
    cover = metrics.get("cloud_cover")
    low = metrics.get("cloud_cover_low")
    parts = [f"Cloud: {cover}% total cover"]
    if low is not None:
        parts.append(f"{low}% low-level cloud (below about 2 km)")
    text = ", ".join(parts) + "."
    # No public forecast field reports a ceiling; say so instead of estimating.
    text += " Cloud ceiling not reported by the source."
    return text


def _precipitation_sentence(metrics) -> str:
    if not metrics["measured"]["precipitation"]:
        return "Precipitation: not reported by the forecast source."
    total = metrics.get("precipitation_total_mm")
    peak = metrics.get("precipitation_max_hourly_mm")
    probability = metrics.get("precipitation_probability")
    parts = [f"Precipitation: {total:g} mm total over the window"]
    if peak is not None:
        parts.append(f"peak {peak:g} mm/h")
    text = ", ".join(parts)
    if probability is not None:
        text += f"; up to {probability}% probability"
    return text + "."


def _thunderstorm_sentence(metrics) -> str:
    hours = metrics.get("thunderstorm_hours") or 0
    cape = metrics.get("cape_max")
    if hours:
        return f"Thunderstorms: forecast in {hours} sampled hour(s); treat as possible."
    if cape is not None and cape >= 1000:
        return (
            f"Thunderstorms: none forecast, but CAPE reaches {cape} J/kg, "
            "so development is possible."
        )
    return "Thunderstorms: none forecast in the mission window."


def build_narrative(metrics, risk, concerns, precautions, start, end, places) -> str:
    description = metrics.get("description") or "conditions not described by the source"
    temperature = ""
    if metrics.get("temperature_min") is not None and metrics.get("temperature_max") is not None:
        temperature = (
            f" Temperature {metrics['temperature_min']}–{metrics['temperature_max']}°C"
        )
        if metrics.get("humidity") is not None:
            temperature += f", humidity about {metrics['humidity']}%"
        temperature += "."

    lines = [
        f"WEATHER FORECAST — VALID {_validity(start, end)}",
        f"Areas: {', '.join(places)}.",
        f"General conditions: {description.capitalize()}.{temperature}",
        _wind_sentence(metrics),
        _visibility_sentence(metrics),
        _cloud_sentence(metrics),
        _precipitation_sentence(metrics),
        _thunderstorm_sentence(metrics),
        f"Weather risk: {risk['level']} — {'; '.join(risk['reasons'])}.",
        f"Operational concerns: {'; '.join(concerns)}.",
        f"Safety precautions: {'; '.join(precautions)}.",
        f"Source: {source_statement()}.",
    ]
    return "\n".join(lines)


def forecast_for(points, start_at=None, end_at=None) -> dict:
    """Forecast the weather over the mission's places and hours."""
    if not enabled():
        raise WeatherError(
            "Forecast lookup is switched off for this deployment "
            "(TOMS_WEATHER_ENABLED=0). Choose the weather by hand."
        )

    usable = [
        point
        for point in (points or [])
        if point.get("latitude") is not None and point.get("longitude") is not None
    ][:MAX_POINTS]
    if not usable:
        raise WeatherError(
            "This mission has no pinned location or itinerary coordinates, so there "
            "is nowhere to forecast for."
        )

    start, end = _window(start_at, end_at)

    counts = {}
    places = []
    all_samples = []
    for point in usable:
        samples = _samples_for_point(point, start, end)
        if not samples:
            continue
        places.append(point.get("name") or "unnamed point")
        all_samples.extend(samples)
        for sample in samples:
            category = sample["category"]
            counts[category] = counts.get(category, 0) + 1

    if not counts:
        raise WeatherError(
            "The forecast service had no hourly data for this window."
        )

    dominant = max(counts, key=lambda key: (SEVERITY_ORDER.get(key, 0), counts[key]))
    total = sum(counts.values())
    when = f"{start:%d %b %H%M}H to {end:%d %b %H%M}H (PST)"
    unique_places = list(dict.fromkeys(places))
    where = ", ".join(unique_places)

    metrics = collect_metrics(all_samples)
    risk = assess_risk(metrics)
    concerns = operational_concerns(metrics, risk)
    precautions = safety_precautions(metrics, risk)
    narrative = build_narrative(
        metrics, risk, concerns, precautions, start, end, unique_places
    )

    return {
        "available": True,
        "weather": dominant,
        "observed": counts,
        "hours": total,
        "points": len(places),
        "places": unique_places,
        "source": provider_name(),
        "source_detail": source_statement(),
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "metrics": metrics,
        "risk": risk,
        "concerns": concerns,
        "precautions": precautions,
        "narrative": narrative,
        "summary": (
            f"{dominant} in {counts[dominant]} of {total} forecast hours "
            f"across {len(unique_places)} location(s), {when}, at {where} "
            f"({provider_name()})."
        ),
    }
