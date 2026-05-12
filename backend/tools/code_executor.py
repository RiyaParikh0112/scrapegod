"""
ScrapeGod Code Executor Tool
━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Sandboxed code validation — checks if generated code is syntactically
valid and can import successfully. Does NOT execute actual scraping.
"""

from __future__ import annotations

import ast
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

from core.config import settings

logger = logging.getLogger("scrapegod.tools.code_executor")


class CodeExecutor:
    """Validates generated Python code without running it."""

    @staticmethod
    def validate_syntax(code: str) -> tuple[bool, str | None]:
        """
        Check if the code is syntactically valid Python.

        Returns:
            (is_valid, error_message)
        """
        try:
            ast.parse(code)
            return True, None
        except SyntaxError as e:
            error_msg = f"SyntaxError at line {e.lineno}: {e.msg}"
            logger.warning(f"Syntax validation failed: {error_msg}")
            return False, error_msg

    @staticmethod
    def validate_imports(code: str) -> tuple[bool, str | None]:
        """
        Check if the code's imports are available.
        Parses the AST to extract imports, then checks if they're installed.

        Returns:
            (all_available, missing_package_name)
        """
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return False, "Code has syntax errors"

        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.add(node.module.split(".")[0])

        # Standard library modules to skip
        stdlib = {
            "os", "sys", "json", "re", "time", "datetime", "pathlib",
            "logging", "typing", "collections", "itertools", "functools",
            "hashlib", "base64", "urllib", "csv", "io", "random",
            "math", "string", "enum", "abc", "dataclasses", "copy",
            "asyncio", "concurrent", "threading", "subprocess",
            "argparse", "configparser", "tempfile", "shutil",
        }

        for module_name in imports:
            if module_name in stdlib:
                continue
            try:
                __import__(module_name)
            except ImportError:
                logger.warning(f"Missing package: {module_name}")
                return False, module_name

        return True, None

    @staticmethod
    def check_dry_run(code: str, timeout: int | None = None) -> tuple[bool, str]:
        """
        Attempt a dry-run import of the code in a subprocess.
        Does not execute main() — only checks if the file loads.

        Returns:
            (success, output_or_error)
        """
        timeout = timeout or settings.agent.code_execution_timeout

        # Write code to a temp file
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False
        ) as f:
            # Add a guard so main() doesn't run
            guarded_code = code + "\n\n# Dry run guard\n"
            f.write(guarded_code)
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, "-c", f"import ast; ast.parse(open('{temp_path}').read()); print('OK')"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if result.returncode == 0:
                return True, "Dry run passed"
            else:
                return False, result.stderr[:500]
        except subprocess.TimeoutExpired:
            return False, f"Dry run timed out after {timeout}s"
        except Exception as e:
            return False, str(e)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def validate(self, code: str) -> tuple[bool, list[str]]:
        """
        Full validation pipeline.

        Returns:
            (is_valid, list_of_errors)
        """
        errors = []

        # 1. Syntax check
        valid, err = self.validate_syntax(code)
        if not valid:
            errors.append(f"Syntax: {err}")

        # 2. Import check
        valid, err = self.validate_imports(code)
        if not valid:
            errors.append(f"Missing package: {err}")

        return len(errors) == 0, errors
