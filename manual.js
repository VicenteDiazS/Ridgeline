(() => {
  const endpoint = "/__ridgeline_local_launcher__/manual";
  const manualPages = 5537;
  const retainedPageLimit = 24;
  const phoneView = location.port === "8765" && !["127.0.0.1", "localhost"].includes(location.hostname);

  function openPageDatabase() {
    return new Promise((resolve, reject) => {
      if (!("indexedDB" in window)) {
        reject(new Error("On-device page storage is unavailable."));
        return;
      }
      const request = indexedDB.open("ridgeline-manual-reader", 1);
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore("pages", { keyPath: "page" });
        store.createIndex("savedAt", "savedAt");
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error("Could not open page storage."));
    });
  }

  const pageDatabase = Promise.race([
    openPageDatabase().catch(() => null),
    new Promise((resolve) => setTimeout(() => resolve(null), 1500)),
  ]);

  async function readSavedPage(page) {
    const database = await pageDatabase;
    if (!database) return null;
    return new Promise((resolve) => {
      const request = database.transaction("pages", "readonly").objectStore("pages").get(page);
      request.onsuccess = () => resolve(request.result?.blob || null);
      request.onerror = () => resolve(null);
    });
  }

  async function savePage(page, blob) {
    const database = await pageDatabase;
    if (!database || !blob?.size) return;
    await new Promise((resolve) => {
      const transaction = database.transaction("pages", "readwrite");
      transaction.objectStore("pages").put({ page, blob, savedAt: Date.now() });
      transaction.oncomplete = resolve;
      transaction.onerror = resolve;
      transaction.onabort = resolve;
    });
    await new Promise((resolve) => {
      const transaction = database.transaction("pages", "readwrite");
      const store = transaction.objectStore("pages");
      const count = store.count();
      count.onsuccess = () => {
        let extras = Math.max(0, count.result - retainedPageLimit);
        if (!extras) return;
        const cursor = store.index("savedAt").openCursor();
        cursor.onsuccess = () => {
          const row = cursor.result;
          if (row && extras > 0) {
            row.delete();
            extras -= 1;
            row.continue();
          }
        };
      };
      transaction.oncomplete = resolve;
      transaction.onerror = resolve;
      transaction.onabort = resolve;
    });
  }

  async function pageBlob(page) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(`${endpoint}/page-image?page=${page}`, {
        cache: "no-cache",
        signal: controller.signal,
      });
      if (!response.ok) throw new Error(`Page request returned ${response.status}`);
      const blob = await response.blob();
      savePage(page, blob).catch(() => {});
      return { blob, offline: false };
    } catch (error) {
      const blob = await Promise.race([
        readSavedPage(page),
        new Promise((resolve) => setTimeout(() => resolve(null), 1500)),
      ]);
      if (blob) return { blob, offline: true };
      throw error;
    } finally {
      clearTimeout(timeout);
    }
  }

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
    let pageNumber = Math.min(Number(page), manualPages);
    document.body.classList.add("manual-reader-active");
    const pageInput = document.getElementById("manual-page-number");
    const pageImage = document.getElementById("manual-page-image");
    const pageView = document.getElementById("manual-page-view");
    const pageLoading = document.getElementById("manual-page-loading");
    const offlineStatus = document.getElementById("manual-offline-status");
    const readerPage = document.getElementById("reader-page");
    const previousPage = document.getElementById("manual-previous-page");
    const nextPage = document.getElementById("manual-next-page");
    const pageForm = document.getElementById("manual-page-form");
    const downloads = document.getElementById("manual-download-dialog");
    const downloadFrom = document.getElementById("manual-download-from");
    const downloadTo = document.getElementById("manual-download-to");
    const downloadStatus = document.getElementById("download-status");
    let imageUrl = "";
    let renderId = 0;
    let zoom = 100;
    document.getElementById("manual-search-view").hidden = true;
    document.getElementById("manual-reader").hidden = false;
    document.getElementById("open-original").href = `${endpoint}/pdf?download=1`;
    document.getElementById("open-original").download = "ridgeline-workshop-manual.pdf";
    params.delete("page");
    const readerParams = new URLSearchParams(params);
    document.getElementById("back-to-results").href = `manual.html${readerParams.size ? `?${readerParams}` : ""}`;
    const setZoom = (nextZoom) => {
      zoom = Math.max(100, Math.min(250, nextZoom));
      pageImage.style.width = `${zoom}%`;
      document.getElementById("manual-zoom-out").disabled = zoom <= 100;
      document.getElementById("manual-zoom-in").disabled = zoom >= 250;
    };
    const updateUrl = (replace = false) => {
      const updated = new URLSearchParams(readerParams);
      updated.set("page", String(pageNumber));
      const nextUrl = `${location.pathname}?${updated}`;
      history[replace ? "replaceState" : "pushState"]({ page: pageNumber }, "", nextUrl);
    };
    const preloadAround = async (target) => {
      for (const candidate of [target - 1, target + 1]) {
        if (candidate >= 1 && candidate <= manualPages) {
          await pageBlob(candidate).catch(() => {});
        }
      }
    };
    const showPage = async (target, { replace = false } = {}) => {
      const validTarget = Number(target);
      if (!Number.isInteger(validTarget) || validTarget < 1 || validTarget > manualPages) {
        pageInput.setCustomValidity(`Enter a page from 1 to ${manualPages}.`);
        pageInput.reportValidity();
        return;
      }
      const previousScroll = {
        top: pageView.scrollTop,
        left: pageView.scrollLeft,
      };
      pageNumber = validTarget;
      const requestId = ++renderId;
      readerPage.textContent = `Page ${pageNumber.toLocaleString()} of ${manualPages.toLocaleString()}`;
      pageInput.value = String(pageNumber);
      previousPage.disabled = pageNumber <= 1;
      nextPage.disabled = pageNumber >= manualPages;
      downloadFrom.value = String(pageNumber);
      downloadTo.value = String(Math.min(manualPages, pageNumber + 9));
      pageLoading.hidden = false;
      pageLoading.textContent = `Loading page ${pageNumber.toLocaleString()}…`;
      pageImage.style.opacity = imageUrl ? ".58" : "1";
      offlineStatus.textContent = "Keeping this page on this iPhone";
      try {
        localStorage.setItem("ridgeline-manual-last-page", String(pageNumber));
      } catch {
        offlineStatus.textContent = "This browser cannot remember the last page";
      }
      updateUrl(replace);
      try {
        const saved = await pageBlob(pageNumber);
        if (requestId !== renderId) return;
        if (imageUrl) URL.revokeObjectURL(imageUrl);
        imageUrl = URL.createObjectURL(saved.blob);
        pageImage.src = imageUrl;
        pageImage.alt = `Workshop manual page ${pageNumber}`;
        pageImage.hidden = false;
        pageImage.style.opacity = "1";
        pageView.scrollTo({ top: previousScroll.top, left: previousScroll.left });
        pageLoading.hidden = true;
        offlineStatus.textContent = saved.offline
          ? "Offline copy on this iPhone"
          : "Saved on this iPhone · nearby pages loading";
        preloadAround(pageNumber).then(() => {
          if (requestId === renderId && !saved.offline) {
            offlineStatus.textContent = "Current and nearby pages saved";
          }
        });
      } catch {
        if (requestId !== renderId) return;
        pageImage.style.opacity = "1";
        pageLoading.textContent = "This page is not saved on this iPhone. Reconnect to the Pi to load it.";
        offlineStatus.textContent = "Pi connection required";
      }
    };
    document.getElementById("manual-zoom-out").addEventListener("click", () => setZoom(zoom - 25));
    document.getElementById("manual-zoom-fit").addEventListener("click", () => {
      setZoom(100);
      pageView.scrollTo({ left: 0, top: 0, behavior: "smooth" });
    });
    document.getElementById("manual-zoom-in").addEventListener("click", () => setZoom(zoom + 25));
    const openPage = (target) => {
      showPage(target);
    };
    pageForm.addEventListener("submit", (event) => {
      event.preventDefault();
      openPage(pageInput.value);
    });
    previousPage.addEventListener("click", () => openPage(pageNumber - 1));
    nextPage.addEventListener("click", () => openPage(pageNumber + 1));
    document.getElementById("open-downloads").addEventListener("click", () => {
      downloadStatus.textContent = "";
      if (typeof downloads.showModal === "function") downloads.showModal();
      else downloads.setAttribute("open", "");
    });
    document.getElementById("close-downloads").addEventListener("click", () => downloads.close());
    downloads.addEventListener("click", (event) => {
      if (event.target === downloads) downloads.close();
    });
    document.getElementById("download-manual-section").addEventListener("click", () => {
      const first = Number(downloadFrom.value);
      const last = Number(downloadTo.value);
      if (!Number.isInteger(first) || !Number.isInteger(last)
          || first < 1 || last < first || last > manualPages) {
        downloadStatus.textContent = `Choose a page range from 1 to ${manualPages.toLocaleString()}.`;
        return;
      }
      if (last - first >= 100) {
        downloadStatus.textContent = "Download up to 100 pages at a time.";
        return;
      }
      downloadStatus.textContent = "Building your PDF section…";
      const url = `${endpoint}/pdf-section?from=${first}&to=${last}`;
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `ridgeline-manual-pages-${first}-${last}.pdf`;
      anchor.target = "_blank";
      anchor.rel = "noopener";
      anchor.click();
      setTimeout(() => {
        downloadStatus.textContent = "If the PDF opens, tap Share → Save to Files. Keep this tab open until it finishes.";
      }, 300);
    });
    let touchStart = null;
    let pinchDistance = null;
    let pinchZoom = 100;
    pageView.addEventListener("touchstart", (event) => {
      if (event.touches.length === 2) {
        pinchDistance = Math.hypot(
          event.touches[0].clientX - event.touches[1].clientX,
          event.touches[0].clientY - event.touches[1].clientY
        );
        pinchZoom = zoom;
        touchStart = null;
      } else if (event.touches.length === 1) {
        touchStart = { x: event.touches[0].clientX, y: event.touches[0].clientY };
      }
    }, { passive: true });
    pageView.addEventListener("touchmove", (event) => {
      if (event.touches.length !== 2 || !pinchDistance) return;
      const distance = Math.hypot(
        event.touches[0].clientX - event.touches[1].clientX,
        event.touches[0].clientY - event.touches[1].clientY
      );
      event.preventDefault();
      setZoom(pinchZoom * distance / pinchDistance);
    }, { passive: false });
    pageView.addEventListener("touchend", (event) => {
      if (pinchDistance) {
        pinchDistance = null;
        return;
      }
      if (!touchStart || zoom > 105 || !event.changedTouches.length) return;
      const dx = event.changedTouches[0].clientX - touchStart.x;
      const dy = event.changedTouches[0].clientY - touchStart.y;
      touchStart = null;
      if (Math.abs(dx) > 80 && Math.abs(dy) < 55) {
        openPage(pageNumber + (dx < 0 ? 1 : -1));
      }
    }, { passive: true });
    window.addEventListener("popstate", (event) => {
      const target = event.state?.page || Number(new URLSearchParams(location.search).get("page")) || pageNumber;
      showPage(target, { replace: true });
    });
    pageInput.addEventListener("input", () => pageInput.setCustomValidity(""));
    setZoom(100);
    showPage(pageNumber, { replace: true });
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
            await pageBlob(result.page);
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
  const lastPage = Number(localStorage.getItem("ridgeline-manual-last-page"));
  if (Number.isInteger(lastPage) && lastPage >= 1 && lastPage <= manualPages) {
    const resumeQuery = new URLSearchParams();
    if (input.value.trim()) resumeQuery.set("q", input.value.trim());
    resumeQuery.set("page", String(lastPage));
    open.href = `manual.html?${resumeQuery}`;
    open.textContent = `Continue at page ${lastPage.toLocaleString()}`;
  }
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
