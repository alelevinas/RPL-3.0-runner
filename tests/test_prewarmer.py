import unittest
from unittest.mock import MagicMock, patch
from prewarmer import Prewarmer

class TestPrewarmer(unittest.TestCase):
    @patch('docker.from_env')
    def setUp(self, mock_docker):
        self.mock_client = MagicMock()
        mock_docker.return_value = self.mock_client
        self.prewarmer = Prewarmer(languages={"c_std11": "rpl-runner-c"}, network="test_network")

    def test_prewarm_creates_and_pauses_containers(self):
        mock_container = MagicMock()
        mock_container.exec_run.return_value.exit_code = 0
        self.mock_client.containers.create.return_value = mock_container
        
        self.prewarmer.prewarm()
        
        # Verify pool_size (default is 2) containers were created
        self.assertEqual(self.mock_client.containers.create.call_count, 2)
        self.assertEqual(mock_container.start.call_count, 2)
        self.assertEqual(mock_container.pause.call_count, 2)
        self.assertEqual(len(self.prewarmer.pool["c_std11"]), 2)

    def test_get_container_url_unpauses_and_refills(self):
        mock_container = MagicMock()
        mock_container.id = "f" * 64  # real IDs are 64 characters: too long for a hostname label
        mock_container.name = "pensive_runner"
        self.prewarmer.pool["c_std11"] = [mock_container]
        
        # We need to mock prewarm to avoid recursive calls
        with patch.object(Prewarmer, 'prewarm') as mock_prewarm:
            url = self.prewarmer.get_container_url("c_std11")
            
            self.assertEqual(url, "http://pensive_runner:8000")
            mock_container.unpause.assert_called_once()
            mock_prewarm.assert_called_once()
            self.assertEqual(len(self.prewarmer.pool["c_std11"]), 0)

    def test_cleanup_force_removes_pooled_containers(self):
        mock_container = MagicMock()
        self.prewarmer.pool["c_std11"] = [mock_container]
        
        self.prewarmer.cleanup()
        
        mock_container.remove.assert_called_once_with(force=True)
        self.assertEqual(len(self.prewarmer.pool["c_std11"]), 0)

    def test_container_that_never_gets_ready_is_discarded_not_pooled(self):
        mock_container = MagicMock()
        mock_container.exec_run.return_value.exit_code = 1
        self.mock_client.containers.create.return_value = mock_container

        with patch.dict('os.environ', {"RUNNER_READY_TIMEOUT": "0.3"}):
            self.prewarmer.prewarm()

        mock_container.pause.assert_not_called()
        self.assertEqual(mock_container.remove.call_count, 2)
        self.assertEqual(len(self.prewarmer.pool["c_std11"]), 0)

    def test_release_stops_and_removes_the_named_container(self):
        mock_container = MagicMock()
        self.mock_client.containers.get.return_value = mock_container

        self.prewarmer.release("http://pensive_runner:8000")

        self.mock_client.containers.get.assert_called_once_with("pensive_runner")
        mock_container.remove.assert_called_once_with(force=True)

    def test_default_languages_match_the_api_language_values(self):
        from shared.enums import LanguageWithVersion
        with patch('docker.from_env'):
            default = Prewarmer()
        api_values = {lang.value for lang in LanguageWithVersion}
        self.assertTrue(set(default.languages) <= api_values, default.languages)


class TestProcessSubmissionCleanup(unittest.TestCase):
    def test_container_is_released_even_when_the_run_fails(self):
        import celery_app
        fake = MagicMock()
        fake.get_container_url.return_value = "http://pensive_runner:8000"
        with patch.object(celery_app, "prewarmer", fake), \
             patch.object(celery_app.receiver, "ejecutar", side_effect=RuntimeError("boom")), \
             patch.object(celery_app.receiver, "__update_submission_status", create=True):
            with self.assertRaises(Exception):
                celery_app.process_submission.run("7 c_std11")
        fake.release.assert_called_once_with("http://pensive_runner:8000")


if __name__ == "__main__":
    unittest.main()
