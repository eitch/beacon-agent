import shutil
import subprocess
import json
import logging


class DockerReader:
    def __init__(self, config):
        """Initialize the DockerReader."""
        self.enabled = config.get_config_value(["docker", "enabled"], default=False)
        if not self.enabled:
            return

        self.ignored_containers = config.get_config_value(["docker", "ignored_containers"], default=[])

        if shutil.which("docker") is None:
            logging.error("docker command is not available. Docker reading disabled!")
            self.enabled = False
            return

        logging.info("Enabled DockerReader")

    @staticmethod
    def _run_command(command):
        """
        Run a shell command and return the output.
        Handles permission errors and other issues gracefully.
        """
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            if result.returncode != 0:
                # Check for permission denied error in stderr
                if "permission denied" in result.stderr.lower():
                    logging.error(f"Permission denied while running command: {' '.join(command)}")
                else:
                    logging.error(f"Error running command {command}: {result.stderr}")
                return None

            return result.stdout

        except PermissionError as e:
            logging.error(f"PermissionError: {e}. You may need elevated privileges to run this command.")
            return None

        except subprocess.CalledProcessError as e:
            logging.error(f"Failed to execute command: {e}")
            return None

        except Exception as e:
            logging.error(f"An unexpected error occurred: {e}")
            return None

    def _get_docker_containers(self):
        """Get details of all running Docker containers."""
        if shutil.which("docker") is None:
            logging.error("docker command is not available. Please disable docker reader!")
            return []

        command = ["docker", "ps", "--all", "--format", "{{json .}}"]
        output = self._run_command(command)

        if not output:
            return []

        containers = []
        # Each line is a JSON object representing a container, so parse each one
        for line in output.strip().split('\n'):
            try:
                json_object = json.loads(line)
                # print(json_object)
                containers.append(json_object)  # Parse each line as JSON
            except json.JSONDecodeError:
                logging.warning(f"Skipping malformed line: {line}")
        return containers

    def list_projects(self):
        """List Docker containers, grouping by label com.docker.compose.project"""
        if not self.enabled:
            return None

        containers = self._get_docker_containers()
        projects = {}

        for container in containers:
            container_name = container.get('Names')
            if container_name in self.ignored_containers:
                logging.debug(f"Ignoring Docker container: {container.get('Names')}")
                continue

            # Docker Compose projects usually have the project name as a label or part of the container name
            labels = self._parse_docker_labels(container.get('Labels', {}))
            compose_project = labels.get('com.docker.compose.project')
            if not compose_project:
                compose_project = container_name.split("_")[0]  # Guessing from container name

            qualified_name = f"{compose_project}:{container_name}"
            if qualified_name in self.ignored_containers:
                logging.debug(f"Ignoring Docker container: {qualified_name}")
                continue

            # Collect container details
            container_details = {
                'container_id': container['ID'],
                'image': container['Image'],
                'state': container['State'],
                'status': container['Status'],
                'name': container_name,
                'labels': labels
            }

            if compose_project not in projects:
                projects[compose_project] = []

            projects[compose_project].append(container_details)

        return projects

    @staticmethod
    def _parse_docker_labels(label_str):
        """
        Parse the Docker labels string into a dictionary.

        Args:
            label_str (str): The Docker labels string (comma-separated labels).

        Returns:
            dict: Parsed labels as a dictionary.
        """

        if not label_str:
            return {}

        if not isinstance(label_str, str):
            logging.warning(f"Invalid Docker labels string: {label_str}")
            return {}

        # Split on commas, treating fragments without '=' as part of the preceding value.
        label_pairs = label_str.split(',')

        labels_dict = {}
        current_key = None
        for pair in label_pairs:
            if "=" not in pair:
                if current_key is not None:
                    labels_dict[current_key] += "," + pair
                    continue
                logging.warning(f"Invalid Docker label: {pair}")
                continue

            key, value = pair.split('=', 1)
            key = key.strip()
            if not key:
                logging.warning(f"Invalid Docker label: {pair}")
                current_key = None
                continue
            labels_dict[key] = value
            current_key = key

        return labels_dict

    @staticmethod
    def print_projects_details(projects):
        """Print details of each Docker project."""
        if not projects:
            logging.info("No Docker projects found.")
            return

        for project, containers in projects.items():
            logging.info(f"Project: {project}")
            for container in containers:
                logging.info(f"  Container: {container['name']}:\n{json.dumps(container, indent=2)}")
                logging.info("")


if __name__ == "__main__":
    from .custom_logging import CustomLogging
    from .agent_config import AgentConfig
    custom_logging = CustomLogging()
    custom_logging.configure_logging()

    with open('example_config.json', 'r') as file:
        config = json.load(file)
    config = AgentConfig(config)

    docker = DockerReader(config)
    projects = docker.list_projects()
    docker.print_projects_details(projects)
