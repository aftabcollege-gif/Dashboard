"use client";

import React, { useEffect } from "react";
import { useRouter } from "next/navigation";
import AppShell from "@/components/layout/AppShell";
import { useBi } from "@/lib/context";
import { hasPermission } from "@/lib/permissions";

export default function PerformanceEvaluationRootPage() {
  const { user, loadingAuth } = useBi();
  const router = useRouter();

  useEffect(() => {
    if (loadingAuth || !user) return;
    if (hasPermission(user, "perf_eval", "view_executive")) {
      router.replace("/performance-evaluation/executive");
    } else if (hasPermission(user, "perf_eval", "view_deputy") || hasPermission(user, "perf_eval", "view_org")) {
      router.replace("/performance-evaluation/deputy");
    } else if (hasPermission(user, "perf_eval", "view_office")) {
      router.replace("/performance-evaluation/office");
    } else if (hasPermission(user, "perf_eval", "view_self")) {
      router.replace("/performance-evaluation/individual");
    } else {
      router.replace("/dashboards");
    }
  }, [loadingAuth, user, router]);

  return (
    <AppShell>
      <div className="min-h-[300px] flex items-center justify-center text-xs" style={{ color: "var(--bi-muted)" }}>
        در حال هدایت به نمای ارزیابی عملکرد مجاز شما...
      </div>
    </AppShell>
  );
}
