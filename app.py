import io
import json
import math
import os
import hashlib
import hmac
import sqlite3
import requests
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
import streamlit as st
from rasterio.enums import Resampling
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from pystac_client import Client
import planetary_computer as pc
from streamlit_geolocation import streamlit_geolocation
import folium
from streamlit_folium import st_folium

APP_DIR = Path(__file__).parent
DB_PATH = APP_DIR / "users.db"

# Local account store: passwords are salted and hashed, never saved as plain text.
def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, salt BLOB NOT NULL, password_hash BLOB NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return conn

def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 240000)

def create_account(username, password):
    username = username.strip().lower()
    if len(username) < 3 or len(username) > 40:
        return False, "Username must contain 3–40 characters."
    if len(password) < 8:
        return False, "Use a password with at least 8 characters."
    salt = os.urandom(16)
    try:
        with db_connect() as conn:
            conn.execute("INSERT INTO users(username, salt, password_hash) VALUES (?, ?, ?)", (username, salt, password_digest(password, salt)))
        return True, "Account created. You can now log in."
    except sqlite3.IntegrityError:
        return False, "That username already exists. Please log in or choose another."

def authenticate(username, password):
    with db_connect() as conn:
        row = conn.execute("SELECT salt, password_hash FROM users WHERE username = ?", (username.strip().lower(),)).fetchone()
    return bool(row and hmac.compare_digest(password_digest(password, row[0]), row[1]))

def login_screen():
    st.set_page_config(page_title="Cool Spot Finder | India", page_icon="🌿", layout="wide")
    st.markdown("<style>.stApp{background:linear-gradient(135deg,#071b22 0%,#102d32 55%,#183e3a 100%)} .auth-card{padding:1rem;border-radius:16px}</style>", unsafe_allow_html=True)
    left, center, right = st.columns([1, 1.15, 1])
    with center:
        st.markdown("<div style='text-align:center;font-size:3rem'>🌿</div>", unsafe_allow_html=True)
        st.title("Cool Spot Finder")
        st.markdown("##### Find nearby places to take a break from the heat")
        st.caption("Create an account or sign in to discover parks, lakesides and green spaces near your selected location.")
        tab_login, tab_register = st.tabs(["Log in", "Create account"])
        with tab_login:
            with st.form("login_form"):
                username = st.text_input("Username", key="login_username")
                password = st.text_input("Password", type="password", key="login_password")
                submitted = st.form_submit_button("Log in", type="primary", use_container_width=True)
            if submitted:
                if authenticate(username, password):
                    st.session_state["authenticated"] = True
                    st.session_state["username"] = username.strip().lower()
                    st.rerun()
                else:
                    st.error("Login failed. Check your username and password.")
        with tab_register:
            with st.form("register_form"):
                new_user = st.text_input("Choose a username", key="register_username")
                new_pass = st.text_input("Create password (8+ characters)", type="password", key="register_password")
                confirm = st.text_input("Confirm password", type="password", key="register_confirm")
                register = st.form_submit_button("Create account", use_container_width=True)
            if register:
                if new_pass != confirm:
                    st.error("The passwords do not match.")
                else:
                    ok, message = create_account(new_user, new_pass)
                    (st.success if ok else st.error)(message)
        st.caption("Accounts are stored locally on this computer. Use a unique password; this local app is not a production identity service.")

if not st.session_state.get("authenticated"):
    login_screen()
    st.stop()

OUT_DIR = APP_DIR / "outputs"
OUT_DIR.mkdir(exist_ok=True)

@st.cache_data(ttl=600, show_spinner=False)
def get_current_weather(latitude, longitude):
    """Fetch current near-surface weather from Open-Meteo (no API key required)."""
    response = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": round(float(latitude), 5),
            "longitude": round(float(longitude), 5),
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
            "timezone": "auto",
        },
        timeout=(5, 12),
        headers={"User-Agent": "UrbanHeatIslandCoolSpotRecommender/1.0"},
    )
    response.raise_for_status()
    payload = response.json()
    current = payload.get("current")
    if not current or current.get("temperature_2m") is None:
        raise ValueError("The weather service did not return a current observation.")
    return current, payload.get("timezone", "local time")

def weather_description(code):
    descriptions = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Depositing rime fog", 51: "Light drizzle", 53: "Drizzle",
        55: "Dense drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
        71: "Light snow", 73: "Snow", 75: "Heavy snow", 80: "Rain showers",
        81: "Rain showers", 82: "Heavy rain showers", 95: "Thunderstorm",
        96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
    }
    try:
        return descriptions.get(int(code), "Current conditions")
    except (TypeError, ValueError):
        return "Current conditions"

CITIES = {
    "Bengaluru": (77.5946, 12.9716),
    "Delhi": (77.2090, 28.6139),
    "Mumbai": (72.8777, 19.0760),
    "Chennai": (80.2707, 13.0827),
    "Hyderabad": (78.4867, 17.3850),
    "Kolkata": (88.3639, 22.5726),
    "Pune": (73.8567, 18.5204),
    "Ahmedabad": (72.5714, 23.0225),
    "Jaipur": (75.7873, 26.9124),
    "Lucknow": (80.9462, 26.8467),
    "Kochi": (76.2673, 9.9312),
    "Bhopal": (77.4126, 23.2599),
    "Varanasi": (82.9739, 25.3176),
    "Custom location": (77.5946, 12.9716),
}

st.set_page_config(page_title="Cool Spot Finder | India", page_icon="🌿", layout="wide")
with st.sidebar:
    st.markdown(f"### 👋 {st.session_state.get('username', 'user')}")
    if st.button("Log out", use_container_width=True):
        st.session_state["authenticated"] = False
        st.session_state.pop("username", None)
        st.rerun()
st.title("🌍 Urban Heat Island Mapping & Cool Spot Recommender")
st.write("Check current local air temperature, explore a real Landsat land-surface-temperature map, and discover nearby parks, lakesides and green spaces that may offer relief from heat.")
st.caption("Current weather: Open-Meteo • Nearby mapped places: OpenStreetMap / Overpass API • Satellite surface temperature: Landsat Collection 2 Level-2 via Microsoft Planetary Computer.")

with st.sidebar:
    st.header("Study area")
    location_mode = st.radio(
        "Where should we search?",
        ["My current location", "Choose an Indian city", "Enter coordinates"],
        index=1,
        help="For current location, allow your browser to share location when prompted. Location is used only for this app's search."
    )
    current_location = None
    if location_mode == "My current location":
        st.caption("Click the location control below and allow location access in your browser.")
        try:
            current_location = streamlit_geolocation()
        except Exception as exc:
            st.warning("Browser location is unavailable. Choose a city or enter coordinates instead.")
        if current_location and current_location.get("latitude") is not None and current_location.get("longitude") is not None:
            lat = float(current_location["latitude"])
            lon = float(current_location["longitude"])
            city = "My current location"
            st.success(f"Location found: {lat:.5f}, {lon:.5f}")
        else:
            city = "My current location (not detected yet)"
            lat, lon = CITIES["Bengaluru"][1], CITIES["Bengaluru"][0]
            st.info("If location is not detected, check the browser's location permission or select another search mode.")
    elif location_mode == "Choose an Indian city":
        city = st.selectbox("Indian city", [k for k in CITIES.keys() if k != "Custom location"], index=0)
        default_lon, default_lat = CITIES[city]
        lat, lon = float(default_lat), float(default_lon)
        st.caption(f"Search centre: {lat:.5f}, {lon:.5f}")
    else:
        city = "Custom location"
        lat = st.number_input("Latitude", min_value=6.0, max_value=37.5, value=12.97160, step=0.001, format="%.5f")
        lon = st.number_input("Longitude", min_value=68.0, max_value=97.5, value=77.59460, step=0.001, format="%.5f")
    extent_km = st.slider("Map half-width (km)", 3, 30, 10)
    today = date.today()
    start_date = st.date_input("Search from", value=today - timedelta(days=365))
    end_date = st.date_input("Search to", value=today)
    max_cloud = st.slider("Maximum scene cloud cover (%)", 0, 80, 30)
    st.info("Landsat revisits an area roughly every 8 days across Landsat 8 and 9, but clouds and product availability can limit usable scenes.")

st.subheader("🌡️ Current conditions around your selected location")
try:
    with st.spinner("Getting current local weather…"):
        current_weather, weather_tz = get_current_weather(lat, lon)
    w1, w2, w3, w4 = st.columns(4)
    w1.metric("Current air temperature", f"{current_weather['temperature_2m']:.1f} °C")
    apparent = current_weather.get("apparent_temperature")
    w2.metric("Feels like", f"{apparent:.1f} °C" if apparent is not None else "Unavailable")
    humidity = current_weather.get("relative_humidity_2m")
    w3.metric("Relative humidity", f"{humidity:.0f}%" if humidity is not None else "Unavailable")
    wind = current_weather.get("wind_speed_10m")
    w4.metric("Wind speed", f"{wind:.1f} km/h" if wind is not None else "Unavailable")
    st.caption(f"{weather_description(current_weather.get('weather_code'))} · Observation time: {current_weather.get('time', 'not provided')} ({weather_tz}). Source: Open-Meteo. This is near-surface air temperature, not satellite land-surface temperature.")
except Exception as weather_exc:
    st.warning("Current weather could not be retrieved right now. Check your internet connection and retry. No temperature has been invented. The satellite analysis and nearby-place search may still work if their data sources are reachable.")

def get_scene(lon, lat, extent_km, start_date, end_date, max_cloud):
    # Approximate local search box in degrees. This is only used for scene discovery;
    # the raster crop itself is computed in the scene's projected coordinate system.
    half_lat = extent_km / 111.0
    half_lon = extent_km / max(20.0, 111.0 * math.cos(math.radians(lat)))
    bbox = [lon - half_lon, lat - half_lat, lon + half_lon, lat + half_lat]
    catalog = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
    search = catalog.search(
        collections=["landsat-c2-l2"],
        bbox=bbox,
        datetime=f"{start_date.isoformat()}T00:00:00Z/{end_date.isoformat()}T23:59:59Z",
        query={"eo:cloud_cover": {"lt": max_cloud + 0.01}},
        max_items=100,
    )
    items = list(search.items())
    # Surface-temperature asset can be missing in some Level-2 products; filter those out.
    usable = []
    for item in items:
        if "qa_pixel" in item.assets and any(k in item.assets for k in ("lwir11", "st")):
            usable.append(item)
    usable.sort(key=lambda x: (x.properties.get("eo:cloud_cover", 100), x.datetime or date.min), reverse=False)
    if not usable:
        return None, bbox, len(items)
    # Prefer the lowest-cloud scene, then most recent among scenes with similar cloud cover.
    usable.sort(key=lambda x: (float(x.properties.get("eo:cloud_cover", 100)), -(x.datetime.timestamp() if x.datetime else 0)))
    return usable[0], bbox, len(items)

def read_crop(asset_href, bbox_wgs84, max_side=1000, categorical=False):
    with rasterio.open(asset_href) as src:
        bounds = transform_bounds("EPSG:4326", src.crs, *bbox_wgs84, densify_pts=21)
        window = from_bounds(*bounds, transform=src.transform)
        window = window.round_offsets().round_lengths()
        window = window.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        if window.width <= 0 or window.height <= 0:
            raise ValueError("The selected scene does not overlap the requested map area. Try a larger extent or another date.")
        scale = min(1.0, max_side / max(window.width, window.height))
        out_h = max(1, int(window.height * scale))
        out_w = max(1, int(window.width * scale))
        arr = src.read(
            1, window=window, out_shape=(out_h, out_w),
            resampling=Resampling.nearest if categorical else Resampling.bilinear
        )
        profile = src.profile.copy()
        profile.update(
            height=out_h, width=out_w,
            transform=rasterio.windows.transform(window, src.transform) * rasterio.Affine.scale(window.width / out_w, window.height / out_h)
        )
        return arr, profile

def normalize_rgb(arr):
    # Percentile stretch for a display image, not a scientific reflectance product.
    out = []
    for band in arr:
        band = band.astype("float32")
        valid = band > 0
        if not np.any(valid):
            out.append(np.zeros_like(band, dtype="float32"))
            continue
        lo, hi = np.nanpercentile(band[valid], [2, 98])
        if hi <= lo:
            hi = lo + 1
        scaled = np.clip((band - lo) / (hi - lo), 0, 1)
        scaled[~valid] = 0
        out.append(scaled)
    return np.dstack(out)

def fig_to_png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()

def process_scene(item, bbox_wgs84):
    # Planetary Computer assets may be time-limited signed URLs.
    item = pc.sign(item)
    assets = item.assets
    temp_key = "lwir11" if "lwir11" in assets else "st"
    required = ["red", "green", "blue", "qa_pixel", temp_key]
    missing = [k for k in required if k not in assets]
    if missing:
        raise RuntimeError("This scene is missing required assets: " + ", ".join(missing))

    rgb_arrays = []
    rgb_profile = None
    for key in ("red", "green", "blue"):
        a, profile = read_crop(assets[key].href, bbox_wgs84)
        rgb_arrays.append(a)
        rgb_profile = profile
    rgb = normalize_rgb(np.stack(rgb_arrays, axis=0))

    raw_temp, temp_profile = read_crop(assets[temp_key].href, bbox_wgs84)
    qa, _ = read_crop(assets["qa_pixel"].href, bbox_wgs84, categorical=True)
    # Align arrays to thermal grid if asset resolutions differ slightly.
    if qa.shape != raw_temp.shape:
        from scipy.ndimage import zoom
        qa = zoom(qa, (raw_temp.shape[0] / qa.shape[0], raw_temp.shape[1] / qa.shape[1]), order=0)
        qa = qa[:raw_temp.shape[0], :raw_temp.shape[1]]
    if rgb.shape[:2] != raw_temp.shape:
        from scipy.ndimage import zoom
        rgb = zoom(rgb, (raw_temp.shape[0] / rgb.shape[0], raw_temp.shape[1] / rgb.shape[1], 1), order=1)
        rgb = rgb[:raw_temp.shape[0], :raw_temp.shape[1], :]

    # USGS Landsat Collection 2 Level-2 ST scale and offset:
    # temperature in Kelvin = DN * 0.00341802 + 149.0.
    temp_c = raw_temp.astype("float32") * 0.00341802 + 149.0 - 273.15
    # QA_PIXEL bit flags: dilated cloud=1, cirrus=2, cloud=3, cloud shadow=4, snow=5.
    cloud_bits = (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
    bad = ((qa.astype("uint16") & cloud_bits) != 0) | (raw_temp == 0) | (~np.isfinite(temp_c))
    temp_c[bad] = np.nan
    # Filter implausible or invalid product values to avoid showing fill/no-data as heat.
    temp_c[(temp_c < -20) | (temp_c > 80)] = np.nan
    return rgb, temp_c, temp_profile

def write_geotiff(path, array, profile, nodata=None):
    p = profile.copy()
    p.update(count=1, dtype="float32", compress="deflate", nodata=nodata)
    out = np.asarray(array, dtype="float32")
    if nodata is not None:
        out = np.where(np.isfinite(out), out, nodata)
    with rasterio.open(path, "w", **p) as dst:
        dst.write(out, 1)

st.subheader("📍 Find cooler places nearby")
st.write("Search real OpenStreetMap features around the selected coordinates. Results are candidate cool spots—not a guarantee of shade, public access, or current air temperature.")
search_col1, search_col2 = st.columns([1, 2])
with search_col1:
    radius_km = st.select_slider("Search radius", options=[1, 2, 3, 5, 8, 10], value=5, format_func=lambda x: f"{x} km")
    spot_types = st.multiselect("Place types", ["Parks and gardens", "Lakes and water", "Forests and green spaces"], default=["Parks and gardens", "Lakes and water", "Forests and green spaces"])
with search_col2:
    st.info(f"Search centre: {lat:.5f}, {lon:.5f} ({city}). Choose current location, a city, or manual coordinates in the sidebar.")

def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(min(1, math.sqrt(a)))

def find_cool_spots(latitude, longitude, radius, types):
    """Search Overpass first, then use Nominatim as a limited public-data fallback.

    Returned places are candidates, not verified live-temperature measurements.
    """
    filters = []
    if "Parks and gardens" in types:
        filters += [
            f'way(around:{int(radius*1000)},{latitude},{longitude})[leisure~"^(park|garden|nature_reserve)$"];',
            f'relation(around:{int(radius*1000)},{latitude},{longitude})[leisure~"^(park|garden|nature_reserve)$"];',
        ]
    if "Lakes and water" in types:
        filters += [
            f'way(around:{int(radius*1000)},{latitude},{longitude})[natural="water"];',
            f'relation(around:{int(radius*1000)},{latitude},{longitude})[natural="water"];',
            f'way(around:{int(radius*1000)},{latitude},{longitude})[waterway="riverbank"];',
        ]
    if "Forests and green spaces" in types:
        filters += [
            f'way(around:{int(radius*1000)},{latitude},{longitude})[landuse="forest"];',
            f'way(around:{int(radius*1000)},{latitude},{longitude})[natural~"^(wood|scrub)$"];',
            f'way(around:{int(radius*1000)},{latitude},{longitude})[leisure="recreation_ground"];',
        ]
    query = "[out:json][timeout:25];(" + "".join(filters) + ");out center tags 40;"
    endpoints = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.private.coffee/api/interpreter",
        "https://overpass.nchc.org.tw/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]
    last_error = None

    def normalize(elements):
        found, seen = [], set()
        for el in elements:
            tags = el.get("tags", {})
            name = tags.get("name") or tags.get("name:en") or tags.get("leisure") or tags.get("natural") or tags.get("landuse") or "Unnamed green/water area"
            if "lat" in el and "lon" in el:
                slat, slon = float(el["lat"]), float(el["lon"])
            elif el.get("center"):
                slat, slon = float(el["center"]["lat"]), float(el["center"]["lon"])
            else:
                continue
            distance = haversine_km(latitude, longitude, slat, slon)
            if distance > radius:
                continue
            key = (round(slat, 5), round(slon, 5), name.lower())
            if key in seen:
                continue
            seen.add(key)
            if tags.get("leisure") in ("park", "garden", "nature_reserve", "recreation_ground"):
                kind = "Park/garden"
            elif tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or tags.get("water"):
                kind = "Water feature"
            else:
                kind = "Green space"
            found.append({"Name": name, "Type": kind, "Distance (km)": round(distance, 2), "Latitude": slat, "Longitude": slon, "osm_type": el.get("type", "nominatim"), "osm_id": el.get("id", "")})
        found.sort(key=lambda x: x["Distance (km)"])
        return found

    # Overpass is best for nearby feature queries. A short query and bounded output
    # reduce server load and the likelihood of a timeout.
    for endpoint in endpoints:
        try:
            response = requests.post(endpoint, data={"data": query}, timeout=(5, 28), headers={"User-Agent": "UrbanHeatIslandCoolSpotRecommender/1.0 (educational project)"})
            response.raise_for_status()
            elements = response.json().get("elements", [])
            return normalize(elements), None
        except Exception as exc:
            last_error = str(exc)

    # Fallback: Nominatim is a geocoder, not a complete POI API. Search several
    # common place names in a bounding box and filter results to the requested radius.
    # Keep request rate low in accordance with the public service usage policy.
    search_terms = []
    if "Parks and gardens" in types:
        search_terms += ["park", "garden"]
    if "Lakes and water" in types:
        search_terms += ["lake", "water body"]
    if "Forests and green spaces" in types:
        search_terms += ["forest", "nature reserve"]
    # Bounding box around the radius, with latitude-aware longitude correction.
    lat_delta = radius / 110.574
    cos_lat = max(0.15, abs(math.cos(math.radians(float(latitude)))))
    lon_delta = radius / (111.320 * cos_lat)
    viewbox = f"{longitude-lon_delta},{latitude+lat_delta},{longitude+lon_delta},{latitude-lat_delta}"
    fallback_elements = []
    fallback_errors = []
    for idx, term in enumerate(search_terms[:4]):
        try:
            response = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": term, "format": "jsonv2", "limit": 40, "viewbox": viewbox, "bounded": 1, "addressdetails": 0},
                timeout=(5, 15),
                headers={"User-Agent": "UrbanHeatIslandCoolSpotRecommender/1.0 (educational project; respectful low-rate requests)"},
            )
            response.raise_for_status()
            for result in response.json():
                fallback_elements.append({
                    "type": "nominatim", "id": result.get("osm_id", result.get("place_id", "")),
                    "lat": result.get("lat"), "lon": result.get("lon"),
                    "tags": {"name": result.get("name") or result.get("display_name", term).split(",")[0],
                             "leisure": "park" if term in ("park", "garden") else "",
                             "natural": "water" if term in ("lake", "water body") else ("wood" if term in ("forest", "nature reserve") else "")}
                })
        except Exception as exc:
            fallback_errors.append(str(exc))
    fallback_found = normalize(fallback_elements)
    if fallback_found:
        return fallback_found, None
    details = (fallback_errors[-1] if fallback_errors else last_error) or "No public map service responded."
    return [], "OpenStreetMap nearby search was unavailable and the fallback geocoder returned no nearby places. Check internet access, try a mobile hotspot, or retry later. Last service error: " + str(details)[:180]

if st.button("🌳 Search for nearby cool spots", type="primary", use_container_width=True):
    if not spot_types:
        st.warning("Select at least one place type.")
    else:
        with st.spinner("Searching OpenStreetMap for nearby parks, water and green spaces…"):
            spots, spot_error = find_cool_spots(lat, lon, radius_km, spot_types)
        if spot_error:
            st.error("The live place search could not be completed. Check internet access and try again. " + spot_error[:300])
        elif not spots:
            st.warning("No mapped places were found in this radius. Try a larger radius or another location; this does not prove there are no cool spots.")
        else:
            st.session_state["cool_spots"] = spots
            st.session_state["spot_center"] = (lat, lon)

spots = st.session_state.get("cool_spots", [])
if spots:
    center = st.session_state.get("spot_center", (lat, lon))
    st.success(f"Found {len(spots)} mapped candidate places. Sorted by distance; temperature measurements are not available for every place.")
    fmap = folium.Map(location=[center[0], center[1]], zoom_start=13, control_scale=True)
    folium.Marker([center[0], center[1]], tooltip="Search centre", popup="Selected search centre", icon=folium.Icon(color="blue", icon="user")).add_to(fmap)
    for i, place in enumerate(spots):
        nav = f'https://www.google.com/maps/dir/?api=1&destination={place["Latitude"]},{place["Longitude"]}'
        popup = folium.Popup(f'<b>{place["Name"]}</b><br>{place["Type"]}<br>{place["Distance (km)"]} km away<br><a href="{nav}" target="_blank">Directions</a>', max_width=260)
        folium.Marker([place["Latitude"], place["Longitude"]], tooltip=f'{i+1}. {place["Name"]}', popup=popup, icon=folium.Icon(color="green", icon="leaf", prefix="fa")).add_to(fmap)
    st_folium(fmap, use_container_width=True, height=460, key="cool_spots_map")
    display_rows = []
    for i, place in enumerate(spots, 1):
        display_rows.append({"#":i,"Place":place["Name"],"Type":place["Type"],"Distance (km)":place["Distance (km)"],"Directions":f'https://www.google.com/maps/dir/?api=1&destination={place["Latitude"]},{place["Longitude"]}'})
    st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True, column_config={"Directions":st.column_config.LinkColumn("Directions")})
    csv_bytes = pd.DataFrame(spots).to_csv(index=False).encode("utf-8")
    st.download_button("Download nearby spots (CSV)", csv_bytes, file_name="nearby_cool_spot_candidates.csv", mime="text/csv")
    st.caption("Recommendation transparency: these places are ranked by distance, not by live measured temperature. Satellite surface temperature is available only where a suitable, sufficiently clear Landsat scene covers the place. A mapped green space is not a guarantee of shade or cooler air.")

st.divider()
st.subheader("🛰️ Satellite temperature analysis")
st.write("Use this section to inspect a real Landsat scene for the selected area. Scene dates, clouds, and surface-temperature data availability affect results.")

if start_date > end_date:
    st.error("The start date must be on or before the end date.")
    st.stop()

if st.button("🔎 Find and process real satellite scene", type="primary", use_container_width=True):
    with st.spinner("Searching public Landsat catalogue…"):
        try:
            scene, bbox, total = get_scene(lon, lat, extent_km, start_date, end_date, max_cloud)
            if scene is None:
                st.error(f"No suitable scene with a surface-temperature band was found in this search ({total} catalogue items checked). Try a longer date range or increase maximum cloud cover.")
                st.stop()
            with st.spinner("Reading satellite bands and creating maps… this can take a few minutes on the first run."):
                rgb, temp_c, profile = process_scene(scene, bbox)
            scene_id = scene.id
            scene_date = scene.datetime.strftime("%Y-%m-%d") if scene.datetime else "unknown"
            cloud = scene.properties.get("eo:cloud_cover", "unknown")
            safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in f"{city}_{scene_date}_{scene_id}")
            rgb_png = fig_to_png(plt.figure(figsize=(8, 7)))
            # Render figures separately for stable output.
            fig, ax = plt.subplots(figsize=(8, 7))
            ax.imshow(rgb)
            ax.set_title(f"Real Landsat true-colour view — {city}\n{scene_date}")
            ax.axis("off")
            rgb_png = fig_to_png(fig)
            fig, ax = plt.subplots(figsize=(8, 7))
            im = ax.imshow(temp_c, cmap="inferno", vmin=np.nanpercentile(temp_c, 5) if np.isfinite(temp_c).any() else 0,
                           vmax=np.nanpercentile(temp_c, 95) if np.isfinite(temp_c).any() else 1)
            ax.set_title(f"Land-surface temperature (°C) — {city}\n{scene_date}")
            ax.axis("off")
            cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cb.set_label("°C")
            lst_png = fig_to_png(fig)

            # Write files so the project provides reusable results, not just a webpage.
            rgb_path = OUT_DIR / f"{safe_name}_true_colour.png"
            lst_path = OUT_DIR / f"{safe_name}_lst.png"
            tif_path = OUT_DIR / f"{safe_name}_lst_celsius.tif"
            rgb_path.write_bytes(rgb_png)
            lst_path.write_bytes(lst_png)
            write_geotiff(tif_path, temp_c, profile, nodata=-9999.0)

            valid = temp_c[np.isfinite(temp_c)]
            st.session_state["scene_results"] = {
                "scene_id": scene_id, "scene_date": scene_date, "cloud": cloud,
                "rgb_png": rgb_png, "lst_png": lst_png,
                "rgb_path": str(rgb_path), "lst_path": str(lst_path), "tif_path": str(tif_path),
                "min_temp": float(np.nanpercentile(valid, 5)) if valid.size else None,
                "median_temp": float(np.nanmedian(valid)) if valid.size else None,
                "max_temp": float(np.nanpercentile(valid, 95)) if valid.size else None,
                "valid_pct": float(100 * valid.size / temp_c.size) if temp_c.size else 0,
            }
        except Exception as exc:
            st.error("Could not process this scene. Check your internet connection and try another date range or a smaller extent.")
            st.exception(exc)

res = st.session_state.get("scene_results")
if res:
    st.success("Satellite processing completed.")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Acquisition date", res["scene_date"])
    c2.metric("Scene cloud cover", f'{res["cloud"]}%')
    c3.metric("Median surface temp.", f'{res["median_temp"]:.1f} °C' if res["median_temp"] is not None else "No valid pixels")
    c4.metric("Valid pixels", f'{res["valid_pct"]:.1f}%')
    left, right = st.columns(2)
    with left:
        st.subheader("Real satellite imagery")
        st.image(res["rgb_png"], use_container_width=True)
    with right:
        st.subheader("Land-surface temperature")
        st.image(res["lst_png"], use_container_width=True)
    st.write("**Scene ID:**", res["scene_id"])
    st.write("**Approximate 5th–95th percentile range:**",
             f'{res["min_temp"]:.1f}–{res["max_temp"]:.1f} °C' if res["min_temp"] is not None else "No valid pixels")
    st.subheader("Saved outputs")
    for label, path in [
        ("True-colour PNG", res["rgb_path"]),
        ("LST heatmap PNG", res["lst_path"]),
        ("GeoTIFF temperature raster", res["tif_path"]),
    ]:
        p = Path(path)
        if p.exists():
            st.download_button(f"Download {label}", data=p.read_bytes(), file_name=p.name, mime="image/png" if p.suffix == ".png" else "image/tiff")
            st.caption(str(p))
    metadata = {
        "city_or_area": city, "latitude": lat, "longitude": lon, "location_mode": location_mode,
        "scene_id": res["scene_id"], "acquisition_date": res["scene_date"],
        "scene_cloud_cover_percent": res["cloud"],
        "data_source": "Microsoft Planetary Computer / Landsat Collection 2 Level-2",
        "temperature_method": "ST band DN * 0.00341802 + 149 K, then converted to Celsius",
        "caveat": "Satellite land-surface temperature is not near-surface air temperature. Cloud mask and scene availability affect results."
    }
    meta_path = OUT_DIR / f'{Path(res["tif_path"]).stem}_metadata.json'
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    st.download_button("Download scene metadata (JSON)", data=meta_path.read_bytes(), file_name=meta_path.name, mime="application/json")

st.divider()
st.subheader("How to use this mini project")
st.markdown("""
1. Choose **My current location** and allow browser location access, choose an Indian city, or enter coordinates manually.
2. Select a date range. Recent scenes are not guaranteed because clouds and product availability vary.
3. Click **Find and process real satellite scene**.
4. Download the true-colour image, temperature heatmap, and GeoTIFF from the results.

**Scientific note:** The app uses the USGS Landsat Collection 2 Level-2 surface-temperature product and its documented scale factor. It is a mini-project demonstration and not a substitute for ground-based weather measurements or a validated city-wide heat-risk assessment.
""")
st.caption("Sources: USGS Landsat Collection 2 Level-2 Science Products; Microsoft Planetary Computer public STAC API. Imagery is fetched live when you run the app.")
