/**
 * graph.js -- Interactive Network Graph for Blume Radar
 *
 * Connects:
 *   Startup (blue) <-> Founder (charcoal) <-> School / Ex-Company (orange/teal) <-> Blume Partner (purple)
 * Shared bridge nodes light up with a red overlap ring.
 */

const RadarGraph = (() => {
  const COLORS = {
    startup: "#2383e2",
    founder: "#37352f",
    partner: "#6940a5",
    inst:    "#d9730d",
  };

  let svg, g, simulation;
  let width = 800;
  let height = 600;
  let onNodeClick = null;

  function init(selector, { onClick } = {}) {
    onNodeClick = onClick || null;
    svg = d3.select(selector);
    const parent = svg.node().parentElement;
    width = parent.clientWidth || 800;
    height = parent.clientHeight || 600;

    svg.attr("viewBox", [0, 0, width, height]);
    const zoom = d3.zoom().scaleExtent([0.25, 4]).on("zoom", e => g.attr("transform", e.transform));
    svg.call(zoom);

    g = svg.append("g");
    g.append("g").attr("class", "links");
    g.append("g").attr("class", "nodes");

    simulation = d3.forceSimulation()
      .force("link", d3.forceLink().id(d => d.id).distance(95))
      .force("charge", d3.forceManyBody().strength(-240))
      .force("center", d3.forceCenter(width / 2, height / 2))
      .force("collision", d3.forceCollide().radius(26));

    window.addEventListener("resize", resize);
  }

  function resize() {
    if (!svg) return;
    const parent = svg.node().parentElement;
    if (!parent) return;
    const w = parent.clientWidth || 800;
    const h = parent.clientHeight || 600;
    if (!w || !h) return;
    width = w;
    height = h;
    svg.attr("viewBox", [0, 0, width, height]);
    simulation.force("center", d3.forceCenter(width / 2, height / 2));
    simulation.alpha(0.2).restart();
  }

  function buildFromDealsAndPartners(deals, partners) {
    const nodesMap = new Map();
    const edges = [];

    const addNode = (id, label, kind, meta = {}) => {
      if (!nodesMap.has(id)) {
        nodesMap.set(id, { id, label, kind, meta, degree: 0 });
      }
      return nodesMap.get(id);
    };

    const norm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9]/g, "");

    // Add Blume Partners + their institutions
    for (const p of (partners || [])) {
      const pid = `partner_${norm(p.name)}`;
      addNode(pid, p.name, "partner", { role: p.headline });

      for (const edu of (p.education || [])) {
        if (!edu.school) continue;
        const iid = `inst_${norm(edu.school)}`;
        addNode(iid, edu.school, "inst");
        edges.push({ source: pid, target: iid });
      }
      for (const exp of (p.experiences || [])) {
        if (!exp.company || exp.company.toLowerCase().includes("blume")) continue;
        const iid = `inst_${norm(exp.company)}`;
        addNode(iid, exp.company, "inst");
        edges.push({ source: pid, target: iid });
      }
    }

    // Add Top Discovered Deals + Founders
    for (const deal of (deals || []).slice(0, 14)) {
      const did = `deal_${deal.id}`;
      addNode(did, deal.name, "startup", { deal });

      for (const f of (deal.founders || [])) {
        if (!f.name || f.name.toLowerCase() === "founding team") continue;
        const fid = `founder_${norm(f.name)}`;
        addNode(fid, f.name, "founder", { deal });
        edges.push({ source: did, target: fid });

        for (const s of (f.schools || [])) {
          const iid = `inst_${norm(s)}`;
          addNode(iid, s, "inst");
          edges.push({ source: fid, target: iid });
        }
        for (const c of (f.ex_companies || [])) {
          const iid = `inst_${norm(c)}`;
          addNode(iid, c, "inst");
          edges.push({ source: fid, target: iid });
        }
      }

      for (const w of (deal.warm_intros || [])) {
        const iid = `inst_${norm(w.via)}`;
        const pid = `partner_${norm(w.partner)}`;
        addNode(iid, w.via, "inst");
        if (nodesMap.has(pid)) {
          edges.push({ source: pid, target: iid });
          edges.push({ source: did, target: iid });
        }
      }
    }

    const nodes = Array.from(nodesMap.values());
    const validEdges = edges.filter(e => nodesMap.has(e.source) && nodesMap.has(e.target));
    for (const e of validEdges) {
      nodesMap.get(e.source).degree += 1;
      nodesMap.get(e.target).degree += 1;
    }

    render(nodes, validEdges);
  }

  function render(nodes, links) {
    resize();

    const linkEls = g.select(".links")
      .selectAll("line")
      .data(links)
      .join("line")
      .attr("stroke", "rgba(55, 53, 47, 0.16)")
      .attr("stroke-width", 1.2);

    const nodeEls = g.select(".nodes")
      .selectAll("g.node")
      .data(nodes, d => d.id)
      .join(enter => {
        const grp = enter.append("g")
          .attr("class", "node")
          .attr("cursor", "pointer")
          .on("click", (_, d) => {
            if (onNodeClick && d.meta?.deal) onNodeClick(d.meta.deal);
          })
          .on("mouseenter", (event, d) => showTip(event, d))
          .on("mousemove", moveTip)
          .on("mouseleave", hideTip)
          .call(d3.drag()
            .on("start", (e, d) => {
              if (!e.active) simulation.alphaTarget(0.3).restart();
              d.fx = d.x; d.fy = d.y;
            })
            .on("drag", (e, d) => { d.fx = e.x; d.fy = e.y; })
            .on("end", (e, d) => {
              if (!e.active) simulation.alphaTarget(0);
              d.fx = null; d.fy = null;
            })
          );

        grp.append("circle")
          .attr("r", d => (d.kind === "startup" ? 11 : 8) + Math.min(d.degree, 4) * 1.2 + 4)
          .attr("fill", "transparent")
          .attr("stroke", "#e03e3e")
          .attr("stroke-width", 2)
          .attr("opacity", d => (d.kind === "inst" && d.degree >= 2) ? 0.9 : 0);

        grp.append("circle")
          .attr("r", d => (d.kind === "startup" ? 11 : 8) + Math.min(d.degree, 4) * 1.2)
          .attr("fill", d => COLORS[d.kind] || "#787774")
          .attr("stroke", "#ffffff")
          .attr("stroke-width", 2);

        grp.append("text")
          .text(d => d.label)
          .attr("font-size", d => d.kind === "startup" ? 11.5 : 10.5)
          .attr("font-weight", d => (d.kind === "startup" || (d.kind === "inst" && d.degree >= 2)) ? 600 : 400)
          .attr("fill", "#37352f")
          .attr("text-anchor", "middle")
          .attr("dy", 22)
          .attr("pointer-events", "none");

        return grp;
      });

    simulation.nodes(nodes);
    simulation.force("link").links(links);
    simulation.on("tick", () => {
      linkEls
        .attr("x1", d => d.source.x)
        .attr("y1", d => d.source.y)
        .attr("x2", d => d.target.x)
        .attr("y2", d => d.target.y);
      nodeEls.attr("transform", d => `translate(${d.x}, ${d.y})`);
    });
    simulation.alpha(0.7).restart();
  }

  function showTip(event, d) {
    const tip = document.getElementById("tooltip");
    if (!tip) return;
    tip.textContent = `${d.label} (${d.kind})`;
    tip.classList.add("visible");
  }

  function moveTip(event) {
    const tip = document.getElementById("tooltip");
    const pane = document.getElementById("graphPane");
    if (!tip || !pane) return;
    const rect = pane.getBoundingClientRect();
    tip.style.left = (event.clientX - rect.left + 12) + "px";
    tip.style.top = (event.clientY - rect.top - 8) + "px";
  }

  function hideTip() {
    const tip = document.getElementById("tooltip");
    if (tip) tip.classList.remove("visible");
  }

  return { init, resize, buildFromDealsAndPartners };
})();
