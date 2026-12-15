(function () {
  // Mermaid (bundled locally, works offline)
  if (window.mermaid) {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "loose",
      theme: "base",
      themeVariables: {
        fontFamily: "Inter, -apple-system, Segoe UI, Roboto, sans-serif",
        fontSize: "14px",
        primaryColor: "#e0f2f1",
        primaryBorderColor: "#14b8a6",
        primaryTextColor: "#0f1f2e",
        lineColor: "#64748b",
        secondaryColor: "#f1f5f9",
        tertiaryColor: "#f8fafc",
        actorBkg: "#e0f2f1",
        actorBorder: "#0f766e",
        noteBkgColor: "#fff8ec",
        noteBorderColor: "#f59e0b",
        clusterBkg: "#f8fafc",
        clusterBorder: "#cbd5e1"
      },
      flowchart: { htmlLabels: true, curve: "basis", useMaxWidth: true },
      sequence: { useMaxWidth: true, mirrorActors: false, wrap: true },
      er: { useMaxWidth: true },
      state: { useMaxWidth: true }
    });
    mermaid.run({ querySelector: "pre.mermaid" }).then(markDone, markDone);
  }
  function naturalWidth(svg) {
    var vb = svg.viewBox && svg.viewBox.baseVal;
    return vb && vb.width ? vb.width : svg.getBoundingClientRect().width;
  }
  // Never shrink a diagram below 62% of its natural size: wide ones scroll instead of becoming unreadable.
  function sizeDiagrams() {
    document.querySelectorAll(".diagram svg").forEach(function (svg) {
      var fig = svg.closest(".diagram");
      var avail = fig.clientWidth - 34, w = naturalWidth(svg);
      svg.style.maxWidth = "none";
      svg.style.width = Math.round(Math.min(w, Math.max(avail, w * 0.62))) + "px";
      svg.style.height = "auto";
    });
  }
  function markDone() { sizeDiagrams(); document.body.setAttribute("data-diagrams", "done"); }
  window.addEventListener("resize", function () { if (document.body.getAttribute("data-diagrams")) sizeDiagrams(); });

  // Full-screen diagram view
  var overlay = document.querySelector(".overlay");
  var body = overlay && overlay.querySelector(".overlay-body");
  document.addEventListener("click", function (e) {
    var btn = e.target.closest(".zoom");
    if (btn) {
      var svg = btn.parentElement.querySelector("svg");
      if (!svg) return;
      body.innerHTML = "";
      var clone = svg.cloneNode(true);
      clone.removeAttribute("style");
      overlay.hidden = false;
      body.appendChild(clone);
      var vb = svg.viewBox && svg.viewBox.baseVal;
      var w = naturalWidth(svg), h = vb && vb.height ? vb.height : w;
      var fit = Math.min((body.clientWidth - 48) / w, (body.clientHeight - 48) / h);
      clone.style.maxWidth = "none";
      clone.style.width = Math.round(w * Math.max(1, Math.min(fit, 1.6))) + "px";
      clone.style.height = "auto";
    }
    if (e.target.matches(".overlay .close") || e.target === overlay) overlay.hidden = true;
    if (e.target.matches(".menu")) document.body.classList.toggle("navopen");
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && overlay) overlay.hidden = true; });

  // Sidebar filter
  var f = document.getElementById("navfilter");
  if (f) f.addEventListener("input", function () {
    var q = f.value.toLowerCase();
    document.querySelectorAll(".navgroup").forEach(function (g) {
      var any = false;
      g.querySelectorAll(".navlink").forEach(function (a) {
        var hit = a.textContent.toLowerCase().indexOf(q) >= 0;
        a.style.display = hit ? "" : "none"; any = any || hit;
      });
      g.style.display = any ? "" : "none";
    });
  });

  // Keep the active nav item in view; highlight current TOC entry
  var act = document.querySelector(".navlink.active");
  if (act) act.scrollIntoView({ block: "center" });
  var links = Array.prototype.slice.call(document.querySelectorAll(".toc a"));
  if (links.length && "IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          links.forEach(function (l) { l.classList.toggle("on", l.getAttribute("href") === "#" + en.target.id); });
        }
      });
    }, { rootMargin: "-10% 0px -75% 0px" });
    document.querySelectorAll("main section[id]").forEach(function (s) { io.observe(s); });
  }
})();
