import ssl
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
import ldap3
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn
from sqlalchemy.orm import Session
from app.config import settings
from app.core.permissions import permission_resolver
from app.core.security import decrypt_secret
from app.models.identity import (
    DirectoryConnection,
    DirectorySyncJob,
    ExternalIdentity,
    Group,
    GroupMember,
    GroupRole,
    Role,
    User,
    UserProfile,
    UserRole,
    UserSession,
)

_REAL_LDAP3_CONN_CLS = ldap3.Connection

# Built-in testable Corporate Active Directory state for 'mock_ad' mode
# Can be mutated dynamically by admin/tests to simulate user additions, group updates, and AD account disabling!
_MOCK_AD_DIRECTORIES: dict[str, dict[str, Any]] = {
    "corp.enterprise.local": {
        "bind_dn": "CN=bi-svc,OU=ServiceAccounts,DC=corp,DC=enterprise,DC=local",
        "bind_password": "AdServiceBind!2026",
        "groups": [
            {
                "cn": "AD-Executive-Board",
                "dn": "CN=AD-Executive-Board,OU=Groups,DC=corp,DC=enterprise,DC=local",
                "description": "Enterprise Executive Leadership",
                "mapped_role_slug": "executive_viewer",
            },
            {
                "cn": "AD-Sales-Analysts",
                "dn": "CN=AD-Sales-Analysts,OU=Groups,DC=corp,DC=enterprise,DC=local",
                "description": "Sales Analytics & BI Team",
                "mapped_role_slug": "data_analyst",
            },
            {
                "cn": "AD-Finance-Controllers",
                "dn": "CN=AD-Finance-Controllers,OU=Groups,DC=corp,DC=enterprise,DC=local",
                "description": "Finance Department Controllers",
                "mapped_role_slug": "dashboard_designer",
            },
        ],
        "users": [
            {
                "objectGUID": "ad-guid-1001",
                "sAMAccountName": "sara.ahmadi",
                "mail": "sara.ahmadi@corp.enterprise.local",
                "displayName": "Sara Ahmadi",
                "department": "Sales",
                "ou": "Tehran-HQ",
                "region": "Central",
                "title": "Senior Sales Analyst",
                "dn": "CN=Sara Ahmadi,OU=Sales,DC=corp,DC=enterprise,DC=local",
                "enabled": True,
                "password": "DomainUser!123",
                "memberOf": ["AD-Sales-Analysts"],
            },
            {
                "objectGUID": "ad-guid-1002",
                "sAMAccountName": "ali.rezaei",
                "mail": "ali.rezaei@corp.enterprise.local",
                "displayName": "Ali Rezaei",
                "department": "Finance",
                "ou": "Finance-HQ",
                "region": "North",
                "title": "Finance BI Lead",
                "dn": "CN=Ali Rezaei,OU=Finance,DC=corp,DC=enterprise,DC=local",
                "enabled": True,
                "password": "DomainUser!123",
                "memberOf": ["AD-Finance-Controllers"],
            },
            {
                "objectGUID": "ad-guid-1003",
                "sAMAccountName": "maryam.karimi",
                "mail": "maryam.karimi@corp.enterprise.local",
                "displayName": "Maryam Karimi",
                "department": "Executive",
                "ou": "Board",
                "region": "All",
                "title": "VP Operations",
                "dn": "CN=Maryam Karimi,OU=Exec,DC=corp,DC=enterprise,DC=local",
                "enabled": True,
                "password": "DomainUser!123",
                "memberOf": ["AD-Executive-Board"],
            },
        ],
    }
}


def get_mock_directory(domain: str) -> dict[str, Any]:
    if domain not in _MOCK_AD_DIRECTORIES:
        _MOCK_AD_DIRECTORIES[domain] = {
            "bind_dn": f"CN=bind,DC={domain.replace('.', ',DC=')}",
            "bind_password": "AdServiceBind!2026",
            "groups": [],
            "users": [],
        }
    return _MOCK_AD_DIRECTORIES[domain]


def _normalize_server_url(server_url: str, use_ldaps: bool) -> str:
    raw = (server_url or "").strip()
    if raw and not raw.lower().startswith(("ldap://", "ldaps://")):
        scheme = "ldaps://" if use_ldaps else "ldap://"
        return f"{scheme}{raw}"
    return raw


def _build_ldap_server(conn_row: DirectoryConnection) -> ldap3.Server:
    tls = None
    use_ssl = bool(conn_row.use_ldaps) or (conn_row.server_url or "").strip().lower().startswith("ldaps://")
    if use_ssl:
        tls_kwargs: dict[str, Any] = {"validate": ssl.CERT_REQUIRED}
        if settings.LDAP_TLS_CA_CERT_FILE:
            tls_kwargs["ca_certs_file"] = settings.LDAP_TLS_CA_CERT_FILE
        tls = ldap3.Tls(**tls_kwargs)
    return ldap3.Server(
        _normalize_server_url(conn_row.server_url, use_ssl),
        use_ssl=use_ssl,
        tls=tls,
        connect_timeout=5,
    )


def _entry_dn(entry: Any) -> str:
    if isinstance(entry, dict):
        return str(entry.get("dn") or "")
    return str(getattr(entry, "entry_dn", "") or "")


def _attr_str(entry: Any, attr: str, default: str = "") -> str:
    if isinstance(entry, dict):
        attrs = entry.get("attributes") or {}
        val = attrs.get(attr)
        if val is None or val == [] or val == "":
            return default
        if isinstance(val, (list, tuple)):
            return str(val[0]) if val else default
        return str(val)
    if not hasattr(entry, attr):
        return default
    field = getattr(entry, attr)
    val = getattr(field, "value", field)
    if val is None or val == [] or val == "":
        return default
    if isinstance(val, (list, tuple)):
        return str(val[0]) if val else default
    return str(val)


def _attr_list(entry: Any, attr: str) -> list[str]:
    if isinstance(entry, dict):
        attrs = entry.get("attributes") or {}
        val = attrs.get(attr)
        if not val:
            return []
        if isinstance(val, (list, tuple)):
            return [str(v) for v in val if v]
        return [str(val)]
    if not hasattr(entry, attr):
        return []
    field = getattr(entry, attr)
    val = getattr(field, "values", None)
    if val is None:
        val = getattr(field, "value", field)
    if not val:
        return []
    if isinstance(val, (list, tuple)):
        return [str(v) for v in val if v]
    return [str(val)]


def _extract_guid(entry: Any, fallback: str) -> str:
    if isinstance(entry, dict):
        raw = (entry.get("raw_attributes") or {}).get("objectGUID") or (entry.get("attributes") or {}).get("objectGUID")
        if isinstance(raw, list) and raw:
            raw = raw[0]
        if isinstance(raw, (bytes, bytearray)) and len(raw) == 16:
            return str(uuid.UUID(bytes_le=bytes(raw)))
        if raw:
            return str(raw)
        return fallback
    if hasattr(entry, "objectGUID"):
        field = getattr(entry, "objectGUID")
        raw = getattr(field, "value", field)
        if isinstance(raw, (bytes, bytearray)) and len(raw) == 16:
            return str(uuid.UUID(bytes_le=bytes(raw)))
        if raw:
            return str(raw)
    return fallback


def _ldap_paged_entries(ldap_conn: Any, base_dn: str, flt: str, attributes: list[str]) -> list[Any]:
    extend = getattr(ldap_conn, "extend", None)
    std = getattr(extend, "standard", None) if extend is not None else None
    paged_fn = getattr(std, "paged_search", None) if std is not None else None
    if isinstance(_REAL_LDAP3_CONN_CLS, type) and isinstance(ldap_conn, _REAL_LDAP3_CONN_CLS) and callable(paged_fn):
        try:
            gen = paged_fn(
                search_base=base_dn,
                search_filter=flt,
                attributes=attributes,
                paged_size=500,
                generator=True,
            )
            results = []
            for item in gen:
                if isinstance(item, dict):
                    if item.get("type") == "searchResEntry":
                        results.append(item)
                else:
                    results.append(item)
            return results
        except Exception:
            pass
    ldap_conn.search(base_dn, flt, attributes=attributes)
    return list(getattr(ldap_conn, "entries", []) or [])


def _extract_cn(dn_or_cn: str) -> str:
    s = (dn_or_cn or "").strip()
    if not s:
        return ""
    if "=" in s:
        try:
            parts = parse_dn(s)
            if parts and parts[0][1]:
                return parts[0][1].strip()
        except Exception:
            first = s.split(",", 1)[0]
            if "=" in first:
                return first.split("=", 1)[1].strip()
    return s


def _expand_group_tokens(items: list[str]) -> set[str]:
    tokens: set[str] = set()
    for item in items:
        s = (item or "").strip()
        if not s:
            continue
        tokens.add(s.lower())
        cn = _extract_cn(s)
        if cn:
            tokens.add(cn.lower())
    return tokens


def _revoke_sessions(db: Session, user_id: str) -> None:
    db.query(UserSession).filter(UserSession.user_id == user_id, UserSession.is_revoked == False).update(
        {"is_revoked": True}, synchronize_session=False
    )


class ActiveDirectoryEngine:
    """
    Enterprise Active Directory & LDAP/LDAPS Engine (Section 19B).
    - Never stores AD passwords in the application database!
    - Enforces RFC 4515 LDAP filter escaping and strict LDAPS TLS certificate validation.
    - Scopes ExternalIdentity, User, and Group records strictly per directory_connection_id & organization_id.
    - Propagates disabled and removed AD accounts cleanly (including immediate UserSession revocation).
    """

    @staticmethod
    def test_connection(conn_row: DirectoryConnection) -> dict[str, Any]:
        bind_pw = decrypt_secret(conn_row.bind_password_encrypted)
        if conn_row.directory_mode == "mock_ad":
            ad_dir = get_mock_directory(conn_row.domain_name)
            if conn_row.bind_dn != ad_dir["bind_dn"] or bind_pw != ad_dir["bind_password"]:
                return {
                    "ok": False,
                    "error": "Invalid AD Bind DN or credentials",
                    "diagnostics": {
                        "steps": [
                            {"step": "directory_mode", "ok": True, "detail": "mock_ad"},
                            {"step": "bind", "ok": False, "detail": f"Credentials mismatch for {conn_row.bind_dn}"},
                        ]
                    },
                }
            return {
                "ok": True,
                "mode": "mock_ad",
                "domain": conn_row.domain_name,
                "users_visible": len(ad_dir["users"]),
                "groups_visible": len(ad_dir["groups"]),
                "message": f"Connected to {conn_row.domain_name} (mock_ad)",
                "diagnostics": {
                    "steps": [
                        {"step": "directory_mode", "ok": True, "detail": "mock_ad"},
                        {"step": "bind", "ok": True, "detail": conn_row.bind_dn},
                        {"step": "base_dn_check", "ok": True, "detail": f"{len(ad_dir['users'])} users / {len(ad_dir['groups'])} groups"},
                    ]
                },
            }

        steps: list[dict[str, Any]] = []
        try:
            server = _build_ldap_server(conn_row)
            steps.append({"step": "server_config", "ok": True, "url": conn_row.server_url, "detail": conn_row.server_url})
            ldap_conn = ldap3.Connection(
                server, user=conn_row.bind_dn, password=bind_pw, auto_bind=True, receive_timeout=10
            )
            steps.append({"step": "bind", "ok": True, "bind_dn": conn_row.bind_dn, "detail": conn_row.bind_dn})
            base_ok = False
            try:
                base_ok = bool(ldap_conn.search(conn_row.base_dn, "(objectClass=*)", search_scope=ldap3.BASE, attributes=["dn"]))
            except Exception as base_exc:
                steps.append({"step": "base_dn_check", "ok": False, "detail": str(base_exc)})
                ldap_conn.unbind()
                return {
                    "ok": False,
                    "error": f"Bind succeeded, but Base DN '{conn_row.base_dn}' could not be queried: {base_exc}",
                    "diagnostics": {"steps": steps, "base_dn": conn_row.base_dn, "server_url": conn_row.server_url},
                }
            steps.append({"step": "base_dn_check", "ok": base_ok, "base_dn": conn_row.base_dn, "detail": conn_row.base_dn})
            ldap_conn.unbind()
            return {
                "ok": True,
                "mode": "ldap3",
                "domain": conn_row.domain_name,
                "message": f"Connected to {conn_row.domain_name} ({conn_row.server_url})",
                "diagnostics": {"steps": steps, "base_dn": conn_row.base_dn, "server_url": conn_row.server_url},
            }
        except Exception as exc:
            steps.append({"step": "connection_or_bind", "ok": False, "detail": str(exc)})
            return {
                "ok": False,
                "error": str(exc),
                "diagnostics": {"steps": steps, "base_dn": conn_row.base_dn, "server_url": conn_row.server_url},
            }

    @staticmethod
    def search_directory(
        conn_row: DirectoryConnection, query_text: str = ""
    ) -> dict[str, Any]:
        if conn_row.directory_mode == "mock_ad":
            ad_dir = get_mock_directory(conn_row.domain_name)
            q = query_text.lower().strip()
            users = [
                {k: v for k, v in u.items() if k != "password"}
                for u in ad_dir["users"]
                if not q
                or q in u["sAMAccountName"].lower()
                or q in u["displayName"].lower()
                or q in u["department"].lower()
            ]
            groups = [
                g
                for g in ad_dir["groups"]
                if not q or q in g["cn"].lower() or q in g["description"].lower()
            ]
            return {"users": users, "groups": groups}

        bind_pw = decrypt_secret(conn_row.bind_password_encrypted)
        server = _build_ldap_server(conn_row)
        ldap_conn = ldap3.Connection(
            server, user=conn_row.bind_dn, password=bind_pw, auto_bind=True, receive_timeout=10
        )
        try:
            safe_q = escape_filter_chars(query_text or "")
            u_filter = f"(&(objectClass=user)(!(sAMAccountName=*$))(|(sAMAccountName=*{safe_q}*)(displayName=*{safe_q}*)))"
            user_entries = _ldap_paged_entries(
                ldap_conn,
                conn_row.base_dn,
                u_filter,
                [
                    "objectGUID",
                    "sAMAccountName",
                    "userPrincipalName",
                    "mail",
                    "displayName",
                    "department",
                    "title",
                    "memberOf",
                    "userAccountControl",
                ],
            )
            users = []
            for e in user_entries:
                sam = _attr_str(e, "sAMAccountName")
                if not sam:
                    continue
                edn = _entry_dn(e)
                uac_raw = _attr_str(e, "userAccountControl", "512")
                try:
                    uac = int(uac_raw)
                except ValueError:
                    uac = 512
                upn = _attr_str(e, "userPrincipalName")
                mail = _attr_str(e, "mail") or upn or f"{sam}@{conn_row.domain_name}"
                users.append(
                    {
                        "objectGUID": _extract_guid(e, edn),
                        "sAMAccountName": sam,
                        "mail": mail,
                        "displayName": _attr_str(e, "displayName") or sam,
                        "department": _attr_str(e, "department"),
                        "title": _attr_str(e, "title"),
                        "dn": edn,
                        "enabled": not bool(uac & 2),
                        "memberOf": _attr_list(e, "memberOf"),
                    }
                )
            g_filter = f"(&(objectClass=group)(|(cn=*{safe_q}*)(description=*{safe_q}*)))" if safe_q else "(objectClass=group)"
            group_entries = _ldap_paged_entries(ldap_conn, conn_row.base_dn, g_filter, ["cn", "description"])
            groups = []
            for g in group_entries:
                gdn = _entry_dn(g)
                cn = _attr_str(g, "cn") or _extract_cn(gdn)
                if not cn:
                    continue
                groups.append(
                    {
                        "cn": cn,
                        "dn": gdn,
                        "description": _attr_str(g, "description"),
                    }
                )
            return {"users": users, "groups": groups}
        finally:
            ldap_conn.unbind()

    @staticmethod
    def authenticate_domain_user(
        conn_row: DirectoryConnection, username: str, password: str
    ) -> Optional[dict[str, Any]]:
        """Verifies domain credentials directly against AD without ever saving password in App DB."""
        if not password:
            return None
        raw_input = (username or "").strip()
        clean_user = raw_input.split("\\")[-1].split("@")[0].strip().lower()
        if not clean_user:
            return None

        if conn_row.directory_mode == "mock_ad":
            ad_dir = get_mock_directory(conn_row.domain_name)
            for u in ad_dir["users"]:
                if u["sAMAccountName"].lower() == clean_user:
                    if not u.get("enabled", True):
                        return None
                    if u.get("password") == password:
                        return {k: v for k, v in u.items() if k != "password"}
                    return None
            return None

        # Real LDAP bind authentication with RFC 4515 filter escaping & strict LDAPS cert validation
        bind_pw = decrypt_secret(conn_row.bind_password_encrypted)
        server = _build_ldap_server(conn_row)
        try:
            admin_conn = ldap3.Connection(
                server, user=conn_row.bind_dn, password=bind_pw, auto_bind=True, receive_timeout=10
            )
            safe_user = escape_filter_chars(clean_user)
            safe_raw = escape_filter_chars(raw_input)
            u_filter = f"(&(objectClass=user)(!(sAMAccountName=*$))(|(sAMAccountName={safe_user})(userPrincipalName={safe_raw})))"
            admin_conn.search(
                conn_row.base_dn,
                u_filter,
                attributes=[
                    "objectGUID",
                    "sAMAccountName",
                    "userPrincipalName",
                    "mail",
                    "displayName",
                    "department",
                    "title",
                    "memberOf",
                    "userAccountControl",
                ],
            )
            if not admin_conn.entries:
                admin_conn.unbind()
                return None
            entry = admin_conn.entries[0]
            user_dn = entry.entry_dn
            uac_raw = _attr_str(entry, "userAccountControl", "512")
            try:
                uac = int(uac_raw)
            except ValueError:
                uac = 512
            admin_conn.unbind()
            if uac & 2:
                return None

            user_conn = ldap3.Connection(
                server, user=user_dn, password=password, auto_bind=True, receive_timeout=10
            )
            user_conn.unbind()
            sam = _attr_str(entry, "sAMAccountName") or clean_user
            upn = _attr_str(entry, "userPrincipalName")
            return {
                "objectGUID": _extract_guid(entry, user_dn),
                "sAMAccountName": sam,
                "mail": _attr_str(entry, "mail") or upn or f"{sam}@{conn_row.domain_name}",
                "displayName": _attr_str(entry, "displayName") or sam,
                "department": _attr_str(entry, "department"),
                "title": _attr_str(entry, "title"),
                "dn": user_dn,
                "enabled": True,
                "memberOf": _attr_list(entry, "memberOf"),
            }
        except Exception:
            return None

    @staticmethod
    def sync_directory(
        db: Session,
        conn_row: DirectoryConnection,
        sync_type: str = "full",
    ) -> dict[str, Any]:
        job = DirectorySyncJob(
            directory_connection_id=conn_row.id,
            sync_type=sync_type,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        db.add(job)
        db.commit()

        try:
            dir_data = ActiveDirectoryEngine.search_directory(conn_row)
            selected_groups_raw = list(conn_row.selected_groups_json or [])
            selected_group_tokens = _expand_group_tokens(selected_groups_raw)

            groups_synced = 0
            group_map: dict[str, Group] = {}
            for g in dir_data["groups"]:
                g_tokens = _expand_group_tokens([g.get("cn", ""), g.get("dn", "")])
                if selected_group_tokens and not (g_tokens & selected_group_tokens):
                    continue
                grp = (
                    db.query(Group)
                    .filter(Group.organization_id == conn_row.organization_id, Group.name == g["cn"])
                    .first()
                )
                if not grp:
                    grp = Group(
                        organization_id=conn_row.organization_id,
                        name=g["cn"],
                        description=g.get("description", ""),
                        source="active_directory",
                        external_dn=g.get("dn"),
                        directory_connection_id=conn_row.id,
                    )
                    db.add(grp)
                    db.flush()
                else:
                    grp.external_dn = g.get("dn")
                    grp.source = "active_directory"
                    grp.directory_connection_id = conn_row.id
                for tok in g_tokens:
                    group_map[tok] = grp
                groups_synced += 1

                mapped_slug = g.get("mapped_role_slug")
                if mapped_slug:
                    role = (
                        db.query(Role)
                        .filter(Role.organization_id == conn_row.organization_id, Role.slug == mapped_slug)
                        .first()
                    )
                    if role:
                        existing_gr = (
                            db.query(GroupRole)
                            .filter(GroupRole.group_id == grp.id, GroupRole.role_id == role.id)
                            .first()
                        )
                        if not existing_gr:
                            db.add(GroupRole(group_id=grp.id, role_id=role.id))

            imported = 0
            updated = 0
            deactivated = 0
            seen_ext_ids: set[str] = set()

            for ad_u in dir_data["users"]:
                u_group_tokens = _expand_group_tokens(list(ad_u.get("memberOf", []) or []))
                if selected_group_tokens and not (u_group_tokens & selected_group_tokens):
                    continue

                ext_id = ad_u["objectGUID"]
                seen_ext_ids.add(ext_id)
                ext = (
                    db.query(ExternalIdentity)
                    .filter(
                        ExternalIdentity.directory_connection_id == conn_row.id,
                        ExternalIdentity.provider_type == "active_directory",
                        ExternalIdentity.external_id == ext_id,
                    )
                    .first()
                )

                is_enabled = bool(ad_u.get("enabled", True))
                target_email = ad_u.get("mail") or f"{ad_u['sAMAccountName']}@{conn_row.domain_name}"

                if not ext:
                    cross_org_conflict = (
                        db.query(User)
                        .filter(
                            (User.username == ad_u["sAMAccountName"]) | (User.email == target_email),
                            User.organization_id != conn_row.organization_id,
                        )
                        .first()
                    )
                    if cross_org_conflict:
                        raise ValueError(
                            f"Directory identity '{ad_u['sAMAccountName']}' conflicts with another organization"
                        )

                    user = (
                        db.query(User)
                        .filter(
                            User.organization_id == conn_row.organization_id,
                            User.username == ad_u["sAMAccountName"],
                        )
                        .first()
                    )
                    if not user:
                        user = User(
                            organization_id=conn_row.organization_id,
                            username=ad_u["sAMAccountName"],
                            email=target_email,
                            password_hash=None,  # AD passwords are NEVER stored in App DB!
                            auth_source="active_directory",
                            is_active=is_enabled,
                        )
                        db.add(user)
                        db.flush()
                        db.add(
                            UserProfile(
                                user_id=user.id,
                                full_name=ad_u.get("displayName", ""),
                                department=ad_u.get("department"),
                                org_unit=ad_u.get("ou"),
                                region=ad_u.get("region"),
                                job_title=ad_u.get("title"),
                            )
                        )
                        imported += 1
                    else:
                        user.is_active = is_enabled
                        if not is_enabled:
                            _revoke_sessions(db, user.id)
                            deactivated += 1
                        else:
                            updated += 1
                    ext = ExternalIdentity(
                        user_id=user.id,
                        directory_connection_id=conn_row.id,
                        provider_type="active_directory",
                        external_id=ext_id,
                        distinguished_name=ad_u.get("dn"),
                        domain_name=conn_row.domain_name,
                        raw_attributes_json=ad_u,
                    )
                    db.add(ext)
                else:
                    user = (
                        db.query(User)
                        .filter(User.id == ext.user_id, User.organization_id == conn_row.organization_id)
                        .first()
                    )
                    if user:
                        was_active = user.is_active
                        user.is_active = is_enabled
                        user.email = target_email
                        if was_active and not is_enabled:
                            deactivated += 1
                            _revoke_sessions(db, user.id)
                        else:
                            updated += 1
                        if user.profile:
                            user.profile.full_name = ad_u.get("displayName", user.profile.full_name)
                            user.profile.department = ad_u.get("department", user.profile.department)
                            user.profile.region = ad_u.get("region", user.profile.region)
                    ext.raw_attributes_json = ad_u
                    ext.synced_at = datetime.now(timezone.utc)

                if user:
                    current_ad_gids = {
                        gm.group_id
                        for gm in db.query(GroupMember)
                        .join(Group, Group.id == GroupMember.group_id)
                        .filter(
                            GroupMember.user_id == user.id,
                            Group.organization_id == conn_row.organization_id,
                            Group.source == "active_directory",
                        )
                        .all()
                    }
                    target_gids = {group_map[tok].id for tok in u_group_tokens if tok in group_map}
                    for gid_add in target_gids - current_ad_gids:
                        db.add(GroupMember(group_id=gid_add, user_id=user.id))
                    for gid_rem in current_ad_gids - target_gids:
                        db.query(GroupMember).filter(
                            GroupMember.group_id == gid_rem, GroupMember.user_id == user.id
                        ).delete()

                    has_role = db.query(UserRole).filter(UserRole.user_id == user.id).first()
                    has_grp_role = (
                        db.query(GroupRole).filter(GroupRole.group_id.in_(list(target_gids))).first()
                        if target_gids
                        else None
                    )
                    if not has_role and not has_grp_role:
                        viewer = (
                            db.query(Role)
                            .filter(Role.organization_id == conn_row.organization_id, Role.slug == "report_viewer")
                            .first()
                        )
                        if viewer:
                            db.add(UserRole(user_id=user.id, role_id=viewer.id))

            # Deactivate stale AD accounts no longer present in directory / selected_groups
            if sync_type in ("full", "manual", "scheduled"):
                stale_exts = (
                    db.query(ExternalIdentity)
                    .filter(
                        ExternalIdentity.directory_connection_id == conn_row.id,
                        ExternalIdentity.provider_type == "active_directory",
                    )
                    .all()
                )
                for st_ext in stale_exts:
                    if st_ext.external_id in seen_ext_ids:
                        continue
                    stale_user = (
                        db.query(User)
                        .filter(
                            User.id == st_ext.user_id,
                            User.organization_id == conn_row.organization_id,
                            User.auth_source == "active_directory",
                            User.is_active == True,
                        )
                        .first()
                    )
                    if stale_user:
                        stale_user.is_active = False
                        _revoke_sessions(db, stale_user.id)
                        deactivated += 1

            conn_row.last_sync_at = datetime.now(timezone.utc)
            conn_row.last_sync_status = "succeeded"

            job.status = "succeeded"
            job.users_imported = imported
            job.users_updated = updated
            job.users_deactivated = deactivated
            job.groups_synced = groups_synced
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
            permission_resolver.invalidate_all()

            return {
                "status": "succeeded",
                "job_id": job.id,
                "users_imported": imported,
                "users_updated": updated,
                "users_deactivated": deactivated,
                "groups_synced": groups_synced,
            }
        except Exception as exc:
            db.rollback()
            job_row = db.query(DirectorySyncJob).filter(DirectorySyncJob.id == job.id).first()
            if job_row:
                job_row.status = "failed"
                job_row.error_message = str(exc)
                job_row.finished_at = datetime.now(timezone.utc)
            conn_db = db.query(DirectoryConnection).filter(DirectoryConnection.id == conn_row.id).first()
            if conn_db:
                conn_db.last_sync_status = "failed"
            db.commit()
            raise
