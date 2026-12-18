"""NordSec local deployment. Host needs Python 3.9+ and the selected CLI tools."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".runtime" / "justify"
CLUSTER = "nordsec-justify"
CONF = STATE / "kind.yaml"
ENV = STATE / "compose.env"
K = ["kubectl", "--kubeconfig", str(CONF), "--context", "kind-nordsec-justify", "-n", "nordsec"]
C = ["docker", "compose", "-p", CLUSTER, "--env-file", str(ENV), "-f", "compose.yaml"]


def run(args, data=None, capture=False, env=None):
    result = subprocess.run(args, cwd=ROOT, check=True, env=env,
                            input=data.encode("utf-8") if data is not None else None,
                            stdout=subprocess.PIPE if capture else None)
    if capture:
        return result.stdout.decode("utf-8").strip()


def new_key():
    return secrets.token_hex(40)


def write_private(path, text, exclusive=False):
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as file:
        file.write(text.encode("utf-8"))


def account(action):
    if action in ("moderator", "kmoderator"):
        return ["python", "manage.py", "create_account", "moderator", "--role", "moderator"]
    return ["python", "manage.py", "createsuperuser"]


def compose(action):
    keys = ["DJANGO_SECRET_KEY", "APP_DB_PASSWORD", "POSTGRES_PASSWORD"]
    env = {k: v for k, v in os.environ.items() if k not in keys}
    if not ENV.exists():
        if action != "up":
            sys.exit("Нет файла compose.env. Проверьте каталог проекта.")
        if run(["docker", "volume", "ls", "-q", "--filter", "name=^nordsec-justify_pgdata$"], capture=True):
            sys.exit("Нашёл том БД без compose.env. Восстановите старый файл секретов.")
        write_private(ENV, "".join(f"{key}={new_key()}\n" for key in keys), exclusive=True)
    if action == "up":
        run(C + ["config", "--quiet"], env=env)
        run(C + ["build", "web"], env=env)
        run(C + ["up", "-d", "--no-build"], env=env)
        probe(8000)
    else:
        options = {"admin": ["exec", "web"] + account(action),
                   "moderator": ["exec", "web"] + account(action),
                   "down": ["down"], "logs": ["logs", "--tail=80"], "ps": ["ps", "-a"]}
        run(C + options[action], env=env)


def probe(port):
    base = f"http://127.0.0.1:{port}"
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for attempt in range(45):
        try:
            for url in ("/health/live/", "/health/ready/", "/", "/catalog/", "/account/login/", "/static/css/site.css"):
                with client.open(base + url, timeout=5) as response:
                    if response.status != 200 or response.geturl() != base + url or not response.read(1):
                        raise OSError("Unexpected response " + url)
            print("OK", base)
            return
        except OSError:
            if attempt == 44:
                raise
            time.sleep(2)


def cluster_config(create):
    if CLUSTER not in run(["kind", "get", "clusters"], capture=True).splitlines():
        if not create:
            sys.exit("Сначала выполните python deploy.py k8s")
        run(["kind", "create", "cluster", "--name", CLUSTER, "--wait", "180s",
             "--kubeconfig", str(CONF)])
    config = run(["kind", "get", "kubeconfig", "--name", CLUSTER], capture=True)
    write_private(CONF, config + "\n")


def ensure_secret(name, keys):
    if run(K + ["get", "secret", name, "--ignore-not-found", "-o", "name"], capture=True):
        return
    if run(K + ["get", "pvc", "pgdata", "--ignore-not-found", "-o", "name"], capture=True):
        sys.exit(f"У БД отсутствует Secret {name}. Восстановите исходный Secret.")
    spec = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name},
            "type": "Opaque", "stringData": {key: new_key() for key in keys}}
    run(K + ["create", "-f", "-"], json.dumps(spec))


def apply_image(filename, image):
    template = (ROOT / "deploy" / "k8s" / filename).read_text(encoding="utf-8")
    run(K + ["apply", "-f", "-"], template.replace("nordsec-justify:local", image))


def kubernetes(action):
    cluster_config(action == "k8s")
    if action == "open":
        run(K + ["port-forward", "--address", "127.0.0.1", "service/web", "8081:8080"])
    elif action in ("kadmin", "kmoderator"):
        run(K + ["exec", "-it", "deployment/web", "-c", "web", "--"] + account(action))
    elif action == "status":
        run(K + ["get", "pods,svc,pvc,cronjobs,jobs"])
    else:
        run(["docker", "build", "-t", "nordsec-justify:local", "."])
        digest = run(["docker", "image", "inspect", "--format", "{{.Id}}", "nordsec-justify:local"], capture=True)
        image = CLUSTER + ":" + digest.split(":")[-1][:16]
        run(["docker", "tag", "nordsec-justify:local", image])
        run(["kind", "load", "docker-image", "--name", CLUSTER, image])
        run(K[:-2] + ["apply", "-f", "-"], json.dumps(
            {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "nordsec"}}))
        ensure_secret("db-admin", ["POSTGRES_PASSWORD"])
        ensure_secret("nordsec-secrets", ["DB_PASSWORD", "DJANGO_SECRET_KEY"])
        run(K + ["apply", "-k", "deploy/k8s/base"])
        run(K + ["rollout", "status", "statefulset/postgres", "--timeout=300s"])
        apply_image("web.yaml", image)
        run(K + ["rollout", "status", "deployment/web", "--timeout=300s"])
        apply_image("cron.yaml", image)
        print("Запустите python deploy.py open и откройте http://127.0.0.1:8081")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["up", "ps", "logs", "down", "moderator", "admin", "k8s",
                                          "open", "status", "kmoderator", "kadmin", "check", "kcheck"])
    action = parser.parse_args().action
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if action in ("up", "ps", "logs", "down", "moderator", "admin"):
        compose(action)
    elif action in ("check", "kcheck"):
        probe(8000 if action == "check" else 8081)
    else:
        kubernetes(action)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
