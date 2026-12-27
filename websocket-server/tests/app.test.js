import { afterEach, describe, expect, it, vi } from "vitest";
import { io as createClient } from "socket.io-client";
import {
  ALLOWED_EVENTS,
  ROOM_PATTERN,
  createRealtimeServer,
  safeEqual,
} from "../src/app.js";

function onceEvent(socket, eventName) {
  return new Promise((resolve) => socket.once(eventName, resolve));
}

function connectClient(url, auth = {}, extraHeaders = undefined) {
  return new Promise((resolve, reject) => {
    const client = createClient(url, {
      auth,
      ...(extraHeaders ? { extraHeaders } : {}),
      transports: ["websocket"],
      reconnection: false,
    });
    client.once("connect", () => resolve(client));
    client.once("connect_error", reject);
  });
}

function emitAck(socket, event, payload) {
  return new Promise((resolve) => socket.emit(event, payload, resolve));
}

describe("websocket-server realtime app", () => {
  const servers = [];
  const clients = [];

  afterEach(async () => {
    for (const c of clients.splice(0)) {
      if (c.connected) c.disconnect();
      c.close();
    }
    for (const s of servers.splice(0)) {
      await s.stop();
    }
  });

  async function setup(options = {}) {
    const srv = createRealtimeServer({ pushIntervalMs: 60000, ...options });
    servers.push(srv);
    const port = await srv.start(0);
    return { srv, url: `http://127.0.0.1:${port}` };
  }

  it("validates ROOM_PATTERN, ALLOWED_EVENTS, and safeEqual", () => {
    expect(ALLOWED_EVENTS.has("chat_message")).toBe(true);
    expect(ALLOWED_EVENTS.has("notification")).toBe(true);
    expect(ALLOWED_EVENTS.has("tournament_update")).toBe(true);

    expect(ROOM_PATTERN.test("team:5")).toBe(true);
    expect(ROOM_PATTERN.test("tournament:2")).toBe(true);
    expect(ROOM_PATTERN.test("chat_tournament:2")).toBe(true);
    expect(ROOM_PATTERN.test("match:10")).toBe(true);
    expect(ROOM_PATTERN.test("user:1")).toBe(true);
    expect(ROOM_PATTERN.test("team:abc")).toBe(false);
    expect(ROOM_PATTERN.test("global:1")).toBe(false);

    expect(safeEqual("abc123", "abc123")).toBe(true);
    expect(safeEqual("abc123", "abc124")).toBe(false);
    expect(safeEqual("abc", "abcd")).toBe(false);
  });

  it("guards POST /internal/events and relays chat_message to team rooms", async () => {
    const disabled = await setup({ internalKey: "" });
    const r503 = await fetch(`${disabled.url}/internal/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event: "notification", rooms: ["user:1"], payload: {} }),
    });
    expect(r503.status).toBe(503);

    const mockFetch = vi.fn(async (url) => {
      if (url.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ id: 7, username: "alice" }), { status: 200 });
      }
      if (url.endsWith("/api/chat/rooms")) {
        return new Response(JSON.stringify({ id: 99, room_type: "team", team_id: 5 }), { status: 200 });
      }
      if (url.includes("/api/chat/rooms/99/messages")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response("not found", { status: 404 });
    });

    const { url } = await setup({ internalKey: "secret-ws", fetchImpl: mockFetch });

    expect(
      (await fetch(`${url}/internal/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Internal-Key": "wrong" },
        body: JSON.stringify({ event: "notification", rooms: ["user:1"], payload: {} }),
      })).status
    ).toBe(401);

    expect(
      (await fetch(`${url}/internal/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Internal-Key": "secret-ws" },
        body: JSON.stringify({ event: "bad_event", rooms: ["team:5"], payload: {} }),
      })).status
    ).toBe(400);

    expect(
      (await fetch(`${url}/internal/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Internal-Key": "secret-ws" },
        body: JSON.stringify({ event: "chat_message", rooms: ["bad:5"], payload: {} }),
      })).status
    ).toBe(400);

    const c = await connectClient(url, { token: "tok-alice" });
    clients.push(c);
    const joinRes = await emitAck(c, "join_team", 5);
    expect(joinRes.ok).toBe(true);

    const msgPromise = onceEvent(c, "chat_message");
    const r200 = await fetch(`${url}/internal/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Internal-Key": "secret-ws" },
      body: JSON.stringify({
        event: "chat_message",
        rooms: ["team:5"],
        payload: { content: "Ayo push mid!", sender_username: "alice" },
      }),
    });
    expect(r200.status).toBe(200);
    const received = await msgPromise;
    expect(received.content).toBe("Ayo push mid!");
  });

  it("tracks online_count and unique_users accurately across multiple clients", async () => {
    const mockFetch = vi.fn(async () =>
      new Response(JSON.stringify({ id: 1, username: "bob" }), { status: 200 })
    );
    const { url } = await setup({ fetchImpl: mockFetch });

    const c1 = await connectClient(url, { token: "t1" });
    clients.push(c1);
    const c2 = await connectClient(url, { token: "t1" });
    clients.push(c2);
    const c3 = await connectClient(url); // guest
    clients.push(c3);

    const health = await (await fetch(`${url}/health`)).json();
    expect(health.online).toBe(3);
    expect(health.unique_users).toBe(1);

    const dropPromise = onceEvent(c3, "online_count");
    c1.disconnect();
    const afterDrop = await dropPromise;
    expect(afterDrop.count).toBe(2);
    expect(afterDrop.unique_users).toBe(1);
    expect(afterDrop.timestamp).toBeTruthy();
  });

  it("emits real live-stats on server_push and falls back to simulation on error", async () => {
    const okFetch = vi.fn(async (reqUrl, init) => {
      if (reqUrl.endsWith("/internal/live-stats")) {
        expect(init.headers["X-Internal-Key"]).toBe("live-key");
        return new Response(
          JSON.stringify({
            timestamp: "2026-12-21T00:00:00+00:00",
            users: 12,
            tournaments: 4,
            active_tournaments: 2,
            live_matches: 5,
            registrations: 22,
          }),
          { status: 200 }
        );
      }
      return new Response("not found", { status: 404 });
    });

    const live = await setup({ internalKey: "live-key", fetchImpl: okFetch });
    const c = await connectClient(live.url);
    clients.push(c);

    const pushPromise = onceEvent(c, "server_push");
    await live.srv.pushTick();
    const livePayload = await pushPromise;
    expect(livePayload.simulated).toBe(false);
    expect(livePayload.data.live_matches).toBe(5);
    expect(livePayload.data.registrations).toBe(22);

    const failFetch = vi.fn(async () => {
      throw new Error("ECONNREFUSED");
    });
    const down = await setup({ internalKey: "live-key", fetchImpl: failFetch });
    const fallbackPayload = await down.srv.pushTick();
    expect(fallbackPayload.simulated).toBe(true);
    expect(typeof fallbackPayload.data.registrations_today).toBe("number");
  });

  it("validates and rate-limits public_message", async () => {
    const { url } = await setup();
    const c = await connectClient(url);
    clients.push(c);

    expect((await emitAck(c, "public_message", "")).ok).toBe(false);
    expect((await emitAck(c, "public_message", "a".repeat(201))).ok).toBe(false);

    for (let i = 0; i < 5; i++) {
      expect((await emitAck(c, "public_message", `msg ${i}`)).ok).toBe(true);
    }
    expect((await emitAck(c, "public_message", "msg 6")).ok).toBe(false);
  });

  it("handles join_chat_room and room_chat_send with API auth check", async () => {
    const mockFetch = vi.fn(async (reqUrl, init) => {
      if (reqUrl.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ id: 2, username: "citra" }), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms") && init.method === "POST") {
        const body = JSON.parse(init.body);
        if (body.team_id === 99) {
          return new Response(JSON.stringify({ error: { message: "Forbidden" } }), { status: 403 });
        }
        return new Response(JSON.stringify({ id: 50, room_type: "team", team_id: body.team_id }), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms/50/messages?limit=50")) {
        return new Response(JSON.stringify([{ id: 1, content: "Halo tim" }]), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms/50/messages") && init.method === "POST") {
        return new Response(
          JSON.stringify({ id: 2, content: "Siap gas!", sender_username: "citra" }),
          { status: 201 }
        );
      }
      return new Response("not found", { status: 404 });
    });

    const { url } = await setup({ fetchImpl: mockFetch });
    const guest = await connectClient(url);
    clients.push(guest);
    expect((await emitAck(guest, "join_team", 1)).ok).toBe(false);

    const c = await connectClient(url, { token: "tok-citra" });
    clients.push(c);
    expect((await emitAck(c, "join_team", 99)).status).toBe(403);

    const joined = await emitAck(c, "join_chat_room", { roomType: "team", targetId: 1 });
    expect(joined.ok).toBe(true);
    expect(joined.history).toHaveLength(1);

    const msgPromise = onceEvent(c, "chat_message");
    const sent = await emitAck(c, "room_chat_send", {
      roomId: 50,
      wsRoom: "team:1",
      content: "Siap gas!",
    });
    expect(sent.ok).toBe(true);
    expect((await msgPromise).content).toBe("Siap gas!");
  });

  it("isolates public tournament_update (tournament:{id}) from private chat_message (chat_tournament:{id})", async () => {
    const mockFetch = vi.fn(async (reqUrl, init) => {
      if (reqUrl.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ id: 10, username: "peserta" }), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms") && init.method === "POST") {
        return new Response(
          JSON.stringify({ id: 77, room_type: "tournament", tournament_id: 1 }),
          { status: 200 }
        );
      }
      if (reqUrl.endsWith("/api/chat/rooms/77/messages?limit=50")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response("not found", { status: 404 });
    });

    const { url } = await setup({ internalKey: "iso-key", fetchImpl: mockFetch });

    const guest = await connectClient(url);
    clients.push(guest);
    const guestJoin = await emitAck(guest, "join_tournament", 1);
    expect(guestJoin.ok).toBe(true);

    const participant = await connectClient(url, { token: "tok-peserta" });
    clients.push(participant);
    const partJoin = await emitAck(participant, "join_chat_room", {
      roomType: "tournament",
      targetId: 1,
    });
    expect(partJoin.ok).toBe(true);
    expect(partJoin.wsRoom).toBe("chat_tournament:1");

    const guestChatSpy = vi.fn();
    guest.on("chat_message", guestChatSpy);

    const guestUpdatePromise = onceEvent(guest, "tournament_update");
    const rUpdate = await fetch(`${url}/internal/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Internal-Key": "iso-key" },
      body: JSON.stringify({
        event: "tournament_update",
        rooms: ["tournament:1"],
        payload: { tournament_id: 1, reason: "started" },
      }),
    });
    expect(rUpdate.status).toBe(200);
    const receivedUpdate = await guestUpdatePromise;
    expect(receivedUpdate.tournament_id).toBe(1);
    expect(receivedUpdate.reason).toBe("started");

    const participantChatPromise = onceEvent(participant, "chat_message");
    const rChat = await fetch(`${url}/internal/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Internal-Key": "iso-key" },
      body: JSON.stringify({
        event: "chat_message",
        rooms: ["chat_tournament:1"],
        payload: { id: 1, content: "Rahasia lobby", room_type: "tournament" },
      }),
    });
    expect(rChat.status).toBe(200);
    const receivedChat = await participantChatPromise;
    expect(receivedChat.content).toBe("Rahasia lobby");

    await new Promise((resolve) => setTimeout(resolve, 60));
    expect(guestChatSpy).not.toHaveBeenCalled();
  });

  it("forwards Cookie, Origin, and X-Internal-Key for cookie-authenticated sockets", async () => {
    const capturedHeaders = [];
    const mockFetch = vi.fn(async (reqUrl, init) => {
      capturedHeaders.push({ reqUrl, headers: init && init.headers ? { ...init.headers } : {} });
      if (reqUrl.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ id: 21, username: "cookie_player" }), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms") && init.method === "POST") {
        return new Response(JSON.stringify({ id: 55, room_type: "team", team_id: 9 }), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms/55/messages?limit=50")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (reqUrl.endsWith("/api/chat/rooms/55/messages") && init.method === "POST") {
        return new Response(
          JSON.stringify({ id: 101, room_id: 55, sender_id: 21, content: "Halo tim" }),
          { status: 201 }
        );
      }
      return new Response("not found", { status: 404 });
    });

    const { url } = await setup({ internalKey: "ws-internal-key", fetchImpl: mockFetch });
    const c = await connectClient(url, {}, {
      Cookie: "battlehub_session=raw-session-token",
      Origin: "http://localhost:3000",
    });
    clients.push(c);

    const joinAck = await emitAck(c, "join_team", 9);
    expect(joinAck.ok).toBe(true);

    const sendAck = await emitAck(c, "room_chat_send", {
      roomId: 55,
      wsRoom: "team:9",
      content: "Halo tim",
    });
    expect(sendAck.ok).toBe(true);

    const roomCall = capturedHeaders.find((x) => x.reqUrl.endsWith("/api/chat/rooms"));
    expect(roomCall).toBeTruthy();
    expect(roomCall.headers.Cookie).toContain("battlehub_session=raw-session-token");
    expect(roomCall.headers.Origin).toBe("http://localhost:3000");
    expect(roomCall.headers["X-Internal-Key"]).toBe("ws-internal-key");

    const sendCall = capturedHeaders.find((x) => x.reqUrl.endsWith("/api/chat/rooms/55/messages"));
    expect(sendCall).toBeTruthy();
    expect(sendCall.headers.Cookie).toContain("battlehub_session=raw-session-token");
    expect(sendCall.headers.Origin).toBe("http://localhost:3000");
    expect(sendCall.headers["X-Internal-Key"]).toBe("ws-internal-key");
  });
});
