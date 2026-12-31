import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from beacon_agent.agent import BeaconAgent
from beacon_agent.system_metrics_reader import SystemMetricsReader


class RebootRequiredTests(unittest.TestCase):
    @staticmethod
    def make_reader():
        reader = SystemMetricsReader.__new__(SystemMetricsReader)
        reader.system_info_reader = Mock(get_system_info=Mock(return_value={}))
        reader.read_sys_info = Mock(return_value={
            'num_cpu_cores': 1,
            'cpu_load_percent': 1,
            'max_cpu_load_percent': 100,
            'memory_info': {'percent': 1},
            'disk_usage': [{'used_percent': 1, 'mount_point': '/'}],
        })
        reader.get_load_average = Mock(return_value=(0.0, 0.0, 0.0))
        reader.count_upgradable_packages = Mock(return_value=(0, 0))
        reader.smartctl_reader = SimpleNamespace(read_smartdata_for_all_devices=Mock(return_value=(None, None)))
        reader.docker_reader = SimpleNamespace(list_projects=Mock(return_value=None))
        reader.proxmox_reader = SimpleNamespace(read_proxmox_data=Mock(return_value=None))
        return reader

    @staticmethod
    def make_agent(reboot_required):
        agent = BeaconAgent.__new__(BeaconAgent)
        agent.metrics = {
            'cpu_load_percent': 1,
            'memory_info': {'percent': 1},
            'disk_usage': [{'used_percent': 1, 'mount_point': '/'}],
            'package_security_upgrade_count': 0,
            'reboot_required': reboot_required,
        }
        agent.notify_threshold_percent = 90
        agent.api_url = 'https://status.example.test/api/push'
        agent.api_key = 'test-key'
        agent.latency = 0
        return agent

    def test_detects_reboot_marker(self):
        with patch('beacon_agent.system_metrics_reader.os.path.isfile', return_value=True):
            self.assertTrue(SystemMetricsReader.is_reboot_required())
        with patch('beacon_agent.system_metrics_reader.os.path.isfile', return_value=False):
            self.assertFalse(SystemMetricsReader.is_reboot_required())

    def test_includes_reboot_state_in_metrics(self):
        reader = self.make_reader()
        with patch.object(reader, 'is_reboot_required', return_value=True):
            metrics = reader.get_system_metrics()

        self.assertTrue(metrics['reboot_required'])

    def test_reboot_requirement_triggers_and_recovers_alert(self):
        agent = self.make_agent(True)
        self.assertTrue(agent._threshold_reached()[0])

        agent.metrics['reboot_required'] = False
        self.assertFalse(agent._threshold_reached()[0])

    def test_uptime_kuma_status_reports_reboot_and_recovery(self):
        agent = self.make_agent(True)
        response = SimpleNamespace(status_code=200)
        with patch('beacon_agent.agent.requests.get', return_value=response) as request:
            agent._send_to_uptime_kuma()
            agent.metrics['reboot_required'] = False
            agent._send_to_uptime_kuma()

        first_status = request.call_args_list[0].args[1]['status']
        first_message = request.call_args_list[0].args[1]['msg']
        second_status = request.call_args_list[1].args[1]['status']
        second_message = request.call_args_list[1].args[1]['msg']
        self.assertEqual('down', first_status)
        self.assertIn('Host requires a reboot', first_message)
        self.assertEqual('up', second_status)
        self.assertNotIn('Host requires a reboot', second_message)


if __name__ == '__main__':
    unittest.main()