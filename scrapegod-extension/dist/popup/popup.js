"use strict";
(() => {
  // src/popup/popup.ts
  var statusDot = document.getElementById("statusDot");
  var statusLabel = document.getElementById("statusLabel");
  var statRequests = document.getElementById("statRequests");
  var statDuration = document.getElementById("statDuration");
  var statStatus = document.getElementById("statStatus");
  var btnStartCapture = document.getElementById("btnStartCapture");
  var btnStopCapture = document.getElementById("btnStopCapture");
  var btnGenerate = document.getElementById("btnGenerate");
  var btnGenerateContent = document.getElementById("btnGenerateContent");
  var targetDataInput = document.getElementById("targetData");
  var userNotesInput = document.getElementById("userNotes");
  var resultArea = document.getElementById("resultArea");
  var resultIconEl = document.getElementById("resultIconEl");
  var resultTitleText = document.getElementById("resultTitleText");
  var resultTag = document.getElementById("resultTag");
  var resultContent = document.getElementById("resultContent");
  var resultActions = document.getElementById("resultActions");
  var btnRunScraper = document.getElementById("btnRunScraper");
  var btnDownloadResults = document.getElementById("btnDownloadResults");
  var runResultArea = document.getElementById("runResultArea");
  var runResultIcon = document.getElementById("runResultIcon");
  var runResultTitle = document.getElementById("runResultTitle");
  var runResultTag = document.getElementById("runResultTag");
  var runResultContent = document.getElementById("runResultContent");
  var settingsToggle = document.getElementById("settingsToggle");
  var settingsChevron = document.getElementById("settingsChevron");
  var settingsBody = document.getElementById("settingsBody");
  var backendUrlInput = document.getElementById("backendUrl");
  var btnSaveSettings = document.getElementById("btnSaveSettings");
  var modeQuickJson = document.getElementById("modeQuickJson");
  var modeQuickCsv = document.getElementById("modeQuickCsv");
  var modeBuild = document.getElementById("modeBuild");
  var modeBatchCsv = document.getElementById("modeBatchCsv");
  var modeLive = document.getElementById("modeLive");
  var allModeBtns = [modeQuickJson, modeQuickCsv, modeBuild, modeBatchCsv, modeLive];
  var batchSettingsSection = document.getElementById("batchSettingsSection");
  var liveSettingsSection = document.getElementById("liveSettingsSection");
  var batchUploadSection = document.getElementById("batchUploadSection");
  var batchCsvFile = document.getElementById("batchCsvFile");
  var batchIdColumn = document.getElementById("batchIdColumn");
  var batchUrlTemplate = document.getElementById("batchUrlTemplate");
  var liveInterval = document.getElementById("liveInterval");
  var btnRunBatch = document.getElementById("btnRunBatch");
  var btnRunLive = document.getElementById("btnRunLive");
  var pollInterval = null;
  var selectedMode = "build_scraper";
  var lastCaptureId = null;
  var lastDetectedTemplate = null;
  var backendUrl = "http://localhost:8000/api/v1";
  var MODE_CONFIG = {
    quick_json: {
      btnIcon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>`,
      btnText: "SCRAPE \u2192 JSON"
    },
    quick_csv: {
      btnIcon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>`,
      btnText: "SCRAPE \u2192 CSV"
    },
    build_scraper: {
      btnIcon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><line x1="14" y1="4" x2="10" y2="20"/></svg>`,
      btnText: "BUILD SCRAPER"
    },
    batch_csv: {
      btnIcon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>`,
      btnText: "BUILD + BATCH"
    },
    live_scraper: {
      btnIcon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
      btnText: "BUILD LIVE"
    }
  };
  function applyModeUI(mode) {
    if (batchSettingsSection) batchSettingsSection.style.display = mode === "batch_csv" ? "block" : "none";
    if (liveSettingsSection) liveSettingsSection.style.display = mode === "live_scraper" ? "block" : "none";
  }
  allModeBtns.forEach((btn) => {
    if (!btn) return;
    btn.addEventListener("click", () => {
      allModeBtns.forEach((b) => b && b.classList.remove("active"));
      btn.classList.add("active");
      selectedMode = btn.dataset.mode;
      if (!btnGenerate.disabled) {
        const cfg = MODE_CONFIG[selectedMode];
        btnGenerateContent.innerHTML = `${cfg.btnIcon} ${cfg.btnText}`;
      }
      applyModeUI(selectedMode);
    });
  });
  applyModeUI(selectedMode);
  function setGenerateButtonState(opts) {
    btnGenerate.disabled = opts.disabled;
    if (opts.disabled && opts.reason) {
      btnGenerateContent.innerHTML = `\u26D4  ${opts.reason}`;
      btnGenerate.title = opts.reason;
    } else {
      const cfg = MODE_CONFIG[selectedMode];
      btnGenerateContent.innerHTML = `${cfg.btnIcon} ${cfg.btnText}`;
      btnGenerate.title = "";
    }
  }
  function updateUI(state) {
    statRequests.textContent = String(state.requestCount);
    statDuration.textContent = state.duration ? `${state.duration}s` : "0s";
    if (state.isCapturing) {
      statusDot.className = "status-dot capturing";
      statusLabel.textContent = "CAPTURING";
      btnStartCapture.disabled = true;
      btnStopCapture.disabled = false;
      setGenerateButtonState({ disabled: true, reason: "STOP CAPTURE FIRST" });
      statStatus.textContent = "\u26A1";
    } else {
      const hasData = state.requestCount > 0;
      statusDot.className = hasData ? "status-dot ready" : "status-dot";
      statusLabel.textContent = hasData ? "READY" : "IDLE";
      btnStartCapture.disabled = false;
      btnStopCapture.disabled = true;
      if (hasData) {
        setGenerateButtonState({ disabled: false });
      } else {
        setGenerateButtonState({
          disabled: true,
          reason: "START CAPTURE \u2192 BROWSE PAGE \u2192 STOP"
        });
      }
      statStatus.textContent = hasData ? "\u2713" : "\u2014";
    }
  }
  function showResult(title, content, isError = false) {
    resultArea.style.display = "block";
    resultIconEl.textContent = isError ? "\u2717" : "\u26A1";
    resultTitleText.textContent = title;
    resultTag.textContent = isError ? "FAILED" : "SUCCESS";
    resultTag.className = `tag ${isError ? "tag-error" : "tag-success"}`;
    resultContent.textContent = content;
    resultArea.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  btnStartCapture.addEventListener("click", () => {
    chrome.runtime.sendMessage({ type: "START_CAPTURE" }, (response) => {
      if (response?.success) {
        updateUI({ isCapturing: true, requestCount: 0 });
        startPolling();
      } else {
        showResult("Start Failed", response?.error || "Could not start capture", true);
      }
    });
  });
  btnStopCapture.addEventListener("click", () => {
    chrome.runtime.sendMessage({ type: "STOP_CAPTURE" }, (response) => {
      if (response?.success) {
        stopPolling();
        updateUI({ isCapturing: false, requestCount: response.requestCount });
      }
    });
  });
  btnGenerate.addEventListener("click", () => {
    btnGenerate.disabled = true;
    btnGenerate.classList.add("loading");
    btnGenerateContent.innerHTML = '<span class="spinner"></span> PROCESSING...';
    resultArea.style.display = "none";
    runResultArea.style.display = "none";
    resultActions.style.display = "none";
    statStatus.textContent = "\u23F3";
    const targetDesc = targetDataInput.value.trim();
    const scrapeEverythingHint = targetDesc ? "" : "[EXTRACT EVERYTHING \u2014 no specific fields requested. Pull EVERY structured attribute available on the page/endpoint: title, brand, price, MRP, discount %, currency, all images (list), rating, review_count, availability/in_stock, seller_name, all key-value specifications (specs/highlights/details tables), bullet points, description, category breadcrumbs, variants/sizes/colors, offers, ratings histogram, any visible meta tags, and any JSON-LD product schema present. Be exhaustive \u2014 when in doubt, include the field.]\n";
    let notes = scrapeEverythingHint + userNotesInput.value.trim();
    if (selectedMode === "build_scraper") {
      notes = `[MODE: BUILD REUSABLE SCRAPER ENGINE]
${notes}
Generate a complete, production-ready Python scraper that can be run anytime to get FRESH LIVE DATA. Include: CLI args for search query, configurable output (JSON+CSV), retry logic, rate limiting, proper logging. The scraper should be a standalone tool.`;
    } else if (selectedMode === "quick_json") {
      notes = `[MODE: QUICK ONE-TIME SCRAPE \u2192 JSON]
${notes}
Generate a scraper that runs ONCE and outputs data as JSON. Keep it simple and fast.`;
    } else if (selectedMode === "quick_csv") {
      notes = `[MODE: QUICK ONE-TIME SCRAPE \u2192 CSV]
${notes}
Generate a scraper that runs ONCE and outputs data as CSV. Keep it simple and fast.`;
    } else if (selectedMode === "batch_csv") {
      notes = `[MODE: BATCH BY ID \u2014 bulk ASIN/FSN/Myntra-style-id scrape]
${notes}
Generate a per-ID scraper. scrape(target) MUST accept a bare product ID OR a full URL and return ONE product dict. The CLI must support --ids, --input (CSV of IDs), --target. Output CSV with one row per ID.`;
    } else if (selectedMode === "live_scraper") {
      notes = `[MODE: LIVE SCRAPER \u2014 continuous polling]
${notes}
Generate a scraper that runs every --interval seconds and emits a JSON snapshot on stdout each run. main() must support --watch and --interval N.`;
    }
    const outputFormat = selectedMode === "quick_csv" || selectedMode === "batch_csv" ? "csv" : "json";
    const scraperMode = selectedMode === "build_scraper" || selectedMode === "live_scraper" ? "live" : "one_shot";
    chrome.runtime.sendMessage(
      {
        type: "SEND_TO_BACKEND",
        targetData: targetDataInput.value.trim(),
        userNotes: notes,
        outputFormat,
        scraperMode
      },
      (response) => {
        const cfg = MODE_CONFIG[selectedMode];
        btnGenerate.disabled = false;
        btnGenerate.classList.remove("loading");
        btnGenerateContent.innerHTML = `${cfg.btnIcon} ${cfg.btnText}`;
        if (response?.success) {
          const r = response.result;
          lastCaptureId = r.capture_id;
          statStatus.textContent = r.status === "success" ? "\u2713" : "\u2717";
          const lines = [];
          lines.push(`STATUS     ${r.status.toUpperCase()}`);
          lines.push(`MODE       ${selectedMode === "build_scraper" ? "BUILD SCRAPER ENGINE" : "QUICK DATA"}`);
          lines.push(`TIME       ${r.processing_time_seconds?.toFixed(1) || "?"}s`);
          if (r.analysis_summary) lines.push(`ANALYSIS   ${r.analysis_summary}`);
          if (r.strategy_summary) lines.push(`STRATEGY   ${r.strategy_summary}`);
          if (r.scraper) {
            lines.push(``);
            lines.push(`\u2501\u2501\u2501 GENERATED SCRAPER \u2501\u2501\u2501`);
            lines.push(`FILE       ${r.scraper.filename}`);
            lines.push(`DEPS       ${r.scraper.dependencies?.join(", ") || "none"}`);
            lines.push(`CONF       ${((r.scraper.confidence_score || 0) * 100).toFixed(0)}%`);
            if (selectedMode === "build_scraper") {
              lines.push(``);
              lines.push(`This is a REUSABLE scraper engine.`);
              lines.push(`Run it anytime for fresh live data.`);
            }
          }
          if (r.errors?.length > 0) {
            lines.push(``);
            lines.push(`\u2501\u2501\u2501 ERRORS \u2501\u2501\u2501`);
            r.errors.forEach((e) => lines.push(`\u25B8 ${e}`));
          }
          showResult(
            selectedMode === "build_scraper" ? "Scraper Engine Ready" : "Pipeline Result",
            lines.join("\n"),
            r.status === "failed"
          );
          lastDetectedTemplate = null;
          const m = (r.strategy_summary || "").match(/template=([^\s,]+)/i);
          if (m) lastDetectedTemplate = m[1];
          if (lastDetectedTemplate && batchUrlTemplate && !batchUrlTemplate.value) {
            batchUrlTemplate.value = lastDetectedTemplate;
          }
          if (r.scraper) {
            resultActions.style.display = "flex";
            btnDownloadResults.style.display = "none";
            btnRunScraper.style.display = "none";
            btnRunBatch.style.display = "none";
            btnRunLive.style.display = "none";
            batchUploadSection.style.display = "none";
            if (selectedMode === "batch_csv") {
              batchUploadSection.style.display = "block";
              btnRunBatch.style.display = "flex";
            } else if (selectedMode === "live_scraper") {
              btnRunLive.style.display = "flex";
            } else {
              btnRunScraper.style.display = "flex";
              if (selectedMode === "build_scraper") {
                btnRunScraper.innerHTML = `
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
                TEST RUN SCRAPER
              `;
              } else {
                btnRunScraper.innerHTML = `
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
                RUN & GET DATA
              `;
              }
            }
          }
          if ((selectedMode === "quick_json" || selectedMode === "quick_csv") && r.scraper) {
            btnRunScraper.click();
          }
          if (r.scraper && lastCaptureId) {
            (async () => {
              try {
                const tr = await fetch(`${backendUrl}/scrapers/${lastCaptureId}/test`, {
                  method: "POST"
                });
                const td = await tr.json();
                const extra = ["", "\u2501\u2501\u2501 TEST RUN \u2501\u2501\u2501"];
                if (td.ok) {
                  extra.push(`\u2713 Scraper works \u2014 ${td.fields_extracted} fields extracted`);
                  if (td.sample) {
                    const preview = Object.entries(td.sample).filter(([k]) => !k.startsWith("_")).slice(0, 5).map(([k, v]) => `  ${k}: ${String(v).slice(0, 60)}`).join("\n");
                    if (preview) extra.push(preview);
                  }
                } else {
                  extra.push(`\u2717 Test failed (rc=${td.return_code ?? "?"})`);
                  if (td.error) extra.push(`  ${td.error}`);
                  if (td.stderr_tail) extra.push(`  ${td.stderr_tail.slice(-300)}`);
                }
                resultContent.textContent += "\n" + extra.join("\n");
              } catch (e) {
                resultContent.textContent += `

[test-run skipped] ${e.message || e}`;
              }
            })();
          }
        } else {
          statStatus.textContent = "\u2717";
          showResult("Connection Error", response?.error || "Backend unreachable", true);
        }
      }
    );
  });
  btnRunScraper.addEventListener("click", () => {
    if (!lastCaptureId) return;
    btnRunScraper.disabled = true;
    btnRunScraper.innerHTML = '<span class="spinner"></span> RUNNING...';
    runResultArea.style.display = "block";
    runResultIcon.textContent = "\u23F3";
    runResultTitle.textContent = "Running Scraper...";
    runResultTag.textContent = "RUNNING";
    runResultTag.className = "tag tag-running";
    runResultContent.textContent = "Executing scraper, this may take up to 2 minutes...";
    fetch(`${backendUrl}/scrapers/${lastCaptureId}/run`, { method: "POST" }).then((res) => res.json()).then((data) => {
      btnRunScraper.disabled = false;
      const cfg = MODE_CONFIG[selectedMode];
      btnRunScraper.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
        ${selectedMode === "build_scraper" ? "RUN AGAIN" : "RUN & GET DATA"}
      `;
      if (data.success) {
        runResultIcon.textContent = "\u2713";
        runResultTitle.textContent = selectedMode === "build_scraper" ? "Scraper Engine Output" : "Data Ready";
        runResultTag.textContent = "SUCCESS";
        runResultTag.className = "tag tag-success";
        const lines = [];
        if (data.stdout) lines.push(data.stdout);
        if (data.output_file) {
          lines.push(`
\u2501\u2501\u2501 OUTPUT \u2501\u2501\u2501`);
          lines.push(`FILE: ${data.output_file}`);
          if (data.output_data?.total_products !== void 0) {
            lines.push(`ITEMS: ${data.output_data.total_products}`);
          } else if (data.output_data && Array.isArray(data.output_data)) {
            lines.push(`ITEMS: ${data.output_data.length}`);
          }
        }
        runResultContent.textContent = lines.join("\n");
        btnDownloadResults.style.display = "flex";
        if (selectedMode === "quick_csv") {
          downloadResults("csv");
        }
      } else {
        runResultIcon.textContent = "\u2717";
        runResultTitle.textContent = "Scraper Failed";
        runResultTag.textContent = "FAILED";
        runResultTag.className = "tag tag-error";
        runResultContent.textContent = data.stderr || data.stdout || "Unknown error";
      }
    }).catch((err) => {
      btnRunScraper.disabled = false;
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "Error";
      runResultTag.textContent = "ERROR";
      runResultTag.className = "tag tag-error";
      runResultContent.textContent = `Connection error: ${err.message}`;
    });
  });
  function downloadResults(fmt) {
    if (!lastCaptureId) return;
    fetch(`${backendUrl}/scrapers/${lastCaptureId}/results?format=${fmt}`).then((res) => {
      if (fmt === "csv") {
        return res.blob().then((blob) => {
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `scraper_results.${fmt}`;
          a.click();
          URL.revokeObjectURL(url);
          if (runResultContent) {
            runResultContent.textContent += `

\u2705 ${fmt.toUpperCase()} file downloaded!`;
          }
        });
      } else {
        return res.json().then((data) => {
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `scraper_results.json`;
          a.click();
          URL.revokeObjectURL(url);
        });
      }
    }).catch((err) => {
      if (runResultContent) {
        runResultContent.textContent += `
Download error: ${err.message}`;
      }
    });
  }
  btnDownloadResults.addEventListener("click", () => {
    if (selectedMode === "batch_csv" && activeBatchJobId) {
      downloadBatchOutput(activeBatchJobId);
      return;
    }
    const fmt = selectedMode === "quick_csv" || selectedMode === "batch_csv" ? "csv" : "json";
    downloadResults(fmt);
  });
  settingsToggle.addEventListener("click", () => {
    const isOpen = settingsBody.classList.toggle("show");
    settingsChevron.textContent = isOpen ? "\u25BE" : "\u25B8";
  });
  btnSaveSettings.addEventListener("click", () => {
    backendUrl = backendUrlInput.value.trim();
    chrome.runtime.sendMessage(
      { type: "UPDATE_CONFIG", config: { backendUrl } },
      () => {
        btnSaveSettings.textContent = "\u2713 Saved";
        setTimeout(() => {
          btnSaveSettings.textContent = "Save";
        }, 1200);
      }
    );
  });
  function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(() => {
      chrome.runtime.sendMessage({ type: "GET_STATUS" }, (response) => {
        if (response) {
          updateUI(response);
          if (!response.isCapturing) stopPolling();
        }
      });
    }, 800);
  }
  function stopPolling() {
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
  }
  chrome.runtime.sendMessage({ type: "GET_STATUS" }, (response) => {
    if (response) {
      updateUI(response);
      if (response.isCapturing) startPolling();
    }
  });
  chrome.storage.local.get("config", (result) => {
    if (result.config?.backendUrl) {
      backendUrlInput.value = result.config.backendUrl;
      backendUrl = result.config.backendUrl;
    }
  });
  var tabCapture = document.getElementById("tabCapture");
  var tabMarketplace = document.getElementById("tabMarketplace");
  var paneCapture = document.getElementById("paneCapture");
  var paneMarketplace = document.getElementById("paneMarketplace");
  function activateTab(name) {
    tabCapture.classList.toggle("active", name === "capture");
    tabMarketplace.classList.toggle("active", name === "marketplace");
    paneCapture.style.display = name === "capture" ? "" : "none";
    paneMarketplace.style.display = name === "marketplace" ? "" : "none";
    if (name === "marketplace") loadMarketplaceRegistry();
  }
  tabCapture.addEventListener("click", () => activateTab("capture"));
  tabMarketplace.addEventListener("click", () => activateTab("marketplace"));
  var mpSelect = document.getElementById("mpSelect");
  var mpHint = document.getElementById("mpHint");
  var mpIdsLabel = document.getElementById("mpIdsLabel");
  var mpIdsText = document.getElementById("mpIdsText");
  var mpIdsCount = document.getElementById("mpIdsCount");
  var mpCsvFile = document.getElementById("mpCsvFile");
  var btnMpRun = document.getElementById("btnMpRun");
  var mpResultArea = document.getElementById("mpResultArea");
  var mpResultIcon = document.getElementById("mpResultIcon");
  var mpResultTitle = document.getElementById("mpResultTitle");
  var mpResultTag = document.getElementById("mpResultTag");
  var mpResultContent = document.getElementById("mpResultContent");
  var btnMpDownload = document.getElementById("btnMpDownload");
  var mpRegistry = [];
  var mpLastCsv = null;
  var mpLastSlug = null;
  function loadMarketplaceRegistry() {
    chrome.runtime.sendMessage({ type: "LIST_MARKETPLACES" }, (resp) => {
      mpRegistry = resp?.marketplaces || [];
      mpSelect.innerHTML = mpRegistry.length ? mpRegistry.map((m) => `<option value="${m.slug}">${m.label}</option>`).join("") : '<option value="">No marketplaces bundled</option>';
      updateMpHint();
      updateMpIdsLabel();
    });
  }
  function selectedMp() {
    return mpRegistry.find((m) => m.slug === mpSelect.value) || null;
  }
  function updateMpHint() {
    const mp = selectedMp();
    if (!mp) {
      mpHint.textContent = "Pick a marketplace.";
      return;
    }
    mpHint.innerHTML = `Open <code>${mp.signInUrl}</code> and sign in, then come back here. The script will run inside that tab using your logged-in session.`;
  }
  function updateMpIdsLabel() {
    const mp = selectedMp();
    mpIdsLabel.textContent = mp ? `${mp.idLabel}s` : "IDs";
  }
  mpSelect.addEventListener("change", () => {
    updateMpHint();
    updateMpIdsLabel();
  });
  function parseIds(text) {
    return text.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  }
  function refreshIdsCount() {
    const ids = parseIds(mpIdsText.value);
    mpIdsCount.textContent = `${ids.length} IDs ready`;
  }
  mpIdsText.addEventListener("input", refreshIdsCount);
  mpCsvFile.addEventListener("change", async () => {
    const file = mpCsvFile.files?.[0];
    if (!file) return;
    const text = await file.text();
    const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (!lines.length) return;
    const hasHeader = /[a-zA-Z]/.test(lines[0]) && /id|asin|fsn|style/i.test(lines[0]);
    const dataLines = hasHeader ? lines.slice(1) : lines;
    const ids = dataLines.map((l) => l.split(",")[0].trim()).filter(Boolean);
    mpIdsText.value = ids.join("\n");
    refreshIdsCount();
  });
  function mpLog(line) {
    mpResultContent.textContent = (mpResultContent.textContent + "\n" + line).slice(-8e3);
    mpResultContent.scrollTop = mpResultContent.scrollHeight;
  }
  function mpSetStatus(tag, title, icon, cls) {
    mpResultTag.textContent = tag;
    mpResultTag.className = `tag ${cls}`;
    mpResultTitle.textContent = title;
    mpResultIcon.textContent = icon;
  }
  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg || msg.type !== "SCRAPER_EVENT_BROADCAST") return;
    const { eventType, payload } = msg;
    if (eventType === "start") {
      mpResultArea.style.display = "block";
      mpResultContent.textContent = "";
      mpSetStatus("RUNNING", `Scraping ${payload.total} IDs \xB7 concurrency ${payload.concurrency}`, "\u23F3", "tag-running");
      btnMpDownload.style.display = "none";
    } else if (eventType === "progress") {
      const { processed, total, success, failed, partial, remaining } = payload;
      const pct = total ? (processed / total * 100).toFixed(1) : "0";
      mpSetStatus("RUNNING", `${processed}/${total} (${pct}%)`, "\u23F3", "tag-running");
      const partStr = partial ? `  partial=${partial}` : "";
      mpLog(`\u25B8 ${processed}/${total}  ok=${success}${partStr}  fail=${failed}  queued=${remaining}`);
    } else if (eventType === "auth_error") {
      mpSetStatus("AUTH", "Sign-in required", "\u{1F512}", "tag-error");
      mpLog(`\u26A0 ${payload.message}`);
    } else if (eventType === "debug_one") {
      mpResultArea.style.display = "block";
      const sample = payload.sample || {};
      const lines = [];
      lines.push(`\u2501\u2501\u2501 DEBUG: ${payload.target} \u2501\u2501\u2501`);
      lines.push(`status:       ${sample.status || sample._status || "?"}`);
      if (sample._missed || sample.parseMissed) {
        lines.push(`parser missed: ${sample._missed || sample.parseMissed}`);
      }
      if (sample.error) lines.push(`error:        ${sample.error}`);
      lines.push("");
      lines.push("Extracted fields:");
      for (const [k, v] of Object.entries(sample)) {
        if (k.startsWith("_") || k === "images" || k === "allDetails" || k === "allSpecs" || k === "status") continue;
        const sv = Array.isArray(v) ? `[${v.length} items]` : String(v).slice(0, 100);
        lines.push(`  ${k.padEnd(20)} ${sv}`);
      }
      if (sample.images?.length) lines.push(`  images               [${sample.images.length}] e.g. ${sample.images[0].slice(0, 70)}`);
      mpResultContent.textContent = lines.join("\n");
      mpSetStatus(
        sample.error ? "FAILED" : "DEBUG",
        sample.error ? "Single ID failed" : `Debug for ${payload.target}`,
        sample.error ? "\u2717" : "\u{1F50E}",
        sample.error ? "tag-error" : "tag-success"
      );
    } else if (eventType === "done") {
      mpLastCsv = payload.csv;
      const parts = [`${payload.success} ok`];
      if (payload.partial) parts.push(`${payload.partial} partial`);
      parts.push(`${payload.failed} failed`);
      mpSetStatus("DONE", `Done \xB7 ${parts.join(" \xB7 ")}`, "\u2713", "tag-success");
      mpLog(`\u2713 Complete. ${parts.join(" / ")}.`);
      if (payload.partial) {
        mpLog(`\u2139 Open the CSV \u2014 rows with status=partial extracted some fields but missed others.`);
        mpLog(`  Paste a failing ID here and click DEBUG ONE to inspect the raw extraction.`);
      }
      btnMpDownload.style.display = "flex";
    }
  });
  btnMpRun.addEventListener("click", () => {
    const mp = selectedMp();
    if (!mp) {
      mpLog("Pick a marketplace first.");
      return;
    }
    const ids = parseIds(mpIdsText.value);
    if (!ids.length) {
      mpResultArea.style.display = "block";
      mpResultContent.textContent = `Paste at least one ${mp.idLabel} above.`;
      return;
    }
    mpLastSlug = mp.slug;
    mpLastCsv = null;
    mpResultArea.style.display = "block";
    mpResultContent.textContent = "";
    mpSetStatus("STARTING", "Injecting script\u2026", "\u23F3", "tag-running");
    chrome.runtime.sendMessage(
      { type: "RUN_MARKETPLACE", slug: mp.slug, ids, options: {} },
      (resp) => {
        if (!resp?.success) {
          mpSetStatus("ERROR", "Failed to start", "\u2717", "tag-error");
          mpLog(`\u2717 ${resp?.error || "unknown error"}`);
          mpLog(`Tip: open ${mp.signInUrl} in another tab and sign in, then click RUN again.`);
        }
      }
    );
  });
  btnMpDownload.addEventListener("click", () => {
    if (!mpLastCsv) return;
    const blob = new Blob([mpLastCsv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    const ts = (/* @__PURE__ */ new Date()).toISOString().slice(0, 10);
    a.download = `${mpLastSlug || "marketplace"}-${ts}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  });
  var btnMpDebug = document.getElementById("btnMpDebug");
  btnMpDebug.addEventListener("click", () => {
    const mp = selectedMp();
    if (!mp) {
      mpLog("Pick a marketplace first.");
      return;
    }
    const ids = parseIds(mpIdsText.value);
    if (!ids.length) {
      mpResultArea.style.display = "block";
      mpResultContent.textContent = `Paste at least one ${mp.idLabel} above.`;
      return;
    }
    const single = ids[0];
    mpResultArea.style.display = "block";
    mpResultContent.textContent = `Debugging ${single}\u2026`;
    mpSetStatus("DEBUG", "Inspecting\u2026", "\u{1F50E}", "tag-running");
    chrome.runtime.sendMessage(
      {
        type: "RUN_MARKETPLACE",
        slug: mp.slug,
        ids: [single],
        options: { concurrency: 1, debug: true }
      },
      (resp) => {
        if (!resp?.success) {
          mpSetStatus("ERROR", "Debug failed", "\u2717", "tag-error");
          mpLog(`\u2717 ${resp?.error || "unknown"}`);
          mpLog(`Tip: open ${mp.signInUrl} in another tab and sign in first.`);
        }
      }
    );
  });
  var batchPollTimer = null;
  var activeBatchJobId = null;
  function stopBatchPolling() {
    if (batchPollTimer) {
      clearInterval(batchPollTimer);
      batchPollTimer = null;
    }
  }
  function renderBatchStatus(job) {
    const pct = Number(job.progress_pct ?? 0).toFixed(1);
    const lines = [];
    lines.push(`JOB_ID     ${job.job_id}`);
    lines.push(`STATUS     ${String(job.status || "").toUpperCase()}`);
    lines.push(`PROGRESS   ${job.completed_rows}/${job.total_rows}  (${pct}%)`);
    if (job.failed_rows) lines.push(`FAILED     ${job.failed_rows}`);
    if (job.started_at) lines.push(`STARTED    ${job.started_at}`);
    if (job.completed_at) lines.push(`COMPLETED  ${job.completed_at}`);
    if (Array.isArray(job.errors) && job.errors.length) {
      lines.push("");
      lines.push("\u2501\u2501\u2501 recent errors (last 10) \u2501\u2501\u2501");
      job.errors.slice(-10).forEach((e) => lines.push(`\u25B8 ${e}`));
    }
    runResultContent.textContent = lines.join("\n");
    if (job.status === "done") {
      runResultIcon.textContent = "\u2713";
      runResultTitle.textContent = "Batch complete";
      runResultTag.textContent = "DONE";
      runResultTag.className = "tag tag-success";
    } else if (job.status === "failed") {
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "Batch failed";
      runResultTag.textContent = "FAILED";
      runResultTag.className = "tag tag-error";
    } else {
      runResultIcon.textContent = "\u23F3";
      runResultTitle.textContent = `Batch running\u2026 ${pct}%`;
      runResultTag.textContent = "RUNNING";
      runResultTag.className = "tag tag-running";
    }
  }
  async function downloadBatchOutput(jobId) {
    try {
      const res = await fetch(`${backendUrl}/batch/${jobId}/download`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `batch_${jobId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      runResultContent.textContent += `

\u2705 Saved as batch_${jobId}.csv`;
    } catch (err) {
      runResultContent.textContent += `

Download error: ${err.message || err}`;
    }
  }
  btnRunBatch.addEventListener("click", async () => {
    if (!lastCaptureId) return;
    const file = batchCsvFile?.files?.[0];
    if (!file) {
      runResultArea.style.display = "block";
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "Select a CSV first";
      runResultTag.textContent = "ERROR";
      runResultTag.className = "tag tag-error";
      runResultContent.textContent = "Pick a CSV with an 'id' (or asin/fsn/style_id) column.";
      return;
    }
    const urlTemplate = batchUrlTemplate.value.trim() || lastDetectedTemplate || "";
    if (!urlTemplate || !urlTemplate.includes("{id}")) {
      runResultArea.style.display = "block";
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "URL template missing";
      runResultTag.textContent = "ERROR";
      runResultTag.className = "tag tag-error";
      runResultContent.textContent = "Enter a URL template like https://amazon.in/dp/{id}";
      return;
    }
    stopBatchPolling();
    btnRunBatch.disabled = true;
    btnRunBatch.innerHTML = '<span class="spinner"></span> UPLOADING\u2026';
    runResultArea.style.display = "block";
    runResultTitle.textContent = "Batch job submitting\u2026";
    runResultTag.textContent = "RUNNING";
    runResultTag.className = "tag tag-running";
    runResultIcon.textContent = "\u23F3";
    const fd = new FormData();
    fd.append("capture_id", lastCaptureId);
    fd.append("id_column", batchIdColumn.value || "id");
    fd.append("url_template", urlTemplate);
    fd.append("output_format", "csv");
    fd.append("concurrency", "3");
    fd.append("delay_between_seconds", "1.5");
    fd.append("csv_file", file);
    try {
      const res = await fetch(`${backendUrl}/batch/start-csv`, { method: "POST", body: fd });
      const job = await res.json();
      if (!res.ok) throw new Error(job?.detail || `HTTP ${res.status}`);
      activeBatchJobId = job.job_id;
      renderBatchStatus(job);
      batchPollTimer = setInterval(async () => {
        if (!activeBatchJobId) {
          stopBatchPolling();
          return;
        }
        try {
          const r = await fetch(`${backendUrl}/batch/${activeBatchJobId}`);
          const j = await r.json();
          renderBatchStatus(j);
          if (j.status === "done" || j.status === "failed") {
            stopBatchPolling();
            btnRunBatch.disabled = false;
            btnRunBatch.innerHTML = `
            <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
            UPLOAD & START BATCH
          `;
            if (j.status === "done") {
              btnDownloadResults.style.display = "flex";
              btnDownloadResults.innerHTML = `
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
              DOWNLOAD BATCH CSV (${j.completed_rows} rows)
            `;
            }
          }
        } catch (e) {
          runResultContent.textContent += `
[poll error] ${e.message || e}`;
        }
      }, 2e3);
    } catch (err) {
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "Batch failed";
      runResultTag.textContent = "ERROR";
      runResultTag.className = "tag tag-error";
      runResultContent.textContent = err.message || String(err);
      btnRunBatch.disabled = false;
      btnRunBatch.innerHTML = `
      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
      UPLOAD & START BATCH
    `;
    }
  });
  btnRunLive.addEventListener("click", async () => {
    if (!lastCaptureId) return;
    const interval = Math.max(10, parseInt(liveInterval.value || "60", 10));
    btnRunLive.disabled = true;
    btnRunLive.innerHTML = '<span class="spinner"></span> STARTING\u2026';
    runResultArea.style.display = "block";
    runResultTitle.textContent = "Starting live monitor\u2026";
    runResultTag.textContent = "RUNNING";
    runResultTag.className = "tag tag-running";
    runResultIcon.textContent = "\u23F3";
    try {
      const res = await fetch(`${backendUrl}/live/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          capture_id: lastCaptureId,
          interval_seconds: interval,
          change_detection: true
        })
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job?.detail || `HTTP ${res.status}`);
      runResultIcon.textContent = "\u2713";
      runResultTitle.textContent = "Live job running";
      runResultContent.textContent = `job_id: ${job.job_id}
interval: ${job.interval_seconds}s
Stop: DELETE ${backendUrl}/live/${job.job_id}/stop
Data: GET ${backendUrl}/live/${job.job_id}/data`;
    } catch (err) {
      runResultIcon.textContent = "\u2717";
      runResultTitle.textContent = "Live start failed";
      runResultTag.textContent = "ERROR";
      runResultTag.className = "tag tag-error";
      runResultContent.textContent = err.message || String(err);
    } finally {
      btnRunLive.disabled = false;
      btnRunLive.innerHTML = `
      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
      START LIVE MONITORING
    `;
    }
  });
})();
//# sourceMappingURL=popup.js.map
