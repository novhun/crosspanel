"""Checks that a hosting customer can't reach the host or other customers.

Run from backend/:  venv/bin/python -m unittest discover tests
Uses a temporary database and folders. Nothing on this machine is changed.
Set TEST_MARIADB_PORT (root, no password, 127.0.0.1) to also run the SQL on a throwaway server.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

TMP = os.path.realpath(tempfile.mkdtemp(prefix="cp_test_"))
os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{TMP}/t.db", DATA_DIR=TMP, PROJECTS_DIR=f"{TMP}/projects", SECRET_KEY="test-only-secret-key-for-unit-tests")

import httpx  # noqa: E402
from sqlalchemy.future import select  # noqa: E402

from app.controllers import database_controller, terminal_controller  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.database import AsyncSessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.settings import DeployedApp, ManagedDatabase, SubAccount, Website  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import sub_account_guard  # noqa: E402
from app.services.auth_service import AuthService  # noqa: E402

PORT = os.environ.get("TEST_MARIADB_PORT")
WWW = f"{TMP}/www"
PW = "long-enough-pw1"


class Isolation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        assert settings.PROJECTS_DIR.startswith(TMP) and TMP in str(engine.url)
        await init_db()
        self.sql = []

        async def run_sql(sql, **_):
            self.sql.append(sql)
            if not PORT:
                return {"success": True, "stdout": "", "stderr": ""}
            done = subprocess.run(["mariadb", "--no-defaults", "-h127.0.0.1", f"-P{PORT}", "-uroot", "--batch"], input=sql, capture_output=True, text=True)
            return {"success": done.returncode == 0, "stdout": done.stdout, "stderr": done.stderr}

        async def no_live(**_):
            return {"databases": [], "reachable_engines": [], "users": [], "auth_warnings": []}

        for patch in (
            mock.patch.object(database_controller, "_run_mariadb_admin_sql", run_sql),
            mock.patch.object(database_controller, "get_live_inventory", no_live),
            mock.patch.object(sub_account_guard, "WEB_ROOT", WWW),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        shutil.rmtree(WWW, ignore_errors=True)
        if PORT:
            await run_sql("DROP DATABASE IF EXISTS ann_db; DROP DATABASE IF EXISTS ann_two; DROP USER IF EXISTS ann_user@localhost, ann_user@'%';")
        self.sql.clear()

        async with AsyncSessionLocal() as db:
            for model in (User, SubAccount, Website, DeployedApp, ManagedDatabase):
                for row in (await db.execute(select(model))).scalars().all():
                    await db.delete(row)
            await db.commit()
            os.makedirs(f"{WWW}/bob.example.com", exist_ok=True)
            with open(f"{WWW}/bob.example.com/secret.txt", "w") as f:
                f.write("bob")
            os.makedirs(f"{settings.PROJECTS_DIR}/sqlite_dbs", exist_ok=True)
            os.makedirs(f"{settings.PROJECTS_DIR}/annapp", exist_ok=True)
            for name, role, status in (("boss", "Administrator", "active"), ("ann", "SubAccount", "active"), ("bob", "SubAccount", "active"), ("gone", "Operator", "disabled")):
                db.add(User(username=name, email=f"{name}@x.local", display_name=name, password_hash="x", role=role, status=status))
            db.add(SubAccount(name="ann", email="ann@x.local", enabled=True, sites=9, databases=9, deployments=9, resources=json.dumps(["annapp"])))
            db.add(SubAccount(name="bob", email="bob@x.local", enabled=True, sites=9, databases=9, deployments=9, resources=json.dumps(["bob.example.com", "bobapp", "bob_db"])))
            db.add(Website(domain="bob.example.com", root=f"{WWW}/bob.example.com"))
            db.add(DeployedApp(name="bobapp", template_name="git-repo", domain="app.bob.example.com"))
            db.add(DeployedApp(name="annapp", template_name="git-repo"))
            db.add(ManagedDatabase(name="bob_db", engine="MariaDB", user="bob_user", db_password="bob-secret", connection_string="x", host="127.0.0.1", port=3306))
            await db.commit()
            self.tokens = {u.username: AuthService.create_jwt_token(u) for u in (await db.execute(select(User))).scalars().all()}
            self.half_2fa = AuthService.create_2fa_temp_token((await db.execute(select(User).where(User.username == "boss"))).scalar_one())
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    async def asyncTearDown(self):
        await self.http.aclose()
        await engine.dispose()

    async def call(self, method, path, body=None, who="ann", **kw):
        return await self.http.request(method, f"/api{path}", json=body, headers={"Authorization": f"Bearer {self.tokens[who]}", **kw.pop("headers", {})}, **kw)

    async def refused(self, method, path, body=None, codes=(400, 403), **kw):
        res = await self.call(method, path, body, **kw)
        self.assertIn(res.status_code, codes, f"{method} {path} {body}: {res.text[:200]}")

    async def ok(self, method, path, body=None, **kw):
        res = await self.call(method, path, body, **kw)
        self.assertEqual(res.status_code, 200, f"{method} {path} {body}: {res.text[:300]}")
        return res.json()

    async def test_host_routes_are_staff_only(self):
        for method, path, body in (
            ("GET", "/system/processes", None), ("POST", "/system/processes/99999999/kill", None), ("GET", "/system/logs", None), ("GET", "/system/status", None),
            ("GET", "/users", None), ("GET", "/users/1", None), ("POST", "/database/query", {"engine": "SQLite", "query": "select 1"}),
            ("POST", "/database/login-session", {"engine": "SQLite"}), ("POST", "/database/test-connection", {"engine": "SQLite", "host": "127.0.0.1", "port": 1}),
            ("POST", "/database/launch-phpmyadmin", None), ("GET", "/database/status", None),
        ):
            await self.refused(method, path, body, codes=(403,))
        await self.ok("GET", "/users", who="boss")
        await self.ok("POST", "/database/login-session", {"engine": "SQLite"}, who="boss")
        self.assertEqual((await self.call("POST", "/system/processes/99999999/kill", who="boss")).status_code, 404)

    async def test_terminal_is_for_active_staff(self):
        async def shell(token, as_sub=0):
            user, sub = await terminal_controller._terminal_identity(AuthService.decode_jwt_token(token) if token else None, as_sub)
            if not user:
                return "refused"
            if sub is None:
                return "host"
            problem = terminal_controller._customer_shell_problem(sub)
            return f"customer:{sub.name}" + (":blocked" if problem else "")

        got = {name: await shell(token) for name, token in self.tokens.items()}
        # Customers never get a host shell; without a server user account their shell is blocked.
        self.assertEqual(got, {"boss": "host", "ann": "customer:ann:blocked", "bob": "customer:bob:blocked", "gone": "refused"})
        self.assertEqual(await shell(self.half_2fa), "refused")
        self.assertEqual(await shell(None), "refused")
        async with AsyncSessionLocal() as db:
            bob_id = (await db.execute(select(SubAccount).where(SubAccount.name == "bob"))).scalar_one().id
        # Only an administrator may open another customer's shell; a customer asking for bob still gets their own.
        self.assertEqual(await shell(self.tokens["boss"], bob_id), "customer:bob:blocked")
        self.assertEqual(await shell(self.tokens["ann"], bob_id), "customer:ann:blocked")
        self.assertEqual(await shell(self.tokens["gone"], bob_id), "refused")

    async def test_email_cannot_be_changed_to_another_accounts(self):
        await self.refused("PUT", "/auth/profile", {"email": "other@x.local"})
        await self.ok("PUT", "/auth/profile", {"display_name": "Ann", "email": "ann@x.local"})

    async def test_website_folder_stays_inside_the_account(self):
        site = {"domain": "ann.example.com"}
        for root in ("/", "/etc", TMP, WWW + "/bob.example.com", settings.PROJECTS_DIR, settings.PROJECTS_DIR + "/sqlite_dbs", WWW + "/ann.example.com/../bob.example.com"):
            await self.refused("POST", "/websites", {**site, "root": root})
        created = await self.ok("POST", "/websites", {**site, "root": "", "serverConfigs": {"Nginx": "evil"}})
        self.assertEqual(created["root"], f"{WWW}/ann.example.com")
        self.assertNotIn("evil", json.dumps(created))
        await self.refused("PUT", f"/websites/{created['id']}", {**site, "root": "/"})
        await self.ok("PUT", f"/websites/{created['id']}", {**site, "root": created["root"]})
        await self.refused("POST", f"/websites/{created['id']}/apply-config", {"config": "server { server_name x; }"}, codes=(403,))
        for domain in ("bob_db", "bobapp", "app.bob.example.com", "a b.com", "x.com;evil", "../x.com"):
            await self.refused("PUT", f"/websites/{created['id']}", {"domain": domain, "root": created["root"]})
            await self.refused("POST", f"/websites/{created['id']}/connect-domain", {"domain": domain})
        await self.ok("POST", "/websites", {"domain": "app.ann.example.com", "root": settings.PROJECTS_DIR + "/annapp"})
        await self.ok("POST", "/websites", {"domain": "boss.example.com", "root": "/srv/anything"}, who="boss")

    async def test_files_check_every_path(self):
        site = await self.ok("POST", "/websites", {"domain": "ann.example.com", "root": ""})
        home, bob = site["root"], f"{WWW}/bob.example.com"
        os.makedirs(home, exist_ok=True)
        await self.ok("POST", "/files/write", {"path": f"{home}/a.txt", "content": "/etc/passwd"})
        for path, body in (
            ("rename", {"old_path": f"{bob}/secret.txt", "new_path": f"{home}/s"}), ("copy", {"source_paths": [f"{bob}/secret.txt"], "destination_dir": home}),
            ("move", {"source_paths": [f"{home}/a.txt"], "destination_dir": bob}), ("zip", {"source_path": home, "target_zip": f"{bob}/x.zip"}),
            ("unzip", {"zip_path": f"{home}/x.zip", "extract_to": bob}), ("delete", {"paths": [f"{bob}/secret.txt"]}), ("write", {"path": f"{bob}/x", "content": ""}),
        ):
            await self.refused("POST", f"/files/{path}", body, codes=(403,))
        sneaky = await self.http.post("/api/files/write", content=json.dumps({"path": f"{bob}/x", "content": ""}), headers={"Authorization": f"Bearer {self.tokens['ann']}", "Content-Type": "application/x+json"})
        self.assertEqual(sneaky.status_code, 403)
        for folder, code in ((bob, 403), (home, 200)):
            res = await self.call("POST", "/files/upload", data={"target_dir": folder}, files={"files": ("up.txt", b"hi")})
            self.assertEqual(res.status_code, code, res.text)
        self.assertEqual(os.listdir(bob), ["secret.txt"])
        await self.ok("POST", "/files/rename", {"old_path": f"{home}/a.txt", "new_path": f"{home}/b.txt"})
        await self.ok("POST", "/files/copy", {"source_paths": [f"{bob}/secret.txt"], "destination_dir": home}, who="boss")

    async def test_deployments_cannot_claim_names_or_folders(self):
        async with AsyncSessionLocal() as db:
            app_id = (await db.execute(select(DeployedApp.id).where(DeployedApp.name == "annapp"))).scalar_one()
        for body in ({"name": "sqlite_dbs"}, {"name": "backups"}, {"name": "bob_db"}, {"domain": "bob.example.com"}, {"domain": "app.bob.example.com"}):
            await self.refused("PUT", f"/deploy/apps/{app_id}/settings", body)
            await self.refused("POST", "/deploy/zip-url", {"name": "newapp", "zip_url": "http://127.0.0.1:1/x.zip", **body})

    async def create_db(self, **kw):
        return await self.call("POST", "/database/create", {"name": "ann_db", "engine": "MariaDB", "user": "ann_user", "password": PW, **kw})

    async def test_database_creation_cannot_take_over_anything(self):
        for bad in (
            {"name": "mysql"}, {"name": "bob_db"}, {"name": "bobapp"}, {"user": "bob_user"}, {"user": "root"}, {"password": ""},
            {"password": "\\'; DROP USER root; -- "}, {"password": "a$$; select 1; $$b"}, {"password": "two\nlines-here"},
        ):
            res = await self.create_db(**bad)
            self.assertIn(res.status_code, (400, 403), f"{bad}: {res.text}")
        self.assertEqual(self.sql, [])
        res = await self.create_db()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn("ALTER USER", self.sql[0])
        self.assertNotIn("CREATE USER IF NOT EXISTS", self.sql[0])
        self.assertIn("`ann\\_db`.*", self.sql[0])
        # Own database again, with a new password, still works. So does a second one for the same user.
        self.assertEqual((await self.create_db(password="another-long-pw")).status_code, 200)
        self.assertEqual((await self.create_db(name="ann_two")).status_code, 200)
        for name in ("ann_db", "ann_two"):
            await self.ok("DELETE", f"/database/{name}")
        self.assertEqual((await self.create_db()).status_code, 200)

    @unittest.skipUnless(PORT, "needs TEST_MARIADB_PORT")
    async def test_database_server_refuses_what_the_panel_does_not_know(self):
        def root(sql):
            return subprocess.run(["mariadb", "--no-defaults", "-h127.0.0.1", f"-P{PORT}", "-uroot", "-N", "--batch"], input=sql, capture_output=True, text=True).stdout
        root("DROP DATABASE IF EXISTS annxdb; DROP DATABASE IF EXISTS hidden; DROP USER IF EXISTS h_user@localhost, h_user@'%', old@'%', old@localhost;"
             "CREATE DATABASE hidden; CREATE DATABASE annxdb; CREATE USER old@localhost IDENTIFIED BY 'old-password'; CREATE USER old@'%' IDENTIFIED BY 'old-password';")
        before = root("SHOW CREATE USER old@localhost;")
        self.assertEqual((await self.create_db(name="hidden", user="h_user")).status_code, 400)
        self.assertEqual((await self.create_db(user="old")).status_code, 400)
        self.assertEqual(root("SHOW CREATE USER old@localhost;"), before)
        res = await self.create_db()
        self.assertEqual(res.status_code, 200, res.text)
        seen = subprocess.run(["mariadb", "--no-defaults", "-h127.0.0.1", f"-P{PORT}", "-uann_user", f"-p{PW}", "-N", "--batch", "-e", "SHOW DATABASES"], capture_output=True, text=True)
        self.assertEqual(set(seen.stdout.split()) - {"information_schema", "test"}, {"ann_db"}, seen.stderr)

    async def test_database_login_and_backup_are_for_own_databases(self):
        for body in ({"database": "bob_db"}, {"username": "bob_user"}, {"username": "root"}, {"database": "annapp"}, {}):
            await self.refused("POST", "/database/auto-login", body, codes=(400, 403, 404))
        # A project's name must not open a database of the same name.
        await self.refused("POST", "/database/annapp/backup", codes=(404,))
        await self.refused("POST", "/database/bob_db/backup", codes=(403,))
        await self.refused("DELETE", "/database/bob_db", codes=(403,))
        await self.create_db()
        async with AsyncSessionLocal() as db:
            user = (await db.execute(select(User).where(User.username == "ann"))).scalar_one()
            req = database_controller.AutoLoginRequest(database="ann_db", username="root", host="evil.example", password="guess")
            fixed = await database_controller._sub_auto_login_request(db, user, req)
        self.assertEqual((fixed.username, fixed.password, fixed.host), ("ann_user", PW, "127.0.0.1"))
        self.assertEqual([d["name"] for d in await self.ok("GET", "/database/list")], ["ann_db"])


if __name__ == "__main__":
    unittest.main()
