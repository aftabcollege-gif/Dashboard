"use client";

import React, { useEffect } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    try {
      fetch("/api/v1/monitoring/client-errors", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source: "frontend",
          severity: "error",
          error_code: "GLOBAL_BOUNDARY_ERROR",
          message: String(error?.message || "Global layout error").slice(0, 500),
          route: typeof window !== "undefined" ? window.location.pathname : "",
          stack_preview: String(error?.stack || "").slice(0, 1500),
        }),
      }).catch(() => {});
    } catch {
      // ignore
    }
  }, [error]);

  return (
    <html lang="fa" dir="rtl">
      <body className="min-h-screen flex items-center justify-center p-6 bg-slate-100 text-slate-900">
        <div className="max-w-md w-full bg-white rounded-2xl shadow-xl border border-red-200 p-6 text-center space-y-4">
          <div className="w-12 h-12 rounded-full bg-red-100 text-red-600 flex items-center justify-center mx-auto">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <h2 className="text-base font-bold">خطای کلی در اجرای سامانه</h2>
          <p className="text-xs text-slate-500 leading-relaxed">
            در پوسته اصلی برنامه خطایی رخ داد. لطفاً صفحه را بازآوری کنید یا مجدداً تلاش نمایید.
          </p>
          <div className="flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={reset}
              className="px-4 py-2 rounded-lg text-xs font-semibold text-white bg-blue-600 inline-flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              تلاش مجدد
            </button>
            <button
              type="button"
              onClick={() => window.location.assign("/")}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold"
            >
              بازگشت به خانه
            </button>
          </div>
        </div>
      </body>
    </html>
  );
}
