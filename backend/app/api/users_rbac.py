from datetime import datetime
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.api.deps import enforce_permission, get_client_ip, get_current_user
from app.config import settings
from app.core.audit import record_audit
from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.core.security import encrypt_secret, hash_password, validate_password_strength
from app.core.session_policy import get_effective_session_policy, upsert_org_session_policy
from app.core.tenant import (
    get_dashboard_for_org,
    get_dataset_for_org,
    get_group_for_org,
    get_role_for_org,
    get_user_for_org,
    get_widget_for_org,
)
from app.database import get_db
from app.engines.ad_ldap import ActiveDirectoryEngine, get_mock_directory
from app.engines.scheduler import sync_scheduler_jobs
from app.models.dashboard import Dashboard, Widget, Workspace
from app.models.identity import (
    AccessPolicy,
    DirectoryConnection,
    DirectorySyncJob,
    Group,
    GroupMember,
    GroupRole,
    Permission,
    ResourcePermission,
    Role,
    RolePermission,
    User,
    UserProfile,
    UserRole,
    UserSession,
)

router = APIRouter(prefix="/rbac", tags=["Users, RBAC, AD & Security Policies"])


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    full_name: str = ""
    department: Optional[str] = None
    org_unit: Optional[str] = None
    region: Optional[str] = None
    job_title: Optional[str] = None
    role_ids: list[str] = []
    group_ids: list[str] = []
    expires_at: Optional[datetime] = None
    reason: Optional[str] = None


class UserUpdate(BaseModel):
    email: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    org_unit: Optional[str] = None
    region: Optional[str] = None
    job_title: Optional[str] = None
    is_active: Optional[bool] = None
    is_locked: Optional[bool] = None
    expires_at: Optional[datetime] = None
    reset_password: Optional[str] = None
    role_ids: Optional[list[str]] = None
    group_ids: Optional[list[str]] = None
    reason: Optional[str] = None


class RoleCreate(BaseModel):
    name: str
    slug: str
    description: str = ""
    permission_ids: list[str] = []
    reason: Optional[str] = None


class GroupCreate(BaseModel):
    name: str
    description: str = ""
    role_ids: list[str] = []
    member_user_ids: list[str] = []
    reason: Optional[str] = None


class MatrixPermissionSet(BaseModel):
    subject_type: str  # user | group | role
    subject_id: str
    resource_type: str  # dashboard | widget | drill_down | dataset | ...
    resource_id: str
    action: str
    effect: str = "allow"  # allow | deny | remove
    inherit_to_children: bool = False
    cascade_types: list[str] = []
    reason: Optional[str] = None


class MatrixBulkCopy(BaseModel):
    from_subject_type: str
    from_subject_id: str
    to_subject_type: str
    to_subject_id: str
    reason: Optional[str] = None


class AccessPolicyCreate(BaseModel):
    name: str
    policy_type: str  # rls | cls | masking
    dataset_id: Optional[str] = None
    target_type: str = "all"  # user | group | role | all
    target_id: Optional[str] = None
    rule_json: dict[str, Any]
    priority: int = 100
    is_active: bool = True
    reason: Optional[str] = None


class DirectoryCreate(BaseModel):
    name: str
    domain_name: str
    server_url: str
    use_ldaps: bool = False
    base_dn: str
    bind_dn: str
    bind_password: str
    directory_mode: str = "ldap"  # ldap | mock_ad
    sync_policy: str = "on_login"
    selected_groups: list[str] = []


class DirectoryUpdate(BaseModel):
    name: Optional[str] = None
    domain_name: Optional[str] = None
    server_url: Optional[str] = None
    use_ldaps: Optional[bool] = None
    base_dn: Optional[str] = None
    bind_dn: Optional[str] = None
    bind_password: Optional[str] = None
    directory_mode: Optional[str] = None
    sync_policy: Optional[str] = None
    selected_groups: Optional[list[str]] = None
    is_active: Optional[bool] = None


class GroupRoleUpdate(BaseModel):
    role_ids: list[str] = []
    reason: Optional[str] = None


class MockAdMutateUser(BaseModel):
    domain_name: str = "corp.enterprise.local"
    username: str
    enabled: Optional[bool] = None
    display_name: Optional[str] = None
    department: Optional[str] = None
    region: Optional[str] = None
    password: Optional[str] = None
    groups: Optional[list[str]] = None
    create_if_missing: bool = False


def _actor_is_super_admin(db: Session, user: User) -> bool:
    return (
        db.query(Role)
        .join(UserRole, UserRole.role_id == Role.id)
        .filter(UserRole.user_id == user.id, Role.is_super_admin == True)
        .first()
        is not None
    )


def _assert_can_grant_public_override(
    db: Session,
    actor: User,
    *,
    permission_ids: Optional[list[str]] = None,
    resource_type: Optional[str] = None,
    action: Optional[str] = None,
    effect: str = "allow",
) -> None:
    if _actor_is_super_admin(db, actor):
        return
    needs_guard = False
    if permission_ids:
        override_perm = (
            db.query(Permission)
            .filter(
                Permission.id.in_(permission_ids),
                Permission.resource_type == "dashboard",
                Permission.action == "public_restricted_override",
            )
            .first()
        )
        if override_perm is not None:
            needs_guard = True
    if (
        effect == "allow"
        and resource_type in ("dashboard", "*")
        and action in ("public_restricted_override", "*")
    ):
        needs_guard = True
    if needs_guard:
        if not permission_resolver.resolve(db, actor, "dashboard", "*", "public_restricted_override").allowed:
            raise HTTPException(
                status_code=403,
                detail="Only an authorized administrator holding public_restricted_override may grant this permission",
            )


def _validate_org_roles(db: Session, actor: User, role_ids: list[str]) -> list[Role]:
    is_super = _actor_is_super_admin(db, actor)
    out: list[Role] = []
    for rid in role_ids:
        r = get_role_for_org(db, rid, actor.organization_id)
        if r.is_super_admin and not is_super:
            raise HTTPException(status_code=403, detail="Only a super_admin can assign a super_admin role")
        out.append(r)
    return out


def _validate_org_groups(db: Session, actor: User, group_ids: list[str]) -> list[Group]:
    return [get_group_for_org(db, gid, actor.organization_id) for gid in group_ids]


def _revoke_user_sessions(db: Session, user_id: str) -> None:
    db.query(UserSession).filter(UserSession.user_id == user_id, UserSession.is_revoked == False).update(
        {"is_revoked": True}
    )


def _invalidate_org_caches(db: Session, org_id: str) -> None:
    permission_resolver.bump_org_versions(db, org_id)
    cache_manager.invalidate_org(org_id)


def _active_super_admin_ids(db: Session, org_id: str) -> set[str]:
    rows = (
        db.query(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .filter(
            User.organization_id == org_id,
            User.is_active == True,
            User.is_locked == False,
            Role.is_super_admin == True,
        )
        .all()
    )
    return {r[0] for r in rows}


def _active_admin_capable_ids(db: Session, org_id: str) -> set[str]:
    active_users = (
        db.query(User)
        .filter(User.organization_id == org_id, User.is_active == True, User.is_locked == False)
        .all()
    )
    capable: set[str] = set()
    for candidate in active_users:
        if (
            permission_resolver.resolve(db, candidate, "admin", "*", "edit").allowed
            and permission_resolver.resolve(db, candidate, "admin", "*", "view").allowed
        ):
            capable.add(candidate.id)
    return capable


def _guard_last_active_admin_mutation(
    db: Session,
    org_id: str,
    target: User,
    *,
    new_is_active: Optional[bool] = None,
    new_is_locked: Optional[bool] = None,
    new_role_ids: Optional[list[str]] = None,
    deleting: bool = False,
) -> None:
    super_ids = _active_super_admin_ids(db, org_id)
    admin_ids = _active_admin_capable_ids(db, org_id)

    will_be_inactive = deleting or (new_is_active is False) or (new_is_locked is True)
    losing_super = False
    if target.id in super_ids and new_role_ids is not None:
        super_role_ids = {
            r.id for r in db.query(Role).filter(Role.organization_id == org_id, Role.is_super_admin == True).all()
        }
        if not (set(new_role_ids) & super_role_ids):
            losing_super = True

    if target.id in super_ids and (will_be_inactive or losing_super):
        remaining_supers = super_ids - {target.id}
        if not remaining_supers:
            raise HTTPException(
                status_code=400,
                detail="Cannot deactivate, lock, delete, or remove super_admin role from the last active super_admin in the organization.",
            )

    if target.id in admin_ids and will_be_inactive:
        remaining_admins = admin_ids - {target.id}
        if not remaining_admins:
            raise HTTPException(
                status_code=400,
                detail="Cannot deactivate, lock, or delete the last active administrator in the organization.",
            )


# ---------------- USERS ----------------
@router.get("/users")
def list_users(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    users = db.query(User).filter(User.organization_id == user.organization_id).all()
    org_roles = {
        r.id: r
        for r in db.query(Role).filter(Role.organization_id == user.organization_id).all()
    }
    out = []
    for u in users:
        r_ids = [ur.role_id for ur in db.query(UserRole).filter(UserRole.user_id == u.id).all()]
        g_ids = [gm.group_id for gm in db.query(GroupMember).filter(GroupMember.user_id == u.id).all()]
        role_objs = [org_roles[rid] for rid in r_ids if rid in org_roles]
        out.append({
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "auth_source": u.auth_source,
            "is_active": u.is_active,
            "is_locked": u.is_locked,
            "mfa_enabled": u.mfa_enabled,
            "expires_at": u.expires_at,
            "last_login_at": u.last_login_at,
            "full_name": u.profile.full_name if u.profile else "",
            "department": u.profile.department if u.profile else "",
            "region": u.profile.region if u.profile else "",
            "role_ids": r_ids,
            "roles": [r.name for r in role_objs],
            "role_slugs": [r.slug for r in role_objs],
            "group_ids": g_ids,
            "created_at": u.created_at,
        })
    return out


@router.post("/users")
def create_user(
    body: UserCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    validate_password_strength(body.password)

    if db.query(User).filter((User.username == body.username) | (User.email == body.email)).first():
        raise HTTPException(status_code=400, detail="Username or email already exists")

    valid_roles = _validate_org_roles(db, user, body.role_ids)
    valid_groups = _validate_org_groups(db, user, body.group_ids)

    u = User(
        organization_id=user.organization_id,
        username=body.username,
        email=body.email,
        password_hash=hash_password(body.password),
        auth_source="local",
        expires_at=body.expires_at,
    )
    db.add(u)
    db.flush()
    db.add(
        UserProfile(
            user_id=u.id,
            full_name=body.full_name or body.username,
            department=body.department,
            org_unit=body.org_unit or body.department,
            region=body.region,
            job_title=body.job_title,
        )
    )
    for r in valid_roles:
        db.add(UserRole(user_id=u.id, role_id=r.id))
    for g in valid_groups:
        db.add(GroupMember(group_id=g.id, user_id=u.id))

    record_audit(
        db, user.organization_id, "user_created", "user", resource_id=u.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        after_state={"username": u.username, "roles": [r.name for r in valid_roles], "groups": [g.name for g in valid_groups]},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"id": u.id, "username": u.username}


@router.put("/users/{target_user_id}")
def update_user(
    target_user_id: str,
    body: UserUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    target = get_user_for_org(db, target_user_id, user.organization_id)
    if _actor_is_super_admin(db, target) and not _actor_is_super_admin(db, user):
        raise HTTPException(status_code=403, detail="Only a super_admin can modify a super_admin user")
    if target.id == user.id and body.is_active is False:
        raise HTTPException(status_code=400, detail="Cannot deactivate yourself")

    _guard_last_active_admin_mutation(
        db,
        user.organization_id,
        target,
        new_is_active=body.is_active,
        new_is_locked=body.is_locked,
        new_role_ids=body.role_ids,
    )

    valid_roles = _validate_org_roles(db, user, body.role_ids) if body.role_ids is not None else None
    valid_groups = _validate_org_groups(db, user, body.group_ids) if body.group_ids is not None else None

    old_role_names = [
        r.name
        for r in db.query(Role)
        .join(UserRole, UserRole.role_id == Role.id)
        .filter(UserRole.user_id == target.id)
        .all()
    ]
    old_group_names = [
        g.name
        for g in db.query(Group)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .filter(GroupMember.user_id == target.id)
        .all()
    ]
    before = {
        "is_active": target.is_active,
        "is_locked": target.is_locked,
        "email": target.email,
        "roles": old_role_names,
        "groups": old_group_names,
    }
    if body.email is not None:
        target.email = body.email
    if body.is_active is not None:
        target.is_active = body.is_active
    if body.is_locked is not None:
        target.is_locked = body.is_locked
        if not body.is_locked:
            target.failed_login_attempts = 0
            target.locked_until = None
    if body.expires_at is not None:
        target.expires_at = body.expires_at
    if body.reset_password and target.auth_source == "local":
        validate_password_strength(body.reset_password)
        target.password_hash = hash_password(body.reset_password)
        _revoke_user_sessions(db, target.id)
    if target.is_active is False or target.is_locked is True:
        _revoke_user_sessions(db, target.id)

    if target.profile:
        if body.full_name is not None:
            target.profile.full_name = body.full_name
        if body.department is not None:
            target.profile.department = body.department
        if body.org_unit is not None:
            target.profile.org_unit = body.org_unit
        if body.region is not None:
            target.profile.region = body.region
        if body.job_title is not None:
            target.profile.job_title = body.job_title

    if valid_roles is not None:
        db.query(UserRole).filter(UserRole.user_id == target.id).delete()
        for r in valid_roles:
            db.add(UserRole(user_id=target.id, role_id=r.id))
    if valid_groups is not None:
        db.query(GroupMember).filter(GroupMember.user_id == target.id).delete()
        for g in valid_groups:
            db.add(GroupMember(group_id=g.id, user_id=target.id))

    target.permission_version += 1
    new_role_names = [r.name for r in valid_roles] if valid_roles is not None else before["roles"]
    new_group_names = [g.name for g in valid_groups] if valid_groups is not None else before["groups"]
    record_audit(
        db, user.organization_id, "user_updated", "user", resource_id=target.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
        after_state={
            "is_active": target.is_active,
            "is_locked": target.is_locked,
            "email": target.email,
            "roles": new_role_names,
            "groups": new_group_names,
        },
        details={"reason": body.reason, "password_reset": bool(body.reset_password)},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "updated"}


@router.delete("/users/{target_user_id}")
def delete_user(
    target_user_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "delete", ip_address=get_client_ip(request))
    if target_user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    target = get_user_for_org(db, target_user_id, user.organization_id)
    if _actor_is_super_admin(db, target) and not _actor_is_super_admin(db, user):
        raise HTTPException(status_code=403, detail="Only a super_admin can delete a super_admin user")
    _guard_last_active_admin_mutation(db, user.organization_id, target, deleting=True)
    before = {"username": target.username, "email": target.email, "is_active": target.is_active}
    _revoke_user_sessions(db, target.id)
    db.delete(target)
    record_audit(
        db, user.organization_id, "user_deleted", "user", resource_id=target_user_id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "deleted"}


# ---------------- ROLES & GROUPS ----------------
@router.get("/roles")
def list_roles(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    roles = db.query(Role).filter(Role.organization_id == user.organization_id).all()
    all_perms = db.query(Permission).all()
    out = []
    for r in roles:
        rp_ids = [rp.permission_id for rp in db.query(RolePermission).filter(RolePermission.role_id == r.id, RolePermission.effect == "allow").all()]
        out.append({
            "id": r.id, "name": r.name, "slug": r.slug, "description": r.description,
            "is_system": r.is_system, "is_super_admin": r.is_super_admin, "permission_ids": rp_ids
        })
    return {"roles": out, "catalog": [{"id": p.id, "resource_type": p.resource_type, "action": p.action, "description": p.description} for p in all_perms]}


@router.post("/roles")
def create_role(
    body: RoleCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    if body.slug.strip().lower() == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot create a super_admin role")
    if db.query(Role).filter(Role.organization_id == user.organization_id, Role.slug == body.slug).first():
        raise HTTPException(status_code=400, detail="Role slug already exists in organization")
    _assert_can_grant_public_override(db, user, permission_ids=body.permission_ids)
    r = Role(organization_id=user.organization_id, name=body.name, slug=body.slug, description=body.description)
    db.add(r)
    db.flush()
    valid_pids: list[str] = []
    for pid in body.permission_ids:
        if db.query(Permission).filter(Permission.id == pid).first():
            db.add(RolePermission(role_id=r.id, permission_id=pid, effect="allow"))
            valid_pids.append(pid)
    record_audit(
        db, user.organization_id, "role_created", "role", resource_id=r.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        after_state={"name": r.name, "slug": r.slug, "permission_count": len(valid_pids)},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"id": r.id, "name": r.name}


@router.put("/roles/{role_id}")
def update_role(
    role_id: str, body: RoleCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    r = get_role_for_org(db, role_id, user.organization_id)
    if r.is_super_admin and not _actor_is_super_admin(db, user):
        raise HTTPException(status_code=403, detail="Only a super_admin can edit a super_admin role")
    if r.is_super_admin:
        # Super admin role cannot be stripped of super admin status or admin permissions
        raise HTTPException(status_code=400, detail="System super_admin role permissions are immutable")
    _assert_can_grant_public_override(db, user, permission_ids=body.permission_ids)
    old_pids = [
        rp.permission_id
        for rp in db.query(RolePermission).filter(RolePermission.role_id == r.id, RolePermission.effect == "allow").all()
    ]
    before = {"name": r.name, "description": r.description, "permission_count": len(old_pids)}
    r.name = body.name
    r.description = body.description
    db.query(RolePermission).filter(RolePermission.role_id == r.id).delete()
    new_pids: list[str] = []
    for pid in body.permission_ids:
        if db.query(Permission).filter(Permission.id == pid).first():
            db.add(RolePermission(role_id=r.id, permission_id=pid, effect="allow"))
            new_pids.append(pid)
    record_audit(
        db, user.organization_id, "role_updated", "role", resource_id=r.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
        after_state={"name": r.name, "description": r.description, "permission_count": len(new_pids)},
        details={"reason": body.reason, "added": len(set(new_pids) - set(old_pids)), "removed": len(set(old_pids) - set(new_pids))},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "updated"}


@router.post("/roles/{role_id}/clone")
def clone_role(
    role_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    src = get_role_for_org(db, role_id, user.organization_id)
    if src.is_super_admin and not _actor_is_super_admin(db, user):
        raise HTTPException(status_code=403, detail="Only a super_admin can clone a super_admin role")
    nr = Role(
        organization_id=user.organization_id,
        name=f"{src.name} (Copy)",
        slug=f"{src.slug}_copy_{int(datetime.now().timestamp())}",
        description=src.description,
        is_super_admin=False,
    )
    db.add(nr)
    db.flush()
    for rp in db.query(RolePermission).filter(RolePermission.role_id == src.id).all():
        db.add(RolePermission(role_id=nr.id, permission_id=rp.permission_id, effect=rp.effect))
    record_audit(
        db, user.organization_id, "role_cloned", "role", resource_id=nr.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        after_state={"source_role_id": src.id, "name": nr.name},
    )
    db.commit()
    return {"id": nr.id, "name": nr.name}


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "delete", ip_address=get_client_ip(request))
    r = get_role_for_org(db, role_id, user.organization_id)
    if r.is_system or r.is_super_admin:
        raise HTTPException(status_code=400, detail="System built-in roles cannot be deleted")
    assigned_count = db.query(UserRole).filter(UserRole.role_id == r.id).count()
    if assigned_count > 0:
        raise HTTPException(status_code=400, detail="Role is still assigned to users; unassign users before deleting")
    before = {"name": r.name, "slug": r.slug}
    db.delete(r)
    record_audit(
        db, user.organization_id, "role_deleted", "role", resource_id=role_id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "deleted"}


@router.get("/groups")
def list_groups(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    groups = db.query(Group).filter(Group.organization_id == user.organization_id).all()
    out = []
    for g in groups:
        r_ids = [gr.role_id for gr in db.query(GroupRole).filter(GroupRole.group_id == g.id).all()]
        m_ids = [gm.user_id for gm in db.query(GroupMember).filter(GroupMember.group_id == g.id).all()]
        out.append({"id": g.id, "name": g.name, "description": g.description, "source": g.source, "role_ids": r_ids, "member_user_ids": m_ids})
    return out


@router.post("/groups")
def create_group(
    body: GroupCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    valid_roles = _validate_org_roles(db, user, body.role_ids)
    valid_users = [get_user_for_org(db, uid, user.organization_id) for uid in body.member_user_ids]
    g = Group(organization_id=user.organization_id, name=body.name, description=body.description, source="local")
    db.add(g)
    db.flush()
    for r in valid_roles:
        db.add(GroupRole(group_id=g.id, role_id=r.id))
    for u in valid_users:
        db.add(GroupMember(group_id=g.id, user_id=u.id))
    record_audit(
        db, user.organization_id, "group_created", "group", resource_id=g.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        after_state={"name": g.name, "roles": [r.name for r in valid_roles], "members": len(valid_users)},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"id": g.id, "name": g.name}


@router.put("/groups/{group_id}")
def update_group(
    group_id: str, body: GroupCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    g = get_group_for_org(db, group_id, user.organization_id)
    valid_roles = _validate_org_roles(db, user, body.role_ids)
    valid_users = [get_user_for_org(db, uid, user.organization_id) for uid in body.member_user_ids]
    before = {"name": g.name, "description": g.description}
    g.name = body.name
    g.description = body.description
    db.query(GroupRole).filter(GroupRole.group_id == g.id).delete()
    db.query(GroupMember).filter(GroupMember.group_id == g.id).delete()
    for r in valid_roles:
        db.add(GroupRole(group_id=g.id, role_id=r.id))
    for u in valid_users:
        db.add(GroupMember(group_id=g.id, user_id=u.id))
    record_audit(
        db, user.organization_id, "group_updated", "group", resource_id=g.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
        after_state={"name": g.name, "roles": [r.name for r in valid_roles], "members": len(valid_users)},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "updated"}


@router.put("/groups/{group_id}/roles")
def update_group_roles(
    group_id: str, body: GroupRoleUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    g = get_group_for_org(db, group_id, user.organization_id)
    valid_roles = _validate_org_roles(db, user, body.role_ids)
    old_roles = [
        r.name
        for r in db.query(Role).join(GroupRole, GroupRole.role_id == Role.id).filter(GroupRole.group_id == g.id).all()
    ]
    db.query(GroupRole).filter(GroupRole.group_id == g.id).delete()
    for r in valid_roles:
        db.add(GroupRole(group_id=g.id, role_id=r.id))
    record_audit(
        db, user.organization_id, "group_roles_updated", "group", resource_id=g.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state={"group": g.name, "roles": old_roles},
        after_state={"group": g.name, "roles": [r.name for r in valid_roles]},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "updated", "role_ids": [r.id for r in valid_roles]}


# ---------------- PERMISSION MATRIX (Section 22) ----------------
@router.get("/permissions/matrix")
def get_permission_matrix(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    rps = (
        db.query(ResourcePermission)
        .filter(ResourcePermission.organization_id == user.organization_id)
        .all()
    )
    dashboards = (
        db.query(Dashboard)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Workspace.organization_id == user.organization_id)
        .all()
    )
    dash_ids = [d.id for d in dashboards]
    widgets = (
        db.query(Widget).filter(Widget.dashboard_id.in_(dash_ids)).all()
        if dash_ids
        else []
    )
    return {
        "rules": [
            {
                "id": rp.id,
                "subject_type": rp.subject_type,
                "subject_id": rp.subject_id,
                "resource_type": rp.resource_type,
                "resource_id": rp.resource_id,
                "action": rp.action,
                "effect": rp.effect,
                "inherit_to_children": rp.inherit_to_children,
            }
            for rp in rps
        ],
        "dashboards": [{"id": d.id, "title": d.title} for d in dashboards],
        "widgets": [{"id": w.id, "dashboard_id": w.dashboard_id, "title": w.title} for w in widgets],
    }


def _validate_matrix_subject(db: Session, actor: User, subject_type: str, subject_id: str) -> None:
    if subject_type == "user":
        get_user_for_org(db, subject_id, actor.organization_id)
    elif subject_type == "group":
        get_group_for_org(db, subject_id, actor.organization_id)
    elif subject_type == "role":
        r = get_role_for_org(db, subject_id, actor.organization_id)
        if r.is_super_admin and not _actor_is_super_admin(db, actor):
            raise HTTPException(status_code=403, detail="Only a super_admin can edit super_admin rules")
    else:
        raise HTTPException(status_code=400, detail="Invalid subject_type")


@router.put("/permissions/matrix/set")
def set_matrix_permission(
    body: MatrixPermissionSet,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    _validate_matrix_subject(db, user, body.subject_type, body.subject_id)
    if (
        body.effect == "deny"
        and body.resource_type in ("admin", "*")
        and body.action in ("edit", "view", "*")
    ):
        active_admins = _active_admin_capable_ids(db, user.organization_id)
        if body.subject_type == "user" and body.subject_id in active_admins and len(active_admins) <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot deny admin access for the last active administrator in the organization.",
            )
    _assert_can_grant_public_override(
        db,
        user,
        resource_type=body.resource_type,
        action=body.action,
        effect=body.effect,
    )
    if body.resource_id != "*":
        if body.resource_type == "dashboard":
            get_dashboard_for_org(db, body.resource_id, user.organization_id)
        elif body.resource_type in ("widget", "drill_down"):
            get_widget_for_org(db, body.resource_id, user.organization_id)
        elif body.resource_type == "dataset":
            get_dataset_for_org(db, body.resource_id, user.organization_id)

    existing = (
        db.query(ResourcePermission)
        .filter(
            ResourcePermission.organization_id == user.organization_id,
            ResourcePermission.subject_type == body.subject_type,
            ResourcePermission.subject_id == body.subject_id,
            ResourcePermission.resource_type == body.resource_type,
            ResourcePermission.resource_id == body.resource_id,
            ResourcePermission.action == body.action,
        )
        .first()
    )
    before = {"effect": existing.effect} if existing else None

    if body.effect == "remove":
        if existing:
            db.delete(existing)
        after = None
    else:
        conds = {"cascade_types": body.cascade_types} if body.cascade_types else {}
        if existing:
            existing.effect = body.effect
            existing.inherit_to_children = body.inherit_to_children
            existing.conditions_json = conds
        else:
            db.add(
                ResourcePermission(
                    organization_id=user.organization_id,
                    subject_type=body.subject_type,
                    subject_id=body.subject_id,
                    resource_type=body.resource_type,
                    resource_id=body.resource_id,
                    action=body.action,
                    effect=body.effect,
                    inherit_to_children=body.inherit_to_children,
                    conditions_json=conds,
                )
            )
        after = {"effect": body.effect}

    _invalidate_org_caches(db, user.organization_id)
    record_audit(
        db, user.organization_id, "permission_changed", body.resource_type,
        resource_id=body.resource_id, user_id=user.id, username=user.username,
        ip_address=get_client_ip(request), before_state=before, after_state=after,
        details={"subject": f"{body.subject_type}:{body.subject_id}", "action": body.action, **({"reason": body.reason} if body.reason else {})}
    )
    db.commit()
    return {"status": "saved"}


@router.post("/permissions/matrix/copy")
def copy_matrix_permissions(
    body: MatrixBulkCopy, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit")
    _validate_matrix_subject(db, user, body.from_subject_type, body.from_subject_id)
    _validate_matrix_subject(db, user, body.to_subject_type, body.to_subject_id)

    src_rules = (
        db.query(ResourcePermission)
        .filter(
            ResourcePermission.organization_id == user.organization_id,
            ResourcePermission.subject_type == body.from_subject_type,
            ResourcePermission.subject_id == body.from_subject_id,
        )
        .all()
    )
    copied = 0
    for sr in src_rules:
        _assert_can_grant_public_override(
            db,
            user,
            resource_type=sr.resource_type,
            action=sr.action,
            effect=sr.effect,
        )
        dup = (
            db.query(ResourcePermission)
            .filter(
                ResourcePermission.organization_id == user.organization_id,
                ResourcePermission.subject_type == body.to_subject_type,
                ResourcePermission.subject_id == body.to_subject_id,
                ResourcePermission.resource_type == sr.resource_type,
                ResourcePermission.resource_id == sr.resource_id,
                ResourcePermission.action == sr.action,
            )
            .first()
        )
        if dup:
            dup.effect = sr.effect
        else:
            db.add(
                ResourcePermission(
                    organization_id=user.organization_id,
                    subject_type=body.to_subject_type,
                    subject_id=body.to_subject_id,
                    resource_type=sr.resource_type,
                    resource_id=sr.resource_id,
                    action=sr.action,
                    effect=sr.effect,
                    inherit_to_children=sr.inherit_to_children,
                    conditions_json=sr.conditions_json,
                )
            )
        copied += 1
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"copied": copied}


@router.get("/permissions/effective/{target_user_id}")
def get_effective_permissions(
    target_user_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "view")
    target = get_user_for_org(db, target_user_id, user.organization_id)
    return permission_resolver.get_effective_permissions_summary(db, target)


# ---------------- RLS / CLS / MASKING POLICIES (Section 24) ----------------
@router.get("/policies")
def list_access_policies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    rows = db.query(AccessPolicy).filter(AccessPolicy.organization_id == user.organization_id).all()
    return [
        {
            "id": p.id, "name": p.name, "policy_type": p.policy_type, "dataset_id": p.dataset_id,
            "target_type": p.target_type, "target_id": p.target_id, "rule_json": p.rule_json,
            "priority": p.priority, "is_active": p.is_active
        }
        for p in rows
    ]


@router.post("/policies")
def create_access_policy(
    body: AccessPolicyCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    if body.dataset_id:
        get_dataset_for_org(db, body.dataset_id, user.organization_id)
    if body.target_type != "all" and body.target_id:
        _validate_matrix_subject(db, user, body.target_type, body.target_id)
    pol = AccessPolicy(
        organization_id=user.organization_id,
        name=body.name,
        policy_type=body.policy_type,
        dataset_id=body.dataset_id,
        target_type=body.target_type,
        target_id=body.target_id,
        rule_json=body.rule_json,
        priority=body.priority,
        is_active=body.is_active,
    )
    db.add(pol)
    db.flush()
    record_audit(
        db, user.organization_id, "policy_created", "access_policy", resource_id=pol.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        after_state={"name": pol.name, "policy_type": pol.policy_type, "target": f"{pol.target_type}:{pol.target_id or '*'}"},
        details={"reason": body.reason} if body.reason else {},
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"id": pol.id, "name": pol.name}


@router.delete("/policies/{policy_id}")
def delete_access_policy(
    policy_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "delete", ip_address=get_client_ip(request))
    pol = (
        db.query(AccessPolicy)
        .filter(AccessPolicy.id == policy_id, AccessPolicy.organization_id == user.organization_id)
        .first()
    )
    if not pol:
        raise HTTPException(status_code=404, detail="Policy not found")
    before = {"name": pol.name, "policy_type": pol.policy_type}
    db.delete(pol)
    record_audit(
        db, user.organization_id, "policy_deleted", "access_policy", resource_id=policy_id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before,
    )
    _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {"status": "deleted"}


# ---------------- ACTIVE DIRECTORY / LDAP (Section 19B) ----------------
@router.get("/ad/connections")
def list_ad_connections(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    rows = db.query(DirectoryConnection).filter(DirectoryConnection.organization_id == user.organization_id).all()
    conn_ids = [c.id for c in rows]
    jobs = (
        db.query(DirectorySyncJob)
        .filter(DirectorySyncJob.directory_connection_id.in_(conn_ids))
        .order_by(DirectorySyncJob.started_at.desc())
        .limit(20)
        .all()
        if conn_ids
        else []
    )
    return {
        "connections": [
            {
                "id": c.id, "name": c.name, "domain_name": c.domain_name, "server_url": c.server_url,
                "use_ldaps": c.use_ldaps, "base_dn": c.base_dn, "bind_dn": c.bind_dn,
                "directory_mode": c.directory_mode, "sync_policy": c.sync_policy,
                "selected_groups": c.selected_groups_json, "is_active": c.is_active,
                "last_sync_at": c.last_sync_at, "last_sync_status": c.last_sync_status,
            }
            for c in rows
        ],
        "sync_jobs": [
            {
                "id": j.id, "directory_connection_id": j.directory_connection_id, "sync_type": j.sync_type,
                "status": j.status, "users_imported": j.users_imported, "users_updated": j.users_updated,
                "users_deactivated": j.users_deactivated, "groups_synced": j.groups_synced,
                "started_at": j.started_at, "finished_at": j.finished_at, "error_message": j.error_message,
            }
            for j in jobs
        ],
    }


@router.post("/ad/connections")
def create_ad_connection(
    body: DirectoryCreate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "add", ip_address=get_client_ip(request))
    mode = (body.directory_mode or "ldap").strip().lower()
    if mode not in ("ldap", "mock_ad"):
        raise HTTPException(status_code=400, detail="Unsupported directory_mode; expected 'ldap' or 'mock_ad'")
    dc = DirectoryConnection(
        organization_id=user.organization_id,
        name=body.name.strip(),
        domain_name=body.domain_name.strip(),
        server_url=body.server_url.strip(),
        use_ldaps=body.use_ldaps,
        base_dn=body.base_dn.strip(),
        bind_dn=body.bind_dn.strip(),
        bind_password_encrypted=encrypt_secret(body.bind_password),
        directory_mode=mode,
        sync_policy=(body.sync_policy or "on_login").strip(),
        selected_groups_json=[g.strip() for g in body.selected_groups if g and g.strip()],
    )
    db.add(dc)
    db.flush()
    record_audit(
        db, user.organization_id, "ad_connection_created", "directory_connection",
        resource_id=dc.id, user_id=user.id, username=user.username,
        ip_address=get_client_ip(request),
        after_state={"name": dc.name, "domain": dc.domain_name, "server_url": dc.server_url, "mode": dc.directory_mode},
    )
    db.commit()
    try:
        sync_scheduler_jobs()
    except Exception:
        pass
    return {"id": dc.id, "name": dc.name}


@router.put("/ad/connections/{conn_id}")
def update_ad_connection(
    conn_id: str, body: DirectoryUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    dc = (
        db.query(DirectoryConnection)
        .filter(DirectoryConnection.id == conn_id, DirectoryConnection.organization_id == user.organization_id)
        .first()
    )
    if not dc:
        raise HTTPException(status_code=404, detail="AD connection not found")
    if body.name is not None:
        dc.name = body.name.strip()
    if body.domain_name is not None:
        dc.domain_name = body.domain_name.strip()
    if body.server_url is not None:
        dc.server_url = body.server_url.strip()
    if body.use_ldaps is not None:
        dc.use_ldaps = body.use_ldaps
    if body.base_dn is not None:
        dc.base_dn = body.base_dn.strip()
    if body.bind_dn is not None:
        dc.bind_dn = body.bind_dn.strip()
    if body.bind_password:
        dc.bind_password_encrypted = encrypt_secret(body.bind_password)
    if body.directory_mode is not None:
        dc.directory_mode = body.directory_mode.strip().lower()
    if body.sync_policy is not None:
        dc.sync_policy = body.sync_policy.strip()
    if body.selected_groups is not None:
        dc.selected_groups_json = [g.strip() for g in body.selected_groups if g and g.strip()]
    if body.is_active is not None:
        dc.is_active = body.is_active
    record_audit(
        db, user.organization_id, "ad_connection_updated", "directory_connection",
        resource_id=dc.id, user_id=user.id, username=user.username,
        ip_address=get_client_ip(request),
        after_state={"name": dc.name, "domain": dc.domain_name, "server_url": dc.server_url, "is_active": dc.is_active},
    )
    db.commit()
    try:
        sync_scheduler_jobs()
    except Exception:
        pass
    return {"status": "updated", "id": dc.id}


@router.delete("/ad/connections/{conn_id}")
def delete_ad_connection(
    conn_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "delete", ip_address=get_client_ip(request))
    dc = (
        db.query(DirectoryConnection)
        .filter(DirectoryConnection.id == conn_id, DirectoryConnection.organization_id == user.organization_id)
        .first()
    )
    if not dc:
        raise HTTPException(status_code=404, detail="AD connection not found")
    before = {"name": dc.name, "domain": dc.domain_name}
    db.delete(dc)
    record_audit(
        db, user.organization_id, "ad_connection_deleted", "directory_connection",
        resource_id=conn_id, user_id=user.id, username=user.username,
        ip_address=get_client_ip(request), before_state=before,
    )
    db.commit()
    try:
        sync_scheduler_jobs()
    except Exception:
        pass
    return {"status": "deleted"}


@router.post("/ad/connections/{conn_id}/test")
def test_ad_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    dc = (
        db.query(DirectoryConnection)
        .filter(DirectoryConnection.id == conn_id, DirectoryConnection.organization_id == user.organization_id)
        .first()
    )
    if not dc:
        raise HTTPException(status_code=404, detail="AD connection not found")
    return ActiveDirectoryEngine.test_connection(dc)


@router.get("/ad/connections/{conn_id}/search")
def search_ad_directory(
    conn_id: str, q: str = "", user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "view")
    dc = (
        db.query(DirectoryConnection)
        .filter(DirectoryConnection.id == conn_id, DirectoryConnection.organization_id == user.organization_id)
        .first()
    )
    if not dc:
        raise HTTPException(status_code=404, detail="AD connection not found")
    return ActiveDirectoryEngine.search_directory(dc, q)


@router.post("/ad/connections/{conn_id}/sync")
def sync_ad_directory(
    conn_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    dc = (
        db.query(DirectoryConnection)
        .filter(DirectoryConnection.id == conn_id, DirectoryConnection.organization_id == user.organization_id)
        .first()
    )
    if not dc:
        raise HTTPException(status_code=404, detail="AD connection not found")
    res = ActiveDirectoryEngine.sync_directory(db, dc, sync_type="manual")
    _invalidate_org_caches(db, user.organization_id)
    record_audit(
        db, user.organization_id, "ad_group_sync", "directory_connection",
        resource_id=dc.id, user_id=user.id, username=user.username,
        ip_address=get_client_ip(request), details=res
    )
    db.commit()
    return res


@router.post("/ad/mock-directory/mutate")
def mutate_mock_ad_user(
    body: MockAdMutateUser, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Allows admin & automated tests to simulate AD user changes/disablement in dev/test only."""
    if settings.ENVIRONMENT not in ("development", "test"):
        raise HTTPException(status_code=404, detail="Endpoint not found")
    enforce_permission(db, user, "admin", "*", "edit")
    ad_dir = get_mock_directory(body.domain_name)
    for u in ad_dir["users"]:
        if u["sAMAccountName"].lower() == body.username.lower():
            if body.enabled is not None:
                u["enabled"] = body.enabled
            if body.display_name is not None:
                u["displayName"] = body.display_name
            if body.department is not None:
                u["department"] = body.department
            if body.region is not None:
                u["region"] = body.region
            if body.groups is not None:
                u["memberOf"] = body.groups
            return {"status": "updated", "user": {k: v for k, v in u.items() if k != "password"}}

    if body.create_if_missing:
        new_u = {
            "objectGUID": f"ad-guid-{len(ad_dir['users']) + 1001}",
            "sAMAccountName": body.username,
            "mail": f"{body.username}@{body.domain_name}",
            "displayName": body.display_name or body.username,
            "department": body.department or "General",
            "ou": "Standard",
            "region": body.region or "All",
            "title": "Directory User",
            "dn": f"CN={body.username},OU=Users,DC=corp,DC=enterprise,DC=local",
            "enabled": True if body.enabled is None else body.enabled,
            "password": body.password or "DomainUser!123",
            "memberOf": body.groups or ["AD-Sales-Analysts"],
        }
        ad_dir["users"].append(new_u)
        return {"status": "created", "user": {k: v for k, v in new_u.items() if k != "password"}}

    raise HTTPException(status_code=404, detail="AD user not found in directory")


class SessionPolicyUpdate(BaseModel):
    idle_timeout_minutes: Optional[int] = None
    warning_before_seconds: Optional[int] = None
    allow_session_extend: Optional[bool] = None
    enforce_org_chart_rls: Optional[bool] = None
    reason: str = ""


@router.get("/session-policy")
def get_session_policy(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    policy = get_effective_session_policy(db, user.organization_id)
    return {
        "idle_timeout_minutes": policy.idle_timeout_minutes,
        "idle_timeout_seconds": policy.idle_timeout_seconds,
        "warning_before_seconds": policy.warning_before_seconds,
        "allow_session_extend": policy.allow_session_extend,
        "enforce_org_chart_rls": policy.enforce_org_chart_rls,
        "policy_source": policy.source,
    }


@router.put("/session-policy")
def update_session_policy(
    body: SessionPolicyUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "edit", ip_address=get_client_ip(request))
    before_pol = get_effective_session_policy(db, user.organization_id)
    try:
        upsert_org_session_policy(
            db,
            user.organization_id,
            idle_timeout_minutes=body.idle_timeout_minutes,
            warning_before_seconds=body.warning_before_seconds,
            allow_session_extend=body.allow_session_extend,
            enforce_org_chart_rls=body.enforce_org_chart_rls,
            updated_by=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    after_pol = get_effective_session_policy(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "session_policy_updated",
        "org_security_settings",
        resource_id=user.organization_id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        before_state={
            "idle_timeout_minutes": before_pol.idle_timeout_minutes,
            "warning_before_seconds": before_pol.warning_before_seconds,
            "allow_session_extend": before_pol.allow_session_extend,
            "enforce_org_chart_rls": before_pol.enforce_org_chart_rls,
        },
        after_state={
            "idle_timeout_minutes": after_pol.idle_timeout_minutes,
            "warning_before_seconds": after_pol.warning_before_seconds,
            "allow_session_extend": after_pol.allow_session_extend,
            "enforce_org_chart_rls": after_pol.enforce_org_chart_rls,
        },
        details={"reason": body.reason} if body.reason else {},
        commit=False,
    )
    if before_pol.enforce_org_chart_rls != after_pol.enforce_org_chart_rls:
        _invalidate_org_caches(db, user.organization_id)
    db.commit()
    return {
        "idle_timeout_minutes": after_pol.idle_timeout_minutes,
        "idle_timeout_seconds": after_pol.idle_timeout_seconds,
        "warning_before_seconds": after_pol.warning_before_seconds,
        "allow_session_extend": after_pol.allow_session_extend,
        "enforce_org_chart_rls": after_pol.enforce_org_chart_rls,
        "policy_source": after_pol.source,
    }
