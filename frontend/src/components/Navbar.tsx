"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, LogOut, Menu, Moon, Search, Sun, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { prefetchRouteData, scheduleIdleWarmup } from "@/lib/prefetch";
import { useTheme } from "@/lib/theme";
import type { GlobalSearchOut, NotificationOut } from "@/lib/types";
import { BattleHubLogo } from "@/components/BattleHubLogo";
import { StatusBadge } from "@/components/StatusBadge";
import { UserAvatar } from "@/components/UserAvatar";

function ThemeToggleButton() {
  const { theme, toggleTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const isLight = mounted && theme === "light";
  const label = isLight ? "Ganti ke Dark Mode" : "Ganti ke Light Mode";

  return (
    <button
      type="button"
      onClick={toggleTheme}
      className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.14] bg-white/[0.05] text-[#CBD2DC] transition-colors hover:border-white/[0.24] hover:text-white"
      aria-label={label}
      title={label}
    >
      {isLight ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
    </button>
  );
}

const PRIMARY_LINKS = [
  { href: "/tournaments", label: "Turnamen" },
  { href: "/teams", label: "Tim" },
  { href: "/social", label: "Social" },
  { href: "/chat", label: "Chat" },
];

export function Navbar() {
  const pathname = usePathname();
  const { user, token, logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<GlobalSearchOut | null>(null);
  const [searching, setSearching] = useState(false);
  const searchContainerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMobileOpen(false);
    setSearchOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
        if (searchOpen || (tag !== "input" && tag !== "textarea" && tag !== "select")) {
          e.preventDefault();
          setSearchOpen((v) => !v);
        }
        return;
      }
      if (e.key === "Escape" && searchOpen) {
        setSearchOpen(false);
      }
    };
    const onMouseDown = (e: MouseEvent) => {
      if (
        searchOpen &&
        searchContainerRef.current &&
        !searchContainerRef.current.contains(e.target as Node)
      ) {
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onMouseDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onMouseDown);
    };
  }, [searchOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    const term = searchQuery.trim();
    if (!term) {
      setSearchResults(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const res = await apiFetch<GlobalSearchOut>(
          `/api/search?q=${encodeURIComponent(term)}`,
          { token: null }
        );
        setSearchResults(res);
      } catch {
        setSearchResults(null);
      } finally {
        setSearching(false);
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchOpen, searchQuery]);

  const loadUnreadCount = useCallback(async () => {
    if (!user) {
      setUnreadCount(0);
      return;
    }
    try {
      const list = await apiFetch<NotificationOut[]>("/api/notifications?unread_only=true");
      setUnreadCount(list.length);
    } catch {
      // ignore transient navbar badge fetch errors
    }
  }, [user]);

  useEffect(() => {
    void loadUnreadCount();
  }, [loadUnreadCount]);

  useEffect(() => {
    return scheduleIdleWarmup(user?.id);
  }, [user?.id]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    let socket: { disconnect: () => void } | null = null;
    const handleUpdated = () => {
      void loadUnreadCount();
    };
    window.addEventListener("battlehub:notifications-updated", handleUpdated);

    const timer = window.setTimeout(() => {
      void import("@/lib/ws").then(({ createBattleHubSocket }) => {
        if (cancelled) return;
        const s = createBattleHubSocket(token);
        s.on("notification", () => {
          setUnreadCount((prev) => prev + 1);
        });
        socket = s;
      });
    }, 1000);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      window.removeEventListener("battlehub:notifications-updated", handleUpdated);
      socket?.disconnect();
    };
  }, [user, token, loadUnreadCount]);

  const desktopLinks: Array<{ href: string; label: string; liveDot?: boolean }> = [
    ...PRIMARY_LINKS,
    ...(user?.role === "admin"
      ? [
        { href: "/monitoring", label: "Live WS", liveDot: true },
        { href: "/dashboard", label: "Dashboard" },
      ]
      : []),
  ];

  const isActive = (href: string) =>
    pathname === href || pathname.startsWith(`${href}/`);

  return (
    <header ref={searchContainerRef} className="pointer-events-none sticky top-3 z-50 px-4 sm:px-6 lg:px-8">
      <div
        className="navbar-pill pointer-events-auto relative mx-auto flex h-[52px] max-w-[1180px] items-center justify-between gap-3 rounded-full border border-white/[0.15] bg-[#0B0D14]/65 px-3 pl-4 backdrop-blur-md md:backdrop-blur-xl md:backdrop-saturate-150"
      >
        {/* Brand */}
        <Link href="/" className="shrink-0">
          <BattleHubLogo size="sm" />
        </Link>

        {/* Center Links */}
        <nav
          aria-label="Navigasi utama"
          className={`hidden items-center md:absolute md:left-1/2 md:flex md:-translate-x-1/2 ${desktopLinks.length <= 4 ? "gap-2" : "gap-1"
            }`}
        >
          {desktopLinks.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                onMouseEnter={() => prefetchRouteData(item.href, user?.id)}
                onFocus={() => prefetchRouteData(item.href, user?.id)}
                onTouchStart={() => prefetchRouteData(item.href, user?.id)}
                className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full py-1.5 text-[13px] font-medium transition-colors duration-150 ${desktopLinks.length <= 4 ? "px-4" : "px-3"
                  } ${active
                    ? "bg-white/[0.14] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.25)]"
                    : "text-[#CBD2DC] hover:bg-white/[0.07] hover:text-white"
                  }`}
              >
                {item.liveDot ? (
                  <span className="relative flex h-1.5 w-1.5">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#FF4655] opacity-75" />
                    <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-[#FF4655]" />
                  </span>
                ) : null}
                {item.label}
              </Link>
            );
          })}
        </nav>

        {/* Right Actions */}
        <div className="flex shrink-0 items-center gap-2">
          <ThemeToggleButton />
          <button
            type="button"
            onClick={() => setSearchOpen((v) => !v)}
            className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.14] bg-white/[0.05] text-[#CBD2DC] transition-colors hover:border-white/[0.24] hover:text-white"
            aria-label="Pencarian global"
            title="Cari turnamen, tim, atau pemain (Ctrl+K)"
          >
            <Search className="h-3.5 w-3.5" />
          </button>
          {user ? (
            <div className="hidden items-center gap-1.5 md:flex">
              <Link
                href="/notifications"
                onMouseEnter={() => prefetchRouteData("/notifications", user?.id)}
                onFocus={() => prefetchRouteData("/notifications", user?.id)}
                onTouchStart={() => prefetchRouteData("/notifications", user?.id)}
                className="relative inline-flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.14] bg-white/[0.05] text-[#CBD2DC] transition-colors hover:border-white/[0.24] hover:text-white"
                aria-label="Notifikasi"
                title="Notifikasi"
              >
                <Bell className="h-3.5 w-3.5" />
                {unreadCount > 0 ? (
                  <span className="absolute -right-1 -top-1 inline-flex min-w-[16px] items-center justify-center rounded-full bg-[#FF4655] px-1 text-[9px] font-bold leading-4 text-white">
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                ) : null}
              </Link>
              <Link
                href={`/profile/${user.id}`}
                onMouseEnter={() => prefetchRouteData(`/profile/${user.id}`, user?.id)}
                onFocus={() => prefetchRouteData(`/profile/${user.id}`, user?.id)}
                onTouchStart={() => prefetchRouteData(`/profile/${user.id}`, user?.id)}
                className="inline-flex h-8 items-center gap-2 whitespace-nowrap rounded-full border border-white/[0.14] bg-white/[0.05] pl-1.5 pr-3 text-xs font-medium text-white transition-colors hover:border-white/[0.24]"
                title="Profil Saya"
              >
                <UserAvatar username={user.username} avatarUrl={user.avatar_url} size="xs" />
                <span>{user.username}</span>
              </Link>
              <button
                type="button"
                onClick={logout}
                className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.14] bg-white/[0.05] text-[#CBD2DC] transition-colors hover:border-[#FF4655]/40 hover:text-[#FF858F]"
                aria-label="Keluar"
                title="Keluar"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <Link
              href="/auth/login"
              className="navbar-login-btn hidden h-8 items-center justify-center whitespace-nowrap rounded-full bg-white px-4 text-xs font-semibold text-[#050608] transition-all hover:bg-[#F4F6F8] md:inline-flex"
            >
              Masuk
            </Link>
          )}

          {/* Mobile Menu Toggle */}
          <button
            type="button"
            onClick={() => setMobileOpen((v) => !v)}
            className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.14] bg-white/[0.06] text-white md:hidden"
            aria-label={mobileOpen ? "Tutup menu" : "Buka menu"}
            aria-expanded={mobileOpen}
          >
            {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* Global Search Floating Dropdown */}
      {searchOpen ? (
        <div className="pointer-events-auto absolute left-1/2 top-full z-50 mt-2 w-[min(560px,calc(100vw-2rem))] -translate-x-1/2 rounded-2xl border border-white/[0.14] bg-[#0B0D14]/95 p-3 shadow-2xl backdrop-blur-2xl">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]" />
            <input
              type="text"
              autoFocus
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Cari turnamen, tim, atau username pemain..."
              className="input-field pl-9 pr-16 text-xs"
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label="Hapus kata kunci"
                onClick={() => {
                  setSearchQuery("");
                  setSearchResults(null);
                }}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : (
              <kbd className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded border border-white/[0.12] bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-[#636A75] sm:inline-block">
                Esc
              </kbd>
            )}
          </div>
          {!searchQuery.trim() ? (
            <p className="mt-2.5 px-1 pb-1 text-center text-xs text-[#636A75]">
              Ketik untuk mencari turnamen, tim, atau pemain...
            </p>
          ) : searching ? (
            <p className="mt-2.5 px-1 pb-1 text-xs text-[#636A75]">Mencari...</p>
          ) : searchResults ? (
            <div className="mt-2.5 max-h-80 space-y-3 overflow-y-auto px-1 text-xs">
              {searchResults.tournaments.length === 0 &&
                searchResults.teams.length === 0 &&
                searchResults.users.length === 0 ? (
                <p className="py-3 text-center text-[#636A75]">Tidak ada hasil ditemukan.</p>
              ) : null}
              {searchResults.tournaments.length > 0 ? (
                <div className="space-y-1">
                  <div className="px-2 font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                    Turnamen
                  </div>
                  {searchResults.tournaments.map((t) => (
                    <Link
                      key={t.id}
                      href={`/tournaments/${t.id}`}
                      onClick={() => setSearchOpen(false)}
                      className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-[#F4F6F8] transition-colors hover:bg-white/[0.06]"
                    >
                      <span className="truncate font-medium">{t.name}</span>
                      <StatusBadge status={t.status} />
                    </Link>
                  ))}
                </div>
              ) : null}
              {searchResults.teams.length > 0 ? (
                <div className="space-y-1">
                  <div className="px-2 font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                    Tim
                  </div>
                  {searchResults.teams.map((tm) => (
                    <Link
                      key={tm.id}
                      href={`/teams/${tm.id}`}
                      onClick={() => setSearchOpen(false)}
                      className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-[#F4F6F8] transition-colors hover:bg-white/[0.06]"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <span className="shrink-0 rounded border border-white/[0.12] bg-white/[0.05] px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-[#CBD2DC]">
                          {tm.tag}
                        </span>
                        <span className="truncate font-medium">{tm.name}</span>
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-[#9A9FA8]">
                        {tm.member_count} anggota
                      </span>
                    </Link>
                  ))}
                </div>
              ) : null}
              {searchResults.users.length > 0 ? (
                <div className="space-y-1">
                  <div className="px-2 font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                    Pengguna
                  </div>
                  {searchResults.users.map((u) => (
                    <Link
                      key={u.user_id}
                      href={`/profile/${u.user_id}`}
                      onClick={() => setSearchOpen(false)}
                      className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-[#F4F6F8] transition-colors hover:bg-white/[0.06]"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <UserAvatar
                          username={u.username}
                          avatarUrl={u.avatar_url}
                          size="xs"
                        />
                        <span className="truncate font-medium">
                          {u.display_name || u.username}{" "}
                          <span className="font-mono text-[10px] font-normal text-[#636A75]">
                            @{u.username}
                          </span>
                        </span>
                      </span>
                      <span className="shrink-0 font-mono text-[10px] uppercase text-[#9A9FA8]">
                        {u.role}
                      </span>
                    </Link>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {mobileOpen ? (
        <>
          <button
            type="button"
            aria-label="Tutup menu"
            onClick={() => setMobileOpen(false)}
            className="pointer-events-auto fixed inset-0 z-40 bg-black/30 backdrop-blur-[1px] md:hidden"
          />
          <div className="pointer-events-auto absolute inset-x-4 top-full z-50 mx-auto mt-2 max-w-[1180px] rounded-2xl border border-white/[0.14] bg-[#0B0D14]/95 p-4 shadow-2xl backdrop-blur-2xl sm:inset-x-6 md:hidden">
          <div className="flex flex-col gap-1">
            {desktopLinks.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                onMouseEnter={() => prefetchRouteData(item.href, user?.id)}
                onTouchStart={() => prefetchRouteData(item.href, user?.id)}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium ${isActive(item.href)
                  ? "bg-white/[0.1] text-white"
                  : "text-[#CBD2DC] hover:bg-white/[0.05] hover:text-white"
                  }`}
              >
                {item.liveDot ? (
                  <span className="h-1.5 w-1.5 rounded-full bg-[#FF4655]" />
                ) : null}
                {item.label}
              </Link>
            ))}
            <div className="my-2 h-px bg-white/[0.08]" />
            {user ? (
              <div className="flex flex-col gap-1">
                <Link
                  href="/notifications"
                  onMouseEnter={() => prefetchRouteData("/notifications", user?.id)}
                  onTouchStart={() => prefetchRouteData("/notifications", user?.id)}
                  onClick={() => setMobileOpen(false)}
                  className="flex items-center justify-between rounded-lg px-3 py-2 text-sm text-[#CBD2DC] hover:bg-white/[0.05] hover:text-white"
                >
                  <span>Notifikasi</span>
                  {unreadCount > 0 ? (
                    <span className="inline-flex min-w-[18px] items-center justify-center rounded-full bg-[#FF4655] px-1.5 text-[10px] font-bold leading-4 text-white">
                      {unreadCount > 99 ? "99+" : unreadCount}
                    </span>
                  ) : null}
                </Link>
                <Link
                  href={`/profile/${user.id}`}
                  onMouseEnter={() => prefetchRouteData(`/profile/${user.id}`, user?.id)}
                  onTouchStart={() => prefetchRouteData(`/profile/${user.id}`, user?.id)}
                  onClick={() => setMobileOpen(false)}
                  className="rounded-lg px-3 py-2 text-sm text-white hover:bg-white/[0.05]"
                >
                  Profil ({user.username})
                </Link>
                <button
                  type="button"
                  onClick={() => {
                    logout();
                    setMobileOpen(false);
                  }}
                  className="rounded-lg px-3 py-2 text-left text-sm text-[#FF858F] hover:bg-white/[0.05]"
                >
                  Keluar
                </button>
              </div>
            ) : (
              <Link
                href="/auth/login"
                onClick={() => setMobileOpen(false)}
                className="btn-primary w-full rounded-full"
              >
                Masuk
              </Link>
            )}
          </div>
          </div>
        </>
      ) : null}
    </header>
  );
}
