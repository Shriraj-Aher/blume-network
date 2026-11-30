/**
 * app.js -- Blume LP Diligence Network controller (1-Go Workflow)
 *
 * Manages:
 *   - 1-go Founder lookup (LinkedIn URL or "Name, Company")
 *   - Blume sample LP base network + LinkedIn Connections.csv matching
 *   - Graph merging & localStorage persistence
 *   - Exact year-overlap calculation across shared schools & companies
 *   - Sidebar with Overlaps + Warm Intro Leads tab and Node & Timeline tab
 *   - Interactive step-by-step spotlight tour
 *   - PNG & JSON exports
 */

(function () {
  "use strict";

  const STORAGE_KEY = "blume_diligence_state_v2";
  const TOUR_DONE_KEY = "blume_tour_completed_v2";

  // ---- DOM refs ----
  const emptyState         = document.getElementById("emptyState");
  const founderQueryInput  = document.getElementById("founderQueryInput");
  const baseNetworkStatus  = document.getElementById("baseNetworkStatus");
  const launchpadError     = document.getElementById("launchpadError");
  const launchpadSpinner   = document.getElementById("launchpadSpinner");
  const btnLoadSample      = document.getElementById("btnLoadSample");
  const btnAnalyzeFounder  = document.getElementById("btnAnalyzeFounder");
  const btnLaunchpadCsv    = document.getElementById("btnLaunchpadCsv");
  const btnLaunchpadLp     = document.getElementById("btnLaunchpadLp");

  const legend             = document.getElementById("legend");
  const sidebar            = document.getElementById("sidebar");
  const tabOverlaps        = document.getElementById("tabOverlaps");
  const tabDetails         = document.getElementById("tabDetails");
  const sidebarContent     = document.getElementById("sidebarContent");

  const searchInput        = document.getElementById("searchInput");
  const filterToggles      = document.getElementById("filterToggles");
  const csvFileInput       = document.getElementById("csvFileInput");
  const btnUploadCsv       = document.getElementById("btnUploadCsv");
  const btnAdd             = document.getElementById("btnAdd");
  const btnClear           = document.getElementById("btnClear");
  const btnExportPng       = document.getElementById("btnExportPng");
  const btnExportJson      = document.getElementById("btnExportJson");
  const btnTour            = document.getElementById("btnTour");
  const btnBookmarklet     = document.getElementById("btnBookmarklet");

  // Add Profile Modal
  const modal              = document.getElementById("modal");
  const roleSelector       = document.getElementById("roleSelector");
  const inputUrl           = document.getElementById("inputUrl");
  const pasteFallback      = document.getElementById("pasteFallback");
  const pasteFallbackHint  = document.getElementById("pasteFallbackHint");
  const inputRawText       = document.getElementById("inputRawText");
  const modalError         = document.getElementById("modalError");
  const spinner            = document.getElementById("spinner");
  const btnCancel          = document.getElementById("btnCancel");
  const btnSubmit          = document.getElementById("btnSubmit");

  // Bookmarklet Modal
  const bookmarkletModal    = document.getElementById("bookmarkletModal");
  const bookmarkletLink     = document.getElementById("bookmarkletLink");
  const btnCloseBookmarklet = document.getElementById("btnCloseBookmarklet");

  // Tour
  const tourOverlay        = document.getElementById("tourOverlay");
  const tourSpotlight      = document.getElementById("tourSpotlight");
  const tourPopover        = document.getElementById("tourPopover");
  const tourStepLabel      = document.getElementById("tourStepLabel");
  const tourTitle          = document.getElementById("tourTitle");
  const tourBody           = document.getElementById("tourBody");
  const tourSkip           = document.getElementById("tourSkip");
  const tourPrev           = document.getElementById("tourPrev");
  const tourNext           = document.getElementById("tourNext");

  // ---- Application state ----
  let state = {
    profiles: [],        // [{ id, name, url, role, source }]
    csvConnections: [],  // [{ name, company, company_id, position, connected_on, url }]
    graph: { nodes: [], edges: [] },
  };
  let activeTab = "overlaps";
  let selectedNodeId = null;
  let modalRole = "founder";
  let isLoading = false;
  let currentTourIndex = 0;

  // ---- Init renderer ----
  GraphRenderer.init("#graphSvg", {
    onClick: (node) => {
      selectedNodeId = node.id;
      activeTab = "details";
      renderSidebar();
    },
  });

  // ---- Persistence ----
  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {}
  }

  function loadState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.graph && Array.isArray(parsed.graph.nodes)) {
          state = {
            profiles: parsed.profiles || [],
            csvConnections: parsed.csvConnections || [],
            graph: parsed.graph,
          };
        }
      }
    } catch {}
  }

  // ---- Graph merging & CSV warm-intro matching ----
  function mergeIntoState(profileResult) {
    const incoming = profileResult.graph;
    if (!incoming) return;

    const existingNodeIds = new Set(state.graph.nodes.map(n => n.id));
    for (const node of incoming.nodes) {
      if (!existingNodeIds.has(node.id)) {
        state.graph.nodes.push(node);
        existingNodeIds.add(node.id);
      }
    }

    const edgeKey = (e) => `${e.source}|${e.target}|${e.label}|${e.years_display || ""}`;
    const existingEdgeKeys = new Set(state.graph.edges.map(edgeKey));
    for (const edge of incoming.edges) {
      const k = edgeKey(edge);
      if (!existingEdgeKeys.has(k)) {
        state.graph.edges.push(edge);
        existingEdgeKeys.add(k);
      }
    }

    const personNode = incoming.nodes.find(n => n.type === "person");
    if (personNode && !state.profiles.some(p => p.id === personNode.id)) {
      state.profiles.push({
        id: personNode.id,
        name: profileResult.profile_name || personNode.label,
        url: profileResult.profile_url || "",
        role: profileResult.role || "founder",
        source: profileResult.source || "",
      });
    }

    matchCsvConnectionsToCompanies();
    saveState();
  }

  function matchCsvConnectionsToCompanies() {
    if (!state.csvConnections || state.csvConnections.length === 0) return;

    const companyNodes = state.graph.nodes.filter(n => n.type === "company");
    const existingNodeIds = new Set(state.graph.nodes.map(n => n.id));
    const edgeKey = (e) => `${e.source}|${e.target}|${e.label}|${e.years_display || ""}`;
    const existingEdgeKeys = new Set(state.graph.edges.map(edgeKey));

    for (const company of companyNodes) {
      const matches = state.csvConnections.filter(c => c.company_id === company.id);
      // Plot up to 5 CSV contacts per matching company to keep the graph readable
      for (const conn of matches.slice(0, 5)) {
        const contactId = `contact_csv_${conn.name.toLowerCase().replace(/[^a-z0-9]/g, "")}`;
        if (!existingNodeIds.has(contactId)) {
          state.graph.nodes.push({
            id: contactId,
            label: conn.name,
            type: "person",
            role: "contact",
            url: conn.url || null,
            metadata: {
              headline: conn.position ? `${conn.position} at ${conn.company} (Your Network)` : `Your LinkedIn Connection at ${conn.company}`,
              from_csv: true,
            },
          });
          existingNodeIds.add(contactId);
        }

        const newEdge = {
          source: contactId,
          target: company.id,
          label: conn.position || "Works at",
          years_display: conn.connected_on ? `Connected ${conn.connected_on}` : "Your CSV Network",
        };
        const k = edgeKey(newEdge);
        if (!existingEdgeKeys.has(k)) {
          state.graph.edges.push(newEdge);
          existingEdgeKeys.add(k);
        }
      }
    }
  }

  function removeProfile(personId) {
    state.profiles = state.profiles.filter(p => p.id !== personId);
    state.graph.edges = state.graph.edges.filter(
      e => e.source !== personId && e.target !== personId
    );

    const connectedEntityIds = new Set();
    for (const e of state.graph.edges) {
      connectedEntityIds.add(e.source);
      connectedEntityIds.add(e.target);
    }

    state.graph.nodes = state.graph.nodes.filter(n => {
      if (n.id === personId) return false;
      if (n.type === "person") return true;
      return connectedEntityIds.has(n.id);
    });

    if (selectedNodeId === personId) {
      selectedNodeId = null;
    }

    saveState();
    refreshUI();
  }

  // ---- Overlap & Timeline Computation ----
  function computeOverlaps() {
    const nodeMap = new Map(state.graph.nodes.map(n => [n.id, n]));
    const byEntity = {};

    for (const edge of state.graph.edges) {
      const person = nodeMap.get(edge.source);
      const entity = nodeMap.get(edge.target);
      if (!person || !entity || person.type !== "person" || entity.type === "person") {
        continue;
      }
      if (!byEntity[entity.id]) {
        byEntity[entity.id] = {
          entity,
          connections: [],
        };
      }
      byEntity[entity.id].connections.push({ person, edge });
    }

    const overlaps = [];
    for (const entry of Object.values(byEntity)) {
      const uniquePeopleIds = new Set(entry.connections.map(c => c.person.id));
      if (uniquePeopleIds.size >= 2) {
        const yearOverlap = calculatePairwiseYearOverlap(entry.connections);
        overlaps.push({
          ...entry,
          peopleCount: uniquePeopleIds.size,
          yearOverlap,
        });
      }
    }

    overlaps.sort((a, b) => {
      const aHasTime = a.yearOverlap ? 1 : 0;
      const bHasTime = b.yearOverlap ? 1 : 0;
      if (bHasTime !== aHasTime) return bHasTime - aHasTime;
      return b.peopleCount - a.peopleCount;
    });

    return overlaps;
  }

  function calculatePairwiseYearOverlap(connections) {
    let best = null;
    for (let i = 0; i < connections.length; i++) {
      for (let j = i + 1; j < connections.length; j++) {
        const a = connections[i];
        const b = connections[j];
        if (a.person.id === b.person.id) continue;

        const aStart = a.edge.start_year;
        const aEnd = a.edge.end_year || (a.edge.is_current ? new Date().getFullYear() : aStart);
        const bStart = b.edge.start_year;
        const bEnd = b.edge.end_year || (b.edge.is_current ? new Date().getFullYear() : bStart);

        if (!aStart || !bStart || !aEnd || !bEnd) continue;

        const overlapStart = Math.max(aStart, bStart);
        const overlapEnd = Math.min(aEnd, bEnd);
        if (overlapStart <= overlapEnd) {
          const span = overlapEnd - overlapStart;
          if (!best || span > best.span) {
            best = {
              start: overlapStart,
              end: overlapEnd,
              span,
              label: span === 0
                ? `Overlap: ${overlapStart}`
                : `Overlap: ${overlapStart} - ${overlapEnd} (${span} yr${span > 1 ? "s" : ""})`,
            };
          }
        }
      }
    }
    return best;
  }

  // ---- Backend API calls ----
  async function extractSingleProfile({ urlOrQuery, rawText, role, mutualConnections }) {
    const clean = (urlOrQuery || "").trim();
    const isUrl = clean.toLowerCase().includes("linkedin.com/in/");

    const resp = await fetch("/api/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: isUrl ? clean : null,
        query: !isUrl && clean ? clean : null,
        raw_text: rawText || null,
        mutual_connections: mutualConnections || [],
        role,
      }),
    });

    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `Server error (${resp.status})`);
    }
    return data;
  }

  // ---- UI Refresh ----
  function updateBaseNetworkStatus() {
    const csvCount = state.csvConnections.length;
    const lpCount = state.profiles.filter(p => p.role === "lp").length;

    const parts = [];
    if (lpCount > 0) parts.push(`${lpCount} LP${lpCount > 1 ? "s" : ""}`);
    if (csvCount > 0) parts.push(`${csvCount} CSV contacts`);

    baseNetworkStatus.textContent = parts.length
      ? `Base network: ${parts.join(" + ")}`
      : "Base network: none loaded (optional)";

    btnUploadCsv.textContent = csvCount > 0 ? `CSV (${csvCount})` : "Import CSV";
  }

  function refreshUI() {
    updateBaseNetworkStatus();
    const hasNodes = state.graph.nodes.length > 0;

    if (hasNodes) {
      emptyState.classList.add("hidden");
      legend.style.display = "flex";
      sidebar.classList.remove("hidden");
      GraphRenderer.resize();
      GraphRenderer.update(state.graph);
      renderSidebar();
    } else {
      emptyState.classList.remove("hidden");
      legend.style.display = "none";
      sidebar.classList.add("hidden");
      GraphRenderer.update({ nodes: [], edges: [] });
    }
  }

  function renderSidebar() {
    const overlaps = computeOverlaps();
    tabOverlaps.textContent = `Overlaps (${overlaps.length})`;

    tabOverlaps.classList.toggle("active", activeTab === "overlaps");
    tabDetails.classList.toggle("active", activeTab === "details");

    if (activeTab === "overlaps") {
      renderOverlapsTab(overlaps);
    } else {
      renderDetailsTab(overlaps);
    }
  }

  function renderOverlapsTab(overlaps) {
    let html = "";

    html += `<div class="sidebar__section-title">Shared Schools &amp; Companies</div>`;

    if (overlaps.length === 0) {
      html += `
        <div class="detail-card">
          <div style="font-size: 13px; color: var(--text-secondary); line-height: 1.5;">
            No overlapping institutions yet. Add your LP profile, import your LinkedIn <code>Connections.csv</code>, or add another co-founder to reveal warm paths.
          </div>
        </div>
      `;
    } else {
      for (const item of overlaps) {
        const isSelected = selectedNodeId === item.entity.id;
        const peopleNames = Array.from(
          new Set(item.connections.map(c => c.person.label))
        ).join(" & ");

        const timeBadge = item.yearOverlap
          ? `<div class="overlap-pill overlap-pill--exact">${escapeHtml(item.yearOverlap.label)}</div>`
          : `<div class="overlap-pill overlap-pill--shared">${item.peopleCount} people connected</div>`;

        html += `
          <div class="overlap-card ${isSelected ? "selected" : ""}" data-node-id="${escapeHtml(item.entity.id)}">
            <div class="overlap-card__head">
              <span class="overlap-card__title">${escapeHtml(item.entity.label)}</span>
              <span class="entity-badge entity-badge--${item.entity.type}">${item.entity.type}</span>
            </div>
            ${timeBadge}
            <div class="overlap-card__people">${escapeHtml(peopleNames)}</div>
          </div>
        `;
      }
    }

    if (state.csvConnections.length > 0) {
      const companyIds = new Set(state.graph.nodes.filter(n => n.type === "company").map(n => n.id));
      const csvMatches = state.csvConnections.filter(c => companyIds.has(c.company_id));
      if (csvMatches.length > 0) {
        html += `<div class="sidebar__section-title">Warm Intro Leads from Your CSV (${csvMatches.length})</div>`;
        for (const match of csvMatches.slice(0, 10)) {
          html += `
            <div class="profile-chip">
              <div class="profile-chip__info">
                <div class="profile-chip__name">${escapeHtml(match.name)}</div>
                <div style="font-size: 11.5px; color: var(--text-secondary);">
                  ${escapeHtml(match.position || "Works")} at ${escapeHtml(match.company)}
                </div>
              </div>
              <span class="role-pill role-pill--contact">CSV</span>
            </div>
          `;
        }
      }
    }

    html += `<div class="sidebar__section-title">Loaded Profiles (${state.profiles.length})</div>`;
    for (const p of state.profiles) {
      html += `
        <div class="profile-chip">
          <div class="profile-chip__info">
            <div class="profile-chip__name">${escapeHtml(p.name)}</div>
            <span class="role-pill role-pill--${p.role}">${formatRole(p.role)}</span>
          </div>
          <button class="btn btn--ghost btn--sm" data-remove-id="${escapeHtml(p.id)}" title="Remove profile">Remove</button>
        </div>
      `;
    }

    sidebarContent.innerHTML = html;

    sidebarContent.querySelectorAll("[data-node-id]").forEach(card => {
      card.addEventListener("click", () => {
        selectedNodeId = card.dataset.nodeId;
        GraphRenderer.setSelectedNode(selectedNodeId);
        activeTab = "details";
        renderSidebar();
      });
    });

    sidebarContent.querySelectorAll("[data-remove-id]").forEach(btn => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        removeProfile(btn.dataset.removeId);
      });
    });
  }

  function renderDetailsTab(overlaps) {
    const node = state.graph.nodes.find(n => n.id === selectedNodeId);
    if (!node) {
      sidebarContent.innerHTML = `
        <div class="detail-card">
          <div style="font-size: 13px; color: var(--text-secondary); line-height: 1.5;">
            Click any person, school, or company node on the graph (or an overlap card) to inspect timelines and shared connections.
          </div>
        </div>
      `;
      return;
    }

    const nodeMap = new Map(state.graph.nodes.map(n => [n.id, n]));
    let html = "";

    if (node.type === "person") {
      const roleLabel = formatRole(node.role);
      html += `
        <div class="detail-card">
          <div class="detail-meta">
            <span class="role-pill role-pill--${node.role || "contact"}">${roleLabel}</span>
          </div>
          <div class="detail-card__title">${escapeHtml(node.label)}</div>
          ${node.metadata?.headline ? `<div style="font-size: 13px; color: var(--text-secondary); margin-bottom: 8px;">${escapeHtml(node.metadata.headline)}</div>` : ""}
          ${node.url ? `<a class="detail-link" href="${escapeHtml(node.url)}" target="_blank" rel="noopener">${escapeHtml(node.url)}</a>` : ""}
        </div>
      `;

      const edges = state.graph.edges.filter(e => e.source === node.id);
      const schools = edges.filter(e => nodeMap.get(e.target)?.type === "school");
      const companies = edges.filter(e => nodeMap.get(e.target)?.type === "company");

      if (companies.length) {
        html += `<div class="sidebar__section-title">Work Experience</div>`;
        for (const e of companies) {
          const target = nodeMap.get(e.target);
          html += `
            <div class="timeline-item timeline-item--${node.role || "contact"}" style="cursor:pointer" data-jump-node="${escapeHtml(target.id)}">
              <div class="timeline-item__top">
                <span class="timeline-item__person">${escapeHtml(target.label)}</span>
                <span class="entity-badge entity-badge--company">company</span>
              </div>
              <div class="timeline-item__role">${escapeHtml(e.label)}</div>
              ${e.years_display ? `<div class="timeline-item__years">${escapeHtml(e.years_display)}</div>` : ""}
            </div>
          `;
        }
      }

      if (schools.length) {
        html += `<div class="sidebar__section-title">Education</div>`;
        for (const e of schools) {
          const target = nodeMap.get(e.target);
          html += `
            <div class="timeline-item timeline-item--${node.role || "contact"}" style="cursor:pointer" data-jump-node="${escapeHtml(target.id)}">
              <div class="timeline-item__top">
                <span class="timeline-item__person">${escapeHtml(target.label)}</span>
                <span class="entity-badge entity-badge--school">school</span>
              </div>
              <div class="timeline-item__role">${escapeHtml(e.label)}</div>
              ${e.years_display ? `<div class="timeline-item__years">${escapeHtml(e.years_display)}</div>` : ""}
            </div>
          `;
        }
      }

      if (node.metadata?.sources && node.metadata.sources.length > 0) {
        html += `<div class="sidebar__section-title">Public Sources</div>`;
        html += `<div class="detail-card">`;
        for (const s of node.metadata.sources) {
          html += `<div style="margin-bottom: 4px;"><a class="detail-link" href="${escapeHtml(s.url)}" target="_blank" rel="noopener">${escapeHtml(s.title)}</a></div>`;
        }
        html += `</div>`;
      }
    } else {
      const overlapEntry = overlaps.find(o => o.entity.id === node.id);
      const connectedEdges = state.graph.edges
        .filter(e => e.target === node.id)
        .map(e => ({ edge: e, person: nodeMap.get(e.source) }))
        .filter(item => item.person);

      html += `
        <div class="detail-card">
          <div class="detail-meta">
            <span class="entity-badge entity-badge--${node.type}">${node.type}</span>
          </div>
          <div class="detail-card__title">${escapeHtml(node.label)}</div>
          ${overlapEntry?.yearOverlap
            ? `<div class="overlap-pill overlap-pill--exact">${escapeHtml(overlapEntry.yearOverlap.label)}</div>`
            : overlapEntry
              ? `<div class="overlap-pill overlap-pill--shared">${overlapEntry.peopleCount} profiles overlapped here</div>`
              : `<div style="font-size: 12.5px; color: var(--text-secondary);">Connected to 1 profile</div>`
          }
        </div>
      `;

      html += `<div class="sidebar__section-title">Connected Profiles &amp; Dates (${connectedEdges.length})</div>`;
      for (const { edge, person } of connectedEdges) {
        html += `
          <div class="timeline-item timeline-item--${person.role || "contact"}" style="cursor:pointer" data-jump-node="${escapeHtml(person.id)}">
            <div class="timeline-item__top">
              <span class="timeline-item__person">${escapeHtml(person.label)}</span>
              <span class="role-pill role-pill--${person.role || "contact"}">${formatRole(person.role)}</span>
            </div>
            <div class="timeline-item__role">${escapeHtml(edge.label)}</div>
            <div class="timeline-item__years">${edge.years_display ? escapeHtml(edge.years_display) : "Dates not listed"}</div>
          </div>
        `;
      }
    }

    sidebarContent.innerHTML = html;

    sidebarContent.querySelectorAll("[data-jump-node]").forEach(el => {
      el.addEventListener("click", () => {
        selectedNodeId = el.dataset.jumpNode;
        GraphRenderer.setSelectedNode(selectedNodeId);
        renderSidebar();
      });
    });
  }

  tabOverlaps.addEventListener("click", () => {
    activeTab = "overlaps";
    renderSidebar();
  });

  tabDetails.addEventListener("click", () => {
    activeTab = "details";
    renderSidebar();
  });

  // ---- 1-Go Launchpad Actions ----
  btnLoadSample.addEventListener("click", async () => {
    if (isLoading) return;
    isLoading = true;
    launchpadSpinner.classList.add("active");
    launchpadError.textContent = "";

    try {
      const [networkResp, founderRes] = await Promise.all([
        fetch("/api/sample-network").then(r => r.json()),
        extractSingleProfile({
          urlOrQuery: "https://www.linkedin.com/in/rohan-kapoor-founder",
          role: "founder",
        }),
      ]);

      for (const p of (networkResp.profiles || [])) {
        mergeIntoState(p);
      }
      mergeIntoState(founderRes);
      activeTab = "overlaps";
      refreshUI();
    } catch (err) {
      launchpadError.textContent = err.message;
    } finally {
      isLoading = false;
      launchpadSpinner.classList.remove("active");
    }
  });

  async function runOneGoAnalysis() {
    if (isLoading) return;
    const queryVal = founderQueryInput.value.trim();
    if (!queryVal) {
      launchpadError.textContent = "Enter a Founder LinkedIn URL or Name + Company.";
      return;
    }

    isLoading = true;
    launchpadSpinner.classList.add("active");
    launchpadError.textContent = "";

    try {
      const res = await extractSingleProfile({
        urlOrQuery: queryVal,
        role: "founder",
      });

      if (res.status === "blocked_need_text") {
        openModalWithBlockedFallback(queryVal, "founder", res.message);
        return;
      }

      mergeIntoState(res);
      activeTab = computeOverlaps().length > 0 ? "overlaps" : "details";
      if (!selectedNodeId && res.graph?.nodes?.length) {
        selectedNodeId = res.graph.nodes[0].id;
      }
      refreshUI();
    } catch (err) {
      launchpadError.textContent = err.message;
    } finally {
      isLoading = false;
      launchpadSpinner.classList.remove("active");
    }
  }

  btnAnalyzeFounder.addEventListener("click", runOneGoAnalysis);
  founderQueryInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") runOneGoAnalysis();
  });

  // ---- CSV Import ----
  function triggerCsvUpload() {
    csvFileInput.value = "";
    csvFileInput.click();
  }

  btnUploadCsv.addEventListener("click", triggerCsvUpload);
  btnLaunchpadCsv.addEventListener("click", triggerCsvUpload);

  csvFileInput.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    try {
      const csvText = await file.text();
      const resp = await fetch("/api/import-csv", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ csv_text: csvText }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Could not parse Connections.csv");
      }

      state.csvConnections = data.connections || [];
      matchCsvConnectionsToCompanies();
      saveState();
      refreshUI();
    } catch (err) {
      launchpadError.textContent = err.message;
    }
  });

  // ---- Add Profile Modal ----
  function openModal(role = "founder") {
    modalRole = role;
    updateRoleSelectorUI();
    inputUrl.value = "";
    inputRawText.value = "";
    pasteFallback.classList.remove("visible");
    modalError.textContent = "";
    modal.classList.add("open");
    setTimeout(() => inputUrl.focus(), 140);
  }

  function openModalWithBlockedFallback(queryVal, role, message) {
    if (state.graph.nodes.length > 0) {
      refreshUI();
    }
    modalRole = role;
    updateRoleSelectorUI();
    inputUrl.value = queryVal;
    inputRawText.value = "";
    pasteFallbackHint.textContent = message;
    pasteFallback.classList.add("visible");
    modalError.textContent = "";
    modal.classList.add("open");
    setTimeout(() => inputRawText.focus(), 140);
  }

  function closeModal() {
    modal.classList.remove("open");
    modalError.textContent = "";
  }

  function updateRoleSelectorUI() {
    roleSelector.querySelectorAll(".role-option").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.role === modalRole);
    });
  }

  roleSelector.addEventListener("click", (e) => {
    const btn = e.target.closest(".role-option");
    if (!btn) return;
    modalRole = btn.dataset.role;
    updateRoleSelectorUI();
  });

  btnAdd.addEventListener("click", () => openModal("founder"));
  btnLaunchpadLp.addEventListener("click", () => openModal("lp"));
  btnCancel.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  btnSubmit.addEventListener("click", submitModalProfile);
  inputUrl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !pasteFallback.classList.contains("visible")) {
      submitModalProfile();
    }
  });

  async function submitModalProfile() {
    if (isLoading) return;
    const urlOrQuery = inputUrl.value.trim();
    const rawText = inputRawText.value.trim();

    if (!urlOrQuery && !rawText) {
      modalError.textContent = "Please enter a LinkedIn URL, Name + Company, or paste profile text.";
      return;
    }

    isLoading = true;
    spinner.classList.add("active");
    modalError.textContent = "";

    try {
      const res = await extractSingleProfile({
        urlOrQuery,
        rawText,
        role: modalRole,
      });

      if (res.status === "blocked_need_text") {
        pasteFallbackHint.textContent = res.message;
        pasteFallback.classList.add("visible");
        setTimeout(() => inputRawText.focus(), 100);
        return;
      }

      mergeIntoState(res);
      activeTab = computeOverlaps().length > 0 ? "overlaps" : "details";
      if (!selectedNodeId && res.graph?.nodes?.length) {
        selectedNodeId = res.graph.nodes[0].id;
      }
      refreshUI();
      closeModal();
    } catch (err) {
      modalError.textContent = err.message;
    } finally {
      isLoading = false;
      spinner.classList.remove("active");
    }
  }

  // ---- Bookmarklet Modal ----
  function buildBookmarkletHref() {
    const appOrigin = window.location.origin;
    const code = `(function(){
      if(!location.hostname.includes('linkedin.com')){alert('Open a LinkedIn profile page first.');return;}
      var h1=document.querySelector('h1');
      var name=h1?h1.innerText.trim():document.title.split('|')[0].trim();
      var expEl=document.getElementById('experience');
      var eduEl=document.getElementById('education');
      var exp=expEl&&expEl.closest('section')?expEl.closest('section').innerText:'';
      var edu=eduEl&&eduEl.closest('section')?eduEl.closest('section').innerText:'';
      var text=name+'\\n\\nExperience\\n'+exp+'\\n\\nEducation\\n'+edu;
      var mutuals=[];
      document.querySelectorAll('a[href*="/in/"]').forEach(function(a){
        var t=a.innerText.trim();
        if(t&&t.length>2&&t.length<45&&t!==name&&!t.includes('View')&&mutuals.length<12&&mutuals.indexOf(t)===-1){
          if(a.closest('[class*="mutual"]')||a.closest('[data-view-name*="mutual"]')){mutuals.push(t);}
        }
      });
      var payload={url:location.href.split('?')[0],raw_text:text.slice(0,12000),mutual_connections:mutuals};
      window.open('${appOrigin}/?import='+encodeURIComponent(JSON.stringify(payload)),'_blank');
    })();`;
    return "javascript:" + encodeURIComponent(code.replace(/\s+/g, " "));
  }

  btnBookmarklet.addEventListener("click", () => {
    bookmarkletLink.href = buildBookmarkletHref();
    bookmarkletModal.classList.add("open");
  });

  btnCloseBookmarklet.addEventListener("click", () => bookmarkletModal.classList.remove("open"));
  bookmarkletModal.addEventListener("click", (e) => {
    if (e.target === bookmarkletModal) bookmarkletModal.classList.remove("open");
  });

  // ---- Toolbar Controls ----
  btnClear.addEventListener("click", () => {
    state = { profiles: [], csvConnections: state.csvConnections, graph: { nodes: [], edges: [] } };
    selectedNodeId = null;
    saveState();
    searchInput.value = "";
    GraphRenderer.setSearch("");
    filterToggles.querySelectorAll(".filter-btn").forEach(b => b.classList.add("active"));
    GraphRenderer.setHiddenTypes([]);
    refreshUI();
  });

  btnExportPng.addEventListener("click", () => {
    if (state.graph.nodes.length === 0) return;
    GraphRenderer.exportPNG();
  });

  btnExportJson.addEventListener("click", () => {
    if (state.graph.nodes.length === 0) return;
    const payload = {
      exported_at: new Date().toISOString(),
      profiles: state.profiles,
      overlaps: computeOverlaps().map(o => ({
        institution: o.entity.label,
        type: o.entity.type,
        year_overlap: o.yearOverlap?.label || null,
        connections: o.connections.map(c => ({
          person: c.person.label,
          role: c.person.role,
          title_or_degree: c.edge.label,
          years: c.edge.years_display,
        })),
      })),
      graph: state.graph,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.download = "blume-diligence-report.json";
    a.href = url;
    a.click();
    URL.revokeObjectURL(url);
  });

  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      GraphRenderer.setSearch(searchInput.value);
    }, 120);
  });

  filterToggles.addEventListener("click", (e) => {
    const btn = e.target.closest(".filter-btn");
    if (!btn) return;
    btn.classList.toggle("active");

    const hidden = [];
    filterToggles.querySelectorAll(".filter-btn").forEach(b => {
      if (!b.classList.contains("active")) hidden.push(b.dataset.type);
    });
    GraphRenderer.setHiddenTypes(hidden);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal();
      bookmarkletModal.classList.remove("open");
      endTour();
    }
  });

  // ---- Interactive Step-by-Step Spotlight Tour ----
  const TOUR_STEPS = [
    {
      getTarget: () => state.graph.nodes.length === 0
        ? document.getElementById("tourLaunchpadTarget")
        : document.getElementById("btnAdd"),
      title: "1. Analyze Any Founder in One Go",
      body: "Paste a founder's LinkedIn URL or simply type 'Founder Name, Company'. Gemini Search Grounding pulls public career and education data automatically.",
    },
    {
      getTarget: () => state.graph.nodes.length === 0
        ? document.getElementById("btnLaunchpadCsv")
        : document.getElementById("btnUploadCsv"),
      title: "2. Seed Your Base Network",
      body: "Upload your LinkedIn Connections.csv once, add your LP profile, or load the Blume sample network. Every founder search automatically matches against it.",
    },
    {
      getTarget: () => state.graph.nodes.length === 0
        ? document.getElementById("btnLoadSample")
        : document.getElementById("sidebar"),
      title: "3. Inspect Overlaps & Warm Intros",
      body: "Shared schools and companies highlight with a red ring. Click any overlap card in the sidebar to see exact overlapping years and matching contacts.",
    },
    {
      getTarget: () => document.getElementById("toolbarControls"),
      title: "4. Filter, Search & Export",
      body: "Filter between People, Companies, and Schools, search nodes, or export PNG and JSON diligence reports.",
    },
  ];

  function startTour() {
    currentTourIndex = 0;
    tourOverlay.classList.add("active");
    renderTourStep();
  }

  function endTour() {
    tourOverlay.classList.remove("active");
    localStorage.setItem(TOUR_DONE_KEY, "1");
  }

  function renderTourStep() {
    const step = TOUR_STEPS[currentTourIndex];
    const target = step.getTarget();

    tourStepLabel.textContent = `Step ${currentTourIndex + 1} of ${TOUR_STEPS.length}`;
    tourTitle.textContent = step.title;
    tourBody.textContent = step.body;
    tourPrev.style.display = currentTourIndex === 0 ? "none" : "inline-flex";
    tourNext.textContent = currentTourIndex === TOUR_STEPS.length - 1 ? "Done" : "Next";

    if (!target) return;
    const rect = target.getBoundingClientRect();
    const pad = 6;

    tourSpotlight.style.top = `${Math.max(4, rect.top - pad)}px`;
    tourSpotlight.style.left = `${Math.max(4, rect.left - pad)}px`;
    tourSpotlight.style.width = `${Math.min(window.innerWidth - 8, rect.width + pad * 2)}px`;
    tourSpotlight.style.height = `${Math.min(window.innerHeight - 8, rect.height + pad * 2)}px`;

    const popW = 320;
    const popH = 190;
    let popTop = rect.bottom + 14;
    let popLeft = rect.left;

    if (popTop + popH > window.innerHeight - 12) {
      popTop = Math.max(12, rect.top - popH - 14);
    }
    if (popLeft + popW > window.innerWidth - 12) {
      popLeft = Math.max(12, window.innerWidth - popW - 14);
    }
    popLeft = Math.max(12, popLeft);

    tourPopover.style.top = `${popTop}px`;
    tourPopover.style.left = `${popLeft}px`;
  }

  btnTour.addEventListener("click", startTour);
  tourSkip.addEventListener("click", endTour);
  tourPrev.addEventListener("click", () => {
    if (currentTourIndex > 0) {
      currentTourIndex--;
      renderTourStep();
    }
  });
  tourNext.addEventListener("click", () => {
    if (currentTourIndex < TOUR_STEPS.length - 1) {
      currentTourIndex++;
      renderTourStep();
    } else {
      endTour();
    }
  });
  window.addEventListener("resize", () => {
    if (tourOverlay.classList.contains("active")) renderTourStep();
  });

  // ---- Helpers ----
  function formatRole(role) {
    if (role === "lp") return "LP";
    if (role === "founder") return "Founder";
    return "Contact";
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ---- Boot ----
  loadState();
  refreshUI();

  (async function handleBookmarkletImport() {
    const params = new URLSearchParams(window.location.search);
    const rawImport = params.get("import");
    if (!rawImport) return;
    window.history.replaceState({}, "", window.location.pathname);

    try {
      const payload = JSON.parse(rawImport);
      const role = state.profiles.length === 0 ? "lp" : "founder";
      const res = await extractSingleProfile({
        urlOrQuery: payload.url,
        rawText: payload.raw_text,
        mutualConnections: payload.mutual_connections || [],
        role,
      });
      if (res.status === "ok") {
        mergeIntoState(res);
        activeTab = computeOverlaps().length > 0 ? "overlaps" : "details";
        refreshUI();
      }
    } catch {}
  })();

  if (!localStorage.getItem(TOUR_DONE_KEY)) {
    setTimeout(startTour, 350);
  }
})();
