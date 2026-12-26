import { io, type Socket } from "socket.io-client";
import { getStoredToken } from "./api";

export function getWsUrl(): string {
  return process.env.NEXT_PUBLIC_WS_URL || "http://localhost:4000";
}

export function createBattleHubSocket(tokenOverride?: string | null): Socket {
  const token = tokenOverride !== undefined ? tokenOverride : getStoredToken();
  return io(getWsUrl(), {
    withCredentials: true,
    transports: ["websocket", "polling"],
    auth: token ? { token } : undefined,
    autoConnect: true,
    reconnection: true,
  });
}
