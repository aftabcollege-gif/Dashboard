"use client";

import React, { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, BookOpen, CheckCircle2, HelpCircle, MousePointerClick, Play, X } from "lucide-react";
import { useBi } from "@/lib/context";
import { ResolvedElementHelp, resolveElementHelp, resolvePageHelp } from "@/lib/helpCatalog";

export default function InteractiveHelpOverlay() {
  const { helpMode, setHelpMode, locale } = useBi();
  const isFa = locale === "fa";
  const pathname = usePathname();
  const router = useRouter();

  const [activeHelp, setActiveHelp] = useState<ResolvedElementHelp | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const lastClickedElRef = useRef<HTMLElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const bannerRef = useRef<HTMLDivElement | null>(null);

  // Automatically show page overview whenever helpMode is turned ON or user enters a new page/route
  useEffect(() => {
    if (!helpMode) {
      setPanelOpen(false);
      setActiveHelp(null);
      if (lastClickedElRef.current) {
        lastClickedElRef.current.classList.remove("bi-help-highlight");
        lastClickedElRef.current = null;
      }
      return;
    }

    const pageEntry = resolvePageHelp(pathname);
    setActiveHelp({
      entry: {
        titleFa: pageEntry.titleFa,
        titleEn: pageEntry.titleEn,
        summaryFa: pageEntry.purposeFa,
        summaryEn: pageEntry.purposeEn,
        stepsFa: pageEntry.howToUseFa,
        stepsEn: pageEntry.howToUseEn,
      },
      elementLabel: isFa ? pageEntry.titleFa : pageEntry.titleEn,
      tagHint: "page",
    });
    setPanelOpen(true);
  }, [helpMode, pathname, isFa]);

  // Global capture listener when Help Mode is active:
  // Explains ANY clicked button, form control, menu link, card, or table without executing unintended mutations
  useEffect(() => {
    if (!helpMode || typeof document === "undefined") return;

    const handleCaptureClick = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null;
      if (!target) return;

      // Allow normal clicks inside the Help Overlay itself and on the global Help Toggle button
      if (
        panelRef.current?.contains(target) ||
        bannerRef.current?.contains(target) ||
        target.closest("[data-help-exempt='true']")
      ) {
        return;
      }

      ev.preventDefault();
      ev.stopPropagation();

      if (lastClickedElRef.current) {
        lastClickedElRef.current.classList.remove("bi-help-highlight");
      }

      const highlightTarget =
        (target.closest("[data-help-key], button, a, input, select, textarea, [role='button'], [role='tab'], th, .bi-card") as HTMLElement | null) ||
        target;
      highlightTarget.classList.add("bi-help-highlight");
      lastClickedElRef.current = highlightTarget;

      const resolved = resolveElementHelp(target, pathname, locale);
      setActiveHelp(resolved);
      setPanelOpen(true);
    };

    document.addEventListener("click", handleCaptureClick, true);
    return () => {
      document.removeEventListener("click", handleCaptureClick, true);
    };
  }, [helpMode, pathname, locale]);

  if (!helpMode) return null;

  const triggerActualElement = () => {
    const el = lastClickedElRef.current;
    if (activeHelp?.targetHref) {
      setPanelOpen(false);
      router.push(activeHelp.targetHref);
      return;
    }
    if (!el) return;
    // Temporarily allow click without disabling helpMode permanently
    el.setAttribute("data-help-exempt", "true");
    el.click();
    setTimeout(() => {
      el.removeAttribute("data-help-exempt");
    }, 50);
  };

  const entry = activeHelp?.entry;
  const steps = isFa ? entry?.stepsFa : entry?.stepsEn;

  return (
    <>
      <style>{`
        .bi-help-highlight {
          outline: 2.5px solid #f59e0b !important;
          outline-offset: 2px !important;
          box-shadow: 0 0 0 4px rgba(245, 158, 11, 0.22) !important;
          transition: box-shadow 0.2s ease;
        }
      `}</style>

      {/* Top Interactive Help Mode Active Banner */}
      <div
        ref={bannerRef}
        data-help-exempt="true"
        className="fixed bottom-4 start-4 z-[115] max-w-md rounded-2xl border border-amber-500/50 shadow-2xl px-3.5 py-2.5 flex items-center gap-2.5 text-xs"
        style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}
      >
        <span className="w-7 h-7 rounded-xl bg-amber-500/20 text-amber-500 flex items-center justify-center shrink-0 animate-pulse">
          <HelpCircle className="w-4 h-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="font-bold text-amber-600 dark:text-amber-400">
            {isFa ? "حالت راهنمای تعاملی فعال است" : "Interactive Help Mode Active"}
          </div>
          <div className="text-[11px] truncate" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "روی هر دکمه، فرم، منو یا جدول کلیک کنید تا توضیح کار با آن نمایش داده شود"
              : "Click any button, form field, menu, or chart to view guidance"}
          </div>
        </div>
        <button
          type="button"
          onClick={() => {
            const p = resolvePageHelp(pathname);
            setActiveHelp({
              entry: {
                titleFa: p.titleFa,
                titleEn: p.titleEn,
                summaryFa: p.purposeFa,
                summaryEn: p.purposeEn,
                stepsFa: p.howToUseFa,
                stepsEn: p.howToUseEn,
              },
              elementLabel: isFa ? p.titleFa : p.titleEn,
              tagHint: "page",
            });
            setPanelOpen(true);
          }}
          className="px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold hover:opacity-80 shrink-0"
          style={{ borderColor: "var(--bi-border)" }}
        >
          {isFa ? "توضیح این صفحه" : "Page Info"}
        </button>
        <button
          type="button"
          onClick={() => setHelpMode(false)}
          className="px-2.5 py-1.5 rounded-lg bg-amber-500 text-white text-[11px] font-bold hover:bg-amber-600 shrink-0"
        >
          {isFa ? "بستن راهنما" : "Exit Help"}
        </button>
      </div>

      {/* Contextual Help Explanation Card / Modal */}
      {panelOpen && entry && (
        <div
          ref={panelRef}
          data-help-exempt="true"
          role="dialog"
          aria-label={isFa ? "پنجره راهنمای تعاملی" : "Interactive Help Panel"}
          className="fixed top-16 end-4 z-[125] w-[calc(100vw-2rem)] sm:w-[420px] bi-card p-5 space-y-3.5 border-2 border-amber-500/60 shadow-2xl"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-start gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-xl bg-amber-500/15 text-amber-500 flex items-center justify-center shrink-0 mt-0.5">
                {activeHelp?.tagHint === "page" ? (
                  <BookOpen className="w-4 h-4" />
                ) : (
                  <MousePointerClick className="w-4 h-4" />
                )}
              </div>
              <div className="min-w-0">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-amber-600 dark:text-amber-400">
                  {activeHelp?.tagHint === "page"
                    ? isFa
                      ? "راهنمای صفحه فعلی"
                      : "Current Page Guide"
                    : isFa
                    ? "توضیح بخش انتخاب‌شده"
                    : "Selected Element Guide"}
                </div>
                <h3 className="text-sm font-bold leading-snug">
                  {isFa ? entry.titleFa : entry.titleEn}
                </h3>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setPanelOpen(false)}
              className="p-1.5 rounded-lg hover:bg-slate-500/10 shrink-0"
              aria-label={isFa ? "بستن پنجره توضیح" : "Close card"}
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <p className="text-xs leading-relaxed" style={{ color: "var(--bi-text)" }}>
            {isFa ? entry.summaryFa : entry.summaryEn}
          </p>

          {steps && steps.length > 0 && (
            <div
              className="p-3 rounded-xl border space-y-1.5 text-[11px]"
              style={{ borderColor: "var(--bi-border)", background: "rgba(245, 158, 11, 0.06)" }}
            >
              <div className="font-bold text-amber-700 dark:text-amber-300">
                {isFa ? "مراحل کار با این بخش:" : "How to use:"}
              </div>
              <ul className="space-y-1">
                {steps.map((st, idx) => (
                  <li key={idx} className="flex items-start gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                    <span>{st}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t" style={{ borderColor: "var(--bi-border)" }}>
            <div className="flex items-center gap-1.5">
              {activeHelp?.targetHref && (
                <button
                  type="button"
                  onClick={triggerActualElement}
                  className="px-3 py-1.5 rounded-lg text-[11px] font-semibold text-white flex items-center gap-1"
                  style={{ background: "var(--bi-primary)" }}
                >
                  {isFa ? <ArrowLeft className="w-3 h-3" /> : <ArrowRight className="w-3 h-3" />}
                  {isFa ? "باز کردن این صفحه" : "Open Page"}
                </button>
              )}
              {!activeHelp?.targetHref && activeHelp?.tagHint !== "page" && lastClickedElRef.current && (
                <button
                  type="button"
                  onClick={triggerActualElement}
                  className="px-3 py-1.5 rounded-lg border text-[11px] font-semibold flex items-center gap-1 hover:opacity-80"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <Play className="w-3 h-3" />
                  {isFa ? "اجرای این دکمه" : "Run Element"}
                </button>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setPanelOpen(false)}
                className="px-3 py-1.5 rounded-lg border text-[11px] font-semibold hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {isFa ? "متوجه شدم (ادامه کاوش)" : "Got it"}
              </button>
              <button
                type="button"
                onClick={() => setHelpMode(false)}
                className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-amber-600 dark:text-amber-400 hover:underline"
              >
                {isFa ? "خاموش کردن راهنما" : "Exit Help"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
