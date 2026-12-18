"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { Navbar } from "@/components/Navbar";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { formatISTDateTime } from "@/lib/date";
import {
  Users,
  FileText,
  UserPlus,
  Activity,
  CheckCircle,
  AlertCircle,
  Loader2,
  ShieldCheck,
  Search,
  History,
  UserCheck,
  UserX,
} from "lucide-react";

export default function AdminPortalPage() {
  const { user, isLoading: authLoading } = useAuth();
  const router = useRouter();

  const [overview, setOverview] = useState<any>(null);
  const [usersList, setUsersList] = useState<any[]>([]);
  const [roleFilter, setRoleFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [togglingUserId, setTogglingUserId] = useState<number | null>(null);

  const [provForm, setProvForm] = useState({
    name: "",
    email: "",
    password: "",
    role: "examiner",
    bootstrap_secret: "local-dev-admin-bootstrap-token-2026",
  });
  const [provStatus, setProvStatus] = useState<string | null>(null);
  const [provError, setProvError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (!authLoading) {
      if (!user) {
        router.push("/login");
      } else if (user.role !== "admin") {
        router.push(user.role === "examiner" ? "/examiner" : "/student");
      } else {
        loadData();
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, authLoading, router]);

  const loadData = async (nextRole = roleFilter, nextSearch = searchQuery) => {
    try {
      setLoading(true);
      const [ov, users] = await Promise.all([
        api.getAdminOverview().catch(() => null),
        api.getAdminUsers({
          role: nextRole || undefined,
          search: nextSearch || undefined,
        }).catch(() => []),
      ]);
      if (ov) setOverview(ov);
      setUsersList(users || []);
    } catch (e) {
      console.error("Failed to load admin overview", e);
    } finally {
      setLoading(false);
    }
  };

  const handleToggleUserStatus = async (target: any) => {
    try {
      setTogglingUserId(target.id);
      await api.updateAdminUserStatus(
        target.id,
        !target.is_active,
        !target.is_active ? "Reactivated by administrator" : "Suspended by administrator"
      );
      await loadData();
    } catch (err: any) {
      alert(err.message || "Failed to update user status");
    } finally {
      setTogglingUserId(null);
    }
  };

  const handleProvision = async (e: React.FormEvent) => {
    e.preventDefault();
    setProvStatus(null);
    setProvError(null);
    setIsSubmitting(true);

    try {
      await api.provisionUser(provForm);
      setProvStatus(`Successfully provisioned new ${provForm.role} account for ${provForm.email}`);
      setProvForm({
        name: "",
        email: "",
        password: "",
        role: "examiner",
        bootstrap_secret: provForm.bootstrap_secret,
      });
      loadData();
    } catch (err: any) {
      setProvError(err.message || "Failed to provision user");
    } finally {
      setIsSubmitting(false);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="min-h-screen bg-[#eef3f1] dark:bg-[#09120f] flex flex-col">
        <Navbar />
        <div className="flex-1 flex items-center justify-center">
          <Loader2 className="w-6 h-6 animate-spin text-[#154c3c] dark:text-[#34d399]" />
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#eef3f1] dark:bg-[#09120f] text-[#0f241d] dark:text-[#eaf4f0] flex flex-col">
      <Navbar />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 w-full flex-1 space-y-8">
        <div>
          <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider px-3 py-1 rounded-full bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399] mb-2">
            <ShieldCheck className="w-3.5 h-3.5" /> Platform Governance
          </span>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight">
            System Administration Portal
          </h1>
          <p className="text-slate-500 dark:text-slate-400 text-sm mt-1">
            Govern registered users, account active/suspended status, privileged provisioning, and system-wide audit trails.
          </p>
        </div>

        {/* System Metrics */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 tabular-nums">
          <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-5 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-2xl bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399] flex items-center justify-center">
              <Users className="w-6 h-6" />
            </div>
            <div>
              <div className="text-2xl font-bold">{overview?.users?.total || 0}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Users ({overview?.users?.suspended || 0} suspended)
              </div>
            </div>
          </div>

          <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-5 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-2xl bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399] flex items-center justify-center">
              <FileText className="w-6 h-6" />
            </div>
            <div>
              <div className="text-2xl font-bold">{overview?.exams?.total || 0}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Exams ({overview?.exams?.total_questions || 0} Qs)
              </div>
            </div>
          </div>

          <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-5 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-2xl bg-[#f5b82e]/20 text-amber-700 dark:text-[#f5b82e] flex items-center justify-center">
              <Activity className="w-6 h-6" />
            </div>
            <div>
              <div className="text-2xl font-bold">{overview?.sessions?.total || 0}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Sessions ({overview?.sessions?.active_in_progress || 0} live)
              </div>
            </div>
          </div>

          <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-5 shadow-sm flex items-center gap-4">
            <div className="w-12 h-12 rounded-2xl bg-[#e56b55]/15 text-[#e56b55] flex items-center justify-center">
              <History className="w-6 h-6" />
            </div>
            <div>
              <div className="text-2xl font-bold">{overview?.sessions?.pending_reattempts || 0}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Pending Reattempts
              </div>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Users Governance Table */}
          <div className="lg:col-span-2 bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-6 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold">Registered Users &amp; Access Control</h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Filter by role and activate or suspend user accounts.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={roleFilter}
                  onChange={(e) => {
                    setRoleFilter(e.target.value);
                    loadData(e.target.value, searchQuery);
                  }}
                  className="px-3 py-1.5 rounded-full bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] text-xs font-semibold"
                >
                  <option value="">All Roles</option>
                  <option value="student">Students</option>
                  <option value="examiner">Examiners</option>
                  <option value="admin">Admins</option>
                </select>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2.5" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && loadData(roleFilter, searchQuery)}
                    placeholder="Search name/email..."
                    className="pl-8 pr-3 py-1.5 rounded-full bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] text-xs outline-none"
                  />
                </div>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#dfe8e4] dark:border-[#1e352e] text-slate-400 uppercase tracking-wider">
                    <th className="py-2.5 px-3">User</th>
                    <th className="py-2.5 px-3">Role</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#dfe8e4] dark:divide-[#1e352e]">
                  {usersList.map((u) => (
                    <tr key={u.id} className="hover:bg-[#f7faf9] dark:hover:bg-[#09120f]/60">
                      <td className="py-3 px-3">
                        <div className="font-semibold">{u.name}</div>
                        <div className="text-slate-500 dark:text-slate-400">{u.email}</div>
                      </td>
                      <td className="py-3 px-3 uppercase font-bold text-[11px]">{u.role}</td>
                      <td className="py-3 px-3">
                        <span
                          className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                            u.is_active
                              ? "bg-[#e3f1ec] dark:bg-[#1e6b54]/40 text-[#154c3c] dark:text-[#34d399]"
                              : "bg-[#e56b55]/15 text-[#c84b36] dark:text-[#ffb4a6]"
                          }`}
                        >
                          {u.is_active ? "Active" : "Suspended"}
                        </span>
                      </td>
                      <td className="py-3 px-3">
                        <button
                          type="button"
                          disabled={togglingUserId === u.id || u.id === user?.id}
                          onClick={() => handleToggleUserStatus(u)}
                          className={`px-3 py-1 rounded-full text-[11px] font-semibold inline-flex items-center gap-1 disabled:opacity-40 ${
                            u.is_active
                              ? "bg-[#e56b55]/15 text-[#c84b36] dark:text-[#ffb4a6]"
                              : "bg-[#154c3c] dark:bg-[#1e6b54] text-white"
                          }`}
                        >
                          {u.is_active ? (
                            <>
                              <UserX className="w-3 h-3" /> Suspend
                            </>
                          ) : (
                            <>
                              <UserCheck className="w-3 h-3" /> Activate
                            </>
                          )}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Role Provisioning Section */}
          <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-6 shadow-sm h-fit">
            <div className="flex items-center gap-3 mb-5">
              <div className="w-10 h-10 rounded-xl bg-[#e3f1ec] dark:bg-[#1e6b54]/30 text-[#154c3c] dark:text-[#34d399] flex items-center justify-center">
                <UserPlus className="w-5 h-5" />
              </div>
              <div>
                <h2 className="text-base font-bold">Provision Privileged User</h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Create Examiner or Administrator accounts
                </p>
              </div>
            </div>

            {provStatus && (
              <div className="mb-4 p-3 bg-[#e3f1ec] dark:bg-[#1e6b54]/30 border border-[#cbe5dc] dark:border-[#1e352e] text-[#154c3c] dark:text-[#34d399] rounded-xl text-xs flex items-center gap-2">
                <CheckCircle className="w-4 h-4 flex-shrink-0" />
                <span>{provStatus}</span>
              </div>
            )}

            {provError && (
              <div className="mb-4 p-3 bg-[#e56b55]/15 border border-[#e56b55]/40 text-[#c84b36] dark:text-[#ffb4a6] rounded-xl text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                <span>{provError}</span>
              </div>
            )}

            <form onSubmit={handleProvision} className="space-y-3.5">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">Full Name</label>
                <input
                  type="text"
                  required
                  value={provForm.name}
                  onChange={(e) => setProvForm({ ...provForm, name: e.target.value })}
                  className="w-full px-3 py-2 bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl text-sm outline-none"
                  placeholder="Dr. Alan Turing"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={provForm.email}
                  onChange={(e) => setProvForm({ ...provForm, email: e.target.value })}
                  className="w-full px-3 py-2 bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl text-sm outline-none"
                  placeholder="examiner@university.edu"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">Password</label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={provForm.password}
                  onChange={(e) => setProvForm({ ...provForm, password: e.target.value })}
                  className="w-full px-3 py-2 bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl text-sm outline-none"
                  placeholder="••••••••••••"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">Role</label>
                  <select
                    value={provForm.role}
                    onChange={(e) => setProvForm({ ...provForm, role: e.target.value })}
                    className="w-full px-3 py-2 bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl text-sm outline-none"
                  >
                    <option value="examiner">Examiner</option>
                    <option value="admin">Administrator</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">Bootstrap Secret</label>
                  <input
                    type="password"
                    required
                    value={provForm.bootstrap_secret}
                    onChange={(e) => setProvForm({ ...provForm, bootstrap_secret: e.target.value })}
                    className="w-full px-3 py-2 bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] rounded-xl text-sm outline-none"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={isSubmitting}
                className="w-full py-2.5 bg-[#154c3c] hover:bg-[#0e382c] dark:bg-[#1e6b54] text-white font-semibold rounded-full text-sm transition flex items-center justify-center gap-2 shadow-sm"
              >
                {isSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : "Provision Account"}
              </button>
            </form>
          </div>
        </div>

        {/* System Audit Logs */}
        <div className="bg-white dark:bg-[#13221d] rounded-3xl border border-[#dfe8e4] dark:border-[#1e352e] p-6 shadow-sm space-y-3">
          <h2 className="text-lg font-bold flex items-center gap-2">
            <History className="w-5 h-5 text-[#154c3c] dark:text-[#34d399]" />
            Recent Platform Audit Log
          </h2>
          {!(overview?.recent_audit_logs?.length) ? (
            <p className="text-xs text-slate-500 dark:text-slate-400">No governance events recorded yet.</p>
          ) : (
            <div className="space-y-2 text-xs max-h-72 overflow-y-auto">
              {overview.recent_audit_logs.map((log: any) => (
                <div
                  key={log.id}
                  className="p-3 rounded-2xl bg-[#f7faf9] dark:bg-[#09120f] border border-[#dfe8e4] dark:border-[#1e352e] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                >
                  <div>
                    <span className="font-bold uppercase text-[#154c3c] dark:text-[#34d399]">
                      {log.action.replace(/_/g, " ")}
                    </span>{" "}
                    • {log.target_type} #{log.target_id ?? "—"} • Actor: <strong>{log.actor_name}</strong> ({log.actor_role || "system"})
                  </div>
                  <span className="text-slate-400 tabular-nums">
                    {formatISTDateTime(log.created_at, { includeSeconds: true })}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
