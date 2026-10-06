from datetime import datetime
import subprocess
import json
from hsu_guide.config.settings import PROJECT_ROOT


def clone(source_container):
    target = "hsu-guide-v2-postgres-1"
    if source_container == target:
        raise RuntimeError("Source and target must differ")

    def output(args):
        return subprocess.run(
            args, check=True, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()

    info = json.loads(output(["docker", "inspect", source_container]))[0]
    env = dict(x.split("=", 1) for x in info["Config"]["Env"] if "=" in x)
    target_env = dict(
        x.split("=", 1)
        for x in json.loads(output(["docker", "inspect", target]))[0]["Config"]["Env"]
        if "=" in x
    )
    name = target_env["POSTGRES_DB"]
    if not name.startswith("hsu_guide_v2"):
        raise RuntimeError("Expected isolated v2 database")
    user = target_env["POSTGRES_USER"]
    exists = output(
        [
            "docker",
            "exec",
            target,
            "psql",
            "-U",
            user,
            "-d",
            name,
            "-Atc",
            "SELECT to_regclass('documents') IS NOT NULL",
        ]
    )
    if exists == "t":
        raise RuntimeError("Target already contains data; refusing to overwrite")
    folder = PROJECT_ROOT / "ops/backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S") + ".dump")
    with path.open("wb") as file:
        subprocess.run(
            [
                "docker",
                "exec",
                source_container,
                "pg_dump",
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                "-U",
                env["POSTGRES_USER"],
                "-d",
                env["POSTGRES_DB"],
            ],
            stdout=file,
            stderr=subprocess.PIPE,
            check=True,
        )
    subprocess.run(["docker", "cp", str(path), target + ":/tmp/v2-clone.dump"], check=True)
    subprocess.run(
        [
            "docker",
            "exec",
            target,
            "pg_restore",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            "-U",
            user,
            "-d",
            name,
            "/tmp/v2-clone.dump",
        ],
        check=True,
        capture_output=True,
    )
    print(json.dumps({"cloned": True, "backup": str(path), "bytes": path.stat().st_size}))
