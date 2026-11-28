/**
 * app.js -- Blume LP Diligence Network controller
 *
 * Manages:
 *   - Two-role onboarding (LP vs Founder) + adding extra contacts
 *   - Graph merging & localStorage persistence
 *   - Exact year-overlap calculation across shared schools & companies
 *   - Sidebar with Overlaps tab and Node & Timeline detail tab
 *   - Blocked-LinkedIn paste-text AI fallback
 *   - Interactive step-by-step spotlight tour for first-time users
 *   - PNG & JSON exports
 */

(function () {
  "use strict";

  const STORAGE_KEY = "blume_diligence_state_v1";
  const AI_KEY_STORAGE = "blume_gemini_api_key";
  const TOUR_DONE_KEY = "blume_tour_completed_v1";

  // ---- DOM refs ----
  const emptyState       = document.getElementById("emptyState");
  const lpUrlInput       = document.getElementById("lpUrlInput");
  const founderUrlInput  = document.getElementById("founderUrlInput");
  const launchpadError   = document.getElementById("launchpadError");
  const launchpadSpinner = document.getElementById("launchpadSpinner");
  const btnLoadSample    = document.getElementById("btnLoadSample");
  const btnCompare       = document.getElementById("btnCompare");

  const legend           = document.getElementById("legend");
  const sidebar          = document.getElementById("sidebar");
  const tabOverlaps      = document.getElementById("tabOverlaps");
  const tabDetails       = document.getElementById("tabDetails");
  const sidebarContent   = document.getElementById("sidebarContent");

  const searchInput      = document.getElementById("searchInput");
  const filterToggles    = document.getElementById("filterToggles");
  const btnAdd           = document.getElementById("btnAdd");
  const btnClear         = document.getElementById("btnClear");
  const btnExportPng     = document.getElementById("btnExportPng");
  const btnExportJson    = document.getElementById("btnExportJson");
  const btnTour          = document.getElementById("btnTour");
  const btnBookmarklet   = document.getElementById("btnBookmarklet");

  // Add Profile Modal
  const modal            = document.getElementById("modal");
  const roleSelector     = document.getElementById("roleSelector");
  const inputUrl         = document.getElementById("inputUrl");
  const pasteFallback    = document.getElementById("pasteFallback");
  const pasteFallbackHint = document.getElementById("pasteFallbackHint");
  const inputRawText     = document.getElementById("inputRawText");
  const modalError       = document.getElementById("modalError");
  const spinner          = document.getElementById("spinner");
  const btnCancel        = document.getElementById("btnCancel");
  const btnSubmit        = document.getElementById("btnSubmit");

  // Bookmarklet Modal
  const bookmarkletModal    = document.getElementById("bookmarkletModal");
  const bookmarkletLink     = document.getElementById("bookmarkletLink");
  const btnCloseBookmarklet = document.getElementById("btnCloseBookmarklet");

  // Tour
  const tourOverlay      = document.getElementById("tourOverlay");
  const tourSpotlight    = document.getElementById("tourSpotlight");
  const tourPopover      = document.getElementById("tourPopover");
  const tourStepLabel    = document.getElementById("tourStepLabel");
  const tourTitle        = document.getElementById("tourTitle");
  const tourBody         = document.getElementById("tourBody");
  const tourSkip         = document.getElementById("tourSkip");
  const tourPrev         = document.getElementById("tourPrev");
  const tourNext         = document.getElementById("tourNext");

  // ---- Application state ----
  let state = {
    profiles: [], // [{ id, name, url, role, source }]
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
          state = parsed;
        }
      }
    } catch {}
  }

  function getGeminiKey() {
    return (localStorage.getItem(AI_KEY_STORAGE) || "").trim();
  }

  // ---- Graph merging ----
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

    saveState();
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
      byEntity[entity.id].connections.push({
        person,
        edge,
      });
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

    // Sort overlaps: exact time overlaps first, then by connection count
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

  // ---- Backend API call ----
  async function extractSingleProfile({ url, rawText, role, mutualConnections }) {
    const resp = await fetch("/api/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: url || null,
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
  function refreshUI() {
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
            No overlapping institutions yet. Add another profile (e.g. an LP, co-founder, or advisor) to uncover shared paths.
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
          : `<div class="overlap-pill overlap-pill--shared">${item.peopleCount} profiles connected</div>`;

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
    } else {
      // School or Company node -- show dedicated Overlap Timeline breakdown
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

  // ---- Launchpad Actions (LP + Founder) ----
  btnLoadSample.addEventListener("click", async () => {
    if (isLoading) return;
    isLoading = true;
    launchpadSpinner.classList.add("active");
    launchpadError.textContent = "";

    try {
      const lpRes = await extractSingleProfile({
        url: "https://www.linkedin.com/in/ananya-mehta-lp",
        role: "lp",
      });
      const founderRes = await extractSingleProfile({
        url: "https://www.linkedin.com/in/rohan-kapoor-founder",
        role: "founder",
      });

      mergeIntoState(lpRes);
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

  btnCompare.addEventListener("click", async () => {
    if (isLoading) return;
    const lpUrl = lpUrlInput.value.trim();
    const founderUrl = founderUrlInput.value.trim();

    if (!lpUrl && !founderUrl) {
      launchpadError.textContent = "Enter at least one LinkedIn URL or load the sample comparison.";
      return;
    }

    isLoading = true;
    launchpadSpinner.classList.add("active");
    launchpadError.textContent = "";

    try {
      if (lpUrl) {
        const res = await extractSingleProfile({ url: lpUrl, role: "lp" });
        if (res.status === "blocked_need_text") {
          openModalWithBlockedFallback(lpUrl, "lp", res.message);
          return;
        }
        mergeIntoState(res);
      }

      if (founderUrl) {
        const res = await extractSingleProfile({ url: founderUrl, role: "founder" });
        if (res.status === "blocked_need_text") {
          openModalWithBlockedFallback(founderUrl, "founder", res.message);
          return;
        }
        mergeIntoState(res);
      }

      activeTab = "overlaps";
      refreshUI();
    } catch (err) {
      launchpadError.textContent = err.message;
    } finally {
      isLoading = false;
      launchpadSpinner.classList.remove("active");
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

  function openModalWithBlockedFallback(url, role, message) {
    if (state.graph.nodes.length > 0) {
      refreshUI();
    }
    modalRole = role;
    updateRoleSelectorUI();
    inputUrl.value = url;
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
    const url = inputUrl.value.trim();
    const rawText = inputRawText.value.trim();

    if (!url && !rawText) {
      modalError.textContent = "Please enter a LinkedIn URL or paste profile text.";
      return;
    }

    isLoading = true;
    spinner.classList.add("active");
    modalError.textContent = "";

    try {
      const res = await extractSingleProfile({
        url,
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
    state = { profiles: [], graph: { nodes: [], edges: [] } };
    selectedNodeId = null;
    localStorage.removeItem(STORAGE_KEY);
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
      title: "1. Add LP & Founder Profiles",
      body: "Start by entering your LinkedIn URL (LP) and the founder's URL. If LinkedIn blocks a direct fetch, you can paste the copied profile text and Gemini AI will parse their schools and companies automatically.",
    },
    {
      getTarget: () => state.graph.nodes.length === 0
        ? document.getElementById("btnLoadSample")
        : document.getElementById("graphContainer"),
      title: "2. Spot Glowing Overlaps",
      body: "Shared schools and companies automatically merge and light up with a red ring. Hover any edge to inspect roles and years, or drag nodes to explore.",
    },
    {
      getTarget: () => state.graph.nodes.length === 0
        ? document.getElementById("btnAdd")
        : document.getElementById("sidebar"),
      title: "3. Inspect Shared Timelines",
      body: "The diligence sidebar lists every overlapping institution and calculates exact year overlaps (for example, '2018 - 2021'). Click an overlap to view every connected person's timeline.",
    },
    {
      getTarget: () => document.getElementById("toolbarControls"),
      title: "4. Filter, Search & Export",
      body: "Filter between People, Companies, and Schools, search any node, configure a free Gemini AI key, or export your diligence graph as PNG or JSON. Your session is saved automatically.",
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

    // Position popover cleanly near the spotlight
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

  // Handle 1-click bookmarklet import (?import=...)
  (async function handleBookmarkletImport() {
    const params = new URLSearchParams(window.location.search);
    const rawImport = params.get("import");
    if (!rawImport) return;
    window.history.replaceState({}, "", window.location.pathname);

    try {
      const payload = JSON.parse(rawImport);
      const role = state.profiles.length === 0 ? "lp" : "founder";
      const res = await extractSingleProfile({
        url: payload.url,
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
