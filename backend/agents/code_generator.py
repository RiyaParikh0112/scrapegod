"""
CodeGenerator Agent
━━━━━━━━━━━━━━━━━━━
Generates clean, well-commented scraper code based on strategy and analysis.

Input:  ScrapingStrategy + CaptureAnalysis + RAGContext
Output: GeneratedScraper (complete runnable code)
"""

from __future__ import annotations

import json
import logging
import re

from agents.base import BaseAgent
from core.llm_client import LLMClient
from core.schemas import (
    CaptureAnalysis,
    GeneratedScraper,
    IntentAnalysis,
    OutputFormat,
    RAGContext,
    ScrapingStrategy,
    ScrapingMethod,
    ScraperMode,
)
from core.state import GraphState

logger = logging.getLogger("scrapegod.agents.code_generator")


class CodeGeneratorAgent(BaseAgent):
    """Generates complete, runnable scraper code."""

    def __init__(self, llm_client: LLMClient | None = None):
        super().__init__(name="code_generator", llm_client=llm_client)

    async def execute(self, state: GraphState) -> dict:
        """Generate scraper code from strategy and analysis."""
        analysis: CaptureAnalysis | None = state.get("capture_analysis")
        strategy: ScrapingStrategy | None = state.get("scraping_strategy")
        network_capture = state.get("network_capture")

        if analysis is None:
            raise ValueError("Cannot generate code — capture analysis is missing (upstream agent failed)")
        if strategy is None:
            raise ValueError("Cannot generate code — scraping strategy is missing (upstream agent failed)")

        # ━━ TEMPLATE PATH (id-driven, marketplace) ━━
        # If we know this is an ID-driven site, use the deterministic template.
        # The LLM only writes the _parse() body — never the scaffold.
        if strategy.is_id_driven and network_capture is not None:
            return await self._generate_from_template(network_capture, analysis, strategy)

        rag_context: RAGContext | None = state.get("rag_context")

        # Get user notes (contains mode info like BUILD SCRAPER ENGINE)
        user_notes = ""
        target_desc = ""
        if network_capture:
            user_notes = getattr(network_capture, 'user_notes', '') or ''
            target_desc = getattr(network_capture, 'target_data_description', '') or ''

        # If the caller didn't list specific fields AND didn't already inject an
        # "EXTRACT EVERYTHING" tag from the popup, add one ourselves. This makes
        # the "scrape everything" behavior the default for API/curl callers too.
        if not target_desc and "[EXTRACT EVERYTHING" not in user_notes:
            user_notes = (
                "[EXTRACT EVERYTHING — no specific fields requested. Pull every "
                "structured attribute available: title, brand, price, MRP, "
                "discount %, currency, all images (list), rating, review_count, "
                "availability/in_stock, seller_name, all spec key/value pairs "
                "(specifications/highlights/details), bullet points, description, "
                "category breadcrumbs, variants/sizes/colors, offers, JSON-LD "
                "product schema. Be exhaustive — when in doubt, include it.]\n"
                + user_notes
            )

        # Build detailed code generation prompt
        prompt = self._build_code_prompt(analysis, strategy, rag_context, user_notes)

        # Use raw generation for code (not JSON mode)
        raw_code = await self.llm.generate_raw(
            agent_name=self.name,
            prompt=prompt,
            system_prompt=self._get_system_prompt(strategy),
            temperature=0.2,  # Slightly higher for creative code
        )

        # Extract clean Python code from response
        clean_code = self._extract_code(raw_code)

        # ━━━ Post-process: auto-patch common LLM bugs ━━━
        clean_code = self._post_process_code(clean_code, strategy)

        # Build the GeneratedScraper model
        scraper = GeneratedScraper(
            capture_id=analysis.capture_id,
            code=clean_code,
            filename=f"scraper_{analysis.target_domain.replace('.', '_')}.py",
            dependencies=strategy.required_packages,
            instructions=self._generate_instructions(strategy),
            has_error_handling="try" in clean_code and "except" in clean_code,
            has_rate_limiting="sleep" in clean_code or "delay" in clean_code,
            has_retry_logic="retry" in clean_code.lower() or "attempt" in clean_code.lower(),
            confidence_score=strategy.confidence_score * 0.9,
        )

        logger.info(
            f"Code generated: {len(clean_code)} chars, "
            f"deps={scraper.dependencies}, "
            f"error_handling={scraper.has_error_handling}"
        )

        return {"generated_scraper": scraper}

    async def _generate_from_template(
        self,
        capture,
        analysis: CaptureAnalysis,
        strategy: ScrapingStrategy,
    ) -> dict:
        """
        Build an ID-driven scraper from the deterministic Python template.
        The LLM ONLY produces the body of _parse(raw, target) — selectors.
        Falls back to a JSON-LD-aware generic parser if the LLM fails.
        """
        from agents.template_scraper import render_template, PARSE_FN_PROMPT

        # Pick the largest response body preview we have as the sample for the LLM
        sample_body = ""
        for resp in capture.responses:
            if resp.body_preview and len(resp.body_preview) > len(sample_body):
                sample_body = resp.body_preview
        if not sample_body:
            # No response bodies captured; use any response notes from the analysis
            sample_body = analysis.data_structure_preview or "(no sample body captured)"
        sample_body = sample_body[:4000]

        fields_wanted = (
            capture.target_data_description
            or ", ".join(strategy.fields_to_extract)
            or "Every visible product attribute"
        )

        prompt = PARSE_FN_PROMPT.format(
            target_domain=capture.target_domain or "",
            marketplace=(strategy.marketplace or analysis.marketplace or "unknown"),
            sample_body=sample_body,
            fields_wanted=fields_wanted,
        )

        parse_body: str | None = None
        try:
            raw = await self.llm.generate_raw(
                agent_name=self.name,
                prompt=prompt,
                system_prompt=(
                    "Write ONLY the body of the function _parse(raw, target). "
                    "4-space indented, no surrounding code, no markdown, no def line. "
                    "Wrap every extraction in try/except. Never raise. "
                    "Return a dict of extracted fields."
                ),
                temperature=0.1,
            )
            cleaned = self._extract_parse_body(raw)
            if cleaned and "return" in cleaned:
                parse_body = cleaned
            else:
                logger.warning("LLM _parse body looked empty or returnless — using fallback")
        except Exception as e:
            logger.warning(f"LLM failed for _parse body ({e}) — using generic JSON-LD fallback")

        code = render_template(capture, analysis, strategy, parse_body=parse_body)

        # Final safety: AST-parse before saving
        import ast
        try:
            ast.parse(code)
        except SyntaxError as e:
            logger.error(f"Templated scraper failed AST parse ({e}) — emitting fallback")
            code = render_template(capture, analysis, strategy, parse_body=None)

        from core.schemas import GeneratedScraper
        scraper = GeneratedScraper(
            capture_id=analysis.capture_id,
            code=code,
            filename=f"scraper_{(capture.target_domain or 'scraper').replace('.', '_')}.py",
            dependencies=strategy.required_packages or ["httpx", "tenacity", "lxml"],
            instructions=self._generate_instructions(strategy),
            has_error_handling=True,
            has_rate_limiting=True,
            has_retry_logic=True,
            confidence_score=0.9 if parse_body else 0.6,
        )
        logger.info(
            f"Template scraper generated: {len(code)} chars, "
            f"llm_parse_body={'yes' if parse_body else 'fallback'}"
        )
        return {"generated_scraper": scraper}

    @staticmethod
    def _extract_parse_body(raw: str) -> str:
        """Pull just the function body out of whatever the LLM returned and
        re-indent it cleanly so it sits inside `def _parse(...):`."""
        import textwrap
        text = raw or ""
        # Strip markdown fences if present
        if "```" in text:
            m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
            if m:
                text = m.group(1)
        # Drop any `def _parse(...):` the LLM included
        text = re.sub(r"^\s*def\s+_parse\([^)]*\)[^:]*:\s*\n", "", text, count=1)
        # Normalize: dedent the whole block to column 0, then re-indent by 4
        dedented = textwrap.dedent(text).rstrip()
        if not dedented:
            return ""
        body = textwrap.indent(dedented, "    ") + "\n"
        return body

    def _build_code_prompt(
        self,
        analysis: CaptureAnalysis,
        strategy: ScrapingStrategy,
        rag_context: RAGContext | None,
        user_notes: str = "",
    ) -> str:
        """Build the detailed code generation prompt."""
        # Build endpoint details
        endpoints_str = ""
        for ep in analysis.data_endpoints:
            endpoints_str += f"\n  - {ep.method} {ep.url}"
            if ep.required_headers:
                headers = {h.name: h.value for h in ep.required_headers}
                endpoints_str += f"\n    Headers: {json.dumps(headers)}"
            if ep.required_params:
                endpoints_str += f"\n    Params: {json.dumps(ep.required_params)}"

        # RAG examples
        rag_examples = ""
        if rag_context and rag_context.similar_scrapers:
            best = rag_context.similar_scrapers[0]
            rag_examples = (
                f"\n\nREFERENCE SCRAPER (for {best.domain}, "
                f"strategy={best.strategy_used.value}):\n"
                f"```python\n{best.code[:1500]}\n```"
            )

        # ID-driven context (Amazon ASIN, Flipkart FSN, Myntra style_id…)
        if strategy.is_id_driven and strategy.id_url_template:
            id_block = (
                f"\n━━ PER-ID SCRAPER (marketplace={strategy.marketplace}) ━━\n"
                f"This site uses per-ID product URLs. The scraper MUST be ID-driven.\n"
                f"URL_TEMPLATE = {strategy.id_url_template!r}\n"
                f"ID_PARAM_NAME = {strategy.id_param_name!r}  # e.g. 'asin', 'fsn', 'style_id'\n"
                f"ID_REGEX     = {strategy.id_regex!r}\n"
                f"\nMandatory: implement scrape(target) so it accepts either a bare ID "
                f"or a full URL — see the contract in the system prompt.\n"
            )
        else:
            id_block = ""

        prompt = self.build_prompt(
            target_domain=analysis.target_domain,
            method=strategy.primary_method.value,
            fallback_method=(
                strategy.fallback_method.value if strategy.fallback_method else "none"
            ),
            endpoints=endpoints_str or "No specific endpoints identified",
            auth_type=analysis.auth_type.value,
            auth_strategy=strategy.auth_strategy or "No auth needed",
            required_headers=json.dumps(strategy.required_headers),
            required_cookies=json.dumps(strategy.required_cookies),
            pagination_type=analysis.pagination_type.value,
            pagination_strategy=strategy.pagination_strategy or "No pagination",
            max_pages=strategy.max_pages,
            anti_detection=strategy.anti_detection_level.value,
            use_random_delays=strategy.use_random_delays,
            min_delay=strategy.min_delay_seconds,
            max_delay=strategy.max_delay_seconds,
            scraper_mode=strategy.scraper_mode.value,
            output_format=strategy.output_format,
            fields_to_extract=json.dumps(strategy.fields_to_extract),
            packages=json.dumps(strategy.required_packages),
            response_format=analysis.response_format or "unknown",
            data_preview=analysis.data_structure_preview or "N/A",
            rag_examples=rag_examples + id_block,
            user_notes=user_notes or "None",
        )

        return prompt

    def _get_system_prompt(self, strategy: ScrapingStrategy) -> str:
        """Load system prompt from file with method-specific hints."""
        from agents.base import PROMPTS_DIR
        # Try to load from prompts file
        prompt_path = PROMPTS_DIR / "system_code_generator.txt"
        if prompt_path.exists():
            base = prompt_path.read_text().strip()
        else:
            base = (
                "You are an expert Python web scraper developer. "
                "Write clean, production-quality, well-commented code. "
                "NEVER access list[0] without checking if list is empty. "
                "ALWAYS handle the case where 0 results are scraped. "
                "ALWAYS save to BOTH JSON and CSV files. "
                "ALWAYS use try/except around network and parse operations. "
                "ALWAYS set timeout=30 on requests. "
                "Output ONLY the Python code. No explanations."
            )

        method_hints = {
            ScrapingMethod.DIRECT_HTTP: (
                "Use httpx for HTTP requests. "
                "Set proper headers and user agent."
            ),
            ScrapingMethod.CURL_CFFI: (
                "Use curl_cffi with impersonation for TLS fingerprinting. "
                "Example: from curl_cffi.requests import Session; "
                "session = Session(impersonate='chrome')"
            ),
            ScrapingMethod.PLAYWRIGHT_STEALTH: (
                "Use playwright with playwright-stealth. "
                "from playwright.async_api import async_playwright; "
                "from playwright_stealth import stealth_async"
            ),
            ScrapingMethod.HYBRID: (
                "Start with curl_cffi (impersonate='chrome'), fall back to "
                "Playwright if needed."
            ),
        }

        hint = method_hints.get(strategy.primary_method, "")
        return f"{base}\n\nMethod hint: {hint}"

    def _extract_code(self, raw: str) -> str:
        """Extract clean Python code from LLM response."""
        # Try to find Python code block
        pattern = r"```(?:python)?\s*\n(.*?)```"
        matches = re.findall(pattern, raw, re.DOTALL)
        if matches:
            # Return the longest code block
            return max(matches, key=len).strip()

        # If no code block, check if it looks like Python directly
        lines = raw.strip().split("\n")
        code_lines = []
        in_code = False
        for line in lines:
            if line.strip().startswith(("import ", "from ", "def ", "class ", "#", "async ")):
                in_code = True
            if in_code:
                code_lines.append(line)

        if code_lines:
            return "\n".join(code_lines).strip()

        # Last resort — return everything
        return raw.strip()

    def _post_process_code(self, code: str, strategy: ScrapingStrategy) -> str:
        """
        Auto-patch common LLM code generation bugs + inject production hardening.
        This is the safety net that makes ScrapeGod reliable.

        Patches applied (in order):
          1.  Fix empty list[0] access
          2.  Add missing stdlib imports (csv, json, logging, time, os)
          3.  Fix dangerously short timeouts
          4.  Auto-upgrade httpx → curl_cffi for anti-bot sites
          5.  Guard save_to_csv against empty data
          6.  Add tenacity retry wrapper around fetch functions
          7.  Inject proxy support via PROXY_URL env var
          8.  Timestamp-based output filenames (no overwrites)
          9.  Live-mode __main__ loop (if scraper_mode=live)
          10. Batch-mode main() accepts id list (if scraper_mode=batch)
          11. Structured startup banner + logging config
        """
        from core.schemas import ScraperMode

        # ━━ 1. Fix empty list access ━━
        if "[0].keys()" in code:
            code = re.sub(
                r'fieldnames\s*=\s*(\w+)\[0\]\.keys\(\)',
                r'if not \1:\n        logging.warning("No data scraped")\n        return\n    fieldnames = \1[0].keys()',
                code,
            )
            logger.info("Post-process: Fixed empty list[0] access")

        # ━━ 2. Missing imports ━━
        needed = {
            "csv.": "import csv",
            "json.": "import json",
            "logging.": "import logging",
            "time.sleep": "import time",
            "os.environ": "import os",
            "datetime.": "from datetime import datetime",
            "hashlib.": "import hashlib",
        }
        import_block = ""
        for trigger, imp in needed.items():
            if trigger in code and imp not in code:
                import_block += imp + "\n"
                logger.info(f"Post-process: Added '{imp}'")
        if import_block:
            code = import_block + code

        # ━━ 3. Fix short timeouts ━━
        code = re.sub(r'timeout\s*=\s*[5-9](?:\.0)?\b', 'timeout=30', code)
        code = re.sub(r'timeout\s*=\s*1[0-5](?:\.0)?\b', 'timeout=30', code)

        # ━━ 4. Auto-upgrade httpx → curl_cffi for anti-bot sites ━━
        if (strategy.anti_detection_level.value in ("medium", "high", "extreme")
                and "httpx" in code and "curl_cffi" not in code):
            code = code.replace("import httpx", "from curl_cffi.requests import Session as _CurlSession")
            code = code.replace("httpx.get(", "_CurlSession(impersonate='chrome').get(")
            code = code.replace("httpx.Client(", "_CurlSession(impersonate='chrome',")
            code = code.replace("httpx.AsyncClient(", "_CurlSession(impersonate='chrome',")
            logger.info("Post-process: Upgraded httpx → curl_cffi")

        # ━━ 5. Guard save_to_csv ━━
        if "def save_to_csv" in code:
            code = re.sub(
                r'(def save_to_csv\([^)]*\)\s*(?:->.*?)?\s*:\s*\n(?:\s+""".*?"""\s*\n)?)',
                lambda m: m.group(0) + '    if not data:\n        logging.warning("No data to save")\n        return\n',
                code,
                flags=re.DOTALL,
            )

        # ━━ 6. Inject tenacity retry if not present ━━
        if ("tenacity" not in code and
                ("requests.get" in code or "session.get" in code
                 or "httpx.get" in code or ".get(" in code)):
            tenacity_import = (
                "from tenacity import retry, stop_after_attempt, "
                "wait_exponential, retry_if_exception_type\n"
                "import requests as _req_lib\n"
            )
            retry_decorator = (
                "@retry(\n"
                "    stop=stop_after_attempt(3),\n"
                "    wait=wait_exponential(multiplier=1, min=2, max=10),\n"
                "    retry=retry_if_exception_type(Exception),\n"
                "    reraise=True,\n"
                ")\n"
            )
            # Find first def that looks like a fetch/scrape function
            code = re.sub(
                r'(def (?:fetch|scrape|get_data|request|_fetch|_request)[^\n]*:\n)',
                retry_decorator + r'\1',
                code,
                count=1,
            )
            if "from tenacity" not in code:
                code = tenacity_import + code
            logger.info("Post-process: Added tenacity retry decorator")

        # ━━ 7. Proxy support via PROXY_URL env var ━━
        proxy_snippet = (
            "\n# ━━ Proxy Support (set PROXY_URL env var to enable) ━━\n"
            "import os as _os_proxy\n"
            "_PROXY_URL = _os_proxy.environ.get('PROXY_URL', '')\n"
            "_PROXIES = {'http': _PROXY_URL, 'https': _PROXY_URL} "
            "if _PROXY_URL else {}\n"
        )
        if "PROXY_URL" not in code and "proxies" not in code:
            # Insert after imports block
            insert_pos = max(
                code.rfind("\nimport "),
                code.rfind("\nfrom "),
            )
            if insert_pos > 0:
                insert_pos = code.find("\n", insert_pos + 1) + 1
                code = code[:insert_pos] + proxy_snippet + code[insert_pos:]
            logger.info("Post-process: Injected proxy support")

        # ━━ 8. Timestamp filenames ━━
        code = re.sub(
            r'(["\'])output\.json\1',
            r'"output_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"',
            code,
        )
        code = re.sub(
            r'(["\'])output\.csv\1',
            r'"output_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".csv"',
            code,
        )

        # ━━ 9. Live mode: replace simple __main__ with polling loop ━━
        if strategy.scraper_mode == ScraperMode.LIVE:
            interval = strategy.schedule_interval_seconds or 60
            live_main = f'''
if __name__ == "__main__":
    import hashlib as _hl, time as _t, json as _jj, argparse as _ap
    _p = _ap.ArgumentParser()
    _p.add_argument("--interval", type=int, default={interval})
    _p.add_argument("--max-runs", type=int, default=0)
    _args = _p.parse_args()

    logging.basicConfig(level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s")
    logging.info(f"Live mode: interval={{_args.interval}}s")

    _last_hash = None
    _run = 0
    while True:
        _run += 1
        if _args.max_runs and _run > _args.max_runs:
            logging.info("Max runs reached — exiting")
            break
        try:
            _data = scrape()
            _h = _hl.md5(_jj.dumps(_data, sort_keys=True, default=str).encode()).hexdigest()
            if _h != _last_hash:
                logging.info(f"[Run {{_run}}] CHANGED — saving")
                _ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                with open(f"live_{{_ts}}.json", "w") as _f:
                    _jj.dump(_data, _f, indent=2, default=str)
                print(_jj.dumps(_data, default=str))
                _last_hash = _h
            else:
                logging.info(f"[Run {{_run}}] No change")
        except Exception as _e:
            logging.error(f"[Run {{_run}}] Error: {{_e}}")
        _t.sleep(_args.interval)
'''
            # Remove existing __main__ block
            code = re.sub(
                r'\nif __name__\s*==\s*["\']__main__["\'].*',
                '',
                code,
                flags=re.DOTALL,
            )
            code = code.rstrip() + "\n" + live_main
            logger.info("Post-process: Injected live-mode polling __main__")

        # ━━ 9.5 Inject scrape_many() + URL_TEMPLATE / DEFAULT_URL helpers if missing ━━
        # This guarantees the scrape(target=None) / scrape_many() contract
        # so the batch_runner and external tools can rely on it.
        if "def scrape_many(" not in code:
            helper = (
                "\n\n# ━━ Auto-injected contract helpers (scrape_many, _to_url) ━━\n"
                "def _to_url(target):\n"
                "    \"\"\"Expand a bare ID into a URL using URL_TEMPLATE if defined.\"\"\"\n"
                "    if target is None:\n"
                "        return DEFAULT_URL if 'DEFAULT_URL' in globals() else None\n"
                "    if isinstance(target, str) and target.startswith('http'):\n"
                "        return target\n"
                "    tmpl = globals().get('URL_TEMPLATE')\n"
                "    if tmpl and '{id}' in tmpl:\n"
                "        return tmpl.format(id=target)\n"
                "    return target\n"
                "\n"
                "def scrape_many(targets):\n"
                "    \"\"\"Run scrape() for each target with a small delay.\"\"\"\n"
                "    import time as _t, random as _r\n"
                "    results = []\n"
                "    for t in targets or []:\n"
                "        try:\n"
                "            r = scrape(t) if 'scrape' in globals() else None\n"
                "        except Exception as _e:\n"
                "            r = {'_error': str(_e), '_target': t}\n"
                "        if isinstance(r, list):\n"
                "            for item in r:\n"
                "                if isinstance(item, dict):\n"
                "                    item.setdefault('_target', t)\n"
                "            results.extend(r)\n"
                "        elif isinstance(r, dict):\n"
                "            r.setdefault('_target', t)\n"
                "            results.append(r)\n"
                "        else:\n"
                "            results.append({'_target': t, '_value': r})\n"
                "        _t.sleep(_r.uniform(0.8, 1.8))\n"
                "    return results\n"
            )
            # Place near end, before __main__ block if present
            if "if __name__" in code:
                code = re.sub(
                    r"(\nif __name__\s*==\s*[\"']__main__[\"'])",
                    helper + r"\1",
                    code,
                    count=1,
                )
            else:
                code = code.rstrip() + helper

        # ━━ 9.6 Inject minimal main() if missing ━━
        if "def main(" not in code:
            main_block = (
                "\n\ndef main():\n"
                "    \"\"\"Auto-injected CLI: --target, --ids, --input, --output, --format.\"\"\"\n"
                "    import argparse as _ap, csv as _csv, json as _json\n"
                "    from datetime import datetime as _dt\n"
                "    p = _ap.ArgumentParser()\n"
                "    p.add_argument('--target', default=None)\n"
                "    p.add_argument('--ids', default=None, help='Comma-separated IDs/URLs')\n"
                "    p.add_argument('--input', default=None, help='File of IDs (txt/csv/json)')\n"
                "    p.add_argument('--output', default=None)\n"
                "    p.add_argument('--format', choices=['json','csv','both'], default='both')\n"
                "    args = p.parse_args()\n"
                "    targets = []\n"
                "    if args.target: targets.append(args.target)\n"
                "    if args.ids: targets.extend([x.strip() for x in args.ids.split(',') if x.strip()])\n"
                "    if args.input:\n"
                "        import os as _os\n"
                "        with open(args.input) as _f:\n"
                "            txt = _f.read()\n"
                "        if args.input.endswith('.json'):\n"
                "            arr = _json.loads(txt)\n"
                "            targets.extend(arr if isinstance(arr, list) else [arr])\n"
                "        elif args.input.endswith('.csv'):\n"
                "            r = _csv.DictReader(txt.splitlines())\n"
                "            for row in r:\n"
                "                v = row.get('id') or row.get('asin') or row.get('fsn') or next(iter(row.values()), None)\n"
                "                if v: targets.append(v.strip())\n"
                "        else:\n"
                "            targets.extend([l.strip() for l in txt.splitlines() if l.strip()])\n"
                "    if targets:\n"
                "        data = scrape_many(targets)\n"
                "    else:\n"
                "        single = scrape() if 'scrape' in globals() else None\n"
                "        data = single if isinstance(single, list) else [single] if single else []\n"
                "    stem = args.output or (globals().get('TARGET_DOMAIN','scraper').replace('.','_') + '_' + _dt.now().strftime('%Y%m%d_%H%M%S'))\n"
                "    if args.format in ('json','both'):\n"
                "        with open(stem + '.json','w',encoding='utf-8') as f: _json.dump(data, f, indent=2, default=str, ensure_ascii=False)\n"
                "    if args.format in ('csv','both') and data:\n"
                "        keys = []\n"
                "        for row in data:\n"
                "            if isinstance(row, dict):\n"
                "                for k in row.keys():\n"
                "                    if k not in keys: keys.append(k)\n"
                "        with open(stem + '.csv','w',newline='',encoding='utf-8') as f:\n"
                "            w = _csv.DictWriter(f, fieldnames=keys, extrasaction='ignore')\n"
                "            w.writeheader()\n"
                "            for row in data:\n"
                "                if isinstance(row, dict): w.writerow(row)\n"
                "    print(_json.dumps({'count': len(data) if data else 0, 'output': stem}, default=str))\n"
            )
            if "if __name__" in code:
                code = re.sub(
                    r"(\nif __name__\s*==\s*[\"']__main__[\"'])",
                    main_block + r"\1",
                    code,
                    count=1,
                )
            else:
                code = code.rstrip() + main_block + "\n\nif __name__ == \"__main__\":\n    main()\n"

        # ━━ 10. Structured startup logging banner ━━
        if 'logging.basicConfig' not in code and 'logging.' in code:
            log_setup = (
                "\nlogging.basicConfig(\n"
                "    level=logging.INFO,\n"
                "    format='%(asctime)s | %(levelname)s | %(message)s',\n"
                ")\n"
                "logger = logging.getLogger(__name__)\n"
            )
            # Insert after imports
            last_import = max(code.rfind("\nimport "), code.rfind("\nfrom "))
            if last_import > 0:
                eol = code.find("\n", last_import + 1) + 1
                code = code[:eol] + log_setup + code[eol:]

        return code

    def _generate_instructions(self, strategy: ScrapingStrategy) -> str:
        """Generate human-readable usage instructions."""
        deps = " ".join(strategy.required_packages) if strategy.required_packages else "httpx"
        return (
            f"1. Install dependencies: pip install {deps}\n"
            f"2. Run: python {strategy.capture_id}_scraper.py\n"
            f"3. Output: {strategy.output_format} file in current directory\n"
            f"4. Method: {strategy.primary_method.value}"
        )

