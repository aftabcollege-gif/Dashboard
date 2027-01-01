"use client";

import React from "react";
import Link from "next/link";
import { ShieldOff, ArrowLeft, ArrowRight } from "lucide-react";
import { useBi } from "@/lib/context";
import { hasAnyPermission, hasPermission } from "@/lib/permissions";

interface PermissionGuardProps {
  resourceType?: string;
  action?: string;
  anyOf?: Array<[string, string?]>;
  fallbackPath?: string;
  children: React.ReactNode;
}

export default function PermissionGuard({
  resourceType,
  action = "view",
  anyOf,
  fallbackPath = "/dashboards",
  children,
}: PermissionGuardProps) {
  const { user, loadingAuth, locale } = useBi();
  const isFa = locale === "fa";

  if (loadingAuth) {
    return (
      <div className="min-h-[260px] flex items-center justify-center text-xs" style={{ color: "var(--bi-muted)" }}>
        {isFa ? "در حال بررسی مجوزهای دسترسی..." : "Checking access permissions..."}
      </div>
    );
  }

  let allowed = true;
  if (anyOf && anyOf.length > 0) {
    allowed = hasAnyPermission(user, anyOf);
  } else if (resourceType) {
    allowed = hasPermission(user, resourceType, action);
  }

  if (allowed) {
    return <>{children}</>;
  }

  return (
    <div className="min-h-[360px] flex items-center justify-center p-6">
      <div className="bi-card max-w-md w-full p-6 text-center space-y-4 border border-amber-500/30">
        <div className="w-12 h-12 rounded-full bg-amber-500/15 text-amber-500 flex items-center justify-center mx-auto">
          <ShieldOff className="w-6 h-6" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-base font-bold">
            {isFa ? "عدم دسترسی به این بخش (۴۰۳)" : "Access Restricted (403)"}
          </h2>
          <p className="text-xs leading-relaxed" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "حساب کاربری شما مجوز مشاهده یا کار با این ماژول را ندارد. در صورت نیاز با مدیر سیستم یا امنیت تماس بگیرید."
              : "Your current role does not have permission to access this module. Contact your administrator if access is required."}
          </p>
        </div>
        <div className="flex items-center justify-center gap-2 pt-1">
          <Link
            href={fallbackPath}
            className="px-4 py-2 rounded-lg text-xs font-semibold text-white inline-flex items-center gap-1.5"
            style={{ background: "var(--bi-primary)" }}
          >
            {isFa ? <ArrowRight className="w-3.5 h-3.5" /> : <ArrowLeft className="w-3.5 h-3.5" />}
            {isFa ? "بازگشت به داشبوردها" : "Back to Dashboards"}
          </Link>
        </div>
      </div>
    </div>
  );
}
