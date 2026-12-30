"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Award,
  BarChart3,
  Building2,
  ChevronDown,
  ClipboardList,
  Database,
  FileCheck2,
  FileSpreadsheet,
  FolderKanban,
  GitBranch,
  GitCompare,
  Home,
  Languages,
  Layers,
  Lock,
  LogOut,
  Menu,
  Palette,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  TimerOff,
  UserCheck,
  Users,
  Workflow,
  X,
} from "lucide-react";
import { apiFetch, setStoredToken } from "@/lib/api";
import BrandIcon from "@/components/common/BrandIcon";
import ErrorBoundary from "@/components/common/ErrorBoundary";
import { isDemoPreviewMode } from "@/lib/demoStore";
import { useBi } from "@/lib/context";
import { hasAnyPermission, hasPermission } from "@/lib/permissions";
import { APP_VERSION } from "@/lib/version";

function InitialSetupScreen() {
  const { t, locale, setLocale, refreshUser, authStatus, showToast } = useBi();
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [orgName, setOrgName] = useState("Enterprise Analytics");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [setupToken, setSetupToken] = useState("");
  const [includeSampleData, setIncludeSampleData] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const tok = params.get("setup_token");
      if (tok) {
        setSetupToken(tok);
      }
    }
  }, []);

  const handleBootstrap = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (password.length < 10) {
      setError("Password must be at least 10 characters with uppercase, lowercase, and a number or symbol.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const res = await apiFetch("/auth/bootstrap-admin", {
        method: "POST",
        body: JSON.stringify({
          username,
          password,
          email,
          full_name: fullName || username,
          organization_name: orgName,
          include_sample_data: includeSampleData,
          setup_token: setupToken || undefined,
        }),
      });
      if (isDemoPreviewMode()) {
        setStoredToken(res.access_token);
      } else {
        setStoredToken(null);
      }
      if (typeof window !== "undefined" && window.location.search.includes("setup_token")) {
        window.history.replaceState({}, "", window.location.pathname);
      }
      showToast("Administrator account created successfully");
      await refreshUser();
    } catch (err: any) {
      setError(err.message || "Initial setup failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4" style={{ background: "var(--bi-bg)" }}>
      <div className="bi-card w-full max-w-lg p-8 space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div
              className="w-10 h-10 rounded-xl flex items-center justify-center text-white font-bold"
              style={{ background: "var(--bi-primary)" }}
            >
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold">{t("initialSetupTitle")}</h1>
              <p className="text-xs" style={{ color: "var(--bi-muted)" }}>{t("initialSetupSubtitle")}</p>
            </div>
          </div>
          <button
            onClick={() => setLocale(locale === "en" ? "fa" : "en")}
            className="px-2.5 py-1.5 rounded-lg border text-xs font-medium flex items-center gap-1"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Languages className="w-3.5 h-3.5" />
            {locale === "en" ? "فارسی" : "EN"}
          </button>
        </div>

        <form onSubmit={handleBootstrap} className="space-y-3.5">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold mb-1">Admin Username</label>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. sysadmin"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Full Name</label>
              <input
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="System Administrator"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold mb-1">Email</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@company.local"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Organization Name</label>
              <input
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold mb-1">Strong Password (10+ chars)</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1">Confirm Password</label>
              <input
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
          </div>

          {authStatus?.setup_token_required && (
            <div>
              <label className="block text-xs font-semibold mb-1">Local Setup Token</label>
              <input
                value={setupToken}
                onChange={(e) => setSetupToken(e.target.value)}
                placeholder="Paste setup token from C:\ProgramData\NexusBI\config\setup_token.txt"
                className="w-full px-3 py-2 rounded-lg border text-xs font-mono bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
          )}

          <label className="flex items-start gap-2 text-xs pt-1 cursor-pointer" style={{ color: "var(--bi-muted)" }}>
            <input
              type="checkbox"
              checked={includeSampleData}
              onChange={(e) => setIncludeSampleData(e.target.checked)}
              className="mt-0.5"
            />
            <span>{t("includeSampleLabel")}</span>
          </label>

          {error && <div className="text-xs text-red-500 font-medium">{error}</div>}
          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-lg text-sm font-semibold text-white transition flex items-center justify-center gap-2"
            style={{ background: "var(--bi-primary)" }}
          >
            <ShieldCheck className="w-4 h-4" />
            {busy ? "..." : t("createAdminBtn")}
          </button>
        </form>
      </div>
    </div>
  );
}

function LoginScreen() {
  const { t, locale, setLocale, refreshUser, showToast, authStatus, sessionExpiredReason } = useBi();
  const demoMode = authStatus?.demo_mode === true;
  const configuredDomains = Array.isArray(authStatus?.ad_domains) ? authStatus.ad_domains : [];
  const firstAdDomain = configuredDomains[0] || "";
  const [authMode, setAuthMode] = useState<"local" | "active_directory">("local");
  const [username, setUsername] = useState(demoMode ? "admin" : "");
  const [password, setPassword] = useState(demoMode ? "Admin!2026" : "");
  const [domain, setDomain] = useState(
    firstAdDomain || (demoMode ? "corp.enterprise.local" : "")
  );
  const [mfaRequired, setMfaRequired] = useState(false);
  const [mfaCode, setMfaCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (firstAdDomain) {
      setDomain((prev) => prev || firstAdDomain);
    }
  }, [firstAdDomain]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = await apiFetch("/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: username.trim(),
          password,
          auth_mode: authMode,
          domain: authMode === "active_directory" && domain.trim() ? domain.trim() : undefined,
          mfa_code: mfaRequired ? mfaCode.replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d))).trim() : undefined,
        }),
      });
      if (res.mfa_required) {
        setMfaRequired(true);
        showToast("Enter your 6-digit MFA code");
        return;
      }
      if (isDemoPreviewMode()) {
        setStoredToken(res.access_token);
      } else {
        setStoredToken(null);
      }
      await refreshUser();
    } catch (err: any) {
      setError(err.message || "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-3 sm:p-4" style={{ background: "var(--bi-bg)" }}>
      <div className="bi-card w-full max-w-md p-5 sm:p-8 space-y-5 sm:space-y-6">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-3 min-w-0">
            <div
              className="w-10 h-10 rounded-xl flex items-center justify-center text-white font-bold shrink-0 shadow-sm"
              style={{ background: "linear-gradient(135deg, var(--bi-primary), var(--bi-secondary, #0ea5e9))" }}
            >
              <BrandIcon className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-base sm:text-lg font-bold truncate">{t("brand")}</h1>
              <p className="text-[11px] sm:text-xs truncate" style={{ color: "var(--bi-muted)" }}>{t("tagline")}</p>
            </div>
          </div>
          <button
            onClick={() => setLocale(locale === "en" ? "fa" : "en")}
            className="px-2.5 py-1.5 rounded-lg border text-xs font-medium flex items-center gap-1 shrink-0"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Languages className="w-3.5 h-3.5" />
            {locale === "en" ? "فارسی" : "EN"}
          </button>
        </div>

        <div className="flex rounded-lg p-1 border" style={{ borderColor: "var(--bi-border)" }}>
          <button
            type="button"
            onClick={() => {
              setAuthMode("local");
              setUsername(demoMode ? "admin" : "");
              setPassword(demoMode ? "Admin!2026" : "");
            }}
            className="flex-1 py-1.5 text-xs font-semibold rounded-md transition"
            style={{
              background: authMode === "local" ? "var(--bi-primary)" : "transparent",
              color: authMode === "local" ? "#fff" : "var(--bi-muted)",
            }}
          >
            {t("localAuth")}
          </button>
          <button
            type="button"
            onClick={() => {
              setAuthMode("active_directory");
              setUsername(demoMode ? "sara.ahmadi" : "");
              setPassword(demoMode ? "DomainUser!123" : "");
            }}
            className="flex-1 py-1.5 text-xs font-semibold rounded-md transition"
            style={{
              background: authMode === "active_directory" ? "var(--bi-primary)" : "transparent",
              color: authMode === "active_directory" ? "#fff" : "var(--bi-muted)",
            }}
          >
            {t("adAuth")}
          </button>
        </div>

        <form onSubmit={handleLogin} className="space-y-4">
          {authMode === "active_directory" && (
            <div>
              <label className="block text-xs font-semibold mb-1">Domain</label>
              {configuredDomains.length > 1 ? (
                <select
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  {configuredDomains.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  placeholder={configuredDomains[0] || "e.g. company.local (or leave blank for default AD)"}
                  className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              )}
            </div>
          )}
          <div>
            <label className="block text-xs font-semibold mb-1">Username</label>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
              required
            />
          </div>
          <div>
            <label className="block text-xs font-semibold mb-1">Password</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
              required
            />
          </div>
          {mfaRequired && (
            <div>
              <label className="block text-xs font-semibold mb-1">MFA TOTP Code</label>
              <input
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                placeholder="123456"
                className="w-full px-3 py-2 rounded-lg border text-sm bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
          )}
          {sessionExpiredReason && !error && (
            <div role="status" className="text-xs px-3 py-2 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-300 font-medium">
              {sessionExpiredReason}
            </div>
          )}
          {error && (
            <div role="alert" aria-live="polite" className="text-xs text-red-500 font-medium">
              {error}
            </div>
          )}
          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-lg text-sm font-semibold text-white transition flex items-center justify-center gap-2"
            style={{ background: "var(--bi-primary)" }}
          >
            <Lock className="w-4 h-4" />
            {busy ? "..." : t("signIn")}
          </button>
        </form>

        {demoMode && (
          <div className="pt-3 border-t text-xs space-y-1.5" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
            {authStatus?.environment === "vercel-preview-demo" && (
              <div className="px-2.5 py-1.5 rounded-lg bg-blue-500/10 text-blue-600 dark:text-blue-400 text-[11px] font-medium">
                {locale === "fa"
                  ? "حالت پیش‌نمایش نمونه — داده‌های آماده انبار داده (۱,۲۰۰ فروش و ۴۵۰ هزینه) فعال است."
                  : "Preview Demo Mode — serving built-in sample BI data (1,200 sales & 450 expense rows)."}
              </div>
            )}
            <div className="font-semibold">
              {locale === "fa" ? "حساب‌های آزمایشی سریع (نقش‌های سازمانی):" : "Quick Demo Accounts (Enterprise Roles):"}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("admin"); setPassword("Admin!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                admin / Admin!2026 (Super Admin)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("designer"); setPassword("Designer!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                designer / Designer!2026
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("north_mgr"); setPassword("Manager!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                north_mgr (RLS North)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("south_mgr"); setPassword("Manager!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                south_mgr (RLS South)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("deputy_mgr"); setPassword("Deputy!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                deputy_mgr (معاونت فنی)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("office_mgr"); setPassword("Office!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                office_mgr (رئیس دفتر)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("staff_user"); setPassword("Staff!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80 sm:col-span-2" style={{ borderColor: "var(--bi-border)" }}>
                staff_user (عملکرد فردی: علی رضایی)
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const {
    user,
    authStatus,
    loadingAuth,
    t,
    locale,
    setLocale,
    logout,
    preferences,
    updatePreferences,
    sessionRemainingSec,
    sessionIdleMinutes,
    sessionAllowExtend,
    sessionWarningActive,
    extendSession,
  } = useBi();
  const pathname = usePathname();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [perfMenuOpen, setPerfMenuOpen] = useState<boolean>(true);

  if (loadingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm" style={{ color: "var(--bi-muted)" }}>
        Loading Enterprise BI Platform...
      </div>
    );
  }

  if (authStatus?.needs_initial_setup) {
    return <InitialSetupScreen />;
  }

  if (!user) {
    return <LoginScreen />;
  }

  const perfSubItems = [
    ...(hasAnyPermission(user, [
      ["perf_eval", "view_self"],
      ["perf_eval", "view_office"],
      ["perf_eval", "view_deputy"],
      ["perf_eval", "view_org"],
    ])
      ? [{ href: "/performance-evaluation/individual", label: t("perfEvalIndividual"), icon: UserCheck }]
      : []),
    ...(hasAnyPermission(user, [
      ["perf_eval", "view_office"],
      ["perf_eval", "view_deputy"],
      ["perf_eval", "view_org"],
    ])
      ? [{ href: "/performance-evaluation/office", label: t("perfEvalOffice"), icon: Users }]
      : []),
    ...(hasAnyPermission(user, [
      ["perf_eval", "view_deputy"],
      ["perf_eval", "view_org"],
    ])
      ? [{ href: "/performance-evaluation/deputy", label: t("perfEvalDeputy"), icon: Building2 }]
      : []),
    ...(hasPermission(user, "perf_eval", "compare")
      ? [{ href: "/performance-evaluation/compare", label: t("perfEvalCompare"), icon: GitCompare }]
      : []),
    ...(hasPermission(user, "perf_eval", "view_bottlenecks")
      ? [{ href: "/performance-evaluation/bottlenecks", label: t("perfEvalBottlenecks"), icon: TimerOff }]
      : []),
    ...(hasPermission(user, "perf_eval", "view_executive")
      ? [{ href: "/performance-evaluation/executive", label: t("perfEvalExecutive"), icon: FileCheck2 }]
      : []),
    ...(hasAnyPermission(user, [
      ["perf_eval", "manage_settings"],
      ["perf_eval", "submit_appeal"],
      ["perf_eval", "review_appeal"],
    ])
      ? [{ href: "/performance-evaluation/settings", label: t("perfEvalSettings"), icon: SlidersHorizontal }]
      : []),
  ];

  const navItems = [
    { href: "/", label: t("home"), icon: Home },
    ...(hasPermission(user, "dashboard", "view")
      ? [{ href: "/dashboards", label: t("dashboards"), icon: FolderKanban }]
      : []),
    ...(hasAnyPermission(user, [["dashboard", "add"], ["dashboard", "edit"]])
      ? [{ href: "/descriptive-builder", label: t("descriptiveBuilder"), icon: Sparkles }]
      : []),
    ...(hasAnyPermission(user, [["process_intel", "design"], ["process_intel", "extract_image"]])
      ? [{ href: "/process-studio", label: t("processStudio"), icon: GitBranch }]
      : []),
    ...(hasPermission(user, "process_intel", "view")
      ? [{ href: "/process-intelligence", label: t("processIntelligence"), icon: Workflow }]
      : []),
    ...(perfSubItems.length > 0
      ? [{ href: "/performance-evaluation", label: t("perfEval"), icon: Award, children: perfSubItems }]
      : []),
    ...(hasAnyPermission(user, [["form", "create"], ["form", "edit"]])
      ? [{ href: "/forms", label: t("formsBuilder"), icon: ClipboardList }]
      : hasAnyPermission(user, [["form", "submit"], ["form", "view"]])
      ? [{ href: "/forms", label: t("dataEntryForms"), icon: ClipboardList }]
      : []),
    ...(hasPermission(user, "security_log", "view")
      ? [{ href: "/security-intel", label: t("securityIntel"), icon: ShieldAlert }]
      : []),
    ...(hasPermission(user, "data_source", "view")
      ? [{ href: "/data-sources", label: t("dataSources"), icon: Database }]
      : []),
    ...(hasPermission(user, "dataset", "view")
      ? [{ href: "/datasets", label: t("datasets"), icon: Layers }]
      : []),
    ...(hasAnyPermission(user, [["query", "execute"], ["query", "view"]])
      ? [{ href: "/query-builder", label: t("queryBuilder"), icon: Terminal }]
      : []),
    ...(hasAnyPermission(user, [["data_source", "edit"], ["dataset", "add"], ["dataset", "edit"]])
      ? [{ href: "/etl", label: t("etl"), icon: RefreshCw }]
      : []),
    ...(hasAnyPermission(user, [["export", "view"], ["dashboard", "view"]])
      ? [{ href: "/reports", label: t("reports"), icon: FileSpreadsheet }]
      : []),
    ...(hasPermission(user, "admin", "view")
      ? [
          { href: "/admin/security", label: t("security"), icon: ShieldCheck },
          { href: "/admin/monitoring", label: t("monitoring"), icon: Activity },
        ]
      : []),
    { href: "/settings", label: t("settings"), icon: Palette },
  ];

  return (
    <div className="min-h-screen flex" style={{ background: "var(--bi-bg)", color: "var(--bi-text)" }}>
      {/* Mobile Sidebar Backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/40 z-30 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:sticky inset-y-0 start-0 h-screen w-64 shrink-0 z-40 bi-surface border-e flex flex-col justify-between transition-transform duration-200 ${
          sidebarOpen
            ? "translate-x-0"
            : locale === "fa"
            ? "translate-x-full lg:translate-x-0"
            : "-translate-x-full lg:translate-x-0"
        }`}
        style={{ borderColor: "var(--bi-border)" }}
      >
        <div>
          <div className="h-14 px-4 flex items-center justify-between border-b" style={{ borderColor: "var(--bi-border)" }}>
            <Link href="/" className="flex items-center gap-2.5 font-bold text-xs sm:text-sm min-w-0">
              <div
                className="w-8 h-8 rounded-lg flex items-center justify-center text-white shrink-0 shadow-xs"
                style={{ background: "linear-gradient(135deg, var(--bi-primary), var(--bi-secondary, #0ea5e9))" }}
              >
                <BrandIcon className="w-4 h-4" />
              </div>
              <span className="truncate">{t("brand")}</span>
            </Link>
            <button onClick={() => setSidebarOpen(false)} className="lg:hidden p-1">
              <X className="w-4 h-4" />
            </button>
          </div>

          <nav className="p-3 space-y-1 overflow-y-auto max-h-[calc(100vh-140px)]">
            {navItems.map((item: any) => {
              const Icon = item.icon;
              if (item.children && item.children.length > 0) {
                const groupActive = pathname?.startsWith("/performance-evaluation");
                return (
                  <div key={item.href} className="space-y-0.5">
                    <button
                      type="button"
                      onClick={() => setPerfMenuOpen((prev) => !prev)}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-xs font-semibold transition"
                      style={{
                        background: groupActive ? "rgba(37, 99, 235, 0.12)" : "transparent",
                        color: groupActive ? "var(--bi-primary)" : "var(--bi-text)",
                      }}
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Icon className="w-4 h-4 shrink-0" />
                        <span className="truncate">{item.label}</span>
                      </span>
                      <ChevronDown
                        className={`w-3.5 h-3.5 shrink-0 transition-transform ${perfMenuOpen ? "rotate-180" : ""}`}
                      />
                    </button>
                    {(perfMenuOpen || groupActive) && (
                      <div className="ps-4 space-y-0.5 border-s ms-4" style={{ borderColor: "var(--bi-border)" }}>
                        {item.children.map((sub: any) => {
                          const SubIcon = sub.icon;
                          const subActive = pathname === sub.href || pathname?.startsWith(`${sub.href}/`);
                          return (
                            <Link
                              key={sub.href}
                              href={sub.href}
                              onClick={() => setSidebarOpen(false)}
                              className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[11px] font-medium transition"
                              style={{
                                background: subActive ? "var(--bi-primary)" : "transparent",
                                color: subActive ? "#ffffff" : "var(--bi-text)",
                              }}
                            >
                              <SubIcon className="w-3.5 h-3.5 shrink-0" />
                              <span className="truncate">{sub.label}</span>
                            </Link>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              }

              const active =
                item.href === "/" ? pathname === "/" : pathname?.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setSidebarOpen(false)}
                  className="flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition"
                  style={{
                    background: active ? "var(--bi-primary)" : "transparent",
                    color: active ? "#ffffff" : "var(--bi-text)",
                  }}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="p-3 border-t space-y-2" style={{ borderColor: "var(--bi-border)" }}>
          <div className="px-2 py-1.5 rounded-lg text-xs" style={{ background: "rgba(100,116,139,0.08)" }}>
            <div className="font-semibold truncate">{user.profile?.full_name || user.username}</div>
            <div className="text-[11px] truncate" style={{ color: "var(--bi-muted)" }}>
              {(user.effective_permissions?.roles || []).join(", ") || "user"}
              {user.profile?.region ? ` · ${user.profile.region}` : ""}
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => updatePreferences({ locale: locale === "en" ? "fa" : "en" })}
              className="flex-1 py-1.5 px-2 rounded-lg border text-xs font-medium flex items-center justify-center gap-1 hover:opacity-80"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Languages className="w-3.5 h-3.5" />
              {locale === "en" ? "فارسی (RTL)" : "English (LTR)"}
            </button>
            <button
              onClick={() =>
                updatePreferences({
                  density: preferences.density === "compact" ? "comfortable" : "compact",
                })
              }
              title={locale === "fa" ? "تغییر تراکم نمایش" : "Toggle compact density"}
              className="py-1.5 px-2 rounded-lg border text-[11px] font-medium hover:opacity-80"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {preferences.density === "compact" ? (locale === "fa" ? "فشرده" : "Compact") : (locale === "fa" ? "استاندارد" : "Normal")}
            </button>
            <button
              onClick={logout}
              title={t("logout")}
              className="py-1.5 px-2.5 rounded-lg border text-xs text-red-500 hover:bg-red-500/10"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <LogOut className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="flex items-center justify-between px-2 py-0.5 rounded text-[10px]" style={{ color: "var(--bi-muted)" }}>
            <span>{locale === "fa" ? "مهلت عدم فعالیت نشست" : "Idle Session Policy"}</span>
            <span className="font-mono font-semibold">
              {sessionRemainingSec !== null
                ? `${Math.ceil(sessionRemainingSec / 60)}m`
                : `${sessionIdleMinutes}m`}
            </span>
          </div>
          <Link
            href="/settings#about"
            className="flex items-center justify-between px-2 py-1 rounded text-[10px] opacity-75 hover:opacity-100 transition"
            style={{ color: "var(--bi-muted)" }}
            title={locale === "fa" ? "درباره سامانه و یادداشت انتشار" : "About & Release Notes"}
          >
            <span>{locale === "fa" ? "نسخه سامانه" : "Platform Version"}</span>
            <span className="font-mono font-bold">v{APP_VERSION}</span>
          </Link>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header
          className="h-14 px-3 sm:px-4 lg:hidden flex items-center justify-between gap-2 border-b bi-surface sticky top-0 z-20"
          style={{ borderColor: "var(--bi-border)" }}
        >
          <button
            onClick={() => setSidebarOpen(true)}
            aria-label={locale === "fa" ? "منو" : "Open menu"}
            className="p-2 rounded-lg border min-w-[36px] min-h-[36px] flex items-center justify-center"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Menu className="w-4 h-4" />
          </button>
          <span className="font-bold text-sm truncate">{t("brand")}</span>
          <button
            onClick={() => setLocale(locale === "en" ? "fa" : "en")}
            className="px-2.5 py-1.5 rounded-lg border text-xs font-semibold shrink-0"
            style={{ borderColor: "var(--bi-border)" }}
          >
            {locale === "en" ? "فارسی" : "EN"}
          </button>
        </header>
        <main className="flex-1 min-w-0 p-3 sm:p-4 lg:p-6">
          {authStatus?.environment === "vercel-preview-demo" && (
            <div
              className="mb-3 sm:mb-4 px-3 py-2 rounded-lg border text-[11px] sm:text-xs flex flex-wrap items-center justify-between gap-2"
              style={{ borderColor: "var(--bi-border)", background: "rgba(37, 99, 235, 0.08)", color: "var(--bi-text)" }}
            >
              {locale === "fa" ? (
                <>
                  <span>
                    <strong>پیش‌نمایش ابری (داده نمونه):</strong> انبار داده تعاملی با RLS، دریل‌داون، تبدیل نمودار و SQL فعال است.
                  </span>
                  <span className="text-[10px]" style={{ color: "var(--bi-muted)" }}>
                    برای ذخیره‌سازی دائمی <code>BACKEND_INTERNAL_URL</code> را متصل کنید
                  </span>
                </>
              ) : (
                <>
                  <span>
                    <strong>Vercel UI Preview (Demo Data):</strong> Interactive sample warehouse loaded (RLS, Drill-Down, Charts &amp; SQL Explorer active).
                  </span>
                  <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                    Connect <code>BACKEND_INTERNAL_URL</code> for persistent Neon/FastAPI storage
                  </span>
                </>
              )}
            </div>
          )}
          <ErrorBoundary locale={locale}>
            {children}
          </ErrorBoundary>
        </main>
      </div>

      {/* Axis 9: Session Idle Expiry Countdown Modal */}
      {sessionWarningActive && sessionRemainingSec !== null && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[120] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4"
        >
          <div className="bi-card max-w-sm w-full p-5 space-y-4 border border-amber-500/40 shadow-2xl">
            <div className="flex items-center gap-2.5 text-amber-500">
              <ShieldAlert className="w-5 h-5 shrink-0" />
              <h3 className="text-sm font-bold">
                {locale === "fa" ? "هشدار پایان مهلت نشست" : "Session Expiring Soon"}
              </h3>
            </div>
            <p className="text-xs leading-relaxed" style={{ color: "var(--bi-muted)" }}>
              {locale === "fa"
                ? "به دلیل عدم فعالیت، نشست کاری شما تا چند لحظه دیگر به‌صورت خودکار بسته می‌شود:"
                : "Your session is about to expire due to inactivity:"}
            </p>
            <div className="text-center py-2 rounded-lg bg-amber-500/10 font-mono text-2xl font-bold text-amber-600 dark:text-amber-300">
              {String(Math.floor(sessionRemainingSec / 60)).padStart(2, "0")}:
              {String(sessionRemainingSec % 60).padStart(2, "0")}
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={logout}
                className="px-3 py-2 rounded-lg border text-xs font-semibold hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {locale === "fa" ? "خروج" : "Sign Out"}
              </button>
              {sessionAllowExtend && (
                <button
                  type="button"
                  onClick={extendSession}
                  className="px-4 py-2 rounded-lg text-xs font-semibold text-white hover:opacity-90"
                  style={{ background: "var(--bi-primary)" }}
                >
                  {locale === "fa" ? "تمدید نشست" : "Stay Signed In"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
