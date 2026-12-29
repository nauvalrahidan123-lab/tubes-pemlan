"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { Archive, ArrowLeft, ImagePlus, Lock, Search, Send, Trash2, Trophy, VolumeX, X } from "lucide-react";
import type { Socket } from "socket.io-client";
import { apiFetch, apiFetchCached, ApiError, getPublicApiUrl, peekApiCache } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { createBattleHubSocket } from "@/lib/ws";
import { ModalPortal } from "@/components/ModalPortal";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";
import type { ChatMessageOut, ChatRoomMuteOut, ChatRoomOut } from "@/lib/types";

const MAX_LENGTH = 500;
const PAGE_SIZE = 50;
const IMG_TOKEN_RE = /^\[\[img:(\/uploads\/chat\/[A-Za-z0-9_.-]+)\]\]\n?/;

type RoomFilter = "all" | "team" | "tournament";

interface ChatSearchHit {
  id: number;
  room_id: number;
  room_label: string;
  room_type: string;
  sender_id: number;
  sender_username: string;
  content: string;
  created_at?: string | null;
}

function roomTargetId(room: ChatRoomOut): number | null {
  if (room.room_type === "tournament") return room.tournament_id ?? null;
  if (room.room_type === "team") return room.team_id ?? null;
  return null;
}

function cleanRoomLabel(label: string): string {
  return label.replace(/^(Tim|Lobby|Turnamen):\s*/i, "").trim();
}

function parseChatMessage(raw: string): { imageUrl: string | null; text: string } {
  const m = raw.match(IMG_TOKEN_RE);
  if (!m) return { imageUrl: null, text: raw };
  return {
    imageUrl: `${getPublicApiUrl()}${m[1]}`,
    text: raw.slice(m[0].length).trim(),
  };
}

export default function ChatPage() {
  const { user, token } = useAuth();
  const socketRef = useRef<Socket | null>(null);
  const joinedWsRoomRef = useRef<string | null>(null);
  const activeRoomIdRef = useRef<number | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const contentInputRef = useRef<HTMLInputElement | null>(null);
  const typingTimerRef = useRef<Record<number, number>>({});
  const lastTypingEmitRef = useRef<number>(0);

  const [rooms, setRooms] = useState<ChatRoomOut[]>([]);
  const [activeRoom, setActiveRoom] = useState<ChatRoomOut | null>(null);
  const [messages, setMessages] = useState<ChatMessageOut[]>([]);
  const [hasMoreMessages, setHasMoreMessages] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [unreadMap, setUnreadMap] = useState<Record<number, number>>({});
  const [onlineUsers, setOnlineUsers] = useState<number>(0);
  const [typingUsers, setTypingUsers] = useState<Record<number, string>>({});

  const [roomFilter, setRoomFilter] = useState<RoomFilter>("all");
  const [roomSearch, setRoomSearch] = useState("");
  const [messageHits, setMessageHits] = useState<ChatSearchHit[]>([]);
  const [searchingMessages, setSearchingMessages] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [highlightedMsgId, setHighlightedMsgId] = useState<number | null>(null);

  const [content, setContent] = useState("");
  const [roomMembers, setRoomMembers] = useState<Array<{ user_id: number; username: string; avatar_url?: string | null }>>([]);
  const [mentionQuery, setMentionQuery] = useState("");
  const [mentionRange, setMentionRange] = useState<{ start: number; end: number } | null>(null);
  const [selectedImage, setSelectedImage] = useState<{
    content_type: string;
    data_base64: string;
  } | null>(null);
  const [sending, setSending] = useState(false);
  const [lightboxImage, setLightboxImage] = useState<string | null>(null);
  const [mobileShowChat, setMobileShowChat] = useState(false);
  const [roomMutes, setRoomMutes] = useState<ChatRoomMuteOut[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadRoomMutes = useCallback(async (roomId: number, canModerate?: boolean) => {
    if (!canModerate) {
      setRoomMutes([]);
      return;
    }
    try {
      const list = await apiFetch<ChatRoomMuteOut[]>(`/api/chat/rooms/${roomId}/mutes`);
      setRoomMutes(list);
    } catch {
      setRoomMutes([]);
    }
  }, []);

  useEffect(() => {
    if (!activeRoom?.id || !user) {
      setRoomMutes([]);
      return;
    }
    void loadRoomMutes(activeRoom.id, activeRoom.can_moderate);
  }, [activeRoom?.id, activeRoom?.can_moderate, user, loadRoomMutes]);

  async function handleDeleteChatMessage(messageId: number) {
    if (!activeRoom) return;
    setError(null);
    try {
      await apiFetch(`/api/chat/rooms/${activeRoom.id}/messages/${messageId}`, { method: "DELETE" });
      setMessages((prev) => prev.filter((m) => m.id !== messageId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus pesan.");
    }
  }

  async function handleMuteUser(targetUserId: number, durationMinutes = 10) {
    if (!activeRoom) return;
    setError(null);
    try {
      await apiFetch(`/api/chat/rooms/${activeRoom.id}/mutes`, {
        method: "POST",
        body: JSON.stringify({
          user_id: targetUserId,
          duration_minutes: durationMinutes,
          reason: "Moderasi moderator room",
        }),
      });
      await loadRoomMutes(activeRoom.id, activeRoom.can_moderate);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memute pengguna.");
    }
  }

  async function handleUnmuteUser(targetUserId: number) {
    if (!activeRoom) return;
    setError(null);
    try {
      await apiFetch(`/api/chat/rooms/${activeRoom.id}/mutes/${targetUserId}`, { method: "DELETE" });
      await loadRoomMutes(activeRoom.id, activeRoom.can_moderate);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal melepas mute pengguna.");
    }
  }

  useEffect(() => {
    if (!highlightedMsgId) return;
    const el = document.getElementById(`chat-msg-${highlightedMsgId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [highlightedMsgId, messages]);

  useEffect(() => {
    activeRoomIdRef.current = activeRoom?.id ?? null;
    setMentionRange(null);
    setMentionQuery("");
    if (!activeRoom?.id || !user) {
      setRoomMembers([]);
      return;
    }
    let cancelled = false;
    apiFetch<Array<{ user_id: number; username: string; avatar_url?: string | null }>>(
      `/api/chat/rooms/${activeRoom.id}/members`
    )
      .then((list) => {
        if (!cancelled) setRoomMembers(list);
      })
      .catch(() => {
        if (!cancelled) setRoomMembers([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeRoom?.id, user]);

  function handleContentChange(value: string, cursor: number) {
    setContent(value);
    emitTyping();
    const before = value.slice(0, cursor);
    const match = before.match(/(?:^|\s)@([A-Za-z0-9_.-]*)$/);
    if (match) {
      const q = match[1];
      setMentionQuery(q);
      setMentionRange({ start: cursor - q.length - 1, end: cursor });
    } else {
      setMentionRange(null);
      setMentionQuery("");
    }
  }

  function insertMention(username: string) {
    if (!mentionRange) return;
    const before = content.slice(0, mentionRange.start);
    const after = content.slice(mentionRange.end);
    const next = `${before}@${username} ${after}`.slice(0, MAX_LENGTH);
    setContent(next);
    setMentionRange(null);
    setMentionQuery("");
    requestAnimationFrame(() => {
      const el = contentInputRef.current;
      if (el) {
        const pos = Math.min(mentionRange.start + username.length + 2, next.length);
        el.focus();
        el.setSelectionRange(pos, pos);
      }
    });
  }

  const mentionCandidates = useMemo(() => {
    if (!mentionRange) return [];
    const q = mentionQuery.trim().toLowerCase();
    return roomMembers
      .filter((m) => m.user_id !== user?.id)
      .filter((m) => !q || m.username.toLowerCase().includes(q))
      .slice(0, 6);
  }, [mentionRange, mentionQuery, roomMembers, user?.id]);

  function renderMessageText(text: string) {
    const memberMap = new Map(
      roomMembers.map((m) => [m.username.toLowerCase(), m])
    );
    const parts = text.split(/(@[A-Za-z0-9_.-]+)/g);
    return parts.map((part, idx) => {
      if (part.startsWith("@")) {
        const found = memberMap.get(part.slice(1).toLowerCase());
        if (found) {
          return (
            <Link
              key={idx}
              href={`/profile/${found.user_id}`}
              className="rounded bg-[#60A5FA]/15 px-1 font-medium text-[#93C5FD] hover:underline"
            >
              {part}
            </Link>
          );
        }
      }
      return <span key={idx}>{part}</span>;
    });
  }

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    window.requestAnimationFrame(() => {
      messagesEndRef.current?.scrollIntoView({ behavior, block: "end" });
    });
  }, []);

  const bumpRoomToTop = useCallback((roomId: number) => {
    setRooms((prev) => {
      const idx = prev.findIndex((r) => r.id === roomId);
      if (idx <= 0) return prev;
      const next = [...prev];
      const [item] = next.splice(idx, 1);
      next.unshift(item);
      return next;
    });
  }, []);

  const loadRooms = useCallback(async () => {
    if (!user) return;
    const applyRooms = (list: ChatRoomOut[]) => {
      const filtered = list.filter((r) => r.room_type !== "match");
      setRooms(filtered);
      setActiveRoom((prev) => {
        if (prev && filtered.some((r) => r.id === prev.id)) return prev;
        return filtered.find((r) => !r.is_read_only) ?? filtered[0] ?? null;
      });
    };
    const cached = peekApiCache<ChatRoomOut[]>("/api/chat/rooms");
    if (cached) applyRooms(cached);
    try {
      const list = await apiFetchCached<ChatRoomOut[]>("/api/chat/rooms", {}, 15_000);
      applyRooms(list);
    } catch (err) {
      if (!cached) {
        setError(err instanceof ApiError ? err.message : "Gagal memuat daftar chat room.");
      }
    }
  }, [user]);

  useEffect(() => {
    void loadRooms();
  }, [loadRooms]);

  useEffect(() => {
    const q = roomSearch.trim();
    if (!q || !user) {
      setMessageHits([]);
      setSearchingMessages(false);
      return;
    }
    let stale = false;
    setSearchingMessages(true);
    const timer = window.setTimeout(async () => {
      try {
        const res = await apiFetch<ChatSearchHit[]>(
          `/api/chat/search?q=${encodeURIComponent(q)}&limit=20`
        );
        if (!stale) setMessageHits(res);
      } catch {
        if (!stale) setMessageHits([]);
      } finally {
        if (!stale) setSearchingMessages(false);
      }
    }, 250);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [roomSearch, user]);

  // Satu koneksi Socket.IO persisten untuk seluruh sesi halaman Chat.
  useEffect(() => {
    if (!user) return;
    const socket = createBattleHubSocket(token);
    socketRef.current = socket;

    const handleInit = (data?: { unique_users?: number; online?: number }) => {
      setOnlineUsers(data?.unique_users ?? data?.online ?? 0);
    };
    const handleOnline = (data?: { unique_users?: number; count?: number }) => {
      setOnlineUsers(data?.unique_users ?? data?.count ?? 0);
    };
    const handleChatMessage = (msg: ChatMessageOut) => {
      bumpRoomToTop(msg.room_id);
      if (msg.room_id === activeRoomIdRef.current) {
        setMessages((prev) => {
          if (prev.some((m) => m.id === msg.id)) return prev;
          return [...prev, msg];
        });
        scrollToBottom("smooth");
      } else {
        setUnreadMap((prev) => ({
          ...prev,
          [msg.room_id]: (prev[msg.room_id] ?? 0) + 1,
        }));
      }
    };
    const handleTyping = (data?: { room_id?: number; user_id?: number; username?: string }) => {
      if (!data?.room_id || !data.user_id || !data.username) return;
      if (data.user_id === user.id || data.room_id !== activeRoomIdRef.current) return;
      const uid = data.user_id;
      setTypingUsers((prev) => ({ ...prev, [uid]: data.username! }));
      if (typingTimerRef.current[uid]) {
        window.clearTimeout(typingTimerRef.current[uid]);
      }
      typingTimerRef.current[uid] = window.setTimeout(() => {
        setTypingUsers((prev) => {
          const next = { ...prev };
          delete next[uid];
          return next;
        });
      }, 2500);
    };

    const handleChatMessageDeleted = (data?: { room_id?: number; message_id?: number }) => {
      if (!data?.room_id || !data?.message_id) return;
      if (data.room_id === activeRoomIdRef.current) {
        setMessages((prev) => prev.filter((m) => m.id !== data.message_id));
      }
    };

    socket.on("init", handleInit);
    socket.on("online_count", handleOnline);
    socket.on("chat_message", handleChatMessage);
    socket.on("chat_message_deleted", handleChatMessageDeleted);
    socket.on("chat_typing", handleTyping);

    const timers = typingTimerRef.current;
    return () => {
      Object.values(timers).forEach((t) => window.clearTimeout(t));
      socket.off("init", handleInit);
      socket.off("online_count", handleOnline);
      socket.off("chat_message", handleChatMessage);
      socket.off("chat_message_deleted", handleChatMessageDeleted);
      socket.off("chat_typing", handleTyping);
      socket.disconnect();
      socketRef.current = null;
      joinedWsRoomRef.current = null;
    };
  }, [user, token, bumpRoomToTop, scrollToBottom]);

  // Muat riwayat pesan hanya saat channel atau user berubah (tidak refetch saat ws-token terisi).
  useEffect(() => {
    if (!activeRoom || !user) return;
    let mounted = true;
    setTypingUsers({});
    setUnreadMap((prev) => {
      if (!prev[activeRoom.id]) return prev;
      const next = { ...prev };
      delete next[activeRoom.id];
      return next;
    });

    const msgsPath = `/api/chat/rooms/${activeRoom.id}/messages?limit=${PAGE_SIZE}&offset=0`;
    const cachedMsgs = peekApiCache<ChatMessageOut[]>(msgsPath);
    if (cachedMsgs) {
      setMessages(cachedMsgs);
      setHasMoreMessages(cachedMsgs.length === PAGE_SIZE);
      scrollToBottom("auto");
    }

    apiFetchCached<ChatMessageOut[]>(msgsPath, {}, 0)
      .then((msgs) => {
        if (!mounted) return;
        setMessages(msgs);
        setHasMoreMessages(msgs.length === PAGE_SIZE);
        if (!cachedMsgs) scrollToBottom("auto");
      })
      .catch((err) => {
        if (mounted && !cachedMsgs) {
          setError(err instanceof ApiError ? err.message : "Gagal memuat pesan.");
        }
      });

    return () => {
      mounted = false;
    };
  }, [activeRoom?.id, user?.id, scrollToBottom]);

  // Ganti channel cukup leave/join room pada socket yang sama (tanpa refetch history ganda).
  useEffect(() => {
    if (!activeRoom || !user) return;
    let mounted = true;
    const socket = socketRef.current;
    const targetId = roomTargetId(activeRoom);

    const joinActive = () => {
      if (!socket || !targetId) return;
      if (joinedWsRoomRef.current) {
        socket.emit("leave_chat_room", joinedWsRoomRef.current);
        joinedWsRoomRef.current = null;
      }
      socket.emit(
        "join_chat_room",
        { roomType: activeRoom.room_type, targetId, skipHistory: true },
        (ack?: { ok?: boolean; wsRoom?: string; error?: string }) => {
          if (!mounted) return;
          if (!ack?.ok) {
            setError(ack?.error || "Gagal bergabung ke chat room.");
            return;
          }
          joinedWsRoomRef.current = ack.wsRoom ?? null;
        }
      );
    };

    if (socket && targetId) {
      socket.on("connect", joinActive);
      if (socket.connected) joinActive();
    }

    return () => {
      mounted = false;
      if (socket && targetId) {
        socket.off("connect", joinActive);
      }
      if (socket && joinedWsRoomRef.current) {
        socket.emit("leave_chat_room", joinedWsRoomRef.current);
        joinedWsRoomRef.current = null;
      }
    };
  }, [activeRoom?.id, activeRoom?.room_type, user?.id, token]);

  async function handleLoadOlder() {
    if (!activeRoom || loadingOlder || !hasMoreMessages) return;
    setLoadingOlder(true);
    try {
      const older = await apiFetch<ChatMessageOut[]>(
        `/api/chat/rooms/${activeRoom.id}/messages?limit=${PAGE_SIZE}&offset=${messages.length}`
      );
      setMessages((prev) => {
        const seen = new Set(prev.map((m) => m.id));
        return [...older.filter((m) => !seen.has(m.id)), ...prev];
      });
      setHasMoreMessages(older.length === PAGE_SIZE);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat pesan lama.");
    } finally {
      setLoadingOlder(false);
    }
  }

  function handleSelectImage(file: File | null) {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setError("File harus berupa gambar (PNG, JPG, WEBP, atau GIF).");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("Ukuran gambar maksimal 5 MB.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setSelectedImage({
          content_type: file.type,
          data_base64: reader.result,
        });
      }
    };
    reader.onerror = () => setError("Gagal membaca file gambar.");
    reader.readAsDataURL(file);
  }

  function emitTyping() {
    const socket = socketRef.current;
    const wsRoom = joinedWsRoomRef.current;
    if (!socket || !wsRoom || !activeRoom) return;
    const now = Date.now();
    if (now - lastTypingEmitRef.current < 1200) return;
    lastTypingEmitRef.current = now;
    socket.emit("chat_typing", { wsRoom, roomId: activeRoom.id });
  }

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    if (!activeRoom || sending || activeRoom.is_read_only) return;
    if (!content.trim() && !selectedImage) return;
    setError(null);
    setSending(true);
    try {
      let payload = content.trim();
      if (selectedImage) {
        const up = await apiFetch<{ image_url: string }>("/api/chat/image", {
          method: "POST",
          body: JSON.stringify(selectedImage),
        });
        const prefix = `[[img:${up.image_url}]]`;
        payload = payload ? `${prefix}\n${payload}` : prefix;
      }
      const sent = await apiFetch<ChatMessageOut>(
        `/api/chat/rooms/${activeRoom.id}/messages`,
        {
          method: "POST",
          body: JSON.stringify({ content: payload.slice(0, MAX_LENGTH) }),
        }
      );
      setContent("");
      setSelectedImage(null);
      bumpRoomToTop(activeRoom.id);
      setMessages((prev) => (prev.some((m) => m.id === sent.id) ? prev : [...prev, sent]));
      scrollToBottom("smooth");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengirim pesan.");
    } finally {
      setSending(false);
    }
  }

  const visibleRooms = useMemo(() => {
    const q = roomSearch.trim().toLowerCase();
    return rooms.filter((r) => {
      if (!showArchived && r.is_read_only) return false;
      if (roomFilter !== "all" && r.room_type !== roomFilter) return false;
      if (q && !r.label.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [rooms, showArchived, roomFilter, roomSearch]);

  const archivedCount = useMemo(
    () => rooms.filter((r) => r.is_read_only).length,
    [rooms]
  );

  const typingList = Object.values(typingUsers);

  if (!user) {
    return (
      <div className="surface-panel mx-auto max-w-md space-y-3 p-8 text-center">
        <h1 className="text-lg font-semibold text-[#F4F6F8]">Chat</h1>
        <p className="text-sm text-[#9A9FA8]">
          Masuk untuk mulai mengobrol dengan tim dan peserta turnamen.
        </p>
        <Link href="/auth/login" className="btn-primary text-xs">
          Masuk Akun
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="error" message={error} onClose={setError} />
      </div>

      <div className="surface-panel grid h-[calc(100vh-120px)] min-h-[540px] max-h-[680px] overflow-hidden lg:grid-cols-12">
        {/* Room Sidebar */}
        <div className={`min-h-0 flex-col border-b border-white/[0.08] bg-white/[0.015] lg:col-span-4 lg:flex lg:border-b-0 lg:border-r ${mobileShowChat ? "hidden" : "flex"}`}>
          <div className="space-y-2.5 border-b border-white/[0.07] p-3">
            {showArchived && !roomSearch.trim() ? (
              <button
                type="button"
                onClick={() => setShowArchived(false)}
                className="flex w-full items-center gap-2 rounded-lg px-1 py-1 text-sm font-semibold text-[#F4F6F8] hover:bg-white/[0.05]"
              >
                <ArrowLeft className="h-4 w-4 text-[#9A9FA8]" />
                <span>Diarsipkan</span>
                <span className="ml-auto font-mono text-xs text-[#636A75]">{archivedCount}</span>
              </button>
            ) : (
              <>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]" />
                  <input
                    type="text"
                    value={roomSearch}
                    onChange={(e) => setRoomSearch(e.target.value)}
                    placeholder="Cari chat atau channel..."
                    className="w-full rounded-lg border border-white/[0.09] bg-white/[0.04] py-1.5 pl-9 pr-8 text-xs text-[#F4F6F8] placeholder-[#636A75] focus:border-white/[0.2] focus:outline-none"
                  />
                  {roomSearch ? (
                    <button
                      type="button"
                      aria-label="Hapus pencarian chat"
                      onClick={() => setRoomSearch("")}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  ) : null}
                </div>
                {!roomSearch.trim() ? (
                  <div className="flex flex-wrap items-center gap-1">
                    {(
                      [
                        ["all", "Semua"],
                        ["team", "Tim"],
                        ["tournament", "Turnamen"],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setRoomFilter(key)}
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${roomFilter === key
                          ? "border-white/[0.22] bg-white/[0.1] text-[#F4F6F8]"
                          : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:text-[#F4F6F8]"
                          }`}
                      >
                        {label}
                      </button>
                    ))}
                    <span
                      title={`${onlineUsers} pengguna online`}
                      className="ml-auto inline-flex items-center gap-1.5 text-[11px] text-[#9A9FA8]"
                    >
                      <span className="h-1.5 w-1.5 rounded-full bg-[#34D399]" />
                      <span className="tabular-nums">{onlineUsers} online</span>
                    </span>
                  </div>
                ) : null}
              </>
            )}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            {roomSearch.trim() ? (
              <div className="divide-y divide-white/[0.05]">
                {(() => {
                  const q = roomSearch.trim().toLowerCase();
                  const matchedChannels = rooms.filter((r) =>
                    r.label.toLowerCase().includes(q)
                  );
                  return (
                    <>
                      {matchedChannels.length > 0 ? (
                        <div>
                          <div className="px-4 py-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-[#636A75]">
                            Channel ({matchedChannels.length})
                          </div>
                          <div className="divide-y divide-white/[0.04]">
                            {matchedChannels.map((r) => (
                              <button
                                key={r.id}
                                type="button"
                                onClick={() => {
                                  setActiveRoom(r);
                                  setMobileShowChat(true);
                                }}
                                className={`w-full px-4 py-2.5 text-left transition-colors ${activeRoom?.id === r.id ? "bg-white/[0.08]" : "hover:bg-white/[0.035]"
                                  }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="truncate text-sm font-medium text-[#F4F6F8]">
                                    {cleanRoomLabel(r.label)}
                                  </span>
                                  {r.is_read_only ? (
                                    <Lock className="h-3.5 w-3.5 shrink-0 text-[#FBBF24]" />
                                  ) : null}
                                </div>
                                <div className="mt-0.5 font-mono text-[10px] uppercase text-[#636A75]">
                                  {r.room_type === "team" ? "Tim" : "Turnamen"}
                                  {r.is_read_only ? " · Arsip" : ""}
                                </div>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}

                      <div>
                        <div className="px-4 py-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-[#636A75]">
                          Pesan {searchingMessages ? "..." : `(${messageHits.length})`}
                        </div>
                        {!searchingMessages && messageHits.length === 0 ? (
                          <p className="px-4 pb-3 text-xs text-[#636A75]">
                            Tidak ada riwayat chat yang cocok.
                          </p>
                        ) : (
                          <div className="divide-y divide-white/[0.04]">
                            {messageHits.map((hit) => {
                              const parsed = parseChatMessage(hit.content);
                              return (
                                <button
                                  key={`hit-${hit.id}`}
                                  type="button"
                                  onClick={() => {
                                    const target = rooms.find((r) => r.id === hit.room_id);
                                    if (target) {
                                      setActiveRoom(target);
                                      setMobileShowChat(true);
                                      setHighlightedMsgId(hit.id);
                                      window.setTimeout(() => setHighlightedMsgId(null), 2200);
                                    }
                                  }}
                                  className="w-full px-4 py-2.5 text-left transition-colors hover:bg-white/[0.04]"
                                >
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="truncate text-xs font-semibold text-[#CBD2DC]">
                                      {hit.room_label}
                                    </span>
                                    {hit.created_at ? (
                                      <span className="shrink-0 font-mono text-[10px] text-[#636A75]">
                                        {new Date(hit.created_at).toLocaleDateString("id-ID", {
                                          day: "2-digit",
                                          month: "short",
                                        })}
                                      </span>
                                    ) : null}
                                  </div>
                                  <p className="mt-0.5 truncate text-xs text-[#9A9FA8]">
                                    <span className="text-[#CBD2DC]">{hit.sender_username}:</span>{" "}
                                    {parsed.text || (parsed.imageUrl ? "[Gambar]" : hit.content)}
                                  </p>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    </>
                  );
                })()}
              </div>
            ) : (
              <div className="divide-y divide-white/[0.05]">
                {!showArchived && archivedCount > 0 ? (
                  <button
                    type="button"
                    onClick={() => setShowArchived(true)}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-white/[0.04]"
                  >
                    <Archive className="h-4 w-4 shrink-0 text-[#CBD2DC]" />
                    <span className="text-[14px] font-medium text-[#CBD2DC]">Diarsipkan</span>
                    <span className="ml-auto font-mono text-xs text-[#CBD2DC]">
                      {archivedCount}
                    </span>
                  </button>
                ) : null}

                {(() => {
                  const list = showArchived
                    ? rooms.filter((r) => r.is_read_only)
                    : visibleRooms.filter((r) => !r.is_read_only);
                  if (list.length === 0) {
                    return (
                      <p className="p-4 text-xs text-[#636A75]">
                        {showArchived
                          ? "Belum ada channel yang diarsipkan."
                          : "Tidak ada channel aktif."}
                      </p>
                    );
                  }
                  return list.map((r) => {
                    const active = activeRoom?.id === r.id;
                    const unread = unreadMap[r.id] ?? 0;
                    return (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => {
                          setActiveRoom(r);
                          setMobileShowChat(true);
                        }}
                        className={`flex w-full items-center gap-3 px-4 py-3 text-left transition-colors ${active ? "bg-white/[0.08]" : "hover:bg-white/[0.035]"
                          }`}
                      >
                        {r.room_type === "team" ? (
                          <UserAvatar
                            username={cleanRoomLabel(r.label)}
                            avatarUrl={r.avatar_url}
                            size="md"
                          />
                        ) : (
                          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#FBBF24]/15 text-[#FDE68A]">
                            <Trophy className="h-4 w-4" />
                          </span>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-sm font-medium text-[#F4F6F8]">
                              {cleanRoomLabel(r.label)}
                            </span>
                            <div className="flex shrink-0 items-center gap-1.5">
                              {unread > 0 ? (
                                <span className="inline-flex min-w-[18px] items-center justify-center rounded-full bg-[#FF4655] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                                  {unread > 99 ? "99+" : unread}
                                </span>
                              ) : null}
                              {r.is_read_only ? (
                                <Lock className="h-3.5 w-3.5 text-[#FBBF24]" />
                              ) : null}
                            </div>
                          </div>
                          <div className="mt-0.5 font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                            {r.room_type === "team" ? "Tim" : "Turnamen"}
                            {r.is_read_only ? " · Arsip" : ""}
                          </div>
                        </div>
                      </button>
                    );
                  });
                })()}
              </div>
            )}
          </div>
        </div>

        {/* Message Pane */}
        <div className={`min-h-0 flex-col lg:col-span-8 lg:flex ${mobileShowChat ? "flex" : "hidden"}`}>
          {activeRoom ? (
            <>
              <div className="flex shrink-0 items-center justify-between gap-3 border-b border-white/[0.07] bg-white/[0.02] px-4 py-3 sm:px-5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => setMobileShowChat(false)}
                    aria-label="Kembali ke daftar channel"
                    className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[#9A9FA8] hover:bg-white/[0.08] hover:text-white lg:hidden"
                  >
                    <ArrowLeft className="h-4 w-4" />
                  </button>
                  {activeRoom.room_type === "team" ? (
                    <UserAvatar
                      username={cleanRoomLabel(activeRoom.label)}
                      avatarUrl={activeRoom.avatar_url}
                      size="sm"
                    />
                  ) : (
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#FBBF24]/15 text-[#FDE68A]">
                      <Trophy className="h-3.5 w-3.5" />
                    </span>
                  )}
                  <div className="min-w-0">
                    <h2 className="truncate text-sm font-semibold text-[#F4F6F8]">
                      {cleanRoomLabel(activeRoom.label)}
                    </h2>
                    <span className="font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                      {activeRoom.room_type === "team" ? "Channel Tim" : "Lobby Turnamen"}
                    </span>
                  </div>
                </div>
                {activeRoom.is_read_only ? (
                  <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-2.5 py-0.5 font-mono text-[11px] text-[#FDE68A]">
                    <Lock className="h-3 w-3" />
                    Read-Only
                  </span>
                ) : null}
              </div>

              {activeRoom.can_moderate && roomMutes.length > 0 ? (
                <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] bg-[#FBBF24]/[0.04] px-4 py-2 text-[11px] text-[#FDE68A]">
                  <span className="font-semibold">Sedang di-mute:</span>
                  {roomMutes.map((mu) => (
                    <span
                      key={mu.id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#FBBF24]/30 bg-black/20 px-2.5 py-0.5"
                    >
                      <span>@{mu.username}</span>
                      <button
                        type="button"
                        onClick={() => void handleUnmuteUser(mu.user_id)}
                        className="font-semibold text-white underline-offset-2 hover:underline"
                      >
                        Unmute
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}

              <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-5">
                {hasMoreMessages ? (
                  <div className="flex justify-center pb-1">
                    <button
                      type="button"
                      disabled={loadingOlder}
                      onClick={() => void handleLoadOlder()}
                      className="rounded-full border border-white/[0.1] bg-white/[0.04] px-3 py-1 text-[11px] text-[#CBD2DC] hover:bg-white/[0.08] disabled:opacity-50"
                    >
                      {loadingOlder ? "Memuat..." : "Muat pesan lama"}
                    </button>
                  </div>
                ) : null}

                {messages.length === 0 ? (
                  <p className="text-sm text-[#636A75]">Belum ada pesan di channel ini.</p>
                ) : (
                  messages.map((m) => {
                    const isMe = m.sender_id === user.id;
                    const parsed = parseChatMessage(m.content);
                    return (
                      <div
                        key={m.id}
                        id={`chat-msg-${m.id}`}
                        className={`flex items-start gap-2.5 ${isMe ? "justify-end" : "justify-start"}`}
                      >
                        {!isMe ? (
                          <Link href={`/profile/${m.sender_id}`} className="mt-1 shrink-0">
                            <UserAvatar
                              username={m.sender_username}
                              avatarUrl={m.sender_avatar_url}
                              size="sm"
                            />
                          </Link>
                        ) : null}
                        <div className={`flex min-w-0 max-w-[78%] flex-col ${isMe ? "items-end" : "items-start"}`}>
                          <div className="mb-1 flex items-center gap-2 font-mono text-[10px] text-[#636A75]">
                            <span>{m.sender_username}</span>
                            <span>
                              {m.created_at
                                ? new Date(m.created_at).toLocaleTimeString("id-ID", {
                                  hour: "2-digit",
                                  minute: "2-digit",
                                })
                                : ""}
                            </span>
                            {activeRoom.can_moderate && !isMe ? (
                              <span className="ml-1 inline-flex items-center gap-1">
                                <button
                                  type="button"
                                  title="Hapus pesan spam"
                                  aria-label="Hapus pesan spam"
                                  onClick={() => void handleDeleteChatMessage(m.id)}
                                  className="rounded p-0.5 text-[#636A75] transition-colors hover:text-[#FF858F]"
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                                <button
                                  type="button"
                                  title="Mute 10 menit"
                                  aria-label="Mute 10 menit"
                                  onClick={() => void handleMuteUser(m.sender_id, 10)}
                                  className="rounded p-0.5 text-[#636A75] transition-colors hover:text-[#FDE68A]"
                                >
                                  <VolumeX className="h-3 w-3" />
                                </button>
                              </span>
                            ) : isMe ? (
                              <button
                                type="button"
                                title="Hapus pesan saya"
                                aria-label="Hapus pesan saya"
                                onClick={() => void handleDeleteChatMessage(m.id)}
                                className="rounded p-0.5 text-[#636A75] transition-colors hover:text-[#FF858F]"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            ) : null}
                          </div>
                          <div
                            className={`space-y-2 rounded-2xl border px-3.5 py-2 text-sm transition-shadow ${isMe
                              ? "border-white/[0.15] bg-white/[0.1] text-[#F4F6F8]"
                              : "border-white/[0.08] bg-white/[0.04] text-[#D4D8DF]"
                              } ${highlightedMsgId === m.id ? "ring-2 ring-[#FBBF24]/70" : ""}`}
                          >
                            {parsed.imageUrl ? (
                              /* eslint-disable-next-line @next/next/no-img-element */
                              <img
                                src={parsed.imageUrl}
                                alt="Gambar chat"
                                onClick={() => setLightboxImage(parsed.imageUrl)}
                                className="max-h-64 w-auto max-w-full cursor-zoom-in rounded-lg object-contain"
                              />
                            ) : null}
                            {parsed.text ? (
                              <p className="whitespace-pre-line break-words">
                                {renderMessageText(parsed.text)}
                              </p>
                            ) : null}
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
                <div ref={messagesEndRef} />
              </div>

              {typingList.length > 0 ? (
                <div className="px-5 pb-1 text-[11px] italic text-[#9A9FA8]">
                  {typingList.join(", ")} sedang mengetik...
                </div>
              ) : null}

              <form
                onSubmit={handleSend}
                className="shrink-0 space-y-2 border-t border-white/[0.07] bg-white/[0.02] p-3"
              >
                {selectedImage ? (
                  <div className="relative inline-block overflow-hidden rounded-lg border border-white/[0.12] bg-white/[0.04]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={selectedImage.data_base64}
                      alt="Pratinjau gambar"
                      className="max-h-28 w-auto object-contain"
                    />
                    <button
                      type="button"
                      onClick={() => setSelectedImage(null)}
                      aria-label="Hapus gambar"
                      className="absolute right-1 top-1 rounded-full bg-black/75 p-1 text-white hover:bg-black"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ) : null}

                <div className="flex items-center gap-2">
                  <label
                    title="Kirim Gambar"
                    aria-label="Kirim Gambar"
                    className={`inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full border border-white/[0.1] bg-white/[0.04] text-[#34D399] transition-colors hover:bg-white/[0.08] ${activeRoom.is_read_only ? "pointer-events-none opacity-40" : ""
                      }`}
                  >
                    <ImagePlus className="h-4 w-4" />
                    <input
                      type="file"
                      accept="image/*"
                      disabled={activeRoom.is_read_only}
                      className="sr-only"
                      onChange={(e) => {
                        handleSelectImage(e.target.files?.[0] ?? null);
                        e.target.value = "";
                      }}
                    />
                  </label>
                  <div className="relative flex-1">
                    {mentionRange && mentionCandidates.length > 0 ? (
                      <div className="absolute bottom-full left-0 z-30 mb-2 w-64 overflow-hidden rounded-xl border border-white/[0.14] bg-[#161922]/98 p-1 shadow-2xl backdrop-blur-xl">
                        <div className="px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                          Tag {activeRoom.room_type === "team" ? "anggota tim" : "peserta"}
                        </div>
                        {mentionCandidates.map((m) => (
                          <button
                            key={m.user_id}
                            type="button"
                            onMouseDown={(e) => {
                              e.preventDefault();
                              insertMention(m.username);
                            }}
                            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-[#E2E8F0] transition-colors hover:bg-white/[0.08]"
                          >
                            <UserAvatar
                              username={m.username}
                              avatarUrl={m.avatar_url}
                              size="xs"
                            />
                            <span className="truncate font-medium">@{m.username}</span>
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <input
                      ref={contentInputRef}
                      type="text"
                      maxLength={MAX_LENGTH}
                      disabled={activeRoom.is_read_only}
                      value={content}
                      onChange={(e) =>
                        handleContentChange(
                          e.target.value,
                          e.target.selectionStart ?? e.target.value.length
                        )
                      }
                      onKeyDown={(e) => {
                        if (e.key === "Escape" && mentionRange) {
                          e.preventDefault();
                          setMentionRange(null);
                          setMentionQuery("");
                        }
                      }}
                      onPaste={(e) => {
                        if (activeRoom.is_read_only) return;
                        const items = Array.from(e.clipboardData?.items ?? []);
                        const imgItem = items.find((it) => it.type.startsWith("image/"));
                        const file = imgItem?.getAsFile() ?? null;
                        if (file) {
                          e.preventDefault();
                          handleSelectImage(file);
                        }
                      }}
                      placeholder={
                        activeRoom.is_read_only
                          ? "Channel berstatus arsip (read-only)"
                          : "Tulis pesan..."
                      }
                      className="w-full rounded-full border border-white/[0.1] bg-white/[0.04] px-4 py-2 pr-14 text-sm text-[#F4F6F8] placeholder-[#636A75] focus:border-white/[0.22] focus:outline-none disabled:opacity-50"
                    />
                    {content.length > 400 ? (
                      <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 font-mono text-[10px] text-[#9A9FA8]">
                        {content.length}/{MAX_LENGTH}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="submit"
                    disabled={
                      activeRoom.is_read_only ||
                      sending ||
                      (!content.trim() && !selectedImage)
                    }
                    className="btn-primary h-9 shrink-0 rounded-full px-4 text-xs disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Kirim
                  </button>
                </div>
              </form>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center p-8 text-sm text-[#636A75]">
              Pilih channel di panel kiri untuk mulai berdiskusi.
            </div>
          )}
        </div>
      </div>

      {/* Image Lightbox Modal */}
      {lightboxImage ? (
        <ModalPortal onClose={() => setLightboxImage(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Pratinjau gambar chat"
            data-theme-keep-dark="true"
            onClick={() => setLightboxImage(null)}
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
          >
            <button
              type="button"
              onClick={() => setLightboxImage(null)}
              aria-label="Tutup gambar"
              className="absolute right-4 top-4 rounded-full bg-white/10 p-2 text-white hover:bg-white/20"
            >
              <X className="h-5 w-5" />
            </button>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={lightboxImage}
              alt="Gambar penuh"
              onClick={(e) => e.stopPropagation()}
              className="max-h-[90vh] max-w-[92vw] rounded-xl object-contain shadow-2xl"
            />
          </div>
        </ModalPortal>
      ) : null}
    </div>
  );
}
