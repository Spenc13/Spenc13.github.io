/* Bye Boo interface. Talks to the local server (py -m byeboo ui); falls back to sample data. */
(function () {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ---------------- icons ---------------- */
  const ICONS = {
    table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/>',
    flame: '<path d="M12 21c-4 0-7-2.7-7-6.5 0-3 2-5 3.5-6.5.3 1.6 1.2 2.8 2.5 3.3C11 8 12.5 5 15 3c-.3 2.6.7 4.5 2 6 1.2 1.4 2 3 2 5 0 4-3 7-7 7z"/><path d="M12 21c-1.7 0-3-1.2-3-3 0-1.6 1.3-2.6 2-4 .9 1.4 4 2.3 4 4 0 1.8-1.3 3-3 3z"/>',
    megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h3l6 4V6L7 10H4a1 1 0 0 0-1 1z"/><path d="M16.5 8.5a5 5 0 0 1 0 7M7 14l1.5 5h2.5l-1-5"/>',
    check: '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M8.5 12.2l2.4 2.3 4.6-4.8"/>',
    scan: '<path d="M4 8V6a2 2 0 0 1 2-2h2M16 4h2a2 2 0 0 1 2 2v2M20 16v2a2 2 0 0 1-2 2h-2M8 20H6a2 2 0 0 1-2-2v-2M4 12h16"/>',
    sliders: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8M4 12h4M12 12h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/><circle cx="10" cy="12" r="2"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    chev: '<path d="M9 6l6 6-6 6"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4"/>',
    columns: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/>',
    download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    upload: '<path d="M12 16V5M7 10l5-5 5 5M5 20h14"/>',
    filter: '<path d="M4 5h16l-6 7.5V19l-4-1.5v-5z"/>',
    phone: '<path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
    play: '<path d="M7 5l12 7-12 7z"/>',
    trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    pin: '<path d="M12 21s-6-5.5-6-11a6 6 0 0 1 12 0c0 5.5-6 11-6 11z"/><circle cx="12" cy="10" r="2"/>',
    tick: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  };
  const icon = (n) => `<svg viewBox="0 0 24 24">${ICONS[n] || ""}</svg>`;
  const paintIcons = (root = document) => $$("i[data-icon]", root).forEach((i) => { if (!i.firstChild) i.innerHTML = icon(i.dataset.icon); });

  /* ---------------- state ---------------- */
  const S = {
    mode: "sample", liveAvailable: false, data: null, page: "leads",
    search: "", filters: {}, sort: { col: null, dir: 1 }, selected: new Set(),
    hidden: new Set(JSON.parse(localStorage.getItem("byeboo.hiddenCols") || "[]")),
    poll: null,
  };
  const FROZEN = ["Business name", "Trade", "City/State", "Domain", "Owner name"];
  const WIDTHS = { "Business name": 230, "Trade": 112, "City/State": 136, "Domain": 196, "Owner name": 122 };
  const CALL_STATES = ["Not called", "No answer", "Callback", "Not interested", "Won"];
  const PAGES = {
    leads: { crumb: "Leads", title: "Daily call list", sub: "Review Hibu prospects and track your next call.", table: "Master leads", rows: (d) => d.leads },
    hot: { crumb: "Hot Leads", title: "Hot leads", sub: "High or medium Hibu confidence with low estimated traffic.", table: "Priority leads", rows: (d) => d.leads.filter((r) => r.hot),
      front: ["Hibu confidence", "Traffic band", "Traffic estimate", "Google reviews", "Yellow Book USA ads"] },
    ads: { crumb: "Ads Running", title: "Ads running", sub: "Businesses running or that have run Google ads: Yellow Book USA ads or their own.", table: "Advertisers", rows: (d) => d.leads.filter((r) => r.ads),
      front: ["Yellow Book USA ads", "YB ad count", "YB last shown", "Own ads (any advertiser)", "Own ad count", "Own ads last shown"] },
    review: { crumb: "Scan Review", title: "Scan review", sub: "Approve scan results to add them to your master leads.", table: "Pending approval", rows: (d) => d.pending, review: true,
      front: ["Hibu confidence", "Hibu signals matched", "Yellow Book USA ads", "Google reviews", "Traffic band"] },
    scan: { crumb: "Run Scan" }, settings: { crumb: "Settings" },
  };

  /* ---------------- data access ---------------- */
  const sampleCalls = () => JSON.parse(localStorage.getItem("byeboo.sampleCalls") || "{}");
  function loadSample() {
    const d = JSON.parse(JSON.stringify(window.BYEBOO_SAMPLE));
    const calls = sampleCalls();
    d.leads.forEach((r) => { if (calls[r.id]) Object.assign(r, calls[r.id]); });
    const gone = JSON.parse(localStorage.getItem("byeboo.sampleReviewed") || "[]");
    d.pending = d.pending.filter((r) => !gone.includes(r.id));
    const added = JSON.parse(localStorage.getItem("byeboo.sampleApproved") || "[]");
    added.forEach((r) => { if (!d.leads.some((l) => l.id === r.id)) d.leads.unshift(r); else mergeSample(d, r); });
    return d;
  }
  function mergeSample(d, r) {
    const old = d.leads.find((l) => l.id === r.id);
    if (old.cells["Business name"] !== r.cells["Business name"]) {
      old.merged = true;
      old.cells["Business name"] = old.cells["Business name"].includes(r.cells["Business name"]) ? old.cells["Business name"] : old.cells["Business name"] + " / " + r.cells["Business name"];
      old.cells["Duplicate / merge notes"] = `MERGED: ${r.cells["Business name"]} (${r.id}) - same domain [${r.cells["Scan date"]}]`;
    }
  }
  async function api(path, body) {
    const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const r = await fetch(path, opt);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }
  async function refresh() {
    if (S.mode === "live") {
      try {
        S.data = await api("/api/state");
        if (S.data.scan && S.data.scan.running && !S.polling) pollScan();   // e.g. page reloaded mid-scan
      }
      catch (e) { toast("Lost connection to the Bye Boo server. Showing sample data."); S.mode = "sample"; S.data = loadSample(); }
    } else S.data = loadSample();
    render();
  }

  /* ---------------- helpers ---------------- */
  const PALETTE = [["#efe6f3", "#6d4a86"], ["#e3f1ea", "#3c7a5a"], ["#fde6df", "#c0533b"], ["#e6edf6", "#46648a"], ["#fdefd8", "#a06a12"], ["#f0e4ec", "#8a3d6c"]];
  function avatar(name) {
    const words = String(name || "?").replace(/[^A-Za-z0-9& ]/g, " ").split(/\s+/).filter(Boolean);
    const ini = ((words[0] || "?")[0] + ((words[1] || "")[0] || "")).toUpperCase();
    let h = 0; for (const c of String(name)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    const [bg, fg] = PALETTE[h % PALETTE.length];
    return `<span class="av" style="background:${bg};color:${fg}">${esc(ini)}</span>`;
  }
  const tel = (p) => `<a href="tel:${esc(p.replace(/[^\d+]/g, ""))}" onclick="event.stopPropagation()">${esc(p)}</a>`;
  const stateOf = (r) => (r.cells["City/State"].match(/,\s*([A-Z]{2})$/) || [])[1] || "";
  const reviewMax = () => Number(S.data.settings.REVIEW_MAX || 150);
  function toast(msg, ms = 3800) {
    const t = $("#toast"); t.textContent = msg; t.classList.add("on");
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), ms);
  }
  function badge(v, kind = "") {
    if (!v) return '<span class="muted">—</span>';
    const k = kind === "traffic" ? (v === "low" ? "low-traffic" : v === "high" ? "high-traffic" : v) : v.toLowerCase();
    return `<span class="badge b-${esc(k)}">${esc(v)}</span>`;
  }

  /* ---------------- columns ---------------- */
  function columnOrder(page) {
    const all = S.data.columns.filter((c) => !FROZEN.includes(c));
    const extra = PAGES[page].review ? [] : ["Call status", "Notes"];
    const front = (PAGES[page].front || []).filter((c) => all.includes(c));
    const rest = all.filter((c) => !front.includes(c));
    return { frozen: FROZEN, scroll: [...extra, ...front, ...rest] };
  }
  function cell(r, col) {
    const v = r.cells[col] ?? "";
    switch (col) {
      case "Business name": return `<div class="biz">${avatar(v)}<span>${esc(v)}</span></div>`;
      case "Domain": {
        const first = v.split(" / ")[0];
        return `<a href="https://${esc(first)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc(v)}</a>`;
      }
      case "Owner source page": return v ? `<a href="${esc(v)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc(v)}</a>` : "";
      case "Phones (page order)": return v.split("|").map((p) => p.trim()).filter(Boolean).map(tel).join(", ");
      case "Likely Hibu tracking number": return v ? tel(v) : "";
      case "Hibu confidence": return badge(v);
      case "Own ads (any advertiser)":
      case "Yellow Book USA ads": return v ? badge(v === "yes" ? "Yes" : "No") : '<span class="muted">unknown</span>';
      case "Traffic band": return badge(v, "traffic");
      case "Call status":
        return `<select class="callsel" data-id="${esc(r.id)}" data-v="${esc(r.call_status)}" onclick="event.stopPropagation()">${CALL_STATES.map((s) => `<option${s === r.call_status ? " selected" : ""}>${s}</option>`).join("")}</select>`;
      case "Notes":
        return `<span class="note ${r.notes ? "" : "empty"}" data-note="${esc(r.id)}" title="${esc(r.notes)}">${r.notes ? esc(r.notes) : "Add a note"}</span>`;
      default: return esc(v);
    }
  }
  const sortVal = (r, col) => {
    const v = col === "Call status" ? r.call_status : col === "Notes" ? r.notes : (r.cells[col] ?? "");
    const n = parseFloat(String(v).replace(/[^\d.\-]/g, ""));
    return /^[\d\s.,+\-()$/a-z]*$/i.test(String(v)) && !isNaN(n) && /^\s*[\d$(]/.test(String(v)) ? n : String(v).toLowerCase();
  };

  /* ---------------- filtering ---------------- */
  function applyFilters(rows) {
    const f = S.filters, q = S.search.trim().toLowerCase();
    return rows.filter((r) => {
      if (f.trade && r.cells.Trade !== f.trade) return false;
      if (f.state && stateOf(r) !== f.state) return false;
      if (f.conf && r.cells["Hibu confidence"] !== f.conf) return false;
      if (f.ads) {
        const a = r.cells["Yellow Book USA ads"];
        if (f.ads === "unknown" ? a : a !== f.ads) return false;
      }
      if (f.reviews) {
        const n = r.cells["Google reviews"];
        if (f.reviews === "unknown" && n !== "") return false;
        if (f.reviews === "under" && (n === "" || Number(n) > reviewMax())) return false;
        if (f.reviews === "over" && (n === "" || Number(n) <= reviewMax())) return false;
      }
      if (f.traffic && r.cells["Traffic band"] !== f.traffic) return false;
      if (f.call && r.call_status !== f.call) return false;
      if (q && !(Object.values(r.cells).join(" ") + " " + r.notes).toLowerCase().includes(q)) return false;
      return true;
    });
  }
  function filterBar(rows, review) {
    const uniq = (fn) => [...new Set(rows.map(fn).filter(Boolean))].sort();
    const sel = (key, label, opts) => `<select data-filter="${key}" class="${S.filters[key] ? "on" : ""}"><option value="">${label}</option>${opts.map(([v, t]) => `<option value="${esc(v)}"${S.filters[key] === v ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
    const any = Object.values(S.filters).some(Boolean);
    return `<div class="filters"><label>${icon("sliders")}Filters</label>
      ${sel("trade", "Trade", uniq((r) => r.cells.Trade).map((v) => [v, v]))}
      ${sel("state", "State", uniq(stateOf).map((v) => [v, v]))}
      ${sel("conf", "Hibu confidence", ["high", "medium", "low"].map((v) => [v, v[0].toUpperCase() + v.slice(1)]))}
      ${sel("ads", "Ads yes/no", [["yes", "Ads: yes"], ["no", "Ads: no"], ["unknown", "Ads: unknown"]])}
      ${sel("reviews", "Reviews", [["under", `≤ ${reviewMax()} reviews`], ["over", `> ${reviewMax()} reviews`], ["unknown", "No Places match"]])}
      ${sel("traffic", "Traffic band", ["low", "moderate", "medium", "high"].map((v) => [v, v[0].toUpperCase() + v.slice(1)]))}
      ${review ? "" : sel("call", "Call status", CALL_STATES.map((v) => [v, v]))}
      ${any ? '<button class="linkbtn" data-act="clear-filters">Clear</button>' : ""}</div>`;
  }

  /* ---------------- render ---------------- */
  function render() {
    const d = S.data;
    $("#today").textContent = d.today || "";
    const badgeEl = $("#dataBadge");
    badgeEl.textContent = S.mode === "live" ? "Live data" : "Sample data";
    badgeEl.classList.toggle("live", S.mode === "live");
    $("#workspace").value = S.mode;
    $("#wsLabel").textContent = S.mode === "live" ? "Personal workspace" : "Sample workspace";
    const counts = { leads: d.leads.length, hot: d.leads.filter((r) => r.hot).length, ads: d.leads.filter((r) => r.ads).length, review: d.pending.length };
    $$("[data-count]").forEach((b) => (b.textContent = counts[b.dataset.count]));
    $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === S.page));
    $("#crumbPage").textContent = PAGES[S.page].crumb;
    const c = $("#content");
    c.classList.toggle("table-page", !!PAGES[S.page].rows);
    if (PAGES[S.page].rows) c.innerHTML = tablePage(counts);
    else if (S.page === "scan") c.innerHTML = scanPage();
    else c.innerHTML = settingsPage();
    paintIcons(c);
    if (S.page === "scan") { const lg = $(".log"); if (lg) lg.scrollTop = lg.scrollHeight; }
  }

  function stats(counts) {
    const cb = S.data.leads.filter((r) => r.call_status === "Callback").length;
    const s = (ico, cls, n, label, go, extra = "") => `<div class="stat" data-go="${go}" ${extra}><span class="ico ${cls}">${icon(ico)}</span><div><b>${n}</b><span>${label}</span></div></div>`;
    return `<div class="stats">${s("table", "purple", counts.leads, "Master leads", "leads")}${s("flame", "coral", counts.hot, "Hot leads", "hot")}
      ${s("megaphone", "green", counts.ads, "Running ads", "ads")}${s("phone", "amber", cb, "Callbacks", "leads", 'data-callfilter="Callback"')}</div>`;
  }

  function tablePage(counts) {
    const P = PAGES[S.page], d = S.data;
    const all = P.rows(d);
    let rows = applyFilters(all);
    if (S.sort.col) rows = [...rows].sort((a, b) => { const x = sortVal(a, S.sort.col), y = sortVal(b, S.sort.col); return (x > y ? 1 : x < y ? -1 : 0) * S.sort.dir; });
    const { frozen, scroll } = columnOrder(S.page);
    const visible = scroll.filter((c) => !S.hidden.has(c));
    const review = !!P.review;
    let left = review ? 40 : 0;
    const head = [];
    if (review) head.push(`<th class="frozen" style="left:0;width:40px;min-width:40px"></th>`);
    frozen.forEach((col, i) => {
      const w = WIDTHS[col];
      head.push(`<th class="frozen ${i === frozen.length - 1 ? "last-frozen" : ""} ${S.sort.col === col ? "sorted" : ""}" data-sort="${esc(col)}" style="left:${left}px;width:${w}px;min-width:${w}px;max-width:${w}px"><div class="th">${esc(col.replace("Owner name", "Owner Name").replace("Business name", "Business Name"))}${icon("filter")}</div></th>`);
      left += w;
    });
    visible.forEach((col) => head.push(`<th data-sort="${esc(col)}" class="${S.sort.col === col ? "sorted" : ""}"><div class="th">${esc(col)}${icon("filter")}</div></th>`));
    const body = rows.map((r) => {
      let l = review ? 40 : 0;
      const tds = [];
      if (review) tds.push(`<td class="frozen" style="left:0;width:40px"><input type="checkbox" class="cb rowcb" data-id="${esc(r.id)}" ${S.selected.has(r.id) ? "checked" : ""} onclick="event.stopPropagation()"></td>`);
      frozen.forEach((col, i) => {
        const w = WIDTHS[col];
        tds.push(`<td class="frozen ${i === frozen.length - 1 ? "last-frozen" : ""}" style="left:${l}px;width:${w}px;min-width:${w}px;max-width:${w}px" title="${esc(r.cells[col])}">${cell(r, col)}</td>`);
        l += w;
      });
      visible.forEach((col) => tds.push(`<td title="${esc(col === "Notes" ? r.notes : r.cells[col] || "")}">${cell(r, col)}</td>`));
      return `<tr data-id="${esc(r.id)}" class="${r.merged ? "merged" : ""}">${tds.join("")}</tr>`;
    }).join("");
    const blocked = (S.page === "review" && (S.data.scan.blocked || d.pending.some((r) => /blocked|skipped/.test(r.cells["Ads check status"]))))
      ? `<div class="alert">The ad check was blocked for part of this scan. Unchecked results have an unknown ad status.</div>` : "";
    const empty = !all.length ? emptyState() : !rows.length ? `<div class="empty-state"><b>No matches</b>Try clearing a filter or the search.</div>` : "";
    const sel = review ? `<div class="selectbar"><label><input type="checkbox" class="cb" id="selAll" ${rows.length && rows.every((r) => S.selected.has(r.id)) ? "checked" : ""}> Select visible</label>
        <button class="btn primary" data-act="approve" ${S.selected.size ? "" : "disabled"}>${icon("tick")} Approve → write to Leads</button>
        <button class="btn ghost" data-act="discard" ${S.selected.size ? "" : "disabled"}>${icon("trash")} Discard</button>
        <span class="muted">${S.selected.size} selected</span></div>` : "";
    return `<section class="banner"><h1>${esc(P.title)}</h1><p>${esc(P.sub)}</p></section>
      ${stats(counts)}${blocked}
      <section class="card table-card">
        <div class="tc-head"><h2>${esc(P.table)}</h2><span class="chip">${all.length}</span><span class="grow"></span>
          <label class="search">${icon("search")}<input id="search" placeholder="Search leads…" value="${esc(S.search)}"></label>
          <button class="btn" data-act="columns">${icon("columns")} Columns</button>
          <button class="btn" data-act="export">${icon("download")} Export CSV</button>
          ${review ? `<button class="btn" data-act="import">${icon("upload")} Import results</button>` : `<button class="btn primary" data-go="scan">${icon("scan")} Run scan</button>`}
        </div>
        ${filterBar(all, review)}${sel}
        <div class="table-wrap">${empty || `<table><thead><tr>${head.join("")}</tr></thead><tbody>${body}</tbody></table>`}</div>
        <div class="tc-foot"><span>${rows.length} of ${all.length} businesses</span><span>📌 First 5 columns frozen</span><span class="legend"><i></i> Merged duplicate</span></div>
      </section>`;
  }
  function emptyState() {
    if (S.page === "review") return `<div class="empty-state"><b>Nothing waiting for review</b>Run a scan or import a results file from the scanner's output folder.<br><br><button class="btn primary" data-go="scan">${icon("scan")} Run scan</button></div>`;
    return `<div class="empty-state"><b>No leads yet</b>Approve scan results in Scan Review to build your call list.<br><br><button class="btn primary" data-go="scan">${icon("scan")} Run scan</button></div>`;
  }

  /* ---------------- scan page ---------------- */
  const TRADES = [["Roofing", "roofer"], ["Plumbing", "plumber"], ["HVAC", "HVAC contractor"], ["Tree service", "tree service"], ["Electrical", "electrician"]];
  const DEFAULT_SEARCHES = ['"Here\'s what our satisfied customers are saying..." "{trade}" "{city}"', '"By Hibu Websites" "{trade}" "{city}"'];
  const OLD_SEARCHES = ['"what our satisfied customers are saying" {trade} {city}\n"By Hibu Websites" {trade} {city}'];
  const SOURCES = [["search", "Hibu search", "Google & Bing"], ["places", "Every business", "Google Places"]];
  const scanForm = Object.assign({ trades: ["roofer"], cities: "Charlotte, NC", domains: "", other: "", ads: true, per: 60,
    tz: "E", sizes: ["medium", "small"], count: 10, skipScanned: true,
    source: "search", searches: DEFAULT_SEARCHES.join("\n"), engines: ["google", "bing"], ownAds: true }, JSON.parse(localStorage.getItem("byeboo.scanForm") || "{}"));
  if (OLD_SEARCHES.includes(scanForm.searches)) scanForm.searches = DEFAULT_SEARCHES.join("\n");  // earlier default
  const ZONES = [["any", "Any"], ["E", "Eastern"], ["C", "Central"], ["M", "Mountain"], ["P", "Pacific"]];
  const SIZES = [["large", "Large", "200k+"], ["medium", "Medium", "50k–200k"], ["small", "Small towns", "5k–50k"]];
  const sizeOf = (pop) => (pop >= 200000 ? "large" : pop >= 50000 ? "medium" : "small");
  const scannedCities = () => new Set(JSON.parse(localStorage.getItem("byeboo.scannedCities") || "[]"));
  function rememberCities(list) {
    const s = scannedCities(); list.forEach((c) => s.add(c));
    localStorage.setItem("byeboo.scannedCities", JSON.stringify([...s]));
  }
  function generateCities() {
    readScanForm();
    const all = window.BYEBOO_CITIES || [];
    if (!scanForm.sizes.length) return toast("Pick at least one city size.");
    const skip = scanForm.skipScanned ? scannedCities() : new Set();
    // one shuffled pool per size, then take from each size in turn so a mix of sizes comes out
    const pools = scanForm.sizes.map((sz) => {
      const p = all.filter((c) => sizeOf(c[2]) === sz && (scanForm.tz === "any" || c[3] === scanForm.tz) && !skip.has(`${c[0]}, ${c[1]}`));
      for (let i = p.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [p[i], p[j]] = [p[j], p[i]]; }
      return p;
    });
    const out = [];
    for (let i = 0; out.length < scanForm.count && pools.some((p) => p.length); i++) {
      const p = pools[i % pools.length];
      if (p.length) out.push(p.pop());
    }
    if (!out.length) return toast("No cities left for that choice. Reset the scanned-cities list or pick another size or zone.", 6000);
    scanForm.cities = out.map((c) => `${c[0]}, ${c[1]}`).join("\n");
    localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm));
    render();
    toast(out.length < scanForm.count ? `Only ${out.length} cities left for that choice.` : `Picked ${out.length} cities.`);
  }
  function scanPage() {
    const sc = S.data.scan, live = S.mode === "live";
    const places = S.data.connections.places.configured, dfs = S.data.connections.dataforseo.configured;
    const search = scanForm.source === "search";
    return `<div class="page-head"><div><h1>Run scan</h1><p>Search the web for Hibu sites by trade and city, or check specific websites.</p></div>
        <button class="btn" data-go="review">${icon("check")} Scan Review</button></div>
      <div class="two-col">
        <section class="card panel"><h3>Scan targets <span class="pill">${live ? "Live scan" : "Sample scan"}</span></h3>
          <div class="field"><span class="lbl">Find businesses with</span>
            <div class="seg multi">${SOURCES.map(([v, t, h]) => `<button type="button" class="${scanForm.source === v ? "on" : ""}" data-source="${v}">${t} <small>${h}</small></button>`).join("")}</div>
            <small>${search
              ? `Searches Google and Bing (through DataForSEO) for text only Hibu sites carry, then confirms each site with the fingerprint check. Finds far more Hibu sites than checking every business.${live && !dfs ? " <b>DataForSEO isn't connected: add your login in .env.</b>" : ""}`
              : `Pulls every business in each city from Google Places and checks each website. Most won't be Hibu.${live && !places ? " <b>Google Places isn't connected: add your key in .env.</b>" : ""}`}</small></div>
          ${search ? `<div class="field"><label for="searches">Search phrases</label>
            <textarea id="searches" rows="${Math.max(3, scanForm.searches.split("\n").length + 1)}">${esc(scanForm.searches)}</textarea>
            <small>One search per line, written like a Google search: quotes for an exact phrase, OR, minus to exclude. <b>{trade}</b> (e.g. Roofing), <b>{city}</b> (e.g. Charlotte) and <b>{state}</b> (e.g. NC) are filled in for each trade and city you pick. A line without {city} runs once per trade. · <button class="linkbtn" data-act="reset-searches">Reset to default</button></small>
            <div class="checks" style="margin-top:8px">${[["google", "Google"], ["bing", "Bing"]].map(([v, t]) => `<label class="${scanForm.engines.includes(v) ? "on" : ""}"><input type="checkbox" class="cb" data-engine="${v}" ${scanForm.engines.includes(v) ? "checked" : ""}> ${t}</label>`).join("")}</div></div>` : ""}
          <div class="field"><span class="lbl">Trades</span><div class="checks">${TRADES.map(([t, q]) => `<label class="${scanForm.trades.includes(q) ? "on" : ""}"><input type="checkbox" class="cb" data-trade="${q}" ${scanForm.trades.includes(q) ? "checked" : ""}> ${t}</label>`).join("")}</div></div>
          <div class="field"><label for="otherTrade">Other trade (optional)</label><input type="text" id="otherTrade" placeholder="e.g. gutter contractor, pest control" value="${esc(scanForm.other)}"></div>
          <div class="field"><span class="lbl">Cities</span>
            <div class="picker">
              <div class="picker-row"><span class="picker-lbl">Time zone</span><div class="seg">${ZONES.map(([v, t]) => `<button type="button" class="${scanForm.tz === v ? "on" : ""}" data-tz="${v}">${t}</button>`).join("")}</div></div>
              <div class="picker-row"><span class="picker-lbl">City size</span><div class="seg multi">${SIZES.map(([v, t, h]) => `<button type="button" class="${scanForm.sizes.includes(v) ? "on" : ""}" data-size="${v}">${t} <small>${h}</small></button>`).join("")}</div></div>
              <div class="picker-row"><span class="picker-lbl">How many</span>
                <select id="cityCount">${[5, 10, 15, 25].map((n) => `<option${scanForm.count === n ? " selected" : ""}>${n}</option>`).join("")}</select>
                <label class="skip"><input type="checkbox" class="cb" id="skipScanned" ${scanForm.skipScanned ? "checked" : ""}> Skip cities I've already scanned</label>
                <span class="grow"></span>
                <button type="button" class="btn primary" data-act="gen-cities">🎲 Generate cities</button></div>
              <small>${scannedCities().size} cities scanned so far${scannedCities().size ? ' · <button class="linkbtn" data-act="reset-cities">Reset</button>' : ""}</small>
            </div>
            <textarea id="cities" placeholder="Charlotte, NC" style="margin-top:10px" rows="${Math.min(14, Math.max(3, scanForm.cities.split("\n").length + 1))}">${esc(scanForm.cities)}</textarea>
            <small>One city per line. Generate them above, or type your own.${search ? " Small towns usually turn up more Hibu sites." : ""}</small></div>
          <div class="field"><label for="domains">Check specific websites <span class="muted" style="font-weight:500">(optional)</span></label><textarea id="domains" placeholder="smithroofing.com">${esc(scanForm.domains)}</textarea>
            <small>Already know a business's website? Paste it here, one per line, and Bye Boo checks just that site for Hibu. No city search needed. Leave it empty to search by trade and city.</small></div>
          <div class="grid2">
            ${search ? "" : `<div class="field"><label for="perCity">Max businesses per city</label><input type="number" id="perCity" min="20" max="60" step="20" value="${scanForm.per}"></div>`}
            <div class="field"><span class="lbl">Ad checks <span class="muted" style="font-weight:500">(Google Ads Transparency)</span></span><div class="checks">
              <label class="${scanForm.ads ? "on" : ""}"><input type="checkbox" class="cb" id="useAds" ${scanForm.ads ? "checked" : ""}> Yellow Book (Hibu) ads</label>
              <label class="${scanForm.ownAds ? "on" : ""}"><input type="checkbox" class="cb" id="ownAds" ${scanForm.ownAds ? "checked" : ""}> Business's own ads</label></div>
              <small>Own ads looks up ads pointing at the website and searches the business name. A name match says "check it is the same business".</small></div>
          </div>
          <p class="muted">${live ? "Results go to Scan Review first. Nothing is written to your Google Sheet until you approve it." : "Sample mode searches a fictional local catalog."}</p>
          <div class="row-actions"><button class="btn primary" data-act="start-scan" ${sc.running ? "disabled" : ""}>${sc.running ? '<span class="spin"></span> Scanning…' : icon("play") + (live ? " Start scan" : " Start sample scan")}</button>
            ${sc.running ? `<button class="btn danger" data-act="cancel-scan" ${sc.cancelling ? "disabled" : ""}>${sc.cancelling ? "Cancelling…" : "✕ Cancel scan"}</button>` : ""}
            <button class="btn" data-act="import">${icon("upload")} Import results</button></div>
        </section>
        <section class="card panel"><h3>Progress log <span style="display:flex;gap:8px;align-items:center"><span class="pill">${sc.running ? (sc.cancelling ? "Cancelling" : "Running") : sc.finished ? "Last scan" : "Idle"}</span>${sc.running ? `<button class="btn danger sm" data-act="cancel-scan" ${sc.cancelling ? "disabled" : ""}>${sc.cancelling ? "Cancelling…" : "✕ Cancel"}</button>` : ""}</span></h3>
          ${sc.blocked ? `<div class="alert inline">${esc(/blocked/i.test(sc.blocked) ? sc.blocked : "Ad check blocked: " + sc.blocked)}</div>` : ""}
          ${sc.lines.length ? `<div class="log">${sc.lines.map(esc).join("\n")}</div>` : `<p class="muted">New scan activity will appear here.</p>`}
        </section>
      </div>`;
  }

  /* ---------------- settings page ---------------- */
  function settingsPage() {
    const st = S.data.settings, cn = S.data.connections;
    const f = (k, label, step = 1) => `<div class="field"><label for="s_${k}">${label}</label><input type="number" step="${step}" id="s_${k}" data-setting="${k}" value="${esc(st[k])}"></div>`;
    const cls = (s) => /^Connected/.test(s) ? "ok" : /^Error/.test(s) ? "err" : s === "Configured" ? "cfg" : "";
    return `<div class="page-head"><div><h1>Settings</h1><p>Set qualification limits and check scanner connections.</p></div></div>
      <div class="two-col">
        <section class="card panel"><h3>Qualification limits</h3>
          <div class="grid2">${f("TRAFFIC_LOW_MAX", "Low-traffic max (visits/mo)")}${f("TRAFFIC_MEDIUM_MAX", "Medium-traffic max (visits/mo)")}
          ${f("REVIEW_MAX", "Review maximum")}${f("HIBU_TENURE_MAX_MONTHS", "Hibu tenure (months)")}
          ${f("ADS_DELAY_MIN", "Ad-check delay minimum (s)", 0.5)}${f("ADS_DELAY_MAX", "Ad-check delay maximum (s)", 0.5)}</div>
          <p class="muted">Traffic at or below the low maximum is <b>low</b>; up to the medium maximum is <b>medium</b>; above it is <b>high</b>. New limits apply to the next scan.</p>
          <button class="btn primary" data-act="save-settings">${icon("tick")} Save limits</button>
        </section>
        <section class="card panel"><h3>Connections</h3>
          ${Object.values(cn).map((c) => `<div class="conn"><div><b>${esc(c.label)}</b><small>${esc(c.what)}</small></div><span class="status ${cls(c.status)}">${esc(c.status)}</span></div>`).join("")}
          ${S.data.call_sync ? `<p class="muted" style="margin:14px 0 0">${esc(S.data.call_sync)}</p>` : ""}
          <p class="muted" style="margin:16px 0">Call status and notes also go to the sheet's <b>Call Tracking</b> tab. Change them here in the app, not in the sheet: the tab is rewritten from the app. Keys live only in the <b>.env</b> file on this computer (never in the browser). Edit it and restart Bye Boo to change them.</p>
          <button class="btn" data-act="check-conn" ${S.mode === "live" ? "" : "disabled"}>${icon("check")} Check status</button>
        </section>
      </div>`;
  }

  /* ---------------- drawer ---------------- */
  function openDrawer(id) {
    const r = [...S.data.leads, ...S.data.pending].find((x) => x.id === id);
    if (!r) return;
    const c = r.cells, isLead = S.data.leads.includes(r);
    const kv = (k, v) => `<dl class="kv"><dt>${esc(k)}</dt><dd>${v || '<span class="muted">—</span>'}</dd></dl>`;
    $("#drawerInner").innerHTML = `<div class="dr-top"><b>Lead details</b><button class="icon-btn" data-act="close-drawer">${icon("x")}</button></div>
      <div class="dr-id">${avatar(c["Business name"])}<div><h2>${esc(c["Business name"])}</h2><p>${esc([c.Trade, c["City/State"]].filter(Boolean).join(" · "))}</p></div></div>
      <p>${badge(c["Hibu confidence"])} <span class="muted">Hibu confidence</span>${r.merged ? ' &nbsp;<span class="badge" style="background:var(--merged);color:#8a5a12">Merged duplicate</span>' : ""}</p>
      ${kv("Domain", cell(r, "Domain"))}${kv("Owner Name", esc(c["Owner name"]) + (c["Owner source page"] ? ` <span class="muted">(${esc(c["Owner source page"].replace(/^https?:\/\/[^/]+/, "") || "/")})</span>` : ""))}
      ${kv("Phones", cell(r, "Phones (page order)") + (c["Likely Hibu tracking number"] ? `<br><small class="muted">First number is the likely Hibu tracking number.</small>` : ""))}
      ${c["Shared phone flags"] ? kv("Shared phone flags", esc(c["Shared phone flags"])) : ""}
      ${isLead ? `<h4>Call tracking</h4><dl class="kv"><dt>Call status</dt><dd><select id="drCall">${CALL_STATES.map((s) => `<option${s === r.call_status ? " selected" : ""}>${s}</option>`).join("")}</select></dd></dl>
        <dl class="kv"><dt>Notes</dt><dd><textarea id="drNotes" placeholder="Add a note…">${esc(r.notes)}</textarea></dd></dl>
        <small class="muted">${S.mode === "live" ? "Edits save on this computer and sync to the sheet's Call Tracking tab." : "Edits save in this browser."}</small>` : `<h4>Pending review</h4><p class="muted">Approve this result in Scan Review to add it to your leads.</p>`}
      <h4>Match evidence</h4>
      ${kv("Hibu Signals Matched", esc(c["Hibu signals matched"]))}
      ${kv("Yellow Book USA ads", esc([c["Yellow Book USA ads"], c["YB ad count"] && `${c["YB ad count"]} ads`, c["YB last shown"] && `last shown ${c["YB last shown"]}`].filter(Boolean).join(" · ") || "unknown"))}
      ${kv("Own ads", esc([c["Own ads (any advertiser)"], c["Own ad count"] !== undefined && c["Own ad count"] !== "" && `${c["Own ad count"]} ads`, c["Own ads last shown"] && `last shown ${c["Own ads last shown"]}`].filter(Boolean).join(" · ") || "unknown"))}
      ${c["Advertisers found"] ? kv("Advertisers found", esc(c["Advertisers found"])) : ""}
      ${kv("Google reviews", esc(c["Google reviews"] !== "" ? `${c["Google reviews"]} (${c["Review source"]})` : c["Review flag"]))}
      ${kv("Traffic", esc(`${c["Traffic estimate"]} — ${c["Traffic source"]}`))}
      ${kv("Price band", esc([c["Price band"], c["Price confidence"] && `${c["Price confidence"]} confidence`].filter(Boolean).join(" · ")))}
      ${kv("Price Rule/Notes", esc(c["Price rule / notes"]))}
      ${kv("Site age", esc([c["Hibu since (Wayback)"] && `Hibu since ${c["Hibu since (Wayback)"]}`, c["Site age notes"]].filter(Boolean).join(" — ")))}
      ${kv("Gatekeeper", esc(c.Gatekeeper))}
      ${kv("Outdated SEO Notes", esc(c["Outdated SEO notes"]))}
      ${kv("Duplicate/Merge Notes", esc(c["Duplicate / merge notes"]))}
      <details><summary>All lead fields</summary><dl class="allfields">${S.data.columns.map((k) => `<dt>${esc(k)}</dt><dd>${esc(c[k]) || "—"}</dd>`).join("")}</dl></details>`;
    paintIcons($("#drawer"));
    $("#drawer").classList.add("on"); $("#scrim").classList.add("on");
    $("#drawer").setAttribute("aria-hidden", "false");
    const dc = $("#drCall"), dn = $("#drNotes");
    if (dc) dc.onchange = () => saveCall(r.id, { call_status: dc.value });
    if (dn) { let h; dn.oninput = () => { clearTimeout(h); h = setTimeout(() => saveCall(r.id, { notes: dn.value }, true), 600); }; }
  }
  function closeDrawer() { $("#drawer").classList.remove("on"); $("#scrim").classList.remove("on"); $("#drawer").setAttribute("aria-hidden", "true"); }

  /* ---------------- actions ---------------- */
  async function saveCall(id, patch, quiet) {
    const r = S.data.leads.find((x) => x.id === id);
    if (!r) return;
    Object.assign(r, patch);
    if (S.mode === "live") {
      try { await api("/api/call", { id, status: patch.call_status, notes: patch.notes }); }
      catch (e) { toast("Couldn't save: " + e.message); }
    } else {
      const calls = sampleCalls(); calls[id] = { call_status: r.call_status, notes: r.notes };
      localStorage.setItem("byeboo.sampleCalls", JSON.stringify(calls));
    }
    if (!quiet) { render(); toast("Saved."); }
    else { const n = $(`[data-note="${CSS.escape(id)}"]`); if (n) { n.textContent = r.notes || "Add a note"; n.classList.toggle("empty", !r.notes); } }
  }
  async function approveOrDiscard(act) {
    const ids = [...S.selected];
    if (!ids.length) return;
    if (S.mode === "live") {
      try { const j = await api(`/api/${act}`, { ids }); toast(j.message, 7000); }
      catch (e) { toast("Failed: " + e.message); return; }
    } else {
      const gone = JSON.parse(localStorage.getItem("byeboo.sampleReviewed") || "[]");
      if (act === "approve") {
        const added = JSON.parse(localStorage.getItem("byeboo.sampleApproved") || "[]");
        S.data.pending.filter((r) => ids.includes(r.id)).forEach((r) => added.push(r));
        localStorage.setItem("byeboo.sampleApproved", JSON.stringify(added));
      }
      localStorage.setItem("byeboo.sampleReviewed", JSON.stringify([...gone, ...ids]));
      toast(act === "approve" ? `Approved ${ids.length}. Sample mode: nothing was written to a Google Sheet.` : `Discarded ${ids.length}.`);
    }
    S.selected.clear();
    refresh();
  }
  function exportCsv() {
    const P = PAGES[S.page];
    const rows = applyFilters(P.rows(S.data));
    const cols = [...S.data.columns, ...(P.review ? [] : ["Call status", "Notes"])];
    const q = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const csv = [cols.map(q).join(","), ...rows.map((r) => cols.map((c) => q(c === "Call status" ? r.call_status : c === "Notes" ? r.notes : r.cells[c])).join(","))].join("\r\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
    a.download = `byeboo-${S.page}-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click(); URL.revokeObjectURL(a.href);
  }
  function columnsMenu(btn) {
    $$(".menu").forEach((m) => m.remove());
    const { scroll } = columnOrder(S.page);
    const m = document.createElement("div");
    m.className = "menu";
    m.innerHTML = `<div class="muted" style="padding:4px 8px 8px;font-size:12px">The first 5 columns are always shown.</div>` +
      scroll.map((c) => `<label><input type="checkbox" class="cb" data-col="${esc(c)}" ${S.hidden.has(c) ? "" : "checked"}> ${esc(c)}</label>`).join("") +
      `<div class="menu-actions"><button class="linkbtn" data-act="cols-all">Show all</button><button class="linkbtn" data-act="cols-close">Done</button></div>`;
    document.body.appendChild(m);
    const b = btn.getBoundingClientRect();
    m.style.top = b.bottom + 6 + "px"; m.style.left = Math.max(10, b.right - 260) + "px";
    m.addEventListener("change", (e) => {
      const c = e.target.dataset.col; if (!c) return;
      e.target.checked ? S.hidden.delete(c) : S.hidden.add(c);
      localStorage.setItem("byeboo.hiddenCols", JSON.stringify([...S.hidden]));
      render();
    });
  }
  function readScanForm() {
    scanForm.trades = $$("[data-trade]").filter((c) => c.checked).map((c) => c.dataset.trade);
    scanForm.other = $("#otherTrade").value.trim();
    scanForm.cities = $("#cities").value;
    scanForm.domains = $("#domains").value;
    scanForm.ads = $("#useAds").checked;
    scanForm.ownAds = $("#ownAds").checked;
    if ($("#perCity")) scanForm.per = Number($("#perCity").value) || 60;
    if ($("#searches")) scanForm.searches = $("#searches").value;
    if ($("[data-engine]")) scanForm.engines = $$("[data-engine]").filter((c) => c.checked).map((c) => c.dataset.engine);
    if ($("#cityCount")) scanForm.count = Number($("#cityCount").value) || 10;
    if ($("#skipScanned")) scanForm.skipScanned = $("#skipScanned").checked;
    localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm));
    return scanForm;
  }
  async function startScan() {
    const f = readScanForm();
    const trades = [...f.trades, ...(f.other ? [f.other] : [])];
    const cities = f.cities.split(/\n/).map((s) => s.trim()).filter(Boolean);
    const domains = f.domains.split(/[\n,\s]+/).map((s) => s.trim()).filter(Boolean);
    const search = f.source === "search";
    const searches = f.searches.split(/\n/).map((s) => s.trim()).filter(Boolean);
    const needCity = !search || searches.some((q) => /\{(city|state)\}/.test(q));
    if (search && !domains.length) {
      if (!searches.length) return toast("Add at least one search phrase, or reset to the default.");
      if (!f.engines.length) return toast("Pick Google, Bing or both.");
      if (needCity && !cities.length) return toast("Pick some cities, or remove {city} from the search phrases.");
      if (searches.some((q) => q.includes("{trade}")) && !trades.length) return toast("Pick at least one trade.");
    } else if (!(trades.length && cities.length) && !domains.length) return toast("Pick a trade and a city, or list some domains.");
    if (S.mode !== "live") { rememberCities(cities); return sampleScan(trades, cities, domains); }
    if (!domains.length && search && !S.data.connections.dataforseo.configured)
      return toast("DataForSEO isn't connected. Add DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD to .env, or switch to Every business.", 6000);
    if (!domains.length && !search && !S.data.connections.places.configured)
      return toast("Google Places isn't connected. Add GOOGLE_PLACES_API_KEY to .env, or scan a list of domains.", 6000);
    try {
      const j = await api("/api/scan", { trades: search || cities.length ? trades : [], cities, domains, ads: f.ads, own_ads: f.ownAds, per_city: f.per,
        source: f.source, searches, engines: f.engines });
      if (!j.started) return toast(j.message);
      rememberCities(cities);
      toast("Scan started.");
      pollScan();
    } catch (e) { toast("Couldn't start: " + e.message); }
  }
  async function cancelScan() {
    if (S.mode !== "live") {
      (S.sampleTimers || []).forEach(clearTimeout); S.sampleTimers = [];
      const sc = S.data.scan; sc.running = false; sc.finished = "now";
      sc.lines.push(`${new Date().toTimeString().slice(0, 8)}  Scan cancelled.`);
      render(); return toast("Sample scan cancelled.");
    }
    try {
      const j = await api("/api/scan/cancel", {});
      toast(j.message);
      S.data.scan.cancelling = j.ok || S.data.scan.cancelling;
      render();
    } catch (e) { toast("Couldn't cancel: " + e.message); }
  }
  function pollScan() {
    clearInterval(S.poll);
    S.polling = true;
    S.poll = setInterval(async () => {
      try {
        const sc = await api("/api/scan");
        S.data.scan = sc;
        if (S.page === "scan") render();
        if (!sc.running) {
          clearInterval(S.poll); S.polling = false;
          toast(/Scan cancelled/.test(sc.lines[sc.lines.length - 1] || "") ? "Scan cancelled." : "Scan finished. Results are in Scan Review.", 6000);
          refresh();
        }
      } catch (e) { clearInterval(S.poll); S.polling = false; }
    }, 2000);
  }
  function sampleScan(trades, cities) {
    const sc = S.data.scan;
    const steps = [`Searching sample catalog: ${trades.join(", ") || "domains"} in ${cities.join(", ") || "list"}`, "  18 businesses with websites", "Fingerprinting 18 websites...",
      "3 Hibu matches: pinepeak.example, embercircuit.example, copperfinch.example", "Full scan: pinepeak.example", "Full scan: embercircuit.example",
      "AD CHECK STOPPED: Google showed a CAPTCHA on embercircuit.example", "Full scan: copperfinch.example", "Done. 3 results waiting in Scan Review."];
    localStorage.removeItem("byeboo.sampleReviewed");
    sc.running = true; sc.lines = []; sc.blocked = "";
    render();
    S.sampleTimers = steps.map((s, i) => setTimeout(() => {
      sc.lines.push(`${new Date().toTimeString().slice(0, 8)}  ${s}`);
      if (s.startsWith("AD CHECK")) sc.blocked = "Ad check blocked. Affected records keep an unknown ad result.";
      if (i === steps.length - 1) { sc.running = false; sc.finished = "now"; toast("Sample scan finished. Results are in Scan Review."); const keep = S.data.scan; S.data = loadSample(); S.data.scan = keep; }
      if (S.page === "scan" || i === steps.length - 1) render();
    }, 500 + i * 650));
  }
  async function importFile(file) {
    const text = await file.text();
    let rows;
    try {
      if (file.name.endsWith(".json")) rows = JSON.parse(text);
      else return toast("Import the .json file the scanner saves in its output folder.");
    } catch (e) { return toast("That file isn't valid JSON."); }
    if (!Array.isArray(rows)) return toast("Expected a list of scan results.");
    if (S.mode !== "live") return toast("Switch to My workspace to import real scan results.");
    try { const j = await api("/api/import", { rows }); toast(j.message); S.page = "review"; location.hash = "review"; refresh(); }
    catch (e) { toast("Import failed: " + e.message); }
  }
  async function saveSettings() {
    const body = {};
    $$("[data-setting]").forEach((i) => (body[i.dataset.setting] = i.value));
    if (Number(body.ADS_DELAY_MIN) < 5) return toast("Keep the ad-check delay at 5 seconds or more.");
    if (Number(body.ADS_DELAY_MAX) < Number(body.ADS_DELAY_MIN)) return toast("The maximum delay must be at least the minimum.");
    if (S.mode !== "live") { Object.assign(S.data.settings, body); return toast("Sample mode: limits aren't saved."); }
    try { const j = await api("/api/settings", body); S.data.settings = j.settings; toast(j.message); render(); }
    catch (e) { toast("Couldn't save: " + e.message); }
  }
  async function checkConnections() {
    toast("Checking connections…");
    try { S.data.connections = await api("/api/connections"); render(); toast("Connection check done."); }
    catch (e) { toast("Check failed: " + e.message); }
  }

  /* ---------------- events ---------------- */
  document.addEventListener("click", (e) => {
    const t = e.target;
    if (!t.closest(".menu") && !t.closest('[data-act="columns"]')) $$(".menu").forEach((m) => m.remove());
    const go = t.closest("[data-go]");
    if (go) { if (go.dataset.callfilter) S.filters = { call: go.dataset.callfilter }; location.hash = go.dataset.go; return; }
    const act = t.closest("[data-act]");
    if (act) {
      const a = act.dataset.act;
      if (a === "columns") return columnsMenu(act);
      if (a === "cols-all") { S.hidden.clear(); localStorage.setItem("byeboo.hiddenCols", "[]"); $$(".menu").forEach((m) => m.remove()); return render(); }
      if (a === "cols-close") return $$(".menu").forEach((m) => m.remove());
      if (a === "export") return exportCsv();
      if (a === "import") return $("#importFile").click();
      if (a === "approve" || a === "discard") return approveOrDiscard(a);
      if (a === "clear-filters") { S.filters = {}; return render(); }
      if (a === "start-scan") return startScan();
      if (a === "gen-cities") return generateCities();
      if (a === "cancel-scan") return cancelScan();
      if (a === "reset-searches") { readScanForm(); scanForm.searches = DEFAULT_SEARCHES.join("\n"); localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm)); return render(); }
      if (a === "reset-cities") { localStorage.removeItem("byeboo.scannedCities"); toast("Scanned-cities list cleared."); return render(); }
      if (a === "save-settings") return saveSettings();
      if (a === "check-conn") return checkConnections();
      if (a === "close-drawer") return closeDrawer();
    }
    const srcb = t.closest("[data-source]");
    if (srcb) { readScanForm(); scanForm.source = srcb.dataset.source; localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm)); return render(); }
    const tzb = t.closest("[data-tz]");
    if (tzb) { readScanForm(); scanForm.tz = tzb.dataset.tz; localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm)); return render(); }
    const szb = t.closest("[data-size]");
    if (szb) {
      readScanForm();
      const v = szb.dataset.size, i = scanForm.sizes.indexOf(v);
      i >= 0 ? scanForm.sizes.splice(i, 1) : scanForm.sizes.push(v);
      localStorage.setItem("byeboo.scanForm", JSON.stringify(scanForm)); return render();
    }
    const th = t.closest("th[data-sort]");
    if (th) { const c = th.dataset.sort; S.sort = S.sort.col === c ? { col: c, dir: -S.sort.dir } : { col: c, dir: 1 }; return render(); }
    const note = t.closest("[data-note]");
    if (note) {
      e.stopPropagation();
      const id = note.dataset.note, r = S.data.leads.find((x) => x.id === id);
      const inp = document.createElement("input");
      inp.className = "note-input"; inp.value = r.notes; inp.placeholder = "Add a note…";
      note.replaceWith(inp); inp.focus();
      const done = (save) => { if (save && inp.value !== r.notes) saveCall(id, { notes: inp.value }); else render(); };
      inp.onkeydown = (ev) => { if (ev.key === "Enter") done(true); if (ev.key === "Escape") done(false); };
      inp.onblur = () => done(true);
      inp.onclick = (ev) => ev.stopPropagation();
      return;
    }
    const tr = t.closest("tbody tr[data-id]");
    if (tr && !t.closest("a,select,input,button")) return openDrawer(tr.dataset.id);
  });
  $("#scrim").onclick = closeDrawer;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  document.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches("[data-filter]")) { S.filters[t.dataset.filter] = t.value; return render(); }
    if (t.matches(".callsel")) return saveCall(t.dataset.id, { call_status: t.value });
    if (t.matches(".rowcb")) { t.checked ? S.selected.add(t.dataset.id) : S.selected.delete(t.dataset.id); return render(); }
    if (t.id === "selAll") { applyFilters(PAGES.review.rows(S.data)).forEach((r) => (t.checked ? S.selected.add(r.id) : S.selected.delete(r.id))); return render(); }
    if (t.matches("[data-trade]") || t.id === "useAds") { t.closest("label").classList.toggle("on", t.checked); readScanForm(); }
    if (t.id === "importFile" && t.files[0]) { importFile(t.files[0]); t.value = ""; }
  });
  document.addEventListener("input", (e) => {
    if (e.target.id === "search") {
      S.search = e.target.value;
      const pos = e.target.selectionStart;
      render();
      const s = $("#search"); s.focus(); s.setSelectionRange(pos, pos);
    }
  });
  $("#workspace").onchange = async (e) => {
    if (e.target.value === "live" && !S.liveAvailable) {
      e.target.value = "sample";
      return toast("My workspace needs the Bye Boo server. On your PC run: py -m byeboo ui", 6000);
    }
    S.mode = e.target.value; S.selected.clear(); S.filters = {};
    localStorage.setItem("byeboo.mode", S.mode);
    refresh();
  };
  $("#toggleSide").onclick = () => $("#app").classList.toggle("side-collapsed");
  function route() {
    const p = location.hash.replace("#", "") || "leads";
    S.page = PAGES[p] ? p : "leads";
    if (S.page !== "review") S.selected.clear();
    closeDrawer();
    if (S.data) render();
  }
  window.addEventListener("hashchange", route);

  /* ---------------- hero intro ---------------- */
  function intro(force) {
    const el = $("#intro"), v = $("#introVideo"), bar = $("#introProgress");
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!force && sessionStorage.getItem("byeboo.introSeen")) { el.style.display = "none"; return; }
    el.style.display = "";
    void el.offsetWidth;
    document.body.classList.add("intro-on");
    el.classList.remove("done");
    let closed = false;
    const close = () => {
      if (closed) return; closed = true;
      sessionStorage.setItem("byeboo.introSeen", "1");
      el.classList.add("done"); document.body.classList.remove("intro-on");
      setTimeout(() => { v.pause(); }, 900);
    };
    $("#introSkip").onclick = close;
    $("#introEnter").onclick = close;
    v.onended = close;
    v.ontimeupdate = () => { if (v.duration) bar.style.width = (100 * v.currentTime / v.duration) + "%"; };
    v.onerror = () => { $("#introEnter").hidden = false; };
    v.currentTime = 0;
    if (reduce) { $("#introEnter").hidden = false; return; }
    const p = v.play();
    if (p && p.catch) p.catch(() => { $("#introEnter").hidden = false; });
    document.addEventListener("keydown", function k(e) { if (e.key === "Escape" || e.key === "Enter") { close(); document.removeEventListener("keydown", k); } });
  }
  $("#replayIntro").onclick = () => intro(true);

  /* ---------------- boot ---------------- */
  paintIcons();
  intro(false);
  (async () => {
    try {
      if (location.protocol.startsWith("http")) {
        const d = await api("/api/state");
        S.liveAvailable = true; S.data = d;
        S.mode = localStorage.getItem("byeboo.mode") === "sample" ? "sample" : "live";
        if (S.mode === "sample") S.data = loadSample();
        if (d.scan && d.scan.running) pollScan();
      } else throw new Error("file");
    } catch (e) {
      S.liveAvailable = false; S.mode = "sample"; S.data = loadSample();
      $("#workspace").options[0].text = "My workspace (run py -m byeboo ui)";
    }
    route();
  })();
})();
