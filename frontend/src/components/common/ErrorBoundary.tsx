"use client";

import React from "react";
import { AlertTriangle, Home, RotateCcw } from "lucide-react";
import { reportClientError } from "@/lib/api";

interface Props {
  children: React.ReactNode;
  compact?: boolean;
  locale?: "fa" | "en";
  title?: string;
  onRetry?: () => void;
}

interface State {
  hasError: boolean;
  errorMsg: string;
  errorRef: string;
}

export class ErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, errorMsg: "", errorRef: "" };
  }

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      errorMsg: error?.message || "",
      errorRef: `ui_${Math.random().toString(36).slice(2, 10)}`,
    };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    if (process.env.NODE_ENV !== "production") {
      console.error("NexusBI Boundary caught error:", error, info.componentStack);
    }
    reportClientError({
      message: error?.message || "React ErrorBoundary caught exception",
      severity: this.props.compact ? "warning" : "error",
      error_code: "REACT_BOUNDARY_ERROR",
      stack_preview: info?.componentStack || error?.stack || "",
      metadata: { title: this.props.title, compact: Boolean(this.props.compact) },
    });
  }

  handleReset = () => {
    this.setState({ hasError: false, errorMsg: "", errorRef: "" });
    this.props.onRetry?.();
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }
    const isFa = (this.props.locale ?? "fa") === "fa";
    if (this.props.compact) {
      return (
        <div className="h-full min-h-[120px] flex flex-col items-center justify-center gap-2 p-4 text-center rounded-lg border border-red-500/30 bg-red-500/5">
          <AlertTriangle className="w-5 h-5 text-red-500" />
          <div className="text-xs font-semibold">
            {this.props.title || (isFa ? "خطا در رندر این بخش" : "Failed to render component")}
          </div>
          <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "نمایش این ویجت موقتاً متوقف شد. بقیه سامانه بدون اختلال فعال است."
              : "This widget encountered an error while other views remain active."}
          </p>
          <button
            type="button"
            onClick={this.handleReset}
            className="px-3 py-1 rounded-lg border text-xs font-semibold flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <RotateCcw className="w-3.5 h-3.5" />
            {isFa ? "تلاش مجدد" : "Retry"}
          </button>
        </div>
      );
    }

    return (
      <div className="min-h-[320px] flex items-center justify-center p-6">
        <div className="bi-card max-w-md w-full p-6 text-center space-y-3 border border-red-500/30">
          <div className="w-11 h-11 rounded-full bg-red-500/15 text-red-500 flex items-center justify-center mx-auto">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <h2 className="text-base font-bold">
            {isFa ? "خطای غیرمنتظره در نمایش صفحه" : "Unexpected View Error"}
          </h2>
          <p className="text-xs leading-relaxed" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "در بارگذاری یا رندر این بخش خطایی رخ داد. جزئیات در مرکز خطاهای سیستم ثبت شد."
              : "Something went wrong while rendering this view. Details were logged to System Errors."}
          </p>
          {this.state.errorRef && (
            <div className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-500/10 inline-block">
              Ref: {this.state.errorRef}
            </div>
          )}
          <div className="flex items-center justify-center gap-2 pt-2">
            <button
              type="button"
              onClick={this.handleReset}
              className="px-4 py-2 rounded-lg text-xs font-semibold text-white flex items-center gap-1.5"
              style={{ background: "var(--bi-primary)" }}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {isFa ? "تلاش مجدد" : "Retry"}
            </button>
            <button
              type="button"
              onClick={() => typeof window !== "undefined" && window.location.assign("/")}
              className="px-4 py-2 rounded-lg border text-xs font-semibold flex items-center gap-1.5"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Home className="w-3.5 h-3.5" />
              {isFa ? "خانه" : "Home"}
            </button>
          </div>
        </div>
      </div>
    );
  }
}

export default ErrorBoundary;
