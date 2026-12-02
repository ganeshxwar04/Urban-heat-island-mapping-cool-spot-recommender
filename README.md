# India UHI Satellite Explorer

A small Windows-friendly mini project for exploring real satellite imagery and Landsat land-surface temperature over Indian cities.

## What it does
- Searches the public Microsoft Planetary Computer STAC catalogue for Landsat Collection 2 Level-2 scenes.
- Lets you select an Indian city or enter coordinates.
- Displays a true-colour image using real Landsat red, green and blue bands.
- Creates a land-surface-temperature (LST) heatmap from the Landsat surface-temperature product.
- Saves PNG maps, a GeoTIFF temperature raster and JSON scene metadata in `outputs/`.

## Requirements
- Windows 10/11
- Python 3.11 or 3.12 installed from https://www.python.org/downloads/
- Internet access (satellite imagery is downloaded when you run the app)
- Several GB of free disk space is recommended for Python packages and cache.

## Run it
1. Extract the project folder if you downloaded it as a ZIP.
2. Install Python 3.11/3.12 and tick **Add python.exe to PATH**.
3. Double-click `RUN_ME.bat`.
4. The first run creates `.venv` and installs packages; this may take several minutes.
5. The app opens in your browser. Keep the black command window open.
6. Pick a city, date range and cloud-cover threshold; click **Find and process real satellite scene**.

If the browser does not open, look in the command window for a local address such as `http://localhost:8501` and open it yourself.

## Data and scientific method
The app searches the `landsat-c2-l2` collection at the Microsoft Planetary Computer STAC endpoint. It reads real red/green/blue image assets and the Landsat QA_PIXEL mask, then uses the Level-2 surface-temperature asset. The USGS Collection 2 scaling equation is:

`Temperature (K) = DN * 0.00341802 + 149.0`

The app converts Kelvin to Celsius and masks pixels flagged as dilated cloud, cirrus, cloud, cloud shadow or snow. Exact available scenes depend on the chosen area, date range, cloud cover and data-service availability.

## Important limitations
- Land-surface temperature is not the same as air temperature measured by a weather station.
- Landsat pixels are nominally about 30 m; maps are cropped to a small area around the selected coordinates.
- Cloud masking, seasonal effects, acquisition time and scene availability affect the output.
- This is a mini-project demonstration, not a fully validated scientific UHI model. For a stronger UHI study, compare built-up and rural reference areas across multiple dates and report uncertainty.

## References
- USGS, Landsat Collection 2 Level-2 Science Products: https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products
- USGS scale-factor FAQ: https://www.usgs.gov/faqs/how-do-i-use-a-scale-factor-landsat-level-2-science-products
- Microsoft Planetary Computer docs: https://planetarycomputer.microsoft.com/docs/


## Current weather and scientific interpretation
The dashboard retrieves current near-surface air temperature, apparent temperature, humidity and wind from Open-Meteo (internet required; no API key required). The satellite workflow separately calculates land-surface temperature from Landsat Collection 2 Level-2 surface-temperature data. These are different physical measurements and should not be compared as if they were the same. Nearby candidate places are currently ranked by distance; do not claim that each candidate has a verified current temperature unless a valid satellite temperature sample or other measured source is available for it.


Nearby place lookup tries public Overpass servers first and uses a limited Nominatim geocoding fallback if Overpass is unavailable. Public endpoints can be rate-limited or unreachable on some networks; fallback results are not exhaustive and candidate green spaces are not proof of current coolness.
