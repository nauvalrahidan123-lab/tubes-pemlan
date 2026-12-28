const http = require("http");
const path = require("path");
const crypto = require("crypto");
const express = require("express");
const { Server } = require("socket.io");

const ALLOWED_EVENTS = new Set(["notification", "tournament_update", "chat_message", "chat_message_deleted"]);
const ROOM_PATTERN = /^(user|tournament|chat_tournament|match|team):\d+$/;
const MAX_PUBLIC_MESSAGE = 200;
const HISTORY_LIMIT = 50;
const RATE_LIMIT = 5;
const RATE_WINDOW_MS = 10000;

function safeEqual(a, b) {
  const x = Buffer.from(String(a || ""));
  const y = Buffer.from(String(b || ""));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

function createRealtimeServer(options = {}) {
  const {
    apiBaseUrl = "http://localhost:8000",
    internalKey = "",
    origins = ["http://localhost:3000"],
    pushIntervalMs = 5000,
    fetchImpl = fetch,
    sessionCookieName = "battlehub_session",
  } = options;

  const app = express();
  app.use(express.json({ limit: "10kb" }));
  app.use(express.static(path.join(__dirname, "..", "public")));

  const httpServer = http.createServer(app);
  const io = new Server(httpServer, { cors: { origin: origins, credentials: true } });

  const state = {
    guestSeq: 0,
    pushSeq: 0,
    history: [],
    timer: null,
    pushInFlight: false,
    startedAt: Date.now(),
  };
  const now = () => new Date().toISOString();
  const onlineCount = () => io.of("/").sockets.size;
  const uniqueUsersCount = () => {
    const ids = new Set();
    for (const socket of io.of("/").sockets.values()) {
      if (socket.data && socket.data.user && socket.data.user.id != null) {
        ids.add(socket.data.user.id);
      }
    }
    return ids.size;
  };
  const reply = (ack, body) => { if (typeof ack === "function") ack(body); };
  const validId = (value) => { const n = Number(value); return Number.isInteger(n) && n > 0 ? n : null; };
  const isPublishedByApi = (res) => res && res.headers && typeof res.headers.get === "function"
    && res.headers.get("x-realtime-published") === "1";

  // ---------- helper ke FastAPI ----------
  function callApi(pathname, authCtx, init = {}) {
    const token = typeof authCtx === "string" ? authCtx : authCtx && authCtx.token;
    const cookie = authCtx && typeof authCtx === "object" ? authCtx.cookie : null;
    const origin = authCtx && typeof authCtx === "object" ? authCtx.origin : null;
    const headers = {
      "Content-Type": "application/json",
      ...(init.headers || {}),
    };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (cookie) headers.Cookie = cookie;
    if (origin) headers.Origin = origin;
    if (internalKey) headers["X-Internal-Key"] = internalKey;
    return fetchImpl(`${apiBaseUrl}${pathname}`, {
      ...init,
      headers,
      signal: AbortSignal.timeout(5000),
    });
  }

  async function errorMessage(res) {
    try {
      const data = await res.json();
      return (data && data.error && data.error.message) || "Permintaan ditolak";
    } catch {
      return "Permintaan ditolak";
    }
  }

  function broadcastOnline() {
    io.emit("online_count", {
      count: onlineCount(),
      unique_users: uniqueUsersCount(),
      timestamp: now(),
    });
  }

  function targetRoomName(roomType, targetId) {
    if (roomType === "tournament") return `chat_tournament:${targetId}`;
    return `${roomType}:${targetId}`;
  }

  // ---------- HTTP ----------
  app.get("/health", (_req, res) =>
    res.json({ status: "ok", online: onlineCount(), unique_users: uniqueUsersCount() })
  );

  // Hanya FastAPI yang boleh memanggil ini (dijaga X-Internal-Key)
  app.post("/internal/events", (req, res) => {
    if (!internalKey) return res.status(503).json({ error: "internal endpoint disabled" });
    if (!safeEqual(req.get("X-Internal-Key"), internalKey)) {
      return res.status(401).json({ error: "unauthorized" });
    }
    const { event, payload, rooms = [] } = req.body || {};
    if (!ALLOWED_EVENTS.has(event)) return res.status(400).json({ error: "event not allowed" });
    if (!Array.isArray(rooms) || !rooms.every((r) => typeof r === "string" && ROOM_PATTERN.test(r))) {
      return res.status(400).json({ error: "invalid rooms" });
    }
    const target = rooms.reduce((op, room) => op.to(room), io);
    target.emit(event, payload ?? {});
    return res.json({ ok: true });
  });

  // ---------- autentikasi socket (opsional: tamu boleh) ----------
  io.use(async (socket, next) => {
    const token = socket.handshake.auth && socket.handshake.auth.token;
    const cookie = socket.handshake.headers && socket.handshake.headers.cookie;
    const origin = (socket.handshake.headers && socket.handshake.headers.origin) || null;
    const hasSessionCookie =
      typeof cookie === "string" && cookie.includes(`${sessionCookieName}=`);
    if (!token && !hasSessionCookie) {
      socket.data.user = null;
      return next();
    }
    try {
      const authCtx = {
        token: token || null,
        cookie: hasSessionCookie ? cookie : null,
        origin,
      };
      const res = await callApi("/api/auth/me", authCtx);
      if (!res.ok) {
        if (token) return next(new Error("unauthorized"));
        socket.data.user = null;
        return next();
      }
      socket.data.user = await res.json();
      socket.data.token = token || null;
      socket.data.auth = authCtx;
      return next();
    } catch {
      return next(new Error("auth_service_unavailable"));
    }
  });

  io.on("connection", (socket) => {
    const user = socket.data.user;
    socket.data.name = user ? user.username : `Pengguna-${++state.guestSeq}`;
    socket.data.recent = [];
    if (user) socket.join(`user:${user.id}`);

    socket.emit("init", {
      name: socket.data.name,
      authenticated: Boolean(user),
      online: onlineCount(),
      unique_users: uniqueUsersCount(),
      messages: state.history,
      timestamp: now(),
    });
    broadcastOnline();

    // pesan publik dengan timestamp
    socket.on("public_message", (content, ack) => {
      if (typeof content !== "string") return reply(ack, { ok: false, error: "Pesan tidak valid" });
      const text = content.trim();
      if (!text || text.length > MAX_PUBLIC_MESSAGE) {
        return reply(ack, { ok: false, error: `Pesan harus 1-${MAX_PUBLIC_MESSAGE} karakter` });
      }
      const t = Date.now();
      socket.data.recent = socket.data.recent.filter((x) => t - x < RATE_WINDOW_MS);
      if (socket.data.recent.length >= RATE_LIMIT) {
        return reply(ack, { ok: false, error: "Terlalu cepat, tunggu beberapa detik" });
      }
      socket.data.recent.push(t);

      const message = { timestamp: now(), user: socket.data.name, content: text };
      state.history.push(message);
      if (state.history.length > HISTORY_LIMIT) state.history.shift();
      io.emit("public_message", message);
      return reply(ack, { ok: true });
    });

    // pantau turnamen (publik)
    socket.on("join_tournament", (id, ack) => {
      const n = validId(id);
      if (!n) return reply(ack, { ok: false, error: "ID turnamen tidak valid" });
      socket.join(`tournament:${n}`);
      return reply(ack, { ok: true });
    });
    socket.on("leave_tournament", (id) => {
      const n = validId(id);
      if (n) socket.leave(`tournament:${n}`);
    });

    // helper join room multi-tipe terverifikasi FastAPI
    async function joinVerifiedRoom(roomType, targetId, ack, options = {}) {
      const n = validId(targetId);
      if (!socket.data.user || !n) {
        return reply(ack, { ok: false, error: "Login diperlukan dan ID room harus valid" });
      }
      try {
        const body = { room_type: roomType, [`${roomType}_id`]: n };
        const roomRes = await callApi("/api/chat/rooms", socket.data.auth || socket.data.token, {
          method: "POST",
          body: JSON.stringify(body),
        });
        if (!roomRes.ok) {
          return reply(ack, { ok: false, status: roomRes.status, error: await errorMessage(roomRes) });
        }
        const room = await roomRes.json();
        let history = [];
        if (!options.skipHistory) {
          const histRes = await callApi(
            `/api/chat/rooms/${room.id}/messages?limit=50`,
            socket.data.auth || socket.data.token
          );
          if (!histRes.ok) {
            return reply(ack, { ok: false, status: histRes.status, error: await errorMessage(histRes) });
          }
          history = await histRes.json();
        }
        const wsRoom = targetRoomName(roomType, n);
        socket.join(wsRoom);
        return reply(ack, { ok: true, room, wsRoom, history });
      } catch {
        return reply(ack, { ok: false, error: "Layanan API tidak tersedia" });
      }
    }

    // room tim (butuh login & keanggotaan diverifikasi FastAPI)
    socket.on("join_team", (id, ack) => joinVerifiedRoom("team", id, ack));
    socket.on("leave_team", (id) => {
      const n = validId(id);
      if (n) socket.leave(`team:${n}`);
    });

    // room chat multi-tipe: match, tournament, team
    socket.on("join_chat_room", (params, ack) => {
      const roomType = params && params.roomType;
      const targetId = params && params.targetId;
      const skipHistory = Boolean(params && params.skipHistory);
      if (!["match", "tournament", "team"].includes(roomType)) {
        return reply(ack, { ok: false, error: "Tipe room tidak valid" });
      }
      return joinVerifiedRoom(roomType, targetId, ack, { skipHistory });
    });
    socket.on("leave_chat_room", (wsRoom, ack) => {
      if (typeof wsRoom === "string" && ROOM_PATTERN.test(wsRoom)) {
        socket.leave(wsRoom);
        return reply(ack, { ok: true });
      }
      return reply(ack, { ok: false, error: "Room tidak valid" });
    });

    socket.on("chat_typing", (data) => {
      const wsRoom = data && data.wsRoom;
      const roomId = validId(data && data.roomId);
      if (!socket.data.user || !roomId || typeof wsRoom !== "string" || !ROOM_PATTERN.test(wsRoom)) {
        return;
      }
      if (!socket.rooms.has(wsRoom)) return;
      socket.to(wsRoom).emit("chat_typing", {
        room_id: roomId,
        user_id: socket.data.user.id,
        username: socket.data.user.username,
      });
    });

    socket.on("room_chat_send", async (data, ack) => {
      const roomId = validId(data && data.roomId);
      const wsRoom = data && data.wsRoom;
      if (!socket.data.user || !roomId || typeof wsRoom !== "string" || !ROOM_PATTERN.test(wsRoom)) {
        return reply(ack, { ok: false, error: "Masuk ke chat room terlebih dahulu" });
      }
      if (!socket.rooms.has(wsRoom)) {
        return reply(ack, { ok: false, error: "Kamu belum bergabung ke room ini" });
      }
      try {
        const res = await callApi(`/api/chat/rooms/${roomId}/messages`, socket.data.auth || socket.data.token, {
          method: "POST",
          body: JSON.stringify({ content: data.content }),
        });
        if (!res.ok) return reply(ack, { ok: false, status: res.status, error: await errorMessage(res) });
        const saved = await res.json();
        if (!isPublishedByApi(res)) {
          io.to(wsRoom).emit("chat_message", saved);
        }
        return reply(ack, { ok: true, message: saved });
      } catch {
        return reply(ack, { ok: false, error: "Layanan API tidak tersedia" });
      }
    });

    // chat match room: hak akses diputuskan FastAPI
    socket.on("join_match", async (id, ack) => {
      const n = validId(id);
      if (!socket.data.user || !n) {
        return reply(ack, { ok: false, error: "Login diperlukan dan ID match harus valid" });
      }
      try {
        const res = await callApi(`/api/matches/${n}/chat?limit=50`, socket.data.auth || socket.data.token);
        if (!res.ok) return reply(ack, { ok: false, status: res.status, error: await errorMessage(res) });
        socket.join(`match:${n}`);
        return reply(ack, { ok: true, history: await res.json() });
      } catch {
        return reply(ack, { ok: false, error: "Layanan API tidak tersedia" });
      }
    });
    socket.on("leave_match", (id) => {
      const n = validId(id);
      if (n) socket.leave(`match:${n}`);
    });

    socket.on("chat_send", async (data, ack) => {
      const n = validId(data && data.matchId);
      if (!socket.data.user || !n || !socket.rooms.has(`match:${n}`)) {
        return reply(ack, { ok: false, error: "Masuk ke match room terlebih dahulu" });
      }
      try {
        const res = await callApi(`/api/matches/${n}/chat`, socket.data.auth || socket.data.token, {
          method: "POST",
          body: JSON.stringify({ content: data.content }),
        });
        if (!res.ok) return reply(ack, { ok: false, status: res.status, error: await errorMessage(res) });
        const saved = await res.json();
        if (!isPublishedByApi(res)) {
          io.to(`match:${n}`).emit("chat_message", saved);
        }
        return reply(ack, { ok: true });
      } catch {
        return reply(ack, { ok: false, error: "Layanan API tidak tersedia" });
      }
    });

    socket.on("disconnect", () => {
      socket.data.recent = [];
      broadcastOnline();
    });
  });

  // ---------- server push berkala (setInterval) ----------
  const rand = (min, max) => Math.floor(Math.random() * (max - min + 1)) + min;

  async function pushTick() {
    if (state.pushInFlight) return null;
    state.pushInFlight = true;
    try {
      state.pushSeq += 1;
      const uptime_seconds = Math.round((Date.now() - state.startedAt) / 1000);
      const online = onlineCount();
      const unique_users = uniqueUsersCount();

      let payload = null;
      if (internalKey) {
        try {
          const res = await fetchImpl(`${apiBaseUrl}/internal/live-stats`, {
            headers: { "X-Internal-Key": internalKey },
            signal: AbortSignal.timeout(3000),
          });
          if (res.ok) {
            const stats = await res.json();
            payload = {
              timestamp: stats.timestamp || now(),
              sequence: state.pushSeq,
              simulated: false,
              data: {
                online,
                unique_users,
                users: stats.users ?? 0,
                tournaments: stats.tournaments ?? 0,
                active_tournaments: stats.active_tournaments ?? 0,
                live_matches: stats.live_matches ?? 0,
                registrations: stats.registrations ?? 0,
                uptime_seconds,
              },
            };
          }
        } catch {
          // Fallback ke data simulasi bila API internal tidak tersedia
        }
      }

      if (!payload) {
        payload = {
          timestamp: now(),
          sequence: state.pushSeq,
          simulated: true,
          data: {
            online,
            unique_users,
            live_matches: rand(2, 9),
            registrations_today: rand(10, 60),
            uptime_seconds,
          },
        };
      }

      io.emit("server_push", payload);
      return payload;
    } finally {
      state.pushInFlight = false;
    }
  }

  function start(port = 4000) {
    return new Promise((resolve) => {
      state.timer = setInterval(pushTick, pushIntervalMs);
      httpServer.listen(port, () => resolve(httpServer.address().port));
    });
  }

  function stop() {
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
    return new Promise((resolve) => io.close(() => resolve()));
  }

  return { app, io, httpServer, start, stop, pushTick };
}

module.exports = { createRealtimeServer, ALLOWED_EVENTS, ROOM_PATTERN, safeEqual };
