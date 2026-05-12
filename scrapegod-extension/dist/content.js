"use strict";
(() => {
  // src/content.ts
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    switch (message.type) {
      case "GET_PAGE_INFO": {
        const pageInfo = {
          title: document.title,
          url: window.location.href,
          domain: window.location.hostname,
          // Get meta description
          description: document.querySelector('meta[name="description"]')?.getAttribute("content") || null,
          // Count interactive elements
          formCount: document.querySelectorAll("form").length,
          linkCount: document.querySelectorAll("a").length,
          // Check for common frameworks
          hasReact: !!window.__REACT_DEVTOOLS_GLOBAL_HOOK__,
          hasVue: !!window.__VUE__,
          hasAngular: !!window.ng,
          // Check for infinite scroll indicators
          hasInfiniteScroll: !!document.querySelector("[data-infinite-scroll]") || !!document.querySelector(".infinite-scroll") || !!document.querySelector('[class*="load-more"]')
        };
        sendResponse(pageInfo);
        break;
      }
      case "GET_PAGE_DATA_PREVIEW": {
        const jsonLd = document.querySelectorAll(
          'script[type="application/ld+json"]'
        );
        const structuredData = [];
        jsonLd.forEach((script) => {
          if (script.textContent) {
            structuredData.push(script.textContent);
          }
        });
        const tables = document.querySelectorAll("table");
        const tableData = [];
        tables.forEach((table) => {
          const rows = [];
          table.querySelectorAll("tr").forEach((tr) => {
            const cells = [];
            tr.querySelectorAll("td, th").forEach((cell) => {
              cells.push(cell.innerText.trim());
            });
            if (cells.length > 0) {
              rows.push(cells.join(" | "));
            }
          });
          if (rows.length > 0) {
            tableData.push(rows);
          }
        });
        sendResponse({
          structuredData,
          tableCount: tables.length,
          tablePreview: tableData.slice(0, 3)
          // First 3 tables
        });
        break;
      }
    }
    return true;
  });
  window.addEventListener("message", (ev) => {
    const data = ev?.data;
    if (!data || data.__scrapegod !== true) return;
    if (ev.source !== window) return;
    try {
      chrome.runtime.sendMessage({
        type: "SCRAPER_EVENT",
        marketplace: data.marketplace,
        eventType: data.type,
        payload: data.payload
      });
    } catch (e) {
    }
  });
  console.log("[ScrapeGod] Content script loaded");
})();
//# sourceMappingURL=content.js.map
