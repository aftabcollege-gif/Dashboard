"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, getStoredToken, setStoredToken } from "@/lib/api";
import { isDemoPreviewMode, setDemoPreviewMode } from "@/lib/demoStore";
import { Locale, TRANSLATIONS } from "@/lib/i18n";
import { BiTheme, ThemeTokens } from "@/types/bi";

const DEFAULT_TOKENS: ThemeTokens = {
  primary: "#2563eb",
  secondary: "#0ea5e9",
  background: "#f1f5f9",
  surface: "#ffffff",
  card_bg: "#ffffff",
  text: "#0f172a",
  muted_text: "#64748b",
  border: "#e2e8f0",
  radius: 12,
  shadow: "0 4px 20px rgba(15, 23, 42, 0.06)",
  blur: 0,
  font_family: "Inter, Vazirmatn, sans-serif",
  chart_palette: ["#2563eb", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#ec4899"],
};

export interface AuthStatusInfo {
  needs_initial_setup: boolean;
  demo_mode: boolean;
  setup_token_required: boolean;
  environment?: string;
  ad_domains?: string[];
}

export interface UserWorkspacePreferences {
  locale: Locale;
  theme: "light" | "dark" | "system";
  density: "comfortable" | "compact";
  sidebar_collapsed: boolean;
  default_landing_route: string;
  abbreviate_numbers: boolean;
}

const DEFAULT_PREFERENCES: UserWorkspacePreferences = {
  locale: "fa",
  theme: "light",
  density: "comfortable",
  sidebar_collapsed: false,
  default_landing_route: "/dashboards",
  abbreviate_numbers: false,
};

interface BiContextType {
  user: any | null;
  authStatus: AuthStatusInfo | null;
  loadingAuth: boolean;
  locale: Locale;
  setLocale: (l: Locale) => void;
  t: (key: string) => string;
  themes: BiTheme[];
  activeThemeTokens: ThemeTokens;
  activeThemeMode: "light" | "dark";
  applyThemeTokens: (tokens: ThemeTokens, mode?: "light" | "dark") => void;
  preferences: UserWorkspacePreferences;
  updatePreferences: (patch: Partial<UserWorkspacePreferences>) => Promise<void>;
  refreshUser: () => Promise<void>;
  refreshThemes: () => Promise<void>;
  logout: () => Promise<void>;
  sessionRemainingSec: number | null;
  sessionIdleMinutes: number;
  sessionAllowExtend: boolean;
  sessionWarningActive: boolean;
  sessionExpiredReason: string | null;
  extendSession: () => Promise<void>;
  helpMode: boolean;
  setHelpMode: (enabled: boolean) => void;
  toggleHelpMode: () => void;
  dataRevision: number;
  bumpDataRevision: () => void;
  toast: string | null;
  showToast: (msg: string) => void;
}

const BiContext = createContext<BiContextType | undefined>(undefined);

export function BiProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<any | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatusInfo | null>(null);
  const [loadingAuth, setLoadingAuth] = useState(true);
  const [locale, setLocaleState] = useState<Locale>("en");
  const [themes, setThemes] = useState<BiTheme[]>([]);
  const [activeThemeTokens, setActiveThemeTokens] = useState<ThemeTokens>(DEFAULT_TOKENS);
  const [activeThemeMode, setActiveThemeMode] = useState<"light" | "dark">("light");
  const [preferences, setPreferences] = useState<UserWorkspacePreferences>(DEFAULT_PREFERENCES);
  const [toast, setToast] = useState<string | null>(null);
  const [sessionRemainingSec, setSessionRemainingSec] = useState<number | null>(null);
  const [sessionIdleMinutes, setSessionIdleMinutes] = useState<number>(120);
  const [sessionAllowExtend, setSessionAllowExtend] = useState<boolean>(true);
  const [sessionWarningThresholdSec, setSessionWarningThresholdSec] = useState<number>(300);
  const [sessionExpiredReason, setSessionExpiredReason] = useState<string | null>(null);
  const [helpMode, setHelpMode] = useState<boolean>(false);
  const [dataRevision, setDataRevision] = useState<number>(0);

  const toggleHelpMode = useCallback(() => {
    setHelpMode((prev) => !prev);
  }, []);

  const bumpDataRevision = useCallback(() => {
    setDataRevision((r) => r + 1);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPurged = () => setDataRevision((r) => r + 1);
    window.addEventListener("bi:datasource-purged", onPurged);
    return () => window.removeEventListener("bi:datasource-purged", onPurged);
  }, []);

  const localeRef = useRef<Locale>(locale);
  localeRef.current = locale;
  const activeThemeTokensRef = useRef<ThemeTokens>(activeThemeTokens);
  activeThemeTokensRef.current = activeThemeTokens;
  const preferencesRef = useRef<UserWorkspacePreferences>(preferences);
  preferencesRef.current = preferences;
  const userRef = useRef<any | null>(user);
  userRef.current = user;
  const sessionDeadlineMsRef = useRef<number | null>(null);
  const sessionThresholdRef = useRef<number>(300);
  sessionThresholdRef.current = sessionWarningThresholdSec;

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((curr) => (curr === msg ? null : curr)), 3500);
  }, []);

  const applyDensity = useCallback((d: "comfortable" | "compact") => {
    if (typeof document !== "undefined") {
      document.documentElement.dataset.density = d;
    }
  }, []);

  const applyThemeTokens = useCallback((tokens: ThemeTokens, mode: "light" | "dark" = "light") => {
    setActiveThemeTokens(tokens);
    setActiveThemeMode(mode);
    if (typeof document !== "undefined") {
      const r = document.documentElement.style;
      const isRtl = document.documentElement.dir === "rtl";
      r.setProperty("--bi-primary", tokens.primary);
      r.setProperty("--bi-secondary", tokens.secondary);
      r.setProperty("--bi-bg", tokens.background);
      r.setProperty("--bi-surface", tokens.surface);
      r.setProperty("--bi-card", tokens.card_bg);
      r.setProperty("--bi-text", tokens.text);
      r.setProperty("--bi-muted", tokens.muted_text);
      r.setProperty("--bi-border", tokens.border);
      r.setProperty("--bi-radius", `${tokens.radius}px`);
      r.setProperty("--bi-shadow", tokens.shadow);
      r.setProperty("--bi-blur", `${tokens.blur || 0}px`);
      r.setProperty(
        "--bi-font",
        isRtl ? "Vazirmatn, Inter, sans-serif" : (tokens.font_family || "Inter, Vazirmatn, sans-serif")
      );
    }
  }, []);

  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l);
    if (typeof window !== "undefined") {
      localStorage.setItem("bi_locale", l);
      document.documentElement.dir = l === "fa" ? "rtl" : "ltr";
      document.documentElement.lang = l;
      document.documentElement.style.setProperty(
        "--bi-font",
        l === "fa"
          ? "Vazirmatn, Inter, sans-serif"
          : (activeThemeTokensRef.current.font_family || "Inter, Vazirmatn, sans-serif")
      );
    }
  }, []);

  const updatePreferences = useCallback(
    async (patch: Partial<UserWorkspacePreferences>) => {
      const next = { ...preferencesRef.current, ...patch };
      setPreferences(next);
      if (patch.density) applyDensity(patch.density);
      if (patch.locale) setLocale(patch.locale);
      if (typeof window !== "undefined") {
        localStorage.setItem("bi_user_prefs", JSON.stringify(next));
      }
      if (userRef.current && !isDemoPreviewMode()) {
        try {
          await apiFetch("/preferences", {
            method: "PUT",
            body: JSON.stringify(patch),
          });
        } catch {
          // Non-blocking fallback
        }
      }
    },
    [applyDensity, setLocale]
  );

  const t = useCallback(
    (key: string) => TRANSLATIONS[locale]?.[key] || TRANSLATIONS.en[key] || key,
    [locale]
  );

  const refreshThemes = useCallback(async () => {
    try {
      const ths = await apiFetch<BiTheme[]>("/themes");
      setThemes(ths);
    } catch {
      // ignore if limited role
    }
  }, []);

  const refreshAuthStatus = useCallback(async () => {
    try {
      const st = await apiFetch<AuthStatusInfo>("/auth/status");
      setAuthStatus(st);
      setDemoPreviewMode(st?.environment === "vercel-preview-demo");
      return st;
    } catch {
      return null;
    }
  }, []);

  const refreshUser = useCallback(async () => {
    const status = await refreshAuthStatus();
    if (status?.needs_initial_setup) {
      setStoredToken(null);
      setUser(null);
      setLoadingAuth(false);
      return;
    }
    if (isDemoPreviewMode() && !getStoredToken()) {
      setUser(null);
      setLoadingAuth(false);
      return;
    }
    try {
      const me = await apiFetch("/auth/me");
      setUser(me);
      setSessionExpiredReason(null);
      sessionDeadlineMsRef.current = null;
      setSessionRemainingSec(null);
      await refreshThemes();
      if (!isDemoPreviewMode()) {
        try {
          const prefs = await apiFetch<Partial<UserWorkspacePreferences>>("/preferences");
          const merged = { ...DEFAULT_PREFERENCES, ...prefs };
          setPreferences(merged);
          applyDensity(merged.density);
          if (prefs.locale === "fa" || prefs.locale === "en") {
            setLocale(prefs.locale);
          }
        } catch {
          // fallback cleanly to local prefs
        }
      }
    } catch {
      setStoredToken(null);
      setUser(null);
    } finally {
      setLoadingAuth(false);
    }
  }, [applyDensity, refreshAuthStatus, refreshThemes, setLocale]);

  const extendSession = useCallback(async () => {
    try {
      const res = await apiFetch<{
        remaining_seconds: number;
        warning_threshold_seconds?: number;
        access_token?: string;
      }>("/auth/extend", {
        method: "POST",
      });
      if (res.access_token) {
        setStoredToken(res.access_token);
      }
      const thresh = res.warning_threshold_seconds || sessionThresholdRef.current;
      if (res.warning_threshold_seconds) {
        setSessionWarningThresholdSec(res.warning_threshold_seconds);
      }
      sessionDeadlineMsRef.current = Date.now() + res.remaining_seconds * 1000;
      setSessionRemainingSec(res.remaining_seconds <= thresh ? res.remaining_seconds : null);
      showToast(localeRef.current === "fa" ? "نشست کاربری تمدید شد" : "Session extended");
    } catch {
      setUser(null);
      setStoredToken(null);
    }
  }, [showToast]);

  const logout = useCallback(async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setStoredToken(null);
    setUser(null);
    sessionDeadlineMsRef.current = null;
    setSessionRemainingSec(null);
    await refreshAuthStatus();
  }, [refreshAuthStatus]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onExpired = (ev: Event) => {
      const detail = (ev as CustomEvent)?.detail;
      setStoredToken(null);
      setUser(null);
      sessionDeadlineMsRef.current = null;
      setSessionRemainingSec(null);
      setSessionExpiredReason(
        detail?.reason ||
          (localeRef.current === "fa"
            ? "نشست کاری شما به دلیل عدم فعالیت یا انقضا پایان یافت. لطفاً مجدداً وارد شوید."
            : "Your session has expired. Please sign in again.")
      );
    };
    window.addEventListener("nexusbi:session-expired", onExpired);
    return () => window.removeEventListener("nexusbi:session-expired", onExpired);
  }, []);

  const activeUserId = user?.id || user?.username || "";

  useEffect(() => {
    if (!activeUserId || isDemoPreviewMode()) return;
    let active = true;

    const expireLocally = () => {
      setStoredToken(null);
      setUser(null);
      sessionDeadlineMsRef.current = null;
      setSessionRemainingSec(null);
      setSessionExpiredReason(
        localeRef.current === "fa"
          ? "نشست کاری شما به دلیل عدم فعالیت منقضی شد. لطفاً مجدداً وارد شوید."
          : "Your session expired due to inactivity. Please sign in again."
      );
    };

    const pollSession = async () => {
      try {
        const st = await apiFetch<{
          remaining_seconds: number;
          idle_timeout_minutes?: number;
          warning_threshold_seconds: number;
          allow_session_extend?: boolean;
          allow_extend?: boolean;
          expired?: boolean;
        }>("/auth/session-status", {
          headers: { "X-Session-Check": "passive" },
        });
        if (!active) return;
        if (st.expired || st.remaining_seconds <= 0) {
          expireLocally();
          return;
        }
        if (st.idle_timeout_minutes) {
          setSessionIdleMinutes(st.idle_timeout_minutes);
        }
        if (typeof st.allow_session_extend === "boolean") {
          setSessionAllowExtend(st.allow_session_extend);
        } else if (typeof st.allow_extend === "boolean") {
          setSessionAllowExtend(st.allow_extend);
        }
        const thresh = st.warning_threshold_seconds || sessionThresholdRef.current;
        if (st.warning_threshold_seconds) {
          setSessionWarningThresholdSec(st.warning_threshold_seconds);
        }
        sessionDeadlineMsRef.current = Date.now() + st.remaining_seconds * 1000;
        // Avoid re-rendering the app tree when comfortably outside the warning window
        if (st.remaining_seconds <= thresh) {
          setSessionRemainingSec(st.remaining_seconds);
        } else {
          setSessionRemainingSec((prev) => (prev === null ? null : null));
        }
      } catch {
        // 401 handler triggers nexusbi:session-expired automatically
      }
    };

    pollSession();
    const pollId = setInterval(pollSession, 30_000);
    const tickId = setInterval(() => {
      const deadline = sessionDeadlineMsRef.current;
      if (!deadline) return;
      const rem = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      if (rem <= 0) {
        expireLocally();
        return;
      }
      if (rem <= sessionThresholdRef.current) {
        setSessionRemainingSec(rem);
      } else {
        setSessionRemainingSec((prev) => (prev === null ? null : null));
      }
    }, 1000);

    return () => {
      active = false;
      clearInterval(pollId);
      clearInterval(tickId);
    };
  }, [activeUserId]);

  const sessionWarningActive =
    Boolean(user) &&
    sessionRemainingSec !== null &&
    sessionRemainingSec > 0 &&
    sessionRemainingSec <= sessionWarningThresholdSec;

  useEffect(() => {
    const savedLoc = typeof window !== "undefined" ? (localStorage.getItem("bi_locale") as Locale) : null;
    if (savedLoc === "fa" || savedLoc === "en") {
      setLocale(savedLoc);
    }
    try {
      const rawPrefs = typeof window !== "undefined" ? localStorage.getItem("bi_user_prefs") : null;
      if (rawPrefs) {
        const parsed = JSON.parse(rawPrefs);
        const merged = { ...DEFAULT_PREFERENCES, ...parsed };
        setPreferences(merged);
        applyDensity(merged.density);
      }
    } catch {
      // ignore
    }
    applyThemeTokens(DEFAULT_TOKENS, "light");
    refreshUser();
  }, [applyDensity, applyThemeTokens, refreshUser, setLocale]);

  const contextValue = useMemo<BiContextType>(
    () => ({
      user,
      authStatus,
      loadingAuth,
      locale,
      setLocale,
      t,
      themes,
      activeThemeTokens,
      activeThemeMode,
      applyThemeTokens,
      preferences,
      updatePreferences,
      refreshUser,
      refreshThemes,
      logout,
      sessionRemainingSec,
      sessionIdleMinutes,
      sessionAllowExtend,
      sessionWarningActive,
      sessionExpiredReason,
      extendSession,
      helpMode,
      setHelpMode,
      toggleHelpMode,
      dataRevision,
      bumpDataRevision,
      toast,
      showToast,
    }),
    [
      user,
      authStatus,
      loadingAuth,
      locale,
      setLocale,
      t,
      themes,
      activeThemeTokens,
      activeThemeMode,
      applyThemeTokens,
      preferences,
      updatePreferences,
      refreshUser,
      refreshThemes,
      logout,
      sessionRemainingSec,
      sessionIdleMinutes,
      sessionAllowExtend,
      sessionWarningActive,
      sessionExpiredReason,
      extendSession,
      helpMode,
      toggleHelpMode,
      dataRevision,
      bumpDataRevision,
      toast,
      showToast,
    ]
  );

  return (
    <BiContext.Provider value={contextValue}>
      {children}
      {toast && (
        <div
          className="fixed bottom-4 inset-x-4 sm:inset-x-auto sm:bottom-5 sm:end-5 sm:max-w-sm z-[100] px-4 py-3 rounded-xl text-xs sm:text-sm font-medium shadow-xl border transition-all text-center sm:text-start"
          style={{
            background: "var(--bi-surface)",
            color: "var(--bi-text)",
            borderColor: "var(--bi-primary)",
          }}
        >
          {toast}
        </div>
      )}
    </BiContext.Provider>
  );
}

export function useBi() {
  const ctx = useContext(BiContext);
  if (!ctx) throw new Error("useBi must be used inside BiProvider");
  return ctx;
}
