/**
 * graph.js -- D3 force-directed graph renderer for Blume LP Diligence
 *
 * Visual encoding:
 *   - LP node:      Notion Purple (#6940a5)
 *   - Founder node: Notion Blue (#2383e2)
 *   - Contact node: Charcoal (#37352f)
 *   - Company node: Notion Teal (#0f7b6c)
 *   - School node:  Notion Orange (#d9730d)
 *   - Overlapping Company/School: Glowing coral halo ring + bold label
 *
 * Interactions:
 *   - Drag nodes, zoom/pan
 *   - Edge labels appear on node hover (with years if available)
 *   - Pulse animation when new nodes appear
 *   - Search highlight & type filtering
 *   - PNG export
 */

const GraphRenderer = (() => {
  const ROLE_COLORS = {
    lp:      "#6940a5",
    founder: "#2383e2",
    contact: "#37352f",
  };

  const TYPE_COLORS = {
    company: "#0f7b6c",
    school:  "#d9730d",
  };

  const BASE_RADIUS = {
    person:  12,
    company: 9,
    school:  9,
  };

  let svg, g, simulation;
  let nodeGroups, linkElements, edgeLabelElements;
  let currentNodes = [];
  let currentLinks = [];
  let rawGraphData = null;
  let onNodeClick = null;
  let selectedNodeId = null;
  let width = 800;
  let height = 600;
  let hiddenTypes = new Set();
  let searchTerm = "";

  function getNodeColor(d) {
    if (d.type === "person") {
      return ROLE_COLORS[d.role] || ROLE_COLORS.contact;
    }
    return TYPE_COLORS[d.type] || "#787774";
  }

  function getRadius(d) {
    const base = BASE_RADIUS[d.type] || 8;
    const bonus = Math.min((d._connectionCount || 1) - 1, 4) * 2.2;
    return base + bonus;
  }

  function init(svgSelector, { onClick } = {}) {
    onNodeClick = onClick || null;
    svg = d3.select(svgSelector);
    const container = svg.node().parentElement;
    width = container.clientWidth || 800;
    height = container.clientHeight || 600;

    svg.attr("viewBox", [0, 0, width, height]);

    const zoom = d3.zoom()
      .scaleExtent([0.25, 4])
      .on("zoom", (event) => {
        g.attr("transform", event.transform);
      });

    svg.call(zoom);
    g = svg.append("g");

    g.append("g").attr("class", "links");
    g.append("g").attr("class", "edge-labels");
    g.append("g").attr("class", "nodes");

    simulation = d3.forceSimulation()
      .force("link", d3.forceLink().id(d => d.id).distance(120))
      .force("charge", d3.forceManyBody().strength(-280))
      .force("center", d3.forceCenter(width / 2, height / 2))
      .force("collision", d3.forceCollide().radius(d => getRadius(d) + 20))
      .on("tick", ticked);

    window.addEventListener("resize", resize);
  }

  function resize() {
    if (!svg) return;
    const container = svg.node().parentElement;
    if (!container) return;
    const newW = container.clientWidth || 800;
    const newH = container.clientHeight || 600;
    if (newW === 0 || newH === 0) return;
    width = newW;
    height = newH;
    svg.attr("viewBox", [0, 0, width, height]);
    simulation.force("center", d3.forceCenter(width / 2, height / 2));
    simulation.alpha(0.15).restart();
  }

  function computeNodeStats(graphData) {
    const peopleByEntity = {};
    const degreeCounts = {};

    const nodeMap = new Map(graphData.nodes.map(n => [n.id, n]));
    for (const edge of graphData.edges) {
      degreeCounts[edge.source] = (degreeCounts[edge.source] || 0) + 1;
      degreeCounts[edge.target] = (degreeCounts[edge.target] || 0) + 1;

      const srcNode = nodeMap.get(edge.source);
      const tgtNode = nodeMap.get(edge.target);
      if (srcNode && srcNode.type === "person" && tgtNode && tgtNode.type !== "person") {
        if (!peopleByEntity[tgtNode.id]) peopleByEntity[tgtNode.id] = new Set();
        peopleByEntity[tgtNode.id].add(srcNode.id);
      }
    }

    return { peopleByEntity, degreeCounts };
  }

  function getFilteredData() {
    if (!rawGraphData) return { nodes: [], edges: [] };
    const visibleNodes = rawGraphData.nodes.filter(n => !hiddenTypes.has(n.type));
    const visibleIds = new Set(visibleNodes.map(n => n.id));
    const visibleEdges = rawGraphData.edges.filter(
      e => visibleIds.has(e.source) && visibleIds.has(e.target)
    );
    return { nodes: visibleNodes, edges: visibleEdges };
  }

  function update(graphData) {
    if (!graphData) return;
    rawGraphData = graphData;

    const { peopleByEntity, degreeCounts } = computeNodeStats(graphData);
    const filtered = getFilteredData();
    const prevIds = new Set(currentNodes.map(n => n.id));
    const existingMap = new Map(currentNodes.map(n => [n.id, n]));

    currentNodes = filtered.nodes.map(n => {
      const existing = existingMap.get(n.id);
      const connectedPeopleCount = peopleByEntity[n.id] ? peopleByEntity[n.id].size : 0;
      const isOverlap = n.type !== "person" && connectedPeopleCount >= 2;
      const connCount = degreeCounts[n.id] || 1;

      if (existing) {
        return Object.assign(existing, {
          label: n.label,
          type: n.type,
          role: n.role,
          url: n.url,
          metadata: n.metadata,
          _connectionCount: connCount,
          _isOverlap: isOverlap,
          _isNew: false,
        });
      }
      return {
        ...n,
        x: width / 2 + (Math.random() - 0.5) * 120,
        y: height / 2 + (Math.random() - 0.5) * 120,
        _connectionCount: connCount,
        _isOverlap: isOverlap,
        _isNew: !prevIds.has(n.id),
      };
    });

    const nodeMap = new Map(currentNodes.map(n => [n.id, n]));
    currentLinks = filtered.edges
      .filter(e => nodeMap.has(e.source) && nodeMap.has(e.target))
      .map(e => ({
        source: e.source,
        target: e.target,
        label: e.label,
        years_display: e.years_display || "",
      }));

    render();
  }

  function render() {
    // Links
    const linkGroup = g.select(".links");
    linkElements = linkGroup
      .selectAll("line")
      .data(currentLinks, d => `${d.source.id || d.source}-${d.target.id || d.target}-${d.label}`)
      .join(
        enter => enter.append("line")
          .attr("stroke", "rgba(55, 53, 47, 0.16)")
          .attr("stroke-width", 1.3)
          .attr("opacity", 0)
          .call(el => el.transition().duration(350).attr("opacity", 0.75)),
        update => update,
        exit => exit.transition().duration(200).attr("opacity", 0).remove()
      );

    // Edge labels (hover-only)
    const edgeLabelGroup = g.select(".edge-labels");
    edgeLabelElements = edgeLabelGroup
      .selectAll("text")
      .data(currentLinks, d => `${d.source.id || d.source}-${d.target.id || d.target}-${d.label}`)
      .join(
        enter => enter.append("text")
          .text(d => d.years_display ? `${d.label} (${d.years_display})` : d.label)
          .attr("font-size", 10)
          .attr("fill", "#787774")
          .attr("text-anchor", "middle")
          .attr("pointer-events", "none")
          .attr("opacity", 0),
        update => update
          .text(d => d.years_display ? `${d.label} (${d.years_display})` : d.label),
        exit => exit.remove()
      );

    // Node groups (halo ring + main circle + label)
    const nodeLayer = g.select(".nodes");
    nodeGroups = nodeLayer
      .selectAll("g.node-item")
      .data(currentNodes, d => d.id)
      .join(
        enter => {
          const grp = enter.append("g")
            .attr("class", "node-item")
            .attr("cursor", "pointer")
            .call(drag())
            .on("click", (event, d) => {
              event.stopPropagation();
              setSelectedNode(d.id);
              if (onNodeClick) onNodeClick(d);
            })
            .on("mouseenter", (event, d) => {
              showTooltip(event, d);
              showEdgeLabels(d);
            })
            .on("mousemove", moveTooltip)
            .on("mouseleave", () => {
              hideTooltip();
              hideEdgeLabels();
            });

          // Glowing overlap halo ring
          grp.append("circle")
            .attr("class", "overlap-halo")
            .attr("r", d => getRadius(d) + 6)
            .attr("fill", "rgba(224, 62, 62, 0.08)")
            .attr("stroke", "#e03e3e")
            .attr("stroke-width", 2)
            .attr("opacity", d => d._isOverlap ? 0.9 : 0);

          // Main circle
          const mainCircle = grp.append("circle")
            .attr("class", "node-circle")
            .attr("r", 0)
            .attr("fill", d => getNodeColor(d))
            .attr("stroke", "#ffffff")
            .attr("stroke-width", 2);

          mainCircle.each(function (d) {
            const el = d3.select(this);
            const targetR = getRadius(d);
            if (d._isNew) {
              el.transition().duration(320).ease(d3.easeBackOut.overshoot(2))
                .attr("r", targetR * 1.5)
                .transition().duration(280).ease(d3.easeElasticOut)
                .attr("r", targetR);
            } else {
              el.transition().duration(350).attr("r", targetR);
            }
          });

          // Label
          grp.append("text")
            .attr("class", "node-label")
            .text(d => d.label)
            .attr("font-size", d => (d.type === "person" || d._isOverlap) ? 12 : 11)
            .attr("font-weight", d => (d.type === "person" || d._isOverlap) ? 600 : 400)
            .attr("fill", d => d._isOverlap ? "#37352f" : "#787774")
            .attr("text-anchor", "middle")
            .attr("dy", d => getRadius(d) + 16)
            .attr("pointer-events", "none");

          return grp;
        },
        update => {
          update.select(".overlap-halo")
            .transition().duration(250)
            .attr("r", d => getRadius(d) + 6)
            .attr("opacity", d => d._isOverlap ? 0.9 : 0);

          update.select(".node-circle")
            .transition().duration(250)
            .attr("fill", d => getNodeColor(d))
            .attr("r", d => getRadius(d));

          update.select(".node-label")
            .text(d => d.label)
            .attr("font-size", d => (d.type === "person" || d._isOverlap) ? 12 : 11)
            .attr("font-weight", d => (d.type === "person" || d._isOverlap) ? 600 : 400)
            .attr("fill", d => d._isOverlap ? "#37352f" : "#787774")
            .attr("dy", d => getRadius(d) + 16);

          return update;
        },
        exit => exit.transition().duration(200).attr("opacity", 0).remove()
      );

    applySearchHighlight();
    applySelectionRing();

    simulation.nodes(currentNodes);
    simulation.force("link").links(currentLinks);
    simulation.force("collision", d3.forceCollide().radius(d => getRadius(d) + 20));
    simulation.alpha(0.65).restart();
  }

  function setSelectedNode(nodeId) {
    selectedNodeId = nodeId;
    applySelectionRing();
  }

  function applySelectionRing() {
    if (!nodeGroups) return;
    nodeGroups.select(".node-circle")
      .attr("stroke", d => d.id === selectedNodeId ? "#2383e2" : "#ffffff")
      .attr("stroke-width", d => d.id === selectedNodeId ? 3 : 2);
  }

  function showEdgeLabels(hoveredNode) {
    if (!edgeLabelElements) return;
    edgeLabelElements
      .transition().duration(120)
      .attr("opacity", d => {
        const src = d.source.id || d.source;
        const tgt = d.target.id || d.target;
        return (src === hoveredNode.id || tgt === hoveredNode.id) ? 0.95 : 0;
      });
  }

  function hideEdgeLabels() {
    if (!edgeLabelElements) return;
    edgeLabelElements.transition().duration(120).attr("opacity", 0);
  }

  function setSearch(term) {
    searchTerm = (term || "").toLowerCase().trim();
    applySearchHighlight();
  }

  function applySearchHighlight() {
    if (!nodeGroups) return;

    if (!searchTerm) {
      nodeGroups.attr("opacity", 1);
      if (linkElements) linkElements.attr("opacity", 0.75);
      return;
    }

    const matchIds = new Set();
    currentNodes.forEach(n => {
      if (n.label.toLowerCase().includes(searchTerm)) {
        matchIds.add(n.id);
      }
    });

    nodeGroups.attr("opacity", d => matchIds.has(d.id) ? 1 : 0.16);
    if (linkElements) {
      linkElements.attr("opacity", d => {
        const src = d.source.id || d.source;
        const tgt = d.target.id || d.target;
        return (matchIds.has(src) || matchIds.has(tgt)) ? 0.75 : 0.08;
      });
    }
  }

  function setHiddenTypes(types) {
    hiddenTypes = new Set(types);
    if (rawGraphData) {
      update(rawGraphData);
    }
  }

  function ticked() {
    if (linkElements) {
      linkElements
        .attr("x1", d => d.source.x)
        .attr("y1", d => d.source.y)
        .attr("x2", d => d.target.x)
        .attr("y2", d => d.target.y);
    }

    if (edgeLabelElements) {
      edgeLabelElements
        .attr("x", d => (d.source.x + d.target.x) / 2)
        .attr("y", d => (d.source.y + d.target.y) / 2 - 4);
    }

    if (nodeGroups) {
      nodeGroups.attr("transform", d => `translate(${d.x}, ${d.y})`);
    }
  }

  function drag() {
    return d3.drag()
      .on("start", (event, d) => {
        if (!event.active) simulation.alphaTarget(0.3).restart();
        d.fx = d.x;
        d.fy = d.y;
      })
      .on("drag", (event, d) => {
        d.fx = event.x;
        d.fy = event.y;
      })
      .on("end", (event, d) => {
        if (!event.active) simulation.alphaTarget(0);
        d.fx = null;
        d.fy = null;
      });
  }

  function showTooltip(event, d) {
    const tip = document.getElementById("tooltip");
    if (d._isOverlap) {
      tip.textContent = `${d.label} (Shared Overlap)`;
    } else if (d.type === "person") {
      const roleLabel = d.role === "lp" ? "LP" : d.role === "founder" ? "Founder" : "Contact";
      tip.textContent = `${d.label} (${roleLabel})`;
    } else {
      tip.textContent = d.label;
    }
    tip.classList.add("visible");
  }

  function moveTooltip(event) {
    const tip = document.getElementById("tooltip");
    const rect = document.getElementById("graphContainer").getBoundingClientRect();
    tip.style.left = (event.clientX - rect.left + 12) + "px";
    tip.style.top = (event.clientY - rect.top - 8) + "px";
  }

  function hideTooltip() {
    document.getElementById("tooltip").classList.remove("visible");
  }

  function exportPNG() {
    const svgEl = document.getElementById("graphSvg");
    const serializer = new XMLSerializer();
    const svgStr = serializer.serializeToString(svgEl);

    const canvas = document.createElement("canvas");
    const scale = 2;
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, height);

    const img = new Image();
    const blob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);

    img.onload = () => {
      ctx.drawImage(img, 0, 0, width, height);
      URL.revokeObjectURL(url);

      const a = document.createElement("a");
      a.download = "blume-diligence-graph.png";
      a.href = canvas.toDataURL("image/png");
      a.click();
    };
    img.src = url;
  }

  return {
    init,
    update,
    resize,
    setSearch,
    setHiddenTypes,
    setSelectedNode,
    exportPNG,
  };
})();
