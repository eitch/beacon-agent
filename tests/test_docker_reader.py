import unittest
from unittest.mock import patch

from beacon_agent.agent_config import AgentConfig
from beacon_agent.agent import BeaconAgent
from beacon_agent.docker_reader import DockerReader


class DockerReaderTests(unittest.TestCase):
    def setUp(self):
        self.containers = [
            self.container("api", "running", "api-project"),
            self.container("worker", "exited", "worker-project"),
            self.container("api-worker", "running", "api-project"),
            self.container("API", "running", "api-project"),
        ]

    @staticmethod
    def container(name, state, project):
        return {
            "ID": name,
            "Image": "example/image",
            "State": state,
            "Status": state,
            "Names": name,
            "Labels": "com.docker.compose.project=" + project,
        }

    def make_reader(self, docker_config):
        with patch("beacon_agent.docker_reader.shutil.which", return_value="/usr/bin/docker"):
            return DockerReader(AgentConfig({"docker": docker_config}))

    def test_missing_or_empty_ignored_containers_keeps_all_containers(self):
        for docker_config in ({"enabled": True}, {"enabled": True, "ignored_containers": []}):
            with self.subTest(docker_config=docker_config):
                reader = self.make_reader(docker_config)
                with patch.object(reader, "_get_docker_containers", return_value=self.containers):
                    projects = reader.list_projects()

                self.assertEqual(4, sum(len(containers) for containers in projects.values()))

    def test_ignores_exact_names_regardless_of_container_state(self):
        reader = self.make_reader({"enabled": True, "ignored_containers": ["api", "worker"]})
        with patch.object(reader, "_get_docker_containers", return_value=self.containers):
            projects = reader.list_projects()

        names = [container["name"] for containers in projects.values() for container in containers]
        self.assertNotIn("api", names)
        self.assertNotIn("worker", names)
        self.assertIn("api-worker", names)
        self.assertIn("API", names)

    def test_fully_ignored_projects_are_not_created(self):
        containers = [
            self.container("ignored-one", "running", "ignored-project"),
            self.container("ignored-two", "exited", "ignored-project"),
            self.container("kept", "running", "ignored-project"),
            self.container("fully-ignored", "running", "fully-ignored-project"),
        ]
        reader = self.make_reader({"enabled": True, "ignored_containers": ["ignored-one", "ignored-two", "fully-ignored"]})
        with patch.object(reader, "_get_docker_containers", return_value=containers):
            projects = reader.list_projects()

        self.assertEqual({"ignored-project"}, set(projects))
        self.assertEqual(["kept"], [container["name"] for container in projects["ignored-project"]])

    def test_all_ignored_containers_return_no_projects(self):
        reader = self.make_reader({"enabled": True, "ignored_containers": [container["Names"] for container in self.containers]})
        with patch.object(reader, "_get_docker_containers", return_value=self.containers):
            projects = reader.list_projects()

        self.assertEqual({}, projects)

    def test_qualified_name_matches_kuma_alert_identifier_exactly(self):
        containers = [
            self.container("intruvia-prepare-state-1", "exited", "intruvia"),
            self.container("intruvia-prepare-state-10", "exited", "intruvia"),
            self.container("INTRUVIA-prepare-state-1", "exited", "intruvia"),
            self.container("intruvia-prepare-state-1", "exited", "another-project"),
        ]
        reader = self.make_reader({
            "enabled": True,
            "ignored_containers": ["intruvia:intruvia-prepare-state-1"],
        })
        with patch.object(reader, "_get_docker_containers", return_value=containers):
            projects = reader.list_projects()

        self.assertEqual(
            {
                "intruvia": ["intruvia-prepare-state-10", "INTRUVIA-prepare-state-1"],
                "another-project": ["intruvia-prepare-state-1"],
            },
            {
                project: [container["name"] for container in grouped]
                for project, grouped in projects.items()
            },
        )

    def test_qualified_name_uses_fallback_project_name(self):
        container = self.container("fallback_worker_1", "exited", "")
        reader = self.make_reader({
            "enabled": True,
            "ignored_containers": ["fallback:fallback_worker_1"],
        })
        with patch.object(reader, "_get_docker_containers", return_value=[container]):
            projects = reader.list_projects()

        self.assertEqual({}, projects)

    def test_parse_docker_labels_preserves_comma_separated_values_and_other_labels(self):
        label_string = (
            "com.docker.compose.depends_on=phpfpm:service_started:false,"
            "db:service_started:false,"
            "com.docker.compose.project=intruvia,"
            "com.docker.compose.service=app"
        )

        labels = DockerReader._parse_docker_labels(label_string)

        self.assertEqual("phpfpm:service_started:false,db:service_started:false", labels["com.docker.compose.depends_on"])
        self.assertEqual("intruvia", labels["com.docker.compose.project"])
        self.assertEqual("app", labels["com.docker.compose.service"])

    def test_parse_docker_labels_preserves_spaces_and_embedded_equals(self):
        labels = DockerReader._parse_docker_labels("custom=first value, continued value,another=a=b")

        self.assertEqual("first value, continued value", labels["custom"])
        self.assertEqual("a=b", labels["another"])

    def test_parse_docker_labels_handles_missing_labels(self):
        for label_string in (None, "", {}):
            with self.subTest(label_string=label_string):
                self.assertEqual({}, DockerReader._parse_docker_labels(label_string))

    def test_parse_docker_labels_warns_for_orphaned_fragment(self):
        with self.assertLogs("root", level="WARNING") as captured:
            labels = DockerReader._parse_docker_labels("orphaned-fragment,com.docker.compose.project=intruvia")

        self.assertEqual({"com.docker.compose.project": "intruvia"}, labels)
        self.assertIn("Invalid Docker label: orphaned-fragment", captured.output[0])

    def test_dependency_labels_do_not_warn_or_interfere_with_project_grouping(self):
        container = self.container("intruvia-app-1", "running", "intruvia")
        container["Labels"] = (
            "com.docker.compose.depends_on=phpfpm:service_started:false,"
            "db:service_started:false,"
            "com.docker.compose.project=intruvia"
        )
        reader = self.make_reader({
            "enabled": True,
            "ignored_containers": ["intruvia:intruvia-app-1"],
        })
        with patch.object(reader, "_get_docker_containers", return_value=[container]):
            with patch("beacon_agent.docker_reader.logging.warning") as warning:
                projects = reader.list_projects()

        self.assertEqual({}, projects)
        warning.assert_not_called()

    def test_ignored_qualified_container_does_not_reach_kuma_alert(self):
        containers = [
            self.container("intruvia-prepare-state-1", "exited", "intruvia"),
            self.container("still-stopped", "exited", "intruvia"),
        ]
        reader = self.make_reader({
            "enabled": True,
            "ignored_containers": ["intruvia:intruvia-prepare-state-1"],
        })
        with patch.object(reader, "_get_docker_containers", return_value=containers):
            docker_projects = reader.list_projects()

        agent = BeaconAgent.__new__(BeaconAgent)
        agent.metrics = {
            "cpu_load_percent": 0,
            "memory_info": {"percent": 0},
            "disk_usage": [{"used_percent": 0, "mount_point": "/"}],
            "package_security_upgrade_count": 0,
            "docker_projects": docker_projects,
        }
        agent.notify_threshold_percent = 90
        agent.latency = 0
        agent.api_url = "https://status.example/api/push"
        agent.api_key = "test-key"

        with patch("beacon_agent.agent.requests.get") as send_to_kuma:
            send_to_kuma.return_value.status_code = 200
            agent._send_to_uptime_kuma()

        kuma_message = send_to_kuma.call_args[0][1]["msg"]
        self.assertNotIn("Container intruvia:intruvia-prepare-state-1", kuma_message)
        self.assertIn("Container intruvia:still-stopped state=exited.", kuma_message)

    def test_disabled_reader_does_not_read_containers(self):
        reader = self.make_reader({"enabled": False, "ignored_containers": ["api"]})
        with patch.object(reader, "_get_docker_containers") as get_containers:
            self.assertIsNone(reader.list_projects())

        get_containers.assert_not_called()


if __name__ == "__main__":
    unittest.main()