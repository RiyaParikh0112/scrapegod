"use strict";
(() => {
  // src/types.ts
  var DEFAULT_CONFIG = {
    backendUrl: "http://localhost:8000/api/v1",
    maxRequests: 200,
    filterPatterns: [
      "google-analytics",
      "googletagmanager",
      "facebook.com/tr",
      "doubleclick.net",
      "hotjar.com",
      "sentry.io"
    ]
  };

  // src/scrapers/amazon.ts
  function scrapeAmazon(asins, options) {
    const CONCURRENCY = options?.concurrency ?? 5;
    const DELAY_MS = options?.delayMs ?? 800;
    const post = (type, payload) => window.postMessage({ __scrapegod: true, marketplace: "amazon", type, payload }, "*");
    function stripHtml(html) {
      return (html || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#\d+;/g, "").replace(/\s+/g, " ").trim();
    }
    function firstMatch(html, patterns) {
      for (const re of patterns) {
        const m = html.match(re);
        if (m && m[1]) return stripHtml(m[1]);
      }
      return "";
    }
    async function scrapeAsin(asin) {
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const resp = await fetch(`https://www.amazon.in/dp/${asin}`, {
            headers: {
              "Accept": "text/html,application/xhtml+xml",
              "Accept-Language": "en-IN,en;q=0.9",
              "User-Agent": navigator.userAgent
            },
            credentials: "include"
          });
          if (resp.status === 401 || resp.status === 403) {
            throw new Error(`AUTH (HTTP ${resp.status}) \u2014 please sign in to www.amazon.in first`);
          }
          if (resp.status === 404) throw new Error("404");
          if (resp.status === 503 || resp.status === 429) {
            throw new Error(`BLOCKED (HTTP ${resp.status}) \u2014 Amazon is throttling. Try lower concurrency or pause.`);
          }
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          const html = await resp.text();
          if (/<title>[^<]*Sorry[^<]*<\/title>/i.test(html) || /api-services-support@amazon/.test(html) && html.length < 2e4) {
            throw new Error("CAPTCHA \u2014 Amazon served a captcha page. Slow down or browse a few products manually.");
          }
          if (html.includes("Page Not Found") || html.length < 5e3) throw new Error("404");
          const r = {};
          const _missed = [];
          r.title = firstMatch(html, [
            /id="productTitle"[^>]*>([\s\S]*?)<\/span>/,
            /<span[^>]*id=["']productTitle["'][^>]*>([\s\S]*?)<\/span>/,
            /<h1[^>]*id=["']title["'][^>]*>([\s\S]*?)<\/h1>/,
            /<meta[^>]*property=["']og:title["'][^>]*content=["']([^"']+)["']/i,
            /<title>([\s\S]*?)(?::|—|-)\s*Amazon\.in[\s\S]*?<\/title>/i
          ]);
          if (!r.title) _missed.push("title");
          r.brand = firstMatch(html, [
            /id="bylineInfo"[^>]*>([\s\S]*?)<\/a>/,
            /id="bylineInfo"[^>]*>([\s\S]*?)<\/span>/,
            /<a[^>]*id=["']brand["'][^>]*>([\s\S]*?)<\/a>/,
            /class="po-brand"[\s\S]*?<span[^>]*class="a-size-base po-break-word"[^>]*>([\s\S]*?)<\/span>/,
            /<meta[^>]*property=["']og:brand["'][^>]*content=["']([^"']+)["']/i
          ]).replace(/^(Visit the |Brand: |Store: )/, "").replace(/(brand|Store)$/, "").trim();
          if (!r.brand) _missed.push("brand");
          r.price = firstMatch(html, [
            /class="a-price-whole"[^>]*>([\d,]+)/,
            /id="priceblock_ourprice"[^>]*>[\s\S]*?₹\s*([\d,]+)/,
            /id="priceblock_dealprice"[^>]*>[\s\S]*?₹\s*([\d,]+)/,
            /id="priceblock_saleprice"[^>]*>[\s\S]*?₹\s*([\d,]+)/,
            /class="apexPriceToPay"[\s\S]*?₹\s*([\d,]+)/,
            /id="corePriceDisplay_desktop_feature_div"[\s\S]*?₹\s*([\d,]+)/,
            /<meta[^>]*property=["']og:price[^"']*["'][^>]*content=["']([^"']+)["']/i,
            /"priceAmount"\s*:\s*([\d.]+)/
          ]).replace(/,/g, "");
          if (!r.price) _missed.push("price");
          r.mrp = firstMatch(html, [
            /class="a-text-price"[\s\S]*?<span[^>]*>₹\s*([\d,]+)/,
            /class="a-price a-text-price"[\s\S]*?<span[^>]*class="a-offscreen"[^>]*>₹\s*([\d,]+)/,
            /id="listPrice"[\s\S]*?₹\s*([\d,]+)/,
            /"listPrice"\s*:\s*\{[^}]*"amount"\s*:\s*([\d.]+)/,
            /<span[^>]*class="basisPrice"[\s\S]*?₹\s*([\d,]+)/
          ]).replace(/,/g, "");
          r.rating = firstMatch(html, [
            /id="acrPopover"[^>]*title="([\d.]+)\s*out of/,
            /class="a-icon-alt"[^>]*>([\d.]+)\s*out of/,
            /<span[^>]*data-hook=["']rating-out-of-text["'][^>]*>([\d.]+)/
          ]);
          r.reviewCount = firstMatch(html, [
            /id="acrCustomerReviewText"[^>]*>([\d,]+)/,
            /<span[^>]*data-hook=["']total-review-count["'][^>]*>([\d,]+)/
          ]).replace(/,/g, "");
          r.availability = firstMatch(html, [
            /id="availability"[\s\S]*?<span[^>]*>([\s\S]*?)<\/span>/,
            /id="outOfStock"[\s\S]*?<span[^>]*>([\s\S]*?)<\/span>/
          ]);
          const bulletsSection = html.match(/id="feature-bullets"[\s\S]*?<ul[^>]*>([\s\S]*?)<\/ul>/);
          const bullets = [];
          if (bulletsSection) {
            for (const li of bulletsSection[1].matchAll(/<li[^>]*>[\s\S]*?<span[^>]*>([\s\S]*?)<\/span>/g)) {
              const t = stripHtml(li[1]);
              if (t && t.length > 5 && !t.includes("Click here") && !t.includes("See more")) bullets.push(t);
            }
          }
          r.bullets = bullets.join(" | ");
          const details = {};
          const techSection = html.match(/id="productDetails_techSpec_section_1"[\s\S]*?<table[^>]*>([\s\S]*?)<\/table>/) || html.match(/id="prodDetails"[\s\S]*?<table[^>]*>([\s\S]*?)<\/table>/);
          if (techSection) {
            for (const row of techSection[1].matchAll(/<tr[\s\S]*?<th[^>]*>([\s\S]*?)<\/th>[\s\S]*?<td[^>]*>([\s\S]*?)<\/td>/g)) {
              const k = stripHtml(row[1]).toLowerCase().trim(), v = stripHtml(row[2]).trim();
              if (k && v) details[k] = v;
            }
          }
          const addlSection = html.match(/id="productDetails_detailBullets_sections1"[\s\S]*?<table[^>]*>([\s\S]*?)<\/table>/);
          if (addlSection) {
            for (const row of addlSection[1].matchAll(/<tr[\s\S]*?<th[^>]*>([\s\S]*?)<\/th>[\s\S]*?<td[^>]*>([\s\S]*?)<\/td>/g)) {
              const k = stripHtml(row[1]).toLowerCase().trim(), v = stripHtml(row[2]).trim();
              if (k && v) details[k] = v;
            }
          }
          const detailBullets = html.match(/id="detailBullets_feature_div"[\s\S]*?<ul[^>]*>([\s\S]*?)<\/ul>/);
          if (detailBullets) {
            for (const bp of detailBullets[1].matchAll(/<span[^>]*class="a-text-bold"[^>]*>([\s\S]*?)<\/span>[\s\S]*?<span[^>]*>([\s\S]*?)<\/span>/g)) {
              const k = stripHtml(bp[1]).replace(/[:\s]+$/, "").toLowerCase().trim(), v = stripHtml(bp[2]).trim();
              if (k && v && k !== "&lrm;") details[k] = v;
            }
          }
          r.countryOfOrigin = details["country of origin"] || "";
          r.manufacturer = details["manufacturer"] || "";
          r.packer = details["packer"] || "";
          r.importer = details["importer"] || "";
          r.itemWeight = details["item weight"] || details["product weight"] || details["weight"] || "";
          r.dimensions = details["product dimensions"] || details["item dimensions"] || details["item dimensions lxwxh"] || "";
          r.material = details["material"] || details["fabric type"] || details["material type"] || "";
          r.color = details["colour"] || details["color"] || "";
          r.pattern = details["pattern"] || "";
          r.asin = details["asin"] || asin;
          r.bestSellersRank = details["best sellers rank"] || "";
          r.dateFirstAvailable = details["date first available"] || "";
          r.genericName = details["generic name"] || "";
          r.netQuantity = details["net quantity"] || "";
          const descSection = html.match(/id="productDescription"[\s\S]*?<div[^>]*>([\s\S]*?)<\/div>/);
          r.description = descSection ? stripHtml(descSection[1]).slice(0, 500) : "";
          const breadcrumbs = [];
          for (const bc of html.matchAll(/class="a-link-normal a-color-tertiary"[^>]*>([\s\S]*?)<\/a>/g)) {
            const t = stripHtml(bc[1]);
            if (t) breadcrumbs.push(t);
          }
          r.subCategory = breadcrumbs.join(" > ");
          const imgUrls = /* @__PURE__ */ new Set();
          for (const m of html.matchAll(/"hiRes"\s*:\s*"(https?:\/\/[^"]+)"/g)) imgUrls.add(m[1]);
          for (const m of html.matchAll(/"large"\s*:\s*"(https?:\/\/[^"]+)"/g)) imgUrls.add(m[1]);
          if (imgUrls.size < 2) {
            for (const m of html.matchAll(/id="altImages"[\s\S]*?<\/div>/g)) {
              for (const im of m[0].matchAll(/\/images\/I\/([^._]+)/g)) {
                imgUrls.add(`https://m.media-amazon.com/images/I/${im[1]}._SL1500_.jpg`);
              }
            }
          }
          if (imgUrls.size === 0) {
            const og = html.match(/<meta[^>]*property=["']og:image["'][^>]*content=["']([^"']+)["']/i);
            if (og) imgUrls.add(og[1]);
          }
          r.images = Array.from(imgUrls).slice(0, 12);
          if (r.images.length === 0) _missed.push("images");
          r.allDetails = JSON.stringify(details);
          const keyMissing = _missed.filter((f) => ["title", "price", "images"].includes(f));
          if (keyMissing.length >= 2) {
            r._status = "partial";
            r._missed = _missed.join(",");
          } else if (keyMissing.length === 1) {
            r._status = "ok_partial";
            r._missed = _missed.join(",");
          } else {
            r._status = "ok";
            r._missed = _missed.join(",");
          }
          return r;
        } catch (e) {
          if (attempt < 2 && !e.message.includes("404") && !e.message.includes("AUTH") && !e.message.includes("CAPTCHA") && !e.message.includes("BLOCKED")) {
            await new Promise((r) => setTimeout(r, 2e3 * (attempt + 1)));
            continue;
          }
          throw e;
        }
      }
    }
    return (async function run() {
      const results = {};
      const queue = [...asins];
      const total = asins.length;
      let processed = 0, success = 0, failed = 0;
      post("start", { total, concurrency: CONCURRENCY });
      let partial = 0;
      async function worker() {
        while (queue.length > 0) {
          const asin = queue.shift();
          await new Promise((r) => setTimeout(r, DELAY_MS + Math.random() * 1e3));
          try {
            const data = await scrapeAsin(asin);
            const status = data._status || "ok";
            results[asin] = { ...data, status, parseMissed: data._missed || "" };
            if (status === "ok") success++;
            else {
              partial++;
            }
          } catch (e) {
            results[asin] = { status: "error", error: e.message, images: [], parseMissed: "" };
            failed++;
            if (e.message.startsWith("AUTH")) post("auth_error", { message: e.message });
          }
          processed++;
          if (processed % 5 === 0 || processed === total) {
            post("progress", { processed, success, failed, partial, total, remaining: queue.length });
          }
        }
      }
      await Promise.all(Array(CONCURRENCY).fill(null).map(() => worker()));
      if (total === 1) {
        const [firstId, sample] = Object.entries(results)[0] || ["", {}];
        post("debug_one", { target: firstId, sample });
      }
      const headers = [
        "ASIN",
        "Status",
        "ParseMissed",
        "Title",
        "Brand",
        "Price",
        "MRP",
        "Rating",
        "ReviewCount",
        "Availability",
        "Bullets",
        "CountryOfOrigin",
        "Manufacturer",
        "Packer",
        "Importer",
        "ItemWeight",
        "Dimensions",
        "Material",
        "Color",
        "Pattern",
        "BestSellersRank",
        "DateFirstAvailable",
        "GenericName",
        "NetQuantity",
        "Description",
        "SubCategory",
        "Image1",
        "Image2",
        "Image3",
        "Image4",
        "Image5",
        "Image6",
        "Image7",
        "Image8",
        "Image9",
        "Image10",
        "AllDetails",
        "Error"
      ];
      const esc = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
      const rows = Object.entries(results).map(([id, r]) => {
        const imgs = r.images || [];
        return [
          id,
          r.status,
          r.parseMissed || "",
          r.title,
          r.brand,
          r.price,
          r.mrp,
          r.rating,
          r.reviewCount,
          r.availability,
          r.bullets,
          r.countryOfOrigin,
          r.manufacturer,
          r.packer,
          r.importer,
          r.itemWeight,
          r.dimensions,
          r.material,
          r.color,
          r.pattern,
          r.bestSellersRank,
          r.dateFirstAvailable,
          r.genericName,
          r.netQuantity,
          r.description,
          r.subCategory,
          imgs[0] || "",
          imgs[1] || "",
          imgs[2] || "",
          imgs[3] || "",
          imgs[4] || "",
          imgs[5] || "",
          imgs[6] || "",
          imgs[7] || "",
          imgs[8] || "",
          imgs[9] || "",
          r.allDetails || "",
          r.error || ""
        ].map(esc).join(",");
      });
      const csv = headers.join(",") + "\n" + rows.join("\n");
      post("done", { total, success, failed, partial, csv, results });
      return { total, success, failed, partial };
    })();
  }

  // src/scrapers/flipkart.ts
  function scrapeFlipkart(fsns, options) {
    const CONCURRENCY = options?.concurrency ?? 8;
    const DELAY_MS = options?.delayMs ?? 600;
    const post = (type, payload) => window.postMessage({ __scrapegod: true, marketplace: "flipkart", type, payload }, "*");
    function stripHtml(html) {
      return (html || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#\d+;/g, "").replace(/\s+/g, " ").trim();
    }
    function firstMatch(html, patterns) {
      for (const re of patterns) {
        const m = html.match(re);
        if (m && m[1]) return stripHtml(m[1]);
      }
      return "";
    }
    function extractJsonLd(html) {
      const blobs = [];
      for (const m of html.matchAll(/<script[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi)) {
        try {
          const parsed = JSON.parse(m[1]);
          if (Array.isArray(parsed)) blobs.push(...parsed);
          else blobs.push(parsed);
        } catch {
        }
      }
      return blobs;
    }
    function getProductJsonLd(html) {
      for (const b of extractJsonLd(html)) {
        const t = b?.["@type"];
        if (t === "Product" || Array.isArray(t) && t.includes("Product")) return b;
      }
      return null;
    }
    function extractInitialState(html) {
      const patterns = [
        /window\.__INITIAL_STATE__\s*=\s*(\{[\s\S]*?\});\s*<\/script>/,
        /window\.__PRELOADED_STATE__\s*=\s*(\{[\s\S]*?\});\s*<\/script>/,
        /window\.__INITIAL_PROPS__\s*=\s*(\{[\s\S]*?\});\s*<\/script>/
      ];
      for (const re of patterns) {
        const m = html.match(re);
        if (m) {
          try {
            return JSON.parse(m[1]);
          } catch {
          }
        }
      }
      return null;
    }
    function findInObject(obj, predicate) {
      const queue = [obj];
      let depth = 0;
      while (queue.length && depth < 5e3) {
        depth++;
        const cur = queue.shift();
        if (!cur || typeof cur !== "object") continue;
        for (const [k, v] of Object.entries(cur)) {
          if (predicate(k, v)) return v;
          if (v && typeof v === "object") queue.push(v);
        }
      }
      return null;
    }
    async function scrapeFsn(fsn) {
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const resp = await fetch(`https://www.flipkart.com/product/p/itme?pid=${fsn}`, {
            headers: {
              "Accept": "text/html,application/xhtml+xml",
              "Accept-Language": "en-IN,en;q=0.9",
              "User-Agent": navigator.userAgent
            },
            credentials: "include"
          });
          if (resp.status === 401 || resp.status === 403) {
            throw new Error(`AUTH (HTTP ${resp.status}) \u2014 please sign in to www.flipkart.com first`);
          }
          if (resp.status === 503 || resp.status === 429) {
            throw new Error(`BLOCKED (HTTP ${resp.status}) \u2014 Flipkart is throttling. Lower concurrency.`);
          }
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          const html = await resp.text();
          if (html.length < 3e3 || html.includes("Page Not Found")) throw new Error("404");
          const r = {};
          const _missed = [];
          const ld = getProductJsonLd(html);
          if (ld) {
            r.title = ld.name || "";
            r.brand = (typeof ld.brand === "string" ? ld.brand : ld.brand?.name) || "";
            r.description = (ld.description || "").slice(0, 500);
            const offers = Array.isArray(ld.offers) ? ld.offers[0] : ld.offers;
            if (offers) {
              r.price = String(offers.price || offers.lowPrice || "").replace(/[^\d.]/g, "");
              r.currency = offers.priceCurrency || "INR";
              r.availability = offers.availability || "";
              r.seller = (typeof offers.seller === "string" ? offers.seller : offers.seller?.name) || "";
            }
            if (ld.aggregateRating) {
              r.rating = String(ld.aggregateRating.ratingValue || "");
              r.reviewCount = String(ld.aggregateRating.reviewCount || ld.aggregateRating.ratingCount || "");
            }
            if (ld.image) {
              r.images = Array.isArray(ld.image) ? ld.image.slice(0, 12) : [ld.image];
            }
            if (ld.sku) r.sku = ld.sku;
            if (ld.gtin13) r.gtin = ld.gtin13;
            if (ld.color) r.color = ld.color;
            if (ld.category) r.category = ld.category;
          }
          if (!r.title) {
            r.title = firstMatch(html, [
              /<h1[^>]*class="[^"]*yhB1nd[^"]*"[^>]*>([\s\S]*?)<\/h1>/,
              /<h1[^>]*class="[^"]*VU-ZEz[^"]*"[^>]*>([\s\S]*?)<\/h1>/,
              /<h1[^>]*class="[^"]*_35KyD6[^"]*"[^>]*>([\s\S]*?)<\/h1>/,
              /<span[^>]*class="[^"]*B_NuCI[^"]*"[^>]*>([\s\S]*?)<\/span>/,
              /<meta[^>]*property=["']og:title["'][^>]*content=["']([^"']+)["']/i,
              /<title>([\s\S]*?)(?:- Buy|<\/title>)/
            ]).replace(/- Buy.*$/, "").trim();
          }
          if (!r.title) _missed.push("title");
          if (!r.price) {
            r.price = firstMatch(html, [
              /class="[^"]*Nx9bqj[^"]*"[^>]*>₹([\d,]+)/,
              // 2024 layout
              /class="[^"]*CxhGGd[^"]*"[^>]*>₹([\d,]+)/,
              /class="[^"]*_30jeq3[^"]*"[^>]*>₹([\d,]+)/,
              // legacy
              /class="[^"]*_16Jk6d[^"]*"[^>]*>₹([\d,]+)/,
              /"finalPrice"\s*:\s*\{?[^}]*"value"\s*:\s*([\d.]+)/,
              /<meta[^>]*itemprop=["']price["'][^>]*content=["']([^"']+)["']/i
            ]).replace(/,/g, "");
          }
          if (!r.price) _missed.push("price");
          if (!r.mrp) {
            r.mrp = firstMatch(html, [
              /class="[^"]*yRaY8j[^"]*"[^>]*>₹([\d,]+)/,
              /class="[^"]*_3I9_wc[^"]*"[^>]*>₹([\d,]+)/,
              /class="[^"]*_3auQ3N[^"]*"[^>]*>₹([\d,]+)/,
              /class="[^"]*_2tDhp2[^"]*"[^>]*>₹([\d,]+)/
            ]).replace(/,/g, "");
          }
          if (!r.rating) {
            r.rating = firstMatch(html, [
              /class="[^"]*XQDdHH[^"]*"[^>]*>([\d.]+)/,
              /class="[^"]*_3LWZlK[^"]*"[^>]*>([\d.]+)/,
              /class="[^"]*_2d4LTz[^"]*"[^>]*>([\d.]+)/
            ]);
          }
          if (!r.reviewCount) {
            r.reviewCount = firstMatch(html, [
              /class="[^"]*Wphh3N[^"]*"[^>]*>([\d,]+)\s*Ratings/,
              /class="[^"]*row[^"]*_2afbiS[^"]*"[^>]*>([\d,]+)\s*ratings/i,
              /([\d,]+)\s*ratings\s*(?:&amp;|and|&)\s*[\d,]+\s*reviews/i
            ]).replace(/,/g, "");
          }
          const highlights = [];
          const hlSection = html.match(/Highlights[\s\S]*?<ul[^>]*>([\s\S]*?)<\/ul>/);
          if (hlSection) {
            for (const li of hlSection[1].matchAll(/<li[^>]*>([\s\S]*?)<\/li>/g)) {
              const t = stripHtml(li[1]);
              if (t && t.length > 3) highlights.push(t);
            }
          }
          r.highlights = highlights.join(" | ");
          if (!r.description) {
            r.description = firstMatch(html, [
              /class="[^"]*_1mXcCf[^"]*"[^>]*>([\s\S]*?)<\/div>/,
              /class="[^"]*yN\+\w+[^"]*"[^>]*>([\s\S]*?)<\/div>/,
              /Description[\s\S]*?<div[^>]*>([\s\S]*?)<\/div>/,
              /<meta[^>]*property=["']og:description["'][^>]*content=["']([^"']+)["']/i
            ]).slice(0, 500);
          }
          const specs = {};
          for (const m of html.matchAll(/<td[^>]*class="[^"]*_1hKmbr[^"]*"[^>]*>([\s\S]*?)<\/td>[\s\S]*?<td[^>]*class="[^"]*"[^>]*>[\s\S]*?<li[^>]*>([\s\S]*?)<\/li>/g)) {
            const k = stripHtml(m[1]).toLowerCase().trim(), v = stripHtml(m[2]).trim();
            if (k && v) specs[k] = v;
          }
          for (const m of html.matchAll(/<td[^>]*>\s*([\w\s]+?)\s*<\/td>\s*<td[^>]*>\s*<ul[^>]*>\s*<li[^>]*>([\s\S]*?)<\/li>/g)) {
            const k = stripHtml(m[1]).toLowerCase().trim(), v = stripHtml(m[2]).trim();
            if (k && v && !specs[k]) specs[k] = v;
          }
          for (const m of html.matchAll(/<div[^>]*class="[^"]*col col-3-12[^"]*"[^>]*>([\s\S]*?)<\/div>[\s\S]*?<div[^>]*class="[^"]*col col-9-12[^"]*"[^>]*>([\s\S]*?)<\/div>/g)) {
            const k = stripHtml(m[1]).toLowerCase().trim(), v = stripHtml(m[2]).trim();
            if (k && v && !specs[k]) specs[k] = v;
          }
          for (const m of html.matchAll(/<div[^>]*class="[^"]*_1OjC5I[^"]*"[^>]*>([\s\S]*?)<\/div>\s*<div[^>]*>([\s\S]*?)<\/div>/g)) {
            const k = stripHtml(m[1]).toLowerCase().trim(), v = stripHtml(m[2]).trim();
            if (k && v && !specs[k]) specs[k] = v;
          }
          r.color = r.color || specs["color"] || specs["colour"] || "";
          r.material = specs["material"] || specs["fabric"] || specs["material type"] || "";
          r.dimensions = specs["dimensions"] || specs["product dimensions"] || specs["size"] || "";
          r.weight = specs["weight"] || specs["item weight"] || specs["net weight"] || "";
          r.countryOfOrigin = specs["country of origin"] || "";
          r.manufacturer = specs["manufacturer"] || specs["marketed by"] || "";
          r.packer = specs["packer"] || "";
          r.importer = specs["importer"] || "";
          const crumbs = [];
          for (const bc of html.matchAll(/<a[^>]*class="[^"]*_2whKao[^"]*"[^>]*>([\s\S]*?)<\/a>/g)) {
            const t = stripHtml(bc[1]);
            if (t) crumbs.push(t);
          }
          if (!crumbs.length) {
            for (const bc of html.matchAll(/<a[^>]*class="[^"]*R0cyWM[^"]*"[^>]*>([\s\S]*?)<\/a>/g)) {
              const t = stripHtml(bc[1]);
              if (t) crumbs.push(t);
            }
          }
          r.subCategory = r.category || crumbs.join(" > ");
          r.offers = firstMatch(html, [
            /<span[^>]*class="[^"]*[A-Za-z]+--offerText[^"]*"[^>]*>([\s\S]*?)<\/span>/,
            /Special Price[\s\S]*?₹([\d,]+)/
          ]);
          const imgUrls = new Set(Array.isArray(r.images) ? r.images : []);
          for (const m of html.matchAll(/src="(https?:\/\/rukminim[^"]*flixcart\.com\/image\/(\d+)\/[^"]+)"/g)) {
            if (parseInt(m[2]) >= 400) imgUrls.add(m[1].replace(/\/image\/\d+\/\d+\//, "/image/832/832/"));
          }
          if (imgUrls.size < 2) {
            for (const m of html.matchAll(/https?:\/\/rukminim[^"'\s\\]*flixcart\.com\/image\/\d+\/\d+\/[^"'\s\\]+/g)) {
              imgUrls.add(m[0].replace(/\/image\/\d+\/\d+\//, "/image/832/832/"));
            }
          }
          if (imgUrls.size === 0) {
            const og = html.match(/<meta[^>]*property=["']og:image["'][^>]*content=["']([^"']+)["']/i);
            if (og) imgUrls.add(og[1]);
          }
          r.images = Array.from(imgUrls).slice(0, 12);
          if (r.images.length === 0) _missed.push("images");
          r.allSpecs = JSON.stringify(specs);
          const keyMissing = _missed.filter((f) => ["title", "price", "images"].includes(f));
          if (keyMissing.length >= 2) r._status = "partial";
          else if (keyMissing.length === 1) r._status = "ok_partial";
          else r._status = "ok";
          r._missed = _missed.join(",");
          return r;
        } catch (e) {
          if (attempt < 2 && !e.message.includes("404") && !e.message.includes("AUTH") && !e.message.includes("BLOCKED")) {
            await new Promise((r) => setTimeout(r, 2e3 * (attempt + 1)));
            continue;
          }
          throw e;
        }
      }
    }
    return (async function run() {
      const results = {};
      const queue = [...fsns];
      const total = fsns.length;
      let processed = 0, success = 0, failed = 0, partial = 0;
      post("start", { total, concurrency: CONCURRENCY });
      async function worker() {
        while (queue.length > 0) {
          const fsn = queue.shift();
          await new Promise((r) => setTimeout(r, DELAY_MS + Math.random() * 800));
          try {
            const data = await scrapeFsn(fsn);
            const status = data._status || "ok";
            results[fsn] = { ...data, status, parseMissed: data._missed || "" };
            if (status === "ok") success++;
            else partial++;
          } catch (e) {
            results[fsn] = { status: "error", error: e.message, images: [], parseMissed: "" };
            failed++;
            if (e.message.startsWith("AUTH")) post("auth_error", { message: e.message });
          }
          processed++;
          if (processed % 5 === 0 || processed === total) {
            post("progress", { processed, success, failed, partial, total, remaining: queue.length });
          }
        }
      }
      await Promise.all(Array(CONCURRENCY).fill(null).map(() => worker()));
      if (total === 1) {
        const [firstId, sample] = Object.entries(results)[0] || ["", {}];
        post("debug_one", { target: firstId, sample });
      }
      const headers = [
        "FSN",
        "Status",
        "ParseMissed",
        "Title",
        "Brand",
        "Price",
        "MRP",
        "Currency",
        "Rating",
        "ReviewCount",
        "Availability",
        "Seller",
        "Offers",
        "Highlights",
        "Description",
        "Color",
        "Material",
        "Dimensions",
        "Weight",
        "CountryOfOrigin",
        "Manufacturer",
        "Packer",
        "Importer",
        "SKU",
        "GTIN",
        "Category",
        "SubCategory",
        "Image1",
        "Image2",
        "Image3",
        "Image4",
        "Image5",
        "Image6",
        "Image7",
        "Image8",
        "Image9",
        "Image10",
        "AllSpecs",
        "Error"
      ];
      const esc = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
      const rows = Object.entries(results).map(([id, r]) => {
        const imgs = r.images || [];
        return [
          id,
          r.status,
          r.parseMissed || "",
          r.title,
          r.brand,
          r.price,
          r.mrp,
          r.currency,
          r.rating,
          r.reviewCount,
          r.availability,
          r.seller,
          r.offers,
          r.highlights,
          r.description,
          r.color,
          r.material,
          r.dimensions,
          r.weight,
          r.countryOfOrigin,
          r.manufacturer,
          r.packer,
          r.importer,
          r.sku,
          r.gtin,
          r.category,
          r.subCategory,
          imgs[0] || "",
          imgs[1] || "",
          imgs[2] || "",
          imgs[3] || "",
          imgs[4] || "",
          imgs[5] || "",
          imgs[6] || "",
          imgs[7] || "",
          imgs[8] || "",
          imgs[9] || "",
          r.allSpecs || "",
          r.error || ""
        ].map(esc).join(",");
      });
      const csv = headers.join(",") + "\n" + rows.join("\n");
      post("done", { total, success, failed, partial, csv, results });
      return { total, success, failed, partial };
    })();
  }

  // src/scrapers/myntra.ts
  function scrapeMyntra(ids, options) {
    const CONCURRENCY = options?.concurrency ?? 5;
    const DELAY_MS = options?.delayMs ?? 1e3;
    const post = (type, payload) => window.postMessage({ __scrapegod: true, marketplace: "myntra", type, payload }, "*");
    function stripHtml(html) {
      return (html || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#\d+;/g, "").replace(/\s+/g, " ").trim();
    }
    function upgradeToHiRes(url) {
      if (/\/h_\d+,q_\d+,w_\d+/.test(url))
        return url.replace(/\/h_\d+,q_\d+,w_\d+(\/v1\/)?/, "/h_2000,q_100,w_2000/v1/");
      return url.replace(/(myntassets\.com\/)assets\//, "$1h_2000,q_100,w_2000/v1/assets/");
    }
    function extractMyx(html) {
      const idx = html.search(/window\.__myx\s*=/);
      if (idx === -1) return null;
      const braceStart = html.indexOf("{", idx);
      if (braceStart === -1) return null;
      let depth = 0, braceEnd = -1;
      for (let i = braceStart; i < html.length && i < braceStart + 5e6; i++) {
        if (html[i] === "{") depth++;
        if (html[i] === "}") {
          depth--;
          if (depth === 0) {
            braceEnd = i;
            break;
          }
        }
      }
      if (braceEnd === -1) return null;
      try {
        return JSON.parse(html.substring(braceStart, braceEnd + 1));
      } catch {
        return null;
      }
    }
    async function scrapeStyleId(styleId) {
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const resp = await fetch(`https://www.myntra.com/${styleId}`, {
            headers: {
              "Accept": "text/html,application/xhtml+xml",
              "Accept-Language": "en-IN,en;q=0.9",
              "Referer": "https://www.myntra.com/"
            },
            credentials: "include"
          });
          if (resp.status === 401 || resp.status === 403) {
            throw new Error(`AUTH (HTTP ${resp.status}) \u2014 please sign in to www.myntra.com first`);
          }
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          const html = await resp.text();
          if (html.length < 3e3) throw new Error("404");
          const myx = extractMyx(html);
          if (!myx) throw new Error("NO_MYX");
          const pdp = myx.pdpData || myx.pdp || myx.data?.pdpData;
          if (!pdp) throw new Error("NO_PDP");
          const r = {};
          r.title = pdp.name || "";
          r.brand = pdp.brand?.name || "";
          r.mrp = pdp.mrp || "";
          r.price = pdp.price?.discounted || "";
          r.baseColour = pdp.baseColour || "";
          r.gender = pdp.gender || "";
          r.articleType = pdp.articleType?.typeName || "";
          r.category = pdp.category?.typeName || "";
          r.rating = pdp.ratings?.averageRating || "";
          r.ratingCount = pdp.ratings?.totalCount || "";
          const descriptors = pdp.descriptors || [];
          const getDesc = (key) => {
            const d = descriptors.find((d2) => d2.title === key);
            return d?.description ? stripHtml(d.description) : "";
          };
          r.description = getDesc("description");
          r.styleNote = getDesc("style_note");
          r.materialsCare = getDesc("materials_care_desc");
          r.manufacturer = pdp.manufacturer || "";
          r.countryOfOrigin = pdp.countryOfOrigin || "";
          const attrs = pdp.articleAttributes || {};
          r.material = attrs["Fabric"] || attrs["Material"] || attrs["Material Type"] || "";
          r.pattern = attrs["Pattern"] || "";
          r.occasion = attrs["Occasion"] || "";
          r.fit = attrs["Fit"] || "";
          r.allAttributes = JSON.stringify(attrs);
          const imgUrls = /* @__PURE__ */ new Set();
          const albums = pdp.media?.albums || [];
          if (albums.length) {
            const album = albums.find((a) => a.name === "default") || albums[0];
            for (const img of album?.images || []) {
              const src = img.imageURL || img.secureSrc || img.src;
              if (src && src.startsWith("http") && !src.includes("($")) imgUrls.add(upgradeToHiRes(src));
            }
          }
          if (imgUrls.size === 0) {
            const si = myx.styleImages || pdp.styleImages;
            if (si && typeof si === "object") {
              for (const key of Object.keys(si)) {
                const src = si[key]?.imageURL || si[key]?.secureSrc || si[key]?.src;
                if (src && src.startsWith("http") && src.includes("myntassets.com") && !src.includes("($"))
                  imgUrls.add(upgradeToHiRes(src));
              }
            }
          }
          r.images = Array.from(imgUrls).slice(0, 12);
          return r;
        } catch (e) {
          if (attempt < 2 && !e.message.includes("404") && !e.message.includes("AUTH")) {
            await new Promise((r) => setTimeout(r, 3e3 * (attempt + 1)));
            continue;
          }
          throw e;
        }
      }
    }
    return (async function run() {
      const results = {};
      const queue = [...ids];
      const total = ids.length;
      let processed = 0, success = 0, failed = 0, partial = 0;
      post("start", { total, concurrency: CONCURRENCY });
      async function worker() {
        while (queue.length > 0) {
          const id = queue.shift();
          await new Promise((r) => setTimeout(r, DELAY_MS + Math.random() * 1500));
          try {
            const data = await scrapeStyleId(id);
            const status = data.title ? "ok" : "partial";
            results[id] = { ...data, status, parseMissed: data.title ? "" : "title" };
            if (status === "ok") success++;
            else partial++;
          } catch (e) {
            results[id] = { status: "error", error: e.message, images: [], parseMissed: "" };
            failed++;
            if (e.message.startsWith("AUTH")) {
              post("auth_error", { message: e.message });
            }
          }
          processed++;
          if (processed % 5 === 0 || processed === total) {
            post("progress", { processed, success, failed, partial, total, remaining: queue.length });
          }
        }
      }
      await Promise.all(Array(CONCURRENCY).fill(null).map(() => worker()));
      if (total === 1) {
        const [firstId, sample] = Object.entries(results)[0] || ["", {}];
        post("debug_one", { target: firstId, sample });
      }
      const headers = [
        "StyleID",
        "Status",
        "Title",
        "Brand",
        "Price",
        "MRP",
        "BaseColour",
        "Gender",
        "ArticleType",
        "Category",
        "Rating",
        "RatingCount",
        "Description",
        "StyleNote",
        "MaterialsCare",
        "Manufacturer",
        "CountryOfOrigin",
        "Material",
        "Pattern",
        "Occasion",
        "Fit",
        "Image1",
        "Image2",
        "Image3",
        "Image4",
        "Image5",
        "Image6",
        "Image7",
        "Image8",
        "AllAttributes",
        "Error"
      ];
      const esc = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
      const rows = Object.entries(results).map(([id, r]) => {
        const imgs = r.images || [];
        return [
          id,
          r.status,
          r.title,
          r.brand,
          r.price,
          r.mrp,
          r.baseColour,
          r.gender,
          r.articleType,
          r.category,
          r.rating,
          r.ratingCount,
          r.description,
          r.styleNote,
          r.materialsCare,
          r.manufacturer,
          r.countryOfOrigin,
          r.material,
          r.pattern,
          r.occasion,
          r.fit,
          imgs[0] || "",
          imgs[1] || "",
          imgs[2] || "",
          imgs[3] || "",
          imgs[4] || "",
          imgs[5] || "",
          imgs[6] || "",
          imgs[7] || "",
          r.allAttributes,
          r.error || ""
        ].map(esc).join(",");
      });
      const csv = headers.join(",") + "\n" + rows.join("\n");
      post("done", { total, success, failed, partial, csv, results });
      return { total, success, failed, partial };
    })();
  }

  // src/scrapers/zepto.ts
  function scrapeZepto(productIds, options) {
    const CONCURRENCY = options?.concurrency ?? 3;
    const DELAY_MS = options?.delayMs ?? 1500;
    const post = (type, payload) => window.postMessage({ __scrapegod: true, marketplace: "zepto", type, payload }, "*");
    async function fetchZeptoProduct(productId) {
      const endpoints = [
        { url: `https://api.zeptonow.com/api/v3/product/${productId}`, method: "GET" },
        { url: `https://api.zeptonow.com/api/v4/product/${productId}`, method: "GET" },
        { url: `https://www.zeptonow.com/api/product/${productId}`, method: "GET" },
        { url: `https://api.zeptonow.com/api/v3/catalog/product?id=${productId}`, method: "GET" }
      ];
      for (const ep of endpoints) {
        try {
          const resp = await fetch(ep.url, {
            method: ep.method,
            headers: { "Accept": "application/json", "Content-Type": "application/json" },
            credentials: "include"
          });
          if (resp.status === 401 || resp.status === 403) {
            throw new Error(`AUTH (HTTP ${resp.status}) \u2014 please sign in to zeptonow.com first`);
          }
          if (resp.ok) {
            const data = await resp.json();
            if (data && (data.product || data.data || data.name || data.images)) {
              return { endpoint: ep.url, data };
            }
          }
        } catch (e) {
          if (e.message?.startsWith("AUTH")) throw e;
        }
      }
      try {
        const resp = await fetch(`https://www.zeptonow.com/product/x/${productId}`, {
          headers: { "Accept": "text/html" },
          credentials: "include",
          redirect: "follow"
        });
        if (resp.status === 401 || resp.status === 403) {
          throw new Error(`AUTH (HTTP ${resp.status}) \u2014 please sign in to zeptonow.com first`);
        }
        if (resp.ok) {
          const html = await resp.text();
          const nextData = html.match(/<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/);
          if (nextData) {
            const data = JSON.parse(nextData[1]);
            return { endpoint: "NEXT_DATA", data };
          }
          const imgUrls = [...html.matchAll(/"(https?:\/\/[^"]*(?:cdn\.zeptonow|zeptocdn|cloudfront)[^"]*\.(jpg|jpeg|png|webp)[^"]*)"/g)];
          if (imgUrls.length > 0) {
            return { endpoint: "HTML", data: { images: imgUrls.map((m) => m[1]) } };
          }
        }
      } catch (e) {
        if (e.message?.startsWith("AUTH")) throw e;
      }
      return null;
    }
    return (async function run() {
      const total = productIds.length;
      post("start", { total, concurrency: CONCURRENCY });
      const results = [];
      let processed = 0, success = 0, failed = 0;
      const queue = [...productIds];
      async function worker() {
        while (queue.length > 0) {
          const productId = queue.shift();
          await new Promise((r) => setTimeout(r, DELAY_MS * (0.5 + Math.random())));
          try {
            const result = await fetchZeptoProduct(productId);
            if (!result) throw new Error("No working API or page");
            const d = result.data;
            const product = d.product || d.data || d;
            const title = product.name || product.title || product.productName || "";
            const brand = product.brand || product.brandName || "";
            const description = (product.description || product.productDescription || "").slice(0, 500);
            let imageUrls = [];
            if (product.images && Array.isArray(product.images)) {
              imageUrls = product.images.map((img) => typeof img === "string" ? img : img.url || img.src || img.imageUrl || "").filter(Boolean);
            } else if (product.imageUrl) {
              imageUrls = [product.imageUrl];
            } else if (product.image) {
              imageUrls = [typeof product.image === "string" ? product.image : product.image.url || ""].filter(Boolean);
            }
            if (imageUrls.length === 0) {
              const jsonStr = JSON.stringify(d);
              const found = [...jsonStr.matchAll(/"(https?:\/\/[^"]*\.(jpg|jpeg|png|webp)[^"]*)"/g)];
              imageUrls = found.map((m) => m[1]).filter((u) => !u.includes("icon") && !u.includes("logo")).slice(0, 8);
            }
            imageUrls = imageUrls.slice(0, 8);
            results.push({
              productId,
              status: "ok",
              title,
              brand,
              description,
              imageCount: imageUrls.length,
              images: imageUrls
            });
            success++;
          } catch (e) {
            results.push({
              productId,
              status: "error",
              error: e.message,
              title: "",
              brand: "",
              description: "",
              imageCount: 0,
              images: []
            });
            failed++;
            if (e.message?.startsWith("AUTH")) post("auth_error", { message: e.message });
          }
          processed++;
          if (processed % 5 === 0 || processed === total) {
            post("progress", { processed, success, failed, total, remaining: queue.length });
          }
        }
      }
      await Promise.all(Array(CONCURRENCY).fill(null).map(() => worker()));
      if (total === 1) {
        post("debug_one", { target: productIds[0], sample: results[0] || {} });
      }
      const headers = [
        "ProductID",
        "Status",
        "Title",
        "Brand",
        "Description",
        "ImageCount",
        "Image1",
        "Image2",
        "Image3",
        "Image4",
        "Image5",
        "Image6",
        "Image7",
        "Image8",
        "Error"
      ];
      const esc = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
      const rows = results.map((r) => {
        const imgs = r.images || [];
        return [
          r.productId,
          r.status,
          r.title,
          r.brand,
          r.description,
          r.imageCount,
          imgs[0] || "",
          imgs[1] || "",
          imgs[2] || "",
          imgs[3] || "",
          imgs[4] || "",
          imgs[5] || "",
          imgs[6] || "",
          imgs[7] || "",
          r.error || ""
        ].map(esc).join(",");
      });
      const csv = headers.join(",") + "\n" + rows.join("\n");
      post("done", { total, success, failed, csv, results });
      return { total, success, failed };
    })();
  }

  // src/scrapers/swiggy.ts
  function scrapeSwiggyInstamart(itemIds, options) {
    const CONCURRENCY = options?.concurrency ?? 3;
    const DELAY_MS = options?.delayMs ?? 1200;
    const post = (type, payload) => window.postMessage({ __scrapegod: true, marketplace: "swiggy", type, payload }, "*");
    function stripHtml(html) {
      return (html || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#\d+;/g, "").replace(/\s+/g, " ").trim();
    }
    function firstMatch(html, patterns) {
      for (const re of patterns) {
        const m = html.match(re);
        if (m && m[1]) return stripHtml(m[1]);
      }
      return "";
    }
    function extractNextData(html) {
      const m = html.match(/<script[^>]*id=["']__NEXT_DATA__["'][^>]*>([\s\S]*?)<\/script>/);
      if (!m) return null;
      try { return JSON.parse(m[1]); } catch { return null; }
    }
    function deepFind(obj, keys, maxDepth = 8) {
      if (!obj || typeof obj !== "object" || maxDepth === 0) return undefined;
      for (const key of keys) {
        if (key in obj && obj[key] !== null && obj[key] !== undefined) return obj[key];
      }
      for (const v of Object.values(obj)) {
        if (v && typeof v === "object") {
          const found = deepFind(v, keys, maxDepth - 1);
          if (found !== undefined) return found;
        }
      }
      return undefined;
    }
    async function scrapeItem(itemId) {
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          const resp = await fetch(`https://www.swiggy.com/instamart/item/${itemId}`, {
            headers: {
              "Accept": "text/html,application/xhtml+xml",
              "Accept-Language": "en-IN,en;q=0.9",
              "Referer": "https://www.swiggy.com/instamart"
            },
            credentials: "include"
          });
          if (resp.status === 401 || resp.status === 403) {
            throw new Error(`AUTH (HTTP ${resp.status}) — please sign in to swiggy.com first`);
          }
          if (resp.status === 404) throw new Error("404 — item not found");
          if (resp.status === 429 || resp.status === 503) {
            throw new Error(`BLOCKED (HTTP ${resp.status}) — Swiggy is throttling. Try a smaller batch.`);
          }
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          const html = await resp.text();
          if (html.length < 2000) throw new Error("404");
          const r = {};
          const _missed = [];
          // --- Primary: __NEXT_DATA__ JSON ---
          const nd = extractNextData(html);
          if (nd) {
            // Swiggy embeds product under various paths depending on page version
            const product =
              deepFind(nd, ["product", "item", "itemData", "productData"]) ||
              deepFind(nd?.props?.pageProps, ["product", "item", "itemData"]) ||
              deepFind(nd?.props, ["product", "item", "itemData"]);
            if (product) {
              r.name = product.name || product.display_name || product.title || "";
              r.brand = product.brand || product.brand_name || product.manufacturer || "";
              r.description = (product.description || product.product_description || "").slice(0, 500);
              r.category = product.category || product.category_name || "";
              r.subCategory = product.sub_category || product.subcategory || "";
              // Pricing
              const pricing = product.pricing || product.price || product;
              r.mrp = String(pricing.mrp || pricing.maximum_retail_price || pricing.base_price || product.mrp || "");
              r.price = String(pricing.offer_price || pricing.discounted_price || pricing.price || pricing.sp || product.price || "");
              r.discount = String(pricing.discount_percent || pricing.discount || product.discount_percent || "");
              // Quantity / weight
              r.quantity = product.quantity || product.weight || product.net_quantity || product.pack_size || "";
              r.unitSize = product.unit_size || product.unit || "";
              // Availability
              const inv = product.inventory || product.stock || product;
              r.inStock = String(inv.in_stock ?? inv.available ?? inv.stock_available ?? true);
              // Country of origin / regulatory
              r.countryOfOrigin = product.country_of_origin || product.country || "";
              r.fssaiLicence = product.fssai_licence_numbers || product.fssai || "";
              r.manufacturer = product.manufacturer || product.marketed_by || "";
              r.importer = product.importer || "";
              // Images
              const imgs = product.images || product.image_urls || [];
              if (Array.isArray(imgs) && imgs.length) {
                r.images = imgs.map((i) => (typeof i === "string" ? i : i.url || i.src || i.image_url || "")).filter(Boolean).slice(0, 8);
              } else if (product.image_url || product.imageUrl || product.image) {
                r.images = [product.image_url || product.imageUrl || product.image];
              } else {
                r.images = [];
              }
            }
          }
          // --- Fallback: HTML regex ---
          if (!r.name) {
            r.name = firstMatch(html, [
              /<h1[^>]*>([\s\S]*?)<\/h1>/,
              /<meta[^>]*property=["']og:title["'][^>]*content=["']([^"']+)["']/i,
              /<title>([\s\S]*?)(?:\s*[-|]\s*Swiggy[\s\S]*)?<\/title>/i
            ]).replace(/\s*[-|]\s*Swiggy.*$/, "").trim();
          }
          if (!r.name) _missed.push("name");
          if (!r.price) {
            r.price = firstMatch(html, [
              /["']offer_price["']\s*:\s*([\d.]+)/,
              /["']discounted_price["']\s*:\s*([\d.]+)/,
              /₹\s*([\d,]+(?:\.\d+)?)/
            ]).replace(/,/g, "");
          }
          if (!r.price) _missed.push("price");
          if (!r.mrp) {
            r.mrp = firstMatch(html, [
              /["']mrp["']\s*:\s*([\d.]+)/,
              /["']maximum_retail_price["']\s*:\s*([\d.]+)/
            ]).replace(/,/g, "");
          }
          if (!r.images || r.images.length === 0) {
            const ogImg = html.match(/<meta[^>]*property=["']og:image["'][^>]*content=["']([^"']+)["']/i);
            r.images = ogImg ? [ogImg[1]] : [];
            if (r.images.length === 0) _missed.push("images");
          }
          const keyMissing = _missed.filter((f) => ["name", "price", "images"].includes(f));
          r._status = keyMissing.length >= 2 ? "partial" : keyMissing.length === 1 ? "ok_partial" : "ok";
          r._missed = _missed.join(",");
          return r;
        } catch (e) {
          if (attempt < 2 && !e.message.includes("404") && !e.message.includes("AUTH") && !e.message.includes("BLOCKED")) {
            await new Promise((res) => setTimeout(res, 2000 * (attempt + 1)));
            continue;
          }
          throw e;
        }
      }
    }
    return (async function run() {
      const results = {};
      const queue = [...itemIds];
      const total = itemIds.length;
      let processed = 0, success = 0, failed = 0, partial = 0;
      post("start", { total, concurrency: CONCURRENCY });
      async function worker() {
        while (queue.length > 0) {
          const itemId = queue.shift();
          await new Promise((r) => setTimeout(r, DELAY_MS + Math.random() * 1000));
          try {
            const data = await scrapeItem(itemId);
            const status = data._status || "ok";
            results[itemId] = { ...data, status, parseMissed: data._missed || "" };
            if (status === "ok") success++;
            else partial++;
          } catch (e) {
            results[itemId] = { status: "error", error: e.message, images: [], parseMissed: "" };
            failed++;
            if (e.message.startsWith("AUTH")) post("auth_error", { message: e.message });
          }
          processed++;
          if (processed % 5 === 0 || processed === total) {
            post("progress", { processed, success, failed, partial, total, remaining: queue.length });
          }
        }
      }
      await Promise.all(Array(CONCURRENCY).fill(null).map(() => worker()));
      if (total === 1) {
        const [firstId, sample] = Object.entries(results)[0] || ["", {}];
        post("debug_one", { target: firstId, sample });
      }
      const headers = [
        "ItemID", "Status", "ParseMissed",
        "Name", "Brand", "Price", "MRP", "Discount",
        "Quantity", "UnitSize", "InStock",
        "Category", "SubCategory",
        "Description",
        "CountryOfOrigin", "Manufacturer", "Importer", "FSSAILicence",
        "Image1", "Image2", "Image3", "Image4", "Image5", "Image6", "Image7", "Image8",
        "Error"
      ];
      const esc = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
      const rows = Object.entries(results).map(([id, r]) => {
        const imgs = r.images || [];
        return [
          id, r.status, r.parseMissed || "",
          r.name, r.brand, r.price, r.mrp, r.discount,
          r.quantity, r.unitSize, r.inStock,
          r.category, r.subCategory,
          r.description,
          r.countryOfOrigin, r.manufacturer, r.importer, r.fssaiLicence,
          imgs[0] || "", imgs[1] || "", imgs[2] || "", imgs[3] || "",
          imgs[4] || "", imgs[5] || "", imgs[6] || "", imgs[7] || "",
          r.error || ""
        ].map(esc).join(",");
      });
      const csv = headers.join(",") + "\n" + rows.join("\n");
      post("done", { total, success, failed, partial, csv, results });
      return { total, success, failed, partial };
    })();
  }

  // src/background.ts
  var MARKETPLACES = {
    amazon: {
      slug: "amazon",
      label: "Amazon",
      idLabel: "ASIN",
      hostMatch: "amazon.in",
      signInUrl: "https://www.amazon.in/",
      fn: scrapeAmazon
    },
    flipkart: {
      slug: "flipkart",
      label: "Flipkart",
      idLabel: "FSN",
      hostMatch: "flipkart.com",
      signInUrl: "https://www.flipkart.com/",
      fn: scrapeFlipkart
    },
    myntra: {
      slug: "myntra",
      label: "Myntra",
      idLabel: "Style ID",
      hostMatch: "myntra.com",
      signInUrl: "https://www.myntra.com/",
      fn: scrapeMyntra
    },
    zepto: {
      slug: "zepto",
      label: "Zepto",
      idLabel: "Product ID",
      hostMatch: "zeptonow.com",
      signInUrl: "https://www.zeptonow.com/",
      fn: scrapeZepto
    },
    swiggy: {
      slug: "swiggy",
      label: "Swiggy Instamart",
      idLabel: "Item ID",
      hostMatch: "swiggy.com",
      signInUrl: "https://www.swiggy.com/instamart",
      fn: scrapeSwiggyInstamart
    }
  };
  chrome.action.onClicked.addListener((tab) => {
    if (tab.id) {
      chrome.sidePanel.open({ tabId: tab.id });
    }
  });
  chrome.sidePanel.setOptions({
    enabled: true
  });
  var state = {
    isCapturing: false,
    tabId: null,
    requests: [],
    responses: /* @__PURE__ */ new Map(),
    startTime: 0
  };
  function generateCaptureId() {
    return `cap_${Date.now()}_${Math.random().toString(36).substring(2, 8)}`;
  }
  function parseHeaders(headers) {
    if (!headers) return [];
    return headers.filter((h) => h.name && h.value).map((h) => ({ name: h.name, value: h.value || "" }));
  }
  function getDomain(url) {
    try {
      return new URL(url).hostname;
    } catch {
      return "unknown";
    }
  }
  async function getConfig() {
    const result = await chrome.storage.local.get("config");
    return result.config || DEFAULT_CONFIG;
  }
  function shouldFilterUrl(url, filterPatterns) {
    return filterPatterns.some((pattern) => url.includes(pattern));
  }
  var cachedConfig = DEFAULT_CONFIG;
  getConfig().then((cfg) => {
    cachedConfig = cfg;
  });
  function startCapture(tabId) {
    state.isCapturing = true;
    state.tabId = tabId;
    state.requests = [];
    state.responses = /* @__PURE__ */ new Map();
    state.startTime = Date.now();
    getConfig().then((cfg) => {
      cachedConfig = cfg;
    });
    console.log(`[ScrapeGod] Capture started for tab ${tabId}`);
  }
  function stopCapture() {
    state.isCapturing = false;
    console.log(
      `[ScrapeGod] Capture stopped. ${state.requests.length} requests captured.`
    );
  }
  chrome.webRequest.onBeforeSendHeaders.addListener(
    (details) => {
      if (!state.isCapturing || details.tabId !== state.tabId) return;
      if (shouldFilterUrl(details.url, cachedConfig.filterPatterns)) return;
      if (state.requests.length >= cachedConfig.maxRequests) return;
      const request = {
        url: details.url,
        method: details.method,
        headers: parseHeaders(details.requestHeaders),
        timestamp: Date.now() / 1e3,
        content_type: details.requestHeaders?.find((h) => h.name.toLowerCase() === "content-type")?.value || void 0
      };
      state.requests.push(request);
    },
    { urls: ["<all_urls>"] },
    ["requestHeaders", "extraHeaders"]
  );
  chrome.webRequest.onHeadersReceived.addListener(
    (details) => {
      if (!state.isCapturing || details.tabId !== state.tabId) return;
      const response = {
        status_code: details.statusCode,
        headers: parseHeaders(details.responseHeaders),
        content_type: details.responseHeaders?.find((h) => h.name.toLowerCase() === "content-type")?.value || void 0
      };
      state.responses.set(details.url, response);
    },
    { urls: ["<all_urls>"] },
    ["responseHeaders", "extraHeaders"]
  );
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    (async () => {
      switch (message.type) {
        case "START_CAPTURE": {
          const tab = await chrome.tabs.query({
            active: true,
            currentWindow: true
          });
          if (tab[0]?.id) {
            startCapture(tab[0].id);
            sendResponse({ success: true, tabId: tab[0].id });
          } else {
            sendResponse({ success: false, error: "No active tab" });
          }
          break;
        }
        case "STOP_CAPTURE": {
          stopCapture();
          sendResponse({
            success: true,
            requestCount: state.requests.length
          });
          break;
        }
        case "GET_STATUS": {
          sendResponse({
            isCapturing: state.isCapturing,
            requestCount: state.requests.length,
            tabId: state.tabId,
            duration: state.isCapturing ? Math.round((Date.now() - state.startTime) / 1e3) : 0
          });
          break;
        }
        case "SEND_TO_BACKEND": {
          try {
            const config = await getConfig();
            const tab = await chrome.tabs.query({
              active: true,
              currentWindow: true
            });
            const activeTab = tab[0];
            const targetUrl = activeTab?.url || "unknown";
            const domain = getDomain(targetUrl);
            const cookies = await chrome.cookies.getAll({ domain });
            const capturedCookies = cookies.map((c) => ({
              name: c.name,
              value: c.value,
              domain: c.domain,
              path: c.path,
              secure: c.secure,
              http_only: c.httpOnly,
              same_site: c.sameSite || void 0,
              expires: c.expirationDate ? new Date(c.expirationDate * 1e3).toISOString() : void 0
            }));
            const responses = state.requests.map((req) => {
              const resp = state.responses.get(req.url);
              return resp || { status_code: 0, headers: [] };
            });
            const capture = {
              capture_id: generateCaptureId(),
              target_url: targetUrl,
              target_domain: domain,
              requests: state.requests,
              responses,
              cookies: capturedCookies,
              user_agent: navigator.userAgent,
              page_title: activeTab?.title || void 0,
              captured_at: (/* @__PURE__ */ new Date()).toISOString(),
              user_notes: message.userNotes || void 0,
              target_data_description: message.targetData || void 0,
              scraping_intent: message.targetData || message.userNotes || void 0,
              output_format: message.outputFormat || "json",
              scraper_mode: message.scraperMode || "one_shot"
            };
            const response = await fetch(`${config.backendUrl}/scrape`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(capture)
            });
            if (!response.ok) {
              throw new Error(`Backend returned ${response.status}`);
            }
            const result = await response.json();
            sendResponse({ success: true, result });
          } catch (error) {
            sendResponse({ success: false, error: error.message });
          }
          break;
        }
        case "UPDATE_CONFIG": {
          await chrome.storage.local.set({ config: message.config });
          sendResponse({ success: true });
          break;
        }
        case "LIST_MARKETPLACES": {
          sendResponse({
            marketplaces: Object.values(MARKETPLACES).map((m) => ({
              slug: m.slug,
              label: m.label,
              idLabel: m.idLabel,
              hostMatch: m.hostMatch,
              signInUrl: m.signInUrl
            }))
          });
          break;
        }
        case "RUN_MARKETPLACE": {
          try {
            const { slug, ids, options } = message;
            const def = MARKETPLACES[slug];
            if (!def) {
              sendResponse({ success: false, error: `Unknown marketplace: ${slug}` });
              break;
            }
            const tabs = await chrome.tabs.query({});
            const target = tabs.find((t) => t.url && t.url.includes(def.hostMatch)) || (await chrome.tabs.query({ active: true, currentWindow: true }))[0];
            if (!target || !target.id) {
              sendResponse({
                success: false,
                error: `No open ${def.label} tab. Open ${def.signInUrl} and sign in first.`
              });
              break;
            }
            if (!target.url || !target.url.includes(def.hostMatch)) {
              sendResponse({
                success: false,
                error: `Active tab is not on ${def.label}. Switch to ${def.signInUrl} (signed in) and try again.`
              });
              break;
            }
            await chrome.scripting.executeScript({
              target: { tabId: target.id },
              world: "MAIN",
              // injectImmediately so we don't wait for navigation
              injectImmediately: true,
              func: def.fn,
              args: [ids, options || {}]
            });
            sendResponse({ success: true, tabId: target.id });
          } catch (err) {
            sendResponse({ success: false, error: err?.message || String(err) });
          }
          break;
        }
        case "SCRAPER_EVENT": {
          try {
            chrome.runtime.sendMessage({
              type: "SCRAPER_EVENT_BROADCAST",
              marketplace: message.marketplace,
              eventType: message.eventType,
              payload: message.payload
            });
          } catch {
          }
          sendResponse({ ok: true });
          break;
        }
        default:
          sendResponse({ error: "Unknown message type" });
      }
    })();
    return true;
  });
})();
//# sourceMappingURL=background.js.map
