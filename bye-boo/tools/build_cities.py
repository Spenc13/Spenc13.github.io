"""Build byeboo/web/cities.js from Census 2023 population estimates + 2023 Gazetteer coordinates.

Usage: python tools/build_cities.py <folder with sub-est2023.csv saved as pop.csv and 2023_Gaz_place_national.txt> byeboo/web/cities.js
Downloads: https://www2.census.gov/programs-surveys/popest/datasets/2020-2023/cities/totals/sub-est2023.csv
           https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2023_Gazetteer/2023_Gaz_place_national.zip
"""
import csv, json, re, sys
D = sys.argv[1]; OUT = sys.argv[2]
coords = {}
with open(f"{D}/2023_Gaz_place_national.txt", encoding="latin-1") as f:
    r = csv.reader(f, delimiter="\t"); next(r)
    for row in r:
        coords[row[1]] = (float(row[10]), float(row[11].strip()))
EAST = {"CT","DE","DC","GA","ME","MD","MA","NH","NJ","NY","NC","OH","PA","RI","SC","VT","VA","WV"}
CENT = {"AL","AR","IL","IA","LA","MN","MS","MO","OK","WI"}
MTN = {"AZ","CO","MT","NM","UT","WY"}
PAC = {"CA","NV","WA"}
ABBR = {}
def tz(st, lat, lon):
    if st in EAST: return "E"
    if st in CENT: return "C"
    if st in MTN: return "M"
    if st in PAC: return "P"
    # states split between zones (approximate boundaries by coordinates)
    if st == "FL": return "C" if lon < -85.0 else "E"
    if st == "TN": return "E" if lon > -85.6 else "C"
    if st == "KY": return "E" if lon > -86.0 else "C"
    if st == "IN": return "C" if lon < -86.9 else "E"
    if st == "MI": return "C" if (lon < -87.6 and lat > 45.0) else "E"
    if st == "TX": return "M" if lon < -104.9 else "C"
    if st == "KS": return "M" if lon < -101.5 else "C"
    if st == "NE": return "M" if lon < -101.0 else "C"
    if st == "SD": return "M" if lon < -100.6 else "C"
    if st == "ND": return "M" if (lon < -101.3 and lat < 47.6) else "C"
    if st == "ID": return "P" if lat > 45.5 else "M"
    if st == "OR": return "M" if (lon < -117.2 and lat < 44.5) else "P"
    return None  # AK, HI, territories: left out
def clean(name):
    name = name.replace(" (balance)", "")
    m = re.search(r"\(([^)]+)\)", name)
    if m:  # "San Buenaventura (Ventura)" -> the common name
        name = m.group(1)
    name = name.split(",")[0]
    if re.search(r"government|urban county|metro|County", name):
        name = re.split(r"[-/]", name)[0]
    name = re.sub(r"\s+(city|town|village|borough|municipality|township|plantation|CDP|corporation)$", "", name)
    name = re.sub(r"\s+(city|town|village)$", "", name)
    if name == "Boise City": name = "Boise"
    return name.strip()
STATE_ABBR = {}
with open(f"{D}/2023_Gaz_place_national.txt", encoding="latin-1") as f:
    r = csv.reader(f, delimiter="\t"); next(r)
    for row in r: STATE_ABBR[row[1][:2]] = row[0]
out, seen = [], set()
with open(f"{D}/pop.csv", encoding="latin-1") as f:
    for row in csv.DictReader(f):
        if row["SUMLEV"] != "162": continue
        pop = int(row["POPESTIMATE2023"])
        if pop < 5000: continue
        geoid = row["STATE"] + row["PLACE"]
        st = STATE_ABBR.get(row["STATE"])
        if not st or geoid not in coords: continue
        lat, lon = coords[geoid]
        z = tz(st, lat, lon)
        if not z: continue
        name = clean(row["NAME"])
        key = (name, st)
        if key in seen: continue
        seen.add(key)
        out.append([name, st, pop, z])
out.sort(key=lambda x: -x[2])
js = ("/* US cities and towns (5,000+ people) for the random-city picker.\n"
      "   Source: U.S. Census Bureau 2023 population estimates and 2023 Gazetteer (public domain).\n"
      "   Time zone is by state; for states split between zones it is approximated from the town's coordinates.\n"
      "   Row: [name, state, population, zone E|C|M|P] */\n"
      "window.BYEBOO_CITIES=" + json.dumps(out, separators=(",", ":")) + ";\n")
open(OUT, "w").write(js)
import collections
print(len(out), "places;", collections.Counter(z for *_, z in out))
size = lambda p: "large" if p >= 200000 else "medium" if p >= 50000 else "small"
print(collections.Counter((size(p), z) for _, _, p, z in out))
for want in [("Charlotte","NC"),("Nashville","TN"),("Louisville","KY"),("Chattanooga","TN"),("Memphis","TN"),("Pensacola","FL"),("Tallahassee","FL"),("El Paso","TX"),("Boise","ID"),("Gary","IN"),("Athens","GA"),("Augusta","GA"),("Lexington","KY"),("Macon","GA")]:
    print(want, [x for x in out if (x[0], x[1]) == want][:1])
