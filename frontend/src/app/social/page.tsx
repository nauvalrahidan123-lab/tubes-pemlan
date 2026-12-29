"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { Camera, Flag, Gamepad2, Heart, ImagePlus, MessageCircle, MessageSquare, MoreHorizontal, Pencil, Search, Share2, Trash2, Trophy, User, Users, X } from "lucide-react";
import { apiFetch, apiFetchCached, ApiError, getPublicApiUrl, peekApiCache } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ConfirmDialog, type Confirmation } from "@/components/ConfirmDialog";
import { FilterDropdown } from "@/components/FilterDropdown";
import { ModalPortal } from "@/components/ModalPortal"
import { SocialVideoPlayer } from "@/components/SocialVideoPlayer";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";
import type { GameOut, GlobalSearchOut, PostDetailOut, PostOut } from "@/lib/types";

type PostTag = {
  kind: "user" | "team" | "tournament";
  id: number;
  label: string;
};

const TAG_TOKEN_RE = /\[\[(user|team|tournament):(\d+):([^\]]+)\]\]/g;

function parsePostContent(raw: string): { text: string; tags: PostTag[] } {
  const tags: PostTag[] = [];
  const text = raw
    .replace(TAG_TOKEN_RE, (_m, kind: PostTag["kind"], id: string, label: string) => {
      tags.push({ kind, id: Number(id), label });
      return "";
    })
    .trim();
  return { text, tags };
}

function serializePostTags(tags: PostTag[]): string {
  if (tags.length === 0) return "";
  return "\n" + tags.map((t) => `[[${t.kind}:${t.id}:${t.label}]]`).join(" ");
}

function tagHref(tag: PostTag): string {
  if (tag.kind === "user") return `/profile/${tag.id}`;
  if (tag.kind === "team") return `/teams/${tag.id}`;
  return `/tournaments/${tag.id}`;
}

function getCaretCoords(el: HTMLTextAreaElement, position: number): { top: number; left: number } {
  const mirror = document.createElement("div");
  const style = window.getComputedStyle(el);
  const props = [
    "boxSizing",
    "width",
    "paddingTop",
    "paddingRight",
    "paddingBottom",
    "paddingLeft",
    "borderTopWidth",
    "borderRightWidth",
    "borderBottomWidth",
    "borderLeftWidth",
    "fontFamily",
    "fontSize",
    "fontWeight",
    "letterSpacing",
    "lineHeight",
    "wordWrap",
    "overflowWrap",
  ] as const;
  mirror.style.position = "fixed";
  mirror.style.visibility = "hidden";
  mirror.style.whiteSpace = "pre-wrap";
  mirror.style.top = "-9999px";
  mirror.style.left = "-9999px";
  for (const p of props) {
    mirror.style[p] = style[p];
  }
  mirror.textContent = el.value.slice(0, position);
  const marker = document.createElement("span");
  marker.textContent = el.value.slice(position) || ".";
  mirror.appendChild(marker);
  document.body.appendChild(mirror);
  const top = marker.offsetTop - el.scrollTop;
  const left = marker.offsetLeft - el.scrollLeft;
  document.body.removeChild(mirror);
  return { top, left };
}

function formatPostTime(iso?: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60) return "Baru saja";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} mnt lalu`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour} jam lalu`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 7) return `${diffDay} hari lalu`;
  return date.toLocaleDateString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function isVideoUrl(url?: string | null): boolean {
  if (!url) return false;
  return /\.(mp4|webm|mov)(\?|#|$)/i.test(url.trim());
}

function formatClipSec(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function resolvePostImageUrl(url?: string | null): string | null {
  if (!url) return null;
  const cleaned = url.trim();
  if (/^https?:\/\//i.test(cleaned)) return cleaned;
  if (cleaned.startsWith("/uploads/posts/") && !cleaned.includes("..")) {
    return `${getPublicApiUrl()}${cleaned}`;
  }
  return null;
}

export default function SocialFeedPage() {
  const { user } = useAuth();
  const [posts, setPosts] = useState<PostOut[]>([]);
  const [games, setGames] = useState<GameOut[]>([]);
  const [gameFilter, setGameFilter] = useState<string>("all");
  const [content, setContent] = useState("");
  const [postGameId, setPostGameId] = useState<string>("");
  const [selectedImage, setSelectedImage] = useState<{
    filename: string;
    content_type: string;
    data_base64: string;
  } | null>(null);
  const [selectedVideo, setSelectedVideo] = useState<{
    file: File;
    previewUrl: string;
    duration: number;
    trimStart: number;
  } | null>(null);
  const videoPreviewRef = useRef<HTMLVideoElement | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [showComposerModal, setShowComposerModal] = useState(false);
  const [showCameraModal, setShowCameraModal] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [tagQuery, setTagQuery] = useState("");
  const [tagRange, setTagRange] = useState<{ start: number; end: number } | null>(null);
  const [caretPos, setCaretPos] = useState<{ top: number; left: number }>({ top: 44, left: 16 });
  const [tagResults, setTagResults] = useState<GlobalSearchOut | null>(null);
  const [selectedTags, setSelectedTags] = useState<PostTag[]>([]);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [brokenImages, setBrokenImages] = useState<Record<number, boolean>>({});
  const [lightboxImage, setLightboxImage] = useState<string | null>(null);
  const [openMenuPostId, setOpenMenuPostId] = useState<number | null>(null);
  const [openMenuCommentId, setOpenMenuCommentId] = useState<number | null>(null);
  const [editingComment, setEditingComment] = useState<{
    id: number;
    postId: number;
    content: string;
  } | null>(null);
  const [savingCommentEdit, setSavingCommentEdit] = useState(false);
  const [editingPost, setEditingPost] = useState<{
    id: number;
    text: string;
    gameId: string;
    tags: PostTag[];
    imageUrl: string | null;
  } | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [confirm, setConfirm] = useState<Confirmation | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadingFeed, setLoadingFeed] = useState(true);
  const [highlightedPostId, setHighlightedPostId] = useState<number | null>(null);
  const handledHashPostIdRef = useRef<number | null>(null);
  const [activePost, setActivePost] = useState<PostDetailOut | null>(null);
  const [commentText, setCommentText] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [userMatches, setUserMatches] = useState<GlobalSearchOut["users"]>([]);
  const [reportTarget, setReportTarget] = useState<{
    type: "post" | "comment";
    id: number;
  } | null>(null);
  const [reportReason, setReportReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isAdmin = user?.role === "admin";

  const loadFeed = useCallback(async () => {
    setError(null);
    const qs = gameFilter !== "all" ? `?game_id=${gameFilter}&limit=20&offset=0` : "?limit=20&offset=0";
    const postsPath = `/api/posts${qs}`;
    const cachedPosts = peekApiCache<PostOut[]>(postsPath);
    const cachedGames = peekApiCache<GameOut[]>("/api/games", 300_000);
    if (cachedPosts) {
      setPosts(cachedPosts);
      setHasMore(cachedPosts.length === 20);
      if (cachedGames) setGames(cachedGames);
      setLoadingFeed(false);
    } else {
      setLoadingFeed(true);
    }
    try {
      const [pList, gList] = await Promise.all([
        apiFetchCached<PostOut[]>(postsPath, {}, 15_000),
        apiFetchCached<GameOut[]>("/api/games", { token: null }, 300_000),
      ]);
      setPosts(pList);
      setHasMore(pList.length === 20);
      setGames(gList);
    } catch (err) {
      if (!cachedPosts) {
        setError(err instanceof ApiError ? err.message : "Gagal memuat feed sosial.");
      }
    } finally {
      setLoadingFeed(false);
    }
  }, [gameFilter]);

  useEffect(() => {
    void loadFeed();
  }, [loadFeed]);

  useEffect(() => {
    if (posts.length === 0 || typeof window === "undefined") return;
    const match = window.location.hash.match(/^#post-(\d+)$/);
    if (!match) return;
    const targetId = Number(match[1]);
    if (handledHashPostIdRef.current === targetId) return;
    let cancelled = false;
    let clearHighlightTimer: number | undefined;

    const openTarget = (detail: PostDetailOut) => {
      if (cancelled) return;
      handledHashPostIdRef.current = targetId;
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      window.setTimeout(() => {
        const el = document.getElementById(`post-${targetId}`);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
        setHighlightedPostId(targetId);
        setActivePost(detail);
        clearHighlightTimer = window.setTimeout(() => setHighlightedPostId(null), 3000);
      }, 150);
    };

    const existing = document.getElementById(`post-${targetId}`);
    if (existing) {
      apiFetch<PostDetailOut>(`/api/posts/${targetId}`)
        .then(openTarget)
        .catch(() => {
          handledHashPostIdRef.current = targetId;
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
          setError("Postingan tidak ditemukan atau sudah dihapus.");
        });
      return () => {
        cancelled = true;
        if (clearHighlightTimer) window.clearTimeout(clearHighlightTimer);
      };
    }

    // Target is further down: auto-load pages in chronological order until found
    (async () => {
      try {
        const base = gameFilter !== "all" ? `game_id=${gameFilter}&` : "";
        let loaded = [...posts];
        let offset = loaded.length;
        let moreAvailable = hasMore;
        let found = loaded.some((p) => p.id === targetId);
        let guard = 0;

        while (!found && moreAvailable && guard < 10 && !cancelled) {
          const nextPage = await apiFetch<PostOut[]>(
            `/api/posts?${base}limit=20&offset=${offset}`
          );
          if (cancelled) return;
          const seen = new Set(loaded.map((p) => p.id));
          const fresh = nextPage.filter((p) => !seen.has(p.id));
          loaded = [...loaded, ...fresh];
          offset += nextPage.length;
          moreAvailable = nextPage.length === 20;
          found = loaded.some((p) => p.id === targetId);
          guard += 1;
        }

        if (cancelled) return;
        const detail = await apiFetch<PostDetailOut>(`/api/posts/${targetId}`);
        if (!found && !loaded.some((p) => p.id === detail.id)) {
          loaded = [...loaded, detail];
        }
        setPosts(loaded);
        setHasMore(moreAvailable);
        openTarget(detail);
      } catch {
        handledHashPostIdRef.current = targetId;
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
        setError("Postingan tidak ditemukan atau sudah dihapus.");
      }
    })();

    return () => {
      cancelled = true;
      if (clearHighlightTimer) window.clearTimeout(clearHighlightTimer);
    };
  }, [posts.length, gameFilter, hasMore]);

  async function handleLoadMore() {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const base = gameFilter !== "all" ? `game_id=${gameFilter}&` : "";
      const more = await apiFetch<PostOut[]>(
        `/api/posts?${base}limit=20&offset=${posts.length}`
      );
      setPosts((prev) => {
        const seen = new Set(prev.map((p) => p.id));
        return [...prev, ...more.filter((p) => !seen.has(p.id))];
      });
      setHasMore(more.length === 20);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat postingan lainnya.");
    } finally {
      setLoadingMore(false);
    }
  }

  useEffect(() => {
    const term = searchQuery.trim();
    if (!term) {
      setUserMatches([]);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const res = await apiFetch<GlobalSearchOut>(
          `/api/search?q=${encodeURIComponent(term)}`,
          { token: null }
        );
        setUserMatches(res.users);
      } catch {
        setUserMatches([]);
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchQuery]);

  useEffect(() => {
    if (!tagRange) {
      setTagResults(null);
      return;
    }
    const term = tagQuery.trim();
    if (!term) {
      setTagResults(null);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(async () => {
      try {
        const res = await apiFetch<GlobalSearchOut>(
          `/api/search?q=${encodeURIComponent(term)}`,
          { token: null }
        );
        if (!stale) setTagResults(res);
      } catch {
        if (!stale) setTagResults(null);
      }
    }, 200);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [tagRange, tagQuery]);

  function handleContentChange(nextValue: string, cursorPos: number) {
    setContent(nextValue);
    const beforeCursor = nextValue.slice(0, cursorPos);
    const match = beforeCursor.match(/(?:^|\s)@([^\s@]{0,32})$/);
    if (match) {
      const start = cursorPos - match[1].length - 1;
      setTagRange({ start, end: cursorPos });
      setTagQuery(match[1]);
      if (textareaRef.current) {
        setCaretPos(getCaretCoords(textareaRef.current, start));
      }
    } else {
      setTagRange(null);
      setTagQuery("");
      setTagResults(null);
    }
  }

  function addTag(tag: PostTag) {
    const insertText = `@${tag.label} `;
    if (tagRange) {
      const before = content.slice(0, tagRange.start);
      const after = content.slice(tagRange.end);
      const next = `${before}${insertText}${after}`;
      setContent(next);
      window.requestAnimationFrame(() => {
        const el = textareaRef.current;
        if (el) {
          const pos = before.length + insertText.length;
          el.focus();
          el.setSelectionRange(pos, pos);
        }
      });
    }
    setSelectedTags((prev) =>
      prev.some((t) => t.kind === tag.kind && t.id === tag.id) ? prev : [...prev, tag]
    );
    setTagRange(null);
    setTagQuery("");
    setTagResults(null);
  }

  function removeTag(tag: PostTag) {
    setSelectedTags((prev) => prev.filter((t) => !(t.kind === tag.kind && t.id === tag.id)));
  }

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  const closeCamera = useCallback(() => {
    stopCamera();
    setShowCameraModal(false);
    setCameraError(null);
  }, [stopCamera]);

  const openCamera = useCallback(async () => {
    setCameraError(null);
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("Browser tidak mendukung akses kamera.");
      return;
    }
    setShowCameraModal(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
      }
    } catch {
      setCameraError("Kamera tidak dapat diakses. Izinkan akses kamera di browser.");
    }
  }, []);

  useEffect(() => {
    if (showCameraModal && streamRef.current && videoRef.current) {
      videoRef.current.srcObject = streamRef.current;
    }
  }, [showCameraModal]);

  useEffect(() => {
    return () => stopCamera();
  }, [stopCamera]);

  function capturePhoto() {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
    setSelectedImage({
      filename: `camera-${Date.now()}.jpg`,
      content_type: "image/jpeg",
      data_base64: dataUrl,
    });
    closeCamera();
    setShowComposerModal(true);
  }

  function clearSelectedVideo() {
    setSelectedVideo((prev) => {
      if (prev) URL.revokeObjectURL(prev.previewUrl);
      return null;
    });
  }

  function handleSelectMedia(file: File | null) {
    if (!file) return;
    if (file.type.startsWith("video/")) {
      const allowed = ["video/mp4", "video/webm", "video/quicktime"];
      if (!allowed.includes(file.type)) {
        setError("Format video harus MP4, WEBM, atau MOV.");
        return;
      }
      if (file.size > 30 * 1024 * 1024) {
        setError("Ukuran video maksimal 30 MB.");
        return;
      }
      setError(null);
      const previewUrl = URL.createObjectURL(file);
      const probe = document.createElement("video");
      probe.preload = "metadata";
      probe.onloadedmetadata = () => {
        const dur = Number.isFinite(probe.duration) ? probe.duration : 0;
        setSelectedImage(null);
        clearSelectedVideo();
        setSelectedVideo({ file, previewUrl, duration: dur, trimStart: 0 });
      };
      probe.onerror = () => {
        URL.revokeObjectURL(previewUrl);
        setError("Gagal membaca metadata video.");
      };
      probe.src = previewUrl;
      return;
    }
    clearSelectedVideo();
    handleSelectImage(file);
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
    setError(null);
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setSelectedImage({
          filename: file.name,
          content_type: file.type,
          data_base64: reader.result,
        });
      }
    };
    reader.onerror = () => setError("Gagal membaca file gambar.");
    reader.readAsDataURL(file);
  }

  async function handleSubmitReport(e: FormEvent) {
    e.preventDefault();
    if (!reportTarget) return;
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/api/reports", {
        method: "POST",
        body: JSON.stringify({
          target_type: reportTarget.type,
          target_id: reportTarget.id,
          reason: reportReason.trim(),
        }),
      });
      setReportTarget(null);
      setReportReason("");
      setNotice("Laporan berhasil dikirim.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengirim laporan.");
    }
  }

  async function handleCreatePost(e: FormEvent) {
    e.preventDefault();
    if (!content.trim() || publishing) return;
    setError(null);
    setPublishing(true);
    try {
      let uploadedImageUrl: string | null = null;
      if (selectedVideo) {
        const up = await apiFetch<{ image_url: string }>("/api/posts/video", {
          method: "POST",
          headers: { "Content-Type": selectedVideo.file.type },
          body: selectedVideo.file,
        });
        if (selectedVideo.duration > 60.5) {
          const start = Math.floor(selectedVideo.trimStart);
          const end = Math.min(Math.floor(selectedVideo.duration), start + 60);
          uploadedImageUrl = `${up.image_url}#t=${start},${end}`;
        } else {
          uploadedImageUrl = up.image_url;
        }
      } else if (selectedImage) {
        const up = await apiFetch<{ image_url: string }>("/api/posts/image", {
          method: "POST",
          body: JSON.stringify({
            content_type: selectedImage.content_type,
            data_base64: selectedImage.data_base64,
          }),
        });
        uploadedImageUrl = up.image_url;
      }
      const tagSuffix = serializePostTags(selectedTags);
      const maxTextLen = Math.max(0, 1000 - tagSuffix.length);
      await apiFetch("/api/posts", {
        method: "POST",
        body: JSON.stringify({
          content: `${content.trim().slice(0, maxTextLen)}${tagSuffix}`,
          game_id: postGameId ? Number(postGameId) : null,
          image_url: uploadedImageUrl,
        }),
      });
      setContent("");
      setPostGameId("");
      setSelectedImage(null);
      clearSelectedVideo();
      setSelectedTags([]);
      setTagRange(null);
      setTagQuery("");
      setTagResults(null);
      setShowComposerModal(false);
      await loadFeed();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal membuat postingan.");
    } finally {
      setPublishing(false);
    }
  }

  async function handleToggleLike(post: PostOut) {
    if (!user) return;
    try {
      await apiFetch(`/api/posts/${post.id}/like`, {
        method: post.liked_by_me ? "DELETE" : "POST",
      });
      await loadFeed();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengubah like.");
    }
  }

  async function toggleComments(postId: number) {
    if (activePost?.id === postId) {
      setActivePost(null);
      return;
    }
    try {
      const detail = await apiFetch<PostDetailOut>(`/api/posts/${postId}`);
      setActivePost(detail);
      setCommentText("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat komentar.");
    }
  }

  async function refreshComments(postId: number) {
    const detail = await apiFetch<PostDetailOut>(`/api/posts/${postId}`);
    setActivePost(detail);
  }

  async function handleAddComment(e: FormEvent) {
    e.preventDefault();
    if (!activePost || !commentText.trim()) return;
    try {
      await apiFetch(`/api/posts/${activePost.id}/comments`, {
        method: "POST",
        body: JSON.stringify({ content: commentText.trim() }),
      });
      setCommentText("");
      await Promise.all([refreshComments(activePost.id), loadFeed()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menambah komentar.");
    }
  }

  async function handleSharePost(postId: number) {
    setOpenMenuPostId(null);
    const url = `${window.location.origin}/social#post-${postId}`;
    try {
      await navigator.clipboard.writeText(url);
      setNotice("Link postingan berhasil disalin.");
    } catch {
      setError("Gagal menyalin link postingan.");
    }
  }

  function openEditPost(p: PostOut) {
    const parsed = parsePostContent(p.content);
    setOpenMenuPostId(null);
    setEditingPost({
      id: p.id,
      text: parsed.text,
      gameId: p.game_id != null ? String(p.game_id) : "",
      tags: parsed.tags,
      imageUrl: p.image_url ?? null,
    });
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editingPost || !editingPost.text.trim() || savingEdit) return;
    setError(null);
    setSavingEdit(true);
    try {
      const tagSuffix = serializePostTags(editingPost.tags);
      const maxTextLen = Math.max(0, 1000 - tagSuffix.length);
      await apiFetch(`/api/posts/${editingPost.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          content: `${editingPost.text.trim().slice(0, maxTextLen)}${tagSuffix}`,
          game_id: editingPost.gameId ? Number(editingPost.gameId) : null,
          image_url: editingPost.imageUrl,
        }),
      });
      setEditingPost(null);
      setNotice("Postingan berhasil diperbarui.");
      await loadFeed();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memperbarui postingan.");
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleDeletePost(postId: number) {
    setError(null);
    try {
      await apiFetch(`/api/posts/${postId}`, { method: "DELETE" });
      if (activePost?.id === postId) setActivePost(null);
      setNotice("Postingan berhasil dihapus.");
      await loadFeed();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus postingan.");
    }
  }

  async function handleSaveCommentEdit(e: FormEvent) {
    e.preventDefault();
    if (!editingComment || !editingComment.content.trim() || savingCommentEdit) return;
    setError(null);
    setSavingCommentEdit(true);
    try {
      await apiFetch(`/api/posts/${editingComment.postId}/comments/${editingComment.id}`, {
        method: "PATCH",
        body: JSON.stringify({ content: editingComment.content.trim().slice(0, 500) }),
      });
      const postId = editingComment.postId;
      setEditingComment(null);
      setNotice("Komentar berhasil diperbarui.");
      await refreshComments(postId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memperbarui komentar.");
    } finally {
      setSavingCommentEdit(false);
    }
  }

  async function handleDeleteComment(postId: number, commentId: number) {
    setError(null);
    try {
      await apiFetch(`/api/posts/${postId}/comments/${commentId}`, { method: "DELETE" });
      setNotice("Komentar berhasil dihapus.");
      await Promise.all([refreshComments(postId), loadFeed()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus komentar.");
    }
  }

  const filteredPosts = posts.filter((p) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      p.content.toLowerCase().includes(q) ||
      p.author_username.toLowerCase().includes(q)
    );
  });

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      {/* Compact Single-Row Search & Game Dropdown */}
      <div className="space-y-2.5">
        <div className="flex flex-nowrap items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Cari post atau @user..."
              className="input-field h-9 rounded-xl pl-8 pr-7 text-xs sm:h-10 sm:pl-9 sm:pr-8"
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label="Hapus pencarian"
                onClick={() => setSearchQuery("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          <FilterDropdown
            ariaLabel="Filter game"
            title="Filter Game"
            value={gameFilter}
            onChange={setGameFilter}
            icon={<Gamepad2 className="h-4 w-4" aria-hidden="true" />}
            iconOnlyMobile
            searchable
            isActive={gameFilter !== "all"}
            className="sm:w-48"
            options={[
              { value: "all", label: "Semua Game" },
              ...games.map((g) => ({
                value: String(g.id),
                label: g.name,
                gameLogoName: g.name,
              })),
            ]}
          />
        </div>
        {userMatches.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-mono text-[10px] uppercase text-[#636A75]">Pemain:</span>
            {userMatches.map((u) => (
              <Link
                key={u.user_id}
                href={`/profile/${u.user_id}`}
                className="rounded-full border border-white/[0.12] bg-white/[0.04] px-2.5 py-0.5 text-[#F4F6F8] hover:border-white/[0.25]"
              >
                @{u.username}
              </Link>
            ))}
          </div>
        ) : null}
      </div>

      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="success" message={notice} onClose={setNotice} />
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {reportTarget ? (
        <ModalPortal onClose={() => setReportTarget(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Laporkan konten"
            className="fixed inset-0 z-[95] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setReportTarget(null);
            }}
          >
            <form
              onSubmit={handleSubmitReport}
              className="w-full max-w-md space-y-4 rounded-2xl border border-white/[0.12] bg-[#12151C]/98 p-5 shadow-2xl"
            >
              <div className="flex items-center justify-between border-b border-white/[0.08] pb-3">
                <h2 className="text-sm font-semibold text-[#F4F6F8]">
                  Laporkan {reportTarget.type === "post" ? "Postingan" : "Komentar"} #{reportTarget.id}
                </h2>
                <button
                  type="button"
                  aria-label="Tutup"
                  onClick={() => setReportTarget(null)}
                  className="rounded-lg p-1 text-[#9A9FA8] hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Alasan laporan</span>
                <textarea
                  rows={3}
                  required
                  autoFocus
                  minLength={5}
                  maxLength={300}
                  value={reportReason}
                  onChange={(e) => setReportReason(e.target.value)}
                  placeholder="Jelaskan alasan laporan (5-300 karakter)..."
                  className="input-field text-xs"
                />
              </label>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setReportTarget(null)}
                  className="btn-secondary px-3.5 py-1.5 text-xs"
                >
                  Batal
                </button>
                <button type="submit" className="btn-crimson px-4 py-1.5 text-xs">
                  Kirim Laporan
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      {/* Facebook-style Trigger Bar (Blended) */}
      {user ? (
        <div className="flex items-center gap-3 rounded-2xl border border-white/[0.09] bg-white/[0.035] px-4 py-3 backdrop-blur-md">
          <UserAvatar username={user.username} avatarUrl={user.avatar_url} size="md" />
          <button
            type="button"
            onClick={() => setShowComposerModal(true)}
            className="min-w-0 flex-1 truncate whitespace-nowrap rounded-full border border-white/[0.07] bg-white/[0.04] px-3.5 py-2 text-left text-xs text-[#9A9FA8] transition-colors hover:border-white/[0.14] hover:bg-white/[0.07] hover:text-[#CBD2DC] sm:px-4 sm:text-sm"
          >
            Apa yang ingin kamu bagikan?
          </button>
          <div className="flex shrink-0 items-center gap-1">
            <label
              title="Unggah Gambar atau Video"
              aria-label="Unggah Gambar atau Video"
              className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#34D399] transition-colors hover:bg-white/[0.07]"
            >
              <ImagePlus className="h-5 w-5" />

              <input
                type="file"
                accept="image/*,video/mp4,video/webm,video/quicktime"
                className="sr-only"
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  if (file) {
                    handleSelectMedia(file);
                    setShowComposerModal(true);
                  }
                  e.target.value = "";
                }}
              />
            </label>
            <button
              type="button"
              onClick={() => void openCamera()}
              title="Buka Kamera"
              aria-label="Buka Kamera"
              className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#FF5E6C] transition-colors hover:bg-white/[0.07]"
            >
              <Camera className="h-5 w-5" />
            </button>
          </div>
        </div>
      ) : null}

      {/* Create Post Modal Popup */}
      {user && showComposerModal ? (
        <ModalPortal onClose={() => setShowComposerModal(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Buat Postingan"
            className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setShowComposerModal(false);
            }}
          >
            <form
              onSubmit={handleCreatePost}
              className="relative flex max-h-[86vh] w-full max-w-xl flex-col overflow-visible rounded-2xl border border-white/[0.12] bg-[#12151C]/95 shadow-2xl backdrop-blur-xl"
            >
              <div className="relative flex shrink-0 items-center justify-center border-b border-white/[0.08] px-6 py-4">
                <h2 className="text-lg font-semibold text-[#F4F6F8]">Buat Postingan</h2>
                <button
                  type="button"
                  onClick={() => setShowComposerModal(false)}
                  aria-label="Tutup popup postingan"
                  className="absolute right-4 rounded-full bg-white/[0.06] p-2 text-[#9A9FA8] transition-colors hover:bg-white/[0.12] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex shrink-0 items-center gap-3 px-6 pt-4 pb-2">
                <UserAvatar username={user.username} avatarUrl={user.avatar_url} size="lg" />
                <div>
                  <div className="text-sm font-semibold text-[#F4F6F8]">@{user.username}</div>
                  <select
                    aria-label="Pilih game postingan"
                    value={postGameId}
                    onChange={(e) => setPostGameId(e.target.value)}
                    className="mt-1 rounded-md border border-white/[0.1] bg-white/[0.05] px-2.5 py-0.5 text-xs text-[#CBD2DC] focus:border-white/[0.22] focus:outline-none"
                  >
                    <option value="" className="bg-[#12151C]">Umum</option>
                    {games.map((g) => (
                      <option key={g.id} value={String(g.id)} className="bg-[#12151C]">
                        {g.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-6 py-2">
                <div className="relative">
                  <textarea
                    ref={textareaRef}
                    required
                    autoFocus
                    rows={selectedImage ? 2 : 5}
                    value={content}
                    onChange={(e) => handleContentChange(e.target.value, e.target.selectionStart ?? e.target.value.length)}
                    onPaste={(e) => {
                      const items = Array.from(e.clipboardData?.items ?? []);
                      const imgItem = items.find((item) => item.type.startsWith("image/"));
                      const file = imgItem?.getAsFile() ?? null;
                      if (file) {
                        e.preventDefault();
                        handleSelectImage(file);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Escape" && tagRange) {
                        e.stopPropagation();
                        setTagRange(null);
                        setTagQuery("");
                        setTagResults(null);
                      }
                    }}
                    placeholder="Apa yang ingin kamu bagikan?"
                    className="w-full resize-none bg-transparent py-1 text-base leading-relaxed text-[#F4F6F8] placeholder-[#636A75] focus:outline-none"
                  />

                  {/* @ Mention Floating Dropdown Directly Under @ Caret */}
                  {tagRange && tagQuery.trim() && tagResults ? (
                    <div
                      style={{
                        top: `${caretPos.top + 28}px`,
                        left: `${Math.min(caretPos.left, 320)}px`,
                      }}
                      className="absolute z-30 max-h-60 w-72 space-y-2 overflow-y-auto rounded-xl border border-white/[0.14] bg-[#161922]/98 p-2 text-xs shadow-2xl backdrop-blur-xl"
                    >
                      {tagResults.users.length > 0 ? (
                        <div>
                          <div className="mb-1 px-2 font-mono text-[10px] uppercase text-[#636A75]">Pengguna</div>
                          <div className="space-y-0.5">
                            {tagResults.users.map((u) => (
                              <button
                                key={`u-${u.user_id}`}
                                type="button"
                                onClick={() => addTag({ kind: "user", id: u.user_id, label: u.username })}
                                className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                              >
                                <User className="h-3.5 w-3.5 text-[#60A5FA]" />
                                <span>@{u.username}</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      {tagResults.teams.length > 0 ? (
                        <div>
                          <div className="mb-1 px-2 font-mono text-[10px] uppercase text-[#636A75]">Tim</div>
                          <div className="space-y-0.5">
                            {tagResults.teams.map((t) => (
                              <button
                                key={`t-${t.id}`}
                                type="button"
                                onClick={() => addTag({ kind: "team", id: t.id, label: t.name })}
                                className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                              >
                                <Users className="h-3.5 w-3.5 text-[#34D399]" />
                                <span>{t.name}</span>
                                <span className="font-mono text-[10px] text-[#636A75]">[{t.tag}]</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      {tagResults.tournaments.length > 0 ? (
                        <div>
                          <div className="mb-1 px-2 font-mono text-[10px] uppercase text-[#636A75]">Turnamen</div>
                          <div className="space-y-0.5">
                            {tagResults.tournaments.map((t) => (
                              <button
                                key={`tr-${t.id}`}
                                type="button"
                                onClick={() => addTag({ kind: "tournament", id: t.id, label: t.name })}
                                className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                              >
                                <Trophy className="h-3.5 w-3.5 text-[#FBBF24]" />
                                <span>{t.name}</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      {tagResults.users.length === 0 &&
                        tagResults.teams.length === 0 &&
                        tagResults.tournaments.length === 0 ? (
                        <p className="py-1.5 text-center text-[#636A75]">Tidak ada hasil cocok.</p>
                      ) : null}
                    </div>
                  ) : null}
                </div>

                {/* Image Preview */}
                {selectedVideo ? (
                  <div className="space-y-2">
                    <div className="relative overflow-hidden rounded-xl border border-white/[0.1] bg-black">
                      <video
                        ref={videoPreviewRef}
                        src={selectedVideo.previewUrl}
                        controls
                        playsInline
                        onTimeUpdate={(e) => {
                          if (selectedVideo.duration > 60.5) {
                            const end = selectedVideo.trimStart + 60;
                            if (e.currentTarget.currentTime >= end) {
                              e.currentTarget.currentTime = selectedVideo.trimStart;
                            }
                          }
                        }}
                        className="max-h-64 w-full object-contain"
                      />
                      <button
                        type="button"
                        onClick={clearSelectedVideo}
                        aria-label="Hapus video"
                        className="absolute right-2 top-2 inline-flex h-7 w-7 items-center justify-center rounded-full bg-black/75 text-white transition-colors hover:bg-black"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                    {selectedVideo.duration > 60.5 ? (
                      <div className="space-y-1.5 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3.5 py-2.5">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="font-medium text-[#CBD2DC]">
                            Pemotongan video 1 Menit
                          </span>
                          <span className="font-mono tabular-nums text-[#9A9FA8]">
                            {formatClipSec(selectedVideo.trimStart)} –{" "}
                            {formatClipSec(Math.min(selectedVideo.duration, selectedVideo.trimStart + 60))}{" "}
                            <span className="text-[#636A75]">
                              (dari {formatClipSec(selectedVideo.duration)})
                            </span>
                          </span>
                        </div>
                        <input
                          type="range"
                          min={0}
                          max={Math.max(0, Math.floor(selectedVideo.duration - 60))}
                          step={1}
                          value={selectedVideo.trimStart}
                          onChange={(e) => {
                            const next = Number(e.target.value);
                            setSelectedVideo((prev) =>
                              prev ? { ...prev, trimStart: next } : null
                            );
                            if (videoPreviewRef.current) {
                              videoPreviewRef.current.currentTime = next;
                            }
                          }}
                          aria-label="Geser awal potongan 1 menit"
                          className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-white/15 accent-[#FF4655]"
                        />
                      </div>
                    ) : null}
                  </div>
                ) : selectedImage ? (
                  <div className="relative overflow-hidden rounded-xl border border-white/[0.1] bg-white/[0.03]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={selectedImage.data_base64}
                      alt="Pratinjau gambar postingan"
                      className="max-h-64 w-full object-contain"
                    />
                    <button
                      type="button"
                      onClick={() => setSelectedImage(null)}
                      aria-label="Hapus gambar"
                      className="absolute right-2 top-2 inline-flex h-7 w-7 items-center justify-center rounded-full bg-black/75 text-white transition-colors hover:bg-black"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                ) : null}

                {/* Selected Tags Preview */}
                {selectedTags.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedTags.map((tag) => (
                      <span
                        key={`${tag.kind}-${tag.id}`}
                        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs ${tag.kind === "user"
                          ? "border-[#60A5FA]/35 bg-[#60A5FA]/10 text-[#BFDBFE]"
                          : tag.kind === "team"
                            ? "border-[#34D399]/35 bg-[#34D399]/10 text-[#A7F3D0]"
                            : "border-[#FBBF24]/35 bg-[#FBBF24]/10 text-[#FDE68A]"
                          }`}
                      >
                        {tag.kind === "user" ? (
                          <User className="h-3 w-3" />
                        ) : tag.kind === "team" ? (
                          <Users className="h-3 w-3" />
                        ) : (
                          <Trophy className="h-3 w-3" />
                        )}
                        <span>{tag.kind === "user" ? `@${tag.label}` : tag.label}</span>
                        <button
                          type="button"
                          onClick={() => removeTag(tag)}
                          aria-label={`Hapus tag ${tag.label}`}
                          className="ml-0.5 opacity-75 hover:opacity-100"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                ) : null}

              </div>

              <div className="flex shrink-0 items-center justify-between gap-2 border-t border-white/[0.08] px-6 py-4">
                <div className="flex items-center gap-1.5">
                  <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-3 text-xs text-[#CBD2DC] transition-colors hover:bg-white/[0.08]">
                    <ImagePlus className="h-4 w-4 text-[#34D399]" />
                    <span>{selectedImage || selectedVideo ? "Ganti Media" : "Foto / Video"}</span>
                    <input
                      type="file"
                      accept="image/*,video/mp4,video/webm,video/quicktime"
                      className="sr-only"
                      onChange={(e) => {
                        handleSelectMedia(e.target.files?.[0] ?? null);
                        e.target.value = "";
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => void openCamera()}
                    title="Buka Kamera"
                    aria-label="Buka Kamera"
                    className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-white/[0.1] bg-white/[0.04] text-[#FF5E6C] transition-colors hover:bg-white/[0.08]"
                  >
                    <Camera className="h-4 w-4" />
                  </button>
                </div>
                <button
                  type="submit"
                  disabled={publishing || !content.trim()}
                  className="btn-primary h-8 px-5 text-xs disabled:opacity-50"
                >
                  {publishing ? (selectedVideo ? "Mengunggah video..." : "Memposting...") : "Publikasikan"}
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      {/* Live Camera Capture Modal */}
      {showCameraModal ? (
        <ModalPortal onClose={closeCamera}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Kamera"
            className="fixed inset-0 z-[90] flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) closeCamera();
            }}
          >
            <div className="relative w-full max-w-lg space-y-4 rounded-2xl border border-white/[0.12] bg-[#12151C]/95 p-5 shadow-2xl backdrop-blur-xl">
              <div className="flex items-center justify-between border-b border-white/[0.08] pb-3">
                <h2 className="text-base font-semibold text-[#F4F6F8]">Ambil Foto</h2>
                <button
                  type="button"
                  onClick={closeCamera}
                  aria-label="Tutup kamera"
                  className="rounded-full p-1.5 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {cameraError ? (
                <p className="rounded-lg border border-[#FF4655]/40 bg-[#FF4655]/10 px-3 py-2.5 text-xs text-[#FF858F]">
                  {cameraError}
                </p>
              ) : (
                <div className="overflow-hidden rounded-xl border border-white/[0.1] bg-black">
                  <video
                    ref={videoRef}
                    autoPlay
                    playsInline
                    muted
                    className="aspect-video w-full object-cover"
                  />
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button type="button" onClick={closeCamera} className="btn-secondary text-xs">
                  Batal
                </button>
                {!cameraError ? (
                  <button type="button" onClick={capturePhoto} className="btn-primary text-xs">
                    <Camera className="h-3.5 w-3.5" />
                    Jepret Foto
                  </button>
                ) : null}
              </div>
            </div>
          </div>
        </ModalPortal>
      ) : null}

      {/* Full-width Feed Cards (Facebook-style separate cards per post) */}
      <div className="space-y-4">
        {loadingFeed && posts.length === 0 ? (
          <div className="space-y-4">
            {[1, 2, 3].map((n) => (
              <div key={n} className="surface-panel space-y-3 rounded-2xl p-5">
                <div className="flex items-center gap-3">
                  <div className="h-9 w-9 animate-pulse rounded-full bg-white/[0.07]" />
                  <div className="space-y-1.5">
                    <div className="h-3.5 w-32 animate-pulse rounded bg-white/[0.08]" />
                    <div className="h-2.5 w-20 animate-pulse rounded bg-white/[0.05]" />
                  </div>
                </div>
                <div className="space-y-2">
                  <div className="h-3.5 w-full animate-pulse rounded bg-white/[0.05]" />
                  <div className="h-3.5 w-2/3 animate-pulse rounded bg-white/[0.05]" />
                </div>
              </div>
            ))}
          </div>
        ) : filteredPosts.length === 0 ? (
          <div className="surface-panel flex flex-col items-center gap-3 rounded-2xl p-10 text-center">
            <MessageSquare className="h-8 w-8 text-[#636A75]" />
            <p className="text-sm text-[#9A9FA8]">Belum ada postingan pada filter ini.</p>
            {searchQuery.trim() || gameFilter !== "all" ? (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery("");
                  setGameFilter("all");
                }}
                className="btn-secondary text-xs"
              >
                Reset Filter
              </button>
            ) : null}
          </div>
        ) : (
          filteredPosts.map((p) => {
            const imgSrc = resolvePostImageUrl(p.image_url);
            const isCommentsOpen = activePost?.id === p.id;
            return (
              <article
                key={p.id}
                id={`post-${p.id}`}
                className={`surface-panel space-y-3 rounded-2xl p-5 transition-colors hover:border-white/[0.2] ${highlightedPostId === p.id ? "ring-2 ring-[#FBBF24]/50" : ""
                  }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-3">
                    <Link href={`/profile/${p.author_id}`} className="shrink-0">
                      <UserAvatar
                        username={p.author_username}
                        avatarUrl={p.author_avatar_url}
                        size="md"
                      />
                    </Link>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm">
                        <Link
                          href={`/profile/${p.author_id}`}
                          className="font-semibold text-[#F4F6F8] hover:underline"
                        >
                          @{p.author_username}
                        </Link>
                        {formatPostTime(p.created_at) ? (
                          <span
                            title={
                              p.created_at
                                ? new Date(p.created_at).toLocaleString("id-ID", {
                                  weekday: "long",
                                  day: "2-digit",
                                  month: "long",
                                  year: "numeric",
                                  hour: "2-digit",
                                  minute: "2-digit",
                                })
                                : undefined
                            }
                            className="text-xs text-[#636A75]"
                          >
                            · {formatPostTime(p.created_at)}
                          </span>
                        ) : null}
                      </div>
                      {p.game_name ? (
                        <div className="mt-0.5 text-[11px] text-[#636A75]">
                          {p.game_name}
                        </div>
                      ) : null}
                    </div>
                  </div>
                  <div className="relative">
                    <button
                      type="button"
                      aria-label="Menu postingan"
                      onClick={() =>
                        setOpenMenuPostId((prev) => (prev === p.id ? null : p.id))
                      }
                      className="rounded-full p-1.5 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                    >
                      <MoreHorizontal className="h-4 w-4" />
                    </button>
                    {openMenuPostId === p.id ? (
                      <>
                        <div
                          className="fixed inset-0 z-20"
                          onClick={() => setOpenMenuPostId(null)}
                        />
                        <div className="absolute right-0 top-full z-30 mt-1 w-44 overflow-hidden rounded-xl border border-white/[0.12] bg-[#161922]/98 p-1 text-xs shadow-2xl backdrop-blur-xl">
                          {user && (user.id === p.author_id || isAdmin) ? (
                            <button
                              type="button"
                              onClick={() => openEditPost(p)}
                              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                            >
                              <Pencil className="h-3.5 w-3.5 text-[#9A9FA8]" />
                              Edit Postingan
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => void handleSharePost(p.id)}
                            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                          >
                            <Share2 className="h-3.5 w-3.5 text-[#9A9FA8]" />
                            Bagikan Postingan
                          </button>
                          {user && (user.id === p.author_id || isAdmin) ? (
                            <button
                              type="button"
                              onClick={() => {
                                setOpenMenuPostId(null);
                                setConfirm({
                                  title: "Hapus postingan?",
                                  body: "Postingan beserta komentarnya akan dihapus permanen.",
                                  action: "Hapus",
                                  run: () => void handleDeletePost(p.id),
                                });
                              }}
                              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[#FF858F] hover:bg-[#FF4655]/15"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              Hapus Postingan
                            </button>
                          ) : null}
                        </div>
                      </>
                    ) : null}
                  </div>
                </div>

                {(() => {
                  const parsed = parsePostContent(p.content);
                  return (
                    <div className="space-y-2.5">
                      {parsed.text ? (
                        <p className="whitespace-pre-line text-sm leading-relaxed text-[#D4D8DF]">
                          {parsed.text}
                        </p>
                      ) : null}
                      {parsed.tags.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {parsed.tags.map((tag) => (
                            <Link
                              key={`${tag.kind}-${tag.id}`}
                              href={tagHref(tag)}
                              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors hover:brightness-110 ${tag.kind === "user"
                                ? "border-[#60A5FA]/30 bg-[#60A5FA]/10 text-[#BFDBFE]"
                                : tag.kind === "team"
                                  ? "border-[#34D399]/30 bg-[#34D399]/10 text-[#A7F3D0]"
                                  : "border-[#FBBF24]/30 bg-[#FBBF24]/10 text-[#FDE68A]"
                                }`}
                            >
                              {tag.kind === "user" ? (
                                <User className="h-3 w-3" />
                              ) : tag.kind === "team" ? (
                                <Users className="h-3 w-3" />
                              ) : (
                                <Trophy className="h-3 w-3" />
                              )}
                              <span>{tag.kind === "user" ? `@${tag.label}` : tag.label}</span>
                            </Link>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  );
                })()}

                {imgSrc ? (
                  isVideoUrl(imgSrc) ? (
                    <SocialVideoPlayer src={imgSrc} />
                  ) : brokenImages[p.id] ? (
                    <div className="rounded-md border border-white/[0.08] bg-[#07080A] px-3 py-4 text-center font-mono text-[11px] text-[#636A75]">
                      Gambar tidak dapat dimuat
                    </div>
                  ) : (
                    <div
                      onClick={() => setLightboxImage(imgSrc)}
                      className="relative cursor-zoom-in overflow-hidden rounded-xl border border-white/[0.08] bg-[#0B0D14]"
                    >
                      {/* Soft blurred ambient copy fills flanks for portrait images */}
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={imgSrc}
                        alt=""
                        aria-hidden="true"
                        loading="lazy"
                        className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-35 blur-xl"
                      />
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={imgSrc}
                        alt={`Lampiran dari @${p.author_username}`}
                        loading="lazy"
                        onError={() =>
                          setBrokenImages((prev) => ({ ...prev, [p.id]: true }))
                        }
                        className="relative z-10 mx-auto max-h-[460px] w-auto max-w-full object-contain transition-opacity hover:opacity-95"
                      />
                    </div>
                  )
                ) : null}

                <div className="flex items-center gap-5 font-mono text-xs text-[#636A75]">
                  <button
                    type="button"
                    onClick={() => void handleToggleLike(p)}
                    className={`inline-flex items-center gap-1.5 transition-colors ${p.liked_by_me ? "text-[#FF4655]" : "hover:text-[#F4F6F8]"
                      }`}
                  >
                    <Heart className="h-3.5 w-3.5" />
                    <span className="tabular-nums">{p.likes_count}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void toggleComments(p.id)}
                    className={`inline-flex items-center gap-1.5 transition-colors ${isCommentsOpen ? "text-[#F4F6F8]" : "hover:text-[#F4F6F8]"
                      }`}
                  >
                    <MessageCircle className="h-3.5 w-3.5" />
                    <span className="tabular-nums">{p.comments_count}</span>
                  </button>
                  <button
                    type="button"
                    title="Bagikan postingan"
                    aria-label="Bagikan postingan"
                    onClick={() => void handleSharePost(p.id)}
                    className="inline-flex items-center gap-1.5 transition-colors hover:text-[#F4F6F8]"
                  >
                    <Share2 className="h-3.5 w-3.5" />
                  </button>
                  {user && !isAdmin && user.id !== p.author_id ? (
                    <button
                      type="button"
                      onClick={() => {
                        setReportTarget({ type: "post", id: p.id });
                        setReportReason("");
                      }}
                      className="ml-auto inline-flex items-center gap-1 text-[11px] transition-colors hover:text-[#FF858F]"
                    >
                      <Flag className="h-3 w-3" />
                      Laporkan
                    </button>
                  ) : null}
                </div>
              </article>
            );
          })
        )}
      </div>

      {/* Facebook-style Post & Comment Popup Modal */}
      {activePost && typeof document !== "undefined" ? createPortal(
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Postingan @${activePost.author_username}`}
          className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) {
              setActivePost(null);
              setOpenMenuCommentId(null);
              setEditingComment(null);
            }
          }}
        >
          <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-white/[0.12] bg-[#12151C] shadow-2xl">
            {/* Modal Header */}
            <div className="relative flex shrink-0 items-center justify-center border-b border-white/[0.08] px-6 py-4">
              <h2 className="truncate px-8 text-base font-semibold text-[#F4F6F8]">
                Postingan @{activePost.author_username}
              </h2>
              <button
                type="button"
                aria-label="Tutup postingan"
                onClick={() => {
                  setActivePost(null);
                  setOpenMenuCommentId(null);
                  setEditingComment(null);
                }}
                className="absolute right-4 rounded-full bg-white/[0.06] p-1.5 text-[#9A9FA8] transition-colors hover:bg-white/[0.12] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Scrollable Post + Comments Body */}
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-4">
              {/* Author */}
              <div className="flex items-center gap-3">
                <Link
                  href={`/profile/${activePost.author_id}`}
                  onClick={() => setActivePost(null)}
                  className="shrink-0"
                >
                  <UserAvatar
                    username={activePost.author_username}
                    avatarUrl={activePost.author_avatar_url}
                    size="md"
                  />
                </Link>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-x-2 text-sm">
                    <Link
                      href={`/profile/${activePost.author_id}`}
                      onClick={() => setActivePost(null)}
                      className="font-semibold text-[#F4F6F8] hover:underline"
                    >
                      @{activePost.author_username}
                    </Link>
                    {formatPostTime(activePost.created_at) ? (
                      <span className="text-xs text-[#636A75]">
                        · {formatPostTime(activePost.created_at)}
                      </span>
                    ) : null}
                  </div>
                  {activePost.game_name ? (
                    <div className="mt-0.5 text-[11px] text-[#636A75]">
                      {activePost.game_name}
                    </div>
                  ) : null}
                </div>
              </div>

              {/* Post Content & Tags */}
              {(() => {
                const parsed = parsePostContent(activePost.content);
                return (
                  <div className="space-y-2.5">
                    {parsed.text ? (
                      <p className="whitespace-pre-line text-sm leading-relaxed text-[#E2E8F0]">
                        {parsed.text}
                      </p>
                    ) : null}
                    {parsed.tags.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {parsed.tags.map((tag) => (
                          <Link
                            key={`${tag.kind}-${tag.id}`}
                            href={tagHref(tag)}
                            onClick={() => setActivePost(null)}
                            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${tag.kind === "user"
                                ? "border-[#60A5FA]/30 bg-[#60A5FA]/10 text-[#BFDBFE]"
                                : tag.kind === "team"
                                  ? "border-[#34D399]/30 bg-[#34D399]/10 text-[#A7F3D0]"
                                  : "border-[#FBBF24]/30 bg-[#FBBF24]/10 text-[#FDE68A]"
                              }`}
                          >
                            {tag.kind === "user" ? (
                              <User className="h-3 w-3" />
                            ) : tag.kind === "team" ? (
                              <Users className="h-3 w-3" />
                            ) : (
                              <Trophy className="h-3 w-3" />
                            )}
                            <span>{tag.kind === "user" ? `@${tag.label}` : tag.label}</span>
                          </Link>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              })()}

              {/* Post Media */}
              {(() => {
                const modalMedia = resolvePostImageUrl(activePost.image_url);
                if (!modalMedia) return null;
                if (isVideoUrl(modalMedia)) {
                  return <SocialVideoPlayer src={modalMedia} />;
                }
                return (
                  <div
                    onClick={() => setLightboxImage(modalMedia)}
                    className="relative cursor-zoom-in overflow-hidden rounded-xl border border-white/[0.08] bg-[#0B0D14]"
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={modalMedia}
                      alt=""
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-35 blur-xl"
                    />
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={modalMedia}
                      alt={`Lampiran dari @${activePost.author_username}`}
                      className="relative z-10 mx-auto max-h-[420px] w-auto max-w-full object-contain"
                    />
                  </div>
                );
              })()}

              {/* Hidden Post Admin Banner */}
              {activePost.is_hidden && isAdmin ? (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#FBBF24]/35 bg-[#FBBF24]/10 px-3.5 py-2.5 text-xs text-[#FDE68A]">
                  <span>
                    <strong>Tersembunyi:</strong>{" "}
                    {activePost.hidden_reason || "Disembunyikan sementara untuk tinjauan admin."}
                  </span>
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const updated = await apiFetch<PostOut>(
                          `/api/admin/posts/${activePost.id}/visibility`,
                          { method: "PATCH", body: JSON.stringify({ is_hidden: false }) }
                        );
                        setActivePost({ ...activePost, is_hidden: updated.is_hidden, hidden_reason: updated.hidden_reason });
                        setNotice("Postingan ditampilkan kembali.");
                        await loadFeed();
                      } catch (err) {
                        setError(err instanceof ApiError ? err.message : "Gagal menampilkan postingan.");
                      }
                    }}
                    className="rounded-lg border border-[#FBBF24]/40 bg-black/25 px-3 py-1 text-[11px] font-semibold text-white hover:bg-black/40"
                  >
                    Tampilkan Kembali
                  </button>
                </div>
              ) : null}

              {/* Stats Row */}
              <div className="flex items-center gap-5 border-y border-white/[0.07] py-2.5 font-mono text-xs text-[#9A9FA8]">
                <button
                  type="button"
                  onClick={() => void handleToggleLike(activePost)}
                  className={`inline-flex items-center gap-1.5 transition-colors ${activePost.liked_by_me ? "text-[#FF4655]" : "hover:text-white"
                    }`}
                >
                  <Heart className="h-3.5 w-3.5" />
                  <span className="tabular-nums">{activePost.likes_count}</span>
                </button>
                <span className="inline-flex items-center gap-1.5">
                  <MessageCircle className="h-3.5 w-3.5" />
                  <span className="tabular-nums">{activePost.comments.length} komentar</span>
                </span>
                <button
                  type="button"
                  title="Bagikan postingan"
                  aria-label="Bagikan postingan"
                  onClick={() => void handleSharePost(activePost.id)}
                  className="inline-flex items-center gap-1.5 transition-colors hover:text-white"
                >
                  <Share2 className="h-3.5 w-3.5" />
                </button>
              </div>

              {/* Comments List */}
              <div className="space-y-2.5">
                {activePost.comments.length === 0 ? (
                  <p className="py-4 text-center text-xs text-[#636A75]">
                    Belum ada komentar. Jadilah yang pertama berkomentar!
                  </p>
                ) : (
                  activePost.comments.map((c) => (
                    <div
                      key={c.id}
                      className="flex items-start gap-2.5 text-xs"
                    >
                      <Link
                        href={`/profile/${c.author_id}`}
                        onClick={() => setActivePost(null)}
                        className="mt-0.5 shrink-0"
                      >
                        <UserAvatar
                          username={c.author_username}
                          avatarUrl={c.author_avatar_url}
                          size="sm"
                        />
                      </Link>
                      <div className="min-w-0 flex-1 rounded-2xl border border-white/[0.06] bg-white/[0.04] px-3.5 py-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <Link
                            href={`/profile/${c.author_id}`}
                            onClick={() => setActivePost(null)}
                            className="font-semibold text-[#F4F6F8] hover:underline"
                          >
                            @{c.author_username}
                          </Link>
                          <div className="flex items-center gap-2">
                            {user && !isAdmin && user.id !== c.author_id ? (
                              <button
                                type="button"
                                aria-label="Laporkan komentar"
                                onClick={() => {
                                  setReportTarget({ type: "comment", id: c.id });
                                  setReportReason("");
                                }}
                                className="text-[#636A75] transition-colors hover:text-[#FF858F]"
                              >
                                <Flag className="h-3 w-3" />
                              </button>
                            ) : null}
                            {user && (user.id === c.author_id || isAdmin) ? (
                              <div className="relative">
                                <button
                                  type="button"
                                  aria-label="Menu komentar"
                                  onClick={() =>
                                    setOpenMenuCommentId((prev) => (prev === c.id ? null : c.id))
                                  }
                                  className="rounded-full p-1 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                                >
                                  <MoreHorizontal className="h-3.5 w-3.5" />
                                </button>
                                {openMenuCommentId === c.id ? (
                                  <>
                                    <div
                                      className="fixed inset-0 z-20"
                                      onClick={() => setOpenMenuCommentId(null)}
                                    />
                                    <div className="absolute bottom-full right-0 z-30 mb-1.5 w-40 overflow-hidden rounded-xl border border-white/[0.12] bg-[#161922]/98 p-1 text-xs shadow-2xl">
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setOpenMenuCommentId(null);
                                          setEditingComment({
                                            id: c.id,
                                            postId: activePost.id,
                                            content: c.content,
                                          });
                                        }}
                                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[#E2E8F0] hover:bg-white/[0.08]"
                                      >
                                        <Pencil className="h-3 w-3 text-[#9A9FA8]" />
                                        Edit Komentar
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setOpenMenuCommentId(null);
                                          setConfirm({
                                            title: "Hapus komentar?",
                                            body: "Komentar ini akan dihapus permanen.",
                                            action: "Hapus",
                                            run: () => void handleDeleteComment(activePost.id, c.id),
                                          });
                                        }}
                                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[#FF858F] hover:bg-[#FF4655]/15"
                                      >
                                        <Trash2 className="h-3 w-3" />
                                        Hapus Komentar
                                      </button>
                                    </div>
                                  </>
                                ) : null}
                              </div>
                            ) : null}
                          </div>
                        </div>
                        {editingComment?.id === c.id ? (
                          <form onSubmit={handleSaveCommentEdit} className="mt-2 flex gap-1.5">
                            <input
                              type="text"
                              required
                              autoFocus
                              maxLength={500}
                              value={editingComment.content}
                              onChange={(e) =>
                                setEditingComment((prev) =>
                                  prev ? { ...prev, content: e.target.value } : null
                                )
                              }
                              className="flex-1 rounded-lg border border-white/[0.14] bg-white/[0.06] px-2.5 py-1 text-xs text-[#F4F6F8] focus:border-white/[0.28] focus:outline-none"
                            />
                            <button
                              type="submit"
                              disabled={savingCommentEdit || !editingComment.content.trim()}
                              className="btn-primary shrink-0 px-2.5 py-1 text-[11px] disabled:opacity-50"
                            >
                              {savingCommentEdit ? "..." : "Simpan"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingComment(null)}
                              className="btn-secondary shrink-0 px-2.5 py-1 text-[11px]"
                            >
                              Batal
                            </button>
                          </form>
                        ) : (
                          <p className="mt-1 whitespace-pre-line break-words text-[#CBD2DC]">
                            {c.content}
                          </p>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Sticky Bottom Comment Composer */}
            {user ? (
              <form
                onSubmit={handleAddComment}
                className="flex shrink-0 items-center gap-2.5 border-t border-white/[0.08] bg-[#12151C] px-6 py-3.5"
              >
                <UserAvatar username={user.username} avatarUrl={user.avatar_url} size="sm" />
                <input
                  type="text"
                  required
                  autoFocus
                  value={commentText}
                  onChange={(e) => setCommentText(e.target.value)}
                  placeholder="Tulis komentar..."
                  className="flex-1 rounded-full border border-white/[0.1] bg-white/[0.04] px-4 py-2 text-xs text-[#F4F6F8] placeholder-[#636A75] focus:border-white/[0.24] focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={!commentText.trim()}
                  className="btn-primary shrink-0 rounded-full px-4 py-2 text-xs disabled:opacity-45"
                >
                  Kirim
                </button>
              </form>
            ) : null}
          </div>
        </div>,
        document.body
      ) : null}

      {hasMore && !searchQuery.trim() ? (
        <div className="flex justify-center">
          <button
            type="button"
            disabled={loadingMore}
            onClick={() => void handleLoadMore()}
            className="btn-secondary px-5 py-2 text-xs disabled:opacity-50"
          >
            {loadingMore ? "Memuat..." : "Muat lebih banyak"}
          </button>
        </div>
      ) : null}

      {/* Edit Post Modal */}
      {editingPost ? (
        <ModalPortal onClose={() => setEditingPost(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Edit Postingan"
            className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setEditingPost(null);
            }}
          >
            <form
              onSubmit={handleSaveEdit}
              className="w-full max-w-xl space-y-4 rounded-2xl border border-white/[0.12] bg-[#12151C]/95 p-6 shadow-2xl backdrop-blur-xl"
            >
              <div className="relative flex items-center justify-center border-b border-white/[0.08] pb-3">
                <h2 className="text-base font-semibold text-[#F4F6F8]">Edit Postingan</h2>
                <button
                  type="button"
                  onClick={() => setEditingPost(null)}
                  aria-label="Tutup edit postingan"
                  className="absolute right-0 rounded-full bg-white/[0.06] p-1.5 text-[#9A9FA8] hover:bg-white/[0.12] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <select
                aria-label="Game postingan"
                value={editingPost.gameId}
                onChange={(e) =>
                  setEditingPost((prev) => (prev ? { ...prev, gameId: e.target.value } : null))
                }
                className="rounded-md border border-white/[0.1] bg-white/[0.05] px-2.5 py-1 text-xs text-[#CBD2DC] focus:border-white/[0.22] focus:outline-none"
              >
                <option value="" className="bg-[#12151C]">Umum</option>
                {games.map((g) => (
                  <option key={g.id} value={String(g.id)} className="bg-[#12151C]">
                    {g.name}
                  </option>
                ))}
              </select>
              <textarea
                required
                autoFocus
                rows={5}
                value={editingPost.text}
                onChange={(e) =>
                  setEditingPost((prev) => (prev ? { ...prev, text: e.target.value } : null))
                }
                className="w-full resize-none rounded-xl border border-white/[0.08] bg-white/[0.04] px-4 py-3 text-sm leading-relaxed text-[#F4F6F8] focus:border-white/[0.22] focus:outline-none"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEditingPost(null)}
                  className="btn-secondary text-xs"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={savingEdit || !editingPost.text.trim()}
                  className="btn-primary text-xs disabled:opacity-50"
                >
                  {savingEdit ? "Menyimpan..." : "Simpan Perubahan"}
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      <ConfirmDialog value={confirm} onClose={() => setConfirm(null)} />

      {/* Image Lightbox Modal */}
      {lightboxImage ? (
        <ModalPortal onClose={() => setLightboxImage(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Pratinjau gambar penuh"
            data-theme-keep-dark="true"
            onClick={() => setLightboxImage(null)}
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
          >
            <button
              type="button"
              onClick={() => setLightboxImage(null)}
              aria-label="Tutup gambar"
              className="absolute right-4 top-4 rounded-full bg-white/10 p-2 text-white transition-colors hover:bg-white/20"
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
