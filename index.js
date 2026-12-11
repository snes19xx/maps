const MANIFEST_URL = "manifest.json";

const CATALOG = {};

function getNumCols() {
  return (
    parseInt(
      getComputedStyle(document.documentElement)
        .getPropertyValue("--cols")
        .trim(),
    ) || 6
  );
}

const revealObs = new IntersectionObserver(
  (entries) => {
    entries.forEach((e) => {
      if (!e.isIntersecting) return;
      revealObs.unobserve(e.target);
      e.target.classList.add("visible");
    });
  },
  { threshold: 0.01, rootMargin: "0px 0px 200px 0px" },
);

function markLoaded(item, img) {
  const done = () => item.querySelector(".img-wrap").classList.add("loaded");
  if (img.complete) done();
  else {
    img.addEventListener("load", done, { once: true });
    img.addEventListener("error", done, { once: true });
  }
}

function thumbRatio(entry) {
  return entry.tr || entry.h / entry.w;
}

function buildItem(entry, folder, index) {
  const { n, lqip } = entry;
  const title = entry.t || `${folder} map ${n}`;

  const item = document.createElement("div");
  item.className = "gallery-item";
  item.tabIndex = 0;
  item.setAttribute("role", "button");
  item.setAttribute("aria-label", `View ${title}`);

  const imgWrap = document.createElement("div");
  imgWrap.className = entry.tr ? "img-wrap fit" : "img-wrap";
  imgWrap.style.aspectRatio = `1 / ${thumbRatio(entry)}`;
  if (lqip) imgWrap.style.setProperty("--lqip", `url("${lqip}")`);

  const img = document.createElement("img");
  img.alt = title;
  img.decoding = "async";
  img.loading = "lazy";
  if (index < 8) img.loading = "eager";
  img.src = `${folder}/thumbnails/${n}_thumbnail.webp`;

  imgWrap.appendChild(img);
  item.appendChild(imgWrap);
  markLoaded(item, img);

  const cap = document.createElement("span");
  cap.className = "cap";
  cap.textContent = title;
  item.appendChild(cap);

  item.addEventListener("click", () => openLB(folder, index));
  item.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openLB(folder, index);
    }
  });

  revealObs.observe(item);
  return item;
}

function renderGallery(folder, gridId, entries) {
  const wrap = document.getElementById(gridId);
  const numCols = getNumCols();

  const cols = [];
  const colHeights = [];
  const frag = document.createDocumentFragment();
  for (let c = 0; c < numCols; c++) {
    const col = document.createElement("div");
    col.className = "masonry-col";
    frag.appendChild(col);
    cols.push(col);
    colHeights.push(0);
  }

  entries.forEach((entry, index) => {
    const item = buildItem(entry, folder, index);
    const colIdx = colHeights.indexOf(Math.min(...colHeights));
    colHeights[colIdx] += thumbRatio(entry);
    cols[colIdx].appendChild(item);
    item.style.transitionDelay = (index % 5) * 40 + "ms";
  });

  wrap.replaceChildren(frag);

  const count = document.getElementById(`count-${folder}`);
  if (count) count.textContent = `${entries.length} maps`;
}

let relayoutTimer = null;
let lastCols = getNumCols();

async function loadGalleries() {
  let manifest;
  try {
    manifest = await fetch(MANIFEST_URL).then((r) => r.json());
  } catch (_) {
    const count = document.getElementById("count-static");
    if (count) count.textContent = "unavailable";
    return;
  }

  Object.entries(manifest).forEach(([folder, entries]) => {
    CATALOG[folder] = entries;
    renderGallery(folder, `${folder}-masonry`, entries);
  });

  window.addEventListener("resize", () => {
    clearTimeout(relayoutTimer);
    relayoutTimer = setTimeout(() => {
      const cols = getNumCols();
      if (cols === lastCols) return;
      lastCols = cols;
      Object.entries(CATALOG).forEach(([folder, entries]) => {
        renderGallery(folder, `${folder}-masonry`, entries);
        document
          .querySelectorAll(`#${folder}-masonry .gallery-item`)
          .forEach((el) => el.classList.add("visible"));
      });
    }, 200);
  });
}

const sectionObs = new IntersectionObserver(
  (entries) => {
    entries.forEach((e) => {
      if (!e.isIntersecting) return;
      e.target.classList.add("visible");
      sectionObs.unobserve(e.target);
    });
  },
  { threshold: 0.06 },
);
document
  .querySelectorAll(".section-head, .int-preview")
  .forEach((el) => sectionObs.observe(el));

const navLinks = document.querySelectorAll('.section-nav a[href^="#"]');
const navObs = new IntersectionObserver(
  (entries) => {
    entries.forEach((e) => {
      if (!e.isIntersecting) return;
      navLinks.forEach((a) => {
        if (a.getAttribute("href") === `#${e.target.id}`)
          a.setAttribute("aria-current", "true");
        else a.removeAttribute("aria-current");
      });
    });
  },
  { rootMargin: "-35% 0px -60% 0px" },
);
document
  .querySelectorAll(".map-section[id]")
  .forEach((el) => navObs.observe(el));

const lightbox = document.getElementById("lightbox");
const lbInner = document.getElementById("lbInner");
const lbCounter = document.getElementById("lbCounter");
const lbPrev = document.getElementById("lbPrev");
const lbNext = document.getElementById("lbNext");
let lbFolder = null,
  lbIdx = 0,
  lbCount = 0;

function fullSrc(folder, n) {
  return `${folder}/display/${n}.webp`;
}

function openLB(folder, idx) {
  lbFolder = folder;
  lbIdx = idx;
  lbCount = CATALOG[folder].length;
  renderLB();
  lightbox.classList.add("open");
  document.body.style.overflow = "hidden";
}

function prefetch(idx) {
  const entry = CATALOG[lbFolder] && CATALOG[lbFolder][idx];
  if (!entry) return;
  new Image().src = fullSrc(lbFolder, entry.n);
}

function renderLB() {
  const entry = CATALOG[lbFolder][lbIdx];
  const n = entry.n;

  const holder = document.createElement("div");
  holder.className = "lb-holder";
  holder.style.setProperty("--ar", entry.w / entry.h);
  if (entry.lqip) holder.style.setProperty("--lqip", `url("${entry.lqip}")`);

  const img = new Image();
  img.alt = entry.t || `Map ${n}`;
  img.decoding = "async";
  img.addEventListener("load", () => holder.classList.add("loaded"), {
    once: true,
  });
  img.addEventListener(
    "error",
    () => {
      if (img.src.includes("/display/")) img.src = `${lbFolder}/${n}.webp`;
    },
    { once: true },
  );
  img.src = fullSrc(lbFolder, n);

  holder.appendChild(img);
  lightbox.classList.remove("zoomed");
  lbInner.replaceChildren(holder);
  enableZoom(holder, img, entry);

  lbCounter.textContent = entry.t
    ? `${entry.t} · ${lbIdx + 1} / ${lbCount}`
    : `${lbFolder} · ${lbIdx + 1} / ${lbCount}`;
  lbPrev.disabled = lbIdx === 0;
  lbNext.disabled = lbIdx === lbCount - 1;

  prefetch(lbIdx + 1);
  prefetch(lbIdx - 1);
}

function enableZoom(holder, img, entry) {
  let drag = null;

  holder.addEventListener("pointerdown", (e) => {
    if (!lightbox.classList.contains("zoomed")) return;
    drag = {
      x: e.clientX,
      y: e.clientY,
      left: lbInner.scrollLeft,
      top: lbInner.scrollTop,
      moved: false,
    };
    holder.setPointerCapture(e.pointerId);
    holder.classList.add("dragging");
  });

  holder.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
    lbInner.scrollLeft = drag.left - dx;
    lbInner.scrollTop = drag.top - dy;
  });

  const endDrag = () => holder.classList.remove("dragging");
  holder.addEventListener("pointerup", endDrag);
  holder.addEventListener("pointercancel", () => {
    endDrag();
    drag = null;
  });

  holder.addEventListener("click", (e) => {
    if (drag && drag.moved) {
      drag = null;
      return;
    }
    drag = null;

    if (lightbox.classList.contains("zoomed")) {
      lightbox.classList.remove("zoomed");
      holder.style.width = "";
      return;
    }

    const r = holder.getBoundingClientRect();
    const fx = (e.clientX - r.left) / r.width;
    const fy = (e.clientY - r.top) / r.height;
    img.src = `${lbFolder}/${entry.n}.webp`;
    holder.style.width = `${entry.w}px`;
    lightbox.classList.add("zoomed");
    lbInner.scrollLeft = fx * entry.w - lbInner.clientWidth / 2;
    lbInner.scrollTop = fy * entry.h - lbInner.clientHeight / 2;
  });
}

function navigate(dir) {
  const n = lbIdx + dir;
  if (n < 0 || n >= lbCount) return;
  lbIdx = n;
  renderLB();
}

function closeLB() {
  lightbox.classList.remove("open", "zoomed");
  setTimeout(() => lbInner.replaceChildren(), 300);
  document.body.style.overflow = "";
}

document.getElementById("lbClose").addEventListener("click", closeLB);
lbPrev.addEventListener("click", () => navigate(-1));
lbNext.addEventListener("click", () => navigate(1));
lightbox.addEventListener("click", (e) => {
  if (e.target === lightbox) closeLB();
});
document.addEventListener("keydown", (e) => {
  if (!lightbox.classList.contains("open")) return;
  if (e.key === "Escape") closeLB();
  if (e.key === "ArrowLeft") navigate(-1);
  if (e.key === "ArrowRight") navigate(1);
});

document.querySelectorAll(".int-preview").forEach((el) => {
  const src = el.dataset.src;
  const open = () => window.open(src, "_blank");

  if (el.dataset.label) {
    const cap = document.createElement("span");
    cap.className = "cap";
    cap.textContent = el.dataset.label;
    el.appendChild(cap);
  }

  el.addEventListener("click", open);
  el.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      open();
    }
  });
});

loadGalleries();
