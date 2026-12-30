import pytest
from django.db.models.deletion import ProtectedError
from jobs.models import ConfigSet, Process

pytestmark = pytest.mark.django_db


def test_configset_is_append_only():
    row = ConfigSet.objects.create(created_from_label="Machine", config={"TIMEOUT": 10})
    row.config["TIMEOUT"] = 30
    with pytest.raises(ValueError, match="append-only"):
        row.save()
    with pytest.raises(ValueError, match="append-only"):
        ConfigSet.objects.filter(pk=row.pk).update(config={})
    with pytest.raises(ValueError, match="append-only"):
        ConfigSet.objects.bulk_update([row], ["config"])
    with pytest.raises(ValueError, match="append-only"):
        ConfigSet.objects.bulk_create([row], update_conflicts=True, update_fields=["config"], unique_fields=["id"])
    with pytest.raises(ValueError, match="append-only"):
        row.delete()
    with pytest.raises(ValueError, match="append-only"):
        ConfigSet.objects.all().delete()
    with pytest.raises(ProtectedError):
        row.process.delete()
    row.refresh_from_db()
    assert row.config == {"TIMEOUT": 10}


def test_configset_does_not_store_sensitive_config():
    row = ConfigSet.from_config({"SECRET_KEY": "private", "CONNECT_TIMEOUT": 30}, created_from_label="env vars")
    row.refresh_from_db()
    assert row.config == {"CONNECT_TIMEOUT": 30}
    assert row.get_config() == {"CONNECT_TIMEOUT": 30}


def test_configset_reads_parent_chain_in_one_query(django_assert_num_queries):
    parent = ConfigSet.objects.create(created_from_label="Machine", config={"CONNECT_TIMEOUT": 9})
    for i in range(15):
        parent = ConfigSet.objects.create(parent=parent, created_from_label="Process", config={"TIMEOUT": i})
    with django_assert_num_queries(1):
        assert parent.get_config() == {"CONNECT_TIMEOUT": 9, "TIMEOUT": 14}


@pytest.mark.parametrize("read_first", [False, True])
def test_process_env_assignment_replaces_inherited_values(read_first):
    shared = ConfigSet.objects.create(created_from_label="env vars", config={"CONNECT_TIMEOUT": "30"})
    process = Process.objects.create(machine=shared.machine, config_set=shared)
    process = Process.objects.get(pk=process.pk)
    if read_first:
        assert process.env["CONNECT_TIMEOUT"] == "30"
    process.env = {"USER_AGENT": "replacement"}
    process.save(update_fields=["env"])
    process.refresh_from_db()
    assert process.env == {"USER_AGENT": "replacement"}
    assert process.config_set_id is None
    assert shared.get_config() == {"CONNECT_TIMEOUT": "30"}


def test_process_search_inherits_config_and_excludes_removed_values(admin_client):
    from django.urls import reverse

    parent = ConfigSet.objects.create(created_from_label="Machine", config={"USER_AGENT": "AncestorAgent"})
    child = ConfigSet.objects.create(created_from_label="Process", parent=parent, config={"TIMEOUT": "60"})
    removed = ConfigSet.from_config({"TIMEOUT": "60"}, created_from_label="env vars", parent=child)
    replaced = ConfigSet.objects.create(parent=child, created_from_label="env vars", config={"USER_AGENT": "NewAgent"})
    expected = Process.objects.create(machine=parent.machine, config_set=child, env={"CONNECT_TIMEOUT": "20"})
    Process.objects.create(machine=parent.machine, config_set=child, env={"USER_AGENT": "InlineAgent"})
    for config_set in (removed, replaced):
        Process.objects.create(machine=parent.machine, config_set=config_set)
    response = admin_client.get(reverse("admin:jobs_process_changelist"), {"q": "AncestorAgent"})
    assert response.status_code == 200
    assert [row.pk for row in response.context["cl"].result_list] == [expected.pk]


def test_environment_replacement():
    source = ConfigSet.from_config({"LANG": "en_US.UTF-8"}, created_from_label="Machine")
    process = Process.objects.create(machine=source.machine, config_set=source)
    Process.objects.filter(pk=process.pk).update(env={"TZ": "UTC"})
    process.refresh_from_db()
    assert process.config_set_id is None
    assert process.env == {"TZ": "UTC"}
