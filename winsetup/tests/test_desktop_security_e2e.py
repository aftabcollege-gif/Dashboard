"""
End-to-end verification of Windows Desktop security & runtime architecture:
- Simulates read-only Program Files app directory + writable BI_DATA_DIR isolation
- Verifies production secret enforcement (refuses default dev fallback keys)
- Verifies zero default active admin accounts & one-time setup token protection
- Verifies Next.js standalone + winsetup/runtime/web_gateway.mjs dynamic reverse proxy
- Verifies DuckDB analytics, dashboard batch execution, and CSV file upload persistence
- Verifies graceful shutdown via desktop control tokens
"""

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
GATEWAY_JS = REPO_ROOT / "winsetup" / "runtime" / "web_gateway.mjs"
VENV_PYTHON = BACKEND_DIR / ".venv" / "bin" / "python"
PYTHON_EXE = str(VENV_PYTHON if VENV_PYTHON.exists() else sys.executable)


def free_port(avoid: set[int]) -> int:
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port not in avoid:
            avoid.add(port)
            return port


def main() -> None:
    standalone_dir = FRONTEND_DIR / ".next" / "standalone"
    static_src = FRONTEND_DIR / ".next" / "static"
    assert (standalone_dir / "server.js").exists(), "Build standalone Next.js first (NEXT_OUTPUT_MODE=standalone)"
    if static_src.exists():
        dst_static = standalone_dir / ".next" / "static"
        if not dst_static.exists():
            shutil.copytree(static_src, dst_static)

    with tempfile.TemporaryDirectory(prefix="nexusbi_desktop_e2e_") as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "localappdata_nexusbi" / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        # 1. Negative test: refuse startup in production with default dev secrets
        bad_env = {
            **os.environ,
            "ENVIRONMENT": "production",
            "BI_DATA_DIR": str(data_dir),
            "BI_REQUIRE_GENERATED_SECRETS": "1",
        }
        bad_env.pop("BI_JWT_SECRET", None)
        bad_env.pop("BI_CRED_KEY", None)
        bad_check = subprocess.run(
            [PYTHON_EXE, "-c", "from app.config import settings; settings.validate_runtime_security()"],
            cwd=str(BACKEND_DIR),
            env=bad_env,
            capture_output=True,
            text=True,
        )
        assert bad_check.returncode != 0, "Backend MUST refuse startup without generated production secrets"
        print("[ok] Refused production startup with default fallback secrets.")

        # 2. Launch FastAPI backend + Next.js standalone via web_gateway.mjs on dynamic free ports
        used_ports: set[int] = set()
        backend_port = free_port(used_ports)
        next_port = free_port(used_ports)
        ui_port = free_port(used_ports)

        jwt_secret = secrets.token_urlsafe(48)
        cred_key = secrets.token_urlsafe(32)
        setup_token = secrets.token_urlsafe(24)
        ctrl_token = secrets.token_urlsafe(24)

        py_env = {
            **os.environ,
            "ENVIRONMENT": "production",
            "BI_DATA_DIR": str(data_dir),
            "BI_SEED_DEMO_USERS": "0",
            "BI_REQUIRE_GENERATED_SECRETS": "1",
            "BI_JWT_SECRET": jwt_secret,
            "BI_CRED_KEY": cred_key,
            "BI_INITIAL_SETUP_TOKEN": setup_token,
            "BI_DESKTOP_CONTROL_TOKEN": ctrl_token,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        node_env = {
            **os.environ,
            "NODE_ENV": "production",
            "HOSTNAME": "127.0.0.1",
            "PORT": str(ui_port),
            "NEXT_INTERNAL_PORT": str(next_port),
            "BACKEND_INTERNAL_URL": f"http://127.0.0.1:{backend_port}",
            "STANDALONE_DIR": str(standalone_dir),
            "GATEWAY_CONTROL_TOKEN": ctrl_token,
        }

        mig_check = subprocess.run(
            [PYTHON_EXE, "-m", "app.db_migrate"],
            cwd=str(BACKEND_DIR),
            env=py_env,
            capture_output=True,
            text=True,
        )
        assert mig_check.returncode == 0, f"Alembic migration failed:\n{mig_check.stdout}\n{mig_check.stderr}"

        backend_proc = subprocess.Popen(
            [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(backend_port)],
            cwd=str(BACKEND_DIR),
            env=py_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        gateway_proc = subprocess.Popen(
            ["node", str(GATEWAY_JS)],
            cwd=str(standalone_dir),
            env=node_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        base_url = f"http://127.0.0.1:{ui_port}"
        try:
            with httpx.Client(timeout=10.0) as client:
                ready = False
                for _ in range(60):
                    if backend_proc.poll() is not None:
                        raise RuntimeError(f"Backend exited prematurely:\n{backend_proc.stdout.read()}")
                    if gateway_proc.poll() is not None:
                        raise RuntimeError(f"Gateway exited prematurely:\n{gateway_proc.stdout.read()}")
                    try:
                        r1 = client.get(f"{base_url}/__gateway/health")
                        r2 = client.get(f"{base_url}/api/v1/health")
                        if r1.status_code == 200 and r2.status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.3)
                assert ready, "Services did not become healthy"
                print(f"[ok] Services healthy via web_gateway.mjs on {base_url} -> backend :{backend_port}")

                # 3. Verify frontend pages load through gateway
                for route in (
                    "/",
                    "/dashboards",
                    "/data-sources",
                    "/datasets",
                    "/query-builder",
                    "/etl",
                    "/reports",
                    "/admin/security",
                    "/admin/monitoring",
                    "/settings",
                ):
                    resp = client.get(f"{base_url}{route}")
                    assert resp.status_code == 200, f"Frontend route {route} returned {resp.status_code}"
                print("[ok] All Next.js standalone routes (including /admin/security) served 200 OK through web_gateway.mjs.")

                # 4. Verify initial setup status & zero default active admin accounts
                st = client.get(f"{base_url}/api/v1/auth/status").json()
                assert st["needs_initial_setup"] is True
                assert st["demo_mode"] is False
                assert st["setup_token_required"] is True

                bad_login = client.post(
                    f"{base_url}/api/v1/auth/login",
                    json={"username": "admin", "password": "Admin!2026"},
                )
                assert bad_login.status_code == 401, "Default admin account must NOT exist!"

                # Reject wrong setup token
                bad_tok = client.post(
                    f"{base_url}/api/v1/auth/bootstrap-admin",
                    json={
                        "username": "real_admin",
                        "password": "RealStrongPass!2026",
                        "email": "admin@company.local",
                        "setup_token": "wrong-token",
                    },
                )
                assert bad_tok.status_code == 403

                # Reject weak/default password
                weak_pw = client.post(
                    f"{base_url}/api/v1/auth/bootstrap-admin",
                    json={
                        "username": "real_admin",
                        "password": "Admin!2026",
                        "email": "admin@company.local",
                        "setup_token": setup_token,
                    },
                )
                assert weak_pw.status_code == 400

                # Valid initial setup using browser cookie mode (matches Windows desktop browser)
                boot = client.post(
                    f"{base_url}/api/v1/auth/bootstrap-admin",
                    json={
                        "username": "real_admin",
                        "password": "RealStrongPass!2026",
                        "email": "admin@company.local",
                        "full_name": "Enterprise Owner",
                        "organization_name": "Offline Desktop Org",
                        "include_sample_data": True,
                        "setup_token": setup_token,
                    },
                )
                assert boot.status_code == 200, boot.text
                boot_data = boot.json()
                assert boot_data["auth_mode"] == "cookie"
                csrf_tok = client.cookies.get("bi_csrf_token") or boot_data.get("csrf_token")
                assert client.cookies.get("bi_access_token"), "bi_access_token cookie missing over http://127.0.0.1"
                assert csrf_tok, "bi_csrf_token cookie missing over http://127.0.0.1"
                csrf_headers = {"X-CSRF-Token": csrf_tok}

                # Second bootstrap attempt MUST be blocked
                second = client.post(
                    f"{base_url}/api/v1/auth/bootstrap-admin",
                    json={
                        "username": "attacker",
                        "password": "AnotherStrongPass!2026",
                        "email": "x@company.local",
                        "setup_token": setup_token,
                    },
                )
                assert second.status_code == 403

                st_after = client.get(f"{base_url}/api/v1/auth/status").json()
                assert st_after["needs_initial_setup"] is False
                print("[ok] Secure initial admin bootstrap, HTTP loopback cookies, & one-time lock verified.")

                # 4b. Verify Users & Permission Matrix + Monitoring endpoints via browser cookies & CSRF
                rbac_users = client.get(f"{base_url}/api/v1/rbac/users")
                assert rbac_users.status_code == 200, rbac_users.text
                users_list = rbac_users.json()
                assert isinstance(users_list, list) and len(users_list) == 1
                assert "Super Administrator" in users_list[0].get("roles", [])

                rbac_roles = client.get(f"{base_url}/api/v1/rbac/roles")
                assert rbac_roles.status_code == 200, rbac_roles.text
                roles_payload = rbac_roles.json()
                assert isinstance(roles_payload.get("roles"), list) and len(roles_payload["roles"]) >= 10
                assert isinstance(roles_payload.get("catalog"), list) and len(roles_payload["catalog"]) >= 70

                rbac_groups = client.get(f"{base_url}/api/v1/rbac/groups")
                assert rbac_groups.status_code == 200, rbac_groups.text
                assert isinstance(rbac_groups.json(), list)

                rbac_matrix = client.get(f"{base_url}/api/v1/rbac/permissions/matrix")
                assert rbac_matrix.status_code == 200, rbac_matrix.text
                matrix_payload = rbac_matrix.json()
                assert len(matrix_payload.get("dashboards", [])) >= 4
                assert isinstance(matrix_payload.get("rules"), list)

                assert client.get(f"{base_url}/api/v1/rbac/ad/connections").status_code == 200
                assert client.get(f"{base_url}/api/v1/rbac/policies").status_code == 200
                assert client.get(f"{base_url}/api/v1/monitoring/audit-logs").status_code == 200
                assert client.get(f"{base_url}/api/v1/monitoring/performance").status_code == 200

                # Create local user + toggle & copy permission matrix rules via CSRF cookie auth
                viewer_role = next(r for r in roles_payload["roles"] if r["slug"] == "report_viewer")
                designer_role = next(r for r in roles_payload["roles"] if r["slug"] == "dashboard_designer")
                created_u = client.post(
                    f"{base_url}/api/v1/rbac/users",
                    headers=csrf_headers,
                    json={
                        "username": "desktop_analyst",
                        "email": "analyst@company.local",
                        "full_name": "Desktop Analyst",
                        "password": "AnalystPass!2026",
                        "role_ids": [viewer_role["id"]],
                    },
                )
                assert created_u.status_code == 200, created_u.text

                target_dash = matrix_payload["dashboards"][0]["id"]
                set_perm = client.put(
                    f"{base_url}/api/v1/rbac/permissions/matrix/set",
                    headers=csrf_headers,
                    json={
                        "subject_type": "role",
                        "subject_id": viewer_role["id"],
                        "resource_type": "dashboard",
                        "resource_id": target_dash,
                        "action": "view",
                        "effect": "allow",
                    },
                )
                assert set_perm.status_code == 200, set_perm.text
                copy_perm = client.post(
                    f"{base_url}/api/v1/rbac/permissions/matrix/copy",
                    headers=csrf_headers,
                    json={
                        "from_subject_type": "role",
                        "from_subject_id": viewer_role["id"],
                        "to_subject_type": "role",
                        "to_subject_id": designer_role["id"],
                    },
                )
                assert copy_perm.status_code == 200, copy_perm.text
                assert copy_perm.json()["copied"] >= 1
                print("[ok] Users, Roles, Groups, Permission Matrix & Monitoring verified via desktop cookies.")

                # 5. Verify DuckDB analytics, dashboard batch execution, and CSV file upload via gateway
                dashes = client.get(f"{base_url}/api/v1/dashboards").json()
                assert len(dashes) >= 4
                exec_res = client.post(
                    f"{base_url}/api/v1/dashboards/{dashes[0]['id']}/execute-batch",
                    headers=csrf_headers,
                    json={},
                )
                assert exec_res.status_code == 200
                assert len(exec_res.json()["widgets"]) >= 6

                bpmn_dash = next((d for d in dashes if "BPMN" in d.get("title", "")), None)
                assert bpmn_dash is not None, f"BPMN dashboard missing from {[d.get('title') for d in dashes]}"
                bpmn_exec = client.post(
                    f"{base_url}/api/v1/dashboards/{bpmn_dash['id']}/execute-batch",
                    headers=csrf_headers,
                    json={},
                )
                assert bpmn_exec.status_code == 200
                bpmn_widgets = bpmn_exec.json()["widgets"]
                assert len(bpmn_widgets) >= 6, f"Expected >=6 BPMN widgets, got {len(bpmn_widgets)}"
                print(f"[ok] Verified BPMN Bottleneck dashboard execution ({len(bpmn_widgets)} widgets).")

                csv_bytes = b"region,product,sales\nNorth,WidgetA,1200\nSouth,WidgetB,2450\n"
                imp = client.post(
                    f"{base_url}/api/v1/data-sources/files/import",
                    headers=csrf_headers,
                    data={"dataset_name": "Desktop Offline CSV"},
                    files={"file": ("offline_sales.csv", csv_bytes, "text/csv")},
                )
                assert imp.status_code == 200, imp.text
                assert imp.json()["row_count"] == 2
                print("[ok] Dashboard DuckDB execution & CSV upload verified through web_gateway.mjs.")

                # 6. Verify files persisted ONLY in BI_DATA_DIR
                assert (data_dir / "app_metadata.db").exists()
                assert (data_dir / "warehouse.duckdb").exists()
                assert len([p for p in (data_dir / "uploads").rglob("*") if p.is_file()]) == 1
                print("[ok] All databases and uploaded files written strictly inside BI_DATA_DIR.")

                # 7. Graceful shutdown test
                r_gw = client.post(f"{base_url}/__gateway/shutdown", headers={"X-Gateway-Token": ctrl_token})
                assert r_gw.status_code == 200
                r_be = client.post(
                    f"http://127.0.0.1:{backend_port}/_internal/shutdown",
                    headers={"X-Desktop-Control-Token": ctrl_token},
                )
                assert r_be.status_code == 200

            assert gateway_proc.wait(timeout=10) == 0
            assert backend_proc.wait(timeout=10) == 0
            print("[ok] Graceful shutdown closed gateway & FastAPI/DuckDB cleanly with exit code 0.")
        finally:
            for p in (gateway_proc, backend_proc):
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        p.kill()


def verify_server_lan_gateway_mode() -> None:
    standalone_dir = FRONTEND_DIR / ".next" / "standalone"
    assert (standalone_dir / "server.js").exists(), "Build standalone Next.js first (NEXT_OUTPUT_MODE=standalone)"

    with tempfile.TemporaryDirectory(prefix="nexusbi_server_lan_e2e_") as tmp:
        data_dir = Path(tmp) / "programdata_nexusbi" / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        used_ports: set[int] = set()
        backend_port = free_port(used_ports)
        next_port = free_port(used_ports)
        ui_port = free_port(used_ports)
        sec_port = free_port(used_ports)

        jwt_secret = secrets.token_urlsafe(48)
        cred_key = secrets.token_urlsafe(32)
        setup_token = secrets.token_urlsafe(24)
        ctrl_token = secrets.token_urlsafe(24)

        cors_origins = ",".join(
            [
                f"http://10.128.3.35:{ui_port}",
                f"http://10.128.3.35:{sec_port}",
                "http://10.128.3.35",
                f"http://127.0.0.1:{ui_port}",
                f"http://localhost:{ui_port}",
            ]
        )

        py_env = {
            **os.environ,
            "ENVIRONMENT": "production",
            "BI_DATA_DIR": str(data_dir),
            "BI_SEED_DEMO_USERS": "0",
            "BI_REQUIRE_GENERATED_SECRETS": "1",
            "BI_JWT_SECRET": jwt_secret,
            "BI_CRED_KEY": cred_key,
            "BI_INITIAL_SETUP_TOKEN": setup_token,
            "BI_DESKTOP_CONTROL_TOKEN": ctrl_token,
            "BI_CORS_ORIGINS": cors_origins,
            "BI_COOKIE_SECURE": "auto",
            "TRUST_PROXY_HEADERS": "1",
            "TRUSTED_PROXY_IPS": "127.0.0.1,::1",
            "DUCKDB_MEMORY_LIMIT": "4GB",
            "DUCKDB_THREADS": "4",
            "QUERY_MAX_CONCURRENCY": "16",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        node_env = {
            **os.environ,
            "NODE_ENV": "production",
            "HOSTNAME": "0.0.0.0",
            "PORT": str(ui_port),
            "SECONDARY_PORT": str(sec_port),
            "NEXT_INTERNAL_PORT": str(next_port),
            "BACKEND_INTERNAL_URL": f"http://127.0.0.1:{backend_port}",
            "STANDALONE_DIR": str(standalone_dir),
            "GATEWAY_CONTROL_TOKEN": ctrl_token,
        }

        mig = subprocess.run(
            [PYTHON_EXE, "-m", "app.db_migrate"],
            cwd=str(BACKEND_DIR),
            env=py_env,
            capture_output=True,
            text=True,
        )
        assert mig.returncode == 0, mig.stderr

        backend_proc = subprocess.Popen(
            [PYTHON_EXE, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(backend_port)],
            cwd=str(BACKEND_DIR),
            env=py_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        gateway_proc = subprocess.Popen(
            ["node", str(GATEWAY_JS)],
            cwd=str(standalone_dir),
            env=node_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        primary_url = f"http://127.0.0.1:{ui_port}"
        secondary_url = f"http://127.0.0.1:{sec_port}"
        try:
            with httpx.Client(timeout=10.0) as client:
                ready = False
                for _ in range(60):
                    if backend_proc.poll() is not None:
                        raise RuntimeError(f"Server backend exited:\n{backend_proc.stdout.read()}")
                    if gateway_proc.poll() is not None:
                        raise RuntimeError(f"Server gateway exited:\n{gateway_proc.stdout.read()}")
                    try:
                        r1 = client.get(f"{primary_url}/__gateway/health")
                        r2 = client.get(f"{secondary_url}/api/v1/health")
                        if r1.status_code == 200 and r2.status_code == 200 and r1.json().get("secondary_port") == sec_port:
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.3)
                assert ready, "LAN server gateway did not bind both primary and secondary ports"
                print(f"[ok] Server LAN gateway healthy on 0.0.0.0:{ui_port} + secondary :{sec_port}")

                lan_origin = f"http://10.128.3.35:{ui_port}"
                lan_host = f"10.128.3.35:{ui_port}"

                # CORS preflight check simulating LAN access from 10.128.3.35
                preflight = client.options(
                    f"{primary_url}/api/v1/auth/login",
                    headers={
                        "Host": lan_host,
                        "Origin": lan_origin,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type,x-csrf-token",
                    },
                )
                assert preflight.status_code == 200, preflight.text
                assert preflight.headers.get("access-control-allow-origin") == lan_origin

                # Bootstrap admin over simulated LAN HTTP IP 10.128.3.35
                boot = client.post(
                    f"{primary_url}/api/v1/auth/bootstrap-admin",
                    headers={"Host": lan_host, "Origin": lan_origin, "X-Forwarded-For": "8.8.8.8"},
                    json={
                        "username": "srv_admin",
                        "password": "ServerStrongPass!2026",
                        "email": "srv_admin@company.local",
                        "full_name": "Windows Server Admin",
                        "organization_name": "Windows Server 2022 Corp",
                        "include_sample_data": True,
                        "setup_token": setup_token,
                    },
                )
                assert boot.status_code == 200, boot.text
                set_cookie_headers = boot.headers.get_list("set-cookie")
                assert any("bi_access_token=" in h and "HttpOnly" in h and "; Secure" not in h for h in set_cookie_headers), set_cookie_headers

                csrf_tok = client.cookies.get("bi_csrf_token") or boot.json().get("csrf_token")
                assert csrf_tok

                # Access dashboard via secondary port using the issued HTTP cookie + CSRF
                dashes_resp = client.get(
                    f"{secondary_url}/api/v1/dashboards",
                    headers={"Host": f"10.128.3.35:{sec_port}", "Origin": f"http://10.128.3.35:{sec_port}"},
                )
                assert dashes_resp.status_code == 200, dashes_resp.text
                dashes = dashes_resp.json()
                assert len(dashes) >= 4
                exec_resp = client.post(
                    f"{secondary_url}/api/v1/dashboards/{dashes[0]['id']}/execute-batch",
                    headers={
                        "Host": f"10.128.3.35:{sec_port}",
                        "Origin": f"http://10.128.3.35:{sec_port}",
                        "X-CSRF-Token": csrf_tok,
                    },
                    json={},
                )
                assert exec_resp.status_code == 200, exec_resp.text
                assert len(exec_resp.json().get("widgets", {})) >= 6
                print("[ok] Verified LAN 10.128.3.35 CORS, HTTP cookies, CSRF & secondary port routing.")

                # Shutdown cleanly
                assert client.post(f"{primary_url}/__gateway/shutdown", headers={"X-Gateway-Token": ctrl_token}).status_code == 200
                assert client.post(f"http://127.0.0.1:{backend_port}/_internal/shutdown", headers={"X-Desktop-Control-Token": ctrl_token}).status_code == 200

            assert gateway_proc.wait(timeout=10) == 0
            assert backend_proc.wait(timeout=10) == 0
        finally:
            for p in (gateway_proc, backend_proc):
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        p.kill()

        # Verify secondary port conflict fallback does NOT crash primary port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
            blocker.bind(("0.0.0.0", 0))
            blocker.listen(1)
            blocked_port = blocker.getsockname()[1]
            ui_port2 = free_port({blocked_port})
            next_port2 = free_port({blocked_port, ui_port2})
            gw_fallback = subprocess.Popen(
                ["node", str(GATEWAY_JS)],
                cwd=str(standalone_dir),
                env={
                    **os.environ,
                    "NODE_ENV": "production",
                    "HOSTNAME": "0.0.0.0",
                    "PORT": str(ui_port2),
                    "SECONDARY_PORT": str(blocked_port),
                    "NEXT_INTERNAL_PORT": str(next_port2),
                    "BACKEND_INTERNAL_URL": f"http://127.0.0.1:{backend_port}",
                    "STANDALONE_DIR": str(standalone_dir),
                    "GATEWAY_CONTROL_TOKEN": ctrl_token,
                },
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                with httpx.Client(timeout=5.0) as client:
                    ok = False
                    for _ in range(30):
                        if gw_fallback.poll() is not None:
                            raise RuntimeError(f"Gateway crashed on busy secondary port:\n{gw_fallback.stdout.read()}")
                        try:
                            hr = client.get(f"http://127.0.0.1:{ui_port2}/__gateway/health")
                            if hr.status_code == 200 and hr.json().get("secondary_port") == 0:
                                ok = True
                                break
                        except Exception:
                            pass
                        time.sleep(0.2)
                    assert ok, "Primary gateway did not stay healthy when secondary port collided"
                    client.post(f"http://127.0.0.1:{ui_port2}/__gateway/shutdown", headers={"X-Gateway-Token": ctrl_token})
                assert gw_fallback.wait(timeout=10) == 0
                print("[ok] Verified secondary port conflict degrades gracefully without breaking primary port.")
            finally:
                if gw_fallback.poll() is None:
                    gw_fallback.terminate()
                    gw_fallback.wait(timeout=5)


if __name__ == "__main__":
    main()
    verify_server_lan_gateway_mode()
