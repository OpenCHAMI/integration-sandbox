# SPDX-FileCopyrightText: 2026 OpenCHAMI a Series of LF Projects, LLC
# SPDX-License-Identifier: MIT
"""Check a locally available boot-service image with disk-backed synthetic nodes."""

import argparse
import concurrent.futures
import http.client
import json
import math
from pathlib import Path
import subprocess
import tempfile
import time


KERNEL = "https://example.invalid/boot/scale-v1"
UPDATED = "https://example.invalid/boot/scale-v2"
SAMPLES = 128
SNAPSHOT_SECONDS = 5


def docker(*args, timeout=90):
    return subprocess.check_output(
        ["docker", *args], text=True, timeout=timeout
    ).strip()


def xname(index):
    return f"x{index // 16}c0s{index % 16}b0n0"


def mac(index):
    return f"02:00:00:00:{index // 256:02x}:{index % 256:02x}"


def seed(container, count):
    # Writes use the real file backend layout. One HTTP list below verifies that
    # this version of the server can actually load the complete fixture.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        nodes = root / "nodes"
        nodes.mkdir()
        configs = root / "bootconfigurations"
        configs.mkdir()
        configs.chmod(
            0o777
        )  # docker cp uses root ownership; the service runs non-root.
        for i in range(count):
            uid = f"node_{i + 1:026d}"
            record = {
                "kind": "Node",
                "apiVersion": "v1",
                "metadata": {"name": xname(i), "uid": uid},
                "spec": {
                    "xname": xname(i),
                    "bootMac": mac(i),
                    "nid": i + 1,
                    "groups": ["scale"],
                },
            }
            (nodes / f"{uid}.json").write_text(json.dumps(record), encoding="utf-8")
        docker("cp", directory + "/.", container + ":/data")


def request(port, path, method="GET", payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request(
            method,
            path,
            body=json.dumps(payload) if payload is not None else None,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        response = conn.getresponse()
        body = response.read().decode()
        if response.status not in (200, 201):
            raise RuntimeError(
                f"{method} {path} returned {response.status}: {body[:300]}"
            )
        return body, response.headers
    finally:
        conn.close()


def wait_for_service(port):
    deadline = time.monotonic() + 30
    while True:
        try:
            request(port, "/health")
            return
        except (OSError, http.client.HTTPException, RuntimeError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def bootscript(port, i, allowed_kernels):
    start = time.monotonic()
    body, _ = request(port, "/bootscript?mac=" + mac(i))
    lines = body.splitlines()
    identity = f"# Node: {xname(i)} (NID: {i + 1})"
    if identity not in lines or not any(
        f"set kernel {k}" in lines for k in allowed_kernels
    ):
        raise RuntimeError(f"wrong script for {xname(i)}: {body[:400]}")
    return 1000 * (time.monotonic() - start)


def exercise(port, results):
    count = results["nodes"]
    body, _ = request(port, "/nodes")
    rows = json.loads(body)
    expected = {xname(i) for i in range(count)}
    if len(rows) != count or {r["spec"]["xname"] for r in rows} != expected:
        raise RuntimeError("server-visible inventory does not match seed")
    config = {
        "metadata": {"name": "default"},
        "spec": {"groups": ["scale"], "kernel": KERNEL},
    }
    body, _ = request(port, "/bootconfigurations", "POST", config)
    path = "/bootconfigurations/" + json.loads(body)["metadata"]["uid"]
    results["cold_ms"] = bootscript(port, 0, [KERNEL])
    # Sample across the inventory, leaving two unrequested nodes for the edit case.
    targets = [1 + j * (count - 3) // SAMPLES for j in range(SAMPLES)]
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=results["workers"]) as pool:
        durations = sorted(pool.map(lambda i: bootscript(port, i, [KERNEL]), targets))
    elapsed = time.monotonic() - start
    results.update(
        completed=len(durations),
        throughput_per_s=len(durations) / elapsed,
        p95_ms=durations[math.ceil(0.95 * SAMPLES) - 1],
        p99_ms=durations[math.ceil(0.99 * SAMPLES) - 1],
    )

    # Refresh the snapshot on an unused node, edit, and boot another unseen
    # node while that snapshot is still eligible. Both old/new are valid at
    # that instant. After the promised freshness bound only the new kernel is.
    time.sleep(SNAPSHOT_SECONDS + 0.5)
    bootscript(port, count - 2, [KERNEL])
    start = time.monotonic()
    _, headers = request(port, path)
    config["spec"]["kernel"] = UPDATED
    request(port, path, "PUT", config, {"If-Match": headers["ETag"]})
    bootscript(port, count - 1, [KERNEL, UPDATED])
    if time.monotonic() - start >= SNAPSHOT_SECONDS:
        raise RuntimeError("edit case exceeded the snapshot window")
    time.sleep(SNAPSHOT_SECONDS + 0.5)
    bootscript(port, count - 1, [UPDATED])


def service_state(container, results):
    info = json.loads(docker("inspect", container))[0]
    results["restarts"] = info["RestartCount"]
    state = info["State"]
    if state["OOMKilled"] or not state["Running"] or results["restarts"]:
        raise RuntimeError(f"service stopped or restarted: {state}")
    # On hosted Linux read the container's cgroup directly (including images
    # without a shell). Docker Desktop/Colima keep that cgroup inside a VM.
    cgroups = Path(f"/proc/{state['Pid']}/cgroup")
    if cgroups.is_file():
        for line in cgroups.read_text().splitlines():
            if line.startswith("0::"):
                peak = Path("/sys/fs/cgroup") / line[3:].lstrip("/") / "memory.peak"
                if peak.is_file():
                    results["peak_memory_bytes"] = int(peak.read_text())
                    return
    results["peak_memory_bytes"] = int(
        docker("exec", container, "cat", "/sys/fs/cgroup/memory.peak")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="locally available Docker image")
    parser.add_argument("--nodes", type=int, choices=(1000, 10000), default=10000)
    parser.add_argument("--workers", type=int, choices=(1, 4), default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    image = docker("image", "inspect", "--format", "{{.Id}}", args.image)
    results = dict(
        image_id=image, nodes=args.nodes, workers=args.workers, completed=0, errors=0
    )
    container = docker(
        "create",
        "--publish",
        "127.0.0.1::8080",
        "--memory",
        "2g",
        "--mount",
        "type=volume,dst=/data",
        image,
        "serve",
        "--data-dir",
        "/data",
        "--port",
        "8080",
        "--auth-enabled=false",
    )
    try:
        try:
            docker("start", container)
            port = int(docker("port", container, "8080/tcp").rsplit(":", 1)[1])
            wait_for_service(port)
            seed(container, args.nodes)
            exercise(port, results)
        finally:
            service_state(container, results)
    except Exception as err:
        results.update(errors=1, error=str(err))
        print(docker("logs", "--tail", "60", container))
        raise
    finally:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(results, indent=2) + "\n")
            print(json.dumps(results))
        finally:
            docker("rm", "-f", "-v", container)


if __name__ == "__main__":
    main()
