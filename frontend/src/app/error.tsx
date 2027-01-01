"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { AlertTriangle, RotateCcw, Home } from "lucide-react";
import { reportClientError } from "@/lib/api";

export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    reportClientError({
      message: error?.message || "Unhandled Next.js route error",
      stack_preview: error?.stack || "",
      route: typeof window !== "undefined" ? window.location.pathname : "",
      error_code: "ROUTE_ERROR",
      metadata: { digest: error?.digest },
    });
  }, [error]);

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="bi-card max-w-md w-full p-6 text-center space-y-4 border border-red-500/30">
        <div className="w-12 h-12 rounded-full bg-red-500/15 text-red-500 flex items-center justify-center mx-auto">
          <AlertTriangle className="w-6 h-6" />
        </div>
        <h2 className="text-base font-bold">خطا در بارگذاری این صفحه</h2>
        <p className="text-xs leading-relaxed" style={{ color: "var(--bi-muted)" }}>
          هنگام اجرای این مسیر خطای غیرمنتظره‌ای رخ داد. خطا جهت بررسی مدیر سیستم ثبت شد.
        </p>
        {error?.digest && (
          <div className="text-[11px] font-mono px-2.5 py-1 rounded bg-slate-500/10 inline-block">
            Ref: {error.digest}
          </div>
        )}
        <div className="flex items-center justify-center gap-2 pt-2">
          <button
            type="button"
            onClick={reset}
            className="px-4 py-2 rounded-lg text-xs font-semibold text-white inline-flex items-center gap-1.5"
            style={{ background: "var(--bi-primary)" }}
          >
            <RotateCcw className="w-3.5 h-3.5" />
            تلاش مجدد
          </button>
          <Link
            href="/"
            className="px-4 py-2 rounded-lg border text-xs font-semibold inline-flex items-center gap-1.5"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Home className="w-3.5 h-3.5" />
            صفحه اصلی
          </Link>
        </div>
      </div>
    </div>
  );
}
