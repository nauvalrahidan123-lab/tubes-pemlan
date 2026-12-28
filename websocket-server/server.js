const path = require("path");
require("dotenv").config({ path: path.join(__dirname, "..", ".env") });
const { createRealtimeServer } = require("./src/app");

const rawApiBaseUrl = (process.env.API_BASE_URL || "http://localhost:8000").trim();
const apiBaseUrl = rawApiBaseUrl.includes("://") ? rawApiBaseUrl : `https://${rawApiBaseUrl}`;

const server = createRealtimeServer({
  apiBaseUrl,
  internalKey: process.env.INTERNAL_API_KEY || "",
  origins: (process.env.CORS_ORIGINS || "http://localhost:3000").split(",").map((s) => s.trim()),
  sessionCookieName: process.env.SESSION_COOKIE_NAME || "battlehub_session",
});

if (!process.env.INTERNAL_API_KEY) {
  console.warn("INTERNAL_API_KEY belum diset: endpoint /internal/events dinonaktifkan");
}

server.start(Number(process.env.PORT || process.env.WS_PORT || 4000)).then((port) => {
  console.log(`WebSocket server berjalan di http://localhost:${port}`);
});