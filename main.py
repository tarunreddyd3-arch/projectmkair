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

# =============================================================================
# =============================================================================
# PART 6: NEW FEATURES  (PASTE THIS WHOLE FILE AT THE VERY BOTTOM OF main.py)
# =============================================================================
# =============================================================================
#
# WHAT THIS ADDS
#   1. India map on the home page. Zoom in to see more places (cities first,
#      then Bengaluru areas such as Majestic and Kumbalgodu). Tap anywhere on
#      the map to get the AQI for that exact spot.
#   2. History chart + table: the last 7 / 14 / 30 / 60 days for your location.
#   3. Phone alerts (SMS and Telegram). The user picks an AQI threshold from
#      10 to 500 (in steps of 10). Messages also look at PM2.5 and PM10.
#   4. A bigger "Learn About AQI" page: health effects, India vs WHO vs EU
#      standards, and links to the main reports.
#
# DATA SOURCE (free, no key): Open-Meteo Air Quality API.
#   IMPORTANT: Open-Meteo is a computer model, not a set of physical monitoring
#   stations. Its grid is coarse (tens of km), so two Bengaluru areas can show
#   almost the same number. For real station readings, see the note at the end.
#
# NEW ENVIRONMENT VARIABLES (set them in Render > Environment)
#   BASE_URL                 https://your-app.onrender.com   (no trailing slash)
#   CRON_KEY                 any long random text (protects /cron/check-alerts)
#   DATA_DIR                 /var/data   (a Render persistent disk, see notes)
#   -- For Telegram alerts (free) --
#   TELEGRAM_BOT_TOKEN       from @BotFather
#   TELEGRAM_BOT_USERNAME    your bot's username, without the @
#   TELEGRAM_WEBHOOK_SECRET  any random text
#   -- For SMS alerts (optional, paid) --
#   TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM
#
# RENDER NOTES (please read)
#   * Free Render web services go to sleep after ~15 minutes without visits,
#     and the disk is wiped on every restart/deploy. Two fixes:
#       - Add a Render "persistent disk", mount it at /var/data, and set
#         DATA_DIR=/var/data so subscriptions and complaints survive. (paid)
#       - Alerts must be CHECKED on a schedule. Use a free scheduler such as
#         cron-job.org to open this address every 15-30 minutes:
#             https://your-app.onrender.com/cron/check-alerts?key=YOUR_CRON_KEY
#         That also keeps the app awake.
#   * One-time Telegram setup: after deploying, open
#         https://your-app.onrender.com/admin/telegram-set-webhook?key=YOUR_CRON_KEY
#   * SMS in India: Twilio trial accounts only send to numbers you have
#     verified, and sending to Indian numbers normally needs DLT registration.
#     Telegram has none of these limits. An Indian SMS provider (MSG91,
#     Fast2SMS) can replace send_sms() below if you prefer.

import asyncio
import hmac
import math
import secrets

# -----------------------------------------------------------------------------
# 6.0  SETTINGS AND CLEAN-UP OF OLD ROUTES
# -----------------------------------------------------------------------------
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
CRON_KEY = os.getenv("CRON_KEY") or ""
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or ""
TELEGRAM_BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME") or ""
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET") or ""
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID") or ""
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN") or ""
TWILIO_FROM = os.getenv("TWILIO_FROM") or ""

# If DATA_DIR is set (a persistent disk on Render), keep the database there.
# The older functions read these two names when they run, so this just works.
if os.getenv("DATA_DIR"):
    DB_PATH = Path(os.environ["DATA_DIR"]) / "complaints.db"
    EVIDENCE_DIR = Path(os.environ["DATA_DIR"]) / "evidence"

# Remove the OLD home ("/") and learn ("/learn") pages so the new ones below win.
# (FastAPI uses the first route registered for an address.)
app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) not in ("/", "/learn")]

# New nav bar (replaces the list in place) and extra CSS (page() reads BASE_CSS
# every time it runs, so adding to it here works).
NAV_ITEMS[:] = [
    ("/", "Home", "home"),
    ("/alerts", "Phone Alerts", "alerts"),
    ("/complaint", "File a Complaint", "complaint"),
    ("/learn", "Learn About AQI", "learn"),
]

BASE_CSS += """
  #map { height: 440px; border-radius: 10px; border: 1px solid var(--line); z-index: 0; }
  .aqi-pin span { display:flex; align-items:center; justify-content:center; width:34px; height:34px;
                  border-radius:50%; border:2px solid #fff; box-shadow:0 1px 4px rgba(0,0,0,.4);
                  font:700 12px system-ui, sans-serif; }
  .tabs { display:flex; gap:8px; flex-wrap:wrap; margin:6px 0 12px; }
  .tabs button { background:#fff; color:var(--blue); border:1px solid var(--blue); padding:6px 14px; }
  .tabs button.on { background:var(--blue); color:#fff; }
  .chart svg { width:100%; height:auto; display:block; }
  .scroll { max-height:280px; overflow:auto; border:1px solid var(--line); border-radius:6px; }
  .scroll table { min-width:0; }
  .scroll th { position:sticky; top:0; }
  .scroll td, .scroll th { padding:6px 10px; font-size:.92rem; }
  .pill { display:inline-block; padding:2px 8px; border-radius:10px; font-weight:700; font-size:.85rem; }
  .field-row { display:flex; gap:16px; flex-wrap:wrap; }
  .field-row label.inline { display:flex; gap:6px; align-items:center; font-weight:400; margin:6px 0; }
  select { width:100%; padding:10px; font:inherit; border:1px solid #9db8d4; border-radius:6px; background:#fff; }
  input[type=tel], input[type=text].code { width:100%; padding:10px; font:inherit; border:1px solid #9db8d4; border-radius:6px; }
  .msg-example { background:#f4f8fc; border:1px solid var(--line); border-radius:6px; padding:10px 12px; margin:8px 0; font-size:.92rem; }
"""


# -----------------------------------------------------------------------------
# 6.1  PLACES SHOWN ON THE MAP
# -----------------------------------------------------------------------------
# (name, latitude, longitude, tier)
#   tier 1 = always visible, tier 2 = visible when zoomed in a little,
#   tier 3 = Bengaluru areas, visible when zoomed in a lot.
# Coordinates are approximate (good enough for a model grid).
PLACES = [
    # --- tier 1: big cities ---
    ("Delhi", 28.61, 77.21, 1), ("Mumbai", 19.08, 72.88, 1), ("Kolkata", 22.57, 88.36, 1),
    ("Chennai", 13.08, 80.27, 1), ("Bengaluru", 12.97, 77.59, 1), ("Hyderabad", 17.39, 78.49, 1),
    ("Ahmedabad", 23.02, 72.57, 1), ("Pune", 18.52, 73.86, 1), ("Jaipur", 26.91, 75.79, 1),
    ("Lucknow", 26.85, 80.95, 1), ("Patna", 25.59, 85.14, 1), ("Bhopal", 23.26, 77.41, 1),
    ("Guwahati", 26.14, 91.74, 1), ("Thiruvananthapuram", 8.52, 76.94, 1),
    ("Chandigarh", 30.73, 76.78, 1), ("Bhubaneswar", 20.30, 85.82, 1),
    # --- tier 2: more cities ---
    ("Kanpur", 26.45, 80.33, 2), ("Nagpur", 21.15, 79.09, 2), ("Surat", 21.17, 72.83, 2),
    ("Indore", 22.72, 75.86, 2), ("Visakhapatnam", 17.69, 83.22, 2), ("Coimbatore", 11.02, 76.96, 2),
    ("Kochi", 9.93, 76.27, 2), ("Mysuru", 12.30, 76.64, 2), ("Mangaluru", 12.91, 74.86, 2),
    ("Hubballi", 15.36, 75.12, 2), ("Belagavi", 15.85, 74.50, 2), ("Kalaburagi", 17.33, 76.83, 2),
    ("Tumakuru", 13.34, 77.10, 2), ("Shivamogga", 13.93, 75.57, 2), ("Davanagere", 14.47, 75.92, 2),
    ("Ballari", 15.14, 76.92, 2), ("Vijayawada", 16.51, 80.65, 2), ("Madurai", 9.93, 78.12, 2),
    ("Varanasi", 25.32, 83.01, 2), ("Agra", 27.18, 78.01, 2), ("Amritsar", 31.63, 74.87, 2),
    ("Ludhiana", 30.90, 75.86, 2), ("Dehradun", 30.32, 78.03, 2), ("Ranchi", 23.34, 85.31, 2),
    ("Raipur", 21.25, 81.63, 2), ("Srinagar", 34.08, 74.80, 2), ("Jodhpur", 26.24, 73.02, 2),
    ("Gwalior", 26.22, 78.18, 2), ("Ghaziabad", 28.67, 77.45, 2), ("Noida", 28.54, 77.39, 2),
    ("Gurugram", 28.46, 77.03, 2), ("Shillong", 25.58, 91.89, 2), ("Panaji", 15.50, 73.83, 2),
    ("Jammu", 32.73, 74.86, 2), ("Nashik", 19.99, 73.79, 2), ("Rajkot", 22.30, 70.80, 2),
    ("Vadodara", 22.31, 73.18, 2), ("Meerut", 28.98, 77.71, 2), ("Prayagraj", 25.44, 81.85, 2),
    ("Jabalpur", 23.18, 79.99, 2),
    # --- tier 3: Bengaluru areas ---
    ("Majestic", 12.9767, 77.5713, 3), ("Kumbalgodu", 12.8650, 77.4400, 3),
    ("Whitefield", 12.9698, 77.7500, 3), ("Electronic City", 12.8452, 77.6602, 3),
    ("Hebbal", 13.0358, 77.5970, 3), ("Silk Board", 12.9177, 77.6238, 3),
    ("Jayanagar", 12.9250, 77.5938, 3), ("Peenya", 13.0285, 77.5197, 3),
    ("Indiranagar", 12.9784, 77.6408, 3), ("Bellandur", 12.9304, 77.6784, 3),
    ("Yelahanka", 13.1007, 77.5963, 3), ("Kengeri", 12.9174, 77.4833, 3),
    ("Banashankari", 12.9255, 77.5468, 3), ("Rajajinagar", 12.9916, 77.5520, 3),
]

CURRENT_FIELDS = "pm2_5,pm10,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone"


# -----------------------------------------------------------------------------
# 6.2  SMALL HELPERS: cache, AQI from numbers, batch download
# -----------------------------------------------------------------------------
_cache = {}   # key -> (time_saved, value). Lives in memory only.


def cache_get(key: str, max_age_seconds: int):
    item = _cache.get(key)
    if item and (time.time() - item[0]) < max_age_seconds:
        return item[1]
    return None


def cache_set(key: str, value):
    _cache[key] = (time.time(), value)
    if len(_cache) > 500:                       # keep memory small
        oldest = min(_cache, key=lambda k: _cache[k][0])
        _cache.pop(oldest, None)


def aqi_from_values(pm25, pm10, no2, so2, o3, co_ug):
    """Return (aqi, dominant_pollutant) or (None, None). co_ug is micrograms/m3."""
    co_mg = co_ug / 1000 if co_ug is not None else None
    readings = {"pm25": pm25, "pm10": pm10, "no2": no2, "so2": so2, "o3": o3, "co": co_mg}
    scores = {name: sub_index(name, v) for name, v in readings.items() if v is not None}
    if not scores:
        return None, None
    dominant = max(scores, key=scores.get)
    return min(round(scores[dominant]), 500), dominant


async def fetch_current_many(points):
    """
    Download current readings for many (lat, lon) points.
    Open-Meteo accepts several locations in one request; we send 25 at a time.
    Returns a list the same length as `points` (None where a download failed).
    """
    results = [None] * len(points)

    async with httpx.AsyncClient(timeout=20) as client:
        async def do_chunk(start: int):
            chunk = points[start:start + 25]
            params = {
                "latitude": ",".join(str(p[0]) for p in chunk),
                "longitude": ",".join(str(p[1]) for p in chunk),
                "current": CURRENT_FIELDS,
                "timezone": "Asia/Kolkata",
            }
            try:
                response = await client.get(OPEN_METEO_URL, params=params)
                response.raise_for_status()
                data = response.json()
            except Exception as error:
                print("Open-Meteo chunk failed:", error)
                return
            if isinstance(data, dict):          # one location comes back as a dict
                data = [data]
            for i, item in enumerate(data):
                results[start + i] = item.get("current")

        await asyncio.gather(*[do_chunk(s) for s in range(0, len(points), 25)])
    return results


def current_to_summary(cur):
    """Turn one 'current' block into a small dict, or None."""
    if not cur:
        return None
    pm25, pm10 = cur.get("pm2_5"), cur.get("pm10")
    aqi, dominant = aqi_from_values(pm25, pm10, cur.get("nitrogen_dioxide"),
                                    cur.get("sulphur_dioxide"), cur.get("ozone"),
                                    cur.get("carbon_monoxide"))
    if aqi is None:
        return None
    return {"aqi": aqi, "category": category_for(aqi), "dominant": dominant,
            "pm25": pm25, "pm10": pm10, "timestamp": cur.get("time")}


# -----------------------------------------------------------------------------
# 6.3  API: INDIA MAP POINTS  (GET /api/india-map)
# -----------------------------------------------------------------------------
@app.get("/api/india-map")
async def india_map():
    cached = cache_get("india-map", 30 * 60)           # refresh at most every 30 minutes
    if cached:
        return cached

    currents = await fetch_current_many([(p[1], p[2]) for p in PLACES])
    points = []
    for (name, lat, lon, tier), cur in zip(PLACES, currents):
        summary = current_to_summary(cur)
        if summary:
            points.append({"name": name, "lat": lat, "lon": lon, "tier": tier, **summary})

    if not points:
        return api_error("Could not load map data right now. Please try again later.", 502)

    payload = {"points": points, "timestamp": points[0]["timestamp"]}
    cache_set("india-map", payload)
    return payload


# -----------------------------------------------------------------------------
# 6.4  API: HISTORY  (GET /api/history?lat=..&lon=..&days=30)
# -----------------------------------------------------------------------------
HOURLY_KEYS = ["pm2_5", "pm10", "carbon_monoxide", "nitrogen_dioxide", "sulphur_dioxide", "ozone"]


@app.get("/api/history")
async def history(lat: float = 12.9716, lon: float = 77.5946, days: int = 30):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return api_error("Latitude or longitude is out of range.", 400)
    days = max(1, min(days, 92))                        # Open-Meteo allows up to 92 past days

    key = f"hist:{round(lat, 2)}:{round(lon, 2)}:{days}"
    cached = cache_get(key, 30 * 60)
    if cached:
        return cached

    params = {
        "latitude": lat, "longitude": lon,
        "hourly": ",".join(HOURLY_KEYS),
        "past_days": days, "forecast_days": 1,
        "timezone": "Asia/Kolkata",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(OPEN_METEO_URL, params=params)
            response.raise_for_status()
            hourly = response.json()["hourly"]
    except httpx.TimeoutException:
        return api_error("The air quality service took too long to answer. Please try again.", 504)
    except (httpx.HTTPError, KeyError, ValueError):
        return api_error("Could not get history right now. Please try again later.", 502)

    # Group the hourly numbers by calendar day, then average each pollutant.
    by_day = {}
    for i, stamp in enumerate(hourly["time"]):
        day = stamp[:10]
        bucket = by_day.setdefault(day, {k: [] for k in HOURLY_KEYS})
        for k in HOURLY_KEYS:
            value = hourly[k][i]
            if value is not None:
                bucket[k].append(value)

    def mean(values):
        return sum(values) / len(values) if values else None

    rows = []
    for day in sorted(by_day):
        b = by_day[day]
        if len(b["pm2_5"]) < 6:                         # skip days with too little data
            continue
        pm25, pm10 = mean(b["pm2_5"]), mean(b["pm10"])
        aqi, dominant = aqi_from_values(pm25, pm10, mean(b["nitrogen_dioxide"]),
                                        mean(b["sulphur_dioxide"]), mean(b["ozone"]),
                                        mean(b["carbon_monoxide"]))
        if aqi is None:
            continue
        rows.append({"date": day, "aqi": aqi, "category": category_for(aqi), "dominant": dominant,
                     "pm25": round(pm25, 1), "pm10": round(pm10, 1) if pm10 is not None else None,
                     "hours": len(b["pm2_5"])})

    if not rows:
        return api_error("No history is available for this location.", 502)

    payload = {"days": rows, "note": "Daily averages from a computer model (Open-Meteo)."}
    cache_set(key, payload)
    return payload


# -----------------------------------------------------------------------------
# 6.5  NEW HOME PAGE  (GET /)
# -----------------------------------------------------------------------------
# We reuse the old home page (HOME_BODY) and slot a map and a history section in
# between its "numbers" part and its "recommended actions" part.
MAP_HTML = """
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">

<section class="card">
  <h2>AQI across India</h2>
  <p class="small-note" style="margin-top:0 !important">Zoom in to see more places. Tap any spot on the map to get its AQI. Numbers are the estimated Indian AQI.</p>
  <div id="map" aria-label="Map of India with AQI values"></div>
  <p class="small-note" id="mapStatus">Loading map data...</p>
</section>

<section class="card">
  <h2>Previous days</h2>
  <p class="small-note" id="histPlace" style="margin-top:0 !important">Finding your location...</p>
  <div class="tabs" id="histTabs">
    <button type="button" data-days="7">7 days</button>
    <button type="button" data-days="14">14 days</button>
    <button type="button" data-days="30" class="on">30 days</button>
    <button type="button" data-days="60">60 days</button>
  </div>
  <div class="chart" id="histChart"></div>
  <p class="small-note" id="histMsg"></p>
  <div class="scroll" id="histTableWrap" hidden>
    <table>
      <thead><tr><th>Date</th><th>AQI</th><th>Category</th><th>PM2.5</th><th>PM10</th></tr></thead>
      <tbody id="histRows"></tbody>
    </table>
  </div>
  <p class="small-note">Daily averages for the chosen place, refreshed from Open-Meteo whenever you open the page. PM values are in ug/m3.</p>
</section>
"""

MAP_SCRIPT = r"""
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script>
(function () {
  var COLORS = ["#2e8b57", "#f2c230", "#e8841a", "#d33a2f", "#7b2d8e", "#5c0f1e"];
  var TEXT   = ["#fff",    "#1d1a08", "#231100", "#fff",    "#fff",    "#fff"];
  var NAMES  = ["Good", "Moderate", "Poor", "Very Poor", "Severe", "Very Severe"];
  function lvl(a) { return a <= 50 ? 0 : a <= 100 ? 1 : a <= 200 ? 2 : a <= 300 ? 3 : a <= 400 ? 4 : 5; }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) {
    return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]; }); }
  function num(v) { return (v === null || v === undefined) ? "--" : Number(v).toFixed(1); }

  // ---------------- the map ----------------
  var map = L.map("map", { minZoom: 4, maxBounds: [[4, 64], [39, 100]], maxBoundsViscosity: 0.7 })
             .setView([22.5, 80], 5);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18, attribution: "&copy; OpenStreetMap contributors"
  }).addTo(map);

  var groups = { 1: L.layerGroup(), 2: L.layerGroup(), 3: L.layerGroup() };
  var points = [];

  function pin(p) {
    var l = lvl(p.aqi);
    var icon = L.divIcon({
      className: "aqi-pin", iconSize: [34, 34],
      html: '<span style="background:' + COLORS[l] + ';color:' + TEXT[l] + '">' + p.aqi + "</span>"
    });
    var marker = L.marker([p.lat, p.lon], { icon: icon, title: p.name });
    marker.bindPopup(popupHtml(p.name, p));
    marker.on("popupopen", function () { setHistory(p.lat, p.lon, p.name); });
    return marker;
  }

  function popupHtml(name, d) {
    var l = lvl(d.aqi);
    return "<strong>" + esc(name) + "</strong><br>AQI " + d.aqi + " (" + NAMES[l] + ")" +
           "<br>PM2.5: " + num(d.pm25) + " &middot; PM10: " + num(d.pm10) + " ug/m3";
  }

  // Show tier 1 always, tier 2 from zoom 6, tier 3 from zoom 10.
  function updateVisibility() {
    var z = map.getZoom();
    [[1, 0], [2, 6], [3, 10]].forEach(function (t) {
      var g = groups[t[0]];
      if (z >= t[1]) { if (!map.hasLayer(g)) g.addTo(map); }
      else if (map.hasLayer(g)) { map.removeLayer(g); }
    });
  }
  map.on("zoomend", updateVisibility);

  function nearestName(lat, lon) {
    var best = null, bestD = 1e9;
    points.forEach(function (p) {
      var dLat = p.lat - lat, dLon = (p.lon - lon) * Math.cos(lat * Math.PI / 180);
      var d = dLat * dLat + dLon * dLon;
      if (d < bestD) { bestD = d; best = p; }
    });
    return best ? best.name : null;
  }

  // Tap anywhere: ask the server for that exact spot.
  map.on("click", function (e) {
    var lat = e.latlng.lat, lon = e.latlng.lng;
    var popup = L.popup().setLatLng(e.latlng).setContent("Loading...").openOn(map);
    fetch("/api/aqi?lat=" + lat.toFixed(4) + "&lon=" + lon.toFixed(4))
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.error) { popup.setContent(esc(d.message)); return; }
        var near = nearestName(lat, lon);
        var label = near ? "Near " + near : "Selected spot";
        popup.setContent(popupHtml(label, d));
        setHistory(lat, lon, label);
      })
      .catch(function () { popup.setContent("Could not load this spot."); });
  });

  function loadPoints() {
    return fetch("/api/india-map").then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) { document.getElementById("mapStatus").textContent = d.message; return; }
      points = d.points;
      points.forEach(function (p) { groups[p.tier].addLayer(pin(p)); });
      updateVisibility();
      document.getElementById("mapStatus").textContent =
        points.length + " places loaded. Last updated: " + (d.timestamp || "").replace("T", " ") + " IST.";
    }).catch(function () {
      document.getElementById("mapStatus").textContent = "Could not load map data. Please refresh the page.";
    });
  }

  // ---------------- history chart ----------------
  var hist = { lat: 12.9716, lon: 77.5946, label: "Bengaluru city center", days: 30 };

  function setHistory(lat, lon, label) {
    hist.lat = lat; hist.lon = lon; hist.label = label;
    loadHistory();
  }

  function loadHistory() {
    document.getElementById("histPlace").textContent = "Showing: " + hist.label;
    document.getElementById("histMsg").textContent = "Loading...";
    fetch("/api/history?lat=" + hist.lat.toFixed(4) + "&lon=" + hist.lon.toFixed(4) + "&days=" + hist.days)
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.error) { document.getElementById("histMsg").textContent = d.message; return; }
        document.getElementById("histMsg").textContent = "";
        drawChart(d.days); drawTable(d.days);
      })
      .catch(function () { document.getElementById("histMsg").textContent = "Could not load history."; });
  }

  function drawChart(rows) {
    var W = 640, H = 260, L0 = 38, B = 30, T = 10, R = 6;
    var top = Math.max.apply(null, rows.map(function (r) { return r.aqi; }));
    var max = Math.max(100, Math.ceil(top / 50) * 50);
    var bw = (W - L0 - R) / rows.length;
    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Daily average AQI chart">';
    [0, 0.5, 1].forEach(function (f) {
      var y = T + (H - T - B) * (1 - f);
      svg += '<line x1="' + L0 + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '" stroke="#cfe0f2"/>' +
             '<text x="' + (L0 - 4) + '" y="' + (y + 4) + '" font-size="11" text-anchor="end" fill="#4a6075">' +
             Math.round(max * f) + "</text>";
    });
    var step = Math.ceil(rows.length / 6);
    rows.forEach(function (r, i) {
      var h = (H - T - B) * r.aqi / max, x = L0 + i * bw, y = H - B - h, l = lvl(r.aqi);
      svg += '<rect x="' + (x + bw * 0.1) + '" y="' + y + '" width="' + (bw * 0.8) + '" height="' + h +
             '" fill="' + COLORS[l] + '"><title>' + r.date + ": AQI " + r.aqi + " (" + NAMES[l] + ")</title></rect>";
      if (i % step === 0) {
        svg += '<text x="' + (x + bw / 2) + '" y="' + (H - 10) + '" font-size="11" text-anchor="middle" fill="#4a6075">' +
               r.date.slice(8, 10) + "/" + r.date.slice(5, 7) + "</text>";
      }
    });
    document.getElementById("histChart").innerHTML = svg + "</svg>";
  }

  function drawTable(rows) {
    var body = document.getElementById("histRows");
    body.textContent = "";
    rows.slice().reverse().forEach(function (r) {        // newest first
      var l = lvl(r.aqi), tr = document.createElement("tr");
      tr.innerHTML = "<td>" + r.date + "</td><td><strong>" + r.aqi + "</strong></td>" +
        '<td><span class="pill" style="background:' + COLORS[l] + ";color:" + TEXT[l] + '">' + NAMES[l] + "</span></td>" +
        "<td>" + num(r.pm25) + "</td><td>" + num(r.pm10) + "</td>";
      body.appendChild(tr);
    });
    document.getElementById("histTableWrap").hidden = false;
  }

  document.getElementById("histTabs").addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b) return;
    hist.days = Number(b.dataset.days);
    Array.prototype.forEach.call(this.children, function (c) { c.classList.toggle("on", c === b); });
    loadHistory();
  });

  // ---------------- start: map first, then the user's location ----------------
  function startLocation() {
    if (!navigator.geolocation) { setHistory(hist.lat, hist.lon, hist.label); return; }
    navigator.geolocation.getCurrentPosition(function (pos) {
      var lat = pos.coords.latitude, lon = pos.coords.longitude;
      map.setView([lat, lon], 11);
      L.circleMarker([lat, lon], { radius: 8, color: "#fff", weight: 3, fillColor: "#1b5fae", fillOpacity: 1 })
        .addTo(map).bindTooltip("You are here");
      var near = nearestName(lat, lon);
      setHistory(lat, lon, near ? "Your location (near " + near + ")" : "Your location");
    }, function () {
      setHistory(hist.lat, hist.lon, hist.label);        // location denied: Bengaluru center
    }, { timeout: 10000 });
  }

  loadPoints().then(startLocation, startLocation);
})();
</script>
"""

_split = HOME_BODY.index('<section class="card" id="actionsCard"')
NEW_HOME_BODY = HOME_BODY[:_split] + MAP_HTML + HOME_BODY[_split:] + MAP_SCRIPT


@app.get("/", response_class=HTMLResponse)
def home_v2():
    return HTMLResponse(page("Air Quality - India", "home", NEW_HOME_BODY, HOME_FOOTER))


# -----------------------------------------------------------------------------
# 6.6  PHONE ALERTS: DATABASE
# -----------------------------------------------------------------------------
def db_run(sql: str, params=(), fetch: str = ""):
    """
    Run ONE parameterized SQL statement. (Values always go in `params`, never
    inside the SQL text, so user input can never run as SQL.)
      fetch=""     -> returns the new row id
      fetch="one"  -> returns one row (or None)
      fetch="all"  -> returns a list of rows
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.execute(sql, params)
        conn.commit()
        if fetch == "one":
            return cursor.fetchone()
        if fetch == "all":
            return cursor.fetchall()
        return cursor.lastrowid
    finally:
        conn.close()


@app.on_event("startup")
def init_subscriptions_table() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db_run(
        """
        CREATE TABLE IF NOT EXISTS subscriptions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            channel           TEXT NOT NULL CHECK (channel IN ('sms', 'telegram')),
            contact           TEXT,                 -- phone number, or Telegram chat id once linked
            place_name        TEXT NOT NULL,
            latitude          REAL NOT NULL,
            longitude         REAL NOT NULL,
            threshold         INTEGER NOT NULL,     -- alert when AQI >= this
            verified          INTEGER NOT NULL DEFAULT 0,
            active            INTEGER NOT NULL DEFAULT 1,
            link_code         TEXT,                 -- Telegram linking code
            verify_code       TEXT,                 -- SMS one-time code
            verify_attempts   INTEGER NOT NULL DEFAULT 0,
            unsubscribe_token TEXT NOT NULL,
            last_state        TEXT NOT NULL DEFAULT 'below',
            last_alert_at     TEXT,
            created_at        TEXT NOT NULL
        )
        """
    )


# -----------------------------------------------------------------------------
# 6.7  PHONE ALERTS: MESSAGE TEXT AND SENDING
# -----------------------------------------------------------------------------
WHO_PM25_24H = 15   # ug/m3, WHO 2021 guideline (24-hour)
WHO_PM10_24H = 45


def build_alert_message(place: str, aqi: int, pm25, pm10, unsubscribe_url: str = "") -> str:
    """
    Plain-text message (no emoji or special symbols, so it fits SMS).
    The advice changes with the AQI level, and the last part compares PM2.5 and
    PM10 with the WHO 24-hour guideline values.
    """
    if aqi <= 50:
        label, advice = "Good", "Air is good. A walk or outdoor exercise is fine."
    elif aqi <= 100:
        label, advice = "Moderate", "Fine for most people. Very sensitive people should go easy on long outdoor exertion."
    elif aqi <= 200:
        label, advice = "Poor", ("Children, elderly and people with heart/lung conditions should limit time outdoors. "
                                 "Wear a well-fitted N95 mask for long outdoor stays. Keep windows closed.")
    elif aqi <= 300:
        label, advice = "Very Poor", ("Avoid long outdoor activity. Wear an N95 mask outside. "
                                      "Use an air purifier indoors if you have one. Keep windows closed.")
    elif aqi <= 400:
        label, advice = "Severe", ("Stay indoors and skip outdoor exercise. Wear an N95 mask if you must go out. "
                                   "Run an air purifier.")
    elif aqi < 500:
        label, advice = "Very Severe", ("Do not go out unless essential. Wear an N95 mask. "
                                        "An air purifier is strongly advised.")
    else:
        label, advice = "Beyond the AQI scale", ("An air purifier is a must. Stay indoors, keep windows closed "
                                                 "and follow local authority guidance.")

    particles = []
    if pm25 is not None:
        extra = f", {pm25 / WHO_PM25_24H:.1f}x the WHO 24h guideline" if pm25 > WHO_PM25_24H else ""
        particles.append(f"PM2.5 {pm25:.0f} ug/m3{extra}")
    if pm10 is not None:
        extra = f", {pm10 / WHO_PM10_24H:.1f}x the WHO guideline" if pm10 > WHO_PM10_24H else ""
        particles.append(f"PM10 {pm10:.0f} ug/m3{extra}")

    text = f"AQI alert for {place}: AQI {aqi} ({label}). {advice}"
    if particles:
        text += " " + "; ".join(particles) + "."
    text += " General guidance, not medical advice."
    if unsubscribe_url:
        text += f" Stop alerts: {unsubscribe_url}"
    return text


async def send_sms(to: str, text: str) -> bool:
    """Send an SMS with Twilio's web API. Returns True if it was accepted."""
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM):
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, data={"From": TWILIO_FROM, "To": to, "Body": text},
                                         auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN))
        if response.status_code >= 300:
            print("Twilio error:", response.status_code, response.text[:200])
        return response.status_code < 300
    except Exception as error:
        print("SMS failed:", error)
        return False


async def send_telegram(chat_id: str, text: str) -> bool:
    if not TELEGRAM_BOT_TOKEN:
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json={"chat_id": chat_id, "text": text,
                                                    "disable_web_page_preview": True})
        if response.status_code >= 300:
            print("Telegram error:", response.status_code, response.text[:200])
        return response.status_code < 300
    except Exception as error:
        print("Telegram failed:", error)
        return False


async def send_message(channel: str, contact: str, text: str) -> bool:
    if channel == "sms":
        return await send_sms(contact, text)
    return await send_telegram(contact, text)


def normalize_indian_phone(raw: str):
    """Accepts 9876543210, +919876543210, 91 98765 43210 ... Returns '+91XXXXXXXXXX' or None."""
    digits = re.sub(r"[\s\-()]", "", raw)
    if re.fullmatch(r"[6-9]\d{9}", digits):
        return "+91" + digits
    if re.fullmatch(r"\+?91[6-9]\d{9}", digits):
        return "+" + digits.lstrip("+")
    return None


# -----------------------------------------------------------------------------
# 6.8  PHONE ALERTS: PAGES
# -----------------------------------------------------------------------------
def alerts_form_body() -> str:
    options = "".join(f'<option value="{html.escape(p[0])}">{html.escape(p[0])}</option>' for p in PLACES)
    thresholds = "".join(f'<option value="{t}"{" selected" if t == 150 else ""}>{t}</option>'
                         for t in range(10, 501, 10))
    sms_on = bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM)
    tg_on = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_BOT_USERNAME)
    sms_note = "" if sms_on else " (not set up on this server yet)"
    tg_note = "" if tg_on else " (not set up on this server yet)"

    return (
        """
<h1>Phone alerts</h1>
<div class="note">Get a message on your phone when the air quality in your area reaches the AQI level you choose.
We check about every 15-30 minutes. Alerts are general guidance, not medical advice.</div>

<form class="card" method="post" action="/alerts/subscribe">
  <label>How should we message you?</label>
  <div class="field-row">
    <label class="inline"><input type="radio" name="channel" value="telegram" checked> Telegram (free)"""
        + html.escape(tg_note)
        + """</label>
    <label class="inline"><input type="radio" name="channel" value="sms"> SMS"""
        + html.escape(sms_note)
        + """</label>
  </div>

  <div id="phoneBox" hidden>
    <label for="phone">Mobile number <span class="hint">(India, 10 digits)</span></label>
    <input type="tel" id="phone" name="phone" inputmode="numeric" maxlength="16" placeholder="98765 43210" autocomplete="tel">
  </div>

  <label for="place">Place</label>
  <select id="place" name="place">
    <option value="Bengaluru">Choose a place...</option>
    """
        + options
        + """
  </select>
  <input type="hidden" id="latitude" name="latitude">
  <input type="hidden" id="longitude" name="longitude">
  <button type="button" class="secondary" id="gpsBtn">Use my current location instead</button>
  <div class="hint" id="gpsStatus"></div>

  <label for="threshold">Alert me when AQI reaches <span class="hint">(10 to 500, in steps of 10)</span></label>
  <select id="threshold" name="threshold">"""
        + thresholds
        + """</select>
  <div class="hint">The AQI scale ends at 500, so higher values could never trigger.</div>

  <label class="inline" style="margin-top:16px"><input type="checkbox" name="consent" value="yes" required>
    I agree to receive air quality messages on this number/account. I can stop them any time.</label>

  <button type="submit">Start alerts</button>
</form>

<section class="card">
  <h2>What the messages look like</h2>
  <div class="msg-example">AQI alert for Majestic: AQI 62 (Moderate). Fine for most people. Very sensitive people should go easy on long outdoor exertion. PM2.5 24 ug/m3, 1.6x the WHO 24h guideline; PM10 51 ug/m3, 1.1x the WHO guideline.</div>
  <div class="msg-example">AQI alert for Delhi: AQI 312 (Severe). Stay indoors and skip outdoor exercise. Wear an N95 mask if you must go out. Run an air purifier. PM2.5 190 ug/m3, 12.7x the WHO 24h guideline.</div>
  <p class="small-note">At AQI 500 or above the message says an air purifier is a must. Messages also compare PM2.5 and PM10 with the WHO 24-hour guideline values.</p>
</section>

<script>
  function syncChannel() {
    var sms = document.querySelector('input[name="channel"]:checked').value === "sms";
    document.getElementById("phoneBox").hidden = !sms;
    document.getElementById("phone").required = sms;
  }
  document.querySelectorAll('input[name="channel"]').forEach(function (r) { r.addEventListener("change", syncChannel); });
  syncChannel();

  document.getElementById("gpsBtn").addEventListener("click", function () {
    var s = document.getElementById("gpsStatus");
    if (!navigator.geolocation) { s.textContent = "Your browser cannot share location."; return; }
    s.textContent = "Getting location...";
    navigator.geolocation.getCurrentPosition(function (pos) {
      document.getElementById("latitude").value = pos.coords.latitude.toFixed(5);
      document.getElementById("longitude").value = pos.coords.longitude.toFixed(5);
      s.textContent = "Using your current location (the place list is ignored).";
    }, function () { s.textContent = "Could not get location. Please choose a place from the list."; });
  });
</script>
"""
    )


def alerts_message_page(title: str, inner_html: str, status: int = 200) -> HTMLResponse:
    body = f"<h1>{html.escape(title)}</h1><div class='card'>{inner_html}</div><p><a href='/alerts'>Back to alerts</a></p>"
    return HTMLResponse(page(title, "alerts", body), status_code=status)


@app.get("/alerts", response_class=HTMLResponse)
def alerts_page():
    return HTMLResponse(page("Phone Alerts", "alerts", alerts_form_body()))


@app.post("/alerts/subscribe", response_class=HTMLResponse)
async def alerts_subscribe(
    channel: str = Form(...),
    phone: str = Form(""),
    place: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    threshold: int = Form(...),
    consent: str = Form(""),
):
    # ---- validate ----
    if consent != "yes":
        return alerts_message_page("Please tick the consent box", "<p>We need your OK before sending messages.</p>", 400)
    if channel not in ("sms", "telegram"):
        return alerts_message_page("Invalid choice", "<p>Please choose SMS or Telegram.</p>", 400)
    if not (10 <= threshold <= 500 and threshold % 10 == 0):
        return alerts_message_page("Invalid level", "<p>Choose an AQI level from 10 to 500 in steps of 10.</p>", 400)

    lat = parse_coordinate(latitude, -90, 90)
    lon = parse_coordinate(longitude, -180, 180)
    if lat is not None and lon is not None:
        if not (6 <= lat <= 38 and 67 <= lon <= 98):              # rough box around India
            return alerts_message_page("Outside India", "<p>Alerts currently work for places in India only.</p>", 400)
        place_name = "your location"
    else:
        match = next((p for p in PLACES if p[0] == place), None)
        if not match:
            return alerts_message_page("Choose a place", "<p>Please choose a place from the list.</p>", 400)
        place_name, lat, lon = match[0], match[1], match[2]

    token = secrets.token_urlsafe(16)
    created = datetime.now(IST).isoformat(timespec="seconds")

    # ---- Telegram: link by opening the bot ----
    if channel == "telegram":
        if not (TELEGRAM_BOT_TOKEN and TELEGRAM_BOT_USERNAME):
            return alerts_message_page("Telegram is not set up", "<p>The site owner has not set up Telegram alerts yet.</p>", 503)
        code = secrets.token_hex(4)
        db_run("""INSERT INTO subscriptions
                  (channel, contact, place_name, latitude, longitude, threshold, link_code, unsubscribe_token, created_at)
                  VALUES ('telegram', NULL, ?, ?, ?, ?, ?, ?, ?)""",
               (place_name, lat, lon, threshold, code, token, created))
        link = f"https://t.me/{TELEGRAM_BOT_USERNAME}?start={code}"
        return alerts_message_page(
            "One more step",
            "<p>Open Telegram and press <strong>Start</strong> to turn on your alerts for "
            f"<strong>{html.escape(place_name)}</strong> (AQI {threshold} and above).</p>"
            f"<p><a href='{html.escape(link)}' target='_blank' rel='noopener'>Open Telegram bot</a></p>"
            "<p class='small-note'>This link expires if unused for a day. Send /stop to the bot any time to stop alerts.</p>",
        )

    # ---- SMS: confirm the number with a one-time code ----
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM):
        return alerts_message_page("SMS is not set up", "<p>The site owner has not set up SMS alerts yet. Telegram works without it.</p>", 503)
    number = normalize_indian_phone(phone)
    if not number:
        return alerts_message_page("Check the number", "<p>Please enter a valid 10-digit Indian mobile number.</p>", 400)
    existing = db_run("SELECT COUNT(*) AS n FROM subscriptions WHERE contact = ? AND active = 1", (number,), "one")
    if existing["n"] >= 3:
        return alerts_message_page("Too many alerts", "<p>This number already has 3 active alerts.</p>", 400)

    otp = f"{secrets.randbelow(1000000):06d}"
    sub_id = db_run("""INSERT INTO subscriptions
                       (channel, contact, place_name, latitude, longitude, threshold, verify_code, unsubscribe_token, created_at)
                       VALUES ('sms', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (number, place_name, lat, lon, threshold, otp, token, created))
    if not await send_sms(number, f"Your air quality alert code is {otp}. It expires soon."):
        db_run("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
        return alerts_message_page("Could not send the code", "<p>We could not send an SMS to that number right now.</p>", 502)

    return alerts_message_page(
        "Enter your code",
        "<p>We sent a 6-digit code to your phone.</p>"
        "<form method='post' action='/alerts/verify'>"
        f"<input type='hidden' name='sub_id' value='{sub_id}'>"
        "<label for='code'>Code</label>"
        "<input type='text' class='code' id='code' name='code' inputmode='numeric' maxlength='6' required>"
        "<button type='submit'>Confirm</button></form>",
    )


@app.post("/alerts/verify", response_class=HTMLResponse)
async def alerts_verify(sub_id: int = Form(...), code: str = Form(...)):
    row = db_run("SELECT * FROM subscriptions WHERE id = ? AND channel = 'sms'", (sub_id,), "one")
    if not row or row["verified"]:
        return alerts_message_page("Not found", "<p>This code is no longer valid.</p>", 400)
    if row["verify_attempts"] >= 5:
        return alerts_message_page("Too many tries", "<p>Please start again from the alerts page.</p>", 400)

    db_run("UPDATE subscriptions SET verify_attempts = verify_attempts + 1 WHERE id = ?", (sub_id,))
    if not hmac.compare_digest(code.strip().encode(), (row["verify_code"] or "").encode()):
        return alerts_message_page("Wrong code", "<p>That code did not match. Go back and try again.</p>", 400)

    db_run("UPDATE subscriptions SET verified = 1, verify_code = NULL WHERE id = ?", (sub_id,))
    await send_sms(row["contact"],
                   f"Alerts are on for {row['place_name']}: we will message you when AQI reaches {row['threshold']}. "
                   f"Stop: {BASE_URL}/alerts/unsubscribe?token={row['unsubscribe_token']}")
    return alerts_message_page("Alerts are on",
                               f"<p>You will get a message when the AQI in <strong>{html.escape(row['place_name'])}</strong> "
                               f"reaches <strong>{row['threshold']}</strong>.</p>")


@app.get("/alerts/unsubscribe", response_class=HTMLResponse)
def alerts_unsubscribe(token: str = ""):
    row = db_run("SELECT id FROM subscriptions WHERE unsubscribe_token = ?", (token,), "one") if token else None
    if not row:
        return alerts_message_page("Link not valid", "<p>This stop link is not valid or was already used.</p>", 404)
    db_run("UPDATE subscriptions SET active = 0 WHERE id = ?", (row["id"],))
    return alerts_message_page("Alerts stopped", "<p>You will not get any more messages for this alert.</p>")


# -----------------------------------------------------------------------------
# 6.9  TELEGRAM WEBHOOK + ONE-TIME SETUP
# -----------------------------------------------------------------------------
@app.post("/telegram/webhook/{secret}")
async def telegram_webhook(secret: str, update: dict):
    """Telegram calls this address whenever someone messages the bot."""
    if not TELEGRAM_WEBHOOK_SECRET or not hmac.compare_digest(secret.encode(), TELEGRAM_WEBHOOK_SECRET.encode()):
        return JSONResponse({"ok": False}, status_code=403)

    message = update.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))
    text = (message.get("text") or "").strip()
    if not chat_id:
        return {"ok": True}

    if text.startswith("/start"):
        parts = text.split()
        code = parts[1] if len(parts) > 1 else ""
        row = db_run("SELECT * FROM subscriptions WHERE channel = 'telegram' AND link_code = ? AND verified = 0",
                     (code,), "one") if code else None
        if row:
            db_run("UPDATE subscriptions SET contact = ?, verified = 1, link_code = NULL WHERE id = ?",
                   (chat_id, row["id"]))
            await send_telegram(chat_id, f"Alerts are on for {row['place_name']}. I will message you when AQI "
                                         f"reaches {row['threshold']}. Send /stop to stop all alerts.")
        else:
            await send_telegram(chat_id, "Hi! To set up alerts, use the Phone Alerts page on the website.")
    elif text.startswith("/stop"):
        db_run("UPDATE subscriptions SET active = 0 WHERE channel = 'telegram' AND contact = ?", (chat_id,))
        await send_telegram(chat_id, "Alerts stopped. You can set up new ones on the website any time.")
    return {"ok": True}


def cron_allowed(key: str) -> bool:
    return bool(CRON_KEY) and hmac.compare_digest(key.encode(), CRON_KEY.encode())


@app.get("/admin/telegram-set-webhook")
async def telegram_set_webhook(key: str = ""):
    """Open this once after deploying so Telegram knows where to send messages."""
    if not cron_allowed(key):
        return JSONResponse({"error": True, "message": "Not allowed."}, status_code=403)
    if not (TELEGRAM_BOT_TOKEN and BASE_URL and TELEGRAM_WEBHOOK_SECRET):
        return api_error("Set TELEGRAM_BOT_TOKEN, BASE_URL and TELEGRAM_WEBHOOK_SECRET first.", 400)
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook"
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(url, params={"url": f"{BASE_URL}/telegram/webhook/{TELEGRAM_WEBHOOK_SECRET}"})
    return response.json()


# -----------------------------------------------------------------------------
# 6.10  THE SCHEDULED CHECK  (GET /cron/check-alerts?key=...)
# -----------------------------------------------------------------------------
@app.get("/cron/check-alerts")
async def cron_check_alerts(key: str = ""):
    """
    Called every 15-30 minutes by a scheduler (for example cron-job.org).
    For every active subscription it looks up the current AQI and sends a
    message when the AQI is at or above the chosen level. After a message, it
    stays quiet until the AQI has dropped below the level and risen again, or
    24 hours have passed.
    """
    if not cron_allowed(key):
        return JSONResponse({"error": True, "message": "Not allowed."}, status_code=403)

    now = datetime.now(IST)

    # Tidy up: forget sign-ups that were never confirmed within a day.
    cutoff = (now - timedelta(days=1)).isoformat(timespec="seconds")
    db_run("DELETE FROM subscriptions WHERE verified = 0 AND created_at < ?", (cutoff,))

    subs = db_run("SELECT * FROM subscriptions WHERE active = 1 AND verified = 1 AND contact IS NOT NULL",
                  (), "all")
    if not subs:
        return {"checked": 0, "sent": 0}

    # One download per distinct place (rounded), not per person.
    keys = sorted({(round(s["latitude"], 2), round(s["longitude"], 2)) for s in subs})
    currents = await fetch_current_many(keys)
    summaries = {k: current_to_summary(c) for k, c in zip(keys, currents)}

    sent = 0
    for sub in subs:
        data = summaries.get((round(sub["latitude"], 2), round(sub["longitude"], 2)))
        if not data:
            continue                                    # download failed: try again next run
        above = data["aqi"] >= sub["threshold"]

        should_send = False
        if above:
            if sub["last_state"] != "above":
                should_send = True
            elif sub["last_alert_at"]:
                last = datetime.fromisoformat(sub["last_alert_at"])
                should_send = (now - last) >= timedelta(hours=24)

        if should_send:
            link = f"{BASE_URL}/alerts/unsubscribe?token={sub['unsubscribe_token']}" if (BASE_URL and sub["channel"] == "sms") else ""
            text = build_alert_message(sub["place_name"], data["aqi"], data["pm25"], data["pm10"], link)
            if await send_message(sub["channel"], sub["contact"], text):
                sent += 1
                db_run("UPDATE subscriptions SET last_state = 'above', last_alert_at = ? WHERE id = ?",
                       (now.isoformat(timespec="seconds"), sub["id"]))
            # if sending failed we change nothing, so the next run tries again
        else:
            new_state = "above" if above else "below"
            if new_state != sub["last_state"]:
                db_run("UPDATE subscriptions SET last_state = ? WHERE id = ?", (new_state, sub["id"]))

    return {"checked": len(subs), "sent": sent}


# -----------------------------------------------------------------------------
# 6.11  NEW "LEARN ABOUT AQI" PAGE  (GET /learn)
# -----------------------------------------------------------------------------
LEARN_V2_BODY = """
<h1>Learn about air quality</h1>

<section class="card">
  <h2>What is AQI?</h2>
  <p>AQI stands for Air Quality Index. It turns several pollution measurements into one number from 0 to 500. A higher number means more polluted air.</p>
  <p>The number is set by the pollutant that is worst at that moment. Each country picks its own bands and cut-off values, so the same air can get a different label in different countries.</p>
</section>

<section class="card">
  <h2>The main pollutants</h2>
  <dl>
    <dt>PM2.5</dt>
    <dd>Particles smaller than 2.5 micrometres, about 30 times thinner than a human hair. They can go deep into the lungs and, according to health agencies, pass into the bloodstream. Smoke, vehicle exhaust and industry are major sources. Most health studies focus on PM2.5 because its effects are best documented.</dd>
    <dt>PM10</dt>
    <dd>Particles smaller than 10 micrometres, such as road and construction dust, and smoke. They mostly affect the nose, throat and airways.</dd>
    <dt>NO2 (nitrogen dioxide)</dt>
    <dd>A gas from vehicle engines and power plants. It can irritate the airways.</dd>
    <dt>SO2 (sulphur dioxide)</dt>
    <dd>A gas from burning coal and oil. It can irritate the airways.</dd>
    <dt>O3 (ozone)</dt>
    <dd>A gas that forms near the ground when sunlight reacts with vehicle and industrial fumes. It is usually higher on sunny afternoons.</dd>
    <dt>CO (carbon monoxide)</dt>
    <dd>A colourless, odourless gas from incomplete burning of fuel.</dd>
  </dl>
</section>

<section class="card">
  <h2>India's AQI categories</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Category</th><th>AQI</th><th>What it means</th></tr></thead>
    <tbody>
      <tr class="c0"><td>Good</td><td>0-50</td><td>Little or no risk.</td></tr>
      <tr class="c1"><td>Moderate</td><td>51-100</td><td>Very sensitive people may notice effects.</td></tr>
      <tr class="c2"><td>Poor</td><td>101-200</td><td>Sensitive groups should limit time outdoors.</td></tr>
      <tr class="c3"><td>Very Poor</td><td>201-300</td><td>Everyone should reduce time outdoors.</td></tr>
      <tr class="c4"><td>Severe</td><td>301-400</td><td>Stay indoors as much as possible.</td></tr>
      <tr class="c5"><td>Very Severe</td><td>401-500</td><td>Emergency level. Avoid going outdoors.</td></tr>
    </tbody>
  </table></div>
</section>

<section class="card">
  <h2>How harmful is polluted air? What the reports say</h2>
  <ul>
    <li>The World Health Organization (WHO) says air pollution is linked to heart disease, stroke, lung disease, lung cancer and breathing infections. Its fact sheet estimates millions of early deaths each year worldwide from outdoor air pollution.</li>
    <li>A study in The Lancet Planetary Health, based on the Global Burden of Disease data, estimated that air pollution contributed to about 1.7 million deaths in India in 2019.</li>
    <li>The State of Global Air reports, from the Health Effects Institute, track country-by-country exposure and health impact each year.</li>
  </ul>
  <p class="small-note">Figures are from the linked reports and change with each update. Please read the sources for the latest numbers. This page is not medical advice.</p>
</section>

<section class="card">
  <h2>Do countries judge air quality differently?</h2>
  <p>Yes. Governments and the WHO set different limits for particles. Here are the main PM2.5 and PM10 values (micrograms per cubic metre, ug/m3):</p>
  <div class="table-wrap"><table>
    <thead><tr><th>Standard</th><th>PM2.5 (24-hour)</th><th>PM2.5 (yearly)</th><th>PM10 (24-hour)</th><th>PM10 (yearly)</th></tr></thead>
    <tbody>
      <tr><td>WHO guideline (2021)</td><td>15</td><td>5</td><td>45</td><td>15</td></tr>
      <tr><td>India (NAAQS, 2009)</td><td>60</td><td>40</td><td>100</td><td>60</td></tr>
      <tr><td>European Union (limits from 2030)</td><td>25</td><td>10</td><td>45</td><td>20</td></tr>
      <tr><td>United States (EPA)</td><td>35</td><td>9</td><td>150</td><td>-</td></tr>
    </tbody>
  </table></div>
  <p class="small-note">Values as published in the sources below at the time of writing. Standards are updated from time to time, so check the sources for the latest.</p>
  <p style="margin-top:12px">What this means in practice:</p>
  <ul>
    <li>India's legal 24-hour limit for PM2.5 (60) is four times the WHO guideline (15). Air that is "Moderate" on India's scale can already be above the WHO guideline.</li>
    <li>India's AQI also reaches its top bands at higher pollution levels than some other scales, so the same air can be labelled more mildly here than abroad.</li>
    <li>These are differences in standards and policy choices, set for different reasons (health science, cost, and how fast a country can reduce pollution). Researchers and campaign groups argue about where the line should be. The reports below let you compare for yourself.</li>
  </ul>
</section>

<section class="card">
  <h2>Reports and sources</h2>
  <ul>
    <li><a href="https://www.who.int/publications/i/item/9789240034228" target="_blank" rel="noopener">WHO Global Air Quality Guidelines (2021)</a></li>
    <li><a href="https://www.who.int/news-room/fact-sheets/detail/ambient-(outdoor)-air-quality-and-health" target="_blank" rel="noopener">WHO fact sheet: Ambient (outdoor) air quality and health</a></li>
    <li><a href="https://doi.org/10.1016/S2542-5196(20)30298-9" target="_blank" rel="noopener">The Lancet Planetary Health: Health and economic impact of air pollution in the states of India (GBD 2019)</a></li>
    <li><a href="https://www.stateofglobalair.org" target="_blank" rel="noopener">State of Global Air (Health Effects Institute)</a></li>
    <li><a href="https://www.iqair.com/world-air-quality-report" target="_blank" rel="noopener">IQAir World Air Quality Report</a></li>
    <li><a href="https://eur-lex.europa.eu/eli/dir/2024/2881/oj" target="_blank" rel="noopener">EU Ambient Air Quality Directive 2024/2881</a></li>
    <li><a href="https://airindex.eea.europa.eu" target="_blank" rel="noopener">European Air Quality Index (EEA)</a></li>
    <li><a href="https://www.airnow.gov/aqi/aqi-basics/" target="_blank" rel="noopener">US EPA: AQI basics</a></li>
    <li><a href="https://airquality.cpcb.gov.in" target="_blank" rel="noopener">CPCB official air quality portal (India)</a></li>
    <li><a href="https://kspcb.karnataka.gov.in" target="_blank" rel="noopener">KSPCB (Karnataka)</a></li>
  </ul>
</section>

<section class="card">
  <h2>How can I protect myself?</h2>
  <ul>
    <li><strong>Mask:</strong> A well-fitted N95 or KN95 mask filters fine particles better than cloth or surgical masks.</li>
    <li><strong>Air purifier:</strong> A HEPA air purifier can help clean the air in a room. Keep windows closed while it runs.</li>
    <li><strong>Stay indoors:</strong> When AQI is high, spend less time outside and skip hard exercise outdoors.</li>
    <li><strong>Get alerts:</strong> Set up <a href="/alerts">phone alerts</a> for your area.</li>
  </ul>
</section>

<section class="card">
  <h2>How can I report air pollution?</h2>
  <ul>
    <li><strong>CPCB SAMEER App:</strong> Download it from the Play Store or App Store. Upload photos; GPS is captured automatically.</li>
    <li><strong>Karnataka Janaspandana portal:</strong> For state government grievances: <a href="https://ipgrs.karnataka.gov.in/" target="_blank" rel="noopener">ipgrs.karnataka.gov.in</a>.</li>
    <li><strong>KSPCB email:</strong> <a href="mailto:ho@kspcb.gov.in">ho@kspcb.gov.in</a>, or use our <a href="/complaint">complaint form</a>.</li>
  </ul>
</section>
"""


@app.get("/learn", response_class=HTMLResponse)
def learn_v2():
    return HTMLResponse(page("Learn About AQI", "learn", LEARN_V2_BODY, LEARN_FOOTER))


# =============================================================================
# NOTE: REAL MONITORING STATIONS
# =============================================================================
# The map above uses Open-Meteo's model, which works for any point in India
# without a key. If you later want readings from physical monitoring stations,
# the options are OpenAQ (free API key, aggregates CPCB and other stations) or
# the CPCB/data.gov.in feeds (free key, more setup). Station data would replace
# fetch_current_many() for the map points; the rest of the code stays the same.
# ==================== 新增功能：主题切换 + 7天历史图表 + Web Push ====================
import os, json, sqlite3
from pathlib import Path
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from datetime import datetime

# ---------- 1. Chart.js 本地缓存 ----------
CHART_JS_PATH = Path(_file_).parent.parent / "chart.umd.min.js"

@app.get("/chart.umd.min.js")
async def serve_chart_js():
    # 如果本地没有，就从 CDN 下载并保存，然后返回
    if not CHART_JS_PATH.exists():
        import httpx
        url = "https://cdn.jsdelivr.net/npm/chart.js@4.5.0/dist/chart.umd.min.js"
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                CHART_JS_PATH.write_bytes(resp.content)
        except Exception as e:
            return HTMLResponse(f"// Failed to download Chart.js: {e}", status_code=500)
    return FileResponse(CHART_JS_PATH, media_type="application/javascript")


# ---------- 2. 7天历史数据接口（真实数据）----------
@app.get("/api/history")
async def api_history(lat: float = 12.8957, lon: float = 77.4365):
    import httpx
    url = "https://air-quality-api.open-meteo.com/v1/air-quality"
    params = {
        "latitude": lat, "longitude": lon,
        "hourly": "european_aqi,pm2_5,pm10",
        "past_days": 7, "timezone": "Asia/Kolkata",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            data = r.json()
        h = data.get("hourly", {})
        return {"error": False,
                "time": h.get("time", []),
                "aqi": h.get("european_aqi", []),
                "pm25": h.get("pm2_5", []),
                "pm10": h.get("pm10", [])}
    except Exception as e:
        return {"error": True, "message": str(e), "time": [], "aqi": [], "pm25": [], "pm10": []}


# ---------- 3. Web Push（真实消息推送）----------
# 注意：需要先 pip install pywebpush
# 并把 VAPID_PRIVATE_KEY / VAPID_PUBLIC_KEY 加到 .env
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_CLAIMS = {"sub": "mailto:your@email.com"}  # 改成你的邮箱

# 如果 .env 里没有 VAPID 密钥，生成一次并打印到终端
if not VAPID_PRIVATE_KEY or not VAPID_PUBLIC_KEY:
    try:
        from py_vapid import Vapid
        v = Vapid(); v.generate_keys()
        VAPID_PRIVATE_KEY = v.private_key_pem.decode()
        VAPID_PUBLIC_KEY = v.public_key_pem.decode()
        print("\n" + "=" * 70)
        print("把你的 VAPID 密钥复制到 .env 文件中：")
        print(f"VAPID_PRIVATE_KEY={VAPID_PRIVATE_KEY}")
        print(f"VAPID_PUBLIC_KEY={VAPID_PUBLIC_KEY}")
        print("=" * 70 + "\n")
    except ImportError:
        print("请先运行: pip install pywebpush")

PUSH_DB = Path(_file_).parent.parent / "database" / "push_subs.db"
PUSH_DB.parent.mkdir(exist_ok=True)

def init_push_db():
    conn = sqlite3.connect(PUSH_DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS subs (
        endpoint TEXT PRIMARY KEY, keys_json TEXT, created_at TEXT)""")
    conn.commit(); conn.close()
init_push_db()

class PushSub(BaseModel):
    endpoint: str
    keys: dict

@app.get("/api/vapid-public-key")
def get_vapid_key():
    return {"publicKey": VAPID_PUBLIC_KEY}

@app.post("/api/subscribe")
def subscribe(sub: PushSub):
    conn = sqlite3.connect(PUSH_DB)
    conn.execute("INSERT OR REPLACE INTO subs VALUES (?,?,?)",
                 (sub.endpoint, json.dumps(sub.keys), datetime.now().isoformat()))
    conn.commit(); conn.close()
    return {"ok": True}

def send_push_to_all(title, body):
    conn = sqlite3.connect(PUSH_DB)
    rows = conn.execute("SELECT endpoint, keys_json FROM subs").fetchall()
    conn.close()
    if not rows:
        return {"sent": 0, "failed": 0}
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        return {"error": "pip install pywebpush"}
    sent = failed = 0
    for ep, kj in rows:
        try:
            webpush(
                subscription_info={"endpoint": ep, "keys": json.loads(kj)},
                data=json.dumps({"title": title, "body": body}),
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims=VAPID_CLAIMS
            )
            sent += 1
        except Exception:
            failed += 1
    return {"sent": sent, "failed": failed}

@app.get("/api/test-push")
def test_push():
    return send_push_to_all("AQI Alert Test", "If you see this, push is working.")

# ---------- 4. 根据 AQI 生成分级消息（10~1000）----------
def aqi_message(aqi):
    if aqi <= 20:
        return ("Air quality good", f"AQI is {aqi}. Normal outdoor activities are fine.")
    elif aqi <= 40:
        return ("Air quality fair", f"AQI is {aqi}. Sensitive groups should reduce long outdoor exertion.")
    elif aqi <= 60:
        return ("Air quality moderate", f"AQI is {aqi}. Consider wearing a mask outdoors; sensitive groups limit activity.")
    elif aqi <= 80:
        return ("Air quality poor", f"AQI is {aqi}. Wear N95 mask, reduce outdoor time, keep windows closed.")
    elif aqi <= 100:
        return ("Air quality very poor", f"AQI is {aqi}. Avoid outdoor activity, wear N95 if going out, use air purifier.")
    else:
        return ("Air quality hazardous", f"AQI is {aqi}. Stay indoors, close doors/windows, wear N95 if going out.")

# ---------- 5. Service Worker 动态生成（不占地方）----------
@app.get("/sw.js")
def serve_sw():
    sw_code = """
self.addEventListener('push', function(e) {
    const data = e.data ? e.data.json() : {};
    e.waitUntil(self.registration.showNotification(
        data.title || 'AQI Alert',
        { body: data.body || 'Check your dashboard.' }
    ));
});
"""
    return HTMLResponse(sw_code, media_type="application/javascript")


# ---------- 6. 暗色主题 CSS 注入（仅当你的 HTML 里还没有）----------
THEME_CSS = """
:root {
    --bg-body: #eef2f7; --bg-card: #ffffff;
    --text-main: #1f2d3d; --text-muted: #667; --border: #d0d8e3;
}
[data-theme="dark"] {
    --bg-body: #0f172a; --bg-card: #1e293b;
    --text-main: #f1f5f9; --text-muted: #94a3b8; --border: #334155;
}
body { background: var(--bg-body) !important; color: var(--text-main) !important; transition: 0.3s; }
.card, .metric, .suggestion { background: var(--bg-card) !important; color: var(--text-main) !important; }
"""
