import hashlib
import shutil
import subprocess
from pathlib import Path
from secrets import token_urlsafe

from django.contrib.auth.models import User
from django.urls import reverse
from jobs.models import Binary, Machine, Process
from playwright.sync_api import expect, sync_playwright

from django_machine_process.admin import MachineModelAdmin


def test_process_admin(live_server, tmp_path, screenshots):
    machine = Machine.current()
    # Build, list, check and checksum a real source archive. Each command
    # gets a separate log directory so one row does not absorb earlier output.
    for filename in ("README.md", "pyproject.toml"):
        shutil.copy(Path(__file__).resolve().parents[1] / filename, tmp_path)
    commands = [
        ("tar", "-czf", "package.tar.gz", "README.md", "pyproject.toml"),
        ("tar", "-tzf", "package.tar.gz"),
        ("gzip", "-t", "package.tar.gz"),
        ("openssl", "dgst", "-sha256", "package.tar.gz"),
    ]
    for idx, (name, *args) in enumerate(commands):
        path = shutil.which(name)
        assert path
        version = "version" if name == "openssl" else "--version"
        reported = subprocess.check_output([path, version], text=True).splitlines()[0]
        number = next(word for word in reported.split() if word[0].isdigit())
        binary = Binary.from_json({"name": name, "abspath": path, "version": number})
        process = Process.objects.create(
            machine=machine, cmd=[path, *args], pwd=str(tmp_path / str(idx)), binary=binary, process_type="binary"
        )
        process.launch(cwd=str(tmp_path))
        process.refresh_from_db()
        binary.increment_health_stats(success=process.exit_code == 0)
        assert process.status == "exited" and process.exit_code == 0, process.stderr
        assert process.stdout_file.read_text() == process.stdout
    with (tmp_path / "package.tar.gz").open("rb") as archive:
        assert hashlib.file_digest(archive, "sha256").hexdigest() in process.stdout
    password = token_urlsafe()
    user = User.objects.create_superuser("admin", password=password)
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 1680, "height": 650})
        process_list = live_server.url + reverse("admin:jobs_process_changelist")
        assert page.goto(process_list).ok
        page.get_by_label("Username:").fill(user.username)
        page.get_by_label("Password:").fill(password)
        page.get_by_role("button", name="Log in").click()
        # The rows can paint before Django's actions.js binds Select all on
        # DOMContentLoaded. Wait for the redirected change list to finish loading.
        page.wait_for_url(process_list, wait_until="load")
        rows = page.locator("#result_list tbody tr")
        expect(rows).to_have_count(4)
        page.locator("#action-toggle").check()
        expect(rows.locator("input:checked")).to_have_count(4)
        expect(page.locator(".action-counter")).to_have_text("4 of 4 selected")
        if screenshots:
            page.mouse.move(0, 0)
            page.screenshot(path=screenshots / "selected.png", full_page=True)
        page.locator("#action-toggle").uncheck()
        expect(rows.locator("input:checked")).to_have_count(0)
        expect(page.locator(".action-counter")).to_have_text("0 of 4 selected")
        if screenshots:
            page.mouse.move(0, 0)
            page.screenshot(path=screenshots / "processes.png", full_page=True)
        page.locator("#searchbar").fill("openssl")
        page.locator("#searchbar").press("Enter")
        expect(rows).to_have_count(1)
        rows.get_by_role("link", name=str(process.pk)).click()
        expect(page.locator(".field-cmd_display")).to_contain_text("openssl dgst -sha256")
        page.set_viewport_size({"width": 1220, "height": 563})
        if MachineModelAdmin.diagrams:
            expect(page.locator(".machine-diagram [aria-current]")).to_contain_text("Process")
        if screenshots:
            page.mouse.move(0, 0)
            page.screenshot(path=screenshots / "process.png")
        page.locator(".field-binary_link a").click()
        page.set_viewport_size({"width": 1220, "height": 604})
        expect(page.locator("#id_name")).to_have_value("openssl")
        if screenshots:
            page.mouse.move(0, 0)
            page.screenshot(path=screenshots / "binary.png")
        if MachineModelAdmin.diagrams:
            page.locator(".machine-diagram .admin-node").nth(1).click()
            expect(page.locator(".machine-diagram [aria-current]")).to_contain_text("Provider")
            expect(page.locator("#result_list tbody tr")).to_have_count(3)
            page.set_viewport_size({"width": 1760, "height": 740})
            if screenshots:
                page.mouse.move(0, 0)
                page.screenshot(path=screenshots / "provider.png", full_page=True)
        browser.close()
