"""OS user accounts for sub-accounts: account service, run-as-user File Manager, and API wiring.

Run from backend/:  venv/bin/python -m unittest tests.test_os_users
No OS account is ever created: privileged commands are mocked, and the file worker runs as
the current user inside a temporary folder.
"""
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

TMP = os.path.realpath(tempfile.mkdtemp(prefix="cp_osu_"))


def setUpModule():
    """Import the app lazily: when another test module already configured a temporary
    database, share it; when run alone, point the app at a throwaway one first."""
    import sys

    if "app.core.config" not in sys.modules:
        os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{TMP}/t.db", DATA_DIR=TMP, PROJECTS_DIR=f"{TMP}/projects",
                          SECRET_KEY="test-only-secret-key-for-unit-tests")
    from app.core.config import settings
    assert "crosspanel.db" not in str(getattr(settings, "DATABASE_URL", "")), "refusing to run against the real database"
    global httpx, select, sub_account_controller, FileOps, AsyncSessionLocal, engine, init_db, app
    global SubAccount, User, os_user_service, AuthService
    import httpx  # noqa: F401
    from sqlalchemy.future import select  # noqa: F401
    from app.controllers import sub_account_controller  # noqa: F401
    from app.controllers.file_controller import FileOps  # noqa: F401
    from app.db.database import AsyncSessionLocal, engine, init_db  # noqa: F401
    from app.main import app  # noqa: F401
    from app.models.settings import SubAccount  # noqa: F401
    from app.models.user import User  # noqa: F401
    from app.services import os_user_service  # noqa: F401
    from app.services.auth_service import AuthService  # noqa: F401


class OsUserServiceTests(unittest.TestCase):
    def test_usernames(self):
        for bad in ("root", "Root", "ab", "x;rm -rf", "www-data", "_sys", "a" * 40):
            with self.assertRaises(ValueError):
                os_user_service.validate_username(bad)
        self.assertEqual(os_user_service.validate_username("shop_owner"), "shop_owner")
        with mock.patch.object(os_user_service, "user_exists", return_value=False):
            self.assertEqual(os_user_service.suggest_username("Jane.Doe@x.com"), "janedoe")
            self.assertEqual(os_user_service.suggest_username("root@x.com"), "cp_root")

    def test_unprivileged_create_returns_command_and_never_runs(self):
        with mock.patch.object(os_user_service, "is_privileged", return_value=False), \
             mock.patch.object(os_user_service, "user_exists", return_value=False), \
             mock.patch.object(os_user_service, "os_key", return_value="linux"), \
             mock.patch.object(os_user_service.subprocess, "run") as run:
            res = os_user_service.create_user("shop_owner", "Shop Owner")
        run.assert_not_called()
        self.assertTrue(res["requires_terminal"])
        self.assertIn("sudo useradd --create-home --home-dir /home/shop_owner", res["command"])
        self.assertIn("sudo passwd --lock shop_owner", res["command"])

    def test_macos_command_makes_its_own_random_password(self):
        with mock.patch.object(os_user_service, "is_privileged", return_value=False), \
             mock.patch.object(os_user_service, "user_exists", return_value=False), \
             mock.patch.object(os_user_service, "os_key", return_value="mac"):
            res = os_user_service.create_user("shop_owner", "Shop Owner")
        self.assertIn('-password "$(openssl rand -base64 24)" -home /Users/shop_owner', res["command"])
        self.assertNotIn("<", res["command"])
        with mock.patch.object(os_user_service, "is_privileged", return_value=False), \
             mock.patch.object(os_user_service, "user_exists", return_value=False), \
             mock.patch.object(os_user_service, "os_key", return_value="windows"), \
             mock.patch.object(os_user_service, "_powershell", return_value="powershell.exe"):
            res = os_user_service.create_user("shop_owner", "Shop Owner")
        self.assertIn("RandomNumberGenerator]::GetBytes(24)", res["command"])
        self.assertNotIn("<choose", res["command"])

    def test_existing_and_system_accounts_are_never_touched(self):
        with mock.patch.object(os_user_service, "user_exists", return_value=True):
            with self.assertRaisesRegex(ValueError, "already exists"):
                os_user_service.create_user("shop_owner")
        with mock.patch.object(os_user_service, "os_key", return_value="linux"), \
             mock.patch.object(os_user_service, "get_posix_user", return_value={"uid": 33, "gid": 33, "home": "/var/www", "shell": ""}):
            with self.assertRaisesRegex(ValueError, "system account"):
                os_user_service.delete_user("shop_owner")
            with self.assertRaisesRegex(ValueError, "system account"):
                os_user_service.set_enabled("shop_owner", False)


class RunAsUserFileOpsTests(unittest.TestCase):
    def setUp(self):
        if os.name == "nt":
            self.skipTest("run-as-user file operations are POSIX only")
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="home_", dir=TMP))
        self.outside = os.path.realpath(tempfile.mkdtemp(prefix="site_", dir=TMP))
        self.fs = FileOps(run_as={"name": "me", "home": self.home, "uid": os.getuid(), "gid": os.getgid()}, pin_paths=True)

    def run_(self, coro):
        return asyncio.run(coro)

    def test_home_operations_go_through_the_worker(self):
        with mock.patch.object(FileOps, "_worker", wraps=self.fs._worker) as worker:
            self.run_(self.fs.call("write_file", f"{self.home}/a.txt", "hello"))
            self.run_(self.fs.call("create_folder", f"{self.home}/sub"))
            listing = self.run_(self.fs.call("list_dir", self.home))
            self.assertEqual(self.run_(self.fs.call("read_file", f"{self.home}/a.txt")), "hello")
            self.run_(self.fs.call("move_to_trash", [f"{self.home}/a.txt"]))
            trash = self.run_(self.fs.call("list_trash"))
        self.assertEqual(worker.call_count, 6)
        self.assertEqual({i["name"] for i in listing["items"]} >= {"a.txt", "sub"}, True)
        self.assertFalse(os.path.exists(f"{self.home}/a.txt"))
        # The customer's own trash lives in their home, not the panel's.
        self.assertTrue(os.path.isdir(os.path.join(self.home, ".local", "share", "Trash")))
        self.assertTrue(len(json.dumps(trash)) > 2)

    def test_outside_home_runs_in_process_on_pinned_paths(self):
        with mock.patch.object(FileOps, "_worker") as worker:
            self.run_(self.fs.call("write_file", f"{self.outside}/b.txt", "x"))
        worker.assert_not_called()
        self.assertTrue(os.path.isfile(f"{self.outside}/b.txt"))

    def test_symlink_in_home_is_pinned_and_rechecked(self):
        self.fs.roots = [self.home, self.outside]
        os.symlink(self.outside, f"{self.home}/link")
        self.assertEqual(FileOps._pin(f"{self.home}/link"), f"{self.home}/link")  # the link itself, not its target
        # Through the link into an allowed root: runs on the real, stable path.
        self.run_(self.fs.call("write_file", f"{self.home}/link/c.txt", "y"))
        self.assertTrue(os.path.isfile(f"{self.outside}/c.txt"))
        # The customer swaps the link after the request was checked: refused, nothing written as root.
        forbidden = os.path.realpath(tempfile.mkdtemp(prefix="etc_", dir=TMP))
        os.remove(f"{self.home}/link")
        os.symlink(forbidden, f"{self.home}/link")
        with self.assertRaises(PermissionError):
            self.run_(self.fs.call("write_file", f"{self.home}/link/evil.txt", "z"))
        self.assertFalse(os.path.exists(f"{forbidden}/evil.txt"))

    def test_worker_errors_keep_their_type(self):
        with self.assertRaises(FileNotFoundError):
            self.run_(self.fs.call("read_file", f"{self.home}/missing.txt"))
        data = None
        with open(f"{self.home}/d.bin", "wb") as f:
            f.write(b"\x00\x01binary")
        data = self.run_(self.fs.read_bytes_as_user(f"{self.home}/d.bin"))
        self.assertEqual(data, b"\x00\x01binary")
        self.run_(self.fs.upload_as_user(f"{self.home}/up.bin", b"uploaded"))
        with open(f"{self.home}/up.bin", "rb") as f:
            self.assertEqual(f.read(), b"uploaded")


class SubAccountApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await init_db()
        async with AsyncSessionLocal() as db:
            for model in (User, SubAccount):
                for row in (await db.execute(select(model))).scalars().all():
                    await db.delete(row)
            boss = User(username="boss", email="boss@x.local", display_name="boss", password_hash="x", role="Administrator", status="active")
            db.add(boss)
            await db.commit()
            self.token = AuthService.create_jwt_token(boss)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        self.h = {"Authorization": f"Bearer {self.token}"}

    async def asyncTearDown(self):
        await self.http.aclose()
        await engine.dispose()

    async def test_create_records_os_user_and_delete_removes_it(self):
        svc = sub_account_controller.os_user_service
        with mock.patch.object(svc, "user_exists", return_value=False), \
             mock.patch.object(svc, "create_user", return_value={"success": True, "message": "ok", "home": "/home/shop"}) as create, \
             mock.patch.object(svc, "status", return_value={"exists": True, "home": "/home/shop"}):
            res = await self.http.post("/api/sub-accounts", headers=self.h, json={
                "name": "Shop", "email": "shop@x.local", "password": "secret123",
                "createOsUser": True, "osUsername": "shop", "osTerminal": False})
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        create.assert_called_once_with("shop", "Shop", False)
        self.assertEqual(body["osUser"], {"username": "shop", "status": "created", "home": "/home/shop", "terminal": False, "message": ""})

        with mock.patch.object(svc, "delete_user", return_value={"success": True, "message": "gone"}) as delete:
            res = await self.http.delete(f"/api/sub-accounts/{body['id']}?remove_home=true", headers=self.h)
        self.assertEqual(res.status_code, 200, res.text)
        delete.assert_called_once_with("shop", True, "/home/shop")

    async def test_pending_when_not_root_then_retry_adopts_the_recorded_name(self):
        svc = sub_account_controller.os_user_service
        with mock.patch.object(svc, "user_exists", return_value=False), \
             mock.patch.object(svc, "is_privileged", return_value=False), \
             mock.patch.object(svc, "os_key", return_value="linux"):
            res = await self.http.post("/api/sub-accounts", headers=self.h, json={
                "name": "Blog", "email": "blog@x.local", "createOsUser": True, "osUsername": "blogger"})
        body = res.json()
        self.assertEqual(body["osUser"]["status"], "pending")
        self.assertIn("sudo useradd", body["osUserResult"]["command"])
        with mock.patch.object(svc, "user_exists", return_value=True), \
             mock.patch.object(svc, "status", return_value={"exists": True, "home": "/home/blogger"}), \
             mock.patch.object(svc, "create_user") as create:
            res = await self.http.post(f"/api/sub-accounts/{body['id']}/os-user", headers=self.h, json={"terminal": True})
        create.assert_not_called()
        self.assertEqual(res.json()["osUser"]["status"], "created")

    async def test_bad_or_taken_usernames_are_refused_before_saving(self):
        for name, exists in (("root", False), ("x;id", False), ("taken", True)):
            with mock.patch.object(sub_account_controller.os_user_service, "user_exists", return_value=exists):
                res = await self.http.post("/api/sub-accounts", headers=self.h, json={
                    "name": "X", "email": f"x{len(name)}{exists}@x.local", "createOsUser": True, "osUsername": name})
            self.assertEqual(res.status_code, 400, name)
        async with AsyncSessionLocal() as db:
            self.assertEqual((await db.execute(select(SubAccount))).scalars().all(), [])


if __name__ == "__main__":
    unittest.main()
