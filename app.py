"""
Intelligent Flight Fare Finder — Phase 2 (Streamlit UI)
Same function-based workflow as the Colab notebook, with a web interface on top.

Run locally:   streamlit run app.py
API key:       .streamlit/secrets.toml  ->  SERPAPI_API_KEY = "your-key"
"""
from datetime import datetime, date, timedelta

import pandas as pd
import requests
import streamlit as st

# ---------------------------------------------------------------- configuration
API_URL = "https://serpapi.com/search"
ACCOUNT_URL = "https://serpapi.com/account.json"
CURRENCY = "INR"
CURRENCY_SYMBOL = "₹"
COUNTRY = "in"
LANGUAGE = "en"
TOP_N = 5
MAX_PASSENGERS = 9
MAX_DAYS_AHEAD = 330
REQUEST_TIMEOUT = 30
CACHE_SECONDS = 600            # identical searches within 10 min reuse the last answer (saves quota)
PRICE_IS_TOTAL_FOR_ALL_PASSENGERS = True   # keep the same value you verified in the notebook

CITY_TO_CODE = {
    "chennai": "MAA", "madras": "MAA", "coimbatore": "CJB", "bangalore": "BLR", "bengaluru": "BLR",
    "mumbai": "BOM", "bombay": "BOM", "delhi": "DEL", "new delhi": "DEL", "hyderabad": "HYD",
    "kolkata": "CCU", "calcutta": "CCU", "kochi": "COK", "cochin": "COK", "pune": "PNQ",
    "ahmedabad": "AMD", "goa": "GOI", "jaipur": "JAI", "lucknow": "LKO", "madurai": "IXM",
    "trichy": "TRZ", "tiruchirappalli": "TRZ", "trivandrum": "TRV", "thiruvananthapuram": "TRV",
    "mangalore": "IXE", "mangaluru": "IXE", "visakhapatnam": "VTZ", "vizag": "VTZ",
    "bhubaneswar": "BBI", "guwahati": "GAU", "patna": "PAT", "chandigarh": "IXC", "indore": "IDR",
    "nagpur": "NAG", "srinagar": "SXR", "varanasi": "VNS",
    "dubai": "DXB", "singapore": "SIN", "london": "LON", "new york": "NYC", "paris": "PAR",
    "bangkok": "BKK", "kuala lumpur": "KUL", "doha": "DOH", "abu dhabi": "AUH", "colombo": "CMB",
    "lagos": "LOS", "abuja": "ABV", "nairobi": "NBO", "toronto": "YTO", "sydney": "SYD",
}
CITY_OPTIONS = sorted({name.title() for name in CITY_TO_CODE})


# ---------------------------------------------------------------- API key
def get_api_key():
    """Read the key from Streamlit secrets. Never shown in the UI."""
    try:
        return st.secrets["SERPAPI_API_KEY"].strip()
    except Exception:  # no secrets.toml, or the key is missing
        return ""


@st.cache_data(ttl=3600, show_spinner=False)
def verify_api_key(api_key):
    """Check the key with SerpApi's free Account API. Returns (ok, message).
    The key is part of the cache key here, so changing the secret re-checks it."""
    if not api_key:
        return False, "No API key found. Add SERPAPI_API_KEY to .streamlit/secrets.toml."
    try:
        response = requests.get(ACCOUNT_URL, params={"api_key": api_key}, timeout=REQUEST_TIMEOUT)
        info = response.json()
    except (requests.exceptions.RequestException, ValueError):
        return True, "Could not reach SerpApi to check the key."
    if response.status_code != 200 or "error" in info:
        return False, f"SerpApi rejected the key: {info.get('error', response.status_code)}"
    return True, f"{info.get('plan_name', 'Plan')} · {info.get('total_searches_left', '?')} searches left"


# ---------------------------------------------------------------- validation
def resolve_location(text):
    cleaned = text.strip().lower()
    if cleaned in CITY_TO_CODE:
        return CITY_TO_CODE[cleaned]
    if len(cleaned) == 3 and cleaned.isalpha():
        return cleaned.upper()
    return None


def display_name(text):
    cleaned = text.strip()
    return cleaned.title() if cleaned.lower() in CITY_TO_CODE else cleaned.upper()


def validate_inputs(raw):
    """Same rules as the notebook. Returns (clean_details, errors)."""
    errors = []
    labels = {"source": "Source city", "destination": "Destination city", "travel_date": "Travel date",
              "passengers": "Number of passengers", "budget": "Maximum budget"}
    for field, label in labels.items():
        if not raw.get(field):
            errors.append(f"{label} is required.")
    if errors:
        return None, errors

    source_code = resolve_location(raw["source"])
    destination_code = resolve_location(raw["destination"])
    if source_code is None:
        errors.append(f"Unknown source '{raw['source']}'. Pick a listed city or type a 3-letter airport code.")
    if destination_code is None:
        errors.append(f"Unknown destination '{raw['destination']}'. Pick a listed city or type a 3-letter airport code.")
    if source_code and source_code == destination_code:
        errors.append("Source and destination must be different.")

    travel_date = raw["travel_date"]
    if travel_date < date.today():
        errors.append("Travel date cannot be in the past.")
    elif travel_date > date.today() + timedelta(days=MAX_DAYS_AHEAD):
        errors.append(f"Travel date must be within {MAX_DAYS_AHEAD} days from today.")

    passengers = int(raw["passengers"])
    if not 1 <= passengers <= MAX_PASSENGERS:
        errors.append(f"Passengers must be between 1 and {MAX_PASSENGERS}.")

    budget = float(raw["budget"])
    if budget <= 0:
        errors.append("Maximum budget must be greater than zero.")

    if errors:
        return None, errors
    return {
        "source": display_name(raw["source"]), "source_code": source_code,
        "destination": display_name(raw["destination"]), "destination_code": destination_code,
        "travel_date": travel_date.isoformat(), "passengers": passengers, "budget": budget,
    }, []


# ---------------------------------------------------------------- API call (cached)
@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def fetch_flight_data(source_code, destination_code, travel_date, passengers, _api_key):
    """Call Google Flights via SerpApi. Returns (data, error). The key is excluded from the cache key."""
    params = {
        "engine": "google_flights", "departure_id": source_code, "arrival_id": destination_code,
        "outbound_date": travel_date, "type": "2", "adults": passengers,
        "currency": CURRENCY, "gl": COUNTRY, "hl": LANGUAGE, "api_key": _api_key,
    }
    try:
        response = requests.get(API_URL, params=params, timeout=REQUEST_TIMEOUT)
    except requests.exceptions.Timeout:
        return None, "The flight service took too long to respond. Please try again."
    except requests.exceptions.ConnectionError:
        return None, "Could not connect to the flight service."
    except requests.exceptions.RequestException as exc:
        return None, f"Request failed: {type(exc).__name__}."

    try:
        data = response.json()
    except ValueError:
        return None, f"Unreadable response from the flight service (HTTP {response.status_code})."

    if response.status_code == 401:
        return None, f"The API key was rejected: {data.get('error', 'invalid key')}"
    if response.status_code == 429:
        return None, "API rate limit or monthly quota reached. Try again later."
    if "error" in data:
        return None, data["error"]
    if response.status_code != 200:
        return None, f"Flight service returned HTTP {response.status_code}."
    return data, None


# ---------------------------------------------------------------- processing
def format_time(timestamp):
    try:
        return datetime.strptime(timestamp, "%Y-%m-%d %H:%M").strftime("%I:%M %p")
    except (TypeError, ValueError):
        return "N/A"


def format_duration(minutes):
    if not isinstance(minutes, (int, float)):
        return "N/A"
    return f"{int(minutes) // 60}h {int(minutes) % 60:02d}m"


def process_flight_data(data, passengers):
    flights = []
    for itinerary in data.get("best_flights", []) + data.get("other_flights", []):
        segments = itinerary.get("flights", [])
        price = itinerary.get("price")
        if not segments or not isinstance(price, (int, float)):
            continue
        dep_time = segments[0].get("departure_airport", {}).get("time", "")
        arr_time = segments[-1].get("arrival_airport", {}).get("time", "")

        airlines = []
        for segment in segments:
            name = segment.get("airline", "Unknown")
            if name not in airlines:
                airlines.append(name)

        arrival = format_time(arr_time)
        if dep_time[:10] and arr_time[:10] and arr_time[:10] != dep_time[:10]:
            arrival += " (+1)"

        if PRICE_IS_TOTAL_FOR_ALL_PASSENGERS:
            total, per_ticket = price, price / passengers
        else:
            total, per_ticket = price * passengers, price

        flights.append({
            "airline": " + ".join(airlines),
            "airline_logo": segments[0].get("airline_logo", ""),
            "departure": format_time(dep_time),
            "arrival": arrival,
            "stops": len(segments) - 1,
            "duration": format_duration(itinerary.get("total_duration")),
            "price_per_ticket": round(per_ticket),
            "total_price": round(total),
        })
    return flights


def filter_flights(flights, budget):
    return [f for f in flights if f["price_per_ticket"] <= budget]


def sort_flights(flights):
    return sorted(flights, key=lambda f: (f["price_per_ticket"], f["stops"]))


def money(amount):
    return f"{CURRENCY_SYMBOL}{amount:,.0f}"


# ---------------------------------------------------------------- UI
def render_sidebar(api_key):
    with st.sidebar:
        st.header("Settings")
        ok, message = verify_api_key(api_key)
        (st.success if ok else st.error)(message)
        st.caption(f"Currency: {CURRENCY} · Market: {COUNTRY.upper()}")
        st.caption("Data: SerpApi Google Flights API (live).")
        if st.button("Clear cached results"):
            st.cache_data.clear()
            st.rerun()
    return ok


def render_form():
    """Collect travel details. Returns the raw dict when submitted, else None."""
    with st.form("search"):
        col1, col2 = st.columns(2)
        source = col1.selectbox("From", CITY_OPTIONS, index=CITY_OPTIONS.index("Chennai"),
                                accept_new_options=True, help="Pick a city or type a 3-letter airport code")
        destination = col2.selectbox("To", CITY_OPTIONS, index=CITY_OPTIONS.index("Delhi"),
                                     accept_new_options=True, help="Pick a city or type a 3-letter airport code")

        col3, col4, col5 = st.columns(3)
        travel_date = col3.date_input("Travel date", value=date.today() + timedelta(days=7),
                                      min_value=date.today(),
                                      max_value=date.today() + timedelta(days=MAX_DAYS_AHEAD))
        passengers = col4.number_input("Passengers", min_value=1, max_value=MAX_PASSENGERS, value=1, step=1)
        budget = col5.number_input(f"Max budget per ticket ({CURRENCY})", min_value=0, value=8000, step=500)

        submitted = st.form_submit_button("Search flights", type="primary", width="stretch")

    if not submitted:
        return None
    return {"source": source or "", "destination": destination or "", "travel_date": travel_date,
            "passengers": passengers, "budget": budget}


def render_results(flights, details, total_found):
    route = f"{details['source']} ({details['source_code']}) → {details['destination']} ({details['destination_code']})"
    st.subheader(route)

    m1, m2, m3 = st.columns(3)
    m1.metric("Options found", total_found)
    m2.metric("Within budget", len(flights))
    m3.metric("Cheapest per ticket", money(flights[0]["price_per_ticket"]) if flights else "—")

    if total_found == 0:
        st.warning("No flights were returned for this route and date. Try another date or a nearby airport.")
        return
    if not flights:
        st.warning(f"No flights within {money(details['budget'])} per ticket. "
                   "Try a higher budget or another date.")
        return

    top = flights[:TOP_N]
    table = pd.DataFrame(top)
    table["stops"] = table["stops"].apply(lambda s: "Non-stop" if s == 0 else f"{s} stop" + ("s" if s > 1 else ""))
    table.index = range(1, len(table) + 1)

    if len(top) < TOP_N:
        st.caption(f"Only {len(top)} option(s) matched your budget.")
    st.dataframe(
        table,
        width="stretch",
        column_order=["airline_logo", "airline", "departure", "arrival", "stops", "duration",
                      "price_per_ticket", "total_price"],
        column_config={
            "airline_logo": st.column_config.ImageColumn("", width="small"),
            "airline": "Airline", "departure": "Departure", "arrival": "Arrival",
            "stops": "Stops", "duration": "Duration",
            "price_per_ticket": st.column_config.NumberColumn("Price / Ticket", format=f"{CURRENCY_SYMBOL}%d"),
            "total_price": st.column_config.NumberColumn("Total", format=f"{CURRENCY_SYMBOL}%d"),
        },
    )
    st.caption("Live results from the SerpApi Google Flights API. Fares change often — "
               "confirm with the airline before booking.")


def main():
    st.set_page_config(page_title="Flight Fare Finder", page_icon="✈️", layout="centered")
    st.title("✈️ Intelligent Flight Fare Finder")
    st.caption("Find the five cheapest one-way flights within your budget.")

    api_key = get_api_key()
    key_ok = render_sidebar(api_key)

    raw = render_form()
    if raw is None:
        return
    if not key_ok:
        st.error("Fix the API key first (see the sidebar).")
        return

    details, errors = validate_inputs(raw)
    if errors:
        for error in errors:
            st.error(error)
        return

    with st.spinner(f"Searching live fares {details['source_code']} → {details['destination_code']}…"):
        data, error = fetch_flight_data(details["source_code"], details["destination_code"],
                                        details["travel_date"], details["passengers"], api_key)
    if error:
        st.error(error)
        return

    all_flights = process_flight_data(data, details["passengers"])
    eligible = sort_flights(filter_flights(all_flights, details["budget"]))
    render_results(eligible, details, total_found=len(all_flights))


main()
