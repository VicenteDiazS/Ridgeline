(() => {
  const endpoint = "/__ridgeline_local_launcher__/manual";
  const phoneView = location.port === "8765" && !["127.0.0.1", "localhost"].includes(location.hostname);
  if (phoneView) {
    document.querySelector("header a:first-child").hidden = true;
    const manualLink = document.querySelector("header a:last-child");
    manualLink.href = "manual.html";
    manualLink.textContent = "Search";
    document.getElementById("manual-quick-searches").hidden = false;
    const phoneTip = document.getElementById("phone-tip");
    if (!new URLSearchParams(location.search).has("page")
        && !window.navigator.standalone
        && sessionStorage.getItem("manual-home-tip-dismissed") !== "1") {
      phoneTip.hidden = false;
      document.getElementById("dismiss-phone-tip").addEventListener("click", () => {
        phoneTip.hidden = true;
        sessionStorage.setItem("manual-home-tip-dismissed", "1");
      });
    }
  }
  const form = document.getElementById("manual-search");
  const input = document.getElementById("manual-query");
  const status = document.getElementById("manual-status");
  const ocrStatus = document.getElementById("manual-ocr-status");
  const results = document.getElementById("manual-results");
  const open = document.getElementById("open-manual");
  const pagination = document.getElementById("manual-pagination");
  const previous = document.getElementById("manual-previous");
  const next = document.getElementById("manual-next");
  const params = new URLSearchParams(location.search);
  const page = params.get("page");
  if (page && /^[1-9]\d*$/.test(page)) {
    const pageNumber = Number(page);
    const pageInput = document.getElementById("manual-page-number");
    const pdf = `${endpoint}/pdf#page=${page}`;
    const pageImage = document.getElementById("manual-page-image");
    const pageView = document.getElementById("manual-page-view");
    const pageLoading = document.getElementById("manual-page-loading");
    let zoom = 100;
    document.getElementById("manual-search-view").hidden = true;
    document.getElementById("manual-reader").hidden = false;
    document.getElementById("reader-page").textContent = `PDF page ${page}`;
    pageImage.src = `${endpoint}/page-image?page=${page}`;
    document.getElementById("open-original").href = pdf;
    params.delete("page");
    const readerParams = new URLSearchParams(params);
    document.getElementById("back-to-results").href = `manual.html${readerParams.size ? `?${readerParams}` : ""}`;
    document.getElementById("manual-previous-page").disabled = pageNumber <= 1;
    document.getElementById("manual-next-page").disabled = pageNumber >= 5537;
    const setZoom = (nextZoom) => {
      zoom = Math.max(100, Math.min(250, nextZoom));
      pageImage.style.width = `${zoom}%`;
      document.getElementById("manual-zoom-out").disabled = zoom <= 100;
      document.getElementById("manual-zoom-in").disabled = zoom >= 250;
    };
    pageImage.addEventListener("load", () => {
      pageLoading.hidden = true;
      pageImage.hidden = false;
      if (pageNumber < 5537) {
        window.setTimeout(() => {
          const preload = new Image();
          preload.src = `${endpoint}/page-image?page=${pageNumber + 1}`;
        }, 800);
      }
    });
    pageImage.addEventListener("error", () => {
      pageLoading.textContent = "Could not load this page quickly. Use “Open PDF directly” below.";
      pageLoading.hidden = false;
      pageImage.hidden = true;
    });
    document.getElementById("manual-zoom-out").addEventListener("click", () => setZoom(zoom - 25));
    document.getElementById("manual-zoom-fit").addEventListener("click", () => {
      setZoom(100);
      pageView.scrollTo({ left: 0, top: 0, behavior: "smooth" });
    });
    document.getElementById("manual-zoom-in").addEventListener("click", () => setZoom(zoom + 25));
    setZoom(100);
    pageInput.value = page;
    const openPage = (target) => {
      const nextPage = Number(target);
      if (!Number.isInteger(nextPage) || nextPage < 1 || nextPage > 5537) {
        pageInput.setCustomValidity("Enter a page from 1 to 5537.");
        pageInput.reportValidity();
        return;
      }
      readerParams.set("page", String(nextPage));
      location.href = `manual.html?${readerParams}`;
    };
    pageInput.addEventListener("input", () => pageInput.setCustomValidity(""));
    pageInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") openPage(pageInput.value);
    });
    document.getElementById("manual-go-page").addEventListener("click", () => openPage(pageInput.value));
    document.getElementById("manual-previous-page").addEventListener("click", () => openPage(pageNumber - 1));
    document.getElementById("manual-next-page").addEventListener("click", () => openPage(pageNumber + 1));
    return;
  }
  let requestId = 0;
  let offset = /^\d+$/.test(params.get("offset") || "") ? Number(params.get("offset")) : 0;

  async function get(path) {
    const response = await fetch(endpoint + path, { cache: "no-store" });
    if (!response.ok) {
      if ((response.headers.get("content-type") || "").includes("application/json")) {
        const data = await response.json();
        throw new Error(data.error || "Manual unavailable.");
      }
      throw new Error("The manual is available only on the Raspberry Pi with the local index installed.");
    }
    return response.json();
  }

  async function search() {
    const query = input.value.trim();
    const current = ++requestId;
    results.replaceChildren();
    pagination.hidden = true;
    if (!query) {
      status.textContent = "Enter a part, symptom or procedure to search.";
      return;
    }
    status.textContent = "Searching the manual…";
    try {
      const data = await get(`/search?q=${encodeURIComponent(query)}&offset=${offset}`);
      if (current !== requestId) return;
      status.textContent = data.results.length
        ? `${offset + 1}–${offset + data.results.length} of ${data.total} matching pages. Select a result to open the original page.`
        : data.total ? "No results on this page. Start a new search." : "No matching pages. Try fewer or different words.";
      previous.disabled = offset === 0;
      next.disabled = offset + data.results.length >= data.total;
      pagination.hidden = data.total <= 25;
      data.results.forEach((result) => {
        const link = document.createElement("a");
        link.className = "manual-result";
        link.href = `manual.html?page=${result.page}&q=${encodeURIComponent(query)}&offset=${offset}`;
        const title = document.createElement("strong");
        title.textContent = `PDF page ${result.page}`;
        const excerpt = document.createElement("p");
        excerpt.textContent = result.excerpt;
        link.append(title, excerpt);
        results.append(link);
      });
      (async () => {
        for (const result of data.results.slice(0, 3)) {
          try {
            await fetch(`${endpoint}/page-image?page=${result.page}`, { cache: "force-cache" });
          } catch {
            break;
          }
        }
      })();
    } catch (error) {
      if (current === requestId) status.textContent = error.message;
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    offset = 0;
    updateSearch();
  });
  function updateSearch() {
    const updated = new URLSearchParams();
    updated.set("q", input.value.trim());
    if (offset) updated.set("offset", String(offset));
    history.replaceState(null, "", `${location.pathname}?${updated}`);
    search();
  }
  previous.addEventListener("click", () => { offset = Math.max(0, offset - 25); updateSearch(); });
  next.addEventListener("click", () => { offset += 25; updateSearch(); });
  document.getElementById("manual-quick-searches").addEventListener("click", (event) => {
    const button = event.target.closest("[data-query]");
    if (!button) return;
    input.value = button.dataset.query;
    offset = 0;
    updateSearch();
  });
  input.value = params.get("q") || "";
  function showOcrStatus(data) {
    if (data.ocrState === "complete") {
      ocrStatus.textContent = `Image text scanned on all ${data.pages} pages. OCR can miss small or unclear labels.`;
    } else if (data.ocrState === "failed" || data.ocrState === "interrupted") {
      ocrStatus.textContent = `Image-text indexing stopped at ${data.ocrPages}/${data.pages} pages. Check the Pi's OCR service.`;
    } else if (data.ocrState === "running") {
      ocrStatus.textContent = `Image-text indexing: ${data.ocrPages}/${data.pages} pages. Search is available while it runs.`;
    } else {
      ocrStatus.textContent = "Image-text indexing has not started.";
    }
  }
  get("/status").then((data) => {
    status.textContent = phoneView
      ? `${data.pages} pages are ready to search.`
      : `${data.pages} PDF pages available offline. ${data.emptyPages} pages have no extractable text; diagrams remain visible in the PDF.`;
    showOcrStatus(data);
    if (phoneView && data.ocrState === "complete") ocrStatus.hidden = true;
    if (input.value.trim()) search();
    setInterval(() => get("/status").then(showOcrStatus).catch((error) => {
      ocrStatus.textContent = `Could not check image-text indexing: ${error.message}`;
    }), 30000);
  }).catch((error) => {
    status.textContent = error.message;
    open.hidden = true;
  });
})();
