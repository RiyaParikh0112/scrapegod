"""
ScrapeGod Entry Point
━━━━━━━━━━━━━━━━━━━━━
Run with: python run.py
"""

import uvicorn
from core.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "api.main:app",
        host=settings.api.host,
        port=settings.api.port,
        reload=settings.api.debug,
        log_level="debug" if settings.api.debug else "info",
    )
