# =============================================================================
# This module sends complaint emails to KSPCB. KSPCB does not guarantee email
# response. For official tracking, users should also file via CPCB SAMEER app
# or Karnataka Janaspandana portal (https://ipgrs.karnataka.gov.in/).
# =============================================================================
#
# BENGALURU AIR QUALITY APP: EVERYTHING IN ONE FILE
#
#   /             Home: live AQI for your location + recommended actions
#   /complaint    File an air pollution complaint (emailed to KSPCB)
#   /learn        Learn about AQI
#   /api/aqi      JSON API used by the home page (Open-Meteo, no API key)
#
# HOW TO RUN
#   1. pip install fastapi uvicorn httpx python-multipart python-dotenv
#   2. (Only needed for emailing complaints) create a file named .env next to
#      this file with these two lines:
#         GMAIL_ADDRESS=your.address@gmail.com
#         GMAIL_APP_PASSWORD=abcdefghijklmnop
#      An App Password is a 16-character password you create in your Google
#      Account under Security > 2-Step Verification > App passwords.
#      Never use your normal Gmail password. Never share the .env file.
#   3. uvicorn main:app --reload
#   4. Open http://127.0.0.1:8000
#      (Browsers only allow location access on localhost or https sites.)
#
# NOTE ON THE AQI NUMBER
#   Open-Meteo's own "European AQI" uses a different scale from India's (0-500).
#   So this app works out an approximate Indian AQI from the pollutant amounts.
#   It uses current readings, not official 24-hour averages, so it is an
#   estimate and not official CPCB data.

import html                      # html.escape() makes user text safe to show on a page
import os                        # reads environment variables
import re                        # simple pattern matching (email address check)
import smtplib                   # Python's built-in tool for sending email
import sqlite3                   # Python's built-in database
import uuid                      # random, unguessable file names
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

import httpx                     # makes web requests to Open-Meteo
from dotenv import load_dotenv   # loads the .env file
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

# -----------------------------------------------------------------------------
# SETTINGS
# -----------------------------------------------------------------------------
load_dotenv()

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
KSPCB_RECIPIENTS = ["ho@kspcb.gov.in", "bngcitysouth@kspcb.gov.in"]

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "database" / "complaints.db"
EVIDENCE_DIR = BASE_DIR / "database" / "evidence"

MAX_DESCRIPTION_CHARS = 1000
MAX_LOCATION_CHARS = 200
MAX_NAME_CHARS = 100
MAX_EMAIL_CHARS = 254
MAX_PHOTO_BYTES = 5 * 1024 * 1024    # 5 MB
MAX_VIDEO_BYTES = 20 * 1024 * 1024   # 20 MB

OPEN_METEO_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

# India Standard Time = UTC + 5:30 (written by hand, so no extra package is needed)
IST = timezone(timedelta(hours=5, minutes=30))

app = FastAPI(title="Bengaluru Air Quality")


# =============================================================================
# PART 1: SHARED PAGE FRAME (CSS + NAV BAR)
# =============================================================================
# Plain strings (not f-strings), so the CSS curly braces are safe.
BASE_CSS = """
  :root { --ink:#0f2a43; --blue:#1b5fae; --sky:#eaf3fc; --line:#cfe0f2; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         background: var(--sky); color: var(--ink); line-height: 1.55; }
  main { max-width: 720px; margin: 0 auto; padding: 16px; }
  a { color: var(--blue); }
  h1 { font-size: clamp(1.5rem, 5vw, 2.1rem); margin: 12px 0 6px; }

  /* ---------- nav bar ---------- */
  .aq-nav { background:#1b5fae; color:#fff; }
  .aq-nav-inner { max-width:960px; margin:0 auto; padding:0 16px; display:flex; align-items:center;
                  justify-content:space-between; flex-wrap:wrap; }
  .aq-brand { color:#fff; font-weight:700; font-size:1.05rem; padding:14px 0; text-decoration:none; }
  .aq-toggle { position:absolute; opacity:0; pointer-events:none; }
  .aq-burger { display:none; cursor:pointer; padding:8px 12px; border:1px solid rgba(255,255,255,.6);
               border-radius:6px; font-size:.95rem; }
  .aq-toggle:focus-visible + .aq-burger { outline:3px solid #fff; outline-offset:2px; }
  .aq-links { list-style:none; margin:0; padding:0; display:flex; gap:4px; }
  .aq-links a { display:block; color:#fff; text-decoration:none; padding:16px 14px; border-bottom:4px solid transparent; }
  .aq-links a:hover { background:rgba(255,255,255,.12); }
  .aq-links a.active { background:rgba(255,255,255,.18); border-bottom-color:#fff; font-weight:700; }
  @media (max-width:640px) {
    .aq-burger { display:inline-block; }
    .aq-links { display:none; flex-direction:column; width:100%; gap:0; padding-bottom:8px; }
    .aq-toggle:checked ~ .aq-links { display:flex; }
    .aq-links a { padding:14px 4px; border-bottom:1px solid rgba(255,255,255,.2); }
    .aq-links a.active { padding-left:10px; border-bottom-color:#fff; }
  }

  /* ---------- cards and text ---------- */
  .card { background:#fff; border:1px solid var(--line); border-radius:10px; padding:18px 20px; margin:16px 0; }
  .card h2 { margin:0 0 10px; font-size:1.15rem; color:var(--blue); }
  .card p { margin:0 0 10px; }
  .card p:last-child { margin-bottom:0; }
  .card ul { margin:0; padding-left:20px; }
  .card li { margin-bottom:8px; }
  .card li:last-child { margin-bottom:0; }
  .small-note { font-size:.9rem; color:#4a6075; margin-top:12px !important; }
  .mask { border-left:6px solid var(--blue); }
  .error { border-left:6px solid #d33a2f; }
  .note { background:#fff; border-left:6px solid var(--blue); border-radius:6px; padding:12px 16px; margin:12px 0; font-size:.95rem; }
  footer { max-width:720px; margin:0 auto; padding:0 16px 32px; font-size:.85rem; color:#4a6075; }
  button { background:var(--blue); color:#fff; border:0; border-radius:6px; padding:11px 18px;
           font:inherit; font-weight:600; cursor:pointer; }
  button:disabled { opacity:.6; cursor:wait; }
  button.secondary { background:#fff; color:var(--blue); border:1px solid var(--blue); padding:8px 14px; margin-top:8px; }

  /* ---------- home: the big reading ---------- */
  .reading { --bg:#5b6b7b; --fg:#fff; background:var(--bg); color:var(--fg); border-radius:12px; padding:26px 22px 22px; margin:16px 0; }
  .reading[data-level="0"] { --bg:#2e8b57; --fg:#fff; }
  .reading[data-level="1"] { --bg:#f2c230; --fg:#1d1a08; }
  .reading[data-level="2"] { --bg:#e8841a; --fg:#231100; }
  .reading[data-level="3"] { --bg:#d33a2f; --fg:#fff; }
  .reading[data-level="4"] { --bg:#7b2d8e; --fg:#fff; }
  .reading[data-level="5"] { --bg:#5c0f1e; --fg:#fff; }
  .reading .place { margin:0; opacity:.9; }
  .reading .aqi { font-size:clamp(5rem,24vw,9rem); font-weight:800; line-height:1; letter-spacing:-.03em; margin:6px 0 4px; }
  .reading .cat { font-size:1.6rem; font-weight:700; margin:0; }
  .pollutants { display:flex; gap:28px; flex-wrap:wrap; }
  .pollutants span { display:block; font-size:.85rem; color:#4a6075; }
  .pollutants strong { font-size:1.4rem; }
  .row { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }

  /* ---------- learn page ---------- */
  dl { margin:0; } dt { font-weight:700; margin-top:12px; } dt:first-child { margin-top:0; } dd { margin:2px 0 0; }
  .table-wrap { overflow-x:auto; }
  table { width:100%; border-collapse:collapse; min-width:420px; }
  th, td { text-align:left; padding:10px 12px; }
  th { background:var(--sky); border-bottom:2px solid var(--line); }
  td:first-child { font-weight:700; }
  tr.c0 td { background:#d5eddf; } tr.c1 td { background:#fbefbf; } tr.c2 td { background:#fadcb8; }
  tr.c3 td { background:#f6c6c1; } tr.c4 td { background:#e4cbeb; } tr.c5 td { background:#d9a9b2; }

  /* ---------- complaint form ---------- */
  label { display:block; font-weight:600; margin:16px 0 4px; }
  .hint { font-weight:400; color:#4a6075; font-size:.88rem; }
  input[type=text], input[type=email], textarea { width:100%; padding:10px; font:inherit; border:1px solid #9db8d4; border-radius:6px; }
  textarea { min-height:140px; resize:vertical; }
  input[type=file] { width:100%; }
  form button[type=submit] { margin-top:20px; }
  .count { font-size:.85rem; color:#4a6075; text-align:right; }
  pre { white-space:pre-wrap; word-wrap:break-word; background:#f4f8fc; border:1px solid var(--line);
        border-radius:6px; padding:12px; font:inherit; font-size:.95rem; }
"""

# The pages in the nav bar: (address, label, key)
NAV_ITEMS = [
    ("/", "Home", "home"),
    ("/complaint", "File a Complaint", "complaint"),
    ("/learn", "Learn About AQI", "learn"),
]


def nav_html(active: str) -> str:
    """Build the nav bar. The link whose key equals `active` is highlighted."""
    links = ""
    for href, label, key in NAV_ITEMS:
        if key == active:
            links += f'<li><a href="{href}" class="active" aria-current="page">{label}</a></li>'
        else:
            links += f'<li><a href="{href}">{label}</a></li>'
    return (
        '<nav class="aq-nav" aria-label="Main"><div class="aq-nav-inner">'
        '<a class="aq-brand" href="/">Bengaluru Air Quality</a>'
        '<input type="checkbox" id="aq-toggle" class="aq-toggle" aria-label="Open menu">'
        '<label for="aq-toggle" class="aq-burger">Menu</label>'
        f'<ul class="aq-links">{links}</ul></div></nav>'
    )


def page(title: str, active: str, body_html: str, footer_text: str = "") -> str:
    """Wrap a page body in the shared frame. `title` must already be safe text."""
    footer = f"<footer>{footer_text}</footer>" if footer_text else ""
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{title}</title><style>{BASE_CSS}</style></head><body>"
        + nav_html(active)
        + "<main>" + body_html + "</main>" + footer + "</body></html>"
    )


# =============================================================================
# PART 2: AQI API  (GET /api/aqi)
# =============================================================================
# Each pollutant has "breakpoints": (conc_low, conc_high, aqi_low, aqi_high).
# The final AQI is the WORST (highest) pollutant, as in the CPCB method.
# Units: ug/m3, except CO which is mg/m3.
BREAKPOINTS = {
    "pm25": [(0, 30, 0, 50), (30, 60, 51, 100), (60, 90, 101, 200),
             (90, 120, 201, 300), (120, 250, 301, 400), (250, 380, 401, 500)],
    "pm10": [(0, 50, 0, 50), (50, 100, 51, 100), (100, 250, 101, 200),
             (250, 350, 201, 300), (350, 430, 301, 400), (430, 600, 401, 500)],
    "no2":  [(0, 40, 0, 50), (40, 80, 51, 100), (80, 180, 101, 200),
             (180, 280, 201, 300), (280, 400, 301, 400), (400, 500, 401, 500)],
    "so2":  [(0, 40, 0, 50), (40, 80, 51, 100), (80, 380, 101, 200),
             (380, 800, 201, 300), (800, 1600, 301, 400), (1600, 2000, 401, 500)],
    "o3":   [(0, 50, 0, 50), (50, 100, 51, 100), (100, 168, 101, 200),
             (168, 208, 201, 300), (208, 748, 301, 400), (748, 1000, 401, 500)],
    "co":   [(0, 1, 0, 50), (1, 2, 51, 100), (2, 10, 101, 200),
             (10, 17, 201, 300), (17, 34, 301, 400), (34, 50, 401, 500)],
}


def sub_index(pollutant: str, value: float) -> float:
    """AQI contribution of one pollutant (slides between the range's AQI limits)."""
    for c_low, c_high, i_low, i_high in BREAKPOINTS[pollutant]:
        if value <= c_high:
            return i_low + (i_high - i_low) * (max(value, c_low) - c_low) / (c_high - c_low)
    return 500.0


def category_for(aqi: int) -> str:
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 200:
        return "Poor"
    if aqi <= 300:
        return "Very Poor"
    if aqi <= 400:
        return "Severe"
    return "Very Severe"


def api_error(message: str, status: int) -> JSONResponse:
    """All API errors have the same shape: {"error": true, "message": "..."}."""
    return JSONResponse({"error": True, "message": message}, status_code=status)


@app.get("/api/aqi")
async def get_aqi(lat: float = 12.9716, lon: float = 77.5946):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return api_error("Latitude or longitude is out of range.", 400)

    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "european_aqi,pm2_5,pm10,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone",
        "timezone": "Asia/Kolkata",
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(OPEN_METEO_URL, params=params)
            response.raise_for_status()
            current = response.json()["current"]
    except httpx.TimeoutException:
        return api_error("The air quality service took too long to answer. Please try again.", 504)
    except (httpx.HTTPError, KeyError, ValueError):
        return api_error("Could not get air quality data right now. Please try again later.", 502)

    pm25 = current.get("pm2_5")
    pm10 = current.get("pm10")
    no2 = current.get("nitrogen_dioxide")
    so2 = current.get("sulphur_dioxide")
    o3 = current.get("ozone")
    co_ug = current.get("carbon_monoxide")                    # micrograms per m3
    co_mg = co_ug / 1000 if co_ug is not None else None       # milligrams per m3

    readings = {"pm25": pm25, "pm10": pm10, "no2": no2, "so2": so2, "o3": o3, "co": co_mg}
    scores = [sub_index(name, v) for name, v in readings.items() if v is not None]
    if not scores:
        return api_error("No air quality readings are available for this location.", 502)

    aqi = min(round(max(scores)), 500)
    return {
        "aqi": aqi,
        "category": category_for(aqi),
        "european_aqi": current.get("european_aqi"),
        "pm25": pm25, "pm10": pm10, "co": co_ug, "no2": no2, "so2": so2, "o3": o3,
        "timestamp": current.get("time"),
        "location_name": "Your location",
    }


# =============================================================================
# PART 3: HOME PAGE  (GET /)
# =============================================================================
HOME_BODY = r"""
<div class="card note" id="locMsg" hidden></div>

<section class="reading" id="reading" data-level="" aria-live="polite">
  <p class="place" id="place">Bengaluru air quality</p>
  <div class="aqi" id="aqiValue">--</div>
  <p class="cat" id="aqiCategory">Loading...</p>
</section>

<section class="card error" id="errorBox" hidden><p id="errorText"></p></section>

<section class="card">
  <div class="pollutants">
    <div><span>PM2.5 (ug/m3)</span><strong id="pm25">--</strong></div>
    <div><span>PM10 (ug/m3)</span><strong id="pm10">--</strong></div>
  </div>
</section>

<section class="card row">
  <span>Last updated: <strong id="updated">--</strong></span>
  <button id="refreshBtn" type="button">Refresh</button>
</section>

<section class="card" id="actionsCard" hidden>
  <h2>Recommended Actions for You</h2>
  <ul id="actionsList"></ul>
</section>

<section class="card" id="purifierCard" hidden>
  <h2>Budget-Friendly Air Purifier Options</h2>
  <ul>
    <li>HEPA filter + box fan DIY air purifier (lowest cost, requires some DIY skill)</li>
    <li>Basic HEPA air purifier (entry-level models from reputable brands)</li>
    <li>Indoor plants (limited effect but low cost)</li>
    <li>Keep windows closed and use a damp cloth to wipe surfaces daily</li>
  </ul>
  <p class="small-note">These are general suggestions, not medical advice. For health concerns, consult a doctor.</p>
</section>

<section class="card mask" id="maskCard" hidden>
  <h2>Mask Guidance</h2>
  <p id="maskText"></p>
</section>

<p class="small-note">Data source: Open-Meteo (free, no API key). This is not official government monitoring data.</p>

<script>
  // Test any AQI value by opening  /?aqi=250
  var TEST_AQI = new URLSearchParams(location.search).get("aqi");

  var DEFAULT_LAT = 12.9716, DEFAULT_LON = 77.5946;   // Bangalore city center
  var POLL_MS = 10 * 60 * 1000;                        // refresh every 10 minutes
  var currentLat = DEFAULT_LAT, currentLon = DEFAULT_LON;

  // Six AQI levels, each with its recommended actions.
  var LEVELS = [
    { name: "Good", actions: [
      "Air quality is good.", "Normal outdoor activities are fine." ]},
    { name: "Moderate", actions: [
      "Unusually sensitive people should consider reducing prolonged outdoor exertion." ]},
    { name: "Poor", actions: [
      "Sensitive groups (children, elderly, people with heart/lung conditions) should limit outdoor activity.",
      "Consider wearing a well-fitted N95 mask if you must go outside for long periods.",
      "Keep windows closed." ]},
    { name: "Very Poor", actions: [
      "Avoid prolonged outdoor activity.", "Everyone should wear an N95 mask outdoors.",
      "Use an indoor air purifier if available.", "Keep windows and doors closed." ]},
    { name: "Severe", actions: [
      "Stay indoors.", "Avoid all outdoor physical activity.",
      "If you must go out, wear a well-fitted N95 mask.", "Run an air purifier if you have one." ]},
    { name: "Very Severe (Emergency)", actions: [
      "Do not go outdoors unless absolutely necessary.",
      "Wear N95 mask even indoors if AQI is high inside.", "Follow local authority guidance." ]}
  ];

  function levelFor(aqi) {
    if (aqi <= 50) return 0;
    if (aqi <= 100) return 1;
    if (aqi <= 200) return 2;
    if (aqi <= 300) return 3;
    if (aqi <= 400) return 4;
    return 5;
  }

  function maskTextFor(aqi) {
    if (aqi >= 201) return "N95 or KN95 mask strongly recommended. Surgical/cloth masks are not sufficient for PM2.5.";
    if (aqi >= 101) return "N95 mask recommended for sensitive groups. Surgical masks offer limited protection.";
    return "";
  }

  function fmt(v) { return (v === null || v === undefined) ? "--" : Number(v).toFixed(1); }

  function showError(message) {
    document.getElementById("aqiValue").textContent = "--";
    document.getElementById("aqiCategory").textContent = "No data";
    document.getElementById("reading").dataset.level = "";
    document.getElementById("errorText").textContent = message;
    document.getElementById("errorBox").hidden = false;
    ["actionsCard", "purifierCard", "maskCard"].forEach(function (id) {
      document.getElementById(id).hidden = true;
    });
  }

  function render(data) {
    var aqi = Math.round(Number(data.aqi));
    if (TEST_AQI !== null && !isNaN(Number(TEST_AQI))) aqi = Math.round(Number(TEST_AQI));
    if (!isFinite(aqi)) { showError("The air quality value is missing. Please try again later."); return; }

    var level = levelFor(aqi);
    document.getElementById("errorBox").hidden = true;
    document.getElementById("reading").dataset.level = level;
    document.getElementById("aqiValue").textContent = aqi;
    document.getElementById("aqiCategory").textContent = LEVELS[level].name;
    document.getElementById("pm25").textContent = fmt(data.pm25);
    document.getElementById("pm10").textContent = fmt(data.pm10);
    document.getElementById("updated").textContent =
      data.timestamp ? data.timestamp.replace("T", " ") + " IST" : "--";

    var list = document.getElementById("actionsList");
    list.textContent = "";
    LEVELS[level].actions.forEach(function (sentence) {
      var li = document.createElement("li");
      li.textContent = sentence;               // textContent is safe (never run as HTML)
      list.appendChild(li);
    });
    document.getElementById("actionsCard").hidden = false;
    document.getElementById("purifierCard").hidden = !(aqi > 100);

    var maskText = maskTextFor(aqi);
    document.getElementById("maskText").textContent = maskText;
    document.getElementById("maskCard").hidden = (maskText === "");
  }

  async function loadAqi() {
    var button = document.getElementById("refreshBtn");
    button.disabled = true;
    try {
      var response = await fetch("/api/aqi?lat=" + currentLat + "&lon=" + currentLon);
      var data = await response.json();
      if (data.error) { showError(data.message); return; }
      render(data);
    } catch (err) {
      showError("Could not reach the server. Check your connection and press Refresh.");
    } finally {
      button.disabled = false;
    }
  }

  function useDefaultLocation() {
    currentLat = DEFAULT_LAT; currentLon = DEFAULT_LON;
    var box = document.getElementById("locMsg");
    box.textContent = "Location access denied. Showing Bangalore city center data.";
    box.hidden = false;
    document.getElementById("place").textContent = "Bangalore city center";
    loadAqi();
  }

  function start() {
    if (!navigator.geolocation) { useDefaultLocation(); return; }
    navigator.geolocation.getCurrentPosition(
      function (pos) {
        currentLat = pos.coords.latitude; currentLon = pos.coords.longitude;
        document.getElementById("place").textContent = "Your location";
        loadAqi();
      },
      function () { useDefaultLocation(); },
      { timeout: 10000 }
    );
  }

  document.getElementById("refreshBtn").addEventListener("click", loadAqi);
  setInterval(loadAqi, POLL_MS);
  start();
</script>
"""

HOME_FOOTER = "This is general guidance based on public air quality recommendations. It is not medical advice."


@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse(page("Air Quality - Bengaluru", "home", HOME_BODY, HOME_FOOTER))


# =============================================================================
# PART 4: LEARN PAGE  (GET /learn)
# =============================================================================
LEARN_BODY = """
<h1>Learn about air quality</h1>

<section class="card">
  <h2>What is AQI?</h2>
  <p>AQI stands for Air Quality Index. It is a number from 0 to 500 or more that tells you how polluted the air is.</p>
  <p>A higher number means the air is more polluted.</p>
</section>

<section class="card">
  <h2>What are the main pollutants?</h2>
  <dl>
    <dt>PM2.5</dt>
    <dd>Very tiny particles in the air, less than 2.5 micrometres wide. PM2.5 is the most harmful of the group because the particles are small enough to get deep into the lungs and enter the bloodstream.</dd>
    <dt>PM10</dt>
    <dd>Larger dust and smoke particles, less than 10 micrometres wide. They come from road dust, construction and burning.</dd>
    <dt>NO2 (nitrogen dioxide)</dt>
    <dd>A gas that comes mostly from vehicle engines and power plants.</dd>
    <dt>SO2 (sulphur dioxide)</dt>
    <dd>A gas released when coal and oil are burned, often by industry.</dd>
    <dt>O3 (ozone)</dt>
    <dd>A gas that forms near the ground when sunlight reacts with vehicle and industrial fumes. It is usually higher on sunny afternoons.</dd>
    <dt>CO (carbon monoxide)</dt>
    <dd>A gas with no colour or smell, produced when fuel does not burn fully. Vehicles are a common source.</dd>
  </dl>
</section>

<section class="card">
  <h2>AQI categories and what they mean</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Category</th><th>AQI range</th><th>What it means</th></tr></thead>
    <tbody>
      <tr class="c0"><td>Good</td><td>0-50</td><td>Air quality is good.</td></tr>
      <tr class="c1"><td>Moderate</td><td>51-100</td><td>Acceptable for most people. Very sensitive people may notice effects.</td></tr>
      <tr class="c2"><td>Poor</td><td>101-200</td><td>Sensitive groups should limit time outdoors.</td></tr>
      <tr class="c3"><td>Very Poor</td><td>201-300</td><td>Everyone should reduce time outdoors.</td></tr>
      <tr class="c4"><td>Severe</td><td>301-400</td><td>Stay indoors as much as possible.</td></tr>
      <tr class="c5"><td>Very Severe</td><td>401+</td><td>Emergency level. Avoid going outdoors.</td></tr>
    </tbody>
  </table></div>
</section>

<section class="card">
  <h2>Where does Bangalore's air pollution come from?</h2>
  <ul>
    <li>Vehicle exhaust</li>
    <li>Construction dust</li>
    <li>Garbage burning</li>
    <li>Industrial emissions</li>
  </ul>
  <p style="margin-top:12px">Bangalore has 26 air monitoring stations, including 11 continuous stations, operated by the Karnataka State Pollution Control Board (KSPCB).</p>
</section>

<section class="card">
  <h2>How can I protect myself?</h2>
  <ul>
    <li><strong>Mask:</strong> A well-fitted N95 or KN95 mask filters fine particles better than cloth or surgical masks.</li>
    <li><strong>Air purifier:</strong> A HEPA air purifier can help clean the air inside a room. Keep windows closed while it runs.</li>
    <li><strong>Stay indoors:</strong> When AQI is high, spend less time outside and avoid hard exercise outdoors.</li>
  </ul>
  <p style="margin-top:12px">Check the <a href="/">Home page</a> for advice based on today's AQI.</p>
</section>

<section class="card">
  <h2>How can I report air pollution?</h2>
  <ul>
    <li><strong>CPCB SAMEER App:</strong> Download it from the Play Store or App Store. You can upload photos, and your GPS location is captured automatically.</li>
    <li><strong>Karnataka Janaspandana portal:</strong> For state government grievances. Visit <a href="https://ipgrs.karnataka.gov.in/" target="_blank" rel="noopener">ipgrs.karnataka.gov.in</a>.</li>
    <li><strong>KSPCB email:</strong> Send written complaints to the pollution control board at <a href="mailto:ho@kspcb.gov.in">ho@kspcb.gov.in</a>. You can also use our <a href="/complaint">complaint form</a>.</li>
  </ul>
</section>

<section class="card">
  <h2>Further reading</h2>
  <ul>
    <li><a href="https://airquality.cpcb.gov.in" target="_blank" rel="noopener">CPCB official air quality portal</a></li>
    <li><a href="https://kspcb.karnataka.gov.in" target="_blank" rel="noopener">KSPCB website</a></li>
  </ul>
</section>
"""

LEARN_FOOTER = ("This page is for general awareness. For health concerns, consult a doctor. "
                "For official air quality data, refer to CPCB/KSPCB sources.")


@app.get("/learn", response_class=HTMLResponse)
def learn():
    return HTMLResponse(page("Learn About AQI", "learn", LEARN_BODY, LEARN_FOOTER))


# =============================================================================
# PART 5: COMPLAINT MODULE  (GET and POST /complaint)
# =============================================================================
def init_db() -> None:
    """Create the folders and the 'complaints' table if they do not exist yet."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS complaints (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_name     TEXT,
                user_email    TEXT,
                description   TEXT NOT NULL,
                location_text TEXT NOT NULL,
                latitude      REAL,
                longitude     REAL,
                photo_path    TEXT,
                video_path    TEXT,
                status        TEXT NOT NULL DEFAULT 'pending'
                              CHECK (status IN ('pending', 'emailed', 'resolved')),
                created_at    TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


@app.on_event("startup")
def on_startup() -> None:
    """FastAPI runs this once when the server starts."""
    init_db()


# ---- File checking ----------------------------------------------------------
# Browsers tell us a file's name and type, but both can be faked. So we look at
# the first few bytes of the file itself ("magic bytes"), which show the real format.

# MP4 files have the text "ftyp" at bytes 4-8, then a 4-letter "brand".
# Only common MP4 brands are accepted (this also rejects HEIC photos).
MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"dash", b"M4V "}


def detect_file_type(data: bytes):
    """Return (extension, kind) from the file's real content, or None if unknown."""
    if data.startswith(b"\xff\xd8\xff"):                  # JPEG
        return ("jpg", "photo")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):             # PNG
        return ("png", "photo")
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in MP4_BRANDS:   # MP4
        return ("mp4", "video")
    return None


def read_and_check_upload(upload: Optional[UploadFile], max_bytes: int, expected_kind: str, label: str):
    """
    Read an uploaded file and check it. Returns (bytes, extension),
    or None if nothing was uploaded. Raises ValueError with a friendly message
    if the file is not acceptable.
    """
    if upload is None or not upload.filename:     # empty file box = empty filename
        return None
    data = upload.file.read(max_bytes + 1)        # read one byte extra to detect "too big"
    if len(data) == 0:
        return None
    if len(data) > max_bytes:
        raise ValueError(f"The {label} is too large. The limit is {max_bytes // (1024 * 1024)} MB.")
    detected = detect_file_type(data)
    if detected is None or detected[1] != expected_kind:
        allowed = "JPEG or PNG" if expected_kind == "photo" else "MP4"
        raise ValueError(f"The {label} must be a real {allowed} file.")
    return data, detected[0]


def save_evidence(data: bytes, extension: str) -> str:
    """Save bytes in database/evidence/ under a random UUID name.
    The user's own filename is NEVER used (it could contain tricks like '../')."""
    filename = f"{uuid.uuid4()}.{extension}"
    (EVIDENCE_DIR / filename).write_bytes(data)
    return f"database/evidence/{filename}"


# ---- Email ------------------------------------------------------------------
def one_line(text: str) -> str:
    """Squash all whitespace, including line breaks, into single spaces (safe for subjects)."""
    return " ".join(text.split())


def build_email(description: str, location_text: str, latitude, longitude, created: datetime):
    """Create the email subject and body. Returns (subject, body)."""
    date_text = created.strftime("%d %b %Y")
    time_text = created.strftime("%d %b %Y, %I:%M %p IST")
    subject = f"Air Pollution Complaint from Citizen — {one_line(location_text)} — {date_text}"

    lines = [
        "Dear Sir/Madam,", "",
        "A citizen has submitted the following air pollution complaint.", "",
        "Description:", description, "",
        f"Location: {location_text}",
    ]
    if latitude is not None and longitude is not None:
        lines.append(f"Coordinates: {latitude}, {longitude}")
    lines += [
        f"Submitted on: {time_text}", "",
        "Photos/videos are available on request.", "",
        "Regards,", "Citizen complaint form",
    ]
    return subject, "\n".join(lines)


def send_email(subject: str, body: str):
    """Send through Gmail. Returns (True, "") or (False, "reason").
    Never crashes: the complaint is already saved, so a failed email must not lose it."""
    if not GMAIL_ADDRESS or not GMAIL_APP_PASSWORD:
        return False, "Email is not set up on the server (missing .env values)."

    message = EmailMessage()
    message["From"] = GMAIL_ADDRESS
    message["To"] = ", ".join(KSPCB_RECIPIENTS)
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:   # 465 = encrypted
            server.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            server.send_message(message)
        return True, ""
    except Exception as error:
        print("Email failed:", error)       # full detail goes to the server log only
        return False, "The email could not be sent right now."


# ---- Form page (embedded HTML) ---------------------------------------------
# enctype="multipart/form-data" is REQUIRED for file uploads.
FORM_BODY = """
<h1>File an air pollution complaint</h1>
<div class="note">
  Your complaint text and location are emailed to the Karnataka State Pollution Control Board (KSPCB).
  KSPCB does not guarantee a reply. For official tracking, also file via the CPCB SAMEER app or the
  <a href="https://ipgrs.karnataka.gov.in/" target="_blank" rel="noopener">Karnataka Janaspandana portal</a>.
</div>

<form class="card" method="post" action="/complaint" enctype="multipart/form-data">

  <label for="description">What is happening? <span class="hint">(required)</span></label>
  <textarea id="description" name="description" maxlength="1000" required
            placeholder="Example: Thick smoke from burning garbage near the park, every evening."></textarea>
  <div class="count"><span id="count">0</span> / 1000</div>

  <label for="location_text">Where is it? <span class="hint">(required)</span></label>
  <input type="text" id="location_text" name="location_text" maxlength="200" required
         placeholder="Street, area, landmark">
  <input type="hidden" id="latitude" name="latitude">
  <input type="hidden" id="longitude" name="longitude">
  <button type="button" class="secondary" id="gpsBtn">Add my current GPS location</button>
  <div class="hint" id="gpsStatus"></div>

  <label for="photo">Photo <span class="hint">(optional, JPEG or PNG, up to 5 MB)</span></label>
  <input type="file" id="photo" name="photo" accept="image/jpeg,image/png">

  <label for="video">Video <span class="hint">(optional, MP4, up to 20 MB)</span></label>
  <input type="file" id="video" name="video" accept="video/mp4">
  <div class="hint">Photos and videos are saved with your complaint. They are not attached to the email, but can be shared on request.</div>

  <label for="user_name">Your name <span class="hint">(optional)</span></label>
  <input type="text" id="user_name" name="user_name" maxlength="100" autocomplete="name">

  <label for="user_email">Your email <span class="hint">(optional, for follow-up)</span></label>
  <input type="email" id="user_email" name="user_email" maxlength="254" autocomplete="email">
  <div class="hint">Your name and email are stored with your complaint. They are not included in the email to KSPCB.</div>

  <button type="submit">Send complaint</button>
</form>

<script>
  var box = document.getElementById("description");
  box.addEventListener("input", function () {
    document.getElementById("count").textContent = box.value.length;
  });
  document.getElementById("gpsBtn").addEventListener("click", function () {
    var status = document.getElementById("gpsStatus");
    if (!navigator.geolocation) { status.textContent = "Your browser cannot share location."; return; }
    status.textContent = "Getting location...";
    navigator.geolocation.getCurrentPosition(function (pos) {
      document.getElementById("latitude").value = pos.coords.latitude.toFixed(6);
      document.getElementById("longitude").value = pos.coords.longitude.toFixed(6);
      status.textContent = "GPS location added.";
    }, function () {
      status.textContent = "Could not get location. Please type the place above instead.";
    });
  });
</script>
"""


def error_page(messages) -> HTMLResponse:
    """Show a list of problems and a link back to the form."""
    items = "".join(f"<li>{html.escape(m)}</li>" for m in messages)    # escape every message
    body = (
        "<h1>Please fix the following</h1>"
        f"<div class='card error'><ul>{items}</ul></div>"
        "<p><a href='/complaint'>Go back to the form</a></p>"
    )
    return HTMLResponse(page("Complaint not sent", "complaint", body), status_code=400)


@app.get("/complaint", response_class=HTMLResponse)
def show_form():
    return HTMLResponse(page("File a complaint", "complaint", FORM_BODY))


def parse_coordinate(text: str, low: float, high: float):
    """Turn text like '12.97' into a number. Returns None if empty or invalid."""
    text = text.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if low <= value <= high else None


# A normal "def" (not "async def") on purpose: FastAPI runs it in a worker thread,
# so slow work like sending email does not freeze the server.
@app.post("/complaint", response_class=HTMLResponse)
def submit_complaint(
    description: str = Form(...),
    location_text: str = Form(...),
    user_name: str = Form(""),
    user_email: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    photo: Optional[UploadFile] = File(None),
    video: Optional[UploadFile] = File(None),
):
    # ---- 1. Clean and check the text fields
    description = description.strip()
    location_text = location_text.strip()
    user_name = user_name.strip()
    user_email = user_email.strip()

    errors = []
    if not description:
        errors.append("Please describe the problem.")
    elif len(description) > MAX_DESCRIPTION_CHARS:
        errors.append(f"The description must be {MAX_DESCRIPTION_CHARS} characters or fewer.")
    if not location_text:
        errors.append("Please enter the location.")
    elif len(location_text) > MAX_LOCATION_CHARS:
        errors.append(f"The location must be {MAX_LOCATION_CHARS} characters or fewer.")
    if len(user_name) > MAX_NAME_CHARS:
        errors.append(f"The name must be {MAX_NAME_CHARS} characters or fewer.")
    if user_email and (len(user_email) > MAX_EMAIL_CHARS
                       or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", user_email)):
        errors.append("The email address does not look right.")

    lat = parse_coordinate(latitude, -90, 90)
    lon = parse_coordinate(longitude, -180, 180)
    if lat is None or lon is None:       # keep coordinates only if both are valid
        lat = lon = None

    # ---- 2. Check the uploaded files BEFORE saving anything
    photo_result = video_result = None
    try:
        photo_result = read_and_check_upload(photo, MAX_PHOTO_BYTES, "photo", "photo")
    except ValueError as problem:
        errors.append(str(problem))
    try:
        video_result = read_and_check_upload(video, MAX_VIDEO_BYTES, "video", "video")
    except ValueError as problem:
        errors.append(str(problem))

    if errors:
        return error_page(errors)

    # ---- 3. Save the files (UUID names)
    photo_path = save_evidence(*photo_result) if photo_result else None
    video_path = save_evidence(*video_result) if video_result else None

    # ---- 4. Save the complaint in the database
    created = datetime.now(IST)
    conn = sqlite3.connect(DB_PATH)
    try:
        # The ? marks are placeholders. SQLite fills them in safely, so user text
        # can never run as SQL code (this prevents "SQL injection").
        cursor = conn.execute(
            """
            INSERT INTO complaints
                (user_name, user_email, description, location_text,
                 latitude, longitude, photo_path, video_path, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (user_name or None, user_email or None, description, location_text,
             lat, lon, photo_path, video_path, created.isoformat(timespec="seconds")),
        )
        conn.commit()
        complaint_id = cursor.lastrowid
    finally:
        conn.close()

    # ---- 5. Email KSPCB
    subject, body = build_email(description, location_text, lat, lon, created)
    sent, reason = send_email(subject, body)
    if sent:
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.execute("UPDATE complaints SET status = ? WHERE id = ?", ("emailed", complaint_id))
            conn.commit()
        finally:
            conn.close()

    # ---- 6. Thank-you page (html.escape on everything the user typed)
    if sent:
        status_html = "<p>Your complaint was emailed to KSPCB.</p>"
    else:
        status_html = (
            "<p><strong>Your complaint was saved, but the email to KSPCB was not sent.</strong> "
            f"{html.escape(reason)} Please also file through the SAMEER app or Janaspandana portal.</p>"
        )
    evidence_html = ""
    if photo_path or video_path:
        evidence_html = "<p>Your photo/video was saved with this complaint and can be shared on request.</p>"

    thank_you = f"""
    <h1>Thank you</h1>
    <div class="card">
      <p>Your complaint ID is <strong>#{complaint_id}</strong>. Please note it down.</p>
      {status_html}
      {evidence_html}
      <p>For official tracking, also file via the CPCB SAMEER app or the
         <a href="https://ipgrs.karnataka.gov.in/" target="_blank" rel="noopener">Karnataka Janaspandana portal</a>.
         KSPCB does not guarantee an email reply.</p>
    </div>
    <div class="card">
      <p><strong>Copy of the email</strong></p>
      <p>To: {html.escape(", ".join(KSPCB_RECIPIENTS))}</p>
      <p>Subject: {html.escape(subject)}</p>
      <pre>{html.escape(body)}</pre>
    </div>
    <p><a href="/complaint">File another complaint</a></p>
    """
    return HTMLResponse(page("Thank you", "complaint", thank_you))
