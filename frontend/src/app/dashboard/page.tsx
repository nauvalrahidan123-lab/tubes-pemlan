"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { Filter, RefreshCw, Search, X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type {
  AuditLogOut,
  ContentReportOut,
  DashboardOut,
  UserOut,
} from "@/lib/types";
import { ConfirmDialog, type Confirmation } from "@/components/ConfirmDialog";
import { FilterDropdown } from "@/components/FilterDropdown";
import { StatusBadge } from "@/components/StatusBadge";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";

type AdminTab = "reports" | "users" | "audit";
type UserStatusFilter = "all" | "active" | "suspended";

function formatAuditDetails(details?: Record<string, unknown> | null) {
  if (!details) return "-";
  const parts: string[] = [];
  if (details.admin_override) parts.push("ADMIN_OVERRIDE");
  if (typeof details.reason === "string" && details.reason) parts.push(`Alasan: ${details.reason}`);
  if (details.old_value && typeof details.old_value === "object") {
    parts.push(
      `Dari: ${Object.entries(details.old_value as Record<string, unknown>)
        .map(([k, v]) => `${k}=${String(v)}`)
        .join(", ")}`
    );
  }
  if (details.new_value && typeof details.new_value === "object") {
    parts.push(
      `Ke: ${Object.entries(details.new_value as Record<string, unknown>)
        .map(([k, v]) => `${k}=${String(v)}`)
        .join(", ")}`
    );
  }
  if (parts.length === 0) {
    return Object.entries(details)
      .map(([k, v]) => `${k}: ${String(v)}`)
      .join(" · ");
  }
  return parts.join(" · ");
}

function reportTargetHref(targetType: string, targetId: number): string | null {
  if (targetType === "user") return `/profile/${targetId}`;
  if (targetType === "post") return `/social#post-${targetId}`;
  return null;
}

export default function DashboardPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const [tab, setTab] = useState<AdminTab>("reports");
  const [dashboard, setDashboard] = useState<DashboardOut | null>(null);
  const [history, setHistory] = useState<AuditLogOut[]>([]);
  const [onlyErrors, setOnlyErrors] = useState(false);

  const [reports, setReports] = useState<ContentReportOut[]>([]);
  const [reportFilter, setReportFilter] = useState<string>("open");
  const [openReportsCount, setOpenReportsCount] = useState<number>(0);

  const [users, setUsers] = useState<UserOut[]>([]);
  const [userQuery, setUserQuery] = useState<string>("");
  const [userStatusFilter, setUserStatusFilter] = useState<UserStatusFilter>("all");

  const [confirm, setConfirm] = useState<Confirmation | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadReports = useCallback(async () => {
    if (!isAdmin) return;
    try {
      const qs = reportFilter === "all" ? "" : `?status=${reportFilter}`;
      const list = await apiFetch<ContentReportOut[]>(`/api/admin/reports${qs}`);
      setReports(list);
      if (reportFilter === "open") {
        setOpenReportsCount(list.length);
      } else {
        const openList = await apiFetch<ContentReportOut[]>("/api/admin/reports?status=open").catch(
          () => []
        );
        setOpenReportsCount(openList.length);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat antrean laporan.");
    }
  }, [isAdmin, reportFilter]);

  const loadAudit = useCallback(async () => {
    if (!isAdmin) return;
    try {
      const h = await apiFetch<AuditLogOut[]>("/api/audit/history?limit=200");
      setHistory(h);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat audit log.");
    }
  }, [isAdmin]);

  useEffect(() => {
    if (!isAdmin) return;
    apiFetch<DashboardOut>("/api/dashboard")
      .then((d) => setDashboard(d))
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "Gagal memuat dashboard.");
      });
    void loadAudit();
  }, [isAdmin, loadAudit]);

  useEffect(() => {
    if (isAdmin && tab === "audit") {
      void loadAudit();
    }
  }, [isAdmin, tab, loadAudit]);

  const loadUsers = useCallback(
    async (search = "") => {
      if (!isAdmin) return;
      try {
        const term = search.trim();
        const qs = term ? `?q=${encodeURIComponent(term)}` : "";
        const list = await apiFetch<UserOut[]>(`/api/admin/users${qs}`);
        setUsers(list);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Gagal memuat daftar user.");
      }
    },
    [isAdmin]
  );

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  useEffect(() => {
    void loadUsers();
  }, [loadUsers]);

  async function handleSearchUsers(e: FormEvent) {
    e.preventDefault();
    await loadUsers(userQuery);
  }

  async function handleToggleUserStatus(target: UserOut) {
    setError(null);
    setNotice(null);
    const nextActive = target.is_active === false;
    try {
      await apiFetch<UserOut>(`/api/admin/users/${target.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: nextActive }),
      });
      setNotice(
        `Akun @${target.username} berhasil ${nextActive ? "diaktifkan kembali" : "disuspend"}.`
      );
      await Promise.all([loadUsers(userQuery), loadAudit()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengubah status user.");
    }
  }

  async function handleResolveReport(reportId: number, status: "resolved" | "dismissed") {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/api/admin/reports/${reportId}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      setNotice(`Laporan #${reportId} ditandai ${status === "resolved" ? "selesai" : "ditolak"}.`);
      await Promise.all([loadReports(), loadAudit()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memperbarui laporan.");
    }
  }

  const visibleUsers = useMemo(() => {
    if (userStatusFilter === "all") return users;
    return users.filter((u) =>
      userStatusFilter === "active" ? u.is_active !== false : u.is_active === false
    );
  }, [users, userStatusFilter]);

  const errorAuditCount = useMemo(
    () => history.filter((l) => l.status_code >= 400).length,
    [history]
  );

  const visibleAudit = useMemo(() => {
    return onlyErrors ? history.filter((l) => l.status_code >= 400) : history;
  }, [history, onlyErrors]);

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-lg">
        <div className="surface-panel p-8 text-center text-sm text-[#9A9FA8]">
          Halaman Dashboard &amp; Audit Log hanya dapat diakses oleh Admin.
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="success" message={notice} onClose={setNotice} />
        <Toast type="error" message={error} onClose={setError} />
      </div>

      <ConfirmDialog value={confirm} onClose={() => setConfirm(null)} />

      {/* Top 4-Col KPI Strip */}
      <div className="grid grid-cols-2 divide-y divide-white/[0.06] overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Total Pengguna</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {dashboard?.users ?? "-"}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Turnamen</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {dashboard?.tournaments ?? "-"}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Pendaftaran</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {dashboard?.registrations ?? "-"}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Laporan Open</div>
          <div
            className={`mt-1 font-mono text-2xl font-semibold tabular-nums ${
              openReportsCount > 0 ? "text-[#FBBF24]" : "text-[#F4F6F8]"
            }`}
          >
            {openReportsCount}
          </div>
        </div>
      </div>

      {/* Underline Navigation Tabs */}
      <nav className="flex gap-6 border-b border-white/[0.08] px-1">
        {(
          [
            { key: "reports", label: "Laporan", count: openReportsCount },
            { key: "users", label: "Pengguna", count: users.length },
            { key: "audit", label: "Audit Log", count: visibleAudit.length },
          ] as const
        ).map((item) => {
          const active = tab === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => setTab(item.key)}
              className={`border-b-2 pb-3 text-xs font-medium transition-colors ${
                active
                  ? "border-[#F4F6F8] text-[#F4F6F8]"
                  : "border-transparent text-[#636A75] hover:text-[#CBD2DC]"
              }`}
            >
              {item.label}
              <span
                className={`ml-1.5 font-mono text-[11px] ${
                  item.key === "reports" && item.count > 0
                    ? "text-[#FBBF24]"
                    : "text-[#636A75]"
                }`}
              >
                {item.count}
              </span>
            </button>
          );
        })}
      </nav>

      {/* TAB: LAPORAN */}
      {tab === "reports" ? (
        <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.07] px-5 py-3">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Antrean Laporan ({reports.length})
            </h2>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void loadReports()}
                title="Segarkan laporan"
                aria-label="Segarkan laporan"
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.03] px-2.5 py-1 text-[11px] text-[#CBD2DC] transition-colors hover:bg-white/[0.08] hover:text-white"
              >
                <RefreshCw className="h-3 w-3" />
                Segarkan
              </button>
              <FilterDropdown
                ariaLabel="Filter status laporan"
                title="Status Laporan"
                value={reportFilter}
                onChange={setReportFilter}
                icon={<Filter className="h-3.5 w-3.5" aria-hidden="true" />}
                compact
                isActive={reportFilter !== "open"}
                options={[
                  { value: "open", label: "Open" },
                  { value: "resolved", label: "Selesai" },
                  { value: "dismissed", label: "Ditolak" },
                  { value: "all", label: "Semua" },
                ]}
              />
            </div>
          </div>
          {reports.length === 0 ? (
            <div className="p-10 text-center text-xs text-[#636A75]">
              Tidak ada laporan pada status ini.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="border-b border-white/[0.06] bg-white/[0.015] text-[11px] font-medium text-[#636A75]">
                  <tr>
                    <th className="px-4 py-3">ID</th>
                    <th className="px-4 py-3">Target</th>
                    <th className="px-4 py-3">Pelapor</th>
                    <th className="px-4 py-3">Alasan</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Aksi</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {reports.map((rep) => {
                    const targetHref = reportTargetHref(rep.target_type, rep.target_id);
                    return (
                      <tr key={rep.id} className="transition-colors hover:bg-white/[0.025]">
                        <td className="px-4 py-3 font-mono text-[#636A75]">#{rep.id}</td>
                        <td className="px-4 py-3 font-mono text-[#F4F6F8]">
                          {targetHref ? (
                            <Link href={targetHref} className="text-[#93C5FD] hover:underline">
                              {rep.target_type} #{rep.target_id}
                            </Link>
                          ) : (
                            <span>
                              {rep.target_type} #{rep.target_id}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-[#9A9FA8]">
                          <Link
                            href={`/profile/${rep.reporter_id}`}
                            className="hover:text-white hover:underline"
                          >
                            @{rep.reporter_username}
                          </Link>
                        </td>
                        <td title={rep.reason} className="max-w-xs truncate px-4 py-3 text-[#D4D8DF]">
                          {rep.reason}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={rep.status} />
                        </td>
                        <td className="px-4 py-3 text-right">
                          {rep.status === "open" ? (
                            <div className="inline-flex gap-1.5">
                              <button
                                type="button"
                                onClick={() => void handleResolveReport(rep.id, "resolved")}
                                className="btn-primary px-2.5 py-1 text-[11px]"
                              >
                                Selesai
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleResolveReport(rep.id, "dismissed")}
                                className="btn-secondary px-2.5 py-1 text-[11px]"
                              >
                                Tolak
                              </button>
                            </div>
                          ) : (
                            <span className="text-[11px] text-[#636A75]">
                              {rep.resolver_username ? `oleh @${rep.resolver_username}` : "-"}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {/* TAB: PENGGUNA */}
      {tab === "users" ? (
        <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025]">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] px-5 py-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  ["all", "Semua"],
                  ["active", "Aktif"],
                  ["suspended", "Suspended"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setUserStatusFilter(key)}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                    userStatusFilter === key
                      ? "border-white/[0.22] bg-white/[0.1] text-[#F4F6F8]"
                      : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:text-white"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <form onSubmit={handleSearchUsers} className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]" />
                <input
                  type="text"
                  value={userQuery}
                  onChange={(e) => setUserQuery(e.target.value)}
                  placeholder="Cari username atau email..."
                  className="input-field w-56 py-1 pl-9 pr-8 text-xs"
                />
                {userQuery ? (
                  <button
                    type="button"
                    aria-label="Hapus pencarian pengguna"
                    onClick={() => {
                      setUserQuery("");
                      void loadUsers("");
                    }}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                ) : null}
              </div>
              <button type="submit" className="btn-secondary px-3 py-1 text-xs">
                Cari
              </button>
            </form>
          </div>
          {visibleUsers.length === 0 ? (
            <div className="p-10 text-center text-xs text-[#636A75]">
              Tidak ada pengguna yang cocok.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="border-b border-white/[0.06] bg-white/[0.015] text-[11px] font-medium text-[#636A75]">
                  <tr>
                    <th className="px-4 py-3">Pengguna</th>
                    <th className="px-4 py-3">Email</th>
                    <th className="px-4 py-3">Role</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Aksi</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {visibleUsers.map((u) => {
                    const isActive = u.is_active !== false;
                    return (
                      <tr key={u.id} className="transition-colors hover:bg-white/[0.025]">
                        <td className="px-4 py-3">
                          <Link
                            href={`/profile/${u.id}`}
                            className="inline-flex items-center gap-2.5 font-medium text-[#F4F6F8] hover:underline"
                          >
                            <UserAvatar
                              username={u.username}
                              avatarUrl={u.avatar_url}
                              size="sm"
                            />
                            <span>@{u.username}</span>
                          </Link>
                        </td>
                        <td className="px-4 py-3 font-mono text-[#9A9FA8]">{u.email}</td>
                        <td className="px-4 py-3 text-[11px] uppercase text-[#9A9FA8]">
                          {u.role}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={
                              isActive
                                ? "rounded-full border border-[#34D399]/30 bg-[#34D399]/10 px-2.5 py-0.5 text-[10px] font-medium text-[#A7F3D0]"
                                : "rounded-full border border-[#FF4655]/35 bg-[#FF4655]/10 px-2.5 py-0.5 text-[10px] font-medium text-[#FF858F]"
                            }
                          >
                            {isActive ? "Aktif" : "Suspended"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          {u.id === user?.id ? (
                            <span className="text-[11px] text-[#636A75]">Akun sendiri</span>
                          ) : (
                            <button
                              type="button"
                              onClick={() =>
                                setConfirm({
                                  title: isActive
                                    ? `Suspend @${u.username}?`
                                    : `Aktifkan kembali @${u.username}?`,
                                  body: isActive
                                    ? "Pengguna tidak akan bisa masuk atau berinteraksi hingga diaktifkan kembali."
                                    : "Pengguna dapat masuk dan menggunakan akunnya kembali.",
                                  action: isActive ? "Suspend" : "Aktifkan",
                                  run: () => void handleToggleUserStatus(u),
                                })
                              }
                              className={
                                isActive
                                  ? "btn-crimson px-3 py-1 text-[11px]"
                                  : "rounded-lg border border-[#34D399]/35 bg-[#34D399]/10 px-3 py-1 text-[11px] font-medium text-[#A7F3D0] transition-colors hover:bg-[#34D399]/20"
                              }
                            >
                              {isActive ? "Suspend" : "Aktifkan"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {/* TAB: AUDIT LOG */}
      {tab === "audit" ? (
        <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.07] px-5 py-3">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Riwayat Audit Log
            </h2>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => void loadAudit()}
                title="Segarkan audit log"
                aria-label="Segarkan audit log"
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.03] px-2.5 py-1 text-[11px] text-[#CBD2DC] transition-colors hover:bg-white/[0.08] hover:text-white"
              >
                <RefreshCw className="h-3 w-3" />
                Segarkan
              </button>
              <button
                type="button"
                aria-pressed={onlyErrors}
                onClick={() => setOnlyErrors((v) => !v)}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                  onlyErrors
                    ? "border-[#FF4655]/45 bg-[#FF4655]/15 text-[#FF858F]"
                    : errorAuditCount > 0
                      ? "border-[#FBBF24]/30 bg-[#FBBF24]/10 text-[#FDE68A] hover:border-[#FBBF24]/50"
                      : "border-white/[0.08] bg-white/[0.02] text-[#636A75] hover:text-[#CBD2DC]"
                }`}
              >
                Hanya error ({errorAuditCount})
              </button>
              <span className="font-mono text-[11px] text-[#636A75]">
                {visibleAudit.length} log
              </span>
            </div>
          </div>
          {visibleAudit.length === 0 ? (
            <div className="p-10 text-center text-xs text-[#636A75]">
              Tidak ada log pada filter ini.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left font-mono text-xs tabular-nums">
                <thead className="border-b border-white/[0.06] bg-white/[0.015] text-[10px] uppercase tracking-wider text-[#636A75]">
                  <tr>
                    <th className="px-4 py-3">ID</th>
                    <th className="px-4 py-3">Endpoint</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Aksi</th>
                    <th className="px-4 py-3">Detail</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {visibleAudit.map((log) => (
                    <tr key={log.id} className="transition-colors hover:bg-white/[0.025]">
                      <td className="px-4 py-2.5 text-[#636A75]">#{log.id}</td>
                      <td className="px-4 py-2.5 text-[#F4F6F8]">{log.endpoint}</td>
                      <td className="px-4 py-2.5">
                        <span
                          className={
                            log.status_code >= 500
                              ? "text-[#FF858F]"
                              : log.status_code >= 400
                                ? "text-[#FDE68A]"
                                : "text-[#A7F3D0]"
                          }
                        >
                          {log.status_code}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-[#CBD2DC]">{log.action || "-"}</td>
                      <td className="px-4 py-2.5 font-sans text-[#9A9FA8]">
                        {formatAuditDetails(log.details)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}
    </div>
  );
}
