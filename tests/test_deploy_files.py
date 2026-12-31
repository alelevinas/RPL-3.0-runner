import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_kubernetes_uses_the_images_that_the_workflow_publishes():
    # `kustomize edit set image` only replaces an image that has exactly the same name. With another
    # one, the deploy would ask for an image that nobody publishes.
    workflow = (ROOT / ".github/workflows/google.yml").read_text()
    registry = re.search(r"REGISTRY_HOSTNAME: (\S+)", workflow)[1]
    published = {
        f"{registry}/rpl2-fiuba/{name}" for name in re.findall(r"(?:WORKER|RUNNER)_IMAGE: (\S+)", workflow)
    }
    deployment = (ROOT / "kubernetes/deployments/runner.yaml").read_text()
    assert set(re.findall(r"image: ([^\s:]+)", deployment)) == published
