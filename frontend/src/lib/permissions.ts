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
