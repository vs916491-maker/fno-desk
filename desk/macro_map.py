"""Macro View: the fixed map from macro drivers to F&O stocks (2 Jan 2027; drafted by Claude, Vivek reviews it).

MAP[driver] = list of (side when the driver RISES, strength 1-3, symbols, reason). When the driver falls, the side flips.
Strength: 3 = the driver is a main cost or the main product, 2 = clear effect, 1 = weak or second-order.
Symbols that are not in NSE's current F&O list are skipped and named on the page.
Gemini may suggest additions (doc macro_view.suggestions); they never act until they are added here."""

# id: name, label when rising, label when falling, how it is measured, unit, decimals
DRIVERS = {
    "crude":    ("Crude oil", "Crude rising", "Crude falling", "Brent futures", "$", 1),
    "usdinr":   ("Rupee", "Rupee weakening", "Rupee strengthening", "USD/INR", "₹", 2),
    "us_rates": ("US Fed / rates", "US rates rising", "US rates falling", "US 2-year yield (moves first on Fed expectations)", "%", 2),
    "in_rates": ("India rates", "Indian yields rising", "Indian yields falling", "8-13 year gilt ETF, turned upside down", "", 2),
    "credit":   ("Loan stress", "Loan stress rising", "Loan stress easing", "Small microfinance lenders vs Nifty Bank, turned upside down (a stand-in: there is no free daily default data)", "", 2),
    "enso":     ("Monsoon / El Niño", "El Niño building", "La Niña building", "Pacific sea temperature, Niño 3.4 (NOAA, weekly)", "°C", 1),
    "rain":     ("Rainfall", "Monsoon deficit", "Monsoon surplus", "June-September rain at 12 farm-belt points vs the 10-year average (Open-Meteo)", "%", 0),
    "foodoil":  ("Edible oil", "Edible oil rising", "Edible oil falling", "Soybean oil futures", "¢", 1),
    "grain":    ("Wheat / grain", "Grain prices rising", "Grain prices falling", "Chicago wheat futures", "¢", 0),
    "freight":  ("Shipping", "Freight rates rising", "Freight rates falling", "Tanker and dry-bulk freight funds (BWET, BDRY)", "", 2),
    "copper":   ("Copper", "Copper rising", "Copper falling", "COMEX copper (US price: a US tariff can lift it without raising costs in India)", "$", 2),
    "alum":     ("Aluminium", "Aluminium rising", "Aluminium falling", "COMEX aluminium (US price: includes the US tariff premium)", "$", 0),
    "iron":     ("Iron ore / steel", "Iron ore rising", "Iron ore falling", "62% iron ore futures", "$", 1),
    "gold":     ("Gold", "Gold rising", "Gold falling", "COMEX gold", "$", 0),
    "silver":   ("Silver", "Silver rising", "Silver falling", "COMEX silver", "$", 1),
    "war":      ("War risk", "War risk rising", "War risk easing", "Geopolitical Risk index, 10-day average (from newspaper articles)", "", 0),
    "tariff":   ("US tariffs", "Tariff news", "Tariff news", "News only: no daily number, so it can only be on Watch", "", 0),
}

L, S = "Long", "Short"
_RURAL = [(S, 3, "COROMANDEL", "Fertiliser demand follows the monsoon"),
          (S, 2, "UPL PIIND", "Crop chemical demand follows sowing"),
          (S, 2, "M&M ESCORTS HEROMOTOCO", "Tractor and rural two-wheeler demand"),
          (S, 2, "DABUR", "High rural share of sales"),
          (S, 1, "HINDUNILVR MARICO", "Rural demand"),
          (S, 1, "M&MFIN SHRIRAMFIN", "Rural loan repayment")]
MAP = {
    "crude": [(L, 3, "ONGC OIL", "Sells crude: higher price, higher profit"),
              (S, 3, "BPCL HINDPETRO IOC", "Fuel retail margin shrinks when crude rises"),
              (S, 3, "INDIGO", "Jet fuel is its largest cost"),
              (S, 2, "ASIANPAINT PIDILITIND", "Raw materials are crude-based"),
              (S, 2, "MRF APOLLOTYRE", "Synthetic rubber and carbon black are crude-based")],
    "usdinr": [(L, 2, "TCS INFY HCLTECH WIPRO TECHM LTM PERSISTENT COFORGE MPHASIS KPITTECH", "Earns dollars, pays rupee salaries"),
               (L, 2, "SUNPHARMA DRREDDY CIPLA LUPIN AUROPHARMA ZYDUSLIFE GLENMARK DIVISLAB", "Large dollar sales"),
               (S, 3, "INDIGO", "Dollar leases and fuel, rupee fares"),
               (S, 2, "BPCL HINDPETRO IOC", "Buys crude in dollars"),
               (S, 1, "DIXON VOLTAS BLUESTARCO", "Imported components")],
    "us_rates": [(S, 2, "TCS INFY HCLTECH WIPRO TECHM LTM PERSISTENT COFORGE MPHASIS", "US clients cut tech spending when rates rise"),
                 (S, 1, "HDFCBANK ICICIBANK", "Large foreign holdings: money leaves when US yields rise"),
                 (S, 1, "HINDALCO TATASTEEL", "Stronger dollar and slower growth weigh on metals")],
    "in_rates": [(S, 2, "SBIN CANBK PNB BANKBARODA UNIONBANK INDIANB BANKINDIA", "Bond book loses value when yields rise"),
                 (S, 2, "BAJFINANCE CHOLAFIN SHRIRAMFIN LICHSGFIN PNBHOUSING LTF", "Funding cost rises faster than loan rates"),
                 (S, 2, "RECLTD PFC IRFC HUDCO IREDA", "Market-funded lender"),
                 (S, 2, "DLF GODREJPROP LODHA OBEROIRLTY PRESTIGE PHOENIXLTD", "Home loan rates and project debt")],
    "credit": [(S, 3, "BANDHANBNK RBLBANK", "High microfinance / unsecured share"),
               (S, 2, "IDFCFIRSTB AUBANK INDUSINDBK LTF SBICARD", "Meaningful unsecured or small-ticket loans"),
               (S, 1, "BAJFINANCE CHOLAFIN", "Consumer and small-business loans")],
    "enso": _RURAL + [(L, 2, "VOLTAS BLUESTARCO AMBER", "A hotter summer lifts AC sales"),
                      (L, 1, "NTPC TATAPOWER", "Higher power demand in heat")],
    "rain": _RURAL,
    "foodoil": [(S, 3, "GODREJCP", "Palm-based soap raw material"), (S, 2, "HINDUNILVR BRITANNIA", "Edible oil is a key input"),
                (S, 1, "DABUR NESTLEIND", "Edible oil input"), (L, 2, "PATANJALI", "Sells edible oil: inventory gains")],
    "grain": [(S, 3, "BRITANNIA", "Flour is its main input"), (S, 1, "NESTLEIND JUBLFOOD", "Wheat-based products")],
    "freight": [(S, 1, "ADANIPORTS CONCOR", "Disrupted trade volumes"), (S, 1, "BAJAJ-AUTO BHARATFORG", "Export freight cost and delays"),
                (S, 1, "UPL SRF PIIND", "Export freight cost and delays")],
    "copper": [(L, 3, "HINDCOPPER", "Mines copper"), (L, 1, "HINDALCO VEDL", "Part of the business"),
               (S, 2, "POLYCAB KEI HAVELLS", "Copper is the main wire and cable input"),
               (S, 1, "CROMPTON VOLTAS BLUESTARCO", "Copper in motors and coils")],
    "alum": [(L, 3, "HINDALCO NATIONALUM", "Sells aluminium")],
    "iron": [(L, 3, "NMDC", "Sells iron ore"), (L, 2, "TATASTEEL SAIL", "Own iron ore mines; steel prices usually move along"),
             (L, 1, "JSWSTEEL JINDALSTEL", "Steel prices usually move along, but ore is partly bought")],
    "gold": [(L, 3, "MUTHOOTFIN MANAPPURAM", "Gold loans: higher collateral value and loan size"),
             (S, 1, "TITAN KALYANKJIL", "High prices cut jewellery volumes")],
    "silver": [(L, 3, "HINDZINC", "Large silver producer"), (L, 1, "VEDL", "Owns most of Hindustan Zinc")],
    "war": [(L, 2, "HAL BEL BDL MAZDOCK COCHINSHIP SOLARINDS", "Defence orders and sentiment"), (S, 1, "INDIGO", "Airspace closures and fuel")],
    "tariff": [],
}

# news: Google News search, then words that say "rising" / "falling" (title only)
NEWS = {
    "crude": ('crude oil OR Brent OR OPEC OR "Strait of Hormuz"', r"\bcrude\b|\bbrent\b|\bopec\b|hormuz|(?<!edible )(?<!palm )(?<!cooking )\boil\b"),
    "usdinr": ('rupee dollar', r"rupee"),
    "us_rates": ('"Federal Reserve" OR FOMC OR "Fed rate" OR "Treasury yields"', r"\bfed\b|federal reserve|fomc|treasury yield"),
    "in_rates": ('RBI "repo rate" OR "bond yields" India OR "RBI MPC"', r"repo|g-?sec|bond yield|\bmpc\b|rate (cut|hike)"),
    "credit": ('India microfinance stress OR "bad loans" OR "gross NPA" OR "unsecured loans" OR "loan defaults"',
               r"npa|bad loan|microfinance|\bmfi|unsecured|default|delinquen|slippage|asset quality|write-?off"),
    "enso": ('"El Nino" OR "La Nina" India monsoon', r"el ni|la ni"),
    "rain": ('monsoon rainfall IMD deficit OR sowing OR kharif OR rabi', r"monsoon|rainfall|sowing|kharif|rabi|\bimd\b|crop"),
    "foodoil": ('"edible oil" OR "palm oil" prices', r"edible oil|palm oil|soy(bean)? oil|sunflower oil"),
    "grain": ('wheat OR rice prices India OR "food inflation"', r"\bwheat\b|\brice\b|\bgrains?\b|food (price|inflation)"),
    "freight": ('"freight rates" OR "Red Sea" shipping OR "Suez Canal" OR "container rates"', r"freight|red sea|suez|shipping|tanker|container|houthi"),
    "copper": ('copper price', r"\bcopper\b"), "alum": ('aluminium price', r"alumin"),
    "iron": ('"iron ore" OR "steel prices"', r"iron ore|\bsteel\b"),
    "gold": ('gold price', r"\bgold\b"), "silver": ('silver price', r"silver"),
    "war": ('war OR airstrikes OR missile Iran OR Israel OR Ukraine OR Taiwan OR Pakistan', r"\bwar\b(?! on)|airstrike|missile|\battacks?\b|ceasefire|\btroops\b"),
    "tariff": ('US tariff India exports', r"tariff"),
}
_UP = r"\b(rise|rises|rising|rose|jump\w*|surg\w*|soar\w*|climb\w*|gain\w*|rall\w*|spike\w*|higher|up|record high|hike\w*|hawkish|supply (fear|concern|risk|cut)\w*)\b"
_DN = r"\b(fall|falls|falling|fell|drop\w*|slid\w*|slip\w*|tumbl\w*|plung\w*|sink\w*|sank|ease\w*|easing|lower|down|cut|cuts|dovish|declin\w*)\b"
# prices: "rate hike fears drag gold" is about gold falling, so rate words do not count as up / down here
_PUP = _UP.replace("|hike\\w*|hawkish", "")
_PDN = _DN.replace("|cut|cuts|dovish", "").replace(r"\b(", r"\b(weigh\w*|pressure|drag\w*|loss\w*|worst|slump\w*|")
TONE = {k: (_PUP, _PDN) for k in NEWS}
TONE["us_rates"] = TONE["in_rates"] = (r"\bhikes?\b|hawkish|yields? (rise|jump|climb|surge|up|hit)\w*|higher for longer", r"\bcuts?\b|dovish|eas(e|es|ing)\b|yields? (fall|drop|slip|ease|down)\w*")
TONE["usdinr"] = (_DN + r"|record low|weak\w*|all-time low|depreciat\w*|pressure", _UP.replace("|record high", "") + r"|strength\w*|recover\w*|appreciat\w*")
TONE["credit"] = (r"stress|rise|rising|jump\w*|surge\w*|worsen\w*|concern\w*|warn\w*|spike\w*|higher|default\w*", r"improv\w*|ease\w*|easing|fall\w*|decline\w*|lower|recover\w*|low\b")
TONE["enso"] = (r"el ni", r"la ni")
TONE["rain"] = (r"deficit|deficient|below[- ]normal|dry|weak|drought|lag\w*|delay\w*|damage\w*|heatwave", r"above[- ]normal|surplus|good|normal|ahead|record (crop|output|sowing)|higher")
TONE["freight"] = (_UP + r"|disrupt\w*|attack\w*|houthi\w*|reroute\w*|divert\w*|mines?\b|blockade\w*", _DN + r"|resume\w*|reopen\w*|return\w*|normali[sz]\w*")
TONE["war"] = (r"attack\w*|strikes?\b|missile\w*|war\b|invasion|escalat\w*|offensive", r"ceasefire|truce|peace|talks|de-?escalat\w*|withdraw\w*")


def links(symbols) -> tuple[dict, list]:
    """{driver: {symbol: (sign +1 long / -1 short when rising, strength, reason)}} for current F&O stocks; names left out."""
    ok, out, missing = set(symbols), {}, set()
    for d, rows in MAP.items():
        out[d] = {}
        for side, w, syms, why in rows:
            for s in syms.split():
                if s in ok:
                    out[d][s] = (1 if side == L else -1, w, why)
                else:
                    missing.add(s)
    return out, sorted(missing)
