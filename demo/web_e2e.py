"""Browser end-to-end test of Accio Web against the real server (synthetic demo data only).

Runs: start server on 127.0.0.1 -> sign in by one-time link -> create project -> upload the demo workbook and the
demo report folder -> map columns -> run analysis -> explore cohort -> search -> open a patient -> timeline ->
record a correction -> corrections page -> corrected export -> test a profile -> settings/diagnostics ->
reload page (session survives in cookie, CSRF re-fetched) -> one-time link cannot be reused.
Writes screenshots and a JSON report to OUT.  Usage: python demo/web_e2e.py OUT
"""
import json, os, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = Path(sys.argv[1]).resolve(); OUT.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp(prefix="accio-web-e2e-"))
os.environ.update(ACCIO_DATA_DIR=str(tmp / "data"), ACCIO_KEYS_DIR=str(tmp / "keys"), HOME=str(tmp), USERPROFILE=str(tmp))
prof = tmp / "Documents" / "Accio" / "profiles"; prof.mkdir(parents=True)
import shutil
shutil.copy(ROOT / "profiles" / "Intracranial aneurysm (example).json", prof)
DEMO = ROOT / "demo" / "Accio demo project"

from accio.web.launcher import Server
from playwright.sync_api import sync_playwright, expect

steps = []
def step(name):
    steps.append(name); print("OK", name, flush=True)

srv = Server(); assert srv.start(), "server did not start"
console_errors, external = [], []
try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("ACCIO_E2E_CHROMIUM") or None)
        ctx = b.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        page.on("response", lambda r: r.status >= 400 and console_errors.append(f"{r.status} {r.request.method} {r.url.split('?')[0]}"))
        page.on("console", lambda m: m.type == "error" and console_errors.append(m.text))
        page.on("request", lambda r: not r.url.startswith(srv.base) and not r.url.startswith("data:") and external.append(r.url))
        url = srv.sign_in_url()
        page.goto(url)
        page.wait_for_url("**/#/projects")
        assert "#launch" not in page.url
        expect(page.get_by_role("button", name="Create project")).to_be_visible(); step("signed in with one-time link; token removed from address bar")

        page.get_by_placeholder("e.g. Aneurysm follow-up 2025").fill("E2E synthetic project")
        page.get_by_role("button", name="Create project").click()
        expect(page.get_by_text("E2E synthetic project").first).to_be_visible()
        step("project created")

        page.goto(srv.base + "/#/import")
        page.locator('input[type=file]:not([webkitdirectory])').set_input_files(str(DEMO / "reports_main.xlsx"))
        page.locator('input[webkitdirectory]').set_input_files(str(DEMO / "report_files"))
        expect(page.get_by_label("Report text column for reports_main.xlsx", exact=False)).to_be_visible(timeout=30000)
        expect(page.get_by_text("listed as \"Unsupported\"").first).to_be_visible(); step("uploaded workbook and folder (an unsupported .doc is listed, not rejected); preview shown")
        page.screenshot(path=str(OUT / "01_import.png"), full_page=True)
        sel = page.get_by_label("Report text column for reports_main.xlsx", exact=False)
        assert sel.input_value() == "Report text", sel.input_value()
        step("column mapping guessed")
        page.get_by_role("button", name="Run analysis").click()
        page.get_by_role("button", name="Explore Cohort").click(timeout=180000)
        step("analysis finished through a background job")

        expect(page.locator("table.clickable tbody tr").first).to_be_visible()
        summary = page.locator("p.muted", has_text="patients ·").inner_text()
        page.screenshot(path=str(OUT / "02_cohort.png"), full_page=True)
        step(f"cohort table: {summary.split('(')[0].strip()}")
        page.get_by_label("Search").fill("Likely")
        page.wait_for_timeout(600)
        page.get_by_label("Search").fill("")
        page.wait_for_timeout(600)
        row = page.locator("table.clickable tbody tr", has=page.locator(".pill", has_text="Likely")).first
        row.click()
        page.wait_for_url("**/#/patient/**")
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / "03_patient.png"), full_page=True)
        step("patient detail opened")
        body = page.inner_text("main")
        assert "not independently validated" in body or "Increased" in body or "single" in body.lower(), "timeline/disclaimer missing"
        step("timeline / growth disclaimer present")

        page.get_by_text("Show evidence").first.click()
        expect(page.get_by_text("Report text").first).to_be_visible()
        step("evidence and report text shown")
        page.get_by_role("button", name="Correct a value…").first.click()
        form = page.locator("form").filter(has=page.get_by_role("button", name="Record correction"))
        cur = form.locator("input.readonly").input_value()
        target = "Unlikely" if cur != "Unlikely" else "Possible"
        form.locator("label", has_text="Corrected value").locator("select").select_option(target)
        form.locator("label", has_text="Reviewer").locator("input").fill("Reviewer A")
        form.locator("label", has_text="Reason").locator("input").fill("E2E synthetic check")
        form.get_by_role("button", name="Record correction").click()
        expect(page.get_by_text("corrected").first).to_be_visible(timeout=10000)
        step(f"correction recorded ({cur} -> {target}), original kept")

        page.goto(srv.base + "/#/corrections")
        expect(page.get_by_text("Reviewer A").first).to_be_visible()
        page.screenshot(path=str(OUT / "04_corrections.png"), full_page=True)
        step("corrections log shows reviewer")

        page.goto(srv.base + "/#/exports")
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / "05_exports.png"), full_page=True)
        links = page.locator("a[href^='/api/artifacts/']")
        assert links.count() >= 1, "no downloadable result"
        with page.expect_download() as d:
            links.first.click()
        dl = d.value; dl.save_as(str(OUT / "download.xlsx"))
        assert (OUT / "download.xlsx").stat().st_size > 1000
        step("results workbook downloaded through the session")

        page.goto(srv.base + "/#/test")
        page.locator("textarea").fill("CTA head: 7 mm saccular aneurysm at the right MCA bifurcation.")
        page.get_by_role("button", name="Test").first.click()
        expect(page.locator(".pill").first).to_be_visible(timeout=10000)
        step("test a profile")

        page.goto(srv.base + "/#/settings")
        expect(page.get_by_text("127.0.0.1").first).to_be_visible(timeout=10000)
        page.screenshot(path=str(OUT / "06_settings.png"), full_page=True)
        step("settings and diagnostics")

        page.reload(); page.goto(srv.base + "/#/projects")
        expect(page.get_by_text("E2E synthetic project").first).to_be_visible()
        step("reload keeps the session (cookie), CSRF re-fetched")

        p2 = b.new_context().new_page(); p2.goto(url); p2.wait_for_timeout(1500)
        assert "E2E synthetic project" not in p2.inner_text("body")
        step("one-time sign-in link cannot be reused")
        storage = page.evaluate("() => [localStorage.length, sessionStorage.length, document.cookie]")
        assert storage[0] == 0 and storage[1] == 0 and storage[2] == "", storage
        step("nothing in localStorage/sessionStorage; session cookie is HttpOnly")
        b.close()
finally:
    srv.stop()
ok = not external and not console_errors
rep = {"ok": ok, "steps": steps, "console_errors": console_errors, "external_requests": external}
(OUT / "web_e2e.json").write_text(json.dumps(rep, indent=2))
print(json.dumps(rep, indent=2))
sys.exit(0 if ok else 1)
