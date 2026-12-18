import subprocess
import time
import urllib.request

import modal

MODELS = ["qwen4:35b-a3b"]  # First model is preloaded on startup; add more as needed
MODEL = MODELS[0]
PORT = 11434
SCALEDOWN_S = 300  # Stay warm 5 mins after last request

app = modal.App("my-ai-ollama")

image = (
    modal.Image.from_registry("ollama/ollama:0.40.23", add_python="3.12")
    .entrypoint([])
    .env({"OLLAMA_HOST": "0.0.0.0:11434"})
)

volume = modal.Volume.from_name("my-ai-models", create_if_missing=True)
VOL_PATH = "/root/.ollama"


def _wait_for_daemon(timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/tags", timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("ollama daemon did not come up")


@app.function(image=image, volumes={VOL_PATH: volume}, timeout=60 * 60)
def pull():
    """One-shot: download model into Volume (no GPU billed)."""
    subprocess.Popen(["ollama", "serve"])
    _wait_for_daemon()
    for model in MODELS:
        subprocess.run(["ollama", "pull", model], check=True)
    volume.commit()
    print(f"{', '.join(MODELS)} stored in volume.")


@app.server(
    image=image,
    gpu="L40S",  # 48GB, needed for 35B model
    volumes={VOL_PATH: volume},
    port=PORT,
    scaledown_window=SCALEDOWN_S,
    max_containers=1,
    startup_timeout=60 * 60,
    exit_grace_period=30,
)
class OllamaServer:
    @modal.enter()
    def startup(self):
        self.proc = subprocess.Popen(["ollama", "serve"])
        _wait_for_daemon()  # Pre-load weights into VRAM so first request doesn't pay the load cost
        urllib.request.urlopen(
            urllib.request.Request(
                f"http://127.0.0.1:{PORT}/api/generate",
                data=b'{"model": "' + MODEL.encode() + b'", "prompt": "", "stream": false}',
                headers={"Content-Type": "application/json"},
            ),
            timeout=120,
        )

    @modal.exit()
    def shutdown(self):
        self.proc.terminate()
