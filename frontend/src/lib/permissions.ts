export interface EffectivePermEntry {
  resource_type: string;
  resource_id?: string;
  action: string;
  effect: string;
}

export interface EffectivePermissionsShape {
  is_super_admin?: boolean;
  roles?: string[];
  role_permissions?: EffectivePermEntry[];
  resource_permissions?: EffectivePermEntry[];
}

function matchesEntry(
  entry: EffectivePermEntry,
  resourceType: string,
  action: string,
  resourceId: string
): boolean {
  const rtMatch = entry.resource_type === resourceType || entry.resource_type === "*";
  const actMatch = entry.action === action || entry.action === "*";
  const ridMatch =
    !entry.resource_id ||
    entry.resource_id === "*" ||
    resourceId === "*" ||
    entry.resource_id === resourceId;
  return rtMatch && actMatch && ridMatch;
}

export function hasPermission(
  user: any | null | undefined,
  resourceType: string,
  action: string = "view",
  resourceId: string = "*"
): boolean {
  if (!user) return false;
  const ep: EffectivePermissionsShape | undefined = user.effective_permissions;
  if (!ep) return false;
  if (ep.is_super_admin) return true;

  const allEntries: EffectivePermEntry[] = [
    ...(Array.isArray(ep.role_permissions) ? ep.role_permissions : []),
    ...(Array.isArray(ep.resource_permissions) ? ep.resource_permissions : []),
  ];

  // Explicit deny wins
  if (allEntries.some((p) => p.effect === "deny" && matchesEntry(p, resourceType, action, resourceId))) {
    return false;
  }
  return allEntries.some((p) => p.effect === "allow" && matchesEntry(p, resourceType, action, resourceId));
}

export function hasAnyPermission(
  user: any | null | undefined,
  checks: Array<[string, string?]>
): boolean {
  return checks.some(([rt, act]) => hasPermission(user, rt, act || "view"));
}

export function isViewerOnly(user: any | null | undefined): boolean {
  if (!user) return true;
  if (user.effective_permissions?.is_super_admin) return false;
  return !hasAnyPermission(user, [
    ["dashboard", "add"],
    ["dashboard", "edit"],
    ["data_source", "add"],
    ["dataset", "add"],
    ["query", "execute"],
    ["admin", "view"],
  ]);
}

/**
 * Returns true when the user ONLY holds dashboard viewing permissions
 * (e.g. `dashboard_viewer` role or custom role with only dashboard/page/widget/filter view)
 * and has NO access to other modules (data sources, datasets, queries, forms,
 * process intelligence, performance evaluation, security intel, exports, or admin).
 */
export function isDashboardOnlyViewer(user: any | null | undefined): boolean {
  if (!user) return false;
  const ep = user.effective_permissions;
  if (!ep || ep.is_super_admin) return false;

  const canViewAnyDashboard = hasPermission(user, "dashboard", "view");
  if (!canViewAnyDashboard) return false;

  const hasNonViewerCapability = hasAnyPermission(user, [
    ["dashboard", "add"],
    ["dashboard", "edit"],
    ["dashboard", "delete"],
    ["dashboard", "add_widget"],
    ["dashboard", "delete_widget"],
    ["dashboard", "add_page"],
    ["dashboard", "delete_page"],
    ["dashboard", "manage_permissions"],
    ["dashboard", "export"],
    ["dashboard", "share"],
    ["data_source", "view"],
    ["data_source", "add"],
    ["data_source", "edit"],
    ["data_source", "delete"],
    ["dataset", "view"],
    ["dataset", "add"],
    ["dataset", "edit"],
    ["dataset", "delete"],
    ["query", "view"],
    ["query", "add"],
    ["query", "execute"],
    ["process_intel", "view"],
    ["process_intel", "design"],
    ["process_intel", "extract_image"],
    ["security_log", "view"],
    ["security_log", "ingest"],
    ["form", "view"],
    ["form", "create"],
    ["form", "edit"],
    ["form", "submit"],
    ["form", "view_submissions"],
    ["perf_eval", "view_self"],
    ["perf_eval", "view_office"],
    ["perf_eval", "view_deputy"],
    ["perf_eval", "view_org"],
    ["perf_eval", "compare"],
    ["perf_eval", "view_bottlenecks"],
    ["perf_eval", "view_executive"],
    ["perf_eval", "manage_settings"],
    ["perf_eval", "submit_appeal"],
    ["perf_eval", "review_appeal"],
    ["export", "view"],
    ["export", "export_pdf"],
    ["export", "export_excel"],
    ["export", "export_csv"],
    ["admin", "view"],
    ["admin", "manage_users"],
    ["admin", "manage_roles"],
    ["admin", "manage_permissions"],
  ]);

  return !hasNonViewerCapability;
}

export function canAccessRoute(user: any | null | undefined, pathname: string | null | undefined): boolean {
  if (!user || !pathname) return true;
  if (pathname.startsWith("/public/")) return true;
  if (user.effective_permissions?.is_super_admin) return true;

  if (isDashboardOnlyViewer(user)) {
    return pathname === "/dashboards" || pathname.startsWith("/dashboards/");
  }

  if (pathname === "/") {
    return true;
  }
  if (pathname === "/dashboards" || pathname.startsWith("/dashboards/")) {
    return hasPermission(user, "dashboard", "view");
  }
  if (pathname.startsWith("/descriptive-builder")) {
    return hasAnyPermission(user, [["dashboard", "add"], ["dashboard", "edit"]]);
  }
  if (pathname.startsWith("/process-studio")) {
    return hasAnyPermission(user, [["process_intel", "design"], ["process_intel", "extract_image"]]);
  }
  if (pathname.startsWith("/process-intelligence")) {
    return hasPermission(user, "process_intel", "view");
  }
  if (pathname.startsWith("/performance-evaluation/settings")) {
    return hasAnyPermission(user, [
      ["perf_eval", "manage_settings"],
      ["perf_eval", "submit_appeal"],
      ["perf_eval", "review_appeal"],
    ]);
  }
  if (pathname.startsWith("/performance-evaluation/individual")) {
    return hasPermission(user, "perf_eval", "view_self");
  }
  if (pathname.startsWith("/performance-evaluation/office")) {
    return hasAnyPermission(user, [["perf_eval", "view_office"], ["perf_eval", "view_deputy"], ["perf_eval", "view_org"]]);
  }
  if (pathname.startsWith("/performance-evaluation/deputy")) {
    return hasAnyPermission(user, [["perf_eval", "view_deputy"], ["perf_eval", "view_org"]]);
  }
  if (pathname.startsWith("/performance-evaluation/compare")) {
    return hasPermission(user, "perf_eval", "compare");
  }
  if (pathname.startsWith("/performance-evaluation/bottlenecks")) {
    return hasPermission(user, "perf_eval", "view_bottlenecks");
  }
  if (pathname.startsWith("/performance-evaluation/executive")) {
    return hasPermission(user, "perf_eval", "view_executive");
  }
  if (pathname.startsWith("/performance-evaluation")) {
    return hasAnyPermission(user, [
      ["perf_eval", "view_self"],
      ["perf_eval", "view_office"],
      ["perf_eval", "view_deputy"],
      ["perf_eval", "view_org"],
      ["perf_eval", "compare"],
      ["perf_eval", "view_bottlenecks"],
      ["perf_eval", "view_executive"],
      ["perf_eval", "manage_settings"],
    ]);
  }
  if (pathname.startsWith("/forms")) {
    return hasAnyPermission(user, [["form", "create"], ["form", "edit"], ["form", "submit"], ["form", "view"]]);
  }
  if (pathname.startsWith("/security-intel")) {
    return hasPermission(user, "security_log", "view");
  }
  if (pathname.startsWith("/data-sources")) {
    return hasPermission(user, "data_source", "view");
  }
  if (pathname.startsWith("/datasets")) {
    return hasPermission(user, "dataset", "view");
  }
  if (pathname.startsWith("/query-builder")) {
    return hasAnyPermission(user, [["query", "execute"], ["query", "view"]]);
  }
  if (pathname.startsWith("/etl")) {
    return hasAnyPermission(user, [["data_source", "edit"], ["dataset", "add"], ["dataset", "edit"]]);
  }
  if (pathname.startsWith("/reports")) {
    return hasAnyPermission(user, [["export", "view"], ["dashboard", "export"]]);
  }
  if (pathname.startsWith("/admin/")) {
    return hasPermission(user, "admin", "view");
  }
  if (pathname.startsWith("/settings")) {
    return !isDashboardOnlyViewer(user);
  }
  return true;
}

export function getDefaultLandingRoute(user: any | null | undefined): string {
  if (!user) return "/dashboards";
  if (isDashboardOnlyViewer(user)) return "/dashboards";
  if (hasPermission(user, "dashboard", "view")) return "/";
  if (hasAnyPermission(user, [["perf_eval", "view_executive"], ["perf_eval", "view_deputy"], ["perf_eval", "view_office"], ["perf_eval", "view_self"]])) {
    return "/performance-evaluation";
  }
  if (hasPermission(user, "data_source", "view")) return "/data-sources";
  if (hasPermission(user, "dataset", "view")) return "/datasets";
  if (hasAnyPermission(user, [["form", "view"], ["form", "submit"]])) return "/forms";
  return "/dashboards";
}
