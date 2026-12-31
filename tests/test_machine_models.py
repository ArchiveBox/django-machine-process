import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from django.db import transaction
from django.utils import timezone
from jobs.models import Binary, Machine, Process

from django_machine_process.models import MACHINE_RECHECK_INTERVAL, PID_REUSE_WINDOW, PROCESS_TIMEOUT_GRACE, get_current_pid_namespace

pytestmark = pytest.mark.django_db(transaction=True)


def _current_process_started_at():
    import psutil

    return datetime.fromtimestamp(
        psutil.Process(os.getpid()).create_time(),
        tz=timezone.get_current_timezone(),
    )


def _spawn_blocked_process(binary_abspath: str):
    import psutil

    process = subprocess.Popen(
        [binary_abspath, "-c", "print('READY', flush=True); input()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stdout.readline() == "READY\n"
    started_at = datetime.fromtimestamp(
        psutil.Process(process.pid).create_time(),
        tz=timezone.get_current_timezone(),
    )
    return process, started_at


def _reaped_process_identity(binary_abspath: str) -> tuple[int, datetime]:
    process, started_at = _spawn_blocked_process(binary_abspath)
    assert process.stdin is not None
    process.stdin.write("\n")
    process.stdin.flush()
    assert process.wait(timeout=5) == 0
    return process.pid, started_at


@pytest.fixture
def live_process_identity_factory(binary):
    processes = []

    def spawn() -> tuple[int, datetime]:
        process, started_at = _spawn_blocked_process(binary.abspath)
        processes.append(process)
        return process.pid, started_at

    yield spawn
    for process in processes:
        if process.poll() is None:
            assert process.stdin is not None
            process.stdin.write("\n")
            process.stdin.flush()
            assert process.wait(timeout=5) == 0


class TestMachineModel:
    """Test the Machine model."""

    def test_machine_current_creates_machine(self):
        """Machine.current() should create a machine if none exists."""
        machine = Machine.current()

        assert machine is not None
        assert machine.id is not None
        assert machine.guid is not None
        assert machine.hostname == os.uname().nodename
        assert machine.os_family in ["linux", "darwin", "windows", "freebsd"]

    def test_machine_current_returns_cached(self):
        """Machine.current() should return cached machine within recheck interval."""
        machine1 = Machine.current()
        machine2 = Machine.current()

        assert machine1.id == machine2.id

    def test_machine_current_does_not_refresh_after_interval(self):
        """A long-lived process must not turn a cached machine read into writes."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        machine1 = Machine.current()
        machine1.modified_at = timezone.now() - timedelta(seconds=MACHINE_RECHECK_INTERVAL + 1)
        with CaptureQueriesContext(connection) as queries:
            machine2 = Machine.current()
            assert Machine.current() is machine1
        assert machine2 is machine1
        assert list(queries) == []

    def test_machine_manager_current(self):
        """Machine.objects.current() should return current machine."""
        machine = Machine.current()
        assert machine is not None
        assert machine.id == Machine.current().id

    def test_binary_lib_bin_symlink_waits_for_outer_transaction_commit(self, tmp_path, binary):
        """Binary DB projection writes can be direct, but convenience symlinks must run after commit."""

        source = Path(binary.abspath)
        lib_bin_dir = tmp_path / "lib" / "bin"
        symlink = lib_bin_dir / "python"

        with transaction.atomic():
            binary.symlink_to_lib_bin_after_commit(lib_bin_dir)
            assert not symlink.exists()

        assert symlink.is_symlink()
        assert symlink.resolve() == source.resolve()


class TestBinaryLifecycle:
    """Test Binary lifecycle prerequisites."""

    @pytest.fixture(autouse=True)
    def setup_binary(self, binary):
        self.binary = binary

    def test_binary_request_preserves_retry_deadline(self):
        request = {"name": "python3", "binproviders": "env"}
        pending = Binary.from_json(request)
        assert pending.retry_at <= timezone.now()
        pending.retry_at = timezone.now() + timedelta(minutes=10)
        pending.save(update_fields=["retry_at"])
        repeated = Binary.from_json(request)
        assert repeated.pk == pending.pk
        assert repeated.retry_at == pending.retry_at

    def test_binary_can_install_checks_name_and_binproviders(self):
        assert self.binary.can_install

        self.binary.binproviders = ""
        self.binary.save()
        assert not self.binary.can_install


class TestProcessHierarchy:
    """Test Process parent/child relationships."""

    @pytest.fixture(autouse=True)
    def setup_machine(self, machine):
        self.machine = machine

    def test_process_parent_child(self, live_process_identity_factory):
        """Process should track parent/child relationships."""
        parent_pid, parent_started_at = live_process_identity_factory()
        child_pid, child_started_at = live_process_identity_factory()
        parent = Process.objects.create(
            machine=self.machine,
            process_type=Process.TypeChoices.CLI,
            status=Process.StatusChoices.RUNNING,
            pid=parent_pid,
            started_at=parent_started_at,
        )

        child = Process.objects.create(
            machine=self.machine,
            parent=parent,
            process_type=Process.TypeChoices.WORKER,
            status=Process.StatusChoices.RUNNING,
            pid=child_pid,
            started_at=child_started_at,
        )

        assert child.parent == parent
        assert child in parent.children.all()

    def test_process_root(self, live_process_identity_factory):
        """Process.root should return the root of the hierarchy."""
        root_pid, root_started_at = live_process_identity_factory()
        child_pid, child_started_at = live_process_identity_factory()
        grandchild_pid, grandchild_started_at = live_process_identity_factory()
        root = Process.objects.create(
            machine=self.machine,
            process_type=Process.TypeChoices.CLI,
            status=Process.StatusChoices.RUNNING,
            pid=root_pid,
            started_at=root_started_at,
        )
        child = Process.objects.create(
            machine=self.machine,
            parent=root,
            status=Process.StatusChoices.RUNNING,
            pid=child_pid,
            started_at=child_started_at,
        )
        grandchild = Process.objects.create(
            machine=self.machine,
            parent=child,
            status=Process.StatusChoices.RUNNING,
            pid=grandchild_pid,
            started_at=grandchild_started_at,
        )

        assert grandchild.root == root
        assert child.root == root
        assert root.root == root

    def test_process_depth(self, live_process_identity_factory):
        """Process.depth should return depth in tree."""
        root_pid, root_started_at = live_process_identity_factory()
        child_pid, child_started_at = live_process_identity_factory()
        root = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=root_pid,
            started_at=root_started_at,
        )
        child = Process.objects.create(
            machine=self.machine,
            parent=root,
            status=Process.StatusChoices.RUNNING,
            pid=child_pid,
            started_at=child_started_at,
        )

        assert root.depth == 0
        assert child.depth == 1


class TestProcessLifecycle:
    """Test Process lifecycle methods."""

    @pytest.fixture(autouse=True)
    def setup_machine(self, machine, binary):
        self.machine = machine
        self.binary = binary

    def test_process_is_running_current_pid(self):
        """is_running should be True for current PID."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=os.getpid(),
            started_at=_current_process_started_at(),
        )

        with CaptureQueriesContext(connection) as queries:
            assert proc.is_running
        machine_reads = [row["sql"] for row in queries if 'FROM "jobs_machine"' in row["sql"]]
        assert len(machine_reads) == 1, machine_reads
        assert machine_reads[0].split(" FROM ")[0] == 'SELECT "jobs_machine"."id", "jobs_machine"."guid"'
        # A stale row with this live PID must still fail start-time validation;
        # projecting Machine fields must not turn PID equality into ownership.
        proc.started_at -= timedelta(minutes=1)
        proc.save(update_fields=["started_at"])
        assert proc.proc is None

    def test_process_is_running_reaped_process(self):
        """is_running should be False after the recorded OS process exits."""
        pid, started_at = _reaped_process_identity(self.binary.abspath)
        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=pid,
            started_at=started_at,
        )

        assert not proc.is_running

    def test_cross_namespace_process_is_not_resolved_or_signaled_by_local_pid(self):
        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=os.getpid(),
            started_at=_current_process_started_at(),
            env={Process.pid_namespace_key: f"{get_current_pid_namespace()}-other"},
        )

        assert not proc.shares_pid_namespace
        assert proc.proc is None
        assert proc.is_running
        assert proc.kill() is False
        assert proc.kill_tree() == 0

        proc.refresh_from_db()
        assert proc.status == Process.StatusChoices.RUNNING

    def test_process_poll_detects_exit(self):
        """poll() should detect exited process."""
        pid, started_at = _reaped_process_identity(self.binary.abspath)
        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=pid,
            started_at=started_at,
        )

        exit_code = proc.poll()

        assert exit_code is not None
        proc.refresh_from_db()
        assert proc.status == Process.StatusChoices.EXITED

    def test_process_poll_normalizes_negative_exit_code(self):
        """poll() should normalize -1 exit codes to 137."""
        pid, started_at = _reaped_process_identity(self.binary.abspath)
        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.EXITED,
            pid=pid,
            exit_code=-1,
            started_at=started_at,
        )

        exit_code = proc.poll()

        assert exit_code == 137
        proc.refresh_from_db()
        assert proc.exit_code == 137

    def test_process_terminate_dead_process(self):
        """terminate() should handle already-dead process."""
        pid, started_at = _reaped_process_identity(self.binary.abspath)
        proc = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=pid,
            started_at=started_at,
        )

        result = proc.terminate()

        assert not result
        proc.refresh_from_db()
        assert proc.status == Process.StatusChoices.EXITED


class TestProcessClassMethods:
    """Test Process class methods for querying."""

    @pytest.fixture(autouse=True)
    def setup_machine(self, machine, binary):
        self.machine = machine
        self.binary = binary

    def test_get_running(self):
        """get_running should return running processes."""
        proc = Process.objects.create(
            machine=self.machine,
            process_type=Process.TypeChoices.BINARY,
            status=Process.StatusChoices.RUNNING,
            pid=os.getpid(),
            started_at=_current_process_started_at(),
        )

        running = Process.get_running(process_type=Process.TypeChoices.BINARY)

        assert proc in running

    def test_get_running_count(self):
        """get_running_count should count running processes."""
        for i in range(3):
            Process.objects.create(
                machine=self.machine,
                process_type=Process.TypeChoices.BINARY,
                status=Process.StatusChoices.RUNNING,
                pid=os.getpid(),
                started_at=_current_process_started_at(),
            )

        count = Process.get_running_count(process_type=Process.TypeChoices.BINARY)
        assert count >= 3

    def test_cleanup_stale_running(self):
        """cleanup_stale_running should mark stale processes as exited."""
        pid, _started_at = _reaped_process_identity(self.binary.abspath)
        stale = Process.objects.create(
            machine=self.machine,
            status=Process.StatusChoices.RUNNING,
            pid=pid,
            started_at=timezone.now() - PID_REUSE_WINDOW - timedelta(hours=1),
        )

        cleaned = Process.cleanup_stale_running()

        assert cleaned >= 1
        stale.refresh_from_db()
        assert stale.status == Process.StatusChoices.EXITED

    def test_cleanup_stale_running_marks_timed_out_rows_exited(self):
        """cleanup_stale_running should retire RUNNING rows that exceed timeout + grace."""
        pid, _started_at = _reaped_process_identity(self.binary.abspath)
        stale = Process.objects.create(
            machine=self.machine,
            process_type=Process.TypeChoices.BINARY,
            status=Process.StatusChoices.RUNNING,
            pid=pid,
            timeout=5,
            started_at=timezone.now() - PROCESS_TIMEOUT_GRACE - timedelta(seconds=10),
        )

        cleaned = Process.cleanup_stale_running()

        assert cleaned >= 1
        stale.refresh_from_db()
        assert stale.status == Process.StatusChoices.EXITED

    def test_cleanup_stale_running_marks_timed_out_live_binaries_exited(self):
        """Timed-out live binary rows should be retired in the DB without trying to kill the process."""
        stale = Process.objects.create(
            machine=self.machine,
            process_type=Process.TypeChoices.BINARY,
            status=Process.StatusChoices.RUNNING,
            pid=os.getpid(),
            timeout=5,
            started_at=timezone.now() - PROCESS_TIMEOUT_GRACE - timedelta(seconds=10),
        )

        cleaned = Process.cleanup_stale_running()

        assert cleaned >= 1
        stale.refresh_from_db()
        assert stale.status == Process.StatusChoices.EXITED
