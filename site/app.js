/* Builds the field guide from the repository itself.
   Source of truth for which use cases exist: the use-case table in README.md.
   site/cases.json adds plain-language plates; rows it does not know yet are
   described from their own README so new cases appear without editing the site.
   site/figures.json lists the enlarged details and phone captures that
   site/capture_figures.py takes from the sample reports. */
(() => {
  "use strict";

  const FALLBACK_REPO = "https://github.com/marioaguileraaa/sre-agent-use-cases";
  const keyEl = document.querySelector("[data-key]");
  const thumbsEl = document.querySelector("[data-thumbs]");
  const platesEl = document.querySelector("[data-plates]");
  const iconOut = document.getElementById("icon-out");

  const repoUrl = (() => {
    const host = location.hostname;
    const first = location.pathname.split("/").filter(Boolean)[0];
    if (host.endsWith(".github.io") && first) return `https://github.com/${host.split(".")[0]}/${first}`;
    return FALLBACK_REPO;
  })();

  document.querySelectorAll("[data-repo]").forEach((a) => { a.href = repoUrl; });

  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "style") node.style.cssText = v;
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const child of children.flat(Infinity)) {
      if (child === undefined || child === null || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  };
  const icon = () => iconOut.content.firstElementChild.cloneNode(true);
  const svg = (paths, cls) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    node.setAttribute("viewBox", "0 0 24 24");
    node.setAttribute("aria-hidden", "true");
    node.setAttribute("class", cls);
    node.innerHTML = paths;
    return node;
  };
  const silhouette = (c) => svg(`<use href="site/img/silhouettes.svg#${c.silhouette || "page"}"/>`, "entry-mark");
  let player = null;

  const stripMd = (s) => s
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*_`]/g, "")
    .replace(/\s+/g, " ")
    .trim();

  const sentence = (s, max) => {
    const clean = stripMd(s).replace(/\s*Business value( and limits)?\.?$/i, "");
    if (clean.length <= max) return clean;
    const cut = clean.slice(0, max);
    const stop = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("; "));
    return (stop > max * 0.5 ? cut.slice(0, stop + 1) : cut.replace(/\s+\S*$/, "") + "…").trim();
  };

  const parseTable = (md) => {
    const rows = [];
    const re = /^\|\s*(\d{2,3})\s*\|\s*\[\*\*(.+?)\*\*[^\]]*\]\(([^)\s]+)\)[^|]*\|(.*?)\|(.*?)\|\s*$/;
    for (const line of md.split(/\r?\n/)) {
      const m = line.match(re);
      if (!m) continue;
      rows.push({ no: m[1], title: stripMd(m[2]), folder: m[3].replace(/^\.\//, "").replace(/\/$/, ""), what: m[4].trim(), blocks: m[5].trim() });
    }
    return rows;
  };

  const cronToWords = (cron) => {
    const p = cron.trim().split(/\s+/);
    if (p.length !== 5) return null;
    const [, , dom, , dow] = p;
    const days = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"];
    if (dom !== "*" && /^\d+$/.test(dom)) {
      const n = Number(dom);
      const suffix = n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th";
      return `Monthly, on the ${n}${suffix}`;
    }
    if (dow !== "*" && /^\d$/.test(dow)) return `Weekly, on ${days[Number(dow)]}`;
    if (dom === "*" && dow === "*") return "Daily";
    return null;
  };

  // "Runs" drawn as a month, the way a field guide shows when a species is about. The words next to it say the same.
  const WEEK = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  function calendar(runs) {
    const text = runs.toLowerCase();
    const date = Number(text.match(/on the (\d+)/)?.[1]);
    const weekday = WEEK.findIndex((day) => text.includes(day));
    if (!date && weekday < 0 && !text.startsWith("daily")) return null;
    const isOn = (day) => day === date || (weekday >= 0 && (day - 1) % 7 === weekday) || text.startsWith("daily");
    const cells = Array.from({ length: 31 }, (_, i) =>
      `<rect x="${(i % 7) * 7}" y="${Math.floor(i / 7) * 7}" width="5" height="5" rx="1"${isOn(i + 1) ? ' class="on"' : ""}/>`);
    const node = svg(cells.join(""), "calendar");
    node.setAttribute("viewBox", "0 0 47 33");
    return node;
  }

  const mark = (k, v) => {
    const month = k === "Runs" ? calendar(v) : null;
    return el("div", { class: month ? "runs" : null }, el("dt", {}, k), el("dd", {}, v), month);
  };

  const famStyle = (f) => `--fam:${f.fill};--fam-ink:${f.ink};--on-fam:${f.on}`;

  async function getJson(url) {
    const r = await fetch(url, { cache: "no-cache" });
    if (!r.ok) throw new Error(`${url}: ${r.status}`);
    return r.json();
  }
  async function getText(url) {
    const r = await fetch(url, { cache: "no-cache" });
    if (!r.ok) throw new Error(`${url}: ${r.status}`);
    return r.text();
  }

  function mergeCases(curated, rows) {
    const known = curated.cases;
    if (!rows.length) {
      return Object.entries(known).map(([folder, c]) => ({ ...c, folder, no: folder.match(/^\d+/)?.[0] ?? "00", curated: true }));
    }
    return rows.map((r) => {
      const c = known[r.folder];
      if (c) return { ...c, folder: r.folder, no: r.no, curated: true };
      return {
        folder: r.folder,
        no: r.no,
        family: "new",
        name: r.title,
        key: sentence(r.title, 70),
        symptom: null,
        does: sentence(r.what, 320),
        runs: null,
        reads: null,
        delivers: null,
        curated: false,
      };
    });
  }

  function renderKey(families, cases) {
    keyEl.replaceChildren();
    families.forEach((f, order) => {
      const items = cases.filter((c) => c.family === f.id);
      if (!items.length) return;
      const group = el("div", { class: "key-group", style: famStyle(f), "data-order": order },
        el("h3", {}, f.name),
        el("ul", { class: "key-list" }, items.map((c) =>
          el("li", {},
            el("a", { class: "entry", href: `#plate-${c.no}`, "data-entry": c.folder },
              silhouette(c),
              el("span", { class: "entry-text" }, c.key,
                c.contributor ? el("small", { class: "entry-credit" }, `Contributed by ${c.contributor}`) : null),
              el("span", { class: "entry-no" }, el("span", { class: "vh" }, ", plate "), c.no)))))
      );
      keyEl.append(group);
    });
    keyWidth = 0;
    layoutKey();
  }

  // Deal whole family groups into balanced columns: each group, in family order, joins the shortest column.
  const KEY_MIN_COL = 280;
  let keyWidth = 0;
  function layoutKey() {
    const groups = [...keyEl.querySelectorAll(".key-group")].sort((a, b) => a.dataset.order - b.dataset.order);
    const width = keyEl.clientWidth;
    if (!groups.length || width === keyWidth) return;
    keyWidth = width;
    const gap = parseFloat(getComputedStyle(keyEl).columnGap) || 0;
    const n = Math.max(1, Math.min(2, Math.floor((width + gap) / (KEY_MIN_COL + gap))));
    const focused = keyEl.contains(document.activeElement) ? document.activeElement : null;
    const cols = Array.from({ length: n }, () => el("div", { class: "key-col" }));
    keyEl.style.setProperty("--cols", n);
    keyEl.replaceChildren(...cols);
    cols[0].append(...groups);
    if (n > 1) {
      const heights = groups.map((g) => g.getBoundingClientRect().height);
      const rowGap = parseFloat(getComputedStyle(cols[0]).rowGap) || 0;
      const filled = cols.map(() => 0);
      groups.forEach((g, i) => {
        const k = filled.indexOf(Math.min(...filled));
        cols[k].append(g);
        filled[k] += heights[i] + rowGap;
      });
    }
    if (focused) focused.focus({ preventScroll: true });
  }

  function renderThumbs(families, cases) {
    thumbsEl.replaceChildren();
    const present = families.filter((f) => cases.some((c) => c.family === f.id));
    // The rail shares its height among every tab: the Index tab plus one per family present.
    thumbsEl.style.setProperty("--n", present.length + 1);
    thumbsEl.append(el("a", { class: "tab tab-index", href: "#key", style: "--i:0", "data-tab": "index", "aria-label": "Quick-find index" },
      el("span", {}, "Index")));
    present.forEach((f, i) => {
      thumbsEl.append(el("a", { class: "tab", href: `#family-${f.id}`, style: `${famStyle(f)};--i:${i + 1}`, "data-tab": f.id }, el("span", {}, f.short)));
    });
  }

  // On a phone the report's own phone layout replaces the reduced desktop one. The detail also takes it where the
  // page has just split in two and the plate page is at its narrowest. Only the capture on show is downloaded.
  const PHONE = "(max-width: 560px)";
  const TIGHT = `${PHONE}, (min-width: 960px) and (max-width: 1080px)`;
  const picture = (wide, narrow, media, alt) => el("picture", {},
    narrow ? el("source", { media, srcset: narrow.src, width: narrow.width, height: narrow.height }) : null,
    el("img", { src: wide.src, alt, width: wide.width, height: wide.height, loading: "lazy", decoding: "async" }));

  // The plate number is the plate's own link: a click copies its address, and the answer appears right under it.
  function plateNumber(c) {
    const note = el("span", { class: "plate-no-note", "aria-hidden": "true" }, "Copy link");
    const link = el("a", { class: "plate-no", href: `#plate-${c.no}`, "aria-label": `Copy link to plate ${c.no}` }, c.no,
      svg('<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3A4.5 4.5 0 0 0 13 4.6l-1.2 1.2M14 10a4.5 4.5 0 0 0-6.4 0l-3 3A4.5 4.5 0 0 0 11 19.4l1.2-1.2"/>', "icon plate-no-icon"), note);
    const status = el("span", { class: "vh", role: "status" });
    let reset = 0;
    link.addEventListener("click", async (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      history.replaceState(history.state, "", `${location.pathname}${location.search}#plate-${c.no}`);
      let copied = true;
      try { await navigator.clipboard.writeText(`${location.origin}${location.pathname}#plate-${c.no}`); } catch { copied = false; }
      note.textContent = copied ? "Link copied" : "Link in the address bar";
      status.textContent = note.textContent;
      link.classList.add("is-done");
      clearTimeout(reset);
      reset = setTimeout(() => { link.classList.remove("is-done"); note.textContent = "Copy link"; status.textContent = ""; }, 2400);
    });
    return [link, status];
  }

  // One part of the same report at reading size. Its link opens the report at that part.
  function detailFigure(c) {
    const shown = c.figures?.detail;
    if (!shown || !c.detail) return null;
    return el("figure", { class: "plate-detail" },
      el("p", { class: "detail-tab" }, "Detail", el("span", { class: "detail-times" }, `×${shown.times}`),
        el("span", { class: "detail-times of-narrow" }, `×${shown.narrow.times}`)),
      el("a", { class: "plate-frame", href: shown.anchor ? `${c.full}#${shown.anchor}` : c.full, rel: "noopener", target: "_blank" },
        picture(shown, shown.narrow, TIGHT, c.detail.alt),
        el("span", { class: "vh" }, shown.anchor ? " Open this part of the sample report (opens in a new tab)" : " Open the sample report (opens in a new tab)")),
      el("figcaption", {}, c.detail.caption));
  }

  function plate(c, f, byFolder) {
    const guideUrl = `${repoUrl}/tree/main/${c.folder}`;
    const compareWith = (c.compare || []).map((k) => byFolder.get(k)).filter(Boolean);
    const isBriefCollection = Boolean(c.briefs?.length);
    const marks = isBriefCollection ? [] : [
      ["Runs", c.runs],
      ["Reads", c.reads],
      ["Changes", c.changes || "Nothing. Read-only"],
      ["Delivers", c.delivers],
    ].filter(([, v]) => v);

    const fullHref = c.full || c.image;
    const isReport = Boolean(c.full && c.full.endsWith(".html"));
    const fullLabel = isReport ? "Open the sample report" : "View full size";
    const showcase = Boolean(c.showcase);
    const flat = c.illustration && !showcase;
    // Sample reports open in a new tab, so the guide stays where the reader left it.
    const newTab = showcase || isReport;
    const newTabNote = newTab ? " (opens in a new tab)" : "";

    const wide = {
      src: c.image,
      width: showcase ? 1400 : (c.illustration ? 1000 : 1200),
      height: showcase ? 1050 : (c.illustration ? 1001 : 750),
    };
    const alt = c.alt || (c.illustration ? "Cartoon of a smiling engineer in a blue hard hat and overalls, holding a glowing wrench and a floating cloud dashboard with a green check mark." : `Report produced by the ${c.name} use case.`);
    const plateFigure = isBriefCollection ? briefDirectory(c) : el("figure", { class: `plate-fig${c.illustration ? " illustration" : ""}${showcase ? " showcase" : ""}` },
      el("a", { class: "plate-frame", href: fullHref || guideUrl, rel: "noopener", target: newTab ? "_blank" : null, "aria-label": `${fullLabel}: ${c.name}${newTabNote}` },
        c.image
          ? picture(wide, showcase ? null : c.figures?.narrow, PHONE, alt)
          : el("span", { class: "plate-pending" }, "Screenshots are in the guide on GitHub")),
      el("figcaption", {},
        el("b", {}, `Plate ${c.no}. `),
        c.caption || "From the guide on GitHub.",
        (c.full && !flat) ? el("a", { href: fullHref, rel: "noopener", target: newTab ? "_blank" : null }, fullLabel,
          newTab ? el("span", { class: "vh" }, newTabNote) : null) : null,
        c.fullPdf ? [" · ", el("a", { href: c.fullPdf, rel: "noopener", target: "_blank", class: "pdf" }, "PDF", el("span", { class: "vh" }, " (opens in a new tab)"))] : null));

    const intro = el("div", { class: "plate-intro" },
      el("div", { class: "plate-head" },
        plateNumber(c),
        el("h3", { id: `plate-${c.no}-title` }, el("span", { class: "vh" }, `Use case ${c.no}: `), c.name),
        c.latin ? el("p", { class: "latin" }, el("span", { class: "vh" }, "Subagent: "), c.latin)
          : isBriefCollection ? null : el("p", { class: "latin", "data-latin": "" }),
        c.contributor ? el("p", { class: "plate-credit" }, `Contributed by ${c.contributor}`) : null),
      c.symptom ? el("p", { class: "symptom" }, c.symptom) : null);
    const figures = el("div", { class: "plate-page" }, plateFigure, detailFigure(c));
    const body = el("div", { class: "plate-body" },
      el("p", { class: "does" }, el("b", {}, isBriefCollection ? "How to use the briefs. " : "What the agent does. "), c.does),
      el("dl", { class: "marks", "data-marks": "" },
        marks.map(([k, v]) => mark(k, v)),
        compareWith.length ? el("div", { class: "compare" }, el("dt", {}, isBriefCollection ? "Build with" : "Compare with"),
          el("dd", {}, compareWith.map((o) => el("a", { href: `#plate-${o.no}` }, `No. ${o.no} ${o.name}`)))) : null));
    const actions = el("div", { class: "plate-actions" },
      el("a", { class: "guide", href: guideUrl, rel: "noopener" }, isBriefCollection ? "Open the collection on GitHub" : "Open the step-by-step guide", icon()),
      c.iac ? iacCard(c, guideUrl) : null,
      c.tutorial ? iacCard({ ...c, folder: "generated/orphaned-resources", iac: {
        generated: true,
        what: "After the builder returns orphaned-resources-case.zip, deploy that case separately.",
        needs: "Owner on the target subscription. Review the generated SETUP.md and its exact source permissions first."
      } }, `${repoUrl}/tree/main/${c.folder}`) : null,
      c.tutorial ? tutorialCard(c) : null,
      c.sample ? sampleCard(c) : null);

    return el("article", { class: "plate", id: `plate-${c.no}`, "aria-labelledby": `plate-${c.no}-title`, "data-folder": c.folder, style: famStyle(f) }, intro, figures, body, actions);
  }

  function briefDirectory(c) {
    const titleId = `briefs-${c.no}-title`;
    return el("section", { class: "plate-fig brief-directory", "aria-labelledby": titleId },
      el("h4", { id: titleId }, "Choose a scenario brief"),
      el("ol", {}, c.briefs.map((b) => el("li", {},
        el("a", { href: `${repoUrl}/blob/main/${c.folder}/${encodeURIComponent(b.folder)}/README.md`, rel: "noopener" }, b.title, icon()),
        el("p", {}, b.question)))));
  }

  function tutorialCard(c) {
    const t = c.tutorial;
    const card = el("button", { class: "tutorial", type: "button", "aria-haspopup": "dialog", "data-tutorial": "" },
      el("span", { class: "tutorial-thumb" },
        el("img", { src: t.thumb || t.poster, alt: "", width: 208, height: 117, loading: "lazy", decoding: "async" }),
        el("span", { class: "tutorial-play" }, svg('<path d="M8.5 5.8v12.4c0 .6.7 1 1.2.6l9.3-6.2c.5-.3.5-1 0-1.3L9.7 5.2c-.5-.4-1.2 0-1.2.6z"/>', "play")),
        el("span", { class: "tutorial-time", "aria-hidden": "true" }, t.duration)),
      el("span", { class: "tutorial-text" },
        el("b", {}, "Watch the tutorial", el("span", { class: "vh" }, ` (${t.duration})`)),
        el("span", {}, t.teaser)));
    card.addEventListener("click", () => openPlayer(c, card));
    return card;
  }

  function copyBlock(text, title, action) {
    const code = el("pre", { class: "iac-code", tabindex: "0", "aria-label": title }, el("code", {}, text));
    const label = el("span", {}, action);
    const copy = el("button", { class: "iac-copy", type: "button", "data-iac-copy": "" },
      svg('<rect x="8.5" y="8.5" width="11" height="11" rx="1.5"/><path d="M15.5 4.5h-10a1 1 0 0 0-1 1v10"/>', "icon copy-glyph"),
      svg('<path d="M5 12.5l4.5 4.5L19 7.5"/>', "icon tick"),
      label);
    const status = el("span", { class: "vh", role: "status" });
    let reset = 0;
    copy.addEventListener("click", async () => {
      let ok = false;
      try { await navigator.clipboard.writeText(text); ok = true; } catch { /* selected instead */ }
      if (!ok) {
        const range = document.createRange();
        range.selectNodeContents(code);
        const sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      }
      copy.classList.toggle("is-done", ok);
      label.textContent = ok ? "Copied" : "Press Ctrl+C";
      status.textContent = ok ? `${title} copied` : "Text selected. Press Ctrl+C (Command+C on Mac) to copy.";
      clearTimeout(reset);
      reset = setTimeout(() => { copy.classList.remove("is-done"); label.textContent = action; status.textContent = ""; }, 2400);
    });
    return el("div", { class: "iac-panel" },
      el("div", { class: "iac-bar" }, el("span", {}, title), copy), code, status);
  }

  // Install.ps1 installs every case, except the ones with their own script and the one that the builder generates.
  const hasInstaller = (c) => !c.iac.own && !c.iac.generated;

  function deploymentCommand(c) {
    return hasInstaller(c) ? `./Install.ps1 -Cases ${Number(c.no)}` : "./iac/deploy.ps1 -Location swedencentral";
  }

  function iacCard(c, guideUrl) {
    const generated = c.iac.generated;
    const builder = c.folder === "case_0_v3";
    const asks = hasInstaller(c);
    const setup = generated
      ? ["Expand-Archive ./orphaned-resources-case.zip -DestinationPath ./generated", "Set-Location ./generated/orphaned-resources"]
      : [`git clone ${repoUrl}`, `Set-Location ./${repoUrl.split("/").pop()}${asks ? "" : `/${c.folder}`}`];
    const command = deploymentCommand(c);
    return el("details", { class: "iac", "data-iac": "" },
      el("summary", {},
        el("span", { class: "iac-stamp", "aria-hidden": "true" }, svg('<path d="M5 7.5l4.5 4.5L5 16.5M12 17h7"/>', "iac-glyph"), el("span", {}, "IaC")),
        el("span", { class: "iac-text" },
          el("b", {}, el("span", { class: "vh" }, "Infrastructure as code: "),
            generated ? "2. Deploy the generated case" : builder ? "1. Install the builder" : asks ? "Install it with a few questions" : "Deploy it with one command"),
          el("span", {}, c.iac.what || "The agent, its read-only access and this case, in about 5 minutes.")),
        svg('<path d="M6 9.5l6 6 6-6"/>', "iac-chevron")),
      el("div", { class: "iac-body" },
        el("p", { class: "iac-note" },
          "Use Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI, signed in to the intended tenant and subscription. ",
          "In Cloud Shell the script asks you to sign in once more with a code; if your organization blocks this, run it from PowerShell 7 on your computer. ",
          c.iac.needs ? `You need ${c.iac.needs} ` : "",
          "Deployment creates resources and role assignments; SRE Agent, model/runtime, monitoring and queries may incur costs. Read-only describes the running case, not its installation. ",
          el("a", { href: `${guideUrl}#${generated ? "deploy-a-generated-use-case-with-one-command-iac" : "deploy-everything-with-one-command-iac"}`, rel: "noopener" }, "Requirements and permissions", icon())),
        el("p", { class: "iac-note" }, generated
          ? "Start at the root of the existing field-guide clone, not inside case_0_v3. Upload or copy orphaned-resources-case.zip there first. Extract once into generated; the shared engine stays in the clone."
          : asks
            ? "The script asks what it needs, shows a form that is already filled in and checks it with Azure. Start outside the clone for this first setup. If you already cloned the guide, skip git clone and enter that clone."
            : "Start outside the clone for this first setup. If you already cloned the guide, skip git clone and enter this case folder in that clone.",
          c.no === "16" ? " It finds your Function App by its name. Python 3.9+ is required; GitHub Code access remains a separate manual step." : ""),
        copyBlock([...setup, `${command} -WhatIf`].join("\n"), "PowerShell preview", "Copy preview command"),
        el("p", { class: "iac-note" }, asks
          ? "The preview only checks. When it ends in READY, it gives you one line that repeats your answers. Then, only if approved, run that line or the following in the same folder: nothing is created until you type YES. To install several cases in the same agent, write their numbers with commas, as in 1,15."
          : "Review the -WhatIf plan first; it changes nothing in Azure. Then, only if approved, run the following in the same PowerShell session and folder. Do not clone or change directory again."),
        copyBlock(command, "PowerShell deployment", "Copy deployment command")));
  }

  // Sample report: same card shape as the tutorial, opens the report in a new tab.
  function sampleCard(c) {
    const s = c.sample;
    return el("div", { class: "sample" },
      el("a", { class: "tutorial sample-main", href: s.html, target: "_blank", rel: "noopener" },
        el("span", { class: "tutorial-thumb sample-thumb" },
          el("img", { src: s.thumb, alt: "", width: 832, height: 468, loading: "lazy", decoding: "async" }),
          el("span", { class: "tutorial-time", "aria-hidden": "true" }, "HTML + PDF")),
        el("span", { class: "tutorial-text" },
          el("b", {}, s.title || "Open a sample report", el("span", { class: "vh" }, " (opens in a new tab)")),
          el("span", {}, s.teaser))),
      s.pdf ? el("p", { class: "sample-alt" }, "Same report as ", el("a", { href: s.pdf, target: "_blank", rel: "noopener" }, "PDF", el("span", { class: "vh" }, " (opens in a new tab)")), s.note ? ` · ${s.note}` : "") : null);
  }

  function buildPlayer(c) {
    const t = c.tutorial;
    const video = el("video", { controls: true, playsinline: true, muted: true, preload: "metadata", poster: t.poster, width: 1920, height: 1080,
      tabindex: "0", "aria-label": "Builder walkthrough, silent with on-screen captions. Use the chapters below to seek." },
      el("source", { src: t.video, type: "video/mp4" }));
    video.muted = true;
    const close = el("button", { class: "player-close", type: "button", "aria-label": "Close the tutorial" },
      svg('<path d="M6 6l12 12M18 6 6 18"/>', "icon"));
    const download = el("a", { href: t.video, download: "" }, "Download the full video (MP4, 35.2 MB)");
    const chapterStatus = el("p", { class: "player-status", role: "status" });
    const chapters = el("nav", { class: "player-chapters", "aria-label": "Walkthrough chapters" },
      el("ol", {}, t.chapters.map((chapter) => {
        const time = `${Math.floor(chapter.at / 60)}:${String(chapter.at % 60).padStart(2, "0")}`;
        const button = el("button", { type: "button", "data-seek": chapter.at },
          el("span", {}, time), chapter.title);
        button.addEventListener("click", () => {
          const seek = () => {
            video.currentTime = chapter.at;
            chapterStatus.textContent = `${time} — ${chapter.title}.${video.paused ? " Press Play to watch." : ""}`;
            video.focus({ preventScroll: true });
          };
          if (video.readyState >= 1) seek();
          else {
            video.addEventListener("loadedmetadata", seek, { once: true });
            video.load();
          }
        });
        return el("li", {}, button);
      })));
    const steps = el("section", { class: "player-steps", "aria-labelledby": "player-steps-title" },
      el("h3", { id: "player-steps-title" }, "Try it yourself"),
      el("p", {}, "Install the builder from plate 00 first. These are two separate installations: case_0_v3 installs the builder; the ZIP it returns installs your new case."),
      el("ol", {}, t.chapters.map((chapter, i) => el("li", {},
        el("h4", {}, chapter.title), el("p", {}, chapter.text),
        i === 0 ? [
          copyBlock("/agent sre-usecase-builder", "Select the builder", "Copy agent command"),
          copyBlock(t.prompt, "Your idea", "Copy the prompt")
        ] : null,
        i === 3 ? [
          el("p", {}, "In PowerShell 7 with Azure CLI, you need Owner on the target subscription. Read the generated SETUP.md and approve its exact source permissions and possible SRE Agent, model/runtime, monitoring and query costs first. Start at the root of your existing field-guide clone with the downloaded ZIP copied or uploaded there."),
          copyBlock("Expand-Archive ./orphaned-resources-case.zip -DestinationPath ./generated\nSet-Location ./generated/orphaned-resources\n./iac/deploy.ps1 -Location swedencentral -WhatIf",
            "Generated case preview", "Copy preview command"),
          el("p", {}, "After reviewing the plan, stay in generated/orphaned-resources in the same session. Only this next command deploys; do not repeat extraction or change directory."),
          copyBlock("./iac/deploy.ps1 -Location swedencentral", "Generated case deployment", "Copy deployment command")
        ] : null,
        i === 4 ? copyBlock("/agent orphaned-resources", "Select your new subagent", "Copy agent command") : null))),
      el("p", {}, "Evidence: an anonymized lab run, not customer data. The video shows 36 findings, including 16 of potentially billable resource types, not 16 charges or measured savings. The Contoso sample linked from plate 00 is a separate fictional, simulated report."));
    const dlg = el("dialog", { class: "player", "aria-labelledby": "player-title" },
      el("div", { class: "player-head" },
        el("h2", { id: "player-title" }, t.title),
        close),
      el("div", { class: "player-screen" }, video),
      el("div", { class: "player-reading" },
      el("p", { class: "player-foot" },
        `Plate ${c.no}, ${c.name.toLowerCase()} · ${t.duration} · no voice-over, every step is captioned on screen · `,
        download,
        " · ",
        el("a", { href: `${repoUrl}/tree/main/${c.folder}`, rel: "noopener" }, "Step-by-step guide")),
        chapters, chapterStatus, steps));
    video.addEventListener("error", () => {
      chapterStatus.textContent = "The video could not be loaded. Download the full MP4 or follow the steps below.";
    });
    const closePlayer = () => {
      if (location.hash === "#tutorial") {
        if (history.state?.fieldGuideTutorial) history.back();
        else history.replaceState(null, "", `${location.pathname}${location.search}#plate-00`);
      }
      dlg.close();
    };
    close.addEventListener("click", closePlayer);
    dlg.addEventListener("click", (e) => { if (e.target === dlg) closePlayer(); });
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); closePlayer(); });
    dlg.addEventListener("close", () => {
      video.pause();
      const target = player.opener?.isConnected ? player.opener
        : document.querySelector("[data-tutorial]") || document.querySelector("[data-tutorial-launcher]");
      target?.focus();
    });
    document.body.append(dlg);
    return { dlg, video };
  }

  function openPlayer(c, opener) {
    if (!player) player = buildPlayer(c);
    if (player.dlg.open) return;
    player.opener = opener;
    if (location.hash !== "#tutorial") history.pushState({ fieldGuideTutorial: true }, "", "#tutorial");
    player.dlg.showModal();
    player.dlg.querySelector(".player-close").focus({ preventScroll: true });
  }

  function renderPlates(families, cases) {
    platesEl.replaceChildren();
    const byFolder = new Map(cases.map((c) => [c.folder, c]));
    for (const f of families) {
      const items = cases.filter((c) => c.family === f.id);
      if (!items.length) continue;
      platesEl.append(el("section", { class: "family", id: `family-${f.id}`, "data-family": f.id, style: famStyle(f), "aria-labelledby": `family-${f.id}-title` },
        el("header", { class: "family-head" },
          el("h2", { id: `family-${f.id}-title` }, f.name),
          el("p", {}, f.about),
          el("ul", { class: "family-plates", "aria-label": `Plates in ${f.name}` }, items.map((c) =>
            el("li", {}, el("a", { href: `#plate-${c.no}` }, el("b", {}, c.no), el("span", {}, c.name)))))),
        items.map((c) => plate(c, f, byFolder))));
    }
  }

  // Describe a case the curated file does not know yet from its own README.
  async function enrich(c) {
    let md;
    try { md = await getText(`${c.folder}/README.md`); } catch { return; }
    const node = platesEl.querySelector(`[data-folder="${CSS.escape(c.folder)}"]`);
    if (!node) return;
    const img = md.match(/!\[([^\]]*)\]\(([^)\s]+)\)/);
    if (img && !/^https?:/i.test(img[2])) {
      const src = `${c.folder}/${img[2].replace(/^\.\//, "")}`;
      const frame = node.querySelector(".plate-frame");
      frame.href = src;
      frame.replaceChildren(el("img", { src, alt: stripMd(img[1]) || `Screenshot from the ${c.name} guide.`, loading: "lazy", decoding: "async" }));
    }
    const agents = [...md.matchAll(/@([a-z][a-z0-9-]{4,})/g)].map((m) => m[1]).filter((a) => !/^(odata|azure|contoso)/.test(a));
    if (agents.length) {
      const top = Object.entries(agents.reduce((acc, a) => ((acc[a] = (acc[a] || 0) + 1), acc), {})).sort((a, b) => b[1] - a[1])[0][0];
      const latin = node.querySelector("[data-latin]");
      if (latin) latin.replaceChildren(el("span", { class: "vh" }, "Subagent: "), top);
    }
    const cron = md.match(/`(\d{1,2} \d{1,2} [\d*]+ \* [\d*]+)`/);
    const runs = cron && cronToWords(cron[1]);
    if (runs) {
      const marks = node.querySelector("[data-marks]");
      marks.prepend(mark("Runs", runs));
    }
  }

  function trackFamilies() {
    const tabs = new Map([...thumbsEl.querySelectorAll("[data-tab]")].map((t) => [t.dataset.tab, t]));
    let current = null;
    const set = (id) => {
      if (id === current) return;
      current = id;
      tabs.forEach((t, k) => t.setAttribute("aria-current", String(k === id)));
      const tab = tabs.get(id);
      if (!tab) return;
      // The strip's rule takes the colour of the current tab, so that the tab and its section read as one piece.
      thumbsEl.style.setProperty("--current", getComputedStyle(tab).backgroundColor);
      // On narrow screens the tabs are a strip that fits a phone. If it ever does not (more families, larger text),
      // it scrolls to keep the active tab in the middle.
      if (thumbsEl.scrollWidth > thumbsEl.clientWidth) {
        const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
        thumbsEl.scrollTo({ left: tab.offsetLeft - (thumbsEl.clientWidth - tab.offsetWidth) / 2, behavior: reduce ? "auto" : "smooth" });
      }
    };
    // The Index tab is current while the opening spread fills the middle of the screen, a family tab while its plates do.
    const spread = document.querySelector(".spread");
    const watched = new Map([...platesEl.querySelectorAll("[data-family]")].map((s) => [s, s.dataset.family]));
    if (spread && tabs.has("index")) watched.set(spread, "index");
    if (!("IntersectionObserver" in window) || !watched.size) return;
    const visible = new Map();
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) visible.set(watched.get(e.target), e.isIntersecting ? e.intersectionRect.height : 0);
      let best = null, max = 0;
      visible.forEach((h, k) => { if (h > max) { max = h; best = k; } });
      if (best) set(best);
      else { current = null; tabs.forEach((t) => t.setAttribute("aria-current", "false")); thumbsEl.style.removeProperty("--current"); }
    }, { threshold: [0, 0.1, 0.25, 0.5, 0.75, 1], rootMargin: "-20% 0px -40% 0px" });
    watched.forEach((_, s) => io.observe(s));
  }

  function showError() {
    keyEl.replaceChildren(el("p", { class: "load-error" }, "The list of use cases could not be loaded right now. ",
      el("a", { href: repoUrl }, "Browse them on GitHub"), "."));
    // Nothing will fill the plates now: let the back cover follow the cover instead of a screen of blank paper.
    platesEl.hidden = true;
  }

  async function main() {
    // The three sources load in parallel. Without the README there are only curated plates; without the figures,
    // each plate keeps its wide capture.
    const [curatedRes, readmeRes, figuresRes] = await Promise.allSettled([getJson("site/cases.json"), getText("README.md"), getJson("site/figures.json")]);
    if (curatedRes.status !== "fulfilled") { showError(); return; }
    const curated = curatedRes.value;
    const rows = readmeRes.status === "fulfilled" ? parseTable(readmeRes.value) : [];
    const figures = figuresRes.status === "fulfilled" ? figuresRes.value.plates : {};
    const cases = mergeCases(curated, rows).map((c) => ({ ...c, figures: figures[c.folder] }));
    const families = curated.families;
    renderKey(families, cases);
    renderThumbs(families, cases);
    renderPlates(families, cases);
    trackFamilies();
    if ("ResizeObserver" in window) new ResizeObserver(() => layoutKey()).observe(keyEl);
    document.fonts?.ready.then(() => { keyWidth = 0; layoutKey(); });
    const more = () => {
      thumbsEl.classList.toggle("has-less", thumbsEl.scrollLeft > 2);
      thumbsEl.classList.toggle("has-more", thumbsEl.scrollLeft + thumbsEl.clientWidth < thumbsEl.scrollWidth - 2);
    };
    thumbsEl.addEventListener("scroll", more, { passive: true });
    addEventListener("resize", more, { passive: true });
    more();
    cases.filter((c) => !c.curated).forEach(enrich);
    const syncTutorial = () => {
      if (location.hash === "#tutorial") {
        const withVideo = cases.find((c) => c.tutorial);
        if (withVideo) openPlayer(withVideo, platesEl.querySelector("[data-tutorial]"));
      } else if (player?.dlg.open) player.dlg.close();
    };
    document.querySelector("[data-tutorial-launcher]")?.addEventListener("click", (event) => {
      const withVideo = cases.find((c) => c.tutorial);
      if (!withVideo) return;
      event.preventDefault();
      openPlayer(withVideo, event.currentTarget);
    });
    addEventListener("hashchange", syncTutorial);
    addEventListener("popstate", syncTutorial);
    syncTutorial();
    if (location.hash && location.hash !== "#tutorial") {
      const target = document.getElementById(location.hash.slice(1));
      if (target) {
        target.scrollIntoView();
        // Web fonts that finish loading after the jump reflow the text above the target (on phones it ended up under
        // the tab strip): jump again once they are ready, unless the reader has already moved.
        let moved = false;
        const stop = () => { moved = true; };
        for (const type of ["wheel", "touchstart", "keydown", "pointerdown"]) addEventListener(type, stop, { once: true, passive: true });
        document.fonts?.ready.then(() => requestAnimationFrame(() => { if (!moved) target.scrollIntoView(); }));
      }
    }
  }

  main();
})();
