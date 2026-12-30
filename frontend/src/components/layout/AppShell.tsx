"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Award,
  BarChart3,
  Building2,
  ChevronDown,
  ChevronsUpDown,
  ClipboardList,
  Database,
  FileCheck2,
  FileSpreadsheet,
  FolderKanban,
  GitBranch,
  GitCompare,
  HelpCircle,
  Home,
  Languages,
  Layers,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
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
import InteractiveHelpOverlay from "@/components/common/InteractiveHelpOverlay";
import { isDemoPreviewMode, mergeDemoDashboardList } from "@/lib/demoStore";
import { useBi } from "@/lib/context";
import {
  canAccessRoute,
  getDefaultLandingRoute,
  hasAnyPermission,
  hasPermission,
  isDashboardOnlyViewer,
} from "@/lib/permissions";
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
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("staff_user"); setPassword("Staff!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                staff_user (عملکرد فردی: علی رضایی)
              </button>
              <button type="button" onClick={() => { setAuthMode("local"); setUsername("dash_viewer"); setPassword("Viewer!2026"); }} className="text-start px-2.5 py-1.5 rounded border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
                dash_viewer (فقط مشاهده داشبوردهای مجاز)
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
    helpMode,
    toggleHelpMode,
    dataRevision,
  } = useBi();
  const pathname = usePathname();
  const router = useRouter();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [perfMenuOpen, setPerfMenuOpen] = useState<boolean>(true);
  const [dashListOpen, setDashListOpen] = useState<boolean>(true);
  const [allowedDashboards, setAllowedDashboards] = useState<Array<{ id: string; title: string }>>([]);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({
    overview: true,
    process: true,
    data: true,
    security: true,
  });

  const desktopCollapsed = Boolean(preferences.sidebar_collapsed);
  const isFa = locale === "fa";

  // Persist & load accordion state cleanly on client
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const saved = localStorage.getItem("bi_sidebar_accordions");
      if (saved) {
        setOpenGroups((prev) => ({ ...prev, ...JSON.parse(saved) }));
      }
    } catch {
      // ignore
    }
  }, []);

  const toggleGroup = (key: string) => {
    setOpenGroups((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      if (typeof window !== "undefined") {
        localStorage.setItem("bi_sidebar_accordions", JSON.stringify(next));
      }
      return next;
    });
  };

  const toggleAllGroups = (expand: boolean) => {
    const next = { overview: expand, process: expand, data: expand, security: expand };
    setOpenGroups(next);
    setPerfMenuOpen(expand);
    setDashListOpen(expand);
    if (typeof window !== "undefined") {
      localStorage.setItem("bi_sidebar_accordions", JSON.stringify(next));
    }
  };

  const canViewDash = Boolean(user && hasPermission(user, "dashboard", "view"));
  const dashboardViewerOnly = useMemo(() => isDashboardOnlyViewer(user), [user]);
  const routeAllowed = useMemo(() => canAccessRoute(user, pathname), [user, pathname]);

  // Load authorized dashboards for the collapsible sidebar quick-picker (especially vital for Dashboard-Only Viewers)
  useEffect(() => {
    if (!user || !canViewDash) {
      setAllowedDashboards([]);
      return;
    }
    let alive = true;
    apiFetch<any[]>("/dashboards")
      .then((list) => {
        if (!alive) return;
        const merged =
          authStatus?.environment === "vercel-preview-demo" ? mergeDemoDashboardList(list || []) : list || [];
        setAllowedDashboards(merged.map((d: any) => ({ id: d.id, title: d.title })));
      })
      .catch(() => {
        if (alive) setAllowedDashboards([]);
      });
    return () => {
      alive = false;
    };
  }, [user, canViewDash, authStatus?.environment, dataRevision]);

  // Strict Route Guard: redirect dashboard-only viewers or unauthorized users away from forbidden pages
  useEffect(() => {
    if (loadingAuth || !user) return;
    if (!routeAllowed) {
      router.replace(getDefaultLandingRoute(user));
    }
  }, [loadingAuth, user, routeAllowed, router]);

  if (loadingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm" style={{ color: "var(--bi-muted)" }}>
        {isFa ? "در حال بارگذاری سامانه مدیریت داشبوردهای سازمان..." : "Loading Enterprise Dashboard Platform..."}
      </div>
    );
  }

  if (authStatus?.needs_initial_setup) {
    return <InitialSetupScreen />;
  }

  if (!user) {
    return <LoginScreen />;
  }

  if (!routeAllowed) {
    return (
      <div className="min-h-screen flex items-center justify-center p-6" style={{ background: "var(--bi-bg)", color: "var(--bi-text)" }}>
        <div className="bi-card max-w-md w-full p-6 text-center space-y-3 border border-amber-500/30">
          <Lock className="w-8 h-8 text-amber-500 mx-auto" />
          <div className="text-sm font-bold">
            {isFa ? "در حال انتقال به بخش مجاز شما..." : "Redirecting to your authorized dashboards..."}
          </div>
          <Link
            href={getDefaultLandingRoute(user)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold text-white"
            style={{ background: "var(--bi-primary)" }}
          >
            <FolderKanban className="w-3.5 h-3.5" />
            {isFa ? "مشاهده داشبوردهای مجاز" : "View Authorized Dashboards"}
          </Link>
        </div>
      </div>
    );
  }

  const perfSubItems = dashboardViewerOnly
    ? []
    : [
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

  interface NavItemSpec {
    href: string;
    label: string;
    icon: any;
    children?: NavItemSpec[];
    dashboardsSublist?: Array<{ id: string; title: string }>;
  }

  interface NavGroupSpec {
    key: string;
    label: string;
    items: NavItemSpec[];
  }

  const navGroups: NavGroupSpec[] = dashboardViewerOnly
    ? [
        {
          key: "overview",
          label: isFa ? "داشبوردهای در دسترس شما" : "Authorized Dashboards",
          items: [
            {
              href: "/dashboards",
              label: isFa ? "فهرست داشبوردهای مجاز" : "My Dashboards",
              icon: FolderKanban,
              dashboardsSublist: allowedDashboards,
            },
          ],
        },
      ]
    : [
        {
          key: "overview",
          label: isFa ? "داشبوردها و گزارش‌ها" : "Dashboards & Reports",
          items: [
            { href: "/", label: t("home"), icon: Home },
            ...(canViewDash
              ? [
                  {
                    href: "/dashboards",
                    label: t("dashboards"),
                    icon: FolderKanban,
                    dashboardsSublist: allowedDashboards,
                  },
                ]
              : []),
            ...(hasAnyPermission(user, [["dashboard", "add"], ["dashboard", "edit"]])
              ? [{ href: "/descriptive-builder", label: t("descriptiveBuilder"), icon: Sparkles }]
              : []),
            ...(hasAnyPermission(user, [["export", "view"], ["dashboard", "export"]])
              ? [{ href: "/reports", label: t("reports"), icon: FileSpreadsheet }]
              : []),
          ],
        },
        {
          key: "process",
          label: isFa ? "فرآیندها و ارزیابی عملکرد" : "Processes & Performance",
          items: [
            ...(hasAnyPermission(user, [["process_intel", "design"], ["process_intel", "extract_image"]])
              ? [{ href: "/process-studio", label: t("processStudio"), icon: GitBranch }]
              : []),
            ...(hasPermission(user, "process_intel", "view")
              ? [{ href: "/process-intelligence", label: t("processIntelligence"), icon: Workflow }]
              : []),
            ...(perfSubItems.length > 0
              ? [{ href: "/performance-evaluation", label: t("perfEval"), icon: Award, children: perfSubItems }]
              : []),
          ],
        },
        {
          key: "data",
          label: isFa ? "داده، کوئری و فرم‌ها" : "Data, SQL & Forms",
          items: [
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
            ...(hasAnyPermission(user, [["form", "create"], ["form", "edit"]])
              ? [{ href: "/forms", label: t("formsBuilder"), icon: ClipboardList }]
              : hasAnyPermission(user, [["form", "submit"], ["form", "view"]])
              ? [{ href: "/forms", label: t("dataEntryForms"), icon: ClipboardList }]
              : []),
          ],
        },
        {
          key: "security",
          label: isFa ? "امنیت، پایش و تنظیمات" : "Security, Monitoring & Settings",
          items: [
            ...(hasPermission(user, "security_log", "view")
              ? [{ href: "/security-intel", label: t("securityIntel"), icon: ShieldAlert }]
              : []),
            ...(hasPermission(user, "admin", "view")
              ? [
                  { href: "/admin/security", label: t("security"), icon: ShieldCheck },
                  { href: "/admin/monitoring", label: t("monitoring"), icon: Activity },
                ]
              : []),
            { href: "/settings", label: t("settings"), icon: Palette },
          ],
        },
      ].filter((g) => g.items.length > 0);

  const anyGroupExpanded = Object.values(openGroups).some(Boolean);

  return (
    <div className="min-h-screen flex" style={{ background: "var(--bi-bg)", color: "var(--bi-text)" }}>
      {/* Mobile Sidebar Backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/40 z-30 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar (Collapsible in BOTH Desktop and Mobile) */}
      <aside
        className={`fixed lg:sticky inset-y-0 start-0 h-screen shrink-0 z-40 bi-surface flex flex-col justify-between transition-all duration-200 overflow-hidden ${
          desktopCollapsed ? "lg:w-0 lg:border-0" : "lg:w-64 border-e"
        } ${
          sidebarOpen
            ? "w-64 translate-x-0"
            : isFa
            ? "w-64 translate-x-full lg:translate-x-0"
            : "w-64 -translate-x-full lg:translate-x-0"
        }`}
        style={{ borderColor: "var(--bi-border)" }}
      >
        <div className="min-w-[16rem] flex-1 flex flex-col min-h-0">
          <div className="h-14 px-3.5 flex items-center justify-between gap-2 border-b shrink-0" style={{ borderColor: "var(--bi-border)" }}>
            <Link
              href={dashboardViewerOnly ? "/dashboards" : "/"}
              className="flex items-center gap-2 font-bold text-xs sm:text-sm min-w-0"
            >
              <div
                className="w-8 h-8 rounded-lg flex items-center justify-center text-white shrink-0 shadow-xs"
                style={{ background: "linear-gradient(135deg, var(--bi-primary), var(--bi-secondary, #0ea5e9))" }}
              >
                <BrandIcon className="w-4 h-4" />
              </div>
              <span className="truncate">{t("brand")}</span>
            </Link>
            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                data-help-key="sidebar_collapse"
                onClick={() => updatePreferences({ sidebar_collapsed: true })}
                title={isFa ? "بستن منو برای فضای بیشتر" : "Collapse sidebar"}
                className="hidden lg:inline-flex items-center justify-center p-1.5 rounded-lg border hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {isFa ? <PanelRightClose className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
              </button>
              <button onClick={() => setSidebarOpen(false)} className="lg:hidden p-1.5">
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Accordion expand/collapse all shortcut when multiple groups exist */}
          {navGroups.length > 1 && (
            <div className="px-3 pt-2.5 pb-1 flex items-center justify-between text-[10px]" style={{ color: "var(--bi-muted)" }}>
              <span>{isFa ? "منوهای مجاز" : "Authorized Menus"}</span>
              <button
                type="button"
                data-help-key="sidebar_accordion_group"
                onClick={() => toggleAllGroups(!anyGroupExpanded)}
                className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <ChevronsUpDown className="w-3 h-3" />
                {anyGroupExpanded ? (isFa ? "جمع‌کردن همه" : "Collapse All") : (isFa ? "بازکردن همه" : "Expand All")}
              </button>
            </div>
          )}

          <nav className="p-2.5 space-y-2 overflow-y-auto flex-1">
            {navGroups.map((group) => {
              const isGroupOpen = navGroups.length === 1 ? true : Boolean(openGroups[group.key]);
              return (
                <div key={group.key} className="space-y-1">
                  {navGroups.length > 1 && (
                    <button
                      type="button"
                      data-help-key="sidebar_accordion_group"
                      onClick={() => toggleGroup(group.key)}
                      className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[11px] font-bold hover:bg-slate-500/10 transition"
                      style={{ color: "var(--bi-muted)" }}
                    >
                      <span className="truncate">{group.label}</span>
                      <ChevronDown
                        className={`w-3.5 h-3.5 shrink-0 transition-transform duration-150 ${isGroupOpen ? "rotate-180" : ""}`}
                      />
                    </button>
                  )}

                  {isGroupOpen && (
                    <div className="space-y-0.5">
                      {group.items.map((item) => {
                        const Icon = item.icon;

                        // Performance Evaluation accordion submenu
                        if (item.children && item.children.length > 0) {
                          const groupActive = pathname?.startsWith("/performance-evaluation");
                          return (
                            <div key={item.href} className="space-y-0.5">
                              <button
                                type="button"
                                data-help-key="sidebar_accordion_group"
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
                                  {item.children.map((sub) => {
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

                        // Dashboards item with collapsible list of authorized dashboards
                        if (item.href === "/dashboards" && item.dashboardsSublist && item.dashboardsSublist.length > 0) {
                          const listRouteActive = pathname === "/dashboards";
                          const insideAnyDash = pathname?.startsWith("/dashboards/");
                          return (
                            <div key={item.href} className="space-y-0.5">
                              <div className="flex items-center gap-1">
                                <Link
                                  href="/dashboards"
                                  data-help-key="nav_dashboards"
                                  onClick={() => setSidebarOpen(false)}
                                  className="flex-1 flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition min-w-0"
                                  style={{
                                    background: listRouteActive
                                      ? "var(--bi-primary)"
                                      : insideAnyDash
                                      ? "rgba(37, 99, 235, 0.12)"
                                      : "transparent",
                                    color: listRouteActive
                                      ? "#ffffff"
                                      : insideAnyDash
                                      ? "var(--bi-primary)"
                                      : "var(--bi-text)",
                                  }}
                                >
                                  <Icon className="w-4 h-4 shrink-0" />
                                  <span className="truncate">{item.label}</span>
                                </Link>
                                <button
                                  type="button"
                                  data-help-key="sidebar_accordion_group"
                                  onClick={() => setDashListOpen((p) => !p)}
                                  title={isFa ? "باز/بستن لیست داشبوردها" : "Toggle dashboards list"}
                                  className="p-1.5 rounded-lg hover:bg-slate-500/10 shrink-0"
                                >
                                  <ChevronDown
                                    className={`w-3.5 h-3.5 transition-transform ${dashListOpen ? "rotate-180" : ""}`}
                                  />
                                </button>
                              </div>
                              {(dashListOpen || insideAnyDash) && (
                                <div className="ps-3 space-y-0.5 border-s ms-4" style={{ borderColor: "var(--bi-border)" }}>
                                  {item.dashboardsSublist.map((d) => {
                                    const dHref = `/dashboards/${d.id}`;
                                    const dActive = pathname === dHref;
                                    return (
                                      <Link
                                        key={d.id}
                                        href={dHref}
                                        data-help-key="nav_dashboards"
                                        onClick={() => setSidebarOpen(false)}
                                        className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[11px] font-medium transition"
                                        style={{
                                          background: dActive ? "var(--bi-primary)" : "transparent",
                                          color: dActive ? "#ffffff" : "var(--bi-text)",
                                        }}
                                      >
                                        <LayoutDashboard className="w-3.5 h-3.5 shrink-0 opacity-80" />
                                        <span className="truncate">{d.title}</span>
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
                    </div>
                  )}
                </div>
              );
            })}
          </nav>
        </div>

        <div className="min-w-[16rem] p-3 border-t space-y-2 shrink-0" style={{ borderColor: "var(--bi-border)" }}>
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
            {!dashboardViewerOnly && (
              <button
                onClick={() =>
                  updatePreferences({
                    density: preferences.density === "compact" ? "comfortable" : "compact",
                  })
                }
                title={isFa ? "تغییر تراکم نمایش" : "Toggle compact density"}
                className="py-1.5 px-2 rounded-lg border text-[11px] font-medium hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {preferences.density === "compact" ? (isFa ? "فشرده" : "Compact") : (isFa ? "استاندارد" : "Normal")}
              </button>
            )}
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
            <span>{isFa ? "مهلت عدم فعالیت نشست" : "Idle Session Policy"}</span>
            <span className="font-mono font-semibold">
              {sessionRemainingSec !== null
                ? `${Math.ceil(sessionRemainingSec / 60)}m`
                : `${sessionIdleMinutes}m`}
            </span>
          </div>
          {!dashboardViewerOnly && (
            <Link
              href="/settings#about"
              className="flex items-center justify-between px-2 py-1 rounded text-[10px] opacity-75 hover:opacity-100 transition"
              style={{ color: "var(--bi-muted)" }}
              title={isFa ? "درباره سامانه و یادداشت انتشار" : "About & Release Notes"}
            >
              <span>{isFa ? "نسخه سامانه" : "Platform Version"}</span>
              <span className="font-mono font-bold">v{APP_VERSION}</span>
            </Link>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Persistent Top Utility Bar (Desktop Sidebar Open/Close + Mobile Drawer + Interactive Help Toggle) */}
        <header
          className="h-12 px-3 sm:px-5 flex items-center justify-between gap-2 border-b bi-surface sticky top-0 z-20"
          style={{ borderColor: "var(--bi-border)" }}
        >
          <div className="flex items-center gap-2 min-w-0">
            {/* Mobile Menu Drawer Button */}
            <button
              onClick={() => setSidebarOpen(true)}
              aria-label={isFa ? "منو" : "Open menu"}
              className="lg:hidden p-1.5 rounded-lg border min-w-[34px] min-h-[34px] flex items-center justify-center"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Menu className="w-4 h-4" />
            </button>

            {/* Desktop Expand/Collapse Sidebar Button */}
            <button
              type="button"
              data-help-key="sidebar_collapse"
              onClick={() => updatePreferences({ sidebar_collapsed: !desktopCollapsed })}
              title={
                desktopCollapsed
                  ? isFa
                    ? "باز کردن منوی کناری"
                    : "Open sidebar menu"
                  : isFa
                  ? "بستن منوی کناری (فضای بیشتر داشبورد)"
                  : "Collapse sidebar for wider workspace"
              }
              className="hidden lg:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs font-medium hover:opacity-80 shrink-0"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {desktopCollapsed ? (
                isFa ? <PanelRightOpen className="w-4 h-4 text-blue-500" /> : <PanelLeftOpen className="w-4 h-4 text-blue-500" />
              ) : isFa ? (
                <PanelRightClose className="w-4 h-4" />
              ) : (
                <PanelLeftClose className="w-4 h-4" />
              )}
              <span>{desktopCollapsed ? (isFa ? "نمایش منو" : "Show Menu") : (isFa ? "بستن منو" : "Hide Menu")}</span>
            </button>

            {desktopCollapsed && (
              <Link
                href={dashboardViewerOnly ? "/dashboards" : "/"}
                className="hidden lg:flex items-center gap-2 font-bold text-xs min-w-0"
              >
                <div
                  className="w-6 h-6 rounded-md flex items-center justify-center text-white shrink-0"
                  style={{ background: "linear-gradient(135deg, var(--bi-primary), var(--bi-secondary, #0ea5e9))" }}
                >
                  <BrandIcon className="w-3.5 h-3.5" />
                </div>
                <span className="truncate">{t("brand")}</span>
              </Link>
            )}
            <span className="lg:hidden font-bold text-sm truncate">{t("brand")}</span>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {/* Interactive Help Mode Toggle Button */}
            <button
              type="button"
              data-help-exempt="true"
              data-help-key="help_toggle"
              onClick={toggleHelpMode}
              className={`px-2.5 py-1 rounded-lg border text-xs font-semibold inline-flex items-center gap-1.5 transition ${
                helpMode
                  ? "bg-amber-500 text-white border-amber-500 shadow-sm"
                  : "hover:opacity-80"
              }`}
              style={!helpMode ? { borderColor: "var(--bi-border)" } : undefined}
              title={
                isFa
                  ? "فعال/غیرفعال‌سازی راهنمای تعاملی (کلیک روی هر بخش)"
                  : "Toggle Interactive Help Mode"
              }
            >
              <HelpCircle className="w-3.5 h-3.5 shrink-0" />
              <span>
                {helpMode
                  ? isFa
                    ? "راهنما فعال است"
                    : "Help Active"
                  : isFa
                  ? "راهنما"
                  : "Help"}
              </span>
            </button>

            {desktopCollapsed && (
              <>
                <button
                  onClick={() => updatePreferences({ locale: locale === "en" ? "fa" : "en" })}
                  className="hidden lg:inline-flex px-2 py-1 rounded-lg border text-xs font-medium items-center gap-1 hover:opacity-80"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <Languages className="w-3.5 h-3.5" />
                  {locale === "en" ? "فارسی" : "EN"}
                </button>
                <button
                  onClick={logout}
                  title={t("logout")}
                  className="hidden lg:inline-flex p-1.5 rounded-lg border text-xs text-red-500 hover:bg-red-500/10"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <LogOut className="w-3.5 h-3.5" />
                </button>
              </>
            )}

            <button
              onClick={() => setLocale(locale === "en" ? "fa" : "en")}
              className="lg:hidden px-2 py-1 rounded-lg border text-xs font-semibold shrink-0"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {locale === "en" ? "فارسی" : "EN"}
            </button>
          </div>
        </header>

        <main className="flex-1 min-w-0 p-3 sm:p-4 lg:p-6">
          {authStatus?.environment === "vercel-preview-demo" && !dashboardViewerOnly && (
            <div
              className="mb-3 sm:mb-4 px-3 py-2 rounded-lg border text-[11px] sm:text-xs flex flex-wrap items-center justify-between gap-2"
              style={{ borderColor: "var(--bi-border)", background: "rgba(37, 99, 235, 0.08)", color: "var(--bi-text)" }}
            >
              {isFa ? (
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

      {/* Global Interactive Help Mode Overlay */}
      <InteractiveHelpOverlay />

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
