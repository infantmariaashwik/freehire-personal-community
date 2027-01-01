"""Offline regression tests: no hosted API, Docker, or actual job database needed."""
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from pathlib import Path
import manager as m


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for key, path in {"ROOT": root, "SETTINGS": root / "settings.json",
                          "RUNTIME": root / "runtime.json", "LEGACY": root / "legacy.json",
                          "CONFIG": root / "searches.json", "ACTIVE": root / "active.json",
                          "VERIFY": root / "verify.json", "BOOTSTRAP_READY": root / "bootstrap-index-ready"}.items():
            patcher = patch.object(m, key, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        m.CONFIG.write_text(json.dumps([{"name":"France - Product","filters":{"countries":"FR","category":"product"}},
                                       {"name":"France - Business Analysis","filters":{"countries":"FR","category":"business_analysis"}}]))
        self.manager = m.Manager()
        self.first, self.second = self.manager.settings["searches"]

    def test_seed_and_persistence(self):
        self.assertEqual(len(self.manager.settings["searches"]), 2)
        data = self.manager.snapshot()["settings"]
        data["mode"] = "individual"
        data["searches"][0]["interval"] = 30
        self.manager.update(data)
        restored = m.Manager()
        self.assertEqual(restored.settings, data)

    def test_migration_uses_matching_hash(self):
        now = time.time() - 600
        m.save(m.LEGACY, {"last_full":now,"config_hash":hashlib.sha256(m.CONFIG.read_bytes()).hexdigest(),"cursor":"old"})
        m.RUNTIME.unlink()
        manager = m.Manager()
        row = manager.settings["searches"][0]
        self.assertFalse(m.full_needed(manager.settings,row,manager.runtime,time.time()))
        self.assertTrue(manager.runtime["index_ready"])
        self.assertEqual(m.read(m.LEGACY)["cursor"], "old")
        self.assertIsNone(manager.choose()) if not manager.settings["verify_minutes"] else None

    def test_priority_and_individual(self):
        manager = self.manager
        self.assertEqual(manager.choose()["id"], self.first["id"])
        manager.settings["mode"] = "individual"
        manager.settings["searches"][0]["interval"] = 0
        self.assertEqual(manager.choose()["id"], self.second["id"])
        manager.settings["searches"][1]["enabled"] = False
        self.assertIsNone(manager.choose())
        manager.enqueue({"action":"sync","id":self.first["id"]})
        self.assertEqual(manager.choose()["id"],self.first["id"])

    def test_catchup_and_filters(self):
        s,r,row=self.manager.settings,self.manager.runtime,self.first
        now=time.time()
        r["searches"][row["id"]]={"last_full":now-4000,"last_success":now-900,"last_attempt":now-900,"fingerprint":m.fingerprint(row)}
        self.assertFalse(m.full_needed(s,row,r,now))
        r["searches"][row["id"]]["last_success"]=now-86401
        self.assertTrue(m.full_needed(s,row,r,now))
        row["filters"]["q"]="new"
        self.assertTrue(m.full_needed(s,row,r,now))

    def test_no_retry_storm_and_rate_limit(self):
        s,r,row=self.manager.settings,self.manager.runtime,self.first
        now=time.time()
        r["searches"][row["id"]]={"last_attempt":now,"attempt_fingerprint":m.fingerprint(row)}
        self.assertGreater(m.due_at(s,row,r,now),now)
        r["retry_until"]=now+30
        self.assertIsNone(self.manager.choose())
        self.assertEqual(m.RateLimited("23").delay,23)

    def test_targeted_verify_only_explicitly_closed(self):
        class FakeHTTP(urllib.error.HTTPError): pass
        def detail(path):
            if path.endswith("/b"):
                raise FakeHTTP(path,404,"Not found",{},None)
            slug=path.rsplit("/",1)[1]
            return {"data":{"public_slug":slug,"closed_at":"2026-12-31T12:00:00Z" if slug=="c" else None}}
        with patch.object(m,"psql",return_value="fr-product:a\nfr-product:b\nfr-product:c\n"),patch.object(m,"request_json",side_effect=detail),patch.object(self.manager,"ingest",return_value={}) as ingest:
            result=self.manager.verify(self.manager.settings)
            self.assertEqual(result,{"checked":2,"unavailable":1,"closed":1})
            ingest.assert_called_once_with("changes-only",pending=[{"kind":"closed","public_slug":"c"}])
            self.assertEqual(self.manager.runtime["verify_cursor"],"fr-product:c")

    def test_ingest_and_incremental_index(self):
        manager=self.manager
        # The real Go adapter is unchanged. Check mode/config contract and no fresh rebuild routinely.
        manager.current={}
        with patch.object(manager,"ingest",return_value={"received":21,"processed":21}) as ingest:
            manager.sync_search(self.first,manager.settings,False)
            self.assertEqual(ingest.call_args.args[0],"full")
            manager.sync_search(self.first,manager.settings,False)
            self.assertEqual(ingest.call_args.args[0],"incremental")
        manager.runtime["index_ready"]=True
        with patch.object(self.manager,"catalogue"), patch.object(m.subprocess,"run") as run:
            run.return_value.returncode=0;run.return_value.stdout=""
            manager.index()
            self.assertEqual(run.call_args.args[0],["/app/search-drain"])

    def test_fresh_install_no_searches_or_api_calls(self):
        for path in (m.CONFIG, m.SETTINGS, m.RUNTIME):
            path.unlink(missing_ok=True)
        m.BOOTSTRAP_READY.touch()
        with patch.object(m, "request_json") as api:
            manager = m.Manager()
            self.assertEqual(manager.settings["searches"], [])
            self.assertTrue(manager.runtime["index_ready"])
            self.assertIsNone(manager.choose())
            api.assert_not_called()

    def test_partial_index_exit_zero_is_retryable(self):
        mgr = self.manager
        mgr.runtime["index_ready"] = True
        mgr.runtime["index_pending"] = True
        with patch.object(mgr, "catalogue"), patch.object(m.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "deletion wave left claimed for lease-expiry retry"
            with self.assertRaises(RuntimeError):
                mgr.index()
        self.assertTrue(mgr.runtime["index_pending"])

    def test_date_only_search_rejected(self):
        data = self.manager.snapshot()["settings"]
        data["searches"][0]["filters"] = {"posted_within_days": "30"}
        with self.assertRaises(ValueError):
            self.manager.update(data)

    def test_validation(self):
        data=self.manager.snapshot()["settings"];data["searches"][0]["filters"]={"offset":"100"}
        with self.assertRaises(ValueError): self.manager.update(data)
        data=self.manager.snapshot()["settings"];data["searches"][0]["filters"]={}
        with self.assertRaises(ValueError): self.manager.update(data)

    def test_bounded_preview_and_persistence(self):
        mgr = self.manager
        draft = dict(self.first, id="new-search", max_results=2500,
                     filters={"countries":"FR,BE","q":"AI Engineer","posted_within_days":"30","salary_min":"45000","salary_currency":"EUR"})
        preview_id = mgr.enqueue_preview({"draft":draft})
        task = mgr.choose()
        self.assertEqual(task["action"],"preview")
        self.assertEqual(task["draft"],draft)
        with patch.object(m,"request_json",return_value={"meta":{"total":14962}}) as api:
            estimate=mgr.estimate(task["draft"],preview=True)
            self.assertEqual(estimate["count"],14962)
            self.assertEqual(estimate["pages"],25)
            self.assertEqual(api.call_args.args[1]["countries"],"FR,BE")
            self.assertEqual(api.call_args.args[1]["posted_within_days"],"30")
        mgr.previews[preview_id]={"status":"done","search_id":draft["id"],"estimate":estimate}
        settings=mgr.snapshot()["settings"]
        settings["searches"].append(draft)
        settings["preview_id"]=preview_id
        mgr.update(settings)
        snapshot=mgr.snapshot()
        self.assertTrue(snapshot["runtime"]["searches"][draft["id"]]["estimate_current"])
        self.assertEqual(snapshot["settings"]["searches"][-1]["max_results"],2500)

    def test_migrate_old_settings_no_reset(self):
        settings=m.read(m.SETTINGS)
        for row in settings["searches"]:
            row.pop("max_results")
        m.save(m.SETTINGS,settings)
        old=m.read(m.RUNTIME)
        row=settings["searches"][0]
        fingerprint=m.filter_fingerprint(row)
        last=time.time()-1000
        old["searches"][row["id"]]={"fingerprint":fingerprint,"attempt_fingerprint":fingerprint,
                                     "last_success":last,"last_full":last,"last_attempt":last,
                                     "estimate":{"count":14962,"pages":150,"fingerprint":fingerprint}}
        m.save(m.RUNTIME,old)
        restored=m.Manager()
        migrated=restored.settings["searches"][0]
        self.assertEqual(migrated["id"],row["id"])
        self.assertEqual(migrated["filters"],row["filters"])
        self.assertEqual(migrated["max_results"],2500)
        self.assertEqual(restored.runtime["searches"][row["id"]]["last_full"],last)
        self.assertFalse(m.full_needed(restored.settings,migrated,restored.runtime,time.time()))
        self.assertTrue(restored.snapshot()["runtime"]["searches"][row["id"]]["estimate_current"])

    def test_reject_invalid_cap(self):
        data=self.manager.snapshot()["settings"]
        data["searches"][0]["max_results"]=10001
        with self.assertRaises(ValueError):
            self.manager.update(data)

    def test_ingest_passes_selected_cap_to_adapter(self):
        row=dict(self.first,max_results=1000)
        class Proc:
            stdout=iter(["ingest done: ingested=20 failed=0 skipped=0 unreadable=0 deferred=0 interrupted=0 cooled=0 quiet=0 truncated=false\n"])
            def wait(self):return 0
        with patch.object(m.subprocess,"Popen",return_value=Proc()):
            self.manager.ingest("full",search=row)
        self.assertEqual(m.read(m.ACTIVE)[0]["max_results"],1000)

    def test_http_and_csrf(self):
        # Bind an ephemeral local port, not a public interface.
        server=m.ThreadingHTTPServer(("127.0.0.1",0),m.BaseHTTPRequestHandler)
        port=server.server_port
        with patch.dict(os.environ, {"MANAGER_ALLOWED_HOSTS":f"127.0.0.1:{port}"}):
            server.RequestHandlerClass=m.make_handler(self.manager)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            base=f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(base+"/api/state") as resp:
                data=json.load(resp)
            body=json.dumps({"action":"sync","id":self.first["id"]}).encode()
            request=urllib.request.Request(base+"/api/action",data=body,headers={"Content-Type":"application/json"})
            with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(request)
            self.assertEqual(err.exception.code,403)
            request.add_header("X-Sync-Token",data["token"])
            with urllib.request.urlopen(request) as resp: self.assertTrue(json.load(resp)["ok"])
            self.assertEqual(self.manager.queue[0]["id"],self.first["id"])
            self.assertEqual(urllib.request.urlopen(base+"/").status,200)
            attack=urllib.request.Request(base+"/api/state",headers={"Host":"attacker.example"})
            with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(attack)
            self.assertEqual(err.exception.code,403)

if __name__=="__main__":
    unittest.main()
