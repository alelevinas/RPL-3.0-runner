import docker
import logging
import time
import os
import json

class Prewarmer:
    def __init__(self, languages=None, network=None):
        self.client = docker.from_env()
        
        # Default languages if not provided. Keys must match the LanguageWithVersion values the
        # Activities API puts in the queue message (shared/enums.py), or the pool is never used.
        default_languages = {
            "c_std11": "rpl-runner",
            "python_3.10": "rpl-runner"
        }
        
        # Load from env if available
        env_languages = os.getenv("RUNNER_LANGUAGES")
        if env_languages:
            try:
                self.languages = json.loads(env_languages)
            except Exception as e:
                logging.error(f"Failed to parse RUNNER_LANGUAGES env: {e}")
                self.languages = languages or default_languages
        else:
            self.languages = languages or default_languages
            
        self.pool = {lang: [] for lang in self.languages}
        self.pool_size = int(os.getenv("RUNNER_POOL_SIZE", "2"))
        self.network = network or os.getenv("RUNNER_NETWORK", "rpl_network")

    def prewarm(self):
        for lang, image in self.languages.items():
            # Check for existing containers in pool
            current_count = len(self.pool[lang])
            for _ in range(self.pool_size - current_count):
                try:
                    container = self.client.containers.create(
                        image, 
                        tty=True, 
                        detach=True,
                        network=self.network,
                        mem_limit=os.getenv("RUNNER_MEM_LIMIT", "512m"),
                        nano_cpus=int(os.getenv("RUNNER_CPU_LIMIT", "500000000")) # 0.5 CPU
                    )
                    container.start()
                    # Pause only once the server answers: pausing right after start froze it
                    # before gunicorn was listening, so every handed-out container refused the
                    # worker's connection.
                    if not self._wait_until_ready(container):
                        logging.error(f"Runner container {container.short_id} never became ready, discarding it")
                        container.remove(force=True)
                        continue
                    container.pause()
                    self.pool[lang].append(container)
                    logging.info(f"Pre-warmed container for {lang} (ID: {container.short_id})")
                except Exception as e:
                    logging.error(f"Failed to pre-warm container for {lang}: {e}")

    def _wait_until_ready(self, container, timeout=None):
        """Poll the runner's /health from inside the container until it answers."""
        timeout = timeout if timeout is not None else float(os.getenv("RUNNER_READY_TIMEOUT", "30"))
        deadline = time.monotonic() + timeout
        probe = ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=1)"]
        while time.monotonic() < deadline:
            try:
                if container.exec_run(probe).exit_code == 0:
                    return True
            except Exception as e:
                logging.debug(f"Readiness probe failed for {container.short_id}: {e}")
            time.sleep(0.25)
        return False

    def get_container_url(self, lang):
        if lang in self.pool and self.pool[lang]:
            container = self.pool[lang].pop(0)
            try:
                container.unpause()
                # Refill pool in background to avoid blocking the worker
                import threading
                threading.Thread(target=self.prewarm).start()
                # Address it by name: Docker's DNS resolves container names on user-defined
                # networks, and the full 64-character ID is not a valid hostname (labels are at
                # most 63 characters), so the request could not even be built.
                return f"http://{container.name}:8000"
            except Exception as e:
                logging.error(f"Failed to unpause container {container.short_id}: {e}")
                return None
        return None

    def release(self, runner_url):
        """Stop and remove the container a runner URL from get_container_url points to."""
        name = runner_url.split("//", 1)[1].split(":", 1)[0]
        try:
            # Kill and remove in one call: a polite stop waits 10 s for gunicorn to exit, which
            # left containers behind whenever the worker itself was being stopped.
            self.client.containers.get(name).remove(force=True)
        except Exception as e:
            logging.warning(f"Failed to clean up container {name}: {e}")

    def cleanup(self):
        for lang in self.pool:
            while self.pool[lang]:
                container = self.pool[lang].pop(0)
                try:
                    container.remove(force=True)  # also works while paused
                except Exception as e:
                    logging.warning(f"Failed to cleanup container: {e}")
