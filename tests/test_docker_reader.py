import unittest
from unittest.mock import patch

from beacon_agent.agent_config import AgentConfig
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

    def test_disabled_reader_does_not_read_containers(self):
        reader = self.make_reader({"enabled": False, "ignored_containers": ["api"]})
        with patch.object(reader, "_get_docker_containers") as get_containers:
            self.assertIsNone(reader.list_projects())

        get_containers.assert_not_called()


if __name__ == "__main__":
    unittest.main()