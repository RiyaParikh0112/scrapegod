/**
 * ScrapeGod Shared Types
 * All TypeScript interfaces matching the backend Pydantic schemas.
 */
export const DEFAULT_CONFIG = {
    backendUrl: "http://localhost:8000/api/v1",
    maxRequests: 200,
    filterPatterns: [
        "google-analytics",
        "googletagmanager",
        "facebook.com/tr",
        "doubleclick.net",
        "hotjar.com",
        "sentry.io",
    ],
};
//# sourceMappingURL=types.js.map