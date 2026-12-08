/* Fictional sample data (".example" domains, 555 numbers). Used for the Sample workspace
   and whenever the local Bye Boo server isn't running. */
window.BYEBOO_SAMPLE = (function () {
  const COLUMNS = ["Business name","Trade","City/State","Domain","Owner name","Owner source page",
    "Phones (page order)","Likely Hibu tracking number","Shared phone flags","Hibu signals matched",
    "Hibu confidence","Yellow Book USA ads","YB ad count","YB last shown","Ads check status",
    "Google reviews","Review source","Review flag","Traffic estimate","Traffic band","Traffic source",
    "Traffic confidence","Price band","Price confidence","Price rule / notes","Hibu since (Wayback)",
    "Hibu <= 18 months","Site age notes","Gatekeeper","Outdated SEO notes","Scan date","Duplicate / merge notes"];
  const SIG3 = "image_host(home), static_host(home), budurl_footer(home)";
  const SIG4 = SIG3 + ", hibu_paths(home), phrase_heres_what(home, weak)";
  // name, trade, city, domain, owner, n, conf, ads(count), reviews, traffic, since, call, note, merged
  const base = [
    ["Copper Finch Roofing","Roofing","Charlotte, NC","copperfinch.example","Mara Ellis",1,"high",1,48,"low","2025-09-14","Callback","Try again after the morning crew meeting."],
    ["Cedarline Plumbing","Plumbing","Concord, NC","cedarline.example","Eli Foster",2,"high",0,63,"low","2025-11-02","Not called","", true],
    ["Blue Ridge Air","HVAC","Matthews, NC","blueridgeair.example","Nora Ash",3,"high",3,112,"medium","2024-03-21","No answer",""],
    ["Canopy & Crown Tree","Tree service","Rock Hill, SC","canopycrown.example","Jules Hayes",4,"high",0,29,"low","2025-06-30","Not called",""],
    ["Fieldstone Electric","Electrical","Gastonia, NC","fieldstone.example","Remy Clark",5,"medium",2,74,"low","2025-12-09","Not called",""],
    ["Slatebird Roofing","Roofing","Huntersville, NC","slatebird.example","Alex Blair",6,"medium",0,171,"moderate","2023-08-15","Not interested",""],
    ["Juniper Pipe Works","Plumbing","Fort Mill, SC","juniperpipe.example","Sam Reed",7,"medium",0,38,"low","2025-04-11","Callback","Owner asked for a call Thursday."],
    ["Piedmont Climate Co.","HVAC","Charlotte, NC","piedmontclimate.example","Casey Lin",8,"high",2,95,"medium","2024-10-02","Won",""],
    ["Tall Pines Arborists","Tree service","Monroe, NC","tallpines.example","Ira Ross",9,"high",0,22,"low","2025-08-19","Not called",""],
    ["Ridgeway Exteriors","Roofing","Greenville, SC","ridgewayexteriors.example","Cory Hunt",10,"medium",2,133,"low","2025-02-27","Not called",""],
    ["Brightwire Services","Electrical","Spartanburg, SC","brightwire.example","",11,"low",0,"","moderate","","Not called",""],
    ["Mossy Oak Plumbing","Plumbing","Salisbury, NC","mossyoak.example","Dana Pike",12,"medium",0,57,"low","2024-01-08","Not called",""],
  ];
  const pend = [
    ["Pine & Peak Roofing","Roofing","Charlotte, NC","pinepeak.example","Robin Hale",13,"high",1,41,"low","2025-10-05"],
    ["Ember Circuit Co.","Electrical","Charlotte, NC","embercircuit.example","Taylor Wynn",15,"medium",-1,66,"low",""],
    ["Copper Finch Exteriors","Roofing","Charlotte, NC","copperfinch.example","Mara Ellis",1,"high",0,48,"low","2025-09-14"],
  ];
  const today = "2026-12-07";
  function months(since) {
    if (!since) return null;
    const a = new Date(since), b = new Date(today);
    return (b.getFullYear() - a.getFullYear()) * 12 + b.getMonth() - a.getMonth();
  }
  function row(b, pending) {
    const [name, trade, city, domain, owner, n, conf, ads, reviews, traffic, since, call, note, merged] = b;
    const ph = `(704) 555-01${String(n).padStart(2, "0")}`;
    const ph2 = n % 3 === 0 ? ` | (704) 555-02${String(n).padStart(2, "0")}` : "";
    const m = months(since);
    const adsYes = ads > 0, adsUnknown = ads < 0;
    let band = "unassigned", rule = "no rule fits: Hibu start date unknown", pconf = "";
    if (adsYes) { band = "Over $1,500/mo"; rule = "Hibu + YB ads + (>1 footprint or multi-page) | evidence: Yellow Book ads present; 4 Hibu footprints"; pconf = "medium"; }
    else if (m !== null && m < 18) { band = "$500-$1,500/mo"; rule = `Hibu + YB ads, or site <18 months old | evidence: on Hibu ~${m} mo (<18)`; pconf = "low"; }
    else if (m !== null && !adsUnknown) { band = "Under $500/mo"; rule = `Hibu, no YB ads, site >18 months old | evidence: no Yellow Book ads; on Hibu ~${m} mo (>=18)`; pconf = "medium"; }
    const c = {
      "Business name": name, "Trade": trade, "City/State": city, "Domain": domain, "Owner name": owner,
      "Owner source page": owner ? `https://${domain}/about` : "",
      "Phones (page order)": ph + ph2, "Likely Hibu tracking number": ph,
      "Shared phone flags": "", "Hibu signals matched": conf === "low" ? "image_host(home)" : (n % 2 ? SIG4 : SIG3),
      "Hibu confidence": conf, "Yellow Book USA ads": adsUnknown ? "" : (adsYes ? "yes" : "no"),
      "YB ad count": adsUnknown ? "" : String(Math.max(ads, 0)), "YB last shown": adsYes ? "2026-12-06" : "",
      "Ads check status": adsUnknown ? "blocked (Google showed a CAPTCHA)" : "ok",
      "Google reviews": reviews === "" ? "" : String(reviews),
      "Review source": reviews === "" ? "" : `Google Places API (website match: ${name})`,
      "Review flag": reviews === "" ? "no Places match" : (reviews > 150 ? "over 150 reviews" : ""),
      "Traffic estimate": traffic === "moderate" ? "moderate — few weak-site signals" : (n % 2 ? `${40 + n * 9}/mo est. organic visits (${n * 3} ranking keywords)` : "low — only 7 pages in sitemap; no blog; no LocalBusiness schema"),
      "Traffic band": traffic, "Traffic source": traffic === "moderate" || n % 2 === 0 ? "public-signal estimate" : "DataForSEO",
      "Traffic confidence": traffic === "moderate" || n % 2 === 0 ? "low" : "medium",
      "Price band": conf === "low" ? "" : band, "Price confidence": conf === "low" ? "" : pconf,
      "Price rule / notes": conf === "low" ? "not a Hibu match" : rule,
      "Hibu since (Wayback)": since, "Hibu <= 18 months": m === null ? "unknown" : (m <= 18 ? "yes" : "no"),
      "Site age notes": since ? `Hibu start between ${since.slice(0, 4)}-0${(n % 8) + 1}-01 and ${since} (Wayback); copyright 2026` : "Wayback lookup failed",
      "Gatekeeper": n % 4 === 0 ? "unclear" : "likely owner-operated: owner-operated/family-owned language; owner named on site",
      "Outdated SEO notes": ["no meta description; 3 H1 tags; no blog/news section linked",
        "schema present but no LocalBusiness type (WebSite); 6/14 images missing alt text",
        "no schema.org JSON-LD; title too long (78 chars); no blog/news section linked"][n % 3],
      "Scan date": pending ? today : `2026-12-0${(n % 6) + 1}`,
      "Duplicate / merge notes": merged ? "MERGED: Cedarline Plumbing & Drain (cedarlinedrain.example) - shared phone 7045550102 [2026-12-05]" : "",
    };
    return { id: domain, cells: c, merged: !!merged, call_status: call || "Not called", notes: note || "",
      hot: ["high", "medium"].includes(conf) && traffic === "low", ads: adsYes, final_url: `https://${domain}/` };
  }
  return {
    columns: COLUMNS,
    leads: base.map((b) => row(b, false)),
    pending: pend.map((b) => row(b, true)),
    settings: { TRAFFIC_LOW_MAX: 200, TRAFFIC_MEDIUM_MAX: 1000, REVIEW_MAX: 150, HIBU_TENURE_MAX_MONTHS: 18, ADS_DELAY_MIN: 5, ADS_DELAY_MAX: 10 },
    connections: {
      dataforseo: { label: "DataForSEO", what: "Traffic estimates", configured: false, status: "Not connected" },
      places: { label: "Google Places", what: "Discovery and review counts", configured: false, status: "Not connected" },
      sheet: { label: "Google Sheet", what: "Leads, Hot Leads, Ads Running tabs", configured: false, status: "Not connected" },
    },
    scan: { running: false, lines: [], blocked: "Ad check blocked on embercircuit.example. Affected records keep an unknown ad result.", started: "", finished: "" },
    today: "Dec 7, 2026",
  };
})();
