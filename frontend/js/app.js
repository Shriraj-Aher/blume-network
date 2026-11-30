/**
 * app.js -- ScoutDesk Internal VC Discovery Controller
 */

(function () {
  "use strict";

  const WATCHLIST_KEY = "scoutdesk_watchlist_v1";
  const TOUR_KEY = "scoutdesk_tour_v1";

  // ---- DOM ----
  const viewTabs      = document.getElementById("viewTabs");
  const tabWatchlist  = document.getElementById("tabWatchlist");
  const pipelinePane  = document.getElementById("pipelinePane");
  const graphPane     = document.getElementById("graphPane");
  const drawer        = document.getElementById("drawer");
  const drawerBody    = document.getElementById("drawerBody");
  const btnCloseDrawer = document.getElementById("btnCloseDrawer");

  const kpiTotal      = document.getElementById("kpiTotal");
  const kpiHighFit    = document.getElementById("kpiHighFit");
  const kpiWarm       = document.getElementById("kpiWarm");
  const kpiWatchlist  = document.getElementById("kpiWatchlist");

  const huntInput     = document.getElementById("huntInput");
  const btnHunt       = document.getElementById("btnHunt");
  const huntSpinner   = document.getElementById("huntSpinner");
  const btnScanToday  = document.getElementById("btnScanToday");
  const scanSpinner   = document.getElementById("scanSpinner");
  const scanMeta      = document.getElementById("scanMeta");

  const filterSource  = document.getElementById("filterSource");
  const filterStage   = document.getElementById("filterStage");
  const filterMinFit  = document.getElementById("filterMinFit");
  const themeChips    = document.getElementById("themeChips");
  const dealTableBody = document.getElementById("dealTableBody");
  const tableStatus   = document.getElementById("tableStatus");
  const btnExportCsv  = document.getElementById("btnExportCsv");
  const btnTour       = document.getElementById("btnTour");

  // Tour
  const tourOverlay     = document.getElementById("tourOverlay");
  const tourBackdropDim = document.getElementById("tourBackdropDim");
  const tourSpotlight   = document.getElementById("tourSpotlight");
  const tourPopover     = document.getElementById("tourPopover");
  const tourStepLabel   = document.getElementById("tourStepLabel");
  const tourTitle       = document.getElementById("tourTitle");
  const tourBody        = document.getElementById("tourBody");
  const tourSkip        = document.getElementById("tourSkip");
  const tourPrev        = document.getElementById("tourPrev");
  const tourNext        = document.getElementById("tourNext");

  // ---- State ----
  let currentView = "pipeline"; // "pipeline" | "watchlist" | "graph"
  let deals = [];
  let partners = [];
  let watchlist = [];
  let selectedDealId = null;
  let isScanning = false;
  let tourIndex = 0;

  RadarGraph.init("#graphSvg", {
    onClick: (deal) => openDrawer(deal),
  });

  // ---- Watchlist persistence & Status ----
  function loadWatchlist() {
    try {
      const raw = localStorage.getItem(WATCHLIST_KEY);
      if (raw) watchlist = JSON.parse(raw) || [];
    } catch {}
    updateWatchlistCount();
  }

  function saveWatchlist() {
    try {
      localStorage.setItem(WATCHLIST_KEY, JSON.stringify(watchlist));
    } catch {}
    updateWatchlistCount();
    updateKpis();
  }

  function updateWatchlistCount() {
    tabWatchlist.textContent = `Watchlist (${watchlist.length})`;
  }

  function updateKpis() {
    kpiTotal.textContent = deals.length;
    kpiHighFit.textContent = deals.filter(d => d.thesis_fit_score >= 80).length;
    kpiWarm.textContent = deals.filter(d => d.warm_intros && d.warm_intros.length > 0).length;
    kpiWatchlist.textContent = watchlist.length;
  }

  function getSavedItem(deal) {
    return watchlist.find(w => w.name === deal.name && w.source_url === deal.source_url);
  }

  function isSaved(deal) {
    return Boolean(getSavedItem(deal));
  }

  function toggleSave(deal) {
    if (isSaved(deal)) {
      watchlist = watchlist.filter(w => !(w.name === deal.name && w.source_url === deal.source_url));
    } else {
      watchlist.unshift({ ...deal, status: deal.status || "New" });
    }
    saveWatchlist();
    renderTable();
    if (selectedDealId === deal.id) openDrawer(deal);
  }

  function updateDealStatus(deal, newStatus) {
    const saved = getSavedItem(deal);
    if (saved) {
      saved.status = newStatus;
      saveWatchlist();
      renderTable();
    }
  }

  // ---- API calls ----
  async function loadPartners() {
    try {
      const resp = await fetch("/api/firm-directory");
      const data = await resp.json();
      partners = data.partners || [];
    } catch {}
  }

  async function scanSignals(theme = "") {
    if (isScanning) return;
    isScanning = true;

    if (theme) {
      huntSpinner.classList.add("active");
    } else {
      scanSpinner.classList.add("active");
    }

    tableStatus.style.display = "block";
    tableStatus.textContent = theme
      ? `Scanning ecosystem & research feeds for "${theme}"...`
      : "Scanning Inc42, YourStory, Google News, IIT/arXiv Labs, Product Hunt, Hacker News & GitHub...";
    dealTableBody.innerHTML = "";

    try {
      let resp;
      if (theme) {
        resp = await fetch("/api/radar/hunt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ theme }),
        });
      } else {
        resp = await fetch("/api/radar/scan");
      }

      const data = await resp.json();
      deals = data.deals || [];
      const srcList = (data.sources_scanned || []).join(" · ");
      const modeTag = data.ai_powered ? "AI Scored" : "Signal Scored";
      scanMeta.textContent = `${deals.length} startups found · ${srcList} · ${modeTag}`;
      tableStatus.style.display = "none";

      updateKpis();
      renderTable();
      if (currentView === "graph") {
        RadarGraph.buildFromDealsAndPartners(deals, partners);
      }
    } catch (err) {
      tableStatus.style.display = "block";
      tableStatus.textContent = `Scan failed: ${err.message}`;
    } finally {
      isScanning = false;
      huntSpinner.classList.remove("active");
      scanSpinner.classList.remove("active");
    }
  }

  // ---- Render Table ----
  function getFilteredDeals() {
    const base = currentView === "watchlist" ? watchlist : deals;
    const src = filterSource.value;
    const stg = filterStage.value;
    const minFit = Number(filterMinFit.value || 0);

    return base.filter(d => {
      if (src !== "all" && !d.source.toLowerCase().includes(src.toLowerCase())) return false;
      if (stg !== "all" && !d.stage.toLowerCase().includes(stg.toLowerCase())) return false;
      if (d.thesis_fit_score < minFit) return false;
      return true;
    });
  }

  function renderTable() {
    const rows = getFilteredDeals();
    if (rows.length === 0 && !isScanning) {
      dealTableBody.innerHTML = "";
      tableStatus.style.display = "block";
      tableStatus.textContent = currentView === "watchlist"
        ? "No saved startups in your Watchlist yet. Click Save on any deal in the Pipeline."
        : "No startups match your current filters. Try clearing filters or scanning live signals.";
      return;
    }

    tableStatus.style.display = "none";
    let html = "";

    for (const d of rows) {
      const fitClass = d.thesis_fit_score >= 80 ? "high" : d.thesis_fit_score >= 60 ? "mid" : "low";
      const warmText = d.warm_intros && d.warm_intros.length > 0
        ? `<span class="pill pill--warm">${esc(d.warm_intros[0].partner)} via ${esc(d.warm_intros[0].via)}</span>`
        : `<span class="pill pill--neutral">Direct Outreach</span>`;
      const portfolioTag = d.portfolio_flag
        ? `<span class="pill pill--portfolio" style="margin-left:4px;">${esc(d.portfolio_flag)}</span>`
        : "";
      const saved = isSaved(d);
      const statusBadge = currentView === "watchlist"
        ? `<select class="status-select" data-status-id="${esc(d.id)}" style="margin-right:6px;">
             ${["New", "Reviewing", "Partner Intro", "Pass"].map(s => `<option value="${s}" ${(d.status || "New") === s ? "selected" : ""}>${s}</option>`).join("")}
           </select>`
        : "";

      html += `
        <tr class="deal-row ${selectedDealId === d.id ? "selected" : ""}" data-id="${esc(d.id)}">
          <td>
            <div class="deal-name">${esc(d.name)} ${portfolioTag}</div>
            <div class="deal-tagline">${esc(d.tagline)}</div>
          </td>
          <td><span class="pill pill--sector">${esc(d.sector)}</span></td>
          <td><span class="pill pill--neutral">${esc(d.stage)}</span></td>
          <td>
            <div style="font-weight: 500;">${esc(d.source)}</div>
            <div class="traction-meta">${esc(d.traction || d.published_at)}</div>
          </td>
          <td><span class="fit-badge fit-badge--${fitClass}">${d.thesis_fit_score}</span></td>
          <td>${warmText}</td>
          <td style="white-space:nowrap;">
            ${statusBadge}
            <button class="save-btn ${saved ? "saved" : ""}" data-save-id="${esc(d.id)}">
              ${saved ? "Saved" : "Save"}
            </button>
          </td>
        </tr>
      `;
    }

    dealTableBody.innerHTML = html;

    dealTableBody.querySelectorAll(".deal-row").forEach(tr => {
      tr.addEventListener("click", (e) => {
        if (e.target.closest("[data-save-id]") || e.target.closest("[data-status-id]")) return;
        const deal = rows.find(x => x.id === tr.dataset.id);
        if (deal) openDrawer(deal);
      });
    });

    dealTableBody.querySelectorAll("[data-save-id]").forEach(btn => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const deal = rows.find(x => x.id === btn.dataset.saveId);
        if (deal) toggleSave(deal);
      });
    });

    dealTableBody.querySelectorAll("[data-status-id]").forEach(sel => {
      sel.addEventListener("change", (e) => {
        const deal = rows.find(x => x.id === sel.dataset.statusId);
        if (deal) updateDealStatus(deal, e.target.value);
      });
    });
  }

  // ---- Side Drawer (Thesis Memo & Deep Diligence) ----
  function openDrawer(deal) {
    selectedDealId = deal.id;
    renderTable();
    drawer.classList.remove("hidden");

    const fitClass = deal.thesis_fit_score >= 80 ? "high" : deal.thesis_fit_score >= 60 ? "mid" : "low";
    const saved = isSaved(deal);

    let html = `
      <div class="memo-hero">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
          <span class="pill pill--sector">${esc(deal.sector)}</span>
          <span class="fit-badge fit-badge--${fitClass}">Fit ${deal.thesis_fit_score}/100</span>
        </div>
        <div class="memo-hero__title">${esc(deal.name)}</div>
        <div class="memo-hero__sub">${esc(deal.tagline)}</div>
        <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:10px;">
          <span class="pill pill--neutral">${esc(deal.stage)}</span>
          <span class="pill pill--neutral">${esc(deal.geography)}</span>
          <span class="pill pill--neutral">${esc(deal.traction || deal.source)}</span>
          ${deal.portfolio_flag ? `<span class="pill pill--portfolio">${esc(deal.portfolio_flag)}</span>` : ""}
        </div>
        <div style="display:flex; gap:8px;">
          ${deal.source_url ? `<a href="${esc(deal.source_url)}" target="_blank" rel="noopener" class="btn btn--outline btn--sm" style="text-decoration:none;">Open Source</a>` : ""}
          <button class="btn btn--primary btn--sm" id="btnDrawerSave">${saved ? "Saved to Watchlist" : "Save to Watchlist"}</button>
        </div>
      </div>

      ${deal.evidence_quote ? `<div class="section-label">Verified Source Evidence (${esc(deal.source)})</div><div class="evidence-box">"${esc(deal.evidence_quote)}"</div>` : ""}

      <div class="section-label">Investment Thesis Fit</div>
      <div class="memo-callout">${esc(deal.thesis_memo || "Strong early signal aligned with early-stage venture mandate.")}</div>
    `;

    html += `<div class="section-label">Warm Intro Paths (Partner Network)</div>`;
    if (deal.warm_intros && deal.warm_intros.length > 0) {
      for (const w of deal.warm_intros) {
        html += `
          <div class="card-box">
            <strong>${esc(w.partner)}</strong> (${esc(w.partner_role)})<br/>
            <span style="color: var(--warm-fg);">Connected via ${esc(w.via)} (${esc(w.via_type)})</span>
          </div>
        `;
      }
    } else {
      html += `<div class="card-box" style="color: var(--text-secondary);">No direct school or ex-company overlap detected with the configured Partner Network. Recommended for cold founder outreach.</div>`;
    }

    html += `<div class="section-label">Founders &amp; Pedigree</div>`;
    if (deal.founders && deal.founders.length > 0) {
      for (const f of deal.founders) {
        const creds = [...(f.schools || []), ...(f.ex_companies || [])].join(" · ");
        html += `
          <div class="card-box">
            <strong>${esc(f.name)}</strong>
            ${f.background ? `<div style="color: var(--text-secondary); margin-top:2px;">${esc(f.background)}</div>` : ""}
            ${creds ? `<div style="color: var(--text-tertiary); margin-top:4px;">${esc(creds)}</div>` : ""}
          </div>
        `;
      }
    } else {
      html += `<div class="card-box" style="color: var(--text-secondary);">Founding team details can be inspected via the source link above.</div>`;
    }

    html += `
      <div class="section-label">First-Meeting Diligence Prep</div>
      <div id="deepMemoBox">
        <button class="btn btn--outline btn--sm" id="btnGenDeepMemo" style="width:100%;">
          Generate Diligence Questions &amp; Risks
        </button>
      </div>
    `;

    drawerBody.innerHTML = html;

    document.getElementById("btnDrawerSave").addEventListener("click", () => toggleSave(deal));
    document.getElementById("btnGenDeepMemo").addEventListener("click", () => loadDeepMemo(deal));
  }

  async function loadDeepMemo(deal) {
    const box = document.getElementById("deepMemoBox");
    box.innerHTML = `<div class="card-box" style="color: var(--text-secondary);">Crawling source &amp; generating diligence memo...</div>`;
    try {
      const resp = await fetch("/api/radar/memo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: deal.name,
          tagline: deal.tagline,
          sector: deal.sector,
          source_url: deal.source_url,
          founders: deal.founders || [],
        }),
      });
      const memo = await resp.json();
      box.innerHTML = `
        <div class="card-box">
          <strong>Live Verification ${memo.live_url_status ? `(HTTP ${memo.live_url_status})` : ""}</strong>
          <div style="margin-top:4px; color: var(--text-secondary);">${esc(memo.verified_summary || memo.thesis_angle)}</div>
        </div>
        <div class="card-box">
          <strong>Market Wedge</strong>
          <div style="margin-top:4px; color: var(--text-secondary);">${esc(memo.thesis_angle)}</div>
        </div>
        <div class="card-box">
          <strong>Key Risks</strong>
          <ul class="memo-list">${(memo.risks || []).map(r => `<li>${esc(r)}</li>`).join("")}</ul>
        </div>
        <div class="card-box">
          <strong>Founder Questions</strong>
          <ul class="memo-list">${(memo.diligence_questions || []).map(q => `<li>${esc(q)}</li>`).join("")}</ul>
        </div>
      `;
    } catch (err) {
      box.innerHTML = `<div class="card-box">Failed to generate memo: ${esc(err.message)}</div>`;
    }
  }

  btnCloseDrawer.addEventListener("click", () => {
    drawer.classList.add("hidden");
    selectedDealId = null;
    renderTable();
  });

  // ---- View Switching ----
  viewTabs.addEventListener("click", (e) => {
    const btn = e.target.closest(".view-tab");
    if (!btn) return;
    currentView = btn.dataset.view;

    viewTabs.querySelectorAll(".view-tab").forEach(b => b.classList.toggle("active", b === btn));

    if (currentView === "graph") {
      pipelinePane.classList.add("hidden");
      graphPane.classList.remove("hidden");
      RadarGraph.buildFromDealsAndPartners(deals, partners);
    } else {
      graphPane.classList.add("hidden");
      pipelinePane.classList.remove("hidden");
      renderTable();
    }
  });

  // ---- Actions ----
  btnScanToday.addEventListener("click", () => scanSignals(""));
  btnHunt.addEventListener("click", () => scanSignals(huntInput.value.trim()));
  huntInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") scanSignals(huntInput.value.trim());
  });

  themeChips.addEventListener("click", (e) => {
    const chip = e.target.closest(".theme-chip");
    if (!chip) return;
    themeChips.querySelectorAll(".theme-chip").forEach(c => c.classList.remove("active"));
    chip.classList.add("active");
    const theme = chip.dataset.theme || "";
    huntInput.value = theme;
    scanSignals(theme);
  });

  [filterSource, filterStage, filterMinFit].forEach(el => {
    el.addEventListener("change", renderTable);
  });

  btnExportCsv.addEventListener("click", () => {
    const rows = getFilteredDeals();
    if (!rows.length) return;
    const header = ["Name", "Tagline", "Sector", "Stage", "Source", "Traction", "Thesis Fit", "Warm Intro", "URL"];
    const lines = [header.join(",")];
    for (const r of rows) {
      const warm = (r.warm_intros || []).map(w => `${w.partner} via ${w.via}`).join("; ");
      const vals = [r.name, r.tagline, r.sector, r.stage, r.source, r.traction, r.thesis_fit_score, warm, r.source_url]
        .map(v => `"${String(v || "").replace(/"/g, '""')}"`);
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.download = "scoutdesk-deals.csv";
    a.href = url;
    a.click();
    URL.revokeObjectURL(url);
  });

  // ---- Spotlight Tour ----
  const TOUR = [
    {
      target: () => null,
      stepLabel: "Welcome to ScoutDesk",
      title: "Internal Venture Deal Discovery Platform",
      body: "ScoutDesk is an internal sourcing workspace for early-stage venture teams. It scans Indian & cross-border startup feeds (Inc42, YourStory, Google News), IIT/IISc research labs (arXiv & incubators), GitHub, Show HN, and Product Hunt to surface Pre-seed & Seed founders, score thesis fit, and detect warm intro paths.",
      nextLabel: "Take Quick Tour",
    },
    {
      target: () => document.getElementById("tourHuntBar"),
      stepLabel: "Step 1 of 4",
      title: "Hunt Any Theme or Select a Sector",
      body: "Click a quick chip like DeepTech & EV, IIT & Lab Spinouts, or Consumer Brands / D2C—or type any thesis prompt into the search bar and click Run Thesis Hunt.",
      nextLabel: "Next",
    },
    {
      target: () => document.getElementById("dealTable"),
      stepLabel: "Step 2 of 4",
      title: "Thesis Fit Score & Portfolio Check",
      body: "Deals are scored 0-100 prioritizing Pre-seed/Seed stage and traction velocity while penalizing late-stage Series B+ noise. Potential overlaps with existing portfolio companies are flagged automatically.",
      nextLabel: "Next",
    },
    {
      target: () => document.getElementById("tabWatchlist"),
      stepLabel: "Step 3 of 4",
      title: "Investment Memo, Evidence & Watchlist",
      body: "Click any startup row to open the memo drawer with its verified source quote, partner warm-intro paths, and live Deep Verify diligence questions. Save deals to track status in your Watchlist.",
      nextLabel: "Next",
    },
    {
      target: () => document.getElementById("tabGraph"),
      stepLabel: "Step 4 of 4",
      title: "Explore the Network Graph",
      body: "Switch to Network Graph to visually map how discovered startups and founders connect to your firm's partners through shared schools and past companies.",
      nextLabel: "Done",
    },
  ];

  function startTour() {
    tourIndex = 0;
    tourOverlay.classList.add("active");
    renderTour();
  }

  function endTour() {
    tourOverlay.classList.remove("active");
    localStorage.setItem(TOUR_KEY, "1");
  }

  function renderTour() {
    const step = TOUR[tourIndex];
    const el = step.target();
    tourStepLabel.textContent = step.stepLabel;
    tourTitle.textContent = step.title;
    tourBody.textContent = step.body;
    tourPrev.style.display = tourIndex === 0 ? "none" : "inline-flex";
    tourNext.textContent = step.nextLabel;

    if (!el) {
      tourSpotlight.style.display = "none";
      tourBackdropDim.style.display = "block";
      tourPopover.classList.add("tour-popover--welcome");
      return;
    }

    tourPopover.classList.remove("tour-popover--welcome");
    tourBackdropDim.style.display = "none";
    tourSpotlight.style.display = "block";

    const r = el.getBoundingClientRect();
    const pad = 6;
    tourSpotlight.style.top = `${Math.max(4, r.top - pad)}px`;
    tourSpotlight.style.left = `${Math.max(4, r.left - pad)}px`;
    tourSpotlight.style.width = `${Math.min(window.innerWidth - 8, r.width + pad * 2)}px`;
    tourSpotlight.style.height = `${Math.min(window.innerHeight - 8, r.height + pad * 2)}px`;

    let top = r.bottom + 12;
    let left = r.left;
    if (top + 210 > window.innerHeight - 12) top = Math.max(12, r.top - 215);
    if (left + 340 > window.innerWidth - 12) left = Math.max(12, window.innerWidth - 352);
    tourPopover.style.top = `${top}px`;
    tourPopover.style.left = `${Math.max(12, left)}px`;
  }

  btnTour.addEventListener("click", startTour);
  tourSkip.addEventListener("click", endTour);
  tourPrev.addEventListener("click", () => { if (tourIndex > 0) { tourIndex--; renderTour(); } });
  tourNext.addEventListener("click", () => { if (tourIndex < TOUR.length - 1) { tourIndex++; renderTour(); } else endTour(); });
  window.addEventListener("resize", () => {
    if (tourOverlay.classList.contains("active")) renderTour();
  });

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ---- Boot ----
  loadWatchlist();
  loadPartners();
  updateKpis();
  scanSignals("");
  if (!localStorage.getItem(TOUR_KEY)) {
    setTimeout(startTour, 500);
  }
})();
