(() => {
  const endpoint = "/__ridgeline_local_launcher__/manual";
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
    const pdf = `${endpoint}/pdf#page=${page}`;
    document.getElementById("manual-search-view").hidden = true;
    document.getElementById("manual-reader").hidden = false;
    document.getElementById("reader-page").textContent = `PDF page ${page}`;
    document.getElementById("manual-pdf").src = pdf;
    document.getElementById("open-original").href = pdf;
    params.delete("page");
    document.getElementById("back-to-results").href = `manual.html${params.size ? `?${params}` : ""}`;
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
    status.textContent = `${data.pages} PDF pages available offline. ${data.emptyPages} pages have no extractable text; diagrams remain visible in the PDF.`;
    showOcrStatus(data);
    if (input.value.trim()) search();
    setInterval(() => get("/status").then(showOcrStatus).catch((error) => {
      ocrStatus.textContent = `Could not check image-text indexing: ${error.message}`;
    }), 30000);
  }).catch((error) => {
    status.textContent = error.message;
    open.hidden = true;
  });
})();
