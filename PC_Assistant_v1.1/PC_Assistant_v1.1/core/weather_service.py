"""
JARVIS Weather Service
======================
Live weather via Open-Meteo (no API key required).

Default location: Jessore (যশোর), Bangladesh.
Override with env:
  WEATHER_LAT, WEATHER_LON, WEATHER_CITY_NAME
  or WEATHER_CITY (geocoded via Open-Meteo geocoding)
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Optional


# Jessore (যশোর) fallback
_DEFAULT_LAT = 23.1700
_DEFAULT_LON = 89.2000
_DEFAULT_CITY = "Jessore"


# WMO weather interpretation (Open-Meteo)
_WMO_BN: dict[int, str] = {
    0: "পরিষ্কার আকাশ",
    1: "সামান্য মেঘাচ্ছন্ন",
    2: "আংশিক মেঘলা",
    3: "মেঘলা",
    45: "কুয়াশা",
    48: "হিমকুয়াশা",
    51: "হালকা গুঁড়ি গুঁড়ি বৃষ্টি",
    53: "মাঝারি গুঁড়ি গুঁড়ি বৃষ্টি",
    55: "ভারী গুঁড়ি গুঁড়ি বৃষ্টি",
    61: "হালকা বৃষ্টি",
    63: "মাঝারি বৃষ্টি",
    65: "ভারী বৃষ্টি",
    66: "হালকা শীতল বৃষ্টি",
    67: "ভারী শীতল বৃষ্টি",
    71: "হালকা তুষার",
    73: "মাঝারি তুষার",
    75: "ভারী তুষার",
    77: "তুষারকণা",
    80: "হালকা বর্ষণ",
    81: "মাঝারি বর্ষণ",
    82: "ভারী বর্ষণ",
    85: "হালকা তুষারপাত",
    86: "ভারী তুষারপাত",
    95: "বজ্রবৃষ্টি",
    96: "শিলাসহ বজ্রবৃষ্টি",
    99: "প্রবল শিলাসহ বজ্রবৃষ্টি",
}

_WMO_EN: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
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


class WeatherService:
    """Fetch and format current weather for JARVIS voice replies."""

    def __init__(self, logger: Any = None) -> None:
        self.logger = logger
        self.timeout = float(os.getenv("WEATHER_TIMEOUT_SECONDS", "8") or 8)
        self.city_name = (
            os.getenv("WEATHER_CITY_NAME", "").strip()
            or os.getenv("WEATHER_CITY", "").strip()
            or _DEFAULT_CITY
        )
        try:
            self.lat = float(os.getenv("WEATHER_LAT", str(_DEFAULT_LAT)))
            self.lon = float(os.getenv("WEATHER_LON", str(_DEFAULT_LON)))
        except (TypeError, ValueError):
            self.lat = _DEFAULT_LAT
            self.lon = _DEFAULT_LON

        # Optional: geocode city name if lat/lon not explicitly set
        if os.getenv("WEATHER_CITY", "").strip() and not os.getenv("WEATHER_LAT"):
            geo = self._geocode(os.getenv("WEATHER_CITY", "").strip())
            if geo:
                self.lat, self.lon, self.city_name = geo

    def _log(self, level: str, msg: str) -> None:
        if self.logger is None:
            return
        try:
            getattr(self.logger, level, self.logger.info)(msg)
        except Exception:
            pass

    def _http_get_json(self, url: str) -> Optional[dict]:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "JARVIS-Weather/1.1"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
        except Exception as exc:
            self._log("warning", f"Weather HTTP failed: {type(exc).__name__}")
            return None

    def _geocode(self, city: str) -> Optional[tuple[float, float, str]]:
        q = urllib.parse.quote(city)
        url = (
            "https://geocoding-api.open-meteo.com/v1/search"
            f"?name={q}&count=1&language=en&format=json"
        )
        data = self._http_get_json(url)
        if not data:
            return None
        results = data.get("results") or []
        if not results:
            return None
        r0 = results[0]
        try:
            return (
                float(r0["latitude"]),
                float(r0["longitude"]),
                str(r0.get("name") or city),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def fetch_current(
        self,
        city: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Return structured current weather or None on failure.
        Keys: city, temp_c, feels_like_c, humidity, weather_code,
              condition_bn, condition_en, wind_kmh, precip_mm
        """
        lat, lon, name = self.lat, self.lon, self.city_name
        if city and city.strip():
            geo = self._geocode(city.strip())
            if geo:
                lat, lon, name = geo
            else:
                self._log("warning", f"Weather geocode failed for: {city!r}")
                return None

        params = urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,weather_code,wind_speed_10m"
            ),
            "timezone": "auto",
            "wind_speed_unit": "kmh",
        })
        url = f"https://api.open-meteo.com/v1/forecast?{params}"
        data = self._http_get_json(url)
        if not data or "current" not in data:
            return None

        cur = data["current"]
        try:
            code = int(cur.get("weather_code", 0) or 0)
        except (TypeError, ValueError):
            code = 0

        return {
            "city": name,
            "temp_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity": cur.get("relative_humidity_2m"),
            "weather_code": code,
            "condition_bn": _WMO_BN.get(code, "অজানা"),
            "condition_en": _WMO_EN.get(code, "unknown"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "precip_mm": cur.get("precipitation"),
        }

    def format_spoken(
        self,
        data: dict[str, Any],
        *,
        bengali: bool = True,
    ) -> str:
        """One or two short sentences suitable for TTS."""
        city = data.get("city") or "এখানে"
        temp = data.get("temp_c")
        feels = data.get("feels_like_c")
        humidity = data.get("humidity")
        wind = data.get("wind_kmh")
        cond_bn = data.get("condition_bn") or ""
        cond_en = data.get("condition_en") or ""

        def _n(v: Any) -> str:
            try:
                return str(int(round(float(v))))
            except (TypeError, ValueError):
                return "?"

        if bengali:
            line = f"{city}-এ এখন তাপমাত্রা {_n(temp)} ডিগ্রি সেলসিয়াস"
            if cond_bn:
                # cond_bn already describes the sky (e.g. পরিষ্কার আকাশ)
                line += f", {cond_bn}"
            line += "।"
            extra = []
            if feels is not None:
                extra.append(f"অনুভূত হচ্ছে {_n(feels)} ডিগ্রি")
            if humidity is not None:
                extra.append(f"আর্দ্রতা {_n(humidity)} শতাংশ")
            if wind is not None:
                extra.append(f"বাতাস {_n(wind)} কিমি/ঘণ্টা")
            if extra:
                line += " " + ", ".join(extra) + "।"
            return line

        parts = [
            f"In {city} it's {_n(temp)}°C",
        ]
        if cond_en:
            parts[0] += f" with {cond_en}"
        parts[0] += "."
        extra = []
        if feels is not None:
            extra.append(f"feels like {_n(feels)}°C")
        if humidity is not None:
            extra.append(f"humidity {_n(humidity)}%")
        if wind is not None:
            extra.append(f"wind {_n(wind)} km/h")
        if extra:
            parts.append(", ".join(extra) + ".")
        return " ".join(parts)

    def answer(
        self,
        command: str = "",
        *,
        city: Optional[str] = None,
        prefer_bengali: Optional[bool] = None,
    ) -> dict[str, Any]:
        """
        High-level helper for JARVIS.
        Returns {success, handled, action, message, data, response_source}.
        """
        cmd = str(command or "")
        if prefer_bengali is None:
            prefer_bengali = bool(
                re.search(r"[\u0980-\u09FF]", cmd)
            ) or not cmd

        # Optional city from phrase: "weather in Chittagong" / "চট্টগ্রাম আবহাওয়া"
        if not city:
            city = self._extract_city(cmd)

        data = self.fetch_current(city=city)
        if not data:
            msg = (
                "দুঃখিত, এখন আবহাওয়ার তথ্য আনতে পারছি না।"
                if prefer_bengali
                else "Sorry, I couldn't fetch the weather right now."
            )
            return {
                "success": False,
                "handled": True,
                "action": "weather_failed",
                "message": msg,
                "response_source": "weather",
            }

        spoken = self.format_spoken(data, bengali=bool(prefer_bengali))
        return {
            "success": True,
            "handled": True,
            "action": "weather",
            "message": spoken,
            "data": data,
            "response_source": "weather",
        }

    @staticmethod
    def _extract_city(command: str) -> Optional[str]:
        text = str(command or "").strip()
        if not text:
            return None
        # English: weather in X / temperature in X
        m = re.search(
            r"(?:weather|temperature|forecast)\s+(?:in|for|at)\s+([A-Za-z][A-Za-z\s\-]{1,40})",
            text,
            re.IGNORECASE,
        )
        if m:
            return m.group(1).strip(" .?!")

        # Bangla common city names
        cities_bn = {
            "যশোর": "Jessore",
            "যশোহর": "Jessore",
            "jessore": "Jessore",
            "jashore": "Jessore",
            "ঢাকা": "Dhaka",
            "চট্টগ্রাম": "Chittagong",
            "চট্রগ্রাম": "Chittagong",
            "সিলেট": "Sylhet",
            "রাজশাহী": "Rajshahi",
            "খুলনা": "Khulna",
            "বরিশাল": "Barisal",
            "রংপুর": "Rangpur",
            "ময়মনসিংহ": "Mymensingh",
            "ময়মনসিংহ": "Mymensingh",
            "কুমিল্লা": "Comilla",
            "গাজীপুর": "Gazipur",
            "নারায়ণগঞ্জ": "Narayanganj",
        }
        for bn, en in cities_bn.items():
            if bn in text:
                return en
        return None


def is_weather_query(command: str) -> bool:
    """True if the user is asking about weather / temperature / forecast."""
    text = str(command or "").strip().lower()
    if not text:
        return False
    # Normalize য় (য + nukta) so both Unicode forms match.
    text = text.replace("\u09af\u09bc", "\u09df")
    patterns = [
        r"\bweather\b",
        r"\bforecast\b",
        r"\btemperature\b",
        r"\btemp\b",
        r"আবহাও",  # আবহাওয়া / আবহাওয়া + any suffix
        r"তাপমাত্রা",
        r"weather\s*(kemon|update|now)",
        r"বৃষ্টি\s*(হবে|হচ্ছে|পড়বে|পড়বে)",
        r"\brain\s+today\b",
        r"\bwill it rain\b",
    ]
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)
